"""The issue-reference check: it names an issue or an ADR reference in a comment
and in a docstring, and leaves program data and other text alone.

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
                '"""What this module owns.\n\n'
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
        check("program data passes", "allowed.py" not in output, output)


# The ADR citation grammar: (text, flagged). Assembled from parts so this
# file's own source holds no citation outside the planted strings below.
_ADR = "AD" + "R"
_ADR_FORMS = [
    (f"({_ADR}-0024)", True),
    (f"({_ADR} 0024)", True),
    (f"{_ADR}0024", True),
    (f"{_ADR}s 0024 and 0025", True),
    (f"{_ADR} 0012 and 0013", True),
    (f"the {_ADR} says so", False),
    (f"{_ADR.lower()} 0024", False),
    ("#0024", None),
]


def test_an_adr_citation_is_named_in_a_comment_and_in_a_docstring():
    with tempfile.TemporaryDirectory() as base:
        files = {"__init__.py": ""}
        for index, (text, _flagged) in enumerate(_ADR_FORMS):
            files[f"comment{index}.py"] = f"# the reason, {text}\nVALUE = 1\n"
            files[f"docstring{index}.py"] = f'"""The reason, {text}.\n"""\n'
            files[f"data{index}.py"] = f'DATA = "{text}"\n'
        root = _issue_package(base, files)
        code, output = _run_issue_check(root)
        check("the check fails", code == 1, f"exit {code}: {output}")
        for index, (text, flagged) in enumerate(_ADR_FORMS):
            for kind in ("comment", "docstring"):
                name = f"{kind}{index}.py"
                named = any(line.startswith(f"{root}/{name}:")
                            for line in output.splitlines())
                if flagged is None:
                    check(f"{text!r} is an issue reference, named in a {kind}",
                          named, output)
                else:
                    check(f"{text!r} {'is' if flagged else 'is not'} named in a {kind}",
                          named == flagged, output)
            check(f"{text!r} in a program's own string is not named",
                  f"data{index}.py" not in output, output)


def test_a_citation_deep_in_a_docstring_is_named_on_its_own_line():
    citation = "AD" "R 0024"
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, {
            "__init__.py": "",
            "mod.py": f'"""The module.\n\nMore words.\nThe reason, {citation}.\n"""\n'})
        code, output = _run_issue_check(root)
        check("the check fails", code == 1, f"exit {code}: {output}")
        check("it names line 4, where the citation is, with that line's text",
              f"{root}/mod.py:4: The reason, {citation}." in output, output)


def test_the_clean_line_names_issues_and_adrs():
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, {"__init__.py": "", "clean.py": "VALUE = 1\n"})
        code, output = _run_issue_check(root)
        check("a clean package exits 0", code == 0, f"exit {code}: {output}")
        check("its line says issue or ADR references and counts the files",
              output.strip() == "0 issue or ADR references in comments and "
                                f"docstrings of 2 files under {root}", output)


def test_issue_references_pass_on_this_checkout():
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "issue_references.py")],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    check("the checkout's comments and docstrings are clean",
          done.returncode == 0, f"exit {done.returncode}: {done.stdout}{done.stderr}")
    check("it says so in one line",
          done.stdout.startswith("0 issue or ADR references in comments and "
                                 "docstrings of "), done.stdout)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_reference_in_a_comment_and_one_in_a_docstring_are_named",
    "test_an_adr_citation_is_named_in_a_comment_and_in_a_docstring",
    "test_a_citation_deep_in_a_docstring_is_named_on_its_own_line",
    "test_the_clean_line_names_issues_and_adrs",
    "test_issue_references_pass_on_this_checkout",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
