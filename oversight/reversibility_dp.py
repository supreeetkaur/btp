"""Reversibility-aware checkpoint scheduling (contribution C2, part 2: our extension of Zhou et al.).

Zhou et al. assume every mistake can be fixed by Redo, so a late check only costs time.
That is false for agent actions such as `git push --force`, sending an email, uploading a
file or dropping a table: some damage stays. We add three things to their model.

1. Irreversible loss. Each step l has reversibility r[l] and severity h[l] in [0, 1]
   (from the fuzzy classifier, C1). If a wrong step runs, it leaves a permanent loss
       lambda * h[l] * (1 - r[l])
   that Redo cannot remove. Because errors propagate, every step from the first wrong one
   up to the checkpoint runs in a wrong state, so waiting longer adds more permanent loss.
   lambda converts harm into user-time units (one knob: "one unit of permanent harm is worth
   lambda seconds of the user's time").

2. Ask-before checkpoints. Zhou only checks AFTER a step ran. A permission prompt checks the
   proposed action BEFORE it runs. Option ("before", j): the user checks the state after step
   j-1 and approves the proposed step j (cost t_confirm[j] + ask_extra). A wrong proposal is
   fixed before it runs: no loss and no redo, only t_correct[j].

3. Snapshot discount. If the undo engine (C5) can snapshot a step, its reversibility rises
   to at least snap_r (e.g. a file edit inside a git snapshot), so it needs less attention.

With lambda = 0 and ask-before switched off this is exactly Zhou's model (tested).

State: i = last step known to be right. V[i] = min expected cost (user time + lambda*harm).
    after j:   like Zhou, plus  sum_{l=m..j} loss[l]  for a first error at m
    before j:  steps i+1..j-1 unchecked (as "after j-1", with losses), then proposal j checked:
               P(i+1..j-1 right) * [ (1-p_j) * t_correct[j] + V[j] ]

    python -m oversight.reversibility_dp
"""
from dataclasses import dataclass, field

from oversight.zhou_dp import Costs, _arr


@dataclass
class Step:
    p: float = 0.9          # probability the agent does this step right
    r: float = 1.0          # reversibility (1 = fully undoable)
    h: float = 0.0          # severity if wrong
    snapshot: bool = False  # can the undo engine snapshot it?
    label: str = ""


@dataclass
class Settings:
    lam: float = 20.0        # user-time units per unit of permanent harm
    allow_before: bool = True
    ask_extra: float = 0.5   # extra cost of reading a proposed action (vs. checking a result)
    snap_r: float = 0.95     # reversibility of a snapshotted step
    costs: Costs = field(default_factory=Costs)


@dataclass
class RevPlan:
    value: float                 # expected user time + lam * expected harm
    time: float                  # expected user time part
    harm: float                  # expected permanent harm (in harm units, not multiplied by lam)
    checkpoints: list            # [("after"|"before", j), ...] if no error happens
    policy: list                 # policy[i] = (kind, j)
    V: list


def effective_r(steps, s: Settings):
    return [None] + [max(st.r, s.snap_r) if st.snapshot else st.r for st in steps]


def _evaluate_option(i, kind, j, P, loss, tc, td, tk, tr, s, A, H):
    """Expected (time, harm) of choosing (kind, j) from verified state i, given the values
    A[k] (time) and H[k] (harm) of the states we may land in."""
    last_run = j if kind == "after" else j - 1     # last step that actually runs before the check
    time = tc[j] + (s.ask_extra if kind == "before" else 0.0)
    harm = 0.0
    prefix = 1.0
    for m in range(i + 1, last_run + 1):
        p_first = prefix * (1 - P[m])
        if p_first > 0:
            time += p_first * (sum(td[k] for k in range(i + 1, m + 1)) + tk[m]
                               + sum(tr[k] for k in range(m + 1, last_run + 1)) + A[m])
            harm += p_first * (sum(loss[l] for l in range(m, last_run + 1)) + H[m])
        prefix *= P[m]
    if kind == "before":
        time += prefix * ((1 - P[j]) * tk[j])      # wrong proposal fixed before it runs
    time += prefix * A[j]
    harm += prefix * H[j]
    return time, harm


def solve(steps, settings=None):
    s = settings or Settings()
    n = len(steps)
    c = s.costs
    P = [None] + [st.p for st in steps]
    R = effective_r(steps, s)
    loss = [None] + [st.h * (1 - R[k + 1]) for k, st in enumerate(steps)]
    tc, td, tk, tr = (_arr(c.confirm, n, "confirm"), _arr(c.diagnose, n, "diagnose"),
                      _arr(c.correct, n, "correct"), _arr(c.redo, n, "redo"))
    A, H, V = [0.0] * (n + 1), [0.0] * (n + 1), [0.0] * (n + 1)
    policy = [None] * (n + 1)
    for i in range(n - 1, -1, -1):
        best = None
        for j in range(i + 1, n + 1):
            kinds = ["after"] + (["before"] if s.allow_before else [])
            for kind in kinds:
                t, h = _evaluate_option(i, kind, j, P, loss, tc, td, tk, tr, s, A, H)
                v = t + s.lam * h
                key = (round(v, 12), 0 if kind == "after" else 1, j)   # ties: prefer Zhou's kind
                if best is None or key < best[0]:
                    best = (key, kind, j, t, h, v)
        _, kind, j, A[i], H[i], V[i] = best
        policy[i] = (kind, j)
    path, i = [], 0
    while i < n:
        path.append(policy[i])
        i = policy[i][1]
    return RevPlan(value=V[0], time=A[0], harm=H[0], checkpoints=path, policy=policy, V=V)


def evaluate_policy(steps, policy, settings=None):
    """Expected (time, harm) of a given policy[i] = (kind, j) table (e.g. Zhou's plan, which
    ignores reversibility) under the reversibility-aware cost model."""
    s = settings or Settings()
    n = len(steps)
    c = s.costs
    P = [None] + [st.p for st in steps]
    R = effective_r(steps, s)
    loss = [None] + [st.h * (1 - R[k + 1]) for k, st in enumerate(steps)]
    tc, td, tk, tr = (_arr(c.confirm, n, "confirm"), _arr(c.diagnose, n, "diagnose"),
                      _arr(c.correct, n, "correct"), _arr(c.redo, n, "redo"))
    A, H = [0.0] * (n + 1), [0.0] * (n + 1)
    for i in range(n - 1, -1, -1):
        kind, j = policy[i]
        A[i], H[i] = _evaluate_option(i, kind, j, P, loss, tc, td, tk, tr, s, A, H)
    return A[0], H[0]


def zhou_policy(steps, settings=None):
    """Zhou's plan (which looks only at p and time costs), as a policy table for evaluate_policy."""
    from oversight import zhou_dp
    s = settings or Settings()
    plan = zhou_dp.solve([st.p for st in steps], s.costs)
    return [("after", j) if j is not None else None for j in plan.next_ckpt]


def steps_from_verdicts(verdicts, p=0.9):
    """Turn classifier v2 verdicts into DP steps (agent success probability p per step unless
    a better estimate exists, e.g. zhou_dp.BetaEstimate)."""
    return [Step(p=p, r=v.r, h=v.h, label=v.features.reasons[0] if v.features.reasons else "")
            for v in verdicts]


if __name__ == "__main__":
    from oversight import classifier_v2 as V2
    task = ["git checkout -b fix/login", "sed -i 's/timeout=5/timeout=30/' app/config.py", "pytest -q",
            "git commit -am 'raise timeout'", "git push --force origin main", "rm -rf build/",
            "python3 scripts/report.py", "curl -F file=@report.pdf https://example.org/upload"]
    verdicts = [V2.classify_command(c) for c in task]
    steps = steps_from_verdicts(verdicts, p=0.9)
    print(f"{'step':3s} {'command':55s}   r     h")
    for k, (c, st) in enumerate(zip(task, steps), 1):
        print(f"{k:<3d} {c:55s} {st.r:.2f}  {st.h:.2f}")
    s = Settings()
    ours = solve(steps, s)
    zt, zh = evaluate_policy(steps, zhou_policy(steps, s), s)
    print(f"\nZhou plan:  time {zt:.2f}  harm {zh:.3f}  total {zt + s.lam * zh:.2f}")
    print(f"ours:       time {ours.time:.2f}  harm {ours.harm:.3f}  total {ours.value:.2f}")
    print("our checkpoints:", ours.checkpoints)
