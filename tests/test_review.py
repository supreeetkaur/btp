import subprocess
import tempfile
import unittest
from pathlib import Path

from app.review_v3 import Proposal, ReviewFacts, Workspace, assess


class ReviewTests(unittest.TestCase):
    def test_overlapping_memberships_change_priority(self):
        facts = ReviewFacts(target_count=3, recoverable_count=2)
        self.assertNotEqual(assess(facts).priority, assess(facts, method="crisp").priority)
        self.assertGreater(assess(ReviewFacts(target_count=6, recoverable_count=1)).priority,
                           assess(facts).priority)

    def test_fixed_rule_takes_precedence(self):
        result = assess(ReviewFacts(target_count=1, recoverable_count=1, boundary="outside_scope"))
        self.assertEqual(result.recommendation, "outside_scope")
        self.assertIsNone(result.priority)

    def test_edit_needs_recovery_evidence_and_stays_in_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git = lambda *args: subprocess.run(["git", "-C", temp, *args], check=True, capture_output=True)
            git("init", "-q")
            (root / "src").mkdir()
            target = root / "src" / "main.py"
            target.write_text("value = 1\n")
            git("add", "src/main.py")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Fixture")
            workspace = Workspace(root, ("src",))
            proposal = Proposal(kind="file_edit", paths=["src/main.py"])
            self.assertEqual(workspace.review(proposal).recommendation, "routine")
            target.write_text("value = 2\n")
            self.assertEqual(workspace.review(proposal).recommendation, "review_required")
            self.assertEqual(workspace.review(Proposal(kind="file_edit", paths=["docs/main.py"])).recommendation,
                             "outside_scope")
            self.assertEqual(workspace.review(Proposal(kind="file_edit", paths=["src/.env"])).reasons[0].code,
                             "sensitive_target")
            (root / "src" / "linked.py").symlink_to(root / "src" / "main.py")
            link = workspace.review(Proposal(kind="file_edit", paths=["src/linked.py"]))
            self.assertEqual(link.reasons[0].code, "unresolved_target")

    def test_commands_are_advisory_and_unsupported_operations_are_held(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Workspace(Path(temp), ("src",))
            routine = workspace.review(Proposal(kind="command", argv=["git", "status", "--short"]))
            unknown = workspace.review(Proposal(kind="command", argv=["python3", "example.py"]))
            self.assertEqual(routine.recommendation, "routine")
            self.assertEqual(unknown.recommendation, "review_required")


if __name__ == "__main__":
    unittest.main()
