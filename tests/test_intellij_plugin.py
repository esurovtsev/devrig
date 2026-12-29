from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/editor/intellij/scripts/open_idea.py"

spec = importlib.util.spec_from_file_location("open_idea", SCRIPT_PATH)
assert spec and spec.loader
open_idea = importlib.util.module_from_spec(spec)
spec.loader.exec_module(open_idea)


def init_repo(path: Path, gitignore: str = "") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    if gitignore:
        (path / ".gitignore").write_text(gitignore, encoding="utf-8")
    (path / "README.md").write_text("# sample\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "--no-verify", "-qm", "init"],
        cwd=path,
        check=True,
    )
    return path


class IntellijPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.log_file = self.tmp / "launched.txt"
        self.fake_idea = self.tmp / "fake-idea.sh"
        self.fake_idea.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{self.log_file}"\n',
            encoding="utf-8",
        )
        self.fake_idea.chmod(0o755)
        self._prev_env = os.environ.get("DEVRIG_IDEA_BIN")
        os.environ["DEVRIG_IDEA_BIN"] = str(self.fake_idea)

    def tearDown(self) -> None:
        if self._prev_env is None:
            os.environ.pop("DEVRIG_IDEA_BIN", None)
        else:
            os.environ["DEVRIG_IDEA_BIN"] = self._prev_env
        self._tmp.cleanup()

    def test_sets_idea_name_when_gitignored_and_keeps_git_status_clean(self) -> None:
        repo_ignored = init_repo(self.tmp / "orders-service", gitignore="/.idea/\n")
        repo_tracked = init_repo(self.tmp / "no-ignore-repo", gitignore="")
        subprocess.run(["git", "config", "core.excludesFile", "/dev/null"], cwd=repo_tracked, check=True)

        rc = open_idea.main(["--task", "proj-102-billing", str(repo_ignored), str(repo_tracked)])
        self.assertEqual(rc, 0)

        # Gitignored .idea gets custom tab title and clean git status
        self.assertEqual(
            (repo_ignored / ".idea/.name").read_text(encoding="utf-8").strip(),
            "proj-102-billing · orders-service",
        )
        status_ignored = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_ignored, check=True, text=True, capture_output=True
        ).stdout
        self.assertEqual(status_ignored, "")

        # Repo without .idea in .gitignore is NOT dirtied
        self.assertFalse((repo_tracked / ".idea/.name").exists())
        status_tracked = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_tracked, check=True, text=True, capture_output=True
        ).stdout
        self.assertEqual(status_tracked, "")

        launched = self.log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(launched, [str(repo_ignored.resolve()), str(repo_tracked.resolve())])

    def test_plugin_installs_via_setup(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "intellij"], root=temp_root)
            self.assertEqual(rc, 0)
            self.assertTrue((temp_root / ".agents/skills/intellij/scripts/open_idea.py").is_file())
            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `intellij`", agents_md)


if __name__ == "__main__":
    unittest.main()
