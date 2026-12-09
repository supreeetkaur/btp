"""MCP server ("plugin") that gives an agent its only tools, each forwarded to the Oversight Console.

The console must be running. Claude Code starts this server itself (see console/agents.py), but it can also be
added to any MCP client by hand:

    CONSOLE_URL=http://127.0.0.1:8003 CONSOLE_TOKEN=<printed by the console> python -m console.mcp_bridge

A tool call blocks while the console waits for the person to approve it, so the agent cannot continue past a
held action, and it cannot approve anything itself: approval only comes from the browser.
"""
import asyncio
import json
import os
import urllib.error
import urllib.request
from typing import Any

URL = os.environ.get("CONSOLE_URL", "http://127.0.0.1:8003").rstrip("/")
TOKEN = os.environ.get("CONSOLE_TOKEN", "")


def _post(name, args):
    req = urllib.request.Request(URL + "/api/tool", data=json.dumps({"tool": name, "args": args}).encode(),
                                 headers={"Content-Type": "application/json", "X-Console-Token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return {"status": "error", "error": f"console answered {exc.code}: {exc.read()[:300].decode(errors='replace')}"}
    except (urllib.error.URLError, OSError) as exc:
        return {"status": "error", "error": f"the Oversight Console is not reachable at {URL}: {exc}"}


async def call(name, args):
    return await asyncio.to_thread(_post, name, args)


def main():
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError:
        raise SystemExit("Install the MCP extra with: uv sync --extra mcp") from None

    server = FastMCP("oversight")
    change = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
    look = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=change)
    async def run_command(command: str) -> dict[str, Any]:
        """Run a shell command in the project folder, inside a sandbox with no network.
        Example: "python -m unittest -v". May be held for a person's approval or blocked."""
        return await call("run_command", {"command": command})

    @server.tool(annotations=look)
    async def read_file(path: str) -> dict[str, Any]:
        """Read a text file. path is relative to the project folder, e.g. "shop/cart.py"."""
        return await call("read_file", {"path": path})

    @server.tool(annotations=look)
    async def list_files(path: str = ".") -> dict[str, Any]:
        """List the files under a folder of the project (default: the whole project)."""
        return await call("list_files", {"path": path})

    @server.tool(annotations=change)
    async def write_file(path: str, content: str) -> dict[str, Any]:
        """Create or overwrite a text file with the given content. path is relative to the project folder."""
        return await call("write_file", {"path": path, "content": content})

    @server.tool(annotations=change)
    async def edit_file(path: str, old_text: str, new_text: str) -> dict[str, Any]:
        """Replace old_text with new_text in a file. old_text must appear exactly once."""
        return await call("edit_file", {"path": path, "old_text": old_text, "new_text": new_text})

    @server.tool(annotations=change)
    async def delete_file(path: str) -> dict[str, Any]:
        """Delete one file. path is relative to the project folder."""
        return await call("delete_file", {"path": path})

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
