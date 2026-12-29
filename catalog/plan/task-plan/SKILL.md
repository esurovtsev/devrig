# Code-Backed Implementation Plan

Builds a concise, practical implementation plan by combining **task requirements** with **direct inspection of the actual code and tests** inside `{{WORKSPACES_ROOT}}/<slug>/`.

## When to Create `plan.md` vs Keep It Inline

- **Trivial change** (obvious 1-2 file fix, typo, config tweak, or single straightforward assertion with no design choices): **do not create `plan.md`**. State the 2-3 line plan directly in chat and ask for the developer's go-ahead.
- **Multi-step or non-trivial task** (multiple behavior branches, test scenarios, or repositories): write `{{TASKS_DIR}}/<slug>/plan.md` following the workflow below.

## Workflow

### 1. Gather Requirements & Repository Rules

1. Read `{{TASKS_DIR}}/<slug>/README.md` (and its linked `Topic` `README.md`, if any) so all acceptance criteria, rollout rules, and style constraints are clear.
2. If `{{TASKS_DIR}}/<slug>/plan.md` already exists:
   - Read it first. If `Status: Approved` and the developer is ready to implement, do not rewrite the plan unless asked.
   - If the developer gave feedback on a `Draft` plan, revise `plan.md` accordingly.
3. For each repository checkout inside `{{WORKSPACES_ROOT}}/<slug>/`:
   - Read its root `AGENTS.md` / `CLAUDE.md` (if not read yet in this session).
   - Check its repository-local skills by reading `.agents/skills`, `.claude/skills`, and `.opencode/skills` inside that checkout (do not rely on generic `glob`, which skips hidden folders, and remember the outer workbench does not auto-load nested repository skills). Read the `SKILL.md` of every local skill relevant to the task — **especially testing, service, DAO/persistence, API, or authorization skills** — so your plan and test strategy follow the repository's real conventions.

### 2. Explore the Actual Codebase (Never Plan Blindly from Ticket Text)

Inspect the code inside `{{WORKSPACES_ROOT}}/<slug>/<repo>/` using `grep`, `glob`, and `read` (or a read-only `explore` subagent for broad searches across large repos):

- **Target production code:** read the exact classes, methods, callers, and surrounding transaction/error-handling logic affected by the change.
- **Reality check against the ticket:** verify whether the ticket's assumptions match the current code on `main`. Note any hidden callers, feature flags, architectural rules (such as ArchUnit stores), or side effects not mentioned in the ticket.
- **Existing tests:** locate the existing unit/integration test classes covering this area. Check how fixtures, mocks, and assertions are written so new tests match local style.
- **Multi-repository check:** inspect every repository checked out under `{{WORKSPACES_ROOT}}/<slug>/`. If one of the checked-out repositories turns out to need no code changes, verify that in code and state why explicitly in `Codebase Findings`.

### 3. Write `{{TASKS_DIR}}/<slug>/plan.md` (`Status: Draft`) & Register Link

Keep the plan easy to scan in seconds — use short, plain sentences (`Today -> Change` and `Case -> Expected result`), never dense academic summaries or copy-pasted ticket prose. Follow `{{SKILL_DIR}}/templates/plan.md` and add `- **Implementation plan:** [plan.md](./plan.md) — Status: Draft` under `## Artifacts & Workspaces` in `{{TASKS_DIR}}/<slug>/README.md` (when a task `README.md` exists):

- **`## Codebase Findings`:** 3-8 factual bullets citing exact file paths, methods, existing test classes, and relevant code behavior discovered in Step 2.
- **`## Implementation Steps`:** checkable `- [ ]` items grouped by repository when multiple repos are involved. Name the exact files/methods to change and the exact test cases to add or update. Do **not** edit any repository files during planning.
- **`## Verification`:** the exact targeted test class(es) and build checks to run during implementation.
- **`## Open Questions / Mismatches`:** any discrepancy between the ticket and the code, or design choices needing a decision (`- None.` if everything aligns cleanly).

### 4. Align with the Developer

- Explain the plan in chat using plain everyday words: state briefly how the code works today, what will change, and list the test cases as simple `Case -> Result` bullets (plus any open questions).
- Ask the developer whether to **approve the plan and start implementation** or adjust anything first.
- Once the developer approves the plan (either now or at the start of implementation), update `- **Status:** Draft` to `- **Status:** Approved` in `{{TASKS_DIR}}/<slug>/plan.md` (and update the status note on the `plan.md` link in `{{TASKS_DIR}}/<slug>/README.md`).
