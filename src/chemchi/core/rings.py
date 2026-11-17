"""The six-membered rings of a geometry's bond graph, and the chairs among them.

After a relaxation the question is not only whether a bond broke but whether a
six-ring's chair reading moved. `six_rings` finds the rings, `is_chair` reads
one ring's six torsions, and `shape_changes` names the rings whose reading
changed between two geometries (D11). The graph is `geometry.bonds()`, the one
bond rule the pane, edits and `connectivity` share.

The chair reading is a binary heuristic: all six ring torsions above 30
degrees in magnitude, with consecutive torsions of opposite sign -- the
up-down-up-down alternation a cyclohexane chair has. It is not standard
puckering classification or molecular identity. A ring whose reading stays
the same may still have changed shape: chair inversion keeps the reading, and
a non-chair-to-non-chair change can be silent. `shape_changes` keeps only a
ring whose six bonds all exist in both geometries: broken ring edges are
reported as bond changes by `connectivity`, not as this warning.
"""
from __future__ import annotations

from .geometry import dihedral_degrees, bonds

RING_SIZE = 6
# D11: under this magnitude a torsion is not a chair's climb, and a sign that
# close to zero is not the alternation either.
CHAIR_MIN_TORSION = 30.0


def six_rings(atoms: list) -> list[tuple[int, ...]]:
    """Every simple six-atom cycle of `bonds(atoms)`, each exactly once.

    A ring is a tuple in ring order, starting at its smallest atom and
    continuing toward the smaller of that atom's two ring neighbours; the
    list is sorted. Each cycle is walked from its smallest atom, every other
    atom being above that start, and the walk's two directions are folded
    into the one the neighbour rule names.
    """
    neighbours: list[list[int]] = [[] for _ in atoms]
    for i, j in bonds(atoms):
        neighbours[i].append(j)
        neighbours[j].append(i)
    found = set()
    for start in range(len(atoms)):
        paths: list[tuple[int, ...]] = [(start,)]
        while paths:
            path = paths.pop()
            if len(path) == RING_SIZE:
                if start in neighbours[path[-1]]:
                    found.add(_canonical(path))
                continue
            paths.extend(path + (n,) for n in neighbours[path[-1]]
                         if n > start and n not in path)
    return sorted(found)


def _canonical(path: tuple[int, ...]) -> tuple[int, ...]:
    """`path` (its smallest atom first) folded to the one direction: toward
    the smaller of that atom's two ring neighbours, the walk's first or last
    atom."""
    if path[1] < path[-1]:
        return path
    return (path[0],) + tuple(reversed(path[1:]))


def is_chair(atoms: list, ring: tuple) -> bool:
    """D11: `ring`'s six torsions `ring[k], ring[k+1], ring[k+2], ring[k+3]`
    (indices modulo six), each above `CHAIR_MIN_TORSION` in magnitude and
    every consecutive pair of opposite sign."""
    torsions = []
    for k in range(RING_SIZE):
        i, j, l, m = (ring[(k + step) % RING_SIZE] for step in range(4))
        torsions.append(dihedral_degrees(
            atoms[i][1:], atoms[j][1:], atoms[l][1:], atoms[m][1:]))
    if any(abs(torsion) <= CHAIR_MIN_TORSION for torsion in torsions):
        return False
    return all(torsions[k] * torsions[(k + 1) % RING_SIZE] < 0
               for k in range(RING_SIZE))


def shape_changes(before: list, after: list) -> list[tuple[tuple, bool, bool]]:
    """`(ring, was_a_chair, is_a_chair)` for every six-ring of `before` that is
    still a cycle in `after`'s bond graph and whose chair reading differs. A
    ring a bond broke is not here -- `connectivity` reports that as a broken
    bond. The rings come from `six_rings`, so the list is sorted."""
    after_edges = {frozenset(pair) for pair in bonds(after)}
    changes = []
    for ring in six_rings(before):
        if not all(frozenset((ring[k], ring[(k + 1) % RING_SIZE])) in after_edges
                   for k in range(RING_SIZE)):
            continue
        was, is_now = is_chair(before, ring), is_chair(after, ring)
        if was != is_now:
            changes.append((ring, was, is_now))
    return changes
