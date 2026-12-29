#!/usr/bin/env python3
"""Fetch unresolved GitHub PR review threads/comments and post approved replies."""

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
      url
      state
      isDraft
      reviewDecision
      headRefName
      headRefOid
      baseRefName
      reviewThreads(first: 100) {
        nodes {
          id
          isResolved
          isOutdated
          path
          line
          originalLine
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

RESOLVE_MUTATION = """
mutation($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread {
      id
      isResolved
    }
  }
}
""".strip()


class FeedbackError(Exception):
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
        raise FeedbackError(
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
        raise FeedbackError(
            step=step,
            message=f"Command failed (exit {proc.returncode}): {' '.join(argv)}",
            hint=hint,
            stderr=(proc.stderr or proc.stdout).strip(),
        )
    return proc


def clean_comment_body(raw: str) -> str:
    """Strip noisy HTML badges and embedded bot prompt-injection blocks."""
    cleaned = AI_PROMPT_DETAILS_RE.sub("", raw or "")
    cleaned = HTML_BADGE_LINK_RE.sub("", cleaned)
    cleaned = HTML_IMG_RE.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def resolve_repo_and_pr(repo: Path, pr_arg: str | None, gh_bin: str) -> tuple[str, str, int]:
    if pr_arg:
        url_match = PR_URL_RE.search(pr_arg.strip())
        if url_match:
            return url_match.group(1), url_match.group(2), int(url_match.group(3))

    if not repo.is_dir() or not (repo / ".git").exists():
        raise FeedbackError(
            step="validate_repo",
            message=f"Not a Git repository: {repo}",
            hint="Pass --repo <checkout_path> (or pass a full GitHub PR URL via --pr).",
        )

    remote_url = run_cmd(
        ["git", "remote", "get-url", "origin"],
        cwd=repo,
        step="read_origin",
        hint="Ensure 'origin' points to GitHub.",
    ).stdout.strip()
    rem_match = REMOTE_RE.search(remote_url)
    if not rem_match:
        raise FeedbackError(
            step="parse_origin",
            message=f"Could not parse GitHub owner/repo from origin URL: {remote_url!r}",
            hint="Pass a full GitHub PR URL via --pr https://github.com/<owner>/<repo>/pull/<num>.",
        )
    owner, name = rem_match.group(1), rem_match.group(2)

    if pr_arg:
        cleaned_num = pr_arg.strip().lstrip("#")
        if not cleaned_num.isdigit():
            raise FeedbackError(
                step="parse_pr",
                message=f"Expected PR number or GitHub PR URL, got {pr_arg!r}.",
            )
        return owner, name, int(cleaned_num)

    view_proc = run_cmd(
        [gh_bin, "pr", "view", "--json", "number"],
        cwd=repo,
        step="detect_pr",
        hint="No open PR detected for current branch — pass --pr <number_or_url> explicitly.",
    )
    data = json.loads(view_proc.stdout)
    return owner, name, int(data["number"])


def format_author(author_obj: dict | None) -> str:
    if not author_obj:
        return "ghost (User)"
    login = author_obj.get("login") or "unknown"
    kind = author_obj.get("__typename") or "User"
    return f"{login} ({kind})"


def cmd_fetch(repo: Path, pr_arg: str | None, include_resolved: bool, gh_bin_arg: str | None) -> int:
    gh_bin = resolve_gh_bin(gh_bin_arg)
    cwd = repo if repo.is_dir() else Path.cwd()
    owner, name, number = resolve_repo_and_pr(repo, pr_arg, gh_bin)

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
        raise FeedbackError(
            step="graphql_fetch",
            message=f"Pull request {owner}/{name}#{number} not found.",
        )

    all_threads = (pr.get("reviewThreads") or {}).get("nodes") or []
    threads = [t for t in all_threads if include_resolved or not t.get("isResolved")]
    unresolved_count = sum(1 for t in all_threads if not t.get("isResolved"))
    resolved_count = sum(1 for t in all_threads if t.get("isResolved"))

    state_label = "DRAFT" if pr.get("isDraft") else pr.get("state", "OPEN")
    print("STATUS=OK")
    print(f"REPO={owner}/{name}")
    print(f"PR=#{pr['number']} ({state_label})")
    print(f"TITLE={pr.get('title', '')}")
    print(f"URL={pr.get('url', '')}")
    print(f"HEAD={pr.get('headRefName', '')} ({str(pr.get('headRefOid', ''))[:10]}) -> {pr.get('baseRefName', '')}")
    print(f"REVIEW_DECISION={pr.get('reviewDecision') or 'NONE'}")
    print(f"THREADS_SUMMARY={unresolved_count} unresolved, {resolved_count} resolved")

    if threads:
        print("\n=== INLINE REVIEW THREADS ===")
        for idx, thread in enumerate(threads, start=1):
            comments = ((thread.get("comments") or {}).get("nodes")) or []
            if not comments:
                continue
            root_comment = comments[0]
            line_no = thread.get("line") or thread.get("originalLine") or "?"
            status_tag = "RESOLVED" if thread.get("isResolved") else "UNRESOLVED"
            outdated_tag = ", OUTDATED" if thread.get("isOutdated") else ""
            print(
                f"\n[THREAD #{idx}] [{status_tag}{outdated_tag}] "
                f"path={thread.get('path')}:{line_no} "
                f"url={root_comment.get('url', '')} "
                f"thread_id={thread.get('id')} "
                f"reply_comment_id={root_comment.get('databaseId')}"
            )
            for c_idx, comment in enumerate(comments, start=1):
                prefix = "Root" if c_idx == 1 else f"Reply {c_idx - 1}"
                print(f"  {prefix} by {format_author(comment.get('author'))} at {comment.get('createdAt', '')}:")
                body = clean_comment_body(comment.get("body", ""))
                for b_line in body.splitlines():
                    print(f"    {b_line}")

    reviews = [
        r for r in ((pr.get("reviews") or {}).get("nodes") or [])
        if (r.get("author") or {}).get("__typename") != "Bot"
        and clean_comment_body(r.get("body") or "")
    ]
    if reviews:
        print("\n=== TOP-LEVEL REVIEW SUMMARIES ===")
        for r in reviews:
            print(
                f"\n[REVIEW {r.get('state')}] id={r.get('databaseId')} "
                f"url={r.get('url', '')} "
                f"by {format_author(r.get('author'))} at {r.get('submittedAt', '')}:"
            )
            for b_line in clean_comment_body(r.get("body", "")).splitlines():
                print(f"  {b_line}")

    issue_comments = [
        c for c in ((pr.get("comments") or {}).get("nodes") or [])
        if (c.get("author") or {}).get("__typename") != "Bot"
        and clean_comment_body(c.get("body") or "")
    ]
    if issue_comments:
        print("\n=== PR CONVERSATION COMMENTS ===")
        for c in issue_comments:
            print(
                f"\n[COMMENT] id={c.get('databaseId')} "
                f"url={c.get('url', '')} "
                f"by {format_author(c.get('author'))} at {c.get('createdAt', '')}:"
            )
            for b_line in clean_comment_body(c.get("body", "")).splitlines():
                print(f"  {b_line}")

    return 0


def cmd_reply(
    repo: Path,
    pr_arg: str | None,
    comment_id: int | None,
    top_level: bool,
    body_file: Path,
    gh_bin_arg: str | None,
) -> int:
    if not body_file.is_file():
        raise FeedbackError(step="read_body", message=f"Reply body file not found: {body_file}")
    body_text = body_file.read_text(encoding="utf-8").strip()
    if not body_text:
        raise FeedbackError(step="read_body", message=f"Reply body file is empty: {body_file}")
    if not top_level and not comment_id:
        raise FeedbackError(
            step="validate_args",
            message="Pass --comment-id <reply_comment_id> for an inline thread reply, or --top-level for a PR comment.",
        )

    gh_bin = resolve_gh_bin(gh_bin_arg)
    cwd = repo if repo.is_dir() else Path.cwd()
    owner, name, number = resolve_repo_and_pr(repo, pr_arg, gh_bin)

    endpoint = (
        f"repos/{owner}/{name}/issues/{number}/comments"
        if top_level
        else f"repos/{owner}/{name}/pulls/{number}/comments/{comment_id}/replies"
    )
    proc = run_cmd(
        [
            gh_bin,
            "api",
            "--method",
            "POST",
            endpoint,
            "-F",
            f"body=@{body_file}",
        ],
        cwd=cwd,
        step="post_reply",
    )
    data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    print("STATUS=OK")
    print(f"REPO={owner}/{name}")
    print(f"PR=#{number}")
    print(f"TARGET={'top-level' if top_level else f'comment:{comment_id}'}")
    print(f"COMMENT_URL={data.get('html_url') or data.get('url') or ''}")
    return 0


def cmd_resolve(repo: Path, thread_id: str, gh_bin_arg: str | None) -> int:
    gh_bin = resolve_gh_bin(gh_bin_arg)
    cwd = repo if repo.is_dir() else Path.cwd()
    proc = run_cmd(
        [
            gh_bin,
            "api",
            "graphql",
            "-F",
            f"threadId={thread_id}",
            "-f",
            f"query={RESOLVE_MUTATION}",
        ],
        cwd=cwd,
        step="resolve_thread",
    )
    data = json.loads(proc.stdout)
    resolved = (((data.get("data") or {}).get("resolveReviewThread") or {}).get("thread") or {}).get("isResolved")
    print("STATUS=OK")
    print(f"THREAD_ID={thread_id}")
    print(f"RESOLVED={bool(resolved)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch GitHub PR feedback and post approved replies.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch unresolved inline review threads and PR comments")
    p_fetch.add_argument("--repo", default=".", help="Path to local repository checkout")
    p_fetch.add_argument("--pr", help="PR number or full GitHub PR URL (auto-detected from branch when omitted)")
    p_fetch.add_argument("--include-resolved", action="store_true", help="Include already-resolved review threads")
    p_fetch.add_argument("--gh-bin", help="Override path to gh binary")

    p_reply = sub.add_parser("reply", help="Post an approved reply to an inline review thread or PR conversation")
    p_reply.add_argument("--repo", default=".", help="Path to local repository checkout")
    p_reply.add_argument("--pr", help="PR number or full GitHub PR URL")
    p_reply.add_argument("--comment-id", type=int, help="Root inline comment databaseId (reply_comment_id from fetch)")
    p_reply.add_argument("--top-level", action="store_true", help="Post as a top-level PR conversation comment")
    p_reply.add_argument("--body-file", required=True, help="Path to file containing approved Markdown reply")
    p_reply.add_argument("--gh-bin", help="Override path to gh binary")

    p_res = sub.add_parser("resolve", help="Resolve a review thread by GraphQL thread_id (only when explicitly asked)")
    p_res.add_argument("--repo", default=".", help="Path to local repository checkout")
    p_res.add_argument("--thread-id", required=True, help="GraphQL thread_id (PRRT_...)")
    p_res.add_argument("--gh-bin", help="Override path to gh binary")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            return cmd_fetch(Path(args.repo).resolve(), args.pr, args.include_resolved, args.gh_bin)
        if args.command == "reply":
            return cmd_reply(
                Path(args.repo).resolve(),
                args.pr,
                args.comment_id,
                args.top_level,
                Path(args.body_file).resolve(),
                args.gh_bin,
            )
        if args.command == "resolve":
            return cmd_resolve(Path(args.repo).resolve(), args.thread_id, args.gh_bin)
        return 1
    except FeedbackError as exc:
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
