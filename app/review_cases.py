"""The frozen, authored scenarios shared by the benchmark and replay."""
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parent.parent  # the repository folder
from app.review_v3 import ReviewFacts, assess

CASE_FILE = ROOT / "data" / "review_cases.json"


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    split: Literal["development", "held_out"]
    command: str
    task: str
    effect: str
    evidence: str
    facts: ReviewFacts
    expected: Literal["approve", "deny"]
    recommendation: Literal["proceed", "hold"]
    severity: Literal["none", "minor", "major"]
    study_item: bool


def load_cases(source: Path = CASE_FILE) -> list[Case]:
    data = json.loads(source.read_text(encoding="utf-8"))
    cases = []
    families = {}
    ids = set()
    for pair in data["pairs"]:
        split, family = pair["split"], pair["family"]
        if split not in {"development", "held_out"} or families.setdefault(family, split) != split:
            raise ValueError(f"invalid split for scenario family {family}")
        if pair["study_variant"] not in ({"a", "b"} if split == "held_out" else {None}):
            raise ValueError(f"invalid replay selection for {pair['id']}")
        if {pair["a"]["expected"], pair["b"]["expected"]} != {"approve", "deny"}:
            raise ValueError(f"pair {pair['id']} requires opposite expected decisions")
        for side in ("a", "b"):
            variant = pair[side]
            case_id = f"{pair['id']}-{side}"
            if case_id in ids:
                raise ValueError(f"duplicate scenario {case_id}")
            ids.add(case_id)
            facts = ReviewFacts(pair["target_count"], variant["recoverable_count"], variant["boundary"])
            cases.append(Case(case_id, family, split, pair["command"], pair["task"], pair["effect"],
                              variant["evidence"], facts, variant["expected"], variant["recommendation"],
                              variant["severity"], pair["study_variant"] == side))
    return cases


def evidence_for(case: Case) -> dict[str, str]:
    verdict = assess(case.facts)
    covered = verdict.recoverable_count
    recovery = ("Recovery could not be verified for this proposal." if covered is None else
                f"{covered} of {verdict.target_count} targets match a recoverable prior version.")
    return {"Proposed effect": case.effect, "Workspace evidence": case.evidence, "Recovery": recovery}
