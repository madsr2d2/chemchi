"""Command-line tokens and the small integer files of the xtb and CREST log
readers.

Both programs echo their command line into their log, and both fall back to a
`.CHRG`/`.UHF` file for a charge or multiplicity their output does not name
(D7). The two readers split the command line and read the file the same way,
so the rules live here once."""
from __future__ import annotations

import re
import shlex
from pathlib import Path

# `.CHRG` and `.UHF` hold one integer each; no more than that is promised
# about their format (D7).
_INTEGER_RE = re.compile(r"-?\d+")


def tokens(command: str) -> list[str]:
    """A command line as argv. Falls back to plain whitespace splitting when
    shlex refuses it: a program echoes what it was called with, and a quote
    the caller left unbalanced is no reason to lose the whole line."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def file_int(path: Path) -> int | None:
    """The first integer in `path`, or None when the file is missing,
    unreadable or holds no number. `.CHRG`/`.UHF` are a last resort (D7),
    so a failure to read one is not an error."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    match = _INTEGER_RE.search(text)
    return int(match.group(0)) if match else None
