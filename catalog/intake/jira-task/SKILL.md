# Jira Task Intake

Persists per-task context in `{{TASKS_DIR}}/<slug>/README.md` (with raw Jira data in `{{TASKS_DIR}}/<slug>/jira.json` when backed by a Jira ticket).

## Workflow

### 1. Check for an Existing Task First

Look inside `{{TASKS_DIR}}/` (if it exists) for a folder matching the given ticket key, slug, or description:

- **Existing task found (`{{TASKS_DIR}}/<slug>/README.md` exists):**
  - Read `{{TASKS_DIR}}/<slug>/README.md` first — it is the single entry point for the task — and follow any active links listed under `## Artifacts & Workspaces` (such as a shared topic or implementation plan).
  - Do **not** re-fetch Jira unless the developer explicitly asks to refresh from Jira.
  - If the developer gave new information in chat, update `README.md` and its `Updated` timestamp.
  - If an explicit refresh was requested, re-run `fetch_jira.py` (saving to `{{TASKS_DIR}}/<slug>/jira.json`) and update `README.md` while preserving manual notes.
  - Unless the developer already gave a concrete instruction beyond resuming (for example *"continue PROJ-123 and run tests"*), **stop after summarizing the restored context** and ask what step they want to take next (see Step 5).

### 2. Fetch Ticket Details (When a Jira Key or URL Is Given)

Run the helper script once (saving raw JSON to a temporary path until the folder slug is confirmed):

```bash
.venv/bin/python {{SKILL_DIR}}/scripts/fetch_jira.py "<KEY-or-URL>" --save-json /tmp/devrig-jira.json
```

- If `acli` is unavailable or authentication fails, report the error briefly and ask the developer for a short summary of the task instead of stopping.
- If the task has **no Jira ticket** (plain-text request), skip this script and derive the context directly from the developer's description.

### 3. Propose & Confirm the Task Slug

Choose a short lowercase `kebab-case` slug (`^[a-z0-9]+(-[a-z0-9]+)*$`):
- Include the lowercased ticket key prefix when a ticket exists (for example `proj-123-discount-rounding`).
- Keep it **at most 35 characters total** and **at most 29 characters excluding hyphens** so it can also serve cleanly as a Git branch name.
- Use `SUGGESTED_SLUG` from `fetch_jira.py` as a starting point, refining the words if a clearer 2-3 word summary exists.
- Ask the developer once to confirm the slug (offering your proposed slug as the first recommended option).

### 4. Write `{{TASKS_DIR}}/<slug>/README.md`

1. Create `{{TASKS_DIR}}/<slug>/`.
2. If `/tmp/devrig-jira.json` was fetched in Step 2, move it to `{{TASKS_DIR}}/<slug>/jira.json`.
3. Write `{{TASKS_DIR}}/<slug>/README.md` following `{{SKILL_DIR}}/templates/README.md` in plain, clear English:
   - **Header metadata:**
     - `Ticket`: key (and URL if known), or `none` for ad-hoc tasks.
     - `Type / Status`: issue type and current Jira status.
     - `Parent / Epic`: parent/epic key and title from `PARENT_EPIC` (or `None` — downstream topic plugins use this field).
     - `Related Issues`: linked issues from `RELATED_ISSUES` (or `None`).
     - `Updated`: current ISO date (`YYYY-MM-DD`).
   - **`## Artifacts & Workspaces`:** include `- **Raw ticket data:** [jira.json](./jira.json) — full original Jira fields and comments` whenever `jira.json` was saved (omit if plain-text task with no Jira payload). Downstream phases register additional links (shared topic, checkouts, plan, PRs) in this same section.
   - **`## Goal / Problem`:** 3-5 clear sentences explaining what needs to change and why. For bugs, state **Current behavior**, **Expected behavior**, and reproduction steps if provided.
   - **`## Requirements & Acceptance Criteria`:** concrete `- [ ]` checklist items. **Always reconcile `DESCRIPTION` with all `COMMENTS`**: later decisions by engineers or product owners in comments often refine or override the original description. Record the final effective requirements and note when an item came from a comment.
   - **`## Technical Details & References`:** preserve concrete technical clues from the ticket or comments (exact endpoint paths, field/table names, feature flags, payload examples, and external links). Never invent code details that were not stated in the source.
   - **`## Open Questions & Gaps`:** list any contradictions, missing edge cases, or unclear requirements so the developer sees them upfront (write `- None.` if everything is clear).

### 5. Summarize & Propose the Next Step

Briefly report the saved path (`{{TASKS_DIR}}/<slug>/README.md`), the core goal, and any open questions spotted in the ticket. Then propose the next concrete step — selecting and preparing the repository checkout(s) for this task (without pre-assuming the repository list or bundling later phases into one step).
