"""CREST's `original.atomorder`: the order a run's output keeps its input in.

CREST writes one line per atom, `<atom was at> <atom is now>`, both 1-based;
the input it orders is the one it was given (sorted heavy atoms first,
hydrogens last). The reader returns a 0-based input -> output map, one entry
per input atom, with `None` for an input atom absent from the output (a
deprotonation drops one). A line that is not two integers, an index outside
either structure, or the same output atom named twice is refused with the line
number and its text.
"""
from __future__ import annotations

from pathlib import Path


class AtomOrderError(ValueError):
    """A CREST atom-order file that cannot be read."""


def read(path: Path | str, input_count: int, output_count: int) -> list[int | None]:
    """The 0-based input -> output map the file names, of length
    `input_count`; `None` for an input atom the output does not hold. A
    missing file raises `OSError`, which the caller turns into a warning."""
    path = Path(path)
    text = path.read_text(errors="replace")
    mapping: list[int | None] = [None] * input_count
    seen: dict[int, int] = {}
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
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
        if not 1 <= now <= output_count:
            raise AtomOrderError(f"{path}: line {number}: output atom {now} is "
                                 f"outside 1..{output_count}: {stripped!r}")
        if now in seen:
            raise AtomOrderError(f"{path}: line {number}: output atom {now} is "
                                 f"already named on line {seen[now]}: {stripped!r}")
        seen[now] = number
        mapping[was - 1] = now - 1
    return mapping
