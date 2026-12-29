from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

PACK_ROOT = Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def discover_pack_plugins() -> list[tuple[str, str, Path, dict]]:
    plugins: list[tuple[str, str, Path, dict]] = []
    for shelf_dir in sorted(PACK_ROOT.iterdir()):
        if not shelf_dir.is_dir() or shelf_dir.name.startswith(".") or shelf_dir.name in {"guides", "tests", "__pycache__"}:
            continue
        for plugin_dir in sorted(shelf_dir.iterdir()):
            meta_file = plugin_dir / "plugin.json"
            if not plugin_dir.is_dir() or not meta_file.is_file():
                continue
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            plugins.append((shelf_dir.name, plugin_dir.name, plugin_dir, meta))
    return plugins


def load_devrig_setup():
    candidates = []
    if os.environ.get("DEVRIG_ROOT"):
        candidates.append(Path(os.environ["DEVRIG_ROOT"]) / "builder" / "setup.py")
    candidates.append(PACK_ROOT.parent / "devrig" / "builder" / "setup.py")
    for candidate in candidates:
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location("devrig_setup", candidate)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = mod
                spec.loader.exec_module(mod)
                return mod
    return None


class PluginPackTest(unittest.TestCase):
    def test_plugins_have_valid_metadata_and_zero_sibling_coupling(self) -> None:
        plugins = discover_pack_plugins()
        seen_ids: set[str] = set()
        for shelf, folder_name, plugin_dir, meta in plugins:
            for key in ("id", "shelf", "name", "version", "kind", "summary", "when_to_use"):
                self.assertTrue(str(meta.get(key, "")).strip(), f"{plugin_dir}: missing {key!r}")
            plugin_id = meta["id"]
            self.assertEqual(plugin_id, folder_name)
            self.assertEqual(meta["shelf"], shelf)
            self.assertRegex(plugin_id, ID_RE)
            self.assertRegex(meta["version"], SEMVER_RE)
            self.assertNotIn("conflicts_with", meta, f"{plugin_dir}: use 'slot' instead of 'conflicts_with'")
            if meta.get("slot"):
                self.assertRegex(meta["slot"], ID_RE)
            entry = "SKILL.md" if meta["kind"] == "skill" else "agent.md"
            self.assertIn(meta["kind"], {"skill", "subagent"})
            self.assertTrue((plugin_dir / entry).is_file(), f"{plugin_dir}: missing {entry}")
            self.assertNotIn(plugin_id, seen_ids, f"Duplicate plugin id {plugin_id!r}")
            seen_ids.add(plugin_id)

        for _, plugin_id, plugin_dir, _ in plugins:
            other_ids = seen_ids - {plugin_id}
            for fpath in plugin_dir.rglob("*"):
                if not fpath.is_file() or "__pycache__" in fpath.parts or fpath.name.endswith(".pyc"):
                    continue
                content = fpath.read_text(encoding="utf-8")
                for other_id in other_ids:
                    pattern = re.compile(rf"(?<![a-z0-9-]){re.escape(other_id)}(?![a-z0-9-])")
                    self.assertIsNone(
                        pattern.search(content),
                        f"{fpath} must not reference sibling plugin id {other_id!r}",
                    )

    def test_plugins_compile_cleanly_when_devrig_is_available(self) -> None:
        devrig_setup = load_devrig_setup()
        plugins = discover_pack_plugins()
        if devrig_setup is None or not plugins:
            return

        for _, plugin_id, _, meta in plugins:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_root = Path(tmp)
                empty_cat = tmp_root / "catalog"
                empty_cat.mkdir()
                rc = devrig_setup.main(
                    ["--catalog", str(empty_cat), "--extra-catalog", str(PACK_ROOT), "--skip-checks", "add", plugin_id],
                    root=tmp_root,
                )
                self.assertEqual(rc, 0, f"Failed to install {plugin_id}")
                target = (
                    tmp_root / ".agents" / "skills" / plugin_id / "SKILL.md"
                    if meta["kind"] == "skill"
                    else tmp_root / ".opencode" / "agents" / f"{plugin_id}.md"
                )
                self.assertTrue(target.is_file())
                self.assertNotIn("{{", target.read_text(encoding="utf-8"), f"Unreplaced placeholder in {plugin_id}")


if __name__ == "__main__":
    unittest.main()
