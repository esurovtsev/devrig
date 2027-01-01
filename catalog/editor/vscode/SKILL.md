# Open Checkouts in VS Code

Open each selected repository checkout in its own VS Code window.

1. Read the active task or review `README.md` for the checkout paths. If no paths are listed, look under `{{WORKSPACES_ROOT}}/<slug>/` or use the checkout paths the developer gave. If a checkout is missing, report it and offer to prepare it. Do not open the base clone in its place.
2. Open checkouts only when the developer asks or agrees. Use their choice of repositories and IDEs. If one checkout or an exact list is already approved for VS Code, do not ask again. If the selection is unclear, ask one question. Offer to open all relevant checkouts or only the ones the developer picks. With several IDEs available, suggest an IDE per repository using clues such as a `pom.xml` or `package.json`, and let the developer change the choices before opening anything.
3. Pass only the checkout paths chosen for VS Code, in one call from the devrig root:

   ```bash
   .venv/bin/python "{{SKILL_DIR}}/scripts/open_code.py" \
     --workspaces-root "{{WORKSPACES_ROOT}}" "<checkout-path>" ["<another-checkout-path>" ...]
   ```

   For checkouts under `<workspaces-root>/<slug>/<repo>`, the script gives each window the title `<slug> · <repo>`. It keeps each `.code-workspace` file next to the checkout, outside the repository. Checkouts in other locations open as normal folders.

4. Report which checkouts opened and show any errors. Stop after opening the editor unless the developer already asked for another step.
