#!/usr/bin/env python3
"""Open one or more repository checkouts as standalone IntelliJ IDEA projects.

Usage:
    .venv/bin/python <skill_dir>/scripts/open_idea.py [--task <slug>] [--dry-run] <repo_dir> [<repo_dir> ...]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def ensure_tool_path() -> None:
    extra = (
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        str(Path.home() / ".local" / "bin"),
        str(Path.home() / "Library/Application Support/JetBrains/Toolbox/scripts"),
    )
    entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    seen = set(entries)
    for directory in extra:
        if directory not in seen and Path(directory).is_dir():
            entries.append(directory)
            seen.add(directory)
    os.environ["PATH"] = os.pathsep.join(entries)


def find_launcher() -> list[str] | None:
    override = os.environ.get("DEVRIG_IDEA_BIN", "").strip()
    if override:
        return [override]

    idea_bin = shutil.which("idea")
    if idea_bin:
        return [idea_bin]

    if sys.platform == "darwin":
        candidates = (
            Path("/Applications/IntelliJ IDEA.app"),
            Path.home() / "Applications/IntelliJ IDEA.app",
            Path("/Applications/IntelliJ IDEA CE.app"),
            Path.home() / "Applications/IntelliJ IDEA CE.app",
        )
        for app in candidates:
            if app.is_dir():
                return ["open", "-a", str(app)]
    return None


def is_idea_name_gitignored(repo: Path) -> bool:
    if not (repo / ".git").exists():
        return False
    proc = subprocess.run(
        ["git", "check-ignore", "-q", ".idea/.name"],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    return proc.returncode == 0


def set_project_display_name(repo: Path, task_label: str) -> str | None:
    """Write `<task_label> · <repo.name>` to `.idea/.name` only if gitignored."""
    if not task_label:
        return None
    if not is_idea_name_gitignored(repo):
        return None
    display_name = f"{task_label} · {repo.name}"
    name_file = repo / ".idea" / ".name"
    name_file.parent.mkdir(parents=True, exist_ok=True)
    name_file.write_text(display_name + "\n", encoding="utf-8")
    return display_name


def main(argv: list[str] | None = None) -> int:
    ensure_tool_path()
    parser = argparse.ArgumentParser(description="Open repositories as standalone IntelliJ IDEA projects.")
    parser.add_argument("--task", default="", help="Task or review slug used to prefix `.idea/.name`")
    parser.add_argument("--dry-run", action="store_true", help="Prepare project names and verify launcher without opening")
    parser.add_argument("repos", nargs="+", help="Repository checkout directories to open")
    args = parser.parse_args(argv)

    resolved_repos: list[Path] = []
    for raw in args.repos:
        path = Path(raw).expanduser().resolve()
        if not path.is_dir():
            print(f"STATUS=ERROR\nERROR=Directory not found: {path}", file=sys.stderr)
            return 1
        resolved_repos.append(path)

    launcher = find_launcher()
    if launcher is None:
        print(
            "STATUS=ERROR\n"
            "ERROR=IntelliJ IDEA launcher was not found (checked `idea` on PATH and macOS Applications).\n"
            "HINT=Install IntelliJ IDEA or enable Tools -> Create Command-line Launcher in IDEA.",
            file=sys.stderr,
        )
        return 1

    task_label = args.task.strip()
    opened_lines: list[str] = []

    for repo in resolved_repos:
        inferred_label = task_label
        if not inferred_label and (repo / ".git").is_file():
            # Linked git worktree inside `<workspaces_root>/<slug>/<repo>`
            inferred_label = repo.parent.name

        display = set_project_display_name(repo, inferred_label)
        label_note = f" (tab title: {display!r})" if display else ""

        if not args.dry_run:
            cmd = [*launcher, str(repo)]
            proc = subprocess.run(cmd, text=True, capture_output=True)
            if proc.returncode != 0:
                detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
                print(
                    f"STATUS=ERROR\nCOMMAND={' '.join(cmd)}\nERROR={detail}",
                    file=sys.stderr,
                )
                return 1
        opened_lines.append(f"[ok] {'prepared' if args.dry_run else 'opened'} {repo}{label_note}")

    print("STATUS=OK")
    print(f"LAUNCHER={' '.join(launcher)}")
    for line in opened_lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
