"""Undo engine (contribution C5). Standard library + the git command only.

Idea: before an agent action runs, take a cheap snapshot of the work folder; any time later the
person can press Undo and the folder goes back exactly, and we CHECK that it did.

How: a SHADOW git repository inside the folder (<folder>/.btp/shadow.git) with its own index.
It never touches the project's own .git (no commits, no branches, no stash entries appear
there), and it also works in folders that are not git repositories at all.

  snapshot(label)  stage every file (git add -A with the shadow index; small ignored files
                   and folders such as .env or notes/ are added too; big or rebuildable ignored
                   folders such as node_modules are not), write a tree + commit, keep it under
                   refs/btp/snap/<id>
  undo(id)         first snapshot the current state (so the undo itself can be undone), write
                   the snapshot's files back, delete files that did not exist then, then
                   VERIFY: snapshot again and compare tree hashes (restore check)
  sqlite_backup    consistent copy of an SQLite database (online backup API) for DB actions

    python -m undo.engine <folder> snapshot "label"
    python -m undo.engine <folder> list
    python -m undo.engine <folder> undo <id>
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

SMALL_IGNORED = 1_000_000          # ignored files up to 1 MB are kept too (e.g. .env, local db)
SMALL_IGNORED_DIR = (5_000_000, 500)   # an ignored folder is kept if it holds at most 5 MB in 500 files
SKIP_DIRS = (".btp/", ".git/")
HEAVY = {"node_modules", ".venv", "venv", "env", "__pycache__", "build", "dist", "target", ".next", ".cache",
         ".tox", ".mypy_cache", ".pytest_cache", ".gradle", "vendor", "coverage"}   # can be rebuilt


class UndoError(RuntimeError):
    pass


class UndoEngine:
    def __init__(self, folder):
        self.root = Path(folder).expanduser().resolve()
        if not self.root.is_dir():
            raise UndoError(f"not a folder: {self.root}")
        self.meta = self.root / ".btp"
        self.gitdir = self.meta / "shadow.git"
        self.index = self.meta / "shadow.index"
        self.journal = self.meta / "journal.jsonl"
        if not self.gitdir.exists():
            self.meta.mkdir(exist_ok=True)
            self._git("init", "-q", "--bare", str(self.gitdir), plain=True)
            (self.gitdir / "info").mkdir(exist_ok=True)
            (self.gitdir / "info" / "exclude").write_text(".btp/\n.git/\n", encoding="utf-8")
            own = self.root / ".git" / "info"            # hide .btp/ from the project's own git status
            if own.is_dir():
                ex = own / "exclude"
                text = ex.read_text(encoding="utf-8") if ex.exists() else ""
                if ".btp/" not in text.split():
                    ex.write_text(text + ("" if text.endswith("\n") or not text else "\n") + ".btp/\n", encoding="utf-8")

    # ------------------------------------------------------------ git helpers
    def _git(self, *args, plain=False, input_=None):
        env = dict(os.environ, GIT_INDEX_FILE=str(self.index), GIT_AUTHOR_NAME="btp-undo",
                   GIT_AUTHOR_EMAIL="undo@localhost", GIT_COMMITTER_NAME="btp-undo",
                   GIT_COMMITTER_EMAIL="undo@localhost")
        cmd = ["git"] + ([] if plain else ["--git-dir", str(self.gitdir), "--work-tree", str(self.root)]) + list(args)
        r = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, text=True, input=input_)
        if r.returncode != 0:
            raise UndoError(f"git {' '.join(args[:2])} failed: {r.stderr.strip()[:300]}")
        return r.stdout

    def _stage_all(self):
        self._git("add", "-A", ".")
        ignored = self._git("ls-files", "-o", "-i", "--exclude-standard", "--directory", "-z").split("\0")
        small = []
        for rel in ignored:
            if not rel or rel.startswith(SKIP_DIRS):
                continue
            if rel.endswith("/"):               # an ignored folder: keep it if it is small and not rebuildable
                small += self._small_dir(rel)
                continue
            p = self.root / rel
            try:
                if p.is_file() and not p.is_symlink() and p.stat().st_size <= SMALL_IGNORED:
                    small.append(rel)
            except OSError:
                pass
        for k in range(0, len(small), 200):
            self._git("add", "-f", "--", *small[k:k + 200])
        return self._git("write-tree").strip()

    def _small_dir(self, rel):
        if Path(rel.rstrip("/")).name in HEAVY:
            return []
        files, size = [], 0
        for p in (self.root / rel).rglob("*"):
            if p.is_dir():
                if p.name in HEAVY or p.name == ".git":
                    return []
                continue
            if p.is_symlink():
                continue
            size += p.stat().st_size
            files.append(str(p.relative_to(self.root)))
            if size > SMALL_IGNORED_DIR[0] or len(files) > SMALL_IGNORED_DIR[1]:
                return []
        return files

    def _files_in(self, tree):
        return set(f for f in self._git("ls-tree", "-r", "--name-only", "-z", tree).split("\0") if f)

    # ------------------------------------------------------------ public API
    def snapshot(self, label="", action=None):
        t0 = time.time()
        tree = self._stage_all()
        snap_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        msg = json.dumps({"label": label[:200], "action": (action or "")[:500]})
        commit = self._git("commit-tree", tree, "-m", msg).strip()
        self._git("update-ref", f"refs/btp/snap/{snap_id}", commit)
        entry = {"id": snap_id, "ts": time.time(), "label": label[:200], "action": (action or "")[:500],
                 "tree": tree, "files": len(self._files_in(tree)), "ms": round(1000 * (time.time() - t0), 1)}
        self._log({"event": "snapshot", **entry})
        return entry

    def list(self):
        out = []
        refs = self._git("for-each-ref", "--sort=-refname", "--format=%(refname:short) %(objectname)", "refs/btp/snap/")
        for line in refs.splitlines():
            ref, commit = line.split()
            info = json.loads(self._git("log", "-1", "--format=%B", commit).strip() or "{}")
            out.append({"id": ref.rsplit("/", 1)[-1], "commit": commit, **info})
        return out

    def _resolve(self, snap_id):
        try:
            return self._git("rev-parse", "--verify", "-q", f"refs/btp/snap/{snap_id}^{{commit}}").strip()
        except UndoError:
            raise UndoError(f"no snapshot {snap_id}") from None

    def diff(self, snap_id, tree=None):
        """Files that changed since the snapshot (A added, M modified, D deleted), up to now or to `tree`."""
        commit = self._resolve(snap_id)
        now = tree or self._stage_all()
        rows = self._git("diff-tree", "-r", "--name-status", "-z", commit + "^{tree}", now).split("\0")
        return [(rows[k], rows[k + 1]) for k in range(0, len(rows) - 1, 2) if rows[k]]

    def tree_now(self):
        """Hash of the folder as it is now (nothing is kept under a name; used for 'after' states)."""
        return self._stage_all()

    def patch(self, snap_id, tree=None, limit=200_000):
        """Unified diff from the snapshot to `tree` (default: the folder now)."""
        commit = self._resolve(snap_id)
        text = self._git("diff", "--no-color", "--no-ext-diff", "-M", commit + "^{tree}", tree or self._stage_all())
        return text[:limit]

    def undo(self, snap_id):
        commit = self._resolve(snap_id)
        target_tree = self._git("rev-parse", commit + "^{tree}").strip()
        before = self.snapshot(label=f"before undo to {snap_id}")          # the undo can be undone
        current = self._files_in(before["tree"])
        wanted = self._files_in(target_tree)
        for rel in sorted(current - wanted, reverse=True):                 # files created after the snapshot
            p = self.root / rel
            if p.is_file() or p.is_symlink():
                p.unlink()
            parent = p.parent
            while parent != self.root and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
        self._git("read-tree", target_tree)
        self._git("checkout-index", "-a", "-f")
        after_tree = self._stage_all()
        ok = after_tree == target_tree
        res = {"event": "undo", "id": snap_id, "ts": time.time(), "verified": ok, "redo_id": before["id"],
               "restored_files": len(wanted), "removed_files": len(current - wanted)}
        self._log(res)
        if not ok:
            res["problem"] = [f"{s} {f}" for s, f in self._diff_trees(target_tree, after_tree)][:20]
        return res

    def _diff_trees(self, a, b):
        rows = self._git("diff-tree", "-r", "--name-status", "-z", a, b).split("\0")
        return [(rows[k], rows[k + 1]) for k in range(0, len(rows) - 1, 2) if rows[k]]

    def _log(self, row):
        with open(self.journal, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")


def sqlite_backup(db_path, dest_dir):
    """Consistent copy of a live SQLite database (works while other connections write)."""
    db_path = Path(db_path)
    dest = Path(dest_dir) / f"{db_path.stem}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.db"
    dest.parent.mkdir(parents=True, exist_ok=True)
    src, dst = sqlite3.connect(db_path), sqlite3.connect(dest)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return dest


def sqlite_restore(backup, db_path):
    src, dst = sqlite3.connect(backup), sqlite3.connect(db_path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    eng = UndoEngine(argv[0])
    cmd = argv[1]
    if cmd == "snapshot":
        print(json.dumps(eng.snapshot(argv[2] if len(argv) > 2 else "manual"), indent=2))
    elif cmd == "list":
        for s in eng.list():
            print(s["id"], "|", s.get("label", ""), "|", s.get("action", "")[:60])
    elif cmd == "diff":
        for st, f in eng.diff(argv[2]):
            print(st, f)
    elif cmd == "undo":
        print(json.dumps(eng.undo(argv[2]), indent=2))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
