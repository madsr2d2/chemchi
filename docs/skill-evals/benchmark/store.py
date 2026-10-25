"""The benchmark's outcome store: one JSON line per scored run.

A run is keyed by its reactant-pair key, its reacting pair and its tree, so a
benchmark that is interrupted resumes: a run already in the store is printed
with its stored verdict instead of being scored again. A run cut short by
SIGTERM is never written, because a line is written only as a run finishes.
"""
from __future__ import annotations

import json
from pathlib import Path


def key(pair_key: str, reacting_pair, tree) -> tuple:
    pair = tuple(reacting_pair) if reacting_pair else None
    return (pair_key, pair, str(Path(tree)))


def read(path) -> list:
    """Every stored line, in file order. A missing file is an empty store."""
    try:
        text = Path(path).read_text()
    except OSError:
        return []
    lines = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            lines.append(json.loads(line))
        except ValueError:
            continue
    return lines


def find(lines: list, pair_key: str, reacting_pair, tree, entry: str | None = None):
    """The stored result for one run (and, when two entries share a run, for
    one entry of it), or None."""
    wanted = key(pair_key, reacting_pair, tree)
    for line in reversed(lines):
        if key(line.get("pair_key", ""), line.get("reacting_pair"), line.get("tree", "")) == wanted:
            if entry is None or line.get("entry") == entry:
                return line
    return None


def append(path, result: dict, tree) -> None:
    """Write one finished run's result as it lands."""
    line = {**result, "tree": str(Path(tree))}
    path = Path(path)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")
