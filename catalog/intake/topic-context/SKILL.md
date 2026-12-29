# Shared Topic Context

Organizes cross-task knowledge in `{{TOPICS_DIR}}/<topic-slug>/` so related tasks share architecture, domain rules, rollout state, and operational lessons — **without** forcing every session to read a massive wall of text.

## Core Design: Compact Map + Focused Sub-Files

A topic can grow from a few notes to a multi-month initiative with schemas, service contracts, rollout sequences, and SQL runbooks. Keep attention sharp and token cost low by separating **navigation** from **deep detail**:

1. **`{{TOPICS_DIR}}/<topic-slug>/README.md` — Entry Point & Topic Map (keep under ~80 lines):**
   Every task session reads this file first. Keep it short, plain, and easy to scan:
   - **Overview & Current State:** 5-10 plain sentences on what this initiative does and what is already live vs still in flight.
   - **Core Guardrails:** only the top cross-cutting invariants and rules that apply across almost every task in this topic (short bullets, one rule per bullet).
   - **Topic Map (`## Topic Map`):** links to focused Markdown files inside `{{TOPICS_DIR}}/<topic-slug>/` (plus key external docs when needed). **Every entry must have a clear 1-2 sentence description stating what is inside that file and when to read it** — so any session scanning `README.md` knows immediately whether to open that file for its current task.
   - **Tasks in This Topic** & **Open Questions:** compact 1-line bullets.
   - *Small-topic rule:* When the entire topic fits comfortably under ~80 lines, keep the facts directly in `README.md` (with `## References` if needed) — do not create tiny 10-line sub-files just for ceremony.

2. **Focused Sub-Files (`{{TOPICS_DIR}}/<topic-slug>/<subtopic>.md` — unlimited depth, loaded on demand):**
   - Name files naturally after the real subject areas of the topic (no rigid fixed schema — for example `user-model-and-dual-write.md`, `location-assignment-guards.md`, `rollout-and-cutover.md`, `runbook-and-sql-checks.md`, `ops-and-testing-gotchas.md`).
   - **Never throw away concrete technical substance** just to keep `README.md` short: preserve exact table/column/class/flag names, verified counts, SQL queries, rollout dependencies, and edge cases inside the appropriate `<subtopic>.md` file.
   - Keep each sub-file cohesive (~60-250 lines). If one sub-file grows large across separate concerns, split it into two focused files and update `## Topic Map` in `README.md`.
   - Store raw machine exports or verbatim dumps (such as `jira.json` or raw page exports) under `{{TOPICS_DIR}}/<topic-slug>/sources/` so curated Markdown files stay clean at the root of `{{TOPICS_DIR}}/<topic-slug>/`.

3. **Writing Style (Low Cognitive Load):**
   - Write both `README.md` and every `<subtopic>.md` in plain, colleague-level B1 English (short sentences, scannable bullets, `Case -> Result`), while keeping all technical identifiers, flags, ticket keys, and SQL/code snippets exact.

---

## Mode 1: Creating, Organizing, or Enriching a Topic

The developer can create, reorganize, or enrich a topic at any time — from current chat history, pasted notes, local files, URLs, or Jira Epics/Stories.

1. **Resolve the topic folder (`{{TOPICS_DIR}}/<topic-slug>/`):**
   - Match an existing folder in `{{TOPICS_DIR}}/` when updating, or use/confirm a short lowercase `kebab-case` `<topic-slug>` when creating a new one.
2. **Gather all available knowledge:**
   - **Current chat session / pasted notes:** extract durable architecture, invariants, decisions, edge cases, rollout order, and operational pitfalls.
   - **Local files or repo docs:** read the referenced file(s) directly.
   - **URLs / internal docs:** fetch via available documentation/MCP tools or `webfetch`.
   - **Jira Epic or Parent Story key/URL:** when `acli` is needed, fetch with `export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"; acli jira workitem view <KEY> --fields "key,issuetype,summary,status,parent,issuelinks,description,comment" --json` and save raw JSON under `{{TOPICS_DIR}}/<topic-slug>/sources/<key>.json` if helpful.
3. **Organize into `README.md` + focused `<subtopic>.md` files:**
   - Group detailed material into natural subject files inside `{{TOPICS_DIR}}/<topic-slug>/` whenever total content exceeds ~80 lines.
   - Write or update `{{TOPICS_DIR}}/<topic-slug>/README.md` (following `{{SKILL_DIR}}/templates/README.md`) so it stays under ~80 lines, states the current big picture and core guardrails, and lists every `<subtopic>.md` under `## Topic Map` with a clear *"what's inside + when to read"* description.
   - Reconcile contradictions or outdated status notes instead of appending raw chronological dumps.
   - Update `Updated` (`YYYY-MM-DD`).

---

## Mode 2: Linking & Selectively Loading Topics on Tasks

Whenever starting or resuming a task in `{{TASKS_DIR}}/<task-slug>/README.md`:

1. **Inspect the task's `Shared topic` link** under `## Artifacts & Workspaces`:
   - **`none`:** standalone task — do not prompt again unless asked.
   - **`[<topic-slug>](<path>)`:**
     1. Read `{{TOPICS_DIR}}/<topic-slug>/README.md` alongside the task `README.md`.
     2. Check `## Topic Map` in that `README.md` and **read only the `<subtopic>.md` file(s) relevant to the current task** (and open additional sub-files later if code exploration touches their area). Never load unrelated sub-files or `sources/` dumps upfront.
   - **No topic entry yet** (new task — including tasks initialized from an existing PR):
     1. **Never attach a topic silently without asking.** Even when an existing topic clearly matches the parent epic or domain, the developer may want a different topic or standalone `none`.
     2. Check `{{TOPICS_DIR}}/` for existing topics and check the task's `Parent / Epic` key (if present).
     3. Ask **one** concise question to confirm the topic link (you may combine this into the task setup confirmation prompt when initializing from an existing PR):
        - Existing matching topic in `{{TOPICS_DIR}}/` -> offer `Link to existing topic <topic-slug> (Recommended)` first.
        - Else if the task has a `Parent / Epic` key -> offer `Create shared topic from <KEY> (Recommended)` first.
        - Also offer other existing topics (up to 3), `Create a new custom topic`, and `No shared topic (standalone task)`.
     4. Once confirmed, record **both sides** together: `- **Shared topic:** [<topic-slug>](../../topics/<topic-slug>/README.md)` (or `none`) under `## Artifacts & Workspaces` in the task `README.md`, **and** `- [ ] [<task-slug>](../../tasks/<task-slug>/README.md) — <short summary>` under `## Tasks in This Topic` in `{{TOPICS_DIR}}/<topic-slug>/README.md`.

---

## Mode 3: Syncing Durable Task Learnings & Status Back Into the Topic

Keep the linked topic synchronized at **three active checkpoints** (as well as whenever the developer asks to sync):
- **Checkpoint 1 — Plan / Implement / Review discussion:** when code exploration or design discussion establishes a new cross-task decision, invariant, contract change, feature-flag rule, or operational pitfall that sibling or future tasks should know.
- **Checkpoint 2 — PR Published or Updated (`ship`):** when a task PR is opened or materially updated on GitHub (recording the PR link/status plus any durable takeaways from the task).
- **Checkpoint 3 — Task Merged, Deployed, or Closed:** when a PR merges, rolls out, or the task is retired (marking `- [x]` and reconciling stateful rollout/status sections).

1. **Inspect `README.md` and the relevant `<subtopic>.md` file(s):**
   - Read `{{TOPICS_DIR}}/<topic-slug>/README.md` first, check `## Topic Map`, and open the specific `<subtopic>.md` file(s) covering the area touched by this task (such as domain guards, dual-write mechanics, rollout sequence, or ops gotchas).
2. **Filter strictly for durable cross-task knowledge (never copy-paste the whole ticket):**
   - **Keep:**
     - New PR link/number and status in `## Tasks in This Topic` (and in any rollout/status table inside `<subtopic>.md`).
     - Newly verified code behavior, subtle invariants, feature-flag interactions, or explicit scope boundaries agreed during implementation/review that future tasks in this topic should know (placed in the matching `<subtopic>.md` file, or a new `<subtopic>.md` + `## Topic Map` entry if a new area emerged).
     - Completed `- [x]` task status and updated rollout/open-question sections when a task is merged or deployed.
   - **Skip:** narrow single-ticket details, test mock wiring, or facts that `<subtopic>.md` already states accurately. If nothing new was learned beyond the PR link/status, propose updating only the PR/status line.
3. **Preview & confirm before editing topic files:**
   - Unless the developer already explicitly told you what to write into the topic in their current message, show 2-4 plain bullets naming each target file (`README.md`, `<subtopic>.md`) and what will be added or updated, then end with:
     *"Update topic `<topic-slug>` with these notes?"*
   - Once confirmed, apply the concise edits cleanly (keeping `README.md` under ~80 lines) and update `Updated` (`YYYY-MM-DD`).
