from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "builder"))

import setup  # noqa: E402


class SetupBuilderTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.catalog = self.root / "catalog"

        # Composable plugin + two mutually exclusive plugins on workspace shelf
        self._write_plugin(
            "workspace",
            "demo-repo-catalog",
            {
                "id": "demo-repo-catalog",
                "shelf": "workspace",
                "name": "Demo Repo Catalog",
                "version": "0.1.0",
                "kind": "skill",
                "summary": "Track known repos in repos.md.",
                "when_to_use": "Use to select and record repositories.",
            },
            "SKILL.md",
            "# Demo Repo Catalog\n\nMaintain repos.md.\n",
        )
        self._write_plugin(
            "workspace",
            "demo-clone",
            {
                "id": "demo-clone",
                "shelf": "workspace",
                "name": "Demo Clone",
                "version": "0.1.0",
                "kind": "skill",
                "slot": "checkout",
                "summary": "Clone repos.",
                "when_to_use": "Use for cloning.",
            },
            "SKILL.md",
            "# Demo Clone\n\nClone from `{{REPOS_ROOT}}` into `{{WORKSPACES_ROOT}}` (context in `{{TASKS_DIR}}`).\n",
            extras={"scripts/helper.py": "print('ok')\n"},
        )
        self._write_plugin(
            "workspace",
            "demo-worktree",
            {
                "id": "demo-worktree",
                "shelf": "workspace",
                "name": "Demo Worktree",
                "version": "0.1.0",
                "kind": "skill",
                "slot": "checkout",
                "summary": "Worktree repos.",
                "when_to_use": "Use for worktrees.",
            },
            "SKILL.md",
            "# Demo Worktree\n\nAdd git worktree.\n",
        )

        # Subagent plugin on evaluate shelf with support file
        self._write_plugin(
            "evaluate",
            "demo-gate",
            {
                "id": "demo-gate",
                "shelf": "evaluate",
                "name": "Demo Gate",
                "version": "0.1.0",
                "kind": "subagent",
                "allow_edit": False,
                "allow_shell": True,
                "allowed_commands": ["git *", ".venv/bin/python *"],
                "summary": "Check readiness.",
                "when_to_use": "Delegate before PR.",
            },
            "agent.md",
            "Run `.venv/bin/python {{SUPPORT_DIR}}/check.py` and inspect `git diff`.\n",
            extras={"check.py": "print('gate')\n"},
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_plugin(
        self,
        shelf: str,
        plugin_id: str,
        meta: dict,
        entry_name: str,
        entry_body: str,
        extras: dict[str, str] | None = None,
    ) -> Path:
        pdir = self.catalog / shelf / plugin_id
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "plugin.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        (pdir / entry_name).write_text(entry_body, encoding="utf-8")
        for rel, content in (extras or {}).items():
            target = pdir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return pdir

    def test_install_skill_and_subagent_across_all_clients(self) -> None:
        rc = setup.main(["add", "demo-clone", "demo-gate"], root=self.root)
        self.assertEqual(rc, 0)

        skill_md = self.root / ".agents/skills/demo-clone/SKILL.md"
        skill_script = self.root / ".agents/skills/demo-clone/scripts/helper.py"
        claude_link = self.root / ".claude/skills/demo-clone"
        self.assertTrue(skill_md.is_file())
        self.assertTrue(skill_script.is_file())
        self.assertTrue(claude_link.is_symlink())
        self.assertEqual((claude_link / "SKILL.md").read_text(encoding="utf-8"), skill_md.read_text(encoding="utf-8"))

        opencode_agent = (self.root / ".opencode/agents/demo-gate.md").read_text(encoding="utf-8")
        claude_agent = (self.root / ".claude/agents/demo-gate.md").read_text(encoding="utf-8")
        codex_agent = (self.root / ".codex/agents/demo-gate.toml").read_text(encoding="utf-8")
        self.assertIn("mode: subagent", opencode_agent)
        self.assertIn(".venv/bin/python *", opencode_agent)
        self.assertIn("tools: Read, Grep, Glob, Bash", claude_agent)
        self.assertIn('name = "demo-gate"', codex_agent)
        self.assertTrue((self.root / ".devrig/support/demo-gate/check.py").is_file())

        agents_md = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Starting & Routing Conversations", agents_md)
        self.assertIn("Workbench Phases & Active Tools", agents_md)
        self.assertIn("skill `demo-clone`", agents_md)
        self.assertIn("subagent `demo-gate`", agents_md)
        self.assertNotIn("{{SHELF_", agents_md)

    def test_combine_multiple_plugins_and_replace_only_conflicts(self) -> None:
        # Install two composable plugins on workspace + one on evaluate
        rc = setup.main(["set", "workspace=demo-repo-catalog,demo-clone", "evaluate=demo-gate"], root=self.root)
        self.assertEqual(rc, 0)

        agents_md = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("     - skill `demo-repo-catalog`", agents_md)
        self.assertIn("     - skill `demo-clone`", agents_md)

        # Reject explicitly setting two mutually exclusive plugins together
        rc_bad = setup.main(["set", "workspace=demo-clone,demo-worktree"], root=self.root)
        self.assertEqual(rc_bad, 1)

        # Adding demo-worktree replaces conflicting demo-clone while keeping demo-repo-catalog and demo-gate
        rc_swap = setup.main(["add", "demo-worktree"], root=self.root)
        self.assertEqual(rc_swap, 0)
        self.assertFalse((self.root / ".agents/skills/demo-clone").exists())
        self.assertTrue((self.root / ".agents/skills/demo-repo-catalog/SKILL.md").is_file())
        self.assertTrue((self.root / ".agents/skills/demo-worktree/SKILL.md").is_file())
        self.assertTrue((self.root / ".opencode/agents/demo-gate.md").is_file())

        # Remove just one plugin by id, leaving the other on the same shelf
        setup.main(["remove", "demo-repo-catalog"], root=self.root)
        self.assertFalse((self.root / ".agents/skills/demo-repo-catalog").exists())
        self.assertTrue((self.root / ".agents/skills/demo-worktree/SKILL.md").is_file())

    def test_detect_and_apply_catalog_updates_requires_strict_version_bump(self) -> None:
        setup.main(["add", "demo-worktree"], root=self.root)
        manifest_before = setup.load_manifest(self.root)
        hash_before = manifest_before["shelves"]["workspace"][0]["hash"]

        # Modify SKILL.md WITHOUT bumping version in plugin.json -> blocked!
        (self.catalog / "workspace/demo-worktree/SKILL.md").write_text(
            "# Demo Worktree\n\nUpdated instructions!\n", encoding="utf-8"
        )

        rows = setup.inspect_status(
            setup.load_manifest(self.root),
            setup.discover_catalog(self.catalog),
        )
        self.assertTrue(rows[0][2].startswith("version-bump-required"))
        self.assertEqual(setup.main(["update"], root=self.root), 1)

        # Bump SemVer from 0.1.0 -> 0.1.1 -> update succeeds!
        meta_path = self.catalog / "workspace/demo-worktree/plugin.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["version"] = "0.1.1"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        rows = setup.inspect_status(
            setup.load_manifest(self.root),
            setup.discover_catalog(self.catalog),
        )
        self.assertTrue(rows[0][2].startswith("outdated -> v0.1.1"))
        self.assertEqual(setup.main(["update"], root=self.root), 0)

        manifest_after = setup.load_manifest(self.root)
        self.assertNotEqual(hash_before, manifest_after["shelves"]["workspace"][0]["hash"])
        self.assertEqual(manifest_after["shelves"]["workspace"][0]["version"], "0.1.1")
        installed_text = (self.root / ".agents/skills/demo-worktree/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Updated instructions!", installed_text)

    def test_requirement_checks_block_missing_tools_and_doctor_verifies(self) -> None:
        marker_file = self.root / "tool-ready.flag"
        self._write_plugin(
            "intake",
            "demo-authed",
            {
                "id": "demo-authed",
                "shelf": "intake",
                "name": "Demo Authed",
                "version": "0.1.0",
                "kind": "skill",
                "summary": "Needs external auth.",
                "when_to_use": "Use when authed.",
                "requirements": [
                    {
                        "name": "External CLI logged in",
                        "check": f'test -f "{marker_file}"',
                        "help": "Run external-cli auth login",
                    }
                ],
            },
            "SKILL.md",
            "# Demo Authed\n",
        )

        # Blocked when check fails
        self.assertEqual(setup.main(["add", "demo-authed"], root=self.root), 1)
        self.assertFalse((self.root / ".agents/skills/demo-authed").exists())

        # --skip-checks allows offline installation, while doctor catches the missing requirement
        self.assertEqual(setup.main(["--skip-checks", "add", "demo-authed"], root=self.root), 0)
        self.assertEqual(setup.main(["doctor"], root=self.root), 1)

        # Satisfy requirement -> doctor passes
        marker_file.write_text("ok\n", encoding="utf-8")
        self.assertEqual(setup.main(["doctor"], root=self.root), 0)

    def test_zero_plugin_default_mode_generates_complete_agents_md(self) -> None:
        rc = setup.main(["init"], root=self.root)
        self.assertEqual(rc, 0)
        self.assertTrue((self.root / "AGENTS.md").is_file())
        self.assertTrue((self.root / "rig.json").is_file())

        agents_md = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        for shelf, _ in setup.DEFAULT_SHELVES:
            self.assertIn(f"(`{shelf}`)", agents_md)
        self.assertEqual(agents_md.count(setup.DEFAULT_MODE_TEXT), len(setup.DEFAULT_SHELVES))

        setup.main(["add", "demo-clone"], root=self.root)
        setup.main(["remove", "workspace"], root=self.root)
        self.assertTrue((self.root / "AGENTS.md").is_file())
        self.assertEqual(
            (self.root / "AGENTS.md").read_text(encoding="utf-8").count(setup.DEFAULT_MODE_TEXT),
            len(setup.DEFAULT_SHELVES),
        )

    def test_custom_paths_propagate_to_agents_md_and_installed_plugins(self) -> None:
        setup.main(["add", "demo-clone"], root=self.root)
        ext_context = self.root.parent / "external-context"
        ext_repos = self.root.parent / "my-repos"
        rc = setup.main(
            [
                "paths",
                "--repos-root",
                str(ext_repos),
                "--context-root",
                str(ext_context),
                "--workspaces-root",
                "./work",
            ],
            root=self.root,
        )
        self.assertEqual(rc, 0)

        agents_md = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(ext_repos.resolve().as_posix(), agents_md)
        self.assertIn(f"{ext_context.resolve().as_posix()}/tasks/", agents_md)
        self.assertIn("`work`", agents_md)
        self.assertNotIn("{{TASKS_DIR}}", agents_md)

        skill_md = (self.root / ".agents/skills/demo-clone/SKILL.md").read_text(encoding="utf-8")
        self.assertIn(ext_repos.resolve().as_posix(), skill_md)
        self.assertIn(f"{ext_context.resolve().as_posix()}/tasks", skill_md)
        self.assertIn("`work`", skill_md)

    def test_clean_removes_all_generated_files_and_empty_dirs(self) -> None:
        setup.main(["add", "demo-clone", "demo-gate"], root=self.root)
        setup.main(["clean"], root=self.root)

        for name in ("AGENTS.md", "rig.json", ".agents", ".claude", ".opencode", ".codex", ".devrig"):
            self.assertFalse((self.root / name).exists(), f"{name} should be removed")

    def test_base_agents_template_never_hardcodes_any_catalog_plugin_id(self) -> None:
        real_root = Path(__file__).resolve().parents[1]
        template_text = (real_root / "builder/templates/AGENTS.md").read_text(encoding="utf-8")
        catalog = setup.discover_catalog(real_root / "catalog")
        all_ids = {plugin_id for shelf_plugins in catalog.values() for plugin_id in shelf_plugins}
        for plugin_id in all_ids:
            self.assertNotIn(
                plugin_id,
                template_text,
                f"builder/templates/AGENTS.md must not hardcode catalog plugin id {plugin_id!r}",
            )

        # Also enforce zero cross-plugin ID references across every plugin directory in catalog/
        import re
        for shelf_plugins in catalog.values():
            for plugin in shelf_plugins.values():
                other_ids = all_ids - {plugin.id}
                for fpath in plugin.directory.rglob("*"):
                    if not fpath.is_file() or "__pycache__" in fpath.parts or fpath.name.endswith(".pyc"):
                        continue
                    content = fpath.read_text(encoding="utf-8")
                    for other_id in other_ids:
                        pattern = re.compile(rf"(?<![a-z0-9-]){re.escape(other_id)}(?![a-z0-9-])")
                        self.assertIsNone(
                            pattern.search(content),
                            f"{fpath} must not reference sibling plugin id {other_id!r} (use 'slot' or shared file contracts)",
                        )

    def test_builder_plugin_studio_guides_cover_all_placeholders(self) -> None:
        real_root = Path(__file__).resolve().parents[1]
        studio_agents = real_root / "builder/AGENTS.md"
        spec_guide = real_root / "builder/guides/plugin-spec.md"
        principles_guide = real_root / "builder/guides/design-principles.md"

        self.assertTrue(studio_agents.is_file())
        self.assertTrue(spec_guide.is_file())
        self.assertTrue(principles_guide.is_file())

        spec_text = spec_guide.read_text(encoding="utf-8")
        for placeholder in setup.path_placeholders(self.root, setup.load_manifest(self.root)):
            self.assertIn(placeholder, spec_text, f"{placeholder} missing from builder/guides/plugin-spec.md")
        self.assertIn("{{SKILL_DIR}}", spec_text)
        self.assertIn("{{SUPPORT_DIR}}", spec_text)

    def test_extra_catalog_overlays_plugins_and_persists_in_manifest(self) -> None:
        setup.main(["add", "demo-worktree"], root=self.root)

        with tempfile.TemporaryDirectory() as extra_tmp:
            extra_cat = Path(extra_tmp) / "team-plugins"
            plugin_dir = extra_cat / "workspace" / "team-worktree"
            plugin_dir.mkdir(parents=True)
            (plugin_dir / "plugin.json").write_text(
                json.dumps(
                    {
                        "id": "team-worktree",
                        "shelf": "workspace",
                        "name": "Team Worktree",
                        "version": "0.1.0",
                        "kind": "skill",
                        "slot": "checkout",
                        "summary": "Team checkout variant.",
                        "when_to_use": "Use for team checkouts.",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            (plugin_dir / "SKILL.md").write_text("# Team Worktree v1\n", encoding="utf-8")

            # Installing from --extra-catalog replaces demo-worktree via shared 'checkout' slot and persists extra_catalogs
            rc = setup.main(["--extra-catalog", str(extra_cat), "add", "team-worktree"], root=self.root)
            self.assertEqual(rc, 0)
            self.assertFalse((self.root / ".agents/skills/demo-worktree").exists())
            self.assertTrue((self.root / ".agents/skills/team-worktree/SKILL.md").is_file())

            manifest = setup.load_manifest(self.root)
            self.assertEqual(manifest["extra_catalogs"], [str(extra_cat.resolve())])

            # Subsequent update WITHOUT --extra-catalog remembers extra_catalogs from rig.json
            (plugin_dir / "SKILL.md").write_text("# Team Worktree v2\n", encoding="utf-8")
            meta = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            meta["version"] = "0.1.1"
            (plugin_dir / "plugin.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

            self.assertEqual(setup.main(["update"], root=self.root), 0)
            self.assertIn(
                "Team Worktree v2",
                (self.root / ".agents/skills/team-worktree/SKILL.md").read_text(encoding="utf-8"),
            )

            # --clear-extra-catalogs removes the persisted extra_catalogs entry
            self.assertEqual(setup.main(["--clear-extra-catalogs", "status"], root=self.root), 0)
            self.assertEqual(setup.load_manifest(self.root)["extra_catalogs"], [])

    def test_init_pack_wizard_uses_sibling_folder_and_can_skip_git(self) -> None:
        root = self.root / "devrig"
        root.mkdir()
        pack_dir = self.root / "my-team-plugins"

        with patch("builtins.input", side_effect=["my-team-plugins", "", ""]) as prompt:
            self.assertEqual(setup.main(["init-pack"], root=root), 0)

        self.assertIn(str(pack_dir.resolve()), prompt.call_args_list[1].args[0])
        self.assertIn("local Git", prompt.call_args_list[2].args[0])
        self.assertTrue((pack_dir / "AGENTS.md").is_file())
        self.assertFalse((pack_dir / ".git").exists())
        self.assertFalse((root / "AGENTS.md").exists())
        readme = (pack_dir / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/esurovtsev/devrig", readme)
        self.assertIn("https://esurovtsev.github.io/devrig/", readme)
        self.assertIn("./setup --extra-catalog", readme)
        self.assertEqual(setup.load_manifest(root)["extra_catalogs"], [str(pack_dir.resolve())])

        # A saved pack must not skip the first setup wizard.
        with patch("builtins.input", side_effect=["", "", ""]) as prompt:
            self.assertEqual(setup.main([], root=root), 0)
        self.assertIn("Path [", prompt.call_args_list[0].args[0])
        self.assertTrue((root / "AGENTS.md").is_file())
        self.assertEqual(setup.load_manifest(root)["extra_catalogs"], [str(pack_dir.resolve())])

    def test_init_pack_wizard_uses_custom_path_and_initializes_git_on_request(self) -> None:
        self.assertEqual(setup.main(["init"], root=self.root), 0)
        with tempfile.TemporaryDirectory() as extra_tmp:
            pack_dir = Path(extra_tmp) / "Team Plugins"
            with patch("builtins.input", side_effect=["example-pack", str(pack_dir), "yes"]):
                self.assertEqual(setup.main(["init-pack"], root=self.root), 0)
            self.assertTrue((pack_dir / ".git").is_dir())
            self.assertEqual(setup.load_manifest(self.root)["extra_catalogs"], [str(pack_dir.resolve())])
            self.assertEqual(
                subprocess.check_output(["git", "remote"], cwd=pack_dir, text=True).strip(), ""
            )

    def test_init_pack_refuses_any_folder_inside_devrig(self) -> None:
        self.assertEqual(setup.main(["init-pack", "catalog/pack"], root=self.root), 1)
        self.assertFalse((self.root / "catalog" / "pack").exists())

    def test_init_pack_scaffolds_git_repo_runs_pack_tests_and_preserves_readme(self) -> None:
        setup.main(["init"], root=self.root)

        with tempfile.TemporaryDirectory() as extra_tmp:
            pack_dir = Path(extra_tmp) / "acme-plugins"
            rc = setup.main(["init-pack", str(pack_dir)], root=self.root)
            self.assertEqual(rc, 0)

            self.assertTrue((pack_dir / ".git").is_dir())
            self.assertTrue((pack_dir / ".gitignore").is_file())
            self.assertTrue((pack_dir / "AGENTS.md").is_file())
            self.assertTrue((pack_dir / "guides/plugin-spec.md").is_file())
            self.assertTrue((pack_dir / "guides/design-principles.md").is_file())
            self.assertTrue((pack_dir / "tests/test_pack.py").is_file())
            self.assertIn("acme-plugins", (pack_dir / "README.md").read_text(encoding="utf-8"))

            # Registered in rig.json and guides/tests are NOT mistaken for custom shelves
            self.assertEqual(setup.load_manifest(self.root)["extra_catalogs"], [str(pack_dir.resolve())])
            shelf_names = [s for s, _ in setup.ordered_shelves([self.catalog, pack_dir])]
            self.assertNotIn("guides", shelf_names)
            self.assertNotIn("tests", shelf_names)

            # Add a plugin inside the pack and run the pack's own test suite
            pdir = pack_dir / "ship" / "acme-pr"
            pdir.mkdir(parents=True)
            (pdir / "plugin.json").write_text(
                json.dumps(
                    {
                        "id": "acme-pr",
                        "shelf": "ship",
                        "name": "Acme PR",
                        "version": "0.1.0",
                        "kind": "skill",
                        "slot": "pull-request",
                        "summary": "Create Acme PRs.",
                        "when_to_use": "Use for Acme pull requests.",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            (pdir / "SKILL.md").write_text("# Acme PR\n\nSave draft in `{{TASKS_DIR}}/<slug>/pr.md`.\n", encoding="utf-8")

            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "DEVRIG_ROOT": str(ROOT)}
            res = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                cwd=pack_dir,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

            # Re-running init-pack refreshes guides/AGENTS.md without overwriting user README.md or plugins
            (pack_dir / "README.md").write_text("# Custom Team Readme\n", encoding="utf-8")
            (pack_dir / "guides/plugin-spec.md").write_text("stale\n", encoding="utf-8")
            self.assertEqual(setup.main(["init-pack", str(pack_dir)], root=self.root), 0)
            self.assertEqual((pack_dir / "README.md").read_text(encoding="utf-8"), "# Custom Team Readme\n")
            self.assertNotEqual((pack_dir / "guides/plugin-spec.md").read_text(encoding="utf-8"), "stale\n")
            self.assertTrue((pdir / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
