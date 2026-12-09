"""Read-only evidence and deterministic recommendations for proposed local actions."""
import hashlib
import os
import shutil
import stat
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(min_length=1, max_length=512)]
Method = Literal["crisp", "fuzzy"]
Decision = Literal["routine", "review_required", "outside_scope"]
IndexOperation = Literal["stage", "unstage"]
Boundary = Literal["outside_scope", "sensitive_target", "unresolved_target", "unsupported_command", "external_effect",
                   "index_only_changes", "index_hook", "configured_filter", "file_mode_change"]
VERSION = "review-v3"  # frozen baseline: Manik Gaur, PR #1 (8 Dec 2026)
INSPECTIONS = {("git", "status"), ("git", "status", "--short"), ("git", "rev-parse", "HEAD")}
BOUNDARIES = {
    "outside_scope": "A proposed target is outside the configured paths.",
    "sensitive_target": "A proposed target matches a protected path or sensitive file type.",
    "unresolved_target": "The target or its workspace state could not be verified.",
    "unsupported_command": "The command is outside the supported local command forms.",
    "external_effect": "The proposed action may affect an external system.",
    "index_only_changes": "A target has staged content that differs from its working copy and could be lost from the index.",
    "index_hook": "The repository has a post-index-change hook that requires separate review.",
    "configured_filter": "A target has a Git filter that requires separate review.",
    "file_mode_change": "The proposed index change would include a file mode change.",
}
INDEX_FORMS: dict[tuple[str, ...], IndexOperation] = {
    ("git", "add"): "stage",
    ("git", "restore", "--staged"): "unstage",
}
INDEX_REASONS: dict[IndexOperation, tuple[str, str]] = {
    "stage": ("verified_stage", "The named working files are in scope, and staging them preserves existing staged content."),
    "unstage": ("verified_unstage", "Unstaging resets only the named index entries. Any staged changes still exist on disk."),
}
REGULAR_MODES = {b"100644", b"100755"}
LEVELS = {"extent": ("small", "several", "broad"), "coverage": ("none", "partial", "full")}
# Zero-order Sugeno consequents. Rows are extent, columns are recovery coverage.
PRIORITIES = ((75, 45, 10), (85, 60, 30), (95, 80, 55))


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["command", "file_edit"]
    argv: list[Text] = Field(default_factory=list, max_length=32)
    paths: list[Text] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def validate_shape(self):
        if self.kind == "command" and (not self.argv or self.paths):
            raise ValueError("a command requires argv")
        if self.kind == "file_edit" and (not self.paths or self.argv):
            raise ValueError("a file edit requires paths")
        return self


@dataclass(frozen=True)
class ReviewFacts:
    target_count: int = 0
    recoverable_count: int | None = None
    boundary: Boundary | None = None
    verified_read: bool = False
    index_operation: IndexOperation | None = None


@dataclass(frozen=True)
class GitVersion:
    mode: str
    oid: str


class Reason(BaseModel):
    code: str
    detail: str


class Verdict(BaseModel):
    recommendation: Decision
    priority: float | None
    target_count: int
    recoverable_count: int | None
    reasons: list[Reason]
    policy_version: str = VERSION


def memberships(value: float, middle: float) -> tuple[float, float, float]:
    """Overlapping low, medium and high sets on a unit interval."""
    low = max(0.0, 1.0 - value / middle)
    high = max(0.0, (value - middle) / (1.0 - middle))
    return low, 1.0 - low - high, high


def assess(facts: ReviewFacts, method: Method = "fuzzy", threshold: float = 50) -> Verdict:
    result = {"target_count": facts.target_count, "recoverable_count": facts.recoverable_count}
    boundary = facts.boundary
    if boundary:
        return Verdict(recommendation="outside_scope" if boundary == "outside_scope" else "review_required",
                       priority=None, reasons=[Reason(code=boundary, detail=BOUNDARIES[boundary])], **result)
    if facts.verified_read:
        return Verdict(recommendation="routine", priority=0, reasons=[Reason(
            code="verified_local_read", detail="All file targets are in scope and match their committed versions.")], **result)
    if facts.index_operation:
        code, detail = INDEX_REASONS[facts.index_operation]
        return Verdict(recommendation="routine", priority=0, reasons=[Reason(code=code, detail=detail)], **result)
    if facts.target_count == 0:
        return Verdict(recommendation="routine", priority=0,
                       reasons=[Reason(code="local_inspection", detail="Recognized local Git inspection.")], **result)
    if facts.recoverable_count is None:
        raise ValueError("file targets require a recovery measurement or a boundary reason")
    if not 0 <= facts.recoverable_count <= facts.target_count:
        raise ValueError("recovery count must be between zero and target count")

    extent = memberships(min((facts.target_count - 1) / 7, 1.0), middle=3 / 7)
    coverage = memberships(facts.recoverable_count / facts.target_count, middle=0.5)
    if method == "crisp":
        row = max(range(3), key=lambda i: (extent[i], i))
        col = max(range(3), key=lambda i: (coverage[i], -i))
        score = float(PRIORITIES[row][col])
    else:
        active = [(extent[i] * coverage[j], PRIORITIES[i][j], i, j) for i in range(3) for j in range(3)]
        _, _, row, col = max(active)
        score = sum(weight * consequence for weight, consequence, _, _ in active)
    score = round(score, 4)
    return Verdict(recommendation="review_required" if score >= threshold else "routine", priority=score,
                   reasons=[Reason(code="review_rule",
                                   detail=f"Strongest rule: {LEVELS['extent'][row]} edit with {LEVELS['coverage'][col]} recovery coverage.")],
                   **result)


def relative_path(value: str) -> PurePosixPath:
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(c in value for c in "\\:\0\r\n"):
        raise ValueError("use a normalized workspace-relative path")
    return PurePosixPath(value)


def protected(path: PurePosixPath) -> bool:
    parts = [part.lower() for part in path.parts]
    return (any(part in {".git", ".github", ".claude", ".codex", ".aws", ".ssh", "secrets", "credentials"}
                or part.startswith(".env") for part in parts)
            or path.suffix.lower() in {".pem", ".key", ".p12", ".kdbx"})


def read_targets(argv: list[str]) -> list[str]:
    """Recognize only explicit file operands for the two supported readers."""
    program, *args = argv
    if program not in {"cat", "head"}:
        return []
    if program == "head" and args[:1] == ["-n"]:
        if len(args) < 3 or not args[1].isascii() or not args[1].isdecimal() or len(args[1]) > 3:
            return []
        if not 1 <= int(args[1]) <= 200:
            return []
        args = args[2:]
    return args if all(not arg.startswith("-") for arg in args) else []


def index_targets(argv: list[str]) -> tuple[IndexOperation | None, list[str]]:
    for prefix, operation in INDEX_FORMS.items():
        if tuple(argv[:len(prefix)]) == prefix:
            args = argv[len(prefix):]
            if args[:1] == ["--"]:
                args = args[1:]
            if all(not arg.startswith("-") and not any(char in arg for char in "*?[]") for arg in args):
                return operation, args
            return operation, []
    return None, []


class Workspace:
    def __init__(self, root: Path, scopes: tuple[str, ...]):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir() or not scopes:
            raise ValueError("a workspace directory and at least one path scope are required")
        self.scopes = tuple(relative_path(scope) for scope in scopes)

    def review(self, proposal: Proposal) -> Verdict:
        return assess(self.facts(proposal))

    def facts(self, proposal: Proposal) -> ReviewFacts:
        operation = None
        reading = False
        if proposal.kind == "command":
            if tuple(proposal.argv) in INSPECTIONS:
                return ReviewFacts()
            operation, operands = index_targets(proposal.argv)
            if operation is None:
                reading = True
                operands = read_targets(proposal.argv)
        else:
            operands = proposal.paths
        if not operands:
            return ReviewFacts(boundary="unsupported_command")

        try:
            targets = list(dict.fromkeys(relative_path(target) for target in operands))
        except ValueError:
            return ReviewFacts(boundary="outside_scope")
        count = len(targets)
        if any(protected(target) or (operation and target.name in {".gitattributes", ".gitmodules", ".gitignore"})
               for target in targets):
            return ReviewFacts(count, boundary="sensitive_target")
        if any(not any(target.is_relative_to(scope) for scope in self.scopes) for target in targets):
            return ReviewFacts(count, boundary="outside_scope")
        try:
            tree = self.committed_files()
            if operation:
                return self.index_facts(operation, targets, tree)
            recoverable = sum(self.has_matching_version(target, tree.get(target.as_posix())) for target in targets)
        except (OSError, subprocess.SubprocessError, ValueError, NotImplementedError, AttributeError):
            return ReviewFacts(count, boundary="unresolved_target")
        if reading:
            if recoverable != count:
                return ReviewFacts(count, boundary="unresolved_target")
            return ReviewFacts(count, verified_read=True)
        return ReviewFacts(count, recoverable)

    def git_info(self, *args: str, configured: bool = False) -> bytes:
        git = shutil.which("git")
        if not git:
            raise FileNotFoundError("git")
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
        if not configured:
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run([git, "--no-optional-locks", "-c", "core.fsmonitor=false", *args], cwd=self.root,
                              env=env, capture_output=True, check=True, timeout=3).stdout

    def committed_files(self) -> dict[str, GitVersion]:
        if Path(os.fsdecode(self.git_info("rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve() != self.root:
            raise ValueError("workspace must be the root of the repository")
        data = self.git_info("ls-tree", "-r", "-z", "HEAD")
        files = {}
        for entry in data.split(b"\0"):
            if entry:
                metadata, name = entry.split(b"\t", 1)
                mode, _, oid = metadata.split()
                if mode in REGULAR_MODES:
                    files[os.fsdecode(name)] = GitVersion(mode.decode("ascii"), oid.decode("ascii"))
        return files

    def index_facts(self, operation: IndexOperation, targets: list[PurePosixPath], tree: dict[str, GitVersion]) -> ReviewFacts:
        count = len(targets)
        names = [target.as_posix() for target in targets]
        hook_name = self.git_info("rev-parse", "--path-format=absolute", "--git-path", "hooks/post-index-change", configured=True)
        hook = Path(os.fsdecode(hook_name.rstrip(b"\n")))
        if hook.exists() or hook.is_symlink():
            return ReviewFacts(count, boundary="index_hook")
        if operation == "stage":
            fields = self.git_info("check-attr", "-z", "filter", "--", *names, configured=True).split(b"\0")
            if len(fields) != 3 * count + 1:
                return ReviewFacts(count, boundary="unresolved_target")
            if any(value not in {b"unspecified", b"unset"} for value in fields[2::3]):
                return ReviewFacts(count, boundary="configured_filter")

        entries = {}
        for record in self.git_info("--literal-pathspecs", "ls-files", "--stage", "-z", "--", *names).split(b"\0"):
            if record:
                metadata, name = record.split(b"\t", 1)
                mode, oid, stage = metadata.split()
                if mode in REGULAR_MODES and stage == b"0":
                    entries[os.fsdecode(name)] = GitVersion(mode.decode("ascii"), oid.decode("ascii"))

        for target, name in zip(targets, names, strict=True):
            committed, staged = tree.get(name), entries.get(name)
            if not committed or not staged:
                return ReviewFacts(count, boundary="unresolved_target")
            current = self.working_version(target, len(committed.oid))
            if not current:
                return ReviewFacts(count, boundary="unresolved_target")
            if current.mode != committed.mode or staged.mode != committed.mode:
                return ReviewFacts(count, boundary="file_mode_change")
            if staged != committed and current != staged:
                return ReviewFacts(count, boundary="index_only_changes")
        return ReviewFacts(count, count, index_operation=operation)

    def has_matching_version(self, path: PurePosixPath, committed: GitVersion | None) -> bool:
        current = self.working_version(path, len(committed.oid) if committed else None)
        return bool(current and committed and current.oid == committed.oid)

    def working_version(self, path: PurePosixPath, hash_length: int | None) -> GitVersion | None:
        # Open only regular files beneath the trusted root, with no symlink traversal.
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        with ExitStack() as stack:
            directory = os.open(self.root, directory_flags)
            stack.callback(os.close, directory)
            try:
                for part in path.parts[:-1]:
                    directory = os.open(part, directory_flags, dir_fd=directory)
                    stack.callback(os.close, directory)
                candidate = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                if not stat.S_ISREG(candidate.st_mode):
                    raise ValueError("unverified file type")
                fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            except FileNotFoundError:
                return None
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                limit = 1024 * 1024
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit
                        or (info.st_dev, info.st_ino) != (candidate.st_dev, candidate.st_ino)):
                    raise ValueError("unverified file type or size")
                if hash_length is None:
                    return None
                content = handle.read(limit + 1)
                if len(content) != info.st_size:
                    raise ValueError("target changed while checking it")
                latest = os.fstat(handle.fileno())
                if latest.st_ctime_ns != info.st_ctime_ns:
                    raise ValueError("target changed while checking it")
        digest = hashlib.new("sha1" if hash_length == 40 else "sha256", usedforsecurity=False)
        digest.update(f"blob {len(content)}\0".encode())
        digest.update(content)
        mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
        return GitVersion(mode, digest.hexdigest())
