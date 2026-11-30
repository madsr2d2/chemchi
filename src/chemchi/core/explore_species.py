"""The exploration's species comparison: a reaction between two
graphs, the species a set reaches, and sameness across Candidates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable

from . import geometry
from . import graph as cgr
from .geometry import read_xyz

from .candidates import Candidates, as_candidates
from .explore_records import (Saddle, as_saddle, kept_sets, partner_offsets,
                              read_answers, read_passes, saddle_members)

def _saddle_end(tree, record, side: str):
    """One IRC end of a saddle: its elements, bond graph and species."""
    record = as_saddle(record)
    ends = record.ends or {}
    name = ends.get(side)
    if not name:
        return None
    try:
        atoms = read_xyz(Path(tree) / f"{name}.xyz")
    except (OSError, ValueError):
        return None
    if not atoms:
        return None
    elements = [atom[0] for atom in atoms]
    pairs = geometry.bonds(atoms)
    return {"elements": elements, "bonds": pairs,
            "species": species_of(elements, pairs)}

def lone_h(species: Species | None) -> bool:
    if species is None:
        return False
    return any(len(labels) == 1 and labels[0] == "H"
               for labels, _bonds in species.molecules)

def record_reaction(tree: Path | str, record: Saddle | dict):
    rc, pc = _saddle_end(tree, record, "rc"), _saddle_end(tree, record, "pc")
    if rc is None or pc is None:
        return None, rc, pc
    return reaction_between(rc["elements"], rc["bonds"], pc["bonds"]), rc, pc

def matches_answering_candidate(tree: Path | str, document: Candidates | dict,  # noqa: PLR0913
                                record: Saddle | dict | None,
                                 reaction: dict | None,
                                 answers: dict | None = None,
                                 members: set | None = None) -> bool:
    """Whether a reaction is the set of any Candidate whose guess is this
    saddle: a hit reads every Candidate the merge gave the saddle, not any
    Candidate in the document."""
    document = as_candidates(document)
    if reaction is None:
        return False
    record = as_saddle(record)
    if record is None:
        return False
    if members is None:
        kept = kept_sets(document)
        members = saddle_members(document, [record],
                                 answers or read_answers(tree, kept),
                                 read_passes(tree, kept)).get(
            record.scan) or set()
    for rank in members:
        candidate = next((candidate for candidate in document.candidates
                          if candidate.get("rank") == rank), None)
        if candidate is None:
            continue
        graph = candidate_graph(document, candidate)
        if graph_mapping(graph, reaction["graph"]) is not None:
            return True
        if (reaction.get("reverse") is not None
                and graph_mapping(graph, reaction["reverse"]) is not None):
            return True
    return False

def reverse_reaction(reaction: dict) -> dict:
    """The same reaction read from the other end: its reverse graph, and
    formed and broken swapped."""
    return {"graph": reaction["reverse"], "reverse": reaction["graph"],
            "changes": {"formed": reaction["changes"]["broken"],
                        "broken": reaction["changes"]["formed"]},
            "elements": reaction["elements"]}

# --------------------------------------------------------------------------
# What the chain found
# --------------------------------------------------------------------------
def reaction_between(rc_elements: list, rc_bonds: list | set,
                     pc_bonds: list | set):
    """A reaction read from two end geometries: the condensed graph, its
    reverse and the changed bonds as element pairs. None when the two ends
    do not hold the same atoms."""
    from . import graph as cgr

    if rc_elements is None or rc_bonds is None or pc_bonds is None:
        return None
    old = {tuple(sorted(pair)) for pair in rc_bonds}
    new = {tuple(sorted(pair)) for pair in pc_bonds}
    indices = ({atom for pair in old for atom in pair}
               | {atom for pair in new for atom in pair})
    if indices - set(range(len(rc_elements))):
        return None
    tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
    pairs = lambda items: sorted((rc_elements[i], rc_elements[j])
                                 for i, j in items)
    return {"graph": tree,
            # The same step read the other way, so a Candidate's condensed
            # graph matches whichever way its TS's IRC ran.
            "reverse": cgr.cgr(rc_elements, pc_bonds, rc_bonds),
            "changes": {"formed": pairs(new - old), "broken": pairs(old - new)},
            "bonds": {"formed": sorted(new - old), "broken": sorted(old - new)},
            "elements": rc_elements}

def _species_graph(labels, bonds) -> "cgr.Graph":
    return cgr.graph(list(labels), [(one, other, "") for one, other in bonds])

def _molecule_signature(labels, bonds) -> tuple:
    """A cheap fingerprint before graph isomorphism: the elements, each
    atom's degree and the bond count. Two molecules whose fingerprints differ
    are different; equal ones are not necessarily alike."""
    degree = {index: 0 for index in range(len(labels))}
    for one, other in bonds:
        degree[one] = degree.get(one, 0) + 1
        degree[other] = degree.get(other, 0) + 1
    colours = cgr.colours(list(labels), [(one, other, "") for one, other in bonds])
    return (tuple(sorted(labels)), tuple(sorted(degree.values())), len(bonds),
            tuple(sorted(colours)))

class Species:
    """A species at an IRC end: the multiset of molecules it holds, each
    molecule its connected bond graph with atoms unmapped."""

    __slots__ = ("molecules",)

    def __init__(self, molecules: Iterable):
        self.molecules = tuple(
            (tuple(labels), tuple(sorted(tuple(sorted(pair)) for pair in bonds)))
            for labels, bonds in molecules)

def _same_molecule(one, other) -> bool:
    if _molecule_signature(*one) != _molecule_signature(*other):
        return False
    return cgr.mapping(_species_graph(*one), _species_graph(*other)) is not None

def _match_molecules(ones, others) -> bool:
    if not ones:
        return True
    head = ones[0]
    for position, other in enumerate(others):
        if _same_molecule(head, other) \
                and _match_molecules(ones[1:], others[:position] + others[position + 1:]):
            return True
    return False

def same_species(one: Species, other: Species,
                 notes: list | None = None) -> bool:
    """Whether two species are the same multiset of molecules, by graph
    isomorphism. A comparison whose fingerprints agree but whose graphs do
    not is noted, so a mapping limit is never silently a "different"."""
    if len(one.molecules) != len(other.molecules):
        return False
    if sorted(_molecule_signature(*molecule) for molecule in one.molecules) \
            != sorted(_molecule_signature(*molecule) for molecule in other.molecules):
        return False
    if _match_molecules(list(one.molecules), list(other.molecules)):
        return True
    if notes is not None:
        notes.append("a species comparison reached the graph's mapping limit "
                     "and read the two as different")
    return False

def component_atoms(elements: list | tuple, bonds: Iterable) -> list[list[int]]:
    """The sorted atom indices of each connected component of a bond graph,
    in order of each component's lowest atom."""
    neighbours: dict = {index: set() for index in range(len(elements))}
    for one, other in bonds:
        neighbours[one].add(other)
        neighbours[other].add(one)
    seen, groups = set(), []
    for start in range(len(elements)):
        if start in seen:
            continue
        stack, component = [start], []
        seen.add(start)
        while stack:
            atom = stack.pop()
            component.append(atom)
            for other in neighbours[atom]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        groups.append(sorted(component))
    return groups

def component_molecule(elements: list | tuple, bonds: Iterable,
                       component: list[int]) -> tuple:
    """The molecule `(labels, bonds)` one component is, renumbered from 0."""
    place = {atom: position for position, atom in enumerate(component)}
    labels = [elements[atom] for atom in component]
    found = sorted((place[one], place[other]) for one, other in bonds
                   if one in place and other in place)
    return tuple(labels), tuple(found)

def _components(elements, bonds) -> list:
    """The molecule each connected component of a bond graph is."""
    return [component_molecule(elements, bonds, component)
            for component in component_atoms(elements, bonds)]

def species_of(elements: list, bonds: list | set) -> Species | None:
    """The species a geometry and its bond graph hold, or None when either
    cannot be read."""
    if elements is None or bonds is None:
        return None
    return Species(_components(elements, bonds))


def _refine_component_colours(adj: list[tuple[int, ...]],
                              initial: list) -> list[int]:
    """WL-1 colour refinement on one connected component starting from
    `initial` vertex colours."""
    refined: list = list(initial)
    while True:
        signatures = [
            (refined[i], tuple(sorted(refined[j] for j in adj[i])))
            for i in range(len(adj))]
        classes = {sig: idx for idx, sig in enumerate(sorted(set(signatures)))}
        next_refined = [classes[sig] for sig in signatures]
        if next_refined == refined:
            return next_refined
        refined = next_refined


def _ordered_form(labels: tuple[str, ...], adj: list[tuple[int, ...]],
                  order: list[int]) -> tuple:
    """Canonical `(labels, edges)` tuple for a concrete vertex permutation."""
    place = {vertex: index for index, vertex in enumerate(order)}
    edges = sorted((min(place[u], place[v]), max(place[u], place[v]))
                   for u in range(len(labels)) for v in adj[u] if u < v)
    return tuple(labels[v] for v in order), tuple(edges)


def _twin_representatives(elems: tuple[str, ...], adj: list[tuple[int, ...]],
                          members: list[int]) -> list[int]:
    """Keep one representative per structural twin `(element, neighbours)` so
    symmetric degree-1 leaves (e.g. methyl H atoms) do not branch."""
    representatives: list[int] = []
    seen_twins: set[tuple] = set()
    for vertex in members:
        twin = (elems[vertex], adj[vertex])
        if twin not in seen_twins:
            seen_twins.add(twin)
            representatives.append(vertex)
    return representatives


def _colour_groups(colours: list[int]) -> dict[int, list[int]]:
    groups: dict[int, list[int]] = {}
    for index, colour in enumerate(colours):
        groups.setdefault(colour, []).append(index)
    return groups


def _canonical_search(elems: tuple[str, ...], adj: list[tuple[int, ...]],
                      colours: list[int], budget: list[int]) -> tuple:
    count = len(elems)
    groups = _colour_groups(colours)
    if len(groups) == count:
        order = [groups[colour][0] for colour in sorted(groups)]
        return _ordered_form(elems, adj, order)
    if budget[0] <= 0:
        order = sorted(range(count), key=lambda i: (colours[i], i))
        return _ordered_form(elems, adj, order)
    chosen = min((c for c, members in groups.items() if len(members) > 1),
                 key=lambda c: (len(groups[c]), c))
    best: tuple | None = None
    for idx, vertex in enumerate(_twin_representatives(elems, adj, groups[chosen])):
        if idx > 0:
            budget[0] -= 1
        split = [c * 2 + (0 if i == vertex else 1) for i, c in enumerate(colours)]
        candidate = _canonical_search(
            elems, adj, _refine_component_colours(adj, split), budget)
        if best is None or candidate < best:
            best = candidate
    assert best is not None
    return best


def canonical_molecule_key(labels: tuple[str, ...] | list[str],
                           bonds: tuple[tuple[int, int], ...] | list) -> tuple:
    """Deterministic canonical `(labels, edges)` representation of one
    connected molecular bond graph, invariant to atom numbering."""
    elems = tuple(str(label) for label in labels)
    neighbours: list[set[int]] = [set() for _ in range(len(elems))]
    for one, other in bonds:
        if one != other:
            neighbours[one].add(other)
            neighbours[other].add(one)
    adj = [tuple(sorted(items)) for items in neighbours]
    initial = _refine_component_colours(adj, list(elems))
    return _canonical_search(elems, adj, initial, [256])


def species_id(species: Species, charge: int | None,
               mult: int | None) -> str:
    """Stable cross-folder identifier for a species keyed by its canonical
    connectivity graph (one bond rule) plus `(charge, mult)`."""
    components = sorted(canonical_molecule_key(labels, bond_pairs)
                        for labels, bond_pairs in species.molecules)
    payload = json.dumps(
        {"charge": charge, "mult": mult, "components": components},
        separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"sp_{digest[:16]}"


def species_id_of_atoms(atoms: list, charge: int | None,
                        mult: int | None) -> str | None:
    """The species id of a geometry, its bonds by the one bond rule, or None
    for a geometry that holds no species."""
    if not atoms:
        return None
    sp = species_of([atom[0] for atom in atoms], geometry.bonds(atoms))
    return species_id(sp, charge, mult) if sp is not None else None


def reactant_species(document: Candidates | dict) -> Species:
    """The reactants' species from the partners' own `elements` and `bonds`,
    as `candidate_graph` reads them."""
    document = as_candidates(document)
    molecules = []
    for partner in document.partners:
        molecules.append((tuple(partner["elements"]),
                          tuple(sorted(tuple(sorted(pair))
                                       for pair in partner["bonds"]))))
    return Species(molecules)

def graph_mapping(one: cgr.Graph, other: cgr.Graph):
    from . import graph as cgr

    return cgr.mapping(one, other)

def candidate_graph(document: Candidates | dict, candidate: dict):
    """A Candidate's own condensed graph of reaction, in the partners' one
    numbering, to compare with an observed reaction's."""
    document = as_candidates(document)
    from . import graph as cgr

    offsets = partner_offsets(document)
    elements, before = [], set()
    for partner in document.partners:
        offset = offsets[partner["label"]]
        elements.extend(partner["elements"])
        before |= {tuple(sorted((offset + one, offset + two)))
                   for one, two in partner["bonds"]}
    after = set(before)
    for change in candidate["changes"]:
        pair = tuple(sorted(offsets[label] + index
                            for label, index in change["atoms"]))
        (after.add if change["kind"] == "formed" else after.discard)(pair)
    return cgr.cgr(elements, sorted(before), sorted(after))
