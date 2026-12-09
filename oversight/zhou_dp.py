"""Re-implementation of Zhou et al. (CHI 2026), "When should users check?" (contribution C2, part 1).

Their model (CDCR = Confirm, Diagnose, Correct, Redo):
  * the agent runs steps 1..N; step m is right with probability p[m];
    once a step is wrong, every later step is wrong too (errors propagate);
  * at a checkpoint j the user confirms the state (cost t_confirm[j]);
  * if something went wrong, the user diagnoses back to the first wrong step m,
    corrects it (t_correct[m]) and the agent redoes the steps after it (t_redo).

Expected user time when everything up to step i is known to be right and the next check is
after step j (Eq. 1 in the paper, in our own words):

  T[i,j] = t_confirm[j]
         + P(steps i+1..j all right) * V[j]
         + sum over m = i+1..j of  P(first error at m) * (
               sum_{k=i+1..m} t_diagnose[k]  +  t_correct[m]  +  sum_{k=m+1..j} t_redo[k]  +  V[m] )

  V[i] = min over j > i of T[i,j],   V[N] = 0,    answer = V[0]
  P(first error at m) = p[i+1] * ... * p[m-1] * (1 - p[m])

After the correction, step m is known to be right, so planning restarts from m (V[m]); the
redone steps m+1..j are not checked yet and are covered by that new plan.

Index note: Eq. 1 and Algorithm 1 in the paper write the restart index differently (m-1 vs m+1).
We checked the variants numerically against their Figure 5 example
(N=5, p=[.7,.7,.9,.85,.85], all costs 1): only this reading gives their reported 5.78
(T[0,2] = 5.7828). See tests/test_zhou_dp.py.

    python -m oversight.zhou_dp
"""
from dataclasses import dataclass, field


def _arr(x, n, name):
    """Accept a number (same cost for every step) or a list of n values (steps 1..n)."""
    if isinstance(x, (int, float)):
        return [None] + [float(x)] * n
    if len(x) != n:
        raise ValueError(f"{name}: expected {n} values, got {len(x)}")
    return [None] + [float(v) for v in x]


@dataclass
class Costs:
    confirm: object = 1.0
    diagnose: object = 1.0
    correct: object = 1.0
    redo: object = 1.0


@dataclass
class Plan:
    value: float                  # expected user time from the start (V[0])
    checkpoints: list             # checkpoints if no error happens: [j1, j2, ..., N]
    next_ckpt: list               # next_ckpt[i] = best next checkpoint when i is the last verified step
    V: list                       # V[i] for i = 0..N
    T: dict = field(repr=False, default_factory=dict)   # T[(i, j)]


def solve(p, costs=None):
    """p: success probability of each step, steps 1..N (a list of N numbers)."""
    n = len(p)
    c = costs or Costs()
    P = [None] + [float(v) for v in p]
    tc, td, tk, tr = (_arr(c.confirm, n, "confirm"), _arr(c.diagnose, n, "diagnose"),
                      _arr(c.correct, n, "correct"), _arr(c.redo, n, "redo"))
    V = [0.0] * (n + 1)
    nxt = [None] * (n + 1)
    T = {}
    for i in range(n - 1, -1, -1):
        for j in range(i + 1, n + 1):
            v = tc[j]
            prefix = 1.0                     # P(steps i+1..m-1 all right)
            for m in range(i + 1, j + 1):
                p_first = prefix * (1 - P[m])
                if p_first > 0:
                    diag = sum(td[k] for k in range(i + 1, m + 1))
                    redo = sum(tr[k] for k in range(m + 1, j + 1))
                    v += p_first * (diag + tk[m] + redo + V[m])
                prefix *= P[m]
            v += prefix * V[j]              # prefix is now P(all of i+1..j right)
            T[(i, j)] = v
        nxt[i] = min(range(i + 1, n + 1), key=lambda j: (T[(i, j)], j))
        V[i] = T[(i, nxt[i])]
    return Plan(value=V[0], checkpoints=follow(nxt, n), next_ckpt=nxt, V=V, T=T)


def follow(nxt, n, start=0):
    path, i = [], start
    while i < n:
        i = nxt[i]
        path.append(i)
    return path


def expected_time(p, checkpoints, costs=None):
    """Expected user time of a FIXED checkpoint set (used for baselines such as 'confirm at end'
    or 'confirm every step'). After a correction at m, checking resumes at the next fixed
    checkpoint after m."""
    n = len(p)
    cps = sorted(set(checkpoints) | {n})
    c = costs or Costs()
    P = [None] + [float(v) for v in p]
    tc, td, tk, tr = (_arr(c.confirm, n, "confirm"), _arr(c.diagnose, n, "diagnose"),
                      _arr(c.correct, n, "correct"), _arr(c.redo, n, "redo"))
    E = [0.0] * (n + 1)
    nxt = lambda i: next(j for j in cps if j > i)  # noqa: E731
    for i in range(n - 1, -1, -1):
        j = nxt(i)
        v, prefix = tc[j], 1.0
        for m in range(i + 1, j + 1):
            p_first = prefix * (1 - P[m])
            if p_first > 0:
                v += p_first * (sum(td[k] for k in range(i + 1, m + 1)) + tk[m]
                                + sum(tr[k] for k in range(m + 1, j + 1)) + E[m])
            prefix *= P[m]
        E[i] = v + prefix * E[j]
    return E[0]


class BetaEstimate:
    """Online estimate of a step's success probability (Beta-Bernoulli), as in the paper:
    start from a prior, update after each confirmed step."""

    def __init__(self, a=1.0, b=1.0):
        self.a, self.b = a, b

    def update(self, correct):
        if correct:
            self.a += 1
        else:
            self.b += 1

    @property
    def mean(self):
        return self.a / (self.a + self.b)


if __name__ == "__main__":
    p = [0.7, 0.7, 0.9, 0.85, 0.85]
    plan = solve(p)
    print(f"Figure 5 example: expected time {plan.value:.4f}, checkpoints {plan.checkpoints}")
    print("next checkpoint from each verified step:", {i: plan.next_ckpt[i] for i in range(len(p))})
    print(f"confirm only at end: {expected_time(p, [5]):.4f}   every step: {expected_time(p, [1,2,3,4,5]):.4f}")
