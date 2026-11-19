"""How one structure's heavy atoms correspond to another's.

Four strategies, one interface: identity for two frames of one job or one
CREST ensemble, CREST's `original.atomorder` for a product against its input, a
heavy-atom graph match, and a time-limited maximum common substructure when
the graphs differ. The caller never needs to know which ran: the returned
method says so, and the result carries the unmapped atoms on each side.

Only heavy atoms are mapped. A proton is counted per mapped heavy atom by the
diff reader, never mapped one to one.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from itertools import permutations, product

from rdkit import Chem
from rdkit.Chem import rdFMCS, rdMolAlign

from ..core.geometry import bonds
from .molecule import supplied_bond_mol
from .structure import MCS_TIME_LIMIT_S


@dataclass(frozen=True)
class MappingResult:
    """What one mapping found: target atom -> reference atom for heavy atoms,
    the strategy's name, the heavy atoms left unpaired on each side, whether
    a symmetry tie was settled by RMSD, and whether the MCS timed out."""

    mapping: dict[int, int]
    method: str
    target_unmapped: list[int]
    ref_unmapped: list[int]
    ambiguous: bool = False
    timed_out: bool = False


def _heavy(atoms: list) -> list[int]:
    return [index for index, atom in enumerate(atoms) if atom[0] != "H"]


def _heavy_mol(atoms: list, bond_list: list[tuple[int, int]], heavy: list[int]):
    """The heavy-atom subgraph with geometry, built through the package's one
    bond rule so a match asks about exactly the graph chemchi reads."""
    position = {atom: index for index, atom in enumerate(heavy)}
    kept = [(i, j) for i, j in bond_list if i in position and j in position]
    return supplied_bond_mol(
        [atoms[index][0] for index in heavy],
        [(position[i], position[j]) for i, j in kept],
        [(atoms[index][1], atoms[index][2], atoms[index][3]) for index in heavy])


def _result(mapping: dict[int, int], method: str,
            sides: tuple[list[int], list[int]], *, ambiguous: bool = False,
            timed_out: bool = False) -> MappingResult:
    target_heavy, ref_heavy = sides
    used = set(mapping.values())
    return MappingResult(
        mapping=dict(sorted(mapping.items())), method=method,
        target_unmapped=[index for index in target_heavy if index not in mapping],
        ref_unmapped=[index for index in ref_heavy if index not in used],
        ambiguous=ambiguous, timed_out=timed_out)


def _rmsd(target_mol, ref_mol, mapping: dict[int, int]) -> float:
    """The RMSD after a proper alignment over `mapping`, on a copy so the
    caller's coordinates do not move."""
    pairs = [(target, reference) for target, reference in mapping.items()]
    if not pairs:
        return float("inf")
    copy = Chem.Mol(target_mol)
    try:
        return float(rdMolAlign.AlignMol(copy, ref_mol, atomMap=pairs))
    except (ValueError, RuntimeError):
        return float("inf")


def _graph(target_mol, ref_mol, target_heavy: list[int],
           ref_heavy: list[int]) -> MappingResult | None:
    """The graph isomorphisms of `ref` and `target`, or None when they are not
    isomorphic. Equal heavy-atom and bond counts are required, so a substructure
    of the target never reads as the graph match; a pair that formed or broke a
    bond goes to the MCS route. Several embeddings are a symmetry tie: the
    lowest RMSD after alignment settles it and the result is marked ambiguous."""
    if (target_mol.GetNumAtoms() != ref_mol.GetNumAtoms()
            or target_mol.GetNumBonds() != ref_mol.GetNumBonds()):
        return None
    matches = [tuple(int(atom) for atom in match)
               for match in target_mol.GetSubstructMatches(ref_mol, uniquify=False)]
    if not matches:
        return None
    mappings = [{target: reference for reference, target in enumerate(match)}
                for match in matches]
    if len(mappings) == 1:
        chosen = mappings[0]
        return _result({target_heavy[target]: ref_heavy[reference]
                        for target, reference in chosen.items()},
                       "graph", (target_heavy, ref_heavy))
    scored = sorted(((_rmsd(target_mol, ref_mol, mapping), number, mapping)
                     for number, mapping in enumerate(mappings)))
    chosen = scored[0][2]
    return _result({target_heavy[target]: ref_heavy[reference]
                    for target, reference in chosen.items()},
                   "graph", (target_heavy, ref_heavy), ambiguous=True)


def _graph_facts(mol) -> tuple[dict[int, set[int]], dict[tuple[int, int], str]]:
    adjacency: dict[int, set[int]] = {index: set() for index in range(mol.GetNumAtoms())}
    orders: dict[tuple[int, int], str] = {}
    for bond in mol.GetBonds():
        one, other = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        adjacency[one].add(other)
        adjacency[other].add(one)
        order = "aromatic" if bond.GetIsAromatic() else str(bond.GetBondType())
        orders[tuple(sorted((one, other)))] = order
    return adjacency, orders


def _element_choices(target_mol, ref_mol):
    """The target atoms of each element and the permutations of the reference
    atoms they may take, or None when the elements differ or the search would
    be too large."""
    target_symbols = [atom.GetSymbol() for atom in target_mol.GetAtoms()]
    ref_symbols = [atom.GetSymbol() for atom in ref_mol.GetAtoms()]
    if sorted(target_symbols) != sorted(ref_symbols):
        return None
    groups: dict[str, tuple[list[int], list[int]]] = {}
    for index, symbol in enumerate(target_symbols):
        groups.setdefault(symbol, ([], []))[0].append(index)
    for index, symbol in enumerate(ref_symbols):
        groups.setdefault(symbol, ([], []))[1].append(index)
    choices = []
    total = 1
    for _symbol, (left, right) in sorted(groups.items()):
        options = list(permutations(right))
        choices.append((left, options))
        total *= len(options)
        if total > 50000:
            return None
    return choices


def _kept_bonds(mapping: dict[int, int], target_adj: dict, target_orders: dict,
                ref_adj: dict, ref_orders: dict) -> tuple[int, int]:
    """How many bonds a mapping keeps on both sides, and how many of those
    involve a multiple bond (so the diff can show the order that changed)."""
    common = multiple = 0
    for atom, neighbours in target_adj.items():
        for other in neighbours:
            if other <= atom:
                continue
            pair = tuple(sorted((mapping[atom], mapping[other])))
            if pair in ref_adj[mapping[atom]]:
                common += 1
                if (target_orders.get(tuple(sorted((atom, other)))) != "SINGLE"
                        or ref_orders.get(pair) != "SINGLE"):
                    multiple += 1
    return common, multiple


def _complete_mapping(target_mol, ref_mol, target_heavy: list[int],
                      ref_heavy: list[int]) -> tuple[dict[int, int], bool] | None:
    """The element-consistent bijection of two equal heavy-atom sets that keeps
    the most bonds, and among those maps a multiple bond. A tie between equally
    good bijections is a symmetry tie: the lowest RMSD after alignment settles
    it and the result says so. It is what reports the edge that changed in a
    pair whose graphs differ but whose atoms line up, and it is bounded so a
    large symmetric molecule falls back to the MCS partial map."""
    choices = _element_choices(target_mol, ref_mol)
    if choices is None:
        return None
    target_adj, target_orders = _graph_facts(target_mol)
    ref_adj, ref_orders = _graph_facts(ref_mol)
    best_key = None
    tied: list[dict[int, int]] = []
    for combination in product(*(options for _left, options in choices)):
        mapping: dict[int, int] = {}
        for (left, _options), option in zip(choices, combination):
            mapping.update(zip(left, option))
        key = _kept_bonds(mapping, target_adj, target_orders,
                          ref_adj, ref_orders)
        if best_key is None or key > best_key:
            best_key, tied = key, [mapping]
        elif key == best_key:
            tied.append(mapping)
    if best_key is None:
        return None
    if len(tied) == 1:
        chosen, ambiguous = tied[0], False
    else:
        scored = sorted((_rmsd(target_mol, ref_mol, mapping),
                         sorted(mapping.items()), mapping) for mapping in tied)
        chosen, ambiguous = scored[0][2], True
    return ({target_heavy[target]: ref_heavy[reference]
             for target, reference in chosen.items()}, ambiguous)

def _mcs(target_mol, ref_mol, target_heavy: list[int], ref_heavy: list[int],
         limit: float) -> MappingResult:
    """A maximum common substructure with `limit` seconds; the best partial
    map is returned even when the search ran out of time."""
    started = time.monotonic()
    # RDKit's MCS timeout is whole seconds; the caller's limit is a wall-clock
    # budget, so a search that takes longer than it is reported as timed out
    # even when RDKit's own (at most one second) timer did not stop it.
    seconds = max(1, int(-(-limit // 1)))
    found = rdFMCS.FindMCS(
        [target_mol, ref_mol], timeout=seconds,
        atomCompare=rdFMCS.AtomCompare.CompareElements,
        bondCompare=rdFMCS.BondCompare.CompareAny)
    timed_out = time.monotonic() - started >= limit
    pattern = found.queryMol
    if pattern is None and found.smartsString:
        pattern = Chem.MolFromSmarts(found.smartsString)
    mapping: dict[int, int] = {}
    if pattern is not None:
        with_target = target_mol.GetSubstructMatch(pattern)
        with_ref = ref_mol.GetSubstructMatch(pattern)
        if with_target and with_ref:
            mapping = {target_heavy[target]: ref_heavy[reference]
                       for target, reference in zip(with_target, with_ref)}
    return _result(mapping, "mcs", (target_heavy, ref_heavy), timed_out=timed_out)


def map_structures(target_atoms: list, ref_atoms: list, *,
                   identity: bool = False,
                   crest_order: dict[int, int] | None = None,
                   limit: float = MCS_TIME_LIMIT_S) -> MappingResult:
    """The heavy-atom map from `target_atoms` to `ref_atoms`.

    `identity` says the two are frames of one job or CREST ensemble, where the
    numbering is kept by construction. `crest_order` is the heavy-atom map
    CREST's `original.atomorder` gives, oriented target -> reference. Otherwise
    the heavy graphs are matched, and a pair that does not match falls back to
    the MCS search bounded by `limit` seconds."""
    target_heavy, ref_heavy = _heavy(target_atoms), _heavy(ref_atoms)
    target_bonds, ref_bonds = bonds(target_atoms), bonds(ref_atoms)
    if identity and len(target_heavy) == len(ref_heavy):
        mapping = {target: reference for target, reference in
                   zip(target_heavy, ref_heavy)
                   if target_atoms[target][0] == ref_atoms[reference][0]}
        if len(mapping) == len(target_heavy):
            return _result(mapping, "identity", (target_heavy, ref_heavy))
    if crest_order is not None:
        heavy_target = set(target_heavy)
        heavy_ref = set(ref_heavy)
        heavy_map = {target: reference for target, reference in crest_order.items()
                     if target in heavy_target and reference in heavy_ref}
        return _result(heavy_map, "crest-atomorder", (target_heavy, ref_heavy))
    target_mol = _heavy_mol(target_atoms, target_bonds, target_heavy)
    ref_mol = _heavy_mol(ref_atoms, ref_bonds, ref_heavy)
    found = _graph(target_mol, ref_mol, target_heavy, ref_heavy)
    if found is not None:
        return found
    complete = (_complete_mapping(target_mol, ref_mol, target_heavy, ref_heavy)
                if len(target_heavy) == len(ref_heavy) else None)
    if complete is not None:
        mapping, ambiguous = complete
        return _result(mapping, "mcs", (target_heavy, ref_heavy),
                       ambiguous=ambiguous)
    return _mcs(target_mol, ref_mol, target_heavy, ref_heavy, limit)
