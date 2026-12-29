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
SCRIPT_PATH = ROOT / "catalog/ship/github-pr/scripts/ship_github.py"

spec = importlib.util.spec_from_file_location("ship_github", SCRIPT_PATH)
assert spec and spec.loader
ship_github = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ship_github)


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


class GithubPrPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

        seed = self.tmp / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "app.txt").write_text("v1\n", encoding="utf-8")
        git(seed, "add", "app.txt")
        git(seed, "commit", "-qm", "init")

        self.origin = self.tmp / "origin.git"
        git(self.tmp, "clone", "-q", "--bare", str(seed), str(self.origin))

        self.checkout = self.tmp / "workspaces/proj-102/orders-service"
        self.checkout.parent.mkdir(parents=True, exist_ok=True)
        git(self.tmp, "clone", "-q", str(self.origin), str(self.checkout))
        git(self.checkout, "checkout", "-q", "-b", "proj-102-extra-loc", "--no-track", "origin/main")

        self.gh_state = self.tmp / "gh_prs.json"
        self.gh_state.write_text("[]", encoding="utf-8")
        self.fake_gh = self.tmp / "fake-gh.py"
        self.fake_gh.write_text(
            "#!/usr/bin/env python3\n"
            "import json, pathlib, sys\n"
            f"state_path = pathlib.Path({str(self.gh_state)!r})\n"
            "prs = json.loads(state_path.read_text())\n"
            "args = sys.argv[1:]\n"
            "if args[:2] == ['pr', 'list']:\n"
            "    head = args[args.index('--head') + 1]\n"
            "    matched = [p for p in prs if p['headRefName'] == head]\n"
            "    print(json.dumps(matched))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['pr', 'create']:\n"
            "    base = args[args.index('--base') + 1]\n"
            "    head = args[args.index('--head') + 1]\n"
            "    title = args[args.index('--title') + 1]\n"
            "    body_file = pathlib.Path(args[args.index('--body-file') + 1])\n"
            "    is_draft = '--draft' in args\n"
            "    num = len(prs) + 100\n"
            "    pr = {\n"
            "        'number': num,\n"
            "        'url': f'https://github.com/acme/orders-service/pull/{num}',\n"
            "        'title': title,\n"
            "        'body': body_file.read_text(),\n"
            "        'isDraft': is_draft,\n"
            "        'baseRefName': base,\n"
            "        'headRefName': head,\n"
            "    }\n"
            "    prs.append(pr)\n"
            "    state_path.write_text(json.dumps(prs))\n"
            "    print(pr['url'])\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['pr', 'edit']:\n"
            "    num = int(args[2])\n"
            "    title = args[args.index('--title') + 1]\n"
            "    body_file = pathlib.Path(args[args.index('--body-file') + 1])\n"
            "    for p in prs:\n"
            "        if p['number'] == num:\n"
            "            p['title'] = title\n"
            "            p['body'] = body_file.read_text()\n"
            "    state_path.write_text(json.dumps(prs))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['pr', 'ready']:\n"
            "    num = int(args[2])\n"
            "    for p in prs:\n"
            "        if p['number'] == num:\n"
            "            p['isDraft'] = False\n"
            "    state_path.write_text(json.dumps(prs))\n"
            "    sys.exit(0)\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        self.fake_gh.chmod(self.fake_gh.stat().st_mode | stat.S_IXUSR)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_ship(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ship_github.main(argv)
        return rc, buf.getvalue()

    def test_inspect_skips_zero_commit_checkout(self) -> None:
        rc, out = self._run_ship(["inspect", "--repo", str(self.checkout), "--gh-bin", str(self.fake_gh)])
        self.assertEqual(rc, 0)
        self.assertIn("STATUS=SKIP_NO_COMMITS", out)

    def test_publish_creates_draft_pr_and_updates_existing(self) -> None:
        (self.checkout / "app.txt").write_text("v2\n", encoding="utf-8")
        git(self.checkout, "add", "app.txt")
        git(self.checkout, "commit", "-qm", "PROJ-102: Add extra location support")

        rc_ins, out_ins = self._run_ship(["inspect", "--repo", str(self.checkout), "--gh-bin", str(self.fake_gh)])
        self.assertEqual(rc_ins, 0)
        self.assertIn("STATUS=READY_TO_DRAFT", out_ins)
        self.assertIn("AHEAD=1", out_ins)

        pr_file = self.tmp / "pr-orders-service.md"
        pr_file.write_text("# Title: {{PR_TITLE}}\n\nBody\n", encoding="utf-8")
        rc_bad, out_bad = self._run_ship(
            ["publish", "--repo", str(self.checkout), "--pr-file", str(pr_file), "--gh-bin", str(self.fake_gh)]
        )
        self.assertEqual(rc_bad, 1)
        self.assertIn("STEP=parse_pr_file", out_bad)

        pr_file.write_text(
            "# Title: PROJ-102: Add extra location support\n\n"
            "## Summary\n\nAllow `CreateLocation` when no default admin exists.\n\n"
            "## Verification\n\nUnit and integration tests passed.\n",
            encoding="utf-8",
        )
        rc_pub, out_pub = self._run_ship(
            ["publish", "--repo", str(self.checkout), "--pr-file", str(pr_file), "--gh-bin", str(self.fake_gh)]
        )
        self.assertEqual(rc_pub, 0)
        self.assertIn("STATUS=OK", out_pub)
        self.assertIn("ACTION=CREATED", out_pub)
        self.assertIn("PR_STATE=DRAFT", out_pub)
        self.assertIn("PR_NUMBER=100", out_pub)

        prs = json.loads(self.gh_state.read_text(encoding="utf-8"))
        self.assertEqual(len(prs), 1)
        self.assertTrue(prs[0]["isDraft"])
        self.assertIn("`CreateLocation`", prs[0]["body"])
        self.assertNotIn("# Title:", prs[0]["body"])

        pr_file.write_text("# Title: PROJ-102: Updated title\n\nUpdated body\n", encoding="utf-8")
        rc_upd, out_upd = self._run_ship(
            [
                "publish",
                "--repo",
                str(self.checkout),
                "--pr-file",
                str(pr_file),
                "--update-body",
                "--ready",
                "--gh-bin",
                str(self.fake_gh),
            ]
        )
        self.assertEqual(rc_upd, 0)
        self.assertIn("PR_STATE=OPEN", out_upd)
        prs_after = json.loads(self.gh_state.read_text(encoding="utf-8"))
        self.assertEqual(prs_after[0]["title"], "PROJ-102: Updated title")
        self.assertFalse(prs_after[0]["isDraft"])

    def test_sync_base_merges_upstream_main_cleanly(self) -> None:
        (self.checkout / "feature.txt").write_text("feat\n", encoding="utf-8")
        git(self.checkout, "add", "feature.txt")
        git(self.checkout, "commit", "-qm", "feat")

        other = self.tmp / "other"
        git(self.tmp, "clone", "-q", str(self.origin), str(other))
        (other / "upstream.txt").write_text("upstream\n", encoding="utf-8")
        git(other, "add", "upstream.txt")
        git(other, "commit", "-qm", "upstream")
        git(other, "push", "-q", "origin", "main")

        rc, out = self._run_ship(["sync-base", "--repo", str(self.checkout), "--push"])
        self.assertEqual(rc, 0)
        self.assertIn("STATUS=OK", out)
        self.assertIn("MERGED=origin/main", out)
        self.assertTrue((self.checkout / "upstream.txt").is_file())

    def test_plugin_installs_and_mutually_excludes_sibling_pr_variant(self) -> None:
        from builder import setup

        temp_root = self.tmp / "workbench"
        temp_root.mkdir()
        rc = setup.main(
            ["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "git-commit", "github-pr"],
            root=temp_root,
        )
        self.assertEqual(rc, 0)
        self.assertTrue((temp_root / ".agents/skills/github-pr/SKILL.md").is_file())
        self.assertTrue((temp_root / ".agents/skills/github-pr/templates/pr.md").is_file())
        self.assertTrue((temp_root / ".agents/skills/github-pr/scripts/ship_github.py").is_file())

        skill_md = (temp_root / ".agents/skills/github-pr/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("```mermaid", skill_md)
        self.assertIn("**Draft file:**", skill_md)
        self.assertIn("Two separate confirmations", skill_md)
        self.assertNotIn("{{", skill_md)

        # When company-specific variant is present locally, verify mutual exclusion
        variant_dir = next(
            (p for p in (ROOT / "catalog/ship").iterdir() if p.is_dir() and p.name.endswith("-github-pr") and p.name != "github-pr"),
            None,
        )
        if variant_dir is not None:
            rc_conflict = setup.main(
                ["--catalog", str(ROOT / "catalog"), "--skip-checks", "set", f"ship=github-pr,{variant_dir.name}"],
                root=temp_root,
            )
            self.assertEqual(rc_conflict, 1)


if __name__ == "__main__":
    unittest.main()
