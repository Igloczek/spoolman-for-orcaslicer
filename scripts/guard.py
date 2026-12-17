"""The regression guard, run on the exact commit before any alpha or stable release (.agent/oss.json `guard`).

1. The real-path tests: the plugin's HTTP client, sync, push and booking replayed against recordings of
   real Spoolman releases (tests/test_real_spoolman.py), on the package and on the built plugin.
2. Every line of src/ changed since <base> runs in the tests. Lines in the modules that need OrcaSlicer
   itself (ORCA_BOUND) can't: they are listed, and pass only with ORCA_CHECKED set to where the live
   check in OrcaSlicer (python3 dev/install.py) is recorded, such as the pull request's URL.

Usage: python3 scripts/guard.py [<base>]   (default: the latest stable release's tag)
Needs uv (coverage runs through uvx, like ruff in scripts/verify).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "src/spoolman_for_orcaslicer"
ORCA_BOUND = frozenset({f"{PACKAGE}/{m}.py" for m in ("app", "plugin", "orca_host", "log")})
COVERAGE = "coverage==7.18.0"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def run(*args: str, env: dict | None = None) -> str:
    return subprocess.run(args, cwd=ROOT, check=True, text=True, capture_output=True, env=env).stdout


def changed_lines(diff: str) -> dict[str, set[int]]:
    """File -> line numbers added or changed, from `git diff -U0`."""
    changed: dict[str, set[int]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
        elif current and (match := HUNK.match(line)):
            start, count = int(match.group(1)), int(match.group(2) or 1)
            changed.setdefault(current, set()).update(range(start, start + count))
    return {f: lines for f, lines in changed.items() if lines}


def uncovered(changed: dict[str, set[int]], report: dict) -> dict[str, list[int]]:
    """Changed lines that are code and didn't run; a module the tests never load counts whole."""
    out = {}
    for path, lines in changed.items():
        if not path.endswith(".py"):
            continue
        measured = report["files"].get(path)
        missing = sorted(lines & set(measured["missing_lines"])) if measured else sorted(lines)
        if missing:
            out[path] = missing
    return out


def latest_release() -> str:
    tags = run("git", "tag", "--list", "v*", "--sort=-v:refname").split()
    return next(t for t in tags if re.fullmatch(r"v\d+\.\d+\.\d+", t))


def main(argv: list[str]) -> int:
    base = argv[-1] if argv else latest_release()
    merge_base = run("git", "merge-base", base, "HEAD").strip()
    print(f"guard: HEAD {run('git', 'rev-parse', '--short', 'HEAD').strip()} against {base}")

    run(sys.executable, "-m", "unittest", "tests.test_real_spoolman")
    run(sys.executable, "scripts/build.py")
    bundle = {**os.environ, "SPOOLMAN_PLUGIN_BUNDLE": "dist/spoolman_for_orcaslicer.py"}
    run(sys.executable, "-m", "unittest", "tests.test_real_spoolman", env=bundle)
    print("guard: real-path tests pass on the package and the built plugin")

    with tempfile.TemporaryDirectory() as tmp:
        data, out = str(Path(tmp) / "data"), str(Path(tmp) / "coverage.json")
        tool = ("uvx", "--from", COVERAGE, "coverage")
        run(
            *tool,
            "run",
            f"--data-file={data}",
            f"--source={PACKAGE}",
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-t",
            ".",
        )
        run(*tool, "json", f"--data-file={data}", "-o", out)
        report = json.loads(Path(out).read_text())
    diff = run("git", "diff", "-U0", "--no-color", merge_base, "HEAD", "--", PACKAGE)
    missing = uncovered(changed_lines(diff), report)

    failed = False
    for path, lines in missing.items():
        live = path in ORCA_BOUND
        label = "needs the live check in OrcaSlicer" if live else "not run by any test"
        print(f"guard: {path} lines {', '.join(map(str, lines))}: {label}")
        failed |= not (live and os.environ.get("ORCA_CHECKED"))
    if failed:
        print("guard: FAILED. Cover the lines with a test, or for OrcaSlicer-bound modules record the live check")
        print("       and run again with ORCA_CHECKED=<where it is recorded>.")
        return 1
    if any(p in ORCA_BOUND for p in missing):
        print(f"guard: OrcaSlicer-bound lines live-checked: {os.environ['ORCA_CHECKED']}")
    print("guard: OK, every changed line of src/ runs in the tests")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
