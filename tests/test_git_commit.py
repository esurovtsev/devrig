from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/ship/git-commit/scripts/commit.py"

spec = importlib.util.spec_from_file_location("git_commit_script", SCRIPT_PATH)
assert spec and spec.loader
git_commit_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(git_commit_script)


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost", *args],
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
    )
    return proc.stdout.strip()


class GitCommitPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "service"
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        # Isolate from developer's global hooksPath during hermetic unit tests
        git(self.repo, "config", "core.hooksPath", ".git/hooks")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@localhost")
        (self.repo / "app.txt").write_text("initial\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--no-verify", "-qm", "init")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_commit(self, *args: str) -> tuple[int, str, str]:
        out_buf, err_buf = io.StringIO(), io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            rc = git_commit_script.main(["--repo", str(self.repo), *args])
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def _install_hook(self, script_body: str) -> None:
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\n" + script_body + "\n", encoding="utf-8")
        hook.chmod(0o755)

    def test_refuses_committing_on_protected_main_branch(self) -> None:
        (self.repo / "app.txt").write_text("changed\n", encoding="utf-8")
        rc, _, err = self._run_commit("-m", "PROJ-1: Should fail on main")
        self.assertEqual(rc, 2)
        self.assertIn("protected branch 'main'", err)

    def test_auto_restages_when_formatter_hook_modifies_file(self) -> None:
        git(self.repo, "switch", "-q", "-c", "proj-1-feature")
        # Hook appends formatted marker if missing and exits 1 (just like spotless / end-of-file-fixer)
        self._install_hook(
            'grep -q "formatted" app.txt || { printf "formatted\\n" >> app.txt; echo "spotless reformatted app.txt"; exit 1; }'
        )
        (self.repo / "app.txt").write_text("raw code\n", encoding="utf-8")

        rc, out, _ = self._run_commit("-m", "PROJ-1: Add raw code")
        self.assertEqual(rc, 0)
        self.assertIn("STATUS=OK", out)
        self.assertIn("REFORMATTED=app.txt", out)
        self.assertIn("WORKTREE_STATE=clean", out)
        self.assertEqual(git(self.repo, "show", "HEAD:app.txt"), "raw code\nformatted")

    def test_validator_hook_failure_stops_immediately_and_distills_error(self) -> None:
        git(self.repo, "switch", "-q", "-c", "proj-2-secret")
        self._install_hook(
            'echo "end-of-file-fixer................................................Passed"\n'
            'echo "detect-secrets...................................................Failed"\n'
            'echo "app.txt:1: Potential secret detected: AKIA123"\n'
            'exit 1'
        )
        (self.repo / "app.txt").write_text("key=AKIA123\n", encoding="utf-8")

        rc, out, _ = self._run_commit("-m", "PROJ-2: Add config")
        self.assertEqual(rc, 1)
        self.assertIn("STATUS=HOOK_FAILED", out)
        self.assertNotIn("...Passed", out)
        self.assertIn("detect-secrets", out)
        self.assertIn("app.txt:1: Potential secret detected: AKIA123", out)

    def test_plugin_installs_via_setup(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "git-commit"], root=temp_root)
            self.assertEqual(rc, 0)
            self.assertTrue((temp_root / ".agents/skills/git-commit/scripts/commit.py").is_file())
            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `git-commit`", agents_md)


if __name__ == "__main__":
    unittest.main()
