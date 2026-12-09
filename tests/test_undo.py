"""Undo engine: files, the project's staging area, files kept out of snapshots, and undo of an undo."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from undo.engine import UndoEngine


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root,
                          capture_output=True, check=True).stdout


@unittest.skipUnless(shutil.which("git"), "git is needed")
class UndoEngineTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="btp-undo-test-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        git(self.root, "init", "-q")
        (self.root / "a.txt").write_text("committed\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")

    def test_files_and_staged_version_come_back_even_after_gc(self):
        (self.root / "a.txt").write_text("staged\n")
        git(self.root, "add", "a.txt")
        (self.root / "a.txt").write_text("working\n")
        (self.root / "new.txt").write_text("unsaved\n")
        engine = UndoEngine(self.root)
        snap = engine.snapshot("t")
        staged = git(self.root, "ls-files", "--stage")

        git(self.root, "reset", "-q", "--hard")                       # loses the staged and working versions
        git(self.root, "clean", "-fdq")
        git(self.root, "gc", "--prune=now", "-q")
        self.assertFalse((self.root / "new.txt").exists())

        result = engine.undo(snap["id"])
        self.assertTrue(result["verified"])
        self.assertTrue(result["index_restored"])
        self.assertEqual((self.root / "a.txt").read_text(), "working\n")
        self.assertEqual((self.root / "new.txt").read_text(), "unsaved\n")
        self.assertEqual(git(self.root, "ls-files", "--stage"), staged)
        self.assertEqual(git(self.root, "show", ":a.txt"), b"staged\n")

        redo = engine.undo(result["redo_id"])                          # the undo itself can be undone
        self.assertTrue(redo["verified"])
        self.assertFalse((self.root / "new.txt").exists())

    def test_kept_out_file_is_never_rolled_back(self):
        engine = UndoEngine(self.root, keep_out=["log.jsonl"])
        (self.root / "log.jsonl").write_text("one\n")
        snap = engine.snapshot("t")
        (self.root / "log.jsonl").write_text("one\ntwo\n")
        (self.root / "a.txt").write_text("changed\n")
        engine.undo(snap["id"])
        self.assertEqual((self.root / "a.txt").read_text(), "committed\n")
        self.assertEqual((self.root / "log.jsonl").read_text(), "one\ntwo\n")

    def test_project_history_is_not_touched(self):
        head = git(self.root, "rev-parse", "HEAD")
        engine = UndoEngine(self.root)
        engine.undo(engine.snapshot("t")["id"])
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.root, "for-each-ref"), git(self.root, "for-each-ref", "refs/heads"))


if __name__ == "__main__":
    unittest.main()
