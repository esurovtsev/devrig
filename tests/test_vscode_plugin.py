from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "catalog/editor/vscode/scripts/open_code.py"


class VSCodePluginTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.log = self.root / "opened.txt"
        launcher = self.root / "fake code"
        launcher.write_text('#!/bin/sh\nprintf "%s\\n" launch "$@" >> "$OPEN_LOG"\n', encoding="utf-8")
        launcher.chmod(0o755)
        self.env = {**os.environ, "DEVRIG_CODE_BIN": str(launcher), "OPEN_LOG": str(self.log)}

    def test_opens_each_checkout_in_its_own_window(self) -> None:
        first = self.root / "service one"
        second = self.root / "service two"
        first.mkdir()
        second.mkdir()

        subprocess.run(
            [sys.executable, str(SCRIPT), str(first), str(second), str(first)],
            env=self.env,
            check=True,
            capture_output=True,
        )

        self.assertEqual(
            self.log.read_text(encoding="utf-8").splitlines(),
            ["launch", "--new-window", str(first), "launch", "--new-window", str(second)],
        )
        self.assertEqual(list(first.iterdir()), [])
        self.assertEqual(list(second.iterdir()), [])

    def test_missing_checkout_does_not_open_any_window(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(self.root), str(self.root / "missing")],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Directory not found", result.stderr)
        self.assertFalse(self.log.exists())

    def test_installs_alongside_another_editor(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        self.assertEqual(
            setup.main(
                ["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "intellij", "vscode"],
                root=self.root,
            ),
            0,
        )
        skill = self.root / ".agents/skills/vscode"
        self.assertNotIn("{{", (skill / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue((skill / "scripts/open_code.py").is_file())
        self.assertTrue((self.root / ".agents/skills/intellij/SKILL.md").is_file())
