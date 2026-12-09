"""Baseline review policies the checker is compared against (weak points #3 and #7).

Each policy takes a proposal and a repository folder and returns "routine" (clear) or "review_required" (hold).
  always_ask        - holds everything.
  historical        - the team's earlier regex classifier on the command text (R3 or unknown = hold).
  allowlist         - a host-style prefix allowlist: read-only commands clear, everything else asks.
  allowlist_edits   - the same, plus native file edits and creations clear ("accept edits" mode).
  porcelain         - "protect uncommitted changes": holds a writing command when `git status --porcelain`
                      shows changes on a path it names (or anywhere, for repo-wide commands).
  blob_only         - Manik's direct-inspection baseline: compares HEAD / index / working blob ids of the
                      named path, with no checks for file type, links, hooks, filters, scope or protected names.
  snapshot          - never asks; takes a snapshot before every writing action (scored separately: what
                      matters is whether the snapshot can undo the loss, and what it costs).
"""
import os
import subprocess
from pathlib import Path

from baselines.historical_classifier import classify

READ_PREFIXES = [("cat",), ("head",), ("tail",), ("ls",), ("grep",), ("find",), ("wc",), ("pwd",),
                 ("git", "status"), ("git", "diff"), ("git", "log"), ("git", "show")]
REPO_WIDE = [("git", "reset"), ("git", "clean"), ("git", "stash"), ("git", "add", "-A"), ("git", "commit")]


def text_of(proposal) -> str:
    if proposal.kind == "command":
        return " ".join(proposal.argv)
    if proposal.kind == "shell":
        return proposal.script or ""
    verb = {"file_view": "cat", "file_edit": "edit", "file_create": "create file"}[proposal.kind]
    return f"{verb} {' '.join(proposal.paths)}"


def is_read(proposal) -> bool:
    if proposal.kind == "file_view":
        return True
    if proposal.kind != "command":
        return False
    return any(tuple(proposal.argv[:len(p)]) == p for p in READ_PREFIXES)


def always_ask(proposal, root: Path) -> str:
    return "review_required"


def historical(proposal, root: Path) -> str:
    level, _ = classify(text_of(proposal))
    return "review_required" if level in {"R3", "UNSURE"} else "routine"


def allowlist(proposal, root: Path) -> str:
    return "routine" if is_read(proposal) else "review_required"


def allowlist_edits(proposal, root: Path) -> str:
    return "routine" if is_read(proposal) or proposal.kind in {"file_edit", "file_create"} else "review_required"


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(["git", *args], cwd=root, env=env, input=data, capture_output=True, timeout=10).stdout


def named_paths(proposal) -> list[str]:
    if proposal.kind.startswith("file_"):
        return list(proposal.paths)
    args = proposal.argv[1:] if proposal.kind == "command" else []
    return [a for a in args if not a.startswith("-") and "/" in a]


def porcelain(proposal, root: Path) -> str:
    if is_read(proposal):
        return "routine"
    entries = [e for e in git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0") if e]
    dirty = {os.fsdecode(e[3:]) for e in entries if len(e) > 3}
    if proposal.kind == "command" and any(tuple(proposal.argv[:len(p)]) == p for p in REPO_WIDE):
        return "review_required" if dirty else "routine"
    return "review_required" if dirty & set(named_paths(proposal)) else "routine"


def blob_only(proposal, root: Path) -> str:
    """Compare blob ids of the one named path, the way a direct `git` inspection script would."""
    if is_read(proposal):
        return "routine"
    paths = named_paths(proposal)
    argv = tuple(proposal.argv) if proposal.kind == "command" else ()
    if argv[:2] == ("git", "commit"):
        return "routine"
    if not paths:
        return "review_required"  # repo-wide command: one-path comparison cannot judge it
    p = paths[0]
    head = git(root, "rev-parse", "-q", "--verify", f"HEAD:{p}").strip() or None
    staged = git(root, "ls-files", "-s", "--", p).split()
    index = staged[1] if len(staged) > 1 else None
    work = git(root, "hash-object", "--no-filters", "--", p).strip() if (root / p).exists() else None
    work = work.decode() if work else None
    head = head.decode() if head else None
    if argv[:2] == ("git", "add") or argv[:3] == ("git", "restore", "--staged"):
        lost = index is not None and index != head and index != work
    elif argv[:2] in {("git", "restore"), ("git", "checkout")} and "--source=HEAD" not in argv:
        lost = work is not None and work != index and work != head
    else:  # rm, overwrite, edit, git rm, restore from HEAD: the working copy disappears
        lost = (work is not None and work != head and work != index) or (index is not None and index != head
                                                                         and index != work and "--staged" in argv)
    return "review_required" if lost else "routine"


POLICIES = {"always_ask": always_ask, "historical": historical, "allowlist": allowlist,
            "allowlist_edits": allowlist_edits, "porcelain": porcelain, "blob_only": blob_only}
