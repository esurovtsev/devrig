# 🧩 {{PACK_NAME}}

This pack adds team tools to [devrig](https://github.com/esurovtsev/devrig), a workbench for AI coding agents. The [devrig site](https://esurovtsev.github.io/devrig/) shows the built-in tools.

## Use this pack

Get a local copy of this pack. If you do not have `devrig` yet, clone it:

```bash
git clone https://github.com/esurovtsev/devrig.git
```

From your `devrig` folder, run this command with the path to your copy of the pack:

```bash
./setup --extra-catalog "/path/to/your/plugin-pack"
```

Pick the pack's plugins in the setup menu. `devrig` saves the pack path in local `rig.json`, so you only need to add the path once.

## Build your first plugin

Open your AI coding agent in this pack folder. Tell it what you want to automate, for example: “Build a plugin that runs our tests and shows only the failures.”

Start with [AGENTS.md](AGENTS.md) and the [plugin guide](guides/plugin-spec.md). Put each plugin in `<shelf>/<plugin-id>/` at the root of the pack. Once the plugin is ready, run `./setup` from `devrig` to select it.

Run the pack tests from this folder:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

For the install test, keep this pack next to a checkout named `devrig` or set `DEVRIG_ROOT` to the path to your checkout.
