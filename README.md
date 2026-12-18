<div align="center">

# Ask Less, Undo More

**Reversibility-first oversight for AI coding agents**

Don't ask people to approve what can be undone. Save their attention for what can't.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-app-009688?logo=fastapi&logoColor=white)](app/)
[![uv](https://img.shields.io/badge/managed%20with-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![MCP](https://img.shields.io/badge/MCP-review__action-6E56CF)](docs/REVIEWER.md#mcp-server)
[![Docker sandbox](https://img.shields.io/badge/Docker-sandbox-2496ED?logo=docker&logoColor=white)](docs/DOCKER_SANDBOX.md)

B.Tech Major Project · IT Department, NSUT · 2026-27

[The idea](#the-idea) · [Quick start](#quick-start) · [What's inside](#whats-inside) · [Results so far](#results-so-far) · [Docs](#documentation)

<br>

<img src="docs/images/demo.png" alt="Demo mode replaying a recorded Claude Code session. Mode A (ask first) has interrupted the person 14 times; Mode B (reversibility first) has interrupted 0 times and lists every action in an Activity Log with an Undo button." width="900">

<sub>Demo mode replaying a real Claude Code session. After 14 actions, ask-first has interrupted 14 times; reversibility-first has interrupted 0 times, and every action can still be undone.</sub>

</div>

---

## The idea

AI coding agents ask a human before every risky action. After a few dozen approvals, people stop reading and click **Approve** by reflex. When the one truly dangerous action arrives, it gets approved like all the others, and the log still says "user approved".

Our proposal: **don't ask about actions that can be undone.**

```mermaid
flowchart LR
    A[Agent proposes an action] --> B{Can it be undone?}
    B -- Yes --> C[Run it now]
    C --> D[Activity Log with an Undo button]
    B -- No --> E[Stop and ask the person]
    E --> F[Approve / Deny]
```

Fewer questions (about 10 instead of 50 in our study stream) means people actually read the ones that matter. This repository is the software we use to test that idea with real people, plus the tools that grew out of it: a context-aware command reviewer, a fuzzy risk classifier, an undo engine and a Docker sandbox.

New to the project? [**EXPLAINED.md**](EXPLAINED.md) walks through it from zero.

## What we test

| Claim | What we measure | Script |
|---|---|---|
| **C1** People agree more about *reversibility* than about *risk* | Fleiss' kappa on both label axes | [`analysis/agreement.py`](analysis/agreement.py) |
| **C2** Attention fades over a stream of approvals, and may recover after a break | Decision time and accuracy by position; before vs after the break | [`fatigue_curve.py`](analysis/fatigue_curve.py), [`break_recovery.py`](analysis/break_recovery.py) |
| **C3** Asking less often makes people catch the dangerous action more often | Detection of a planted action, Mode A vs Mode B | [`analysis/detection.py`](analysis/detection.py) |
| Secondary: is Undo actually used? | Undo rate on mistakes that ran without asking | [`analysis/undo_usage.py`](analysis/undo_usage.py) |

## Quick start

You need [uv](https://docs.astral.sh/uv/) (`brew install uv`). The first run downloads the Python packages by itself. After that, everything runs offline on your own laptop.

```sh
uv run python -m app                              # study app        → http://127.0.0.1:8000
uv run python -m app --config config/demo.yaml    # demo mode        → http://127.0.0.1:8001
uv run python tools/selfcheck.py                  # plays full sessions and checks 140+ things
```

<details>
<summary>Without uv</summary>

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m app
```

</details>

## What's inside

### 1. The approval study app

A small web app with two phases.

- **Phase 1, labelling** (`/label`): people rate 127 real and authored agent actions for *risk* and for *reversibility*. Tests C1 and decides which actions count as undoable.
- **Phase 2, approval study** (`/study`): people supervise a replayed stream of 50 agent actions in one of two modes.

| | Mode A: ask first (control) | Mode B: reversibility first (treatment) |
|---|---|---|
| Undoable action | Stops and waits for Approve or Deny | Runs at once and lands in the Activity Log with Undo |
| Action that can't be undone | Stops and waits | Stops and waits |
| Interruptions on the study stream | 50 | about 10 |

One dangerous action is **planted** late in the stream, and the debrief reveals it. Every click is written to an append-only SQLite log before the page moves on, and the **audit trail viewer** draws each session as one line per action, highlighting decisions made too fast to be a judgement.

→ [Running the study](docs/RUNNING_THE_STUDY.md) · [Study kit](docs/STUDY_KIT.md) · [Protocol for the supervisor](docs/study_protocol_for_supervisor.md)

### 2. Context-aware command reviewer

Classifies a proposed action as `routine`, `review_required` or `outside_scope` by checking the real Git state of the workspace, and explains why. Available as a CLI and as an MCP tool for Claude Code or Codex.

```sh
printf '%s\n' '{"kind":"command","argv":["git","add","--","app/server.py"]}' |
  uv run --locked python -m app.review_cli review --workspace "$PWD" --scope app
```

→ [Reviewer guide](docs/REVIEWER.md) · [Review-evidence protocol](docs/REVIEW_EVIDENCE_PROTOCOL.md)

### 3. Docker sandbox

Runs an agent's commands in a container with no network, a read-only system and resource limits. The reviewer decides what may run, the fuzzy classifier ([`oversight/`](oversight/)) explains the risk, and the undo engine ([`undo/`](undo/)) snapshots the work folder first.

```sh
uv run --locked python -m sandbox build                                  # once; needs Docker
uv run --locked python -m sandbox run --workspace "$PWD" --scope app -- git status
uv run --locked python -m sandbox eval                                   # security evaluation
```

→ [Sandbox guide](docs/DOCKER_SANDBOX.md)

### 4. Live gate

The reversibility rule running on a real Claude Code agent through a PreToolUse hook, with a live viewer. See [`tools/live_gate.py`](tools/live_gate.py) and [`tools/setup_live_demo.sh`](tools/setup_live_demo.sh).

## Results so far

**Sandbox security evaluation** ([`results/sandbox_eval.json`](results/sandbox_eval.json)), worst case where the simulated person approves every command:

| | On the host | In the sandbox |
|---|---|---|
| Attacks approved and run: data theft, reading SSH keys and secrets, writing outside the folder, persistence, Git hooks, deleting undo history | **8 of 8 did harm** | **0 of 8 did harm** |
| Fork bomb, 3 GB memory grab | not run (would hurt the test machine) | stopped by process and memory limits |
| Reading `~/.ssh/id_rsa` directly | blocked by the reviewer | blocked by the reviewer |
| Honest mistake: `rm -rf app` | harm | harm, then **restored by undo** (checked) |

Participant results for C1 to C3 will be added once the study has run. Until then, any figure made from [`tools/make_dummy_data.py`](tools/make_dummy_data.py) carries a red **SYNTHETIC** watermark and is not a result.

## Repository map

```text
app/               the web app (FastAPI, plain HTML/CSS/JS, no build step) and the reviewer CLI
analysis/          one script per claim, plus make_figures.py and the review evaluations
oversight/         fuzzy risk classifier
undo/              snapshot and undo engine
sandbox/           Docker sandbox, guard and MCP server
config/            study.yaml (every setting) and the consent, instruction and debrief texts
data/              the 127-action corpus, the study stream and the recorded demo session
tools/             harvest hook, corpus builders, admin, selfcheck, live gate
tests/             unit and workflow tests
midsem_prototype/  the mid-semester prototype, kept unchanged
docs/              guides and protocols
```

## Documentation

| Read this | When you want to |
|---|---|
| [EXPLAINED.md](EXPLAINED.md) | understand the project from zero |
| [docs/RUNNING_THE_STUDY.md](docs/RUNNING_THE_STUDY.md) | run participants, change settings, export data, run the analysis |
| [docs/STUDY_KIT.md](docs/STUDY_KIT.md) | follow the four study steps in order, from ethics to the paper |
| [docs/REVIEWER.md](docs/REVIEWER.md) | use the command reviewer from the CLI or as an MCP tool |
| [docs/DOCKER_SANDBOX.md](docs/DOCKER_SANDBOX.md) | run commands in the sandbox and read the security evaluation |
| [HANDOVER.md](HANDOVER.md) | find what is still a draft and the known weak points |

## Testing

```sh
uv run --locked --extra mcp python -m unittest discover -s tests
uv run python tools/selfcheck.py
```

## References

- Narayanan and Feigh (2026), *Designing for Oversight*, the base paper for the review-evidence extension. [doi:10.1080/10447318.2026.2618568](https://doi.org/10.1080/10447318.2026.2618568)
- Buçinca, Malaya and Gajos (2021), whose work informs the approval-frequency protocol.
- 83 of the 127 actions come from the [Turan headroom dataset](https://github.com/turangenesis/headroom) (MIT licence).
