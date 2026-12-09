# Reversibility-First Oversight for LLM Coding Agents: Effect-Based Action Review, Verified Snapshot Rollback and Container Isolation over the Model Context Protocol

B.Tech Major Project, IT Department, NSUT, 2026–27. Branch `v3-final`.

Coding agents run hundreds of shell commands and file edits per task. Asking a person before each one trains people to click Approve without reading; asking never risks losing work. Our system asks only about what cannot be undone:

1. **Decide.** review-v4 (`app/review.py`) works out what an action does to HEAD, the index and the files. It says `routine`, `review_required`, `outside_scope`, or `defer` when it cannot judge a program.
2. **Undo.** The undo engine (`undo/engine.py`) snapshots the work folder and the staging area before anything that can change them. Undo restores the snapshot and checks that the folder is identical.
3. **Container.** The Docker sandbox (`sandbox/`) runs commands with no network, a read-only system, resource limits, and the snapshots and Git hooks read-only.

## The joined rule

| review-v4 says | What happens |
|---|---|
| `outside_scope` | Blocked. Never runs. |
| `review_required` | The person is asked. |
| `defer` | With Docker: snapshot, then run in the sandbox with `.git` read-only, without asking. Without Docker: ask. |
| `routine` / `note` | Runs. A snapshot first, unless it only reads. |

The mapping lives in `app/review_adapter.py`. review-v4's own rules are frozen and unchanged. The Oversight Console also asks about network access, Git history changes, privileges, sensitive files, and strong warnings from the fuzzy classifier (`oversight/`), since undo cannot reverse those.

On 24,149 held-out real agent calls, the joined rule asks about 0.9% and blocks 1.6% (2.5% stopped in all). review-v4 alone stops 36.0%, and asking every time stops 100%. The report gives the intervals and the caveats.

## Quick start

You need [uv](https://docs.astral.sh/uv/), Git and, for the sandbox, Docker Desktop.

```sh
uv sync --extra mcp
uv run --extra mcp python -m unittest discover -s tests -t .
```

**Oversight Console (live demo).** A real Claude Code agent, with its own tools switched off, acts only through our MCP tools. Every action shows its checks, its snapshot and an Undo button. An offline scripted agent is available. See [docs/OVERSIGHT_CONSOLE.md](docs/OVERSIGHT_CONSOLE.md).

```sh
uv run python -m sandbox build                          # once
uv run --extra mcp python -m console --fresh            # then open http://127.0.0.1:8003
uv run python -m console.trace                          # second terminal: each action, layer by layer
```

**Sandbox from the command line, and its security evaluation.** See [docs/DOCKER_SANDBOX.md](docs/DOCKER_SANDBOX.md).

```sh
uv run python -m sandbox run --workspace "$PWD" --scope app -- git status
uv run python -m sandbox eval
```

**Reviewer over MCP** (review, approve, deny, undo):

```sh
claude mcp add --scope local --transport stdio coding-review -- uv --directory "$PWD" run --extra mcp \
  python -m app.review_cli mcp --workspace "$PWD" --scope app
```

## Results and report

```sh
./reproduce.sh                  # downloads the pinned dataset once, then reruns every analysis and the report
uv run python report/build.py   # report/build/report.pdf from data/derived/results.json
```

Every number in the report is filled in from `data/derived/results.json` or comes from a named result file (`results/sandbox_eval.json`). A missing value stops the build.

## Layout

| Folder | What it holds |
|---|---|
| `app/` | review-v4, its effect model, the fuzzy edit priority, approve/deny/undo sessions, the CLI and MCP server, the adapter |
| `undo/` | the undo engine |
| `sandbox/` | Docker runner, guard, MCP server, security evaluation |
| `console/` | the Oversight Console (decision brain, agent bridge, web page) |
| `oversight/` | the fuzzy warning classifier, and the re-implementation of Zhou et al. (CHI 2026) with our reversibility-aware extension |
| `analysis/`, `baselines/` | the generated Git benchmark, the replay of real agent traffic, token costs, statistics |
| `data/derived/`, `results/` | result files |
| `report/` | the report source, figures and build script |
| `midsem_prototype/` | the mid-semester prototype, kept unchanged |

## Credits

review-v3 and the fuzzy edit table: Manik Gaur. Docker sandbox, undo engine, Oversight Console, fuzzy classifier and the Zhou et al. re-implementation: Supreet. review-v4 and its evaluation: the v2 work. Simulations of fatigue, attacker models and a simulated-person benchmark are kept on the branch `archive/simulations` as future work.
