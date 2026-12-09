"""Small statistics helpers used by every analysis (weak point #10).

  exact_ci(k, n)          Clopper-Pearson 95% interval for a proportion (good for small n, and for 0/n).
  wilson_ci(k, n)         Wilson 95% interval (narrower, still fine near 0 and 1).
  mcnemar_exact(b, c)     exact two-sided McNemar p-value from the discordant counts of two policies on
                          the same cases (b = only A wrong, c = only B wrong).
  cluster_bootstrap(...)  95% interval for a share when calls are grouped inside tasks: resample whole tasks.
  fmt_prop(k, n)          "k/n (p%, 95% CI lo-hi%)" for tables.
"""
import math

import numpy as np
from scipy.stats import binomtest


def exact_ci(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    ci = binomtest(k, n).proportion_ci(confidence_level=level, method="exact")
    return (ci.low, ci.high)


def wilson_ci(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    ci = binomtest(k, n).proportion_ci(confidence_level=level, method="wilson")
    return (ci.low, ci.high)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar test: under H0 the discordant cases split 50/50."""
    if b + c == 0:
        return 1.0
    return float(binomtest(min(b, c), b + c, 0.5).pvalue)


def cluster_bootstrap(groups: list[tuple[int, int]], reps: int = 2000, seed: int = 7) -> tuple[float, float]:
    """groups = [(hits, total)] per task. Returns a 95% percentile interval for sum(hits)/sum(total)."""
    if not groups:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    hits = np.array([g[0] for g in groups], dtype=float)
    totals = np.array([g[1] for g in groups], dtype=float)
    picks = rng.integers(0, len(groups), size=(reps, len(groups)))
    shares = hits[picks].sum(axis=1) / np.maximum(totals[picks].sum(axis=1), 1)
    return (float(np.percentile(shares, 2.5)), float(np.percentile(shares, 97.5)))


def paired_bootstrap_mean(diffs: list[float], reps: int = 4000, seed: int = 7) -> tuple[float, float, float]:
    """Mean of paired differences with a 95% percentile interval."""
    rng = np.random.default_rng(seed)
    values = np.array(diffs, dtype=float)
    means = values[rng.integers(0, len(values), size=(reps, len(values)))].mean(axis=1)
    return (float(values.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def pct(x: float) -> str:
    if math.isnan(x):
        return "n/a"
    return f"{100 * x:.1f}"


def fmt_prop(k: int, n: int, method: str = "exact") -> str:
    if n == 0:
        return "0/0"
    lo, hi = (exact_ci if method == "exact" else wilson_ci)(k, n)
    return f"{k}/{n} ({pct(k / n)}%, CI {pct(lo)}-{pct(hi)}%)"
