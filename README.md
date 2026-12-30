# 🧰 devrig

**Your personal LEGO workbench for AI coding agents.**

[Browse plugins and build your setup command](https://esurovtsev.github.io/devrig/).

AI coding agents are magical — right up until you juggle four microservices, three tickets, a 5,000-line build log eating half the context window, and can't decide whether today is an **OpenCode**, **Claude Code**, or **Codex** day.

**`devrig`** fixes the chaos without locking you into a rigid framework. You pick the tools you want from the terminal once, and your agent gets a clean, human-paced workspace that works **simultaneously in OpenCode, Claude Code, and Codex**.

No `node_modules`. No custom slash-commands to memorize. Just plain English and sharp tools.

---

## ⚡ 30-Second Quickstart

*(Requires Python 3.9+ and Git.)*

```bash
git clone https://github.com/esurovtsev/devrig.git && cd devrig
./setup
```

The interactive menu asks where your repos live, lets you snap plugins onto shelves, and checks that your CLI tools are logged in.

Then launch **OpenCode**, **Claude Code**, or **Codex** right in this folder and say `hi` — or drop a ticket key or PR link.

---

## 🛠️ A Workbench, Not a Conveyor Belt

Think of `devrig` as a pegboard above your desk with **9 tool shelves**. Every shelf works even when empty, and you only grab what fits the job in front of you:

```mermaid
flowchart LR
    You(["🧑‍💻 You + IDE"]) <--> Rig["🧰 devrig\n(OpenCode · Claude · Codex)"]
    Rig --> Notes["🗂️ Living Notes\ntasks · topics · reviews"]
    Rig --> Code["🌿 Clean Worktrees\nisolated per task"]
    Rig --> Check["🕵️ Fresh-Eyes Reviewer\nzero plan bias"]
```

- **📥 Intake & Shared Memory:** Pull tickets and keep cross-task domain rules in compact `Topic Maps` — so ticket #5 remembers what ticket #1 taught you without re-reading a novel.
- **🌿 Instant Checkouts & IDE Windows:** Spin up isolated `git worktree` branches in seconds and pop them open in IntelliJ with the task name right on the window title.
- **👣 Step-by-Step Coding (You Stay at the Wheel):** The agent briefs each step *before* touching code, runs noisy builds outside chat, and pauses so you review small, clean diffs in your IDE.
- **🕵️ Honest Pre-PR Check:** Before opening a PR, an isolated read-only reviewer checks your code against the real ticket — and is forbidden from peeking at your scratchpad plan, so it catches blind spots instead of rubber-stamping them.
- **🚀 PRs & Replies Without "AI Smell":** Drafts PR descriptions (with tiny Mermaid flows when helpful) for your review first, and prepares short, human-sounding review replies while leaving your own rough English untouched.

---

## 🕹️ Everyday Terminal Commands

All setup lives in the terminal so setup rules never pollute your agent's brain:

```bash
./setup          # Interactive menu: toggle plugins, tweak paths, run checks
./setup update   # Update installed plugins after git pull
./setup doctor   # Check that git, gh, java, Jira CLI, or IDE are happy
```

Need scriptable flags (`add`, `set`, `remove`, `paths`, `clean`)? Run:

```bash
./setup --help
```

---

## 🧪 Make It Yours (Zero Manual Boilerplate)

### 1. Build new plugins by chatting
Want a Gradle or Node test runner, Linear intake, GitLab MRs, or a VS Code opener? Don't read specs — **`builder/` has a built-in Plugin Studio**:

```bash
cd builder
# Open OpenCode, Claude Code, or Codex right here and ask for the plugin you want!
```

The agent inside `builder/` already knows the schema, exclusive `slot` rules, SemVer checks, and writes hermetic unit tests for you.

### 2. Keep company plugins in a private pack (no messy forks!)
Using `devrig` at work with internal PR templates or deploy tags? Spin up a standalone private plugin repo in one command:

```bash
./setup init-pack ../my-company-plugins
cd ../my-company-plugins   # Open OpenCode, Claude Code, or Codex here and build away!
```

`init-pack` creates a fresh Git repo with its own Plugin Studio (`AGENTS.md`, guides, and unit tests) and links it to your local `rig.json`. Teammates attach an existing pack anytime with `./setup --extra-catalog ../my-company-plugins`.

---

## 📜 License

[MIT](./LICENSE) — use it at home, use it at work, build cool stuff.
