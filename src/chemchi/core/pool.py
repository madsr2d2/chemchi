"""The Start pool's rules: the duplicate rule, one scoring function and the
shortlist.

A one-molecule exploration starts every Candidate from a pool of its own
conformers, and `pot propose --resolve` reads docked poses the same way.
This module holds the three rules over plain data and the standard library,
so the CLI and the chain read the pool the same way:

* **The duplicate rule.** Two poses -- or two Aligned ECs -- are one when
  their energies are within `DUPLICATE_KJ` and their sorted heavy-atom
  distances, per element pair, agree within `DUPLICATE_ANGSTROM`. For two
  partners those distances are between the partners; for one molecule they
  are every distance inside it, since there is no partner-to-partner contact.
* **The scoring function.** A pose's score is the sum of the distances of
  every bond the set forms, a bond inside a partner included, with the set
  mapped onto the pose's atoms by the symmetry choice `pot propose --resolve`
  makes: the mapping that puts the forming pairs closest.
* **The shortlist.** The `count` closest distinct poses by that score, ties
  to the lower energy. `count` is the run's starts: 2 by default for two
  partners, 3 for one molecule.

The set document is `bondset`'s: its partners carry the atoms and the bonds
the partner graph is built from, and every change names two partner atoms.

A docking folder's `pool.json`, the pose numbers pinned the first time the
docking is read, is read and written here too (`DockingPool`).
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import bondset, candidates
from .bondset import BondSet
from .candidates import as_candidates
from . import graph as graphs
from .geometry import bonds
from .explore_document import Document, to_json
from .units import EH_TO_KJ_PER_MOL

# A docking folder's `pool.json` and its schema: rows `point, a, b, structure`.
POOL_FILE = "pool.json"
POOL_SCHEMA = 2

# An exploration's docking job: partner A's conformer `a` with partner B's
# conformer `b`, named with the upstream numbers.
PAIR_JOB = re.compile(r"a(\d+)-b(\d+)")


def pair_union(a_points: Iterable[int], b_points: Iterable[int]) -> list:
    """The `(a, b)` conformer pairs a labelled docking makes: `(1, 1)` once,
    each of A's points against B's lowest and each of B's points against A's
    lowest. It is the union of those, never their product."""
    return [(1, 1), *((a, 1) for a in a_points if a != 1),
            *((1, b) for b in b_points if b != 1)]


def pair_label(a: int, b: int | None, structure: int | None) -> str:
    """A pair pose's label, `A<N> · B<M>, structure S`."""
    return f"A{a} · B{b}, structure {structure}"


def pair_name(a: int, b: int) -> str:
    """The folder of the docking of partner A's conformer `a` with partner B's
    conformer `b`: `a<N>-b<M>`."""
    return f"a{a}-b{b}"


DUPLICATE_KJ = 0.4
DUPLICATE_ANGSTROM = 0.15

# How many starts a Candidate's search takes when the run names no `--starts`:
# one molecule's shortlist is 3, two partners' is 2.
DEFAULT_STARTS = 2
SINGLE_STARTS = 3


def starts(document: candidates.Candidates | BondSet | dict,
           asked: int | None = None) -> int:
    """The run's starts: `asked` when given, else the value the document
    stored, else 3 for one molecule and 2 for two partners, never below
    one."""
    stored_document = (as_candidates(document)
                       if isinstance(document, (candidates.Candidates, dict))
                       else None)
    if asked is not None:
        return max(1, int(asked))
    stored = getattr(stored_document, "starts", None)
    if stored is not None:
        return max(1, int(stored))
    partners = getattr(stored_document, "partners", None) or []
    return SINGLE_STARTS if len(partners) == 1 else DEFAULT_STARTS
@dataclass(frozen=True)
class Pose:
    """One pool pose as the rules need it: the number it is read under, its
    atoms in the pose's own order and its Eopt in Eh. An xtb docking's pose
    knows the structure within its job; an exploration's docking pose names
    the upstream conformer of each partner (`a`, `b`), and the standalone
    unlabelled docking's the guest or host conformer (`side`, `guest`), so the
    table and the plan can name it `A7 · B1, structure 3` or `guest N ·
    structure M`."""
    index: int
    atoms: tuple
    energy_eh: float
    guest: int | None = None
    structure: int | None = None
    side: str = "guest"
    a: int | None = None
    b: int | None = None

    @property
    def label(self) -> str:
        if self.a is not None:
            return pair_label(self.a, self.b, self.structure)
        if self.guest is None:
            return f"structure {self.structure}"
        return f"{self.side} {self.guest} · structure {self.structure}"

    @property
    def conformer(self) -> tuple:
        """The docked conformer a pose came from, the identity the shortlist
        spreads over: the pair `(a, b)` of an exploration's docking, else the
        side and its number."""
        if self.a is not None:
            return (self.a, self.b)
        return (self.side, self.guest)


@dataclass(frozen=True)
class Resolved:
    """A set resolved onto one pose: the mapping's score, the pose atom index
    pairs the set's changes name, and the partner-to-partner contacts the
    duplicate rule compares."""
    score: float
    changes: tuple
    contacts: tuple


def _elements(atoms) -> list:
    return [atom[0] for atom in atoms]


def _pose_graph(atoms) -> "graphs.Graph":
    return graphs.graph(_elements(atoms),
                        [(i, j, "") for i, j in bonds(atoms)])


def _internal_contacts(atoms, mapped: list) -> tuple:
    """Every heavy-atom distance inside a mapped one-molecule pose, sorted
    within each element pair. With no second partner there is no
    partner-to-partner contact, so the molecule's own shape is what the
    duplicate rule compares."""
    by_pair: dict = {}
    for position, first in enumerate(mapped):
        if atoms[first][0] == "H":
            continue
        for second in mapped[position + 1:]:
            if atoms[second][0] == "H":
                continue
            key = tuple(sorted((atoms[first][0], atoms[second][0])))
            by_pair.setdefault(key, []).append(
                math.dist(atoms[first][1:], atoms[second][1:]))
    return tuple(sorted((key, tuple(sorted(values))) for key, values in by_pair.items()))


def _contacts(document, atoms, found: list) -> tuple:
    """The heavy-atom distances the duplicate rule compares, sorted within
    each element pair. With two partners they are partner-to-partner
    distances; the mapping says which pose atom is which partner atom, so a
    pose whose atoms came guest-first is read the same. With one molecule
    they are every distance inside it."""
    document = bondset.as_set(document)
    index, _labels = bondset.numbering(document)
    mapped = []
    for item in document.partners:
        mapped.append([found[index[(item["label"], position)]]
                       for position in range(len(item["elements"]))])
    if len(document.partners) == 1:
        return _internal_contacts(atoms, mapped[0])
    by_pair: dict = {}
    for first in range(len(document.partners)):
        for second in range(first + 1, len(document.partners)):
            for i in mapped[first]:
                if atoms[i][0] == "H":
                    continue
                for j in mapped[second]:
                    if atoms[j][0] == "H":
                        continue
                    key = tuple(sorted((atoms[i][0], atoms[j][0])))
                    by_pair.setdefault(key, []).append(
                        math.dist(atoms[i][1:], atoms[j][1:]))
    return tuple(sorted((key, tuple(sorted(values))) for key, values in by_pair.items()))


def resolve(document: BondSet | dict, atoms: list,
            bonds: list | set | None = None) -> Resolved | None:
    """The set mapped onto `atoms` by the symmetry choice `pot propose --resolve`
    makes: the one that puts the set's forming pairs closest, counting a bond
    formed inside a partner as well as one between partners. None when the
    atoms are not the two partners' complex at all.

    A one-molecule document is not ambiguous: its pool is built from its own
    geometry -- its search, its `conf/` ensemble, or a supplied search
    renumbered into its order -- so a pose atom is the document's atom of that
    number. The set is then read on those atoms, never on a symmetry image: on
    a graph that cannot tell two equivalent ester arms or a carbonyl from an
    acetal, the closest image can be another bond altogether.

    `bonds` is the pose's bond graph when the caller already has it; without
    it the edit bond rule reads one from the atoms. Scoring runs here, in
    process: every pose of the pool is mapped without a process per pose."""
    document = bondset.as_set(document)
    observed = (graphs.graph(_elements(atoms), [(i, j, "") for i, j in bonds])
                if bonds is not None else _pose_graph(atoms))
    plan = bondset.partner_graph(document)
    index, _labels = bondset.numbering(document)
    if len(document.partners or []) == 1:
        if not graphs.identity_isomorphism(plan, observed):
            return None
        found_mappings = [list(range(len(plan)))]
    else:
        found_mappings = graphs.mappings(plan, observed)

    def distance(first: int, second: int) -> float:
        return math.dist(atoms[first][1:], atoms[second][1:])

    best = None
    for found in found_mappings:
        chosen = [[found[index[tuple(atom)]] for atom in change["atoms"]]
                  for change in document.changes]
        total = sum(distance(*pair)
                    for pair, change in zip(chosen, document.changes)
                    if change["kind"] == graphs.FORMED)
        key = (total, tuple(found))
        if best is None or key < best[0]:
            best = (key, chosen)
    if best is None:
        return None
    return Resolved(best[0][0], tuple(tuple(pair) for pair in best[1]),
                    _contacts(document, atoms, list(best[0][1])))


def duplicates(one: Resolved, other: Resolved, energy_one: float,
               energy_two: float) -> bool:
    """Whether two mapped poses -- or Aligned ECs -- are one under the pool's
    duplicate rule: energies within 0.4 kJ/mol and their sorted
    partner-to-partner heavy-atom distances, per element pair, within 0.15 Å."""
    if abs(energy_one - energy_two) * EH_TO_KJ_PER_MOL > DUPLICATE_KJ:
        return False
    if [key for key, _values in one.contacts] != [key for key, _values in other.contacts]:
        return False
    for (_key, mine), (_other, theirs) in zip(one.contacts, other.contacts):
        if len(mine) != len(theirs):
            return False
        if any(abs(a - b) > DUPLICATE_ANGSTROM for a, b in zip(mine, theirs)):
            return False
    return True


def shortlist(document: bondset.BondSet | dict, poses: list,
              count: int | None = None) -> list:
    """The `count` closest distinct poses of `poses`: mapped onto the set,
    scored by their forming-distance sums, ties to the lower energy, with a
    pose the duplicate rule makes one of an earlier pose taking no place.
    Poses the set does not map onto are not members of the pool.

    The poses come from different docked conformers while another conformer
    has a pose left: a conformer gives a second pose only after every other
    conformer with a distinct pose has given its first."""
    scored = []
    for order, pose in enumerate(poses):
        found = resolve(document, pose.atoms)
        if found is None:
            continue
        scored.append((found.score, pose.energy_eh, order, pose, found))
    wanted = starts(document, count)
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    distinct: list = []
    for score_value, energy, _order, pose, found in scored:
        if any(duplicates(found, kept[4], energy, kept[1]) for kept in distinct):
            continue
        distinct.append((score_value, energy, _order, pose, found))
    first, again, seen = [], [], set()
    for item in distinct:
        conformer = item[3].conformer
        if conformer in seen:
            again.append(item)
        else:
            seen.add(conformer)
            first.append(item)
    return [pose for _score, _energy, _order, pose, _found in
            [*first, *again][:wanted]]


@dataclass
class DockingPool(Document):
    schema: int
    poses: list


def read_pool(directory: Path) -> DockingPool:
    """A docking folder's pinned pose numbers, or an empty record when it
    holds none or holds one of another schema."""
    try:
        document = json.loads((Path(directory) / POOL_FILE).read_text())
    except (OSError, ValueError):
        return DockingPool(schema=POOL_SCHEMA, poses=[])
    if not isinstance(document, dict) or document.get("schema") != POOL_SCHEMA:
        return DockingPool(schema=POOL_SCHEMA, poses=[])
    return DockingPool(schema=POOL_SCHEMA, poses=document.get("poses") or [])


def write_pool(directory: Path, record: DockingPool) -> None:
    (Path(directory) / POOL_FILE).write_text(
        json.dumps(to_json(record), indent=1) + "\n")
