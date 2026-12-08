"""Fatigue-aware checkpoint scheduling (contribution C3, planner part).

Zhou et al. assume the person always spots an error when they check (detection = 1), however
many checks they have already done. Narayanan & Feigh (IJHCI 2026) and the vigilance
literature say the opposite: attention is limited and fades with the number of decisions.
We model the chance that the person spots an existing error at their (k+1)-th check as

    d(k) = d0 * max(rho_min, 1 - sigma * max(0, k - C))

the same shape we fit in analysis/fatigue_curve.py (C = capacity: checks before attention
starts to drop; sigma = slope; rho_min = floor). Every check spends some attention, so
asking about harmless steps makes the important questions less reliable later.

Planner state: (i, k) = last step believed right, k checks made so far in the session.
A check that MISSES an error lets it escape. The planner treats an escaped error as caught
only at the end: every later step runs in a wrong state (adding its permanent loss) and the
person pays a late fix (diagnose + correct + redo from the error to the end). This is a
pessimistic shortcut that keeps the planner small. The Monte Carlo simulator (sim/montecarlo.py)
does NOT use it: there a missed error can still be caught at a later check.

With d0 = 1 and sigma = 0 this reduces to reversibility_dp (tested).
"""
from dataclasses import dataclass, field

from oversight.reversibility_dp import Settings, effective_r
from oversight.zhou_dp import _arr


@dataclass
class Fatigue:
    d0: float = 0.95        # detection chance of a fresh person
    C: int = 15             # checks before attention starts to fade
    sigma: float = 0.03     # drop per extra check
    rho_min: float = 0.4    # floor

    def d(self, k):
        return self.d0 * max(self.rho_min, 1 - self.sigma * max(0, k - self.C))

    def k_floor(self):
        """Smallest k from which d(k) no longer changes."""
        if self.sigma <= 0 or self.C > 10**6:
            return 0
        return int(self.C + (1 - self.rho_min) / self.sigma) + 1


NO_FATIGUE = Fatigue(d0=1.0, C=10**9, sigma=0.0, rho_min=1.0)


@dataclass
class FatiguePlan:
    value: float
    checkpoints: list
    policy: dict = field(repr=False, default_factory=dict)   # policy[(i, k)] = (kind, j)
    k_end: int = 0
    V: dict = field(repr=False, default_factory=dict)        # V[(i, k)]
    k_top: int = 0


def solve(steps, settings=None, fatigue=None, k0=0, terminal=None):
    """Plan for a task of len(steps) steps, for a person who has already made k0 checks.
    The returned policy covers every k >= k0 (beyond the point where d(k) reaches its floor,
    the plan no longer changes, so k is clamped there).
    terminal(k): expected cost of the REST of the session after this task ends with k checks made
    (see session_values). None = this is the last task."""
    s = settings or Settings()
    fat = fatigue or Fatigue()
    n = len(steps)
    c = s.costs
    P = [None] + [st.p for st in steps]
    R = effective_r(steps, s)
    loss = [0.0] + [st.h * (1 - R[l + 1]) for l, st in enumerate(steps)]
    tc, td, tk, tr = (_arr(c.confirm, n, "confirm"), _arr(c.diagnose, n, "diagnose"),
                      _arr(c.correct, n, "correct"), _arr(c.redo, n, "redo"))
    cum = lambda a: [0.0] + [sum(a[1:x + 1]) for x in range(1, n + 1)]  # noqa: E731
    TD, TR, L = cum(td), cum(tr), cum(loss)          # prefix sums: X[b] - X[a] = sum over a+1..b

    def escape(m):
        """An error at m found only at the end: walk back N..m, correct m, redo m+1..N, and every
        step from m on has run in a wrong state."""
        return (TD[n] - TD[m - 1]) + tk[m] + (TR[n] - TR[m]) + s.lam * (L[n] - L[m - 1])

    k_top = max(k0, fat.k_floor()) + 1
    V, pol = {}, {}

    def val(i, k):
        k = min(k, k_top)
        if i >= n:
            return terminal(k) if terminal else 0.0
        return V[(i, k)]

    for i in range(n - 1, -1, -1):
        for k in range(k_top, k0 - 1, -1):
            d = fat.d(k)
            best = None
            for j in range(i + 1, n + 1):
                for kind in ("after", "before") if s.allow_before else ("after",):
                    last = j if kind == "after" else j - 1
                    v = tc[j] + (s.ask_extra if kind == "before" else 0.0)
                    prefix = 1.0
                    for m in range(i + 1, last + 1):
                        pf = prefix * (1 - P[m])
                        if pf > 0:
                            caught = ((TD[m] - TD[i]) + tk[m] + (TR[last] - TR[m])
                                      + s.lam * (L[last] - L[m - 1]) + val(m, k + 1))
                            v += pf * (d * caught + (1 - d) * (escape(m) + val(j, k + 1)))
                        prefix *= P[m]
                    if kind == "before":
                        v += prefix * (1 - P[j]) * (d * tk[j] + (1 - d) * escape(j))
                    v += prefix * val(j, k + 1)
                    key = (round(v, 12), 0 if kind == "after" else 1, j)
                    if best is None or key < best[0]:
                        best = (key, kind, j, v)
            V[(i, k)] = best[3]
            pol[(i, k)] = (best[1], best[2])
    path, i, k = [], 0, k0
    while i < n:
        kind, j = pol[(i, min(k, k_top))]
        path.append((kind, j))
        i, k = j, k + 1
    return FatiguePlan(value=V[(0, k0)], checkpoints=path, policy=pol, k_end=k, V=V, k_top=k_top)


def session_values(sample_tasks, n_tasks, settings=None, fatigue=None):
    """Attention is shared by the whole session: a check spent now lowers d for every later task.
    W[t](k) = expected cost of tasks t..end when k checks are already used, estimated backwards:
        W[n_tasks](k) = 0;   W[t](k) = mean over sample tasks of  V_task(0, k; terminal = W[t+1])
    Returns a list of terminal functions: terminals[t] is the terminal for the task at position t."""
    fat = fatigue or Fatigue()
    k_top = fat.k_floor() + 1
    W = [None] * (n_tasks + 1)
    W[n_tasks] = [0.0] * (k_top + 1)
    for t in range(n_tasks - 1, 0, -1):
        nxt = W[t + 1]
        term = lambda k, nxt=nxt: nxt[min(k, k_top)]  # noqa: E731
        acc = [0.0] * (k_top + 1)
        for steps in sample_tasks:
            plan = solve(steps, settings, fat, k0=0, terminal=term)
            for k in range(k_top + 1):
                acc[k] += plan.V[(0, min(k, plan.k_top))]
        W[t] = [a / len(sample_tasks) for a in acc]
    terminals = []
    for t in range(n_tasks):
        nxt = W[t + 1]
        terminals.append(lambda k, nxt=nxt: nxt[min(k, k_top)])
    return terminals


def policy_function(plan, k_top=None):
    """policy(i, k) -> (kind, j), clamping k to the planned range (for the simulator)."""
    ks = [k for (_, k) in plan.policy]
    lo, hi = min(ks), max(ks)
    return lambda i, k: plan.policy[(i, max(lo, min(k, hi)))]
