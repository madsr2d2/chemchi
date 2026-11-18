"""The issue-reference check: it names an issue or a plan code in a comment and
in a docstring, passes an ADR citation, and leaves program data and other text
alone.

    python tests/test_issue_references.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.plancodes import (
    EXCLUDED_STEMS, GATED_PREFIXES, UNKNOWN_PREFIXES, prefix_form, rows,
)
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


# The ADR citation forms: (text, named). Assembled from parts so this file's own
# source holds no citation outside the planted strings below. A citation of an
# ADR is allowed in a comment and in a docstring; an issue number is not.
_ADR = "AD" + "R"
_ADR_FORMS = [
    (f"({_ADR}-0024)", False),
    (f"({_ADR} 0024)", False),
    (f"{_ADR}0024", False),
    (f"{_ADR}s 0024 and 0025", False),
    (f"{_ADR} 0012 and 0013", False),
    (f"the {_ADR} says so", False),
    (f"{_ADR.lower()} 0024", False),
    ("#0024", True),
]


def test_an_adr_citation_passes_in_a_comment_and_in_a_docstring():
    with tempfile.TemporaryDirectory() as base:
        files = {"__init__.py": ""}
        for index, (text, _named) in enumerate(_ADR_FORMS):
            files[f"comment{index}.py"] = f"# the reason, {text}\nVALUE = 1\n"
            files[f"docstring{index}.py"] = f'"""The reason, {text}.\n"""\n'
            files[f"data{index}.py"] = f'DATA = "{text}"\n'
        root = _issue_package(base, files)
        code, output = _run_issue_check(root)
        check("the check fails, for the issue number alone", code == 1,
              f"exit {code}: {output}")
        for index, (text, named) in enumerate(_ADR_FORMS):
            for kind in ("comment", "docstring"):
                name = f"{kind}{index}.py"
                found = any(line.startswith(f"{root}/{name}:")
                            for line in output.splitlines())
                check(f"{text!r} {'is' if named else 'is not'} named in a {kind}",
                      found == named, output)
            check(f"{text!r} in a program's own string is not named",
                  f"data{index}.py" not in output, output)
        only_adr = {"__init__.py": ""}
        for index, (text, named) in enumerate(_ADR_FORMS):
            if not named:
                only_adr[f"comment{index}.py"] = f"# the reason, {text}\n"
                only_adr[f"docstring{index}.py"] = f'"""The reason, {text}.\n"""\n'
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, only_adr)
        code, output = _run_issue_check(root)
        check("a package holding every ADR form and no issue number exits 0",
              code == 0, f"exit {code}: {output}")


def _named_files(root, output):
    """The planted files `output` names, by file name."""
    return sorted({line.split(":", 1)[0].rsplit("/", 1)[-1]
                   for line in output.splitlines()
                   if line.startswith(f"{root}/")})


def test_a_plan_code_is_named_in_a_comment_and_in_a_docstring():
    yes, no = rows(True), rows(False)
    # A group wrapped over two lines is read whole by the public-tier scan; the
    # tool reads one comment token at a time, so only the one-line rows apply.
    yes = [text for text in yes if "\n" not in text.replace("\\n", "")]
    with tempfile.TemporaryDirectory() as base:
        files = {"__init__.py": ""}
        for index, text in enumerate(yes):
            files[f"yes_comment{index}.py"] = f"# the reason, {text}\nVALUE = 1\n"
            files[f"yes_docstring{index}.py"] = f'"""The reason.\n\n{text}\n"""\n'
            files[f"yes_data{index}.py"] = f"DATA = {text!r}\n"
        root = _issue_package(base, files)
        code, output = _run_issue_check(root)
        check("a package holding every flagged row fails", code == 1,
              f"exit {code}: {output}")
        named = _named_files(root, output)
        want = sorted(f"yes_{kind}{index}.py" for index in range(len(yes))
                      for kind in ("comment", "docstring"))
        check("it names exactly the comment and docstring of every flagged row, "
              "and no program string", named == want,
              f"missing {sorted(set(want) - set(named))}, "
              f"extra {sorted(set(named) - set(want))}")
        check("its last line counts the references and says plan-code",
              output.strip().splitlines()[-1]
              == f"{2 * len(yes)} issue or plan-code reference(s) in "
                 f"comments and docstrings under {root}", output)

    with tempfile.TemporaryDirectory() as base:
        files = {"__init__.py": ""}
        for index, text in enumerate(no):
            files[f"no_comment{index}.py"] = f"# the reason, {text}\nVALUE = 1\n"
            files[f"no_docstring{index}.py"] = f'"""The reason.\n\n{text}\n"""\n'
        root = _issue_package(base, files)
        code, output = _run_issue_check(root)
        check("a package holding only the passing rows exits 0, chemistry text "
              "and bare prose included", code == 0, f"exit {code}: {output}")


def test_the_plan_code_prefix_set_is_the_gated_one():
    with tempfile.TemporaryDirectory() as base:
        files = {"__init__.py": ""}
        for index, prefix in enumerate(GATED_PREFIXES):
            files[f"gated{index}.py"] = f"# the reason {prefix_form(prefix)}\n"
        for index, prefix in enumerate(EXCLUDED_STEMS + UNKNOWN_PREFIXES):
            files[f"other{index}.py"] = f"# the reason {prefix_form(prefix)}\n"
        root = _issue_package(base, files)
        code, output = _run_issue_check(root)
        named = _named_files(root, output)
        check("the check fails", code == 1, f"exit {code}: {output}")
        check("all 36 gated prefixes are flagged, and nothing else",
              len(GATED_PREFIXES) == 36
              and named == sorted(f"gated{index}.py"
                                  for index in range(len(GATED_PREFIXES))),
              f"{named}")
        check("the 7 formula stems and other letters are not",
              len(EXCLUDED_STEMS) == 7 and not any(name.startswith("other")
                                                    for name in named), f"{named}")


def test_a_reference_deep_in_a_docstring_is_named_on_its_own_line():
    reference = "#" "456"
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, {
            "__init__.py": "",
            "mod.py": f'"""The module.\n\nMore words.\nThe reason, {reference}.\n"""\n'})
        code, output = _run_issue_check(root)
        check("the check fails", code == 1, f"exit {code}: {output}")
        check("it names line 4, where the reference is, with that line's text",
              f"{root}/mod.py:4: The reason, {reference}." in output, output)


def test_the_clean_line_names_issues_and_plan_codes():
    with tempfile.TemporaryDirectory() as base:
        root = _issue_package(base, {"__init__.py": "", "clean.py": "VALUE = 1\n"})
        code, output = _run_issue_check(root)
        check("a clean package exits 0", code == 0, f"exit {code}: {output}")
        check("its line says issue or plan-code references and counts the files",
              output.strip() == "0 issue or plan-code references in "
                                f"comments and docstrings of 2 files under {root}",
              output)


def test_issue_references_pass_on_this_checkout():
    done = subprocess.run(
        [sys.executable, str(Path(CHECKOUT) / "tools" / "issue_references.py")],
        cwd=str(CHECKOUT), env=child_environment(CHECKOUT), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    check("the checkout's comments and docstrings are clean",
          done.returncode == 0, f"exit {done.returncode}: {done.stdout}{done.stderr}")
    check("it says so in one line",
          done.stdout.startswith("0 issue or plan-code references in "
                                 "comments and docstrings of "), done.stdout)


BLACK_BOX_TESTS = []

TESTS = [
    "test_a_reference_in_a_comment_and_one_in_a_docstring_are_named",
    "test_an_adr_citation_passes_in_a_comment_and_in_a_docstring",
    "test_a_plan_code_is_named_in_a_comment_and_in_a_docstring",
    "test_the_plan_code_prefix_set_is_the_gated_one",
    "test_a_reference_deep_in_a_docstring_is_named_on_its_own_line",
    "test_the_clean_line_names_issues_and_plan_codes",
    "test_issue_references_pass_on_this_checkout",
]

SLOW_TESTS = []


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
