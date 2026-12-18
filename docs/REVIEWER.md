# Review-evidence extension

A reviewer that classifies a proposed local action, explains the decision, and gives a review priority for supported file edits. It runs as a CLI and as an MCP tool, which share the same logic. To run its commands inside a locked-down container, see the [Docker sandbox](DOCKER_SANDBOX.md).

## Evaluation and replay

The review-evidence replay holds the cases and recommendations fixed and varies access to an expandable evidence panel.

```sh
uv run --locked python -m analysis.review_benchmark
uv run --locked python -m analysis.review_index_workflow
uv run --locked python -m analysis.review_workflow
uv run --locked python -m analysis.review_simulation
uv run --locked python -m app --config config/review_study.yaml
```

The simulation command writes the authored benchmark, a synthetic study report, a summary CSV, and marked replay databases to a fresh directory under `outputs/`. It models three possible reviewer behaviors. Use the simulation to check the protocol and compare those assumptions.

Open **http://127.0.0.1:8002** for the replay. It uses its own database. For a rehearsal, pass a temporary file with `--db`. The consent text is a draft. Run code or MCP tests with `uv run --locked --extra mcp python -m unittest discover -s tests`.

## Command line

Give the CLI a JSON proposal on stdin. Set the Git repository root and one or more permitted file-edit prefixes when starting it. Each structured edit carries its proposed paths. Unsupported commands are sent to review.

```sh
printf '%s\n' '{"kind":"command","argv":["git","add","--","app/server.py"]}' |
  uv run --locked python -m app.review_cli review --workspace "$PWD" --scope app
```

`git add -- <path>` and `git restore --staged -- <path>` write the Git index. The reviewer can recommend `routine` for explicit, tracked paths in scope when the current index and working tree show that no unique staged contents would be overwritten. A partially staged file, bulk staging, a working-tree restore, or a commit still requires review. The index workflow evaluation exercises these recommendations on a temporary Git repository. [Git staging](https://git-scm.com/docs/git-add) · [Git restore](https://git-scm.com/docs/git-restore)

## MCP server

The local stdio server exposes one read-only tool, `review_action`, taking `{ "proposal": { "kind": "command", "argv": ["git", "add", "--", "app/server.py"] } }`. Configure it in either host from the project root. The recommendation describes the workspace at review time. The host makes the actual permission decision.

```sh
codex mcp add coding-review -- uv --directory "$PWD" run --locked --extra mcp \
  python -m app.review_cli mcp --workspace "$PWD" --scope app
claude mcp add --scope local --transport stdio coding-review -- uv --directory "$PWD" run --locked --extra mcp \
  python -m app.review_cli mcp --workspace "$PWD" --scope app
```


## Protocol

The [review-evidence protocol](REVIEW_EVIDENCE_PROTOCOL.md) explains the comparison, the data limits, and how to analyze a later participant study.
