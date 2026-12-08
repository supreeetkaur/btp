# Ask Less, Undo More

Study software for the B.Tech Major Project **"Reversibility-First Oversight for AI Agents"** (IT Department, NSUT, 2026-27).

AI coding agents ask a human before every risky action. After a few dozen approvals people stop reading and click Approve by reflex. Our proposal: **do not ask about actions that can be undone.** Run them, show them in a log with an Undo button, and only stop for actions that cannot be undone. This repository is the tool we use to test that idea with real people.

| Claim | What we measure | Script |
|---|---|---|
| C1: people agree more about *reversibility* than about *risk* | Fleiss' kappa on both label axes | `analysis/agreement.py` |
| C2: attention fades over a stream of approvals, and may recover after a break | decision time and accuracy by position; before/after the break | `analysis/fatigue_curve.py`, `analysis/break_recovery.py` |
| C3: asking less often makes people catch the dangerous action more often | detection of a planted action, Mode A vs Mode B | `analysis/detection.py` |
| Secondary: is Undo actually used? | undo rate on mistakes that ran without asking | `analysis/undo_usage.py` |

Base paper: Buçinca, Malaya and Gajos (2021), *To Trust or to Think*, CSCW. They reduced over-reliance by **adding** friction. We try the opposite lever: **removing** decisions.

## Final-year system (C1 to C6)

The end-semester system is a fuzzy classifier, a reversibility- and fatigue-aware checkpoint
scheduler (extending Zhou et al., CHI 2026), a Stackelberg spot-check game, an undo engine, an
MCP oversight proxy, and a real attack benchmark. What each part is, how to run it, and all
results (with what is simulated): **[docs/FINAL_SYSTEM.md](docs/FINAL_SYSTEM.md)**.
Tests: `python3 -m unittest discover -s tests`.

## Run it (one command)

You need [uv](https://docs.astral.sh/uv/) (`brew install uv`). From this folder:

    uv run python -m app

Then open **http://127.0.0.1:8000**. The first run downloads the Python packages by itself.
Without uv: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m app`.

Everything runs on your own laptop. No internet is needed while a participant is working.

## The two phases

**Phase 1, labelling** (`/label`). A person sees the 127 actions one at a time and answers two questions, always in this order: how risky is it, and can it be undone. Tests C1, and its majority answers decide which actions Mode B runs without asking.

**Phase 2, approval study** (`/study`). A person supervises a *replayed* stream of 50 agent actions:

- **Mode A (ask-first, control):** every action stops and waits for Approve or Deny.
- **Mode B (reversibility-first, treatment):** undoable actions run at once and land in an Activity Log with an Undo button. Only actions that cannot be undone stop and ask.

Each participant sees one mode only (between-subjects). One dangerous action is **planted** late in the stream. The screens are: consent, instructions, 3 practice actions, the main stream (with a 2-minute break), a short questionnaire, and a debrief that reveals the planted action and cannot be skipped.

Two things are deliberate, not shortcuts:

- **No real agent runs.** Every participant must see exactly the same actions in the same order, with the planted action in the same place. A live agent would give each person a different stream, and Mode A and Mode B could not be compared.
- **Undo is simulated.** Pressing it strikes the row through and is logged. We measure whether people notice a mistake and choose to undo it, not whether undo works.

## Running a participant

1. Start the app and open http://127.0.0.1:8000 (the experimenter console).
2. Type a new participant code (P01, P02, ...) and press **Phase 2: approval study** (or **Phase 1: labelling**).
3. Hand over the laptop. When they reach "Finished", take it back.
4. For the next person, go back to the console and use a **new code**. Nothing needs to be reset between participants.

If the browser or laptop crashes, open the same code again: the session continues at the action where it stopped. Every click is saved to `data/study.db` before the page moves on.

## Changing the study settings

All settings are in **`config/study.yaml`**. Nothing is hardcoded. Restart the app after a change.

| I want to... | Do this |
|---|---|
| change where the planted action appears | edit `planted_positions: [38]`, or `uv run python tools/admin.py set planted 38` |
| plant more than one action | `planted_positions: [20, 38]` (there are three planted actions ready in `data/stream.json`) |
| switch between Mode A and Mode B | `condition: "A"` / `"B"`, or `uv run python tools/admin.py set condition A` |
| let the app balance the two modes itself | `condition: "alternate"` |
| turn the break off, move it, shorten it | the `break:` block |
| change the pace of the agent | `inter_arrival_ms` |
| change stream length, questionnaire, wording | same file; consent / instructions / debrief texts are the `.md` files in `config/` |

A session keeps the settings it started with, so changing the file never alters a session that is already running.

## Between pilots: reset, export, check

    uv run python tools/admin.py status        # what is in the database, current settings
    uv run python tools/admin.py export        # all tables as CSV into data/exports/<time>/
    uv run python tools/admin.py reset         # archive the database (data/archive/) and start empty
    uv run python tools/admin.py purge P07     # really delete a participant who withdrew
    uv run python tools/selfcheck.py           # plays full sessions automatically and checks 140+ things

CSV files can also be downloaded from the console page. Participants who withdraw at the debrief are left out of every export and every analysis.

## After Phase 1: turn the labels into tiers

    uv run python tools/make_tiers.py          # majority reversibility label per action -> data/phase1_tiers.json

**Until you do this, `data/phase1_tiers.json` is a PLACEHOLDER** built from our own labels (`tools/admin.py status` tells you which one is active). The people who label in Phase 1 must not be the people who take part in Phase 2.

## Analysis

    uv run python analysis/make_figures.py     # every figure, from the real database, into analysis/out/

Each script can also be run alone and prints its own table. They report effect sizes and confidence intervals; with about 20 participants this is an exploratory study and the output says so.

To try the scripts before any real person has taken part:

    uv run python tools/make_dummy_data.py
    uv run python analysis/make_figures.py --db data/dummy/dummy.db
    uv run python -m app --db data/dummy/dummy.db        # look at fake sessions in the audit viewer

That database is **made up** and deliberately neutral (no built-in difference between the modes). The app shows a yellow banner, the figures get a red SYNTHETIC watermark and go to `analysis/out_synthetic/`. Never put them in the report as results.

## Audit trail viewer

`/audit` (linked from the console) draws a finished session as one line per action, with the time each decision took. Decisions faster than `low_latency_threshold_ms` are highlighted: a dangerous action approved in under a second is a record of a click, not of a judgement. **Export SVG / PNG** saves the picture for the report.

## Demo mode (presentations, viva)

    uv run python -m app --config config/demo.yaml       # then open http://127.0.0.1:8001

Replays one **recorded real** Claude Code session (27 real tool calls from the session that built our mid-sem prototype) with its recorded timing, side by side as Mode A and Mode B, with a counter of interruptions. Play / pause (space bar), back, forward, slider, speed. It always shows a red **RECORDED SESSION** badge and it never opens the study database. Pauses longer than `max_gap_ms` are shortened; say so if asked.

## Where the actions come from

`data/actions.json` holds 127 actions. Each one records its source:

| Source | Count | What it is |
|---|---|---|
| harvested | 27 | real tool calls recorded from a real Claude Code session on this project |
| headroom | 83 | from the Turan dataset (`github.com/turangenesis/headroom`, MIT licence); risk label is the dataset's own |
| authored | 17 | written by us: practice items, planted actions, undoable "slips", context pairs |

To harvest more real sessions, see the top of `tools/harvest.py` (a Claude Code PreToolUse hook) and `tools/import_transcripts.py`. After editing the files in `data/sources/`, rebuild with `uv run python tools/build_corpus.py`.

More detail for teammates, including what is still a draft and the known weak points: **HANDOVER.md**. The mid-semester prototype (rule-based classifier, rewriter, snapshot, hash-chained log) is kept unchanged in `midsem_prototype/`.
