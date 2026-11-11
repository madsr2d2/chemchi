"""The issue-reference check: it names a reference in a comment and one in a
docstring, passes an ADR reference, and leaves program data alone.

    python tests/test_issue_references.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import CHECKOUT, FAILURES, check, child_environment, run_script


def _issue_package(base, files):
    root = Path(base) / "planted"
    root.mkdir()
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _run_issue_check(root):
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "issue_references.py"),
         str(root)],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    return done.returncode, done.stdout + done.stderr


def test_a_reference_in_a_comment_and_one_in_a_docstring_are_named():
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, {
            "__init__.py": "",
            "commented.py": "# the old rule, see #123\nVALUE = 1\n",
            "documented.py": (
                '"""What this module owns.\n\n'
                'The reason is #456, from the review.\n"""\n'
            ),
            "allowed.py": (
                '"""What this module owns (ADR-0024).\n\n'
                'Program data stays out of the check.\n"""\n'
                'DATA = "#123"\n'
            ),
        })
        code, output = _run_issue_check(root)
        check("the check fails", code != 0, f"exit {code}: {output}")
        check("it names the comment's reference", "#123" in output
              and "commented.py" in output, output)
        check("it names the docstring's reference", "#456" in output
              and "documented.py" in output, output)
        check("an ADR reference passes",
              "allowed.py" not in output, output)


def test_issue_references_pass_on_this_checkout():
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "issue_references.py")],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    check("the checkout's comments and docstrings are clean",
          done.returncode == 0, f"exit {done.returncode}: {done.stdout}{done.stderr}")
    check("it says so in one line", "0 issue references" in done.stdout,
          done.stdout)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_reference_in_a_comment_and_one_in_a_docstring_are_named",
    "test_issue_references_pass_on_this_checkout",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
