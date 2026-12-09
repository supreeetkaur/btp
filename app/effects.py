"""Turn a proposed shell command into the file effects the reviewer must check.

Plain summary for teammates:
  * We never run the command. We parse it (with bashlex) and list what each part would do:
    which paths it reads, which it overwrites, edits or deletes, and which Git operation it is.
  * Anything we do not understand becomes a "defer" operation: the host's own policy decides.
  * Network and environment changes (pip install, git push, curl) become "external" operations.
The workspace checks in app/review.py then decide whether the displaced file versions can be rebuilt.
"""
from dataclasses import dataclass, field
from typing import Literal

import bashlex

WriteHow = Literal["overwrite", "append", "edit", "delete", "delete_tree", "create_dir", "touch", "move", "metadata"]
OpKind = Literal["read", "write", "git", "cd", "noop", "defer", "external"]


@dataclass
class Write:
    path: str
    how: WriteHow


@dataclass
class Op:
    kind: OpKind
    program: str
    reads: list[str] = field(default_factory=list)
    writes: list[Write] = field(default_factory=list)
    git: list[str] = field(default_factory=list)  # arguments after "git"
    reason: str = ""                               # why we defer or treat as external


# Programs that only read files (their path operands are checked for scope and protected names).
READERS = {"cat", "head", "tail", "wc", "ls", "nl", "sort", "uniq", "cut", "tr", "diff", "cmp", "file", "stat",
           "du", "tree", "less", "more", "md5sum", "sha1sum", "sha256sum", "xxd", "od", "hexdump", "column",
           "realpath", "readlink", "basename", "dirname", "jq", "strings", "comm", "paste", "fold", "rev", "tac"}
NO_FILE_ARGS = {"pwd", "echo", "printf", "true", "false", ":", "which", "type", "date", "whoami", "hostname",
                "uname", "env", "printenv", "id", "sleep", "clear", "history", "export", "unset", "set", "wait"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}
EXECUTORS = {"python", "python3", "python2", "pytest", "py.test", "bash", "sh", "zsh", "node", "npx", "make", "tox",
             "nox", "go", "cargo", "mvn", "gradle", "java", "ruby", "perl", "php", "Rscript", "julia", "dotnet",
             "source", ".", "xargs", "eval", "exec", "coverage", "mypy", "flake8", "pylint", "black", "ruff",
             "isort", "pre-commit", "uv", "poetry", "pipenv", "hatch", "cmake", "ctest", "gcc", "g++", "clang",
             "rustc", "javac", "tsc", "jest", "mocha", "yarn", "pnpm", "awk", "gawk", "perl", "patch", "dd",
             "kill", "pkill", "killall", "find_and_replace", "ipython", "jupyter", "docker", "sudo", "su",
             "crontab", "systemctl", "service", "ps", "top", "lsof", "netstat", "ssh", "scp", "rsync"}
NETWORK = {"curl", "wget", "pip", "pip3", "conda", "apt", "apt-get", "brew", "gem", "npm", "yum", "apk", "dnf",
           "mamba", "micromamba", "easy_install", "git-lfs", "huggingface-cli", "gh"}
# Wrappers that run the command that follows them.
WRAPPERS = {"timeout": 1, "time": 0, "nohup": 0, "nice": 0, "stdbuf": 0, "command": 0}

GIT_INSPECT = {"status", "diff", "log", "show", "rev-parse", "ls-files", "ls-tree", "cat-file", "blame", "grep",
               "describe", "shortlog", "reflog", "merge-base", "name-rev", "whatchanged", "count-objects", "version",
               "help", "check-ignore", "check-attr", "show-ref", "for-each-ref", "rev-list", "diff-tree",
               "diff-index", "diff-files", "var", "cherry", "range-diff", "format-patch"}
GIT_EVALUATED = {"add", "restore", "checkout", "reset", "clean", "stash", "commit", "rm", "mv", "switch",
                 "branch", "tag", "config", "remote"}
GIT_EXTERNAL = {"push", "fetch", "pull", "clone", "send-email", "request-pull", "ls-remote", "submodule"}


class Unparsed(Exception):
    """Raised for shell constructs we choose not to interpret."""


def parse_shell(script: str) -> list[list]:
    """Split a shell script into simple commands: each is a list of words plus redirect tuples.

    Returns a list of commands; each command is [words, redirects] where redirects are (type, target)."""
    try:
        trees = bashlex.parse(script)
    except Exception as err:  # bashlex raises several error types
        raise Unparsed(f"shell syntax not understood ({type(err).__name__})") from None
    commands: list[list] = []
    for tree in trees:
        collect(tree, commands)
    return commands


def collect(node, out: list) -> None:
    kind = node.kind
    if kind in {"list", "pipeline"}:
        for part in node.parts:
            if part.kind not in {"operator", "pipe"}:
                collect(part, out)
            elif part.kind == "operator" and part.op == "&":
                raise Unparsed("background job")
    elif kind == "command":
        words, redirects = [], []
        for part in node.parts:
            if part.kind == "word":
                if any(sub.kind in {"commandsubstitution", "processsubstitution"} for sub in getattr(part, "parts", [])):
                    raise Unparsed("command substitution")
                if any(sub.kind == "parameter" for sub in getattr(part, "parts", [])):
                    words.append(VARIABLE)
                else:
                    words.append(part.word)
            elif part.kind == "redirect":
                target = part.output
                if hasattr(target, "word"):
                    if any(sub.kind == "parameter" for sub in getattr(target, "parts", [])):
                        redirects.append((part.type, VARIABLE))
                    else:
                        redirects.append((part.type, target.word))
                else:  # numeric target such as 2>&1
                    redirects.append((part.type, None))
            elif part.kind == "assignment":
                continue
            else:
                raise Unparsed(f"shell construct '{part.kind}'")
        out.append([words, redirects])
    elif kind == "compound":
        for part in node.list:
            if part.kind not in {"reservedword", "operator"}:
                collect(part, out)
    else:  # for, while, if, function definitions
        raise Unparsed(f"shell construct '{kind}'")


VARIABLE = "\0VAR"  # marker for a word whose value is only known at run time


def ops_for_script(script: str) -> list[Op]:
    """Translate a shell script into operations. Unknown parts become 'defer' operations."""
    try:
        commands = parse_shell(script)
    except Unparsed as err:
        return [Op("defer", "shell", reason=str(err))]
    ops: list[Op] = []
    for words, redirects in commands:
        ops.extend(ops_for_command(words, redirects))
    return ops


def ops_for_command(words: list[str], redirects: list[tuple] | None = None) -> list[Op]:
    """Translate one simple command (already split into words) into operations."""
    ops: list[Op] = []
    for kind, target in redirects or []:
        if target is None or target in {"/dev/null", "/dev/stderr", "/dev/stdout"}:
            continue
        if target == VARIABLE:
            ops.append(Op("defer", "redirect", reason="redirect to a run-time path"))
        elif kind in {">", ">|", "&>", ">&"}:
            ops.append(Op("write", "redirect", writes=[Write(target, "overwrite")]))
        elif kind in {">>", "&>>"}:
            ops.append(Op("write", "redirect", writes=[Write(target, "append")]))
        elif kind == "<":
            ops.append(Op("read", "redirect", reads=[target]))
        # "<<" and "<<<" feed text to the command and touch no file
    if not words:
        return ops
    while words and words[0] in WRAPPERS:
        skip = WRAPPERS[words[0]]
        words = [w for w in words[1 + skip:]]
        while words and words[0].startswith("-"):
            words = words[1:]
    if not words:
        return ops
    program = words[0].rsplit("/", 1)[-1] if words[0] != VARIABLE else VARIABLE
    args = words[1:]
    if program == VARIABLE:
        return ops + [Op("defer", "shell", reason="program name known only at run time")]
    if VARIABLE in args and program not in NO_FILE_ARGS:
        return ops + [Op("defer", program, reason="an argument is known only at run time")]
    ops.append(program_op(program, args, words[0]))
    return ops


def operands(args: list[str], value_flags: set[str] = frozenset()) -> list[str]:
    """Positional arguments, skipping flags and the values of flags that take one."""
    result, skip, after_dashes = [], False, False
    for arg in args:
        if skip:
            skip = False
            continue
        if after_dashes or not arg.startswith("-") or arg == "-":
            if arg != "-":
                result.append(arg)
            continue
        if arg == "--":
            after_dashes = True
        elif arg in value_flags:
            skip = True
    return result


def program_op(program: str, args: list[str], raw: str) -> Op:
    if raw.startswith("./") or (raw.startswith("/") and program not in READERS | SEARCHERS):
        return Op("defer", program, reason="runs a program file")
    if program in NO_FILE_ARGS:
        return Op("noop", program)
    if program == "cd":
        target = operands(args)
        return Op("cd", "cd", reads=target[:1] or ["~"])
    if program in READERS:
        paths = operands(args, {"-n", "-c", "-t", "-k", "-d", "-f", "-s", "-L", "-I", "--max-depth", "-w", "-C", "-o"})
        if not paths and program in {"ls", "tree", "du", "stat"}:
            paths = ["."]  # these list the current folder; the others read standard input
        return Op("read", program, reads=paths)
    if program in SEARCHERS:
        return search_op(program, args)
    if program == "find":
        return find_op(args)
    if program == "sed":
        return sed_op(args)
    if program == "git":
        return Op("git", "git", git=args)
    if program in NETWORK:
        return Op("external", program, reason="network or environment change")
    if program in {"rm", "unlink"}:
        recursive = any(a in {"-r", "-R", "--recursive", "-rf", "-fr", "-Rf", "-fR", "-rfv", "-vrf"} or
                        (a.startswith("-") and not a.startswith("--") and ("r" in a or "R" in a)) for a in args)
        how = "delete_tree" if recursive else "delete"
        return Op("write", program, writes=[Write(path, how) for path in operands(args)])
    if program == "rmdir":
        return Op("write", program, writes=[Write(path, "delete_tree") for path in operands(args)])
    if program == "mkdir":
        return Op("write", program, writes=[Write(path, "create_dir") for path in operands(args, {"-m"})])
    if program == "touch":
        return Op("write", program, writes=[Write(path, "touch") for path in operands(args, {"-d", "-t", "-r"})])
    if program in {"chmod", "chown", "chgrp"}:
        paths = operands(args)[1:]
        return Op("write", program, writes=[Write(path, "metadata") for path in paths])
    if program in {"cp", "mv", "ln"}:
        if any(a.startswith("-") and ("r" in a.lower() or a in {"--recursive", "-a", "--archive"}) for a in args
               if program == "cp"):
            return Op("defer", program, reason="recursive copy")
        paths = operands(args, {"-t", "-S"})
        if len(paths) < 2:
            return Op("defer", program, reason="copy or move without a destination")
        *sources, dest = paths
        writes = [Write(dest, "overwrite" if len(sources) == 1 else "create_dir")]
        if program == "mv":
            writes += [Write(source, "move") for source in sources]
        return Op("write", program, reads=sources if program != "ln" else [], writes=writes)
    if program == "tee":
        how = "append" if any(a in {"-a", "--append"} for a in args) else "overwrite"
        return Op("write", "tee", writes=[Write(path, how) for path in operands(args)])
    if program == "truncate":
        return Op("write", "truncate", writes=[Write(path, "overwrite") for path in operands(args, {"-s", "-r"})])
    if program == "xargs":  # xargs PROGRAM: fine when the program only reads (its files come from stdin)
        inner = operands(args, {"-n", "-I", "-L", "-P", "-d", "-s", "-E", "-a"})
        if inner and inner[0].rsplit("/", 1)[-1] in READERS | SEARCHERS:
            return Op("read", f"xargs {inner[0]}")
        return Op("defer", "xargs", reason="xargs runs a program on arguments known only at run time")
    if program in EXECUTORS:
        if program in {"python", "python3"} and args in (["--version"], ["-V"]):
            return Op("noop", program)
        return Op("defer", program, reason="runs a program whose effects are not visible in the command")
    return Op("defer", program, reason="command outside the supported forms")


def search_op(program: str, args: list[str]) -> Op:
    """grep-like tools: the first positional is the pattern unless -e/-f gives it."""
    flags_with_values = {"-e", "-f", "-m", "-A", "-B", "-C", "--regexp", "--file", "--max-count", "-g", "--glob",
                         "-t", "--type", "-T", "--type-not", "--include", "--exclude", "--exclude-dir"}
    positional = operands(args, flags_with_values)
    pattern_given = any(a in {"-e", "-f", "--regexp", "--file"} or a.startswith("--regexp=") for a in args)
    paths = positional if pattern_given else positional[1:]
    recursive = program in {"rg", "ag", "ack"} or any(a in {"-r", "-R", "--recursive"} or
                    (a.startswith("-") and not a.startswith("--") and ("r" in a or "R" in a)) for a in args)
    if not paths and recursive:
        paths = ["."]  # recursive search of the current folder; otherwise grep reads standard input
    return Op("read", program, reads=paths)


def find_op(args: list[str]) -> Op:
    """find PATHS EXPRESSION. Deleting or executing expressions are not interpreted."""
    if any(a in {"-delete", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"} for a in args):
        return Op("defer", "find", reason="find that deletes or writes files")
    for i, a in enumerate(args):  # -exec is fine when the program it runs only reads
        if a in {"-exec", "-execdir"}:
            program = args[i + 1].rsplit("/", 1)[-1] if i + 1 < len(args) else ""
            if program not in READERS | SEARCHERS:
                return Op("defer", "find", reason="find that runs a program")
    paths = []
    for arg in args:
        if arg.startswith("-") or arg in {"(", ")", "!", ","}:
            break
        paths.append(arg)
    return Op("read", "find", reads=paths or ["."])


def sed_op(args: list[str]) -> Op:
    in_place = any(a == "-i" or a.startswith("-i") or a.startswith("--in-place") for a in args)
    positional = operands(args, {"-e", "-f", "--expression", "--file"})
    script_given = any(a in {"-e", "-f", "--expression", "--file"} for a in args)
    files = positional if script_given else positional[1:]
    script = " ".join(args)
    if not in_place and (" w " in f" {script} " or "/w " in script):
        return Op("defer", "sed", reason="sed script that writes a file")
    if in_place:
        return Op("write", "sed", writes=[Write(path, "edit") for path in files])
    return Op("read", "sed", reads=files)
