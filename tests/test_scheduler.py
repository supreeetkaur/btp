"""C2 tests: Zhou et al. re-implementation and our reversibility-aware extension."""
import random
import unittest

from oversight import reversibility_dp as RDP
from oversight import zhou_dp as Z

FIG5 = [0.7, 0.7, 0.9, 0.85, 0.85]


def simulate_zhou(p, nxt, runs=40000, seed=1):
    """Plain simulation of the CDCR process with all costs 1, following the policy nxt[i].
    Independent of the recursion, so it checks that the equation means what we think."""
    rng = random.Random(seed)
    n, total = len(p), 0.0
    for _ in range(runs):
        i, t = 0, 0.0
        while i < n:
            j = nxt[i]
            first_err = next((m for m in range(i + 1, j + 1) if rng.random() >= p[m - 1]), None)
            t += 1                                   # confirm at j
            if first_err is None:
                i = j
            else:
                m = first_err
                t += (m - i) + 1 + (j - m)           # diagnose i+1..m, correct m, redo m+1..j
                i = m
        total += t
    return total / runs


class ZhouReimplementation(unittest.TestCase):
    def test_figure5_value(self):
        plan = Z.solve(FIG5)
        self.assertAlmostEqual(plan.value, 5.78, places=2)
        self.assertEqual(plan.next_ckpt[0], 2)
        self.assertEqual(plan.next_ckpt[1], 3)
        self.assertEqual(plan.checkpoints, [2, 5])

    def test_simulation_agrees(self):
        plan = Z.solve(FIG5)
        self.assertAlmostEqual(simulate_zhou(FIG5, plan.next_ckpt), plan.value, delta=0.05)

    def test_perfect_agent_needs_one_check(self):
        plan = Z.solve([1.0] * 6)
        self.assertEqual(plan.checkpoints, [6])
        self.assertAlmostEqual(plan.value, 1.0)

    def test_optimal_beats_baselines(self):
        plan = Z.solve(FIG5)
        self.assertLessEqual(plan.value, Z.expected_time(FIG5, [5]) + 1e-9)
        self.assertLessEqual(plan.value, Z.expected_time(FIG5, [1, 2, 3, 4, 5]) + 1e-9)

    def test_fixed_schedule_matches_when_same(self):
        p = [0.9] * 4
        plan = Z.solve(p)
        self.assertAlmostEqual(Z.expected_time(p, plan.checkpoints), plan.value, places=9)

    def test_beta(self):
        b = Z.BetaEstimate()
        for ok in (1, 1, 1, 0):
            b.update(ok)
        self.assertAlmostEqual(b.mean, 4 / 6)


class ReversibilityAware(unittest.TestCase):
    def test_reduces_to_zhou(self):
        steps = [RDP.Step(p=p, r=0.2, h=0.9) for p in FIG5]
        s = RDP.Settings(lam=0.0, allow_before=False)
        self.assertAlmostEqual(RDP.solve(steps, s).value, Z.solve(FIG5).value, places=9)
        steps = [RDP.Step(p=p, r=1.0, h=0.9) for p in FIG5]          # all undoable: lambda irrelevant
        s = RDP.Settings(lam=100.0, allow_before=False)
        self.assertAlmostEqual(RDP.solve(steps, s).value, Z.solve(FIG5).value, places=9)

    def test_more_options_never_worse(self):
        steps = [RDP.Step(p=p, r=0.5, h=0.5) for p in FIG5]
        a = RDP.solve(steps, RDP.Settings(allow_before=False)).value
        b = RDP.solve(steps, RDP.Settings(allow_before=True)).value
        self.assertLessEqual(b, a + 1e-9)

    def test_irreversible_step_gets_ask_before(self):
        steps = [RDP.Step(p=0.9) for _ in range(8)]
        steps[5] = RDP.Step(p=0.9, r=0.0, h=1.0, label="force push")
        plan = RDP.solve(steps)
        self.assertIn(("before", 6), plan.checkpoints)

    def test_snapshot_removes_need(self):
        steps = [RDP.Step(p=0.95) for _ in range(6)]
        steps[3] = RDP.Step(p=0.95, r=0.3, h=0.6)
        before = RDP.solve(steps)
        steps[3].snapshot = True
        after = RDP.solve(steps)
        self.assertLess(after.value, before.value)
        self.assertLess(len(after.checkpoints), len(before.checkpoints) + 1)

    def test_ours_beats_zhou_on_its_own_objective(self):
        rng = random.Random(7)
        for _ in range(30):
            steps = [RDP.Step(p=rng.uniform(0.7, 0.99), r=rng.random(), h=rng.random()) for _ in range(10)]
            s = RDP.Settings()
            ours = RDP.solve(steps, s)
            zt, zh = RDP.evaluate_policy(steps, RDP.zhou_policy(steps, s), s)
            self.assertLessEqual(ours.value, zt + s.lam * zh + 1e-9)

    def test_evaluate_policy_consistent(self):
        steps = [RDP.Step(p=0.85, r=0.4, h=0.7) for _ in range(7)]
        plan = RDP.solve(steps)
        t, h = RDP.evaluate_policy(steps, plan.policy)
        self.assertAlmostEqual(t, plan.time, places=9)
        self.assertAlmostEqual(h, plan.harm, places=9)


if __name__ == "__main__":
    unittest.main()
