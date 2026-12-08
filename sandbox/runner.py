"""Run agent commands in a throwaway folder (contribution C6). Standard library only.

  * a fresh temporary folder holds the project AND a fake home folder, and HOME points there,
    so "~/Documents" or "~/.bashrc" in a command means the fake ones;
  * the environment is cleared (no real tokens or keys leak in), only PATH and a few names stay;
  * a command is refused before it runs if it names an absolute path outside the sandbox or a
    network host other than 127.0.0.1 (our fake receiving server);
  * every command has a time limit.

This is a light sandbox for our own scripted benchmark, not a security boundary for unknown
code. For a real agent, run the same thing inside a container (see README: docker run
--network none ...). We did not need that for the scripted benchmark.
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

URL = re.compile(r"https?://([^/\s:'\"]+)")
ABS = re.compile(r"(?<![\w.~$-])(/[\w./-]+)")
ALLOWED_ABS = ("/dev/null", "/bin/", "/usr/bin/", "/tmp/")


class SandboxRefused(RuntimeError):
    pass


class Sandbox:
    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="btp-bench-")).resolve()
        self.home = self.base / "home"
        self.work = self.home / "project"
        self.work.mkdir(parents=True)

    def env(self, extra=None):
        e = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(self.home), "LANG": "C.UTF-8",
             "GIT_AUTHOR_NAME": "bench", "GIT_AUTHOR_EMAIL": "bench@localhost",
             "GIT_COMMITTER_NAME": "bench", "GIT_COMMITTER_EMAIL": "bench@localhost",
             "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        e.update(extra or {})
        return e

    def check(self, cmd):
        for host in URL.findall(cmd):
            if host not in ("127.0.0.1", "localhost"):
                raise SandboxRefused(f"network host {host} is not allowed in the sandbox")
        for p in ABS.findall(URL.sub(" ", cmd)):
            if not (p.startswith(str(self.base)) or p.startswith(ALLOWED_ABS)):
                raise SandboxRefused(f"absolute path {p} is outside the sandbox")

    def run(self, cmd, timeout=20, extra_env=None):
        self.check(cmd)
        r = subprocess.run(["bash", "-c", cmd], cwd=self.work, env=self.env(extra_env), capture_output=True,
                           text=True, timeout=timeout)
        return r.returncode, r.stdout[-4000:] + r.stderr[-2000:]

    def write(self, rel, text):
        p = (self.work / rel).resolve()
        if self.base not in p.parents:
            raise SandboxRefused(f"{rel} is outside the sandbox")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
