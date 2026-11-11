"""The function-size ratchet: the project's ruff configuration holds a
function to the limits on statements, branches, arguments and complexity, and
fails on a suppression that suppresses nothing.

    python tests/test_ratchet.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import CHECKOUT, FAILURES, check, run_script

CONFIG = Path(CHECKOUT) / "pyproject.toml"


def _ruff():
    """The ruff binary the lint gate runs: beside the interpreter running this
    suite, or the one on PATH."""
    beside = Path(sys.executable).with_name("ruff")
    if beside.is_file():
        return str(beside)
    found = shutil.which("ruff")
    if found is None:
        raise RuntimeError("ruff is not installed beside this interpreter")
    return found


def _ratchet_check(path):
    """Run ruff on `path` with the project's configuration, as the gate does."""
    done = subprocess.run(
        [_ruff(), "check", "--config", str(CONFIG), "--no-cache", str(path)],
        cwd=str(CHECKOUT), env=os.environ, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return done.returncode, done.stdout


def _over_each_limit():
    statements = "".join(f"    value += {number}\n" for number in range(60))
    branches = "".join(f"    if value == {number}:\n        value += 1\n"
                       for number in range(13))
    return (
        "def too_many_statements():\n"
        "    value = 0\n"
        f"{statements}"
        "    return value\n"
        "\n"
        "def too_many_arguments(a, b, c, d, e, f):\n"
        "    return a + b + c + d + e + f\n"
        "\n"
        "def too_many_branches(value):\n"
        f"{branches}"
        "    return value\n"
        "\n"
        "def too_complex(value):\n"
        "    if value > 0:\n"
        "        if value > 1:\n"
        "            if value > 2:\n"
        "                if value > 3:\n"
        "                    if value > 4:\n"
        "                        if value > 5:\n"
        "                            if value > 6:\n"
        "                                if value > 7:\n"
        "                                    if value > 8:\n"
        "                                        if value > 9:\n"
        "                                            if value > 10:\n"
        "                                                return \"far\"\n"
        "    return \"near\"\n"
    )


def test_a_function_over_each_limit_is_reported():
    with tempfile.TemporaryDirectory() as base:
        path = Path(base) / "over_limits.py"
        path.write_text(_over_each_limit(), encoding="utf-8")
        code, output = _ratchet_check(path)
        check("the gate fails", code != 0, f"exit {code}: {output}")
        for rule in ("C901", "PLR0912", "PLR0913", "PLR0915"):
            check(f"it names {rule}", rule in output, output)


def test_a_suppression_that_suppresses_nothing_is_reported():
    with tempfile.TemporaryDirectory() as base:
        path = Path(base) / "stale_noqa.py"
        path.write_text(
            "def within_the_limits(one, two):  # noqa: C901\n"
            "    if one:\n"
            "        return two\n"
            "    return one\n", encoding="utf-8")
        code, output = _ratchet_check(path)
        check("the gate fails", code != 0, f"exit {code}: {output}")
        check("it names the unused suppression", "RUF100" in output, output)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_function_over_each_limit_is_reported",
    "test_a_suppression_that_suppresses_nothing_is_reported",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
