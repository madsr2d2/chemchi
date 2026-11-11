"""The reachability check: it names an unreferenced definition and a pair that
only calls itself, reads its allow-list, and passes on this checkout.

    python tests/test_reachability.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import CHECKOUT, FAILURES, check, child_environment, run_script


def _package(base, files):
    """A package built from `{relative path: text}` under a temporary base."""
    root = Path(base) / "planted"
    root.mkdir()
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _check(root, *arguments):
    """Run the check as a process, the way the lint gate does."""
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "reachability.py"), str(root),
         *arguments],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    return done.returncode, done.stdout + done.stderr


def test_a_planted_unreferenced_function_and_a_self_calling_pair_are_named():
    with tempfile.TemporaryDirectory() as base:
        root = _package(base, {
            "__init__.py": "",
            "__main__.py": "from .live import used\nused()\n",
            "live.py": (
                "def used():\n"
                "    return 1\n"
                "\n"
                "def dead_one():\n"
                "    return 2\n"
                "\n"
                "def dead_pair_a():\n"
                "    return dead_pair_b()\n"
                "\n"
                "def dead_pair_b():\n"
                "    return dead_pair_a()\n"
            ),
        })
        code, output = _check(root)
        check("the check fails", code != 0, f"exit {code}: {output}")
        check("it names the lone unreferenced function", "dead_one" in output, output)
        check("it names the pair that only calls itself",
              "dead_pair_a" in output and "dead_pair_b" in output, output)
        check("it does not name the reached function", "used" not in output, output)


def test_an_allow_list_entry_states_its_reason_and_a_stale_one_fails():
    with tempfile.TemporaryDirectory() as base:
        root = _package(base, {
            "__init__.py": "",
            "__main__.py": "",
            "seen.py": "def looked_up_by_name():\n    return 1\n",
        })
        allow = Path(base) / "allow.txt"
        allow.write_text("planted/seen.py:looked_up_by_name  # getattr in a dispatcher\n",
                         encoding="utf-8")
        code, output = _check(root, "--allow", str(allow))
        check("the listed name passes", code == 0, f"exit {code}: {output}")
        allow.write_text("planted/seen.py:looked_up_by_name\n", encoding="utf-8")
        code, output = _check(root, "--allow", str(allow))
        check("an entry with no reason fails", code != 0, f"exit {code}: {output}")
        allow.write_text("", encoding="utf-8")
        code, output = _check(root, "--allow", str(allow))
        check("an unlisted name fails", code != 0, f"exit {code}: {output}")
        allow.write_text(
            "planted/seen.py:looked_up_by_name  # getattr in a dispatcher\n"
            "planted/seen.py:a_name_that_is_reached  # stale\n", encoding="utf-8")
        (root / "seen.py").write_text(
            "def reached():\n    return 1\n\n"
            "def looked_up_by_name():\n    return reached()\n", encoding="utf-8")
        code, output = _check(root, "--allow", str(allow))
        check("a stale entry fails", code != 0, f"exit {code}: {output}")
        check("it says the entry is stale", "stale allow-list entry" in output, output)


def test_the_check_passes_on_this_checkout():
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "reachability.py")],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    check("the checkout's own package is reachable", done.returncode == 0,
          f"exit {done.returncode}: {done.stdout}{done.stderr}")
    check("it says so in one line", "0 unreachable definitions" in done.stdout,
          done.stdout)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_planted_unreferenced_function_and_a_self_calling_pair_are_named",
    "test_an_allow_list_entry_states_its_reason_and_a_stale_one_fails",
    "test_the_check_passes_on_this_checkout",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
