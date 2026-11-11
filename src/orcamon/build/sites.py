"""What `orcamon sites` reads from a molecule: its candidate reacting atoms and
its flexibility.

A candidate site is an atom with one or more roles from one fixed table of
general substructure patterns below: strong nucleophile, weak nucleophile,
electrophile, H donor, H acceptor or radical. The patterns are the table so the
skill and the tests can name roles, never patterns, and a role's environment
phrase says what the atom looks like. An atom with two roles is found once per
role; a role found by two patterns keeps the first pattern's phrase.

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

RDKit is imported at module level: only `orcamon sites` imports this module,
through the `build` extra, as `orcamon new --smiles` imports `build.smiles`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from rdkit import Chem
from rdkit.Chem import rdDetermineBonds, rdMolDescriptors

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


def molecule_from_atoms(atoms: list, charge: int) -> Chem.Mol:
    """The geometry's molecule with bond orders perceived at `charge`, as
    `build/core.py` does. Raises ValueError when no valid ordering exists."""
    block = "\n".join([str(len(atoms)), ""]
                      + [f"{el} {x!r} {y!r} {z!r}" for el, x, y, z in atoms]) + "\n"
    mol = Chem.MolFromXYZBlock(block)
    if mol is None:
        raise ValueError("the geometry could not be read as an XYZ block")
    rdDetermineBonds.DetermineBonds(mol, charge=charge)
    return mol
