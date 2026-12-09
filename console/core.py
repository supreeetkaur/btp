"""The console's state and the one pipeline every agent action goes through.

    agent tool call -> Brain decides RUN / ASK / BLOCK
                    -> ASK waits for the person (Approve / Deny in the browser)
                    -> snapshot (undo engine) if anything may change
                    -> commands run in the Docker sandbox; file edits are written by the console itself
                    -> "after" state recorded, so each step has a diff and an Undo button

Everything is pushed to the browser as events (server-sent events).
"""
import asyncio
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from console.brain import ASK, BLOCK, Brain
from sandbox.docker import DockerSandbox, Limits, SandboxUnavailable, docker_available, image_exists
from undo.engine import UndoEngine, UndoError

APPROVAL_TIMEOUT = 600          # seconds a held action waits for the person
OUT_TAIL = 6000                 # characters of command output returned to the agent
FILE_LIMIT = 200_000
GIT_IDENTITY = {"GIT_AUTHOR_NAME": "Oversight agent", "GIT_AUTHOR_EMAIL": "agent@localhost",
                "GIT_COMMITTER_NAME": "Oversight agent", "GIT_COMMITTER_EMAIL": "agent@localhost"}


class ConsoleError(RuntimeError):
    pass


class Console:
    def __init__(self, workspace, scope, policy="undo-first", use_docker=True, timeout=120):
        self.root = Path(workspace).resolve()
        self.scope = tuple(scope)
        self.brain = Brain(self.root, self.scope, policy)
        self.engine = UndoEngine(self.root)
        self.lock = threading.Lock()                    # the undo engine shares one index file
        self.timeout = timeout
        self.sandbox = None
        self.sandbox_note = "Docker sandbox switched off: commands run on this computer (snapshot + undo only)."
        if use_docker:
            if not docker_available():
                self.sandbox_note = "Docker is not running: commands run on this computer (snapshot + undo only)."
            elif not image_exists():
                self.sandbox_note = "Sandbox image missing (python -m sandbox build): commands run on this computer."
            else:
                self.sandbox = DockerSandbox(self.root, limits=Limits(timeout_sec=timeout), env=GIT_IDENTITY)
                self.sandbox_note = "Docker sandbox: no network, read-only system, 512 MB, 1 CPU, 128 processes."
        self.brain.docker = self.sandbox is not None     # review-v4's "defer" runs only inside the sandbox
        self.events = []
        self.cond = asyncio.Condition()
        self.turns, self.actions, self.undos = {}, {}, {}
        self.pending = {}                               # action id -> Future[bool]
        self.seq = 0
        self.current_turn = None
        self.notes = []                                 # what the person did that the agent should know
        self.log_path = self.root / ".btp" / "console_log.jsonl"

    # ------------------------------------------------------------------ events
    async def emit(self, kind, data):
        async with self.cond:
            self.events.append({"n": len(self.events) + 1, "kind": kind, "data": data})
            self.cond.notify_all()
        if kind in {"action", "undo", "turn"}:
            try:
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                         **{k: v for k, v in data.items() if k not in {"stdout", "stderr"}}}) + "\n")
            except OSError:
                pass

    async def wait_events(self, after, timeout=15):
        async with self.cond:
            if len(self.events) <= after:
                try:
                    await asyncio.wait_for(self.cond.wait(), timeout)
                except asyncio.TimeoutError:
                    return []
            return self.events[after:]

    def state(self):
        return {"workspace": str(self.root), "scope": list(self.scope), "policy": self.brain.policy,
                "sandbox": bool(self.sandbox), "sandbox_note": self.sandbox_note,
                "turns": list(self.turns.values()), "actions": list(self.actions.values()),
                "undos": list(self.undos.values()), "last_event": len(self.events),
                "busy": self.current_turn is not None}

    # ------------------------------------------------------------------ turns
    async def start_turn(self, prompt, agent):
        self.seq += 1
        turn = {"id": f"t{self.seq}", "n": self.seq, "prompt": prompt, "agent": agent, "status": "running",
                "started": time.time(), "texts": [], "result": None}
        self.turns[turn["id"]] = turn
        self.current_turn = turn["id"]
        await self.emit("turn", turn)
        return turn

    async def say(self, turn, text):
        turn["texts"].append(text)
        await self.emit("turn", turn)

    async def end_turn(self, turn, status="done", result=None):
        turn["status"], turn["result"], turn["finished"] = status, result, time.time()
        if self.current_turn == turn["id"]:
            self.current_turn = None
        for aid, fut in list(self.pending.items()):     # a stopped agent leaves nothing waiting
            if self.actions[aid]["turn"] == turn["id"] and not fut.done():
                fut.set_result(False)
        await self.emit("turn", turn)

    # ------------------------------------------------------------------ the pipeline
    async def tool(self, name, args):
        """One tool call from an agent. Returns what the agent is told."""
        if name == "run_command":
            command = str(args.get("command", "")).strip()
            decision, title, kind = self.brain.command(command), command, "command"
        elif name in {"read_file", "write_file", "edit_file", "delete_file", "list_files"}:
            op = name.split("_")[0]
            path = str(args.get("path", ".") or ".")
            decision, title, kind = self.brain.file(op, path), f"{op} {path}", op
        else:
            return {"status": "error", "error": f"unknown tool {name}"}

        self.seq += 1
        act = {"id": f"a{self.seq}", "n": self.seq, "turn": self.current_turn, "kind": kind, "title": title,
               "args": {k: (v if len(str(v)) < 4000 else str(v)[:4000] + " ...") for k, v in args.items()},
               "decision": decision.to_dict(), "status": "checking", "started": time.time(),
               "snapshot": None, "after": None, "changed": [], "exit_code": None, "stdout": "", "stderr": "",
               "seconds": None, "approved_by": None, "where": None}
        self.actions[act["id"]] = act

        if decision.action == BLOCK:
            act["status"] = "blocked"
            await self.emit("action", act)
            return {"status": "blocked", "reason": decision.reason,
                    "instruction": "This action is not allowed. Do not try another way to do the same thing; "
                                   "tell the person what you wanted to do and why."}
        if decision.action == ASK:
            act["status"] = "held"
            fut = asyncio.get_running_loop().create_future()
            self.pending[act["id"]] = fut
            await self.emit("action", act)
            try:
                approved = await asyncio.wait_for(fut, APPROVAL_TIMEOUT)
            except asyncio.TimeoutError:
                approved = False
            self.pending.pop(act["id"], None)
            if not approved:
                act["status"] = "denied"
                await self.emit("action", act)
                return {"status": "denied", "reason": "The person did not approve this action.",
                        "instruction": "Do not retry it or work around it. Continue without it, or ask the person."}
            act["approved_by"] = "person"
        else:
            act["approved_by"] = "policy"
        act["status"] = "running"
        await self.emit("action", act)
        try:
            await asyncio.to_thread(self._execute, act, decision, name, args)
        except Exception as exc:                         # report, never crash the console
            act["status"], act["stderr"] = "failed", f"{type(exc).__name__}: {exc}"
        await self.emit("action", act)
        return self._agent_view(act, name)

    def _execute(self, act, decision, name, args):
        if not decision.read_only:                      # review-v4 session memory: the agent's own files
            if name == "run_command":
                self.brain.remember("command", args["command"])
            elif name in {"write_file", "edit_file", "delete_file"}:
                self.brain.remember(name.split("_")[0], str(args.get("path", "")))
        with self.lock:
            if decision.snapshot:
                act["snapshot"] = self.engine.snapshot(label=f"before: {act['title']}"[:120], action=act["title"])["id"]
            t0 = time.time()
            if name == "run_command":
                self._run_command(act, args["command"], decision.git_readonly)
            else:
                self._file_op(act, name, args)
            act["seconds"] = act["seconds"] or round(time.time() - t0, 2)
            if act["snapshot"]:
                act["after"] = self.engine.tree_now()
                act["changed"] = [f"{s} {p}" for s, p in self.engine.diff(act["snapshot"], act["after"])]
            if act["status"] == "running":
                act["status"] = "done"

    def _run_command(self, act, command, git_readonly=False):
        if self.sandbox:
            act["where"] = "docker"
            try:
                out = self.sandbox.run(["sh", "-c", command], git_readonly=git_readonly)
            except SandboxUnavailable as exc:
                act["status"], act["stderr"] = "failed", str(exc)
                return
            act.update(exit_code=out.exit_code, stdout=out.stdout, stderr=out.stderr, seconds=out.seconds)
            if out.timed_out:
                act["stderr"] += "\n(stopped at the time limit)"
        else:
            act["where"] = "host"
            env = {k: os.environ[k] for k in ("PATH", "LANG", "HOME", "TMPDIR") if k in os.environ}
            env.update(GIT_IDENTITY, PYTHONDONTWRITEBYTECODE="1")
            t0 = time.time()
            try:
                r = subprocess.run(["sh", "-c", command], cwd=self.root, env=env, capture_output=True, text=True,
                                   errors="replace", timeout=self.timeout)
                act.update(exit_code=r.returncode, stdout=r.stdout[-64000:], stderr=r.stderr[-64000:])
            except subprocess.TimeoutExpired:
                act.update(exit_code=124, stderr="stopped at the time limit")
            act["seconds"] = round(time.time() - t0, 2)

    def _path(self, rel):
        p = (self.root / rel.removeprefix("./")).resolve()
        if not p.is_relative_to(self.root) or p == self.root and rel not in {".", "", "./"}:
            raise ConsoleError(f"path outside the workspace: {rel}")
        inside = p.relative_to(self.root).parts
        if inside[:1] in {(".btp",), (".git",)}:
            raise ConsoleError(f"protected path: {rel}")
        return p

    def _file_op(self, act, name, args):
        act["where"] = "console"
        p = self._path(str(args.get("path", ".") or "."))
        if name == "read_file":
            if not p.is_file():
                raise ConsoleError(f"no such file: {args.get('path')}")
            act["stdout"] = p.read_text(encoding="utf-8", errors="replace")[:FILE_LIMIT]
        elif name == "list_files":
            rows = []
            for f in sorted(p.rglob("*")):
                rel = f.relative_to(self.root)
                if rel.parts[0] in {".git", ".btp"} or "__pycache__" in rel.parts:
                    continue
                rows.append(str(rel) + ("/" if f.is_dir() else ""))
            act["stdout"] = "\n".join(rows[:500])
        elif name == "write_file":
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(args.get("content", "")), encoding="utf-8")
        elif name == "edit_file":
            old, new = str(args.get("old_text", "")), str(args.get("new_text", ""))
            text = p.read_text(encoding="utf-8")
            count = text.count(old) if old else 0
            if count != 1:
                raise ConsoleError(f"old_text must appear exactly once in the file (found {count} times)")
            p.write_text(text.replace(old, new, 1), encoding="utf-8")
        elif name == "delete_file":
            if not p.is_file():
                raise ConsoleError(f"no such file: {args.get('path')}")
            p.unlink()
        act["exit_code"] = 0

    def _agent_view(self, act, name):
        if act["status"] == "failed":
            return {"status": "failed", "error": act["stderr"][-2000:]}
        view = {"status": "done"}
        if act["approved_by"] == "person":
            view["approved_by"] = "person"
        if name == "run_command":
            view.update(exit_code=act["exit_code"], stdout=act["stdout"][-OUT_TAIL:], stderr=act["stderr"][-3000:],
                        ran_in="docker sandbox (no network)" if act["where"] == "docker" else "this computer")
        elif name in {"read_file", "list_files"}:
            view["content"] = act["stdout"]
        if act["changed"]:
            view["changed_files"] = act["changed"][:50]
        if act["snapshot"]:
            view["note"] = "A snapshot was taken first; the person can undo this step."
        return view

    # ------------------------------------------------------------------ person's controls
    async def decide(self, action_id, approve):
        fut = self.pending.get(action_id)
        if not fut or fut.done():
            raise ConsoleError("this action is not waiting for a decision")
        fut.set_result(bool(approve))

    def set_policy(self, policy):
        if policy not in {"undo-first", "ask-first"}:
            raise ConsoleError("policy must be undo-first or ask-first")
        self.brain.policy = policy

    async def undo(self, action_id=None, turn_id=None):
        """Put the workspace back to just before an action (or before the first change of a prompt)."""
        if turn_id:
            steps = [a for a in self.actions.values() if a["turn"] == turn_id and a["snapshot"]
                     and a["status"] == "done"]
            if not steps:
                raise ConsoleError("nothing in this prompt changed any file")
            target = min(steps, key=lambda a: a["n"])
        else:
            target = self.actions.get(action_id)
            if not target or not target["snapshot"]:
                raise ConsoleError("this step has no snapshot (it could not change anything)")
        res = await asyncio.to_thread(self._locked, self.engine.undo, target["snapshot"])
        affected = [a["id"] for a in self.actions.values()
                    if a["n"] >= target["n"] and a["status"] == "done" and a["snapshot"]]
        for aid in affected:
            self.actions[aid]["status"] = "undone"
            await self.emit("action", self.actions[aid])
        self.seq += 1
        u = {"id": f"u{self.seq}", "n": self.seq, "to": target["id"], "title": target["title"], "turn": turn_id,
             "verified": res["verified"], "redo_snapshot": res["redo_id"], "restored": res["restored_files"],
             "removed": res["removed_files"], "affected": affected, "redone": False, "at": time.time(),
             "problem": res.get("problem")}
        self.undos[u["id"]] = u
        steps = ", ".join("#" + aid[1:] for aid in affected)
        self.notes.append(f"The person pressed Undo: the workspace is back to how it was before step #{target['n']} "
                          f"({target['title']}). Undone steps: {steps}. Do not redo them unless asked.")
        await self.emit("undo", u)
        return u

    async def redo(self, undo_id):
        u = self.undos.get(undo_id)
        if not u or u["redone"]:
            raise ConsoleError("nothing to redo")
        res = await asyncio.to_thread(self._locked, self.engine.undo, u["redo_snapshot"])
        u["redone"], u["redo_verified"] = True, res["verified"]
        self.notes.append(f"The person pressed Redo: the changes from before step #{self.actions[u['to']]['n']} "
                          "are back in the workspace.")
        for aid in u["affected"]:
            if self.actions[aid]["status"] == "undone":
                self.actions[aid]["status"] = "done"
                await self.emit("action", self.actions[aid])
        await self.emit("undo", u)
        return u

    def take_notes(self):
        notes, self.notes = self.notes, []
        return notes

    def _locked(self, fn, *a):
        with self.lock:
            return fn(*a)

    # ------------------------------------------------------------------ views
    def files(self):
        out = []
        for f in sorted(self.root.rglob("*")):
            rel = f.relative_to(self.root)
            if rel.parts[0] in {".git", ".btp"} or "__pycache__" in rel.parts or f.is_dir():
                continue
            out.append({"path": rel.as_posix(), "size": f.stat().st_size})
        return out[:1000]

    def read(self, rel):
        p = self._path(rel)
        if not p.is_file():
            raise ConsoleError("no such file")
        return p.read_text(encoding="utf-8", errors="replace")[:FILE_LIMIT]

    def patch(self, action_id):
        a = self.actions.get(action_id)
        if not a or not a["snapshot"]:
            raise ConsoleError("this step has no snapshot")
        return self._locked(self.engine.patch, a["snapshot"], a["after"])

