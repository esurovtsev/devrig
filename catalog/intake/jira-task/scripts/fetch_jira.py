#!/usr/bin/env python3
"""Fetch a Jira work item via `acli`, save raw JSON, and print readable Markdown.

Usage:
    .venv/bin/python <skill_dir>/scripts/fetch_jira.py <KEY-or-URL> [--save-json <path>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

FIELDS = "key,issuetype,summary,status,assignee,parent,issuelinks,description,comment"
KEY_RE = re.compile(r"\b([A-Z][A-Z0-9_]+-\d+)\b", re.IGNORECASE)
STOP_WORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in", "into",
    "is", "it", "of", "on", "or", "that", "the", "to", "with", "when",
}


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


def extract_ticket_key(raw: str) -> str:
    text = raw.strip()
    if text.startswith(("http://", "https://")):
        parsed = urlparse(text)
        match = KEY_RE.search(parsed.path) or KEY_RE.search(parsed.query)
        if match:
            return match.group(1).upper()
    match = KEY_RE.search(text)
    if not match:
        raise ValueError(f"Could not extract a Jira issue key (e.g. ABC-123) from: {raw!r}")
    return match.group(1).upper()


def suggest_slug(key: str, summary: str) -> str:
    """Build a Git-safe slug: <= 35 chars total and <= 29 non-hyphen chars."""
    prefix = re.sub(r"[^a-z0-9-]+", "-", key.lower()).strip("-")
    words = [
        w for w in re.findall(r"[a-z0-9]+", summary.lower())
        if w not in STOP_WORDS and len(w) > 1
    ]

    parts = [prefix] if prefix else []
    for word in words:
        candidate_parts = [*parts, word]
        candidate = "-".join(candidate_parts)
        non_hyphen = candidate.replace("-", "")
        if len(candidate) > 35 or len(non_hyphen) > 29:
            # Try trimming only if we have zero summary words so far
            if len(parts) <= 1:
                avail_total = 35 - (len(prefix) + 1 if prefix else 0)
                avail_alnum = 29 - len(prefix.replace("-", ""))
                limit = min(avail_total, avail_alnum)
                if limit >= 3:
                    parts.append(word[:limit])
            break
        parts.append(word)
        if len(parts) >= 5:
            break

    slug = "-".join(parts) or "task"
    return slug[:35].strip("-")


def render_adf(node: object, indent: int = 0) -> str:
    """Convert Atlassian Document Format (ADF) JSON or plain strings into Markdown."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(render_adf(item, indent) for item in node)
    if not isinstance(node, dict):
        return str(node)

    ntype = node.get("type", "")
    content = node.get("content") or []
    attrs = node.get("attrs") or {}

    if ntype == "text":
        text = node.get("text", "")
        for mark in node.get("marks") or []:
            mtype = mark.get("type")
            mattrs = mark.get("attrs") or {}
            if mtype == "code":
                text = f"`{text}`"
            elif mtype == "strong":
                text = f"**{text}**"
            elif mtype == "em":
                text = f"*{text}*"
            elif mtype == "link" and mattrs.get("href"):
                text = f"[{text}]({mattrs['href']})"
        return text

    if ntype == "hardBreak":
        return "\n"

    if ntype in {"inlineCard", "blockCard", "embedCard"}:
        url = attrs.get("url", "")
        return url if url else ""

    if ntype == "mention":
        return attrs.get("text") or f"@{attrs.get('id', 'user')}"

    if ntype == "paragraph":
        inner = "".join(render_adf(c, indent) for c in content).strip()
        return f"{inner}\n\n" if inner else ""

    if ntype == "heading":
        level = int(attrs.get("level", 2))
        inner = "".join(render_adf(c, indent) for c in content).strip()
        return f"{'#' * max(1, min(level, 6))} {inner}\n\n" if inner else ""

    if ntype == "codeBlock":
        lang = attrs.get("language", "")
        inner = "".join(render_adf(c, indent) for c in content).rstrip("\n")
        return f"```{lang}\n{inner}\n```\n\n"

    if ntype == "blockquote":
        inner = "".join(render_adf(c, indent) for c in content).strip()
        quoted = "\n".join(f"> {line}" if line else ">" for line in inner.splitlines())
        return f"{quoted}\n\n" if quoted else ""

    if ntype in {"bulletList", "orderedList"}:
        lines: list[str] = []
        for idx, item in enumerate(content, start=1):
            bullet = "-" if ntype == "bulletList" else f"{idx}."
            item_text = render_adf(item, indent + 2).strip()
            if not item_text:
                continue
            item_lines = item_text.splitlines()
            prefix = " " * indent + f"{bullet} "
            cont_prefix = " " * (indent + len(bullet) + 1)
            formatted = [prefix + item_lines[0]] + [
                (cont_prefix + ln if ln.strip() else "") for ln in item_lines[1:]
            ]
            lines.append("\n".join(formatted))
        return ("\n".join(lines) + "\n\n") if lines else ""

    if ntype == "listItem":
        return "".join(render_adf(c, indent) for c in content)

    if ntype == "rule":
        return "---\n\n"

    # Fallback container (doc, panel, table, tableRow, tableCell, mediaSingle, etc.)
    inner = "".join(render_adf(c, indent) for c in content)
    if ntype in {"panel", "tableRow"}:
        return inner.strip() + "\n\n"
    if ntype in {"tableCell", "tableHeader"}:
        return inner.strip() + " | "
    return inner


def extract_field(fields: dict, *names: str) -> object:
    for name in names:
        if name in fields and fields[name] is not None:
            return fields[name]
    return None


def pick_name(obj: object) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        for key in ("name", "displayName", "value", "key", "summary"):
            if obj.get(key):
                return str(obj[key])
    return ""


def format_workitem_digest(payload: object, requested_key: str) -> str:
    # acli --json may return a list of items or a single dict
    item = payload[0] if isinstance(payload, list) and payload else payload
    if not isinstance(item, dict):
        return json.dumps(payload, indent=2, ensure_ascii=False)

    key = str(item.get("key") or requested_key)
    fields = item.get("fields") if isinstance(item.get("fields"), dict) else item

    summary = str(extract_field(fields, "summary") or "").strip()
    issue_type = pick_name(extract_field(fields, "issuetype", "issueType", "type")) or "Unknown"
    status = pick_name(extract_field(fields, "status")) or "Unknown"
    assignee = pick_name(extract_field(fields, "assignee")) or "Unassigned"

    parent_raw = extract_field(fields, "parent")
    parent_str = "None"
    if isinstance(parent_raw, dict) and parent_raw.get("key"):
        p_fields = parent_raw.get("fields") if isinstance(parent_raw.get("fields"), dict) else parent_raw
        p_summary = str(p_fields.get("summary") or "").strip()
        parent_str = f"{parent_raw['key']} — {p_summary}" if p_summary else str(parent_raw["key"])

    links_raw = extract_field(fields, "issuelinks", "issueLinks") or []
    link_lines: list[str] = []
    if isinstance(links_raw, list):
        for link in links_raw:
            if not isinstance(link, dict):
                continue
            ltype = link.get("type") or {}
            if isinstance(link.get("outwardIssue"), dict):
                target = link["outwardIssue"]
                rel = ltype.get("outward") or ltype.get("name") or "relates to"
            elif isinstance(link.get("inwardIssue"), dict):
                target = link["inwardIssue"]
                rel = ltype.get("inward") or ltype.get("name") or "relates to"
            else:
                continue
            t_key = target.get("key", "")
            t_fields = target.get("fields") if isinstance(target.get("fields"), dict) else target
            t_sum = str(t_fields.get("summary") or "").strip()
            t_status = pick_name(t_fields.get("status"))
            suffix = f" ({t_status})" if t_status else ""
            link_lines.append(f"- {rel}: {t_key}{suffix}" + (f" — {t_sum}" if t_sum else ""))

    desc_raw = extract_field(fields, "description")
    description = render_adf(desc_raw).strip() or "(No description)"

    comment_raw = extract_field(fields, "comment", "comments")
    comment_list: list = []
    if isinstance(comment_raw, dict) and isinstance(comment_raw.get("comments"), list):
        comment_list = comment_raw["comments"]
    elif isinstance(comment_raw, list):
        comment_list = comment_raw

    slug_hint = suggest_slug(key, summary)

    out = [
        f"KEY: {key}",
        f"SUGGESTED_SLUG: {slug_hint}",
        f"SUMMARY: {summary}",
        f"TYPE: {issue_type}",
        f"STATUS: {status}",
        f"ASSIGNEE: {assignee}",
        f"PARENT_EPIC: {parent_str}",
        "RELATED_ISSUES:",
        *(link_lines or ["- None"]),
        "",
        "=== DESCRIPTION ===",
        description,
        "",
        f"=== COMMENTS ({len(comment_list)}) ===",
    ]

    if not comment_list:
        out.append("(No comments)")
    else:
        for idx, comment in enumerate(comment_list, start=1):
            if not isinstance(comment, dict):
                out.append(f"[{idx}] {comment}")
                continue
            author = pick_name(comment.get("author") or comment.get("updateAuthor")) or "Unknown"
            created = str(comment.get("created") or comment.get("updated") or "")[:19]
            body = render_adf(comment.get("body")).strip()
            out.append(f"--- Comment #{idx} by {author} ({created}) ---")
            out.append(body or "(empty)")
            out.append("")

    return "\n".join(out).rstrip() + "\n"


def fetch_jira_json(key: str) -> tuple[str, object]:
    ensure_tool_path()
    acli = shutil.which("acli")
    if not acli:
        raise RuntimeError("Atlassian CLI (`acli`) was not found on PATH.")
    cmd = [acli, "jira", "workitem", "view", key, "--fields", FIELDS, "--json"]
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise RuntimeError(f"`{' '.join(cmd)}` failed: {detail}")
    raw_text = proc.stdout.strip()
    return raw_text, json.loads(raw_text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch a Jira work item via acli.")
    parser.add_argument("ticket", help="Jira ticket key (e.g. PROJ-123) or browse URL")
    parser.add_argument("--save-json", help="Optional file path to save the raw JSON response")
    args = parser.parse_args(argv)

    try:
        key = extract_ticket_key(args.ticket)
        raw_text, payload = fetch_jira_json(key)
        if args.save_json:
            dest = Path(args.save_json).expanduser()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(format_workitem_digest(payload, key), end="")
        return 0
    except (ValueError, RuntimeError, json.JSONDecodeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
