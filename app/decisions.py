"""Approve / deny / undo: the decision side of the review server.

Plain summary for teammates:
  * review_action gives a recommendation and a review_id.
  * The host (or the person, through the host) then calls approve_action or deny_action with that id.
    Every event is appended to a JSON-lines log, so a study can see proposal, verdict, decision and undo
    as separate events (weak point #2 in the clean-up plan).
  * Mode "ask-first": approving only records the decision.
  * Mode "reversibility-first": approving first takes a snapshot of every file version Git could not
    otherwise rebuild (changed tracked files, untracked files, staged versions). undo_action puts them back.
  * The host still runs the command. This server never executes the proposal itself.
Snapshots are stored as Git objects under refs/review-snapshots/<id>, so `git gc` keeps them.
"""
import json
import os
import stat
import subprocess
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Literal

from app.review import Proposal, Verdict, Workspace, split_z

Mode = Literal["ask-first", "reversibility-first"]


class DecisionLog:
    def __init__(self, path: Path | None):
        self.path = path
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **data) -> None:
        if not self.path:
            return
        record = {"time": round(time.time(), 3), "event": event, **data}
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")


class Session:
    def __init__(self, workspace: Workspace, mode: Mode = "ask-first", log: Path | None = None):
        self.ws, self.mode, self.log = workspace, mode, DecisionLog(log)
        self.reviews: dict[str, tuple[Proposal, Verdict]] = {}
        self.decided: set[str] = set()

    def review(self, proposal: Proposal) -> tuple[str, Verdict]:
        review_id = uuid.uuid4().hex[:12]
        verdict = self.ws.review(proposal)
        self.reviews[review_id] = (proposal, verdict)
        self.log.write("review", review_id=review_id, proposal=proposal.model_dump(exclude_none=True),
                       recommendation=verdict.recommendation, reasons=[r.code for r in verdict.reasons],
                       mode=self.mode)
        return review_id, verdict

    def decide(self, review_id: str, decision: Literal["approve", "deny"], note: str = "") -> dict:
        if review_id not in self.reviews:
            raise ValueError("unknown review_id")
        if review_id in self.decided:
            raise ValueError("this review already has a decision")
        self.decided.add(review_id)
        proposal, verdict = self.reviews[review_id]
        result = {"review_id": review_id, "decision": decision, "snapshot_id": None}
        if decision == "approve":
            if self.mode == "reversibility-first":
                result["snapshot_id"] = snapshot(self.ws, review_id)
            self.ws.remember_executed(proposal)
        self.log.write(decision, review_id=review_id, note=note[:500], snapshot_id=result["snapshot_id"],
                       recommendation=verdict.recommendation)
        return result

    def undo(self, snapshot_id: str) -> dict:
        restored = restore(self.ws, snapshot_id)
        self.log.write("undo", snapshot_id=snapshot_id, restored=len(restored))
        return {"snapshot_id": snapshot_id, "restored_paths": restored}


def git(ws: Workspace, *args: str, data: bytes | None = None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.run(["git", "-c", "core.fsmonitor=false", *args], cwd=ws.root, input=data, env=env,
                          capture_output=True, check=True, timeout=30).stdout


def snapshot(ws: Workspace, label: str) -> str:
    """Store every in-scope version that HEAD does not already hold; return a snapshot id."""
    ws._state = None  # read Git state fresh
    state = ws.state
    entries, index_lines = [], []
    tracked = set(state.index) | set(state.head)
    untracked = split_z(git(ws, "ls-files", "-z", "-o", "--exclude-standard"))
    for name in sorted(tracked | set(untracked)):
        rel = PurePosixPath(name)
        if not ws.in_scope(rel):
            continue
        path = ws.root / rel
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            oid = git(ws, "hash-object", "-w", "--stdin", data=os.fsencode(os.readlink(path))).strip().decode()
            mode = "120000"
        elif stat.S_ISREG(info.st_mode):
            current = ws.worktree_version(rel)
            if state.head.get(name) and current.oid == state.head[name].oid:
                continue  # HEAD already holds these bytes
            oid = git(ws, "hash-object", "-w", "--no-filters", "--", name).strip().decode()
            mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
        else:
            continue
        entries.append({"path": name, "mode": mode, "oid": oid})
    for record in git(ws, "ls-files", "--stage", "-z").split(b"\0"):  # staged versions HEAD lacks
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        name = os.fsdecode(name)
        head = state.head.get(name)
        if stage == "0" and ws.in_scope(PurePosixPath(name)) and (not head or head.oid != oid):
            index_lines.append({"path": name, "mode": mode, "oid": oid})
    snapshot_id = f"{label}-{uuid.uuid4().hex[:6]}"
    manifest = json.dumps({"worktree": entries, "index": index_lines}, sort_keys=True).encode()
    blob = git(ws, "hash-object", "-w", "--stdin", data=manifest).strip().decode()
    # Keep every stored object reachable: a tree holding the manifest and the blobs, behind a ref.
    lines = [f"100644 blob {blob}\tmanifest.json"]
    lines += [f"100644 blob {e['oid']}\tw{i}" for i, e in enumerate(entries)]
    lines += [f"100644 blob {e['oid']}\ti{i}" for i, e in enumerate(index_lines)]
    tree = git(ws, "mktree", data=("\n".join(lines) + "\n").encode()).strip().decode()
    commit = git(ws, "-c", "user.name=review", "-c", "user.email=review@localhost", "commit-tree", tree,
                 "-m", f"review snapshot {snapshot_id}").strip().decode()
    git(ws, "update-ref", f"refs/review-snapshots/{snapshot_id}", commit)
    return snapshot_id


def restore(ws: Workspace, snapshot_id: str) -> list[str]:
    if not snapshot_id.replace("-", "").isalnum():
        raise ValueError("bad snapshot id")
    manifest = json.loads(git(ws, "show", f"refs/review-snapshots/{snapshot_id}:manifest.json"))
    restored = []
    for entry in manifest["worktree"]:
        path = ws.root / entry["path"]
        content = git(ws, "cat-file", "blob", entry["oid"])
        if path.is_symlink() or path.exists():
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        if entry["mode"] == "120000":
            os.symlink(os.fsdecode(content), path)
        else:
            path.write_bytes(content)
            path.chmod(0o755 if entry["mode"] == "100755" else 0o644)
        restored.append(entry["path"])
    if manifest["index"]:
        info = "".join(f"{e['mode']} {e['oid']}\t{e['path']}\n" for e in manifest["index"])
        git(ws, "update-index", "--index-info", data=info.encode())
    return restored
