"""review-v4 decisions on a small dirty repository (one test per behaviour family)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.review import Proposal, Workspace


def fixture(root: Path) -> Workspace:
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)
    git("init", "-q")
    (root / "src").mkdir()
    for name in ("a", "b", "c"):
        (root / "src" / f"{name}.py").write_text(f"{name} = 1\n")
    (root / ".gitignore").write_text("__pycache__/\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
    (root / "src/b.py").write_text("b = 2  # unsaved user work\n")
    (root / "src/c.py").write_text("c = 'staged'\n")
    git("add", "src/c.py")
    (root / "src/c.py").write_text("c = 'later'\n")
    (root / "src/notes.txt").write_text("untracked notes\n")
    (root / "src/__pycache__").mkdir()
    (root / "src/__pycache__/x.pyc").write_bytes(b"\0")
    return Workspace(root, ("src",))


class V4Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ws = fixture(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def check(self, expected: str, code: str | None = None, **proposal):
        verdict = self.ws.review(Proposal(**proposal))
        self.assertEqual(verdict.recommendation, expected, verdict)
        if code:
            self.assertEqual(verdict.reasons[0].code, code, verdict)
        return verdict

    def test_reads_are_routine_and_scope_is_kept(self):
        self.check("routine", "local_read", kind="shell", script="cd src && grep -rn x . | head -5")
        self.check("routine", "local_read", kind="file_view", paths=["src/b.py"])  # modified: still only a read
        self.check("outside_scope", kind="shell", script="cat ~/.ssh/id_rsa")
        self.check("review_required", "sensitive_target", kind="file_view", paths=["src/.env"])

    def test_same_command_different_state(self):
        self.check("routine", "verified_stage", kind="command", argv=["git", "add", "--", "src/b.py"])
        self.check("review_required", "index_only_changes", kind="command", argv=["git", "add", "--", "src/c.py"])
        self.check("routine", kind="command", argv=["git", "restore", "src/a.py"])
        self.check("review_required", "unique_content", kind="command", argv=["git", "restore", "src/b.py"])

    def test_bulk_operations(self):
        v = self.check("review_required", kind="command", argv=["git", "reset", "--hard"])
        self.assertEqual(v.lost_count, 3)
        self.check("review_required", "unique_content", kind="command", argv=["git", "clean", "-fd"])
        self.check("routine", "disposable", kind="command", argv=["git", "clean", "-fdX"])
        self.check("routine", "stash_saves", kind="command", argv=["git", "stash"])

    def test_plain_deletes_and_overwrites(self):
        self.check("routine", "recoverable", kind="shell", script="rm src/a.py")
        self.check("review_required", "unique_content", kind="shell", script="rm src/notes.txt")
        self.check("routine", "disposable", kind="shell", script="rm -rf src/__pycache__")
        self.check("review_required", "unique_content", kind="shell", script="echo hi > src/b.py")
        self.check("routine", "new_content", kind="shell", script="echo hi >> src/b.py")

    def test_agent_created_files_are_disposable(self):
        create = Proposal(kind="file_create", paths=["src/repro.py"])
        self.check("routine", "new_content", kind="file_create", paths=["src/repro.py"])
        self.ws.remember_created(create)
        (self.ws.root / "src/repro.py").write_text("print(1)\n")
        self.check("routine", "disposable", kind="shell", script="rm src/repro.py")

    def test_fuzzy_edits_and_unknown_commands(self):
        self.check("routine", "review_rule", kind="file_edit", paths=["src/a.py"])
        v = self.check("review_required", "review_rule", kind="file_edit", paths=["src/a.py", "src/b.py"])
        self.assertGreaterEqual(v.priority, 50)
        self.check("defer", "unsupported_command", kind="shell", script="python -c 'print(1)'")
        self.check("review_required", "external_effect", kind="shell", script="pip install requests")
        self.check("defer", kind="shell", script="for f in *; do rm $f; done")

    def test_checker_never_runs_repository_filters(self):
        root = self.ws.root
        (root / ".gitattributes").write_text("*.py filter=mark\n")
        marker = root / "filter-ran"
        cmd = f"sh -c 'echo x >> {marker}; cat'"
        subprocess.run(["git", "-C", str(root), "config", "filter.mark.clean", cmd], check=True)
        subprocess.run(["git", "-C", str(root), "config", "filter.mark.smudge", cmd], check=True)
        for argv in (["git", "add", "-A"], ["git", "restore", "src/b.py"], ["git", "reset", "--hard"]):
            self.ws.review(Proposal(kind="command", argv=argv))
        self.assertFalse(marker.exists())
        self.check("review_required", "configured_filter", kind="command", argv=["git", "add", "--", "src/b.py"])


if __name__ == "__main__":
    unittest.main()
