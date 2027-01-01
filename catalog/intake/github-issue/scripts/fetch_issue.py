#!/usr/bin/env python3
"""Read a GitHub issue and all its comments through the GitHub CLI."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit


REPOSITORY = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+"
NUMBER = r"[1-9][0-9]*"


def parse_issue(reference: str) -> tuple[str, str]:
    text = reference.strip()
    match = re.fullmatch(rf"({REPOSITORY})#({NUMBER})", text)
    if not match:
        url = urlsplit(text)
        if url.scheme == "https" and url.netloc.lower() == "github.com":
            match = re.fullmatch(rf"/({REPOSITORY})/issues/({NUMBER})/?", url.path)
    if not match or match[1].split("/")[1] in {".", ".."}:
        raise ValueError("Use a GitHub issue link or owner/repo#number.")
    return match[1], match[2]


def suggest_slug(repository: str, number: str, title: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", repository.lower()).strip("-") or "issue"
    prefix = f"{name[:28 - len(number)].rstrip('-')}-{number}"
    parts = [prefix]
    for word in re.findall(r"[a-z0-9]+", title.lower()):
        candidate = "-".join([*parts, word])
        if len(candidate) > 35 or len(candidate.replace("-", "")) > 29:
            break
        parts.append(word)
    return "-".join(parts)


def github_api(endpoint: str, *options: str) -> object:
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", *options, endpoint],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", help="GitHub issue link or owner/repo#number")
    parser.add_argument("--save-json", type=Path, help="Write the issue and comments to this file")
    args = parser.parse_args(argv)

    try:
        repository, number = parse_issue(args.reference)
        issue = github_api(f"repos/{repository}/issues/{number}")
        if "pull_request" in issue:
            raise ValueError("This number belongs to a pull request. Use a GitHub issue.")
        repository, number = parse_issue(issue["html_url"])
        pages = github_api(
            f"repos/{repository}/issues/{number}/comments?per_page=100", "--paginate", "--slurp"
        )
        data = {"issue": issue, "comments": [comment for page in pages for comment in page]}
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        slug = suggest_slug(repository.split("/")[1], number, issue["title"])
        if args.save_json:
            args.save_json.write_text(payload + "\n", encoding="utf-8")
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"Could not read the GitHub issue: {error.stderr.strip()}\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Could not read the GitHub issue: {error}\n")

    print(f"ISSUE: {repository}#{number}")
    print(f"SUGGESTED_SLUG: {slug}")
    if not args.save_json:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
