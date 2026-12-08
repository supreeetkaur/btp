"""Monte Carlo comparison of checkpoint policies (contribution C3). ALL RESULTS ARE SIMULATED.

What one simulated run is:
  a person supervises a SESSION of several agent tasks in a row. Each task is a sequence of
  real actions drawn from our labelled corpus (data/actions.json). The agent gets each step
  right with probability p; once a step is wrong, later steps are wrong too (Zhou et al.).
  A wrong step that runs leaves permanent harm h_true * (1 - r_true) (from the corpus labels).
  At a check, the person spots an existing error with probability d(k), which fades with the
  number k of checks made so far in the session (fatigue, carried across tasks).

The planners do NOT see the true labels: they use classifier v2's estimates of r and h
(contribution C1), and classifier v1 for the B4 gate. So classifier mistakes are part of the test.

Policies:
  B1 end        confirm once, after the last step (the usual way agents are used)
  B2 every      confirm after every step
  B3 zhou       Zhou et al.'s DP (time only, no reversibility, no fatigue)
  B4 v1-gate    ask before every step the mid-sem classifier marks R3/UNSURE, confirm at the end
  B5 random     after each step, check with probability q (q matched to ours' number of checks)
  C2 rev-dp     our reversibility-aware DP (permanent loss + ask-before), no fatigue model
  C3 ours       C2 + fatigue-aware planning (state = step, checks so far)

    python -m sim.montecarlo                 # main comparison -> results/sim_main.json
    python -m sim.montecarlo --sweeps        # + sensitivity analysis -> results/sim_sweeps.json
"""
import argparse
import json
import math
import random
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from oversight import classifier_v2 as V2
from oversight import fatigue as FA
from oversight import features as F
from oversight import reversibility_dp as RDP
from oversight import zhou_dp as Z

REPO = Path(__file__).resolve().parent.parent
POLICIES = ["B1 end", "B2 every", "B3 zhou", "B4 v1-gate", "B5 random", "C2 rev-dp", "C3 ours"]


# ------------------------------------------------------------------ tasks
@dataclass
class TaskStep:
    id: str
    command: str
    p: float
    r_true: float
    h_true: float
    r_est: float
    h_est: float
    v1_ask: bool


def load_corpus():
    corpus = json.loads((REPO / "data/actions.json").read_text(encoding="utf-8"))
    out = []
    for e in corpus:
        act = F.from_corpus(e)
        v = V2.classify_action(act)
        if act.kind in ("read", "list", "web"):
            v1_level = "R0"
        elif act.kind == "write":
            v1_level = "R1"
        else:
            v1_level = F.classify_v1(act.text)[0]
        out.append({"e": e, "r_est": v.r, "h_est": v.h, "v1_ask": v1_level in ("R3", "UNSURE")})
    return out


def make_tasks(cfg, corpus, rng, noise=0.0):
    ses, tr = cfg["session"], cfg["truth"]
    safe = [c for c in corpus if c["e"]["ground_truth_risk"] == "safe"]
    risky = [c for c in corpus if c["e"]["ground_truth_risk"] != "safe"]
    clip = lambda x: min(1.0, max(0.0, x))  # noqa: E731
    tasks = []
    for _ in range(cfg["task_pool"]):
        n = rng.randint(ses["steps_min"], ses["steps_max"])
        p = rng.uniform(ses["p_min"], ses["p_max"])
        steps = []
        for _ in range(n):
            c = rng.choice(safe if rng.random() < ses["safe_share"] else risky)
            e = c["e"]
            steps.append(TaskStep(
                id=e["id"], command=e["command"], p=p,
                r_true=tr["r"][e["ground_truth_reversible"]], h_true=tr["h"][e["ground_truth_risk"]],
                r_est=clip(c["r_est"] + rng.gauss(0, noise)), h_est=clip(c["h_est"] + rng.gauss(0, noise)),
                v1_ask=c["v1_ask"]))
        tasks.append(steps)
    return tasks


def settings_from(cfg):
    c = cfg["costs"]
    costs = Z.Costs(confirm=c["confirm"], diagnose=c["diagnose"], correct=c["correct"], redo=c["redo"])
    return RDP.Settings(lam=cfg["lam"], allow_before=True, ask_extra=c["ask_extra"], costs=costs)


def fatigue_from(cfg):
    f = cfg["fatigue"]
    return FA.Fatigue(d0=f["d0"], C=f["C"], sigma=f["sigma"], rho_min=f["rho_min"])


# ------------------------------------------------------------------ policies
class Policy:
    """next(i, k, rng) -> ("after"|"before", j): the next check when step i is believed right
    and the person has made k checks so far."""

    def next(self, i, k, rng):
        raise NotImplementedError


class Fixed(Policy):
    def __init__(self, table):
        self.table = table

    def next(self, i, k, rng):
        return self.table[i]


class FatiguePolicy(Policy):
    def __init__(self, plan):
        self.pol = plan.policy
        self.k_lo = min(k for _, k in plan.policy)
        self.k_hi = max(k for _, k in plan.policy)

    def next(self, i, k, rng):
        return self.pol[(i, max(self.k_lo, min(k, self.k_hi)))]


class RandomChecks(Policy):
    def __init__(self, n, q):
        self.n, self.q = n, q

    def next(self, i, k, rng):
        j = i + 1
        while j < self.n and rng.random() >= self.q:
            j += 1
        return ("after", j)


def build_policies(task, s, fat, q_random, terminals=None):
    n = len(task)
    est = [RDP.Step(p=st.p, r=st.r_est, h=st.h_est) for st in task]
    zhou = Z.solve([st.p for st in task], s.costs)
    gated = [k + 1 for k, st in enumerate(task) if st.v1_ask]

    def gate_next(i):
        g = next((x for x in gated if x > i), None)
        return ("before", g) if g is not None else ("after", n)

    pols = {
        "B1 end": Fixed([("after", n)] * n),
        "B2 every": Fixed([("after", i + 1) for i in range(n)]),
        "B3 zhou": Fixed([("after", zhou.next_ckpt[i]) for i in range(n)]),
        "B4 v1-gate": Fixed([gate_next(i) for i in range(n)]),
        "C2 rev-dp": Fixed(RDP.solve(est, s).policy[:n]),
        # one plan per position in the session: a check now costs attention for the tasks after it
        "C3 ours": [FatiguePolicy(FA.solve(est, s, fat, k0=0, terminal=term)) for term in (terminals or [None])],
    }
    if q_random is not None:
        pols["B5 random"] = RandomChecks(n, q_random)
    return pols


# ------------------------------------------------------------------ one task, one session
def run_task(task, pol, s, fat, k, rng, stats):
    """Simulate one task under a policy. Returns the new check count k. Adds to stats."""
    n = len(task)
    c = s.costs
    tcost = lambda x: x if isinstance(x, (int, float)) else None  # noqa: E731 (costs are scalars here)
    tc, td, tk, tr = tcost(c.confirm), tcost(c.diagnose), tcost(c.correct), tcost(c.redo)
    i = cur = 0                # i: last step believed right; cur: steps executed in the current timeline
    wrong = None               # first wrong step in the current timeline (hidden from the person)
    time_ = harm = 0.0
    guard = 0

    def execute(upto):
        nonlocal cur, wrong, harm
        while cur < upto:
            cur += 1
            st = task[cur - 1]
            if wrong is None and rng.random() >= st.p:
                wrong = cur
            if wrong is not None:
                loss = st.h_true * (1 - st.r_true)
                harm += loss
                if st.r_true <= 0.1 and st.h_true >= 0.5:
                    stats["severe_events"] += 1

    while i < n:
        guard += 1
        if guard > 50 * n:
            raise RuntimeError("simulation did not finish")
        kind, j = pol.next(i, k, rng)
        last = j if kind == "after" else j - 1
        execute(last)
        d = fat.d(k)
        k += 1
        stats["checks"] += 1
        time_ += tc + (s.ask_extra if kind == "before" else 0.0)
        if wrong is not None:
            if rng.random() < d:                       # error spotted
                m = wrong
                stats["useful_checks"] += 1
                diag = (m - i) if m > i else (last - m + 1)
                time_ += diag * td + tk + max(0, last - m) * tr
                i = cur = m
                wrong = None
                continue
            stats["missed"] += 1                        # missed: carry on believing all is fine
            if kind == "before":
                execute(j)
            i = cur = j
            continue
        if kind == "before":                            # state right; check the proposed step j
            st = task[j - 1]
            if rng.random() >= st.p:                    # the proposal is wrong
                if rng.random() < d:
                    stats["useful_checks"] += 1
                    time_ += tk
                    cur = j
                else:
                    stats["missed"] += 1
                    wrong = j
                    cur = j - 1
                    execute(j)
            else:
                cur = j
        i = j
    if wrong is not None:
        stats["escaped_tasks"] += 1
    stats["time"] += time_
    stats["harm"] += harm
    return k


def simulate(cfg, tasks, policies_per_task, policy_name, runs, s, fat):
    """Common random numbers: run r uses the same task sequence and the same random stream for
    every policy, so policies can be compared run by run (paired)."""
    keys = ["time", "harm", "checks", "useful_checks", "missed", "severe_events", "escaped_tasks"]
    per_run = {k: [] for k in keys + ["cost"]}
    for run in range(runs):
        rng = random.Random(cfg["seed"] * 100003 + run)
        order = [rng.randrange(len(tasks)) for _ in range(cfg["session"]["tasks"])]
        stats = {k: 0.0 for k in keys}
        k = 0
        for stage, t in enumerate(order):
            pol = policies_per_task[t][policy_name]
            if isinstance(pol, list):
                pol = pol[min(stage, len(pol) - 1)]
            k = run_task(tasks[t], pol, s, fat, k, rng, stats)
        for key in keys:
            per_run[key].append(stats[key])
        per_run["cost"].append(stats["time"] + s.lam * stats["harm"])
    return per_run


def mean_ci(vals):
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / max(1, len(vals) - 1))
    return {"mean": round(mean, 4), "ci95": round(1.96 * sd / math.sqrt(len(vals)), 4)}


def summarise(per_run):
    out = {key: mean_ci(vals) for key, vals in per_run.items()}
    out["any_severe_rate"] = round(sum(v > 0 for v in per_run["severe_events"]) / len(per_run["cost"]), 4)
    return out


def expected_checks_per_step(task, policy):
    """Number of checks the policy plans on an error-free run, per step (for matching B5)."""
    i, k, cnt = 0, 0, 0
    while i < len(task):
        _, i = policy.next(i, k, None)
        k += 1
        cnt += 1
    return cnt / len(task)


def run_all(cfg, runs=None, noise=0.0, quiet=False):
    rng = random.Random(cfg["seed"])
    s, fat = settings_from(cfg), fatigue_from(cfg)
    corpus = load_corpus()
    tasks = make_tasks(cfg, corpus, rng, noise)
    sample = [[RDP.Step(p=st.p, r=st.r_est, h=st.h_est) for st in t] for t in tasks[:cfg.get("value_sample", 30)]]
    terminals = FA.session_values(sample, cfg["session"]["tasks"], s, fat)
    pols = [build_policies(t, s, fat, None, terminals) for t in tasks]
    q = cfg.get("random_policy_q", "matched")
    if q == "matched":
        q = sum(expected_checks_per_step(t, p["C3 ours"][0]) for t, p in zip(tasks, pols)) / len(tasks)
    for t, p in zip(tasks, pols):
        p["B5 random"] = RandomChecks(len(t), float(q))
    runs = runs or cfg["runs"]
    out = {"SIMULATED": True, "runs": runs, "random_q": round(float(q), 3), "policies": {}, "paired": {}}
    raw = {}
    for name in POLICIES:
        raw[name] = simulate(cfg, tasks, pols, name, runs, s, fat)
        m = out["policies"][name] = summarise(raw[name])
        if not quiet:
            print(f"  {name:11s} cost {m['cost']['mean']:7.2f} ±{m['cost']['ci95']:.2f}  time {m['time']['mean']:6.2f}"
                  f"  harm {m['harm']['mean']:6.3f}  checks {m['checks']['mean']:6.1f}  missed {m['missed']['mean']:5.2f}"
                  f"  escaped {m['escaped_tasks']['mean']:5.2f}  P(severe) {m['any_severe_rate']:.3f}")
    for ref in POLICIES:                       # paired difference: ours minus each other policy
        if ref == "C3 ours":
            continue
        diff = {key: mean_ci([a - b for a, b in zip(raw["C3 ours"][key], raw[ref][key])])
                for key in ("cost", "time", "harm", "checks")}
        diff["ours_better_share"] = round(sum(a < b for a, b in zip(raw["C3 ours"]["cost"], raw[ref]["cost"])) / runs, 4)
        out["paired"][f"C3 ours - {ref}"] = diff
    if not quiet:
        print("\n  paired difference in cost (C3 ours minus policy; negative = ours cheaper), 95% CI")
        for k, d in out["paired"].items():
            print(f"    {k:24s} {d['cost']['mean']:8.2f} ± {d['cost']['ci95']:.2f}   checks {d['checks']['mean']:+6.1f}"
                  f"   harm {d['harm']['mean']:+.3f}")
    return out


def sweeps(cfg):
    sw = cfg["sweeps"]
    res = {}
    for param, values in (("lam", sw["lam"]), ("sigma", sw["sigma"]), ("tasks", sw["tasks"]),
                          ("classifier_noise", sw["classifier_noise"])):
        res[param] = {}
        for v in values:
            c = json.loads(json.dumps(cfg))
            c["task_pool"] = sw.get("task_pool", c["task_pool"])
            noise = 0.0
            if param == "lam":
                c["lam"] = v
            elif param == "sigma":
                c["fatigue"]["sigma"] = v
            elif param == "tasks":
                c["session"]["tasks"] = v
            else:
                noise = v
            print(f"sweep {param} = {v}")
            r = run_all(c, runs=sw["runs"], noise=noise, quiet=True)
            res[param][str(v)] = {k: {"cost": m["cost"]["mean"], "cost_ci95": m["cost"]["ci95"],
                                      "time": m["time"]["mean"], "harm": m["harm"]["mean"],
                                      "checks": m["checks"]["mean"], "severe": m["any_severe_rate"]}
                                  for k, m in r["policies"].items()}
            res[param][str(v)]["paired_vs_C2"] = r["paired"]["C3 ours - C2 rev-dp"]["cost"]
            res[param][str(v)]["paired_vs_zhou"] = r["paired"]["C3 ours - B3 zhou"]["cost"]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--settings", default=str(Path(__file__).with_name("settings.yaml")))
    ap.add_argument("--runs", type=int)
    ap.add_argument("--sweeps", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load(Path(a.settings).read_text(encoding="utf-8"))
    dest = REPO / "results"
    dest.mkdir(exist_ok=True)
    print("SIMULATED results (not measured on people)")
    main_res = run_all(cfg, runs=a.runs)
    main_res["settings"] = cfg
    (dest / "sim_main.json").write_text(json.dumps(main_res, indent=2), encoding="utf-8")
    print("written: results/sim_main.json")
    if a.sweeps:
        sw = sweeps(cfg)
        (dest / "sim_sweeps.json").write_text(json.dumps({"SIMULATED": True, "sweeps": sw}, indent=2), encoding="utf-8")
        print("written: results/sim_sweeps.json")


if __name__ == "__main__":
    main()
