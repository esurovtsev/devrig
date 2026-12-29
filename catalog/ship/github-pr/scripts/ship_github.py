#!/usr/bin/env python3
"""Helper for inspecting task checkouts, syncing base branches, and publishing GitHub PRs."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROTECTED_BRANCHES = {"main", "master", "develop", "production"}
TITLE_LINE_RE = re.compile(r"^(?:#+\s*)?Title:\s*(.+?)\s*$", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")


class ShipError(Exception):
    def __init__(self, step: str, message: str, hint: str = "", stderr: str = "") -> None:
        super().__init__(message)
        self.step = step
        self.message = message
        self.hint = hint
        self.stderr = stderr


def enriched_env() -> dict[str, str]:
    env = dict(os.environ)
    extra = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin")]
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for directory in extra:
        if directory not in parts and Path(directory).is_dir():
            parts.append(directory)
    env["PATH"] = os.pathsep.join(parts)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def resolve_gh_bin(explicit: str | None = None) -> str:
    candidate = explicit or os.environ.get("DEVRIG_GH_BIN")
    if candidate:
        return candidate
    env = enriched_env()
    found = shutil.which("gh", path=env.get("PATH"))
    if not found:
        raise ShipError(
            step="locate_gh",
            message="GitHub CLI ('gh') not found in PATH.",
            hint="Install GitHub CLI (brew install gh) and run 'gh auth login'.",
        )
    return found


def run_cmd(
    argv: list[str],
    *,
    cwd: Path,
    step: str,
    check: bool = True,
    hint: str = "",
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=enriched_env(),
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise ShipError(
            step=step,
            message=f"Command failed (exit {proc.returncode}): {' '.join(argv)}",
            hint=hint,
            stderr=(proc.stderr or proc.stdout).strip(),
        )
    return proc


def detect_base_branch(repo: Path, explicit_base: str | None) -> str:
    if explicit_base:
        return explicit_base.strip()
    sym = run_cmd(["git", "symbolic-ref", "refs/remotes/origin/HEAD"], cwd=repo, step="detect_base", check=False)
    if sym.returncode == 0 and sym.stdout.strip().startswith("refs/remotes/origin/"):
        return sym.stdout.strip().removeprefix("refs/remotes/origin/")
    for candidate in ("main", "master"):
        ref = run_cmd(
            ["git", "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{candidate}"],
            cwd=repo,
            step="detect_base",
            check=False,
        )
        if ref.returncode == 0:
            return candidate
    return "main"


def ensure_git_checkout(repo: Path) -> str:
    if not repo.is_dir() or not (repo / ".git").exists():
        raise ShipError(
            step="validate_repo",
            message=f"Not a Git repository or worktree: {repo}",
            hint="Pass the checkout path under workspaces/<slug>/<repo>.",
        )
    branch = run_cmd(["git", "branch", "--show-current"], cwd=repo, step="current_branch").stdout.strip()
    if not branch:
        raise ShipError(
            step="current_branch",
            message=f"Repository at {repo} is on a detached HEAD.",
            hint="Check out the task branch before preparing or publishing a PR.",
        )
    if branch in PROTECTED_BRANCHES:
        raise ShipError(
            step="protected_branch",
            message=f"Refusing to ship directly from protected branch {branch!r}.",
            hint="Switch to a dedicated task branch first.",
        )
    return branch


def parse_pr_file(pr_file: Path) -> tuple[str, str]:
    if not pr_file.is_file():
        raise ShipError(
            step="read_pr_file",
            message=f"PR draft file not found: {pr_file}",
            hint="Create tasks/<slug>/pr-<repo>.md starting with '# Title: <summary>' first.",
        )
    raw_lines = pr_file.read_text(encoding="utf-8").splitlines()
    title = ""
    body_start_idx = 0
    for idx, line in enumerate(raw_lines):
        if not line.strip():
            continue
        match = TITLE_LINE_RE.match(line)
        if not match:
            raise ShipError(
                step="parse_pr_file",
                message=f"First non-empty line in {pr_file} must be '# Title: <PR title>'.",
                hint="Start the file with '# Title: Short imperative summary', followed by the PR body.",
            )
        title = match.group(1).strip()
        body_start_idx = idx + 1
        break

    if not title:
        raise ShipError(
            step="parse_pr_file",
            message=f"PR draft file {pr_file} has an empty title.",
            hint="Provide a non-empty '# Title: ...' line at the top of the file.",
        )

    body = "\n".join(raw_lines[body_start_idx:]).strip()
    if not body:
        raise ShipError(
            step="parse_pr_file",
            message=f"PR draft file {pr_file} has an empty body.",
            hint="Fill out the PR sections below the '# Title:' line.",
        )

    leftover = PLACEHOLDER_RE.findall(f"{title}\n{body}")
    if leftover:
        raise ShipError(
            step="parse_pr_file",
            message=f"Unreplaced template placeholder(s) in {pr_file}: {', '.join(sorted(set(leftover)))}",
            hint="Replace all {{...}} placeholders in the PR draft file before publishing.",
        )
    return title, body + "\n"


def query_existing_open_pr(repo: Path, branch: str, gh_bin: str) -> dict | None:
    proc = run_cmd(
        [
            gh_bin,
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "open",
            "--json",
            "number,url,title,isDraft,baseRefName",
        ],
        cwd=repo,
        step="query_existing_pr",
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        items = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    if not items:
        return None
    if len(items) > 1:
        urls = ", ".join(str(item.get("url", "")) for item in items)
        raise ShipError(
            step="query_existing_pr",
            message=f"Multiple open PRs found for head branch {branch!r}: {urls}",
            hint="Resolve the duplicate open PRs manually before publishing.",
        )
    return items[0]


def ahead_behind(repo: Path, base_ref: str) -> tuple[int, int]:
    proc = run_cmd(
        ["git", "rev-list", "--left-right", "--count", f"{base_ref}...HEAD"],
        cwd=repo,
        step="count_commits",
        hint=f"Ensure '{base_ref}' exists locally (try git fetch origin).",
    )
    parts = proc.stdout.strip().split()
    behind = int(parts[0])
    ahead = int(parts[1])
    return ahead, behind


def cmd_inspect(repo: Path, base_arg: str | None, gh_bin_arg: str | None) -> int:
    branch = ensure_git_checkout(repo)
    base = detect_base_branch(repo, base_arg)
    base_ref = f"origin/{base}"
    status_lines = run_cmd(["git", "status", "--porcelain"], cwd=repo, step="git_status").stdout.strip()
    dirty = bool(status_lines)
    ahead, behind = ahead_behind(repo, base_ref)

    if ahead == 0 and not dirty:
        print("STATUS=SKIP_NO_COMMITS")
        print(f"REPO={repo.name}")
        print(f"BRANCH={branch}")
        print(f"BASE={base}")
        print(f"BEHIND={behind}")
        return 0

    commits = run_cmd(["git", "log", "--oneline", f"{base_ref}..HEAD"], cwd=repo, step="git_log").stdout.strip()
    existing_pr = None
    try:
        gh_bin = resolve_gh_bin(gh_bin_arg)
        existing_pr = query_existing_open_pr(repo, branch, gh_bin)
    except ShipError:
        existing_pr = None

    print("STATUS=DIRTY" if dirty else "STATUS=READY_TO_DRAFT")
    print(f"REPO={repo.name}")
    print(f"BRANCH={branch}")
    print(f"BASE={base}")
    print(f"AHEAD={ahead}")
    print(f"BEHIND={behind}")
    if existing_pr:
        state_str = "DRAFT" if existing_pr.get("isDraft") else "OPEN"
        print(f"EXISTING_PR=#{existing_pr['number']} ({state_str}) {existing_pr['url']}")
    else:
        print("EXISTING_PR=none")
    if dirty:
        print("--- UNCOMMITTED_CHANGES ---")
        print(status_lines)
    if commits:
        print("--- COMMITS ---")
        print(commits)
    return 0


def cmd_publish(
    repo: Path,
    pr_file: Path,
    base_arg: str | None,
    ready: bool,
    update_body: bool,
    gh_bin_arg: str | None,
) -> int:
    branch = ensure_git_checkout(repo)
    base = detect_base_branch(repo, base_arg)
    base_ref = f"origin/{base}"

    status_lines = run_cmd(["git", "status", "--porcelain"], cwd=repo, step="check_clean").stdout.strip()
    if status_lines:
        raise ShipError(
            step="check_clean",
            message=f"Working tree in {repo} has uncommitted or untracked files:\n{status_lines}",
            hint="Commit or clean local changes first so the pushed PR matches the local checkout.",
        )

    ahead, _behind = ahead_behind(repo, base_ref)
    if ahead == 0:
        raise ShipError(
            step="check_ahead",
            message=f"Branch {branch!r} has 0 commits ahead of {base_ref}.",
            hint="Skip repositories with zero commits ahead of the base branch.",
        )

    title, body = parse_pr_file(pr_file)
    gh_bin = resolve_gh_bin(gh_bin_arg)

    existing = query_existing_open_pr(repo, branch, gh_bin)
    if existing and existing.get("baseRefName") and existing["baseRefName"] != base:
        raise ShipError(
            step="check_existing_base",
            message=(
                f"Existing PR #{existing['number']} targets base {existing['baseRefName']!r}, "
                f"which differs from requested base {base!r}."
            ),
            hint="Verify the intended base branch before updating or retargeting.",
        )

    run_cmd(
        ["git", "push", "-u", "origin", f"HEAD:refs/heads/{branch}"],
        cwd=repo,
        step="git_push",
        hint="If the remote branch diverged, inspect git status/log — never force-push automatically.",
    )

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as tmp:
        tmp.write(body)
        tmp_body_path = Path(tmp.name)

    try:
        if existing is None:
            create_cmd = [
                gh_bin,
                "pr",
                "create",
                "--base",
                base,
                "--head",
                branch,
                "--title",
                title,
                "--body-file",
                str(tmp_body_path),
            ]
            if not ready:
                create_cmd.append("--draft")
            run_cmd(create_cmd, cwd=repo, step="gh_pr_create")
            action = "CREATED"
        else:
            pr_num = str(existing["number"])
            action = "PUSHED"
            if update_body:
                run_cmd(
                    [
                        gh_bin,
                        "pr",
                        "edit",
                        pr_num,
                        "--title",
                        title,
                        "--body-file",
                        str(tmp_body_path),
                    ],
                    cwd=repo,
                    step="gh_pr_edit",
                )
                action = "UPDATED"
            if ready and existing.get("isDraft"):
                run_cmd([gh_bin, "pr", "ready", pr_num], cwd=repo, step="gh_pr_ready")
                action = "MARKED_READY"
    finally:
        tmp_body_path.unlink(missing_ok=True)

    verified = query_existing_open_pr(repo, branch, gh_bin)
    if not verified:
        raise ShipError(
            step="verify_pr",
            message=f"Push/PR command succeeded, but could not verify open PR for branch {branch!r}.",
            hint="Check 'gh pr status' inside the checkout.",
        )

    pr_state = "DRAFT" if verified.get("isDraft") else "OPEN"
    print("STATUS=OK")
    print(f"ACTION={action}")
    print(f"REPO={repo.name}")
    print(f"BRANCH={branch}")
    print(f"BASE={base}")
    print(f"PR_NUMBER={verified['number']}")
    print(f"PR_STATE={pr_state}")
    print(f"PR_URL={verified['url']}")
    print(f"TITLE={verified.get('title') or title}")
    return 0


def cmd_sync_base(repo: Path, base_arg: str | None, push: bool) -> int:
    branch = ensure_git_checkout(repo)
    base = detect_base_branch(repo, base_arg)
    base_ref = f"origin/{base}"

    status_lines = run_cmd(["git", "status", "--porcelain"], cwd=repo, step="check_clean").stdout.strip()
    if status_lines:
        raise ShipError(
            step="check_clean",
            message=f"Working tree in {repo} is not clean:\n{status_lines}",
            hint="Commit or stash changes before merging the base branch.",
        )

    run_cmd(["git", "fetch", "origin", "--prune"], cwd=repo, step="git_fetch")
    _ahead, behind = ahead_behind(repo, base_ref)
    if behind == 0:
        print("STATUS=ALREADY_UP_TO_DATE")
        print(f"REPO={repo.name}")
        print(f"BRANCH={branch}")
        print(f"BASE={base}")
        return 0

    merge_proc = run_cmd(["git", "merge", "--no-edit", base_ref], cwd=repo, step="git_merge", check=False)
    if merge_proc.returncode != 0:
        conflicts = run_cmd(
            ["git", "diff", "--name-only", "--diff-filter=U"],
            cwd=repo,
            step="list_conflicts",
            check=False,
        ).stdout.strip()
        raise ShipError(
            step="git_merge_conflict",
            message=f"Merging {base_ref} into {branch!r} stopped with conflicts.",
            hint="Resolve the conflicting files in your IDE and commit the merge (or run 'git merge --abort').",
            stderr=conflicts or (merge_proc.stderr or merge_proc.stdout).strip(),
        )

    if push:
        run_cmd(["git", "push", "-u", "origin", f"HEAD:refs/heads/{branch}"], cwd=repo, step="git_push")

    head = run_cmd(["git", "log", "-1", "--oneline"], cwd=repo, step="git_head").stdout.strip()
    print("STATUS=OK")
    print(f"REPO={repo.name}")
    print(f"BRANCH={branch}")
    print(f"MERGED={base_ref}")
    print(f"PUSHED={'yes' if push else 'no'}")
    print(f"HEAD={head}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect checkouts and publish GitHub Pull Requests.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect checkout commit/dirty/PR state before drafting")
    p_ins.add_argument("--repo", required=True, help="Path to repository checkout")
    p_ins.add_argument("--base", help="Base branch name (auto-detected from origin/HEAD when omitted)")
    p_ins.add_argument("--gh-bin", help="Override path to gh binary")

    p_pub = sub.add_parser("publish", help="Push branch and create or update GitHub PR from draft file")
    p_pub.add_argument("--repo", required=True, help="Path to repository checkout")
    p_pub.add_argument("--pr-file", required=True, help="Path to tasks/<slug>/pr-<repo>.md")
    p_pub.add_argument("--base", help="Base branch name (auto-detected from origin/HEAD when omitted)")
    p_pub.add_argument("--ready", action="store_true", help="Create as Ready for review (or mark existing Draft PR ready)")
    p_pub.add_argument("--update-body", action="store_true", help="Update title and body when an open PR already exists")
    p_pub.add_argument("--gh-bin", help="Override path to gh binary")

    p_sync = sub.add_parser("sync-base", help="Fetch and merge origin/<base> into the task branch")
    p_sync.add_argument("--repo", required=True, help="Path to repository checkout")
    p_sync.add_argument("--base", help="Base branch name (auto-detected from origin/HEAD when omitted)")
    p_sync.add_argument("--push", action="store_true", help="Push the merged branch to origin")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            return cmd_inspect(Path(args.repo).resolve(), args.base, args.gh_bin)
        if args.command == "publish":
            return cmd_publish(
                Path(args.repo).resolve(),
                Path(args.pr_file).resolve(),
                args.base,
                args.ready,
                args.update_body,
                args.gh_bin,
            )
        if args.command == "sync-base":
            return cmd_sync_base(Path(args.repo).resolve(), args.base, args.push)
        return 1
    except ShipError as exc:
        print("STATUS=ERROR")
        print(f"STEP={exc.step}")
        print(f"ERROR={exc.message}")
        if exc.stderr:
            print("--- STDERR ---")
            print(exc.stderr)
        if exc.hint:
            print(f"HINT={exc.hint}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
