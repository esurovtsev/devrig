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
Need plugins for your team? Start a local pack from your `devrig` folder:

```bash
./setup init-pack
```

Pick a folder name and accept the suggested path next to `devrig`, or enter a different path. The wizard adds `AGENTS.md`, guides, a README, and tests, then links the pack to your local setup. It asks at the end if you want to run `git init`. Open your agent in the new pack folder to build plugins.

Already have a pack? Run `./setup --extra-catalog ../my-team-plugins` from `devrig` to link it.

---

## ❓ FAQ

**Do I need to install every plugin?** No. Start with the tools you need. Empty shelves are fine, and you can change your choices later with `./setup`.

**How do I know which tools a plugin needs?** Check its card in the [plugin catalog](https://esurovtsev.github.io/devrig/). Run `./setup doctor` to check the tools and sign-in for plugins you already installed.

**How do I update my plugins?** Pull the latest changes in `devrig` and in any packs you use. Then run `./setup update` from `devrig`.

**Where should I put a new plugin?** If it can help other teams, open a pull request here. For internal tools or rules, keep the plugin in a separate pack and share that pack with your team.

**How do I set up plugins for my company?** Run `./setup init-pack` from your `devrig` folder. Choose a name and a location for the pack. The wizard links it to your local setup and asks if you want to set up Git. Open your agent in the new pack folder and describe the plugin you need. The pack's `AGENTS.md` and guides explain how to build it. To share the pack, publish it in a repo your team can access. Teammates can clone it and run `./setup --extra-catalog ../my-team-plugins` from `devrig`, using the path to their copy.

---

## 📜 License

[MIT](./LICENSE) — use it at home, use it at work, build cool stuff.
