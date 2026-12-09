"""Draw the report's figures from data/derived/results.json into report/figures/ (weak point #11).

Two diagrams are plain SVG written here (no graphviz needed); three charts use matplotlib.
Colours: blue / orange / aqua from a palette checked for colour-blind separation; every bar also carries
a text label, and every chart has a matching table in the report, so colour is never the only cue.
Run: uv run python -m analysis.figures
"""
import json
from html import escape
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / "data" / "derived"
OUT = ROOT / "report" / "figures"
BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#9a9a9a"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
FONT = "Helvetica, Arial, sans-serif"

plt.rcParams.update({"font.family": "sans-serif", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "savefig.dpi": 200, "savefig.bbox": "tight"})


# --------------------------------------------------------------------------------------------- diagrams
def box(x, y, w, h, text, fill="#ffffff", stroke=INK2, size=12, bold=False):
    lines = text.split("\n")
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>']
    top = y + h / 2 - (len(lines) - 1) * (size + 3) / 2 + size / 3
    for i, line in enumerate(lines):
        weight = ' font-weight="600"' if bold and i == 0 else ""
        out.append(f'<text x="{x + w / 2}" y="{top + i * (size + 3)}" text-anchor="middle" font-size="{size}"'
                   f'{weight} fill="{INK}">{escape(line)}</text>')
    return "\n".join(out)


def arrow(x1, y1, x2, y2, label="", dashed=False, side="above"):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    out = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{INK2}" stroke-width="1.3"{dash} marker-end="url(#a)"/>']
    if label:
        lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 + (-6 if side == "above" else 14)
        anchor = "middle"
        if x1 == x2:
            lx, anchor = x1 + 8, "start"
        out.append(f'<text x="{lx}" y="{ly}" text-anchor="{anchor}" font-size="11" fill="{INK2}">{escape(label)}</text>')
    return "\n".join(out)


def svg(width, height, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
            f'height="{height}" font-family="{FONT}"><defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{INK2}"/></marker></defs><rect width="100%" height="100%" fill="#ffffff"/>{body}</svg>')


def sequence_diagram() -> str:
    cols = {"Agent": 80, "Host (agent runtime)": 270, "Review server (MCP)": 470, "Person": 650}
    body = []
    for name, x in cols.items():
        body.append(box(x - 78, 10, 156, 34, name, fill="#f4f7fb", bold=True))
        body.append(f'<line x1="{x}" y1="44" x2="{x}" y2="520" stroke="{GRID}" stroke-width="2"/>')
    A, H, S, P = cols.values()
    steps = [
        (A, H, 75, "1. propose action", False),
        (H, S, 105, "2. review_action(proposal)", False),
        (S, H, 135, "3. verdict + review_id", True),
    ]
    for x1, x2, y, label, dashed in steps:
        body.append(arrow(x1, y, x2, y, label, dashed))
    body.append(f'<text x="20" y="172" font-size="11" fill="{INK}" font-weight="600">If routine (or note):</text>')
    body.append(arrow(H, 190, A, 190, "4a. run it, return output", True))
    body.append(f'<text x="20" y="232" font-size="11" fill="{INK}" font-weight="600">If review_required / outside_scope / defer:</text>')
    body.append(arrow(H, 252, P, 252, "4b. show plain reasons, ask"))
    body.append(arrow(P, 282, H, 282, "5. approve or deny", True))
    body.append(arrow(H, 312, S, 312, "6. approve_action / deny_action"))
    body.append(arrow(S, 342, H, 342, "7. decision logged; snapshot id if approved", True))
    body.append(arrow(H, 372, A, 372, "8. run (approved) or refuse (denied)", True))
    body.append(f'<text x="20" y="414" font-size="11" fill="{INK}" font-weight="600">Later, if the person regrets it:</text>')
    body.append(arrow(P, 434, H, 434, "9. undo"))
    body.append(arrow(H, 464, S, 464, "10. undo_action(snapshot_id)"))
    body.append(arrow(S, 494, H, 494, "11. bytes restored", True))
    return svg(740, 530, "\n".join(body))


def decision_diagram() -> str:
    body = []
    steps = [
        ("Parse the proposal into simple operations", "shell → commands, redirects, paths"),
        ("Anything we cannot model?", "loops, $(...), eval, python, unknown programs → DEFER"),
        ("Leaves the machine or rewrites shared history?", "push, pip install, curl … → REVIEW"),
        ("Outside the allowed folders? Secrets file? Symlink?", "→ OUTSIDE_SCOPE / REVIEW"),
        ("Would Git run repository code (hooks, filters)?", "→ REVIEW"),
        ("Which versions would the action displace?", "measured on HEAD, index, worktree"),
        ("Can every displaced version be rebuilt (R1)?", "or is it disposable (ignored, agent-made, /tmp)?"),
    ]
    y = 14
    for i, (title, note) in enumerate(steps):
        body.append(box(40, y, 420, 46, f"{title}\n{note}", fill="#f4f7fb" if i % 2 == 0 else "#ffffff", size=11.5, bold=True))
        if i < len(steps) - 1:
            body.append(arrow(250, y + 46, 250, y + 62))
        y += 62
    body.append(arrow(460, y - 62 + 23, 520, y - 62 + 23, "yes"))
    body.append(box(522, y - 62, 170, 46, "ROUTINE\nrun without asking", fill="#e8f6f1", stroke=AQUA, size=11.5, bold=True))
    body.append(arrow(250, y - 16, 250, y + 8, "no"))
    body.append(box(90, y + 10, 320, 58, "REVIEW_REQUIRED\nfile edits: fuzzy score of extent ×\nshare recoverable (threshold 50)",
                    fill="#fdf0e9", stroke=ORANGE, size=11.5, bold=True))
    return svg(720, y + 80, "\n".join(body))


# --------------------------------------------------------------------------------------------- charts
NAMES = {"v4": "review-v4 (ours)", "v3": "review-v3 (Manik)", "always_ask": "ask every time",
         "historical": "regex classifier", "allowlist": "read allowlist", "allowlist_edits": "allowlist + edits",
         "porcelain": "protect dirty files", "blob_only": "blob comparison only"}


def statespace_chart(results: dict) -> None:
    pol = results["statespace"]["splits"]["held_out"]["policies"]
    order = sorted(pol, key=lambda p: pol[p]["wrong_clears"]["share"] + pol[p]["unneeded_holds"]["share"], reverse=True)
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.3), sharey=True)
    for ax, metric, title in ((axes[0], "wrong_clears", "Wrong clears\n(% of actions that lose work or run repo code)"),
                              (axes[1], "unneeded_holds", "Unneeded holds\n(% of safe actions stopped)")):
        for i, p in enumerate(order):
            v = pol[p][metric]
            share, lo, hi = 100 * v["share"], 100 * v["ci95"][0], 100 * v["ci95"][1]
            colour = BLUE if p == "v4" else GREY
            ax.plot([lo, hi], [i, i], color=colour, lw=2, solid_capstyle="round")
            ax.plot(share, i, "o", ms=6, color=colour, mec="white", mew=1.5)
            ax.text(max(hi, share) + 2, i, f"{share:.1f}%", va="center", fontsize=8, color=INK)
        ax.set_xlim(0, 115)
        ax.set_title(title, fontsize=9, color=INK, loc="left")
        ax.grid(axis="y", visible=False)
        ax.tick_params(axis="y", length=0)
        ax.set_xlabel("%")
    axes[0].set_yticks(range(len(order)), [NAMES[p] for p in order])
    axes[0].tick_params(axis="y", length=0)
    fig.text(0.01, -0.03, f"Held-out generated Git cases (n = {results['statespace']['splits']['held_out']['cases']}). "
             "Lines: exact 95% intervals.", fontsize=7.5, color=INK2)
    fig.savefig(OUT / "statespace.png")
    plt.close(fig)


def replay_chart(results: dict) -> None:
    fam = results["replay"]["held_out"]["by_family"]
    order = sorted((f for f in fam if fam[f]["calls"] >= 30), key=lambda f: fam[f]["clear"])
    fig, ax = plt.subplots(figsize=(7.4, 0.32 * len(order) + 1.0))
    for i, f in enumerate(order):
        left = 0
        for key, colour in (("clear", BLUE), ("hold", ORANGE), ("defer", GREY)):
            width = 100 * fam[f][key]
            if width > 0:
                ax.barh(i, width - 0.4 if width > 1 else width, left=left, color=colour, height=0.62, linewidth=0)
                if width >= 9:
                    ax.text(left + width / 2, i, f"{width:.0f}", ha="center", va="center", fontsize=7.5, color="white")
            left += width
        ax.text(101, i, f"n={fam[f]['calls']}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(order)), order)
    ax.set_xlim(0, 110)
    ax.set_xlabel("% of calls")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (BLUE, ORANGE, GREY)]
    ax.legend(handles, ["cleared", "held for review", "deferred (no basis)"], ncol=3, frameon=False,
              loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=8)
    fig.savefig(OUT / "replay_families.png")
    plt.close(fig)


def cost_chart(results: dict) -> None:
    arms = results["costs"]["arms"]
    labels = {"sequential": "one git call per step", "batched": "batched git calls",
              "capable_script": "equal-capability script (written each time)",
              "capable_tool": "equal-capability script (pre-installed)", "mcp": "MCP server (4 tools)",
              "mcp_review_only": "MCP server (review tool only)"}
    order = sorted(arms, key=lambda a: arms[a]["session_mean_d0"])
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 2.9), sharey=True)
    for ax, key, title in ((axes[0], "session_mean_d0", "No prompt caching"),
                           (axes[1], "session_mean_d90", "90% discount on cached prefix")):
        for i, a in enumerate(order):
            value = arms[a][key] / 1000
            ax.barh(i, value, color=BLUE if a.startswith("mcp") else GREY, height=0.6)
            ax.text(value * 1.02, i, f"{value:.0f}k · {arms[a]['correct']}/{arms[a]['cases']} right", va="center",
                    fontsize=7.5, color=INK)
        ax.set_title(title, fontsize=9, color=INK, loc="left")
        ax.set_xlim(0, max(arms[a][key] for a in arms) / 1000 * 1.55)
        ax.set_xlabel("extra tokens per agent session (thousands)")
        ax.grid(axis="y", visible=False)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(range(len(order)), [labels[a] for a in order])
    axes[0].tick_params(axis="y", length=0)
    c = results["costs"]
    fig.text(0.01, -0.06, f"Weighted by the held-out workload: median {c['inferences_median']:.0f} agent steps and "
             f"{c['reviews_median']:.0f} reviewable actions per task. Scripted transcripts, o200k_base tokens.",
             fontsize=7.5, color=INK2)
    fig.savefig(OUT / "costs.png")
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sequence.svg").write_text(sequence_diagram())
    (OUT / "decision.svg").write_text(decision_diagram())
    results = json.loads((DERIVED / "results.json").read_text())
    statespace_chart(results)
    replay_chart(results)
    cost_chart(results)
    print("figures ->", OUT)


if __name__ == "__main__":
    main()
