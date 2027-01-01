from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "catalog/intake/github-issue/scripts/fetch_issue.py"
spec = importlib.util.spec_from_file_location("fetch_issue", SCRIPT)
assert spec and spec.loader
fetch_issue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_issue)


class GitHubIssueTest(unittest.TestCase):
    def test_issue_references(self) -> None:
        for reference in (
            "https://github.com/example/search/issues/12#issuecomment-99",
            "example/search#12",
        ):
            self.assertEqual(fetch_issue.parse_issue(reference), ("example/search", "12"))

        for reference in (
            "#12",
            "https://github.com/example/search/pull/12",
            "https://example.com/example/search/issues/12",
        ):
            with self.assertRaises(ValueError):
                fetch_issue.parse_issue(reference)

    def test_slug_keeps_the_number_and_respects_branch_limits(self) -> None:
        slug = fetch_issue.suggest_slug(
            "search-with-a-very-long-repository-name", "123", "Fix a search result"
        )
        self.assertIn("-123", slug)
        self.assertLessEqual(len(slug), 35)
        self.assertLessEqual(len(slug.replace("-", "")), 29)

    def test_fetch_saves_issue_and_all_comment_pages(self) -> None:
        issue = {
            "html_url": "https://github.com/example/search/issues/12",
            "title": "Fix search",
            "body": "Search should include drafts.",
        }
        comments = [{"body": "Include archived drafts too."}, {"body": "Keep the old sort order."}]
        responses = [
            subprocess.CompletedProcess([], 0, stdout=json.dumps(issue)),
            subprocess.CompletedProcess([], 0, stdout=json.dumps([[comments[0]], [comments[1]]])),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "issue.json"
            with patch.object(fetch_issue.subprocess, "run", side_effect=responses) as run:
                self.assertEqual(fetch_issue.main(["example/search#12", "--save-json", str(snapshot)]), 0)
            self.assertEqual(
                json.loads(snapshot.read_text(encoding="utf-8")),
                {"issue": issue, "comments": comments},
            )
        self.assertEqual(
            run.call_args.args[0],
            [
                "gh", "api", "--hostname", "github.com", "--paginate", "--slurp",
                "repos/example/search/issues/12/comments?per_page=100",
            ],
        )

    def test_installs_alongside_jira_and_topic_context(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                setup.main(
                    [
                        "--catalog", str(ROOT / "catalog"), "--skip-checks",
                        "add", "github-issue", "jira-task", "topic-context",
                    ],
                    root=root,
                ),
                0,
            )
            for plugin in ("github-issue", "jira-task", "topic-context"):
                self.assertTrue((root / ".agents" / "skills" / plugin / "SKILL.md").is_file())
            self.assertTrue((root / ".agents/skills/github-issue/scripts/fetch_issue.py").is_file())


if __name__ == "__main__":
    unittest.main()
