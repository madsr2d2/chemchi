"""What a group of atoms IS, and the walks over the bond graph that build one.

A group is an unordered set of ORCA's 0-based atom numbers next to the 1-4
ordered picks; every walk crosses `geometry.bonds()`. Ranges, the bonds a
group would cut as a QM or xtb layer, and what it holds are ADR-0046's.
"""
from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass
from typing import Iterable

from .geometry import ATOMIC_NUMBERS, check_in_range
from .orca_input import atom_token, atoms_of


class SelectionError(ValueError):
    """A group that cannot be built: a token that is not an atom or a range,
    an atom the geometry does not have, or a bond that has no two sides."""


# D8: the non-metals of the periodic table (H to Rn). Every other element of
# `geometry.ATOMIC_NUMBERS` is a metal, and an element outside the table is
# neither, so it takes part in no bond.
NON_METALS = frozenset({
    "H", "He", "B", "C", "N", "O", "F", "Ne", "Si", "P", "S", "Cl", "Ar",
    "Ge", "As", "Se", "Br", "Kr", "Sb", "Te", "I", "Xe", "At", "Rn",
})
# D8: a C-C cut at least this long is clean; under it the bond is short (a
# double or aromatic bond), where a link atom would change the chemistry.
CLEAN_CC_MIN = 1.45
# D2: a cut bond is a ring cut only when the smallest ring through it has at
# most this many atoms: a link atom should not split a ring this small, while
# a macrocycle's backbone is fine.
SMALL_RING = 8
# D8: how each cut reason reads in a report.
REASON_TEXT = {
    "hydrogen": "hydrogen",
    "metal": "metal",
    "not_cc": "not C-C",
    "ring": "ring",
    "short": "short C-C",
}


def is_metal(element: str) -> bool:
    """D8: a periodic-table element that is not one of `NON_METALS`. An
    element outside the table is neither metal nor non-metal."""
    return element in ATOMIC_NUMBERS and element not in NON_METALS


def parse_ranges(text: str, n: int) -> frozenset[int]:
    """The atoms `text` names, checked against a geometry of `n` atoms.

    `text` is ORCA's syntax: 0-based numbers and inclusive `a:b` ranges,
    separated by whitespace or commas, with one optional surrounding pair of
    braces (`{0:3 5}` and `0:3,5` are the same set). An atom outside the
    geometry propagates `check_in_range`'s ValueError; a word that is
    neither an atom nor a range, and an empty spec, are `SelectionError`."""
    text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    tokens = [token for token in re.split(r"[\s,]+", text) if token]
    if not tokens:
        raise SelectionError("no atoms given")
    atoms = atoms_of(tokens)
    if atoms is None:
        # `atoms_of` says one token is bad; `atom_token` finds which to name.
        bad = next(token for token in tokens if atom_token(token) is None)
        raise SelectionError(f"not an atom number or range: {bad!r}")
    check_in_range(atoms, n)
    return frozenset(atoms)


def format_ranges(atoms: set | list | tuple | frozenset[int],
                  sep: str = " ") -> str:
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


def orca_ranges(atoms: set | list | tuple | frozenset[int]) -> str:
    """`format_ranges` in the braces an ORCA input writes: `{0:3 5}`."""
    return "{" + format_ranges(atoms) + "}"


def cli_ranges(atoms: set | list | tuple | frozenset[int]) -> str:
    """`format_ranges` with commas, the form a command line can take."""
    return format_ranges(atoms, ",")


def adjacency(n: int, pairs: list,
              cut: list | tuple | None = ()) -> list[list[int]]:
    """The bond graph of a geometry of `n` atoms: for each atom, its
    neighbours ascending. Every pair of `cut`, given in either order, is left
    out, so a walk never crosses one of those bonds (D10)."""
    removed = {frozenset(pair) for pair in cut or ()}
    neighbours: list[list[int]] = [[] for _ in range(n)]
    for i, j in pairs:
        if frozenset((i, j)) in removed:
            continue
        neighbours[i].append(j)
        neighbours[j].append(i)
    return [sorted(row) for row in neighbours]


def molecule(adj: list[list[int]], sel: frozenset[int]) -> frozenset[int]:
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


def grow(adj: list[list[int]], sel: frozenset[int], steps: int = 1) -> frozenset[int]:
    """`sel` grown `steps` times, each step adding every neighbour of the
    current set: `steps=1` adds one bond shell, `steps=2` two."""
    result = frozenset(sel)
    for _ in range(steps):
        result = result | {n for atom in result for n in adj[atom]}
    return result


def shrink(adj: list[list[int]], sel: frozenset[int], steps: int = 1) -> frozenset[int]:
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


def within(atoms: list, sel: frozenset[int], radius: float) -> frozenset[int]:
    """`sel` plus every atom at most `radius` angstrom from a selected atom."""
    found = set(sel)
    for i, atom in enumerate(atoms):
        if i not in found and any(math.dist(atom[1:], atoms[j][1:]) <= radius for j in sel):
            found.add(i)
    return frozenset(found)


def within_molecules(atoms: list, adj: list[list[int]], sel: frozenset[int], radius: float) -> frozenset[int]:
    """Every whole molecule that has an atom within `radius` of `sel`."""
    return molecule(adj, within(atoms, sel, radius))


def hydrogens(atoms: list, adj: list[list[int]], sel: frozenset[int]) -> frozenset[int]:
    """`sel` plus every hydrogen bonded to a selected atom."""
    found = set(sel)
    for atom in sel:
        for neighbour in adj[atom]:
            if atoms[neighbour][0] == "H":
                found.add(neighbour)
    return frozenset(found)


def invert(n: int, sel: frozenset[int]) -> frozenset[int]:
    """Every atom 0..n-1 that is not in `sel`."""
    return frozenset(i for i in range(n) if i not in sel)


def ring_bonds(adj: list[list[int]]) -> set[tuple[int, int]]:
    """Every bond of the graph that is not a bridge, `(min, max)`: the bonds a
    ring closes (D8). Tarjan's search, iterative, so a 2000-atom chain cannot
    hit the recursion limit."""
    n = len(adj)
    order, low = [-1] * n, [0] * n
    bridges, counter = set(), 0
    for root in range(n):
        if order[root] != -1:
            continue
        order[root] = low[root] = counter
        counter += 1
        stack = [(root, -1, iter(adj[root]))]
        while stack:
            v, parent, neighbours = stack[-1]
            advanced = False
            for w in neighbours:
                if w == parent:
                    continue
                if order[w] == -1:
                    order[w] = low[w] = counter
                    counter += 1
                    stack.append((w, v, iter(adj[w])))
                    advanced = True
                    break
                low[v] = min(low[v], order[w])
            if not advanced:
                stack.pop()
                if parent != -1:
                    low[parent] = min(low[parent], low[v])
                    if low[v] > order[parent]:
                        bridges.add((min(parent, v), max(parent, v)))
    every = {(min(a, b), max(a, b)) for a in range(n) for b in adj[a]}
    return every - bridges


def smallest_ring(adj: list[list[int]], atom: int) -> frozenset[int]:  # noqa: C901
    """The smallest ring through `atom`: from each neighbour ascending, the
    breadth-first path back to `atom` with that one bond removed, keeping the
    first strictly smallest cycle found (D8)."""
    best = None
    for b in adj[atom]:
        parent = {b: -1}
        queue = [b]
        while queue:
            v = queue.pop(0)
            if v == atom:
                break
            for w in adj[v]:
                if {v, w} == {b, atom}:
                    continue  # do not walk the bond this search replaces
                if w not in parent:
                    parent[w] = v
                    queue.append(w)
        if atom in parent:
            ring = {atom}
            v = atom
            while v != b:
                v = parent[v]
                ring.add(v)
            if best is None or len(ring) < len(best):
                best = ring
    if best is None:
        raise SelectionError(f"atom {atom} is in no ring")
    return frozenset(best)


def ring_system(adj: list[list[int]], atom: int,
                ring: set | list | None = None) -> frozenset[int]:
    """Every atom reachable from `atom` through ring bonds alone: the fused
    rings `atom` belongs to (D8). `ring` is `ring_bonds(adj)` when not given,
    so a caller that checks many atoms computes it once."""
    ring = ring or ring_bonds(adj)
    ring_neighbours: dict[int, list[int]] = {}
    for i, j in ring:
        ring_neighbours.setdefault(i, []).append(j)
        ring_neighbours.setdefault(j, []).append(i)
    if atom not in ring_neighbours:
        raise SelectionError(f"atom {atom} is in no ring")
    seen = {atom}
    stack = [atom]
    while stack:
        for w in ring_neighbours[stack.pop()]:
            if w not in seen:
                seen.add(w)
                stack.append(w)
    return frozenset(seen)


def small_ring(adj: list[list[int]], i: int, j: int,
               limit: int = SMALL_RING) -> frozenset[int] | None:
    """The atoms of the smallest ring through the bond i–j when it has at
    most `limit` atoms, else None: a breadth-first search from j to i that
    does not use the bond itself."""
    prev: dict[int, int | None] = {j: None}
    queue = deque([(j, 0)])
    while queue:
        v, depth = queue.popleft()
        if depth + 1 >= limit:
            continue
        for w in adj[v]:
            if v == j and w == i:
                continue
            if w in prev:
                continue
            prev[w] = v
            if w == i:
                path = []
                x: int | None = i
                while x is not None:
                    path.append(x)
                    x = prev[x]
                return frozenset(path)
            queue.append((w, depth + 1))
    return None


@dataclass(frozen=True)
class Cut:
    """One bond a group would cut: the selected `inside` atom, the `outside`
    atom it is bonded to, their distance in angstrom, and D8's reasons, in
    D8's order, why the cut is not clean."""

    inside: int
    outside: int
    distance: float
    reasons: tuple[str, ...]

    @property
    def clean(self) -> bool:
        """D8: a clean cut is a C-C bond, not in a ring of at most 8 atoms,
        at least 1.45 Å."""
        return not self.reasons


def cuts(atoms: list, adj: list[list[int]],
         sel: set | frozenset[int]) -> list[Cut]:
    """Every bond the group cuts, from the group's side out: for each selected
    atom ascending, each neighbour outside the group ascending, with the
    unrounded distance and D8's reasons in D8's order."""
    found = []
    for i in sorted(sel):
        for o in adj[i]:
            if o in sel:
                continue
            elements = atoms[i][0], atoms[o][0]
            distance = math.dist(atoms[i][1:], atoms[o][1:])
            reasons = []
            if "H" in elements:
                reasons.append("hydrogen")
            if any(is_metal(element) for element in elements):
                reasons.append("metal")
            if not reasons and elements != ("C", "C"):
                reasons.append("not_cc")
            if small_ring(adj, i, o) is not None:
                reasons.append("ring")
            if elements == ("C", "C") and distance < CLEAN_CC_MIN:
                reasons.append("short")
            found.append(Cut(i, o, distance, tuple(reasons)))
    return found


def clean_cuts(atoms: list, adj: list[list[int]], sel: frozenset[int]) -> frozenset[int]:
    """`sel` grown until every cut bond is clean: each round adds the outside
    atom of every unclean cut, and the smallest ring through a cut unclean
    because of a ring (D8)."""
    result = frozenset(sel)
    while True:
        unclean = [c for c in cuts(atoms, adj, result) if not c.clean]
        if not unclean:
            return result
        grow_by = set()
        for c in unclean:
            grow_by.add(c.outside)
            if "ring" in c.reasons:
                ring = small_ring(adj, c.inside, c.outside)
                if ring is not None:
                    grow_by |= ring
        result |= grow_by


def formula(atoms: list, sel: Iterable[int] | None = None) -> str:
    """The Hill formula of the atoms `sel` picks (every atom when it is
    `None`): C first, then H, then the other elements alphabetically when
    carbon is present; every element alphabetically without it. It counts the
    atoms given, never inferred hydrogens, charge or radicals. A count of one
    is not written, `""` for none. Only `atom[0]`, the symbol, is read, and an
    unknown symbol takes its alphabetical place (ADR 0058)."""
    counts: dict[str, int] = {}
    for i in (range(len(atoms)) if sel is None else sel):
        counts[atoms[i][0]] = counts.get(atoms[i][0], 0) + 1
    if not counts:
        return ""
    if "C" in counts:
        rest = sorted(e for e in counts if e not in ("C", "H"))
        order = ["C"] + (["H"] if "H" in counts else []) + rest
    else:
        order = sorted(counts)
    return "".join(e + (str(counts[e]) if counts[e] > 1 else "") for e in order)


def electrons(atoms: list, sel: set | frozenset[int], caps: int) -> int | None:
    """D9: the neutral atoms' electrons plus one hydrogen cap per cut bond, or
    `None` when an element is not in the periodic table."""
    total = caps
    for i in sel:
        number = ATOMIC_NUMBERS.get(atoms[i][0])
        if number is None:
            return None
        total += number
    return total


def pieces(adj: list[list[int]], sel: frozenset[int]) -> int:
    """How many connected components the selected atoms make in the bond
    graph: 2 for two molecules, 1 for one, 0 for none."""
    remaining = set(sel)
    count = 0
    while remaining:
        count += 1
        stack = [remaining.pop()]
        while stack:
            for neighbour in adj[stack.pop()]:
                if neighbour in remaining:
                    remaining.discard(neighbour)
                    stack.append(neighbour)
    return count
