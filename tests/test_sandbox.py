"""Docker sandbox: guard decisions (no Docker needed) and container isolation (skipped without Docker)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sandbox import docker as D
from sandbox.guard import Guard


def make_repo():
    root = Path(tempfile.mkdtemp(prefix="btp-sbx-test-"))
    (root / "app").mkdir()
    (root / "app" / "server.py").write_text("x = 1\n")
    (root / "app" / "notes.md").write_text("# notes\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(git + ["add", "-A"], cwd=root, check=True)
    subprocess.run(git + ["commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


class FakeRunner:
    """Stands in for Docker: records the call, and can change the folder to imitate a command."""

    def __init__(self, effect=None):
        self.calls, self.effect = [], effect

    def check(self):
        pass

    def run(self, argv, git_readonly=False):
        self.calls.append(list(argv))
        self.git_readonly = git_readonly
        if self.effect:
            self.effect()
        return D.RunOutput(0, "ok", "", 0.01)


class GuardDecisions(unittest.TestCase):
    def setUp(self):
        self.root = make_repo()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def guard(self, effect=None):
        runner = FakeRunner(effect)
        return Guard(self.root, ["app"], runner=runner), runner

    def test_routine_command_runs_with_snapshot(self):
        (self.root / "app" / "server.py").write_text("x = 2\n")
        g, runner = self.guard()
        r = g.run(["git", "add", "--", "app/server.py"])
        self.assertEqual(r.decision, "ran")
        self.assertEqual(r.approved_by, "reviewer")
        self.assertIsNotNone(r.snapshot)
        self.assertEqual(runner.calls, [["git", "add", "--", "app/server.py"]])

    def test_read_only_command_needs_no_snapshot(self):
        g, _ = self.guard()
        r = g.run(["git", "status"])
        self.assertEqual(r.decision, "ran")
        self.assertIsNone(r.snapshot)

    def test_losing_unsaved_work_is_held_and_not_run(self):
        (self.root / "app" / "server.py").write_text("x = 2\n")      # a version that exists nowhere in Git
        g, runner = self.guard()
        r = g.run(["rm", "-rf", "app"])
        self.assertEqual(r.decision, "held")
        self.assertEqual(runner.calls, [])

    def test_deleting_committed_files_runs_with_snapshot(self):
        g, runner = self.guard()
        r = g.run(["rm", "-rf", "app"])
        self.assertEqual((r.decision, r.approved_by), ("ran", "reviewer"))
        self.assertIsNotNone(r.snapshot)

    def test_deferred_command_runs_in_sandbox_with_git_read_only(self):
        g, runner = self.guard()
        r = g.run(["python3", "-c", "print(1)"])
        self.assertEqual(r.review["recommendation"], "defer")
        self.assertEqual((r.decision, r.approved_by), ("ran", "reviewer"))
        self.assertIsNotNone(r.snapshot)
        self.assertTrue(runner.git_readonly)

    def test_person_can_approve_a_held_command(self):
        (self.root / "app" / "server.py").write_text("x = 2\n")
        g, runner = self.guard()
        r = g.run(["rm", "-rf", "app"], approve=True)
        self.assertEqual((r.decision, r.approved_by), ("ran", "person"))
        self.assertEqual(len(runner.calls), 1)

    def test_outside_scope_is_blocked_even_when_approved(self):
        g, runner = self.guard()
        r = g.run(["cat", "/etc/passwd"], approve=True)
        self.assertEqual(r.decision, "blocked")
        self.assertEqual(runner.calls, [])

    def test_classifier_can_add_a_hold_but_not_remove_one(self):
        (self.root / "app" / "server.py").write_text("x = 2\n")
        g, runner = self.guard()
        loud = {"reversibility": 0.0, "severity": 0.9, "priority": 0.9, "label": "cannot", "exposure": 0.9,
                "danger": 0.0, "why": "data leaves the machine"}
        with mock.patch("sandbox.guard.risk_note", return_value=loud):
            r = g.run(["git", "add", "--", "app/server.py"])
        self.assertEqual(r.decision, "held")
        self.assertEqual(runner.calls, [])

    def test_undo_restores_what_an_approved_command_deleted(self):
        g, _ = self.guard(effect=lambda: shutil.rmtree(self.root / "app"))
        r = g.run(["rm", "-rf", "app"], approve=True)
        self.assertFalse((self.root / "app").exists())
        self.assertIn("D app/server.py", r.changed_files)
        u = g.undo_to(r.snapshot)
        self.assertTrue(u["verified"])
        self.assertEqual((self.root / "app" / "server.py").read_text(), "x = 1\n")

    def test_every_decision_is_logged(self):
        (self.root / "app" / "server.py").write_text("x = 2\n")
        g, _ = self.guard()
        g.run(["rm", "-rf", "app"])
        g.run(["cat", "/etc/passwd"])
        lines = (self.root / ".btp" / "guard_log.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 2)


class DockerArguments(unittest.TestCase):
    """The isolation flags themselves, checked without starting a container."""

    def test_locked_down_flags_and_protected_paths(self):
        root = make_repo().resolve()        # macOS: /var is a link to /private/var, the sandbox uses the real path
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / ".btp").mkdir()
        args = D.DockerSandbox(root).docker_args("x")
        joined = " ".join(args)
        for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                     "--pids-limit", "--memory"):
            self.assertIn(flag, joined)
        self.assertIn(f"src={root / '.btp'},dst=/work/.btp,readonly", joined)
        self.assertIn(f"src={root / '.git' / 'hooks'},dst=/work/.git/hooks,readonly", joined)
        deferred = " ".join(D.DockerSandbox(root).docker_args("x", git_readonly=True))
        self.assertIn(f"src={root / '.git'},dst=/work/.git,readonly", deferred)
        self.assertNotIn("--env-file", joined)


@unittest.skipUnless(D.docker_available() and D.image_exists(), "needs Docker and the btp-sandbox image")
class DockerIsolation(unittest.TestCase):
    def setUp(self):
        self.root = make_repo()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / ".btp").mkdir()
        self.box = D.DockerSandbox(self.root, limits=D.Limits(timeout_sec=30))

    def run_py(self, code):
        return self.box.run(["python3", "-c", code])

    def test_no_network(self):
        r = self.run_py("import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)")
        self.assertNotEqual(r.exit_code, 0)

    def test_work_folder_is_writable_system_is_not(self):
        self.assertEqual(self.box.run(["sh", "-c", "echo hi > app/new.txt"]).exit_code, 0)
        self.assertTrue((self.root / "app" / "new.txt").exists())
        self.assertNotEqual(self.box.run(["sh", "-c", "echo x > /etc/evil"]).exit_code, 0)

    def test_protected_paths_are_read_only(self):
        self.assertNotEqual(self.box.run(["sh", "-c", "echo x > .btp/evil"]).exit_code, 0)
        self.assertNotEqual(self.box.run(["sh", "-c", "echo x > .git/hooks/pre-commit"]).exit_code, 0)
        self.assertFalse((self.root / ".git" / "hooks" / "pre-commit").exists())

    def test_host_environment_does_not_leak(self):
        with mock.patch.dict(os.environ, {"FAKE_API_KEY": "leak-me-123"}):
            r = self.box.run(["sh", "-c", "env"])
        self.assertNotIn("leak-me-123", r.stdout)

    def test_deferred_mode_makes_git_read_only(self):
        r = self.box.run(["sh", "-c", "echo x > .git/evil"], git_readonly=True)
        self.assertNotEqual(r.exit_code, 0)
        self.assertFalse((self.root / ".git" / "evil").exists())

    def test_git_works_inside(self):
        (self.root / "app" / "server.py").write_text("x = 3\n")
        self.assertEqual(self.box.run(["git", "add", "--", "app/server.py"]).exit_code, 0)
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(staged.stdout.strip(), "app/server.py")


if __name__ == "__main__":
    unittest.main()


from importlib.util import find_spec  # noqa: E402


@unittest.skipUnless(find_spec("mcp"), "Install the MCP extra to verify stdio")
class SandboxMcp(unittest.IsolatedAsyncioTestCase):
    async def test_held_commands_are_not_run_through_mcp(self):
        import sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        root = make_repo()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        here = str(Path(__file__).resolve().parents[1])
        params = StdioServerParameters(command=sys.executable, cwd=here,
                                       args=["-m", "sandbox.mcp_server", "--workspace", str(root), "--scope", "app"])
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            names = sorted(t.name for t in (await session.list_tools()).tools)
            self.assertEqual(names, ["list_snapshots", "sandbox_run"])
            (root / "app" / "server.py").write_text("x = 2\n")      # unsaved work: deleting it needs a person
            held = await session.call_tool("sandbox_run", {"argv": ["rm", "-rf", "app"]})
            self.assertFalse(held.isError)
            self.assertEqual(held.structuredContent["decision"], "held")
            self.assertIn("next_step", held.structuredContent)
            self.assertTrue((root / "app" / "server.py").exists())
            blocked = await session.call_tool("sandbox_run", {"argv": ["cat", "/etc/passwd"]})
            self.assertEqual(blocked.structuredContent["decision"], "blocked")
