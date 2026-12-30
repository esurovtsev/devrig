#!/usr/bin/env python3
"""devrig workbench builder and plugin manager.

Installs selected plugins from a catalog into native configuration files that
work simultaneously in OpenCode (Desktop & CLI), Claude Code, and Codex:

- Root instructions: AGENTS.md
- Skills:            .agents/skills/<id>/ + symlink .claude/skills/<id>
- Subagents:         .opencode/agents/<id>.md, .claude/agents/<id>.md, .codex/agents/<id>.toml
- Subagent support:  .devrig/support/<id>/ (when a subagent ships scripts/templates)
- State manifest:    rig.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

BUILDER_DIR = Path(__file__).resolve().parent
ROOT = BUILDER_DIR.parent
AGENTS_TEMPLATE_PATH = BUILDER_DIR / "templates" / "AGENTS.md"
MANIFEST_NAME = "rig.json"
AGENTS_MD_NAME = "AGENTS.md"

DEFAULT_SHELVES: list[tuple[str, str]] = [
    ("intake", "Context & problem intake"),
    ("workspace", "Repository discovery & checkout setup"),
    ("editor", "Opening task or review repositories in an IDE/editor"),
    ("plan", "Code exploration & implementation planning"),
    ("implement", "Code implementation style & progress tracking"),
    ("verify", "Isolated build, lint, and test execution"),
    ("evaluate", "Independent pre-PR readiness check"),
    ("ship", "Commit, pull request, and cleanup"),
    ("review", "Pull request review workflow"),
]

PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)
IGNORED_NAMES = {"__pycache__", ".DS_Store"}

MANAGED_DIRS = [
    Path(".agents/skills"),
    Path(".agents"),
    Path(".claude/skills"),
    Path(".claude/agents"),
    Path(".claude"),
    Path(".opencode/agents"),
    Path(".opencode"),
    Path(".codex/agents"),
    Path(".codex"),
    Path(".devrig/support"),
    Path(".devrig"),
]


class SetupError(Exception):
    """User-facing setup error."""


@dataclass(frozen=True)
class Requirement:
    name: str
    check: str
    help: str


@dataclass(frozen=True)
class Plugin:
    id: str
    shelf: str
    name: str
    version: str
    kind: str  # "skill" | "subagent"
    summary: str
    when_to_use: str
    agents_note: str
    slot: str
    requirements: tuple[Requirement, ...]
    allow_shell: bool
    allow_edit: bool
    allowed_commands: tuple[str, ...]
    directory: Path
    content_hash: str


def parse_semver(version: str, context: str = "version") -> tuple[int, int, int]:
    match = SEMVER_RE.fullmatch(version.strip())
    if not match:
        raise SetupError(f"{context}: {version!r} must follow SemVer X.Y.Z (for example '0.1.0')")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


# ---------------------------------------------------------------------------
# Catalog discovery & validation
# ---------------------------------------------------------------------------

def compute_directory_hash(directory: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(
        path for path in directory.rglob("*")
        if path.is_file()
        and not any(part in IGNORED_NAMES for part in path.relative_to(directory).parts)
        and not path.name.endswith(".pyc")
    )
    for path in files:
        rel = path.relative_to(directory).as_posix()
        digest.update(rel.encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return f"sha256:{digest.hexdigest()[:16]}"


def load_plugin(directory: Path, expected_shelf: str) -> Plugin:
    meta_path = directory / "plugin.json"
    if not meta_path.is_file():
        raise SetupError(f"Missing plugin.json in {directory}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SetupError(f"Invalid JSON in {meta_path}: {exc}") from exc

    required = ("id", "shelf", "name", "version", "kind", "summary", "when_to_use")
    missing = [key for key in required if not str(meta.get(key, "")).strip()]
    if missing:
        raise SetupError(f"{meta_path}: missing required field(s): {', '.join(missing)}")

    plugin_id = str(meta["id"]).strip()
    shelf = str(meta["shelf"]).strip()
    kind = str(meta["kind"]).strip()
    version = str(meta["version"]).strip()
    parse_semver(version, f"{meta_path} version")

    if not PLUGIN_ID_RE.fullmatch(plugin_id):
        raise SetupError(f"{meta_path}: id {plugin_id!r} must be lowercase kebab-case")
    if plugin_id != directory.name:
        raise SetupError(f"{meta_path}: id {plugin_id!r} must match directory name {directory.name!r}")
    if shelf != expected_shelf:
        raise SetupError(f"{meta_path}: shelf {shelf!r} must match parent directory {expected_shelf!r}")
    if kind not in {"skill", "subagent"}:
        raise SetupError(f"{meta_path}: kind must be 'skill' or 'subagent', got {kind!r}")

    entry_file = "SKILL.md" if kind == "skill" else "agent.md"
    if not (directory / entry_file).is_file():
        raise SetupError(f"{directory}: {kind} plugin requires {entry_file}")

    if "conflicts_with" in meta:
        raise SetupError(f"{meta_path}: 'conflicts_with' is no longer supported; use 'slot' for exclusive roles")

    slot = str(meta.get("slot", "") or "").strip()
    if slot and not PLUGIN_ID_RE.fullmatch(slot):
        raise SetupError(f"{meta_path}: slot {slot!r} must be lowercase kebab-case")

    raw_reqs = meta.get("requirements") or []
    if not isinstance(raw_reqs, list):
        raise SetupError(f"{meta_path}: 'requirements' must be a list of objects")
    requirements: list[Requirement] = []
    for idx, req in enumerate(raw_reqs):
        if not isinstance(req, dict):
            raise SetupError(f"{meta_path}: requirements[{idx}] must be an object")
        r_name = str(req.get("name", "")).strip()
        r_check = str(req.get("check", "")).strip()
        r_help = str(req.get("help", "")).strip()
        if not r_name or not r_check or not r_help:
            raise SetupError(f"{meta_path}: requirements[{idx}] requires 'name', 'check', and 'help'")
        requirements.append(Requirement(name=r_name, check=r_check, help=r_help))

    allowed_commands = tuple(str(cmd) for cmd in meta.get("allowed_commands", []))
    allow_shell = bool(meta.get("allow_shell", False) or allowed_commands)
    allow_edit = bool(meta.get("allow_edit", False))

    return Plugin(
        id=plugin_id,
        shelf=shelf,
        name=str(meta["name"]).strip(),
        version=version,
        kind=kind,
        summary=str(meta["summary"]).strip(),
        when_to_use=str(meta["when_to_use"]).strip(),
        agents_note=str(meta.get("agents_note", "")).strip(),
        slot=slot,
        requirements=tuple(requirements),
        allow_shell=allow_shell,
        allow_edit=allow_edit,
        allowed_commands=allowed_commands,
        directory=directory,
        content_hash=compute_directory_hash(directory),
    )


def normalize_catalog_dirs(catalog_dirs: Path | Sequence[Path]) -> list[Path]:
    if isinstance(catalog_dirs, Path):
        return [catalog_dirs]
    return list(catalog_dirs)


def format_catalog_dirs(catalog_dirs: Path | Sequence[Path]) -> str:
    return ", ".join(str(d) for d in normalize_catalog_dirs(catalog_dirs))


def dir_contains_plugins(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    for child in directory.iterdir():
        if child.is_dir() and not child.name.startswith(".") and (child / "plugin.json").is_file():
            return True
    return False


def ordered_shelves(catalog_dirs: Path | Sequence[Path], extra_shelves: set[str] | None = None) -> list[tuple[str, str]]:
    known = dict(DEFAULT_SHELVES)
    order = [name for name, _ in DEFAULT_SHELVES]
    discovered: set[str] = set(extra_shelves or ())
    for catalog_dir in normalize_catalog_dirs(catalog_dirs):
        if catalog_dir.is_dir():
            for child in sorted(catalog_dir.iterdir()):
                if not child.is_dir() or child.name.startswith(".") or child.name in IGNORED_NAMES:
                    continue
                if child.name in known or dir_contains_plugins(child):
                    discovered.add(child.name)
    for shelf in sorted(discovered):
        if shelf not in known:
            known[shelf] = "Custom workflow shelf"
            order.append(shelf)
    return [(shelf, known[shelf]) for shelf in order if shelf in known]


def discover_catalog(catalog_dirs: Path | Sequence[Path]) -> dict[str, dict[str, Plugin]]:
    """Return {shelf: {plugin_id: Plugin}} across one or more catalog directories."""
    dirs = normalize_catalog_dirs(catalog_dirs)
    result: dict[str, dict[str, Plugin]] = {shelf: {} for shelf, _ in ordered_shelves(dirs)}

    seen_ids: dict[str, Path] = {}
    for catalog_dir in dirs:
        if not catalog_dir.is_dir():
            continue
        for shelf_dir in sorted(catalog_dir.iterdir()):
            if not shelf_dir.is_dir() or shelf_dir.name.startswith(".") or shelf_dir.name in IGNORED_NAMES:
                continue
            shelf = shelf_dir.name
            if shelf not in result and not dir_contains_plugins(shelf_dir):
                continue
            result.setdefault(shelf, {})
            for plugin_dir in sorted(shelf_dir.iterdir()):
                if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                    continue
                if not (plugin_dir / "plugin.json").exists():
                    continue
                plugin = load_plugin(plugin_dir, shelf)
                if plugin.id in seen_ids:
                    raise SetupError(
                        f"Duplicate plugin id {plugin.id!r} in {plugin_dir} and {seen_ids[plugin.id]}"
                    )
                seen_ids[plugin.id] = plugin_dir
                result[shelf][plugin.id] = plugin
    return result


# ---------------------------------------------------------------------------
# Manifest state (rig.json)
# ---------------------------------------------------------------------------

def manifest_path(root: Path) -> Path:
    return root / MANIFEST_NAME


def is_initialized(root: Path) -> bool:
    return manifest_path(root).is_file()


def default_paths(root: Path) -> dict[str, str]:
    resolved_root = root.resolve()
    return {
        "repos_root": str(resolved_root.parent),
        "context_root": str(resolved_root),
        "workspaces_root": str(resolved_root / "workspaces"),
    }


def normalize_path_value(root: Path, raw: str) -> str:
    expanded = Path(raw.strip()).expanduser()
    if not expanded.is_absolute():
        expanded = root / expanded
    return str(expanded.resolve())


def display_path(root: Path, target_str: str) -> str:
    resolved_root = root.resolve()
    target = Path(target_str)
    if target == resolved_root:
        return "."
    try:
        return target.relative_to(resolved_root).as_posix()
    except ValueError:
        return target.as_posix()


def path_placeholders(root: Path, manifest: dict) -> dict[str, str]:
    paths = {**default_paths(root), **(manifest.get("paths") or {})}
    context_root = Path(paths["context_root"])
    return {
        "{{REPOS_ROOT}}": display_path(root, paths["repos_root"]),
        "{{CONTEXT_ROOT}}": display_path(root, paths["context_root"]),
        "{{WORKSPACES_ROOT}}": display_path(root, paths["workspaces_root"]),
        "{{TASKS_DIR}}": display_path(root, str(context_root / "tasks")),
        "{{TOPICS_DIR}}": display_path(root, str(context_root / "topics")),
        "{{REVIEWS_DIR}}": display_path(root, str(context_root / "reviews")),
        "{{REPOS_CATALOG_FILE}}": display_path(root, str(context_root / "repos.md")),
    }


def apply_placeholders(text: str, root: Path, manifest: dict) -> str:
    for key, value in path_placeholders(root, manifest).items():
        text = text.replace(key, value)
    return text


def load_manifest(root: Path) -> dict:
    defaults = default_paths(root)
    path = manifest_path(root)
    if not path.is_file():
        return {"catalog": "catalog", "extra_catalogs": [], "paths": defaults, "shelves": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_paths = data.get("paths") or {}
    merged_paths = {
        key: normalize_path_value(root, str(raw_paths[key])) if raw_paths.get(key) else defaults[key]
        for key in ("repos_root", "context_root", "workspaces_root")
    }
    raw_extras = data.get("extra_catalogs") or []
    extra_catalogs = [str(item).strip() for item in raw_extras if str(item).strip()] if isinstance(raw_extras, list) else []
    raw_shelves = data.get("shelves") or {}
    normalized: dict[str, list[dict]] = {}
    for shelf, value in raw_shelves.items():
        if isinstance(value, dict):
            normalized[shelf] = [value]
        elif isinstance(value, list) and value:
            normalized[shelf] = list(value)
    return {
        "catalog": data.get("catalog") or "catalog",
        "extra_catalogs": extra_catalogs,
        "paths": merged_paths,
        "shelves": normalized,
    }


def save_manifest(root: Path, manifest: dict) -> None:
    manifest.setdefault("paths", default_paths(root))
    cleaned_shelves = {
        shelf: entries
        for shelf, entries in manifest.get("shelves", {}).items()
        if entries
    }
    out: dict = {"catalog": manifest.get("catalog") or "catalog"}
    extras = [str(x).strip() for x in (manifest.get("extra_catalogs") or []) if str(x).strip()]
    if extras:
        out["extra_catalogs"] = extras
    out["paths"] = manifest["paths"]
    out["shelves"] = cleaned_shelves
    manifest["shelves"] = cleaned_shelves
    path = manifest_path(root)
    path.write_text(json.dumps(out, indent=2, sort_keys=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Multi-client file compilation (OpenCode + Claude Code + Codex)
# ---------------------------------------------------------------------------

def strip_frontmatter(markdown: str) -> tuple[bool, str]:
    match = FRONTMATTER_RE.match(markdown)
    if not match:
        return False, markdown.strip()
    return True, markdown[match.end():].strip()


def yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def toml_basic_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def toml_multiline_string(value: str) -> str:
    # Escape backslashes and any triple-quote runs so TOML stays valid.
    escaped = value.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return f'"""\n{escaped}\n"""'


def copy_plugin_extras(source_dir: Path, target_dir: Path, skip_names: set[str]) -> list[Path]:
    copied: list[Path] = []
    for item in sorted(source_dir.rglob("*")):
        rel = item.relative_to(source_dir)
        if any(part in IGNORED_NAMES for part in rel.parts) or item.name.endswith(".pyc"):
            continue
        if len(rel.parts) == 1 and item.name in skip_names:
            continue
        dest = target_dir / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied.append(dest)
    return copied


def render_opencode_subagent(plugin: Plugin, body: str) -> str:
    rules = [
        ("subagent", "*", "deny"),
        ("edit", "*", "allow" if plugin.allow_edit else "deny"),
    ]
    if not plugin.allow_shell:
        rules.append(("shell", "*", "deny"))
    elif plugin.allowed_commands:
        rules.append(("shell", "*", "deny"))
        for pattern in plugin.allowed_commands:
            rules.append(("shell", pattern, "allow"))
    else:
        rules.append(("shell", "*", "allow"))

    lines = [
        "---",
        f"description: {yaml_quote(f'{plugin.summary} {plugin.when_to_use}')}",
        "mode: subagent",
        "permissions:",
    ]
    for action, resource, effect in rules:
        lines.extend([
            f"  - action: {action}",
            f"    resource: {yaml_quote(resource)}",
            f"    effect: {effect}",
        ])
    lines.extend(["---", "", body, ""])
    return "\n".join(lines)


def render_claude_subagent(plugin: Plugin, body: str) -> str:
    tools = ["Read", "Grep", "Glob"]
    if plugin.allow_edit:
        tools.extend(["Edit", "Write"])
    if plugin.allow_shell:
        tools.append("Bash")

    lines = [
        "---",
        f"name: {plugin.id}",
        f"description: {yaml_quote(f'{plugin.summary} {plugin.when_to_use}')}",
        f"tools: {', '.join(tools)}",
        "---",
        "",
        body,
        "",
    ]
    return "\n".join(lines)


def render_codex_subagent(plugin: Plugin, body: str) -> str:
    lines = [
        f"name = {toml_basic_string(plugin.id)}",
        f"description = {toml_basic_string(f'{plugin.summary} {plugin.when_to_use}')}",
        f"developer_instructions = {toml_multiline_string(body)}",
    ]
    if not plugin.allow_shell:
        lines.extend(["", "[features]", "shell_tool = false"])
    lines.append("")
    return "\n".join(lines)


def install_plugin_files(root: Path, plugin: Plugin, manifest: dict) -> list[str]:
    installed: list[str] = []

    if plugin.kind == "skill":
        skill_dir = root / ".agents" / "skills" / plugin.id
        if skill_dir.exists() or skill_dir.is_symlink():
            remove_path(root, skill_dir)
        skill_dir.mkdir(parents=True, exist_ok=True)

        raw = (plugin.directory / "SKILL.md").read_text(encoding="utf-8")
        raw = raw.replace("{{SKILL_DIR}}", f".agents/skills/{plugin.id}")
        raw = apply_placeholders(raw, root, manifest)
        has_fm, body = strip_frontmatter(raw)
        if has_fm:
            skill_text = raw if raw.endswith("\n") else raw + "\n"
        else:
            skill_text = (
                "---\n"
                f"name: {yaml_quote(plugin.name)}\n"
                f"description: {yaml_quote(f'{plugin.summary} {plugin.when_to_use}')}\n"
                "---\n\n"
                f"{body}\n"
            )
        (skill_dir / "SKILL.md").write_text(skill_text, encoding="utf-8")
        copy_plugin_extras(plugin.directory, skill_dir, skip_names={"plugin.json", "SKILL.md"})
        installed.append(skill_dir.relative_to(root).as_posix())

        claude_link = root / ".claude" / "skills" / plugin.id
        if claude_link.exists() or claude_link.is_symlink():
            remove_path(root, claude_link)
        claude_link.parent.mkdir(parents=True, exist_ok=True)
        rel_target = os.path.relpath(skill_dir, claude_link.parent)
        claude_link.symlink_to(rel_target)
        installed.append(claude_link.relative_to(root).as_posix())
        return installed

    # Subagent installation
    support_rel = f".devrig/support/{plugin.id}"
    support_dir = root / support_rel
    if support_dir.exists():
        remove_path(root, support_dir)
    extras = copy_plugin_extras(plugin.directory, support_dir, skip_names={"plugin.json", "agent.md"})
    if extras:
        installed.append(support_rel)

    raw_body = (plugin.directory / "agent.md").read_text(encoding="utf-8")
    _, body = strip_frontmatter(raw_body)
    body = body.replace("{{SUPPORT_DIR}}", support_rel)
    body = apply_placeholders(body, root, manifest)

    targets = [
        (root / ".opencode" / "agents" / f"{plugin.id}.md", render_opencode_subagent(plugin, body)),
        (root / ".claude" / "agents" / f"{plugin.id}.md", render_claude_subagent(plugin, body)),
        (root / ".codex" / "agents" / f"{plugin.id}.toml", render_codex_subagent(plugin, body)),
    ]
    for path, content in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        installed.append(path.relative_to(root).as_posix())

    return installed


def remove_path(root: Path, target: Path) -> None:
    resolved_root = root.resolve()
    # Check parent containment without resolving the final symlink target.
    parent = target.parent.resolve()
    if parent != resolved_root and resolved_root not in parent.parents:
        raise SetupError(f"Refusing to remove path outside workspace: {target}")
    if target.is_symlink() or target.is_file():
        target.unlink(missing_ok=True)
    elif target.is_dir():
        shutil.rmtree(target)


def uninstall_entry(root: Path, entry: dict) -> None:
    for rel in entry.get("installed_paths", []):
        remove_path(root, root / rel)
    prune_empty_managed_dirs(root)


def prune_empty_managed_dirs(root: Path) -> None:
    for rel in MANAGED_DIRS:
        directory = root / rel
        if directory.is_dir() and not directory.is_symlink():
            try:
                if not any(directory.iterdir()):
                    directory.rmdir()
            except OSError:
                pass


DEFAULT_MODE_TEXT = "Default (no plugin installed — handle naturally inline)"


def format_entry_line(entry: dict) -> str:
    invocation = (
        f"skill `{entry['id']}`"
        if entry["kind"] == "skill"
        else f"subagent `{entry['id']}` (isolated context)"
    )
    return f"{invocation} — {entry['summary']} {entry['when_to_use']}"


def format_shelf_mode(entries: list[dict] | None) -> str:
    if not entries:
        return DEFAULT_MODE_TEXT
    if len(entries) == 1:
        return format_entry_line(entries[0])
    return "\n" + "\n".join(f"     - {format_entry_line(entry)}" for entry in entries)


def write_agents_md(root: Path, manifest: dict, catalog_dirs: Path | Sequence[Path]) -> None:
    agents_file = root / AGENTS_MD_NAME
    shelves_state: dict[str, list[dict]] = manifest.get("shelves", {})
    ordered_keys = [shelf for shelf, _ in ordered_shelves(catalog_dirs, set(shelves_state))]
    default_shelf_names = {shelf for shelf, _ in DEFAULT_SHELVES}

    notes_lines = [
        f"- {entry['agents_note']}"
        for shelf in ordered_keys
        for entry in shelves_state.get(shelf, [])
        if entry.get("agents_note")
    ]

    local_template = root / "builder" / "templates" / "AGENTS.md"
    template_path = local_template if local_template.is_file() else AGENTS_TEMPLATE_PATH
    rendered = template_path.read_text(encoding="utf-8")

    if notes_lines:
        rendered = rendered.replace("{{PLUGIN_NOTES}}", "\n".join(notes_lines))
    else:
        rendered = rendered.replace("\n{{PLUGIN_NOTES}}", "")

    for shelf, _ in DEFAULT_SHELVES:
        placeholder = f"{{{{SHELF_{shelf}}}}}"
        rendered = rendered.replace(placeholder, format_shelf_mode(shelves_state.get(shelf)))

    extra_lines: list[str] = []
    next_num = len(DEFAULT_SHELVES) + 1
    for shelf in ordered_keys:
        if shelf in default_shelf_names or not shelves_state.get(shelf):
            continue
        extra_lines.append(f"{next_num}. **{shelf.capitalize()} (`{shelf}`)** — Custom workflow phase.")
        extra_lines.append(f"   - *Active tools:* {format_shelf_mode(shelves_state[shelf])}")
        next_num += 1

    if extra_lines:
        rendered = rendered.replace("{{EXTRA_SHELVES}}", "\n".join(extra_lines))
    else:
        rendered = rendered.replace("\n{{EXTRA_SHELVES}}", "")

    rendered = apply_placeholders(rendered, root, manifest)
    if not rendered.endswith("\n"):
        rendered += "\n"

    agents_file.write_text(rendered, encoding="utf-8")


# ---------------------------------------------------------------------------
# High-level operations
# ---------------------------------------------------------------------------

def format_stored_dir(root: Path, resolved: Path) -> str:
    try:
        return resolved.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(resolved.resolve())


def resolve_catalog_dir(root: Path, catalog_arg: str | None, manifest: dict) -> tuple[Path, str]:
    rel_or_abs = catalog_arg or manifest.get("catalog") or "catalog"
    candidate = Path(rel_or_abs).expanduser()
    resolved = candidate if candidate.is_absolute() else (root / candidate)
    return resolved, format_stored_dir(root, resolved)


def resolve_catalog_dirs(
    root: Path,
    catalog_arg: str | None,
    extra_args: list[str] | None,
    clear_extra: bool,
    manifest: dict,
) -> tuple[list[Path], str, list[str]]:
    primary_dir, stored_primary = resolve_catalog_dir(root, catalog_arg, manifest)
    raw_extras: list[str] = [] if clear_extra else list(manifest.get("extra_catalogs") or [])
    for item in extra_args or []:
        if item and item.strip():
            raw_extras.append(item.strip())

    extra_dirs: list[Path] = []
    stored_extras: list[str] = []
    seen_resolved: set[Path] = {primary_dir.resolve()}

    for raw in raw_extras:
        cand = Path(raw).expanduser()
        resolved = cand if cand.is_absolute() else (root / cand)
        if raw in (extra_args or []) and not resolved.is_dir():
            raise SetupError(f"Extra catalog directory does not exist: {resolved}")
        canon = resolved.resolve()
        if canon in seen_resolved:
            continue
        seen_resolved.add(canon)
        extra_dirs.append(resolved)
        stored_extras.append(format_stored_dir(root, resolved))

    return [primary_dir, *extra_dirs], stored_primary, stored_extras


def build_entry_data(plugin: Plugin, paths: list[str]) -> dict:
    entry_data = {
        "id": plugin.id,
        "name": plugin.name,
        "version": plugin.version,
        "kind": plugin.kind,
        "summary": plugin.summary,
        "when_to_use": plugin.when_to_use,
        "hash": plugin.content_hash,
        "installed_paths": paths,
    }
    if plugin.agents_note:
        entry_data["agents_note"] = plugin.agents_note
    if plugin.slot:
        entry_data["slot"] = plugin.slot
    return entry_data


def plugins_conflict(plugin: Plugin, installed_entry: dict, catalog: dict[str, dict[str, Plugin]]) -> bool:
    if not plugin.slot:
        return False
    other_id = installed_entry["id"]
    if other_id == plugin.id:
        return False
    other_slot = str(installed_entry.get("slot") or "").strip()
    if not other_slot:
        other_plugin = find_plugin_by_id(catalog, other_id)
        if other_plugin is not None:
            other_slot = other_plugin.slot
    return other_slot == plugin.slot


def check_shell_wrapper(command: str) -> list[str]:
    user_shell = os.environ.get("SHELL") or "/bin/sh"
    shell_name = Path(user_shell).name
    rc_prelude = ""
    if shell_name == "zsh":
        rc_prelude = '[ -f "$HOME/.zshrc" ] && source "$HOME/.zshrc" >/dev/null 2>&1 || true; '
    elif shell_name == "bash":
        rc_prelude = '[ -f "$HOME/.bashrc" ] && source "$HOME/.bashrc" >/dev/null 2>&1 || true; '
    return [user_shell, "-lc", rc_prelude + command]


def run_requirement_check(req: Requirement, timeout: int = 15) -> tuple[bool, str]:
    env = dict(os.environ)
    extra_dirs = [
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        str(Path.home() / ".local" / "bin"),
        str(Path.home() / "Library/Application Support/JetBrains/Toolbox/scripts"),
    ]
    entries = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for d in extra_dirs:
        if d not in entries and Path(d).is_dir():
            entries.append(d)
    env["PATH"] = os.pathsep.join(entries)

    try:
        proc = subprocess.run(
            check_shell_wrapper(req.check),
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"

    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}").splitlines()
    return False, detail[-1] if detail else "check failed"


def verify_plugin_requirements(plugins: list[Plugin], *, skip_checks: bool = False) -> None:
    if skip_checks:
        return
    unique_plugins: list[Plugin] = []
    seen_plugins: set[str] = set()
    for plugin in plugins:
        if plugin.id not in seen_plugins:
            seen_plugins.add(plugin.id)
            unique_plugins.append(plugin)

    plugins_with_reqs = [p for p in unique_plugins if p.requirements]
    if not plugins_with_reqs:
        return

    failures: list[str] = []
    check_cache: dict[str, tuple[bool, str]] = {}
    total = len(plugins_with_reqs)

    tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
    for idx, plugin in enumerate(plugins_with_reqs, start=1):
        for req in plugin.requirements:
            label = f"[{idx}/{total}] {plugin.id}: {req.name}"
            if tty:
                print(f"  [..]   {label}", end="", flush=True)
            if req.check in check_cache:
                ok, detail = check_cache[req.check]
            else:
                ok, detail = run_requirement_check(req)
                check_cache[req.check] = (ok, detail)
            prefix = "\r" if tty else ""
            if ok:
                print(f"{prefix}  [ok]   {label}", flush=True)
            else:
                print(f"{prefix}  [FAIL] {label}", flush=True)
                msg = f"  - [{plugin.id}] {req.name} FAILED"
                if detail:
                    msg += f" ({detail})"
                msg += f"\n    Fix: {req.help}"
                failures.append(msg)
    if failures:
        raise SetupError("Prerequisite tool check(s) failed:\n" + "\n".join(failures))


def enforce_version_bump(installed_entry: dict, plugin: Plugin) -> None:
    """Refuse overwriting an installed plugin when its content changed without a strictly higher SemVer."""
    if plugin.content_hash == installed_entry.get("hash"):
        return
    old_ver_str = str(installed_entry.get("version", "0.0.0"))
    old_ver = parse_semver(old_ver_str, f"installed {plugin.id} version")
    new_ver = parse_semver(plugin.version, f"catalog {plugin.id} version")
    if new_ver <= old_ver:
        raise SetupError(
            f"Plugin {plugin.id!r} changed in catalog ({installed_entry.get('hash')} -> {plugin.content_hash}), "
            f"but version in {plugin.directory / 'plugin.json'} is {plugin.version!r} "
            f"(must be strictly greater than installed {old_ver_str!r}). Bump 'version' first."
        )


def add_plugin_to_manifest(
    root: Path,
    manifest: dict,
    plugin: Plugin,
    catalog: dict[str, dict[str, Plugin]],
    *,
    skip_checks: bool = False,
) -> list[tuple[str, str]]:
    """Install `plugin`, removing any conflicting plugins first.

    Returns list of (shelf, removed_plugin_id) for conflicts that were replaced.
    """
    entries_on_shelf = manifest["shelves"].get(plugin.shelf, [])
    existing_entry = next((e for e in entries_on_shelf if e["id"] == plugin.id), None)
    if existing_entry is not None:
        enforce_version_bump(existing_entry, plugin)

    verify_plugin_requirements([plugin], skip_checks=skip_checks)

    replaced: list[tuple[str, str]] = []
    for shelf, entries in list(manifest["shelves"].items()):
        kept: list[dict] = []
        for entry in entries:
            if entry["id"] != plugin.id and plugins_conflict(plugin, entry, catalog):
                uninstall_entry(root, entry)
                replaced.append((shelf, entry["id"]))
            else:
                kept.append(entry)
        if kept:
            manifest["shelves"][shelf] = kept
        else:
            manifest["shelves"].pop(shelf, None)

    entries = manifest["shelves"].setdefault(plugin.shelf, [])
    existing_idx = next((i for i, e in enumerate(entries) if e["id"] == plugin.id), None)
    if existing_idx is not None:
        uninstall_entry(root, entries[existing_idx])

    paths = install_plugin_files(root, plugin, manifest)
    entry_data = build_entry_data(plugin, paths)
    if existing_idx is not None:
        entries[existing_idx] = entry_data
    else:
        entries.append(entry_data)
    return replaced


def remove_plugin_from_manifest(root: Path, manifest: dict, plugin_id: str) -> tuple[str, dict] | None:
    for shelf, entries in list(manifest["shelves"].items()):
        for idx, entry in enumerate(entries):
            if entry["id"] == plugin_id:
                removed = entries.pop(idx)
                uninstall_entry(root, removed)
                if not entries:
                    manifest["shelves"].pop(shelf, None)
                return shelf, removed
    return None


def clear_shelf_in_manifest(root: Path, manifest: dict, shelf: str) -> list[dict]:
    entries = manifest["shelves"].pop(shelf, [])
    for entry in entries:
        uninstall_entry(root, entry)
    return entries


def find_plugin_by_id(catalog: dict[str, dict[str, Plugin]], plugin_id: str) -> Plugin | None:
    for shelf_plugins in catalog.values():
        if plugin_id in shelf_plugins:
            return shelf_plugins[plugin_id]
    return None


def validate_non_conflicting_selection(plugins: list[Plugin], catalog: dict[str, dict[str, Plugin]]) -> None:
    for i, first in enumerate(plugins):
        for second in plugins[i + 1:]:
            if first.id != second.id and first.slot and first.slot == second.slot:
                raise SetupError(
                    f"Plugins {first.id!r} and {second.id!r} share exclusive slot {first.slot!r} and cannot be enabled together"
                )


def cmd_list(root: Path, catalog_dirs: Path | Sequence[Path]) -> int:
    catalog = discover_catalog(catalog_dirs)
    manifest = load_manifest(root)
    installed_ids = {
        entry["id"]
        for entries in manifest["shelves"].values()
        for entry in entries
    }

    total = sum(len(plugins) for plugins in catalog.values())
    print(f"Catalog(s): {format_catalog_dirs(catalog_dirs)} ({total} plugin(s))")
    for shelf, desc in ordered_shelves(catalog_dirs):
        plugins = catalog.get(shelf, {})
        print(f"\n[{shelf}] {desc}")
        if not plugins:
            print("  (no plugins in catalog yet)")
            continue
        for plugin in plugins.values():
            marker = " *installed*" if plugin.id in installed_ids else ""
            slot_note = f" [slot: {plugin.slot}]" if plugin.slot else ""
            print(f"  - {plugin.id} (v{plugin.version}, {plugin.kind}){slot_note}{marker}")
            print(f"    {plugin.summary}")
    return 0


def inspect_status(manifest: dict, catalog: dict[str, dict[str, Plugin]]) -> list[tuple[str, dict, str, Plugin | None]]:
    rows = []
    for shelf, entries in manifest.get("shelves", {}).items():
        for entry in entries:
            plugin = catalog.get(shelf, {}).get(entry["id"])
            if plugin is None:
                state = "missing-in-catalog"
            elif plugin.content_hash != entry.get("hash"):
                old_ver = parse_semver(str(entry.get("version", "0.0.0")))
                new_ver = parse_semver(plugin.version)
                if new_ver <= old_ver:
                    state = f"version-bump-required: files changed, still v{plugin.version}"
                else:
                    state = f"outdated -> v{plugin.version} ({plugin.content_hash})"
            else:
                state = "up-to-date"
            rows.append((shelf, entry, state, plugin))
    return rows


def cmd_init(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    stored_extras: list[str] | None = None,
) -> int:
    manifest = load_manifest(root)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras
    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    print(f"Workbench initialized ({AGENTS_MD_NAME} and {MANIFEST_NAME} written).")
    return cmd_status(root, catalog_dirs)


def cmd_status(root: Path, catalog_dirs: Path | Sequence[Path]) -> int:
    if not is_initialized(root):
        print("Workbench is not initialized yet. Run `./setup` (or `./setup init`) to configure it.")
        return 0

    dirs = normalize_catalog_dirs(catalog_dirs)
    manifest = load_manifest(root)
    catalog = discover_catalog(dirs)
    status_by_id = {entry["id"]: state for _, entry, state, _ in inspect_status(manifest, catalog)}
    paths = manifest.get("paths") or default_paths(root)

    print(f"Active catalog: {dirs[0]}")
    if len(dirs) > 1:
        print(f"Extra catalogs: {', '.join(str(d) for d in dirs[1:])}")
    print("\nConfigured paths:")
    print(f"  repos_root      {paths['repos_root']}  (where your source Git repositories live)")
    print(f"  context_root    {paths['context_root']}  (where tasks/, topics/, reviews/, repos.md are stored)")
    print(f"  workspaces_root {paths['workspaces_root']}  (where task/review code checkouts are created)")

    print("\nWorkbench shelves:\n")
    for shelf, _ in ordered_shelves(dirs, set(manifest["shelves"])):
        entries = manifest["shelves"].get(shelf, [])
        if not entries:
            print(f"  {shelf:<12} (default — no plugin)")
            continue
        for idx, entry in enumerate(entries):
            label = shelf if idx == 0 else ""
            state = status_by_id.get(entry["id"], "up-to-date")
            print(f"  {label:<12} {entry['id']} (v{entry['version']}, {entry['kind']})  [{state}]")
    print(f"\nGenerated files: {AGENTS_MD_NAME}, {MANIFEST_NAME}" + (
        ", .agents/skills/, .claude/skills/, .opencode/agents/, .claude/agents/, .codex/agents/"
        if manifest["shelves"] else ""
    ))
    return 0


def cmd_doctor(root: Path, catalog_dirs: Path | Sequence[Path]) -> int:
    if not is_initialized(root):
        print("Workbench is not initialized yet. Run `./setup` first.")
        return 0

    manifest = load_manifest(root)
    catalog = discover_catalog(catalog_dirs)
    installed_plugins: list[Plugin] = []
    for shelf, entries in manifest.get("shelves", {}).items():
        for entry in entries:
            plugin = catalog.get(shelf, {}).get(entry["id"])
            if plugin is not None:
                installed_plugins.append(plugin)

    if not installed_plugins:
        print("No plugins installed (default baseline mode — nothing to check).")
        return 0

    print("Checking tool requirements for installed plugins:\n", flush=True)
    failed = 0
    checked = 0
    check_cache: dict[str, tuple[bool, str]] = {}
    tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
    for plugin in installed_plugins:
        if not plugin.requirements:
            print(f"  [ok]   {plugin.id:<16} (no external tool requirements)", flush=True)
            continue
        for req in plugin.requirements:
            checked += 1
            if tty:
                print(f"  [..]   {plugin.id:<16} {req.name}", end="", flush=True)
            if req.check in check_cache:
                ok, detail = check_cache[req.check]
            else:
                ok, detail = run_requirement_check(req)
                check_cache[req.check] = (ok, detail)
            prefix = "\r" if tty else ""
            if ok:
                print(f"{prefix}  [ok]   {plugin.id:<16} {req.name}", flush=True)
            else:
                failed += 1
                suffix = f" ({detail})" if detail else ""
                print(f"{prefix}  [FAIL] {plugin.id:<16} {req.name}{suffix}", flush=True)
                print(f"         Fix: {req.help}", flush=True)

    if failed:
        raise SetupError(f"{failed} requirement check(s) failed.")
    print(f"\nAll {checked} requirement check(s) passed.")
    return 0


def cmd_add(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    specs: list[str],
    *,
    stored_extras: list[str] | None = None,
    skip_checks: bool = False,
) -> int:
    catalog = discover_catalog(catalog_dirs)
    manifest = load_manifest(root)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras

    to_add: list[Plugin] = []
    for raw in specs:
        for token in (part.strip() for part in raw.split(",") if part.strip()):
            if "=" in token:
                shelf, plugin_id = (part.strip() for part in token.split("=", 1))
                if shelf not in catalog:
                    raise SetupError(f"Unknown shelf {shelf!r}. Available: {', '.join(catalog)}")
                plugin = catalog[shelf].get(plugin_id)
                if plugin is None:
                    available = ", ".join(catalog[shelf]) or "none"
                    raise SetupError(f"Plugin {plugin_id!r} not found on shelf {shelf!r} (available: {available})")
            else:
                plugin = find_plugin_by_id(catalog, token)
                if plugin is None:
                    raise SetupError(f"Unknown plugin {token!r} in {format_catalog_dirs(catalog_dirs)}")
            to_add.append(plugin)

    validate_non_conflicting_selection(to_add, catalog)
    verify_plugin_requirements(to_add, skip_checks=skip_checks)

    for plugin in to_add:
        replaced = add_plugin_to_manifest(root, manifest, plugin, catalog, skip_checks=True)
        for rep_shelf, rep_id in replaced:
            print(f"Replaced conflicting plugin [{rep_shelf}] {rep_id}")
        print(f"Installed [{plugin.shelf}] {plugin.id} (v{plugin.version}, {plugin.kind})")

    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    return 0


def cmd_set(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    assignments: list[str],
    *,
    stored_extras: list[str] | None = None,
    skip_checks: bool = False,
) -> int:
    catalog = discover_catalog(catalog_dirs)
    manifest = load_manifest(root)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras

    parsed: list[tuple[str, list[Plugin]]] = []
    all_selected: list[Plugin] = []
    for item in assignments:
        if "=" not in item:
            raise SetupError(f"Expected <shelf>=<plugin-id[,plugin-id...]> (or <shelf>=none), got {item!r}")
        shelf, rhs = (part.strip() for part in item.split("=", 1))
        if shelf not in catalog:
            raise SetupError(f"Unknown shelf {shelf!r}. Available: {', '.join(catalog)}")
        ids = [tok.strip() for tok in rhs.split(",") if tok.strip()]
        if not ids or ids == ["none"] or ids == ["0"]:
            parsed.append((shelf, []))
            continue
        selected: list[Plugin] = []
        seen: set[str] = set()
        existing_by_id = {e["id"]: e for e in manifest["shelves"].get(shelf, [])}
        for pid in ids:
            plugin = catalog[shelf].get(pid)
            if plugin is None:
                available = ", ".join(catalog[shelf]) or "none"
                raise SetupError(f"Plugin {pid!r} not found on shelf {shelf!r} (available: {available})")
            if pid in existing_by_id:
                enforce_version_bump(existing_by_id[pid], plugin)
            if pid not in seen:
                selected.append(plugin)
                all_selected.append(plugin)
                seen.add(pid)
        validate_non_conflicting_selection(selected, catalog)
        parsed.append((shelf, selected))

    verify_plugin_requirements(all_selected, skip_checks=skip_checks)

    for shelf, selected in parsed:
        removed = clear_shelf_in_manifest(root, manifest, shelf)
        if not selected:
            if removed:
                print(f"Cleared [{shelf}] ({', '.join(e['id'] for e in removed)})")
            else:
                print(f"Shelf [{shelf}] is already in default mode.")
            continue
        for plugin in selected:
            replaced = add_plugin_to_manifest(root, manifest, plugin, catalog, skip_checks=True)
            for rep_shelf, rep_id in replaced:
                print(f"Replaced conflicting plugin [{rep_shelf}] {rep_id}")
            print(f"Installed [{plugin.shelf}] {plugin.id} (v{plugin.version}, {plugin.kind})")

    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    return 0


def cmd_remove(root: Path, catalog_dirs: Path | Sequence[Path], targets: list[str]) -> int:
    catalog = discover_catalog(catalog_dirs)
    known_shelves = set(catalog) | {s for s, _ in DEFAULT_SHELVES}
    manifest = load_manifest(root)

    for target in targets:
        removed_plugin = remove_plugin_from_manifest(root, manifest, target)
        if removed_plugin is not None:
            shelf, entry = removed_plugin
            print(f"Removed [{shelf}] {entry['id']}")
            continue
        if target in known_shelves or target in manifest["shelves"]:
            cleared = clear_shelf_in_manifest(root, manifest, target)
            if cleared:
                for entry in cleared:
                    print(f"Removed [{target}] {entry['id']}")
            else:
                print(f"Shelf [{target}] has nothing installed; skipping.")
            continue
        print(f"Nothing installed matching {target!r}; skipping.")

    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    return 0


def cmd_update(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    targets: list[str],
    *,
    stored_extras: list[str] | None = None,
    skip_checks: bool = False,
) -> int:
    if not is_initialized(root):
        print("Workbench is not initialized yet. Run `./setup` first.")
        return 0

    manifest = load_manifest(root)
    catalog = discover_catalog(catalog_dirs)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras
    target_set = set(targets)
    updated = 0

    pending: list[tuple[str, dict, Plugin]] = []
    for shelf, entry, state, plugin in inspect_status(manifest, catalog):
        if target_set and shelf not in target_set and entry["id"] not in target_set:
            continue
        if plugin is None:
            print(
                f"Warning: [{shelf}] {entry['id']} is missing from {format_catalog_dirs(catalog_dirs)}; kept existing files.",
                flush=True,
            )
            continue
        if state == "up-to-date":
            continue
        enforce_version_bump(entry, plugin)
        pending.append((shelf, entry, plugin))

    if not pending:
        save_manifest(root, manifest)
        write_agents_md(root, manifest, catalog_dirs)
        print("All installed plugins are already up to date (AGENTS.md refreshed).", flush=True)
        return 0

    summary = ", ".join(f"{p.id} (v{e['version']} -> v{p.version})" for _, e, p in pending)
    print(f"Found {len(pending)} plugin update(s): {summary}", flush=True)

    verify_plugin_requirements([p for _, _, p in pending], skip_checks=skip_checks)

    total = len(pending)
    for idx, (_shelf, entry, plugin) in enumerate(pending, start=1):
        print(
            f"  [{idx}/{total}] Updating [{plugin.shelf}] {plugin.id} (v{entry['version']} -> v{plugin.version}) ... ",
            end="",
            flush=True,
        )
        add_plugin_to_manifest(root, manifest, plugin, catalog, skip_checks=True)
        updated += 1
        print(f"done ({plugin.content_hash})", flush=True)

    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    print(f"Updated {updated} plugin(s) and refreshed {AGENTS_MD_NAME}.", flush=True)
    return 0


def cmd_clean(root: Path) -> int:
    manifest = load_manifest(root)
    for shelf in list(manifest["shelves"]):
        for entry in clear_shelf_in_manifest(root, manifest, shelf):
            print(f"Removed [{shelf}] {entry['id']}")
    manifest_path(root).unlink(missing_ok=True)
    (root / AGENTS_MD_NAME).unlink(missing_ok=True)
    prune_empty_managed_dirs(root)
    print("Workbench cleaned.")
    return 0


def cmd_init_pack(root: Path, target_arg: str | None, *, no_git: bool = False) -> int:
    root = root.resolve()
    interactive = target_arg is None
    try:
        if interactive:
            name = input("Pack folder name [devrig-team-plugins]: ").strip() or "devrig-team-plugins"
            if Path(name).name != name or name in {".", ".."}:
                raise SetupError("Enter a folder name first. Choose the full path at the next prompt.")
            suggested_dir = root.parent / name
            raw = input(f"Pack path [{suggested_dir}]: ").strip() or str(suggested_dir)
        else:
            raw = target_arg.strip()
    except (EOFError, KeyboardInterrupt):
        print("\nPack setup cancelled.")
        return 0

    if not raw:
        raise SetupError("Target directory path is required for init-pack")
    pack_dir = Path(normalize_path_value(root, raw))
    if pack_dir == root or root in pack_dir.parents or pack_dir in root.parents:
        raise SetupError(f"Choose a separate folder outside devrig: {pack_dir}")
    if pack_dir.exists() and not pack_dir.is_dir():
        raise SetupError(f"Pack path is not a directory: {pack_dir}")
    if interactive and pack_dir.is_dir() and any(pack_dir.iterdir()):
        if not (pack_dir / "tests" / "test_pack.py").is_file():
            raise SetupError(f"Choose an empty folder or an existing devrig pack: {pack_dir}")

    local_pack_tpl = root / "builder" / "templates" / "pack"
    pack_tpl_dir = local_pack_tpl if local_pack_tpl.is_dir() else (BUILDER_DIR / "templates" / "pack")
    local_guides = root / "builder" / "guides"
    guides_src = local_guides if local_guides.is_dir() else (BUILDER_DIR / "guides")

    managed_files = {
        "AGENTS.md": pack_tpl_dir / "AGENTS.md",
        "guides/plugin-spec.md": guides_src / "plugin-spec.md",
        "guides/design-principles.md": guides_src / "design-principles.md",
        "tests/test_pack.py": pack_tpl_dir / "test_pack.py",
    }
    for relative in ("guides", "tests", *managed_files, "README.md", ".gitignore"):
        if (pack_dir / relative).is_symlink():
            raise SetupError(f"Pack files and folders must not be symlinks: {pack_dir / relative}")

    for relative, source in managed_files.items():
        destination = pack_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    # Create user-owned files only when missing
    gitignore_dst = pack_dir / ".gitignore"
    if not gitignore_dst.exists():
        shutil.copyfile(pack_tpl_dir / "gitignore", gitignore_dst)

    readme_dst = pack_dir / "README.md"
    if not readme_dst.exists():
        readme_text = (pack_tpl_dir / "README.md").read_text(encoding="utf-8")
        readme_dst.write_text(readme_text.replace("{{PACK_NAME}}", pack_dir.name), encoding="utf-8")

    manifest = load_manifest(root)
    _, _, stored_extras = resolve_catalog_dirs(root, None, [str(pack_dir)], False, manifest)
    if stored_extras != manifest["extra_catalogs"]:
        manifest["extra_catalogs"] = stored_extras
        save_manifest(root, manifest)
    print(f"Plugin pack ready at {pack_dir} (linked in {MANIFEST_NAME}).")

    if not no_git and not os.path.lexists(pack_dir / ".git"):
        initialize_git = not interactive or prompt_choice(
            "Initialize a local Git repository? [y/N]: ", {"y", "yes", "n", "no"}, default="n"
        ) in {"y", "yes"}
        if initialize_git:
            try:
                result = subprocess.run(
                    ["git", "init", "-b", "main"], cwd=pack_dir, capture_output=True, text=True
                )
                if result.returncode:
                    result = subprocess.run(
                        ["git", "init"], cwd=pack_dir, capture_output=True, text=True
                    )
            except OSError as exc:
                raise SetupError(f"Pack is linked, but Git could not start: {exc}") from exc
            if result.returncode:
                raise SetupError(f"Pack is linked, but git init failed: {result.stderr.strip()}")
            print("Local Git repository initialized.")

    print(f"Next: cd {shlex.quote(str(pack_dir))} and open your AI coding agent to build plugins.")
    return 0


# ---------------------------------------------------------------------------
# Interactive terminal menu
# ---------------------------------------------------------------------------

def prompt_choice(prompt_text: str, valid: set[str], default: str | None = None) -> str:
    while True:
        try:
            raw = input(prompt_text).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        if not raw and default is not None:
            return default
        if raw in valid:
            return raw
        print(f"  Please enter one of: {', '.join(sorted(valid))}")


def interactive_select_shelf(
    shelf: str,
    desc: str,
    plugins: list[Plugin],
    current_ids: list[str],
    catalog: dict[str, dict[str, Plugin]],
) -> list[Plugin]:
    """Prompt for 0..N plugins on `shelf` (comma-separated indices)."""
    print(f"\n=== [{shelf}] {desc} ===")
    print("  0) None (default mode — no plugins on this shelf)")
    current_indices: list[str] = []
    for idx, plugin in enumerate(plugins, start=1):
        current_tag = " [installed]" if plugin.id in current_ids else ""
        slot_tag = f" [slot: {plugin.slot}]" if plugin.slot else ""
        print(f"  {idx}) {plugin.id} ({plugin.kind}, v{plugin.version}){current_tag}{slot_tag} — {plugin.summary}")
        if plugin.id in current_ids:
            current_indices.append(str(idx))

    if current_indices:
        default_choice = ",".join(current_indices)
    elif len(plugins) == 1:
        default_choice = "1"
    else:
        default_choice = "0"

    valid_nums = {str(i) for i in range(len(plugins) + 1)}
    while True:
        try:
            raw = input(f"Select one or more (e.g. 1,2 or 0) [default {default_choice}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        if not raw:
            raw = default_choice
        tokens = [tok.strip() for tok in re.split(r"[,\s]+", raw) if tok.strip()]
        if not tokens or any(tok not in valid_nums for tok in tokens):
            print(f"  Please enter numbers between 0 and {len(plugins)}, separated by commas.")
            continue
        if "0" in tokens:
            if len(tokens) > 1:
                print("  Option 0 cannot be combined with plugin numbers.")
                continue
            return []
        chosen: list[Plugin] = []
        seen: set[int] = set()
        for tok in tokens:
            pos = int(tok) - 1
            if pos not in seen:
                chosen.append(plugins[pos])
                seen.add(pos)
        try:
            validate_non_conflicting_selection(chosen, catalog)
        except SetupError as exc:
            print(f"  {exc}")
            continue
        return chosen


def reinstall_installed_plugins(root: Path, manifest: dict, catalog_dirs: Path | Sequence[Path]) -> None:
    catalog = discover_catalog(catalog_dirs)
    for shelf, entries in list(manifest.get("shelves", {}).items()):
        for idx, entry in enumerate(entries):
            plugin = catalog.get(shelf, {}).get(entry["id"])
            if plugin is None:
                continue
            uninstall_entry(root, entry)
            paths = install_plugin_files(root, plugin, manifest)
            entries[idx] = build_entry_data(plugin, paths)


PATH_PROMPTS: list[tuple[str, str, str]] = [
    (
        "repos_root",
        "1/3  Source repositories root (repos_root)",
        "Folder on your machine where your main Git repositories already live\n"
        "     (used to locate local repos and create git worktrees from them).",
    ),
    (
        "context_root",
        "2/3  Context & notes storage root (context_root)",
        "Where task contexts (tasks/), shared topic contexts (topics/), PR review\n"
        "     notes (reviews/), and repos.md are saved. Keep inside devrig for local\n"
        "     use, or point to another Git repo to commit/share context.",
    ),
    (
        "workspaces_root",
        "3/3  Working code checkouts root (workspaces_root)",
        "Where per-task and per-review code checkouts/worktrees (<slug>/<repo>)\n"
        "     are created on disk. Kept separate so code checkouts never pollute a\n"
        "     context Git repository (set to ./tasks if you want code next to README.md).",
    ),
]


def interactive_prompt_paths(root: Path, manifest: dict) -> None:
    current = {**default_paths(root), **(manifest.get("paths") or {})}
    updated: dict[str, str] = {}
    print("\n=== Workspace Paths Configuration ===")
    print("Press Enter to accept the default/current path, or type a custom path (~ and relative paths work).")
    for key, title, explanation in PATH_PROMPTS:
        print(f"\n{title}")
        print(f"     {explanation}")
        try:
            raw = input(f"     Path [{current[key]}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        updated[key] = normalize_path_value(root, raw) if raw else current[key]
    manifest["paths"] = updated


def cmd_paths(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    repos_root: str | None,
    context_root: str | None,
    workspaces_root: str | None,
    *,
    stored_extras: list[str] | None = None,
) -> int:
    manifest = load_manifest(root)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras

    if repos_root is None and context_root is None and workspaces_root is None:
        interactive_prompt_paths(root, manifest)
    else:
        paths = {**default_paths(root), **(manifest.get("paths") or {})}
        if repos_root is not None:
            paths["repos_root"] = normalize_path_value(root, repos_root)
        if context_root is not None:
            paths["context_root"] = normalize_path_value(root, context_root)
        if workspaces_root is not None:
            paths["workspaces_root"] = normalize_path_value(root, workspaces_root)
        manifest["paths"] = paths

    reinstall_installed_plugins(root, manifest, catalog_dirs)
    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    print("\nUpdated workspace paths:\n")
    for key in ("repos_root", "context_root", "workspaces_root"):
        print(f"  {key:<16} {manifest['paths'][key]}")
    return 0


def wizard_all_shelves(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    *,
    stored_extras: list[str] | None = None,
    skip_checks: bool = False,
) -> int:
    catalog = discover_catalog(catalog_dirs)
    non_empty = [(shelf, desc) for shelf, desc in ordered_shelves(catalog_dirs) if catalog.get(shelf)]

    manifest = load_manifest(root)
    manifest["catalog"] = stored_catalog
    if stored_extras is not None:
        manifest["extra_catalogs"] = stored_extras
    print(f"Configuring devrig (catalog: {format_catalog_dirs(catalog_dirs)})")
    interactive_prompt_paths(root, manifest)

    if not non_empty:
        print(f"\nCatalog at {format_catalog_dirs(catalog_dirs)} has no plugins yet — using default baseline shelves.")

    selections: list[tuple[str, list[Plugin]]] = []
    for shelf, desc in non_empty:
        plugins = list(catalog[shelf].values())
        current_ids = [e["id"] for e in manifest["shelves"].get(shelf, [])]
        while True:
            chosen_plugins = interactive_select_shelf(shelf, desc, plugins, current_ids, catalog)
            try:
                verify_plugin_requirements(chosen_plugins, skip_checks=skip_checks)
            except SetupError as exc:
                print(f"\n{exc}\nPlease fix the requirement(s) or choose 0 to skip this shelf.")
                continue
            selections.append((shelf, chosen_plugins))
            break

    for shelf, chosen_plugins in selections:
        clear_shelf_in_manifest(root, manifest, shelf)
        for plugin in chosen_plugins:
            add_plugin_to_manifest(root, manifest, plugin, catalog, skip_checks=True)

    save_manifest(root, manifest)
    write_agents_md(root, manifest, catalog_dirs)
    print("\nSetup complete!\n")
    return cmd_status(root, catalog_dirs)


def interactive_main(
    root: Path,
    catalog_dirs: Path | Sequence[Path],
    stored_catalog: str,
    *,
    stored_extras: list[str] | None = None,
    skip_checks: bool = False,
) -> int:
    if not is_initialized(root) or not (root / AGENTS_MD_NAME).is_file():
        return wizard_all_shelves(
            root,
            catalog_dirs,
            stored_catalog,
            stored_extras=stored_extras,
            skip_checks=skip_checks,
        )

    manifest = load_manifest(root)
    if stored_extras is not None and stored_extras != manifest.get("extra_catalogs"):
        manifest["extra_catalogs"] = stored_extras
        save_manifest(root, manifest)

    while True:
        print()
        cmd_status(root, catalog_dirs)
        print("\nActions:")
        print("  1) Configure one shelf (enable/combine/clear plugins)")
        print("  2) Configure workspace paths (repos_root, context_root, workspaces_root)")
        print("  3) Update outdated plugins from catalog")
        print("  4) Run tool requirement checks (doctor)")
        print("  5) Reconfigure all paths & shelves from scratch")
        print("  6) Clean (uninstall everything)")
        print("  q) Quit")
        action = prompt_choice("Choose action [q]: ", {"1", "2", "3", "4", "5", "6", "q"}, default="q")

        if action == "q":
            return 0
        if action == "2":
            cmd_paths(root, catalog_dirs, stored_catalog, None, None, None, stored_extras=stored_extras)
            manifest = load_manifest(root)
            continue
        if action == "3":
            try:
                cmd_update(root, catalog_dirs, stored_catalog, [], stored_extras=stored_extras, skip_checks=skip_checks)
            except SetupError as exc:
                print(f"error: {exc}", file=sys.stderr)
            manifest = load_manifest(root)
            continue
        if action == "4":
            try:
                cmd_doctor(root, catalog_dirs)
            except SetupError as exc:
                print(f"error: {exc}", file=sys.stderr)
            continue
        if action == "5":
            return wizard_all_shelves(
                root,
                catalog_dirs,
                stored_catalog,
                stored_extras=stored_extras,
                skip_checks=skip_checks,
            )
        if action == "6":
            return cmd_clean(root)

        # Action 1: pick one shelf
        catalog = discover_catalog(catalog_dirs)
        shelves = [(s, d) for s, d in ordered_shelves(catalog_dirs) if catalog.get(s) or s in manifest["shelves"]]
        if not shelves:
            print("No shelves with plugins available.")
            continue
        print("\nSelect shelf to modify:")
        for idx, (shelf, desc) in enumerate(shelves, start=1):
            cur_list = [e["id"] for e in manifest["shelves"].get(shelf, [])]
            cur = ", ".join(cur_list) if cur_list else "default"
            print(f"  {idx}) {shelf:<12} (current: {cur}) — {desc}")
        pick = prompt_choice("Shelf number: ", {str(i) for i in range(1, len(shelves) + 1)})
        shelf, desc = shelves[int(pick) - 1]
        plugins = list(catalog.get(shelf, {}).values())
        if not plugins:
            cmd_remove(root, catalog_dirs, [shelf])
            manifest = load_manifest(root)
            continue
        current_ids = [e["id"] for e in manifest["shelves"].get(shelf, [])]
        chosen_plugins = interactive_select_shelf(shelf, desc, plugins, current_ids, catalog)
        try:
            if not chosen_plugins:
                cmd_set(
                    root,
                    catalog_dirs,
                    stored_catalog,
                    [f"{shelf}=none"],
                    stored_extras=stored_extras,
                    skip_checks=skip_checks,
                )
            else:
                ids_csv = ",".join(p.id for p in chosen_plugins)
                cmd_set(
                    root,
                    catalog_dirs,
                    stored_catalog,
                    [f"{shelf}={ids_csv}"],
                    stored_extras=stored_extras,
                    skip_checks=skip_checks,
                )
        except SetupError as exc:
            print(f"error: {exc}", file=sys.stderr)
        manifest = load_manifest(root)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    epilog = (
        "Examples:\n"
        "  ./setup                                         Interactive configuration menu\n"
        "  ./setup status                                  Show paths, shelves, and available updates\n"
        "  ./setup doctor                                  Verify required CLIs and auth for installed plugins\n"
        "  ./setup update                                  Apply updates from catalog (enforces SemVer bump)\n"
        "  ./setup list                                    List all available plugins and exclusive slots\n"
        "  ./setup paths --repos-root ~/code               Configure workspace root directories\n"
        "  ./setup add repo-catalog git-worktree           Enable plugins (auto-replaces same-slot plugin)\n"
        "  ./setup set workspace=repo-catalog,git-worktree Set exact plugin(s) on a shelf (or shelf=none)\n"
        "  ./setup remove git-worktree                     Uninstall a plugin by ID or clear a whole shelf\n"
        "  ./setup init-pack                              Create and link a local plugin pack\n"
        "  ./setup --extra-catalog ../team-plugins add x   Overlay an external/private plugin catalog\n"
        "  ./setup --clear-extra-catalogs status           Detach previously registered extra catalogs\n"
        "  ./setup clean                                   Remove all generated local files and rig.json\n"
    )
    parser = argparse.ArgumentParser(
        prog="./setup",
        description="Configure, combine, switch, and update devrig workbench plugins.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--catalog",
        help="Path to primary plugin catalog directory (default: catalog)",
    )
    parser.add_argument(
        "--extra-catalog",
        action="append",
        default=[],
        metavar="DIR",
        help="Additional plugin catalog directory to overlay (repeatable; persisted in rig.json)",
    )
    parser.add_argument(
        "--clear-extra-catalogs",
        action="store_true",
        help="Clear previously registered extra catalog directories from rig.json",
    )
    parser.add_argument(
        "--skip-checks",
        action="store_true",
        help="Skip external tool/authentication requirement checks (for offline setup or tests)",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="Initialize workbench in default baseline mode (zero plugins required)")
    sub.add_parser("list", help="List available plugins in the catalog(s)")
    sub.add_parser("status", help="Show configured paths, installed plugins, and available updates")
    sub.add_parser("doctor", help="Verify external CLI tools and authentication for installed plugins")

    p_paths = sub.add_parser("paths", help="Configure workspace root paths (interactive when no flags given)")
    p_paths.add_argument("--repos-root", help="Where your main local Git repositories live")
    p_paths.add_argument("--context-root", help="Where tasks/, topics/, reviews/, and repos.md are stored")
    p_paths.add_argument("--workspaces-root", help="Where task and review code checkouts/worktrees are created")

    p_add = sub.add_parser("add", help="Add plugin(s) by id (auto-replaces conflicting slot plugins)")
    p_add.add_argument("specs", nargs="+", metavar="PLUGIN_ID")

    p_set = sub.add_parser("set", help="Set exact plugin(s) for a shelf: <shelf>=<id1,id2|none>")
    p_set.add_argument("assignments", nargs="+", metavar="SHELF=PLUGINS")

    p_rm = sub.add_parser("remove", help="Remove specific plugin(s) by id or clear shelf/shelves")
    p_rm.add_argument("targets", nargs="+", metavar="PLUGIN_OR_SHELF")

    p_up = sub.add_parser("update", help="Update outdated installed plugins from catalog(s)")
    p_up.add_argument("targets", nargs="*", metavar="SHELF_OR_ID")

    p_pack = sub.add_parser(
        "init-pack",
        help="Create, link, or refresh a local plugin pack",
    )
    p_pack.add_argument(
        "path", nargs="?", metavar="DIR",
        help="Pack directory; omit it to choose the path and Git setup in the wizard",
    )
    p_pack.add_argument("--no-git", action="store_true", help="Skip local Git setup (also works with a path)")

    sub.add_parser("clean", help="Uninstall all generated files and reset workbench")
    return parser


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(root)
        catalog_dirs, stored_catalog, stored_extras = resolve_catalog_dirs(
            root,
            args.catalog,
            args.extra_catalog,
            args.clear_extra_catalogs,
            manifest,
        )
        if is_initialized(root) and (args.extra_catalog or args.clear_extra_catalogs):
            manifest["extra_catalogs"] = stored_extras
            save_manifest(root, manifest)

        if args.command == "init":
            return cmd_init(root, catalog_dirs, stored_catalog, stored_extras=stored_extras)
        if args.command == "list":
            return cmd_list(root, catalog_dirs)
        if args.command == "status":
            return cmd_status(root, catalog_dirs)
        if args.command == "doctor":
            return cmd_doctor(root, catalog_dirs)
        if args.command == "paths":
            return cmd_paths(
                root,
                catalog_dirs,
                stored_catalog,
                args.repos_root,
                args.context_root,
                args.workspaces_root,
                stored_extras=stored_extras,
            )
        if args.command == "add":
            return cmd_add(
                root,
                catalog_dirs,
                stored_catalog,
                args.specs,
                stored_extras=stored_extras,
                skip_checks=args.skip_checks,
            )
        if args.command == "set":
            return cmd_set(
                root,
                catalog_dirs,
                stored_catalog,
                args.assignments,
                stored_extras=stored_extras,
                skip_checks=args.skip_checks,
            )
        if args.command == "remove":
            return cmd_remove(root, catalog_dirs, args.targets)
        if args.command == "update":
            return cmd_update(
                root,
                catalog_dirs,
                stored_catalog,
                args.targets,
                stored_extras=stored_extras,
                skip_checks=args.skip_checks,
            )
        if args.command == "init-pack":
            return cmd_init_pack(root, args.path, no_git=args.no_git)
        if args.command == "clean":
            return cmd_clean(root)
        return interactive_main(
            root,
            catalog_dirs,
            stored_catalog,
            stored_extras=stored_extras,
            skip_checks=args.skip_checks,
        )
    except SetupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
