"""The standalone test runner, environment and child-process helper.

`check`, the failure list, selection, registration, timing, the worker
processes that run a script's tests, and the environment every run and every
child Python process starts from.
"""
import atexit
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKOUT = os.path.dirname(HERE)

# A test that runs a whole test script as a program sets this in the child's
# environment; tests that would themselves start another whole run skip when
# they see it, so a suite run cannot recurse into itself.
NESTED_SUITE = "ORCAMON_NESTED_SUITE"

# A worker finds its channel to the parent through this variable.
_WORKER_CHANNEL = "ORCAMON_TEST_WORKER_CHANNEL"

# A conformance run tells its workers to guard the black-box tests they run.
_CONFORMANCE_VARIABLE = "ORCAMON_TEST_CONFORMANCE"

# What a conformance run says when the executable it must test is not named.
_NO_EXECUTABLE = ("conformance mode needs ORCAMON_TEST_EXECUTABLE to name the "
                  "executable under test")

# The environment variables through which a test declares the machine and the
# job liveness to the package.
_TEST_CONDITIONS = ("ORCAMON_MACHINE_CPUS", "ORCAMON_MACHINE_MEMORY_MB",
                    "ORCAMON_TEST_LIVENESS")

# A command line that starts the package from its source rather than through
# the executable under test.
_PACKAGE_START = re.compile(r"(?:^|\s)-m orcamon(?:\s|$)|orcamon\.cli|"
                            r"(?:from|import) orcamon\b")

# The scratch root this run's cache, state, config and temp folders live in.
_SCRATCH_ROOT = None


def isolate_environment():
    """Put the run's scratch cache, state, config and temp folders in place and
    make the run headless. Applied when this module is imported, before any
    test runs, whatever the caller's environment says. A worker process is
    handed its own four folders by its parent, so it keeps those."""
    global _SCRATCH_ROOT
    # The test conditions the package reads are set by the tests that need
    # them; one the caller exported would change every other test's machine
    # or liveness choices.
    for name in _TEST_CONDITIONS:
        os.environ.pop(name, None)
    if os.environ.get(_WORKER_CHANNEL):
        return os.environ.get("TMPDIR")
    if _SCRATCH_ROOT is None:
        # The caller's TMPDIR is exactly what this replaces, so the scratch
        # root is made under the system temporary folder, not under it. A
        # suite that hands its own root in keeps that root.
        handed = os.environ.get("ORCAMON_SUITE_TMPDIR")
        saved = os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
        try:
            if handed and os.path.isdir(handed):
                _SCRATCH_ROOT = handed
            else:
                _SCRATCH_ROOT = tempfile.mkdtemp(prefix="orcamon-run-")
                # A root this process made is this process's to remove, as the
                # temporary folder it replaced was; a handed-in root belongs to
                # the suite that handed it.
                atexit.register(shutil.rmtree, _SCRATCH_ROOT, True)
        finally:
            if saved is not None:
                os.environ["TMPDIR"] = saved
            tempfile.tempdir = None
    for name in ("cache", "state", "config", "tmp"):
        folder = os.path.join(_SCRATCH_ROOT, name)
        os.makedirs(folder, exist_ok=True)
        var = {"cache": "XDG_CACHE_HOME", "state": "XDG_STATE_HOME",
               "config": "XDG_CONFIG_HOME", "tmp": "TMPDIR"}[name]
        os.environ[var] = folder
    tempfile.tempdir = None
    os.environ["HERDR_ENV"] = "0"
    return _SCRATCH_ROOT


def child_environment(checkout=CHECKOUT, *, pythonpath=(), **updates):
    """The environment for a Python child process: this run's scratch folders,
    `HERDR_ENV=0`, and `checkout`'s `src` first on PYTHONPATH, after any
    `pythonpath` entries a test deliberately puts ahead of it. `updates` win,
    for a test that hands a child one value of its own."""
    env = {**os.environ}
    env["HERDR_ENV"] = "0"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [
        *map(str, pythonpath), os.path.join(str(checkout), "src"),
        env.get("PYTHONPATH")]))
    env.update(updates)
    return env


isolate_environment()

# Test this checkout, not whichever one the editable install points at: a run
# from a git worktree must import the worktree's own `src`.
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(CHECKOUT, "src"))
os.environ["PYTHONPATH"] = os.pathsep.join(
    filter(None, [os.path.join(CHECKOUT, "src"), os.environ.get("PYTHONPATH")]))
# The automatic skill check reads the person's installed copy on every command
# (#136), so a test run must not depend on one. The check's own tests unset
# this around their calls.
os.environ["ORCAMON_NO_SKILL_CHECK"] = "1"

# The geometry pane asks the terminal on stderr for its cell size. A run in a
# terminal must not: the frames the tests check would follow the person's font.
# A test that needs a cell size injects one on the pane.
try:
    from orcamon.tui import app as _tui_app
except ImportError:  # without the TUI's dependencies no pane is started
    pass
else:
    _tui_app.TextGeometry.cell_pixels = staticmethod(lambda: None)

FAILURES = []


def check(label, ok, detail=""):
    # The detail is for reading a FAILURE; on a pass it would bury the list.
    print(f"  {'pass' if ok else 'FAIL'}  {label}" + (f": {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(label)


def select_tests(tests, patterns):
    """The tests to run, from their ordered names and the name substrings
    given on the command line. A test runs when one pattern is part of its
    name; with no patterns, every listed test runs. Returns (selected,
    unmatched), where unmatched lists the patterns that matched no test, so a
    typo is named rather than mistaken for a pass."""
    if not patterns:
        return list(tests), []
    selected = [name for name in tests if any(p in name for p in patterns)]
    unmatched = [p for p in patterns
                 if not any(p in name for name in tests)]
    return selected, unmatched


def registration_failures(defined, listed, black_box=None):
    """What would silently never run: a top-level `test_*` function absent from
    the ordered list, a listed name with no function, or a black-box name that
    is not a listed test. Returns a failure label naming each."""
    listed_names = set(listed)
    defined_names = set(defined)
    return ([f"unregistered test {name}" for name in defined
             if name not in listed_names]
            + [f"no test named {name}" for name in listed
               if name not in defined_names]
            + [f"black-box test {name} is not a listed test" for name in (black_box or ())
               if name not in listed_names])


_SLOWEST_SHOWN = 15


_HARNESS_PATH = "skill-evals"


@contextlib.contextmanager
def _counting_processes():
    """Count the processes started while the block runs, and keep the command
    line of each: `subprocess.Popen` is wrapped, and restored on the way out.
    asyncio's subprocesses go through Popen too; `os.system` does not, and
    the suites do not use it. Yields the list each start appends to."""
    import threading

    original = subprocess.Popen.__init__
    started = []
    lock = threading.Lock()

    def counting(self, args, *rest, **kwargs):
        line = " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)
        with lock:
            started.append(line)
        return original(self, args, *rest, **kwargs)

    subprocess.Popen.__init__ = counting
    try:
        yield started
    finally:
        subprocess.Popen.__init__ = original


def _reaches_the_harness(test, commands):
    """Whether a test exercises the skill-eval harness (docs/skill-evals): it
    started a process naming a file there, or its own source names the path,
    as the tests that import the harness in-process do (#303)."""
    import inspect

    if any(_HARNESS_PATH in line for line in commands):
        return True
    try:
        return _HARNESS_PATH in inspect.getsource(test)
    except (OSError, TypeError):
        return False


def _print_times(rows):
    """The slowest tests, and the shares of the time spent in the harness's
    tests and in tests that start a process (#303)."""
    total = sum(row["seconds"] for row in rows) or 1e-9
    shown = sorted(rows, key=lambda row: row["seconds"], reverse=True)[:_SLOWEST_SHOWN]
    print(f"\nslowest {len(shown)} of {len(rows)} tests, {total:.1f} s in all:")
    for row in shown:
        print(f"{row['seconds']:9.2f} s {100 * row['seconds'] / total:5.1f} % "
              f"{row['processes']:5d} proc  {row['test']}")
    for label, kept in (("skill-eval harness", [r for r in rows if r["harness"]]),
                        ("tests that start a process", [r for r in rows if r["processes"]])):
        seconds = sum(row["seconds"] for row in kept)
        print(f"{label}: {len(kept)} test{'s' if len(kept) != 1 else ''}, "
              f"{seconds:.1f} s ({100 * seconds / total:.1f} %)")


def _runnable_tests(tests, patterns, namespace, failures, slow=None, fast=False,  # noqa: PLR0913
                    black_box=None, conformance=False):
    """The registered tests `patterns` selects that have a function. What would
    silently never run, a slow-list name that is not a listed test, a black-box
    name that is not listed, and a pattern matching no test, go into
    `failures`. `fast` adds the fast tier: every listed test that is not slow,
    plus every test a pattern names. `conformance` keeps only the black-box
    tests."""
    defined = [name for name, value in namespace.items()
               if name.startswith("test_") and callable(value)]
    failures.extend(registration_failures(defined, tests, black_box))
    defined_names = set(defined)
    if slow is not None:
        failures.extend(f"unregistered slow test {name}"
                        for name in slow if name not in tests)
    selected, unmatched = select_tests(tests, patterns)
    for pattern in unmatched:
        print(f"no test matches {pattern!r}")
        failures.append(f"no test matches {pattern!r}")
    if fast:
        named = set(selected) if patterns else set()
        selected = [name for name in tests
                    if name not in set(slow or ()) or name in named]
    if conformance:
        declared = set(black_box or ())
        selected = [name for name in selected if name in declared]
    return [name for name in selected if name in defined_names]


class _PackageRan(Exception):
    """Raised from the conformance guard when package code starts executing in
    the test process."""


_PACKAGE_ROOT = os.path.join(CHECKOUT, "src", "orcamon") + os.sep
try:  # the package this run imported, which a copied suite may place elsewhere
    import orcamon as _orcamon
except ImportError:
    pass
else:
    _PACKAGE_ROOT = os.path.dirname(os.path.abspath(_orcamon.__file__)) + os.sep


class _BlackBoxGuard:
    """A profile hook for a black-box test: the first frame that executes
    package source is recorded and the call is interrupted. The record is read
    after the test, so a test that catches the interruption still fails."""

    def __init__(self):
        self.violation = None

    def _hook(self, frame, event, arg):
        if event != "call" or self.violation is not None:
            return
        filename = os.path.abspath(frame.f_code.co_filename)
        if filename.startswith(_PACKAGE_ROOT):
            self.violation = f"{filename}:{frame.f_code.co_name}"
            raise _PackageRan(self.violation)

    def __enter__(self):
        import threading

        sys.setprofile(self._hook)
        threading.setprofile(self._hook)
        return self

    def __exit__(self, *exc):
        import threading

        sys.setprofile(None)
        threading.setprofile(None)
        return False


def _package_start(commands):
    """The first command line a black-box test started that runs the package
    from its source instead of the named executable, as a violation, or None:
    such a child passes whatever the executable does."""
    for line in commands:
        if _PACKAGE_START.search(line):
            return f"black-box test started the package itself: {line[:200]}"
    return None


def _timed_test(name, namespace, started, conformance=False):
    """Run one test and return (its row for the time record, the conformance
    violation or None). `started` is the list `_counting_processes` appends
    to."""
    import time

    before = len(started)
    begun = time.perf_counter()
    violation = None
    if conformance:
        guard = _BlackBoxGuard()
        try:
            with guard:
                namespace[name]()
        except _PackageRan:
            pass
        violation = (guard.violation
                     and f"black-box test ran package code: {guard.violation}"
                     or _package_start(started[before:]))
    else:
        namespace[name]()
    seconds = time.perf_counter() - begun
    commands = started[before:]
    row = {"test": name, "seconds": round(seconds, 3),
           "processes": len(commands),
           "harness": _reaches_the_harness(namespace[name], commands)}
    return row, violation


def _finish_run(rows, failures):
    """The end of every run: the slowest tests, the time record, and the
    `N failure(s)` summary, which stays the last line. Returns the exit status."""
    import json

    if rows:
        _print_times(rows)
    record = os.environ.get("ORCAMON_TEST_TIMES")
    if record:
        with open(record, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=1)
    print(f"\n{len(failures)} failure(s)"
          + (": " + ", ".join(failures) if failures else ""))
    return 1 if failures else 0


def run_tests(tests, patterns, namespace, failures, slow=None, fast=False,  # noqa: PLR0913
              check_processes=False, black_box=None, conformance=False):
    """Run the tests named by `patterns` from the ordered `tests` list, one
    after another in this process, calling each test in `namespace` (a module's
    globals). With no patterns every listed test runs. A pattern matching no
    test is printed and recorded in `failures`, so a typo fails the run. Times
    each test and prints the slowest before the `N failure(s)` summary, which
    stays the last line; `ORCAMON_TEST_TIMES=path` also writes every test's time
    as JSON (#303). `conformance` runs only the `black_box` tests under the
    package-code guard. Returns the exit status."""
    runnable = _runnable_tests(tests, patterns, namespace, failures, slow, fast,
                               black_box, conformance)
    return _run_these(runnable, namespace, failures, slow,
                      _RunMode(check_processes, conformance))


class _RunMode:
    """How `_run_these` finishes a run: whether a full run's process check
    applies, and whether the black-box guard wraps each test."""

    def __init__(self, process_check=False, conformance=False):
        self.process_check = process_check
        self.conformance = conformance


def _run_these(runnable, namespace, failures, slow, mode):
    """Run already-selected tests one after another, and finish the run."""
    rows = []
    with _counting_processes() as started:
        for name in runnable:
            row, violation = _timed_test(name, namespace, started, mode.conformance)
            rows.append(row)
            if violation is not None:
                failures.append(f"{name}: {violation}")
    if mode.process_check:
        failures.extend(_process_failures(rows, slow))
    return _finish_run(rows, failures)


_PROCESS_LINE = 100


def _process_failures(rows, slow):
    """The tests a full run refuses: a test over the process line that is not
    on the script's slow list. It counts what the test starts itself, not what
    its children start."""
    declared = set(slow or ())
    return [f"{row['test']}: starts {row['processes']} processes, over the "
            f"{_PROCESS_LINE}-process line, and is not on the slow list"
            for row in rows
            if row["processes"] >= _PROCESS_LINE and row["test"] not in declared]


_MAX_DEFAULT_JOBS = 8


_JOBS_VARIABLE = "ORCAMON_TEST_JOBS"


def _cpu_count():
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def _jobs_from(text):
    """A process count from its text, or None when it is not a whole number
    above zero."""
    try:
        jobs = int(text)
    except ValueError:
        return None
    return jobs if jobs > 0 else None


_VALUED_RUN_OPTIONS = ("--jobs", "--shuffle")


def _take_value(word, words):
    """(option, value) when `word` is a valued run option, in either `--x V`
    or `--x=V` form; (None, None) otherwise. `words` is the argument
    iterator, so a bare `--x` takes the word after it."""
    if word in _VALUED_RUN_OPTIONS:
        return word, next(words, "")
    for option in _VALUED_RUN_OPTIONS:
        if word.startswith(option + "="):
            return option, word.split("=", 1)[1]
    return None, None


def _parse_run_arguments(argv):
    """(process count, name patterns, fast, shuffle seed, conformance, error)
    from a script's arguments. `--jobs` wins over the environment variable.
    `--fast` picks the fast tier and is not a name, so `--fast NAME` runs the
    tier plus what `NAME` selects. `--shuffle SEED` runs the selection in an
    order that seed makes. `--conformance` runs only the black-box tests. A
    script a test starts as a whole run stays one process by default, so a
    nested run cannot multiply workers."""
    jobs_text = os.environ.get(_JOBS_VARIABLE) or None
    source = _JOBS_VARIABLE
    patterns = []
    fast = False
    conformance = False
    seed_text = None
    words = iter(argv)
    for word in words:
        option, value = _take_value(word, words)
        if word == "--fast":
            fast = True
        elif word == "--conformance":
            conformance = True
        elif option == "--jobs":
            jobs_text, source = value, "--jobs"
        elif option == "--shuffle":
            seed_text = value
        else:
            patterns.append(word)
    seed = None
    if seed_text is not None:
        try:
            seed = int(seed_text)
        except ValueError:
            return (1, patterns, fast, None, conformance,
                    f"--shuffle needs a whole number, not {seed_text!r}")
    if jobs_text is None:
        nested = os.environ.get(NESTED_SUITE) == "1"
        return ((1 if nested else min(_MAX_DEFAULT_JOBS, _cpu_count())), patterns,
                fast, seed, conformance, None)
    jobs = _jobs_from(jobs_text)
    if jobs is None:
        return (1, patterns, fast, seed, conformance,
                f"{source} needs a whole number above zero, not {jobs_text!r}")
    return jobs, patterns, fast, seed, conformance, None


def _no_fast_tier(namespace):
    """Why a script that declares no slow list cannot run `--fast`."""
    return (f"{os.path.basename(namespace['__file__'])} declares no slow list, "
            "so it has no fast tier to run")


def run_script(tests, argv, namespace, failures, slow=None):
    """A test script's whole command line: `[--jobs N] [--fast]
    [--shuffle SEED] [--conformance] [NAME ...]`.
    Selects as `run_tests` does, and runs the selection over worker processes,
    one at a time as workers free up. One process, or one selected test, is
    exactly `run_tests`. `slow` is the script's slow list, or None where a
    script has no fast tier. A full run fails a test over the process line that
    is not on the slow list; `--fast`, a named selection and `--conformance`
    are not full runs, and a script with no slow list has no process check.
    `--conformance` runs only the script's `BLACK_BOX_TESTS`, against the
    executable `ORCAMON_TEST_EXECUTABLE` names, and fails a test in which
    package code runs in this process. Returns the exit status."""
    channel = os.environ.pop(_WORKER_CHANNEL, None)
    if channel is not None:
        return _serve_tests(int(channel), namespace, failures)
    jobs, patterns, fast, seed, conformance, error = _parse_run_arguments(argv)
    if error:
        print(error)
        return _finish_run([], [error])
    if conformance and not os.environ.get("ORCAMON_TEST_EXECUTABLE"):
        print(_NO_EXECUTABLE)
        return _finish_run([], [_NO_EXECUTABLE])
    if fast and slow is None:
        reason = _no_fast_tier(namespace)
        print(reason)
        return _finish_run([], [reason])
    full = not patterns and not fast and not conformance and slow is not None
    black_box = namespace.get("BLACK_BOX_TESTS") or []
    runnable = _runnable_tests(tests, patterns, namespace, failures, slow, fast,
                               black_box, conformance)
    if seed is not None:
        import random

        random.Random(seed).shuffle(runnable)
        print(f"shuffled by seed {seed}")
    if conformance:
        print(f"conformance: {len(runnable)} black-box test(s)")
    if jobs == 1 or len(runnable) <= 1:
        return _run_these(runnable, namespace, failures, slow,
                          _RunMode(full, conformance))
    script = os.path.abspath(namespace["__file__"])
    rows, lost = _run_in_workers(script, runnable, jobs, conformance)
    for name in runnable:
        failures.extend(lost.get(name, ()))
    ordered = [rows[name] for name in runnable if name in rows]
    if full:
        failures.extend(_process_failures(ordered, slow))
    return _finish_run(ordered, failures)


def _serve_tests(channel, namespace, failures):
    """A worker: run each test the parent names, and answer with its row, its
    failures and how far its output reaches in the worker's log. A blank line
    ends the worker. A parent that is gone, however it went, ends the worker's
    whole process group at once, so nothing outlives the run."""
    import json
    import queue
    import signal
    import socket
    import threading

    conformance = os.environ.get(_CONFORMANCE_VARIABLE) == "1"
    link = socket.socket(fileno=channel)
    sys.stdout.reconfigure(line_buffering=True)
    names = queue.Queue()

    def listen():
        for line in link.makefile("r", encoding="utf-8"):
            names.put(line.strip())
        os.killpg(os.getpgrp(), signal.SIGKILL)

    threading.Thread(target=listen, daemon=True).start()
    while True:
        name = names.get()
        if not name:
            return 0
        before = len(failures)
        with _counting_processes() as started:
            row, violation = _timed_test(name, namespace, started, conformance)
        if violation is not None:
            failures.append(f"{name}: {violation}")
        sys.stdout.flush()
        sys.stderr.flush()
        answer = {"row": row, "failures": failures[before:],
                  "end": os.fstat(sys.stdout.fileno()).st_size}
        link.sendall((json.dumps(answer) + "\n").encode("utf-8"))


class _Worker:
    """One worker process, as the parent sees it: its process, its channel, its
    log, how much of the log has been printed, and the test it is running."""

    def __init__(self, script, folder, conformance=False):
        import socket

        for name in ("cache", "state", "config", "tmp"):
            os.makedirs(os.path.join(folder, name))
        self.log = os.path.join(folder, "log")
        self.printed = 0
        self.test = None
        self.pending = b""
        self.link, theirs = socket.socketpair()
        env = {**os.environ,
               _WORKER_CHANNEL: str(theirs.fileno()),
               # A script a test starts inside a worker stays one process.
               _JOBS_VARIABLE: "1",
               "XDG_CACHE_HOME": os.path.join(folder, "cache"),
               "XDG_STATE_HOME": os.path.join(folder, "state"),
               "XDG_CONFIG_HOME": os.path.join(folder, "config"),
               "TMPDIR": os.path.join(folder, "tmp")}
        if conformance:
            env[_CONFORMANCE_VARIABLE] = "1"
        else:
            env.pop(_CONFORMANCE_VARIABLE, None)
        env.pop("ORCAMON_TEST_TIMES", None)
        with open(self.log, "wb") as out:
            self.process = subprocess.Popen(
                [sys.executable, script], stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, env=env, pass_fds=(theirs.fileno(),),
                start_new_session=True)
        theirs.close()

    def give(self, name):
        """Hand over a test. A worker already gone shows as an end of input on
        its channel, which fails the test by name."""
        self.test = name
        try:
            self.link.sendall((name + "\n").encode("utf-8"))
        except OSError:
            pass

    def finish(self):
        """Ask an idle worker to end. One already gone needs no asking."""
        try:
            self.link.sendall(b"\n")
        except OSError:
            pass

    def kill(self):
        """End the worker and every process still in its group."""
        import signal

        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.process.wait()
        self.link.close()

    def output(self, end=None):
        """The log's next stretch: up to `end`, or all of it."""
        with open(self.log, "rb") as handle:
            handle.seek(self.printed)
            text = handle.read() if end is None else handle.read(end - self.printed)
        self.printed += len(text)
        return text.decode("utf-8", errors="replace")


def _print_output(text):
    if text:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    sys.stdout.flush()


def _stop_on_signal():
    """Turn the signals that end a run into SystemExit, so the workers are
    stopped on the way out, and return what to put back. SIGINT is included
    because a shell's background job starts with it ignored."""
    import signal

    def stop(number, _frame):
        raise SystemExit(128 + number)

    numbers = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
    return {number: signal.signal(number, stop) for number in numbers}


def _run_in_workers(script, runnable, jobs, conformance=False):  # noqa: C901, PLR0912, PLR0915
    """Run `runnable` over `jobs` workers and print each test's output whole as
    it finishes. Returns (rows by test, failure labels by test). Every test ends
    up in one or the other: a dead worker fails its test by name and the others
    go on, and a test no worker was left to run fails as never run."""
    import collections
    import json
    import selectors
    import signal

    waiting = collections.deque(runnable)
    rows, lost = {}, {}
    base = tempfile.mkdtemp(prefix="orcamon-workers-")
    live = []
    chooser = selectors.DefaultSelector()
    started = 0

    def start():
        nonlocal started
        worker = _Worker(script, os.path.join(base, f"w{started}"), conformance)
        started += 1
        live.append(worker)
        chooser.register(worker.link, selectors.EVENT_READ, worker)

    def answered(worker, line):
        answer = json.loads(line)
        _print_output(worker.output(answer["end"]))
        rows[worker.test] = answer["row"]
        if answer["failures"]:
            lost[worker.test] = answer["failures"]
        worker.test = None

    def died(worker):
        chooser.unregister(worker.link)
        live.remove(worker)
        code = worker.process.wait()
        _print_output(worker.output())
        if worker.test is not None:
            lost[worker.test] = [f"{worker.test}: its worker died (exit {code})"]
            worker.kill()
            if waiting:
                start()
        else:
            worker.kill()
            print(f"a worker died before it ran a test (exit {code})")

    put_back = _stop_on_signal()
    try:
        for _ in range(min(jobs, len(waiting))):
            start()
        while True:
            for worker in [w for w in live if w.test is None]:
                if waiting:
                    worker.give(waiting.popleft())
            if not any(worker.test is not None for worker in live):
                break
            for key, _events in chooser.select():
                worker = key.data
                try:
                    data = worker.link.recv(65536)
                except ConnectionError:
                    data = b""
                if not data:
                    died(worker)
                    continue
                worker.pending += data
                while b"\n" in worker.pending:
                    line, worker.pending = worker.pending.split(b"\n", 1)
                    answered(worker, line)
        for name in waiting:
            lost[name] = [f"{name}: never ran, no worker was left"]
        for worker in live:
            worker.finish()
        for worker in live:
            try:
                worker.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
    finally:
        for number, handler in put_back.items():
            signal.signal(number, handler)
        for worker in live:
            worker.kill()
        chooser.close()
        shutil.rmtree(base, ignore_errors=True)
    return rows, lost


def run_test_script(script, *patterns):
    """Run a test script as a program from the checkout root and return
    (exit code, output). The child is told not to recurse into this test."""
    done = subprocess.run(
        [sys.executable, str(Path(HERE) / script), *patterns],
        capture_output=True, text=True, cwd=Path(HERE).parent,
        env={**os.environ, "HERDR_ENV": "0", NESTED_SUITE: "1"})
    return done.returncode, done.stdout + done.stderr


@contextlib.contextmanager
def suite_tmpdir():
    """A TMPDIR of the suite's own for itself and everything it starts, so
    the skill-eval runner's scratch root (under the system temp folder) is
    never another suite's or a benchmark run's (#266)."""
    import shutil

    private = tempfile.mkdtemp(prefix="orcamon-suite-")
    os.environ["TMPDIR"] = private
    os.environ["ORCAMON_SUITE_TMPDIR"] = private
    tempfile.tempdir = None
    try:
        yield private
    finally:
        shutil.rmtree(private, ignore_errors=True)
