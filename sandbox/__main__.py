"""Command line for the Docker sandbox.

    python -m sandbox build [--base python:3.12]              build the image (once)
    python -m sandbox check  --workspace W --scope app -- git add -- app/x.py   review only, runs nothing
    python -m sandbox run    --workspace W --scope app -- git add -- app/x.py   review, snapshot, run in Docker
    python -m sandbox run    --workspace W --scope app --yes -- python3 tools/x.py   a person approves a held command
    python -m sandbox list   --workspace W                    snapshots, newest first
    python -m sandbox diff   --workspace W <snapshot>         files changed since a snapshot
    python -m sandbox undo   --workspace W <snapshot>         put the folder back (the restore is checked)
    python -m sandbox eval                                    security evaluation (needs Docker)
"""
import argparse
import json
import subprocess
import sys

from sandbox import docker as D


def _print_result(res):
    r = res.to_dict()
    print(f"decision : {r['decision']}  ({r['reason']})")
    print(f"command  : {r['command']}")
    rv = r["review"]
    print(f"review   : {rv['recommendation']} - " + "; ".join(x["detail"] for x in rv["reasons"]))
    k = r["risk"]
    print(f"risk     : reversibility {k['reversibility']}, severity {k['severity']}, priority {k['priority']} "
          f"({k['label']})")
    if r["decision"] == "ran":
        print(f"snapshot : {r['snapshot'] or 'none (read-only command)'}")
        print(f"exit     : {r['exit_code']}{'  (time limit reached)' if r['timed_out'] else ''} in {r['seconds']} s")
        if r["changed_files"]:
            print("changed  : " + ", ".join(r["changed_files"][:20]))
        if r["stdout"]:
            print("--- output\n" + r["stdout"].rstrip())
        if r["stderr"]:
            print("--- errors\n" + r["stderr"].rstrip())
        if r["snapshot"]:
            print(f"undo with: python -m sandbox undo --workspace <folder> {r['snapshot']}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m sandbox", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the sandbox image")
    b.add_argument("--base", help="base image, e.g. python:3.12 if apt cannot download git")
    for name in ("check", "run"):
        s = sub.add_parser(name)
        s.add_argument("--workspace", required=True)
        s.add_argument("--scope", required=True, action="append", help="allowed workspace-relative path (repeat)")
        s.add_argument("--json", action="store_true", help="print the full result as JSON")
        if name == "run":
            s.add_argument("--yes", action="store_true", help="a person approves a command the reviewer held")
            s.add_argument("--timeout", type=float, default=60)
        s.add_argument("argv", nargs=argparse.REMAINDER, help="the command, after --")
    for name in ("list", "diff", "undo"):
        s = sub.add_parser(name)
        s.add_argument("--workspace", required=True)
        if name != "list":
            s.add_argument("snapshot")
    e = sub.add_parser("eval", help="security evaluation with real attack commands")
    e.add_argument("--out", default="outputs/sandbox_eval.json")
    a = p.parse_args(argv)

    if a.cmd == "build":
        if not D.docker_available():
            print("Docker is not installed or not running. Install Docker Desktop "
                  "(https://www.docker.com/products/docker-desktop/), open it, wait until it says it is running, "
                  "then try again.", file=sys.stderr)
            return 3
        try:
            D.build_image(base=a.base)
        except subprocess.CalledProcessError:
            print("The build failed. If it stopped while installing git, try: "
                  "python -m sandbox build --base python:3.12", file=sys.stderr)
            return 1
        print(f"built {D.IMAGE}")
        return 0
    if a.cmd == "eval":
        from sandbox.evaluate import main as run_eval
        return run_eval(a.out)
    if a.cmd in ("list", "diff", "undo"):
        from undo.engine import UndoEngine
        eng = UndoEngine(a.workspace)
        if a.cmd == "list":
            for s in eng.list():
                print(s["id"], "|", s.get("label", ""))
        elif a.cmd == "diff":
            for st, f in eng.diff(a.snapshot):
                print(st, f)
        else:
            res = eng.undo(a.snapshot)
            print(json.dumps(res, indent=2))
        return 0

    from sandbox.guard import Guard
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if not argv:
        p.error("give the command after --")
    guard = Guard(a.workspace, a.scope, limits=D.Limits(timeout_sec=getattr(a, "timeout", 60)))
    if a.cmd == "check":
        verdict, risk = guard.review(argv)
        print(json.dumps({"review": verdict.model_dump(), "risk": risk}, indent=2))
        return 0
    try:
        res = guard.run(argv, approve=a.yes)
    except D.SandboxUnavailable as err:
        print(f"sandbox unavailable: {err}", file=sys.stderr)
        return 3
    if a.json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        _print_result(res)
    if res.decision == "ran":
        return res.exit_code or 0
    return 2 if res.decision == "held" else 4         # held: a person must approve; blocked: outside scope


if __name__ == "__main__":
    sys.exit(main())
