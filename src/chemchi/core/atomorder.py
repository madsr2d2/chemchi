"""CREST's `original.atomorder`: the order a run's output keeps its input in.

CREST 3.0.2 writes a header line, `<atom was at> <atom is now>`, then one
line per INPUT atom -- it records how the input was sorted. Both columns are
1-based positions in the input's own list, so the file of a deprotonation has
a line for the dropped atom too. The reader returns a 0-based input -> output
map, one entry per input atom, with `None` for an input atom the product no
longer holds. Because CREST keeps the heavy atoms first in sorted order, an
entry whose position is past the product's atoms is always a dropped hydrogen
and never a heavy atom.

A line that is not two integers, a position outside the input, the same
position named twice, or a file whose line count is not the input's atom count
is refused with the line number and its text; the caller falls back to the
graph match with a warning.
"""
from __future__ import annotations

from pathlib import Path

HEADER = "<atom was at>"


class AtomOrderError(ValueError):
    """A CREST atom-order file that cannot be read."""


def read(path: Path | str, input_count: int,
         output_count: int | None = None) -> list[int | None]:
    """The 0-based input -> output map the file names, of length
    `input_count`; `None` for an input atom the output does not hold.

    `output_count` is the product's atom count: a line naming a position past
    it is the proton a deprotonation dropped, and maps to `None`. A missing
    file raises `OSError`, which the caller turns into a warning."""
    path = Path(path)
    text = path.read_text(errors="replace")
    mapping: list[int | None] = [None] * input_count
    seen: dict[int, int] = {}
    lines = [line for line in text.splitlines()
             if line.strip() and not line.strip().startswith("#")
             and not line.strip().startswith(HEADER)]
    if len(lines) != input_count:
        raise AtomOrderError(f"{path}: {len(lines)} atom lines for "
                             f"{input_count} input atoms")
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if (not stripped or stripped.startswith("#")
                or stripped.startswith(HEADER)):
            continue
        parts = stripped.split()
        try:
            if len(parts) != 2:
                raise ValueError
            was, now = int(parts[0]), int(parts[1])
        except ValueError:
            raise AtomOrderError(f"{path}: line {number}: not '<atom was at> "
                                 f"<atom is now>': {stripped!r}") from None
        if not 1 <= was <= input_count:
            raise AtomOrderError(f"{path}: line {number}: input atom {was} is "
                                 f"outside 1..{input_count}: {stripped!r}")
        if not 1 <= now <= input_count:
            raise AtomOrderError(f"{path}: line {number}: sorted position {now} "
                                 f"is outside 1..{input_count}: {stripped!r}")
        if now in seen:
            raise AtomOrderError(f"{path}: line {number}: sorted position {now} "
                                 f"is already named on line {seen[now]}: {stripped!r}")
        seen[now] = number
        mapping[was - 1] = (now - 1
                            if output_count is None or now <= output_count
                            else None)
    return mapping
