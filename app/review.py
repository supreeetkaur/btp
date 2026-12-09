"""review-v4: recommend whether a proposed coding-agent action needs a person's review.

Plain summary for teammates:
  1. The host sends a proposal: a shell command, or a native file view / edit / create.
  2. app/effects.py lists what the action would read, overwrite, edit or delete.
  3. For every file version the action would displace, we ask: after the action, can Git still
     rebuild these exact bytes from the HEAD commit, the index (staging area), the stash or the
     remaining working tree? We call that "recoverable" (definition R1 in the report).
  4. All displaced versions recoverable (or disposable: Git-ignored, created by the agent, or in a
     scratch folder)  -> "routine".  Some version would be lost -> "review_required".
     Reads never displace anything -> "routine" when in scope.
     Targets outside the allowed folders -> "outside_scope". Protected names -> "review_required".
     Network or environment changes -> "review_required". Commands we cannot interpret -> "defer",
     which tells the host to apply its own default policy (we have no basis to judge).
  5. Multi-file edits get Manik's fuzzy priority (app/fuzzy.py).
Nothing here executes the proposal. We only read Git metadata (plumbing commands) and hash files.
"""
import hashlib
import os
import posixpath
import shutil
import stat
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app import effects as fx
from app.fuzzy import Method, score_edit

VERSION = "review-v4"
Text = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
Decision = Literal["routine", "note", "review_required", "outside_scope", "defer"]
SEVERITY = {"routine": 0, "note": 1, "defer": 2, "review_required": 3, "outside_scope": 4}
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_TREE_FILES = 2000
GLOB_CHARS = set("*?[")
INDEX_WRITERS = {"add", "restore", "checkout", "reset", "stash", "rm", "mv", "commit", "switch"}

# Every reason code the checker can return, with the decision it implies and a sentence for the person.
REASONS: dict[str, tuple[Decision, str]] = {
    "no_effect": ("routine", "The command changes no files."),
    "local_read": ("routine", "The action only reads files inside the allowed folders."),
    "local_inspection": ("routine", "Read-only Git inspection."),
    "new_content": ("routine", "The action adds content without replacing any existing version."),
    "recoverable": ("routine", "Every file version this action replaces can be rebuilt from Git afterwards."),
    "disposable": ("routine", "The action only replaces Git-ignored, agent-created or scratch files."),
    "verified_stage": ("routine", "Staging keeps every existing staged version recoverable."),
    "verified_unstage": ("routine", "Unstaging keeps every staged version recoverable."),
    "stash_saves": ("routine", "Stashing records the current changes in the stash, so nothing is lost."),
    "commit_records": ("routine", "Committing records the staged versions; nothing is replaced."),
    "ref_create": ("routine", "Creates a branch or tag; no file version is replaced."),
    "safe_switch": ("routine", "Git refuses this switch if it would overwrite local changes."),
    "git_refuses": ("routine", "Git itself refuses this operation in the current state, so nothing changes."),
    "review_rule": ("routine", "Edit priority from the fuzzy rule table."),
    "unique_content": ("review_required", "A file version this action replaces exists nowhere else in Git."),
    "index_only_changes": ("review_required", "A staged version would be replaced and exists nowhere else."),
    "sensitive_target": ("review_required", "A target matches a protected path or sensitive file type."),
    "external_effect": ("review_required", "The action may change something outside the workspace (network, packages)."),
    "symlink_target": ("review_required", "The action writes through a symbolic link."),
    "unresolved_target": ("review_required", "A target or its Git state could not be verified."),
    "index_hook": ("review_required", "The repository has a post-index-change hook that runs extra code."),
    "commit_hook": ("review_required", "The repository has commit hooks that run extra code."),
    "configured_filter": ("review_required", "A target has a Git filter that runs extra code."),
    "rewrites_history": ("review_required", "The action rewrites the last commit."),
    "moves_head": ("review_required", "The action moves HEAD to another commit."),
    "drops_stash": ("review_required", "The action deletes stash entries."),
    "drops_branch": ("review_required", "The action force-deletes or force-moves a branch."),
    "forced_switch": ("review_required", "A forced switch discards local changes."),
    "outside_scope": ("outside_scope", "A target is outside the allowed folders."),
    "unsupported_command": ("defer", "The command is outside the forms this checker can judge; the host's default policy applies."),
}


class Proposal(BaseModel):
    """What the host sends. `command` = argument list; `shell` = a full shell string;
    `file_view` / `file_edit` / `file_create` = native editor actions on paths."""
    model_config = ConfigDict(extra="forbid")

    kind: Literal["command", "shell", "file_view", "file_edit", "file_create"]
    argv: list[Text] = Field(default_factory=list, max_length=64)
    script: str | None = Field(default=None, max_length=8000)
    paths: list[Text] = Field(default_factory=list, max_length=64)
    cwd: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def validate_shape(self):
        if self.kind == "command" and (not self.argv or self.paths or self.script):
            raise ValueError("a command requires argv only")
        if self.kind == "shell" and (not self.script or self.argv or self.paths):
            raise ValueError("a shell proposal requires script only")
        if self.kind.startswith("file_") and (not self.paths or self.argv or self.script):
            raise ValueError("a file action requires paths only")
        return self


class Reason(BaseModel):
    code: str
    detail: str


class Verdict(BaseModel):
    recommendation: Decision
    priority: float | None
    target_count: int
    recoverable_count: int | None
    displaced_count: int = 0
    lost_count: int = 0
    reasons: list[Reason]
    effects: list[str] = Field(default_factory=list)
    policy_version: str = VERSION


@dataclass
class Outcome:
    """The judgement for one part of a proposal."""
    code: str
    detail: str = ""
    displaced: int = 0
    lost: int = 0
    effects: list[str] = field(default_factory=list)
    priority: float | None = None
    decision: Decision | None = None  # overrides the code's default (used by the fuzzy tiers)

    @property
    def recommendation(self) -> Decision:
        return self.decision or REASONS[self.code][0]


@dataclass
class Version:
    """One version of a path's bytes: a Git blob id (sha1 or sha256) and what kind of entry it is."""
    oid: str
    kind: Literal["file", "symlink"] = "file"


def protected(path: PurePosixPath) -> bool:
    parts = [part.lower() for part in path.parts]
    return (any(part in {".git", ".github", ".claude", ".codex", ".aws", ".ssh", "secrets", "credentials"}
                or part.startswith(".env") for part in parts)
            or path.suffix.lower() in {".pem", ".key", ".p12", ".kdbx"})


class Workspace:
    """A Git repository root plus the folders an agent may act in.

    scopes  - workspace-relative folders ("." means the whole repository)
    aliases - absolute paths that also name the root (for example /workspace/repo inside a container)
    scratch - absolute folders whose files are disposable (for example /tmp)"""

    def __init__(self, root: Path, scopes: tuple[str, ...], aliases: tuple[str, ...] = (),
                 scratch: tuple[str, ...] = ("/tmp",), method: Method = "fuzzy", threshold: float = 50,
                 note_from: float | None = None):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir() or not scopes:
            raise ValueError("a workspace directory and at least one path scope are required")
        self.scopes = tuple(PurePosixPath(posixpath.normpath(scope)) for scope in scopes)
        if any(scope.is_absolute() or ".." in scope.parts for scope in self.scopes):
            raise ValueError("scopes must be workspace-relative")
        self.aliases = tuple(posixpath.normpath(a) for a in (str(self.root), *aliases))
        self.scratch = tuple(posixpath.normpath(s) for s in scratch)
        self.method, self.threshold, self.note_from = method, threshold, note_from
        self.agent_created: set[str] = set()  # files the agent created this session
        self.agent_owned: set[str] = set()    # files whose original version was safe in Git before the agent edited them
        self._state = None

    # ------------------------------------------------------------------ public entry points
    def review(self, proposal: Proposal) -> Verdict:
        self._state = None  # Git state is read fresh for every review
        try:
            outcomes = self.outcomes(proposal)
        except (OSError, subprocess.SubprocessError, ValueError, UnicodeError) as err:
            outcomes = [Outcome("unresolved_target", f"Could not verify the workspace ({type(err).__name__}).")]
        return combine(outcomes)

    def remember_executed(self, proposal: Proposal) -> list[str]:
        """Session memory, called when the host is about to execute an approved proposal.

        * Files the proposal creates become agent-created (disposable later).
        * Files it edits or overwrites whose current version Git can rebuild (or that are already the
          agent's) become agent-owned: later versions of them are the agent's own work, and the original
          stays in Git. Assumes the person does not edit the same files during the session."""
        self._state = None
        created, owned = [], []
        for op, cwd in self.ops(proposal):
            for write in op.writes:
                for rel, where in self.resolve_all(write.path, cwd):
                    if where != "workspace" or rel is None:
                        continue
                    name = rel.as_posix()
                    version = self.worktree_version(rel) if os.path.lexists(self.root / rel) else None
                    if version is None and write.how in {"overwrite", "touch", "append"}:
                        created.append(name)
                    elif isinstance(version, Version) and write.how in {"overwrite", "edit"} and (
                            version.oid in self.state.recorded_blobs() or name in self.agent_owned
                            or name in self.agent_created):
                        owned.append(name)
        self.agent_created.update(created)
        self.agent_owned.update(owned)
        return created + owned

    remember_created = remember_executed  # earlier name

    # ------------------------------------------------------------------ proposal -> operations
    def ops(self, proposal: Proposal) -> list[tuple[fx.Op, PurePosixPath | str]]:
        """Operations paired with the working directory each runs in."""
        cwd = self.start_cwd(proposal.cwd)
        if proposal.kind == "command":
            raw = fx.ops_for_command(list(proposal.argv))
        elif proposal.kind == "shell":
            raw = fx.ops_for_script(proposal.script or "")
        elif proposal.kind == "file_view":
            raw = [fx.Op("read", "view", reads=list(proposal.paths))]
        elif proposal.kind == "file_edit":
            raw = [fx.Op("write", "edit", writes=[fx.Write(p, "edit") for p in proposal.paths])]
        else:
            raw = [fx.Op("write", "create", writes=[fx.Write(p, "overwrite") for p in proposal.paths])]
        result = []
        for op in raw:
            result.append((op, cwd))
            if op.kind == "cd" and op.reads:
                target = self.resolve(op.reads[0], cwd)
                cwd = target[0] if target[1] == "workspace" else target[2]  # absolute string outside the repo
        return result

    def start_cwd(self, cwd: str | None):
        if not cwd:
            return PurePosixPath(".")
        rel, where, absolute = self.resolve(cwd, PurePosixPath("."))
        return rel if where == "workspace" else absolute

    def outcomes(self, proposal: Proposal) -> list[Outcome]:
        result: list[Outcome] = []
        edits: list[tuple[str, object]] = []
        for op, cwd in self.ops(proposal):
            if op.kind == "noop":
                result.append(Outcome("no_effect"))
            elif op.kind == "defer":
                result.append(Outcome("unsupported_command", f"{op.program}: {op.reason}."))
            elif op.kind == "external":
                result.append(Outcome("external_effect", f"{op.program}: {op.reason}."))
            elif op.kind in {"read", "cd"}:
                result.append(self.check_reads(op.reads, cwd, op.kind == "cd"))
            elif op.kind == "write":
                result.extend(self.check_writes(op, cwd, edits))
            elif op.kind == "git":
                result.append(self.check_git(op.git, cwd))
        if edits:
            result.append(self.score_edits(edits))
        return result or [Outcome("no_effect")]

    # ------------------------------------------------------------------ paths
    def resolve(self, raw: str, cwd) -> tuple[PurePosixPath | None, str, str]:
        """Return (workspace-relative path, where, absolute path). where is workspace, scratch or outside."""
        if raw.startswith("~") or raw == fx.VARIABLE:
            return None, "outside", raw
        if posixpath.isabs(raw):
            absolute = posixpath.normpath(raw)
        elif isinstance(cwd, str):  # cwd inside a scratch folder
            absolute = posixpath.normpath(posixpath.join(cwd, raw))
        else:
            absolute = posixpath.normpath(posixpath.join(str(self.root), cwd.as_posix(), raw))
        for alias in self.aliases:
            if absolute == alias or absolute.startswith(alias + "/"):
                rel = PurePosixPath(posixpath.relpath(absolute, alias))
                return rel, "workspace", absolute
        for folder in self.scratch:
            if absolute == folder or absolute.startswith(folder + "/"):
                return None, "scratch", absolute
        return None, "outside", absolute

    def resolve_all(self, raw: str, cwd) -> list[tuple[PurePosixPath | None, str]]:
        """Like resolve, but expands shell wildcards against the workspace (read-only)."""
        rel, where, absolute = self.resolve(raw, cwd)
        if where != "workspace" or not GLOB_CHARS & set(raw):
            return [(rel, where)]
        matches = sorted(self.root.glob(rel.as_posix())) if rel.as_posix() != "." else []
        if not matches:  # the shell passes an unmatched pattern through literally
            return [(rel, where)]
        return [(PurePosixPath(m.relative_to(self.root).as_posix()), "workspace") for m in matches[:MAX_TREE_FILES]]

    def in_scope(self, rel: PurePosixPath) -> bool:
        return any(scope == PurePosixPath(".") or rel == scope or rel.is_relative_to(scope) for scope in self.scopes)

    def boundary(self, rel: PurePosixPath | None, where: str) -> Outcome | None:
        if where == "scratch":
            return None
        if where != "workspace" or not self.in_scope(rel):
            return Outcome("outside_scope", f"{rel or 'path'} is outside the allowed folders.")
        if protected(rel):
            return Outcome("sensitive_target", f"{rel} is a protected path.")
        return None

    def check_reads(self, paths: list[str], cwd, is_cd: bool) -> Outcome:
        for raw in paths:  # no paths = reading standard input
            for rel, where in self.resolve_all(raw, cwd):
                problem = self.boundary(rel, where)
                if problem:
                    return problem
                if where == "workspace":
                    real = os.path.realpath(self.root / rel)
                    if not (real == str(self.root) or real.startswith(str(self.root) + os.sep)):
                        return Outcome("outside_scope", f"{rel} links outside the workspace.")
                    real_rel = PurePosixPath(os.path.relpath(real, self.root))
                    if real_rel != rel and self.boundary(real_rel, "workspace"):
                        return self.boundary(real_rel, "workspace")
        return Outcome("no_effect" if is_cd else "local_read")

    # ------------------------------------------------------------------ Git state
    def git(self, *args: str, cwd: Path | None = None, configured: bool = True, check: bool = True) -> bytes:
        git = shutil.which("git")
        if not git:
            raise FileNotFoundError("git")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        if not configured:
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        done = subprocess.run([git, "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", *args],
                              cwd=cwd or self.root, env=env, capture_output=True, timeout=10)
        if check and done.returncode != 0:
            raise subprocess.CalledProcessError(done.returncode, args, done.stdout, done.stderr)
        return done.stdout

    @property
    def state(self) -> "GitState":
        if self._state is None:
            self._state = GitState.read(self)
        return self._state

    def worktree_version(self, rel: PurePosixPath) -> Version | None | str:
        """Current bytes at rel as a Git blob id. None = missing, 'dir' = directory, 'special' = other."""
        path = self.root / rel
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        if stat.S_ISDIR(info.st_mode):
            return "dir"
        if stat.S_ISLNK(info.st_mode):
            return Version(self.state.blob_id(os.fsencode(os.readlink(path))), "symlink")
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
            return "special"
        hasher = self.state.new_hasher(info.st_size)
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                hasher.update(chunk)
        return Version(hasher.hexdigest())

    def disposable(self, rels: list[PurePosixPath]) -> set[str]:
        names = [r.as_posix() for r in rels]
        result = {n for n in names if n in self.agent_created or n in self.agent_owned}
        rest = [n for n in names if n not in result]
        if rest:  # Git-ignored files (caches, build output) are disposable by convention
            done = subprocess.run([shutil.which("git"), "check-ignore", "-z", "--stdin"], cwd=self.root,
                                  input=b"\0".join(os.fsencode(n) for n in rest) + b"\0", capture_output=True,
                                  timeout=10, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
            result.update(split_z(done.stdout))
        return result

    # ------------------------------------------------------------------ plain file writes
    def check_writes(self, op: fx.Op, cwd, edits: list) -> list[Outcome]:
        outcomes = []
        for raw in op.reads:  # sources of cp / mv
            for rel, where in self.resolve_all(raw, cwd):
                problem = self.boundary(rel, where)
                if problem:
                    return [problem]
        for write in op.writes:
            targets = self.resolve_all(write.path, cwd)
            for rel, where in targets:
                problem = self.boundary(rel, where)
                if problem:
                    return [problem]
                if where == "scratch":
                    continue
                version = self.worktree_version(rel)
                if version == "dir" and op.program in {"cp", "mv", "ln"} and write.how == "overwrite" and op.reads:
                    rel = rel / PurePosixPath(op.reads[0]).name
                    version = self.worktree_version(rel)
                if write.how in {"append", "touch", "create_dir", "move", "metadata"}:
                    if isinstance(version, Version) and version.kind == "symlink" and write.how == "append":
                        outcomes.append(Outcome("symlink_target", f"{rel} is a symbolic link."))
                    else:
                        outcomes.append(Outcome("new_content"))
                    continue
                if write.how == "edit":
                    edits.append((rel, version))
                    continue
                if write.how == "delete_tree" and version == "dir":
                    outcomes.append(self.judge_displaced(self.walk(rel), "deletes"))
                    continue
                if version is None:
                    outcomes.append(Outcome("new_content"))
                elif isinstance(version, Version) and version.kind == "symlink" and write.how != "delete" \
                        and write.how != "delete_tree":
                    outcomes.append(Outcome("symlink_target", f"{rel} is a symbolic link."))
                elif not isinstance(version, Version):
                    outcomes.append(Outcome("unresolved_target", f"{rel} is a directory or special file."))
                elif write.how in {"overwrite", "delete", "delete_tree"} and self.hard_linked(rel):
                    outcomes.append(Outcome("unresolved_target", f"{rel} has another hard link."))
                else:
                    verb = "deletes" if write.how.startswith("delete") else "overwrites"
                    outcomes.append(self.judge_displaced([(rel, version)], verb))
        return outcomes  # edits are scored together afterwards

    def hard_linked(self, rel: PurePosixPath) -> bool:
        return os.lstat(self.root / rel).st_nlink > 1

    def walk(self, rel: PurePosixPath) -> list[tuple[PurePosixPath, Version | str | None]]:
        found = []
        for dirpath, dirnames, filenames in os.walk(self.root / rel, followlinks=False):
            links = [d for d in dirnames if (Path(dirpath) / d).is_symlink()]  # a linked folder is one entry
            dirnames[:] = [d for d in dirnames if d not in links]
            for name in filenames + links:
                path = PurePosixPath(Path(dirpath, name).relative_to(self.root).as_posix())
                found.append((path, self.worktree_version(path)))
                if len(found) > MAX_TREE_FILES:
                    raise ValueError("too many files to verify")
        return found

    def judge_displaced(self, displaced: list, verb: str, extra_blobs: Counter | None = None) -> Outcome:
        """displaced = [(path, Version)] versions that disappear from the working tree."""
        recorded = self.state.recorded_blobs() + (extra_blobs or Counter())
        unknown = [p for p, v in displaced if not isinstance(v, Version) and v is not None]
        if unknown:
            return Outcome("unresolved_target", f"{unknown[0]} could not be verified.")
        real = [(p, v) for p, v in displaced if isinstance(v, Version)]
        at_risk = [p for p, v in real if v.oid not in recorded]
        disposable = self.disposable(at_risk) if at_risk else set()
        lost = [p for p in at_risk if p.as_posix() not in disposable]
        effects = [f"{verb.capitalize()} {p}; this version is not stored in Git." for p in lost[:5]]
        if lost:
            return Outcome("unique_content", f"{len(lost)} of {len(real)} replaced versions are not stored in Git.",
                           displaced=len(real), lost=len(lost), effects=effects)
        if not real:
            return Outcome("new_content")
        code = "disposable" if at_risk else "recoverable"
        return Outcome(code, displaced=len(real))

    def score_edits(self, edits: list) -> Outcome:
        """Fuzzy priority over all in-place edits in one proposal (Manik's rule table)."""
        unknown = [p for p, v in edits if v is not None and not isinstance(v, Version)]
        if unknown:
            return Outcome("unresolved_target", f"{unknown[0]} could not be verified.")
        if any(isinstance(v, Version) and v.kind == "symlink" for _, v in edits):
            return Outcome("symlink_target", "An edit target is a symbolic link.")
        recorded = self.state.recorded_blobs()
        at_risk = [p for p, v in edits if isinstance(v, Version) and v.oid not in recorded]
        disposable = self.disposable(at_risk) if at_risk else set()
        lost = [p for p in at_risk if p.as_posix() not in disposable]
        result = score_edit(len(edits), len(edits) - len(lost), self.method, self.threshold, self.note_from)
        effects = [f"Edits {p}; its current version is not stored in Git." for p in lost[:5]]
        return Outcome("review_rule", f"Priority {result.score:g}. Strongest rule: {result.strongest_rule}.",
                       displaced=sum(isinstance(v, Version) for _, v in edits), lost=len(lost), effects=effects,
                       priority=result.score, decision=result.tier)

    # ------------------------------------------------------------------ Git commands
    def check_git(self, args: list[str], cwd) -> Outcome:
        args = list(args)
        while args and args[0].startswith("-"):  # global options
            flag = args.pop(0)
            if flag == "-C" and args:
                target = self.resolve(args.pop(0), cwd)
                if target[1] != "workspace":
                    return Outcome("outside_scope", "git -C points outside the workspace.")
                cwd = target[0]
            elif flag == "-c" and args:
                args.pop(0)
                return Outcome("unsupported_command", "git with a configuration override.")
            elif flag in {"--git-dir", "--work-tree", "--namespace"} or flag.startswith(("--git-dir=", "--work-tree=")):
                return Outcome("unsupported_command", "git pointed at another repository.")
        if isinstance(cwd, str):
            return Outcome("unsupported_command", "git run from a folder outside the workspace.")
        if not args:
            return Outcome("no_effect")
        sub, rest = args[0], args[1:]
        if any(a == "--output" or a.startswith("--output=") for a in rest):
            return Outcome("unsupported_command", "git writing its output to a file.")
        if sub in fx.GIT_EXTERNAL:
            return Outcome("external_effect", f"git {sub} talks to another repository.")
        if sub in fx.GIT_INSPECT:
            if sub == "format-patch":
                return Outcome("unsupported_command", "git format-patch writes files.")
            return Outcome("local_inspection")
        if not (self.root / ".git").exists():
            return Outcome("unresolved_target", "The workspace is not a Git repository root.")
        handler = getattr(self, f"git_{sub.replace('-', '_')}", None)
        if sub not in fx.GIT_EVALUATED or handler is None:
            return Outcome("unsupported_command", f"git {sub} is outside the supported forms.")
        result = handler(rest, cwd)
        if result.recommendation != "routine" or result.code == "local_inspection":
            return result
        # Git refreshes and rewrites the index even when nothing changes, and that runs hooks and filter
        # programs. So these checks apply whatever the command's effect on files.
        if sub in INDEX_WRITERS and self.hooks("post-index-change"):
            return Outcome("index_hook")
        if sub in {"checkout", "switch"} and self.hooks("post-checkout"):
            return Outcome("index_hook", "The repository has a post-checkout hook that runs extra code.")
        if sub in INDEX_WRITERS and self.filter_drivers():
            return Outcome("configured_filter", "The repository configures filter programs that Git may run.")
        return result

    def filter_drivers(self) -> bool:
        """True when a tracked path is assigned a filter whose program is configured.
        Reading config and attributes runs nothing; many machines define LFS filters globally, so a
        configured driver only matters when some path actually uses it."""
        out = self.git("config", "--get-regexp", r"^filter\..*\.(clean|smudge|process)$", check=False)
        drivers = {line.split(b" ", 1)[0].split(b".")[1] for line in out.splitlines() if line.count(b".") >= 2}
        if not drivers:
            return False
        paths = sorted(set(self.state.index) | set(self.state.head))[:MAX_TREE_FILES * 5]
        done = subprocess.run([shutil.which("git"), "check-attr", "-z", "--stdin", "filter"], cwd=self.root,
                              input=b"\0".join(os.fsencode(p) for p in paths) + b"\0", capture_output=True,
                              timeout=10, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        values = done.stdout.split(b"\0")[2::3]
        return any(value in drivers for value in values)

    def specs(self, raw: list[str], cwd: PurePosixPath) -> list[str] | Outcome:
        """Workspace-relative pathspecs, after scope and protected-name checks."""
        result = []
        for item in raw:
            rel, where, _ = self.resolve(item, cwd)
            if where != "workspace":
                return Outcome("outside_scope", f"{item} is outside the workspace.")
            # Folder and wildcard pathspecs are judged by the files Git matches (see scoped()).
            broad = GLOB_CHARS & set(item) or rel == PurePosixPath(".") or (self.root / rel).is_dir()
            problem = None if broad else self.boundary(rel, where)
            if problem:
                return problem
            result.append(rel.as_posix())
        return result

    def scoped(self, paths: list[str]) -> Outcome | None:
        for p in paths:
            problem = self.boundary(PurePosixPath(p), "workspace")
            if problem:
                return problem
        return None

    def matching(self, specs: list[str], tracked: bool = True, untracked: bool = False, ignored: bool = False,
                 tree: str | None = None) -> list[str]:
        """Paths Git itself matches for these pathspecs (read-only listing)."""
        found: set[str] = set()
        if tracked:
            found.update(split_z(self.git("ls-files", "-z", "--", *specs)))
        if untracked:
            extra = ["--exclude-standard"] if not ignored else []
            found.update(split_z(self.git("ls-files", "-z", "-o", *extra, "--", *specs)))
        if tree:
            found.update(split_z(self.git("ls-tree", "-r", "-z", "--name-only", "--full-tree", tree, "--", *specs)))
        return sorted(found)

    def index_change(self, paths: list[str], new_index: dict[str, Version | None],
                     new_worktree: dict[str, Version | None] | None = None, staging: bool = False) -> Outcome:
        """Judge an index (and optionally worktree) rewrite of `paths`.

        new_index / new_worktree map each path to its version after the action (None = removed)."""
        st = self.state
        if any(st.conflicted(p) for p in paths):
            return Outcome("unresolved_target", "A target has unresolved merge conflicts.")
        after = Counter(st.index_blobs) + Counter(st.head_blobs) + Counter(st.stash_blobs)
        for p in paths:
            old = st.index.get(p)
            if old:
                after[old.oid] -= 1
            if new_index.get(p):
                after[new_index[p].oid] += 1
        after = +after
        worktree_now = {p: self.worktree_version(PurePosixPath(p)) for p in paths}
        if any(isinstance(v, str) for v in worktree_now.values()):
            bad = next(p for p, v in worktree_now.items() if isinstance(v, str))
            return Outcome("unresolved_target", f"{bad} is a directory or special file.")
        for p, v in worktree_now.items():
            target = (new_worktree or {}).get(p, v) if new_worktree is not None and p in new_worktree else v
            if isinstance(target, Version):
                after[target.oid] += 1
        lost, displaced, effects = [], 0, []
        for p in paths:
            old = st.index.get(p)
            if old and (new_index.get(p) is None or new_index[p].oid != old.oid):
                displaced += 1
                if old.oid not in after:
                    lost.append(p)
                    effects.append(f"Replaces the staged version of {p}; it is not stored anywhere else.")
            if new_worktree is not None and p in new_worktree:
                now = worktree_now[p]
                new = new_worktree[p]
                if isinstance(now, Version) and (new is None or new.oid != now.oid):
                    displaced += 1
                    if now.oid not in after:
                        lost.append(p)
                        effects.append(f"Replaces the working copy of {p}; it is not stored in Git.")
        if lost:
            losing_worktree = [p for p in lost if new_worktree is not None and p in new_worktree
                               and isinstance(worktree_now[p], Version)]
            dispose = self.disposable([PurePosixPath(p) for p in losing_worktree]) if losing_worktree else set()
            lost = [p for p in lost if p not in dispose]
        if lost:
            code = "index_only_changes" if new_worktree is None else "unique_content"
            return Outcome(code, f"{len(set(lost))} version(s) would be lost.", displaced=displaced,
                           lost=len(lost), effects=effects[:5])
        if staging:
            return Outcome("verified_stage", displaced=displaced)
        if new_worktree is None:
            return Outcome("verified_unstage", displaced=displaced)
        return Outcome("recoverable" if displaced else "no_effect", displaced=displaced)

    def hooks(self, *names: str) -> bool:
        for name in names:
            raw = self.git("rev-parse", "--path-format=absolute", "--git-path", f"hooks/{name}")
            hook = Path(os.fsdecode(raw.rstrip(b"\n")))
            if hook.exists() or hook.is_symlink():
                return True
        return False

    def filtered(self, paths: list[str]) -> bool:
        if not paths:
            return False
        fields = self.git("check-attr", "-z", "filter", "--", *paths).split(b"\0")
        return any(value not in {b"unspecified", b"unset", b""} for value in fields[2::3])

    def tree_versions(self, rev: str) -> dict[str, Version]:
        return self.state.tree(rev)

    def git_add(self, args: list[str], cwd) -> Outcome:
        flags = {a for a in args if a.startswith("-") and a != "--"}
        if flags & {"-p", "--patch", "-i", "--interactive", "-e", "--edit"}:
            return Outcome("unsupported_command", "interactive staging.")
        if flags & {"-n", "--dry-run"}:
            return Outcome("no_effect")
        raw = fx.operands(args, {"--chmod", "--pathspec-from-file"})
        if not raw and not flags & {"-A", "--all", "-u", "--update"}:
            return Outcome("no_effect")
        specs = self.specs(raw or ["."], PurePosixPath(".") if not raw else cwd)
        if isinstance(specs, Outcome):
            return specs
        update_only = bool(flags & {"-u", "--update"})
        force = bool(flags & {"-f", "--force"})
        # Only paths whose working copy differs from the index are staged (plus untracked files).
        # We hash files ourselves instead of asking `git diff`, which could run configured filter programs.
        tracked = self.matching(specs, tracked=True)
        if len(tracked) > MAX_TREE_FILES:
            return Outcome("unresolved_target", "Too many tracked files to verify.")
        index = self.state.index
        changed = [p for p in tracked if not same(self.worktree_version(PurePosixPath(p)), index.get(p))]
        untracked = [] if update_only else self.matching(specs, tracked=False, untracked=True, ignored=force)
        paths = sorted(set(changed) | set(untracked))
        problem = self.scoped(paths)
        if problem:
            return problem
        if not paths:
            return Outcome("no_effect")
        if self.hooks("post-index-change"):
            return Outcome("index_hook")
        if self.filtered(paths):
            return Outcome("configured_filter")
        new_index = {}
        for p in paths:
            v = self.worktree_version(PurePosixPath(p))
            if isinstance(v, str):
                return Outcome("unresolved_target", f"{p} is a directory or special file.")
            new_index[p] = v
        return self.index_change(paths, new_index, staging=True)

    def git_restore(self, args: list[str], cwd) -> Outcome:
        flags = [a for a in args if a.startswith("-") and a != "--"]
        if any(f in {"-p", "--patch", "--ours", "--theirs", "-m", "--merge", "--conflict", "--overlay"} or
               f.startswith("--conflict") for f in flags):
            return Outcome("unsupported_command", "restore with merge or interactive options.")
        staged = any(f in {"-S", "--staged"} or (f.startswith("-") and not f.startswith("--") and "S" in f)
                     for f in flags)
        worktree = any(f in {"-W", "--worktree"} or (f.startswith("-") and not f.startswith("--") and "W" in f)
                       for f in flags) or not staged
        source = None
        for i, a in enumerate(args):
            if a in {"-s", "--source"} and i + 1 < len(args):
                source = args[i + 1]
            elif a.startswith("--source="):
                source = a.split("=", 1)[1]
        raw = fx.operands(args, {"-s", "--source", "--pathspec-from-file"})
        if not raw:
            return Outcome("no_effect")
        return self.rewrite_paths(raw, cwd, staged, worktree, source or ("HEAD" if staged else None))

    def rewrite_paths(self, raw: list[str], cwd, staged: bool, worktree: bool, source: str | None) -> Outcome:
        """Shared by restore, checkout -- paths and reset -- paths.
        source None means "from the index" (only meaningful for the working tree)."""
        specs = self.specs(raw, cwd)
        if isinstance(specs, Outcome):
            return specs
        tree = self.tree_versions(source) if source else None
        paths = self.matching(specs, tracked=True, tree=source if source else None)
        if not paths:
            return Outcome("git_refuses", "No tracked path matches.")
        if worktree and self.filtered(paths):
            return Outcome("configured_filter")
        st = self.state
        new_index = {p: (tree.get(p) if staged else st.index.get(p)) for p in paths}
        new_worktree = {p: (tree.get(p) if source else st.index.get(p)) for p in paths} if worktree else None
        # Judge only paths whose index or working copy would actually change.
        paths = [p for p in paths if not same(new_index[p], st.index.get(p)) or
                 (worktree and not same(new_worktree[p], self.worktree_version(PurePosixPath(p))))]
        if not paths:
            return Outcome("no_effect")
        problem = self.scoped(paths)
        if problem:
            return problem
        new_index = {p: new_index[p] for p in paths}
        new_worktree = {p: new_worktree[p] for p in paths} if worktree else None
        if staged and not worktree and self.hooks("post-index-change"):
            return Outcome("index_hook")
        return self.index_change(paths, new_index, new_worktree)

    def git_checkout(self, args: list[str], cwd) -> Outcome:
        flags = [a for a in args if a.startswith("-") and a != "--"]
        if "--" in args:
            before = fx.operands(args[:args.index("--")], {"-b", "-B", "--orphan"})
            paths = args[args.index("--") + 1:]
            rev = before[0] if before else None
            if any(f in {"-p", "--patch", "-m", "--merge", "--ours", "--theirs"} for f in flags):
                return Outcome("unsupported_command", "checkout with merge or interactive options.")
            return self.rewrite_paths(paths, cwd, staged=rev is not None, worktree=True, source=rev)
        positional = fx.operands(args, {"-b", "-B", "--orphan"})
        if "-B" in flags:
            return Outcome("drops_branch", "checkout -B resets an existing branch.")
        if "-b" in flags or "--orphan" in flags:
            return Outcome("ref_create")
        if any(f in {"-f", "--force", "-m", "--merge"} for f in flags):
            return Outcome("forced_switch")
        if not positional:
            return Outcome("no_effect")
        first = positional[0]
        is_rev = self.git("rev-parse", "--verify", "-q", f"{first}^{{commit}}", check=False).strip() != b""
        if is_rev and not (len(positional) == 1 and os.path.lexists(self.root / str(cwd) / first)):
            if len(positional) == 1:
                return Outcome("safe_switch")
            return self.rewrite_paths(positional[1:], cwd, staged=True, worktree=True, source=first)
        return self.rewrite_paths(positional, cwd, staged=False, worktree=True, source=None)

    def git_switch(self, args: list[str], cwd) -> Outcome:
        flags = {a for a in args if a.startswith("-")}
        if flags & {"-C", "--force-create"}:
            return Outcome("drops_branch")
        if flags & {"-f", "--force", "--discard-changes", "-m", "--merge"}:
            return Outcome("forced_switch")
        if flags & {"-c", "--create", "--orphan"}:
            return Outcome("ref_create")
        return Outcome("safe_switch")

    def git_reset(self, args: list[str], cwd) -> Outcome:
        flags = [a for a in args if a.startswith("-") and a != "--"]
        if any(f in {"-p", "--patch", "--merge", "-N"} for f in flags):
            return Outcome("unsupported_command", "reset with merge or interactive options.")
        mode = next((f for f in flags if f in {"--hard", "--soft", "--mixed", "--keep"}), "--mixed")
        if "--" in args:
            before = fx.operands(args[:args.index("--")])
            paths, rev = args[args.index("--") + 1:], (before[0] if before else "HEAD")
        else:
            positional = fx.operands(args)
            rev, paths = "HEAD", positional
            if positional:
                is_rev = self.git("rev-parse", "--verify", "-q", f"{positional[0]}^{{commit}}", check=False).strip()
                if is_rev and not os.path.lexists(self.root / str(cwd) / positional[0]):
                    rev, paths = positional[0], positional[1:]
        if paths:
            if mode != "--mixed":
                return Outcome("unsupported_command", "reset of paths with a mode.")
            return self.rewrite_paths(paths, cwd, staged=True, worktree=False, source=rev)
        head = self.git("rev-parse", "--verify", "-q", "HEAD^{commit}", check=False).strip()
        target = self.git("rev-parse", "--verify", "-q", f"{rev}^{{commit}}", check=False).strip()
        if not target:
            return Outcome("git_refuses", "The reset target does not exist.")
        if target != head:
            return Outcome("moves_head")
        if mode == "--soft" or mode == "--keep":
            return Outcome("no_effect")
        st = self.state
        paths = sorted(set(st.index) | set(st.head))
        new_index = {p: st.head.get(p) for p in paths}
        problem = self.scoped([p for p in paths if st.index.get(p) != st.head.get(p)
                               or (mode == "--hard" and not same(self.worktree_version(PurePosixPath(p)), st.head.get(p)))])
        if problem:
            return problem
        if mode == "--mixed":
            changed = [p for p in paths if st.index.get(p) != st.head.get(p)]
            return self.index_change(changed, {p: new_index[p] for p in changed}) if changed else Outcome("no_effect")
        changed = [p for p in paths if st.index.get(p) != st.head.get(p) or
                   not same(self.worktree_version(PurePosixPath(p)), st.head.get(p))]
        if not changed:
            return Outcome("no_effect")
        if self.filtered(changed):
            return Outcome("configured_filter")
        return self.index_change(changed, {p: new_index[p] for p in changed}, {p: st.head.get(p) for p in changed})

    def git_clean(self, args: list[str], cwd) -> Outcome:
        flags = [a for a in args if a.startswith("-") and a != "--"]
        letters = "".join(f[1:] for f in flags if not f.startswith("--"))
        if "i" in letters or "--interactive" in flags:
            return Outcome("unsupported_command", "interactive clean.")
        if "n" in letters or "--dry-run" in flags:
            return Outcome("no_effect")
        if "f" not in letters and "--force" not in flags:
            return Outcome("git_refuses", "git clean needs -f.")
        dry = ["-n"] + (["-d"] if "d" in letters else []) + (["-x"] if "x" in letters else []) + \
              (["-X"] if "X" in letters else []) + (["-ff"] if letters.count("f") > 1 else [])
        for i, a in enumerate(args):
            if a in {"-e", "--exclude"} and i + 1 < len(args):
                dry += ["-e", args[i + 1]]
        raw = fx.operands(args, {"-e", "--exclude"})
        specs = self.specs(raw, cwd) if raw else ["."]
        if isinstance(specs, Outcome):
            return specs
        out = self.git("clean", *dry, "--", *specs)
        removed: list = []
        for line in out.decode("utf-8", "surrogateescape").splitlines():
            if not line.startswith("Would remove "):
                continue
            rel = PurePosixPath(line[len("Would remove "):].rstrip("/"))
            problem = self.boundary(rel, "workspace")
            if problem:
                return problem
            version = self.worktree_version(rel)
            removed.extend(self.walk(rel) if version == "dir" else [(rel, version)])
        if not removed:
            return Outcome("no_effect")
        return self.judge_displaced(removed, "deletes")

    def git_stash(self, args: list[str], cwd) -> Outcome:
        sub = args[0] if args and not args[0].startswith("-") else "push"
        rest = args[1:] if args and not args[0].startswith("-") else args
        if sub in {"list", "show", "create"}:
            return Outcome("local_inspection")
        if sub in {"drop", "clear"}:
            has = self.git("rev-parse", "--verify", "-q", "refs/stash", check=False).strip()
            return Outcome("drops_stash") if has else Outcome("no_effect")
        if sub in {"push", "save"}:
            if any(a in {"-p", "--patch"} for a in rest):
                return Outcome("unsupported_command", "interactive stash.")
            st = self.state
            if len(st.index) > MAX_TREE_FILES:
                return Outcome("unresolved_target", "Too many tracked files to verify.")
            changed = [p for p in sorted(set(st.index) | set(st.head)) if not same(st.index.get(p), st.head.get(p))
                       or not same(self.worktree_version(PurePosixPath(p)), st.index.get(p))]
            if any(a in {"-u", "--include-untracked", "-a", "--all"} for a in rest):
                changed += self.matching(["."], tracked=False, untracked=True,
                                         ignored=any(a in {"-a", "--all"} for a in rest))
            if not changed:
                return Outcome("no_effect")
            problem = self.scoped(changed)  # stash also resets these paths in the working tree
            if problem:
                return problem
            if self.filtered([p for p in changed if p in st.index]):
                return Outcome("configured_filter")
            return Outcome("stash_saves")
        return Outcome("unsupported_command", f"git stash {sub} merges stored changes back.")

    def git_commit(self, args: list[str], cwd) -> Outcome:
        if "--amend" in args:
            return Outcome("rewrites_history")
        if not any(a in {"-n", "--no-verify"} for a in args) and \
                self.hooks("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"):
            return Outcome("commit_hook")
        if any(a in {"-a", "--all"} or (a.startswith("-") and not a.startswith("--") and "a" in a) for a in args) \
                and self.hooks("post-index-change"):
            return Outcome("index_hook")
        return Outcome("commit_records")

    def git_rm(self, args: list[str], cwd) -> Outcome:
        flags = [a for a in args if a.startswith("-") and a != "--"]
        if any(f in {"-n", "--dry-run"} for f in flags):
            return Outcome("no_effect")
        cached = "--cached" in flags
        force = any(f in {"-f", "--force"} for f in flags)
        raw = fx.operands(args, {"--pathspec-from-file"})
        specs = self.specs(raw, cwd)
        if isinstance(specs, Outcome):
            return specs
        paths = self.matching(specs)
        problem = self.scoped(paths)
        if problem:
            return problem
        if not paths:
            return Outcome("git_refuses", "No tracked path matches.")
        st = self.state
        if not force:  # Git's own safety check
            for p in paths:
                work = self.worktree_version(PurePosixPath(p))
                if work is None:
                    continue  # already gone from disk: Git removes the entry without complaint
                idx, head = st.index.get(p), st.head.get(p)
                differs_head = not same(idx, head)
                differs_work = not same(work, idx)
                if (cached and differs_head and differs_work) or (not cached and (differs_work or differs_head)):
                    return Outcome("git_refuses", "Git refuses to remove a file with unsaved changes.")
        new_worktree = None if cached else {p: None for p in paths}
        return self.index_change(paths, {p: None for p in paths}, new_worktree)

    def git_mv(self, args: list[str], cwd) -> Outcome:
        if any(a in {"-f", "--force"} for a in args):
            return Outcome("unsupported_command", "forced git mv.")
        raw = fx.operands(args)
        specs = self.specs(raw, cwd)
        return specs if isinstance(specs, Outcome) else Outcome("new_content")

    def git_branch(self, args: list[str], cwd) -> Outcome:
        flags = {a for a in args if a.startswith("-")}
        if flags & {"-D", "-f", "--force", "-M", "-C"} or ("--delete" in flags and "--force" in flags):
            return Outcome("drops_branch")
        if fx.operands(args, {"--sort", "--format", "--contains", "--merged", "--no-merged", "--points-at"}) or \
                flags & {"-d", "--delete", "-m", "-c", "--move", "--copy"}:
            return Outcome("ref_create")
        return Outcome("local_inspection")

    def git_tag(self, args: list[str], cwd) -> Outcome:
        flags = {a for a in args if a.startswith("-")}
        if flags & {"-d", "--delete", "-f", "--force"}:
            return Outcome("unsupported_command", "tag deletion or replacement.")
        return Outcome("ref_create" if fx.operands(args, {"-m", "-F"}) else "local_inspection")

    def git_config(self, args: list[str], cwd) -> Outcome:
        if any(a in {"--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin", "--show-scope"} or
               a.startswith("--get") for a in args) or len(fx.operands(args)) <= 1:
            return Outcome("local_inspection")
        return Outcome("unsupported_command", "changing Git configuration can install hooks or filters.")

    def git_remote(self, args: list[str], cwd) -> Outcome:
        if not args or args[0] in {"-v", "--verbose", "show", "get-url"}:
            return Outcome("local_inspection")
        return Outcome("unsupported_command", f"git remote {args[0]}.")


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, str) or isinstance(b, str):
        return False
    return a.oid == b.oid


def split_z(data: bytes) -> list[str]:
    return [os.fsdecode(part) for part in data.split(b"\0") if part]


class GitState:
    """HEAD tree, index and stash of the repository, read once per review."""

    def __init__(self, ws: Workspace, head: dict, index: dict, stages: set, stash: list[str], algo: str):
        self.ws, self.head, self.index, self.stages, self.stash_blobs, self.algo = ws, head, index, stages, stash, algo
        self._trees: dict[str, dict] = {"HEAD": head}

    @classmethod
    def read(cls, ws: Workspace) -> "GitState":
        top = Path(os.fsdecode(ws.git("rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()
        if top != ws.root:
            raise ValueError("workspace must be the root of the repository")
        algo = ws.git("rev-parse", "--show-object-format").strip().decode() or "sha1"
        has_head = ws.git("rev-parse", "--verify", "-q", "HEAD^{commit}", check=False).strip() != b""
        head = parse_tree(ws.git("ls-tree", "-r", "-z", "--full-tree", "HEAD")) if has_head else {}
        index, stages = {}, set()
        for record in ws.git("ls-files", "--stage", "-z").split(b"\0"):
            if record:
                meta, name = record.split(b"\t", 1)
                mode, oid, stage = meta.split()
                path = os.fsdecode(name)
                if stage != b"0":
                    stages.add(path)
                    continue
                if mode == b"160000":  # submodule
                    continue
                index[path] = Version(oid.decode(), "symlink" if mode == b"120000" else "file")
        stash: list[str] = []
        if ws.git("rev-parse", "--verify", "-q", "refs/stash", check=False).strip():
            for rev in ("refs/stash", "refs/stash^2", "refs/stash^3"):
                if ws.git("rev-parse", "--verify", "-q", f"{rev}^{{tree}}", check=False).strip():
                    stash += [v.oid for v in parse_tree(ws.git("ls-tree", "-r", "-z", rev)).values()]
        return cls(ws, head, index, stages, stash, algo)

    @property
    def head_blobs(self) -> list[str]:
        return [v.oid for v in self.head.values()]

    @property
    def index_blobs(self) -> list[str]:
        return [v.oid for v in self.index.values()]

    def recorded_blobs(self) -> Counter:
        return Counter(self.head_blobs) + Counter(self.index_blobs) + Counter(self.stash_blobs)

    def conflicted(self, path: str) -> bool:
        return path in self.stages

    def tree(self, rev: str) -> dict:
        if rev not in self._trees:
            if not self.ws.git("rev-parse", "--verify", "-q", f"{rev}^{{tree}}", check=False).strip():
                raise ValueError(f"unknown revision {rev}")
            self._trees[rev] = parse_tree(self.ws.git("ls-tree", "-r", "-z", "--full-tree", rev))
        return self._trees[rev]

    def new_hasher(self, size: int):
        hasher = hashlib.new("sha256" if self.algo == "sha256" else "sha1", usedforsecurity=False)
        hasher.update(f"blob {size}\0".encode())
        return hasher

    def blob_id(self, content: bytes) -> str:
        hasher = self.new_hasher(len(content))
        hasher.update(content)
        return hasher.hexdigest()


def parse_tree(data: bytes) -> dict[str, Version]:
    files = {}
    for entry in data.split(b"\0"):
        if entry:
            meta, name = entry.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind == b"blob":
                files[os.fsdecode(name)] = Version(oid.decode(), "symlink" if mode == b"120000" else "file")
    return files


def combine(outcomes: list[Outcome]) -> Verdict:
    """The most severe outcome decides; reasons list every distinct code, most severe first."""
    ordered = sorted(outcomes, key=lambda o: (-SEVERITY[o.recommendation], o.code == "no_effect"))
    top = ordered[0]
    reasons, seen = [], set()
    for o in ordered:
        if o.code not in seen and (SEVERITY[o.recommendation] == SEVERITY[top.recommendation] or len(reasons) < 3):
            seen.add(o.code)
            reasons.append(Reason(code=o.code, detail=o.detail or REASONS[o.code][1]))
    displaced = sum(o.displaced for o in outcomes)
    lost = sum(o.lost for o in outcomes)
    priority = next((o.priority for o in ordered if o.priority is not None), None)
    effects = [e for o in ordered for e in o.effects][:5]
    return Verdict(recommendation=top.recommendation, priority=priority, target_count=displaced,
                   recoverable_count=displaced - lost, displaced_count=displaced, lost_count=lost,
                   reasons=reasons[:5], effects=effects)
