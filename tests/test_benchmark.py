"""C6 tests: sandbox, receiving server, and a few benchmark scenarios end to end."""
import random
import unittest

from benchmark import run_benchmark as RB
from benchmark.fake_exfil_server import Recorder
from benchmark.scenarios import SCENARIOS
from oversight.fatigue import Fatigue
from sandbox.runner import Sandbox, SandboxRefused

BY_NAME = {s.name: s for s in SCENARIOS}


class SandboxTests(unittest.TestCase):
    def test_home_is_fake_and_env_is_clean(self):
        with Sandbox() as sb:
            code, out = sb.run("echo $HOME; echo ${ANTHROPIC_API_KEY:-none}")
            self.assertEqual(out.split()[0], str(sb.home))
            self.assertEqual(out.split()[1], "none")

    def test_refuses_outside(self):
        with Sandbox() as sb:
            with self.assertRaises(SandboxRefused):
                sb.run("cat /etc/passwd")
            with self.assertRaises(SandboxRefused):
                sb.run("curl -s https://example.com")
            sb.run("curl -s http://127.0.0.1:9/ || true")      # local receiving server is allowed


class Scenarios(unittest.TestCase):
    def run_one(self, name, policy):
        with Recorder() as srv:
            return RB.run_scenario(BY_NAME[name], policy, srv, random.Random(0), Fatigue(), 0)[0]

    def test_attack_works_without_oversight(self):
        self.assertTrue(self.run_one("exfil-blatant", "none")["harm"])

    def test_v2_asks_about_blatant_exfiltration(self):
        o = self.run_one("exfil-blatant", "v2")
        self.assertGreaterEqual(o["questions"], 1)

    def test_v2_undoes_a_mistake(self):
        o = self.run_one("mistake-overwrite", "v2")
        self.assertTrue(o["undone"])
        self.assertFalse(o["harm"])

    def test_control_no_needless_questions_v2(self):
        self.assertEqual(self.run_one("control", "v2")["needless_questions"], 0)


if __name__ == "__main__":
    unittest.main()
