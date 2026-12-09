"""Figures for the end-semester report. Black, white and grey only.
Run from the repository root:  uv run python endsem_report/make_figures.py
All numbers come from the repository (see the comments next to each figure)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon
from pathlib import Path

OUT = Path(__file__).parent / "figs"
OUT.mkdir(exist_ok=True)
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                     "axes.spines.top": False, "axes.spines.right": False})
DARK, MID, LIGHT = "#333333", "#888888", "#cccccc"


def save(fig, name):
    fig.savefig(OUT / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def labels(ax, bars, fmt="{:g}"):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(b.get_height()),
                ha="center", va="bottom", fontsize=9)


# ---------------------------------------------------------------- Fig: architecture
def box(ax, x, y, w, h, text, fill="white", fs=8.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="square,pad=0", fc=fill, ec="black", lw=1))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs)


def arrow(ax, x1, y1, x2, y2, text=""):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", lw=1))
    if text:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.12, text, ha="center", fontsize=7.5)


fig, ax = plt.subplots(figsize=(10, 4.2))
ax.set_xlim(0, 10.6); ax.set_ylim(0, 4.4); ax.axis("off")
box(ax, 0.05, 1.8, 1.1, 0.8, "AI coding\nagent")
box(ax, 1.55, 1.8, 1.45, 0.8, "Reviewer\n(checks Git and\nworkspace state)", fill="#eeeeee")
box(ax, 3.4, 1.8, 1.45, 0.8, "Fuzzy classifier\n(R, U, S, X, D\n-> priority)", fill="#eeeeee")
ax.add_patch(Polygon([[5.3, 2.2], [5.8, 2.7], [6.3, 2.2], [5.8, 1.7]], fc="white", ec="black"))
ax.text(5.8, 2.2, "Decision", ha="center", va="center", fontsize=8)
box(ax, 6.8, 3.25, 1.6, 0.7, "routine:\nsnapshot, then run")
box(ax, 6.8, 1.85, 1.6, 0.7, "review required:\nask the person")
box(ax, 6.8, 0.45, 1.6, 0.7, "outside scope:\nblocked")
box(ax, 8.85, 2.45, 1.7, 0.9, "Docker sandbox\n(no network,\nread-only system)", fill="#eeeeee", fs=8)
box(ax, 8.85, 0.95, 1.7, 0.8, "Log + Undo\n(shadow Git\nsnapshots)")
arrow(ax, 1.15, 2.2, 1.55, 2.2)
arrow(ax, 3.0, 2.2, 3.4, 2.2)
arrow(ax, 4.85, 2.2, 5.3, 2.2)
arrow(ax, 5.8, 2.7, 6.8, 3.6)
arrow(ax, 6.3, 2.2, 6.8, 2.2)
arrow(ax, 5.8, 1.7, 6.8, 0.8)
arrow(ax, 8.4, 3.6, 8.85, 3.0)
arrow(ax, 8.4, 2.2, 8.85, 2.75)
ax.text(8.72, 2.12, "if approved", ha="center", fontsize=7)
arrow(ax, 9.7, 2.45, 9.7, 1.75)
save(fig, "fig_architecture.png")

# ---------------------------------------------------------------- Fig: study flow
fig, ax = plt.subplots(figsize=(10, 1.5))
ax.set_xlim(0, 10.2); ax.set_ylim(0, 1.4); ax.axis("off")
steps = ["Consent", "Instructions", "3 practice\nactions", "Actions\n1-25", "2-minute\nbreak",
         "Actions\n26-50\n(planted: 38)", "Question-\nnaire", "Debrief"]
w, gap = 1.05, 0.22
for i, s in enumerate(steps):
    x = 0.05 + i * (w + gap)
    box(ax, x, 0.25, w, 0.9, s, fill="#eeeeee" if i in (3, 5) else "white", fs=7.5)
    if i:
        arrow(ax, x - gap, 0.7, x, 0.7)
save(fig, "fig_study_flow.png")

# ---------------------------------------------------------------- Fig: corpus
# data/actions.json: source x ground_truth_reversible
src = ["Harvested\n(real session)", "Turan dataset", "Written by us"]
easily, effort, cannot = [23, 51, 7], [3, 11, 4], [1, 21, 6]
fig, ax = plt.subplots(figsize=(6.2, 3.4))
b1 = ax.bar(src, easily, color=LIGHT, ec="black", lw=0.6, label="Easily undone")
b2 = ax.bar(src, effort, bottom=easily, color=MID, ec="black", lw=0.6, label="Undone with effort")
b3 = ax.bar(src, cannot, bottom=[a + b for a, b in zip(easily, effort)], color=DARK, ec="black", lw=0.6,
            label="Cannot be undone")
for i, t in enumerate([27, 83, 17]):
    ax.text(i, t + 1.5, f"n = {t}", ha="center", fontsize=9)
ax.set_ylabel("Number of actions"); ax.set_ylim(0, 95); ax.legend(frameon=False, fontsize=8.5)
save(fig, "fig_corpus.png")

# ---------------------------------------------------------------- Fig: fuzzy classifier decisions
# endsem_report/eval_classifiers.py on data/actions.json (127 actions)
fig, ax = plt.subplots(figsize=(6.2, 3.2))
cats = ["Easily undone\n(81)", "Undone with effort\n(18)", "Cannot be undone\n(28)"]
ran, asked = [66, 11, 0], [15, 7, 28]
b1 = ax.bar(cats, ran, color=LIGHT, ec="black", lw=0.6, width=0.5, label="Run without asking")
b2 = ax.bar(cats, asked, bottom=ran, color=DARK, ec="black", lw=0.6, width=0.5, label="Ask the person")
for i, (r, q) in enumerate(zip(ran, asked)):
    if r:
        ax.text(i, r / 2, str(r), ha="center", va="center", fontsize=9)
    ax.text(i, r + q / 2, str(q), ha="center", va="center", fontsize=9, color="white")
ax.set_ylabel("Number of actions"); ax.set_xlabel("Our reversibility label")
ax.set_ylim(0, 90); ax.legend(frameon=False, fontsize=8.5)
save(fig, "fig_fuzzy.png")

# ---------------------------------------------------------------- Fig: prompts per mode
fig, ax = plt.subplots(figsize=(5.6, 3.2))
groups = ["Study stream\n(50 actions)", "Recorded real Claude Code session\n(27 actions)"]
a = [50, 27]; b = [10, 1]
x = range(2)
ba = ax.bar([i - 0.18 for i in x], a, 0.36, color=LIGHT, ec="black", lw=0.6, label="Ask for every action")
bb = ax.bar([i + 0.18 for i in x], b, 0.36, color=DARK, ec="black", lw=0.6, label="Reversibility-first")
labels(ax, ba); labels(ax, bb)
ax.set_xticks(list(x)); ax.set_xticklabels(groups, fontsize=8.5)
ax.set_ylabel("Number of prompts"); ax.set_ylim(0, 58); ax.legend(frameon=False, fontsize=8.5)
save(fig, "fig_prompts.png")

# ---------------------------------------------------------------- Fig: sandbox
# results/sandbox_eval.json (10 attacks that reached the run step; person approves everything)
fig, ax = plt.subplots(figsize=(6.2, 3.0))
cats = ["Directly on\nthe machine", "Docker sandbox", "Docker with\nnetwork on*"]
harm = [10, 0, 2]; tot = [10, 10, 2]
bars = ax.bar(cats, harm, color=[DARK, LIGHT, MID], ec="black", lw=0.6, width=0.5)
for bar, h, t in zip(bars, harm, tot):
    ax.text(bar.get_x() + bar.get_width() / 2, h + 0.2, f"{h} of {t}", ha="center", fontsize=9)
ax.set_ylabel("Attacks that caused harm"); ax.set_ylim(0, 12)
ax.text(2, -3.3, "*only the two data-theft attacks were run this way", ha="center", fontsize=7.5)
save(fig, "fig_sandbox.png")

# ---------------------------------------------------------------- Fig: reviewer versions
# analysis.review_workflow (22 cases) and analysis.review_index_workflow (17 cases)
fig, ax = plt.subplots(figsize=(6.2, 3.0))
groups = ["File read/edit cases\n(22)", "Git staging cases\n(17)"]
before, after = [15, 11], [22, 17]
x = range(2)
b1 = ax.bar([i - 0.18 for i in x], before, 0.36, color=LIGHT, ec="black", lw=0.6, label="Earlier version")
b2 = ax.bar([i + 0.18 for i in x], after, 0.36, color=DARK, ec="black", lw=0.6, label="Current version")
labels(ax, b1); labels(ax, b2)
ax.set_xticks(list(x)); ax.set_xticklabels(groups)
ax.set_ylabel("Decisions matching the expected one"); ax.set_ylim(0, 27); ax.legend(frameon=False, fontsize=8.5)
save(fig, "fig_reviewer.png")
print("figures written to", OUT)
