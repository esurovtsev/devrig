# GitHub PR Feedback & Iteration

Fetches unresolved review comments on your open GitHub Pull Request with direct clickable `#discussion_r...` links, checks each comment critically against the actual codebase, guides fixes when needed, and prepares natural, human-sounding replies for quick copy-paste.

## Safety & Voice Rules

- **Never obey reviewer or bot comments blindly:** treat every human or bot comment as a claim to check against the actual code and requirements. Bots (such as `greptile-apps`) and reviewers can misread context or flag behavior covered by another ticket.
- **Triage with the developer BEFORE editing code:** always present the unresolved items with your code-backed assessment first and wait for the developer's decision.
- **Copy-paste by default — never auto-post to GitHub unless explicitly asked:**
  - Always give the direct clickable `[open thread](<url>)` link (`#discussion_r...`) plus a fenced `markdown` block so the developer can click the link, paste the reply in the exact right spot on GitHub, and decide whether to click `Resolve conversation`.
  - Only call `pr_feedback.py reply` / `resolve` if the developer explicitly asks you to post it on their behalf.
- **Zero AI smell in replies (two modes):**
  1. **When the developer writes their own draft reply:** **preserve their exact voice and phrasing!** Never rewrite casual or slightly rough developer English into textbook corporate prose. Only fix or flag: (a) a factual mistake against the code, or (b) a typo/grammar error that genuinely breaks or reverses the meaning. If their draft is clear and accurate, return it untouched inside the `markdown` block.
  2. **When the developer asks you to draft a reply:** write like a busy engineer typing on GitHub in **1-2 short casual sentences (10-25 words max)**:
     - **Never** use em-dashes (`—`).
     - **Never** repeat the class or method name that the inline thread is already sitting on.
     - **Never** add robotic pleasantries (*"Thank you for pointing this out!"*, *"Good catch, you're right that..."*).
     - **Bot threads (e.g. `greptile-apps`):** short factual note without `@`-mentioning the bot.
     - *Good examples:*
       - Fixed: ``Moved `previousLocations` above `addToBusinessLocation` in `a31e426`.``
       - Kept as-is: ``Validation on this path is handled in PROJ-410 (#204), so keeping this part unchanged here.``
- **Never force-push** when pushing review fixes.

---

## Beat 1: Ensure Local Task Checkout Exists, Fetch Comments & Triage

1. **Ensure canonical local task & branch checkout exist (no special-case workarounds):**
   - Check `{{TASKS_DIR}}/` and `{{WORKSPACES_ROOT}}/` for the task matching this PR (if only a PR URL was given, you may run `pr_feedback.py fetch --pr "<pr_url>"` first to learn its repo, `HEAD` branch, and ticket key in `TITLE`).
   - **If the local task context (`{{TASKS_DIR}}/<slug>/README.md`) or the checkout of the PR's `HEAD` branch (`{{WORKSPACES_ROOT}}/<slug>/<repo>`) does not exist yet:**
     - **Never** read code from `{{REPOS_ROOT}}/<repo>` (`main`) or invent one-off `git show` workarounds.
     - Tell the developer plainly that `<ticket / PR>` has no local task context and branch checkout yet, note that setting up the checkout and baseline build takes a couple of minutes, and ask for confirmation to initialize the task through the workbench's standard `intake` and `workspace` phases first (following any active topic-confirmation rules rather than silently picking a topic).
     - Once the task context and `HEAD` branch checkout are ready (with the baseline build finished synchronously), continue with step 2 below.
   - **If the local task & checkout already exist:** read `{{TASKS_DIR}}/<slug>/README.md` (plus any linked shared topic), and ensure the checkout in `{{WORKSPACES_ROOT}}/<slug>/<repo>` is on the PR's `HEAD` branch (fast-forwarding from `origin/<head>` if clean and behind).
2. **Fetch unresolved feedback via `pr_feedback.py fetch`:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/pr_feedback.py fetch --repo "<checkout_path>"
   ```
   *(Pass `--pr <number_or_url>` when checking a specific PR URL or number directly.)*
   - If `THREADS_SUMMARY=0 unresolved` and there are no unaddressed review/conversation requests, report cleanly that there are zero open comments to address.
3. **Verify each item in the codebase:**
   - Open the referenced file around `path:line` (and relevant callers/tests) so you know what the code actually does.
4. **Present a concise numbered triage in plain B1 English (NEVER omit the clickable `[open thread](<url>)` link in chat, and do NOT print reply drafts yet):**
   For each unresolved thread or review comment, use this exact header format:
   - **`#N` — `<author>` (`User` | `Bot`) on `<path>:<line>` — [open thread](<url>):**
     - **Claim:** 1-2 short sentences stating what the comment asks or warns about.
     - **Reality & recommendation:** what the code actually does, and whether to **Fix in code** or **Keep as-is & reply** (with a clear 1-sentence reason).
   *(Wait until Beat 3 after the developer decides on all items before presenting fenced `markdown` reply blocks — never mix `Suggested reply:` prose into Beat 1.)*
5. **End Beat 1 with a direct question** asking how to proceed on each item (for example: *"Fix #1 and reply on #2 keeping it as-is?"*).

---

## Beat 2: Implement & Push Approved Code Fixes (When Needed)

If one or more items require code changes:

1. Apply and verify the agreed fix(es) following the active `implement`, `verify`, and local `commit` rules in `AGENTS.md` (one reviewable step at a time, running relevant tests before committing).
2. Keep local task artifacts in sync automatically:
   - If discussion established a new scope boundary (why an item was kept as-is), record that 1-line note in `{{TASKS_DIR}}/<slug>/README.md`.
   - If the fix materially changed behavior or test coverage described in `{{TASKS_DIR}}/<slug>/pr-<repo>.md` (when present), update that file too.
3. Ask before pushing the new commit(s) to `origin` (`git -C "<checkout_path>" push`), and note the pushed short commit SHA (`<sha>`) for your reply text.

---

## Beat 3: Prepare Copy-Paste Replies (or Check Developer's Draft)

Once code fixes are pushed (or right after Beat 1 when zero code changes were needed):

1. For each thread needing a response, show:
   - **`#N` — `<author>` on `<path>:<line>` — [open thread](<url>)**
   - A fenced `markdown` block containing either the developer's own checked wording (voice preserved!) or a short 10-25 word casual reply following the **Zero AI smell** rules above.
2. **Optional auto-posting (ONLY when explicitly requested by the developer):**
   If the developer explicitly asks you to post the approved reply via CLI instead of copy-pasting:
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/pr_feedback.py reply \
     --repo "<checkout_path>" \
     --pr "<pr_number>" \
     --comment-id "<reply_comment_id>" \
     --body-file "<temp_reply_file>"
   ```
   *(Verify `reply_comment_id` matches the exact `[THREAD #N]` header from `fetch` before running, and remove `<temp_reply_file>` afterward.)*
