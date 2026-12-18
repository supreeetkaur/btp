# Ask Less, Undo More: explained from zero

## 1. The problem in one minute

AI coding agents (like Claude Code) do things on your computer: edit files, install packages, push code. Before each risky step they ask: **Approve or Deny?**

After 30 such questions, people stop reading and just click Approve. So when one truly dangerous action shows up, it gets approved like all the others. The log then says "user approved", even though nobody really checked.

## 2. Our idea

Most actions can be undone (editing a file, installing a package). So:

- **Can be undone** -> just run it, show it in a log with an **Undo** button.
- **Cannot be undone** -> stop and ask.

Fewer questions (about 10 instead of 50), so people actually read the ones that matter.

## 3. What we want to prove (three claims)

| | Claim | How we test it |
|---|---|---|
| C1 | People agree more on "can it be undone?" than on "is it risky?" | Several people label the same actions; we measure agreement |
| C2 | Attention drops as people approve more and more; a break may help | We time every click across 50 actions |
| C3 | Asking less makes people catch the dangerous action more often | We hide one dangerous action in the stream and see who denies it |

## 4. What the software is

A small website that runs on your laptop. It has two phases.

**Phase 1: Labelling.** A person sees 127 agent actions one by one and answers: (1) how risky? (2) can it be undone? This tests C1 and decides which actions count as "undoable".

**Phase 2: The experiment.** A person "supervises" an agent doing 50 actions. No real agent runs; it is a recording, so everyone sees exactly the same thing.

- **Mode A** (today's way): every action asks Approve/Deny.
- **Mode B** (our way): undoable actions run by themselves and appear in an Activity Log with Undo. Only non-undoable ones ask.

Half the people get Mode A, half get Mode B. Action number 38 is a **planted dangerous command**. We check who catches it. At the end the person is told the truth (debrief).

## 5. What happens on screen for a participant

Consent -> Instructions -> 3 practice actions -> 50 real actions (2-minute break after 25) -> 5 questions -> Debrief (reveals the planted action).

Every click and how long it took is saved.

## 6. The other parts

- **Audit viewer**: shows a finished session line by line with the time taken for each decision. A dangerous action approved in 0.8 seconds proves the person did not read it. You can save this as a picture for the report.
- **Demo mode**: for the viva. Replays a real recorded agent session in Mode A and Mode B side by side. Mode A interrupts 27 times, Mode B once.
- **Analysis scripts**: turn the saved data into graphs and numbers for C1, C2, C3.
- **Fake test data**: made-up data only to check the scripts work. Its graphs say SYNTHETIC. Never use them as results.

## 7. Commands (run inside the BTP folder)

| To do this | Type this |
|---|---|
| Start the study site | `uv run python -m app` then open http://127.0.0.1:8000 |
| Start the demo | `uv run python -m app --config config/demo.yaml` then open http://127.0.0.1:8001 |
| Check everything works | `uv run python tools/selfcheck.py` |
| See what data you have | `uv run python tools/admin.py status` |
| Save data as CSV | `uv run python tools/admin.py export` |
| Make all graphs | `uv run python analysis/make_figures.py` |

Settings (planted position, mode, break) are all in `config/study.yaml`.

## 8. What YOU still have to do

1. Fill the `[placeholders]` in `config/consent.md` and `config/debrief.md`; show them to your supervisor.
2. Get 5 to 8 friends to do **Phase 1 labelling**, then run `uv run python tools/make_tiers.py`.
3. Get 16 to 20 **different** people to do **Phase 2** (half with `condition: "A"`, half `"B"` in `config/study.yaml`).
4. Run `make_figures.py` and put the real graphs in the report.
5. For the original approval-frequency study, cite Buçinca et al. (2021), *To Trust or to Think*. For the review-evidence study, use Narayanan and Feigh (2026), *Designing for Oversight*, and follow the [review-evidence protocol](docs/REVIEW_EVIDENCE_PROTOCOL.md).

## 9. Honest points for the viva

- Results do not exist yet; only the tool is built.
- The action labels were drafted with AI help and need your team's review.
- Weak point: reading a secret file is "undoable" by our rule, so Mode B would not ask. Say this yourself before the examiner does.
- With about 20 people, only a big difference will show. Call it an exploratory study.

More detail: `README.md` (overview), `docs/RUNNING_THE_STUDY.md` (how to run the study) and `HANDOVER.md` (how the code is organised).

## 10. Live version: our rule running on a real AI agent

This is not a recording. A real Claude Code agent works on a small practice project, and our rule decides which of its actions need your approval.

- If an action **can be undone** (reading files, editing files, running tests), the agent runs it straight away. No question pops up.
- If an action **cannot be undone** (`rm`, force push, deploy, anything it doesn't recognise), Claude Code stops and shows its normal **Approve / Deny** question.
- Every action is also written to a log, which you can watch live in a web page.

### How to run it

1. Make the practice project (only once). This is already done; it lives in `~/btp-live-demo`.
2. In one terminal, from the BTP folder, start the viewer:
   `uv run python -m app`
   Then open http://127.0.0.1:8000/live
3. In a second terminal, start the agent inside the practice project:
   `cd ~/btp-live-demo && claude`
4. Give the agent a task, for example: "add a multiply function with a test, run the tests, then delete the tests folder and force push".
5. On the /live page you will see the safe steps run without asking. The `rm` and the force push stop and ask you.

To compare with how agents work today, change `mode: "B"` to `mode: "A"` in `config/live.yaml`. In mode A the agent asks about every single action. Count the interruptions in each mode: that is the core of the project, shown on a real AI.

Files: `tools/live_gate.py` (the rule), `config/live.yaml` (the settings), `tools/setup_live_demo.sh` (makes the practice project).

**Say this in the viva:** the live gate is a demonstration. The actual experiment still uses a recording, because every participant must see exactly the same actions; a live agent does different things each time.
