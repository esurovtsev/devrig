# Repository Catalog

Maintains `{{REPOS_CATALOG_FILE}}` and produces an **explicit, developer-approved list of repositories** for a task before any branches or checkouts are created.

## Workflow 1: Select & Confirm Repositories for a Task

1. **Check if repositories are already approved:**
   - Read the task's `{{TASKS_DIR}}/<slug>/README.md` (if present) and any linked `Topic` `README.md`.
   - If the task header already has a confirmed `- **Repositories:** ...` list (not empty/`TBD`/`none`) and the developer did not ask to add or change repositories, use that confirmed list without prompting again.

2. **Gather candidate repositories:**
   - Read `{{REPOS_CATALOG_FILE}}` if it exists.
   - If `{{REPOS_CATALOG_FILE}}` is missing or does not cover obvious candidates, list local repositories on disk:
     ```bash
     .venv/bin/python {{SKILL_DIR}}/scripts/inspect_repo.py --list-candidates "{{REPOS_ROOT}}"
     ```
   - Rank the strongest matches (1-5 repositories) from both direct mentions in the task/prompt and related domain services in `{{REPOS_CATALOG_FILE}}` or the linked `Topic`.

3. **Always confirm the repository list with the developer:**
   - Never silently assume a single mentioned repository is the complete list — sibling services (such as auth, gateway, or shared contract repos) often need coordinated changes.
   - Ask an interactive question (`multiple: true` when supported) presenting the top candidate(s) with `(Recommended)` on the primary match(es), and explicitly ask whether any additional repositories should be included (allowing custom names if a repository is not listed).

4. **Onboard any newly chosen repositories:**
   - For every approved repository that does not yet have a `## <repo-name>` section in `{{REPOS_CATALOG_FILE}}`, run **Workflow 2** right away so its path, URL, domain summary, toolchain, and build/test commands are saved for this task and future tasks.

5. **Record the approved list & propose the next step:**
   - Write or update `- **Repositories:** <repo1>, <repo2>` in the metadata header of `{{TASKS_DIR}}/<slug>/README.md` (when a task `README.md` exists).
   - Briefly confirm the approved repositories (noting any newly indexed entries in `{{REPOS_CATALOG_FILE}}`) and ask to proceed with preparing their checkouts and running baseline builds (unless the developer already asked to prepare them in the same request, in which case proceed right into checkout preparation).

---

## Workflow 2: Onboard or Refresh a Repository in `{{REPOS_CATALOG_FILE}}`

1. **Inspect deterministic signals first:**
   ```bash
   .venv/bin/python {{SKILL_DIR}}/scripts/inspect_repo.py "<repo-name-or-path>" --repos-root "{{REPOS_ROOT}}"
   ```
   - If the repository is not found locally, use the known Git URL or ask for an existing local path or a Git URL. Do not guess the URL.
   - If a clone is needed, use the GitHub clone rules below for `github.com`. Show the URL and the destination `{{REPOS_ROOT}}/<repo>` and ask for approval. Do not clone over an existing directory. If the destination is already the right repository, use it; otherwise ask for another path.
   - After approval, run `git clone -- "<url>" "<destination>"`. Keep the clone for future tasks and inspect it with the same script. If a GitHub clone fails for lack of access, follow the retry rule below. If cloning still fails, report the Git error and stop onboarding that repository.

2. **Read repository documentation & agent instructions:**
   - Read the root `README*` and any agent instruction files listed under `DOCUMENTATION_AND_GUIDANCE_FILES` (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`) inside that repository.
   - Derive **evidence-backed** fields only:
     - **Domain:** 1-2 concrete sentences naming what business domain, APIs, or responsibilities this project owns (written so future task matching works accurately).
     - **Stack & Toolchain:** detected languages, frameworks, build wrapper, and exact version pins from `.sdkmanrc` / `.nvmrc` / `.python-version` when present.
     - **Build / Test / Targeted test:** use commands explicitly documented by the repository (`AGENTS.md` / `CLAUDE.md` / `README`) or clearly defined in build scripts (`package.json` scripts, `Makefile`, `mvnw`/`gradlew`), using CI config only as supporting evidence. Preserve wrappers (`./mvnw`, `./gradlew`, `pnpm`, etc.). Omit any command field that cannot be determined reliably rather than guessing.
     - **Local skills:** when `LOCAL_SKILLS` lists repository-scoped skills, record their IDs and relative paths (for example `` `testing` (`.agents/skills/testing/SKILL.md`), `service` (...) ``) so downstream planning, coding, and review steps know which repository skills exist.

3. **Save to `{{REPOS_CATALOG_FILE}}`:**
   - Create `{{REPOS_CATALOG_FILE}}` if missing, or update/append the `## <repo-name>` section following `{{SKILL_DIR}}/templates/repos.md`, preserving all other repository entries.

---

## GitHub clone rules

1. Use the protocol the developer asks for. Otherwise read `git config --global --get devrig.githubCloneProtocol`. Use `ssh` or `https` if set; otherwise start with the known URL. A browser link does not count as a protocol choice.
2. Build the URL from the known owner and repository: `git@github.com:<owner>/<repo>.git` or `https://github.com/<owner>/<repo>.git`. Before asking to clone, check access with `git ls-remote -- "<url>" HEAD` without login prompts. If access fails, check the other protocol for the same repository. Also do this if an approved clone fails for lack of access and the other protocol was not checked earlier. If neither works, report the access problem and stop.
3. If the other protocol works, offer a short choice such as `Use SSH once` or `Use SSH and remember it`. The developer can just say `SSH`; do not ask them to type the URL or path. Show the actual URL and destination in the clone approval or retry question. Only clone after approval for that URL.
4. If the developer asks to remember the choice, save it after a successful clone: `git config --global devrig.githubCloneProtocol ssh` (or `https`). This setting is only for future GitHub clones by devrig. Do not change credential settings or existing remotes.

## Workflow 3: Direct Catalog Requests from Chat

The developer can also ask directly in chat to add or refresh repositories (for example, *"index orders-service and auth-service into repos.md"* or *"refresh all repositories in repos.md"*). Run **Workflow 2** for each target repository and summarize what was added or updated.
