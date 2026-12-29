#!/usr/bin/env python3
"""Deterministic, transparent Git worktree helper for devrig.

Commands:
    worktree.py create --base-repo <path> --dest <path> --branch <slug> [--offline]
    worktree.py status <dest>
    worktree.py remove <dest> [--delete-branch]

Performs zero silent force/destructive actions: if any step fails, prints the
completed steps, the failing step name, the exact git command, stderr, and a
practical hint so the agent and developer can decide what to do.
"""

from __future__ import annotations

import argparse
import os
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


class StepFailure(Exception):
    def __init__(self, step: str, message: str, command: list[str] | None = None, stderr: str = "", hint: str = ""):
        super().__init__(message)
        self.step = step
        self.message = message
        self.command = command or []
        self.stderr = stderr.strip()
        self.hint = hint


def run_git(cwd: Path, *args: str, step: str, check: bool = True, hint: str = "") -> subprocess.CompletedProcess[str]:
    cmd = ["git", *args]
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if check and proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        raise StepFailure(
            step=step,
            message=f"Git command failed during '{step}'",
            command=["git", "-C", str(cwd), *args],
            stderr=detail,
            hint=hint,
        )
    return proc


def ref_exists(cwd: Path, ref: str) -> bool:
    return run_git(cwd, "rev-parse", "--verify", "--quiet", ref, step="ref_check", check=False).returncode == 0


def detect_default_branch(repo: Path) -> str:
    proc = run_git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", step="default_branch", check=False)
    ref = proc.stdout.strip()
    if ref.startswith("origin/"):
        return ref[len("origin/"):]
    for candidate in ("main", "master", "develop"):
        if ref_exists(repo, f"refs/remotes/origin/{candidate}"):
            return candidate
    for candidate in ("main", "master", "develop"):
        if ref_exists(repo, f"refs/heads/{candidate}"):
            return candidate
    raise StepFailure(
        step="default_branch",
        message=f"Could not determine default branch in {repo}",
        hint="Ensure 'origin' remote exists and has been fetched at least once.",
    )


def list_checked_out_branches(repo: Path) -> dict[str, Path]:
    """Return {branch_name: worktree_path} across the base repo and all its worktrees."""
    proc = run_git(repo, "worktree", "list", "--porcelain", step="worktree_list")
    checked_out: dict[str, Path] = {}
    current_path: Path | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            current_path = Path(line[len("worktree "):].strip()).resolve()
        elif line.startswith("branch refs/heads/") and current_path is not None:
            branch = line[len("branch refs/heads/"):].strip()
            checked_out[branch] = current_path
    return checked_out


def validate_new_branch_name(branch: str) -> None:
    non_hyphen = branch.replace("-", "")
    if len(branch) > 35 or len(non_hyphen) > 29:
        raise StepFailure(
            step="validate_branch_length",
            message=(
                f"New branch name {branch!r} is too long ({len(branch)} chars total, "
                f"{len(non_hyphen)} non-hyphen chars; max 35 total and 29 non-hyphen)."
            ),
            hint="Shorten the branch slug (<= 35 chars total and <= 29 chars without hyphens) so CI/CD certificate and ingress limits are satisfied.",
        )


def common_git_dir(worktree_path: Path) -> Path:
    proc = run_git(worktree_path, "rev-parse", "--git-common-dir", step="common_dir")
    raw = Path(proc.stdout.strip())
    return (worktree_path / raw).resolve() if not raw.is_absolute() else raw.resolve()


def cmd_create(base_repo: Path, dest: Path, branch: str, offline: bool) -> int:
    if not base_repo.is_dir() or not (base_repo / ".git").exists():
        raise StepFailure(
            step="validate_base_repo",
            message=f"Base repository not found or not a Git repo: {base_repo}",
            hint="Verify the repository's Local path in repos.md or clone it into repos_root first.",
        )

    base_common = common_git_dir(base_repo)

    # 1. Idempotent check if destination already exists
    if dest.exists():
        if (dest / ".git").exists():
            dest_common = common_git_dir(dest)
            cur_branch = run_git(dest, "branch", "--show-current", step="inspect_dest", check=False).stdout.strip()
            dirty = bool(run_git(dest, "status", "--porcelain", step="inspect_dest", check=False).stdout.strip())
            head = run_git(dest, "log", "-1", "--oneline", step="inspect_dest", check=False).stdout.strip()
            if dest_common == base_common and cur_branch == branch:
                print("STATUS=OK")
                print(f"[ok] worktree already exists at {dest} (branch: {cur_branch}, {'dirty' if dirty else 'clean'})")
                print(f"HEAD: {head}")
                return 0
            raise StepFailure(
                step="check_dest",
                message=f"Destination {dest} already exists on branch {cur_branch or '(detached)'!r} (expected {branch!r})",
                hint="Inspect the existing directory before reusing or removing it.",
            )
        if any(dest.iterdir()):
            raise StepFailure(
                step="check_dest",
                message=f"Destination {dest} already exists and is a non-empty non-Git directory",
                hint="Inspect the directory manually; refusing to overwrite existing files.",
            )

    # Prune stale worktree metadata first (safe no-op if all paths still exist)
    run_git(base_repo, "worktree", "prune", step="prune_stale_worktrees", check=False)

    # 2. Fetch origin (unless --offline)
    has_origin = bool(run_git(base_repo, "remote", "get-url", "origin", step="check_origin", check=False).stdout.strip())
    if has_origin and not offline:
        run_git(
            base_repo,
            "fetch",
            "origin",
            "--prune",
            step="fetch_origin",
            hint="Check network/VPN/SSH access, or re-run with --offline if the developer approves using cached local refs.",
        )
        run_git(base_repo, "remote", "set-head", "origin", "-a", step="set_origin_head", check=False)
        print("[ok] fetched latest refs from origin")
    elif offline:
        print("[info] --offline set: skipped git fetch origin")
    else:
        print("[info] no 'origin' remote configured: using local branches")

    default_branch = detect_default_branch(base_repo)
    checked_out = list_checked_out_branches(base_repo)

    # 3. Fast-forward local default branch ref when it is not checked out anywhere
    if has_origin and not offline and ref_exists(base_repo, f"refs/remotes/origin/{default_branch}"):
        if default_branch not in checked_out:
            ff = run_git(
                base_repo,
                "fetch",
                "origin",
                f"{default_branch}:{default_branch}",
                step="fast_forward_local_default",
                check=False,
            )
            if ff.returncode == 0:
                print(f"[ok] fast-forwarded local '{default_branch}' to 'origin/{default_branch}'")
            else:
                print(f"[info] local '{default_branch}' has diverged from origin — left untouched; using 'origin/{default_branch}'")
        else:
            print(
                f"[info] local '{default_branch}' is checked out at {checked_out[default_branch]} "
                f"— left untouched; branching from 'origin/{default_branch}'"
            )

    # 4. Ensure target branch is not already checked out in another worktree
    if branch in checked_out:
        raise StepFailure(
            step="check_branch_available",
            message=f"Branch {branch!r} is already checked out at {checked_out[branch]}",
            hint="Git allows a branch to be checked out in only one worktree at a time. "
                 "Either work in that checkout, switch that checkout to another branch, or pick a different branch name.",
        )

    dest.parent.mkdir(parents=True, exist_ok=True)

    # 5. Create the worktree
    if ref_exists(base_repo, f"refs/heads/{branch}"):
        run_git(base_repo, "worktree", "add", str(dest), branch, step="worktree_add_existing_local")
        mode_msg = f"attached existing local branch '{branch}'"
    elif has_origin and ref_exists(base_repo, f"refs/remotes/origin/{branch}"):
        run_git(
            base_repo,
            "worktree",
            "add",
            "--track",
            "-b",
            branch,
            str(dest),
            f"origin/{branch}",
            step="worktree_add_existing_remote",
        )
        mode_msg = f"checked out existing remote branch 'origin/{branch}'"
    else:
        validate_new_branch_name(branch)
        start_point = f"origin/{default_branch}" if (has_origin and ref_exists(base_repo, f"refs/remotes/origin/{default_branch}")) else default_branch
        run_git(
            base_repo,
            "worktree",
            "add",
            "--no-track",
            "-b",
            branch,
            str(dest),
            start_point,
            step="worktree_add_new_branch",
        )
        mode_msg = f"created new branch '{branch}' from '{start_point}' (--no-track)"

    head = run_git(dest, "log", "-1", "--oneline", step="read_head").stdout.strip()
    print("STATUS=OK")
    print(f"[ok] {mode_msg}")
    print(f"WORKTREE: {dest}")
    print(f"BRANCH: {branch}")
    print(f"HEAD: {head}")
    return 0


def cmd_status(dest: Path) -> int:
    if not dest.is_dir() or not (dest / ".git").exists():
        raise StepFailure(step="status", message=f"No Git worktree found at {dest}")
    branch = run_git(dest, "branch", "--show-current", step="status", check=False).stdout.strip() or "(detached)"
    head = run_git(dest, "log", "-1", "--oneline", step="status", check=False).stdout.strip()
    upstream = run_git(
        dest, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", step="status", check=False
    ).stdout.strip() or "none"
    dirty_lines = run_git(dest, "status", "--porcelain", step="status", check=False).stdout.splitlines()
    print("STATUS=OK")
    print(f"WORKTREE: {dest}")
    print(f"BRANCH: {branch}")
    print(f"UPSTREAM: {upstream}")
    print(f"HEAD: {head}")
    print(f"STATE: {'dirty (' + str(len(dirty_lines)) + ' file(s))' if dirty_lines else 'clean'}")
    return 0


def cmd_remove(dest: Path, delete_branch: bool) -> int:
    if not dest.exists():
        print(f"STATUS=OK\n[ok] {dest} does not exist (already removed)")
        return 0
    if not (dest / ".git").exists():
        raise StepFailure(
            step="validate_worktree",
            message=f"{dest} is not a Git worktree",
            hint="Refusing to delete a non-Git directory.",
        )

    dirty = run_git(dest, "status", "--porcelain", step="check_clean").stdout.strip()
    if dirty:
        raise StepFailure(
            step="check_clean",
            message=f"Worktree at {dest} has uncommitted or untracked changes:\n{dirty}",
            hint="Commit, stash, or clean the changes first so no local work is lost.",
        )

    branch = run_git(dest, "branch", "--show-current", step="read_branch", check=False).stdout.strip()
    head_sha = run_git(dest, "rev-parse", "HEAD", step="read_head").stdout.strip()
    common_dir = common_git_dir(dest)
    admin_root = common_dir.parent if common_dir.name == ".git" else common_dir

    if delete_branch and branch:
        contained = run_git(admin_root, "branch", "-r", "--contains", head_sha, step="check_pushed", check=False).stdout.strip()
        if not contained:
            raise StepFailure(
                step="check_pushed",
                message=f"HEAD {head_sha[:10]} on branch {branch!r} is not present on any remote branch",
                hint="Push the branch first, or omit --delete-branch so the local branch commits are preserved.",
            )

    run_git(admin_root, "worktree", "remove", str(dest), step="worktree_remove")
    print("STATUS=OK")
    print(f"[ok] removed worktree {dest}")

    if delete_branch and branch:
        run_git(admin_root, "branch", "-D", branch, step="delete_branch")
        print(f"[ok] deleted local branch '{branch}'")

    # Clean up empty parent <slug> folder if nothing else is inside it
    parent = dest.parent
    try:
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    ensure_tool_path()
    parser = argparse.ArgumentParser(description="Manage Git worktrees for devrig tasks.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Create or reuse a task worktree")
    p_create.add_argument("--base-repo", required=True, help="Path to local base Git repository")
    p_create.add_argument("--dest", required=True, help="Destination worktree directory")
    p_create.add_argument("--branch", required=True, help="Task branch name")
    p_create.add_argument("--offline", action="store_true", help="Skip git fetch origin")

    p_status = sub.add_parser("status", help="Inspect a worktree")
    p_status.add_argument("dest", help="Worktree directory")

    p_remove = sub.add_parser("remove", help="Safely remove a clean worktree")
    p_remove.add_argument("dest", help="Worktree directory")
    p_remove.add_argument("--delete-branch", action="store_true", help="Also delete local branch if pushed/merged")

    args = parser.parse_args(argv)

    try:
        if args.command == "create":
            return cmd_create(
                Path(args.base_repo).expanduser().resolve(),
                Path(args.dest).expanduser().resolve(),
                args.branch.strip(),
                args.offline,
            )
        if args.command == "status":
            return cmd_status(Path(args.dest).expanduser().resolve())
        return cmd_remove(Path(args.dest).expanduser().resolve(), args.delete_branch)
    except StepFailure as err:
        print("STATUS=ERROR", file=sys.stderr)
        print(f"STEP: {err.step}", file=sys.stderr)
        print(f"ERROR: {err.message}", file=sys.stderr)
        if err.command:
            print(f"COMMAND: {' '.join(err.command)}", file=sys.stderr)
        if err.stderr:
            print(f"GIT_STDERR:\n{err.stderr}", file=sys.stderr)
        if err.hint:
            print(f"HINT: {err.hint}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
