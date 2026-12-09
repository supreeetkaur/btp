"""Review a JSON proposal from the command line, or start the local MCP server.

    uv run python -m app.review_cli review --workspace . --scope src  < proposal.json
    uv run --extra mcp python -m app.review_cli mcp --workspace . --scope src --mode reversibility-first

MCP tools:
    review_action(proposal)            -> recommendation, reasons, review_id   (read-only)
    approve_action(review_id, note)    -> records approval; snapshot in reversibility-first mode
    deny_action(review_id, note)       -> records denial
    undo_action(snapshot_id)           -> restores the snapshot taken at approval
The host keeps control of execution: it shows the prompt and runs (or skips) the command.
"""
import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from pydantic import BaseModel

from app.decisions import Session
from app.review import Proposal, Verdict, Workspace


class ReviewResult(Verdict):
    review_id: str


class DecisionResult(BaseModel):
    review_id: str
    decision: str
    snapshot_id: str | None


class UndoResult(BaseModel):
    snapshot_id: str
    restored_paths: list[str]
    verified: bool
    redo_id: str


def serve(session: Session) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError:
        raise SystemExit("Install the MCP extra with uv sync --extra mcp.") from None

    server = FastMCP("Coding Agent Review")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def review_action(proposal: Proposal) -> ReviewResult:
        """Review a proposed local action before it runs. Pass a command as argv tokens, a full shell
        string as script, or native file actions as workspace paths."""
        review_id, verdict = session.review(proposal)
        return ReviewResult(review_id=review_id, **verdict.model_dump())

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def approve_action(review_id: str, note: str = "") -> DecisionResult:
        """Record that the person approved a reviewed action. In reversibility-first mode a snapshot is
        taken first; keep the snapshot_id to undo."""
        return DecisionResult(**session.decide(review_id, "approve", note))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def deny_action(review_id: str, note: str = "") -> DecisionResult:
        """Record that the person denied a reviewed action. The host must not run it."""
        return DecisionResult(**session.decide(review_id, "deny", note))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
    def undo_action(snapshot_id: str) -> UndoResult:
        """Put the folder and the staging area back to the snapshot (overwrites the current copies). The
        result says whether the restore was verified, and gives a redo_id to undo the undo."""
        return UndoResult(**session.undo(snapshot_id))

    server.run(transport="stdio")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("review", "mcp"))
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--scope", required=True, action="append", help="an allowed workspace-relative folder")
    parser.add_argument("--mode", choices=("ask-first", "reversibility-first"), default="ask-first")
    parser.add_argument("--log", type=Path, help="append decision events to this JSON-lines file")
    args = parser.parse_args()
    try:
        workspace = Workspace(args.workspace, tuple(args.scope))
    except (ValueError, OSError) as err:
        parser.error(str(err))
    if args.action == "mcp":
        serve(Session(workspace, args.mode, args.log))
        return
    raw = sys.stdin.read(40_001)
    if len(raw) > 40_000:
        parser.error("proposal is too large")
    try:
        proposal = Proposal.model_validate_json(raw)
    except ValidationError:
        parser.error("expected a valid JSON proposal on stdin")
    print(workspace.review(proposal).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
