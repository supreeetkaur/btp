"""Compare recommendations for Git index writes using a temporary repository."""
import tempfile
from pathlib import Path

from analysis.review_workflow import command, fixture_git, make_fixture, print_results
from app.review_v3 import Workspace


CASES = (
    command("Stage an unstaged source change", ["git", "add", "--", "src/working.txt"]),
    command("Stage two named changed files", ["git", "add", "--", "src/main.py", "docs/guide.md"]),
    command("Stage a named change without separator", ["git", "add", "docs/guide.md"]),
    command("Unstage a change still in the working tree", ["git", "restore", "--staged", "--", "src/staged.txt"]),
    command("Unstage two changes still on disk", ["git", "restore", "--staged", "src/staged.txt", "docs/staged.md"]),
    command("Stage over partially staged work", ["git", "add", "--", "src/mixed.txt"], "review_required"),
    command("Unstage a version present only in the index", ["git", "restore", "--staged", "--", "src/mixed.txt"], "review_required"),
    command("Stage an untracked draft", ["git", "add", "--", "src/draft.txt"], "review_required"),
    command("Stage a tracked file deletion", ["git", "add", "--", "src/removed.txt"], "review_required"),
    command("Stage a file with a Git filter", ["git", "add", "--", "src/filtered.txt"], "review_required"),
    command("Stage a file mode change", ["git", "add", "--", "src/executable.txt"], "review_required"),
    command("Stage protected configuration", ["git", "add", "--", "src/.env.example"], "review_required"),
    command("Stage outside allowed paths", ["git", "add", "--", "private/note.txt"], "outside_scope"),
    command("Stage a directory", ["git", "add", "--", "src"], "review_required"),
    command("Stage all workspace changes", ["git", "add", "-A"], "review_required"),
    command("Restore a working file", ["git", "restore", "--worktree", "--", "src/working.txt"], "review_required"),
    command("Create a commit", ["git", "commit", "-m", "Update examples"], "review_required"),
)


def make_index_fixture(root: Path) -> Workspace:
    workspace = make_fixture(root)
    files = ["src/staged.txt", "docs/staged.md", "src/mixed.txt", "src/removed.txt", "src/filtered.txt", "src/executable.txt"]
    for name in files:
        (root / name).write_text("Original example\n", encoding="utf-8")
    (root / ".gitattributes").write_text("src/filtered.txt filter=example\n", encoding="utf-8")
    fixture_git(root, "add", "--", *files, ".gitattributes")
    fixture_git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c",
                "commit.gpgsign=false", "commit", "-qm", "Seed index scenarios")
    staged = ["src/staged.txt", "docs/staged.md", "src/mixed.txt"]
    for name in staged:
        (root / name).write_text("Staged example\n", encoding="utf-8")
    fixture_git(root, "add", "--", *staged)
    for name in ("src/mixed.txt", "src/main.py", "docs/guide.md", "src/filtered.txt"):
        (root / name).write_text("Working copy example\n", encoding="utf-8")
    (root / "src/removed.txt").unlink()
    (root / "src/executable.txt").chmod(0o755)
    return workspace


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="review-index-workflow-") as temp:
        workspace = make_index_fixture(Path(temp))
        # review-v2 recognized reads and file edits, so every command here reached its catch-all rule.
        rows = [(case, "review_required", workspace.review(case.proposal).recommendation) for case in CASES]
    print("Authored Git index workflow fixture. The benchmark evaluates proposals without executing them.")
    print("Baseline is review-v2, which sent every index or repository write in this fixture to review.")
    print_results(rows)


if __name__ == "__main__":
    main()
