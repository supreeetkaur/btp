"""Start the Oversight Console.

    uv run --locked --extra mcp python -m console                 demo workspace in ~/btp-demo-shop
    uv run --locked --extra mcp python -m console --fresh         start the demo workspace again from scratch
    uv run --locked --extra mcp python -m console --workspace ~/some/practice-folder --scope src --scope tests

Then open http://127.0.0.1:8003. Docker Desktop should be running (python -m sandbox build, once);
without it, commands run on this computer with snapshots and undo only, and the page says so.
"""
import argparse
from pathlib import Path

import uvicorn

from console.demo_workspace import SCOPE, is_demo, make_demo
from console.server import create_app


def main():
    p = argparse.ArgumentParser(description="Oversight Console: a live agent behind our oversight layer")
    p.add_argument("--workspace", default="~/btp-demo-shop", help="folder the agent works in (default: demo shop)")
    p.add_argument("--scope", action="append", help="folder the agent may change (repeat); default for the demo: "
                                                    + ", ".join(SCOPE))
    p.add_argument("--fresh", action="store_true", help="re-create the demo workspace first")
    p.add_argument("--port", type=int, default=8003)
    p.add_argument("--no-docker", action="store_true", help="run commands on this computer (snapshot + undo only)")
    p.add_argument("--model", default=None, help="Claude model for the agent, e.g. sonnet (default: your default)")
    p.add_argument("--policy", default="undo-first", choices=["undo-first", "ask-first"])
    a = p.parse_args()

    root = Path(a.workspace).expanduser()
    if a.fresh or not root.exists() or (is_demo(root) and not any(root.iterdir())):
        print(f"Creating the demo workspace in {root}")
        make_demo(root)
    scope = a.scope or (list(SCOPE) if is_demo(root) else None)
    if not scope:
        p.error("for a folder that is not the demo workspace, name the folders the agent may change with --scope")

    url = f"http://127.0.0.1:{a.port}"
    app = create_app(root, scope, url, use_docker=not a.no_docker, model=a.model, policy=a.policy)
    c = app.state.box["console"]
    print(f"Workspace: {c.root}   (agent may change: {', '.join(scope)})")
    print(c.sandbox_note)
    print(f"Open {url} in a browser. Press Ctrl+C to stop.")
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
