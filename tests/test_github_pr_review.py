from __future__ import annotations

import importlib.util
import io
import json
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "catalog/review/github-pr-review/scripts/pr_review.py"

spec = importlib.util.spec_from_file_location("pr_review", SCRIPT_PATH)
assert spec and spec.loader
pr_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr_review)


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@localhost",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.excludesFile=/dev/null",
            *args,
        ],
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
    )
    return proc.stdout.strip()


class GithubPrReviewPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

        seed = self.tmp / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "Service.java").write_text("class Service { int v = 1; }\n", encoding="utf-8")
        git(seed, "add", "Service.java")
        git(seed, "commit", "-qm", "init")

        self.origin = self.tmp / "origin.git"
        git(self.tmp, "clone", "-q", "--bare", str(seed), str(self.origin))

        # Author pushes PR commit 1 -> expose refs/pull/940/head on bare origin
        self.author = self.tmp / "author"
        git(self.tmp, "clone", "-q", str(self.origin), str(self.author))
        git(self.author, "checkout", "-q", "-b", "proj-448-sync-roles")
        (self.author / "Service.java").write_text("class Service { int v = 2; }\n", encoding="utf-8")
        git(self.author, "add", "Service.java")
        git(self.author, "commit", "-qm", "PROJ-448: v2")
        self.sha1 = git(self.author, "rev-parse", "HEAD")
        git(self.author, "push", "-q", "origin", "HEAD:refs/heads/proj-448-sync-roles")
        git(self.author, "push", "-q", "origin", "HEAD:refs/pull/940/head")

        # Reviewer checkout
        self.review_checkout = self.tmp / "workspaces/proj-448-sync-roles/auth-service"
        self.review_checkout.parent.mkdir(parents=True, exist_ok=True)
        git(self.tmp, "clone", "-q", str(self.origin), str(self.review_checkout))
        git(self.review_checkout, "checkout", "-q", "-b", "proj-448-sync-roles", "origin/proj-448-sync-roles")

        graphql_payload = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "number": 940,
                        "title": "PROJ-448: Sync global user roles",
                        "body": "Fixes: PROJ-448 (related to PROJ-412)\n\nDrafted with claude-opus-5.6",
                        "url": "https://github.com/acme/auth-service/pull/940",
                        "state": "OPEN",
                        "isDraft": False,
                        "reviewDecision": "NONE",
                        "additions": 12,
                        "deletions": 3,
                        "changedFiles": 1,
                        "author": {"login": "teammate"},
                        "headRefName": "proj-448-sync-roles",
                        "headRefOid": self.sha1,
                        "baseRefName": "main",
                        "files": {
                            "nodes": [
                                {
                                    "path": "src/main/java/Service.java",
                                    "additions": 12,
                                    "deletions": 3,
                                    "changeType": "MODIFIED",
                                }
                            ]
                        },
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "id": "PRRT_res_1",
                                    "isResolved": True,
                                    "isOutdated": False,
                                    "path": "src/main/java/Service.java",
                                    "line": 12,
                                    "originalLine": 12,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "databaseId": 50,
                                                "author": {"login": "greptile-apps", "__typename": "Bot"},
                                                "body": "Use constructor injection.",
                                                "createdAt": "2026-12-27T09:00:00Z",
                                                "url": "https://github.com/x/y/pull/940#discussion_r50",
                                            },
                                            {
                                                "databaseId": 51,
                                                "author": {"login": "teammate", "__typename": "User"},
                                                "body": "Keeping field injection for class consistency.",
                                                "createdAt": "2026-12-27T09:05:00Z",
                                                "url": "https://github.com/x/y/pull/940#discussion_r51",
                                            },
                                        ]
                                    },
                                }
                            ]
                        },
                        "reviews": {"nodes": []},
                        "comments": {
                            "nodes": [
                                {
                                    "databaseId": 1,
                                    "author": {"login": "sonarqubecloud", "__typename": "Bot"},
                                    "body": "Quality Gate passed",
                                    "createdAt": "2026-12-27T10:00:00Z",
                                    "url": "https://github.com/x/y/pull/940#issuecomment-1",
                                },
                                {
                                    "databaseId": 2,
                                    "author": {"login": "bob", "__typename": "User"},
                                    "body": "Please double-check null case.",
                                    "createdAt": "2026-12-27T10:05:00Z",
                                    "url": "https://github.com/x/y/pull/940#issuecomment-2",
                                },
                            ]
                        },
                    }
                }
            }
        }
        self.graphql_file = self.tmp / "graphql.json"
        self.graphql_file.write_text(json.dumps(graphql_payload), encoding="utf-8")
        self.fake_gh = self.tmp / "fake-gh.py"
        self.fake_gh.write_text(
            "#!/usr/bin/env python3\n"
            "import pathlib, sys\n"
            "if sys.argv[1:3] == ['api', 'graphql']:\n"
            f"    print(pathlib.Path({str(self.graphql_file)!r}).read_text())\n"
            "    sys.exit(0)\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        self.fake_gh.chmod(self.fake_gh.stat().st_mode | stat.S_IXUSR)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pr_review.main(argv)
        return rc, buf.getvalue()

    def test_fetch_extracts_tickets_files_and_filters_bot_spam(self) -> None:
        rc, out = self._run(
            [
                "fetch",
                "--pr",
                "https://github.com/acme/auth-service/pull/940",
                "--gh-bin",
                str(self.fake_gh),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertIn("STATUS=OK", out)
        self.assertIn("DETECTED_TICKETS=PROJ-448,PROJ-412\n", out)
        self.assertNotIn("OPUS-5", out)
        self.assertIn("[MODIFIED] src/main/java/Service.java (+12 -3)", out)
        self.assertIn("EXISTING RESOLVED THREADS (1)", out)
        self.assertIn("Keeping field injection for class consistency.", out)
        self.assertNotIn("sonarqubecloud", out)
        self.assertIn("bob (User)", out)

    def test_sync_checkout_handles_fast_forward_force_push_and_dirty_guard(self) -> None:
        # Author pushes commit 2 (fast-forward)
        (self.author / "Service.java").write_text("class Service { int v = 3; }\n", encoding="utf-8")
        git(self.author, "add", "Service.java")
        git(self.author, "commit", "-qm", "PROJ-448: v3")
        sha2 = git(self.author, "rev-parse", "HEAD")
        git(self.author, "push", "-q", "origin", "HEAD:refs/pull/940/head")

        # Dirty checkout must be refused safely
        (self.review_checkout / "scratch.txt").write_text("dirty\n", encoding="utf-8")
        rc_dirty, out_dirty = self._run(
            ["sync-checkout", "--repo", str(self.review_checkout), "--pr", "940", "--prev-sha", self.sha1]
        )
        self.assertEqual(rc_dirty, 1)
        self.assertIn("STEP=check_clean", out_dirty)
        (self.review_checkout / "scratch.txt").unlink()

        # Clean fast-forward sync
        rc_ff, out_ff = self._run(
            ["sync-checkout", "--repo", str(self.review_checkout), "--pr", "940", "--prev-sha", self.sha1]
        )
        self.assertEqual(rc_ff, 0)
        self.assertIn(f"HEAD_SHA={sha2}", out_ff)
        self.assertIn("UPDATE_MODE=fast_forward", out_ff)
        self.assertIn("PROJ-448: v3", out_ff)

        # Author amends/force-pushes -> sync handles rebase cleanly
        (self.author / "Service.java").write_text("class Service { int v = 4; }\n", encoding="utf-8")
        git(self.author, "add", "Service.java")
        git(self.author, "commit", "--amend", "-qm", "PROJ-448: v4 rebased")
        sha3 = git(self.author, "rev-parse", "HEAD")
        git(self.author, "push", "-q", "--force", "origin", "HEAD:refs/pull/940/head")

        rc_rb, out_rb = self._run(
            ["sync-checkout", "--repo", str(self.review_checkout), "--pr", "940", "--prev-sha", sha2]
        )
        self.assertEqual(rc_rb, 0)
        self.assertIn(f"HEAD_SHA={sha3}", out_rb)
        self.assertIn("UPDATE_MODE=force_pushed_or_rebased", out_rb)

    def test_plugin_installs_cleanly_via_setup(self) -> None:
        from builder import setup

        temp_root = self.tmp / "workbench"
        temp_root.mkdir()
        rc = setup.main(
            ["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "github-pr-review"],
            root=temp_root,
        )
        self.assertEqual(rc, 0)
        skill_file = temp_root / ".agents/skills/github-pr-review/SKILL.md"
        self.assertTrue(skill_file.is_file())
        self.assertNotIn("{{", skill_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
