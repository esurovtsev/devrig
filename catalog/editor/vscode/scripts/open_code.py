#!/usr/bin/env python3
"""Open each checkout directory in its own VS Code window."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkouts", nargs="+", help="Checkout directories to open")
    args = parser.parse_args(argv)

    checkouts = list(dict.fromkeys(Path(path).expanduser().resolve() for path in args.checkouts))
    for checkout in checkouts:
        if not checkout.is_dir():
            print(f"STATUS=ERROR\nERROR=Directory not found: {checkout}", file=sys.stderr)
            return 1

    # Desktop clients may not inherit the full shell PATH.
    search_path = os.pathsep.join(
        [os.environ.get("PATH", os.defpath), "/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")]
    )
    launcher = shutil.which(os.environ.get("DEVRIG_CODE_BIN") or "code", path=search_path)
    if not launcher:
        print(
            "STATUS=ERROR\nERROR=VS Code CLI (code) was not found.\n"
            "HINT=On macOS, run Shell Command: Install 'code' command in PATH in VS Code.",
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
