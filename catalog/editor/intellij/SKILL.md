# IntelliJ IDEA Project Opener

Opens each repository checkout as its own standalone IntelliJ IDEA project in the active IntelliJ instance (never combining unrelated repository roots into a single parent folder), and prefixes `.idea/.name` with the task/review slug when `.idea/` is gitignored so tabs are easy to tell apart across concurrent tasks.

## Workflow

### 1. Decide Which Repositories to Open

- Identify the active task or review `<slug>` and its prepared checkout directories under `{{WORKSPACES_ROOT}}/<slug>/` (or `{{REVIEWS_DIR}}/`).
- **Single repository:** once the developer confirms opening in IntelliJ (or asked directly to open it), open that repository without extra questions.
- **Multiple repositories:** if the developer asked to open *"all"* or named specific repositories, open those directly. Otherwise, ask a concise question offering:
  1. Open all prepared repositories (`<repo1>`, `<repo2>`, ...) `(Recommended)`
  2. Or select only specific repositories (helpful when a task includes non-JVM frontend repos opened in another editor).

### 2. Launch IntelliJ IDEA

Run the helper script once with all selected repository paths:

```bash
.venv/bin/python {{SKILL_DIR}}/scripts/open_idea.py \
  --task "<slug>" \
  "<checkout_path_1>" ["<checkout_path_2>" ...]
```

- When `.idea/` is gitignored in a repository, the script sets `.idea/.name` to `<slug> · <repo>` so parallel tasks on the same codebase have distinct window titles while keeping `git status` clean.
- Opening each selected repository in its own IntelliJ window is the expected behavior — do **not** run `osascript` or try to manipulate macOS windows.
- Report which projects were opened (and their titles), then propose the next logical step if work is continuing.
