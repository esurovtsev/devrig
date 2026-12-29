# 🧩 {{PACK_NAME}}

Custom plugin pack for [**devrig**](https://github.com/esurovtsev/devrig) — works across **OpenCode**, **Claude Code**, and **Codex**.

## ⚡ Quickstart

Clone this repository next to your `devrig` checkout and attach it once:

```bash
cd ../devrig
./setup --extra-catalog ../{{PACK_NAME}}
```

`devrig` remembers this pack in `rig.json`, so future `./setup status`, `./setup update`, and `./setup doctor` runs include it automatically.

## 🧪 Adding or Editing Plugins

Open **OpenCode**, **Claude Code**, or **Codex** directly inside this repository and describe the plugin you want to build or change.

- `AGENTS.md` and `guides/` give your agent the full `devrig` plugin spec and slot rules out of the box.
- Run tests anytime with:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
  ```
