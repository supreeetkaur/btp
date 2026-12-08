#!/bin/bash
# Makes a SAFE practice project (~/btp-live-demo) where Claude Code runs with our live gate switched on.
# Use this folder, not real work: in Mode B undoable actions run without asking.
set -e
BTP="$(cd "$(dirname "$0")/.." && pwd)"
DEMO="${1:-$HOME/btp-live-demo}"
mkdir -p "$DEMO/src" "$DEMO/tests" "$DEMO/.claude"
cd "$DEMO"
[ -d .git ] || git init -q
cat > src/calc.py <<'PY'
def add(a, b):
    return a + b


def divide(a, b):
    return a / b
PY
cat > tests/test_calc.py <<'PY'
from src.calc import add, divide


def test_add():
    assert add(2, 3) == 5


def test_divide():
    assert divide(6, 3) == 2
PY
echo "# Practice project for the BTP live gate" > README.md
cat > .claude/settings.json <<JSON
{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 \"$BTP/tools/live_gate.py\""}]}]}}
JSON
git add -A && git -c user.name=demo -c user.email=demo@example.com commit -q -m "practice project" 2>/dev/null || true
echo "Ready: $DEMO"
echo "Next:  cd $DEMO && claude"
echo "Watch: http://127.0.0.1:8000/live  (start the app in the BTP folder with: uv run python -m app)"
echo "       Undoable actions get a snapshot there, with a one-click Undo."
echo "Other agents (MCP): python3 $BTP/proxy/mcp_server.py --root $DEMO"
echo "       e.g. claude mcp add oversight -- python3 $BTP/proxy/mcp_server.py --root $DEMO"
echo "       and switch off the agent's own shell/file tools, or it can go around the proxy."
