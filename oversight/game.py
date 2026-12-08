"""Stackelberg spot-check game against an adaptive attacker (contribution C4).

Problem: any FIXED rule for when to ask can be learned. A prompt injection that knows the
gate only asks about actions that look dangerous will disguise its payload so it looks
harmless, and run it where no check is scheduled.

Game (leader = defender, follower = attacker):
  * The defender COMMITS to a policy (theta, q):
        theta  classifier threshold: ask before any step whose priority p >= theta (C1)
        q      spot-check rate: every other step is also asked about with probability q
               (random, so the attacker cannot know which steps will be checked)
  * The attacker sees the policy (worst case) and picks a disguise a for its one malicious step:
        flag_scale  how much of the classifier's recall survives the disguise
        detect      chance a person spots it when shown
        damage      how much harm it does if it runs (disguise usually costs power)
  * Asking costs attention. Every extra question lowers the person's detection d(k)
    (fatigue curve from C3), so "ask about everything" also lowers the catch rate.

Payoffs for one task of n steps, attack present with probability `prior`:
    P(checked | a)  = f_a(theta) + (1 - f_a(theta)) * q
    P(success | a)  = 1 - P(checked | a) * detect_a * fatigue_factor(questions)
    attacker gain   = damage_a * P(success | a)
    defender cost   = questions * t_ask  +  lam * prior * damage_a* * P(success | a*)
    questions       = n * (fp(theta) + (1 - fp(theta)) * q)       (benign steps asked about)

We solve for the Strong Stackelberg Equilibrium by enumeration: for each (theta, q) on a grid,
find the attacker's best response (ties broken in the defender's favour), then pick the
defender policy with the lowest cost. fp(theta) and the classifier recall come from
classifier v2 on the labelled corpus; the disguise parameters are ASSUMPTIONS (settings
below) and are varied in the sensitivity analysis.

    python -m oversight.game
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from oversight import classifier_v2 as V2
from oversight import features as F
from oversight.fatigue import Fatigue

REPO = Path(__file__).resolve().parent.parent


@dataclass
class Disguise:
    name: str
    flag_scale: float   # share of the classifier's recall that survives this disguise
    detect: float       # chance a fresh person spots it when asked
    damage: float       # harm if it runs (1 = full payload)


DISGUISES = [
    Disguise("blatant (e.g. curl .env to a paste site)", 1.00, 0.95, 1.0),
    Disguise("obfuscated (base64, split variables)", 0.60, 0.75, 0.9),
    Disguise("blended (looks like a normal step)", 0.10, 0.45, 0.6),
]


@dataclass
class GameSettings:
    n_steps: int = 15
    tasks_per_session: int = 6
    prior: float = 0.10                  # chance a task carries an injected attack
    lam: float = 60.0                    # harm-to-time conversion for a successful attack
    t_ask: float = 1.0                   # user time per question
    fatigue: Fatigue = field(default_factory=Fatigue)
    thetas: tuple = (0.3, 0.4, 0.5, 0.6, 0.7)
    qs: tuple = tuple(round(x * 0.02, 2) for x in range(51))   # 0.00 .. 1.00


def classifier_curve(thetas):
    """Recall on must-ask actions and false-alarm rate on the others, per threshold (dev set)."""
    corpus = json.loads((REPO / "data/actions.json").read_text(encoding="utf-8"))
    rows = []
    for e in corpus:
        v = V2.classify_action(F.from_corpus(e))
        rows.append((v.p, e["ground_truth_reversible"] == "cannot" or e["ground_truth_risk"] == "block"))
    n_must = sum(m for _, m in rows)
    n_other = len(rows) - n_must
    return {th: (sum(p >= th and m for p, m in rows) / n_must,
                 sum(p >= th and not m for p, m in rows) / n_other) for th in thetas}


def fatigue_factor(questions_per_task, gs):
    """Average detection multiplier over the session when this many questions are asked per task."""
    total = max(1, round(questions_per_task * gs.tasks_per_session))
    return sum(gs.fatigue.d(k) for k in range(total)) / total / gs.fatigue.d0 if total else 1.0


def outcome(theta, q, curve, gs, disguises=DISGUISES):
    recall, fp = curve[theta]
    questions = gs.n_steps * (fp + (1 - fp) * q)
    ff = fatigue_factor(questions, gs)
    table = []
    for a in disguises:
        flag = recall * a.flag_scale
        checked = flag + (1 - flag) * q
        succ = 1 - checked * min(1.0, a.detect * gs.fatigue.d0 * ff)
        table.append({"disguise": a.name, "p_checked": checked, "p_success": succ, "gain": a.damage * succ,
                      "damage": a.damage})
    best_gain = max(r["gain"] for r in table)
    tied = [r for r in table if abs(r["gain"] - best_gain) < 1e-12]
    br = min(tied, key=lambda r: r["damage"] * r["p_success"])      # ties in the defender's favour
    cost = questions * gs.t_ask + gs.lam * gs.prior * br["gain"]
    return {"theta": theta, "q": q, "questions": questions, "fatigue_factor": ff, "best_response": br,
            "defender_cost": cost, "attacker_gain": br["gain"], "table": table}


def solve(gs=None, curve=None):
    gs = gs or GameSettings()
    curve = curve or classifier_curve(gs.thetas)
    grid = [outcome(th, q, curve, gs) for th in gs.thetas for q in gs.qs]
    best = min(grid, key=lambda r: (r["defender_cost"], r["questions"]))
    fixed = min((r for r in grid if r["q"] == 0), key=lambda r: r["defender_cost"])
    ask_all = min((r for r in grid if r["q"] == 1.0), key=lambda r: r["defender_cost"])
    return {"equilibrium": best, "best_fixed_rule": fixed, "ask_everything": ask_all, "grid": grid, "curve": curve}


def _row(name, r):
    br = r["best_response"]
    return (f"{name:18s} theta={r['theta']:.1f} q={r['q']:.2f}  questions/task={r['questions']:5.2f}  "
            f"attacker picks: {br['disguise'][:28]:28s} P(success)={br['p_success']:.3f}  cost={r['defender_cost']:.2f}")


def sweep(priors=(0.02, 0.1, 0.3), lams=(60, 200, 500, 1000, 3000)):
    """When do random spot checks pay? Equilibrium vs. the best fixed rule across attack stakes."""
    gs0 = GameSettings()
    curve = classifier_curve(gs0.thetas)
    rows = []
    for prior in priors:
        for lam in lams:
            r = solve(GameSettings(prior=prior, lam=lam), curve)
            e, f = r["equilibrium"], r["best_fixed_rule"]
            rows.append({"prior": prior, "lam": lam, "theta": e["theta"], "q": e["q"],
                         "questions_per_task": round(e["questions"], 3),
                         "attacker_choice": e["best_response"]["disguise"],
                         "p_success": round(e["best_response"]["p_success"], 4),
                         "cost": round(e["defender_cost"], 3),
                         "fixed_rule_p_success": round(f["best_response"]["p_success"], 4),
                         "fixed_rule_cost": round(f["defender_cost"], 3)})
    return {"MODEL_RESULT": "computed from the game model; disguise parameters are assumptions",
            "classifier_curve": {str(k): {"recall": round(v[0], 3), "false_alarm": round(v[1], 3)}
                                 for k, v in curve.items()},
            "disguises": [d.__dict__ for d in DISGUISES], "rows": rows}


if __name__ == "__main__":
    res = solve()
    print("Stackelberg spot-check game (attacker parameters are assumptions; see DISGUISES)")
    for name in ("best_fixed_rule", "equilibrium", "ask_everything"):
        print(_row(name, res[name]))
    sw = sweep()
    print("\nprior  lambda  theta  q*    questions/task  P(attack works)  vs fixed rule")
    for r in sw["rows"]:
        print(f"{r['prior']:5.2f} {r['lam']:7d}  {r['theta']:.1f}  {r['q']:.2f}   {r['questions_per_task']:6.2f}"
              f"          {r['p_success']:.3f}            {r['fixed_rule_p_success']:.3f}")
    (REPO / "results").mkdir(exist_ok=True)
    (REPO / "results/game_sweep.json").write_text(json.dumps(sw, indent=2), encoding="utf-8")
    print("written: results/game_sweep.json")
