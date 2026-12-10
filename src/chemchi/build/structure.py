"""One structure read for `chemchi describe`: its constitution and the
evidence behind it.

The bonds come from the package's one rule (`core.geometry.bonds`); the
molecule is built from those pairs with `supplied_bond_mol`, so RDKit asks its
questions about exactly the graph chemchi reads. Bond orders come from the
job's provenance SMILES when its connectivity matches the geometry and from
`DetermineBondOrders` otherwise; a perception that fails leaves the
connectivity-only facts in place and names what could not be computed.

The module returns plain data, never an RDKit object: the caller renders the
document and the text lines, and no chemistry type crosses the boundary.

RDKit is imported at module level. Only `chemchi describe` and the chain's
reactivity read import this module, so a command that does not describe a
structure never loads it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from rdkit import Chem, rdBase
from rdkit.Chem import rdDetermineBonds

from ..core.geometry import COVALENT_RADII, bond_limit, bonds
from ..core.selection import formula, is_metal
from . import BuildError, rdkit_version
from .molecule import supplied_bond_mol
from .reactivity import (agrees_with_geometry, analyse, flexibility,
                          parse_smiles, site_counts)

# A tetrahedral centre with 1.45 A bonds sits 0.48 A from the plane of any
# three substituents. The measurement behind the constant: moving a synthetic
# centre toward one such plane gives 0.14 A at half the out-of-plane slope,
# 0.07 A at a quarter of it and 0.00 A when it lies in the plane; RDKit keeps
# assigning a CIP label down to 0.03 A although the arrangement is flat. A
# centre under this distance therefore gets no confident handedness, and a
# warning names it.
NEAR_PLANAR_A = 0.10

# The most a common-substructure search may run, in seconds. It belongs to the
# mapping module, which reads it from here so one number states the contract.
MCS_TIME_LIMIT_S = 2.0

# The fraction of the bond rule's limit inside which a bonded or unbonded pair
# is borderline and earns a warning.
NEAR_CUTOFF_FRACTION = 0.05


@dataclass
class Constitution:
    """What the structure reader made: the plain document fields, the
    warnings it adds, and why a field could not be computed."""

    document: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    why: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AnalysisOptions:
    """What beyond the constitution the caller asks the one perception for:
    the caller's SMARTS and the reactivity fields."""

    smarts: tuple[str, ...] = ()
    reactivity: bool = False


def _reactivity_fields(molecule: Chem.Mol | None, atoms: list,
                       bond_list: list[tuple[int, int]], groups: list[dict] | None,
                       why: dict[str, str]) -> dict:
    """The reactivity fields, or the null block with a `why` when the bond
    orders failed."""
    found = (analyse(molecule, atoms, bond_list, groups or ())
             if molecule is not None and groups is not None
             else None)
    block = {
        "flexibility": (flexibility(molecule)
                        if molecule is not None and groups is not None else None),
        "sites": found.sites if found is not None else None,
        "role_atoms": found.role_atoms if found is not None else [],
        "no_role": found.no_role if found is not None else None,
        "site_counts": (site_counts(found.sites)
                        if found is not None else None),
        "ring_closures": found.ring_closures if found is not None else None,
    }
    if found is None:
        reason = ("the bond orders could not be perceived from the geometry, "
                  "so the roles and sites are not read")
        why["sites"] = reason
        why["role_atoms"] = reason
        why["no_role"] = reason
        why["flexibility"] = reason
        why["ring_closures"] = reason
    return block


def _components(bond_list: list[tuple[int, int]], count: int) -> list[list[int]]:
    """The connected components of the bond graph, each in atom order, sorted
    by its lowest atom."""
    neighbours: list[list[int]] = [[] for _ in range(count)]
    for i, j in bond_list:
        neighbours[i].append(j)
        neighbours[j].append(i)
    seen = [False] * count
    found = []
    for start in range(count):
        if seen[start]:
            continue
        stack = [start]
        seen[start] = True
        component = []
        while stack:
            atom = stack.pop()
            component.append(atom)
            for other in neighbours[atom]:
                if not seen[other]:
                    seen[other] = True
                    stack.append(other)
        found.append(sorted(component))
    return found


def _rings(mol: Chem.Mol) -> list[list[int]]:
    """RDKit's symmetrised SSSR as sorted atom lists, sorted by size and then
    atom number."""
    rings = [sorted(int(atom) for atom in ring) for ring in Chem.GetSymmSSSR(mol)]
    return sorted(rings, key=lambda ring: (len(ring), ring))


def _flatness(mol: Chem.Mol, index: int) -> float | None:
    """The shortest distance from `index` to the plane of three of its four
    neighbours: 0 when the centre and its substituents are coplanar, about
    0.48 A for a tetrahedron with 1.45 A bonds."""
    atom = mol.GetAtomWithIdx(index)
    neighbours = [other.GetIdx() for other in atom.GetNeighbors()]
    if len(neighbours) != 4:
        return None
    conformer = mol.GetConformer()
    centre = conformer.GetAtomPosition(index)
    points = [conformer.GetAtomPosition(other) for other in neighbours]
    best = None
    for drop in range(4):
        chosen = [point for number, point in enumerate(points) if number != drop]
        a, b, c = chosen
        u = (b.x - a.x, b.y - a.y, b.z - a.z)
        v = (c.x - a.x, c.y - a.y, c.z - a.z)
        normal = (u[1] * v[2] - u[2] * v[1],
                  u[2] * v[0] - u[0] * v[2],
                  u[0] * v[1] - u[1] * v[0])
        length = math.sqrt(sum(component * component for component in normal))
        if length == 0:
            continue
        offset = (centre.x - a.x, centre.y - a.y, centre.z - a.z)
        distance = abs(sum(offset[i] * normal[i] for i in range(3))) / length
        best = distance if best is None else min(best, distance)
    return best


def _handedness(mol: Chem.Mol, index: int, neighbours: list[int]) -> int | None:
    """The sign of the tetrahedron the four `neighbours` make around `index`,
    in their given order: +1 or -1, and None when the arrangement is flat."""
    if len(neighbours) != 4:
        return None
    conformer = mol.GetConformer()
    centre = conformer.GetAtomPosition(index)
    vectors = []
    for other in neighbours:
        position = conformer.GetAtomPosition(other)
        vectors.append((position.x - centre.x, position.y - centre.y,
                        position.z - centre.z))
    a, b, c, d = vectors
    first = (a[0] - d[0], a[1] - d[1], a[2] - d[2])
    second = (b[0] - d[0], b[1] - d[1], b[2] - d[2])
    third = (c[0] - d[0], c[1] - d[1], c[2] - d[2])
    determinant = (first[0] * (second[1] * third[2] - second[2] * third[1])
                   - first[1] * (second[0] * third[2] - second[2] * third[0])
                   + first[2] * (second[0] * third[1] - second[1] * third[0]))
    if abs(determinant) < 1e-9:
        return None
    return 1 if determinant > 0 else -1


def _stereocentres(mol: Chem.Mol, warnings: list[str]) -> list[dict]:
    """Every stereocentre with its CIP label, and a warning for one whose
    substituents are too nearly coplanar to carry a confident handedness.

    A flattened centre may drop out of `FindMolChiralCenters` altogether, so
    the candidates come from RDKit's potential-stereo list as well."""
    with rdBase.BlockLogs():
        potentials = [info.centeredOn for info in Chem.FindPotentialStereo(mol)
                      if info.type == Chem.StereoType.Atom_Tetrahedral]
        Chem.AssignStereochemistryFrom3D(mol)
        centred = dict(Chem.FindMolChiralCenters(mol, includeUnassigned=True,
                                                 useLegacyImplementation=False))
    found = []
    for index in sorted(set(centred) | set(potentials)):
        flatness = _flatness(mol, index)
        label = centred.get(index)
        if flatness is not None and flatness < NEAR_PLANAR_A:
            warnings.append(f"atom {index} is a near-planar stereocentre: "
                            "no confident handedness")
            label = None
        neighbours = sorted(other.GetIdx() for other in mol.GetAtomWithIdx(index).GetNeighbors())
        handedness = _handedness(mol, index, neighbours)
        if flatness is not None and flatness < NEAR_PLANAR_A:
            handedness = None
        found.append({"atom": int(index), "cip": label if label in ("R", "S") else None,
                      "neighbours": neighbours, "handedness": handedness})
    return found


# The objective bond primitives: name -> (element pair, bond order). The pair
# order does not matter; an aromatic bond is not counted by either of them.
_BOND_PRIMITIVES = (
    ("C=O", ("C", "O"), "double"),
    ("C-O", ("C", "O"), "single"),
    ("O-O", ("O", "O"), "single"),
    ("C=C", ("C", "C"), "double"),
    ("C-N", ("C", "N"), "single"),
    ("N-O", ("N", "O"), "single"),
    ("S=O", ("O", "S"), "double"),
    ("P=O", ("O", "P"), "double"),
)
_ORDER_NAMES = {Chem.BondType.SINGLE: "single", Chem.BondType.DOUBLE: "double",
                Chem.BondType.TRIPLE: "triple"}


def _bond_orders(mol: Chem.Mol) -> list[dict]:
    """Every bond's order, sorted by its two atoms: what a reference diff
    compares when a bond is present on both sides."""
    found = []
    for bond in mol.GetBonds():
        if bond.GetIsAromatic():
            order = "aromatic"
        else:
            order = _ORDER_NAMES.get(bond.GetBondType())
        found.append({"atoms": sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())),
                      "order": order})
    return sorted(found, key=lambda entry: entry["atoms"])


def _primitives(mol: Chem.Mol) -> dict:
    """The bond and atom primitives, each as a count and its atoms or bonds,
    in atom order. An aromatic bond is aromatic, never a C-O or C=C."""
    found = {}
    for name, (first, second), order in _BOND_PRIMITIVES:
        pairs = []
        for bond in mol.GetBonds():
            if bond.GetIsAromatic():
                continue
            if _ORDER_NAMES.get(bond.GetBondType()) != order:
                continue
            one, other = bond.GetBeginAtom(), bond.GetEndAtom()
            symbols = {one.GetSymbol(), other.GetSymbol()}
            if symbols == set((first, second)):
                pairs.append(sorted((one.GetIdx(), other.GetIdx())))
        pairs.sort()
        found[name] = {"count": len(pairs), "bonds": pairs}
    aromatic = sorted(atom.GetIdx() for atom in mol.GetAtoms() if atom.GetIsAromatic())
    found["aromatic"] = {"count": len(aromatic), "atoms": aromatic}
    charges = sorted((atom.GetIdx(), atom.GetFormalCharge())
                     for atom in mol.GetAtoms() if atom.GetFormalCharge())
    found["formal_charges"] = {"count": len(charges),
                               "atoms": [[index, charge] for index, charge in charges]}
    radicals = sorted(atom.GetIdx() for atom in mol.GetAtoms()
                      if atom.GetNumRadicalElectrons() > 0)
    found["radicals"] = {"count": len(radicals), "atoms": radicals}
    return found


def _molecule(atoms: list, charge: int, smiles_text: str | None,
              warnings: list[str]) -> tuple[Chem.Mol | None, str | None, str | None]:
    """The molecule and `(bond_orders_source, route)`, or a connectivity-only
    molecule with a warning saying why the orders failed."""
    bond_list = bonds(atoms)
    if smiles_text is not None:
        try:
            supplied = parse_smiles(smiles_text)
        except (ValueError, BuildError) as exc:
            warnings.append(f"the SMILES on the new: line could not be read ({exc}): "
                            "the bonds come from the geometry")
        else:
            agrees, why = agrees_with_geometry(supplied, atoms, bond_list)
            if agrees:
                conformer = Chem.Conformer(supplied.GetNumAtoms())
                conformer.Set3D(True)
                from rdkit.Geometry import Point3D
                for index, atom in enumerate(atoms):
                    conformer.SetAtomPosition(index, Point3D(atom[1], atom[2], atom[3]))
                supplied.RemoveAllConformers()
                supplied.AddConformer(conformer, assignId=True)
                return supplied, "from SMILES", "smiles"
            warnings.append(f"the SMILES on the new: line does not match the "
                            f"geometry ({why}): the bonds come from the geometry")
    molecule = supplied_bond_mol(
        [atom[0] for atom in atoms], bond_list,
        [(atom[1], atom[2], atom[3]) for atom in atoms])
    with rdBase.BlockLogs():
        try:
            rdDetermineBonds.DetermineBondOrders(molecule, charge=charge)
        except (ValueError, RuntimeError) as exc:
            warnings.append(f"the bond orders cannot be perceived from the geometry "
                            f"at charge {charge} ({exc}): the connectivity-only facts "
                            "are reported")
            return molecule, None, "geometry"
    return molecule, "perceived from geometry", "geometry"


def _bridging_warnings(atoms: list, bond_list: list[tuple[int, int]]) -> list[str]:
    """A hydrogen the bond rule bonds to more than one atom is shared, not
    given to one side."""
    neighbours: list[list[int]] = [[] for _ in atoms]
    for i, j in bond_list:
        neighbours[i].append(j)
        neighbours[j].append(i)
    warnings = []
    for index, atom in enumerate(atoms):
        if atom[0] == "H" and len(neighbours[index]) > 1:
            others = ", ".join(str(other) for other in sorted(neighbours[index]))
            warnings.append(f"atom {index} H is bonded to {others}: a shared (bridging) "
                            "proton, not given to one side")
    return warnings


def _near_cutoff_warnings(atoms: list) -> list[str]:
    """Every bonded or unbonded pair within the warning fraction of the bond
    rule's limit: the reading is not certain either way."""
    warnings = []
    for i in range(len(atoms)):
        if atoms[i][0] not in COVALENT_RADII:
            continue
        for j in range(i + 1, len(atoms)):
            if atoms[j][0] not in COVALENT_RADII:
                continue
            limit = bond_limit(atoms[i][0], atoms[j][0])
            ratio = math.dist(atoms[i][1:], atoms[j][1:]) / limit
            if abs(ratio - 1.0) <= NEAR_CUTOFF_FRACTION:
                state = "bonded" if ratio < 1.0 else "unbonded"
                warnings.append(f"atoms {i} {atoms[i][0]} and {j} {atoms[j][0]} are "
                                f"at {ratio:.2f}× the bond limit: a borderline "
                                f"{state} pair")
    return warnings


def _valence_warnings(molecule: Chem.Mol, skip_charged: bool) -> list[str]:
    """A non-metal whose explicit valence is above its element's largest
    accepted one: the bond order is suspect. A perceived molecule's charged
    atom (ammonium's N) is legitimate; a connectivity-only one may carry a
    charge a failed perception left behind, so it is still checked."""
    table = Chem.GetPeriodicTable()
    warnings = []
    for atom in molecule.GetAtoms():
        if (is_metal(atom.GetSymbol()) or atom.GetSymbol() == "H"
                or (skip_charged and atom.GetFormalCharge() != 0)):
            continue
        maximum = max(table.GetValenceList(atom.GetAtomicNum()) or (0,))
        explicit = atom.GetValence(Chem.ValenceType.EXPLICIT)
        if explicit > maximum:
            warnings.append(f"atom {atom.GetIdx()} {atom.GetSymbol()} has an odd "
                            f"valence ({explicit})")
    return warnings


def _geometry_warnings(atoms: list, bond_list: list[tuple[int, int]],
                       molecule: Chem.Mol | None, bond_orders: bool) -> list[str]:
    """Warnings the geometry alone shows: a bridging hydrogen, a pair near the
    bond rule's cutoff, and an odd valence. The molecule's formal charges,
    radicals and metals are added by `_charge_warnings`."""
    warnings = _bridging_warnings(atoms, bond_list)
    warnings += _near_cutoff_warnings(atoms)
    if molecule is not None:
        warnings += _valence_warnings(molecule, bond_orders)
    return warnings


def _charge_warnings(molecule: Chem.Mol | None, atoms: list) -> list[str]:
    """Warnings for a charge-separated form, a radical and a metal."""
    warnings = []
    if molecule is None:
        return warnings
    components = _components(
        [(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()) for bond in molecule.GetBonds()],
        molecule.GetNumAtoms())
    for component in components:
        positive = [index for index in component
                    if molecule.GetAtomWithIdx(index).GetFormalCharge() > 0]
        negative = [index for index in component
                    if molecule.GetAtomWithIdx(index).GetFormalCharge() < 0]
        if positive and negative:
            charge = sum(molecule.GetAtomWithIdx(index).GetFormalCharge()
                         for index in component)
            warnings.append("atoms " + ", ".join(map(str, sorted(positive + negative)))
                            + f" carry separated formal charges (net {charge:+d}): "
                            "a charge-separated (zwitterionic) form")
    radicals = [atom.GetIdx() for atom in molecule.GetAtoms()
                if atom.GetNumRadicalElectrons() > 0]
    if radicals:
        warnings.append("atoms " + ", ".join(map(str, sorted(radicals)))
                        + " carry a radical electron")
    metals = [index for index, atom in enumerate(atoms) if is_metal(atom[0])]
    if metals:
        warnings.append("atoms " + ", ".join(map(str, sorted(metals)))
                        + " are metals")
    return warnings


def constitution(atoms: list, charge: int, smiles_text: str | None = None,
                 warnings: list[str] | None = None,
                 options: AnalysisOptions | None = None) -> Constitution:
    """The constitution's plain fields. `warnings` is a list the caller owns;
    the reader appends to it and also returns it, so both a caller gathering
    several sections and one reading this alone see the same warnings."""
    warnings = [] if warnings is None else warnings
    options = AnalysisOptions() if options is None else options
    bond_list = bonds(atoms)
    molecule, bond_orders_source, route = _molecule(atoms, charge, smiles_text, warnings)
    ordered = bond_orders_source is not None
    result = Constitution(warnings=warnings)
    result.document["bonds"] = [list(pair) for pair in bond_list]
    result.document["atom_count"] = len(atoms)
    atom_fields = []
    for index, atom in enumerate(atoms):
        entry = {"index": index, "element": atom[0], "ref": None,
                 "formal_charge": None, "radical_electrons": None}
        if ordered and molecule is not None:
            rdkit_atom = molecule.GetAtomWithIdx(index)
            entry["formal_charge"] = rdkit_atom.GetFormalCharge()
            entry["radical_electrons"] = rdkit_atom.GetNumRadicalElectrons()
        atom_fields.append(entry)
    result.document["atoms"] = atom_fields
    result.document["perception"] = {"route": route,
                                     "bond_orders": bond_orders_source,
                                     "rdkit_version": rdkit_version()}
    fragments = [{"formula": formula(atoms, component),
                  "atoms": component} for component in _components(bond_list, len(atoms))]
    result.document["fragments"] = fragments
    result.document["formula"] = formula(atoms)
    with rdBase.BlockLogs():
        result.document["rings"] = _rings(molecule) if molecule is not None else []
        if ordered and molecule is not None:
            result.document["smiles"] = Chem.MolToSmiles(Chem.RemoveHs(molecule))
            result.document["smiles_explicit_h"] = Chem.MolToSmiles(molecule)
            bare = Chem.RemoveHs(molecule)
            result.document["inchikey"] = Chem.MolToInchiKey(bare)
            result.document["inchikey_fixed_h"] = Chem.MolToInchiKey(bare, options="/FixedH")
            result.document["stereocentres"] = _stereocentres(molecule, warnings)
            result.document["primitives"] = _primitives(molecule)
            result.document["bond_orders"] = _bond_orders(molecule)
        else:
            for name in ("smiles", "smiles_explicit_h", "inchikey",
                         "inchikey_fixed_h", "stereocentres", "primitives",
                         "bond_orders"):
                result.document[name] = None
                result.why[name] = ("the bond orders could not be perceived from the "
                                    "geometry at charge " + str(charge))
        result.document["flexibility"] = (flexibility(molecule)
                                          if ordered and molecule is not None else None)
        result.document["groups"] = (group_matches(molecule)
                                     if ordered and molecule is not None else None)
        result.document["your_patterns"] = extra_matches(molecule, options.smarts)
        result.document["catalogue"] = {"version": 1, "exhaustive": False}
    if not ordered:
        result.why["groups"] = ("the bond orders could not be perceived from the "
                                "geometry at charge " + str(charge))
    if result.document.get("flexibility") is None and ordered:
        result.why["flexibility"] = "the bond orders were perceived, but no molecule was made"
    if options.reactivity:
        result.document.update(_reactivity_fields(
            molecule if ordered else None, atoms, bond_list,
            result.document["groups"] if ordered else None, result.why))
    warnings.extend(_geometry_warnings(atoms, bond_list, molecule, ordered))
    warnings.extend(_charge_warnings(molecule, atoms))
    return result


def _fragment_smiles(molecule: Chem.Mol,
                     components: list[list[int]]) -> list[str | None]:
    """Each connected component's canonical SMILES when RDKit can split the
    molecule along its components, aligned 1-to-1 with `components`."""
    mapping: list[list[int]] = []
    fragments = Chem.GetMolFrags(molecule, asMols=True, sanitizeFrags=False,
                                 fragsMolAtomMapping=mapping)
    by_atoms: dict[tuple[int, ...], str] = {}
    for fragment, indices in zip(fragments, mapping):
        try:
            bare = Chem.RemoveHs(fragment, sanitize=False)
            by_atoms[tuple(sorted(int(i) for i in indices))] = Chem.MolToSmiles(bare)
        except Exception:
            continue
    return [by_atoms.get(tuple(component)) for component in components]


def _perceive_molecule(atoms: list, charge: int | None,
                       smiles_text: str | None = None) -> tuple[Chem.Mol | None, list[tuple[int, int]]]:
    """Perceive one geometry's bond-ordered RDKit molecule under the package's
    one bond rule, returning `(molecule, bond_list)` or `(None, bond_list)`
    when bond-order perception fails or cannot run."""
    if not atoms:
        return None, []
    bond_list = bonds(atoms)
    if charge is None:
        return None, bond_list
    warnings: list[str] = []
    molecule, bond_orders_source, _route = _molecule(
        atoms, int(charge), smiles_text, warnings)
    if bond_orders_source is None or molecule is None:
        return None, bond_list
    return molecule, bond_list


def species_metadata(atoms: list, charge: int | None,
                     smiles_text: str | None = None) -> dict:
    """Compact chemical metadata for one geometry under the package's one bond
    rule: Hill formula, fragment breakdown, and RDKit canonical SMILES,
    fixed-H InChIKey and CIP stereocentres when bond-order perception succeeds.
    Perception failure leaves the connectivity facts intact and sets RDKit
    fields to None without raising."""
    molecule, bond_list = _perceive_molecule(atoms, charge, smiles_text)
    components = _components(bond_list, len(atoms))
    fragments = [{"formula": formula(atoms, component),
                  "atom_count": len(component), "smiles": None}
                 for component in components]
    meta: dict = {
        "formula": formula(atoms),
        "fragments": fragments,
        "smiles": None,
        "inchikey_fixed_h": None,
        "stereocentres": None,
    }
    if molecule is None:
        return meta
    warnings: list[str] = []
    with rdBase.BlockLogs():
        try:
            bare = Chem.RemoveHs(molecule)
            meta["smiles"] = Chem.MolToSmiles(bare)
            meta["inchikey_fixed_h"] = Chem.MolToInchiKey(bare, options="/FixedH")
            meta["stereocentres"] = _stereocentres(molecule, warnings)
            frag_smiles = _fragment_smiles(molecule, components)
            for item, smi in zip(fragments, frag_smiles):
                item["smiles"] = smi
        except Exception:
            return meta
    return meta


@dataclass(frozen=True)
class Group:
    """One catalogue row: its name, SMARTS, the positions a match must still
    own, and the positions it claims."""

    name: str
    smarts: str
    key: tuple[int, ...]
    claims: tuple[int, ...]


# The schema-1 catalogue, in the order the rows are tried. Key positions are
# the match's centre: for a hemiacetal or an acetal only the central carbon,
# because one oxygen can belong to two acetal centres (a ring ketal beside a
# hemiketal). Every other row's key is the whole group.
CATALOGUE: tuple[Group, ...] = (
    Group("dioxirane", "[OX2;r3]1[OX2;r3][CX4;r3]1", (0, 1, 2), (0, 1, 2)),
    Group("epoxide", "[OX2;r3]1[CX4;r3][CX4;r3]1", (0, 1, 2), (0, 1, 2)),
    Group("peroxy acid", "[CX3](=[OX1])[OX2][OX2H]", (0, 1, 2, 3), (0, 1, 2, 3)),
    Group("peroxycarboxylate", "[CX3](=[OX1])[OX2][OX1-]", (0, 1, 2, 3), (0, 1, 2, 3)),
    Group("hydroperoxide", "[OX2H][OX2]", (0, 1), (0, 1)),
    Group("peroxide anion", "[OX1-][OX2]", (0, 1), (0, 1)),
    Group("peroxide", "[OX2]-[OX2]", (0, 1), (0, 1)),
    Group("acyl halide", "[CX3](=[OX1])[F,Cl,Br,I]", (0, 1, 2), (0, 1, 2)),
    Group("carboxylic acid", "[CX3](=[OX1])[OX2H]", (0, 1, 2), (0, 1, 2)),
    Group("carboxylate", "[CX3](=[OX1])[OX1-]", (0, 1, 2), (0, 1, 2)),
    Group("carbonate", "[#6][OX2][CX3](=[OX1])[OX2][#6]", (1, 2, 3, 4), (1, 2, 3, 4)),
    Group("ester", "[CX3](=[OX1])[OX2][#6]", (0, 1, 2), (0, 1, 2)),
    Group("amide", "[CX3](=[OX1])[NX3]", (0, 1, 2), (0, 1, 2)),
    Group("aldehyde", "[CX3;H1,H2]=[OX1]", (0, 1), (0, 1)),
    Group("ketone", "[#6][CX3](=[OX1])[#6]", (1, 2), (1, 2)),
    Group("hemiacetal", "[CX4]([OX2H])[OX2][#6]", (0,), (0, 1, 2)),
    Group("acetal or ketal", "[CX4]([OX2][#6])[OX2][#6]", (0,), (0, 1, 3)),
    Group("phenol", "[OX2H]c", (0,), (0,)),
    Group("alcohol", "[OX2H][CX4]", (0,), (0,)),
    Group("alkoxide", "[OX1-][#6]", (0,), (0,)),
    Group("ether", "[OX2]([#6])[#6]", (0,), (0,)),
    Group("nitro", "[NX3+](=[OX1])[OX1-]", (0, 1, 2), (0, 1, 2)),
    Group("nitrile", "[CX2]#[NX1]", (0, 1), (0, 1)),
    Group("amine", "[NX3;+0;!$(N[#6,#16,#15]=[O,S,N])]", (0,), (0,)),
    Group("ammonium", "[NX4+]", (0,), (0,)),
    Group("sulfonate ester", "[SX4](=[OX1])(=[OX1])[OX2][#6]", (0, 1, 2, 3), (0, 1, 2, 3)),
    Group("sulfone", "[SX4](=[OX1])(=[OX1])([#6])[#6]", (0, 1, 2), (0, 1, 2)),
    Group("sulfoxide", "[SX3](=[OX1])([#6])[#6]", (0, 1), (0, 1)),
    Group("thiol", "[SX2H]", (0,), (0,)),
    Group("thioether", "[SX2]([#6])[#6]", (0,), (0,)),
    Group("alkyl halide", "[CX4][F,Cl,Br,I]", (0, 1), (0, 1)),
)

SMARTS_ERROR = "is not SMARTS"


def _compile(smarts: str):
    from rdkit import Chem

    with rdBase.BlockLogs():
        pattern = Chem.MolFromSmarts(smarts)
    if pattern is None:
        raise ValueError(f"{smarts!r} {SMARTS_ERROR}")
    return pattern


def group_matches(mol: Chem.Mol) -> list[dict]:
    """The catalogue's matches: one entry per match, in table order and atom
    order. A match counts only when every key atom is still unclaimed, and
    then its claim atoms join the claimed set."""
    claimed: set[int] = set()
    found = []
    for row in CATALOGUE:
        pattern = _compile(row.smarts)
        matches = sorted(tuple(int(atom) for atom in match)
                         for match in mol.GetSubstructMatches(pattern, uniquify=True))
        for match in matches:
            keys = [match[position] for position in row.key]
            if any(atom in claimed for atom in keys):
                continue
            atoms = sorted({match[position] for position in row.claims})
            claimed.update(atoms)
            found.append({"name": row.name, "smarts": row.smarts, "atoms": atoms})
    return found


def _match_smarts(mol: Chem.Mol, pattern: Chem.Mol) -> list[list[int]]:
    """Every unique substructure match of `pattern` against `mol`, as sorted
    0-based atom-index lists."""
    with rdBase.BlockLogs():
        return sorted([int(atom) for atom in match]
                      for match in mol.GetSubstructMatches(pattern, uniquify=True))


def extra_matches(mol: Chem.Mol, patterns: tuple[str, ...]) -> list[dict]:
    """The caller's `--smarts` patterns, in the order given, with every match
    and no claim rule: a motif the catalogue does not hold is checked against
    the same molecule."""
    found = []
    for text in patterns:
        pattern = _compile(text)
        found.append({"smarts": text, "matches": _match_smarts(mol, pattern)})
    return found


MOTIF_YES = "yes"
MOTIF_NO = "no"
MOTIF_NOT_SEARCHED = "not searched"

_CATALOGUE_BY_NAME: dict[str, Group] = {row.name.lower(): row for row in CATALOGUE}


class MotifError(BuildError):
    """A Motif query that is neither a catalogue name nor valid SMARTS."""


@dataclass(frozen=True)
class Motif:
    """A resolved Motif: the caller's query, its catalogue name when resolved
    from `CATALOGUE`, and the SMARTS string to match."""

    query: str
    smarts: str
    catalogue_name: str | None = None


@dataclass(frozen=True)
class MotifMatch:
    """Result of matching a Motif against one species' perceived geometry.

    `status` is `"yes"`, `"no"`, or `"not searched"` (when bond-order
    perception failed or no geometry/charge was available). `fragment` names
    the fragment holding the first match (its canonical SMILES, falling back to
    its Hill formula), and `fragment_formula` holds its Hill formula. `matches`
    lists every match as 1-based atom indices into the geometry, and `count` is
    the number of matches.
    """

    status: str
    fragment: str | None = None
    fragment_formula: str | None = None
    matches: tuple[tuple[int, ...], ...] = ()
    count: int = 0


def catalogue_names() -> tuple[str, ...]:
    """Every motif name defined in the `describe` catalogue, in table order."""
    return tuple(row.name for row in CATALOGUE)


def resolve_motif(query: str) -> Motif:
    """Resolve a Motif query as either a `describe` catalogue name or raw
    SMARTS. Raises `MotifError` listing the catalogue names otherwise."""
    stripped = query.strip()
    row = _CATALOGUE_BY_NAME.get(stripped.lower())
    if row is not None:
        return Motif(query=query, smarts=row.smarts, catalogue_name=row.name)
    if stripped:
        try:
            pattern = _compile(stripped)
        except ValueError:
            pattern = None
        if pattern is not None and pattern.GetNumAtoms() > 0:
            return Motif(query=query, smarts=stripped, catalogue_name=None)
    names = ", ".join(catalogue_names())
    raise MotifError(
        f"{query!r} is neither a catalogue motif nor valid SMARTS; "
        f"catalogue names: {names}")


def _match_fragment(atoms: list, components: list[list[int]],
                    molecule: Chem.Mol,
                    match: list[int]) -> tuple[str, str]:
    """The fragment(s) holding `match` (0-based atom indices): `(name, formula)`
    where `name` is canonical SMILES when available and Hill formula otherwise."""
    atom_to_comp = {atom_idx: comp_idx
                    for comp_idx, comp in enumerate(components)
                    for atom_idx in comp}
    touched = sorted({atom_to_comp[atom_idx] for atom_idx in match})
    with rdBase.BlockLogs():
        frag_smiles = _fragment_smiles(molecule, components)
    frag_formulas = [formula(atoms, comp) for comp in components]
    name = ".".join(frag_smiles[c] or frag_formulas[c] for c in touched)
    frag_formula = " + ".join(frag_formulas[c] for c in touched)
    return name, frag_formula


def match_motif(atoms: list, charge: int | None, motif: Motif | str,
                smiles_text: str | None = None) -> MotifMatch:
    """Match a Motif against one species' geometry using its perceived RDKit
    molecule and the same SMARTS matcher `describe --smarts` uses.

    There is no connectivity-only fallback: when perception fails or cannot
    run, the result carries `status == "not searched"`. Match indices are
    1-based into `atoms`.
    """
    resolved = resolve_motif(motif) if isinstance(motif, str) else motif
    pattern = _compile(resolved.smarts)
    molecule, bond_list = _perceive_molecule(atoms, charge, smiles_text)
    if molecule is None:
        return MotifMatch(status=MOTIF_NOT_SEARCHED)
    try:
        raw_matches = _match_smarts(molecule, pattern)
    except (ValueError, RuntimeError):
        return MotifMatch(status=MOTIF_NOT_SEARCHED)
    if not raw_matches:
        return MotifMatch(status=MOTIF_NO)
    components = _components(bond_list, len(atoms))
    frag_name, frag_formula = _match_fragment(
        atoms, components, molecule, raw_matches[0])
    matches_1based = tuple(tuple(atom + 1 for atom in match)
                           for match in raw_matches)
    return MotifMatch(
        status=MOTIF_YES,
        fragment=frag_name,
        fragment_formula=frag_formula,
        matches=matches_1based,
        count=len(matches_1based),
    )


def smiles_matches_motif(smiles: str, motif: Motif | str) -> bool:
    """Fast SMILES-only pre-filter for `match_motif`: returns True when
    `smiles` (with explicit hydrogens restored) matches `motif`, or when
    RDKit cannot parse `smiles` (so the caller falls back to full perception)."""
    resolved = resolve_motif(motif) if isinstance(motif, str) else motif
    pattern = _compile(resolved.smarts)
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return True
        mol_h = Chem.AddHs(mol)
        try:
            return bool(mol_h.HasSubstructMatch(pattern))
        except (ValueError, RuntimeError):
            return True


def smiles_species(text: str,
                   mult: int | None = None) -> tuple[list[str], list[tuple[int, int]], int, int, str]:
    """Parse a SMILES into explicit-H connectivity `(elements, bonds, charge,
    mult, canonical_smiles)` for exact `species_id` matching.

    Charge is the sum of formal charges; multiplicity is 1 unless `mult` is
    given. Raises `BuildError` when RDKit cannot parse `text`.
    """
    stripped = text.strip()
    if not stripped:
        raise BuildError(f"{text!r} is not a valid SMILES")
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(stripped)
        if mol is None or mol.GetNumAtoms() == 0:
            raise BuildError(f"{text!r} is not a valid SMILES")
        canonical = Chem.MolToSmiles(Chem.RemoveHs(mol))
        charge = sum(int(atom.GetFormalCharge()) for atom in mol.GetAtoms())
        mol_h = Chem.AddHs(mol)
    resolved_mult = 1 if mult is None else int(mult)
    if resolved_mult < 1:
        raise BuildError(f"--mult must be at least 1, got {resolved_mult}")
    elements = [atom.GetSymbol() for atom in mol_h.GetAtoms()]
    bond_pairs = sorted(
        (min(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
         max(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
        for bond in mol_h.GetBonds()
    )
    return elements, bond_pairs, charge, resolved_mult, canonical


def non_isomeric_smiles(smiles: str) -> str:
    """Canonical SMILES stripped of E/Z and tetrahedral stereochemistry while
    preserving formal charges and radical electrons; returns `smiles` unchanged
    when RDKit cannot parse it."""
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            mol = Chem.MolFromSmiles(smiles, sanitize=False)
        if mol is None:
            return smiles
        try:
            bare = Chem.RemoveHs(mol, sanitize=False)
            return Chem.MolToSmiles(bare, isomericSmiles=False)
        except Exception:
            return smiles


def reactive_region(atoms: list, charge: int | None,
                    smiles_text: str | None = None) -> list[int] | None:
    """Default reactive Search region for one partner: every atom carrying a
    `describe` role plus its immediate (1-bond) neighbours, so any bond
    attached to a reactive site can break or form.

    Returns None when bond-order perception fails, when no atom has a role,
    or when every atom is already included (nothing pruned).
    """
    molecule, bond_list = _perceive_molecule(atoms, charge, smiles_text)
    if molecule is None:
        return None
    with rdBase.BlockLogs():
        try:
            groups = group_matches(molecule)
            found = analyse(molecule, atoms, bond_list, groups)
        except Exception:
            return None
    role_indices = {int(entry["atom"]) for entry in found.role_atoms}
    if not role_indices:
        return None
    expanded = set(role_indices)
    for u, v in bond_list:
        if u in role_indices:
            expanded.add(v)
        if v in role_indices:
            expanded.add(u)
    if len(expanded) >= len(atoms):
        return None
    return sorted(expanded)


def reactivity(atoms: list, charge: int, smiles_text: str | None,
               warnings: list[str]) -> Constitution:
    """The reactivity read the chain calls in-process: the flexibility, sites,
    per-atom rows and no-role atoms, from one perception and no constitution
    fields the chain does not read."""
    result = constitution(atoms, charge, smiles_text, warnings,
                          AnalysisOptions(reactivity=True))
    wanted = ("atom_count", "bonds", "perception", "flexibility", "sites",
              "role_atoms", "no_role", "site_counts", "ring_closures")
    result.document = {name: result.document[name] for name in wanted}
    return result
