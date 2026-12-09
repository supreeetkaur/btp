"""Run one command inside a locked-down Docker container.

Only the work folder is visible inside the container, at /work. Everything else is cut off:

    --network none                 no network at all: nothing can be sent away or downloaded
    --read-only + --tmpfs /tmp     the system is read-only; scratch space vanishes after the run
    --cap-drop ALL                 no Linux capabilities (no mounting, no raw sockets, no chown ...)
    --security-opt no-new-privileges   setuid programs cannot raise privileges
    --pids-limit / --memory / --cpus   a fork bomb or a memory hog stops at the limit
    --user <your uid>              files written in /work belong to you, not to root
    .btp/ (snapshots), .git/hooks and .git/config mounted read-only, so a command cannot
    delete the undo history or plant a hook that runs later outside the sandbox.

The host environment (API keys, tokens) is not passed in: the container gets a clean
environment with HOME=/tmp. Commands are given as an argument list, never through a host shell.
"""
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

IMAGE = "btp-sandbox:latest"
DOCKERFILE_DIR = Path(__file__).resolve().parent
OUTPUT_LIMIT = 64_000          # characters of stdout / stderr kept per run


class SandboxUnavailable(RuntimeError):
    """Docker is missing, not running, or the sandbox image has not been built."""


@dataclass
class Limits:
    timeout_sec: float = 60
    memory: str = "512m"
    cpus: str = "1"
    pids: int = 128
    network: str = "none"      # only the security evaluation's ablation changes this
    host_gateway: bool = False # evaluation only: let host.docker.internal reach this machine


@dataclass
class RunOutput:
    exit_code: int
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False
    docker_args: list = field(default_factory=list)


def docker_available():
    """True if the docker command exists and the daemon answers."""
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def image_exists(image=IMAGE):
    r = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    return r.returncode == 0


def build_image(image=IMAGE, base=None):
    """Build the sandbox image from sandbox/Dockerfile. Needs the network once, for the base image."""
    extra = ["--build-arg", f"BASE={base}"] if base else []
    subprocess.run(["docker", "build", *extra, "-t", image, str(DOCKERFILE_DIR)], check=True)


def _user():
    uid, gid = os.getuid(), os.getgid()
    return f"{uid}:{gid}"


class DockerSandbox:
    def __init__(self, workspace, image=IMAGE, limits=None, env=None):
        self.root = Path(workspace).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"not a folder: {self.root}")
        self.image = image
        self.limits = limits or Limits()
        self.env = dict(env or {})        # extra, non-secret variables for the container (e.g. a Git identity)

    def check(self):
        if not docker_available():
            raise SandboxUnavailable("Docker is not running. Start Docker Desktop, then try again.")
        if not image_exists(self.image):
            raise SandboxUnavailable(f"The image {self.image} is missing. Build it with: python -m sandbox build")

    def docker_args(self, name, git_readonly=False):
        lim = self.limits
        args = ["docker", "run", "--rm", "--name", name,
                "--network", lim.network,
                "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", str(lim.pids), "--memory", lim.memory, "--memory-swap", lim.memory,
                "--cpus", lim.cpus, "--user", _user(),
                *(["--add-host", "host.docker.internal:host-gateway"] if lim.host_gateway else []),
                "--workdir", "/work", "--env", "HOME=/tmp",
                *[x for k, v in self.env.items() for x in ("--env", f"{k}={v}")],
                "--mount", f"type=bind,src={self.root},dst=/work"]
        # protected paths: visible, not writable. A deferred command (one the reviewer cannot judge) gets the
        # whole .git read-only, because the snapshot covers the work files but not Git's own data.
        protected = (".btp", ".git") if git_readonly else (".btp", ".git/hooks", ".git/config")
        for rel in protected:
            if (self.root / rel).exists():
                args += ["--mount", f"type=bind,src={self.root / rel},dst=/work/{rel},readonly"]
        return args + [self.image]

    def run(self, argv, git_readonly=False):
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("argv must be a non-empty list of strings")
        name = "btp-sbx-" + uuid.uuid4().hex[:10]
        args = self.docker_args(name, git_readonly)
        t0 = time.time()
        try:
            # The docker client needs the normal environment (HOME, DOCKER_HOST) to find Docker Desktop.
            # None of it reaches the container: docker run passes only the --env values above.
            r = subprocess.run(args + list(argv), capture_output=True, text=True, errors="replace",
                               timeout=self.limits.timeout_sec)
        except subprocess.TimeoutExpired as exc:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            out = (exc.stdout or b"")
            out = out.decode(errors="replace") if isinstance(out, bytes) else out
            return RunOutput(124, out[:OUTPUT_LIMIT], "stopped: the command ran longer than the time limit",
                             round(time.time() - t0, 2), True, args)
        return RunOutput(r.returncode, r.stdout[:OUTPUT_LIMIT], r.stderr[:OUTPUT_LIMIT], round(time.time() - t0, 2),
                         False, args)
