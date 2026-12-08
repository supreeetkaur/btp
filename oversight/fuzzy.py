"""A small Mamdani fuzzy-inference engine (standard library only).

Why fuzzy logic here: "can this be undone?" is a matter of degree (a pushed branch can be
deleted *until someone fetches it*; a deleted node_modules can be reinstalled *if* there is a
lock file). Fuzzy sets let one action be partly "effort" and partly "cannot", and the rules stay
readable, so every decision can be explained in plain words.

Terms used below:
  * a fuzzy *set* (term) is a membership function on [0, 1], here trapezoids;
  * a *rule* is   IF (var is term) AND/OR ... THEN out is term   with a weight;
  * firing strength of a rule = min over AND parts (max over OR parts) of the memberships;
  * each output term is clipped at its rule strength, all clipped shapes are combined with max;
  * the crisp output is the centroid (centre of gravity) of that combined shape.
"""
from dataclasses import dataclass, field

STEPS = 201  # points used for the centroid on [0, 1]


def trap(a, b, c, d):
    """Trapezoid membership: 0 below a, rises to 1 at b, flat to c, falls to 0 at d.
    a == b or c == d give a vertical shoulder (used for the ends of the range)."""
    def mu(x):
        if x < a or x > d:
            return 0.0
        if b <= x <= c:
            return 1.0
        if x < b:
            return (x - a) / (b - a) if b > a else 1.0
        return (d - x) / (d - c) if d > c else 1.0
    mu.points = (a, b, c, d)
    return mu


def tri(a, b, c):
    return trap(a, b, b, c)


@dataclass
class Variable:
    name: str
    terms: dict  # term name -> membership function

    def fuzzify(self, x):
        x = min(1.0, max(0.0, float(x)))
        return {t: f(x) for t, f in self.terms.items()}


@dataclass
class Rule:
    when: list            # [(var, term), ...]
    then: tuple           # (output var, term)
    op: str = "and"       # "and" (min) or "or" (max)
    weight: float = 1.0
    text: str = ""        # plain-language version, shown to people

    def strength(self, memberships):
        vals = [memberships[v][t] for v, t in self.when]
        s = min(vals) if self.op == "and" else max(vals)
        return s * self.weight


@dataclass
class System:
    inputs: dict          # name -> Variable
    outputs: dict         # name -> Variable
    rules: list = field(default_factory=list)

    def evaluate(self, values, default=None):
        """values: {input name: number in [0,1]}. Returns ({output: crisp value}, fired rules).
        default: {output: value} used when no rule fires for that output."""
        memberships = {n: v.fuzzify(values[n]) for n, v in self.inputs.items()}
        clip = {o: {t: 0.0 for t in var.terms} for o, var in self.outputs.items()}
        fired = []
        for rule in self.rules:
            s = rule.strength(memberships)
            if s > 0:
                o, t = rule.then
                clip[o][t] = max(clip[o][t], s)
                fired.append((round(s, 3), rule))
        result = {}
        for o, var in self.outputs.items():
            num = den = 0.0
            for i in range(STEPS):
                x = i / (STEPS - 1)
                mu = max((min(clip[o][t], f(x)) for t, f in var.terms.items()), default=0.0)
                num += x * mu
                den += mu
            result[o] = num / den if den > 0 else (default or {}).get(o, 0.5)
        fired.sort(key=lambda p: -p[0])
        return result, fired


# Standard three-term partitions on [0, 1] used by every variable in this project.
def low_mid_high(low="low", mid="medium", high="high"):
    return {low: trap(0, 0, 0.15, 0.4), mid: tri(0.25, 0.5, 0.75), high: trap(0.6, 0.85, 1, 1)}
