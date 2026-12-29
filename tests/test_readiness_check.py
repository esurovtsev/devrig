from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from builder import setup

ROOT = Path(__file__).resolve().parents[1]


class ReadinessCheckPluginTest(unittest.TestCase):
    def test_installs_read_only_subagent_across_all_three_clients(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp) / "workbench"
            temp_root.mkdir()

            rc = setup.main(
                ["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "readiness-check"],
                root=temp_root,
            )
            self.assertEqual(rc, 0)

            opencode_agent = temp_root / ".opencode/agents/readiness-check.md"
            claude_agent = temp_root / ".claude/agents/readiness-check.md"
            codex_agent = temp_root / ".codex/agents/readiness-check.toml"

            self.assertTrue(opencode_agent.is_file())
            self.assertTrue(claude_agent.is_file())
            self.assertTrue(codex_agent.is_file())

            oc_text = opencode_agent.read_text(encoding="utf-8")
            # Strictly read-only: edit denied, subagent denied, shell restricted to git *
            self.assertIn("mode: subagent", oc_text)
            self.assertIn("  - action: edit\n    resource: \"*\"\n    effect: deny", oc_text)
            self.assertIn("  - action: shell\n    resource: \"*\"\n    effect: deny", oc_text)
            self.assertIn("  - action: shell\n    resource: \"git *\"\n    effect: allow", oc_text)
            self.assertNotIn("{{", oc_text)

            # Enforces independence from plan.md
            self.assertIn("Never read `plan.md`", oc_text)
            self.assertIn("Verdict: READY | NEEDS_CHANGES", oc_text)

            claude_text = claude_agent.read_text(encoding="utf-8")
            claude_frontmatter = claude_text.split("---", 2)[1]
            self.assertIn("tools: Read, Grep, Glob, Bash\n", claude_frontmatter)
            self.assertNotIn("Edit", claude_frontmatter)
            self.assertNotIn("Write", claude_frontmatter)
            self.assertNotIn("{{", claude_text)

            codex_text = codex_agent.read_text(encoding="utf-8")
            self.assertIn('name = "readiness-check"', codex_text)
            self.assertNotIn("shell_tool = false", codex_text)
            self.assertNotIn("{{", codex_text)

            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("subagent `readiness-check` (isolated context)", agents_md)
            self.assertIn("Never pass `plan.md`", agents_md)
            self.assertIn("without running your own `git`, report, or GitHub checks first", agents_md)
            self.assertIn("end your turn immediately", agents_md)

    def test_step_by_step_has_zero_coupling_to_evaluate_or_readiness_check(self) -> None:
        skill_md = (ROOT / "catalog/implement/step-by-step/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("readiness", skill_md.lower())
        self.assertNotIn("evaluate", skill_md.lower())


if __name__ == "__main__":
    unittest.main()
