# Safe Git Commit

Creates clean, local-only Git commits on task branches with pre-commit formatter support and distilled hook diagnostics.

## Commit Message Convention

- **With a ticket key:** `<TICKET>: <Short imperative description>` in plain, clear English (~72 characters max), for example:
  `PROJ-123: Skip user sync when no default admin exists`
- **Without a ticket key:** `<Short imperative description>`, for example:
  `Skip user sync when no default admin exists`
- Never write placeholder messages such as `WIP`, `step 1`, or `fix tests` — every commit should stand cleanly on its own in `git log`.

## Workflow

1. **Inspect changes & confirm with the developer:**
   - Run `git -C "<checkout_path>" status --short` so you know every modified and untracked file.
   - Unless the developer already supplied or approved the commit in their current message, show the proposed commit message (and list of files if non-obvious) and ask to confirm.

2. **Run `commit.py`:**
   - Stage and commit all changes in the checkout:
     ```bash
     .venv/bin/python {{SKILL_DIR}}/scripts/commit.py \
       --repo "<checkout_path>" \
       -m "<commit message>"
     ```
   - Or restrict to specific paths if unrelated local files should stay uncommitted:
     ```bash
     .venv/bin/python {{SKILL_DIR}}/scripts/commit.py \
       --repo "<checkout_path>" \
       -m "<commit message>" \
       --path "<file1>" --path "<file2>"
     ```

3. **Handle the outcome:**
   - **`STATUS=OK`:** report the short commit hash and subject (noting if `REFORMATTED=...` shows a hook auto-formatted files) and confirm whether the working tree is now clean.
   - **`STATUS=HOOK_FAILED`:** read `--- HOOK FAILURE SUMMARY ---`:
     - **Clear code, lint, format, or schema issue:** fix the problem in the repository and re-run `commit.py`.
     - **Secret-scanner match (e.g. `detect-secrets`) or broken hook environment:** do **not** bypass hooks — report the exact failure to the developer and ask how to proceed.
   - **Strict rules:** never pass `--no-verify` to Git, never amend published commits, and never run `git push` from this skill.
