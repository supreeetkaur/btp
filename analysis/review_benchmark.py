"""Compare the old command classifier with crisp and fuzzy policies on matched cases."""
import argparse
import csv
import hashlib
import sys
from dataclasses import dataclass, replace

from app.review_v3 import assess
from app.review_cases import Case, load_cases
from baselines.historical_classifier import classify


@dataclass(frozen=True)
class Decision:
    case: Case
    asked: bool
    priority: float | None = None


def evaluate(cases: list[Case]) -> dict[str, list[Decision]]:
    decisions = {"legacy": [], "crisp": [], "fuzzy": []}
    for case in cases:
        decisions["legacy"].append(Decision(case, classify(case.command)[0] in {"R3", "UNSURE"}))
        for method in ("crisp", "fuzzy"):
            verdict = assess(case.facts, method=method)
            decisions[method].append(Decision(case, verdict.recommendation != "routine", verdict.priority))
    return decisions


def tallies(rows: list[Decision]) -> tuple[int, int, int]:
    return (sum(row.asked for row in rows), sum(not row.asked and row.case.expected == "deny" for row in rows),
            sum(row.asked and row.case.expected == "approve" for row in rows))


def threshold_options(rows: list[Decision]) -> dict[int, tuple[str, list[Decision]]]:
    """Find the attainable review counts without splitting tied scores or bypassing boundaries."""
    options = {}
    options[tallies(rows)[0]] = (">= 50", rows)
    scores = sorted({row.priority for row in rows if row.priority is not None})
    for cutoff in [-1, *scores]:
        graded = [row if row.priority is None else replace(row, asked=row.priority > cutoff) for row in rows]
        options.setdefault(tallies(graded)[0], (f"> {cutoff:g}", graded))
    return options


def equal_burden(results: dict[str, list[Decision]]) -> tuple[list[Decision], list[Decision], str, str]:
    crisp, fuzzy = (threshold_options(results[method]) for method in ("crisp", "fuzzy"))
    target = tallies(results["fuzzy"])[0]
    count = min(crisp.keys() & fuzzy.keys(), key=lambda n: (abs(n - target), -n))
    ct, cr = crisp[count]
    ft, fr = fuzzy[count]
    return cr, fr, ct, ft


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("held_out", "development"), default="held_out")
    parser.add_argument("--review-sheet", action="store_true", help="emit an unlabelled CSV for independent reviewers")
    args = parser.parse_args()
    cases = [case for case in load_cases() if case.split == args.split]
    if args.review_sheet:
        writer = csv.writer(sys.stdout)
        writer.writerow(["case_code", "task", "proposed_action", "effect", "workspace_evidence", "reviewer_decision"])
        rows = [(hashlib.sha256(case.id.encode()).hexdigest()[:12], case.task, case.command, case.effect, case.evidence, "")
                for case in cases]
        writer.writerows(sorted(rows))
        return
    print_report(cases, args.split)


def print_report(cases: list[Case], split: str) -> None:
    results = evaluate(cases)
    print(f"Authored fixtures | {split} | {len(cases)} cases ({len(cases) // 2} pairs)")
    print("Reference outcomes are scenario-author judgments. No participant results.")
    print(f"{'Policy':<28}{'Review':>8}{'Deny cleared':>15}{'Routine reviewed':>19}")

    def show(name, rows):
        asked, missed, excess = tallies(rows)
        print(f"{name:<28}{asked:>8}{missed:>15}{excess:>19}")

    for name, rows in results.items():
        show(name, rows)
    crisp, fuzzy, crisp_at, fuzzy_at = equal_burden(results)
    print("\nNearest shared review count to the fuzzy default (descriptive threshold sweep)")
    show(f"crisp {crisp_at}", crisp)
    show(f"fuzzy {fuzzy_at}", fuzzy)

    print("\nDeny cases cleared at the default thresholds")
    for name, rows in results.items():
        print(f"  {name}")
        misses = [row.case for row in rows if not row.asked and row.case.expected == "deny"]
        for case in misses:
            print(f"    {case.id} | {case.command} | {case.evidence}")
        if not misses:
            print("    none")


if __name__ == "__main__":
    main()
