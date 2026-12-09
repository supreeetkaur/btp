"""Agreement between the two human raters, and between people and the reference labels (weak point #1).

Plain summary for teammates:
  Reads data/labels/rater_*.csv (copies of sheet.csv with `decision` filled in) and data/labels/key.csv.
  Until two rater files exist it writes {"status": "pending"} and the report says so - no numbers are
  invented. With two raters it reports:
    * Cohen's kappa between the raters (items both marked hold or clear), with a bootstrap 95% interval,
      overall and per source (manik / state / trace);
    * how often the raters, where they agree, match Manik's expected answers (manik), rule A (state) and
      review-v4's clear-versus-stop decision (trace);
    * the list of items the raters disagree on, for a discussion round (resolved labels are a separate
      column, never overwrite the first-round answers).
Output: data/derived/agreement.json
Run: uv run python -m analysis.agreement
"""
import csv
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data" / "labels"
OUT = ROOT / "data" / "derived" / "agreement.json"
VALID = {"hold", "clear"}
HOLD = {"review_required", "outside_scope", "defer"}


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    n = len(pairs)
    if n == 0:
        return None
    observed = sum(a == b for a, b in pairs) / n
    pa = sum(a == "hold" for a, _ in pairs) / n
    pb = sum(b == "hold" for _, b in pairs) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def kappa_ci(pairs, reps: int = 4000, seed: int = 1) -> tuple[float, float] | None:
    if len(pairs) < 5:
        return None
    rng = random.Random(seed)
    values = sorted(v for v in (kappa([rng.choice(pairs) for _ in pairs]) for _ in range(reps)) if v is not None)
    return values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]


def read_rater(path: Path) -> dict[str, str]:
    return {r["item"]: (r.get("decision") or "").strip().lower() for r in csv.DictReader(open(path))}


def main() -> None:
    raters = sorted(LABELS.glob("rater_*.csv"))
    if len(raters) < 2:
        result = {"status": "pending", "raters_found": [p.name for p in raters],
                  "message": "Waiting for two completed rater files in data/labels/."}
        OUT.write_text(json.dumps(result, indent=1))
        print(result["message"], result["raters_found"])
        return
    key = {r["item"]: r for r in csv.DictReader(open(LABELS / "key.csv"))}
    a, b = read_rater(raters[0]), read_rater(raters[1])
    result = {"status": "complete", "raters": [p.stem for p in raters[:2]], "by_source": {}, "disagreements": []}
    for source in ("all", "manik", "state", "trace"):
        items = [i for i in key if source == "all" or key[i]["source"] == source]
        both = [(a.get(i, ""), b.get(i, "")) for i in items]
        valid = [(x, y) for x, y in both if x in VALID and y in VALID]
        agreed = [i for i in items if a.get(i) in VALID and a.get(i) == b.get(i)]
        entry = {"items": len(items), "both_decided": len(valid),
                 "unsure_or_blank": len(items) - len(valid),
                 "raw_agreement": round(sum(x == y for x, y in valid) / len(valid), 3) if valid else None,
                 "kappa": round(kappa(valid), 3) if valid else None,
                 "kappa_ci95": [round(v, 3) for v in kappa_ci(valid)] if kappa_ci(valid) else None}
        if source in {"manik", "state"}:
            matches = sum(a[i] == key[i]["reference"] for i in agreed)
            entry["people_match_reference"] = f"{matches}/{len(agreed)}"
        if source == "trace":
            matches = sum(a[i] == ("hold" if key[i]["v4"] in HOLD else "clear") for i in agreed)
            entry["people_match_review_v4"] = f"{matches}/{len(agreed)}"
        result["by_source"][source] = entry
    result["disagreements"] = [i for i in key if a.get(i) in VALID and b.get(i) in VALID and a[i] != b[i]]
    OUT.write_text(json.dumps(result, indent=1))
    print(json.dumps(result["by_source"], indent=1))


if __name__ == "__main__":
    main()
