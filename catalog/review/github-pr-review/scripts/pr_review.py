#!/usr/bin/env python3
"""Fetch GitHub PR review metadata/threads and sync local review checkouts across rounds."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PR_URL_RE = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)")
REMOTE_RE = re.compile(r"github\.com[:/]([^/]+)/([^/.]+?)(?:\.git)?$")
TICKET_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d+)\b")
AI_PROMPT_DETAILS_RE = re.compile(
    r"<details>\s*<summary>\s*(?:Prompt To Fix With AI|Fix with agent prompt)\s*</summary>.*?</details>",
    re.IGNORECASE | re.DOTALL,
)
HTML_BADGE_LINK_RE = re.compile(r"<a\b[^>]*>\s*<img\b[^>]*>\s*</a>", re.IGNORECASE)
HTML_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)

GRAPHQL_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      number
      title
      body
      url
      state
      isDraft
      reviewDecision
      additions
      deletions
      changedFiles
      author {
        login
      }
      headRefName
      headRefOid
      baseRefName
      files(first: 100) {
        nodes {
          path
          additions
          deletions
          changeType
        }
      }
      reviewThreads(first: 100) {
        nodes {
          id
          isResolved
          isOutdated
          path
          line
          originalLine
          comments(first: 30) {
            nodes {
              databaseId
              author {
                login
                __typename
              }
              body
              createdAt
              url
            }
          }
        }
      }
      reviews(first: 50) {
        nodes {
          databaseId
          state
          author {
            login
            __typename
          }
          body
          submittedAt
          url
        }
      }
      comments(first: 50) {
        nodes {
          databaseId
          author {
            login
            __typename
          }
          body
          createdAt
          url
        }
      }
    }
  }
}
""".strip()


class ReviewError(Exception):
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
        raise ReviewError(
            step="locate_gh",
            message="GitHub CLI ('gh') not found in PATH.",
            hint="Install GitHub CLI (brew install gh) and run 'gh auth login'.",
        )
    return found


def run_cmd(argv: list[str], *, cwd: Path, step: str, check: bool = True, hint: str = "") -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=enriched_env(),
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise ReviewError(
            step=step,
            message=f"Command failed (exit {proc.returncode}): {' '.join(argv)}",
            hint=hint,
            stderr=(proc.stderr or proc.stdout).strip(),
        )
    return proc


def clean_text(raw: str) -> str:
    cleaned = AI_PROMPT_DETAILS_RE.sub("", raw or "")
    cleaned = HTML_BADGE_LINK_RE.sub("", cleaned)
    cleaned = HTML_IMG_RE.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


BRANCH_TICKET_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9]{1,9}-\d+)(?:-|$)")


def detect_tickets(title: str, head_branch: str, body: str) -> list[str]:
    seen: list[str] = []
    for match in TICKET_KEY_RE.findall(f"{title or ''}\n{body or ''}"):
        if match.startswith("NOJIRA"):
            continue
        if match not in seen:
            seen.append(match)
    branch_match = BRANCH_TICKET_RE.match((head_branch or "").strip())
    if branch_match:
        key = branch_match.group(1).upper()
        if not key.startswith("NOJIRA") and key not in seen:
            seen.append(key)
    return seen


def resolve_target(pr_arg: str, repo: Path | None) -> tuple[str, str, int]:
    url_match = PR_URL_RE.search(pr_arg.strip())
    if url_match:
        return url_match.group(1), url_match.group(2), int(url_match.group(3))

    cleaned_num = pr_arg.strip().lstrip("#")
    if not cleaned_num.isdigit() or repo is None:
        raise ReviewError(
            step="parse_pr",
            message=f"Pass a full GitHub PR URL (https://github.com/owner/repo/pull/N) or --repo with PR number; got {pr_arg!r}.",
        )
    if not repo.is_dir() or not (repo / ".git").exists():
        raise ReviewError(step="validate_repo", message=f"Not a Git repository: {repo}")

    remote_url = run_cmd(["git", "remote", "get-url", "origin"], cwd=repo, step="read_origin").stdout.strip()
    rem_match = REMOTE_RE.search(remote_url)
    if not rem_match:
        raise ReviewError(step="parse_origin", message=f"Could not parse GitHub owner/repo from {remote_url!r}")
    return rem_match.group(1), rem_match.group(2), int(cleaned_num)


def format_author(author_obj: dict | None) -> str:
    if not author_obj:
        return "ghost (User)"
    login = author_obj.get("login") or "unknown"
    kind = author_obj.get("__typename") or "User"
    return f"{login} ({kind})"


def cmd_fetch(pr_arg: str, repo_arg: str | None, gh_bin_arg: str | None) -> int:
    gh_bin = resolve_gh_bin(gh_bin_arg)
    repo = Path(repo_arg).resolve() if repo_arg else None
    cwd = repo if (repo and repo.is_dir()) else Path.cwd()
    owner, name, number = resolve_target(pr_arg, repo)

    proc = run_cmd(
        [
            gh_bin,
            "api",
            "graphql",
            "-F",
            f"owner={owner}",
            "-F",
            f"name={name}",
            "-F",
            f"number={number}",
            "-f",
            f"query={GRAPHQL_QUERY}",
        ],
        cwd=cwd,
        step="graphql_fetch",
    )
    payload = json.loads(proc.stdout)
    pr = ((payload.get("data") or {}).get("repository") or {}).get("pullRequest")
    if not pr:
        raise ReviewError(step="graphql_fetch", message=f"Pull request {owner}/{name}#{number} not found.")

    state_label = "DRAFT" if pr.get("isDraft") else pr.get("state", "OPEN")
    author_login = ((pr.get("author") or {}).get("login")) or "unknown"
    head_branch = pr.get("headRefName") or f"pr-{number}"
    head_oid = pr.get("headRefOid") or ""
    base_branch = pr.get("baseRefName") or "main"
    tickets = detect_tickets(pr.get("title", ""), head_branch, pr.get("body", ""))

    print("STATUS=OK")
    print(f"OWNER={owner}")
    print(f"REPO_NAME={name}")
    print(f"PR=#{pr['number']} ({state_label})")
    print(f"AUTHOR={author_login}")
    print(f"TITLE={pr.get('title', '')}")
    print(f"URL={pr.get('url', '')}")
    print(f"HEAD_BRANCH={head_branch}")
    print(f"HEAD_SHA={head_oid}")
    print(f"SHORT_SHA={head_oid[:10]}")
    print(f"BASE_BRANCH={base_branch}")
    print(f"REVIEW_DECISION={pr.get('reviewDecision') or 'NONE'}")
    print(f"DIFF_STATS=+{pr.get('additions', 0)} -{pr.get('deletions', 0)} across {pr.get('changedFiles', 0)} file(s)")
    print(f"DETECTED_TICKETS={','.join(tickets) if tickets else 'none'}")

    body = clean_text(pr.get("body") or "")
    print("\n=== PR DESCRIPTION ===")
    print(body if body else "(empty)")

    files = ((pr.get("files") or {}).get("nodes")) or []
    if files:
        print("\n=== CHANGED FILES ===")
        for f_node in files:
            print(
                f"  [{f_node.get('changeType', 'MODIFIED')}] {f_node.get('path')} "
                f"(+{f_node.get('additions', 0)} -{f_node.get('deletions', 0)})"
            )

    threads = ((pr.get("reviewThreads") or {}).get("nodes")) or []
    unresolved = [t for t in threads if not t.get("isResolved")]
    resolved = [t for t in threads if t.get("isResolved")]
    if unresolved:
        print(f"\n=== EXISTING UNRESOLVED THREADS ({len(unresolved)}) ===")
        for idx, thread in enumerate(unresolved, start=1):
            comments = ((thread.get("comments") or {}).get("nodes")) or []
            if not comments:
                continue
            root = comments[0]
            line_no = thread.get("line") or thread.get("originalLine") or "?"
            print(
                f"\n[THREAD #{idx}] path={thread.get('path')}:{line_no} "
                f"by {format_author(root.get('author'))} url={root.get('url', '')}"
            )
            for b_line in clean_text(root.get("body", "")).splitlines():
                print(f"  {b_line}")

    if resolved:
        print(f"\n=== EXISTING RESOLVED THREADS ({len(resolved)}) ===")
        for idx, thread in enumerate(resolved, start=1):
            comments = ((thread.get("comments") or {}).get("nodes")) or []
            if not comments:
                continue
            root = comments[0]
            last = comments[-1]
            line_no = thread.get("line") or thread.get("originalLine") or "?"
            root_first = (clean_text(root.get("body", "")).splitlines() or [""])[0][:140]
            outcome = ""
            if len(comments) > 1:
                last_first = (clean_text(last.get("body", "")).splitlines() or [""])[0][:140]
                outcome = f" -> latest by {format_author(last.get('author'))}: {last_first}"
            print(f"  [RESOLVED #{idx}] {thread.get('path')}:{line_no} — {root_first}{outcome}")

    human_comments = [
        c for c in (((pr.get("comments") or {}).get("nodes")) or [])
        if (c.get("author") or {}).get("__typename") != "Bot" and clean_text(c.get("body") or "")
    ]
    if human_comments:
        print("\n=== HUMAN PR COMMENTS ===")
        for c in human_comments:
            print(f"\n[COMMENT] by {format_author(c.get('author'))} at {c.get('createdAt', '')}:")
            for b_line in clean_text(c.get("body", "")).splitlines():
                print(f"  {b_line}")

    return 0


def cmd_sync_checkout(repo: Path, pr_num: int, prev_sha: str | None) -> int:
    if not repo.is_dir() or not (repo / ".git").exists():
        raise ReviewError(
            step="validate_repo",
            message=f"Checkout directory not found or not a Git repo: {repo}",
            hint="Prepare workspaces/<slug>/<repo> via the workspace phase first.",
        )

    dirty = run_cmd(["git", "status", "--porcelain"], cwd=repo, step="check_clean").stdout.strip()
    if dirty:
        raise ReviewError(
            step="check_clean",
            message=f"Review checkout at {repo} has uncommitted local files:\n{dirty}",
            hint="Clean or stash local files before syncing to the latest PR commit.",
        )

    run_cmd(["git", "fetch", "origin", "--prune"], cwd=repo, step="fetch_origin")
    run_cmd(["git", "fetch", "origin", f"pull/{pr_num}/head"], cwd=repo, step="fetch_pr_head")
    target_sha = run_cmd(["git", "rev-parse", "FETCH_HEAD"], cwd=repo, step="rev_parse_head").stdout.strip()

    # Reset the clean review worktree branch/HEAD to exact PR commit (handles rebases & forks cleanly)
    run_cmd(["git", "reset", "--hard", target_sha], cwd=repo, step="sync_to_pr_head")

    print("STATUS=OK")
    print(f"REPO={repo.name}")
    print(f"HEAD_SHA={target_sha}")
    print(f"SHORT_SHA={target_sha[:10]}")

    if prev_sha:
        anc = run_cmd(
            ["git", "merge-base", "--is-ancestor", prev_sha, target_sha],
            cwd=repo,
            step="check_ancestor",
            check=False,
        )
        if anc.returncode == 0:
            print("UPDATE_MODE=fast_forward")
            new_commits = run_cmd(
                ["git", "log", "--oneline", f"{prev_sha}..{target_sha}"],
                cwd=repo,
                step="log_incremental",
            ).stdout.strip()
            print("--- NEW_COMMITS_SINCE_LAST_REVIEW ---")
            print(new_commits if new_commits else "(none — same commit)")
        else:
            print("UPDATE_MODE=force_pushed_or_rebased")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch GitHub PR review context and sync review checkouts.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch PR description, changed files, ticket keys, and existing threads")
    p_fetch.add_argument("--pr", required=True, help="GitHub PR URL (or PR number when --repo is provided)")
    p_fetch.add_argument("--repo", help="Optional path to local repository checkout")
    p_fetch.add_argument("--gh-bin", help="Override path to gh binary")

    p_sync = sub.add_parser("sync-checkout", help="Sync a clean review checkout to exact pull/<num>/head")
    p_sync.add_argument("--repo", required=True, help="Path to local review checkout")
    p_sync.add_argument("--pr", required=True, type=int, help="PR number")
    p_sync.add_argument("--prev-sha", help="Previous Last Reviewed Commit SHA for incremental re-review")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            return cmd_fetch(args.pr, args.repo, args.gh_bin)
        if args.command == "sync-checkout":
            return cmd_sync_checkout(Path(args.repo).resolve(), args.pr, args.prev_sha)
        return 1
    except ReviewError as exc:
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
