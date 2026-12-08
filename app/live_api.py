"""Live gate dashboard API: reads the log written by tools/live_gate.py while a real agent works,
and lets the person undo an action from its snapshot (undo engine, contribution C5).

Safety: the folder to restore is looked up in the gate's own log (never taken from the browser),
and it must be inside one of the snapshot_roots in config/live.yaml (the practice folder).
"""
import json
import os
import time
from pathlib import Path

import yaml
from fastapi import HTTPException
from pydantic import BaseModel

from app.config import path

LOG = "data/live/live_log.jsonl"


class UndoRequest(BaseModel):
    snapshot: str


class ApprovalRequest(BaseModel):
    id: str
    allow: bool


APPROVALS = "data/live/approvals.json"


def _approvals():
    f = path(APPROVALS)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except ValueError:
        return {}


def _rows():
    f = path(LOG)
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()] if f.exists() else []


def _roots():
    cfg = yaml.safe_load(path("config/live.yaml").read_text(encoding="utf-8")) or {}
    return [Path(os.path.expanduser(r)).resolve() for r in cfg.get("snapshot_roots", [])]


def _folder_of(snap_id):
    row = next((r for r in reversed(_rows()) if r.get("snapshot") == snap_id and r.get("cwd")), None)
    if row is None:
        raise HTTPException(404, "unknown snapshot")
    folder = Path(row["cwd"]).resolve()
    if not any(folder == r or r in folder.parents for r in _roots()):
        raise HTTPException(403, "folder is not a snapshot folder in config/live.yaml")
    return folder


def mount(app, cfg, store):
    @app.get("/api/live")
    def live():
        rows = _rows()
        undone = {r["snapshot"] for r in rows if r.get("event") == "undo"}
        actions = [r for r in rows if r.get("event") != "undo"]
        for r in actions:
            r["undone"] = r.get("snapshot") in undone
        asked = sum(r.get("decision") == "ask" for r in actions)
        return {"rows": actions[-300:],
                "stats": {"actions": len(actions), "asked": asked, "auto": len(actions) - asked,
                          "snapshots": sum(bool(r.get("snapshot")) for r in actions), "undos": len(undone),
                          "spot_checks": sum(bool(r.get("spot_check")) for r in actions)}}

    @app.get("/api/live/approvals")
    def approvals():
        """Actions the MCP proxy is holding until the person decides."""
        pending = [a for a in _approvals().values() if a.get("status") == "pending"]
        return {"pending": sorted(pending, key=lambda a: a["ts"])}

    @app.post("/api/live/approve")
    def approve(req: ApprovalRequest):
        data = _approvals()
        a = data.get(req.id)
        if not a or a.get("status") != "pending":
            raise HTTPException(404, "no pending request with this id")
        a["status"] = "approved" if req.allow else "denied"
        a["decided_ts"] = time.time()
        f = path(APPROVALS)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(f)
        return {"id": req.id, "status": a["status"]}

    @app.get("/api/live/diff/{snap_id}")
    def diff(snap_id: str):
        from undo.engine import UndoEngine, UndoError
        try:
            return {"changes": [{"status": s, "file": f} for s, f in UndoEngine(_folder_of(snap_id)).diff(snap_id)]}
        except UndoError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/live/undo")
    def undo(req: UndoRequest):
        from undo.engine import UndoEngine, UndoError
        folder = _folder_of(req.snapshot)
        try:
            res = UndoEngine(folder).undo(req.snapshot)
        except UndoError as e:
            raise HTTPException(400, str(e)) from None
        with open(path(LOG), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "event": "undo", "snapshot": req.snapshot,
                                "verified": res["verified"], "redo_snapshot": res["redo_id"]}) + "\n")
        return res
