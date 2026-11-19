"""What `chemchi describe` and the chain's reactivity read take from a molecule:
its reaction sites, their flags and pairs, and its flexibility.

A reaction site is one symmetry class -- the graph orbit the enumeration
already uses -- that holds at least one role. It is named by its lowest atom and
lists every atom of the class, one role entry per role any of them has. A role
comes from one fixed table of general substructure patterns below: strong
nucleophile, weak nucleophile, electrophile, H donor, H acceptor or radical.
The patterns are the table so the skill and the tests can name roles, never
patterns, and a role's environment phrase says what the atom looks like. An
atom with two roles is found once per role; a role found by two patterns keeps
the first pattern's phrase.

Candidate forming pairs come from the same reachability rule as before: within
`PAIR_CUTOFF_A`, at most `PAIR_CAP` per group, each class pair once at its
shortest. A pair whose atoms share a bonded neighbour would close a
three-membered ring: it goes to its own block, unranked, with a kind phrase and
`distance_informative: false`.

The nucleophile split follows the protomer the geometry describes, not the
solution it came from: a **strong** nucleophile can act as drawn (a carbanion,
alkoxide, thiolate, neutral amine, imine or pyridine-type N, phosphine, enol,
enamine, alkene, alkyne, activated aromatic C, thiol or thioether S). A **weak**
nucleophile needs deprotonation or activation first -- a neutral alcohol O or
an ether O -- and a workflow that never changes the protomer cannot use it as a
default candidate.

Flexibility is reported on the molecule with its hydrogens removed: RDKit's
strict rotatable-bond count and every non-aromatic ring of six or more atoms
with at least two sp3 ring atoms. A molecule with neither is rigid, which the
next step uses to skip its conformer search.

RDKit is imported at module level: only `chemchi describe` and the chain's
reactivity read import this module, which keeps RDKit out of the CLI's startup.
"""
from __future__ import annotations

import math

from dataclasses import dataclass
from typing import Callable

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from ..core.graph import graph as labelled_graph, orbits
from ..core.pairs import PAIR_CAP, PAIR_CUTOFF_A

# The order the roles are reported in, and the Fukui index each role ranks by.
ROLE_ORDER = ("strong nucleophile", "weak nucleophile", "electrophile",
              "H donor", "H acceptor", "radical")
ROLE_INDEX = {
    "strong nucleophile": "f_minus",
    "weak nucleophile": "f_minus",
    "electrophile": "f_plus",
    "H donor": "f_minus",
    "H acceptor": "f_minus",
    "radical": "f_zero",
}


@dataclass(frozen=True)
class Pattern:
    """One role's pattern: a SMARTS, the match positions that are the role's
    atoms, or a finder for a ring-level or per-atom rule SMARTS cannot state."""

    role: str
    environment: str
    smarts: str | None = None
    atoms: tuple = (0,)
    finder: Callable | None = None


def _activated_aromatic(mol: Chem.Mol) -> list[int]:
    """The aromatic carbons of a ring of any size bearing OH, OR, NH2, NHR
    or NR2."""
    found = []
    for ring in mol.GetRingInfo().AtomRings():
        if not all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
            continue
        activated = False
        for index in ring:
            for neighbour in mol.GetAtomWithIdx(index).GetNeighbors():
                if neighbour.GetIdx() in ring:
                    continue
                if neighbour.GetSymbol() == "O" and neighbor_has_single_bonds(neighbour):
                    activated = True
                if neighbour.GetSymbol() == "N" and neighbour.GetFormalCharge() <= 0:
                    activated = True
        if activated:
            found += [i for i in ring if mol.GetAtomWithIdx(i).GetSymbol() == "C"]
    return found


def neighbor_has_single_bonds(atom: Chem.Atom) -> bool:
    """Whether `atom` carries no double or triple bond: an O of OH or OR,
    unlike a carbonyl or nitro O."""
    return all(bond.GetBondType() == Chem.BondType.SINGLE for bond in atom.GetBonds())


def _electron_poor_aromatic(mol: Chem.Mol) -> list[int]:  # noqa: C901, PLR0912
    """The aromatic carbons bearing a leaving group in an electron-poor ring:
    a ring of any size bearing NO2, CN or C=O, or containing a ring N that
    withdraws -- a pyridine-type N (two ring neighbours, no H) or a cationic
    one. A pyrrole-type N (N-H, or N bearing a substituent) donates its lone
    pair to the ring and does not make it electron-poor."""
    found = []
    for ring in mol.GetRingInfo().AtomRings():
        if not all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
            continue
        poor = False
        for index in ring:
            atom = mol.GetAtomWithIdx(index)
            if atom.GetSymbol() == "N" and (
                    (atom.GetDegree() == 2 and atom.GetTotalNumHs() == 0)
                    or atom.GetFormalCharge() > 0):
                poor = True
            for neighbour in atom.GetNeighbors():
                if neighbour.GetIdx() in ring:
                    continue
                if neighbour.GetSymbol() == "N" and any(
                        bond.GetBondType() == Chem.BondType.DOUBLE
                        and bond.GetOtherAtom(neighbour).GetSymbol() == "O"
                        for bond in neighbour.GetBonds()):
                    poor = True  # NO2
                if neighbour.GetSymbol() == "C" and any(
                        bond.GetBondType() == Chem.BondType.TRIPLE
                        for bond in neighbour.GetBonds()):
                    poor = True  # CN
                if neighbour.GetSymbol() == "C" and any(
                        bond.GetBondType() == Chem.BondType.DOUBLE
                        and bond.GetOtherAtom(neighbour).GetSymbol() == "O"
                        for bond in neighbour.GetBonds()):
                    poor = True  # C=O
        if not poor:
            continue
        for index in ring:
            atom = mol.GetAtomWithIdx(index)
            if atom.GetSymbol() != "C":
                continue
            for neighbour in atom.GetNeighbors():
                if neighbour.GetIdx() in ring:
                    continue
                if neighbour.GetSymbol() in ("F", "Cl", "Br", "I"):
                    found.append(index)  # a halide
                elif neighbour.GetSymbol() == "O" and any(
                        other.GetSymbol() == "S" for other in neighbour.GetNeighbors()):
                    found.append(index)  # a sulfonate
                elif neighbour.GetSymbol() == "N" and neighbour.GetFormalCharge() > 0 and any(
                        bond.GetBondType() == Chem.BondType.TRIPLE
                        and bond.GetOtherAtom(neighbour).GetSymbol() == "N"
                        for bond in neighbour.GetBonds()):
                    found.append(index)  # a diazonium, not a nitro N+
    return found


def _anions(mol: Chem.Mol) -> list[int]:
    return [atom.GetIdx() for atom in mol.GetAtoms() if atom.GetFormalCharge() < 0]


def _radicals(mol: Chem.Mol) -> list[int]:
    return [atom.GetIdx() for atom in mol.GetAtoms() if atom.GetNumRadicalElectrons() > 0]


# The one table. Within a role the more specific pattern comes first, so an
# atom found by both keeps the phrase of the more specific one.
ROLE_PATTERNS: tuple[Pattern, ...] = (
    # strong nucleophile: usable in the protomer as drawn
    Pattern("strong nucleophile", "enol C", "[CX3;H1,H2]=[CX3]-[OX2H]"),
    Pattern("strong nucleophile", "enamine C", "[CX3;H1,H2]=[CX3]-[NX3]"),
    Pattern("strong nucleophile", "peroxide O", "[O-][OX2]", atoms=(0,)),
    Pattern("strong nucleophile", "peroxide O", "[OX2][O-]", atoms=(1,)),
    Pattern("strong nucleophile", "carbanion", "[C-]"),
    Pattern("strong nucleophile", "alkoxide O", "[O-;!$(O[N,S,P])]"),
    Pattern("strong nucleophile", "thiolate S", "[S-]"),
    Pattern("strong nucleophile", "amine N", "[NX3;!$(N=*);!$(N[C,S,P]=[O,S])]"),
    Pattern("strong nucleophile", "imine N", "[NX2]=[CX3]"),
    # A pyridine-type aromatic N holds its lone pair in the ring's plane; a
    # pyrrole-type or cationic one has given it to the ring.
    Pattern("strong nucleophile", "pyridine-type N", "[nX2;H0;+0]"),
    Pattern("strong nucleophile", "thiol S", "[SX2H]"),
    Pattern("strong nucleophile", "thioether S", "[SX2;!H;!$(S=*)]"),
    Pattern("strong nucleophile", "phosphine P", "[PX3;!$(P=*)]"),
    Pattern("strong nucleophile", "alkene C", "[CX3]=[CX3]", atoms=(0, 1)),
    Pattern("strong nucleophile", "alkyne C", "[CX2]#[CX2]", atoms=(0, 1)),
    Pattern("strong nucleophile", "activated aromatic C", finder=_activated_aromatic),
    # weak nucleophile: needs deprotonation or activation, so a workflow that
    # keeps the protomer fixed cannot use it as a default
    Pattern("weak nucleophile", "alcohol O", "[OX2H]"),
    Pattern("weak nucleophile", "ether O",
            "[OX2;!H;!$(O-O);!$(O[CX3]=[OX1])]"),
    # electrophile
    Pattern("electrophile", "acyl C", "[CX3](=[OX1])[F,Cl,Br,I,OX2,SX2]"),
    Pattern("electrophile", "dioxirane O", "[OX2;r3]1[OX2;r3][CX4;r3]1",
            atoms=(0, 1)),
    Pattern("electrophile", "epoxide C", "[CX4;r3]1[OX2;r3][CX4;r3]1",
            atoms=(0, 2)),
    Pattern("electrophile", "peroxide O", "[O-][OX2]", atoms=(1,)),
    Pattern("electrophile", "peroxide O", "[OX2][O-]", atoms=(0,)),
    Pattern("electrophile", "peroxide O", "[OX2][OX2]", atoms=(0, 1)),
    Pattern("electrophile", "carbonyl C", "[CX3]=[OX1]"),
    Pattern("electrophile", "imine C", "[CX3]=[NX2]"),
    Pattern("electrophile", "Michael acceptor C",
            "[CX3;H1,H2]=[CX3]-[CX3]=[OX1]"),
    Pattern("electrophile", "C bearing a halide", "[CX4][F,Cl,Br,I]"),
    Pattern("electrophile", "C bearing a sulfonate",
            "[CX4][OX2][SX4](=O)(=O)"),
    Pattern("electrophile", "aromatic C bearing a leaving group",
            finder=_electron_poor_aromatic),
    # H donor
    Pattern("H donor", "benzylic C–H", "[H][CX4][c]"),
    Pattern("H donor", "allylic C–H", "[H][CX4][CX3]=[CX3]"),
    Pattern("H donor", "C–H beside a heteroatom", "[H][CX4][O,N,S,P]"),
    Pattern("H donor", "acidic H on O, N or S", "[H][O,N,S,n]"),
    # H acceptor
    Pattern("H acceptor", "anion", finder=_anions),
    Pattern("H acceptor", "lone-pair N", "[N;!+]"),
    Pattern("H acceptor", "lone-pair N", "[nX2;H0;+0]"),
    Pattern("H acceptor", "lone-pair O", "[O,o;!+]"),
    Pattern("H acceptor", "lone-pair S", "[S,s;!+]"),
    # radical
    Pattern("radical", "radical", finder=_radicals),
)

_SMARTS = {}


def _compiled(smarts: str):
    """The compiled SMARTS, made once per pattern text."""
    pattern = _SMARTS.get(smarts)
    if pattern is None:
        pattern = Chem.MolFromSmarts(smarts)
        if pattern is None:
            raise ValueError(f"the role pattern {smarts!r} is not SMARTS")
        _SMARTS[smarts] = pattern
    return pattern


def roles(mol: Chem.Mol) -> dict[tuple[int, str], str]:
    """The molecule's candidate sites: `{(atom, role): environment}`. More
    than one role per atom is kept, one entry per role; the same role found by
    two patterns keeps the first pattern's environment."""
    found: dict[tuple[int, str], str] = {}
    for pattern in ROLE_PATTERNS:
        if pattern.finder is not None:
            indices = pattern.finder(mol)
        else:
            indices = [match[index] for match in
                       mol.GetSubstructMatches(_compiled(pattern.smarts), uniquify=True)
                       for index in pattern.atoms]
        for index in indices:
            found.setdefault((index, pattern.role), pattern.environment)
    return found


def flexibility(mol: Chem.Mol) -> dict:
    """RDKit's strict rotatable-bond count and every flexible ring, on the
    molecule with its hydrogens removed. A ring is flexible when it is
    non-aromatic, has six or more atoms and at least two sp3 ring atoms."""
    bare = Chem.RemoveHs(mol)
    rotatable = rdMolDescriptors.CalcNumRotatableBonds(bare, strict=True)
    rings = []
    for ring in bare.GetRingInfo().AtomRings():
        if len(ring) < 6:
            continue
        if any(bare.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
            continue
        sp3 = sum(1 for i in ring
                  if bare.GetAtomWithIdx(i).GetHybridization() == Chem.HybridizationType.SP3)
        if sp3 >= 2:
            rings.append(sorted(ring))
    rings.sort()
    return {"rotatable_bonds": rotatable, "flexible_rings": rings,
            "rigid": rotatable == 0 and not rings}


def parse_smiles(text: str) -> Chem.Mol:
    """The SMILES as a molecule with every hydrogen explicit: the explicit
    ones kept (`removeHs = False`), then the rest added, which is the atom
    order `new --smiles` writes."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(text, params)
    if mol is None or mol.GetNumAtoms() == 0:
        raise ValueError(f"{text} is not a molecule")
    return Chem.AddHs(mol)


def agrees_with_geometry(mol: Chem.Mol, atoms: list, bonds) -> tuple[bool, str]:
    """Whether `mol` has the geometry's atom count, its elements in order and
    its bonds. `bonds` is the geometry's own bond list; returns why not."""
    if mol.GetNumAtoms() != len(atoms):
        return False, (f"the SMILES gives {mol.GetNumAtoms()} atoms and the geometry "
                       f"{len(atoms)}")
    elements = [atom.GetSymbol() for atom in mol.GetAtoms()]
    geometry = [atom[0] for atom in atoms]
    if elements != geometry:
        return False, "the elements in order differ from the SMILES's"
    expected = sorted((min(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
                       max(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
                      for bond in mol.GetBonds())
    if expected != list(bonds):
        return False, "the bonds differ from the SMILES's"
    return True, ""


# The ring a pair closes when its atoms share a bonded neighbour.
THREE_MEMBERED = 3

PAIR_GROUPS = (
    ("nucleophile -> electrophile",
     frozenset({"strong nucleophile", "weak nucleophile"}),
     frozenset({"electrophile"})),
    ("H donor -> H acceptor", frozenset({"H donor"}), frozenset({"H acceptor"})),
)
NUCLEOPHILES = frozenset({"strong nucleophile", "weak nucleophile"})

# The catalogue groups whose reaction opens the ring: a site in one of them
# names every heavy atom of the group, not only its own, as a region atom.
RING_OPENING_GROUPS = frozenset({
    "dioxirane", "epoxide", "peroxy acid", "peroxycarboxylate",
    "hydroperoxide", "peroxide anion", "peroxide",
})


@dataclass
class Reactivity:
    """The reactivity fields and the reasons a field could not be written."""

    sites: list | None
    role_atoms: list
    no_role: list | None
    pairs: list
    three_membered: list
    why: dict


def _class_of(atoms: list, bond_list: list[tuple[int, int]]) -> dict[int, int]:
    """Each atom's symmetry class, named by the class's lowest atom. The orbit
    search runs over the geometry's own bond graph, as the enumeration's
    `classes` do."""
    return dict(enumerate(orbits(labelled_graph(
        [atom[0] for atom in atoms], [(i, j, "") for i, j in bond_list]))))


def _hydrogen_on_atoms(by_class: dict[int, dict], class_atoms: dict[int, list[int]],
                       atoms: list, bond_list: list[tuple[int, int]]
                       ) -> tuple[dict[int, int], set[int]]:
    """Each H-donor site's heavy atom, by site name, and the set of them. The
    hydrogen is the class's lowest atom, and it has one heavy neighbour."""
    adjacency = _neighbours(bond_list, len(atoms))
    on_by_class = {}
    for name, roles_here in by_class.items():
        if "H donor" not in roles_here:
            continue
        hydrogen = next((atom for atom in sorted(class_atoms[name])
                         if atoms[atom][0] == "H"), None)
        if hydrogen is None:
            continue
        heavy = next((atom for atom in adjacency.get(hydrogen, ())
                      if atoms[atom][0] != "H"), None)
        if heavy is not None:
            on_by_class[name] = heavy
    return on_by_class, set(on_by_class.values())


def _region_atoms(name: int, class_atoms: dict[int, list[int]], atoms: list,
                  match: dict | None,
                  on_by_class: dict[int, int]) -> list[int]:
    """The heavy atoms a Search region must mark for the site to react: the
    atom an H site sits on, else its own heavy atoms plus, for a group whose
    reaction opens the ring, every heavy atom of that group."""
    if name in on_by_class:
        return [on_by_class[name]]
    region = {atom for atom in class_atoms[name] if atoms[atom][0] != "H"}
    if match is not None and match["name"] in RING_OPENING_GROUPS:
        region |= set(match["atoms"])
    return sorted(region)


def _fukui_index(found: dict, classes: dict[int, int], roles_here: list[str],
                 name: int, fukui: dict | None) -> dict | None:
    """The site's highest index for its first role, or None without `--fukui`."""
    if fukui is None:
        return None
    primary = roles_here[0]
    values = fukui[ROLE_INDEX[primary]]
    primary_atoms = [atom for (atom, found_role) in found
                     if found_role == primary and classes[atom] == name]
    return {"role": primary, "index": max(values[atom] for atom in primary_atoms)}


def _site_flags(roles_here: list[str], atoms_of_class: set[int],
                on_atoms: set[int], index: dict | None) -> list[dict]:
    """The weak-nucleophile, H-acceptor-only and non-positive-index flags. The
    weak flag names its role and is left off an atom whose hydrogen can leave
    as an H donor."""
    flags = []
    if ("weak nucleophile" in roles_here
            and "strong nucleophile" not in roles_here
            and not (atoms_of_class & on_atoms)):
        flags.append({"name": "weak nucleophile only",
                      "role": "weak nucleophile",
                      "reason": "its only nucleophilic role needs "
                                "deprotonation or activation"})
    if roles_here == ["H acceptor"]:
        flags.append({"name": "H acceptor only",
                      "reason": "it accepts a hydrogen bond and has no "
                                "other role"})
    if index is not None and index["index"] <= 0:
        flags.append({"name": "Fukui index ≤ 0",
                      "reason": f"its {_index_name(index['role'])} is "
                                f"{index['index']:.3f}, so it is not a site"})
    return flags


def _site_documents(found: dict, classes: dict[int, int], atoms: list,  # noqa: PLR0913
                    charges: dict[int, int], groups: list[dict],
                    bond_list: list[tuple[int, int]],
                    fukui: dict | None) -> list[dict]:
    """One site per class holding a role: its atoms, roles and environments,
    catalogue group, formal charge, Fukui index, on atom, region atoms and
    flags."""
    group_of = {}
    for group in groups:
        for atom in group["atoms"]:
            group_of.setdefault(atom, group)
    by_class: dict[int, dict[str, tuple[str, int]]] = {}
    for (atom, role), environment in found.items():
        by_class.setdefault(classes[atom], {}).setdefault(
            role, (environment, atom))
    class_atoms: dict[int, list[int]] = {}
    for atom, name in classes.items():
        class_atoms.setdefault(name, []).append(atom)
    on_by_class, on_atoms = _hydrogen_on_atoms(
        by_class, class_atoms, atoms, bond_list)
    sites = []
    for name in sorted(by_class):
        roles_here = [role for role in ROLE_ORDER if role in by_class[name]]
        match = next((group_of[atom] for atom in sorted(class_atoms[name])
                      if atom in group_of), None)
        group = match["name"] if match is not None else None
        index = _fukui_index(found, classes, roles_here, name, fukui)
        sites.append({
            "name": name,
            "atoms": sorted(class_atoms[name]),
            "roles": roles_here,
            "environments": [by_class[name][role][0] for role in roles_here],
            "group": group,
            "charge": charges.get(name),
            "on": on_by_class.get(name),
            "region_atoms": _region_atoms(name, class_atoms, atoms, match,
                                          on_by_class),
            "fukui": index,
            "flags": _site_flags(roles_here, set(class_atoms[name]),
                                 on_atoms, index),
        })
    return sites


def _index_name(role: str) -> str:
    return {"f_minus": "f(-)", "f_plus": "f(+)", "f_zero": "f(0)"}[ROLE_INDEX[role]]


def _role_rows(found: dict, classes: dict[int, int], atoms: list,
               charges: dict[int, int], fukui: dict | None) -> list[dict]:
    """Every atom-role pair, by role in ROLE_ORDER and, with indices, ranked
    inside its role. A non-positive index is no site: it sorts last with no
    rank and the value kept."""
    rows = []
    for role in ROLE_ORDER:
        members = sorted((atom, environment) for (atom, found_role), environment
                         in found.items() if found_role == role)
        if fukui is None:
            for atom, environment in members:
                rows.append(_role_row(atom, role, environment, atoms, classes,
                                      charges, None, None))
            continue
        values = fukui[ROLE_INDEX[role]]
        real = sorted((item for item in members if values[item[0]] > 0),
                      key=lambda item: (-values[item[0]], item[0]))
        absent = sorted((item for item in members if values[item[0]] <= 0),
                        key=lambda item: item[0])
        for rank, (atom, environment) in enumerate(real, 1):
            rows.append(_role_row(atom, role, environment, atoms, classes,
                                  charges, values[atom], rank))
        for atom, environment in absent:
            rows.append(_role_row(atom, role, environment, atoms, classes,
                                  charges, values[atom], None))
    return rows


def _role_row(atom: int, role: str, environment: str, atoms: list,  # noqa: PLR0913
              classes: dict[int, int], charges: dict[int, int],
              index, rank) -> dict:
    return {"atom": atom, "element": atoms[atom][0], "role": role,
            "environment": environment, "class": classes[atom],
            "charge": charges.get(atom), "index": index, "rank": rank}


def _neighbours(bond_list: list[tuple[int, int]], count: int) -> dict[int, list[int]]:
    adjacency: dict[int, list[int]] = {index: [] for index in range(count)}
    for first, second in bond_list:
        adjacency[first].append(second)
        adjacency[second].append(first)
    return adjacency


def _ring_size(adjacency: dict[int, list[int]], first: int,
               second: int) -> int | None:
    """The number of atoms on the shortest path between `first` and `second`
    in the bond graph -- the ring a formed bond would close -- or None when
    the two are in different fragments."""
    previous: dict[int, int | None] = {first: None}
    queue = [first]
    while queue:
        node = queue.pop(0)
        if node == second:
            break
        for neighbour in adjacency.get(node, ()):
            if neighbour not in previous:
                previous[neighbour] = node
                queue.append(neighbour)
    if second not in previous:
        return None
    size = 0
    at: int | None = second
    while at is not None:
        size += 1
        at = previous[at]
    return size


def _role_environments(found: dict, first: int, first_roles: frozenset,
                       second: int, second_roles: frozenset) -> tuple[str, str]:
    def choose(atom: int, wanted: frozenset) -> str:
        for role in ROLE_ORDER:
            if role in wanted and (atom, role) in found:
                return found[(atom, role)]
        return ""
    return choose(first, first_roles), choose(second, second_roles)


def _kind_phrase(found: dict, group: str, first: int, second: int,  # noqa: PLR0913
                 first_roles: frozenset, second_roles: frozenset,
                 shared: int, elements: dict[int, str]) -> str:
    """The 3-membered pair's phrase from its two environments and the atom
    they share, with the closure's kind."""
    first_environment, second_environment = _role_environments(
        found, first, first_roles, second, second_roles)
    kind = ("dioxirane-type" if group == "nucleophile -> electrophile"
            and elements[first] == "O" and elements[second] == "O"
            else "1,2-H shift" if group == "H donor -> H acceptor"
            else "three-membered ring")
    return (f"{first_environment} → {second_environment} on the same "
            f"{elements[shared]} ({kind})")


def _pair_candidates(found: dict, atoms: list, adjacency: dict[int, list[int]],
                     classes: dict[int, int], bonded: set) -> list[dict]:
    """Every candidate pair between a role-bearing class and a role-bearing
    class, within the cutoff, with the ring it would close."""
    by_atom: dict[int, set[str]] = {}
    for atom, role in found:
        by_atom.setdefault(atom, set()).add(role)
    candidates = []
    for group, first_roles, second_roles in PAIR_GROUPS:
        first_atoms = sorted(atom for atom, roles in by_atom.items()
                             if roles & first_roles)
        second_atoms = sorted(atom for atom, roles in by_atom.items()
                              if roles & second_roles)
        for first in first_atoms:
            for second in second_atoms:
                if first == second or tuple(sorted((first, second))) in bonded:
                    continue
                distance = math.dist(atoms[first][1:], atoms[second][1:])
                if distance > PAIR_CUTOFF_A:
                    continue
                candidates.append({
                    "group": group,
                    "first": first, "second": second,
                    "sites": [classes[first], classes[second]],
                    "distance_a": distance,
                    "ring_size": _ring_size(adjacency, first, second),
                    "first_roles": first_roles, "second_roles": second_roles,
                })
    return candidates


def _shortest_per_class(candidates: list[dict]) -> list[dict]:
    """One entry per (group, class pair): the shortest, then the lowest atom
    numbers, so an equivalent atom never adds a second row."""
    best: dict[tuple, dict] = {}
    for entry in candidates:
        key = (entry["group"], tuple(sorted(entry["sites"])))
        order = (entry["distance_a"], entry["first"], entry["second"])
        if key not in best or order < (best[key]["distance_a"],
                                       best[key]["first"], best[key]["second"]):
            best[key] = entry
    return list(best.values())


def _pair_document(entry: dict, atoms: list, found: dict,  # noqa: PLR0913
                   elements: dict[int, str], adjacency: dict[int, list[int]],
                   three: bool) -> dict:
    shared = sorted(set(adjacency[entry["first"]])
                    & set(adjacency[entry["second"]]))
    document = {
        "group": entry["group"],
        "first": [entry["first"], atoms[entry["first"]][0]],
        "second": [entry["second"], atoms[entry["second"]][0]],
        "sites": entry["sites"],
        "distance_a": entry["distance_a"],
        "ring_size": entry["ring_size"],
        "distance_informative": not three,
        "kind": None,
    }
    if three and shared:
        document["kind"] = _kind_phrase(
            found, entry["group"], entry["first"], entry["second"],
            entry["first_roles"], entry["second_roles"], shared[0], elements)
    return document


def _pairs(found: dict, atoms: list, bond_list: list[tuple[int, int]],
           classes: dict[int, int]) -> tuple[list[dict], list[dict]]:
    """The regular pair block and the 3-membered block. Both are collapsed to
    the shortest pair of each class pair; only the regular block is capped,
    per group, and the 3-membered block is never ranked by distance."""
    adjacency = _neighbours(bond_list, len(atoms))
    bonded = {tuple(sorted(pair)) for pair in bond_list}
    elements = {index: atom[0] for index, atom in enumerate(atoms)}
    candidates = _shortest_per_class(
        _pair_candidates(found, atoms, adjacency, classes, bonded))
    regular = [entry for entry in candidates
               if entry["ring_size"] != THREE_MEMBERED]
    three = [entry for entry in candidates
             if entry["ring_size"] == THREE_MEMBERED]
    kept = []
    for group, _first_roles, _second_roles in PAIR_GROUPS:
        members = sorted((entry for entry in regular if entry["group"] == group),
                         key=lambda entry: (entry["distance_a"],
                                            entry["first"], entry["second"]))
        kept += members[:PAIR_CAP]
    kept.sort(key=lambda entry: (entry["distance_a"],
                                 entry["first"], entry["second"]))
    three.sort(key=lambda entry: (entry["first"], entry["second"]))
    return ([_pair_document(entry, atoms, found, elements, adjacency, three=False)
             for entry in kept],
            [_pair_document(entry, atoms, found, elements, adjacency, three=True)
             for entry in three])


def analyse(molecule: Chem.Mol, atoms: list, bond_list: list[tuple[int, int]],  # noqa: PLR0913
            groups: list[dict], *, fukui: dict | None = None,
            pairs: bool = False) -> Reactivity:
    """The reactivity fields for one molecule: its sites and per-atom rows,
    its heavy atoms with no role, and -- when asked -- its candidate pairs.
    `groups` is the catalogue's matches over the same molecule."""
    found = roles(molecule)
    if not found:
        # No role means no site and no row to label, so the orbit search --
        # the slowest step on a large molecule -- is not paid for.
        return Reactivity(sites=[], role_atoms=[],
                          no_role=[index for index, atom in enumerate(atoms)
                                   if atom[0] != "H"],
                          pairs=[], three_membered=[], why={})
    classes = _class_of(atoms, bond_list)
    charges = {atom.GetIdx(): atom.GetFormalCharge() for atom in molecule.GetAtoms()}
    sites = _site_documents(found, classes, atoms, charges, groups, bond_list,
                            fukui)
    rows = _role_rows(found, classes, atoms, charges, fukui)
    role_classes = {classes[atom] for atom, _role in found}
    no_role = sorted(index for index, atom in enumerate(atoms)
                     if atom[0] != "H" and classes[index] not in role_classes)
    regular, three = (_pairs(found, atoms, bond_list, classes)
                      if pairs else ([], []))
    return Reactivity(sites=sites, role_atoms=rows, no_role=no_role,
                      pairs=regular, three_membered=three, why={})


def site_counts(sites: list[dict]) -> dict[str, int]:
    """How many distinct sites hold each role, in ROLE_ORDER."""
    counts = {role: 0 for role in ROLE_ORDER}
    for site in sites:
        for role in site["roles"]:
            counts[role] += 1
    return counts
