# Step-by-Step Guided Implementation

Executes implementation in small, transparent increments so the developer always sees the step plan in detail before any code is touched, reviews an isolated diff in their IDE after each step, and can commit completed steps locally to clear the IDE diff before the next step.

## Preparation (Once Before Step 1)

1. Read `{{TASKS_DIR}}/<slug>/README.md` first (the task's entry point) and follow its `## Artifacts & Workspaces` links — including any linked shared topic, checkout paths, and implementation plan (e.g. `plan.md`).
   - If the developer explicitly ruled any item or finding out of scope (for example, handled in another ticket), record that 1-line scope boundary in `{{TASKS_DIR}}/<slug>/README.md` right away so it is preserved on disk.
   - If the plan has `- **Status:** Draft` and the developer just approved it, update the plan (and its link note in `README.md`) to `Approved`.
   - Organize the unchecked `- [ ]` items into clear numbered steps (`Step 1 of K`, `Step 2 of K`, ...). You may group a tiny production edit with its directly paired unit test when they form one small, cohesive diff; keep integration tests or separate behaviors as their own steps.
   - If `plan.md` was skipped on a small task, outline 1-3 numbered steps in chat.
2. Read the target repository's `AGENTS.md` / `CLAUDE.md` and relevant local skills (`.agents/skills/`, `.claude/skills/`, `.opencode/skills/`) inside `{{WORKSPACES_ROOT}}/<slug>/<repo>/`.

---

## The Strict Step Loop (Never Skip Beats or Chain Steps)

### Beat 1: Brief Step N & Stop for Go-Ahead (Mandatory Before Editing Code)

**Hard rule:** Requests such as *"approve the plan and start implementation"* or *"continue implementation"* mean **present the Beat 1 briefing and stop**. Never edit or create repository code/test files until the developer has seen the Beat 1 briefing for Step N and confirmed starting Step N.

Present **Step N of K** in plain, easy-to-scan language (short sentences, zero dense noun stacks):
- **Step position:** `Step N of K` and which `plan.md` item(s) it covers.
- **Today -> Change:** in 2-3 simple sentences, what the code does right now and what we are changing in each file/method.
- **Cases / tests in this step:** short `Case -> Expected result` bullets (one bullet per scenario, never packed into one long sentence).
- **How we verify it:** the exact build/test command that will run.

End Beat 1 by asking the developer to confirm starting Step N (`Start Step N (Recommended)`), so they can ask questions, tweak the design, or approve.

### Beat 2: Implement & Verify Only Step N

Once the developer confirms `Start Step N`:
- Edit code strictly within the scope of Step N (never touch Step N+1).
- Run compilation and the targeted test(s) for Step N via the active `verify` phase mode in `AGENTS.md` (or the repository's documented build/test commands when no `verify` plugin is installed).
- Fix compilation or test failures within Step N until verification passes. Pause and consult the developer if an unexpected behavioral mismatch or design trade-off appears.

### Beat 3: Pause for IDE Diff Review (Clear Status + Explicit Choices)

As soon as Step N compiles and passes its tests, **stop for IDE review** and report in plain, scannable bullets:
- **Progress:** `Step N of K — Ready for IDE Review` (plus 1 short line naming what is left).
- **What changed:** each file touched and what changed in plain words, plus which tests passed.
- **Proposed local commit message** (if the developer chooses to commit this step): `<TICKET>: <Short imperative summary>` (or without prefix when no ticket exists).

Ask the developer how to proceed after checking the diff in their IDE:
- **When further steps (`Step N+1`) remain:**
  1. **Approve Step N, commit locally (`<proposed message>`), and brief Step N+1 `(Recommended)`** — clears uncommitted changes in the IDE so Step N+1's diff stays isolated.
  2. **Approve Step N without committing and brief Step N+1.**
  *(Or type any review feedback in chat to refine Step N before approving.)*
- **When Step N is the final step (`N == K`):**
  1. **Approve final step and commit locally (`<proposed message>`) `(Recommended)`**
  2. **Approve final step without committing yet.**
  *(Or type any review feedback in chat to refine Step N.)*

If the developer gives review feedback instead of approving, apply the requested adjustments in Step N, re-verify, and present Beat 3 again.

### Beat 4: Close Step N & Transition Cleanly

When the developer approves Step N:
1. Mark the completed item(s) `- [x]` in `{{TASKS_DIR}}/<slug>/plan.md` (when `plan.md` exists).
2. If they chose to commit locally, create the local commit on the task branch without pushing (following whatever commit tool/rules are active in `AGENTS.md`, or standard `git commit` if none is installed).
3. **If further steps remain:** immediately output the **Beat 1 briefing for Step N+1** in the same response and **stop** waiting for confirmation to start Step N+1!
4. **If all steps are `[x]`:** mark satisfied Acceptance Criteria `- [x]` in `{{TASKS_DIR}}/<slug>/README.md` (when present), verify `git status` has no stray temporary files, summarize the completed branch state in 2-4 plain sentences, and **end your reply with a direct 1-line question** proposing the next task phase from `AGENTS.md` (never end with a bare status statement).
