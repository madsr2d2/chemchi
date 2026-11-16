"""Check an extras value against this project's declared optional dependencies.

    python3 tools/check_extras.py tui,procs,dev

CI validates the value it will install before pip runs, so a misspelled extra
fails at the value rather than in pip's warning text. Names are compared by
packaging's rules: lowercase, and every run of `-`, `_` and `.` becomes one
`-`. A component that is empty, that is not a bare name (a shell
metacharacter, a space, `[`, `]`, `=`, `<`, `>`, `;`, a quote or `$`), or that
is not declared exits 1 and names the component. Nothing else is printed.

Standard library only, and it is a development tool: nothing imports it.
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

# A packaging extra name: alphanumeric at both ends, `-`, `_` and `.` inside.
BARE_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?\Z")


def normalise(name: str) -> str:
    """A name by packaging's rules: lowercase, separator runs collapsed."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def declared(path: Path) -> set[str]:
    """The extras `[project.optional-dependencies]` declares, normalised."""
    with open(path, "rb") as handle:
        project = tomllib.load(handle)
    extras = project.get("project", {}).get("optional-dependencies", {})
    return {normalise(name) for name in extras}


def problems(value: str, extras: set[str]) -> list[str]:
    """One line per component `value` gets wrong, naming it."""
    found = []
    for piece in value.split(","):
        name = piece.strip()
        if not name:
            found.append("an empty extra name between commas")
        elif BARE_NAME.fullmatch(name) is None:
            found.append(f"{name!r} is not a bare extra name")
        elif normalise(name) not in extras:
            found.append(f"{name!r} is not a declared extra "
                         f"(declared: {', '.join(sorted(extras))})")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("extras", help="the comma-separated value a CI job installs")
    parser.add_argument("--pyproject", default="pyproject.toml",
                        help="the project file to read (default: pyproject.toml)")
    args = parser.parse_args(argv)
    path = Path(args.pyproject)
    try:
        extras = declared(path)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"check_extras: {path}: {exc}", file=sys.stderr)
        return 2
    wrong = problems(args.extras, extras)
    for line in wrong:
        print(f"check_extras: {line}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
