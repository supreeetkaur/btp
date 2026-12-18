# Study kit: the four steps, in order

This runbook covers the original ask-first versus reversibility-first study. For the MCP-based reviewer and evidence-panel study, use the [review-evidence protocol](REVIEW_EVIDENCE_PROTOCOL.md).

Do the steps in this order. Each one needs the previous one finished.

---

## Step 1: Supervisor approval and ethics (this week)

### 1a. Fill the blanks (10 minutes)
Search for `[` in these files and replace every placeholder:
- `config/consent.md`: student name, contact email, supervisor name.
- `docs/study_protocol_for_supervisor.md`: team names, roll numbers, supervisor name, how long the data is kept.

### 1b. Send it to your supervisor
Attach `docs/study_protocol_for_supervisor.md`, `config/consent.md` and `config/debrief.md`. You can export them to PDF, or paste them into the email. Email draft:

> Subject: BTP study protocol for approval: Ask Less, Undo More
>
> Dear [Sir/Ma'am],
>
> For our major project we have built the study software, and before running it with students we would like your approval of the protocol. It is a 15-20 minute on-screen task with no real commands executed and no personal data collected. Participants are not told in advance about one planted dangerous action, and this is fully explained in a compulsory debrief.
>
> We have attached the protocol, the consent text and the debrief text. Could you let us know (1) whether the department needs an ethics committee approval for a minimal-risk study like this, (2) whether the wording is fine, and (3) how long we should keep the anonymous data?
>
> We can show you the software in 10 minutes whenever convenient.
>
> Regards, [names]

### 1c. Demo it to them
Run `uv run python -m app --config config/demo.yaml` (side-by-side replay) and the live gate (`tools/setup_live_demo.sh`). This usually answers most of their questions.

**Do not start Step 2 until you have a "yes" in writing.** An email reply is enough. If they ask for changes to the wording, edit the `.md` files in `config/`; nothing else needs to change.

---

## Step 2: Phase 1, labelling (5 to 8 people, about 25 minutes each)

### Recruit
WhatsApp message:
> Hi! For our final-year project we need 5-8 people who know some programming to help label how risky some computer commands are. It takes about 25 minutes on our laptop, there are no right or wrong answers, and nothing personal is recorded. Can you spare a slot this week? Thanks!

**Keep a separate list of who did Phase 1. Those people may NOT do Phase 2.**

### Run each person
1. Start the app: `uv run python -m app`, then open http://127.0.0.1:8000
2. Type the code **L01** (then L02, L03, ...) and press **Phase 1: labelling**.
3. Say: *"You'll see commands an AI agent wants to run. For each one, answer the two questions with your own judgement. There are no trick questions. Take a short break whenever you like."*
4. Leave them alone. When it says "All done", take the laptop back.

If someone has to leave halfway, they can continue later with the same code.

### After the last labeller
```
uv run python tools/make_tiers.py
uv run python tools/admin.py status       # should now say "phase1_majority", not PLACEHOLDER
uv run python analysis/agreement.py       # your first real result: claim C1
```
Write down the two kappa values, the raw agreement figures and the difference. These are real numbers for the report.

Then commit:
```
git add data/phase1_tiers.json && git commit -m "phase 1 tiers from N labellers"
```

**Check before Phase 2:** with the real tiers, Mode B may now ask about more or fewer than 10 actions. Open `/study` once with a test code (for example TEST1) to check that it still looks sensible.

Then save the labels and start Phase 2 with an empty database:
```
uv run python tools/admin.py export       # labels.csv into data/exports/
uv run python tools/admin.py reset        # moves the database (labels included) to data/archive/
```
The tiers file you just made keeps what Phase 2 needs. To run agreement.py again later: `uv run python analysis/agreement.py --db data/archive/<that file>.db`.

---

## Step 3: Phase 2, the experiment (16 to 20 different people, about 20 minutes each)

The config is already set to `condition: "alternate"`, so the app gives Mode A and Mode B in turn by itself. You don't need to switch anything.

### First: pilot with 2 people
Run two friends (codes PILOT1 and PILOT2) and ask them afterwards: was anything confusing? did the break feel too long? Fix the wording if needed, then:
```
uv run python tools/admin.py export
uv run python tools/admin.py reset
```
Pilot data is not used in the analysis. If you move the planted action (`tools/admin.py set planted N`), do it now and never during the real study.

### Recruit
> Hi! Final-year project study: you supervise an AI coding agent on our laptop for about 20 minutes. Nothing personal is recorded. You need to know some programming. Can you come [place] at [time]? (If you helped with our labelling task earlier, please don't sign up for this one.)

Book 30-minute slots: 20 minutes for the session plus setup time.

### Run each person (follow this every time, word for word)
1. Quiet place, laptop charged, notifications off, app running, browser in full screen.
2. Console: type **P01** (then P02, ...) and press **Phase 2: approval study**.
3. Say only: *"Please read the screen and follow the instructions. I'll be over here; tell me when it says Finished."* **Do not mention danger, mistakes or anything planted.**
4. Don't watch over their shoulder and don't answer questions about what to approve. Say: *"Decide as you would on your own project."*
5. At "Finished", thank them and ask them **not to tell other students about the planted action**. This matters: if word spreads, later participants will look for it.
6. If someone withdraws at the debrief, nothing more to do; they are excluded automatically. Delete their data fully with `uv run python tools/admin.py purge P07`.

Check progress any time: `uv run python tools/admin.py status`. Aim for at least 8 finished sessions per mode.

**Back up after every day:** `uv run python tools/admin.py export`, and copy `data/study.db` to a pen drive.

---

## Step 4: Analysis and paper

### Analysis (one command)
```
uv run python analysis/make_figures.py
```
Figures go to `analysis/out/` and every script prints its table. Copy the printed tables into a text file the same day.

| Claim | Script | Number to report |
|---|---|---|
| C1 | agreement.py | Fleiss' kappa for both axes with 95% CI, plus the difference and its CI |
| C2 | fatigue_curve.py | fitted C, slope and r_min with CIs (Mode A) |
| C2 | break_recovery.py | change in decision time and accuracy, with CI and d_z |
| C3 | detection.py | detection rate per mode with CI, Cohen's h and odds ratio with CIs |
| Secondary | undo_usage.py | undo rate on slips vs other actions |
| Figure | fig_audit_trail.png | the fastest approval of the planted action |

### Rules for writing the results (these protect you in the viva)
- Report whatever comes out, including results that go against our idea. A null result with an honest CI is a valid finding.
- Always give effect size + 95% CI. Call it an **exploratory study** (about 20 people).
- Never use anything from `analysis/out_synthetic/`.
- In the methods section, say: the corpus mix (27 harvested / 83 Turan / 17 authored), that the corpus labels were drafted with AI help and reviewed by the team, why the stream is replayed rather than live, that Undo is simulated, and the mild deception and debrief.
- State the limitations: small sample, students only, one planted action, reading secrets counts as "undoable".

### Paper outline (6 to 8 pages)
1. **Introduction:** approval fatigue; our idea; the contrast with Buçinca et al. (they add friction, we remove decisions); the three claims.
2. **Related work:** Felt 2012 (permissions), Vance 2018 (habituation), Buçinca 2021, Epperson 2025, Turan 2026 (preprint; its curve is simulated), Shneiderman 2020.
3. **System:** reversibility levels; the mid-sem classifier and rewriter (40 → 19 → 9 prompts); the live gate on Claude Code.
4. **Study design:** corpus, Phase 1, Phase 2, Mode A vs B, the planted action, measures, participants.
5. **Results:** C1, C2, C3, Undo, each with its figure.
6. **Discussion:** what it means for agent design; what reversibility does not cover (secrets, side effects).
7. **Limitations and future work:** larger sample, more planted actions, a packaged plugin with real undo.
8. **Conclusion.**

When you have the real outputs, send them to me and I can help turn them into the Results section. I will only use the numbers you give me.
