"""Oversight Console: a live AI coding agent whose every action goes through our oversight layer.

    uv run --locked --extra mcp python -m console          then open http://127.0.0.1:8003

The agent (Claude Code, or the offline scripted agent) has no tools of its own. It can only act through
the console's tools (console/mcp_bridge.py), and every call passes the decision brain (console/brain.py):
Manik's reviewer, the fuzzy classifier, a snapshot by the undo engine, and the Docker sandbox.
"""
