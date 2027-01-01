#!/usr/bin/env python3
"""Open each checkout directory in its own VS Code window."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


LAUNCHER_HELP = (
    "Install VS Code. If it is installed outside Applications on macOS, "
    "run Shell Command: Install 'code' command in PATH from the VS Code Command Palette."
)


def find_launcher() -> str | None:
    # Desktop clients may not inherit the full shell PATH.
    search_path = os.pathsep.join(
        [os.environ.get("PATH", os.defpath), "/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")]
    )
    override = os.environ.get("DEVRIG_CODE_BIN")
    if override:
        return shutil.which(override, path=search_path)

    launcher = shutil.which("code", path=search_path)
    if launcher or sys.platform != "darwin":
        return launcher

    for folder in (Path("/Applications"), Path.home() / "Applications"):
        bundled = folder / "Visual Studio Code.app/Contents/Resources/app/bin/code"
        launcher = shutil.which(str(bundled))
        if launcher:
            return launcher
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkouts", nargs="+", help="Checkout directories to open")
    args = parser.parse_args(argv)

    checkouts = list(dict.fromkeys(Path(path).expanduser().resolve() for path in args.checkouts))
    for checkout in checkouts:
        if not checkout.is_dir():
            print(f"STATUS=ERROR\nERROR=Directory not found: {checkout}", file=sys.stderr)
            return 1

    launcher = find_launcher()
    if not launcher:
        print(
            f"STATUS=ERROR\nERROR=VS Code launcher was not found.\nHINT={LAUNCHER_HELP}",
            file=sys.stderr,
        )
        return 1

    for checkout in checkouts:
        try:
            subprocess.run(
                [launcher, "--new-window", str(checkout)], capture_output=True, text=True, check=True
            )
        except subprocess.CalledProcessError as error:
            detail = error.stderr.strip() or error.stdout.strip() or f"exit {error.returncode}"
            print(f"STATUS=ERROR\nERROR=Could not open {checkout}: {detail}", file=sys.stderr)
            return 1
        except OSError as error:
            print(f"STATUS=ERROR\nERROR=Could not open {checkout}: {error}", file=sys.stderr)
            return 1
        print(f"[ok] opened {checkout}", flush=True)

    print("STATUS=OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
