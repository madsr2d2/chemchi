"""The rigid molecule's Start pool: an RDKit ETKDG ensemble of 10.

A molecule with no rotatable bond and no flexible ring needs no conformer
search (ADR 0027). `orcamon explore --plan` embeds its job geometry with
ETKDG, keeps the job's atom order, and optimises every member at GFN2 under
`conf/`; a member whose optimisation changes the bond graph is not a pool
member.

RDKit is imported at module level: only `orcamon explore --plan` imports this
module, which keeps RDKit out of the CLI's startup (ADR 0058).
"""
from __future__ import annotations

from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem, rdDetermineBonds

from . import BuildError
from .molecule import supplied_bond_mol

# The pool's size and the seed of its embedding: fixed, so the same job has
# the same members.
CONFORMERS = 10
SEED = 7

RDLogger.DisableLog("rdApp.*")


def _molecule(atoms, bonds, charge: int):
    """The job's atoms and bonds as an RDKit molecule with bond orders, its
    coordinates the job geometry's and its atom order kept."""
    mol = supplied_bond_mol([atom[0] for atom in atoms], bonds,
                            [tuple(atom[1:4]) for atom in atoms])
    try:
        rdDetermineBonds.DetermineBondOrders(mol, charge=charge)
        Chem.SanitizeMol(mol)
    except Exception as exc:  # RDKit's reason is the refusal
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
