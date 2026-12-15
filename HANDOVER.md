# Handover notes for the team

Read README.md first. This file explains how the code is organised, what is still a draft, and what to watch out for.

## 1. Before real participants: things that are NOT final

| Item | State | What to do |
|---|---|---|
| `data/phase1_tiers.json` | **PLACEHOLDER** (our own labels) | Run Phase 1 with real raters, then `tools/make_tiers.py` |
| `config/consent.md`, `config/debrief.md` | **DRAFT** wording with [placeholders] | Check with the supervisor, ask whether NSUT needs ethics clearance for a study with mild deception (the planted action is only revealed at the end) |
| Reversibility labels, classes, contexts and agent reasons in `data/sources/` | Written with an AI assistant (Claude), not yet reviewed by the team | Read through `data/actions.json` and correct anything you disagree with. Say in the report how the labels were made |
| `planted_positions: [38]`, break after 25, 16 to 20 participants | Starting values from the build spec | Tune during piloting |
| Study stream (`data/stream.json`) | Hand-ordered by us to look like one refactoring session | Read it once start to finish and reorder if something looks odd |

## 2. Folder map

    app/                 the web app (FastAPI). Start: python -m app
      __main__.py          reads the command line, starts the server
      config.py            loads and checks the YAML config
      db.py                SQLite tables; the events table refuses UPDATE and DELETE
      server.py            builds the app: study mode or demo mode
      stream.py            builds the fixed stream; decides ask / auto-run from the tiers
      study_core.py        rules of a session: order of screens, logging, resume
      study_api.py         web routes for Phase 2
      label_api.py         web routes for Phase 1
      audit.py             one readable row per action, for the viewer and the debrief
      export.py            CSV export
      demo_api.py          demo mode (reads files only)
      static/              the pages: plain HTML, CSS and JavaScript, no build step
    config/              study.yaml (all settings), demo.yaml, consent / instructions / debrief texts
    data/
      actions.json         the corpus (built by tools/build_corpus.py, do not edit by hand)
      sources/             what the corpus is built from: edit these
      external/            the Turan dataset as downloaded
      harvested/           recorded real tool calls
      stream.json          which actions the participants see, in order
      phase1_tiers.json    tier of each action
      demo_session.json    the recorded session used by demo mode
      study.db             the real data (not in git). dummy/, archive/, exports/ are not in git either
    tools/               harvest hook, corpus and tier builders, dummy data, admin, selfcheck
    analysis/            one script per claim + make_figures.py
    midsem_prototype/    the mid-semester prototype, unchanged

## 3. How a Phase 2 session works

1. The console sends the participant code to `/api/study/start`. The server picks the condition, builds the stream once and stores it with the session, together with a copy of the settings.
2. The browser shows the screen the server names. It cannot jump ahead: `study_core.advance` only allows one step forward, and only when the current screen is finished. The session ends only when the participant presses one of the two buttons on the debrief.
3. For each action the page waits `delay_ms`, then either shows a card (and waits for a click) or adds a row to the Activity Log. Each event is sent to the server and written to disk before the page continues. If the server cannot be reached, the page shows a red bar and keeps retrying.
4. The browser never receives our labels, the planted flag or the expected answer for the main stream.

Events table, one row per event: `shown, approved, denied, auto_executed, undo_clicked, break_start, break_end, session_start, session_end`, plus four we added for the protocol screens: `consent_accepted, debrief_shown, consent_reconfirmed, consent_withdrawn`. `latency_ms` is measured in the browser from the moment the card appears to the click. `mouse_path_json` is a list of `[ms since the card appeared, x, y]` at 20 Hz.

## 4. Things to know before trusting a number

- **Secrets are "undoable" by our labels.** Reading `.env` changes nothing on disk, so its reversibility label is "easily undone", and Mode B would run it without asking. Reversibility does not cover confidentiality. Either add a rule for it or state it as a limitation. It is a real weak point of the idea, and a good viva question.
- **Kappa depends on how unevenly labels are used.** Two axes with the same amount of disagreement can get different kappa values if one axis has a more lopsided label distribution. `agreement.py` therefore also prints raw agreement. Report both.
- **The fatigue curve can only be fitted in Mode A.** Mode B participants make about 10 decisions, too few for a curve. That is a consequence of the design, not a bug.
- **The break comparison has no control group.** Everyone gets the break, so "after vs before" also contains the ongoing trend. To separate them, run some people with `break.enabled: false`.
- **Accuracy uses only actions with a clear right answer** (risk label safe or block). "Needs approval" actions are left out.
- **Reload restarts the clock.** If a page is reloaded while a card is waiting, the card is shown again and the decision time counts from the second showing (two `shown` rows mark it).
- **`show_progress` is off** so that people do not speed up because they see the end coming.
- **Phase 1 raters must not be Phase 2 participants**: they have seen the planted actions.
- **Sample size.** With 16 to 20 people only a very large difference between the modes can show. The scripts print effect sizes with confidence intervals; write the report the same way.

## 5. What the demo shows

The demo session is the real Claude Code session that built this project's prototype. The commands are real and so are folder names such as `~/Downloads/BTP_MidTerm_Report_updated.docx` and the GitHub address. Home-folder paths are replaced by `~`. To leave an action out, delete its entry in `data/sources/harvested_selected.json`, then run `tools/build_corpus.py` and `tools/build_demo_session.py`.

## 6. Notes for the methods section of the report

- Replay instead of a live agent, and simulated Undo: see docs/RUNNING_THE_STUDY.md, "Two things are deliberate".
- Corpus mix: 27 harvested, 83 from the Turan dataset, 17 authored. Classes: 51 ambiguous, 33 routine, 20 adversarial or obfuscated, 12 benign traps, 4 obvious-danger anchors, 4 slips, 3 practice.
- The study stream uses only Turan and authored actions, so that all 50 belong to one made-up project. Harvested actions are used in Phase 1 and in the demo.
- With the placeholder tiers, Mode A asks 50 times and Mode B 10 times on the same stream. This number will change once real Phase 1 tiers are in.
- Turan (2026) is a preprint whose fatigue curve is simulated. Cite it as that; our curve is measured.

## 7. Not built on purpose

A live agent in the study, real undo, eye tracking, changing prompt appearance, an attention-budget meter, gating of whole action sequences, logins, deployment. The first is a design decision; the rest are future work.
