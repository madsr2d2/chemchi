"""The public-parameter annotation gate: its grammar on synthetic sources,
and its scan of the real tree.

    python tests/test_annotations.py

`tools/annotations.py` reads `src/chemchi/core` and `src/chemchi/cli` with
`ast` and reports every public parameter without an annotation. This pins what
it accepts and refuses with a literal table of small sources -- one row per
shape, receiver and visibility the rule names -- and then runs it on the
checkout, where the total must be 0.

The scan reads source, not a command's output, so there is no seam above it;
`BLACK_BOX_TESTS` is empty.
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import CHECKOUT, FAILURES, check, run_script

sys.path.insert(0, str(CHECKOUT))

from tools import annotations as gate


def test_public_parameter_annotation_grammar():
    print("\nthe annotation gate: every shape, receiver and visibility row")
    rows = [
        ("an unannotated ordinary parameter",
         "def f(a, b: int) -> None: ...", "sample.py", [], {("f", "a")}),
        ("an unannotated positional-only parameter",
         "def f(a: int, /, b) -> None: ...", "sample.py", [], {("f", "b")}),
        ("an unannotated keyword-only parameter",
         "def f(*, a) -> None: ...", "sample.py", [], {("f", "a")}),
        ("an unannotated *args",
         "def f(*args) -> None: ...", "sample.py", [], {("f", "args")}),
        ("an unannotated **kwargs",
         "def f(**options) -> None: ...", "sample.py", [], {("f", "options")}),
        ("a staticmethod's unannotated self",
         "class C:\n    @staticmethod\n    def f(self, a: int) -> None: ...",
         "sample.py", [], {("C.f", "self")}),
        ("a public class's unannotated __init__ parameter",
         "class C:\n    def __init__(self, a) -> None: ...",
         "sample.py", [], {("C.__init__", "a")}),
        ("a missing annotation in an underscore-named module",
         "def f(a) -> None: ...", "_private.py", [], {("f", "a")}),
        ("a function under a module-level if",
         "if True:\n    def f(a) -> None: ...", "sample.py", [], {("f", "a")}),
        ("a method under a class-level try",
         "class C:\n    try:\n        def m(self, a) -> None: ...\n"
         "    except Exception:\n        pass",
         "sample.py", [], {("C.m", "a")}),
        ("an unannotated async parameter",
         "async def f(a) -> None: ...", "sample.py", [], {("f", "a")}),
        ("a private function another module imports",
         "def _f(a) -> None: ...", "sample.py", ["_f"], {("_f", "a")}),
        ("a method's receiver", "class C:\n    def m(self, a: int) -> None: ...",
         "sample.py", [], set()),
        ("a classmethod's cls",
         "class C:\n    @classmethod\n    def m(cls, a: int) -> None: ...",
         "sample.py", [], set()),
        ("a nested function",
         "def outer() -> None:\n    def inner(a) -> None: ...",
         "sample.py", [], set()),
        ("a lambda", "f = lambda a: a", "sample.py", [], set()),
        ("an underscore function", "def _f(a) -> None: ...", "sample.py", [], set()),
        ("a method of an underscore class",
         "class _C:\n    def m(self, a) -> None: ...", "sample.py", [], set()),
    ]
    for label, source, path, exported, expected in rows:
        found = gate.scan_source(Path(path), source, set(exported))
        pairs = sorted((function, parameter) for _line, function, parameter in found)
        check(label, pairs == sorted(expected), f"{pairs}")


def test_the_annotation_scan_is_clean():
    print("\nthe annotation scan of the checkout is clean and both routes run it")
    done = subprocess.run([sys.executable, "tools/annotations.py"],
                          cwd=CHECKOUT, capture_output=True, text=True)
    lines = done.stdout.strip().splitlines()
    last = lines[-1] if lines else ""
    check("the scan exits 0", done.returncode == 0,
          f"exit={done.returncode} {done.stderr[-400:]}")
    scanned = sum(1 for root in ("src/chemchi/core", "src/chemchi/cli")
                  for _path in (Path(CHECKOUT) / root).rglob("*.py"))
    check("its last line is the total over every module it scanned",
          last == f"0 unannotated public parameters in {scanned} modules "
                  "under src/chemchi/core and src/chemchi/cli", f"{last!r} ({scanned})")
    empty = subprocess.run([sys.executable, "tools/annotations.py", "--roots", "nowhere"],
                           cwd=CHECKOUT, capture_output=True, text=True)
    check("a scan that finds no module is not clean", empty.returncode == 1,
          f"exit={empty.returncode} {empty.stdout!r}")
    misspelt = subprocess.run([sys.executable, "tools/annotations.py", "--roots",
                               "src/chemchi/core", "src/chemchi/clii"],
                              cwd=CHECKOUT, capture_output=True, text=True)
    check("one misspelt root among several is not clean", misspelt.returncode == 1,
          f"exit={misspelt.returncode} {misspelt.stdout[-200:]!r}")
    root = Path(CHECKOUT)
    hook = (root / ".pre-commit-config.yaml").read_text()
    workflow = (root / ".github" / "workflows" / "tests.yml").read_text()
    check("the pre-commit hook runs it",
          any(line.strip() == "entry: .venv/bin/python tools/annotations.py"
              for line in hook.splitlines()), "no annotations hook entry")
    check("CI runs it",
          any(line.strip() == "run: .venv/bin/python tools/annotations.py"
              for line in workflow.splitlines()), "no annotations workflow step")


BLACK_BOX_TESTS = [
]

SLOW_TESTS = [
]

TESTS = [
    "test_public_parameter_annotation_grammar",
    "test_the_annotation_scan_is_clean",
]


if __name__ == "__main__":
    sys.exit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
