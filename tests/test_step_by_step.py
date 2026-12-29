from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "builder"))

import setup  # noqa: E402


class StepByStepPluginTest(unittest.TestCase):
    def test_step_by_step_installs_cleanly_without_hardcoded_plugin_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "add", "step-by-step"], root=temp_root)
            self.assertEqual(rc, 0)

            skill_md = (temp_root / ".agents/skills/step-by-step/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("Beat 1: Brief Step N & Stop for Go-Ahead", skill_md)
            self.assertIn("Beat 4: Close Step N & Transition Cleanly", skill_md)
            # Verify zero hardcoded sibling plugin names
            for forbidden in ("maven-runner", "git-commit", "commit.py", "HOOK_FAILED"):
                self.assertNotIn(forbidden, skill_md)

            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `step-by-step`", agents_md)


if __name__ == "__main__":
    unittest.main()
