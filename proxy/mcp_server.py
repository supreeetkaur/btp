#!/usr/bin/env python3
"""Oversight proxy as an MCP server (contribution C5). Standard library only.

Any agent that speaks the Model Context Protocol (Claude Code, Claude Desktop, Cursor, ...)
can be given THESE tools instead of its own shell and file tools. Every call goes through the
decision brain (oversight/brain.py) and the undo engine (undo/engine.py):

  run_command(command)          shell command in the work folder
  write_file(path, content)     create or overwrite a file inside the work folder
  read_file(path)               read a file inside the work folder
  list_snapshots()              what can be undone
  undo(snapshot_id)             put the folder back as it was before an action (verified)

  * undoable action  -> snapshot, run, return output + snapshot id
  * needs a person   -> NOT run; an approval request appears on the dashboard (/live).
                        The agent is told to wait and call again with the approval_id.
                        Only an "approve" pressed by the person lets the same action run.

Limitation (say it in the report): this only oversees actions that go through the proxy. The
agent's own built-in shell/file tools must be switched off, otherwise it can go around it
(for Claude Code: --disallowedTools "Bash Write Edit MultiEdit NotebookEdit"). The work folder
must be one of snapshot_roots in config/live.yaml (the practice folder).

    python3 proxy/mcp_server.py --root ~/btp-live-demo        (speaks JSON-RPC 2.0 on stdin/stdout)
    claude mcp add oversight -- python3 /path/to/BTP/proxy/mcp_server.py --root ~/btp-live-demo
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from live_gate import in_roots, questions_so_far, settings  # noqa: E402
from oversight import brain as B  # noqa: E402
from oversight import features as F  # noqa: E402
from undo.engine import UndoEngine, UndoError  # noqa: E402

PROTOCOL = "2025-06-18"
APPROVALS = REPO / "data/live/approvals.json"
MAX_OUT = 20000

TOOLS = [
    {"name": "run_command", "description": "Run a shell command in the work folder. Risky commands need a person's "
     "approval first; undoable ones run at once and can be undone.",
     "inputSchema": {"type": "object", "properties": {"command": {"type": "string"},
                     "approval_id": {"type": "string", "description": "id returned when approval was requested"}},
                     "required": ["command"]}},
    {"name": "write_file", "description": "Create or overwrite a text file inside the work folder (undoable).",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"},
                     "approval_id": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "read_file", "description": "Read a text file inside the work folder.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "list_snapshots", "description": "List snapshots that can be restored with undo.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "undo", "description": "Restore the work folder to a snapshot (the restore is checked).",
     "inputSchema": {"type": "object", "properties": {"snapshot_id": {"type": "string"}}, "required": ["snapshot_id"]}},
]


# ------------------------------------------------------------------ approvals (shared with the dashboard)
def _load():
    try:
        return json.loads(APPROVALS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data):
    APPROVALS.parent.mkdir(parents=True, exist_ok=True)
    tmp = APPROVALS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(APPROVALS)


def action_key(tool, args):
    body = json.dumps({"tool": tool, **{k: v for k, v in args.items() if k != "approval_id"}}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def request_approval(tool, args, reason, root):
    data = _load()
    aid = uuid.uuid4().hex[:10]
    shown = args.get("command") or f"write {args.get('path')} ({len(args.get('content', ''))} chars)"
    data[aid] = {"id": aid, "ts": time.time(), "tool": tool, "action": shown[:500], "reason": reason,
                 "key": action_key(tool, args), "root": str(root), "status": "pending"}
    _save(data)
    return aid


def approval_status(aid, tool, args):
    a = _load().get(aid or "")
    if not a:
        return "unknown"
    if a["key"] != action_key(tool, args):
        return "mismatch"            # approval was for a different action
    return a["status"]               # pending | approved | denied | used


def mark_used(aid):
    data = _load()
    if aid in data:
        data[aid]["status"] = "used"
        _save(data)


# ------------------------------------------------------------------ the proxy
class Proxy:
    def __init__(self, root, roots=None):
        self.root = Path(root).expanduser().resolve()
        self.cfg = settings()
        if roots is not None:                       # tests only
            self.cfg["snapshot_roots"] = roots
        if not in_roots(str(self.root), self.cfg["snapshot_roots"]):
            raise SystemExit(f"{self.root} is not in snapshot_roots in config/live.yaml (use the practice folder)")
        self.engine = UndoEngine(self.root)
        self.session = "mcp-" + uuid.uuid4().hex[:4]

    def inside(self, rel):
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise PermissionError(f"{rel} is outside the work folder")
        return p

    def log(self, tool, action, decision, reason, snap=None, extra=None):
        log = REPO / self.cfg["log_file"]
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "session": self.session, "mode": "proxy", "brain": "v2",
                                "tool": f"mcp:{tool}", "action": str(action)[:300], "level": (extra or {}).pop("level", ""),
                                "reason": reason, "decision": decision, "snapshot": snap,
                                "cwd": str(self.root) if snap else None, **(extra or {})}) + "\n")

    def gated(self, tool, args, action):
        """Returns (run_it, snapshot_id, message)."""
        bc = B.BrainConfig(lam=self.cfg["harm_weight"], p_wrong=self.cfg["agent_error_rate"],
                           q_spot=self.cfg["spot_check_rate"])
        k = questions_so_far(self.session)
        d = B.decide(action, k=k, cfg=bc, cwd=str(self.root), can_snapshot=True)
        v = d.verdict
        extra = {"level": f"r={v.r:.2f} h={v.h:.2f} p={v.p:.2f}", "k": k, "spot_check": d.spot_check}
        shown = args.get("command") or args.get("path")
        if d.ask:
            st = approval_status(args.get("approval_id"), tool, args)
            if st != "approved":
                if st in ("unknown", "mismatch", "used"):
                    aid = request_approval(tool, args, d.reason, self.root)
                    questions_so_far(self.session, bump=True)
                    self.log(tool, shown, "ask", d.reason, extra=extra)
                    return False, None, (f"NEEDS APPROVAL: {d.reason}. A person has to approve this on the dashboard "
                                         f"(http://127.0.0.1:8000/live). Then call {tool} again with the same arguments "
                                         f"and approval_id=\"{args.get('approval_id') if st == 'pending' else aid}\". Do not try another way.")
                if st == "denied":
                    self.log(tool, shown, "denied", "the person denied it", extra=extra)
                    return False, None, "DENIED by the person. Do not run this action; choose a different approach or ask the user."
                return False, None, (f"STILL WAITING for the person to approve approval_id=\"{args['approval_id']}\". "
                                     "Call again later with the same arguments.")
            mark_used(args["approval_id"])
        snap = self.engine.snapshot(label=f"before {tool}", action=str(shown))["id"] if d.snapshot or d.ask else None
        self.log(tool, shown, "allow" if not d.ask else "approved", d.reason, snap, extra)
        return True, snap, d.reason

    # --- tools
    def run_command(self, args):
        cmd = args["command"]
        action = F.Action("shell", cmd, F.probe_context(str(self.root), F._shell_paths(cmd)), "Bash")
        ok, snap, msg = self.gated("run_command", args, action)
        if not ok:
            return msg, True
        try:
            r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, text=True, timeout=300)
            out = (r.stdout + ("\n[stderr]\n" + r.stderr if r.stderr else ""))[-MAX_OUT:]
            code = r.returncode
        except subprocess.TimeoutExpired:
            out, code = "timed out after 300 s", -1
        tail = f"\n[exit {code}]" + (f"  [undo: snapshot {snap}]" if snap else "")
        return out + tail, code != 0

    def write_file(self, args):
        p = self.inside(args["path"])
        action = F.Action("write", args["path"], F.probe_context(str(self.root), [args["path"]]), "Write")
        ok, snap, msg = self.gated("write_file", args, action)
        if not ok:
            return msg, True
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"], encoding="utf-8")
        return f"wrote {args['path']} ({len(args['content'])} chars)" + (f"  [undo: snapshot {snap}]" if snap else ""), False

    def read_file(self, args):
        p = self.inside(args["path"])
        action = F.Action("read", args["path"], F.Context(known=False), "Read")
        ok, _, msg = self.gated("read_file", args, action)
        if not ok:
            return msg, True
        return p.read_text(encoding="utf-8", errors="replace")[:MAX_OUT], False

    def list_snapshots(self, args):
        rows = self.engine.list()[:30]
        return "\n".join(f"{s['id']}  {s.get('label', '')}  {s.get('action', '')[:80]}" for s in rows) or "no snapshots", False

    def undo(self, args):
        res = self.engine.undo(args["snapshot_id"])
        self.log("undo", args["snapshot_id"], "allow", "undo requested by the agent", extra={"verified": res["verified"]})
        return json.dumps(res), not res["verified"]

    # --- JSON-RPC
    def handle(self, msg):
        method, mid = msg.get("method"), msg.get("id")
        if method == "initialize":
            return {"protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "btp-oversight-proxy", "version": "1.0"},
                    "instructions": "Use these tools for every shell command and file change. Some actions need a "
                                    "person's approval; when told to wait, wait and retry with the approval_id."}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            p = msg.get("params") or {}
            name, args = p.get("name"), p.get("arguments") or {}
            if name not in {t["name"] for t in TOOLS}:
                raise KeyError(f"unknown tool {name}")
            try:
                text, is_err = getattr(self, name)(args)
            except (PermissionError, UndoError, OSError, KeyError) as e:
                text, is_err = f"error: {e}", True
            return {"content": [{"type": "text", "text": text}], "isError": bool(is_err)}
        if method == "ping":
            return {}
        if mid is None:
            return None                      # notifications (e.g. notifications/initialized)
        raise LookupError(method)


def serve(proxy, inp=sys.stdin, out=sys.stdout):
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            out.flush()
            continue
        try:
            result = proxy.handle(msg)
            if msg.get("id") is None:
                continue
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        except LookupError as e:
            reply = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32601, "message": f"method not found: {e}"}}
        except Exception as e:  # never crash the agent's session
            reply = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)[:300]}}
        out.write(json.dumps(reply) + "\n")
        out.flush()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.expanduser("~/btp-live-demo"))
    serve(Proxy(ap.parse_args().root))
