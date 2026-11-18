"""Fail when a comment or docstring under a package names an issue, an ADR or a
plan code.

    python tools/issue_references.py [PACKAGE]

Every comment token and every docstring is read with the tokenizer, so a `#`
followed by digits inside a program's own string is not a reference and is
not flagged. A reference to an issue (`#123`, `#123, gate 4`), to an ADR
(the word ADR, an optional `s`, an optional space or hyphen and four digits;
a list is flagged by its first number) or to a plan decision by its code (a
two-letter or one-letter prefix and one or two digits, such as the D and
digits of a decision list) is not allowed, because the reason a line gives
must be the present one and neither the tracker, a decision record nor a
retired plan is where it lives.

A plan code is flagged in four shapes and no other: a whole item of a
parenthesised group (the code, or a run of codes joined by a dash, slash,
ampersand, comma or the word and, followed by a comma, a semicolon, a colon
or the closing parenthesis), a leading label (the code, then a colon, after
the start of a line, a `#`, a quote or a backslash-n), a possessive (the code
then an apostrophe and s), and a section sign directly before a code. A code
is never preceded by a letter, a digit, an underscore, or one of `.#/$[-`
(except after a backslash-n), and never followed by a letter, a digit or an
underscore, so chemistry text such as a dispersion keyword, a formula or an
atom label passes. Prose that only mentions a code passes too: telling it from
chemistry would need meaning. The prefixes are `PLAN_PREFIXES`; the stems of
formulas that look like codes are left out on purpose.

Exit 0 when the tree is clean, 1 naming every reference found, 2 when the
package is not a directory. Standard library only; the public-tier test in
`tests/test_docs.py` loads `plan_code_lines` from here, so both gates read one
grammar.
"""
from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import tokenize
from pathlib import Path

# `#` and two or more digits: an issue number. `ADR`, an optional `s`, an
# optional space or hyphen and four digits: an ADR citation. A list of numbers
# is flagged by its first.
REFERENCE = re.compile(r"#\d{2,}|\bADRs?[- ]?[0-9]{4}")

# The prefixes of the plan codes. CO, CS, CF, BF, PB, AR and SP are left out:
# each is the stem of a chemical formula or a hybridisation label.
PLAN_PREFIXES = (
    "D", "RV", "XC", "WF", "PX", "UX", "AG", "GS", "AF", "BD", "RF", "DE",
    "UP", "PF", "ST", "FF", "BL", "LY", "RX", "DC", "FX", "RR", "MO", "PA",
    "DL", "FS", "NM", "HP", "DF", "UW", "CA", "MF", "LL", "RW", "SG", "PP",
)
_BODY = r"(?:" + "|".join(PLAN_PREFIXES) + r")[0-9]{1,2}(?![A-Za-z0-9_])"
# The first code of a unit is not preceded by a letter, a digit or one of
# `_.#/$[-`, unless the two characters before it are a backslash and `n`.
_FIRST = r"(?:(?<![A-Za-z0-9_.#/$\[-])|(?<=\\n))" + _BODY
_UNIT = r"(?:" + _FIRST + r"(?:\s*(?:[-\u2013/&,]|\band\b)\s*" + _BODY + r")*)"
PLAN_CODE_SHAPES = (
    # a whole item of a parenthesised group; an earlier item may hold one
    # nested pair of parentheses, as a call does
    re.compile(r"\(\s*(?:(?:[^()]|\([^()]*\))*[,;:]\s*)?" + _UNIT
               + r"\s*(?=[,;:)])"),
    # a leading label
    re.compile(r"(?:^|[#\"']|\\n)[ \t]*" + _UNIT + r"\s*:", re.MULTILINE),
    # a possessive
    re.compile(_UNIT + r"['\u2019]s"),
    # a section sign, then a code
    re.compile(r"\u00a7\s?" + _FIRST),
)


def plan_code_lines(text: str) -> list[int]:
    """The 0-based offset in `text` of every plan-code citation, ascending,
    one per line."""
    starts = sorted(m.start() for shape in PLAN_CODE_SHAPES
                    for m in shape.finditer(text))
    found: list[int] = []
    seen: set[int] = set()
    for start in starts:
        line = text.count("\n", 0, start)
        if line not in seen:
            seen.add(line)
            found.append(start)
    return found


def docstrings(text: str) -> set[tuple[int, int, int, int]]:
    """The span of every module, class and function docstring."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                value = body[0].value
                found.add((value.lineno, value.col_offset,
                           value.end_lineno, value.end_col_offset))
    return found


def references(path: Path) -> list[tuple[int, str]]:
    """(line, text) of every issue, ADR or plan-code reference in a file's
    comments and docstrings, one per line."""
    text = path.read_text(encoding="utf-8")
    spans = docstrings(text)
    found = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        span = (token.start[0], token.start[1], token.end[0], token.end[1])
        if token.type == tokenize.COMMENT or (
                token.type == tokenize.STRING and span in spans):
            string = token.string
            starts = [m.start() for m in REFERENCE.finditer(string)]
            starts += plan_code_lines(string)
            lines = string.split("\n")
            seen = set()
            for start in sorted(starts):
                index = string.count("\n", 0, start)
                if index not in seen:
                    seen.add(index)
                    found.append((token.start[0] + index,
                                  lines[index].strip()[:120]))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", nargs="?", default="src/chemchi",
                        help="the package to check (default: src/chemchi)")
    args = parser.parse_args(argv)
    root = Path(args.package)
    if not root.is_dir():
        print(f"issue references: {root} is not a directory", file=sys.stderr)
        return 2
    files = sorted(root.rglob("*.py"))
    found = 0
    for path in files:
        for line, text in references(path):
            print(f"{path}:{line}: {text}")
            found += 1
    if found:
        print(f"{found} issue, ADR or plan-code reference(s) in comments and docstrings under {root}",
              file=sys.stderr)
        return 1
    print(f"0 issue, ADR or plan-code references in comments and docstrings of {len(files)} files under {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
