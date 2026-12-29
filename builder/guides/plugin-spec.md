# Plugin Specification & Schema (`plugin.json`)

Every plugin lives in its own directory `catalog/<shelf>/<plugin-id>/` (where `<plugin-id>` matches `^[a-z0-9]+(?:-[a-z0-9]+)*$`).

## 1. Directory Layout

### Skill plugin (`"kind": "skill"`)
Runs inside the main conversation when loaded on demand:
```text
catalog/<shelf>/<plugin-id>/
├── plugin.json          # Metadata, slot, requirements, optional agents_note
├── SKILL.md             # Instructions loaded when the skill triggers
├── scripts/             # Optional deterministic Python helpers (run via .venv/bin/python)
└── templates/           # Optional Markdown templates
```
Compiled by `./setup` into `.agents/skills/<plugin-id>/` with a relative symlink at `.claude/skills/<plugin-id>`.

### Subagent plugin (`"kind": "subagent"`)
Runs in an isolated child context window with fresh attention and restricted tool permissions:
```text
catalog/<shelf>/<plugin-id>/
├── plugin.json          # Metadata, permissions, requirements, optional agents_note
├── agent.md             # System instructions for the isolated child agent
└── scripts/             # Optional support files (copied to .devrig/support/<plugin-id>/)
```
Compiled by `./setup` simultaneously into:
- `.opencode/agents/<plugin-id>.md` (with explicit `permissions` rules)
- `.claude/agents/<plugin-id>.md` (with `tools` allowlist)
- `.codex/agents/<plugin-id>.toml` (with `developer_instructions` and `[features]`)

---

## 2. `plugin.json` Fields

```json
{
  "id": "github-pr",
  "shelf": "ship",
  "name": "GitHub Pull Request",
  "version": "0.1.0",
  "kind": "skill",
  "slot": "pull-request",
  "summary": "One-sentence description shown in ./setup list and AGENTS.md.",
  "when_to_use": "One sentence telling the agent when to load or delegate to this plugin.",
  "agents_note": "Optional high-level rule injected into root AGENTS.md while this plugin is installed.",
  "requirements": [
    {
      "name": "GitHub CLI (gh) installed",
      "check": "command -v gh >/dev/null 2>&1",
      "help": "Install GitHub CLI (for example: brew install gh)"
    },
    {
      "name": "GitHub CLI authentication",
      "check": "gh auth status >/dev/null 2>&1",
      "help": "Authenticate GitHub CLI by running: gh auth login"
    }
  ]
}
```

### Field Reference

| Field | Required | Description |
|---|---|---|
| `id` | Yes | Lowercase `kebab-case`; **must** equal the plugin directory name. |
| `shelf` | Yes | Parent shelf name (`intake`, `workspace`, `editor`, `plan`, `implement`, `verify`, `evaluate`, `ship`, `review`, or custom). **Must** match the parent folder. |
| `name` | Yes | Human-readable title. |
| `version` | Yes | Strict SemVer `X.Y.Z` (e.g. `"0.1.0"`). Must be bumped whenever any file in the plugin directory changes. |
| `kind` | Yes | `"skill"` (requires `SKILL.md`) or `"subagent"` (requires `agent.md`). |
| `summary` | Yes | Concise 1-sentence capability summary. |
| `when_to_use` | Yes | Concise trigger sentence telling the agent when to invoke it. |
| `slot` | No | Optional lowercase `kebab-case` exclusive role name (such as `"checkout"` or `"pull-request"`). At most **one** plugin per `slot` can be installed at a time; `./setup add` automatically replaces the previous holder of that slot, and `./setup set` rejects enabling two plugins with the same slot together. Omit `slot` when multiple plugins on the shelf can work side by side (e.g. `maven-runner` + `gradle-runner` + `node-runner`). |
| `agents_note` | No | Short cross-cutting rule added to the top-level bullet list in `AGENTS.md` when installed. Keep it to 1-3 crisp sentences; put detailed step workflows inside `SKILL.md` / `agent.md` instead. Supports path placeholders. |
| `requirements` | No | List of `{ "name", "check", "help" }` objects. Each `check` runs inside the user's login shell (`$SHELL -lc`) during `add` / `set` / `update` and `./setup doctor`. Keep checks fast (<2s) and read-only. |
| `allow_edit` | Subagent | Boolean (default `false`). Controls file write/edit permission for subagents (`false` enforces strict read-only auditing). |
| `allow_shell` | Subagent | Boolean (default `false`, auto-enabled if `allowed_commands` is non-empty). |
| `allowed_commands` | Subagent | Optional list of allowed shell glob patterns in OpenCode (for example `["git *"]`). Note: tell the subagent in `agent.md` to invoke standalone commands starting directly with the allowed prefix rather than `for` loops or `ENV=x` prefixes. |

---

## 3. Path Placeholders

`builder/setup.py` substitutes these placeholders in `SKILL.md`, `agent.md`, and `agents_note` during installation (and re-renders them automatically when `./setup paths` changes):

| Placeholder | Resolves To (default layout) | Purpose |
|---|---|---|
| `{{REPOS_ROOT}}` | `<parent of devrig>` | Main local Git repositories on disk (read/fetch/worktree source; never edit task code directly here). |
| `{{CONTEXT_ROOT}}` | `.` | Root directory storing Markdown context (`tasks/`, `topics/`, `reviews/`, `repos.md`). |
| `{{WORKSPACES_ROOT}}` | `workspaces` | Root directory for per-task and per-review code checkouts (`workspaces/<slug>/<repo>/`). |
| `{{TASKS_DIR}}` | `tasks` | Per-task context folders (`{{TASKS_DIR}}/<slug>/README.md`). |
| `{{TOPICS_DIR}}` | `topics` | Shared cross-task domain topics (`{{TOPICS_DIR}}/<topic-slug>/README.md`). |
| `{{REVIEWS_DIR}}` | `reviews` | PR review notes & rounds (`{{REVIEWS_DIR}}/<slug>/README.md`). |
| `{{REPOS_CATALOG_FILE}}` | `repos.md` | Discovered repository catalog and build/test recipes. |
| `{{SKILL_DIR}}` | `.agents/skills/<id>` | Installed directory of a `skill` plugin (use to invoke `{{SKILL_DIR}}/scripts/...` or read `{{SKILL_DIR}}/templates/...`). |
| `{{SUPPORT_DIR}}` | `.devrig/support/<id>` | Installed support directory of a `subagent` plugin. |

**Rule:** Never leave unknown `{{...}}` placeholders in `SKILL.md` or `agent.md` (assert `self.assertNotIn("{{", installed_text)` in unit tests).

---

## 4. SemVer & Content Hash Discipline

`./setup` computes a deterministic `sha256` content hash over every file inside `catalog/<shelf>/<id>/` and stores both `version` and `hash` in `rig.json`.

- If you edit `SKILL.md`, `agent.md`, `plugin.json`, `templates/*`, or `scripts/*` of an installed plugin **without** increasing `"version"` in `plugin.json`:
  - `./setup status` reports `[version-bump-required: files changed, still vX.Y.Z]`.
    - `./setup update` / `add` / `set` refuses to overwrite the installed plugin until `"version"` is strictly higher (`new_semver > installed_semver`).

---

## 5. External / Team Plugin Packs (`init-pack` & `--extra-catalog`)

Private or company-specific plugins can live in a separate directory or repository outside `devrig` (keeping a `<shelf>/<plugin-id>/` layout at the pack root) and be overlaid without touching `devrig`'s working tree:

```bash
./setup init-pack ../my-team-plugins              # Scaffold a new Git repo with AGENTS.md, guides/, and tests/
./setup --extra-catalog ../my-team-plugins add x  # Attach an existing pack and install a plugin
```

`./setup` persists `extra_catalogs` in `rig.json`, so subsequent `./setup status`, `./setup update`, and `./setup doctor` commands automatically include them. Re-running `./setup init-pack <dir>` refreshes `AGENTS.md`, `guides/`, and `tests/test_pack.py` without overwriting your `README.md` or plugins. Pass `--clear-extra-catalogs` to detach extra packs.
