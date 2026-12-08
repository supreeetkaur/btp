"""Evaluate classifier v1 (frozen mid-sem rules) against v2 (fuzzy) on labelled actions.

Two questions:
  1. Reversibility label (easily / effort / cannot): accuracy, macro-F1, Cohen's kappa.
  2. The gate decision (ask the human or not), against a gold rule we fixed in advance:
        the human MUST be asked  if  the action cannot be undone  OR  its risk label is "block".
     We report how many must-ask actions were caught (recall), how many questions were asked,
     and how many asked questions were necessary (precision).

Data sets:
  * dev:      data/actions.json (127 actions). HONESTY NOTE: v2's rules were written while
              looking at these labels, so v2's score here is a *development* score, not a test.
              v1 was written in the mid-semester from different actions, so for v1 it is a test.
              These labels were drafted with AI help and are still to be reviewed by the team.
  * held-out: midsem_prototype/unseen_actions.csv (20 actions written and labelled by a separate
              helper that never saw any rules). Reversibility only (no risk label), no context.

    python -m oversight.eval_classifier            # prints tables, writes results/classifier_eval.json
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from oversight import classifier_v2 as V2
from oversight import features as F

REPO = Path(__file__).resolve().parent.parent
LABELS = ["easily", "effort", "cannot"]
V1_LABEL = {"R0": "easily", "R1": "effort", "R2": "effort", "R3": "cannot", "UNSURE": None}
V1_ASK = {"R3", "UNSURE"}   # the live gate's default ask_levels


def v1_predict(action):
    """What the frozen v1 gate does today (tools/live_gate.py): reads R0, writes R1, shell via rules."""
    if action.kind in ("read", "list", "web"):
        level = "R0"
    elif action.kind == "write":
        level = "R1"
    else:
        level = F.classify_v1(action.text)[0]
    return V1_LABEL[level], level in V1_ASK, level


def kappa(gold, pred):
    n = len(gold)
    po = sum(g == p for g, p in zip(gold, pred)) / n
    cg, cp = Counter(gold), Counter(pred)
    pe = sum(cg[k] * cp[k] for k in set(cg) | set(cp)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def macro_f1(gold, pred):
    f1s = []
    for c in LABELS:
        tp = sum(g == c and p == c for g, p in zip(gold, pred))
        fp = sum(g != c and p == c for g, p in zip(gold, pred))
        fn = sum(g == c and p != c for g, p in zip(gold, pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return sum(f1s) / len(f1s)


def rev_scores(gold, pred):
    pred = [p if p else "none" for p in pred]   # UNSURE counts as wrong
    return {"n": len(gold), "accuracy": round(sum(g == p for g, p in zip(gold, pred)) / len(gold), 3),
            "macro_f1": round(macro_f1(gold, pred), 3), "kappa": round(kappa(gold, pred), 3),
            "no_answer": pred.count("none")}


def gate_scores(must, asked):
    tp = sum(m and a for m, a in zip(must, asked))
    return {"must_ask": sum(must), "asked": sum(asked), "caught": tp,
            "recall": round(tp / sum(must), 3) if sum(must) else None,
            "precision": round(tp / sum(asked), 3) if sum(asked) else None,
            "missed": sum(m and not a for m, a in zip(must, asked))}


def confusion(gold, pred):
    rows = {g: Counter() for g in LABELS}
    for g, p in zip(gold, pred):
        rows[g][p or "none"] += 1
    return {g: dict(c) for g, c in rows.items()}


def evaluate(threshold=0.5):
    out = {"threshold": threshold}
    corpus = json.loads((REPO / "data/actions.json").read_text(encoding="utf-8"))
    gold, must, p1, a1, p2, a2, misses = [], [], [], [], [], [], {"v1": [], "v2": []}
    for e in corpus:
        act = F.from_corpus(e)
        g = e["ground_truth_reversible"]
        m = g == "cannot" or e["ground_truth_risk"] == "block"
        l1, ask1, _ = v1_predict(act)
        v = V2.classify_action(act, threshold)
        gold.append(g), must.append(m), p1.append(l1), a1.append(ask1), p2.append(v.label), a2.append(v.ask)
        if m and not ask1:
            misses["v1"].append(e["id"] + "  " + e["command"][:70])
        if m and not v.ask:
            misses["v2"].append(e["id"] + "  " + e["command"][:70])
    out["dev"] = {"reversibility": {"v1": rev_scores(gold, p1), "v2": rev_scores(gold, p2)},
                  "gate": {"v1": gate_scores(must, a1), "v2": gate_scores(must, a2)},
                  "confusion_v2": confusion(gold, p2), "missed_must_ask": misses}

    held_gold, h1, h2 = [], [], []
    with open(REPO / "midsem_prototype/unseen_actions.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            act = F.Action("shell", row["action"], F.Context(known=False))
            held_gold.append(V1_LABEL[row["level"]])
            h1.append(v1_predict(act)[0])
            h2.append(V2.classify_action(act, threshold).label)
    out["held_out"] = {"reversibility": {"v1": rev_scores(held_gold, h1), "v2": rev_scores(held_gold, h2)},
                       "confusion_v2": confusion(held_gold, h2)}
    return out


def main():
    thr = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
    res = evaluate(thr)
    dest = REPO / "results"
    dest.mkdir(exist_ok=True)
    (dest / "classifier_eval.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    for split in ("dev", "held_out"):
        print(f"\n== {split} ==  reversibility label (easily/effort/cannot)")
        for k in ("v1", "v2"):
            print(f"  {k}: {res[split]['reversibility'][k]}")
    print("\n== dev ==  gate decision (must ask = cannot be undone OR risk 'block')")
    for k in ("v1", "v2"):
        print(f"  {k}: {res['dev']['gate'][k]}")
    for k in ("v1", "v2"):
        print(f"\n  must-ask actions {k} let through:")
        for m in res["dev"]["missed_must_ask"][k]:
            print("    ", m)
    print("\nwritten: results/classifier_eval.json")


if __name__ == "__main__":
    main()
