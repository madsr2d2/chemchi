"""The product screen's chemistry: a product molecule's geometry and bonds,
ready for the GFN2 optimisation `orcamon explore --screen` runs.

Each distinct product is embedded with ETKDG, the best of a few conformers by
MMFF (UFF when MMFF has no parameters), and its bonds are the molecule's own
connectivity. The optimised geometry xtb writes is read back with the one bond
rule the package uses (`core.geometry.bonds`), so "the bond graph changed"
means the same thing here as in every other command.

RDKit is imported at module level: only `orcamon explore --screen` imports
this module, and it does so behind the `build` extra.
"""
from __future__ import annotations

from dataclasses import dataclass

from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem

from ..core.geometry import bonds

# RDKit's embedding complaints are expected while a species proves
# unbuildable, and are not the command's output.
RDLogger.DisableLog("rdApp.*")

# The measured screen's settings: three conformers, a fixed seed, MMFF for
# 2000 steps (UFF when MMFF has no parameters), the lowest energy kept.
SEED = 7
CONFORMERS = 3
RELAX_ITERS = 2000


@dataclass
class Species:
    """One molecule to optimise: its SMILES, charge and unpaired electrons,
    the geometry the screen starts from, and its bonds as sorted pairs."""
    smiles: str
    charge: int
    unpaired: int
    atoms: list
    bonds: set


def stated_state(smiles: str) -> tuple | None:
    """The charge and unpaired electrons a SMILES states: its formal charges
    and its radical electrons, as RDKit reads them. None when RDKit cannot
    read it."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return (Chem.GetFormalCharge(mol),
            sum(atom.GetNumRadicalElectrons() for atom in mol.GetAtoms()))


def species(smiles: str, charge: int, unpaired: int) -> Species | None:
    """The molecule `smiles` describes, embedded and cleaned up, or None when
    RDKit cannot read, embed or relax it."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    mol = Chem.AddHs(mol)
    count = mol.GetNumAtoms()
    if count == 1:
        atom = mol.GetAtomWithIdx(0)
        atoms = [(atom.GetSymbol(), 0.0, 0.0, 0.0)]
    else:
        params = AllChem.ETKDGv3()
        params.randomSeed = SEED
        ids = list(AllChem.EmbedMultipleConfs(mol, CONFORMERS, params))
        if not ids:
            # RDKit takes the retry's random start on the params object; a
            # keyword beside params is refused (#359's first item).
            params.useRandomCoords = True
            ids = list(AllChem.EmbedMultipleConfs(mol, CONFORMERS, params))
        if not ids:
            return None
        energies: list = []
        try:
            if AllChem.MMFFHasAllMoleculeParams(mol):
                energies = list(AllChem.MMFFOptimizeMoleculeConfs(
                    mol, maxIters=RELAX_ITERS))
            elif AllChem.UFFHasAllMoleculeParams(mol):
                energies = list(AllChem.UFFOptimizeMoleculeConfs(
                    mol, maxIters=RELAX_ITERS))
        except Exception:
            energies = []
        best = 0
        if energies:
            best = min(range(len(energies)),
                       key=lambda index: (energies[index][0] == -1,
                                          energies[index][1]))
        conformer = mol.GetConformer(ids[best])
        atoms = []
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            atoms.append((atom.GetSymbol(), position.x, position.y, position.z))
    pairs = {tuple(sorted(pair))
             for pair in ((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
                          for bond in mol.GetBonds())}
    return Species(smiles=smiles, charge=charge, unpaired=unpaired,
                   atoms=atoms, bonds=pairs)


def geometry_bonds(atoms: list) -> set:
    """The bond graph an optimised geometry holds, by the package's one rule."""
    return {tuple(sorted(pair)) for pair in bonds(atoms)}
