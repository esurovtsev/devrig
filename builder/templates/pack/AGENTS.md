# devrig Plugin Pack Studio

You are working inside a standalone **`devrig` plugin pack** repository. Plugins in this repository are overlaid onto a `devrig` workbench with `./setup --extra-catalog <path-to-this-pack>`.

## Orientation (Read First)

Read both guides in [`./guides/`](./guides/) before designing or editing plugins:
1. [`./guides/plugin-spec.md`](./guides/plugin-spec.md) — `plugin.json` schema, `skill` vs `subagent` files, exclusive `slot` roles, CLI `requirements` checks, path placeholders, and SemVer rules.
2. [`./guides/design-principles.md`](./guides/design-principles.md) — shared Markdown building blocks, human confirmation gates, low-cognitive-load B1 English, deterministic Python scripts, and hermetic tests.

---

## Pack Layout & Rules

- **Root shelf folders (no `catalog/` wrapper):** Place plugins directly under `<shelf>/<plugin-id>/` at the root of this repository:
  ```text
  <shelf>/<plugin-id>/
  ├── plugin.json
  ├── SKILL.md          # when "kind": "skill" (or agent.md when "kind": "subagent")
  ├── scripts/          # optional Python 3 stdlib helpers
  └── templates/        # optional Markdown templates
  ```
  Standard shelves: `intake`, `workspace`, `editor`, `plan`, `implement`, `verify`, `evaluate`, `ship`, `review` (or a custom shelf folder if needed).
- **Zero cross-plugin ID coupling:** Never mention another plugin's ID inside prompts, templates, or scripts. To replace a default `devrig` plugin (such as `"pull-request"` or `"checkout"`), declare the same `"slot"` in `plugin.json`.
- **Strict SemVer (`X.Y.Z`) bump on every edit:** Whenever any file inside an existing `<shelf>/<plugin-id>/` folder changes, increase `"version"` in `plugin.json` so `./setup update` accepts the change.
- **Plain B1-level English:** Keep prompts, templates, docs, and tests in clear, short B1 English (`Today -> Change`, `Case -> Result`). Team- or company-specific URLs, templates, and CLI conventions belong here when this pack is private to your organization.

---

## Authoring Workflow

1. **Align on design first:** Confirm the shelf, `kind` (`skill` vs `subagent`), optional `slot`, external CLI `requirements`, human confirmation gates, and any deterministic helper scripts before writing files.
2. **Create or update `<shelf>/<plugin-id>/`:** Use `{{TASKS_DIR}}`, `{{WORKSPACES_ROOT}}`, `{{SKILL_DIR}}`, and other placeholders from `guides/plugin-spec.md` instead of hardcoded paths.
3. **Add hermetic tests in `tests/`:** Keep `tests/test_pack.py` green and add `tests/test_<plugin_id>.py` for any Python helper scripts using `tempfile.TemporaryDirectory()` and fake CLI binaries (zero real network calls).
4. **Verify:**
   ```bash
   PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
   ```
   To install or update inside a neighboring `devrig` checkout:
   ```bash
   ../devrig/setup --extra-catalog "$(pwd)" add <plugin-id>
   ../devrig/setup update
   ```
