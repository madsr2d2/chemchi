"""Command-line tokens, option values and the small integer files of the xtb
and CREST log readers.

Both programs echo their command line into their log, and both fall back to a
`.CHRG`/`.UHF` file for a charge or multiplicity their output does not name.
The two readers split the command line, read an option's value after
its flag and read the file the same way, so the rules live here once."""
from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from pathlib import Path

# `.CHRG` and `.UHF` hold one integer each; no more than that is promised
# about their format.
_INTEGER_RE = re.compile(r"-?\d+")

# Optimization lines shared by xtb and CREST's `ancopt` output.
OPT_CYCLE_ENERGY_RE = re.compile(r"^\s*\*\s+total energy\s*:\s*(-?\d+\.\d+)\s+Eh\b")
OPT_CONVERGED_RE = re.compile(r"GEOMETRY OPTIMIZATION CONVERGED AFTER\s+\d+\s+ITERATIONS")
OPT_MAXITER_RE = re.compile(r"FAILED TO CONVERGE GEOMETRY OPTIMIZATION")


def duration_seconds(days: str, hours: str, minutes: str, seconds: str) -> float:
    """A `D d, H h, M min, S sec` timing tuple in seconds."""
    return int(days) * 86400 + int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def tokens(command: str) -> list[str]:
    """A command line as argv. Falls back to plain whitespace splitting when
    shlex refuses it: a program echoes what it was called with, and a quote
    the caller left unbalanced is no reason to lose the whole line."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def flag_name(token: str) -> str | None:
    """A flag's name without its leading dashes, lower-cased, or None for a
    token that is not a flag.

    CREST accepts one dash or two for the same option and writes it in any
    case, so its reader looks up this form. xtb does not, and the runner
    spells its flags exactly, so neither normalises anything."""
    return token.lstrip("-").lower() if token.startswith("-") else None


def value_after(tokens: list[str], *flags: str,
                normalised: bool = False) -> str | None:
    """The token right after the first occurrence of one of `flags`, or None
    when no occurrence has a token after it.

    Both programs write each option's value as the next argument. With
    `normalised`, each token is matched by `flag_name` and `flags` are given
    in that form; without it `flags` are matched exactly. A flag with no token
    after it is no value, and the first occurrence with one wins -- a value
    that is not a number is still the first occurrence's, so no later flag is
    searched."""
    for at, token in enumerate(tokens):
        matched = flag_name(token) if normalised else token
        if matched in flags and at + 1 < len(tokens):
            return tokens[at + 1]
    return None


def int_value_after(tokens: list[str], *flags: str,
                    normalised: bool = False) -> int | None:
    """The integer value of the first of `flags`, or None when the flag or a
    parseable number after it is absent. The first occurrence's value decides:
    a malformed one is None and no later occurrence is searched."""
    value = value_after(tokens, *flags, normalised=normalised)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def feed_complete_lines(feed_line: Callable[[str], None], text: str) -> None:
    """Feed every complete line of `text`, in order, through `feed_line`.

    A line is complete when the newline that ends it is there, so a trailing
    partial line is dropped: the writer may still be appending to it
    (`.CHRG`-style files are whole, a log being tailed is not)."""
    for line in text.split("\n")[:-1]:
        feed_line(line)


def file_int(path: Path) -> int | None:
    """The first integer in `path`, or None when the file is missing,
    unreadable or holds no number. `.CHRG`/`.UHF` are a last resort,
    so a failure to read one is not an error."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    match = _INTEGER_RE.search(text)
    return int(match.group(0)) if match else None
