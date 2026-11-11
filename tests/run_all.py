"""Run every test file, each as its own process, and end with one total line.

    HERDR_ENV=0 .venv/bin/python tests/run_all.py [--harness] [--fast]
        [--jobs N] [NAME ...]

Files are discovered by name from this directory, so a new `test_*.py` needs
no registration. They run one after another in sorted order, with
`test_harness.py` last when `--harness` includes it. A name pattern runs only
in the files where it matches; a pattern that matches nothing fails the run,
and a pattern that would only match in `test_harness.py` says to pass
`--harness`. A file that fails does not stop the files after it, so a failed
TUI check cannot hide the harness's result. The last line is the total
`N failure(s)`, and the exit status is non-zero exactly when it is not zero.
"""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from support.runner import child_environment  # noqa: E402

HARNESS = "test_harness.py"
HARNESS_REASON = f"{HARNESS} declares no slow list, so it has no fast tier to run"


def discover(directory=HERE, include_harness=False):
    """The test files in `directory`, sorted, with the harness last when
    `include_harness` is true. Nothing in `support/` is a test file."""
    files = sorted(Path(directory).glob("test_*.py"))
    harness = [path for path in files if path.name == HARNESS]
    rest = [path for path in files if path.name != HARNESS]
    return rest + harness if include_harness else rest


def listed_tests(path):
    """The `TESTS` names a file's source lists, without importing it."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "TESTS"
                for target in node.targets):
            try:
                return list(ast.literal_eval(node.value))
            except ValueError:
                return []
    return []


def matching_files(files, patterns):
    """(chosen files with the patterns each one runs, unmatched patterns)."""
    chosen = []
    unmatched = []
    for pattern in patterns:
        found = [path for path in files
                 if any(pattern in name for name in listed_tests(path))]
        if not found:
            unmatched.append(pattern)
            continue
        chosen.append((pattern, found))
    by_file = {}
    for pattern, found in chosen:
        for path in found:
            by_file.setdefault(path, []).append(pattern)
    return by_file, unmatched


def _failure_count(output, returncode):
    """The `N failure(s)` line a file ends with, or 1 for a file that died
    without one, so a crash can never read as a pass."""
    for line in reversed(output.strip().splitlines()):
        match = re.fullmatch(r"(\d+) failure\(s\)(?::.*)?", line.strip())
        if match:
            return int(match.group(1))
    return 1 if returncode else 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    include_harness = False
    fast = False
    jobs = None
    patterns = []
    words = iter(argv)
    for word in words:
        if word == "--harness":
            include_harness = True
        elif word == "--fast":
            fast = True
        elif word == "--jobs":
            jobs = next(words, "")
        elif word.startswith("--jobs="):
            jobs = word.split("=", 1)[1]
        elif word in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            patterns.append(word)

    if fast and include_harness:
        print(HARNESS_REASON)
        print("\n1 failure(s)")
        return 1

    files = discover(include_harness=include_harness)
    by_file, unmatched = matching_files(files, patterns)
    failures = 0
    for pattern in unmatched:
        harness_only = (not include_harness and any(
            pattern in name for name in listed_tests(Path(HERE) / HARNESS)))
        if harness_only:
            print(f"no test matches {pattern!r} without --harness; "
                  f"pass --harness to search {HARNESS}")
        else:
            print(f"no test matches {pattern!r}")
        failures += 1
    if failures:
        print(f"\n{failures} failure(s)")
        return 1

    if patterns:
        run = [(path, by_file[path]) for path in files if path in by_file]
    else:
        run = [(path, []) for path in files]

    total = 0
    for path, file_patterns in run:
        command = [sys.executable, str(path), *file_patterns]
        if fast:
            command.append("--fast")
        if jobs is not None:
            command += ["--jobs", jobs]
        print(f"\n=== {path.name}")
        done = subprocess.run(command, capture_output=True, text=True,
                              env=child_environment())
        text = done.stdout + done.stderr
        print(text, end="" if text.endswith("\n") else "\n")
        count = _failure_count(text, done.returncode)
        if count == 0 and done.returncode != 0:
            count = 1
        total += count
    print(f"\n{total} failure(s)")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
