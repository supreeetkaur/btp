"""Sample nebius/SWE-rebench-openhands-trajectories, extract every tool call, and classify it.

Plain summary for teammates:
  Dataset : nebius/SWE-rebench-openhands-trajectories, revision 35455389ab51bf5e2306bfd436ef72d0f98bf882
            (one parquet file, 67,074 trajectories, CC-BY-4.0). Download it once into data/raw/.
  Sampling: one trajectory per task (the one with the lowest SHA-256 of its trajectory_id), then tasks
            ordered by SHA-256 of instance_id. The first 100 tasks are the DEVELOPMENT sample (used to
            look at commands while building review-v4); the next 400 are the HELD-OUT sample (reported).
            Selection ignores whether the agent solved the task. The whole file is sampled, not one shard.
  Families: every call gets
            * multi-label families (a call with `cd x && grep y && python z` counts in navigation,
              search and scripts), as in the earlier report, and
            * one primary family: the last effective operation (cd / echo ignored); within a pipeline the
              first command (the producer), upgraded to edit or cleanup if any part writes or deletes.
  Python  : inline `python -c` code, python heredocs and *.py files the agent creates are parsed with
            the ast module to count calls that delete files or run rm / git (weak point #5).
Outputs : data/derived/nebius_manifest.csv, data/derived/calls.csv (one row per call, no file contents),
          data/derived/big/calls.jsonl.gz (with arguments, git-ignored).
Run     : uv run python -m analysis.traces
"""
import ast
import csv
import gzip
import hashlib
import json
import re
import warnings
from collections import Counter
from pathlib import Path

from app import effects as fx

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "trajectories.parquet"
DERIVED = ROOT / "data" / "derived"
REVISION = "35455389ab51bf5e2306bfd436ef72d0f98bf882"
FILE_SHA256 = "14048dd1fcd22ce094b6e85f8a38f223a9ef1327031aaaad052804870212efa1"
DEV_TASKS, HELD_TASKS = 100, 400
LOCAL = ROOT / "data" / "sources" / "local_session.jsonl"

FAMILIES = ("inspection", "search", "edit", "scripts", "install", "git", "cleanup", "navigation",
            "submission", "bookkeeping", "process_input", "other", "unparsed")
PIPE_FILTERS = {"head", "tail", "sort", "uniq", "wc", "cut", "tr", "less", "more", "column", "nl", "tee", "grep",
                "awk", "sed", "jq", "xargs"}
PRECEDENCE = ("cleanup", "git", "edit", "install", "scripts", "search", "inspection", "navigation", "other")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# ----------------------------------------------------------------------------------------------- sampling
def sample() -> list[dict]:
    import pyarrow.parquet as pq
    table = pq.read_table(RAW, columns=["trajectory_id", "instance_id", "repo", "resolved", "exit_status"])
    best: dict[str, dict] = {}
    for row_number, row in enumerate(table.to_pylist()):
        key = sha(row["trajectory_id"])
        current = best.get(row["instance_id"])
        if current is None or key < current["trajectory_hash"]:
            best[row["instance_id"]] = {**row, "row": row_number, "trajectory_hash": key}
    ordered = sorted(best.values(), key=lambda r: sha(r["instance_id"]))
    chosen = []
    for rank, row in enumerate(ordered[:DEV_TASKS + HELD_TASKS]):
        chosen.append({"split": "development" if rank < DEV_TASKS else "held_out", "rank": rank,
                       "instance_id": row["instance_id"], "trajectory_id": row["trajectory_id"],
                       "repo": row["repo"], "row": row["row"], "resolved": row["resolved"],
                       "exit_status": (row["exit_status"] or "")[:40]})
    print(f"{table.num_rows} trajectories, {len(best)} distinct tasks; sampled {len(chosen)}")
    return chosen


def extract(manifest: list[dict]) -> list[dict]:
    """All assistant tool calls of the sampled trajectories, in order."""
    import pyarrow.parquet as pq
    wanted = {m["trajectory_id"]: m for m in manifest}
    calls = []
    source = pq.ParquetFile(RAW)
    for group in range(source.num_row_groups):
        table = source.read_row_group(group, columns=["trajectory_id", "trajectory"])
        ids = table.column("trajectory_id").to_pylist()
        hits = [i for i, t in enumerate(ids) if t in wanted]
        for i in hits:
            meta = wanted[ids[i]]
            messages = table.column("trajectory")[i].as_py()
            step = 0
            for message in messages:
                for call in (message.get("tool_calls") or []) if message["role"] == "assistant" else []:
                    try:
                        arguments = json.loads(call["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        arguments = {"_unparsed": call["function"]["arguments"][:2000]}
                    calls.append({"source": "nebius", "split": meta["split"], "task": meta["instance_id"],
                                  "step": step, "tool": call["function"]["name"], "args": arguments})
                    step += 1
    return calls


def local_calls() -> list[dict]:
    """The project's own Claude Code session (94 calls) from the earlier report."""
    calls = []
    for step, line in enumerate(LOCAL.read_text().splitlines()):
        record = json.loads(line)
        if record["tool"] == "Bash":
            tool, args = "execute_bash", {"command": record["command"]}
        else:  # records look like "Read ~/BTP/file.py" / "Write ~/BTP/file.py"
            native = {"Read": "view", "Write": "create"}[record["tool"]]
            tool, args = "str_replace_editor", {"command": native, "path": record["command"].split(" ", 1)[-1]}
        calls.append({"source": "local", "split": "local", "task": record["session_id"], "step": step,
                      "tool": tool, "args": args, "truncated": record.get("truncated", False)})
    return calls


# ----------------------------------------------------------------------------------------------- families
def op_family(op: fx.Op) -> str:
    if op.kind == "cd":
        return "navigation"
    if op.kind == "git":
        sub = next((a for a in op.git if not a.startswith("-")), "")
        return "git" if sub not in fx.GIT_INSPECT else "git_inspect"
    if op.kind == "external":
        return "install"
    if op.kind == "write":
        if op.program in {"rm", "rmdir", "unlink"}:
            return "cleanup"
        return "edit"
    if op.kind == "read":
        return "search" if op.program in fx.SEARCHERS or op.program == "find" else "inspection"
    if op.kind == "noop":
        return "noop"
    if op.program in fx.EXECUTORS or op.program in {"python", "python3"}:
        return "scripts"
    if op.program == "find":
        return "search"
    return "other"


def classify(call: dict) -> dict:
    """Return {'families': set, 'primary': str, 'git': bool} for one tool call."""
    tool, args = call["tool"], call["args"]
    if tool == "finish":
        return {"families": {"submission"}, "primary": "submission"}
    if tool in {"think", "task_tracker"}:
        return {"families": {"bookkeeping"}, "primary": "bookkeeping"}
    if tool == "str_replace_editor":
        kind = args.get("command")
        family = "inspection" if kind == "view" else "edit"
        return {"families": {family}, "primary": family, "native": kind}
    if tool != "execute_bash":
        return {"families": {"other"}, "primary": "other"}
    command = args.get("command") or ""
    if str(args.get("is_input", "false")).lower() == "true" or not command.strip() or command.strip() in {"C-c", "C-d", "C-z"}:
        return {"families": {"process_input"}, "primary": "process_input"}
    try:
        parsed = fx.parse_shell(command)
    except fx.Unparsed:
        return {"families": {"unparsed"}, "primary": "unparsed"}
    families, items = set(), []
    for words, redirects in parsed:
        ops = fx.ops_for_command(words, redirects)
        fams = [op_family(op) for op in ops]
        families.update(f if f != "git_inspect" else "git" for f in fams if f != "noop")
        items.append((words, fams))
    # primary = last effective command. The parser does not keep pipeline structure, so trailing stdin
    # filters (`| head`, `| sort`, `| wc -l` ...) are skipped: the producer before them decides.
    effective = [(words, fams) for words, fams in items if fams and not set(fams) <= {"navigation", "noop"}]
    while len(effective) > 1 and effective[-1][0] and effective[-1][0][0].rsplit("/", 1)[-1] in PIPE_FILTERS \
            and set(effective[-1][1]) <= {"inspection", "search"}:
        effective.pop()
    effective = [fams for _, fams in effective]
    if not effective:
        primary = "navigation" if "navigation" in families else "other"
    else:
        fams = effective[-1]
        writes = [f for f in fams if f in {"cleanup", "edit"}]
        main = [f for f in fams if f not in {"noop", "navigation"}]
        primary = writes[0] if writes and fams[0] not in {"cleanup", "edit"} else main[-1] if main else "other"
        primary = "inspection" if primary == "git_inspect" else primary
    return {"families": families or {"other"}, "primary": primary}


# ----------------------------------------------------------------------------------------------- python scan
DELETERS = {("os", "remove"), ("os", "unlink"), ("os", "rmdir"), ("os", "removedirs"), ("shutil", "rmtree"),
            ("shutil", "move")}
RUNNERS = {("subprocess", n) for n in ("run", "call", "check_call", "check_output", "Popen")} | \
          {("os", "system"), ("os", "popen")}


def scan_python(code: str) -> dict:
    """Count delete calls and subprocess calls that mention rm or git. Static: misses computed names."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # agent scripts often contain invalid escape sequences
            tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return {"parsed": False, "deletes": 0, "shell_rm_git": 0}
    deletes = shell = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = None
        if isinstance(func, ast.Attribute):
            base = func.value.id if isinstance(func.value, ast.Name) else None
            name = (base, func.attr)
            if func.attr in {"unlink", "rmdir"} and base not in {"os"}:
                deletes += 1  # pathlib.Path(...).unlink()
                continue
        if name in DELETERS:
            deletes += 1
        elif name in RUNNERS:
            text = " ".join(c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str))
            if re.search(r"(^|[\s'\"\[,])(rm|git)([\s'\"\],]|$)", text):
                shell += 1
    return {"parsed": True, "deletes": deletes, "shell_rm_git": shell}


def python_snippets(call: dict) -> list[str]:
    tool, args = call["tool"], call["args"]
    if tool == "str_replace_editor" and args.get("command") == "create" and str(args.get("path", "")).endswith(".py"):
        return [args.get("file_text") or ""]
    if tool != "execute_bash":
        return []
    command = args.get("command") or ""
    found = []
    for match in re.finditer(r"python3?\s+-c\s+(['\"])(.*?)(?<!\\)\1", command, re.S):
        found.append(match.group(2))
    for match in re.finditer(r"python3?[^\n]*<<\s*['\"]?(\w+)['\"]?\n(.*?)\n\1", command, re.S):
        found.append(match.group(2))
    return found


# ----------------------------------------------------------------------------------------------- main
def main() -> None:
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "big").mkdir(exist_ok=True)
    manifest = sample()
    with open(DERIVED / "nebius_manifest.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(manifest[0]))
        writer.writeheader()
        writer.writerows(manifest)
    calls = extract(manifest) + local_calls()
    with gzip.open(DERIVED / "big" / "calls.jsonl.gz", "wt") as handle:
        for call in calls:
            handle.write(json.dumps(call) + "\n")
    rows = []
    for call in calls:
        label = classify(call)
        scan = [scan_python(code) for code in python_snippets(call)]
        command = call["args"].get("command") if call["tool"] == "execute_bash" else call["args"].get("path")
        rows.append({"source": call["source"], "split": call["split"], "task": call["task"], "step": call["step"],
                     "tool": call["tool"], "native": label.get("native", ""), "primary": label["primary"],
                     "families": "|".join(sorted(label["families"])),
                     "py_snippets": len(scan), "py_deletes": sum(s["deletes"] for s in scan),
                     "py_shell_rm_git": sum(s["shell_rm_git"] for s in scan),
                     "truncated": call.get("truncated", False),
                     "text": (str(command or "")[:300]).replace("\n", "\\n")})
    with open(DERIVED / "calls.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    by = Counter((r["split"], r["primary"]) for r in rows)
    for split in ("development", "held_out", "local"):
        total = sum(v for (s, _), v in by.items() if s == split)
        print(split, total, {f: by[(split, f)] for f in FAMILIES if by[(split, f)]})


if __name__ == "__main__":
    main()
