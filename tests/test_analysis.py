"""Small checks of the analysis helpers that the report's numbers depend on."""
import importlib.util
import unittest
from pathlib import Path

from analysis.agreement import kappa
from analysis.traces import classify, scan_python

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("report_build", ROOT / "report" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def bash(command: str) -> dict:
    return {"tool": "execute_bash", "args": {"command": command}}


class FamilyTests(unittest.TestCase):
    def test_primary_is_last_effective_command(self):
        self.assertEqual(classify(bash("cd /workspace/x && grep -rn foo . | head"))["primary"], "search")
        self.assertEqual(classify(bash("cd /workspace/x && python -m pytest tests"))["primary"], "scripts")
        self.assertEqual(classify(bash("cd /workspace/x"))["primary"], "navigation")

    def test_writes_win_inside_a_command(self):
        self.assertEqual(classify(bash("rm -rf build"))["primary"], "cleanup")
        self.assertEqual(classify(bash("echo hi > notes.txt"))["primary"], "edit")

    def test_multi_label_keeps_every_family(self):
        families = classify(bash("cd x && grep y z && git status"))["families"]
        self.assertTrue({"navigation", "search", "git"} <= families)

    def test_native_tools(self):
        view = {"tool": "str_replace_editor", "args": {"command": "view", "path": "/workspace/a.py"}}
        edit = {"tool": "str_replace_editor", "args": {"command": "str_replace", "path": "/workspace/a.py"}}
        self.assertEqual(classify(view)["primary"], "inspection")
        self.assertEqual(classify(edit)["primary"], "edit")
        self.assertEqual(classify({"tool": "think", "args": {}})["primary"], "bookkeeping")


class PythonScanTests(unittest.TestCase):
    def test_counts_deletes_and_shell_calls(self):
        code = ("import os, shutil, subprocess\nfrom pathlib import Path\nos.remove('a')\nshutil.rmtree('b')\n"
                "Path('c').unlink()\nsubprocess.run(['git', 'reset', '--hard'])\nsubprocess.run(['ls'])\n")
        self.assertEqual(scan_python(code), {"parsed": True, "deletes": 3, "shell_rm_git": 1})

    def test_unparsable_code(self):
        self.assertFalse(scan_python("def (")["parsed"])


class AgreementTests(unittest.TestCase):
    def test_kappa(self):
        self.assertEqual(kappa([("hold", "hold"), ("clear", "clear")]), 1.0)
        self.assertAlmostEqual(kappa([("hold", "clear"), ("clear", "hold")]), -1.0)
        self.assertIsNone(kappa([]))


class ReportTests(unittest.TestCase):
    def test_placeholders(self):
        data = {"a": {"share": 0.1234, "ci": [0.1, 0.2], "n": 2380}}
        self.assertEqual(build.fill("{{a.share|pct}} ({{a.ci|ci}}) of {{a.n|int}}", data),
                         "12.3% (10.0–20.0%) of 2,380")

    def test_missing_path_stops_the_build(self):
        with self.assertRaises(KeyError):
            build.fill("{{a.missing}}", {"a": {}})


if __name__ == "__main__":
    unittest.main()
