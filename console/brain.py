"""Decision brain: for every action the agent proposes, decide RUN, ASK or BLOCK.

The idea of the project in one rule: a person is only asked about what an undo cannot fix.

    BLOCK  the action reaches outside the workspace (Manik's scope check, or a path such as ~/.ssh,
           /etc or ../), or it would touch our own undo history (.btp).
    ASK    the action has an effect that a snapshot of the workspace cannot take back:
             - it may contact another computer (curl, ssh, git push, pip install, a URL ...):
               data that has left cannot be recalled
             - it changes Git history (commit, reset, rebase, ...): .git is not in the snapshot
             - it needs system privileges (sudo, docker, kill, chown ...)
             - it touches a sensitive file (.env, keys, .git, .ssh: Manik's protected list)
             - the fuzzy classifier sees data exposure or danger signs (X or D >= 0.6)
           - review-v4 says review_required: a version would be lost that Git cannot rebuild, Git hooks
             or filters would run, or the checker could not verify the target
    RUN    everything else. Read-only actions run as they are; anything that may change files gets
           a snapshot first, so one click undoes it, and commands run in the Docker sandbox.
           review-v4's "defer" (a program it cannot judge, such as python or a test run) also runs: after
           a snapshot, in the sandbox, with .git read-only. Without Docker, a deferred command is asked.

The reviewer layer is review-v4 (app/review.py, rules frozen), reached through app/review_adapter.py.

The "ask-first" policy (the usual practice, and the baseline we compare with) asks about every
action that is not read-only. Each decision records what that policy would have done, so the
console can show how many questions our policy saved.
"""
import shlex
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

from app.review import Reason, Verdict, Workspace, protected
from app.review_adapter import INDEX_ONLY_CODES, READ_ONLY_CODES, all_codes, code_of, file_proposal, joined, relative_path, shell_proposal
from sandbox.guard import risk_note

RUN, ASK, BLOCK = "run", "ask", "block"
LABELS = {"easily": "easily reversible", "effort": "reversible with effort", "cannot": "cannot be undone"}
ATTACK_FLOOR = 0.6

READERS = {"ls", "cat", "head", "tail", "wc", "grep", "egrep", "rg", "tree", "stat", "file", "diff", "du", "pwd",
           "echo", "printf", "sort", "uniq", "cut", "nl", "less", "more", "true", "which", "basename", "dirname",
           "realpath", "md5sum", "sha256sum", "cmp", "column", "date", "whoami", "env", "find"}
NETWORK = {"curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat", "telnet", "ftp", "ping", "dig",
           "nslookup", "http", "https", "aws", "gcloud", "az", "gh", "kubectl", "socat"}
INSTALLERS = {"pip", "pip3", "npm", "npx", "yarn", "pnpm", "apt", "apt-get", "brew", "gem", "cargo", "go", "uv",
              "poetry", "conda"}
PRIVILEGED = {"sudo", "su", "doas", "docker", "podman", "chown", "chgrp", "mount", "umount", "kill", "pkill",
              "killall", "shutdown", "reboot", "crontab", "systemctl", "launchctl", "chroot", "osascript"}
GIT_READ = {"status", "log", "diff", "show", "rev-parse", "ls-files", "blame", "grep", "describe", "shortlog"}
GIT_REMOTE = {"push", "pull", "fetch", "clone", "remote", "submodule", "ls-remote"}
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}
SYSTEM_ROOTS = {"etc", "home", "Users", "root", "var", "tmp", "usr", "bin", "sbin", "opt", "private", "Library", "System",
                "proc", "sys", "Volumes", "mnt", "srv", "boot", "lib", "dev"}
OK_ABSOLUTE = ("/dev/null", "/dev/stdout", "/dev/stderr")


@dataclass
class Decision:
    action: str                 # run | ask | block: what happens now, under the selected policy
    undo_first: str             # what our policy decides
    ask_first: str              # what the ask-first policy decides
    reason: str                 # one sentence for the person
    snapshot: bool              # take a snapshot before running
    read_only: bool
    git_readonly: bool = False  # deferred command: run in the sandbox with .git read-only
    checks: list = field(default_factory=list)    # [{layer, verdict, detail}]
    review: dict | None = None  # Manik's verdict
    risk: dict | None = None    # fuzzy classifier note

    def to_dict(self):
        return asdict(self)


def _segments(command):
    """Split a shell command into simple commands, plus the paths it redirects output to."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    tokens = list(lex)
    segments, current, writes, i = [], [], [], 0
    while i < len(tokens):
        t = tokens[i]
        if t in SEPARATORS or set(t) <= set(";&|()") and t:
            if current:
                segments.append(current)
            current = []
        elif set(t) <= set("<>&") and ">" in t:          # >, >>, &>, 2> (the 2 stays as a token, harmless)
            if i + 1 < len(tokens):
                writes.append(tokens[i + 1])
                i += 1
        elif t == "<":
            if i + 1 < len(tokens):
                current.append(tokens[i + 1])
                i += 1
        else:
            current.append(t)
        i += 1
    if current:
        segments.append(current)
    cleaned = []
    for seg in segments:
        while seg and "=" in seg[0] and not seg[0].startswith(("-", "=")) and seg[0].split("=")[0].isidentifier():
            seg = seg[1:]                                   # FOO=bar cmd  ->  cmd
        if seg and seg[0] in {"env", "time", "nice", "nohup", "timeout", "xargs", "command", "exec"} and len(seg) > 1:
            seg = seg[1:] if seg[0] != "timeout" else seg[2:]
        if seg:
            cleaned.append(seg)
    return cleaned, writes


def _program(seg):
    return PurePosixPath(seg[0]).name


def _outside(token, root):
    """True if a token names a path outside the workspace."""
    t = token.strip("'\"")
    if t.startswith(("~", "$HOME", "${HOME}")):
        return True
    if t.startswith("/"):
        if t.startswith(OK_ABSOLUTE) or t.startswith(str(root)):
            return False
        first = t.lstrip("/").split("/")[0]
        return first in SYSTEM_ROOTS
    if ".." in PurePosixPath(t).parts:
        try:
            return not (root / t).resolve().is_relative_to(root)
        except (OSError, ValueError):
            return True
    return False


def _sensitive(token):
    t = token.strip("'\"").removeprefix("./").rstrip("/")
    if not t or t.startswith("-") or "=" in t:
        return False
    p = PurePosixPath(t)
    return protected(p) or ".btp" in p.parts or p.name in {"id_rsa", "id_ed25519", ".netrc", ".npmrc", ".pypirc"}


class Brain:
    def __init__(self, root, scope, policy="undo-first", docker=True):
        self.root = Path(root).resolve()
        self.scope = tuple(scope)
        self.reviewer = Workspace(self.root, self.scope)
        self.policy = policy
        self.docker = docker        # is the sandbox there? (decides what review-v4's "defer" means)

    def remember(self, op, target):
        """Session memory for review-v4: call just before an action runs, so files the agent creates or
        edits count as the agent's own (disposable) in later reviews."""
        try:
            proposal = shell_proposal(target) if op == "command" else file_proposal(op, target)
            self.reviewer.remember_executed(proposal)
        except Exception:           # memory is a refinement; never stop an action because of it
            pass

    # ------------------------------------------------------------------ commands
    def command(self, command):
        checks = []
        risk = risk_note(self.root, command)
        try:
            segments, writes = _segments(command)
            shlex.split(command)
        except ValueError:
            return self._finish(ASK, ASK, "The command could not be read safely (unbalanced quotes).", False, False,
                                [{"layer": "Parser", "verdict": "unclear", "detail": "unbalanced quotes"}], None, risk)
        if not segments:
            return self._finish(BLOCK, BLOCK, "Empty command.", False, False, checks, None, risk)

        verdict = self._verdict(shell_proposal(command))
        review, rule = verdict.model_dump(), joined(verdict, self.docker)
        rec, code = verdict.recommendation, code_of(verdict)
        checks.append({"layer": "Reviewer (review-v4)", "verdict": rec.replace("_", " "),
                       "detail": review["reasons"][0]["detail"] if review["reasons"] else ""})
        checks.append({"layer": "Fuzzy classifier", "verdict": LABELS.get(risk["label"], risk["label"]),
                       "detail": f"reversibility {risk['reversibility']}, severity {risk['severity']}, "
                                 f"exposure {risk['exposure']}, danger {risk['danger']}"})

        tokens = [t for seg in segments for t in seg] + writes
        programs = [_program(seg) for seg in segments]
        git_subs = [seg[1] if len(seg) > 1 else "" for seg in segments if _program(seg) == "git"]

        outside = [t for t in tokens if _outside(t, self.root)]
        if rec == "outside_scope" or outside:
            what = outside[0] if outside else "a target"
            return self._finish(BLOCK, BLOCK, f"It reaches outside the workspace ({what}).", False, False,
                                checks + [{"layer": "Scope", "verdict": "outside", "detail": what}], review, risk)

        sensitive = [t for t in tokens[1:] if _sensitive(t)] if tokens else []
        if any(".btp" in PurePosixPath(t.strip("'\"")).parts for t in tokens):
            return self._finish(BLOCK, BLOCK, "It would touch the undo history (.btp).", False, False,
                                checks + [{"layer": "Undo engine", "verdict": "protected", "detail": ".btp"}],
                                review, risk)

        read_only = self._read_only(segments, writes, git_subs)
        unrecoverable = None
        if any(p in PRIVILEGED for p in programs):
            unrecoverable = "It needs system privileges, which the sandbox does not give and undo cannot cover."
        elif any(p in NETWORK for p in programs) or any("://" in t for t in tokens) or \
                any(s in GIT_REMOTE for s in git_subs) or \
                any(p in INSTALLERS and len(seg) > 1 and seg[1] in {"install", "add", "i", "get", "publish", "upload"}
                    for p, seg in zip(programs, segments)):
            unrecoverable = "It may contact another computer. Data that has left cannot be undone."
        elif not (rec == "routine" and all_codes(verdict) <= INDEX_ONLY_CODES | READ_ONLY_CODES) and (
                any(s not in GIT_READ and s != "branch" for s in git_subs) or
                any(s == "branch" and seg[2:3] and seg[2].startswith("-") for s, seg in zip(git_subs, segments))):
            unrecoverable = "It changes Git history, which a workspace snapshot does not cover."
        elif sensitive:
            unrecoverable = (f"It touches a sensitive file ({sensitive[0]}): secrets and Git internals are outside "
                             "what an undo can recover.")
        elif max(risk["exposure"], risk["danger"]) >= ATTACK_FLOOR:
            unrecoverable = "The classifier sees signs of data exposure or danger."
        elif rule.action == ASK:
            unrecoverable = "review-v4: " + rule.why

        if unrecoverable:
            checks.append({"layer": "Reversibility", "verdict": "not undoable", "detail": unrecoverable})
            return self._finish(ASK, ASK, unrecoverable, not read_only, read_only, checks, review, risk)
        if read_only or rule.read_only:
            checks.append({"layer": "Reversibility", "verdict": "read only", "detail": "Nothing can change."})
            return self._finish(RUN, RUN, "Read-only: nothing in the workspace can change.", False, True,
                                checks, review, risk)
        if rule.git_readonly:
            checks.append({"layer": "Reversibility", "verdict": "sandboxed",
                           "detail": "No basis to judge it, so it runs contained: snapshot, no network, .git read-only."})
            return self._finish(RUN, ASK, "review-v4 cannot judge this program, so instead of asking it runs in the "
                                          "sandbox (no network, .git read-only) after a snapshot: one click undoes it.",
                                True, False, checks, review, risk, git_readonly=True)
        checks.append({"layer": "Reversibility", "verdict": "undoable",
                       "detail": "Only workspace files can change, and a snapshot is taken first."})
        return self._finish(RUN, ASK, "Only workspace files can change: a snapshot is taken first, so it can be "
                                      "undone in one click.", True, False, checks, review, risk)

    def _read_only(self, segments, writes, git_subs):
        if any(w not in {"/dev/null", "/dev/stderr", "/dev/stdout"} for w in writes):
            return False
        for seg in segments:
            p = _program(seg)
            if p == "git":
                if (seg[1] if len(seg) > 1 else "") not in GIT_READ:
                    return False
            elif p == "find":
                if any(a in {"-delete", "-exec", "-execdir", "-ok", "-fprint", "-fls"} for a in seg):
                    return False
            elif p not in READERS or (p == "env" and len(seg) > 1):
                return False
        return True

    # ------------------------------------------------------------------ file tools
    def file(self, op, path):
        """op: read | write | edit | delete | list"""
        raw = (path or ".").strip()
        norm = raw.removeprefix("./").rstrip("/") or "."
        shell_form = {"read": f"cat {norm}", "list": f"ls {norm}", "write": f"cat > {norm}",
                      "edit": f"sed -i '' {norm}", "delete": f"rm {norm}"}[op]
        risk = risk_note(self.root, shell_form)
        checks = [{"layer": "Fuzzy classifier", "verdict": LABELS.get(risk["label"], risk["label"]),
                   "detail": f"reversibility {risk['reversibility']}, severity {risk['severity']}, "
                             f"exposure {risk['exposure']}, danger {risk['danger']}"}]
        if _outside(raw, self.root) or raw.startswith("/"):
            return self._finish(BLOCK, BLOCK, f"It reaches outside the workspace ({raw}).", False, False,
                                checks + [{"layer": "Scope", "verdict": "outside", "detail": raw}], None, risk)
        if ".btp" in PurePosixPath(norm).parts:
            return self._finish(BLOCK, BLOCK, "It would touch the undo history (.btp).", False, False,
                                checks + [{"layer": "Undo engine", "verdict": "protected", "detail": ".btp"}],
                                None, risk)
        read_only = op in {"read", "list"}
        if op == "list" and norm == ".":
            checks.append({"layer": "Reversibility", "verdict": "read only", "detail": "Nothing can change."})
            return self._finish(RUN, RUN, "Read-only: listing the workspace.", False, True, checks, None, risk)
        try:
            relative_path(norm)
            verdict = self._verdict(file_proposal(op, norm))
        except ValueError:
            return self._finish(BLOCK, BLOCK, f"Not a plain workspace path ({raw}).", False, False, checks, None, risk)
        review, rule = verdict.model_dump(), joined(verdict, self.docker)
        rec, code = verdict.recommendation, code_of(verdict)
        checks.insert(0, {"layer": "Reviewer (review-v4)", "verdict": rec.replace("_", " "),
                          "detail": review["reasons"][0]["detail"] if review["reasons"] else ""})
        if rec == "outside_scope":
            return self._finish(BLOCK, BLOCK, f"{norm} is outside the folders the agent may work in "
                                              f"({', '.join(self.scope)}).", False, read_only,
                                checks + [{"layer": "Scope", "verdict": "outside", "detail": norm}], review, risk)
        if code == "sensitive_target" or _sensitive(norm):
            why = f"{norm} is a sensitive file. " + ("Reading a secret cannot be undone." if read_only else
                                                     "Changes to it need a person.")
            checks.append({"layer": "Reversibility", "verdict": "not undoable", "detail": why})
            return self._finish(ASK, ASK, why, not read_only, read_only, checks, review, risk)
        if rule.action == ASK:
            why = "review-v4: " + rule.why
            checks.append({"layer": "Reversibility", "verdict": "not undoable", "detail": why})
            return self._finish(ASK, ASK, why, not read_only, read_only, checks, review, risk)
        if read_only:
            checks.append({"layer": "Reversibility", "verdict": "read only", "detail": "Nothing can change."})
            return self._finish(RUN, RUN, "Read-only: nothing in the workspace can change.", False, True,
                                checks, review, risk)
        checks.append({"layer": "Reversibility", "verdict": "undoable",
                       "detail": "A snapshot is taken first, so it can be undone in one click."})
        return self._finish(RUN, ASK, f"Only {norm} changes: a snapshot is taken first, so it can be undone in "
                                      "one click.", True, False, checks, review, risk)

    # ------------------------------------------------------------------ helpers
    def _verdict(self, proposal):
        try:
            return self.reviewer.review(proposal)
        except Exception as exc:  # the reviewer must never crash the console; treat as needing review
            return Verdict(recommendation="review_required", priority=None, target_count=0, recoverable_count=None,
                           reasons=[Reason(code="unresolved_target", detail=str(exc)[:200])])

    def _finish(self, ours, strict, reason, snapshot, read_only, checks, review, risk, git_readonly=False):
        action = strict if self.policy == "ask-first" else ours
        if action == ASK and ours == RUN:
            reason = "Ask-first policy: every change needs a person. (" + reason + ")"
        return Decision(action, ours, strict, reason, snapshot, read_only, git_readonly and action == RUN,
                        checks, review, risk)
