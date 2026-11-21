"""The exploration's species comparison: a reaction between two
graphs, the species a set reaches, and sameness across Candidates.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from . import geometry
from . import graph as cgr
from .geometry import read_xyz

from .explore_kept import kept_sets
from .explore_planning import partner_offsets
from .candidates import Candidates, as_candidates
from .explore_records import (Saddle, as_saddle, read_answers,
                              read_passes, saddle_members)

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

def _components(elements, bonds) -> list:
    """The molecule each connected component of a bond graph is."""
    neighbours: dict = {index: set() for index in range(len(elements))}
    for one, other in bonds:
        neighbours[one].add(other)
        neighbours[other].add(one)
    seen, molecules = set(), []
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
        place = {atom: position for position, atom in enumerate(sorted(component))}
        labels = [elements[atom] for atom in sorted(component)]
        found = sorted((place[one], place[other]) for one, other in bonds
                       if one in place and other in place)
        molecules.append((tuple(labels), tuple(found)))
    return molecules

def species_of(elements: list, bonds: list | set) -> Species | None:
    """The species a geometry and its bond graph hold, or None when either
    cannot be read."""
    if elements is None or bonds is None:
        return None
    return Species(_components(elements, bonds))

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
