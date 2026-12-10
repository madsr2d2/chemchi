"""What `chemchi describe` and the chain's reactivity read take from a molecule:
its reaction sites, their flags, and its flexibility.

A reaction site is one symmetry class -- the graph orbit the enumeration
already uses -- that holds at least one role. It is named by its lowest atom and
lists every atom of the class, one role entry per role any of them has. A role
comes from one fixed table of general substructure patterns below: strong
nucleophile, weak nucleophile, electrophile, H donor, H acceptor or radical.
The patterns are the table so the skill and the tests can name roles, never
patterns, and a role's environment phrase says what the atom looks like. An
atom with two roles is found once per role; a role found by two patterns keeps
the first pattern's phrase.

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

from dataclasses import dataclass
from typing import Callable

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from ..core.graph import graph as labelled_graph, orbits

# The order the roles are reported in.
ROLE_ORDER = ("strong nucleophile", "weak nucleophile", "electrophile",
              "H donor", "H acceptor", "radical")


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
    ring_closures: list
    why: dict


def _class_of(atoms: list, bond_list: list[tuple[int, int]]) -> dict[int, int]:
    """Each atom's symmetry class, named by the class's lowest atom. The orbit
    search runs over the geometry's own bond graph, as the enumeration's
    `classes` do."""
    return dict(enumerate(orbits(labelled_graph(
        [atom[0] for atom in atoms], [(i, j, "") for i, j in bond_list]))))


def _neighbours(bond_list: list[tuple[int, int]], count: int) -> dict[int, list[int]]:
    adjacency: dict[int, list[int]] = {index: [] for index in range(count)}
    for first, second in bond_list:
        adjacency[first].append(second)
        adjacency[second].append(first)
    return adjacency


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


def _site_flags(roles_here: list[str], atoms_of_class: set[int],
                on_atoms: set[int]) -> list[dict]:
    """The weak-nucleophile and H-acceptor-only flags. The weak flag names its
    role and is left off an atom whose hydrogen can leave as an H donor."""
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
    return flags


def _site_documents(found: dict, classes: dict[int, int], atoms: list,  # noqa: PLR0913
                    charges: dict[int, int], groups: list[dict],
                    bond_list: list[tuple[int, int]]) -> list[dict]:
    """One site per class holding a role: its atoms, roles and environments,
    catalogue group, formal charge, on atom, region atoms and flags."""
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
            "flags": _site_flags(roles_here, set(class_atoms[name]), on_atoms),
        })
    return sites


def _role_rows(found: dict, classes: dict[int, int], atoms: list,
               charges: dict[int, int]) -> list[dict]:
    """Every atom-role pair, by role in ROLE_ORDER."""
    rows = []
    for role in ROLE_ORDER:
        members = sorted((atom, environment) for (atom, found_role), environment
                         in found.items() if found_role == role)
        for atom, environment in members:
            rows.append({"atom": atom, "element": atoms[atom][0], "role": role,
                         "environment": environment, "class": classes[atom],
                         "charge": charges.get(atom)})
    return rows


_NUC_ROLE_PRIORITY = ("strong nucleophile", "weak nucleophile", "H acceptor")


def _donor_sites(found: dict[tuple[int, str], str]) -> dict[int, tuple[int, str, str]]:
    """Map each atom carrying a nucleophilic or lone-pair donor role to
    `(priority_rank, role, environment)`."""
    donors: dict[int, tuple[int, str, str]] = {}
    for rank, role in enumerate(_NUC_ROLE_PRIORITY):
        for (atom, found_role), env in found.items():
            if found_role == role and atom not in donors:
                donors[atom] = (rank, role, env)
    return donors


def _closure_site_label(idx: int, element: str, group_of: dict[int, str], env: str) -> str:
    group = group_of.get(idx)
    return f"{group}-{element}" if group is not None else env


def _raw_closure_pairs(
    mol: Chem.Mol,
    donors: dict[int, tuple[int, str, str]],
    electrophiles: dict[int, str],
) -> list[tuple[int, int, int, int]]:
    dist_matrix = Chem.GetDistanceMatrix(mol)
    pairs: list[tuple[int, int, int, int]] = []
    for nuc_idx, (nuc_rank, _nuc_role, _nuc_env) in donors.items():
        for elec_idx in electrophiles:
            if nuc_idx == elec_idx:
                continue
            dist = int(dist_matrix[nuc_idx][elec_idx])
            if dist in (4, 5):
                pairs.append((dist + 1, nuc_rank, nuc_idx, elec_idx))
    pairs.sort()
    return pairs


def _group_by_atom(groups: list[dict] | None) -> dict[int, str]:
    group_of: dict[int, str] = {}
    for group in groups or ():
        for atom in group["atoms"]:
            group_of.setdefault(atom, group["name"])
    return group_of


def ring_closures(
    mol: Chem.Mol,
    found_roles: dict[tuple[int, str], str] | None = None,
    groups: list[dict] | None = None,
    classes: dict[int, int] | None = None,
) -> list[dict[str, object]]:
    """Intramolecular `(nucleophile, electrophile)` pairs whose shortest
    bond-graph path length is 4 or 5 bonds (5- or 6-membered ring closure) and
    that are not already bonded, deduplicated by symmetry class."""
    found = roles(mol) if found_roles is None else found_roles
    donors = _donor_sites(found)
    electrophiles = {
        atom: env for (atom, role), env in found.items() if role == "electrophile"
    }
    if not donors or not electrophiles:
        return []
    raw_pairs = _raw_closure_pairs(mol, donors, electrophiles)
    if not raw_pairs:
        return []
    if classes is None:
        atoms_list = [(atom.GetSymbol(),) for atom in mol.GetAtoms()]
        bond_list = [
            (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()) for bond in mol.GetBonds()
        ]
        classes = _class_of(atoms_list, bond_list)
    group_of = _group_by_atom(groups)
    seen: set[tuple[int, int, int]] = set()
    entries: list[dict[str, object]] = []
    for ring_size, _rank, nuc_idx, elec_idx in raw_pairs:
        key = (classes[nuc_idx], classes[elec_idx], ring_size)
        if key in seen:
            continue
        seen.add(key)
        nuc_el = mol.GetAtomWithIdx(nuc_idx).GetSymbol()
        elec_el = mol.GetAtomWithIdx(elec_idx).GetSymbol()
        _nuc_rank, nuc_role, nuc_env = donors[nuc_idx]
        nuc_label = _closure_site_label(nuc_idx, nuc_el, group_of, nuc_env)
        elec_label = _closure_site_label(elec_idx, elec_el, group_of, electrophiles[elec_idx])
        entries.append({
            "ring_size": ring_size,
            "nucleophile": nuc_idx,
            "nucleophile_element": nuc_el,
            "nucleophile_role": nuc_role,
            "nucleophile_label": nuc_label,
            "electrophile": elec_idx,
            "electrophile_element": elec_el,
            "electrophile_label": elec_label,
            "label": (f"ring-{ring_size}: {nuc_el}{nuc_idx}->{elec_el}{elec_idx} "
                      f"({nuc_label} -> {elec_label})"),
        })
    return entries


def analyse(molecule: Chem.Mol, atoms: list, bond_list: list[tuple[int, int]],
            groups: list[dict]) -> Reactivity:
    """The reactivity fields for one molecule: its sites, per-atom rows,
    heavy atoms with no role and intramolecular 5-/6-ring closure pairs.
    `groups` is the catalogue's matches over the same molecule."""
    found = roles(molecule)
    if not found:
        # No role means no site and no row to label, so the orbit search --
        # the slowest step on a large molecule -- is not paid for.
        return Reactivity(sites=[], role_atoms=[],
                          no_role=[index for index, atom in enumerate(atoms)
                                   if atom[0] != "H"],
                          ring_closures=[], why={})
    classes = _class_of(atoms, bond_list)
    charges = {atom.GetIdx(): atom.GetFormalCharge() for atom in molecule.GetAtoms()}
    sites = _site_documents(found, classes, atoms, charges, groups, bond_list)
    rows = _role_rows(found, classes, atoms, charges)
    closures = ring_closures(molecule, found, groups, classes)
    role_classes = {classes[atom] for atom, _role in found}
    no_role = sorted(index for index, atom in enumerate(atoms)
                     if atom[0] != "H" and classes[index] not in role_classes)
    return Reactivity(sites=sites, role_atoms=rows, no_role=no_role,
                      ring_closures=closures, why={})


def site_counts(sites: list[dict]) -> dict[str, int]:
    """How many distinct sites hold each role, in ROLE_ORDER."""
    counts = {role: 0 for role in ROLE_ORDER}
    for site in sites:
        for role in site["roles"]:
            counts[role] += 1
    return counts
