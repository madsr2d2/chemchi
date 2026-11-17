"""The standalone test runner itself: selection, registration, timing,
worker processes, temporary folders, the checkout a script imports, and the
shared waits' deadlines."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    NESTED_SUITE,
    _JOBS_VARIABLE,
    _cpu_count,
    check,
    child_environment,
    registration_failures,
    run_script,
    run_test_script,
    run_tests,
    select_tests,
)
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

def _standin_suite(folder, body, names, slow=()):
    """A test script of its own in `folder`, run through the real `run_script`,
    so the runner's tests see what a caller sees. Its tests find the folder in
    STANDIN. `slow` is the script's declared slow list; None declares none, as
    `test_harness.py` does."""
    path = Path(folder) / "suite.py"
    slow_line = "" if slow is None else f"SLOW_TESTS = {list(slow)!r}\n"
    slow_argument = "" if slow is None else ", SLOW_TESTS"
    path.write_text(
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {HERE!r})\n"
        "from support.runner import run_script\n"
        "FAILURES = []\n"
        "STANDIN = Path(os.environ['STANDIN'])\n"
        "def check(label, ok):\n"
        "    print(('  pass  ' if ok else '  FAIL  ') + label)\n"
        "    if not ok:\n"
        "        FAILURES.append(label)\n"
        "def rendezvous(count, patience):\n"
        "    # Wait for `count` tests to run at once, each in its own process:\n"
        "    # only true parallelism gets past this.\n"
        "    (STANDIN / f'in-{os.getpid()}-{time.monotonic_ns()}').touch()\n"
        "    deadline = time.monotonic() + patience\n"
        "    while time.monotonic() < deadline:\n"
        "        if len(list(STANDIN.glob('in-*'))) >= count:\n"
        "            return True\n"
        "        time.sleep(0.01)\n"
        "    return False\n"
        + body + slow_line +
        f"\nTESTS = {list(names)!r}\n"
        "if __name__ == '__main__':\n"
        f"    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES{slow_argument}))\n")
    return path


def _standin_env(folder, **extra):
    """The environment of a stand-in run started as a person starts one: not
    nested, with no process count set."""
    env = {**child_environment(), "STANDIN": str(folder),
           "TMPDIR": str(folder), "CHEMCHI_SUITE_TMPDIR": str(folder), **extra}
    if NESTED_SUITE not in extra:
        env.pop(NESTED_SUITE, None)
    if _JOBS_VARIABLE not in extra:
        env.pop(_JOBS_VARIABLE, None)
    return env


def _run_standin(path, *arguments, **extra):
    done = subprocess.run([sys.executable, str(path), *arguments],
                          capture_output=True, text=True, timeout=120,
                          env=_standin_env(path.parent, **extra))
    return done.returncode, done.stdout + done.stderr


def _meeting_tests(count, patience):
    """`count` tests that each wait for `count` tests to run at once, and fail
    if they do not within `patience` seconds."""
    names = [f"test_meet_{n}" for n in range(count)]
    body = "".join(f"def {name}():\n    check('{name} met', rendezvous({count}, {patience}))\n"
                   f"    print('pid', os.getpid())\n" for name in names)
    return body, names


def _quiet_check(label, ok, detail=""):
    """`check`, with the detail kept for a failure: these details quote a whole
    stand-in run, whose own FAIL lines would read as this suite's."""
    check(label, ok, "" if ok else detail)


def _process_is_gone(pid):
    """Whether a process has ended; a zombie has, it only waits to be reaped."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


def _top_level_names(path):
    """The names a script defines at its top level: functions, classes and
    assignment targets. A name bound inside a function is not a definition of
    the module, and neither is an import, so neither counts."""
    import ast

    def assigned(target):
        if isinstance(target, ast.Name):
            return {target.id}
        if isinstance(target, (ast.Tuple, ast.List)):
            return {name for element in target.elts for name in assigned(element)}
        return set()

    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names |= assigned(target)
        elif isinstance(node, ast.AnnAssign):
            names |= assigned(node.target)
    return names


def test_the_test_scripts_import_their_own_checkout():
    print("\nthe test scripts import the checkout they live in, not the "
          "editable install's (a git worktree stays isolated)")
    # The full run below executes this test again in a copy; the guard stops
    # that inner run from copying itself forever.
    if os.environ.get(NESTED_SUITE) == "1":
        return
    scripts = ("test_parser.py", "test_commands_read.py", "test_harness.py")
    checkout = Path(HERE).resolve().parent
    with tempfile.TemporaryDirectory(prefix="chemchi_checkout_") as tmp:
        sandbox = Path(tmp)
        shutil.copytree(checkout / "src", sandbox / "src",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (sandbox / "tests").mkdir()
        shutil.copytree(Path(HERE) / "support", sandbox / "tests" / "support",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in scripts:
            shutil.copy2(Path(HERE) / name, sandbox / "tests" / name)
        # Make the copy's chemchi say which checkout it is, so a run that
        # imported the installed checkout instead is visible in its output.
        init = sandbox / "src" / "chemchi" / "__init__.py"
        init.write_text(init.read_text()
                        + '\nprint("CHEMCHI_CHECKOUT:", __file__)\n')
        own = f"{sandbox}/src/chemchi/__init__.py"

        # Executing a script's body (its sys.path setup, not its tests) then
        # importing chemchi names the checkout that script chose. This proves
        # the CLI script too, whose full suite would take minutes to run.
        probe = ("import runpy, subprocess, sys\n"
                 "runpy.run_path(sys.argv[1], run_name='probe')\n"
                 "import chemchi\n"
                 "print('PROBE_IMPORTED:', chemchi.__file__)\n"
                 "child = subprocess.run([sys.executable, '-c',\n"
                 "                        'import chemchi; print(chemchi.__file__)'],\n"
                 "                       capture_output=True, text=True)\n"
                 "print('CHILD_IMPORTED:', child.stdout.strip().splitlines()[-1])\n")
        for name in scripts:
            done = subprocess.run(
                [sys.executable, "-c", probe, str(sandbox / "tests" / name)],
                capture_output=True, text=True, cwd=sandbox,
                env=child_environment())
            check(f"{name} puts its own checkout's src before the install",
                  done.returncode == 0
                  and f"PROBE_IMPORTED: {own}" in done.stdout,
                  (done.stdout + done.stderr)[-500:])
            # A child the script starts without an environment of its own
            # inherits the script's, so the copy is still the code under
            # test (#325).
            check(f"and a child of {name} inherits that checkout",
                  done.returncode == 0 and f"CHILD_IMPORTED: {own}" in done.stdout,
                  (done.stdout + done.stderr)[-500:])

        # The fast script's documented command, run whole from the copy, is
        # green and names the copy's own checkout as the code it ran.
        done = subprocess.run([sys.executable, "tests/test_parser.py"],
                              capture_output=True, text=True, cwd=sandbox,
                              env=child_environment(**{NESTED_SUITE: "1"}))
        out = done.stdout
        check("a full run from a copy is green on the copy's code",
              done.returncode == 0
              and out.rstrip().splitlines()[-1] == "0 failure(s)"
              and f"CHEMCHI_CHECKOUT: {own}" in out,
              (out[-600:] + done.stderr[-300:]))


def test_named_tests_are_selected():
    print("\nthe runner picks tests by name substring, from one shared helper")
    names = ["test_a_multilayer_energy_is_the_total",
             "test_a_status_reads_in_five_letters",
             "test_the_job_tree_rows",
             "test_the_job_list_sorts"]
    check("no argument selects every listed test in order",
          select_tests(names, []) == (names, []),
          f"{select_tests(names, [])}")
    check("a word selects the tests whose name contains it",
          select_tests(names, ["job"]) == ([names[2], names[3]], []),
          f"{select_tests(names, ['job'])}")
    check("several words select their match, in listed order",
          select_tests(names, ["status", "tree"]) == ([names[1], names[2]], []),
          f"{select_tests(names, ['status', 'tree'])}")
    check("a word matching no test is reported, not ignored",
          select_tests(names, ["no_such_test"]) == ([], ["no_such_test"]),
          f"{select_tests(names, ['no_such_test'])}")
    check("a match and a typo select the match and report the typo",
          select_tests(names, ["tree", "typo"]) == ([names[2]], ["typo"]),
          f"{select_tests(names, ['tree', 'typo'])}")


def test_a_named_test_runs_alone():
    print("\na named test runs by itself")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    code, out = run_test_script("test_geometry.py", "test_the_job_tree_rows")
    check("the named test runs and the run is green",
          code == 0
          and "the job list's rows are a pure function" in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])
    check("a test whose name was not given does not run",
          "a multilayer energy is the total" not in out
          and "ring shapes:" not in out,
          out[-400:])


def test_a_name_that_matches_no_test_fails():
    print("\na name that matches no test says so and fails")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    code, out = run_test_script("test_tui_parts.py", "no_such_test_xyz")
    check("the run names the unmatched word and exits non-zero",
          code != 0 and "no test matches" in out and "no_such_test_xyz" in out,
          out[-400:])


def test_the_whole_suite_runs_with_no_arguments():
    print("\nthe documented no-argument command runs the whole suite")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    code, out = run_test_script("test_parser.py")
    check("the first and last registered tests both run, and the run is green",
          code == 0
          and "a multilayer energy is the total" in out
          and "ring shapes: the six-rings" in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])


def test_the_cli_script_selects_by_name_too():
    print("\nthe CLI script shares the same selection")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    code, out = run_test_script("test_runtime.py", "test_squeue_lines_parse")
    check("a named CLI test runs alone and green",
          code == 0
          and "squeue's lines parse" in out
          and "a JOB argument resolves to one job" not in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])
    code, out = run_test_script("test_runtime.py", "no_such_test_xyz")
    check("an unmatched word fails the CLI run too",
          code != 0 and "no test matches" in out and "no_such_test_xyz" in out,
          out[-400:])


def test_registration_failures_name_the_unlisted_and_the_undefined():
    print("\nregistration names a test missing from the list, and a dangling name")
    check("a defined test absent from the list is a failure",
          registration_failures(["test_a", "test_orphan"], ["test_a"])
          == ["unregistered test test_orphan"],
          f"{registration_failures(['test_a', 'test_orphan'], ['test_a'])}")
    check("a listed name with no function is a failure",
          registration_failures(["test_a"], ["test_a", "test_ghost"])
          == ["no test named test_ghost"],
          f"{registration_failures(['test_a'], ['test_a', 'test_ghost'])}")
    check("everything registered is no failure",
          registration_failures(["test_a", "test_b"], ["test_a", "test_b"]) == [],
          f"{registration_failures(['test_a', 'test_b'], ['test_a', 'test_b'])}")


def test_the_run_fails_tests_that_are_not_registered():
    print("\na missing or dangling registration fails the run by name")
    namespace = {"test_kept": lambda: None, "test_orphan": lambda: None,
                 "test_not_a_function": 5}
    failures = []
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = run_tests(["test_kept", "test_ghost", "test_not_a_function"],
                         [], namespace, failures)
    text = out.getvalue()
    check("a defined test not in the list is named as a failure",
          "unregistered test test_orphan" in failures, f"{failures}")
    check("a listed name with no function is named as a failure",
          "no test named test_ghost" in failures, f"{failures}")
    check("a listed name bound to a non-callable is named, not called",
          "no test named test_not_a_function" in failures, f"{failures}")
    check("the run fails and the summary names each",
          code == 1
          and "unregistered test test_orphan" in text
          and "no test named test_ghost" in text
          and "no test named test_not_a_function" in text, text)


def test_the_run_times_each_test():
    print("\n#303: the run prints its slowest tests, and the shares of time in the "
          "skill-eval harness and in tests that start a process")
    import json
    import time

    def test_quick():
        pass

    def test_slow():
        time.sleep(0.3)

    def test_starts_a_process():
        subprocess.run([sys.executable, "-c", "pass"], check=True, env=child_environment())

    def test_runs_the_harness():
        # The path is only named, in a process that never reads it: the
        # runner tells a harness test by what it reaches, not by its name.
        subprocess.run([sys.executable, "-c", "pass", "docs/skill-evals/run.py"],
                       check=True, env=child_environment())

    names = ["test_quick", "test_slow", "test_starts_a_process", "test_runs_the_harness"]
    namespace = dict(zip(names, (test_quick, test_slow, test_starts_a_process,
                                 test_runs_the_harness)))
    original = subprocess.Popen.__init__
    with tempfile.TemporaryDirectory() as tmp:
        record = os.path.join(tmp, "times.json")
        saved = os.environ.get("CHEMCHI_TEST_TIMES")
        os.environ["CHEMCHI_TEST_TIMES"] = record
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = run_tests(names, [], namespace, [])
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_TIMES", None)
            else:
                os.environ["CHEMCHI_TEST_TIMES"] = saved
        lines = out.getvalue().rstrip().splitlines()
        check("the run is green and the summary is still the last line",
              code == 0 and lines[-1] == "0 failure(s)", f"{lines[-3:]}")
        table = [line for line in lines if line.strip().endswith(tuple(names))]
        check("the table lists each test, the slowest first",
              len(table) == 4 and table[0].split()[-1] == "test_slow", f"{table}")
        slow = float(table[0].split()[0]) if table else 0.0
        check("the slow test's time is at least its sleep",
              slow >= 0.3, f"{table[:1]}")
        text = "\n".join(lines)
        check("the harness share counts the test that reached docs/skill-evals",
              "skill-eval harness: 1 test" in text, text[-600:])
        check("the process share counts both tests that started one",
              "start a process: 2 tests" in text, text[-600:])
        times = {row["test"]: row for row in json.load(open(record))}
        check("CHEMCHI_TEST_TIMES writes every test's time, processes and kind",
              set(times) == set(names)
              and times["test_slow"]["seconds"] >= 0.3
              and times["test_starts_a_process"]["processes"] == 1
              and times["test_quick"]["processes"] == 0
              and times["test_runs_the_harness"]["harness"] is True
              and times["test_starts_a_process"]["harness"] is False,
              f"{times}")
    check("the run leaves subprocess.Popen as it found it",
          subprocess.Popen.__init__ is original)


def test_a_script_runs_its_tests_in_parallel_by_default():
    print("\nthe documented command runs its tests at once, with no flag")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    limit = min(8, _cpu_count())
    if limit < 2:
        _quiet_check("one CPU runs one process, so there is nothing to meet", True)
        return
    with tempfile.TemporaryDirectory() as tmp:
        # Twenty tests, the first `limit` of which meet: every worker there is
        # takes one, and the rest find the meeting already held.
        body, names = _meeting_tests(limit, 60)
        extra = [f"test_more_{n}" for n in range(20 - limit)]
        body += "".join(f"def {name}():\n    rendezvous({limit}, 60)\n"
                        f"    print('pid', os.getpid())\n" for name in extra)
        path = _standin_suite(tmp, body, names + extra)
        code, out = _run_standin(path)
        pids = {line for line in out.splitlines() if line.startswith("pid ")}
        _quiet_check("the tests met, so they ran at once, and the run is green",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])
        _quiet_check(f"the default is the smaller of 8 and the CPU count: {limit} workers here",
              len(pids) == limit, f"{sorted(pids)}")


def test_jobs_sets_the_process_count_and_the_flag_wins():
    print("\n--jobs and the environment variable set the process count")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        body, names = _meeting_tests(3, 60)
        path = _standin_suite(folder, body, names)
        code, out = _run_standin(path, "--jobs", "3")
        _quiet_check("--jobs 3 runs three tests at once", code == 0, out[-500:])
        for marker in folder.glob("in-*"):
            marker.unlink()
        code, out = _run_standin(path, **{_JOBS_VARIABLE: "3"})
        _quiet_check("the environment variable runs three tests at once", code == 0, out[-500:])
        for marker in folder.glob("in-*"):
            marker.unlink()

        body, names = _meeting_tests(2, 0.2)
        path = _standin_suite(folder, body, names)
        for label, arguments, extra in (
                ("--jobs 1", ("--jobs", "1"), {}),
                ("--jobs=1", ("--jobs=1",), {}),
                ("--jobs 1 over the variable", ("--jobs", "1"), {_JOBS_VARIABLE: "2"}),
                ("the variable at 1", (), {_JOBS_VARIABLE: "1"}),
                ("a script a test starts", (), {NESTED_SUITE: "1"})):
            for marker in folder.glob("in-*"):
                marker.unlink()
            code, out = _run_standin(path, *arguments, **extra)
            pids = {line for line in out.splitlines() if line.startswith("pid ")}
            _quiet_check(f"{label} runs in one process, one test after another",
                  code == 1 and len(pids) == 1, out[-500:])


def test_a_bad_process_count_fails_the_run_and_runs_nothing():
    print("\na process count that is not a whole number above zero is named")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, "def test_a():\n    print('a ran')\n", ["test_a"])
        for arguments, extra, named in ((("--jobs", "0"), {}, "--jobs"),
                                        (("--jobs", "many"), {}, "--jobs"),
                                        (("--jobs",), {}, "--jobs"),
                                        ((), {_JOBS_VARIABLE: "many"}, _JOBS_VARIABLE)):
            code, out = _run_standin(path, *arguments, **extra)
            last = out.rstrip().splitlines()[-1]
            _quiet_check(f"{arguments or extra} fails, names its source and runs no test",
                  code == 1 and last.startswith("1 failure(s)") and named in last
                  and "a ran" not in out, out[-300:])


def test_fast_leaves_out_the_declared_slow_tests():
    print("\n--fast runs every test but the declared slow tests, and a name still selects one")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    names = ["test_quick", "test_slow_one", "test_other"]
    body = "".join(f"def {name}():\n    print('ran {name}')\n" for name in names)
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names, slow=["test_slow_one"])
        code, out = _run_standin(path, "--fast")
        _quiet_check("--fast leaves the slow test out and the run is green",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)"
              and "ran test_quick" in out and "ran test_other" in out
              and "ran test_slow_one" not in out, out[-500:])
        code, out = _run_standin(path, "--fast", "test_slow_one")
        _quiet_check("--fast NAME runs the fast tier plus the named slow test",
              code == 0 and all(f"ran {name}" in out for name in names), out[-500:])
        code, out = _run_standin(path, "test_slow_one")
        _quiet_check("a name without --fast still selects only what it matches",
              code == 0 and "ran test_slow_one" in out and "ran test_quick" not in out,
              out[-500:])
        code, out = _run_standin(path, "--fast", "no_such_test")
        _quiet_check("a --fast run still fails a name that matches no test",
              code == 1 and "no test matches 'no_such_test'" in out.rstrip().splitlines()[-1],
              out[-300:])


def test_an_undeclared_test_over_the_process_line_fails_a_full_run():
    print("\na full run fails a test that starts 100 processes unless the slow list declares it")
    if os.environ.get(NESTED_SUITE) == "1":
        return

    def starts(count):
        return (f"def test_starts_{count}():\n"
                f"    for _ in range({count}):\n"
                "        subprocess.run(['true'])\n"
                f"    check('{count} processes started', True)\n")

    names = ["test_starts_99", "test_starts_100"]
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, starts(99) + starts(100), names)
        code, out = _run_standin(path)
        last = out.rstrip().splitlines()[-1]
        _quiet_check("99 passes and 100 fails the full run, which names the test",
              code == 1 and last.startswith("1 failure(s)")
              and "test_starts_100" in last and "test_starts_99" not in last, out[-500:])
        _quiet_check("both tests ran and their own checks passed",
              "pass  99 processes started" in out
              and "pass  100 processes started" in out, out[-500:])
        code, out = _run_standin(path, "--fast")
        _quiet_check("--fast runs the same test without the process check",
              code == 0 and "100 processes started" in out
              and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])
        code, out = _run_standin(path, "test_starts_100")
        _quiet_check("a named selection runs it without the process check",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])


def test_a_slow_name_that_is_not_listed_fails_the_run():
    print("\na slow-list name that is not a listed test fails the run by name")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, "def test_a():\n    print('a ran')\n", ["test_a"],
                              slow=["test_ghost"])
        code, out = _run_standin(path)
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run exits 1 and the summary names the unlisted slow test",
              code == 1 and last.startswith("1 failure(s)") and "test_ghost" in last,
              out[-400:])
        _quiet_check("the listed test still runs", "a ran" in out, out[-400:])


def test_fast_on_a_script_without_a_slow_list_is_refused():
    print("\n--fast on test_harness.py says why and runs nothing")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    code, out = run_test_script("test_harness.py", "--fast")
    last = out.rstrip().splitlines()[-1]
    check("the run exits non-zero and the summary names the reason",
          code != 0 and last.startswith("1 failure(s)") and "declares no slow list" in last,
          out[-600:])
    check("it says which script has no fast tier and runs no test",
          "test_harness.py declares no slow list" in out and "slowest" not in out,
          out[-600:])


def test_each_selected_test_runs_once_and_its_output_stays_together():
    print("\nworkers run each test once, keep its output whole and record its time")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    import json

    names = ["test_one", "test_one_more", "test_one_more_again", "test_two", "test_three"]
    body = "".join(f"def {name}():\n    print('begin {name}')\n    time.sleep(0.2)\n"
                   f"    print('end {name}')\n" for name in names[:-1])
    # The last test starts a process, whose output and count the worker keeps.
    body += ("def test_three():\n    print('begin test_three')\n"
             "    subprocess.run([sys.executable, '-c', \"print('child test_three')\"])\n"
             "    print('end test_three')\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names)
        record = Path(tmp) / "times.json"
        code, out = _run_standin(path, "--jobs", "3", CHEMCHI_TEST_TIMES=str(record))
        lines = out.splitlines()
        _quiet_check("the run is green and the summary is the last line",
              code == 0 and lines[-1] == "0 failure(s)", out[-500:])
        _quiet_check("each test ran exactly once, though one name is part of another",
              all(lines.count(f"begin {name}") == 1 for name in names), out[-500:])
        _quiet_check("no other test's line falls inside a test's output",
              all(lines.index(f"end {name}") - lines.index(f"begin {name}") == 1
                  for name in names[:-1]), out[-500:])
        _quiet_check("a child's output stays inside its test's",
              lines.index("begin test_three") + 1 == lines.index("child test_three")
              == lines.index("end test_three") - 1, out[-500:])
        rows = {row["test"]: row for row in json.loads(record.read_text())}
        _quiet_check("the time record covers every test, in listed order",
              [row["test"] for row in json.loads(record.read_text())] == names, f"{rows}")
        _quiet_check("the time record counts a worker's process starts",
              rows["test_three"]["processes"] == 1 and rows["test_two"]["processes"] == 0
              and rows["test_two"]["seconds"] >= 0.2, f"{rows}")
        _quiet_check("the slowest-tests table covers all the workers",
              f"slowest {len(names)} of {len(names)} tests" in out, out[-500:])

        code, out = _run_standin(path, "--jobs", "3", "test_one")
        lines = out.splitlines()
        _quiet_check("a pattern selects as it does today, each match once",
              code == 0 and all(lines.count(f"begin {name}") == 1 for name in names[:3])
              and "begin test_two" not in lines, out[-500:])
        code, out = _run_standin(path, "--jobs", "3", "test_one", "no_such_test")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("a pattern matching nothing still fails the run by name",
              code == 1 and "no test matches 'no_such_test'" in last, out[-300:])


def test_a_failure_in_a_worker_fails_the_run_by_name():
    print("\na check that fails in a worker reaches the parent's summary")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    body = ("def test_good():\n    check('fine', True)\n"
            "def test_bad():\n    check('the wrong reading', False)\n"
            "def test_worse():\n    check('another wrong reading', False)\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, ["test_good", "test_bad", "test_worse"])
        code, out = _run_standin(path, "--jobs", "2")
        _quiet_check("the run exits 1 and the last line names both failures, in listed order",
              code == 1 and out.rstrip().splitlines()[-1]
              == "2 failure(s): the wrong reading, another wrong reading", out[-500:])
        _quiet_check("the failing check's own line is printed", "  FAIL  the wrong reading" in out,
              out[-500:])


def test_a_dead_worker_fails_its_test_and_the_others_still_run():
    print("\na crash can never read as a green run, and costs only the test it hit")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    others = [f"test_other_{n}" for n in range(6)]
    body = ("def test_exits():\n    print('about to exit')\n    os._exit(3)\n"
            "def test_raises():\n    raise ValueError('a broken test')\n"
            "def test_quits():\n    raise SystemExit(0)\n"
            + "".join(f"def {name}():\n    print('ran {name}')\n" for name in others))
    names = ["test_exits", "test_raises", "test_quits", *others]
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names)
        # Three deaths on two workers: each has to be replaced for the rest to run.
        code, out = _run_standin(path, "--jobs", "2")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run exits 1 and names all three tests",
              code == 1 and last.startswith("3 failure(s)")
              and all(f"{name}: its worker died" in last
                      for name in ("test_exits", "test_raises", "test_quits")), out[-700:])
        _quiet_check("the exit code is named", "test_exits: its worker died (exit 3)" in last, last)
        _quiet_check("every other test still ran",
              all(f"ran {name}" in out for name in others), out[-700:])
        _quiet_check("the dead test's own output and traceback are printed",
              "about to exit" in out and "ValueError: a broken test" in out, out[-700:])
        _quiet_check("nothing is left in the temporary folder",
              not list(Path(tmp).glob("chemchi-workers-*")), f"{list(Path(tmp).iterdir())}")


def test_a_worker_that_cannot_start_loses_no_test():
    print("\na selected test that never ran fails the run")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(
            tmp, "if 'CHEMCHI_TEST_WORKER_CHANNEL' in os.environ:\n    os._exit(7)\n"
                 "def test_a():\n    print('a ran')\n"
                 "def test_b():\n    print('b ran')\n"
                 "def test_c():\n    print('c ran')\n",
            ["test_a", "test_b", "test_c"])
        code, out = _run_standin(path, "--jobs", "2")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run fails and names every test, none silently lost",
              code == 1 and last.startswith("3 failure(s)")
              and all(name in last for name in ("test_a", "test_b", "test_c")), out[-500:])


def test_stopping_the_run_stops_its_workers_and_their_children():
    print("\na run cut by timeout, Ctrl-C or a kill leaves nothing behind")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    import signal
    import time

    body = "".join(
        f"def test_hold_{n}():\n"
        "    child = subprocess.Popen(['sleep', '120'])\n"
        f"    (STANDIN / 'held-{n}').write_text(f'{{os.getpid()}} {{child.pid}}')\n"
        "    time.sleep(120)\n" for n in range(2))
    for number, tidy in ((signal.SIGTERM, True), (signal.SIGINT, True),
                         (signal.SIGHUP, True), (signal.SIGKILL, False)):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = _standin_suite(folder, body, ["test_hold_0", "test_hold_1"])
            run = subprocess.Popen([sys.executable, str(path), "--jobs", "2"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=_standin_env(folder))
            deadline = time.monotonic() + 30
            while (time.monotonic() < deadline
                   and len([p for p in folder.glob("held-*") if p.read_text()]) < 2):
                time.sleep(0.02)
            pids = [int(word) for held in folder.glob("held-*")
                    for word in held.read_text().split()]
            run.send_signal(number)
            run.wait(timeout=30)
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not all(map(_process_is_gone, pids)):
                time.sleep(0.05)
            name = signal.Signals(number).name
            _quiet_check(f"{name} ends both workers and their children",
                  len(pids) == 4 and all(map(_process_is_gone, pids)),
                  f"{[(pid, _process_is_gone(pid)) for pid in pids]}")
            if tidy:
                _quiet_check(f"{name} leaves the workers' folders removed",
                      not list(folder.glob("chemchi-workers-*")),
                      f"{list(folder.iterdir())}")


def test_each_worker_has_its_own_folders():
    print("\nworkers cannot affect each other or read a person's settings")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    body = "".join(
        f"def test_show_{n}():\n"
        "    rendezvous(2, 60)\n"
        "    for name in ('XDG_CACHE_HOME', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME', 'TMPDIR'):\n"
        "        print(name, os.environ[name], os.path.isdir(os.environ[name]))\n"
        for n in range(2))
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, ["test_show_0", "test_show_1"])
        person = {f"XDG_{kind}_HOME": f"/nonexistent/person/{kind}"
                  for kind in ("CACHE", "STATE", "CONFIG")}
        code, out = _run_standin(path, "--jobs", "2", **person)
        seen = {}
        for line in out.splitlines():
            words = line.split()
            if len(words) == 3 and words[0] in (*person, "TMPDIR"):
                seen.setdefault(words[0], []).append((words[1], words[2]))
        _quiet_check("the run is green and all four folders are shown for both workers",
              code == 0 and len(seen) == 4 and all(len(v) == 2 for v in seen.values()), out[-500:])
        for name, values in seen.items():
            _quiet_check(f"each worker's {name} is its own, exists, and sits in the run's temporary folder",
                  values[0][0] != values[1][0]
                  and all(flag == "True" and folder.startswith(tmp) for folder, flag in values),
                  f"{values}")


def test_the_suites_share_only_the_runner_scaffolding():
    print("\nevery test file defines only its own tests and the two lists")
    from pathlib import Path

    allowed = {"TESTS", "SLOW_TESTS", "BLACK_BOX_TESTS"}
    files = sorted(Path(HERE).glob("test_*.py"))
    # The files are separate scripts, never imported into one interpreter, so
    # a cross-file name clash has no runtime observer: their sources are the
    # only seam that can see it. A fixture two files need lives in
    # `tests/support/`, not in either file.
    from collections import Counter
    defined = Counter(name for path in files for name in _top_level_names(path))
    extra = sorted(name for name, count in defined.items()
                   if count > 1 and name not in allowed)
    check("the only names defined in more than one test file are TESTS, "
          "SLOW_TESTS and BLACK_BOX_TESTS", not extra,
          f"extra shared name(s): {', '.join(extra)}")


def test_a_child_from_a_copied_checkout_imports_the_copys_src():
    print("\nthe child-environment helper names the checkout it was copied with")
    checkout = Path(HERE).resolve().parent
    with tempfile.TemporaryDirectory(prefix="chemchi_checkout_") as tmp:
        sandbox = Path(tmp)
        shutil.copytree(checkout / "src", sandbox / "src",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (sandbox / "tests").mkdir()
        shutil.copytree(Path(HERE) / "support", sandbox / "tests" / "support",
                        ignore=shutil.ignore_patterns("__pycache__"))
        init = sandbox / "src" / "chemchi" / "__init__.py"
        init.write_text(init.read_text()
                        + '\nprint("CHEMCHI_CHECKOUT:", __file__)\n')
        own = f"{sandbox}/src/chemchi/__init__.py"
        probe = ("import subprocess, sys\n"
                 "sys.path.insert(0, sys.argv[1])\n"
                 "from support.runner import child_environment\n"
                 "child = subprocess.run([sys.executable, '-c',\n"
                 "                        'import chemchi; print(chemchi.__file__)'],\n"
                 "                       capture_output=True, text=True,\n"
                 "                       env=child_environment())\n"
                 "print('CHILD_IMPORTED:', child.stdout.strip().splitlines()[-1])\n")
        done = subprocess.run(
            [sys.executable, "-c", probe, str(sandbox / "tests")],
            capture_output=True, text=True, env=child_environment())
        check("a child the copied checkout's helper starts imports that copy's "
              "src", done.returncode == 0
              and f"CHILD_IMPORTED: {own}" in done.stdout,
              (done.stdout + done.stderr)[-700:])


def test_the_environment_setup_replaces_a_callers_directories():
    print("\nthe shared environment setup gives every run its own scratch folders")
    sentinel = tempfile.mkdtemp(prefix="chemchi-sentinel-")
    try:
        env = child_environment()
        env.pop("HERDR_ENV", None)
        for variable in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
                         "TMPDIR"):
            env[variable] = sentinel
        probe = ("import os, sys\n"
                 "sys.path.insert(0, sys.argv[1])\n"
                 "import support.runner\n"
                 "print('HERDR_ENV=' + os.environ['HERDR_ENV'])\n"
                 "for name in ('XDG_CONFIG_HOME', 'XDG_CACHE_HOME',\n"
                 "             'XDG_STATE_HOME', 'TMPDIR'):\n"
                 "    print(name + '=' + os.environ[name])\n")
        done = subprocess.run([sys.executable, "-c", probe, HERE],
                              capture_output=True, text=True, env=env)
        values = dict(line.split("=", 1) for line in done.stdout.splitlines()
                      if "=" in line)
        names = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "TMPDIR")
        paths = [values.get(name, "") for name in names]
        root = os.path.commonpath(paths) if all(paths) else ""
        check("the setup makes the run headless and moves all four folders "
              "off the caller's sentinel, under one scratch root",
              done.returncode == 0 and values.get("HERDR_ENV") == "0"
              and all(path and path != sentinel
                      and not path.startswith(sentinel + os.sep) for path in paths)
              and bool(root) and all(os.path.dirname(path) == root for path in paths),
              f"{values} {(done.stdout + done.stderr)[-400:]}")
    finally:
        shutil.rmtree(sentinel, ignore_errors=True)

def test_shuffle_runs_the_same_tests_in_a_seeds_order():
    print("\nthe runner's --shuffle SEED: the same tests, that seed's order, "
          "and the seed printed")
    if os.environ.get(NESTED_SUITE) == "1":
        return
    names = [f"test_order_{n}" for n in range(6)]
    body = "".join(
        f"def {name}():\n"
        f"    print('ran {name}')\n"
        f"    check('{name} ran', True)\n"
        for name in names)

    def order(folder, seed):
        path = _standin_suite(folder, body, names, slow=())
        code, out = _run_standin(path, "--jobs", "1", "--shuffle", str(seed))
        ran = [line.split()[-1] for line in out.splitlines()
               if line.startswith("ran test_order_")]
        return code, out, ran

    with tempfile.TemporaryDirectory() as folder:
        code_one, out_one, first = order(folder, 1)
        code_two, out_two, second = order(folder, 2)
        code_again, _out_again, again = order(folder, 1)
        check("both seeds run the selection green",
              code_one == 0 and code_two == 0 and code_again == 0,
              f"{code_one} {code_two} {code_again}")
        check("each run prints its seed",
              "shuffled by seed 1" in out_one
              and "shuffled by seed 2" in out_two,
              f"{out_one[-300:]!r} {out_two[-300:]!r}")
        check("two seeds give two different orders", first != second,
              f"{first} {second}")
        check("the same seed gives the same order", first == again,
              f"{first} {again}")
        check("every selected test runs once under each seed",
              sorted(first) == sorted(names) and sorted(second) == sorted(names),
              f"{first} {second}")


def test_a_shared_wait_fails_by_name_at_its_deadline():
    print("\nthe shared waits fail at their deadline, naming what they waited for")
    import asyncio

    from support import fixtures

    class App:
        jobs = []

        class jobs_list:
            @staticmethod
            def status_fact(label):
                return None

        def _select_label(self, label):
            pass

        def selected_job(self):
            return None

    class Pilot:
        async def pause(self, seconds=0):
            await asyncio.sleep(0)

    async def drive():
        app, pilot = App(), Pilot()
        waits = (
            ("_wait_for_jobs",
             lambda: fixtures._wait_for_jobs(app, pilot, seconds=0.05),
             "every Job's status or read"),
            ("_select",
             lambda: fixtures._select(app, pilot, "never", seconds=0.05),
             "never to be selected"),
            ("_wait_parsed",
             lambda: fixtures._wait_parsed(app, pilot, "never", seconds=0.05),
             "never to be read in full"),
            ("_settle",
             lambda: fixtures._settle(app, pilot, seconds=0.05),
             "every Job's status and row fact"),
        )
        for name, wait, waited_for in waits:
            try:
                await wait()
            except AssertionError as exc:
                check(f"{name} fails at its deadline naming what it waited for",
                      waited_for in str(exc), f"{name} raised {exc!r}")
            else:
                check(f"{name} fails at its deadline naming what it waited for",
                      False, f"{name} returned silently")

    asyncio.run(drive())


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_the_test_scripts_import_their_own_checkout",
    "test_named_tests_are_selected",
    "test_a_named_test_runs_alone",
    "test_a_name_that_matches_no_test_fails",
    "test_the_whole_suite_runs_with_no_arguments",
    "test_the_cli_script_selects_by_name_too",
    "test_registration_failures_name_the_unlisted_and_the_undefined",
    "test_the_run_fails_tests_that_are_not_registered",
    "test_the_run_times_each_test",
    "test_a_script_runs_its_tests_in_parallel_by_default",
    "test_jobs_sets_the_process_count_and_the_flag_wins",
    "test_a_bad_process_count_fails_the_run_and_runs_nothing",
    "test_fast_leaves_out_the_declared_slow_tests",
    "test_an_undeclared_test_over_the_process_line_fails_a_full_run",
    "test_a_slow_name_that_is_not_listed_fails_the_run",
    "test_fast_on_a_script_without_a_slow_list_is_refused",
    "test_each_selected_test_runs_once_and_its_output_stays_together",
    "test_a_failure_in_a_worker_fails_the_run_by_name",
    "test_a_dead_worker_fails_its_test_and_the_others_still_run",
    "test_a_worker_that_cannot_start_loses_no_test",
    "test_stopping_the_run_stops_its_workers_and_their_children",
    "test_each_worker_has_its_own_folders",
    "test_the_suites_share_only_the_runner_scaffolding",
    "test_a_child_from_a_copied_checkout_imports_the_copys_src",
    "test_the_environment_setup_replaces_a_callers_directories",
    "test_shuffle_runs_the_same_tests_in_a_seeds_order",
    "test_a_shared_wait_fails_by_name_at_its_deadline",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(),
                              FAILURES, SLOW_TESTS))
