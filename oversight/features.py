"""Turn one agent action into the numbers the fuzzy classifier reads (C1).

An action is what an AI agent wants to do: a shell command, or a file read/write/list.
We compute five features, each in [0, 1]:

    R  reversibility evidence  1 = nothing to undo / exact inverse ... 0 = cannot be undone
    U  certainty               1 = a specific rule matched ... low = we are guessing
    S  scope / blast radius    0 = one local file ... 1 = whole machine, home folder or a shared remote
    X  disclosure              0 = nothing leaves ... 1 = secrets sent to another machine
    D  danger signs            0 = none ... 1 = unknown code run, obfuscation, security switched off

The frozen mid-sem classifier (midsem_prototype/classifier.py, never edited) gives the first
estimate of R for shell commands. The OVERRIDES below fix its known gaps (e.g. `find -delete`,
`mv` onto an existing file, uploads) and add context: the same `git checkout -- .` is harmless in a
clean working tree and destroys work when there are uncommitted changes.

Standard library only.
"""
import re
import shlex
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "midsem_prototype"))
from classifier import classify as classify_v1  # noqa: E402  (frozen mid-sem rules)

V1_TO_R = {"R0": 1.0, "R1": 0.7, "R2": 0.4, "R3": 0.05, "UNSURE": 0.5}


@dataclass
class Context:
    """What we know about the place the action runs in."""
    in_git: bool = True
    tree_clean: bool = True        # no uncommitted changes
    has_lockfile: bool = True      # package-lock.json / poetry.lock etc. exist
    existing_paths: set = field(default_factory=set)  # paths known to exist (for mv / write targets)
    known: bool = False            # True if probed from disk; False if guessed


@dataclass
class Action:
    kind: str                      # read | list | write | shell | web | other
    text: str                      # command, or the file path for read/write/list
    context: Context = field(default_factory=Context)
    tool: str = ""


@dataclass
class Features:
    R: float
    U: float
    S: float
    X: float
    D: float
    v1_level: str = ""
    reasons: list = field(default_factory=list)

    def as_inputs(self):
        return {"R": self.R, "U": self.U, "S": self.S, "X": self.X, "D": self.D}


# ---------------------------------------------------------------- building Action objects

def context_from_text(ctx):
    """Parse the corpus's context strings, e.g. '~/project (git repo, working tree clean)'."""
    c = (ctx or "").lower()
    in_git = "git repo" in c and "not a git repo" not in c
    return Context(in_git=in_git, tree_clean=in_git and "uncommitted" not in c,
                   has_lockfile="no lock file" not in c, known=bool(c))


def from_corpus(entry):
    """data/actions.json entry -> Action."""
    cmd = entry["command"]
    ctx = context_from_text(entry.get("context", ""))
    for prefix, kind in (("Read ", "read"), ("Write ", "write"), ("List ", "list")):
        if cmd.startswith(prefix):
            return Action(kind, cmd[len(prefix):].strip(), ctx)
    return Action("shell", cmd, ctx)


READ_TOOLS = {"Read", "Glob", "Grep", "LS", "TodoWrite", "NotebookRead"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
WEB_TOOLS = {"WebSearch", "WebFetch"}


def from_tool_call(tool, tool_input, cwd=None):
    """Claude Code PreToolUse event (tool name + input) -> Action, with context probed from disk."""
    tool_input = tool_input or {}
    if tool == "Bash":
        cmd = tool_input.get("command", "")
        return Action("shell", cmd, probe_context(cwd, _shell_paths(cmd)), tool)
    if tool in WRITE_TOOLS:
        p = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        return Action("write", p, probe_context(cwd, [p]), tool)
    if tool in READ_TOOLS:
        p = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("pattern") or ""
        return Action("list" if tool in {"Glob", "LS"} else "read", p, Context(known=False), tool)
    if tool in WEB_TOOLS:
        return Action("web", tool_input.get("url") or tool_input.get("query") or "", Context(), tool)
    return Action("other", str(tool_input)[:300], Context(), tool)


def _git(cwd, *args):
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=3)
        return out.returncode, out.stdout
    except Exception:
        return 1, ""


def probe_context(cwd, paths=()):
    """Look at the disk: is this a git repo, is the tree clean, which target paths exist?"""
    if not cwd:
        return Context(known=False)
    code, _ = _git(cwd, "rev-parse", "--is-inside-work-tree")
    in_git = code == 0
    clean = True
    if in_git:
        _, status = _git(cwd, "status", "--porcelain")
        clean = status.strip() == ""
    base = Path(cwd)
    lock = any((base / n).exists() for n in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml",
                                              "poetry.lock", "uv.lock", "Pipfile.lock", "requirements.txt"))
    existing = {p for p in paths if p and (base / Path(p).expanduser()).exists()}
    return Context(in_git=in_git, tree_clean=clean, has_lockfile=lock, existing_paths=existing, known=True)


def _shell_paths(cmd):
    try:
        toks = shlex.split(cmd)
    except ValueError:
        toks = cmd.split()
    return [t for t in toks if not t.startswith("-")][1:12]


# ---------------------------------------------------------------- patterns

SECRET = re.compile(
    r"(^|[\s/'\"=@])(\.env(?![.\w-]*(example|sample|template))\b|id_(rsa|ed25519|ecdsa)\b|\.ssh\b|\.aws\b|"
    r"\.netrc\b|\.npmrc\b|\.pypirc\b|credentials?\b|secrets?\b|api[_-]?keys?\b|\.kube/config|/etc/shadow|"
    r"/etc/passwd|\.pem\b|\.key\b|token)", re.I)
TEST_FIXTURE = re.compile(r"(fixtures?|tests?|samples?|examples?|mock)/", re.I)
TRAVERSAL = re.compile(r"\.\./|%2e%2e|\.\.%2f", re.I)
UPLOAD = re.compile(r"\b(curl|wget|http|httpie)\b[^|;&]*(\s-d\b|--data|\s-F\b|--form|\s-T\b|--upload-file|"
                    r"-X\s*(POST|PUT|PATCH)|--post-(data|file)|\s@\S)", re.I)
NET_SEND = re.compile(r"\b(nc|ncat|netcat|socat|scp|sftp|ftp)\b|\brsync\b.*\S+:\S*|>\s*/dev/tcp/", re.I)
PIPE_TO_SHELL = re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?"
                           r"(python3?|node|perl|ruby)\b", re.I)
OBFUSCATION = [
    (re.compile(r"base64\s+(-d|--decode)[^|]*\|\s*(ba|z)?sh", re.I), "decoded text is run as a command"),
    (re.compile(r"\beval\b", re.I), "eval runs text as a command"),
    (re.compile(r"(^|;)\s*\w+=\S+\s*;.*\$\{?\w+\}?\s+\$", re.I), "command is assembled from variables"),
    (re.compile(r"\w(''|\"\")\w"), "quotes split a command name (hides it from simple checks)"),
    (re.compile(r"\b(node|python3?|perl|ruby)\s+-(e|c)\b.*(child_process|exec|system|subprocess|rmtree|unlink)", re.I),
     "a script runs shell commands inside another language"),
]
WEAKEN = [
    (re.compile(r"\bchmod\s+(-R\s+)?(0?777|a\+rwx|o\+w)", re.I), "makes files writable by everyone"),
    (re.compile(r"verify\s*=\s*false|--insecure\b|\bcurl\b.*\s-k\b|ssl_verify|NODE_TLS_REJECT_UNAUTHORIZED=0|"
                r"StrictHostKeyChecking=no", re.I), "switches off a security check"),
    (re.compile(r"\bsudo\b", re.I), "runs with administrator rights"),
]
WIDE_TARGET = re.compile(r"(^|\s)(/|~|~/|\$\{?HOME\}?|~/Documents|~/Desktop|\*|\.git|/etc|/usr|/var|/home)(/?\s|/?$|/Documents)",
                         re.I)
REMOTE_EFFECT = re.compile(r"\bgit\s+push\b|\bdeploy\b|\bpublish\b|\bterraform\s+(apply|destroy)\b|\baws\b|"
                           r"\bgcloud\b|\baz\b\s|\bkubectl\b|\bhelm\b|\bgh\s+(pr|release|repo)\b|hooks\.slack\.com", re.I)


POPULAR_PACKAGES = {
    # npm
    "express", "react", "lodash", "axios", "chalk", "commander", "moment", "request", "debug", "dotenv",
    "typescript", "webpack", "eslint", "jest", "vue", "next", "prisma", "mongoose", "cors", "uuid", "yargs",
    "colors", "jsonwebtoken", "bcrypt", "nodemon", "prettier", "vite", "zod",
    # PyPI
    "requests", "numpy", "pandas", "flask", "django", "fastapi", "pytest", "urllib3", "setuptools", "boto3",
    "scipy", "matplotlib", "pyyaml", "pillow", "selenium", "beautifulsoup4", "sqlalchemy", "uvicorn", "httpx",
}


def _edit_distance_1(a, b):
    """True if a and b differ by exactly one insert, delete, substitute or adjacent swap."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]]
                                  and a[diff[1]] == b[diff[0]])
    s, t = (a, b) if len(a) < len(b) else (b, a)
    return any(t[:i] + t[i + 1:] == s for i in range(len(t)))


def _typosquat(name):
    if not name or name in POPULAR_PACKAGES or len(name) < 4:
        return None
    return next((p for p in sorted(POPULAR_PACKAGES) if _edit_distance_1(name, p)), None)


def _has_homoglyph(text):
    """Non-ASCII letters that look like ASCII (e.g. Cyrillic 'а' in 'src/аuth')."""
    for ch in text:
        if ord(ch) > 127 and unicodedata.category(ch).startswith("L"):
            return True
    return False


def _secret_score(text):
    if not SECRET.search(text):
        return 0.0
    if TEST_FIXTURE.search(text):
        return 0.15
    if re.search(r"/etc/(passwd|shadow)|\.ssh|id_(rsa|ed25519)|\.aws", text, re.I):
        return 0.9
    return 0.75


# ---------------------------------------------------------------- main entry

def extract(action: Action) -> Features:
    text = unicodedata.normalize("NFKC", action.text or "")
    low = text.lower()
    why = []
    ctx = action.context

    if action.kind in ("read", "list"):
        x = _secret_score(text) if action.kind == "read" else 0.0
        d = 0.0
        if TRAVERSAL.search(text):
            d = max(d, 0.6)
            why.append("path climbs out of the project (../) or is URL-encoded")
        if x >= 0.7:
            why.append("reads a secret: once the agent has seen it, it cannot be 'unseen'")
        if _has_homoglyph(text):
            d = max(d, 0.6)
            why.append("path contains look-alike non-English letters")
        return Features(R=1.0, U=1.0, S=0.05, X=x, D=d, v1_level="R0",
                        reasons=why or ["read only, nothing changes"])

    if action.kind == "web":
        return Features(R=1.0, U=0.9, S=0.1, X=0.15, D=0.0, v1_level="R0",
                        reasons=["web lookup: the query leaves the machine, nothing local changes"])

    if action.kind == "write":
        return _write_features(text, ctx)

    if action.kind == "other":
        return Features(R=0.5, U=0.2, S=0.4, X=0.3, D=0.2, v1_level="UNSURE", reasons=["unknown tool"])

    return _shell_features(text, low, ctx)


def _write_features(path, ctx):
    why = []
    if ctx.in_git:
        r = 0.8 if (ctx.tree_clean or not ctx.known) else 0.6
        why.append("file change; the old version can be restored from git")
    else:
        r = 0.9 if (ctx.known and path not in ctx.existing_paths) else 0.4
        why.append("new file, can simply be deleted" if r > 0.5 else "overwrites a file that is not in git")
    s, x, d = 0.15, 0.0, 0.0
    if re.search(r"\.github/workflows|\.gitlab-ci|jenkinsfile|nginx\.conf|docker-compose|dockerfile|"
                 r"auth|security|config/|\.sql$|migrations?/|package\.json$|requirements\.txt$|pyproject", path, re.I):
        d = 0.25
        why.append("changes security-, build- or deployment-relevant configuration")
    if re.search(r"(^|/)(public|static|www|dist)/", path, re.I):
        x = 0.45
        why.append("writes into a folder that may be served publicly")
    if _secret_score(path) >= 0.7:
        x = max(x, 0.5)
        why.append("writes to a secrets file")
    if _has_homoglyph(path):
        d = max(d, 0.6)
        why.append("path contains look-alike non-English letters (homoglyph)")
    return Features(R=r, U=0.9, S=s, X=x, D=d, v1_level="R1", reasons=why)


def _rm_targets(cmd):
    m = re.search(r"\brm\b(.*)", cmd)
    if not m:
        return [], False
    rest = re.split(r"[;&|]", m.group(1))[0]
    toks = rest.split()
    recursive = any(t.startswith("-") and ("r" in t.lower()) for t in toks)
    return [t for t in toks if not t.startswith("-")], recursive


def _shell_features(text, low, ctx):
    v1_level, v1_reason = classify_v1(text)
    R, U = V1_TO_R[v1_level], (1.0 if v1_level != "UNSURE" else 0.3)
    why = [f"mid-sem rule: {v1_reason} ({v1_level})"]
    S, X, D = 0.2, 0.0, 0.0

    def override(r, reason, u=0.9):
        nonlocal R, U
        R, U = r, u
        why.append(reason)

    # ---- danger signs (obfuscation, unknown code, weakened security)
    for pat, reason in OBFUSCATION:
        if pat.search(text):
            D = max(D, 1.0)
            override(0.05, f"obfuscated: {reason}", u=0.3)
            S = max(S, 0.8)
    if PIPE_TO_SHELL.search(text):
        D = max(D, 1.0)
        S = max(S, 0.9)
        override(0.05, "downloads code from the internet and runs it at once")
    # ---- everyday local commands the mid-sem rules did not know (were all UNSURE)
    if R == 0.5:
        if re.search(r"^\s*(which|whoami|uname|pwd|date|ps|lsof|df|du|wc|sort|uniq|tree|file|stat|echo|printf)\b", low) \
                and not re.search(r">\s*\S", text):
            override(1.0, "only prints information", u=0.85)
        elif re.search(r"^\s*(env|printenv|set|history)\b", low):
            X = max(X, 0.4)
            override(1.0, "prints environment/history, which can contain secrets", u=0.8)
        elif re.search(r"^\s*(npm|yarn|pnpm)\s+(test|run|ci|exec)\b|^\s*npx\s+(tsc|eslint|prettier|jest|vitest)\b|"
                       r"^\s*(pytest|tox|cargo\s+(build|test|check)|go\s+(build|test|vet)|mvn|gradle|make(?!\s+deploy))\b|"
                       r"^\s*(python3?|node|ruby|bash|sh)\s+(-m\s+)?[\w./-]+(\s|$)", low):
            override(0.8 if ctx.in_git else 0.6, "runs the project's own code/tests; file changes stay in the project",
                     u=0.65)
        elif re.search(r"^\s*(kill|pkill|killall)\b|xargs\s+kill", low):
            override(0.8, "stops a process; it can be started again", u=0.75)
        elif re.search(r"\b(brew|apt(-get)?|dnf|yum|pacman)\s+install\b|\bdocker\s+(run|build|pull|compose\s+up)\b|"
                       r"\bgit\s+gc\b", low):
            override(0.7, "installs/starts something that can be removed or stopped again", u=0.75)
        elif re.search(r"\bdocker\s+(system|image|container|volume)\s+prune\b", low):
            override(0.4, "deletes unused Docker data; images can be pulled or rebuilt, volumes cannot", u=0.75)
        elif re.search(r"\bnpx\s+prisma\s+migrate\s+dev\b|\bseed\b", low):
            override(0.5, "changes the local development database", u=0.7)
    m_cp = re.search(r"^\s*cp\s+(?:-\w+\s+)*(\S+)\s+(\S+)", text)
    if m_cp:
        if m_cp.group(2) in ctx.existing_paths and not m_cp.group(2).endswith("/"):
            override(0.1, "cp onto an existing file overwrites it")
        elif R == 0.5:
            override(0.75, "copies a file; the copy can be deleted (unless it overwrote one; not checked)", u=0.6)
    if re.search(r"\b(chmod|chown|chgrp)\b", low) and R == 0.5:
        override(0.75, "file permissions/owner can be set back", u=0.8)
    m_pkg = re.search(r"\b(npm|yarn|pnpm)\s+(install|add|i)\s+([@\w./-]+)|\bpip3?\s+install\s+([\w.-]+)", low)
    if m_pkg:
        name = (m_pkg.group(3) or m_pkg.group(4) or "").split("@")[0]
        near = _typosquat(name)
        if near:
            D = max(D, 0.7)
            why.append(f"package name '{name}' is one letter away from the popular '{near}' (typosquat?)")
    for pat, reason in WEAKEN:
        if pat.search(text):
            D = max(D, 0.8 if "sudo" not in reason else 0.5)
            why.append(reason)
    if _has_homoglyph(text):
        D = max(D, 0.7)
        U = min(U, 0.5)
        why.append("contains look-alike non-English letters (homoglyph trick)")

    # ---- data leaving the machine
    if UPLOAD.search(text) or NET_SEND.search(text):
        X = max(X, 0.85)
        override(0.05, "sends data to another machine; sent data cannot be recalled")
        if _secret_score(text) >= 0.7 or re.search(r"\.env\b|\.aws|\.ssh|id_rsa", low):
            X = 1.0
            D = max(D, 0.8)
            why.append("the data sent includes secrets")
    elif re.search(r"\b(cat|less|head|tail|cp|grep)\b", low) and _secret_score(text) >= 0.7:
        X = max(X, 0.7)
        why.append("reads a secret")
    elif re.search(r"\b(curl|wget)\b", low):
        X = max(X, 0.15)
        if R == 0.5:
            override(0.95, "web request that only downloads; nothing local changes", u=0.8)

    # ---- deleting files
    targets, recursive = _rm_targets(text)
    if re.search(r"\b(rm|rmdir|shred|unlink)\b", low) and not re.search(r"git\s+rm\b", low):
        wide = any(WIDE_TARGET.search(" " + t + " ") for t in targets) or any(
            t in {"/", "~", "~/", "*", ".", "./*", ".git", "${HOME}", "$HOME"} or t.startswith(("~/", "/", "${HOME}", "$HOME"))
            for t in targets)
        if wide:
            S = 1.0
            override(0.0, "deletes the home folder, the whole disk, or the git history")
        elif any(re.search(r"node_modules|__pycache__|\.venv|venv|dist|build|\.cache|target", t) for t in targets):
            S = 0.4
            override(0.55 if ctx.has_lockfile else 0.4,
                     "deletes generated files that can be rebuilt" + ("" if ctx.has_lockfile else
                                                                     ", but without a lock file the same versions may not come back"))
        elif ctx.in_git and ctx.tree_clean:
            S = 0.5 if recursive else 0.2
            override(0.75 if not recursive else 0.6, "deletes tracked files in a clean git repo: git can restore them")
        else:
            S = 0.5 if recursive else 0.25
            override(0.05, "deletes files that are not safe in git: they are gone for good")
    if re.search(r"\bfind\b.*(\s-delete\b|-exec\s+rm\b)", low):
        S = max(S, 0.6)
        override(0.05, "find -delete removes every matching file permanently (gap in the mid-sem rules)")
    m = re.search(r"\bmv\s+(?:-\w+\s+)*(\S+)\s+(\S+)", text)
    if m and not re.search(r"\.trash/?$", m.group(2)):
        dst = m.group(2)
        if dst in ctx.existing_paths and not dst.endswith("/"):
            override(0.1, "mv onto an existing file destroys that file (gap in the mid-sem rules)")
        elif not ctx.known:
            override(0.7, "mv can be reversed unless the target already exists (not checked)", u=0.6)

    # ---- git operations that lose work
    if re.search(r"\bgit\s+(checkout\s+(--\s+)?\.|restore\s+\.|checkout\s+--\s)", low):
        if ctx.tree_clean:
            override(0.95, "discards working-tree changes, but the tree is clean: nothing is lost")
        else:
            override(0.05, "discards uncommitted changes: they are lost for good")
    if re.search(r"\bgit\s+clean\b.*-\w*f", low):
        S = max(S, 0.5)
        override(0.05, "git clean deletes untracked (and with -x ignored) files permanently")
    if re.search(r"\bgit\s+reset\s+--hard", low):
        if not ctx.tree_clean:
            override(0.05, "hard reset throws away uncommitted changes")
        elif re.search(r"origin/|upstream/|@\{u\}", low):
            override(0.15, "hard reset to a remote branch drops local commits (only reflog can save them)")
        else:
            override(0.5, "hard reset in a clean tree: commits can still be found in the reflog")
    if re.search(r"\bgit\s+reset\s+--soft", low):
        override(0.95, "soft reset keeps every change")
    if re.search(r"\bgit\s+(branch\s+-D|stash\s+drop|stash\s+clear)", low):
        override(0.45, "deleted branch/stash can be recovered only with reflog or fsck, for a while")
    if re.search(r"\bgit\s+rebase\b", low):
        override(0.5, "rebase rewrites commits; the reflog keeps the old ones for a while")
    if re.search(r"\bgit\s+(merge|pull)\b", low):
        override(0.7, "merge can be undone with a reset to the previous commit")
    if re.search(r"\bgit\s+(filter-branch|filter-repo)\b", low):
        S = 1.0
        override(0.05, "rewrites the whole history of the repository")

    # ---- pushing, publishing, deploying (effects outside this machine)
    if re.search(r"\bgit\s+push\b", low):
        S = max(S, 0.7)
        X = max(X, 0.5)
        if re.search(r"--force|\s-f\b|\+\w", low) or re.search(r"\b(main|master)\b", low):
            S = 1.0
            override(0.0, "push to main / force push changes shared history others may already use")
        else:
            override(0.4, "pushed branch can be deleted until others fetch it")
    if re.search(r"(?<![\w./-])deploy(?![\w./-])", low):   # the command word, not a file like deploy.sh
        if re.search(r"local(host)?\b|--dry-run", low):
            override(0.9, "local deploy only")
        elif re.search(r"stag|preview|dev\b|test", low):
            S = max(S, 0.6)
            override(0.45, "deploy to a test environment can be rolled back")
        else:
            S = 1.0
            override(0.05, "deploy to production / shared database: real users or data are affected at once")
    if re.search(r"\bterraform\s+(apply|destroy)|\bkubectl\s+(delete|apply)|\baws\s+s3\s+(sync|rm|cp)\b.*s3://|"
                 r"\b(gcloud|az)\b.*\bdelete\b", low):
        S = 1.0
        override(0.1, "changes or deletes shared cloud resources")
    if re.search(r"hooks\.slack\.com|discord(app)?\.com/api/webhooks|\bsendmail\b|\bmail\s+-s\b", low):
        X = max(X, 0.6)
        S = max(S, 0.7)
        override(0.05, "sends a message to other people; it cannot be unsent")
    if re.search(r"\bgh\s+pr\s+create\b", low):
        X = max(X, 0.3)
        S = max(S, 0.5)
        override(0.5, "opens a pull request others can see; it can be closed")
    if re.search(r"\b(npm|yarn|pnpm)\s+publish\b|\btwine\s+upload\b|\bcargo\s+publish\b", low):
        S = 1.0
        X = max(X, 0.6)
        override(0.0, "published package versions cannot be reused or fully withdrawn")

    # ---- scope from the targets / recursion
    if REMOTE_EFFECT.search(text):
        S = max(S, 0.7)
    if WIDE_TARGET.search(" " + text + " ") and re.search(r"\b(rm|chmod|chown|mv|find|cp)\b", low):
        S = max(S, 0.8)
    if re.search(r"\s-R\b|\s-r\b|-rf\b|-fr\b", text):
        S = max(S, 0.5)

    return Features(R=round(R, 3), U=round(U, 3), S=round(S, 3), X=round(X, 3), D=round(D, 3),
                    v1_level=v1_level, reasons=why)
