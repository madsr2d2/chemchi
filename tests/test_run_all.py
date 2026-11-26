"""The run-all command's contract: discovery, the harness option, name
patterns, pass-through flags, and one total line across the files.

    python tests/test_run_all.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    check,
    child_environment,
    registration_failures,
    run_script,
)

import run_all


def _suite(tmp, *failing):
    """A copied tests directory with three small files and a harness file. The
    named ones print a failure and exit non-zero."""
    base = Path(tmp)
    shutil.copy2(Path(HERE) / "run_all.py", base / "run_all.py")
    shutil.copytree(Path(HERE) / "support", base / "support",
                    ignore=shutil.ignore_patterns("__pycache__"))
    files = {
        "test_alpha.py": ("test_alpha", "alpha", False),
        "test_beta.py": ("test_beta", "beta", "test_beta" in failing),
        "test_gamma.py": ("test_gamma", "gamma", "test_gamma" in failing),
        "test_delta.py": ("test_delta", "delta", "test_delta" in failing),
        "test_harness.py": ("test_harness_one", "harness", False),
    }
    for name, (test, label, fails) in files.items():
        exit_code = 1 if fails else 0
        (base / name).write_text(
            "import sys\n"
            f"print('{label} ran')\n"
            f"print('{1 if fails else 0} failure(s)')\n"
            f"sys.exit({exit_code})\n"
            f"TESTS = [{test!r}]\n")
    return base


def _run(directory, *arguments, env=None):
    # The copied suite runs in its own directory: its seam test runs
    # `chemchi --root . ls`, and a caller's tree in the working directory --
    # a repository holding thousands of jobs -- would be scanned instead.
    done = subprocess.run(
        [sys.executable, str(Path(directory) / "run_all.py"), *arguments],
        capture_output=True, text=True, env=env or child_environment(),
        cwd=str(directory))
    return done.returncode, done.stdout + done.stderr


def _conformance_suite(tmp, offender=None):
    """A copied tests directory with one file that declares two black-box
    tests: one that only uses the seam, and one that reaches the package some
    other way, by default by calling package code in the test process."""
    base = Path(tmp)
    shutil.copy2(Path(HERE) / "run_all.py", base / "run_all.py")
    shutil.copytree(Path(HERE) / "support", base / "support",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (base / "test_black_box.py").write_text(
        "import sys\n"
        "from support.runner import run_script\n"
        "from support.fixtures import run_chemchi\n"
        "FAILURES = []\n"
        "SLOW_TESTS = []\n"
        "def test_uses_the_seam():\n"
        "    code, out, err = run_chemchi(['--root', '.', 'ls'])\n"
        "    print('seam ran', code)\n"
        + (offender or
           "def test_calls_the_package():\n"
           "    from chemchi.core.inputcheck import physical_cores\n"
           "    physical_cores()\n")
        + "TESTS = ['test_uses_the_seam', 'test_calls_the_package']\n"
        "BLACK_BOX_TESTS = list(TESTS)\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(),"
        " FAILURES, SLOW_TESTS))\n")
    executable = base / "chemchi"
    executable.write_text(
        "#!/bin/sh\n"
        f'exec "{sys.executable}" -m chemchi "$@"\n')
    executable.chmod(0o755)
    return base, executable


def test_discovery_finds_every_test_file_and_nothing_from_support():
    print("\nthe run-all command discovers its files by name")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "test_one.py").write_text("TESTS = []\n")
        (base / "test_two.py").write_text("TESTS = []\n")
        (base / "test_harness.py").write_text("TESTS = []\n")
        (base / "support").mkdir()
        (base / "support" / "helper.py").write_text("")
        found = [path.name for path in run_all.discover(base)]
        with_harness = [path.name for path in run_all.discover(base, include_harness=True)]
        check("every test file in the copy is found, including one added only "
              "there, and nothing from support",
              found == ["test_one.py", "test_two.py"], f"{found}")
        check("the harness file is found last only when asked for",
              with_harness == ["test_one.py", "test_two.py", "test_harness.py"],
              f"{with_harness}")


def test_without_harness_leaves_it_out_and_with_it_runs_it():
    print("\ntest_harness.py runs only with --harness")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp)
        code, out = _run(base)
        check("without --harness the harness file does not run",
              code == 0 and "alpha ran" in out and "harness ran" not in out,
              out[-400:])
        code, out = _run(base, "--harness")
        check("with --harness it runs, after the other files",
              code == 0 and "harness ran" in out
              and out.index("alpha ran") < out.index("harness ran"),
              out[-400:])


def test_a_pattern_runs_only_the_files_where_it_matches():
    print("\na name pattern searches only the files that hold a match")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp)
        code, out = _run(base, "test_alpha")
        check("the matching file runs and the others do not",
              code == 0 and "alpha ran" in out and "beta ran" not in out
              and "gamma ran" not in out, out[-400:])


def test_a_pattern_that_matches_nothing_fails_the_run():
    print("\na pattern that matches no test fails the run")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp)
        code, out = _run(base, "no_such_test_name")
        check("the run fails and names the pattern",
              code != 0 and "no test matches 'no_such_test_name'" in out
              and out.rstrip().splitlines()[-1] == "1 failure(s)", out[-400:])


def test_a_harness_only_pattern_without_harness_names_the_flag():
    print("\na pattern that only the harness holds says how to search it")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp)
        code, out = _run(base, "test_harness_one")
        check("the run fails and names --harness",
              code != 0 and "--harness" in out and "test_harness.py" in out
              and out.rstrip().splitlines()[-1] == "1 failure(s)", out[-400:])


def test_fast_with_the_harness_is_refused():
    print("\n--fast --harness is refused with the harness's reason")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp)
        code, out = _run(base, "--fast", "--harness")
        check("the run fails, names the file and runs nothing",
              code != 0 and "declares no slow list" in out
              and "alpha ran" not in out, out[-400:])


def test_a_failing_file_does_not_stop_the_files_after_it_and_the_total_adds_up():
    print("\na failed file does not hide the files after it, and the total "
          "counts every failure")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base = _suite(tmp, "test_beta", "test_delta")
        code, out = _run(base)
        lines = out.rstrip().splitlines()
        check("every file after the first failure still runs",
              "alpha ran" in out and "beta ran" in out
              and "gamma ran" in out and "delta ran" in out, out[-500:])
        check("the total counts both failures and the exit status follows it",
              code != 0 and lines[-1] == "2 failure(s)", lines[-3:])


def test_conformance_fails_a_black_box_test_that_runs_package_code():
    print("\n--conformance: a seam-only black-box test passes; one that calls "
          "package code fails, naming the test and the function")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base, executable = _conformance_suite(tmp)
        env = {**child_environment(), "CHEMCHI_TEST_EXECUTABLE": str(executable)}
        code, out = _run(base, "--conformance", env=env)
        failure_line = next((line for line in out.splitlines()
                             if line.startswith("1 failure(s):")), "")
        check("the run fails on the package-calling test alone",
              code != 0
              and failure_line.startswith("1 failure(s): test_calls_the_package: "
                                          "black-box test ran package code:"),
              out[-600:])
        check("the failure names the function that ran",
              "physical_cores" in failure_line, failure_line)
        check("the seam-only black-box test ran and passed",
              "seam ran 0" in out and "test_uses_the_seam" not in failure_line,
              out[-600:])
        check("the run states how many black-box tests ran",
              "conformance: 2 black-box test(s)" in out, out[-600:])


def test_conformance_fails_a_black_box_test_that_starts_the_package_itself():
    print("\n--conformance: a black-box test that starts the package in a child "
          "process of its own, not the named executable, fails")
    import tempfile

    offender = ("def test_calls_the_package():\n"
                "    import subprocess\n"
                "    subprocess.run([sys.executable, '-m', 'chemchi', '--help'],\n"
                "                   capture_output=True)\n")
    with tempfile.TemporaryDirectory() as tmp:
        base, executable = _conformance_suite(tmp, offender)
        env = {**child_environment(), "CHEMCHI_TEST_EXECUTABLE": str(executable)}
        code, out = _run(base, "--conformance", env=env)
        failure_line = next((line for line in out.splitlines()
                             if line.startswith("1 failure(s):")), "")
        check("the run fails on the test that started the package itself",
              code != 0
              and failure_line.startswith("1 failure(s): test_calls_the_package: "
                                          "black-box test started the package "
                                          "itself:"),
              out[-600:])


def test_conformance_without_an_executable_is_refused():
    print("\n--conformance without CHEMCHI_TEST_EXECUTABLE is refused with the "
          "reason")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        base, _executable = _conformance_suite(tmp)
        env = child_environment()
        env.pop("CHEMCHI_TEST_EXECUTABLE", None)
        code, out = _run(base, "--conformance", env=env)
        check("the run exits non-zero with the reason and runs nothing",
              code != 0 and "needs CHEMCHI_TEST_EXECUTABLE" in out
              and "seam ran" not in out
              and out.rstrip().splitlines()[-1] == "1 failure(s)", out[-400:])


def test_a_black_box_name_must_be_a_listed_test():
    print("\nthe registration check covers BLACK_BOX_TESTS")
    check("a black-box name that is not in TESTS is named",
          registration_failures(["test_a"], ["test_a"], ["test_ghost"])
          == ["black-box test test_ghost is not a listed test"],
          f"{registration_failures(['test_a'], ['test_a'], ['test_ghost'])}")
    check("a black-box name that is listed passes",
          registration_failures(["test_a"], ["test_a"], ["test_a"]) == [],
          f"{registration_failures(['test_a'], ['test_a'], ['test_a'])}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_discovery_finds_every_test_file_and_nothing_from_support",
    "test_without_harness_leaves_it_out_and_with_it_runs_it",
    "test_a_pattern_runs_only_the_files_where_it_matches",
    "test_a_pattern_that_matches_nothing_fails_the_run",
    "test_a_harness_only_pattern_without_harness_names_the_flag",
    "test_fast_with_the_harness_is_refused",
    "test_a_failing_file_does_not_stop_the_files_after_it_and_the_total_adds_up",
    "test_conformance_fails_a_black_box_test_that_runs_package_code",
    "test_conformance_without_an_executable_is_refused",
    "test_conformance_fails_a_black_box_test_that_starts_the_package_itself",
    "test_a_black_box_name_must_be_a_listed_test",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
