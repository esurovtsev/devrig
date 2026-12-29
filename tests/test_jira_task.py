from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/intake/jira-task/scripts/fetch_jira.py"

spec = importlib.util.spec_from_file_location("fetch_jira", SCRIPT_PATH)
assert spec and spec.loader
fetch_jira = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_jira)


class JiraTaskPluginTest(unittest.TestCase):
    def test_extract_ticket_key_from_key_or_url(self) -> None:
        self.assertEqual(fetch_jira.extract_ticket_key("proj-59102"), "PROJ-59102")
        self.assertEqual(
            fetch_jira.extract_ticket_key("https://acme.atlassian.net/browse/PROJ-59102?focusedCommentId=1"),
            "PROJ-59102",
        )
        with self.assertRaises(ValueError):
            fetch_jira.extract_ticket_key("fix login redirect")

    def test_suggest_slug_respects_length_limits(self) -> None:
        slug = fetch_jira.suggest_slug(
            "PROJ-59102",
            "Fix rounding discrepancy when applying percentage discounts to split invoices",
        )
        self.assertTrue(slug.startswith("proj-59102-"))
        self.assertLessEqual(len(slug), 35)
        self.assertLessEqual(len(slug.replace("-", "")), 29)

    def test_render_adf_and_format_digest(self) -> None:
        payload = {
            "key": "PROJ-59102",
            "fields": {
                "summary": "Fix discount rounding on split bills",
                "issuetype": {"name": "Bug"},
                "status": {"name": "In Progress"},
                "assignee": {"displayName": "Alice"},
                "parent": {
                    "key": "PROJ-58000",
                    "fields": {"summary": "Split Bill Improvements"},
                },
                "issuelinks": [
                    {
                        "type": {"outward": "blocks"},
                        "outwardIssue": {
                            "key": "PROJ-59110",
                            "fields": {"summary": "Receipt footer totals", "status": {"name": "To Do"}},
                        },
                    }
                ],
                "description": {
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [
                                {"type": "text", "text": "Endpoint "},
                                {"type": "text", "text": "POST /v2/checks/split", "marks": [{"type": "code"}]},
                                {"type": "text", "text": " loses 1 cent."},
                            ],
                        }
                    ],
                },
                "comment": {
                    "comments": [
                        {
                            "author": {"displayName": "Bob"},
                            "created": "2026-12-20T14:30:00.000+0000",
                            "body": {
                                "type": "doc",
                                "content": [
                                    {
                                        "type": "paragraph",
                                        "content": [
                                            {"type": "text", "text": "Use HALF_UP rounding on final share."}
                                        ],
                                    }
                                ],
                            },
                        }
                    ]
                },
            },
        }
        digest = fetch_jira.format_workitem_digest(payload, "PROJ-59102")
        self.assertIn("KEY: PROJ-59102", digest)
        self.assertIn("PARENT_EPIC: PROJ-58000 — Split Bill Improvements", digest)
        self.assertIn("blocks: PROJ-59110 (To Do) — Receipt footer totals", digest)
        self.assertIn("`POST /v2/checks/split`", digest)
        self.assertIn("Comment #1 by Bob", digest)
        self.assertIn("Use HALF_UP rounding on final share.", digest)

    def test_plugin_discovers_and_installs_via_setup(self) -> None:
        import sys
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(
                ["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "jira-task", "topic-context"],
                root=temp_root,
            )
            self.assertEqual(rc, 0)
            installed_skill = temp_root / ".agents/skills/jira-task/SKILL.md"
            installed_script = temp_root / ".agents/skills/jira-task/scripts/fetch_jira.py"
            installed_topic = temp_root / ".agents/skills/topic-context/SKILL.md"
            self.assertTrue(installed_skill.is_file())
            self.assertTrue(installed_script.is_file())
            self.assertTrue(installed_topic.is_file())

            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `jira-task`", agents_md)
            self.assertIn("skill `topic-context`", agents_md)
            self.assertIn("`topics/<topic-slug>/README.md`", agents_md)
            self.assertIn("`## Topic Map`", agents_md)

            topic_skill_text = installed_topic.read_text(encoding="utf-8")
            self.assertIn("keep under ~80 lines", topic_skill_text)
            self.assertIn("## Topic Map", topic_skill_text)
            self.assertIn("Update topic `<topic-slug>` with these notes?", topic_skill_text)
            self.assertNotIn("{{", topic_skill_text)


if __name__ == "__main__":
    unittest.main()
