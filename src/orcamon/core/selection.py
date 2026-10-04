"""What a group of atoms IS, and the walks over the bond graph that build one.

A group is an unordered set of ORCA's 0-based atom numbers, any size, next to
the 1-4 ordered picks that measuring and editing keep (D1). The graph every
walk uses is `geometry.bonds()` (D2), so what a pane draws as bonded is
exactly what the walks cross. A range `a:b` is ORCA's own, inclusive, and read
backwards when written that way (`3:1` is 1, 2, 3).

Everything here returns a NEW `frozenset`; a walk never mutates the set it
starts from, so a caller can keep its group while it tries one. Errors a
person causes are `SelectionError`, a ValueError, naming the atoms and
distance involved; the CLI turns one into a `UsageError`.
"""
from __future__ import annotations

import math
import re

from .geometry import _check_in_range
from .orca_input import _atom_token, _atoms_of


class SelectionError(ValueError):
    """A group that cannot be built: a token that is not an atom or a range,
    an atom the geometry does not have, or a bond that has no two sides."""


def parse_ranges(text: str, n: int) -> frozenset[int]:
    """The atoms `text` names, checked against a geometry of `n` atoms.

    `text` is ORCA's syntax: 0-based numbers and inclusive `a:b` ranges,
    separated by whitespace or commas, with one optional surrounding pair of
    braces (`{0:3 5}` and `0:3,5` are the same set). An atom outside the
    geometry propagates `_check_in_range`'s ValueError; a word that is
    neither an atom nor a range, and an empty spec, are `SelectionError`."""
    text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    tokens = [token for token in re.split(r"[\s,]+", text) if token]
    if not tokens:
        raise SelectionError("no atoms given")
    atoms = _atoms_of(tokens)
    if atoms is None:
        # `_atoms_of` says one token is bad; `_atom_token` finds which to name.
        bad = next(token for token in tokens if _atom_token(token) is None)
        raise SelectionError(f"not an atom number or range: {bad!r}")
    _check_in_range(atoms, n)
    return frozenset(atoms)


def format_ranges(atoms, sep: str = " ") -> str:
    """The atoms written back as ORCA ranges: sorted and unique, every run of
    two or more consecutive numbers as `a:b`, a lone number as itself, joined
    by `sep`, and `""` for none."""
    numbers = sorted(set(atoms))
    parts = []
    i = 0
    while i < len(numbers):
        j = i
        while j + 1 < len(numbers) and numbers[j + 1] == numbers[j] + 1:
            j += 1
        parts.append(f"{numbers[i]}:{numbers[j]}" if j > i else str(numbers[i]))
        i = j + 1
    return sep.join(parts)


def orca_ranges(atoms) -> str:
    """`format_ranges` in the braces an ORCA input writes: `{0:3 5}`."""
    return "{" + format_ranges(atoms) + "}"


def cli_ranges(atoms) -> str:
    """`format_ranges` with commas, the form a command line can take."""
    return format_ranges(atoms, ",")


def adjacency(n: int, pairs, cut=()) -> list[list[int]]:
    """The bond graph of a geometry of `n` atoms: for each atom, its
    neighbours ascending. Every pair of `cut`, given in either order, is left
    out, so a walk never crosses one of those bonds (D10)."""
    removed = {frozenset(pair) for pair in cut}
    neighbours: list[list[int]] = [[] for _ in range(n)]
    for i, j in pairs:
        if frozenset((i, j)) in removed:
            continue
        neighbours[i].append(j)
        neighbours[j].append(i)
    return [sorted(row) for row in neighbours]


def molecule(adj: list[list[int]], sel) -> frozenset[int]:
    """Every atom reachable from `sel` through any path -- the molecule(s) the
    selection sits in. An iterative stack, so a 2000-atom chain is fine."""
    seen = set(sel)
    stack = list(seen)
    while stack:
        for neighbour in adj[stack.pop()]:
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    return frozenset(seen)


def grow(adj: list[list[int]], sel, steps: int = 1) -> frozenset[int]:
    """`sel` grown `steps` times, each step adding every neighbour of the
    current set: `steps=1` adds one bond shell, `steps=2` two."""
    result = frozenset(sel)
    for _ in range(steps):
        result = result | {n for atom in result for n in adj[atom]}
    return result


def shrink(adj: list[list[int]], sel, steps: int = 1) -> frozenset[int]:
    """`sel` shrunk `steps` times, each step keeping only the atoms whose
    every neighbour is still in the set: the outer layer comes off."""
    result = frozenset(sel)
    for _ in range(steps):
        result = frozenset(atom for atom in result if all(n in result for n in adj[atom]))
    return result


def side(atoms: list, adj: list[list[int]], i: int, j: int) -> frozenset[int]:
    """`j`'s side of the bond i-j: the atoms reachable from `j` with the bond
    removed, so `i` is never in the result. A pair that is not bonded is
    refused with its distance; a bond in a ring is refused because removing it
    still reaches `i`, so there is no side to take."""
    if j not in adj[i]:
        distance = math.dist(atoms[i][1:], atoms[j][1:])
        raise SelectionError(f"atoms {i} and {j} are not bonded: {distance:.2f} Å apart")
    seen = {j}
    stack = [j]
    while stack:
        atom = stack.pop()
        for neighbour in adj[atom]:
            if {atom, neighbour} == {i, j}:
                continue
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    if i in seen:
        raise SelectionError(f"the bond {i}-{j} is in a ring")
    return frozenset(seen)


def within(atoms: list, sel, radius: float) -> frozenset[int]:
    """`sel` plus every atom at most `radius` angstrom from a selected atom."""
    found = set(sel)
    for i, atom in enumerate(atoms):
        if i not in found and any(math.dist(atom[1:], atoms[j][1:]) <= radius for j in sel):
            found.add(i)
    return frozenset(found)


def within_molecules(atoms: list, adj: list[list[int]], sel, radius: float) -> frozenset[int]:
    """Every whole molecule that has an atom within `radius` of `sel`."""
    return molecule(adj, within(atoms, sel, radius))


def hydrogens(atoms: list, adj: list[list[int]], sel) -> frozenset[int]:
    """`sel` plus every hydrogen bonded to a selected atom."""
    found = set(sel)
    for atom in sel:
        for neighbour in adj[atom]:
            if atoms[neighbour][0] == "H":
                found.add(neighbour)
    return frozenset(found)


def invert(n: int, sel) -> frozenset[int]:
    """Every atom 0..n-1 that is not in `sel`."""
    return frozenset(i for i in range(n) if i not in sel)
