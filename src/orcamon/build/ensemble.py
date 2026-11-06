"""The rigid molecule's Start pool: an RDKit ETKDG ensemble of 10.

A molecule with no rotatable bond and no flexible ring needs no conformer
search (ADR 0027). `orcamon explore --plan` embeds its job geometry with
ETKDG, keeps the job's atom order, and optimises every member at GFN2 under
`conf/`; a member whose optimisation changes the bond graph is not a pool
member.

RDKit is imported at module level: only `orcamon explore --plan` imports this
module, and it does so behind the `build` extra.
"""
from __future__ import annotations

from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem, rdDetermineBonds
from rdkit.Geometry import Point3D

from . import BuildError

# The pool's size and the seed of its embedding: fixed, so the same job has
# the same members.
CONFORMERS = 10
SEED = 7

RDLogger.DisableLog("rdApp.*")


def _molecule(atoms, bonds, charge: int):
    """The job's atoms and bonds as an RDKit molecule with bond orders, its
    coordinates the job geometry's and its atom order kept."""
    rw = Chem.RWMol()
    for element, _x, _y, _z in atoms:
        atom = Chem.Atom(element)
        atom.SetNoImplicit(True)
        rw.AddAtom(atom)
    for first, second in bonds:
        rw.AddBond(int(first), int(second), Chem.BondType.SINGLE)
    mol = rw.GetMol()
    conformer = Chem.Conformer(len(atoms))
    conformer.Set3D(True)
    for index, (_element, x, y, z) in enumerate(atoms):
        conformer.SetAtomPosition(index, Point3D(float(x), float(y), float(z)))
    mol.AddConformer(conformer, assignId=True)
    try:
        rdDetermineBonds.DetermineBondOrders(mol, charge=charge)
        Chem.SanitizeMol(mol)
    except Exception as exc:  # noqa: BLE001 -- RDKit's reason is the refusal
        raise BuildError(f"the molecule's bond orders cannot be assigned: {exc}") from None
    return mol


def conformers(atoms, bonds, charge: int = 0, count: int = CONFORMERS) -> list:
    """`count` ETKDG conformers of the molecule `atoms` and `bonds` describe,
    every atom in the job's own order, or BuildError when none embeds."""
    mol = _molecule(atoms, bonds, charge)
    params = AllChem.ETKDGv3()
    params.randomSeed = SEED
    ids = list(AllChem.EmbedMultipleConfs(mol, count, params))
    if not ids:
        raise BuildError("the molecule could not be given 3D coordinates")
    frames = []
    for conformer_id in ids:
        conformer = mol.GetConformer(conformer_id)
        frame = []
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            frame.append((atom.GetSymbol(), position.x, position.y, position.z))
        frames.append(frame)
    return frames
