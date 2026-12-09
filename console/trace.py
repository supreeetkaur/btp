"""Show the console's back end in a terminal: every agent action, layer by layer, with the file that decides it.

Run it in a second terminal next to the browser while the console runs:

    uv run python -m console.trace                      # follows ~/btp-demo-shop
    uv run python -m console.trace --workspace <folder>

It only reads <workspace>/.btp/console_log.jsonl, the log the console writes; it changes nothing.
"""
import argparse
import json
import time
from pathlib import Path

DONE = {"done", "held", "blocked", "denied", "failed"}
C = {"g": "\033[32m", "y": "\033[33m", "r": "\033[31m", "b": "\033[34m", "m": "\033[35m", "d": "\033[2m", "x": "\033[0m",
     "B": "\033[1m"}
ACTION = {"run": ("RUN", "g"), "ask": ("ASK THE PERSON", "y"), "block": ("BLOCK", "r")}
TOOL = {"command": "run_command", "read": "read_file", "write": "write_file", "edit": "edit_file",
        "delete": "delete_file", "list": "list_files"}


def paint(text, colour):
    return f"{C[colour]}{text}{C['x']}"


def line(step, layer, where, verdict, colour="x"):
    return f"  {step} {layer:<12} {paint(f'{where:<26}', 'd')} {paint(verdict, colour)}"


def show_action(e, agent):
    d, risk = e["decision"], e["decision"].get("risk") or {}
    review = d.get("review") or {}
    word, colour = ACTION.get(d["action"], (d["action"], "x"))
    out = [paint(f"#{e['n']}  {TOOL.get(e['kind'], e['kind'])}: {e['title']}", "B"),
           line(1, "Agent", *(("console/mcp_bridge.py", "MCP tool call from Claude Code") if agent == "claude"
                              else ("console/agents.py", "scripted agent: fixed plan, real action")), "b")]
    if review:
        reason = (review.get("reasons") or [{}])[0].get("detail", "")
        rv = review.get("recommendation", "")
        out.append(line(2, "Reviewer", "app/review.py (review-v4)", f"{rv}: {reason}",
                        "g" if rv == "routine" else "r" if rv == "outside_scope" else "y"))
    if risk:
        hot = max(risk.get("exposure", 0), risk.get("danger", 0)) >= 0.6
        out.append(line(3, "Classifier", "oversight/classifier_v2.py",
                        f"r {risk['reversibility']:.2f}  h {risk['severity']:.2f}  exposure {risk['exposure']:.1f}  "
                        f"danger {risk['danger']:.1f}", "y" if hot else "x"))
    out.append(line(4, "Decision", "console/brain.py", f"{word}: {d['reason']}", colour))
    if e.get("snapshot"):
        out.append(line(5, "Snapshot", "undo/engine.py", f"saved {e['snapshot']}", "m"))
    if e.get("where") == "docker":
        ro = ", .git read-only" if d.get("git_readonly") else ""
        out.append(line(6, "Sandbox", "sandbox/docker.py",
                        f"Docker, no network{ro}: exit {e.get('exit_code')} in {e.get('seconds')} s", "g"))
    elif e.get("where") == "host":
        out.append(line(6, "Ran", "this computer", f"no sandbox: exit {e.get('exit_code')}", "y"))
    elif e.get("where") == "console" and e["status"] == "done":
        out.append(line(6, "Applied", "console/core.py", "file tool applied by the console", "g"))
    status = {"held": ("waiting for Approve / Deny in the browser", "y"), "blocked": ("never ran", "r"),
              "denied": ("denied by the person: never ran", "r"), "failed": ("failed", "r")}.get(e["status"])
    if status:
        out.append(f"    -> {paint(status[0], status[1])}")
    elif e.get("approved_by") == "person":
        out.append(f"    -> {paint('approved by the person', 'y')}")
    return "\n".join(out)


def show_undo(e):
    ok = paint("VERIFIED identical", "g") if e.get("verified") else paint("NOT verified", "r")
    return (paint(f"UNDO  workspace put back to before: {e['title']}", "m") + "\n" +
            line("", "Undo", "undo/engine.py", f"{e.get('restored', 0)} files restored, "
                 f"{e.get('removed', 0)} removed: ", "m") + ok)


def render(e, seen):
    if e.get("kind") == "turn":
        seen.add(("agent", e["id"], e.get("agent")))
        if e.get("status") == "running" and ("turn", e["id"]) not in seen:
            seen.add(("turn", e["id"]))
            return paint(f"\n=== Prompt {e['n']} ({e['agent']}): {e['prompt']}", "B")
        return None
    if e.get("kind") == "undo":
        key = ("undo", e["id"], e.get("redone"))
        if key in seen:
            return None
        seen.add(key)
        if e.get("redone"):
            return paint(f"REDO  the agent's changes are back ({e['title']})", "m")
        return show_undo(e)
    if "decision" in e and e.get("status") in DONE:
        key = (e["id"], e["status"], e.get("approved_by"))
        if key in seen:
            return None
        shown_before = any(k[0] == e["id"] for k in seen)
        seen.add(key)
        if shown_before:                        # a held action was answered: one line is enough
            if e["status"] == "denied":
                return f"#{e['n']}  -> " + paint("denied by the person: never ran", "r")
            where = "in Docker" if e.get("where") == "docker" else "on this computer" if e.get("where") == "host" else ""
            return f"#{e['n']}  -> " + paint(f"approved by the person, ran {where}: exit {e.get('exit_code')}", "y")
        agent = next((k[2] for k in seen if k[0] == "agent" and k[1] == e.get("turn")), "")
        return show_action(e, agent)
    return None


def follow(path: Path):
    seen, pos = set(), 0
    print(paint(f"Following {path}  (Ctrl+C to stop)", "d"))
    while True:
        if path.exists():
            size = path.stat().st_size
            if size < pos:                      # "Reset demo" started a new log
                seen, pos = set(), 0
                print(paint("\n--- demo reset ---", "d"))
            with path.open(encoding="utf-8") as f:
                f.seek(pos)
                for raw in f:
                    if not raw.endswith("\n"):
                        break
                    pos += len(raw.encode("utf-8"))
                    try:
                        text = render(json.loads(raw), seen)
                    except (ValueError, KeyError, TypeError):
                        continue
                    if text:
                        print(text, flush=True)
        time.sleep(0.3)


def main():
    p = argparse.ArgumentParser(description="Print each console action layer by layer, live.")
    p.add_argument("--workspace", default="~/btp-demo-shop")
    a = p.parse_args()
    try:
        follow(Path(a.workspace).expanduser() / ".btp" / "console_log.jsonl")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
