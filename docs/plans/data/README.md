# Data for the plans' try-outs

Not read by any test and not part of the package: these are the inputs a
person uses in a plan's `[HUMAN-GATE]` try-out.

## `alpha_cd_5MTU.xyz` (PLAN_ORCAMON_BUILD.md, BD9)

α-Cyclodextrin, C36H60O30, 126 atoms, prepared 2026-10-05 by the planner:

1. RCSB PDB entry 5MTU (maltodextrin-binding protein MalE1 with
   α-cyclodextrin, 0.999 Å), chain B, residues GLC 1–6, alternate location A
   and the atoms without one: 66 heavy atoms.
2. Bond orders and stereochemistry from PubChem CID 444913's isomeric SMILES
   (`AssignBondOrdersFromTemplate`, RDKit 2025.09.6); the crystal's 30
   stereocentres equal PubChem's.
3. Every hydrogen regenerated with RDKit (`AddHs(addCoords=True)`); the
   crystal model had 58 of the 60.

PubChem has no 3D record for this molecule (66 heavy atoms is over its 3D
limit), and 20 RDKit conformers built from its SMILES had only 1–3 of the 6
glucose rings in a chair (1.9–2.5 Å from the crystal), which is why the
coordinates come from the crystal and the identity from PubChem.
