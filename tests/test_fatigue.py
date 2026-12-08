"""C3 tests: fatigue curve, fatigue-aware planner, simulator sanity."""
import random
import unittest

from oversight import fatigue as FA
from oversight import reversibility_dp as RDP

FIG5 = [0.7, 0.7, 0.9, 0.85, 0.85]


class FatigueCurve(unittest.TestCase):
    def test_shape(self):
        f = FA.Fatigue(d0=0.9, C=10, sigma=0.05, rho_min=0.5)
        self.assertAlmostEqual(f.d(0), 0.9)
        self.assertAlmostEqual(f.d(10), 0.9)
        self.assertAlmostEqual(f.d(14), 0.9 * 0.8)
        self.assertAlmostEqual(f.d(1000), 0.45)
        self.assertEqual(f.d(f.k_floor()), f.d(f.k_floor() + 50))


class FatiguePlanner(unittest.TestCase):
    def test_no_fatigue_equals_reversibility_dp(self):
        steps = [RDP.Step(p=p, r=0.4, h=0.6) for p in FIG5]
        self.assertAlmostEqual(FA.solve(steps, fatigue=FA.NO_FATIGUE).value, RDP.solve(steps).value, places=9)

    def test_tired_person_gets_fewer_checks(self):
        rng = random.Random(3)
        steps = [RDP.Step(p=rng.uniform(0.8, 0.99), r=rng.random(), h=rng.random()) for _ in range(16)]
        fresh = FA.solve(steps, k0=0)
        tired = FA.solve(steps, k0=60)
        self.assertLessEqual(len(tired.checkpoints), len(fresh.checkpoints))

    def test_future_tasks_make_checks_dearer(self):
        rng = random.Random(5)
        tasks = [[RDP.Step(p=rng.uniform(0.85, 0.98), r=rng.random(), h=rng.random() * 0.5) for _ in range(12)]
                 for _ in range(6)]
        terms = FA.session_values(tasks, 4)
        early = sum(len(FA.solve(t, terminal=terms[0]).checkpoints) for t in tasks)
        last = sum(len(FA.solve(t, terminal=terms[-1]).checkpoints) for t in tasks)
        self.assertLessEqual(early, last)
        self.assertEqual(terms[-1](10), 0.0)
        self.assertGreaterEqual(terms[0](40), terms[0](0))   # more attention used -> rest of session costs more


class Simulator(unittest.TestCase):
    def test_runs_and_orders_extremes(self):
        import yaml
        from pathlib import Path
        from sim import montecarlo as MC
        cfg = yaml.safe_load((Path(MC.__file__).with_name("settings.yaml")).read_text())
        cfg["task_pool"], cfg["session"]["tasks"], cfg["value_sample"] = 15, 2, 5
        res = MC.run_all(cfg, runs=300, quiet=True)
        pol = res["policies"]
        self.assertTrue(res["SIMULATED"])
        self.assertGreater(pol["B2 every"]["checks"]["mean"], pol["B1 end"]["checks"]["mean"])
        self.assertLess(pol["B2 every"]["harm"]["mean"], pol["B1 end"]["harm"]["mean"])
        self.assertLess(pol["C2 rev-dp"]["harm"]["mean"], pol["B3 zhou"]["harm"]["mean"])


if __name__ == "__main__":
    unittest.main()
