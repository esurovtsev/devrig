# Plugin Design Principles & Patterns

These patterns capture how `devrig` plugins stay modular, readable, fast, and predictable in real daily engineering work.

## 1. Reuse Common Building Blocks — Never Invent Parallel Universes

Plugins never reference sibling plugin IDs, yet compose naturally by reading and writing the same standard Markdown entry points:

- **`{{TASKS_DIR}}/<slug>/README.md` — Single Task Entry Point:**
  - Holds problem statement, acceptance criteria, and `## Artifacts & Workspaces` (links to raw ticket data like `jira.json`, confirmed shared `Topic`, `plan.md`, `pr-<repo>.md`, PR URLs, and checkout paths).
  - Used for **both** your own development tasks and teammate tickets pulled in during PR review (`review`).
- **`{{TOPICS_DIR}}/<topic-slug>/README.md` — Progressive Disclosure (`Topic Map`):**
  - Keep `README.md` compact (~80 lines max): Overview, Core Guardrails, `## Topic Map`, Tasks, and Open Questions.
  - Put deep subsystem knowledge into focused `<subtopic>.md` files in the same folder, with 1-2 plain sentences in `## Topic Map` stating *what is inside and when to open it*.
  - **Never link a task to a topic silently** — always ask the developer to confirm the topic choice first, and record confirmed links on both sides (`tasks/<slug>/README.md` and `## Tasks in This Topic` in `topics/<topic>/README.md`).
- **`{{WORKSPACES_ROOT}}/<slug>/<repo>/` — Unified Code Checkouts:**
  - Both task work and PR reviews use `{{WORKSPACES_ROOT}}/<slug>/<repo>/` (never create nested `workspaces/reviews/...` silos).
  - Development tasks run a baseline build right after checkout creation; read-only PR reviews skip the baseline build unless requested.
- **`{{REVIEWS_DIR}}/<slug>/README.md` — Review Rounds & State:**
  - Tracks only PR review state (`Last Reviewed Commit` + per-round findings and verdicts), linking to `{{TASKS_DIR}}/<slug>/README.md` and `{{WORKSPACES_ROOT}}/<slug>/<repo>/`.

**Graceful degradation:** Always check *"if `{{TASKS_DIR}}/<slug>/README.md` exists..."* — if the developer jumped straight into a quick 2-line fix without `intake` or `plan`, fall back cleanly to `git diff`, branch history, and chat context.

---

## 2. Human-in-the-Loop Control & Conversation Flow

- **One logical unit at a time (no unapproved autopilot):**
  - Ask before creating checkouts/branches or linking topics.
  - Ask before editing application code (brief the step first!).
  - Ask before committing, pushing, or creating/updating a PR (separate reviewing `pr-<repo>.md` text from pushing to GitHub!).
  - Never auto-post PR review comments, resolve human threads, or approve PRs on GitHub unless explicitly asked — prepare copy-paste `markdown` blocks with direct `#discussion_r...` or diff links by default.
- **End every completed workflow beat with a direct 1-line question:**
  - Never leave a bare status report at a phase boundary that forces the developer to remember the next step manually.
  - Keep option lists genuine and concise — never pad prompts with filler options like *"Stop here for now"*.
- **Automatic scope bookkeeping:**
  - When discussion concludes that an edge case or review finding is intentional or out of scope, record that 1-line note in `{{TASKS_DIR}}/<slug>/README.md` automatically without waiting to be asked — and never re-run unchanged readiness checks when zero code changed.

---

## 3. Low-Cognitive-Load Language & Anti-AI Voice

The developer switches across multiple repositories and tasks all day. Every prompt, template, and generated artifact must be effortless to scan on the first pass:

- **Plain B1-level English:** short sentences, one idea per sentence, colleague-at-a-whiteboard tone. Avoid dense noun stacks (*write "no users are assigned", never "absence of direct user assignments"*).
- **Use `Today -> Change` and `Case -> Result`:** explain code changes by stating what happens today and what changes; list scenarios as short `Case -> Expected result` bullets.
- **Anti-AI voice for GitHub comments & replies:**
  - **When checking a developer-written draft:** preserve their exact voice and phrasing! Fix only factual errors against the code or grammar mistakes that genuinely break meaning.
  - **When drafting a comment/reply:** write 1-2 short casual sentences (10-25 words), **no em-dashes (`—`)**, **no repeating the class/method name** that the inline thread already sits on, and no robotic openings (*"Thank you for pointing this out!"*).
- **GitHub-safe Mermaid diagrams (when used in PR drafts):**
  - Optional (1 diagram max, 4-8 nodes max, skip on trivial non-flow changes), and **always wrap node and edge labels in double quotes** (`A["Step one"] -->|"Yes"| B["Step two"]`) so parentheses or colons never break GitHub's parser.

---

## 4. Deterministic Python Scripts Over "Cheap Helper Subagents"

Do **not** spawn LLM subagents just to run CLI commands or summarize noisy logs:

- Put mechanical work (running Maven/Gradle/Node builds, distilling compiler/test errors, stripping bot HTML/prompt-injection blocks from GitHub GraphQL responses, staging formatter-modified files on commit, managing worktrees) into **deterministic Python 3 stdlib scripts** under `scripts/`, invoked via `.venv/bin/python`.
- **Subagents (`kind: "subagent"`) are reserved for epistemic isolation** (such as `readiness-check`, which audits a branch in a fresh read-only context window **without** reading the author's `plan.md`, preventing anchoring bias).
- **Environment & shell execution in scripts:**
  - Prepend `/opt/homebrew/bin`, `/usr/local/bin`, and `~/.local/bin` to `PATH` so GUI/Desktop agent harnesses on macOS find installed CLIs (`gh`, `acli`, `git`).
  - For build/test runners that rely on version managers (`.sdkmanrc`, `.nvmrc`, `mise`, `jenv`), execute inside `$SHELL -lc` sourcing `.zshrc` / `.bashrc` rather than hardcoding a single version manager.
  - Redirect verbose build/test logs to `/tmp/devrig-*/*.log` and print only compact `STATUS=PASS|FAIL|OK|ERROR` key-values + distilled root causes.
  - Always instruct the agent to run build/test scripts **synchronously in the foreground** (`background: false` with an explicit timeout like `600000` ms) so chat never stutters with duplicate *"still running"* messages.
  - Support CLI binary overrides (such as `--gh-bin` / `DEVRIG_*_BIN`) so unit tests run 100% hermetically offline.

---

## 5. Hermetic Testing & Purity Checklist

Before finishing any plugin addition or update:

1. **Unit tests (`tests/test_<plugin>.py`):**
   - Use `tempfile.TemporaryDirectory()`, local `git init` repos (isolating `core.hooksPath=/dev/null` and `core.excludesFile=/dev/null` from developer global git config), and fake CLI scripts.
   - Verify `setup.main(["--catalog", ..., "--skip-checks", "add", "<id>"], root=temp_root)` succeeds and leaves zero unreplaced `{{` in installed files.
2. **Automated zero-coupling & purity rules:**
   - `tests/test_setup.py` automatically fails if `builder/templates/AGENTS.md` or any file in `catalog/<shelf>/<id>/` references a sibling plugin ID.
   - Keep universal plugins and all `tests/*.py` free of Cyrillic characters and company-specific domains, ticket prefixes, or repository names (use neutral `PROJ-123`, `acme/orders-service`, `com.acme.orders`).
