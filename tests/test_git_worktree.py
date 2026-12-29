from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/workspace/git-worktree/scripts/worktree.py"

spec = importlib.util.spec_from_file_location("worktree", SCRIPT_PATH)
assert spec and spec.loader
worktree = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worktree)


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost", *args],
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
    )
    return proc.stdout.strip()


class GitWorktreePluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

        # Create bare origin remote + seed commit v1
        seed = self.tmp / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "app.txt").write_text("v1\n", encoding="utf-8")
        git(seed, "add", ".")
        git(seed, "commit", "--no-verify", "-qm", "v1")

        self.bare = self.tmp / "origin.git"
        git(self.tmp, "clone", "-q", "--bare", str(seed), str(self.bare))

        # Developer's local base repo sitting on another dirty branch with stale local main
        self.base_repo = self.tmp / "repos/orders-service"
        git(self.tmp, "clone", "-q", str(self.bare), str(self.base_repo))
        git(self.base_repo, "switch", "-q", "-c", "wip-other-feature")
        (self.base_repo / "dirty-notes.txt").write_text("keep me\n", encoding="utf-8")

        # Advance origin/main to v2 so local main in base_repo is stale
        (seed / "app.txt").write_text("v2\n", encoding="utf-8")
        git(seed, "add", ".")
        git(seed, "commit", "--no-verify", "-qm", "v2")
        git(seed, "push", "-q", str(self.bare), "main")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_create_fetches_fast_forwards_local_main_and_uses_no_track(self) -> None:
        dest = self.tmp / "workspaces/proj-100-fix/orders-service"
        rc = worktree.main([
            "create",
            "--base-repo", str(self.base_repo),
            "--dest", str(dest),
            "--branch", "proj-100-fix",
        ])
        self.assertEqual(rc, 0)
        self.assertEqual((dest / "app.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertEqual(git(dest, "branch", "--show-current"), "proj-100-fix")

        # Verify --no-track: new branch must NOT track origin/main
        upstream_proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "@{u}"],
            cwd=dest,
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(upstream_proc.returncode, 0)

        # Verify local main in base_repo was fast-forwarded to v2 while base_repo stayed on wip-other-feature with dirty file
        self.assertEqual(git(self.base_repo, "rev-parse", "main"), git(self.bare, "rev-parse", "main"))
        self.assertEqual(git(self.base_repo, "branch", "--show-current"), "wip-other-feature")
        self.assertTrue((self.base_repo / "dirty-notes.txt").is_file())

        # Idempotent re-run succeeds
        rc_again = worktree.main([
            "create",
            "--base-repo", str(self.base_repo),
            "--dest", str(dest),
            "--branch", "proj-100-fix",
        ])
        self.assertEqual(rc_again, 0)

    def test_error_when_branch_already_checked_out_in_base_repo(self) -> None:
        dest = self.tmp / "workspaces/wip-other-feature/orders-service"
        rc = worktree.main([
            "create",
            "--base-repo", str(self.base_repo),
            "--dest", str(dest),
            "--branch", "wip-other-feature",
        ])
        self.assertEqual(rc, 1)
        self.assertFalse(dest.exists())

    def test_remove_refuses_dirty_and_removes_clean_worktree(self) -> None:
        dest = self.tmp / "workspaces/proj-101/orders-service"
        worktree.main([
            "create",
            "--base-repo", str(self.base_repo),
            "--dest", str(dest),
            "--branch", "proj-101",
        ])

        (dest / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        self.assertEqual(worktree.main(["remove", str(dest)]), 1)
        self.assertTrue(dest.exists())

        (dest / "untracked.txt").unlink()
        self.assertEqual(worktree.main(["remove", str(dest), "--delete-branch"]), 0)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.parent.exists())

    def test_rejects_new_branch_exceeding_ci_length_limits(self) -> None:
        dest = self.tmp / "workspaces/too-long/orders-service"
        rc = worktree.main([
            "create",
            "--base-repo", str(self.base_repo),
            "--dest", str(dest),
            "--branch", "proj-12345-extremely-long-branch-name-for-ingress",
        ])
        self.assertEqual(rc, 1)
        self.assertFalse(dest.exists())

    def test_plugin_installs_alongside_repo_catalog(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "repo-catalog", "git-worktree"], root=temp_root)
            self.assertEqual(rc, 0)
            self.assertTrue((temp_root / ".agents/skills/git-worktree/scripts/worktree.py").is_file())
            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `repo-catalog`", agents_md)
            self.assertIn("skill `git-worktree`", agents_md)


if __name__ == "__main__":
    unittest.main()
