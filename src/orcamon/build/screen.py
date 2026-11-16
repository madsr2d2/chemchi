"""The product screen's chemistry: a product molecule's geometry and bonds,
ready for the GFN2 optimisation `orcamon explore --screen` runs.

Each distinct product is embedded with ETKDG, the best of a few conformers by
MMFF (UFF when MMFF has no parameters), and its bonds are the molecule's own
connectivity. A SMILES that leaves a stereocentre open is embedded as each
stereoisomer, so the screen can keep the lowest form that holds instead of
RDKit's arbitrary pick. The optimised geometry xtb writes is read back
with the one bond rule the package uses (`core.geometry.bonds`), so "the bond
graph changed" means the same thing here as in every other command.

RDKit is imported at module level: only `orcamon explore --screen` imports
this module, which keeps RDKit out of the CLI's startup (ADR 0058).
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem
from rdkit.Chem.EnumerateStereoisomers import (
    EnumerateStereoisomers, StereoEnumerationOptions,
)

from ..core.geometry import bonds

# RDKit's embedding complaints are expected while a species proves
# unbuildable, and are not the command's output.
RDLogger.DisableLog("rdApp.*")

# The measured screen's settings: three conformers, a fixed seed, MMFF for
# 2000 steps (UFF when MMFF has no parameters), the lowest energy kept.
SEED = 7
CONFORMERS = 3
RELAX_ITERS = 2000

# How many unassigned stereoisomers one species is expanded into. The screen
# optimises each at GFN2 and keeps the lowest, so this is a cost bound as well
# as a chemistry one; the measured case had four.
MAX_STEREO = 8

# The wall-clock seconds one species' RDKit work may take, across all its
# forms (ADR 0052). A species that will not embed would otherwise hold the
# screen: the measured cost was 9-11 s a product and one product went past
# 240 s, so this is about ten times the typical one.
EMBED_BUDGET_S = 120.0

# `species_forms`' default budget is looked up when it is called, not when it
# is defined, so `EMBED_BUDGET_S` can be lowered for one run or one test.
_DEFAULT_BUDGET = object()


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


def species_forms(smiles: str, charge: int, unpaired: int,
                  budget: float | None = _DEFAULT_BUDGET) -> list[Species]:
    """Every stereoisomer `smiles` leaves open, embedded and cleaned up: one
    when its stereochemistry is already stated, and empty when RDKit cannot
    read it or no form embeds.

    A SMILES with an unassigned centre describes no single molecule: RDKit's
    embedding picks one form arbitrarily, and the bond check cannot see that
    it is the wrong one. The screen optimises every form and keeps the lowest
    that holds its bonds. `MAX_STEREO` bounds the expansion.

    `budget` is the seconds all of one species' RDKit work may take
    (ADR 0052), `EMBED_BUDGET_S` by default and unbounded when None. A
    species that runs out of budget is unbuildable whole: it returns no
    forms, so the lowest energy it would have reported never depends on
    where the clock stopped."""
    if budget is _DEFAULT_BUDGET:
        budget = EMBED_BUDGET_S
    deadline = None if budget is None else time.monotonic() + budget
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return []
    options = StereoEnumerationOptions(onlyUnassigned=True, unique=True,
                                       maxIsomers=MAX_STEREO)
    try:
        isomers = list(EnumerateStereoisomers(mol, options))
    except Exception:
        # A molecule RDKit cannot enumerate is embedded as given, as before:
        # one unbuildable species must not stop the whole screen.
        isomers = [mol]
    forms = []
    for isomer in isomers:
        if _spent(deadline):
            return []
        found, expired = _embedded(isomer, smiles, charge, unpaired, deadline)
        if expired:
            return []
        if found is not None:
            forms.append(found)
    return forms


def _spent(deadline: float | None) -> bool:
    """Whether a species' budget has run out. `None` never runs out."""
    return deadline is not None and time.monotonic() >= deadline


def _bounded(params, deadline: float | None) -> None:
    """Give an embedding call the budget that is left: ETKDG's `timeout` in
    whole seconds, at least one, where the params object has it (rdkit>=2024.3
    does, and that is the floor). An unbounded species leaves it unset."""
    if deadline is None or not hasattr(params, "timeout"):
        return
    params.timeout = max(1, math.ceil(deadline - time.monotonic()))


def _conformers(mol, deadline: float | None) -> tuple[list, bool]:
    """The conformers an embedding of `mol` produced, and whether the species'
    budget ran out doing it. One try from ETKDG, then one from random
    coordinates when that finds nothing; a conformer id below zero is a
    timed-out embed, never a conformer (ADR 0052)."""
    params = AllChem.ETKDGv3()
    params.randomSeed = SEED
    _bounded(params, deadline)
    ids = list(AllChem.EmbedMultipleConfs(mol, CONFORMERS, params))
    if _spent(deadline):
        return [], True
    if ids and min(ids) >= 0:
        return ids, False
    # RDKit takes the retry's random start on the params object; a
    # keyword beside params is refused ('s first item).
    params.useRandomCoords = True
    _bounded(params, deadline)
    ids = list(AllChem.EmbedMultipleConfs(mol, CONFORMERS, params))
    if _spent(deadline):
        return [], True
    return (ids, False) if ids and min(ids) >= 0 else ([], False)


def _energies(mol) -> list:
    """Each conformer's force-field energy: MMFF where it has parameters for
    the molecule, UFF where it does not, and none when the force field
    fails."""
    try:
        if AllChem.MMFFHasAllMoleculeParams(mol):
            return list(AllChem.MMFFOptimizeMoleculeConfs(
                mol, maxIters=RELAX_ITERS))
        if AllChem.UFFHasAllMoleculeParams(mol):
            return list(AllChem.UFFOptimizeMoleculeConfs(
                mol, maxIters=RELAX_ITERS))
    except Exception:
        pass
    return []


def _embedded(mol, smiles: str, charge: int, unpaired: int,
              deadline: float | None) -> tuple[Species | None, bool]:
    """`mol` with hydrogens added, one conformer embedded and relaxed, and
    whether the species' budget ran out doing it. The species is None when
    RDKit cannot embed or relax it. `smiles` is the product's own, so every
    form keeps the key the Candidates file knows it by."""
    mol = Chem.AddHs(mol)
    count = mol.GetNumAtoms()
    if count == 1:
        atom = mol.GetAtomWithIdx(0)
        atoms = [(atom.GetSymbol(), 0.0, 0.0, 0.0)]
    else:
        ids, expired = _conformers(mol, deadline)
        if expired:
            return None, True
        if not ids:
            return None, False
        if _spent(deadline):
            return None, True
        energies = _energies(mol)
        if _spent(deadline):
            return None, True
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
                   atoms=atoms, bonds=pairs), False



def geometry_bonds(atoms: list) -> set:
    """The bond graph an optimised geometry holds, by the package's one rule."""
    return {tuple(sorted(pair)) for pair in bonds(atoms)}
