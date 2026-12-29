from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "builder"))

import setup  # noqa: E402


class TaskPlanPluginTest(unittest.TestCase):
    def test_task_plan_plugin_installs_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "add", "task-plan"], root=temp_root)
            self.assertEqual(rc, 0)

            skill_md = temp_root / ".agents/skills/task-plan/SKILL.md"
            template_md = temp_root / ".agents/skills/task-plan/templates/plan.md"
            self.assertTrue(skill_md.is_file())
            self.assertTrue(template_md.is_file())
            self.assertIn("tasks/<slug>/plan.md", skill_md.read_text(encoding="utf-8"))
            self.assertIn("Artifacts & Workspaces", skill_md.read_text(encoding="utf-8"))

            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `task-plan`", agents_md)


if __name__ == "__main__":
    unittest.main()
