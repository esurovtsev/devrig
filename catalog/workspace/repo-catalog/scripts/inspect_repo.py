#!/usr/bin/env python3
"""Inspect local Git repositories to extract deterministic facts for repos.md.

Usage:
    .venv/bin/python <skill_dir>/scripts/inspect_repo.py --list-candidates <repos_root>
    .venv/bin/python <skill_dir>/scripts/inspect_repo.py <repo_path_or_name> [--repos-root <dir>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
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
    )
    entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    seen = set(entries)
    for directory in extra:
        if directory not in seen and Path(directory).is_dir():
            entries.append(directory)
            seen.add(directory)
    os.environ["PATH"] = os.pathsep.join(entries)


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def is_git_repo(path: Path) -> bool:
    return path.is_dir() and (path / ".git").exists()


def detect_default_branch(repo: Path) -> str:
    ref = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if ref.startswith("origin/"):
        return ref[len("origin/"):]
    for candidate in ("main", "master", "develop"):
        if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{candidate}"):
            return candidate
    current = git(repo, "branch", "--show-current")
    return current or "main"


def list_candidates(repos_root: Path) -> int:
    if not repos_root.is_dir():
        print(f"REPOS_ROOT_MISSING: {repos_root}")
        return 0
    repos = sorted(
        child.name
        for child in repos_root.iterdir()
        if not child.name.startswith(".") and is_git_repo(child)
    )
    print(f"REPOS_ROOT: {repos_root}")
    print(f"LOCAL_REPOS_COUNT: {len(repos)}")
    for name in repos:
        print(f"- {name}")
    return 0


def read_small_config(path: Path, max_lines: int = 20) -> str:
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    return "; ".join(lines[:max_lines])


def inspect_maven(repo: Path) -> list[str]:
    pom = repo / "pom.xml"
    if not pom.is_file():
        return []
    wrapper = "./mvnw" if (repo / "mvnw").is_file() else "mvn"
    text = pom.read_text(encoding="utf-8", errors="replace")
    modules = re.findall(r"<module>\s*([^<\s]+)\s*</module>", text)
    plugins = [
        name for name in ("spotless", "checkstyle", "spotbugs", "enforcer", "jacoco", "surefire", "failsafe")
        if name in text.lower()
    ]
    out = [f"Maven ({wrapper})"]
    if modules:
        out.append(f"  modules ({len(modules)}): {', '.join(modules[:12])}" + (" ..." if len(modules) > 12 else ""))
    if plugins:
        out.append(f"  detected plugins: {', '.join(plugins)}")
    return out


def inspect_gradle(repo: Path) -> list[str]:
    gradle_files = [name for name in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
                    if (repo / name).is_file()]
    if not gradle_files:
        return []
    wrapper = "./gradlew" if (repo / "gradlew").is_file() else "gradle"
    return [f"Gradle ({wrapper}; {', '.join(gradle_files)})"]


def inspect_node(repo: Path) -> list[str]:
    pkg_path = repo / "package.json"
    if not pkg_path.is_file():
        return []
    try:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ["Node (invalid package.json)"]

    pm = pkg.get("packageManager", "")
    if not pm:
        for lock, name in (
            ("pnpm-lock.yaml", "pnpm"),
            ("yarn.lock", "yarn"),
            ("bun.lockb", "bun"),
            ("bun.lock", "bun"),
            ("package-lock.json", "npm"),
        ):
            if (repo / lock).is_file():
                pm = name
                break
    scripts = pkg.get("scripts") or {}
    out = [f"Node.js (package manager: {pm or 'npm'})"]
    if isinstance(scripts, dict) and scripts:
        for k, v in list(scripts.items())[:25]:
            out.append(f"  script `{k}`: {v}")
    return out


def inspect_makefile(repo: Path) -> list[str]:
    makefile = repo / "Makefile"
    if not makefile.is_file():
        return []
    targets: list[str] = []
    for line in makefile.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", line)
        if match and not match.group(1).startswith("."):
            target = match.group(1)
            if target not in targets:
                targets.append(target)
    return [f"Makefile targets: {', '.join(targets[:25])}"] if targets else ["Makefile present"]


def extract_skill_description(md_path: Path) -> str:
    text = md_path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return ""
    lines = match.group(1).splitlines()
    for idx, line in enumerate(lines):
        m = re.match(r"^description[ \t]*:[ \t]*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest in {"|", ">", "|-", ">-", "|+", ">+"}:
            collected: list[str] = []
            for next_line in lines[idx + 1:]:
                if next_line.strip() and not next_line.startswith((" ", "\t")):
                    break
                if next_line.strip():
                    collected.append(next_line.strip())
            desc = " ".join(collected)
        else:
            desc = rest.strip("\"'")
        return re.sub(r"\s+", " ", desc).strip()[:140]
    return ""


def inspect_local_skills(repo: Path) -> list[str]:
    seen: dict[str, tuple[str, str]] = {}
    for rel_dir in (".agents/skills", ".claude/skills", ".opencode/skills", ".opencode/skill"):
        sdir = repo / rel_dir
        if not sdir.is_dir():
            continue
        for child in sorted(sdir.iterdir()):
            if child.name.startswith("."):
                continue
            if child.is_dir() and (child / "SKILL.md").is_file():
                skill_id = child.name
                rel_path = (child / "SKILL.md").relative_to(repo).as_posix()
                desc = extract_skill_description(child / "SKILL.md")
                seen.setdefault(skill_id, (rel_path, desc))
            elif child.is_file() and child.suffix == ".md" and child.name != "SKILL.md":
                skill_id = child.stem
                rel_path = child.relative_to(repo).as_posix()
                desc = extract_skill_description(child)
                seen.setdefault(skill_id, (rel_path, desc))
    out: list[str] = []
    for skill_id in sorted(seen):
        rel_path, desc = seen[skill_id]
        suffix = f" — {desc}" if desc else ""
        out.append(f"- `{skill_id}` (`{rel_path}`){suffix}")
    return out


def inspect_other_stacks(repo: Path) -> list[str]:
    notes: list[str] = []
    if (repo / "pyproject.toml").is_file():
        notes.append("Python (pyproject.toml)")
    elif (repo / "requirements.txt").is_file():
        notes.append("Python (requirements.txt)")
    if (repo / "go.mod").is_file():
        notes.append("Go (go.mod)")
    if (repo / "Cargo.toml").is_file():
        notes.append("Rust (Cargo.toml)")
    return notes


def inspect_repository(repo: Path) -> str:
    tracked_root = set(git(repo, "ls-files").splitlines())

    remote_url = git(repo, "remote", "get-url", "origin") or "(no origin remote)"
    default_branch = detect_default_branch(repo)

    toolchains: list[str] = []
    for fname in (".sdkmanrc", ".nvmrc", ".node-version", ".python-version", ".tool-versions"):
        fpath = repo / fname
        if fpath.is_file():
            toolchains.append(f"- {fname}: {read_small_config(fpath)}")

    doc_candidates = [
        "README.md", "README", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md",
        ".github/copilot-instructions.md", ".circleci/config.yml",
    ]
    found_docs = [rel for rel in doc_candidates if (repo / rel).is_file()]
    for wf in sorted((repo / ".github/workflows").glob("*.y*ml"))[:8] if (repo / ".github/workflows").is_dir() else []:
        found_docs.append(wf.relative_to(repo).as_posix())
    for agent_dir in (".claude/skills", ".agents/skills", ".opencode/skills", ".opencode/skill"):
        if (repo / agent_dir).is_dir():
            found_docs.append(f"{agent_dir}/")

    # Only include tracked root helper scripts so untracked personal scratch scripts are ignored.
    helper_scripts = sorted(
        name for name in tracked_root
        if "/" not in name
        and name.endswith((".sh", ".py"))
        and any(tok in name.lower() for tok in ("build", "test", "lint", "check", "format", "mvn", "gradle"))
    )

    build_lines: list[str] = []
    build_lines.extend(inspect_maven(repo))
    build_lines.extend(inspect_gradle(repo))
    build_lines.extend(inspect_node(repo))
    build_lines.extend(inspect_makefile(repo))
    build_lines.extend(inspect_other_stacks(repo))
    if helper_scripts:
        build_lines.append(f"Tracked helper scripts: {', '.join(helper_scripts)}")

    local_skills = inspect_local_skills(repo)

    lines = [
        f"NAME: {repo.name}",
        f"LOCAL_PATH: {repo}",
        f"REMOTE_URL: {remote_url}",
        f"DEFAULT_BRANCH: {default_branch}",
        "",
        "TOOLCHAIN_FILES:",
        *(toolchains or ["- None"]),
        "",
        "DOCUMENTATION_AND_GUIDANCE_FILES:",
        *([f"- {d}" for d in found_docs] or ["- None"]),
        "",
        "LOCAL_SKILLS:",
        *(local_skills or ["- None"]),
        "",
        "BUILD_AND_STACK_SIGNALS:",
        *([f"- {b}" if not b.startswith("  ") else b for b in build_lines] or ["- None detected"]),
    ]
    return "\n".join(lines) + "\n"


def resolve_repo_path(target: str, repos_root: str | None) -> Path:
    direct = Path(target).expanduser()
    if is_git_repo(direct):
        return direct.resolve()
    if repos_root:
        candidate = Path(repos_root).expanduser() / target
        if is_git_repo(candidate):
            return candidate.resolve()
    raise ValueError(f"Git repository not found at {target!r}" + (f" or inside {repos_root}" if repos_root else ""))


def main(argv: list[str] | None = None) -> int:
    ensure_tool_path()
    parser = argparse.ArgumentParser(description="Inspect local Git repositories for repos.md.")
    parser.add_argument("target", nargs="?", help="Repository path or short name inside --repos-root")
    parser.add_argument("--repos-root", help="Root folder containing local Git repositories")
    parser.add_argument("--list-candidates", metavar="REPOS_ROOT", help="List Git repos inside REPOS_ROOT")
    args = parser.parse_args(argv)

    try:
        if args.list_candidates:
            return list_candidates(Path(args.list_candidates).expanduser().resolve())
        if not args.target:
            parser.error("Provide a repository path/name or --list-candidates <dir>")
        repo = resolve_repo_path(args.target, args.repos_root)
        print(inspect_repository(repo), end="")
        return 0
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
