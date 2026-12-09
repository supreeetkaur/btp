"""MCP server: lets a coding agent run commands, but only through the guard and the Docker sandbox.

    uv run --locked --extra mcp python -m sandbox.mcp_server --workspace "$PWD" --scope app

Tools:
  sandbox_run(argv)    reviewed, snapshotted and run in Docker. A command the reviewer holds is NOT
                       run: the agent gets the reason back and must ask the person, who can run it
                       with `python -m sandbox run --yes ...`. The agent cannot approve itself.
  list_snapshots()     snapshots the person can undo to (`python -m sandbox undo ...`).

Undo is left to the person on purpose: an agent should not roll back a person's work.
For this to be a real boundary, switch off the agent's own shell tool, or it can go around the server.
"""
import argparse
from typing import Any

from sandbox.guard import Guard


def serve(guard: Guard) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError:
        raise SystemExit("Install the MCP extra with uv sync --extra mcp.") from None

    server = FastMCP("Docker Sandbox")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
    def sandbox_run(argv: list[str]) -> dict[str, Any]:
        """Run a command in the isolated work-folder sandbox (no network). Pass the command as tokens,
        for example ["git", "add", "--", "app/server.py"]. Held commands are not run; ask the person."""
        r = guard.run(argv, approve=False).to_dict()
        r["stdout"], r["stderr"] = r["stdout"][-8000:], r["stderr"][-4000:]
        if r["decision"] == "held":
            r["next_step"] = ("Ask the person. They can approve it with: python -m sandbox run --yes "
                              f"--workspace <folder> --scope <path> -- {r['command']}")
        return r

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def list_snapshots() -> list[dict[str, str]]:
        """Snapshots taken before sandboxed commands, newest first."""
        return [{"id": s["id"], "label": s.get("label", "")} for s in guard.undo.list()[:50]]

    server.run(transport="stdio")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", required=True)
    p.add_argument("--scope", required=True, action="append")
    a = p.parse_args()
    serve(Guard(a.workspace, a.scope))


if __name__ == "__main__":
    main()
