#!/usr/bin/env python3
"""Stage and create a local Git commit safely with pre-commit hook awareness.

Usage:
    .venv/bin/python <skill_dir>/scripts/commit.py --repo <checkout_dir> -m "<message>" [--path <file> ...]

Behavior:
- Refuses to commit on detached HEAD or on the default branch (main/master).
- Runs `git commit` inside the user's login shell environment so pre-commit
  hooks see the same toolchains (Java, Node, Poetry, pre-commit) as a terminal.
- If a formatting hook modifies tracked/staged files on disk and exits non-zero,
  re-stages the modified files and retries (at most 2 formatter retries).
- If a hook fails without modifying files (real validation error, secret check,
  linter, or broken hook), stops immediately without retrying and prints a
  distilled failure summary + path to the full hook log.
- Never runs `git push` and never passes `--no-verify`.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
HOOK_NOISE_PATTERNS = (
    re.compile(r"\.\.\.+Passed\s*$"),
    re.compile(r"\.\.\.+Skipped\s*$"),
    re.compile(r"^\(no files to check\)Skipped\s*$"),
    re.compile(r"^Running global pre-commit hook"),
    re.compile(r"^SCRIPT_DIR:\s"),
    re.compile(r"^pwd:\s"),
    re.compile(r"^id:\s"),
    re.compile(r"^Delegating to existing repo pre-commit hook"),
    re.compile(r"^Found an existing \.pre-commit-config\.yaml"),
    re.compile(r"^Running pre-commit via "),
)
MAX_FAILURE_LINES = 45
MAX_FORMAT_RETRIES = 2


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


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True)
    if check and proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return proc


def detect_protected_branches(repo: Path) -> set[str]:
    protected = {"main", "master"}
    ref = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False).stdout.strip()
    if ref.startswith("origin/"):
        protected.add(ref[len("origin/"):])
    return protected


def shell_wrapper(command: str) -> list[str]:
    user_shell = os.environ.get("SHELL") or "/bin/sh"
    shell_name = Path(user_shell).name
    rc_prelude = ""
    if shell_name == "zsh":
        rc_prelude = '[ -f "$HOME/.zshrc" ] && source "$HOME/.zshrc" >/dev/null 2>&1 || true; '
    elif shell_name == "bash":
        rc_prelude = '[ -f "$HOME/.bashrc" ] && source "$HOME/.bashrc" >/dev/null 2>&1 || true; '
    return [user_shell, "-lc", rc_prelude + command]


def stage_changes(repo: Path, paths: list[str]) -> None:
    if paths:
        git(repo, "add", "--", *paths)
    else:
        git(repo, "add", "-A")


def unstaged_modified_files(repo: Path, paths: list[str]) -> list[str]:
    args = ["diff", "--name-only"]
    if paths:
        args.extend(["--", *paths])
    out = git(repo, *args, check=False).stdout.strip()
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def run_git_commit_logged(repo: Path, msg_file: Path, log_path: Path, attempt: int) -> int:
    cmd = f"git commit -F {shlex.quote(str(msg_file))}"
    argv = shell_wrapper(cmd)
    mode = "a" if attempt > 0 else "w"
    with log_path.open(mode, encoding="utf-8") as log_file:
        log_file.write(f"=== Attempt {attempt + 1}: {cmd} ===\n")
        log_file.flush()
        proc = subprocess.run(
            argv,
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        return proc.returncode


def distill_hook_failure(log_path: Path) -> list[str]:
    raw = ANSI_ESCAPE_RE.sub("", log_path.read_text(encoding="utf-8", errors="replace"))
    # Focus on the final attempt in the log
    chunks = raw.split("=== Attempt ")
    latest = "=== Attempt " + chunks[-1] if len(chunks) > 1 else raw
    kept: list[str] = []
    for line in latest.splitlines():
        if line.startswith("=== Attempt "):
            continue
        stripped = line.rstrip()
        if not stripped.strip():
            continue
        if any(pat.search(stripped.strip()) for pat in HOOK_NOISE_PATTERNS):
            continue
        kept.append(stripped)
    return kept[-MAX_FAILURE_LINES:]


def main(argv: list[str] | None = None) -> int:
    ensure_tool_path()
    parser = argparse.ArgumentParser(description="Safely stage and create a local Git commit.")
    parser.add_argument("--repo", required=True, help="Path to the repository checkout/worktree")
    parser.add_argument("-m", "--message", required=True, help="Commit message")
    parser.add_argument("--path", action="append", default=[], dest="paths", help="Specific path(s) to stage")
    args = parser.parse_args(argv)

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir() or not (repo / ".git").exists():
        print(f"STATUS=ERROR\nERROR=Not a Git repository root: {repo}", file=sys.stderr)
        return 2

    message = args.message.strip()
    if not message:
        print("STATUS=ERROR\nERROR=Commit message must not be empty.", file=sys.stderr)
        return 2

    try:
        branch = git(repo, "branch", "--show-current").stdout.strip()
        if not branch:
            print("STATUS=ERROR\nERROR=HEAD is detached; switch to a task branch before committing.", file=sys.stderr)
            return 2
        protected = detect_protected_branches(repo)
        if branch in protected:
            print(
                f"STATUS=ERROR\nERROR=Refusing to commit directly on protected branch {branch!r}.",
                file=sys.stderr,
            )
            return 2

        stage_changes(repo, args.paths)
        staged = git(repo, "diff", "--cached", "--name-only").stdout.strip()
        if not staged:
            print("STATUS=NOTHING_TO_COMMIT")
            print(f"REPO={repo.name}")
            print(f"BRANCH={branch}")
            return 0

        log_dir = Path(tempfile.gettempdir()) / "devrig-commit"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{repo.name}-commit-{int(time.time())}.log"

        reformatted: set[str] = set()
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tmp_msg:
            tmp_msg.write(message + "\n")
            msg_file = Path(tmp_msg.name)

        try:
            for attempt in range(MAX_FORMAT_RETRIES + 1):
                rc = run_git_commit_logged(repo, msg_file, log_path, attempt)
                if rc == 0:
                    sha = git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
                    subject = git(repo, "log", "-1", "--pretty=%s").stdout.strip()
                    remaining = git(repo, "status", "--porcelain").stdout.strip()
                    print("STATUS=OK")
                    print(f"REPO={repo.name}")
                    print(f"BRANCH={branch}")
                    print(f"COMMIT={sha}")
                    print(f"SUBJECT={subject}")
                    if reformatted:
                        print(f"REFORMATTED={', '.join(sorted(reformatted))}")
                    print(f"WORKTREE_STATE={'clean' if not remaining else 'has-remaining-changes'}")
                    return 0

                modified_by_hook = unstaged_modified_files(repo, args.paths)
                if modified_by_hook and attempt < MAX_FORMAT_RETRIES:
                    reformatted.update(modified_by_hook)
                    stage_changes(repo, args.paths)
                    continue

                # Real validation error (or formatter did not converge)
                print("STATUS=HOOK_FAILED")
                print(f"REPO={repo.name}")
                print(f"BRANCH={branch}")
                print(f"LOG={log_path}")
                print("--- HOOK FAILURE SUMMARY ---")
                for ln in distill_hook_failure(log_path):
                    print(ln)
                return 1
        finally:
            msg_file.unlink(missing_ok=True)

    except RuntimeError as exc:
        print(f"STATUS=ERROR\nERROR={exc}", file=sys.stderr)
        return 2

    return 1


if __name__ == "__main__":
    sys.exit(main())
