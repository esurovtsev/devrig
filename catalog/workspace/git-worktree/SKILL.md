# Git Worktree Checkouts

Prepares isolated, lightweight Git worktrees under `{{WORKSPACES_ROOT}}/<slug>/<repo>/` backed by local repositories, leaving your main repository checkouts and uncommitted files untouched.

## Workflow 1: Prepare & Verify Task Worktree(s)

1. **Resolve the task `<slug>` and target repositories:**
   - Check available task/workspace context for the `<slug>` and approved repository list (or ask the developer which repositories to prepare if not yet decided).
   - Keep new branch names at most **35 characters total** and at most **29 characters excluding hyphens** (including any ticket key) so CI/CD certificate and ingress limits are never exceeded.
   - Locate each base repository locally (from known repository metadata or `{{REPOS_ROOT}}/<repo>`). If it is missing, use the known Git URL or ask for an existing local path or a Git URL. Do not guess the URL.
   - For a missing repository, use `{{REPOS_ROOT}}/<repo>` as the clone destination. If that path is already the right repository, use it. If an unrelated directory is there, ask for another path instead of cloning over it.

2. **Confirm before creating checkouts:**
   - Ensure the developer has approved preparing the checkout(s) (either in their current message or via your previous prompt).
   - If a clone is needed, use the GitHub clone rules below for `github.com`. Show the URL and destination in the same approval request as worktree creation. If checkout creation is already approved, ask only about the clone.
   - After approval, run `git clone -- "<url>" "<destination>"` and keep the clone for future tasks. Use it as `--base-repo` below. If a GitHub clone fails for lack of access, follow the retry rule below. If cloning still fails, report the Git error and skip worktree creation for that repository.

3. **Run `worktree.py create` once per repository:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/worktree.py create \
     --base-repo "<local_repo_path>" \
     --dest "{{WORKSPACES_ROOT}}/<slug>/<repo>" \
     --branch "<slug>"
   ```
   - **What the script does automatically:** fetches `origin --prune`, fast-forwards local `main`/`master` when it is not currently checked out, and creates the worktree on `<slug>` from `origin/<default-branch>` with `--no-track` (or attaches to an existing `<slug>` / `origin/<slug>` branch). Re-running on an existing matching worktree is a safe no-op.
   - **On `STATUS=ERROR`:** never force or delete anything silently. Read `STEP`, `GIT_STDERR`, and `HINT` from the script output and present clear options to the developer.

4. **Register checkout paths in the task `README.md`, read repo guidance, & run baseline build (same step):**
   - If `{{TASKS_DIR}}/<slug>/README.md` exists, record or update the worktree path(s) and branch under `## Artifacts & Workspaces` (`- **Checkouts:**`), so any future session immediately knows where the code lives on disk.
   - Check each created worktree root (`{{WORKSPACES_ROOT}}/<slug>/<repo>/`) for `AGENTS.md`, `CLAUDE.md`, or `README.md` so repository-local rules and build instructions are respected.
   - For development tasks, immediately verify that each newly created worktree builds cleanly before stopping (when preparing a checkout solely for a read-only PR review, skip the baseline build unless the developer asks to build or run tests):
     - Follow the active **`verify`** phase mode in `AGENTS.md` (use the matching verification tool if one is installed for this stack; if `verify` has no plugin installed, determine the build command from known repository metadata or the repository's own docs/build files and run a baseline build yourself).
   - Report one combined summary (worktree path, branch/`HEAD`, and baseline build result), then propose the next logical step (such as inspecting the relevant code and drafting an implementation plan, or opening the project in the IDE if an `editor` tool is active).

---

## GitHub clone rules

1. Use the protocol the developer asks for. Otherwise read `git config --global --get devrig.githubCloneProtocol`. Use `ssh` or `https` if set; otherwise start with the known URL. A browser link does not count as a protocol choice.
2. Build the URL from the known owner and repository: `git@github.com:<owner>/<repo>.git` or `https://github.com/<owner>/<repo>.git`. Before asking to clone, check access with `git ls-remote -- "<url>" HEAD` without login prompts. If access fails, check the other protocol for the same repository. Also do this if an approved clone fails for lack of access and the other protocol was not checked earlier. If neither works, report the access problem and stop.
3. If the other protocol works, offer a short choice such as `Use SSH once` or `Use SSH and remember it`. The developer can just say `SSH`; do not ask them to type the URL or path. Show the actual URL and destination in the clone approval or retry question. Only clone after approval for that URL.
4. If the developer asks to remember the choice, save it after a successful clone: `git config --global devrig.githubCloneProtocol ssh` (or `https`). This setting is only for future GitHub clones by devrig. Do not change credential settings or existing remotes.

## Workflow 2: Inspect or Remove Worktrees

- **Inspect status:**
  ```bash
  .venv/bin/python {{SKILL_DIR}}/scripts/worktree.py status "{{WORKSPACES_ROOT}}/<slug>/<repo>"
  ```
- **Safely remove a finished task worktree** (refuses if uncommitted/untracked files exist; pass `--delete-branch` only after confirming commits are pushed or merged on `origin`, and remove or mark the checkout entry in `{{TASKS_DIR}}/<slug>/README.md` if present):
  ```bash
  .venv/bin/python {{SKILL_DIR}}/scripts/worktree.py remove "{{WORKSPACES_ROOT}}/<slug>/<repo>" [--delete-branch]
  ```
