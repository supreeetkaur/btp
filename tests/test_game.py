"""C4 tests: Stackelberg spot-check game."""
import unittest

from oversight import game as G

CURVE = {0.5: (0.97, 0.14), 0.7: (0.95, 0.07)}


def gs(**kw):
    return G.GameSettings(thetas=(0.5, 0.7), **kw)


class Game(unittest.TestCase):
    def test_attacker_best_responds(self):
        r = G.outcome(0.7, 0.0, CURVE, gs())
        gains = [row["gain"] for row in r["table"]]
        self.assertAlmostEqual(r["attacker_gain"], max(gains))
        self.assertTrue(r["best_response"]["disguise"].startswith("blended"))   # a fixed rule invites disguise

    def test_spot_checks_lower_success(self):
        a = G.outcome(0.7, 0.0, CURVE, gs())["best_response"]["p_success"]
        b = G.outcome(0.7, 0.3, CURVE, gs())["best_response"]["p_success"]
        self.assertLess(b, a)

    def test_equilibrium_no_worse_than_fixed_rule(self):
        for lam in (60, 1000, 3000):
            r = G.solve(gs(prior=0.1, lam=lam), CURVE)
            self.assertLessEqual(r["equilibrium"]["defender_cost"], r["best_fixed_rule"]["defender_cost"] + 1e-9)

    def test_low_stakes_no_spot_checks_high_stakes_some(self):
        self.assertEqual(G.solve(gs(prior=0.02, lam=60), CURVE)["equilibrium"]["q"], 0.0)
        self.assertGreater(G.solve(gs(prior=0.3, lam=3000), CURVE)["equilibrium"]["q"], 0.0)

    def test_fatigue_limits_asking_everything(self):
        r = G.solve(gs(prior=0.3, lam=3000), CURVE)
        self.assertLess(r["equilibrium"]["q"], 1.0)
        self.assertLess(G.fatigue_factor(15, gs()), G.fatigue_factor(1, gs()))


if __name__ == "__main__":
    unittest.main()
