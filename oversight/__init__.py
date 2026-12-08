"""Oversight core: the 'decision brain' of the reversibility-first oversight system.

Everything in this package uses the Python standard library only, so the live gate
(a Claude Code hook started with plain `python3`) can import it without installing anything.

    fuzzy.py            tiny Mamdani fuzzy-inference engine (C1)
    features.py         agent action -> numeric features (C1)
    classifier_v2.py    fuzzy reversibility / severity / priority classifier (C1)
    zhou_dp.py          re-implementation of Zhou et al. (CHI 2026) checkpoint scheduler (baseline)
    reversibility_dp.py our reversibility- and fatigue-aware scheduler (C2, C3)
    fatigue.py          human detection model that decays with interruptions (C3)
    game.py             Stackelberg spot-check game against a hiding attacker (C4)
"""
