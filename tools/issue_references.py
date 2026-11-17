"""Fail when a comment or docstring under a package names an issue or an ADR.

    python tools/issue_references.py [PACKAGE]

Every comment token and every docstring is read with the tokenizer, so a `#`
followed by digits inside a program's own string is not a reference and is
not flagged. A reference to an issue (`#123`, `#123, gate 4`) or to an ADR
(the word ADR, an optional `s`, an optional space or hyphen and four digits;
a list is flagged by its first number) is not allowed, because the
reason a line gives must be the present one and neither the tracker nor a
decision record is where it lives.

Exit 0 when the tree is clean, 1 naming every reference found, 2 when the
package is not a directory. Standard library only; nothing imports it.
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
    """(line, text) of every issue or ADR reference in a file's comments and
    docstrings."""
    text = path.read_text(encoding="utf-8")
    spans = docstrings(text)
    found = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        span = (token.start[0], token.start[1], token.end[0], token.end[1])
        if token.type == tokenize.COMMENT or (
                token.type == tokenize.STRING and span in spans):
            match = REFERENCE.search(token.string)
            if match:
                before = token.string[:match.start()]
                line = token.start[0] + before.count("\n")
                start = before.rfind("\n") + 1
                end = token.string.find("\n", match.end())
                text = token.string[start:end if end >= 0 else None]
                found.append((line, text.strip()[:120]))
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
        print(f"{found} issue or ADR reference(s) in comments and docstrings under {root}",
              file=sys.stderr)
        return 1
    print(f"0 issue or ADR references in comments and docstrings of {len(files)} files under {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
