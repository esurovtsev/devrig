# Maven Build & Test Runner

Runs Maven (`./mvnw` or `mvn`) builds, formatting, and JUnit/Surefire tests outside the LLM context window. Full Maven output is written to a temporary log file on disk; stdout returns only `STATUS=PASS` or `STATUS=FAIL` with distilled compiler/Surefire errors.

## Automatic Runner Selection

Use `maven-runner` whenever the target repository uses Maven:
- `{{REPOS_CATALOG_FILE}}` lists Maven / `./mvnw` under `Stack & Toolchain`, or
- `pom.xml` exists at the repository checkout root.

*(If a task touches multiple repositories with different stacks, use `maven-runner` only for the Maven repositories and use the corresponding stack runner for non-Maven repositories.)*

## How to Run

- **Environment & Java versions are automatic:** `run_maven.py` runs inside the developer's login shell profile (`~/.zshrc` / `~/.bashrc`) in `--repo`, which automatically activates any local version manager (`.sdkmanrc`, `jenv`, `mise`, `asdf`, or `JAVA_HOME`). Do **not** probe `JAVA_HOME`, `java -version`, `/usr/libexec/java_home`, or `~/.sdkman` beforehand, and do **not** prepend `env JAVA_HOME=...` — invoke `run_maven.py` directly.
- **Always run synchronously in the foreground:** never pass `background: true` when calling `run_maven.py` (background runs split your turn and spam duplicate *"build is still running"* messages). Read the repository's entry in `{{REPOS_CATALOG_FILE}}` first (when present) so you pass its documented `Build` or `Targeted test` recipe via `--command`, with a generous foreground shell timeout (such as `600000` ms / 10 minutes) so Maven finishes cleanly in one turn.

### 1. Build / Compile Verification

With a `Build` recipe from `{{REPOS_CATALOG_FILE}}`:
```bash
.venv/bin/python {{SKILL_DIR}}/scripts/run_maven.py \
  --repo "<checkout_path>" \
  --action build \
  --command '<Build recipe from repos.md>'
```

Without a custom recipe (runs `./mvnw test-compile`, optionally scoped to `--module`):
```bash
.venv/bin/python {{SKILL_DIR}}/scripts/run_maven.py \
  --repo "<checkout_path>" \
  --action build \
  [--module <module-name>]
```

### 2. Targeted Tests (Preferred) or Module Tests

With a `Targeted test` recipe from `{{REPOS_CATALOG_FILE}}` (containing `{tests_csv}` or `{tests}`):
```bash
.venv/bin/python {{SKILL_DIR}}/scripts/run_maven.py \
  --repo "<checkout_path>" \
  --action test \
  --command '<Targeted test recipe from repos.md>' \
  --test <TestClassOrClass#method> [--test <AnotherTest>]
```

Without a custom recipe:
```bash
.venv/bin/python {{SKILL_DIR}}/scripts/run_maven.py \
  --repo "<checkout_path>" \
  --action test \
  [--module <module-name>] \
  --test <TestClassOrClass#method>
```

## Handling Results

- **`STATUS=PASS`:** report the clean pass and duration in one line, then propose the next step.
- **`STATUS=FAIL` with `HINT=Docker...`:** ask the developer to start Docker and confirm before retrying.
- **`STATUS=FAIL`:** inspect the `--- FAILURE SUMMARY ---` lines (compiler errors and Surefire failure snippets). Read specific lines from `LOG=...` **only** if the summary is insufficient to diagnose the failure — never dump the entire log file into chat.
