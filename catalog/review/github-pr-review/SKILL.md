# GitHub Pull Request Review

Reviews a teammate's GitHub Pull Request locally by reusing the workbench's standard task context (`{{TASKS_DIR}}/<slug>/`) and repository checkout (`{{WORKSPACES_ROOT}}/<slug>/<repo>/`) building blocks, tracking review rounds in `{{REVIEWS_DIR}}/<slug>/README.md`, and preparing human-sounding copy-paste comments.

## Safety & Review Principles

- **Never approve, request changes, or post review comments to GitHub automatically.** Always discuss findings with the developer first, and prepare comments for manual copy-paste by default.
- **Reuse standard workbench building blocks — never invent parallel layouts:**
  - **Ticket context:** when a ticket key exists (`DETECTED_TICKETS != none`), store/read ticket context in `{{TASKS_DIR}}/<slug>/README.md` via the workbench's standard `intake` phase (and ask before linking any shared `Topic` — never attach a topic silently). When no ticket exists (`NOJIRA` / chore PR), skip `{{TASKS_DIR}}/` and use the PR description directly.
  - **Code checkout:** use `{{WORKSPACES_ROOT}}/<slug>/<repo>/` via the workbench's standard `workspace` phase — **skip the baseline build** so setup finishes in seconds (only run a build or tests if the developer asks).
  - **Review state & rounds:** `{{REVIEWS_DIR}}/<slug>/README.md` is the entry point for the review itself, linking the PR(s), `{{TASKS_DIR}}/<slug>/README.md` (when present), `{{WORKSPACES_ROOT}}/<slug>/<repo>/`, and recording `Last Reviewed Commit` + findings per round.
- **Zero invented nitpicks:** read full modified classes, callers, and tests — not just diff hunks in isolation. Report only real correctness, requirement, edge-case, security/tenant, or test-coverage issues. If the PR is clean, say so plainly (`Looks ready to approve — no issues found`).

---

## Workflow 1: Starting a PR Review (`Round 1`)

1. **Fetch PR metadata, description, changed files, and existing threads:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/pr_review.py fetch --pr "<pr_url>"
   ```
   - Pick a clean `<slug>` (use `HEAD_BRANCH` sanitized to lowercase `kebab-case`, or match an existing `{{TASKS_DIR}}/<slug>` / `{{REVIEWS_DIR}}/<slug>` if one already exists for this ticket/branch).
2. **Initialize missing building blocks (one combined confirmation before checkouts/topic links):**
   - If `{{REVIEWS_DIR}}/<slug>/README.md` already exists, switch to **Workflow 2 (Re-Review)** (unless the developer only asked a question about existing notes).
   - If `{{WORKSPACES_ROOT}}/<slug>/<repo>` (or `{{TASKS_DIR}}/<slug>/README.md` when a ticket exists) is not set up yet:
     - Fetch ticket details first (when `DETECTED_TICKETS != none` and `intake` / ticket CLI is available) so you understand the goal and can check `{{TOPICS_DIR}}/` for a candidate topic.
     - Ask **one concise confirmation** proposing: `<slug>`, creating the local checkout in `{{WORKSPACES_ROOT}}/<slug>/<repo>` (noting baseline build is skipped for review), and the topic choice (`<matching-topic> (Recommended)`, another topic, or `none` — never attach a topic silently!).
     - Once confirmed:
       1. Save `{{TASKS_DIR}}/<slug>/README.md` (and bidirectional topic link if confirmed).
       2. Prepare `{{WORKSPACES_ROOT}}/<slug>/<repo>` on `HEAD_BRANCH` via the active `workspace` mode (**without** running baseline build).
       3. Run `sync-checkout` so the local checkout matches the exact PR commit (even for forks or force-pushes):
          ```bash
          .venv/bin/python {{SKILL_DIR}}/scripts/pr_review.py sync-checkout \
            --repo "{{WORKSPACES_ROOT}}/<slug>/<repo>" \
            --pr "<pr_number>"
          ```
3. **Audit the PR deeply against code & requirements:**
   - Read `{{TASKS_DIR}}/<slug>/README.md` (when present) and any confirmed shared `Topic` (`README.md` + relevant `<subtopic>.md` from `Topic Map`).
   - Read target repository `AGENTS.md` / `CLAUDE.md` and relevant `.agents/skills/` / `.claude/skills/`.
   - Inspect `git -C "{{WORKSPACES_ROOT}}/<slug>/<repo>" diff origin/<BASE_BRANCH>...HEAD`, and use your native `read`, `glob`, and `grep` tools (rather than shell `cat` / `sed` / `nl` pipelines) to read surrounding production code, callers, and tests on disk.
   - Check `EXISTING UNRESOLVED THREADS` and `EXISTING RESOLVED THREADS` from `fetch` so you verify open points and avoid repeating retracted or settled discussions.
4. **Save `{{REVIEWS_DIR}}/<slug>/README.md` & present the review in plain B1 English:**
   - Write `{{REVIEWS_DIR}}/<slug>/README.md` following `{{SKILL_DIR}}/templates/README.md` (recording full `HEAD_SHA` under `Last Reviewed Commit`).
   - Report in chat using short, easy-to-scan sentences (`Today -> Risk`):
     - **Verdict & overview:** `Looks ready to approve` | `Needs changes` | `Questions to clarify`, plus 2-3 plain sentences on what the PR changes and whether it matches the ticket.
     - **Findings:** numbered `[Blocker]` / `[Important]` / `[Question / Minor]` with exact `<path>:<line>` and plain explanation (or `None.` if clean).
     - End with a direct 1-line question (for example: *"Discuss any finding, open the checkout in IntelliJ, or prepare copy-paste comments?"*).

---

## Workflow 2: Re-Reviewing After Author Updates (`Round N+1`)

When `{{REVIEWS_DIR}}/<slug>/README.md` already exists and the developer asks to re-check or refresh the PR:

1. Read `{{REVIEWS_DIR}}/<slug>/README.md` (noting `Last Reviewed Commit: <prev_sha>` and previous open findings) and `{{TASKS_DIR}}/<slug>/README.md` (if linked).
2. Fetch fresh PR state and sync the clean review checkout:
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/pr_review.py fetch --pr "<pr_url>"
   .venv/bin/python {{SKILL_DIR}}/scripts/pr_review.py sync-checkout \
     --repo "{{WORKSPACES_ROOT}}/<slug>/<repo>" \
     --pr "<pr_number>" \
     --prev-sha "<prev_sha>"
   ```
3. Inspect incremental changes (`git -C "<checkout>" diff <prev_sha>..HEAD` when `UPDATE_MODE=fast_forward`, plus full `git diff origin/<BASE_BRANCH>...HEAD` if `force_pushed_or_rebased`):
   - Check each finding from the previous round: **Fixed**, **Partially fixed**, or **Still open**.
   - Check whether the new commits introduced any new issue.
4. Update `Last Reviewed Commit` and append `## Round <N+1> (<date>, <short_sha>)` in `{{REVIEWS_DIR}}/<slug>/README.md`, then report the delta clearly and end with a 1-line next-step question.

---

## Workflow 3: Preparing Human-Voice Copy-Paste Review Comments

When the developer chooses which findings/questions to comment on in GitHub:

1. For each selected comment, print:
   - **Where to paste:** `<path>:<line>` on the PR's [`Files changed`](<pr_url>/files) tab (or `[reply in thread](<thread_url>)` when replying to an existing thread).
   - A fenced `markdown` block containing the comment text.
2. **Voice rules (zero AI smell):**
   - **If the developer writes their own draft comment:** **preserve their exact voice and style!** Only fix or flag a factual mistake against the code or grammar that genuinely breaks the meaning. If clear and accurate, return it untouched.
   - **If the developer asks you to draft the comment:** write like a practical colleague in **1-2 short casual sentences (10-30 words)**:
     - **Never** use em-dashes (`—`).
     - **Never** repeat the class or method name that the inline comment is already attached to.
     - State the concrete issue or question directly without robotic filler.
