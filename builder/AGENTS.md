# devrig Plugin & Workbench Studio

**Active Mode Override:** You are running inside `builder/` to **design, create, or maintain `devrig` plugins and core builder logic** (`../catalog/`, `../builder/`, `../tests/`). Ignore any parent workbench instructions about routing external application tickets or scanning `../tasks/` and `../reviews/` unless the developer explicitly asks to inspect a sample artifact.

## Orientation (Read First)

1. Read [`../README.md`](../README.md) for the big picture of the 9-shelf workbench and multi-client compilation (OpenCode, Claude Code, Codex).
2. Consult the focused guides in [`./guides/`](./guides/) depending on your task:
   - [`./guides/plugin-spec.md`](./guides/plugin-spec.md) — exact `plugin.json` schema, `skill` vs `subagent` layout, exclusive `slot` roles, `requirements` checks, path placeholders, and SemVer update rules. **Read whenever creating or editing a plugin.**
   - [`./guides/design-principles.md`](./guides/design-principles.md) — zero inter-plugin coupling, shared Markdown file contracts, human confirmation gates, low-cognitive-load B1 English, deterministic Python helpers, and hermetic test patterns. **Read whenever designing plugin behavior or writing prompts/scripts.**

---

## Core Invariants (Non-Negotiable)

- **Zero cross-plugin ID coupling:** A plugin in `../catalog/<shelf>/<id>/` (and `templates/AGENTS.md`) must **never** mention or import another catalog plugin's ID. Use `"slot"` for mutually exclusive alternatives (e.g. `"slot": "pull-request"` or `"slot": "checkout"`) and plain Markdown entry points (`tasks/<slug>/README.md`, `topics/<topic>/README.md`, `reviews/<slug>/README.md`, `repos.md`) for shared state.
- **Graceful degradation:** Every plugin must work even if other shelves are in `Default` (0-plugin) mode or earlier artifacts were skipped.
- **Strict SemVer (`X.Y.Z`) on every edit:** Whenever any file inside an existing `../catalog/<shelf>/<id>/` directory changes, **bump `"version"` in its `plugin.json`** (patch for prompt/bug tweaks, minor for new capabilities). Without a strictly higher version, `../setup update` refuses to install the change.
- **Plain B1-level English & zero company leaks:** Write all prompts, templates, scripts, docs, and unit tests in short, scannable B1 English (`Today -> Change`, `Case -> Result`, zero Cyrillic). Keep core and universal plugins free of company-specific domains or repo names (isolate company-specific workflows in dedicated `<prefix>-*` plugins that share a `slot`).
- **Multi-client parity:** Never rely on vendor-only runtime plugins or proprietary slash commands. Everything compiles through `setup.py` into standard `AGENTS.md`, `.agents/skills/` (+ `.claude/skills/` symlinks), and `.opencode/agents/` + `.claude/agents/` + `.codex/agents/`.

---

## Standard Plugin Authoring Workflow

1. **Align on design before coding:**
   - Clarify the target shelf (`intake`, `workspace`, `editor`, `plan`, `implement`, `verify`, `evaluate`, `ship`, `review`, or a custom shelf), `kind` (`skill` vs isolated `subagent`), whether it occupies an exclusive `slot`, external CLI `requirements`, confirmation gates, and whether noisy/mechanical work belongs in a Python helper script.
   - Inspect 1-2 existing plugins on nearby shelves in `../catalog/` so structure and tone stay consistent.
2. **Implement in small, clean files under `../catalog/<shelf>/<plugin-id>/`:**
   - `plugin.json` + `SKILL.md` (for `"kind": "skill"`) or `agent.md` (for `"kind": "subagent"`), plus optional `scripts/*.py` and `templates/*.md`.
   - Use path placeholders (`{{TASKS_DIR}}`, `{{SKILL_DIR}}`, etc. — see `guides/plugin-spec.md`) instead of hardcoded relative paths.
3. **Write hermetic unit tests in `../tests/test_<plugin_id>.py`:**
   - Test both `./setup --skip-checks add <plugin-id>` installation (verifying zero unreplaced `{{...}}` placeholders) and any Python helper scripts using `tempfile.TemporaryDirectory()`, local Git repos, and fake CLI binaries (zero real network calls).
4. **Verify & apply:**
   - Run the full test suite from the repo root:
     ```bash
     PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -m unittest discover -s ../tests -v
     ```
   - Check status and apply updates when requested:
     ```bash
     ../setup status
     ../setup update          # or: ../setup add <plugin-id>
     ../setup doctor
     ```
