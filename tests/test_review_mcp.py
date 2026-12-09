"""The MCP server exposes review, approve, deny and undo, and agrees with the CLI."""
import json
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from analysis.review_index_workflow import make_index_fixture


@unittest.skipUnless(find_spec("mcp"), "Install the MCP extra to verify stdio")
class McpTests(unittest.IsolatedAsyncioTestCase):
    async def test_review_approve_undo_over_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        root = str(Path(__file__).resolve().parents[1])
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)
        make_index_fixture(work)
        log = work / "decisions.jsonl"
        args = ["--workspace", temporary.name, "--scope", "src"]
        proposal = {"kind": "command", "argv": ["git", "add", "--", "src/working.txt"]}
        cli = subprocess.run([sys.executable, "-m", "app.review_cli", "review", *args],
                             input=json.dumps(proposal), text=True, capture_output=True, check=True, cwd=root)
        params = StdioServerParameters(command=sys.executable, cwd=root, args=[
            "-m", "app.review_cli", "mcp", *args, "--mode", "reversibility-first", "--log", str(log)])
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            listing = await session.list_tools()
            self.assertEqual(sorted(t.name for t in listing.tools),
                             ["approve_action", "deny_action", "review_action", "undo_action"])
            review = next(t for t in listing.tools if t.name == "review_action")
            self.assertTrue(review.annotations.readOnlyHint)
            response = await session.call_tool("review_action", {"proposal": proposal})
            result = dict(response.structuredContent)
            result.pop("review_id")
            self.assertEqual(result, json.loads(cli.stdout))
            self.assertEqual(result["reasons"][0]["code"], "verified_stage")

            # A restore that would destroy the only copy of mixed.txt's working version.
            risky = {"kind": "command", "argv": ["git", "restore", "--", "src/mixed.txt"]}
            held = (await session.call_tool("review_action", {"proposal": risky})).structuredContent
            self.assertEqual(held["recommendation"], "review_required")
            before = (work / "src/mixed.txt").read_bytes()
            approved = (await session.call_tool("approve_action", {"review_id": held["review_id"]})).structuredContent
            self.assertTrue(approved["snapshot_id"])
            subprocess.run(["git", "restore", "--", "src/mixed.txt"], cwd=work, check=True)  # the host runs it
            self.assertNotEqual((work / "src/mixed.txt").read_bytes(), before)
            staged = subprocess.run(["git", "ls-files", "--stage"], cwd=work, capture_output=True).stdout
            subprocess.run(["git", "add", "--", "src/mixed.txt"], cwd=work, check=True)   # and the staging area
            undone = (await session.call_tool("undo_action", {"snapshot_id": approved["snapshot_id"]})).structuredContent
            self.assertTrue(undone["verified"])
            self.assertIn("src/mixed.txt", undone["restored_paths"])
            self.assertEqual((work / "src/mixed.txt").read_bytes(), before)
            self.assertEqual(subprocess.run(["git", "ls-files", "--stage"], cwd=work, capture_output=True).stdout,
                             staged)

            again = await session.call_tool("approve_action", {"review_id": held["review_id"]})
            self.assertTrue(again.isError)  # one decision per review
            bad = await session.call_tool("review_action", {"proposal": {"kind": "command", "argv": []}})
            self.assertTrue(bad.isError)
        events = [json.loads(line)["event"] for line in log.read_text().splitlines()]
        self.assertEqual(events, ["review", "review", "approve", "undo"])


if __name__ == "__main__":
    unittest.main()
