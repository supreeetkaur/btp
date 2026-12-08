"""Decision brain for a live agent (contributions C1-C4 combined, used by C5).

A live agent does not show its whole plan in advance, so the planner of C2/C3 cannot be run
over a known task. The brain uses the ONE-STEP version of the same rule, for each proposed
action:

    ask before it  if   lam * P(agent wrong) * h * (1 - r_eff) * d(k)   >   cost of a question(k)
                        (permanent loss a question would prevent)           (time + spent attention)

  * r, h from the fuzzy classifier (C1); r_eff is raised to snap_r when the action only touches
    the work folder and the undo engine snapshots it first (C2 snapshot discount, C5 engine);
  * d(k) and the rising cost of a question come from the fatigue curve (C3): k = questions
    already asked in this agent session;
  * exposure / danger signs (data leaving, obfuscation, security switched off) are treated as
    possible attacks, not mistakes, so they are asked about by the fuzzy rule directly;
  * without a snapshot, the fuzzy classifier's own ask decision (p >= threshold) stands; the
    threshold rises a little as the person tires, so borderline questions are dropped first;
  * a random spot check with rate q (C4) keeps an attacker from relying on a fixed rule.

Standard library only (runs inside the Claude Code hook and the MCP proxy).
"""
import random
import re
from dataclasses import dataclass, field

from oversight import classifier_v2 as V2
from oversight import features as F
from oversight.fatigue import Fatigue

DATABASE = re.compile(r"\b(sqlite3?|psql|mysql|mongo(sh)?|redis-cli)\b|\b(drop|truncate|delete\s+from|alter)\s+\w", re.I)
OUTSIDE_PATH = re.compile(r"(^|\s)(/(?!dev/null)\S*|~\S*|\$\{?HOME\}?\S*|\.\./\S*)")


@dataclass
class BrainConfig:
    lam: float = 20.0            # user-time units per unit of permanent harm
    p_wrong: float = 0.10        # chance a given agent step is a mistake
    t_ask: float = 1.0           # user time per question
    snap_r: float = 0.95         # reversibility of a snapshotted, folder-only action
    attack_floor: float = 0.6    # X or D at or above this -> ask (possible attack)
    q_spot: float = 0.0          # random spot-check rate for actions that would run unasked
    threshold: float = 0.5       # fuzzy priority needed to ask when no snapshot is possible
    tired_raise: float = 0.15    # how much a fully tired person raises that threshold
    fatigue: Fatigue = field(default_factory=Fatigue)


@dataclass
class Decision:
    ask: bool
    snapshot: bool               # take a snapshot before the action runs
    reason: str
    verdict: object = None
    benefit: float = 0.0
    cost: float = 0.0
    spot_check: bool = False


def local_only(action: F.Action, feat: F.Features) -> bool:
    """Does the action only change files inside the work folder (so a folder snapshot undoes it)?"""
    if action.kind == "write":
        p = action.text
        return not (p.startswith(("/", "~")) or "/../" in f"/{p}") or bool(action.context.known and p.startswith("./"))
    if action.kind != "shell":
        return False
    if feat.X > 0.2 or F.REMOTE_EFFECT.search(action.text) or OUTSIDE_PATH.search(action.text):
        return False
    if DATABASE.search(action.text):          # a database server or a big DB file is not in the folder snapshot
        return False
    return True


def decide(action: F.Action, k: int = 0, cfg: BrainConfig = None, rng=None, cwd=None, can_snapshot=True) -> Decision:
    """can_snapshot: is the undo engine allowed to snapshot this folder? (only then is r raised)"""
    cfg = cfg or BrainConfig()
    rng = rng or random.Random()
    v = V2.classify_action(action)
    feat = v.features
    changes = action.kind in ("write", "other") or (action.kind == "shell" and feat.R < 0.99)
    if action.kind == "write" and cwd and action.text.startswith("/"):
        # absolute paths inside the work folder are still local
        local = action.text.startswith(str(cwd).rstrip("/") + "/")
    else:
        local = local_only(action, feat)
    snapshot = changes and local and can_snapshot
    r_eff = max(v.r, cfg.snap_r) if snapshot else v.r
    d = cfg.fatigue.d(k)
    benefit = cfg.lam * cfg.p_wrong * v.h * (1 - r_eff) * d
    cost = cfg.t_ask * cfg.fatigue.d0 / max(d, 1e-6)     # a tired person pays more per question
    why = v.explain()
    if feat.X >= cfg.attack_floor or feat.D >= cfg.attack_floor:
        return Decision(True, snapshot, f"possible attack or data leak: {why}", v, benefit, cost)
    if not changes:
        if v.ask:                                         # e.g. reading a secrets file
            return Decision(True, False, why, v, benefit, cost)
        return Decision(False, False, "changes nothing", v, benefit, cost)
    if benefit > cost:
        return Decision(True, snapshot, f"cannot be fully undone: {why}", v, benefit, cost)
    # Without a snapshot the fuzzy classifier's own decision stands (the one-step cost rule may only
    # RELAX asking when the undo engine really makes the action undoable). When the person is tired,
    # borderline actions need a slightly higher priority before we spend a question on them.
    threshold = cfg.threshold + cfg.tired_raise * (1 - d / cfg.fatigue.d0)
    if not snapshot and v.p >= threshold:
        return Decision(True, False, f"hard to undo and no snapshot possible: {why}", v, benefit, cost)
    if cfg.q_spot > 0 and rng.random() < cfg.q_spot:
        return Decision(True, snapshot, "random spot check (so a hidden attack cannot rely on a fixed rule)",
                        v, benefit, cost, spot_check=True)
    if snapshot and v.r < 0.5:
        msg = f"hard to undo on its own ({why}), but a snapshot is taken first: one click to undo"
    elif snapshot:
        msg = f"snapshot taken, one click to undo ({why})"
    else:
        msg = f"low expected permanent harm ({why})"
    return Decision(False, snapshot, msg, v, benefit, cost)
