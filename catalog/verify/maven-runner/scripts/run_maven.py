#!/usr/bin/env python3
"""Run Maven builds/tests outside LLM context, returning compact status + errors.

Usage:
    .venv/bin/python <skill_dir>/scripts/run_maven.py \
        --repo <checkout_dir> \
        --action <build|test> \
        [--command "<recipe from repos.md>"] \
        [--module <module>] \
        [--test <ClassOrMethod> ...] \
        [--timeout 1200]
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BOILERPLATE_ERROR_PATTERNS = (
    re.compile(r"^\[ERROR\]\s*$"),
    re.compile(r"^\[ERROR\] To see the full stack trace of the errors"),
    re.compile(r"^\[ERROR\] Re-run Maven using the -X switch"),
    re.compile(r"^\[ERROR\] For more information about the errors and possible solutions"),
    re.compile(r"^\[ERROR\] (?:-> )?\[Help \d+\] http"),
    re.compile(r"^\[ERROR\] After correcting the problems, you can resume"),
    re.compile(r"^\[ERROR\]\s+mvn <args> -rf "),
)

DOCKER_ERROR_RE = re.compile(
    r"Could not find a valid Docker environment|Cannot connect to the Docker daemon|"
    r"Is the docker daemon running|docker daemon is not running",
    re.IGNORECASE,
)

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
NOISY_FRAME_RE = re.compile(
    r"^\s*at (?:java\.base/jdk\.internal\.reflect|java\.base/java\.lang\.reflect\.Method\.invoke|"
    r"org\.junit\.platform\.|org\.junit\.jupiter\.engine\.|org\.junit\.runners\.|"
    r"org\.apache\.maven\.surefire\.|org\.springframework\.aop\.framework\.|"
    r"org\.springframework\.test\.context\.junit)"
)
MAX_ERROR_LINES = 60
MAX_SUREFIRE_LINES_PER_FILE = 32


def ensure_tool_path() -> None:
    extra = (
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/local/sbin",
        str(Path.home() / ".local" / "bin"),
    )
    entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    seen = set(entries)
    for directory in extra:
        if directory not in seen and Path(directory).is_dir():
            entries.append(directory)
            seen.add(directory)
    os.environ["PATH"] = os.pathsep.join(entries)


def split_selectors(raw_values: list[str]) -> list[str]:
    selectors: list[str] = []
    for raw in raw_values:
        for part in re.split(r"[,\s]+", raw.strip()):
            if part:
                selectors.append(part)
    return selectors


def build_maven_command(
    repo: Path,
    action: str,
    explicit_command: str | None,
    module: str | None,
    tests: list[str],
) -> str:
    if explicit_command:
        cmd = explicit_command.strip()
        has_placeholder = "{tests_csv}" in cmd or "{tests}" in cmd
        if has_placeholder:
            if not tests:
                raise ValueError("Recipe contains {tests}/{tests_csv}, so at least one --test selector is required.")
            cmd = cmd.replace("{tests_csv}", shlex.quote(",".join(tests)))
            cmd = cmd.replace("{tests}", " ".join(shlex.quote(t) for t in tests))
        elif tests:
            cmd = f"{cmd} -Dtest={shlex.quote(','.join(tests))} -Dsurefire.failIfNoSpecifiedTests=false"
        return cmd

    wrapper = "./mvnw" if (repo / "mvnw").is_file() else "mvn"
    parts = [wrapper]
    if action == "build":
        if tests:
            raise ValueError("--test cannot be combined with --action build (use --action test).")
        parts.extend(["test-compile"])
        if module:
            parts.extend(["-pl", shlex.quote(module), "-am"])
    else:
        parts.extend(["test"])
        if module:
            parts.extend(["-pl", shlex.quote(module)])
        if tests:
            parts.append(f"-Dtest={shlex.quote(','.join(tests))}")
            parts.append("-Dsurefire.failIfNoSpecifiedTests=false")
    return " ".join(parts)


def shell_wrapper(command: str) -> list[str]:
    """Run inside the user's configured login shell + rc file so any version manager activates."""
    user_shell = os.environ.get("SHELL") or "/bin/sh"
    shell_name = Path(user_shell).name
    rc_prelude = ""
    if shell_name == "zsh":
        rc_prelude = '[ -f "$HOME/.zshrc" ] && source "$HOME/.zshrc" >/dev/null 2>&1 || true; '
    elif shell_name == "bash":
        rc_prelude = '[ -f "$HOME/.bashrc" ] && source "$HOME/.bashrc" >/dev/null 2>&1 || true; '
    return [user_shell, "-lc", rc_prelude + command]


def execute_logged(command: str, repo: Path, log_path: Path, timeout: int) -> tuple[int, bool]:
    argv = shell_wrapper(command)
    with log_path.open("w", encoding="utf-8") as log_file:
        log_file.write(f"$ {command}\n\n")
        log_file.flush()
        proc = subprocess.Popen(
            argv,
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            rc = proc.wait(timeout=timeout)
            return rc, False
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            log_file.write(f"\n[maven-runner] Timed out after {timeout}s\n")
            return 124, True


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def distill_surefire_lines(content: str) -> list[str]:
    """Keep test failure headers, every Caused by:/Suppressed:, and non-noise stack frames."""
    kept: list[str] = []
    frames_in_block = 0
    skipped_in_block = 0

    for raw in content.splitlines():
        ln = raw.rstrip()
        if not ln.strip() or ln.startswith("----"):
            continue
        stripped = ln.lstrip()
        is_frame = stripped.startswith("at ") or re.match(r"^\.\.\. \d+ more$", stripped) is not None

        if stripped.startswith(("Caused by:", "Suppressed:")):
            frames_in_block = 0
            skipped_in_block = 0
            kept.append(ln)
            continue

        if not is_frame:
            frames_in_block = 0
            skipped_in_block = 0
            kept.append(ln)
            continue

        if NOISY_FRAME_RE.match(ln) or "$$SpringCGLIB$$" in ln:
            skipped_in_block += 1
            continue

        if frames_in_block < 6:
            kept.append(ln)
            frames_in_block += 1
        elif frames_in_block == 6:
            kept.append("    ... (further stack frames in log)")
            frames_in_block += 1

    return kept[:MAX_SUREFIRE_LINES_PER_FILE]


def collect_surefire_failures(repo: Path, started_at: float) -> list[str]:
    snippets: list[str] = []
    for report in sorted(repo.glob("**/target/surefire-reports/*.txt")):
        try:
            if report.stat().st_mtime < started_at - 1.0:
                continue
            content = report.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "<<< FAILURE!" not in content and "<<< ERROR!" not in content:
            continue
        rel = report.relative_to(repo).as_posix()
        relevant = distill_surefire_lines(content)
        snippets.append(f"[surefire] {rel}:")
        snippets.extend(f"  {ln}" for ln in relevant)
    return snippets


def extract_failure_summary(log_path: Path, repo: Path, started_at: float) -> tuple[list[str], str | None]:
    raw_text = strip_ansi(log_path.read_text(encoding="utf-8", errors="replace"))
    hint: str | None = None
    if DOCKER_ERROR_RE.search(raw_text):
        hint = "Docker daemon appears unavailable; ask the developer to start Docker and retry."

    lines = [ln.rstrip() for ln in raw_text.splitlines() if not ln.startswith("$ ")]
    error_lines: list[str] = []
    in_error_block = False
    continuation_budget = 0

    for ln in lines:
        if any(pat.search(ln) for pat in BOILERPLATE_ERROR_PATTERNS):
            in_error_block = False
            continue
        if ln.startswith(("[INFO]", "[WARNING]")):
            if "COMPILATION ERROR" in ln or "BUILD FAILURE" in ln:
                error_lines.append(ln)
            in_error_block = False
            continue
        if ln.startswith("[ERROR]"):
            error_lines.append(ln)
            in_error_block = True
            continuation_budget = 6
            continue
        if in_error_block and continuation_budget > 0 and ln.strip():
            error_lines.append(ln)
            continuation_budget -= 1

    surefire_lines = collect_surefire_failures(repo, started_at)
    combined: list[str] = []
    if surefire_lines:
        combined.extend(surefire_lines)
    if error_lines:
        if combined:
            combined.append("")
        remaining = max(12, MAX_ERROR_LINES - len(combined))
        combined.extend(error_lines[-remaining:])
    if not combined:
        non_empty = [ln for ln in lines if ln.strip()]
        combined.extend(non_empty[-25:])

    return combined[:MAX_ERROR_LINES], hint


def main(argv: list[str] | None = None) -> int:
    ensure_tool_path()
    parser = argparse.ArgumentParser(description="Run Maven builds and tests with isolated log output.")
    parser.add_argument("--repo", required=True, help="Path to Maven repository checkout/worktree")
    parser.add_argument("--action", required=True, choices=("build", "test"), help="Verification action")
    parser.add_argument("--command", help="Explicit Maven command recipe (e.g. from repos.md)")
    parser.add_argument("--module", help="Optional Maven module selector (-pl)")
    parser.add_argument("--test", action="append", default=[], help="Test class or Class#method selector (repeatable)")
    parser.add_argument("--timeout", type=int, default=1200, help="Timeout in seconds (default: 1200)")
    args = parser.parse_args(argv)

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"STATUS=ERROR\nERROR=Repository directory does not exist: {repo}", file=sys.stderr)
        return 2
    if not args.command and not (repo / "pom.xml").is_file():
        print(
            f"STATUS=ERROR\nERROR=No pom.xml found in {repo} (is this a Maven repository?)",
            file=sys.stderr,
        )
        return 2

    try:
        tests = split_selectors(args.test)
        command = build_maven_command(repo, args.action, args.command, args.module, tests)
    except ValueError as exc:
        print(f"STATUS=ERROR\nERROR={exc}", file=sys.stderr)
        return 2

    log_dir = Path(tempfile.gettempdir()) / "devrig-verify"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{repo.name}-{args.action}-{int(time.time())}.log"

    started = time.time()
    rc, timed_out = execute_logged(command, repo, log_path, args.timeout)
    duration = time.time() - started

    status = "PASS" if rc == 0 else "FAIL"
    print(f"STATUS={status}")
    print("RUNNER=maven-runner")
    print(f"REPO={repo.name}")
    print(f"ACTION={args.action}")
    print(f"DURATION={duration:.1f}s")
    print(f"COMMAND={command}")
    print(f"LOG={log_path}")

    if timed_out:
        print(f"REASON=timeout ({args.timeout}s)")
    if rc != 0:
        summary_lines, hint = extract_failure_summary(log_path, repo, started)
        if hint:
            print(f"HINT={hint}")
        print("--- FAILURE SUMMARY ---")
        for line in summary_lines:
            print(line)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
