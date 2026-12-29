# GitHub Pull Request

Prepares reviewable PR draft files in `{{TASKS_DIR}}/<slug>/pr-<repo>.md`, aligns on the PR text with the developer first, and then pushes task branches and creates or updates Draft Pull Requests on GitHub via `gh`.

## Safety & Writing Rules

- **Two separate confirmations — never jump straight to pushing:**
  1. **Gate 1 (Review PR text):** write `{{TASKS_DIR}}/<slug>/pr-<repo>.md`, print a direct clickable link to that file in chat, and ask **only** whether the PR title and description look good (or if they want to edit the file / request changes). Do **not** ask to push yet!
  2. **Gate 2 (Push & open PR):** once the developer confirms the PR text is good, ask to push `<branch>` and open the Draft PR on GitHub (skipping Gate 2 only if the developer explicitly wrote both *"the text is good, push and open the PR"* in their message).
- **Never force-push or rebase** unless explicitly requested.
- **Draft by default:** always open new PRs as **Draft** (`--draft`) unless the developer explicitly asks for a non-draft Ready PR in their current message.
- **Title & prose style:**
  - **Title format:** `<TICKET>: <Short imperative summary of the main change>` when a ticket exists, or `<Short imperative summary of the main change>` when there is no ticket. State the main outcome in plain B1/B2 English — never a narrow code detail.
  - **Plain colleague prose:** keep sentences short and direct (`Today -> Change`). Focus on *what problem is solved and how at a high level* — low-level implementation details are already visible in the diff.
- **Optional simple `mermaid` diagram (1 max, only when helpful):**
  - When the PR changes **control flow / branching logic, cross-service calls, or data relationships**, include **one** small illustrative ```` ```mermaid ```` diagram inside the summary section so a reviewer grasps the idea in 5 seconds.
  - **Skip the diagram** on trivial config tweaks, renames, or flat one-line changes where a diagram adds no clarity.
  - **Strict diagram limits:** **4 to 8 nodes maximum**, high-level labels (`3-6 words` per node, no private helper names or mocks), and **always wrap node and edge labels in double quotes** (for example `A["Incoming request"] --> B{"Valid token?"}`) so parentheses, colons, or slashes never break GitHub's Mermaid parser.

---

## Beat 1: Inspect Checkouts, Write `pr-<repo>.md` & Ask for Text Review

1. **Read task context:**
   - Read `{{TASKS_DIR}}/<slug>/README.md` (when present) and follow any linked ticket data and domain context so the PR reflects the real goal and agreed scope boundaries.
2. **Inspect every checkout belonging to the task:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/ship_github.py inspect --repo "<checkout_path>"
   ```
   - **`STATUS=SKIP_NO_COMMITS`:** skip that repository — never open an empty PR (mention in one short line that `<repo>` has zero commits and needs no PR).
   - **`STATUS=DIRTY`:** stop and ask whether to commit or clean the uncommitted changes first.
   - Inspect `git -C "<checkout_path>" diff origin/<base>...HEAD` so every claim, diagram branch, and verification note matches the committed code.
3. **Write `{{TASKS_DIR}}/<slug>/pr-<repo>.md`:**
   - Line 1 must be `# Title: <PR title>`.
   - If `<checkout_path>/.github/pull_request_template.md` exists in the repository, follow its sections cleanly (stripping empty placeholder HTML comments and checking `[x]` only for verification steps actually performed); otherwise follow `{{SKILL_DIR}}/templates/pr.md` (`## Summary` with `Today -> Change` + optional 4-8 node `mermaid` diagram, and `## Verification` stating honestly what tests/checks ran).
4. **Link the draft file in `{{TASKS_DIR}}/<slug>/README.md`** under `## Artifacts & Workspaces`:
   - `- **PR draft (<repo>):** [pr-<repo>.md](./pr-<repo>.md)`
5. **Present this exact compact summary in chat (NEVER omit the clickable Draft file line, and NEVER paste the full PR body into chat):**
   - **Draft file:** `[{{TASKS_DIR}}/<slug>/pr-<repo>.md]({{TASKS_DIR}}/<slug>/pr-<repo>.md)`
   - **Title:** `<proposed PR title>`
   - **Branch:** `<repo>`: `<branch> -> <base>` (`<N>` commits)
6. **End Beat 1 by asking ONLY for review of the PR draft (do NOT propose pushing yet):**
   - *"Please check `[pr-<repo>.md]({{TASKS_DIR}}/<slug>/pr-<repo>.md)` — does the PR title and description look good (or edit the file directly / tell me what to change)?"*

---

## Beat 2: Confirm Push & Publish After Text Approval

- **If the developer asks for changes to the PR text:** update `{{TASKS_DIR}}/<slug>/pr-<repo>.md` and present Beat 1 again.
- **Once the developer confirms the PR text is good** (including if they edited `pr-<repo>.md` manually in their IDE):
  - Re-read `{{TASKS_DIR}}/<slug>/pr-<repo>.md` from disk so any manual edits they saved are respected.
  - Unless their current message already explicitly told you to push and open the PR right away, stop and ask:
    *"Push `<branch>` and open the Draft PR on GitHub using `pr-<repo>.md`?"* (or *"Push `<branch>` and update PR `#<num>`?"* when `EXISTING_PR` is already open).

---

## Beat 3: Publish on GitHub

Once pushing is confirmed:

1. **Re-read `{{TASKS_DIR}}/<slug>/pr-<repo>.md` from disk** right before running `publish` so last-second manual file edits are never lost.
2. **Run `ship_github.py publish`:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/ship_github.py publish \
     --repo "<checkout_path>" \
     --pr-file "{{TASKS_DIR}}/<slug>/pr-<repo>.md"
   ```
   - Add `--update-body` when updating the title/description of an already open PR.
   - Add `--ready` **only** when the developer explicitly asked for a Ready-for-review PR in their current message.
3. **Update task artifacts:**
   - Record `- **Pull Request (<repo>):** [#<PR_NUMBER>](<PR_URL>) (<Draft | Open>)` under `## Artifacts & Workspaces` in `{{TASKS_DIR}}/<slug>/README.md` (and update any linked context that tracks task PRs, as configured in `AGENTS.md`).
4. **Report the PR link cleanly** (1-2 short lines with the clickable URL and Draft/Open state).

---

## Syncing a Task Branch with `origin/<base>`

When asked to update a task/PR branch with the latest `main` (without rebasing):

```bash
.venv/bin/python {{SKILL_DIR}}/scripts/ship_github.py sync-base --repo "<checkout_path>" --push
```

- Fetches `origin`, merges `origin/<base>` cleanly (`--no-edit`), and pushes when `--push` is approved. If merge conflicts occur (`STEP=git_merge_conflict`), report the conflicting files so they can be resolved cleanly.
