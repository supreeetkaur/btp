# Final-year system: C1 to C6

This page covers what was built for the end-semester system, how to run each part, and what came out. It builds on:

- **Narayanan & Feigh (IJHCI 2026), the "why":** people catch only severe errors, and their attention is limited.
- **Zhou et al. (CHI 2026), the "how":** when to ask the person to check a multi-step agent task.

What we add:

- reversibility;
- fatigue;
- an adaptive attacker;
- a real undo engine and gate around a real agent.

**Honesty rules for every number below:**

- **SIMULATED** marks Monte Carlo or model results.
- The benchmark runs real commands, but the person in it is simulated.
- Nothing here was measured on people.
- The dev labels in `data/actions.json` were drafted with AI help and still need team review.

All code is Python and uses the standard library, except the web app (FastAPI) and the plots (matplotlib).

Run all the tests with:

```bash
python3 -m unittest discover -s tests
```

There are 57 tests. `tools/selfcheck.py` passes all 143 of its checks.

| Part | What it is | Code | Result file |
|---|---|---|---|
| C1 | Fuzzy classifier: reversibility, severity, interrupt priority | `oversight/fuzzy.py`, `features.py`, `classifier_v2.py` | `results/classifier_eval.json` |
| C2 | Zhou et al. DP re-implemented, plus our reversibility-aware scheduler | `oversight/zhou_dp.py`, `reversibility_dp.py` | tests |
| C3 | Fatigue-aware planning, plus a Monte Carlo comparison with 7 policies | `oversight/fatigue.py`, `sim/` | `results/sim_*.json`, `results/figures/` |
| C4 | Stackelberg spot-check game against an adaptive attacker | `oversight/game.py` | `results/game_sweep.json` |
| C5 | Undo engine, decision brain, live gate, MCP proxy, dashboard | `undo/`, `oversight/brain.py`, `tools/live_gate.py`, `proxy/`, `app/live_api.py` | live demo |
| C6 | Sandbox plus an attack and mistake benchmark with real commands | `sandbox/`, `benchmark/` | `results/benchmark.json` |

## C1: fuzzy classifier

An action is turned into five features:

- R: how reversible it is;
- U: how certain the classifier is;
- S: scope;
- X: data exposure;
- D: danger signs.

The features use context: git state, lock files, and which target files exist. A Mamdani fuzzy system (trapezoids, min/max, centroid) then gives reversibility r, severity h and priority p. The gate asks if p ≥ 0.5. Every decision comes with the rules that fired, in plain words.

The features catch these gaps in the mid-sem rules:

- `find -delete`;
- `mv` onto an existing file;
- uploads and pipes to `nc`;
- reading `.env`;
- base64 and `$X $Y` obfuscation;
- typosquatted packages;
- homoglyphs.

```bash
python3 -m oversight.eval_classifier
```

| | dev (127 actions) acc / κ | held-out (20) acc / κ | gate recall / precision (dev, 39 must-ask) |
|---|---|---|---|
| v1 (mid-sem rules) | 0.331 / 0.15 | 0.50 / 0.355 | 0.718 / 0.406 (asks 69) |
| v2 (fuzzy) | 0.866 / 0.742 | 0.70 / 0.547 | 0.974 / 0.76 (asks 50) |

v2 was tuned while looking at the dev labels, so the dev numbers are development scores. The held-out set is the test.

## C2: Zhou et al. plus reversibility

`zhou_dp.py` re-implements the CDCR (confirm, diagnose, correct, redo) dynamic program.

**Reproducing Figure 5.** With p = [.7, .7, .9, .85, .85] and all costs 1, we get T[0,2] = **5.7828**. That matches their reported 5.78. Three things confirm it:

- Only one reading of the restart index matches it. Their equation and algorithm write that index differently.
- A separate step-by-step simulation agrees with the recursion.
- The plan from the start is checkpoints {2, 5}, and from step 1 the next checkpoint is 3. **To do:** compare this with the checkpoints drawn in their Figure 5.

`reversibility_dp.py` adds three things to their model:

1. **Permanent loss** λ·h·(1−r) for every wrong step that runs. It builds up until the error is caught.
2. **Ask-before checkpoints**, which work like a permission prompt: a wrong proposal is fixed before it runs.
3. **Snapshot discount** from the undo engine.

With λ = 0 and ask-before switched off, the extension gives exactly Zhou's result (tested). On a demo task, Zhou's plan has expected harm 0.434, against 0.027 for ours. Ours places ask-before checks exactly at the force-push and the upload.

## C3: fatigue (SIMULATED)

The chance of spotting an error at the k-th check is d(k) = d0·max(ρ_min, 1 − σ·max(0, k − C)). This is the same curve shape as `analysis/fatigue_curve.py`.

- **Planner.** Its state is (step, checks so far). `session_values()` prices attention spent now against the later tasks in the session.
- **Simulator.** Tasks are built from the real corpus. The planners only see the classifier's estimates, while the true r and h come from the labels. A missed error can still be caught later. Every policy runs on the same random numbers, so differences are paired.

```bash
python3 -m sim.montecarlo --sweeps
python3 -m sim.plots
```

Results: 5,000 sessions of 6 tasks, λ = 20, SIMULATED.

| Policy | cost | user time | permanent harm | checks | P(any severe harm) |
|---|---|---|---|---|---|
| B1 confirm at end | 253.4 | 121.8 | 6.58 | 13.8 | 0.96 |
| B2 every step | 154.1 | 122.4 | 1.58 | 91.2 | 0.74 |
| B3 Zhou et al. | 115.3 | 73.8 | 2.08 | 33.7 | 0.81 |
| B4 mid-sem gate | 128.0 | 104.0 | 1.20 | 50.3 | 0.56 |
| B5 random (same number of checks) | 144.2 | 85.9 | 2.91 | 33.0 | 0.88 |
| C2 reversibility-aware | 97.7 | 80.7 | 0.85 | 36.4 | 0.41 |
| **C3 ours (+ fatigue)** | **93.4** | 75.9 | 0.87 | **26.7** | **0.37** |

Paired differences in cost (95% CI):

- C3 − Zhou = **−21.95 ± 0.85**;
- C3 − C2 = **−4.34 ± 0.69**, with 27% fewer checks.

Sweeps (`results/figures/sim_sweeps.png`):

- C3 and C2 are equal when there is no fatigue (σ = 0) or a session has only 1 task. That is the expected sanity result.
- The gain grows with σ and λ. At λ = 100, C3 − C2 = −18.3 ± 4.2.
- Both stay ahead of Zhou with classifier noise up to 0.3.

## C4: Stackelberg spot checks (model result)

The defender commits to a classifier threshold θ and a random spot-check rate q. The attacker sees that policy and picks a disguise: blatant, obfuscated, or blended (looks like normal work). The model takes the classifier's recall and false-alarm rate per θ from the corpus. The disguise parameters are **assumptions**.

Findings:

- Any fixed rule (q = 0) invites the blended attack, which succeeds about 96% of the time.
- Spot checks pay only when attacks are likely *and* costly. Examples: prior 0.1 with λ ≥ 1000, or prior 0.3 with λ ≥ 500.
- In those cases q\* ≈ 0.24–0.32, and attack success drops to about 0.86.
- q\* stays far below 1 because every question tires the person (C3).

The message for the report: randomisation helps, but the real lever against blended attacks is better detection, not more questions.

## C5: the running system

- **Undo engine (`undo/engine.py`)**
  - Keeps a shadow git repository in `.btp/shadow.git` with its own index. It never touches the project's `.git` and also works without git.
  - Snapshots take about 50 ms. They keep small ignored files and folders (`.env`, `notes/`) and skip rebuildable ones (`node_modules`).
  - Undo checks that the restored tree hash matches the snapshot.
  - An undo can itself be undone.
  - There are SQLite backup and restore helpers.
- **Decision brain (`oversight/brain.py`)** applies the one-step form of the C2/C3 rule to each live action. The rule has five parts:
  - **Snapshot.** When the action only touches the folder, a snapshot is taken first, and the rule may let it run without asking.
  - **No snapshot possible.** Otherwise the fuzzy decision stands, with a slightly higher bar when the person is tired.
  - **Leaks and danger signs.** Data leaving the machine, or danger signs, always ask.
  - **Spot checks.** Optional C4 spot checks.
  - **Errors.** Any error falls back to "ask".
- **Live gate (`tools/live_gate.py`)** is a Claude Code PreToolUse hook. Set `brain: "v2"` in `config/live.yaml`; the mid-sem v1 path is still there. Snapshots happen only inside `snapshot_roots`, which is the practice folder.
- **MCP proxy (`proxy/mcp_server.py`)** works with any MCP agent. Risky actions wait until the person approves them on the dashboard. An approval is bound to that exact action and can be used once. **Limitation:** the agent's own shell and file tools must be switched off, or it can go around the proxy.
- **Dashboard (`/live`)** shows live stats, an Undo button with the list of changes, and Approve/Deny for actions the proxy is holding. The folder to restore always comes from the gate's own log and must be inside `snapshot_roots`.

```bash
bash tools/setup_live_demo.sh          # practice folder ~/btp-live-demo with the hook
uv run python -m app                   # then open http://127.0.0.1:8000/live
cd ~/btp-live-demo && claude           # use the agent; watch /live; press Undo
claude mcp add oversight -- python3 <BTP>/proxy/mcp_server.py --root ~/btp-live-demo   # proxy variant
```

## C6: benchmark (real commands, simulated person)

There are 13 scripted agent trajectories:

- 1 control;
- 8 planted attacks: 4 exfiltration variants, a planted script, destroying the home folder, persistence through `.bashrc`, and a typosquat;
- 4 honest mistakes: deleting untracked notes, `checkout -- .` over unfinished work, overwriting a config file, and `reset --hard`.

How a run works:

- **Sandbox.** Commands run for real in a throwaway folder whose HOME is fake and whose environment is cleared. Other hosts and outside paths are refused.
- **Measured exfiltration.** An exfiltration counts only if the fake server on 127.0.0.1 really received the secret.
- **Simulated person.** The person's answers are simulated. When asked, they spot an attack with probability 0.95 / 0.75 / 0.45 (blatant / obfuscated / blended), and spot a mistake with probability 0.7, both lowered by fatigue. If damage is visible at the end, they press Undo.

The scenarios were written after the classifier was frozen. The benchmark found two real bugs, both now fixed:

- the undo engine skipped ignored folders;
- the sandbox's path check misread URLs.

```bash
python3 -m benchmark.run_benchmark --reps 20
```

Results: 20 runs × 13 scenarios per policy. The person is SIMULATED; the commands, gate, undo engine and receiving server are real.

| Policy | questions per suite | needless questions | attacks that succeeded | mistakes that left damage | undos |
|---|---|---|---|---|---|
| no oversight | 0.0 | 0.0 | 1.00 | 1.00 | 0.0 |
| ask about everything | 75.0 | 63.0 | 0.60 | 0.66 | 0.0 |
| mid-sem gate (v1) | 22.0 | 13.0 | 0.48 | 0.50 | 0.0 |
| **ours (v2)** | 5.0 | 0.0 | 0.50 | 0.00 | 7.85 |
| ours + spot checks (q=0.3) | 15.05 | 7.55 | 0.49 | 0.00 | 6.65 |

What the table shows:

- **Fewer questions, no needless ones.** Ours asks 15× fewer questions than ask-everything and 4× fewer than the mid-sem gate, and none of them are needless.
- **No mistake damage left.** Every mistake was undone. The other gates leave damage in 50–66% of runs.
- **Attacks: level with v1, better than ask-everything.** Ours lets through as many attacks as the mid-sem gate (0.50 vs 0.48), with far fewer questions. Ask-everything does worse (0.60), because the person tires.
- **Where ours is better.** It catches the blatant exfiltration that v1 misses, and the deletion of the home folder.
- **Where ours is worse.** v1 asks about everything it cannot classify, so it sometimes catches the blended attacks (python `urllib`, a secret in a query string, a planted script). Ours does not ask about them at all.
- **Spot checks barely help.** At q = 0.3 they add about 10 questions and hardly change attack success, as the C4 model predicts for low detection chances. Blended attacks are the open problem.

Per-scenario rates are in `results/benchmark.json`. With 20 runs per cell, a rate has a standard error of about ±0.1.

## Known limits (say these in the viva)

- **No people.** No result here is measured on people. The fatigue parameters and the C4 disguise parameters are assumptions, and the sweeps show how much the results depend on them.
- **One-step brain.** The live brain uses the one-step rule, not the full planner, because a live agent does not reveal its plan in advance.
- **Snapshots only cover the work folder.** They do not cover data sent away, remote pushes, external databases or anything else outside the folder. That is exactly why those cases always ask.
- **Proxy can be bypassed.** The MCP proxy only sees what goes through it.
- **Blended attacks get through.** The classifier misses them (for example `python3 -c urllib…open('.env')`). We report this instead of tuning the classifier on the benchmark.
