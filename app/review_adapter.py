"""Glue between review-v4 (app/review.py, frozen) and the parts that act on its verdicts: the Oversight
Console (console/brain.py) and the Docker guard (sandbox/guard.py).

review-v4's rules are not changed here. This module only
  * builds review-v4 proposals from what an agent asks for (a shell string, or a file tool call),
  * names the reason codes that mean "read only" (v3 used other names: verified_local_read -> local_read),
  * provides relative_path(), which review-v3 exported and review-v4 does not,
  * turns a verdict into the joined decision (report §3):

      outside_scope              -> block
      review_required            -> ask the person
      defer  (no basis to judge) -> with Docker: snapshot, then run in the sandbox without asking, with .git
                                    mounted read-only (the snapshot does not cover .git);
                                    without Docker: ask the person
      routine / note             -> run; read-only codes need no snapshot, anything else gets one first
"""
import posixpath
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.review import Proposal, Verdict, Workspace, protected  # noqa: F401  (re-exported for callers)

READ_ONLY_CODES = {"local_read", "local_inspection", "no_effect", "git_refuses"}
INDEX_ONLY_CODES = {"verified_stage", "verified_unstage"}      # change only the staging area, nothing is lost
V3_TO_V4 = {"verified_local_read": "local_read"}               # codes renamed between review-v3 and review-v4

BLOCK, ASK, RUN = "block", "ask", "run"


def relative_path(value: str) -> PurePosixPath:
    """A normalized workspace-relative path, or ValueError (same contract as review-v3's helper)."""
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(c in value for c in "\\:\0\r\n"):
        raise ValueError("use a normalized workspace-relative path")
    return PurePosixPath(value)


def code_of(verdict: Verdict) -> str:
    code = verdict.reasons[0].code if verdict.reasons else ""
    return V3_TO_V4.get(code, code)


def all_codes(verdict: Verdict) -> set[str]:
    """Every reason code, so a compound command (`git add -A && git commit`) is judged by all its parts."""
    return {V3_TO_V4.get(r.code, r.code) for r in verdict.reasons}


def shell_proposal(command: str) -> Proposal:
    return Proposal(kind="shell", script=command)


def file_proposal(op: str, path: str) -> Proposal:
    """op: read | list | write | edit | delete  (the console's file tools)."""
    path = posixpath.normpath(path or ".")
    if op in {"read", "list"}:
        return Proposal(kind="file_view", paths=[path])
    if op == "edit":
        return Proposal(kind="file_edit", paths=[path])
    if op == "write":
        return Proposal(kind="file_create", paths=[path])
    if op == "delete":
        return Proposal(kind="shell", script="rm -- " + shlex.quote(path))
    raise ValueError(f"unknown file operation {op}")


@dataclass
class Joined:
    action: str            # block | ask | run
    snapshot: bool         # take a snapshot before running
    read_only: bool
    git_readonly: bool     # run in the sandbox with .git mounted read-only (deferred commands)
    why: str


def joined(verdict: Verdict, docker: bool) -> Joined:
    rec = verdict.recommendation
    detail = verdict.reasons[0].detail if verdict.reasons else ""
    if rec == "outside_scope":
        return Joined(BLOCK, False, False, False, detail)
    if rec == "review_required":
        return Joined(ASK, True, False, False, detail)
    if rec == "defer":
        if docker:
            return Joined(RUN, True, False, True,
                          "The checker cannot judge this program, so it runs in the sandbox (no network, .git "
                          "read-only) after a snapshot, instead of asking.")
        return Joined(ASK, True, False, False, detail + " Without the Docker sandbox, a person decides.")
    if verdict.reasons and all_codes(verdict) <= READ_ONLY_CODES:
        return Joined(RUN, False, True, False, detail)
    return Joined(RUN, True, False, False, detail)
