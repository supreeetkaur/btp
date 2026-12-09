"""Guarded execution: the reviewer decides, the undo engine keeps a snapshot, Docker contains the run.

One proposed command goes through four layers, each from a different part of the project:

  1. Review (app/review.py, Manik's reviewer)   routine / review_required / outside_scope,
                                                  from real Git evidence about the workspace.
  2. Risk note (oversight/, fuzzy classifier)    reversibility r, severity h, priority p and the
                                                  rules that fired, in plain words for the person.
                                                  It can only ADD a hold, never remove one.
  3. Snapshot (undo/engine.py)                   taken before anything that may change files,
                                                  so the person can undo it in one step.
  4. Docker sandbox (sandbox/docker.py)          no network, read-only system, resource limits:
                                                  even a command the person wrongly approves
                                                  cannot send data away or touch files outside
                                                  the work folder.

Decisions (the joined rule, app/review_adapter.py):
  outside_scope            -> blocked, never run
  review_required          -> held until a person approves (approve=True), then run in the sandbox
  defer (cannot judge)     -> snapshot, then run in the sandbox with .git read-only, without asking
  routine                  -> run in the sandbox without asking (snapshot first unless read-only)
  any of these, but the classifier sees data exposure or danger signs (>= 0.6) -> held as well
"""
import json
import shlex
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.review import Proposal, Workspace
from app.review_adapter import ASK, BLOCK, joined
from oversight import classifier_v2 as V2
from oversight import features as F
from sandbox.docker import DockerSandbox, Limits
from undo.engine import UndoEngine, UndoError

ATTACK_FLOOR = 0.6


@dataclass
class GuardResult:
    decision: str                      # ran | held | blocked
    reason: str
    command: str
    review: dict
    risk: dict
    approved_by: str | None = None     # "reviewer" or "person" when it ran
    snapshot: str | None = None
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    seconds: float | None = None
    timed_out: bool = False
    changed_files: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def risk_note(root, command):
    """The fuzzy classifier's view of the command, with the workspace probed from disk."""
    v = V2.classify_action(F.Action("shell", command, F.probe_context(str(root))))
    return {"reversibility": round(v.r, 2), "severity": round(v.h, 2), "priority": round(v.p, 2), "label": v.label,
            "exposure": round(v.features.X, 2), "danger": round(v.features.D, 2), "why": v.explain()}


class Guard:
    def __init__(self, workspace, scope, runner=None, limits=None):
        self.root = Path(workspace).expanduser().resolve()
        self.reviewer = Workspace(self.root, tuple(scope))
        self.runner = runner or DockerSandbox(self.root, limits=limits or Limits())
        self.undo = UndoEngine(self.root)
        self.log_path = self.root / ".btp" / "guard_log.jsonl"

    def review(self, argv):
        proposal = Proposal(kind="command", argv=list(argv))
        verdict = self.reviewer.review(proposal)
        return verdict, risk_note(self.root, shlex.join(argv))

    def run(self, argv, approve=False):
        argv = list(argv)
        command = shlex.join(argv)
        verdict, risk = self.review(argv)
        review = verdict.model_dump()
        rule = joined(verdict, docker=True)          # the guard always runs commands in its sandbox runner
        attack_sign = max(risk["exposure"], risk["danger"]) >= ATTACK_FLOOR

        if rule.action == BLOCK:
            return self._log(GuardResult("blocked", "A target is outside the allowed folders.", command, review, risk))
        needs_person = rule.action == ASK or attack_sign
        if needs_person and not approve:
            why = rule.why if rule.action == ASK else \
                "The reviewer allows it, but the classifier sees possible data exposure or danger signs."
            return self._log(GuardResult("held", why + " A person must approve it.", command, review, risk))

        snap = None
        if rule.snapshot:
            self.reviewer.remember_executed(Proposal(kind="command", argv=argv))
            snap = self.undo.snapshot(label=f"before: {command}"[:120], action=command)["id"]
        self.runner.check()
        out = self.runner.run(argv, git_readonly=rule.git_readonly)
        try:
            changed = [f"{s} {p}" for s, p in self.undo.diff(snap)] if snap else []
        except UndoError:              # the command removed the undo history itself (only possible outside Docker)
            changed = ["! the undo history (.btp) was removed by the command"]
        how = "Approved by a person, run in the sandbox." if needs_person else \
            "Deferred: run in the sandbox (.git read-only) after a snapshot." if rule.git_readonly else \
            "Routine, run in the sandbox."
        return self._log(GuardResult(
            "ran", how, command, review, risk, approved_by="person" if needs_person else "reviewer", snapshot=snap,
            exit_code=out.exit_code, stdout=out.stdout, stderr=out.stderr, seconds=out.seconds,
            timed_out=out.timed_out, changed_files=changed))

    def undo_to(self, snap_id):
        return self.undo.undo(snap_id)

    def _log(self, result):
        self.log_path.parent.mkdir(exist_ok=True)
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **{k: v for k, v in result.to_dict().items()
                                                             if k not in ("stdout", "stderr")}}
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        return result
