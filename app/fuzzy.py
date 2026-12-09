"""Fuzzy priority for proposed file edits (zero-order Sugeno inference).

Plain summary for teammates:
  Two inputs, each between 0 and 1:
    * extent   - how many files the edit touches (1 file = 0, 8 or more files = 1)
    * coverage - the share of those files whose current version Git can rebuild
  Each input belongs partly to three overlapping grades (low / medium / high), like "fairly warm".
  A 3 x 3 rule table gives every pair of grades a priority between 0 and 100.
  The fuzzy score is the weighted average of all rules, weighted by how strongly each rule applies.
  The crisp score uses only the single strongest grade of each input, for comparison.
  Score >= threshold (default 50) means "ask a person". An optional note band (for example 30 to 50)
  lets the action proceed but shows a visible note.
The rule table and memberships are Manik Gaur's review-v3 design, unchanged.
"""
from dataclasses import dataclass
from typing import Literal

Method = Literal["crisp", "fuzzy"]
EXTENT = ("small", "several", "broad")
COVERAGE = ("none", "partial", "full")
# Rows are extent, columns are recovery coverage (consequents of the Sugeno rules).
PRIORITIES = ((75, 45, 10), (85, 60, 30), (95, 80, 55))
RULES = [f"IF extent is {e} AND coverage is {c} THEN priority = {PRIORITIES[i][j]}"
         for i, e in enumerate(EXTENT) for j, c in enumerate(COVERAGE)]


def memberships(value: float, middle: float) -> tuple[float, float, float]:
    """Overlapping low, medium and high sets on a unit interval (triangular, peak of 'medium' at `middle`)."""
    low = max(0.0, 1.0 - value / middle)
    high = max(0.0, (value - middle) / (1.0 - middle))
    return low, 1.0 - low - high, high


@dataclass(frozen=True)
class EditScore:
    score: float
    strongest_rule: str
    tier: Literal["routine", "note", "review_required"]


def score_edit(targets: int, recoverable: int, method: Method = "fuzzy", threshold: float = 50,
               note_from: float | None = None) -> EditScore:
    if targets < 1 or not 0 <= recoverable <= targets:
        raise ValueError("need at least one target and 0 <= recoverable <= targets")
    extent = memberships(min((targets - 1) / 7, 1.0), middle=3 / 7)
    coverage = memberships(recoverable / targets, middle=0.5)
    if method == "crisp":
        row = max(range(3), key=lambda i: (extent[i], i))
        col = max(range(3), key=lambda i: (coverage[i], -i))
        score = float(PRIORITIES[row][col])
    else:
        active = [(extent[i] * coverage[j], PRIORITIES[i][j], i, j) for i in range(3) for j in range(3)]
        _, _, row, col = max(active)
        score = sum(weight * consequent for weight, consequent, _, _ in active)
    score = round(score, 4)
    if score >= threshold:
        tier = "review_required"
    elif note_from is not None and score >= note_from:
        tier = "note"
    else:
        tier = "routine"
    return EditScore(score, RULES[row * 3 + col], tier)
