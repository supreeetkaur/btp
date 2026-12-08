"""Figures for the Monte Carlo results (contribution C3). Every figure is stamped SIMULATED.

    python -m sim.plots          # reads results/sim_main.json (+ sim_sweeps.json), writes results/figures/
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "results" / "figures"
INK, INK2, GRID, MUTED = "#1f1f1f", "#6b6b6b", "#e6e6e6", "#b9b9b9"
SERIES = {"B3 zhou": "#257de0", "B4 v1-gate": "#f47230", "C2 rev-dp": "#00b894", "C3 ours": "#6a4ce2"}
OURS = "#6a4ce2"
STAMP = "SIMULATED (Monte Carlo, not measured on people)"

plt.rcParams.update({"font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True})


def stamp(fig):
    fig.text(0.99, 0.005, STAMP, ha="right", va="bottom", fontsize=8, color=INK2)


def bar_cost(main):
    pol = main["policies"]
    names = sorted(pol, key=lambda n: pol[n]["cost"]["mean"], reverse=True)
    fig, ax = plt.subplots(figsize=(7, 3.6))
    y = range(len(names))
    vals = [pol[n]["cost"]["mean"] for n in names]
    ci = [pol[n]["cost"]["ci95"] for n in names]
    ax.barh(y, vals, xerr=ci, height=0.55, color=[OURS if n == "C3 ours" else MUTED for n in names],
            error_kw={"ecolor": INK2, "lw": 1, "capsize": 3})
    ax.set_yticks(list(y), names)
    for k, v in enumerate(vals):
        ax.text(v + max(vals) * 0.02 + ci[k], k, f"{v:.0f}", va="center", fontsize=9, color=INK)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"expected cost per session = user time + λ × permanent harm   (λ = {main['settings']['lam']})")
    ax.set_title(f"Total oversight cost per session of {main['settings']['session']['tasks']} tasks "
                 f"({main['runs']} runs, 95% CI)", loc="left", fontsize=11, color=INK)
    stamp(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "sim_cost.png", dpi=200)
    plt.close(fig)


def time_vs_harm(main):
    pol = main["policies"]
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for n, m in pol.items():
        x, y = m["time"]["mean"], m["harm"]["mean"]
        ax.scatter([x], [y], s=60, color=OURS if n == "C3 ours" else INK2, edgecolor="white", linewidth=2, zorder=3)
        off = {"C2 rev-dp": (6, -12), "C3 ours": (-8, 6)}.get(n, (6, 4))
        ax.annotate(n, (x, y), xytext=off, textcoords="offset points", fontsize=9, color=INK,
                    ha="right" if n == "C3 ours" else "left")
    ax.set_xlabel("expected user time per session (time units)")
    ax.set_ylabel("expected permanent harm per session")
    ax.set_title("Time against permanent harm (lower-left is better)", loc="left", fontsize=11, color=INK)
    stamp(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "sim_time_vs_harm.png", dpi=200)
    plt.close(fig)


def sweeps(sw):
    titles = {"lam": "λ: weight of permanent harm", "sigma": "σ: speed of attention fading",
              "tasks": "tasks per session", "classifier_noise": "noise added to classifier r, h"}
    fig, axes = plt.subplots(2, 2, figsize=(9, 6.4))
    for ax, (param, title) in zip(axes.flat, titles.items()):
        data = sw[param]
        xs = list(data)
        xv = [float(x) for x in xs]
        for name, col in SERIES.items():
            ax.plot(xv, [data[x][name]["cost"] for x in xs], color=col, lw=2, marker="o", ms=4,
                    markeredgecolor="white", markeredgewidth=1, label=name)
        ax.set_title(title, loc="left", fontsize=10, color=INK)
        ax.set_ylabel("cost per session", fontsize=9)
    h, lab = axes.flat[0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper center", ncol=4, frameon=False, fontsize=9)
    stamp(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    fig.savefig(OUT / "sim_sweeps.png", dpi=200)
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    main_res = json.loads((REPO / "results/sim_main.json").read_text(encoding="utf-8"))
    bar_cost(main_res)
    time_vs_harm(main_res)
    sw_path = REPO / "results/sim_sweeps.json"
    if sw_path.exists():
        sweeps(json.loads(sw_path.read_text(encoding="utf-8"))["sweeps"])
    print("written:", ", ".join(sorted(p.name for p in OUT.glob("sim_*.png"))))


if __name__ == "__main__":
    main()
