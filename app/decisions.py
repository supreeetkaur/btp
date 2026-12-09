"""Approve / deny / undo: the decision side of the review server.

Plain summary for teammates:
  * review_action gives a recommendation and a review_id.
  * The host (or the person, through the host) then calls approve_action or deny_action with that id.
    Every event is appended to a JSON-lines log, so a study can see proposal, verdict, decision and undo
    as separate events (weak point #2 in the clean-up plan).
  * Mode "ask-first": approving only records the decision.
  * Mode "reversibility-first": approving first takes a snapshot with the project's undo engine
    (undo/engine.py): every file in the folder plus the staging area (Git index), kept in a separate shadow
    repository under .btp/, never in the project's own history. undo_action puts the folder and the
    staging area back and checks the result.
  * The host still runs the command. This server never executes the proposal itself.
(v2 kept its own Git-object snapshots under refs/review-snapshots/; v3 uses the one undo engine instead.)
"""
import json
import time
import uuid
from pathlib import Path
from typing import Literal

from app.review import Proposal, Verdict, Workspace
from undo.engine import UndoEngine, UndoError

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
        self._engine = None

    @property
    def engine(self) -> UndoEngine:
        if self._engine is None:                 # created on first use: ask-first mode never writes .btp/
            keep_out = []
            if self.log.path and self.log.path.resolve().is_relative_to(self.ws.root):
                keep_out.append(self.log.path.resolve().relative_to(self.ws.root).as_posix())  # never undo the log
            self._engine = UndoEngine(self.ws.root, keep_out=keep_out)
        return self._engine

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
                result["snapshot_id"] = self.engine.snapshot(label=f"review {review_id}",
                                                             action=proposal.model_dump_json(exclude_none=True))["id"]
            self.ws.remember_executed(proposal)
        self.log.write(decision, review_id=review_id, note=note[:500], snapshot_id=result["snapshot_id"],
                       recommendation=verdict.recommendation)
        return result

    def undo(self, snapshot_id: str) -> dict:
        try:
            changed = [path for _status, path in self.engine.diff(snapshot_id)]
            result = self.engine.undo(snapshot_id)
        except UndoError as err:
            raise ValueError(str(err)) from None
        self.ws._state = None                    # Git state changed under the reviewer
        self.log.write("undo", snapshot_id=snapshot_id, restored=len(changed), verified=result["verified"],
                       redo_id=result["redo_id"])
        return {"snapshot_id": snapshot_id, "restored_paths": changed, "verified": result["verified"],
                "redo_id": result["redo_id"]}
