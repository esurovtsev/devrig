"""Build index.html from the published devrig catalog."""

import argparse
import json
import re
import subprocess
from html import escape
from pathlib import Path
from string import Template


SITE = Path(__file__).resolve().parent
SHELVES = {
    "intake": ("Intake", "Start with a ticket. Keep useful notes for the next task."),
    "workspace": ("Workspace", "Find the right repos and set up a separate checkout for your task."),
    "editor": ("Editor", "Open your task checkout in your editor or IDE."),
    "plan": ("Plan", "Read the code and agree on a plan before making changes."),
    "implement": ("Implement", "Make changes in small steps and review each diff as you go."),
    "verify": ("Verify", "Run builds and tests. Bring back the result and the errors that matter."),
    "evaluate": ("Evaluate", "Get a fresh check of your changes against the ticket before you open a PR."),
    "ship": ("Ship", "Commit your changes, draft a pull request, and respond to feedback."),
    "review": ("Review", "Read someone else's pull request and keep track of your findings."),
}


def build(source: Path) -> None:
    git = ["git", "-C", str(source)]
    revision = subprocess.check_output(
        [*git, "rev-parse", "--verify", "refs/remotes/origin/main"], text=True
    ).strip()
    paths = subprocess.check_output(
        [*git, "ls-tree", "-r", "--name-only", revision, "--", "catalog/"], text=True
    )
    shelves = {shelf: [] for shelf in SHELVES}
    ids = set()
    for path in paths.splitlines():
        match = re.fullmatch(r"catalog/([^/]+)/([a-z0-9]+(?:-[a-z0-9]+)*)/plugin\.json", path)
        if not match:
            continue
        shelf, plugin_id = match.groups()
        plugin = json.loads(subprocess.check_output([*git, "show", f"{revision}:{path}"]))
        if (plugin["id"], plugin["shelf"]) != (plugin_id, shelf) or plugin_id in ids:
            raise ValueError(f"Invalid or duplicate plugin: {path}")
        ids.add(plugin_id)
        shelves.setdefault(shelf, []).append(card(plugin))

    sections = []
    for shelf, cards in shelves.items():
        title, description = SHELVES.get(shelf, (shelf, "Tools for a custom part of your workflow."))
        content = f'<div class="cards">{"".join(cards)}</div>' if cards else "<p>No plugins yet.</p>"
        sections.append(
            f'<section class="shelf"><h3>{escape(title)}</h3>'
            f'<p class="shelf-description">{escape(description)}</p>{content}</section>'
        )

    template = Template((SITE / "page.html.in").read_text(encoding="utf-8"))
    html = template.substitute(shelves="\n".join(sections), count=len(ids))
    (SITE / "index.html").write_text(html, encoding="utf-8")
    print(f"Built index.html: {len(ids)} plugins in {len(shelves)} shelves.")


def card(plugin: dict) -> str:
    plugin_id = escape(plugin["id"])
    name = escape(plugin["name"])
    summary = escape(plugin["summary"])
    version = escape(plugin["version"])
    slot = escape(plugin.get("slot") or "")
    slot_note = f" · Slot: {slot}" if slot else ""
    requirements = "".join(
        f'<li>{escape(requirement["name"])}</li>'
        for requirement in plugin.get("requirements", [])
    )
    requirements_html = (
        f'<div class="requirements"><strong>Before you install</strong><ul>{requirements}</ul></div>'
        if requirements
        else '<p class="requirements">No extra requirements listed.</p>'
    )
    return f"""
        <article class="card">
          <h4 id="plugin-{plugin_id}">{name}</h4>
          <p class="meta">{plugin_id} · v{version}{slot_note}</p>
          <p>{summary}</p>
          {requirements_html}
          <button type="button" class="pick" value="{plugin_id}" data-slot="{slot}"
                  aria-labelledby="plugin-{plugin_id}" aria-pressed="false"></button>
        </article>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SITE.parent / "devrig")
    build(parser.parse_args().source)
