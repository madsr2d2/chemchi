"""The charge separation of one structure: what its formal charges say once
its bond orders are perceived from the geometry at its total charge
(ADR 0070).

The bonds come from the package's one rule (`core.geometry.bonds`) and the
molecule is built from those pairs with `supplied_bond_mol`, so the classes
speak of exactly the graph every other reader sees. A class is one of:

- `neutral`: no fragment holds opposite formal charges, and no two fragments
  carry opposite net charges (a cation alone, or beside a neutral, is
  neutral);
- `ylide`: opposite charges sit only on bonded atoms (`[C-]=[O+]`, a dative
  B-N bond);
- `zwitterion`: one fragment holds opposite charges that are not all on
  bonded atoms;
- `ion pair`: two fragments carry opposite net charges;
- `unperceived`: no valid bond orders exist at the total charge.

RDKit is imported at module level; only the route's reading of an IRC end
imports this module.
"""
from __future__ import annotations

from rdkit import Chem, rdBase
from rdkit.Chem import rdDetermineBonds

from ..core.geometry import bonds
from .molecule import supplied_bond_mol

NEUTRAL = "neutral"
YLIDE = "ylide"
ZWITTERION = "zwitterion"
ION_PAIR = "ion pair"
UNPERCEIVED = "unperceived"


def charge_class(atoms: list, charge: int) -> str:
    """The charge class of `atoms` (`(element, x, y, z)` rows) at the total
    `charge`."""
    molecule = supplied_bond_mol(
        [atom[0] for atom in atoms], bonds(atoms),
        [(atom[1], atom[2], atom[3]) for atom in atoms])
    with rdBase.BlockLogs():
        try:
            rdDetermineBonds.DetermineBondOrders(molecule, charge=charge)
        except (ValueError, RuntimeError):
            return UNPERCEIVED
    fragments = Chem.GetMolFrags(molecule)
    totals = [sum(molecule.GetAtomWithIdx(index).GetFormalCharge()
                  for index in fragment) for fragment in fragments]
    if any(total > 0 for total in totals) and any(total < 0 for total in totals):
        return ION_PAIR
    found = NEUTRAL
    for fragment in fragments:
        charged = [molecule.GetAtomWithIdx(index) for index in fragment
                   if molecule.GetAtomWithIdx(index).GetFormalCharge()]
        signs = {atom.GetFormalCharge() > 0 for atom in charged}
        if len(signs) < 2:
            continue
        paired = all(any(other.GetFormalCharge() * atom.GetFormalCharge() < 0
                         for other in atom.GetNeighbors())
                     for atom in charged)
        if not paired:
            return ZWITTERION
        found = YLIDE
    return found
