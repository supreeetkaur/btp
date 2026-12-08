#!/usr/bin/env python3
"""LIVE GATE: makes a real Claude Code agent follow our rule.

Claude Code calls this before every tool call (PreToolUse hook). Two brains (config/live.yaml):
  * v1 (mid-sem): the rule classifier (midsem_prototype/classifier.py, unchanged) gives a level;
                  levels in ask_levels -> "ask", the rest -> "allow".
  * v2 (final):   oversight/brain.py: fuzzy classifier (C1) + permanent-harm vs. attention rule with
                  fatigue (C2/C3) + optional random spot checks (C4). Before an action that changes
                  files inside a snapshot folder, the undo engine (C5) takes a snapshot, so the
                  person can undo it with one click on the /live page.
Mode A ("ask-first") asks about everything, like agents do today.

  "allow" -> it runs at once, no question, and is written to the activity log
  "ask"   -> Claude Code stops and shows its normal Approve / Deny question

Install: run  bash tools/setup_live_demo.sh  (makes a safe practice project with this hook switched on).
Standard library only. A problem in this script never blocks the agent: it falls back to "ask".
"""
import json
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "midsem_prototype"))
sys.path.insert(0, str(REPO))
from classifier import classify  # noqa: E402

READ_ONLY = {"Read", "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite"}  # change nothing
FILE_EDITS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}                       # undone with git
STATE = REPO / "data/live/brain_state.json"


def settings():
    """Tiny reader for config/live.yaml (no PyYAML needed inside the hook)."""
    text = (REPO / "config/live.yaml").read_text(encoding="utf-8")

    def get(key, default=None):
        m = re.search(rf'^{key}:\s*(.+?)\s*(#.*)?$', text, re.M)
        return m.group(1) if m else default

    return {"mode": get("mode").strip('"'), "ask_levels": json.loads(get("ask_levels")),
            "log_file": get("log_file").strip('"'), "brain": (get("brain", '"v1"')).strip('"'),
            "spot_check_rate": float(get("spot_check_rate", "0")), "harm_weight": float(get("harm_weight", "20")),
            "agent_error_rate": float(get("agent_error_rate", "0.1")),
            "snapshot_roots": json.loads(get("snapshot_roots", "[]"))}


def level_of(tool, tool_input):
    if tool in READ_ONLY:
        return "R0", "read only, nothing to undo"
    if tool in FILE_EDITS:
        return "R1", "file change, can be restored from git"
    if tool == "Bash":
        return classify(tool_input.get("command", ""))
    return "UNSURE", f"unknown tool {tool}"


def in_roots(cwd, roots):
    if not cwd:
        return False
    here = Path(cwd).resolve()
    for r in roots:
        root = Path(os.path.expanduser(r)).resolve()
        if here == root or root in here.parents:
            return True
    return False


def questions_so_far(session, bump=False):
    """k = questions already asked in this agent session (drives the fatigue curve)."""
    try:
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except (OSError, ValueError):
        state = {}
    k = int(state.get(session, 0))
    if bump:
        state[session] = k + 1
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state), encoding="utf-8")
    return k


def brain_v2(cfg, tool, tool_input, cwd, session):
    from oversight import brain as B
    from oversight import features as F
    action = F.from_tool_call(tool, tool_input, cwd)
    bc = B.BrainConfig(lam=cfg["harm_weight"], p_wrong=cfg["agent_error_rate"], q_spot=cfg["spot_check_rate"])
    k = questions_so_far(session)
    d = B.decide(action, k=k, cfg=bc, cwd=cwd, can_snapshot=in_roots(cwd, cfg["snapshot_roots"]))
    snap = None
    if d.snapshot:
        from undo.engine import UndoEngine
        shown = tool_input.get("command") or tool_input.get("file_path") or ""
        snap = UndoEngine(cwd).snapshot(label=f"before {tool}", action=str(shown))["id"]
    if d.ask:
        questions_so_far(session, bump=True)
    v = d.verdict
    level = f"r={v.r:.2f} h={v.h:.2f} p={v.p:.2f}"
    return d.ask, level, d.reason, snap, {"k": k, "benefit": round(d.benefit, 3), "cost": round(d.cost, 3),
                                         "spot_check": d.spot_check}


def main():
    event = json.load(sys.stdin)
    tool, tool_input = event.get("tool_name", "?"), event.get("tool_input") or {}
    cwd, session = event.get("cwd") or os.getcwd(), event.get("session_id", "")[:8]
    snap, extra = None, {}
    try:
        cfg = settings()
        if cfg["mode"] == "A":
            level, reason = level_of(tool, tool_input)
            ask = True
        elif cfg["brain"] == "v2":
            ask, level, reason, snap, extra = brain_v2(cfg, tool, tool_input, cwd, session)
        else:
            level, reason = level_of(tool, tool_input)
            ask = level in cfg["ask_levels"]
    except Exception as err:  # be careful if anything goes wrong
        cfg = {"mode": "?", "brain": "?", "log_file": "data/live/live_log.jsonl"}
        level, reason, ask = "UNSURE", f"gate error: {err}", True
    decision = "ask" if ask else "allow"
    shown = tool_input.get("command") or tool_input.get("file_path") or tool_input.get("pattern") or ""
    log = REPO / cfg["log_file"]
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), "session": session, "mode": cfg["mode"], "brain": cfg.get("brain"),
                            "tool": tool, "action": str(shown)[:300], "level": level, "reason": reason,
                            "decision": decision, "snapshot": snap, "cwd": cwd if snap else None, **extra}) + "\n")
    if cfg["mode"] == "A":
        why = f"Ask-first mode: every action asks. ({level}: {reason})"
    elif ask:
        why = f"ASKING ({level}): {reason}"
    else:
        why = f"Ran without asking ({level}): {reason}." + (f" Undo: snapshot {snap} on the /live page." if snap else "")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": why}}))


if __name__ == "__main__":
    main()
