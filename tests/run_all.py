"""Run every test file, each as its own process, and end with one total line.

    HERDR_ENV=0 .venv/bin/python tests/run_all.py [--harness] [--fast]
        [--jobs N] [--shuffle SEED] [--conformance] [NAME ...]

Files are discovered by name from this directory, so a new `test_*.py` needs
no registration. They run one after another in sorted order, with
`test_harness.py` last when `--harness` includes it. A name pattern runs only
in the files where it matches; a pattern that matches nothing fails the run,
and a pattern that would only match in `test_harness.py` says to pass
`--harness`. A file that fails does not stop the files after it, so a failed
TUI check cannot hide the harness's result. `--shuffle SEED` passes through,
so each file runs its selection in that seed's order and prints the seed.
`--conformance` passes through too: each file runs only its `BLACK_BOX_TESTS`
against the executable `CHEMCHI_TEST_EXECUTABLE` names, and the mode refuses
to start without that variable.
The last line is the total `N failure(s)`, and the exit status is non-zero
exactly when it is not zero.
"""
import ast
import json
import os
import tempfile
import re
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from support.runner import child_environment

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


def main(argv=None):  # noqa: C901, PLR0912, PLR0915
    argv = list(sys.argv[1:] if argv is None else argv)
    include_harness = False
    fast = False
    conformance = False
    jobs = None
    shuffle = None
    patterns = []
    words = iter(argv)
    for word in words:
        if word == "--harness":
            include_harness = True
        elif word == "--fast":
            fast = True
        elif word == "--conformance":
            conformance = True
        elif word == "--jobs":
            jobs = next(words, "")
        elif word.startswith("--jobs="):
            jobs = word.split("=", 1)[1]
        elif word == "--shuffle":
            shuffle = next(words, "")
        elif word.startswith("--shuffle="):
            shuffle = word.split("=", 1)[1]
        elif word in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            patterns.append(word)

    if conformance and not os.environ.get("CHEMCHI_TEST_EXECUTABLE"):
        reason = ("conformance mode needs CHEMCHI_TEST_EXECUTABLE to name the "
                  "executable under test")
        print(reason)
        print("\n1 failure(s)")
        return 1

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

    # Each file writes its own times; the person's file gets them all, since
    # one path handed to every file would keep only the last file's.
    record = os.environ.get("CHEMCHI_TEST_TIMES")
    times = []
    total = 0
    with tempfile.TemporaryDirectory(prefix="chemchi-times-") as scratch:
        for path, file_patterns in run:
            command = [sys.executable, str(path), *file_patterns]
            if fast:
                command.append("--fast")
            if jobs is not None:
                command += ["--jobs", jobs]
            if shuffle is not None:
                command += ["--shuffle", shuffle]
            if conformance:
                command.append("--conformance")
            print(f"\n=== {path.name}", flush=True)
            env = child_environment()
            own_times = os.path.join(scratch, path.stem + ".json")
            if record:
                env["CHEMCHI_TEST_TIMES"] = own_times
            # Streamed line by line, so a hung or cancelled file still shows
            # which test it was on.
            lines = []
            with subprocess.Popen(command, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True,
                                  env=env) as child:
                for line in child.stdout:
                    print(line, end="", flush=True)
                    lines.append(line)
            text = "".join(lines)
            count = _failure_count(text, child.returncode)
            if count == 0 and child.returncode != 0:
                count = 1
            total += count
            if record and os.path.exists(own_times):
                with open(own_times, encoding="utf-8") as handle:
                    times.extend(json.load(handle))
    if record:
        with open(record, "w", encoding="utf-8") as handle:
            json.dump(times, handle, indent=1)
    print(f"\n{total} failure(s)")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
