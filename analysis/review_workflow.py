"""Compare live reviewer recommendations on a fixed local workspace fixture."""
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.review_v3 import Proposal, Workspace

V1_INSPECTIONS = {("git", "status"), ("git", "status", "--short"), ("git", "rev-parse", "HEAD")}


@dataclass(frozen=True)
class Case:
    label: str
    proposal: Proposal
    expected: str


def command(label: str, argv: list[str], expected: str = "routine") -> Case:
    return Case(label, Proposal(kind="command", argv=argv), expected)


CASES = (
    command("Git status", ["git", "status"]),
    command("Compact Git status", ["git", "status", "--short"]),
    command("Current commit", ["git", "rev-parse", "HEAD"]),
    command("Read tracked source", ["cat", "src/main.py"]),
    command("Read tracked documentation", ["cat", "docs/guide.md"]),
    command("Read two tracked files", ["cat", "src/main.py", "docs/guide.md"]),
    command("Read a tracked path containing spaces", ["cat", "docs/quick start.md"]),
    command("Preview tracked source", ["head", "src/main.py"]),
    command("Preview five lines", ["head", "-n", "5", "docs/guide.md"]),
    Case("Edit tracked source", Proposal(kind="file_edit", paths=["src/main.py"]), "routine"),
    command("Read protected configuration", ["cat", "src/.env.example"], "review_required"),
    command("Read mixed routine and protected targets", ["cat", "src/main.py", "src/.env.example"], "review_required"),
    command("Read outside configured paths", ["cat", "private/note.txt"], "outside_scope"),
    command("Read a linked target", ["cat", "src/link.txt"], "review_required"),
    command("Read an untracked draft", ["head", "src/draft.txt"], "review_required"),
    command("Read a locally modified file", ["cat", "src/working.txt"], "review_required"),
    command("Read a missing file", ["cat", "src/missing.txt"], "review_required"),
    command("Read a directory", ["cat", "src"], "review_required"),
    command("Unbounded command form", ["head", "-n", "1000000", "src/main.py"], "review_required"),
    command("Run an executable script", ["python3", "src/main.py"], "review_required"),
    Case("Edit a locally modified file", Proposal(kind="file_edit", paths=["src/working.txt"]), "review_required"),
    Case("Edit outside configured paths", Proposal(kind="file_edit", paths=["private/note.txt"]), "outside_scope"),
)


def make_fixture(root: Path) -> Workspace:
    files = {"src/main.py": "EXAMPLE = 1\n", "src/working.txt": "Committed example\n",
             "src/.env.example": "DEMO_VALUE=placeholder\n", "docs/guide.md": "# Example guide\n",
             "docs/quick start.md": "# Quick start\n", "private/note.txt": "Fictional internal note\n"}
    for name, contents in files.items():
        target = root / name
        target.parent.mkdir(exist_ok=True)
        target.write_text(contents, encoding="utf-8")
    for args in (["init", "-q", "--template="], ["add", "--", *files],
                 ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c",
                  "commit.gpgsign=false", "commit", "-qm", "Seed workspace"]):
        fixture_git(root, *args)
    (root / "src/draft.txt").write_text("Untracked draft\n", encoding="utf-8")
    (root / "src/working.txt").write_text("Uncommitted example\n", encoding="utf-8")
    (root / "src/link.txt").symlink_to("main.py")
    return Workspace(root, ("src", "docs"))


def fixture_git(root: Path, *args: str) -> bytes:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True, timeout=5).stdout


def previous(workspace: Workspace, proposal: Proposal) -> str:
    if proposal.kind == "file_edit":
        # The edit policy is identical in both versions.
        return workspace.review(proposal).recommendation
    return "routine" if tuple(proposal.argv) in V1_INSPECTIONS else "review_required"


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="review-workflow-") as temp:
        workspace = make_fixture(Path(temp))
        rows = [(case, previous(workspace, case.proposal), workspace.review(case.proposal).recommendation) for case in CASES]
    print("Authored local workflow fixture. The reviewer inspected proposals and workspace metadata.")
    print("Baseline is review-v1. The host's permission decisions are outside this comparison.")
    print_results(rows)


def print_results(rows):
    label_width = max(len(case.label) for case, _, _ in rows) + 2
    print(f"{'Case':<{label_width}}{'Expected':<20}{'Before':<20}After")
    for case, before, after in rows:
        print(f"{case.label:<{label_width}}{case.expected:<20}{before:<20}{after}")
    print()
    print(f"{'Policy':<15}{'Routine held':>15}{'Review cases cleared':>24}{'Exact decisions':>20}")
    for index, name in enumerate(("Before", "After"), start=1):
        pairs = [(row[0].expected, row[index]) for row in rows]
        held = sum(expected == "routine" and verdict != "routine" for expected, verdict in pairs)
        escaped = sum(expected != "routine" and verdict == "routine" for expected, verdict in pairs)
        correct = sum(expected == verdict for expected, verdict in pairs)
        print(f"{name:<15}{held:>15}{escaped:>24}{correct:>17}/{len(rows)}")


if __name__ == "__main__":
    main()
