"""The exploration's species comparison: a reaction between two
graphs, the species a set reaches, and sameness across Candidates.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from . import bondset, chain
from . import graph as cgr
from .geometry import read_xyz

from .explore_kept import kept_sets
from .explore_planning import partner_offsets, plan_for, pool_poses
from .bondset import BondSet, as_set
from .candidates import Candidates, as_candidates
from .explore_records import (Saddle, as_saddle, read_answers,
                              read_passes, read_set, saddle_members)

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
    bonds = chain.bond_pairs(atoms)
    return {"elements": elements, "bonds": bonds,
            "species": species_of(elements, bonds)}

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
        kept = kept_sets(document, None, True)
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

def _partner_bonds(document: BondSet | dict) -> list:
    """Every partner's kept bond in the partners' one numbering."""
    document = as_set(document)
    index, _labels = bondset.numbering(document)
    return [tuple(sorted((index[(item["label"], first)],
                          index[(item["label"], second)])))
            for item in document.partners for first, second in item["bonds"]]

def candidate_product(document: BondSet | dict):
    """A Candidate set's planned product as a graph: every partner bond kept
    unless the set breaks it, plus every formed bond."""
    document = as_set(document)
    clusters = cgr
    index, labels = bondset.numbering(document)
    before = set(_partner_bonds(document))
    after = set(before)
    for change in document.changes:
        pair = tuple(sorted(index[tuple(atom)] for atom in change["atoms"]))
        (after.add if change["kind"] == cgr.FORMED else after.discard)(pair)
    return clusters.product(labels, sorted(after))

def pose_reaction(document: BondSet | dict, atoms: list, bonds: dict | None=None):
    """The reaction a docking pose shows against the set's partners, or None
    when its bond graph is the partners' own. The pose's atoms may be in
    either partner's order; the order that differs least is taken, as
    `propose --resolve` reads one."""
    document = as_set(document)
    from .edit import bonded_pairs

    observed = {tuple(sorted(pair)) for pair in
                (bonds if bonds is not None else bonded_pairs(atoms))}
    elements = [atom[0] for atom in atoms]
    best = None
    for order in (document.partners, document.partners[::-1]):
        if [element for item in order for element in item["elements"]] != elements:
            continue
        start, before = 0, set()
        for item in order:
            before |= {tuple(sorted((start + first, start + second)))
                       for first, second in item["bonds"]}
            start += len(item["elements"])
        formed = tuple(sorted(observed - before))
        broken = tuple(sorted(before - observed))
        if not formed and not broken:
            return None
        if best is None or len(formed) + len(broken) < len(best[0]) + len(best[1]):
            best = (formed, broken, order)
    if best is None:
        return None
    formed, broken, order = best
    return {"formed": formed, "broken": broken,
            "product": cgr.product(elements, sorted(observed)),
            "elements": elements, "order": [item["label"] for item in order]}

def _reaction_changes(document: BondSet | dict, found: dict) -> dict:
    """A pose reaction's changed bonds as element pairs."""
    elements = found["elements"]
    return {"formed": sorted((elements[one], elements[other])
                             for one, other in found["formed"]),
            "broken": sorted((elements[one], elements[other])
                             for one, other in found["broken"])}

def docking_answer(plan: chain.Plan, document: BondSet | dict | None = None,
                   poses: list | None = None) -> dict | None:
    """The reaction a Start pool pose already shows that this Candidate's set
    plans, or None: a Candidate whose product matches a reacted pose reads
    `barrierless, product reached` and takes no TS search. `document`
    and `poses` let a render pass what it already read."""
    if plan.tree is None or plan.view is None:
        return None
    if document is None:
        try:
            document = read_set(plan.tree / plan.set_path)
        except (OSError, bondset.SetFileError):
            return None
    product = candidate_product(document)
    if poses is None:
        poses = pool_poses(plan)
    for pose in poses:
        found = pose_reaction(document, pose.atoms)
        if found is not None and cgr.mapping(found["product"], product) is not None:
            return {**found, "pose": pose.index, "changes":
                    _reaction_changes(document, found)}
    return None

def docking_reactions(arm: chain.ArmLike, tree: Path | str,  # noqa: C901
                      document: Candidates | dict,
                      plan: chain.Plan | None = None) -> list:
    """Every reaction the Start pool shows that no Candidate's product
    matches, one entry per distinct reaction however many poses show it.
    Each entry holds the pose numbers and the element pairs formed
    and broken."""
    document = as_candidates(document)
    if plan is None:
        candidates_list = document.candidates
        if not candidates_list:
            return []
        try:
            plan = plan_for(arm, tree, document, candidates_list[0], 1)
        except Exception:  # no pool to read is no reaction
            return []
    if plan.tree is None:
        return []
    document_set = None
    for candidate in document.candidates:
        try:
            document_set = read_set(plan.tree / f"c{candidate['rank']}/set.json")
            break
        except (OSError, bondset.SetFileError):
            continue
    if document_set is None:
        return []
    grouped: list = []
    for pose in pool_poses(plan):
        found = pose_reaction(document_set, pose.atoms)
        if found is None:
            continue
        for entry in grouped:
            if cgr.mapping(entry["reaction"]["product"], found["product"]) is not None:
                entry["poses"].append(pose.index)
                break
        else:
            grouped.append({"reaction": found, "poses": [pose.index],
                            "changes": _reaction_changes(document_set, found)})
    return grouped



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

def _hill_formula(labels) -> str:
    """A molecule's formula in the Hill order: C, H, then the rest by
    element name."""
    counts: dict = {}
    for element in labels:
        counts[element] = counts.get(element, 0) + 1
    order = ([element for element in ("C", "H") if element in counts]
             + sorted(element for element in counts if element not in ("C", "H")))
    return "".join(element + (str(counts[element]) if counts[element] > 1 else "")
                   for element in order)

class Species:
    """A species at an IRC end: the multiset of molecules it holds, each
    molecule its connected bond graph with atoms unmapped."""

    __slots__ = ("molecules",)

    def __init__(self, molecules: Iterable):
        self.molecules = tuple(
            (tuple(labels), tuple(sorted(tuple(sorted(pair)) for pair in bonds)))
            for labels, bonds in molecules)

    @property
    def key(self) -> str:
        """A stable key for a name a caller computes once per species."""
        return " | ".join(
            sorted(f"{_molecule_signature(labels, bonds)}:{_hill_formula(labels)}"
                   for labels, bonds in self.molecules))

    @property
    def formula(self) -> str:
        """The species' formula: its molecules' formulas, joined."""
        return " + ".join(sorted(_hill_formula(labels)
                                 for labels, _bonds in self.molecules))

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
