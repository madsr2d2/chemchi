# RDKit is a dependency, and the package has one bond rule

RDKit is a declared dependency of orcamon (`dependencies = ["rdkit>=2024.3"]`),
not an extra. The machine that runs the jobs is a computational-chemistry
machine, and RDKit sits beside the ORCA, xtb and CREST the person supplies;
orcamon ships none of those engines, and RDKit is a BSD Python package.

## Decision

- There is no standard-library-only tier. The monitoring core and the CLI may
  import RDKit. The `build` extra is gone; the extras that remain are `tui`,
  `procs` and `dev`.
- `build/` stays an organizational boundary, not an install one: parsing, job
  state and route logic are plain Python, RDKit-backed chemistry lives in
  `build/`, and `core` and `build` may use each other without a module cycle.
- Chemistry imports stay local to the function or module that uses them, and
  the ordinary lightweight CLI start (`--help`, `ls`, `status`, `show`,
  `energies`) loads no RDKit.
  `test_lightweight_commands_do_not_eagerly_import_rdkit` holds that.
- Only `core/remote_helper.py` is standalone standard library, because it runs
  on a remote machine under Python 3.6 with nothing installed.
  `test_remote_helper_imports_only_the_standard_library` holds that by reading
  every import in the file, at any depth.
- The client mirror installs nothing; the compute machine has the chemistry
  stack. A light client runs a chemistry command over SSH. orcamon builds no
  automatic remote dispatch for that.
- One bond rule: `core.geometry.bonds`, with its one radii table, and two
  hydrogens bonded under 1.0 Å (see the amendment below).

## The measurements behind the bond rule

These are a historical record from the discussion that made the decision. They
are not freshly reproduced benchmarks, and no real geometry is a fixture.

- On 3,527 real geometries, RDKit's connect-the-dots at a van-der-Waals
  covalent factor of 1.2 gave zero differences from the package's rule; at 1.3
  it gave 619 differences, and the default connect-the-dots 725. The old
  `chain` rule differed from the others on 37 H-H cases.
- Bond search over 27, 270, 1,080, 4,050 and 10,800 atoms took the package's
  grid 0.06, 0.62, 2.7, 9.7 and 25 ms, against RDKit's 0.05, 0.71, 6.1, 92 and
  706 ms.
- The grid is near-linear for bounded density. It is not a worst-case linear
  guarantee: a pathological density puts many atoms in one cell.

The 500-600 line removal the work was expected to give is an estimate, not a
target.

## Amended 2026-11-16: two hydrogens are bonded under 1.0 Å

`geometry.bonds` carries the one H-H exception: two hydrogens are bonded when
they are closer than 1.0 Å, where the radii rule alone gave 0.744 Å (1.2 × 2 ×
0.31). Every other pair keeps 1.2 × the sum of the Cordero radii, an element
outside the table bonds with nothing, and every cutoff is strict. The edit and
chain rules already read 1.0 Å, so the change shows where the drawing rule was
the only one in play: the pane and `snapshot`, selection walks, the QM-cut
check, `connectivity`'s bond-order disagreements, the sites agreement and
exploration screening, for a hydrogen pair at `0.744 <= d < 1.0` Å.

The grid cell that bins the atoms is the longest limit any pair present can
have, and at least 1.0 Å when two hydrogens are present. For hydrogens alone
the radii cell is 0.744 Å, which put two hydrogens 0.9 Å apart two cells apart
and missed them.

## Amended 2026-11-16: one constructor from supplied bonds

`build/molecule.py`'s `supplied_bond_mol(symbols, bonds, coordinates=None)`
builds a fresh unsanitised RDKit molecule from an explicit atom inventory and
the bond pairs orcamon read: atom order kept, every atom explicit, the pairs as
single bonds, disconnected fragments kept, a 3D conformer only when
coordinates are given. It initialises the property cache
(`UpdatePropertyCache(strict=False)`) and the ring information
(`FastFindRings`) and nothing else, and never perceives connectivity. An
unknown symbol is found by table lookup before RDKit sees it, because RDKit
prints a C++ error to stderr for one.

The constructors that built a molecule from supplied pairs now use it:
`ensemble._molecule`, `enumeration._products` (which adds its own empty
conformer for `DetermineBondOrders`) and `enumeration._symmetry_key` (which
sets the formed and broken bonds' types on the molecule it returns). Not
replaced: `build/core.py`'s fragment join, which copies atoms and bond types
from RDKit molecules rather than building from supplied pairs, and the two
`DetermineBonds` paths in `build/core.py` and `build/sites.py`, which
perceive bonds from an xyz block and stay outside this ADR's scope.

## Amended 2026-11-16: one formula, true Hill order

`selection.formula` is the one formula function: the atom inventory of the
atoms given, never inferred hydrogens, charge or radical notation. With carbon
the order is C, H, then the rest alphabetically; without it every element is
alphabetical (`BrH`, `H2O`, `ClNa`). A count of one is not written, an unknown
symbol takes its alphabetical place and is never dropped. It stays plain
Python: on rdkit 2026.03.6 `CalcMolFormula` gave `HBr`, `HB` and `HAc` for
inventories with no carbon, which is not Hill order, and `Chem.Atom` on an
unknown symbol prints a C++ error to stderr. `propose --product`'s formula
refusal and the exploration's species names used a carbon-and-hydrogen-first
order even without carbon; that is corrected, so a no-carbon refusal now names
`BrH3O` where it named `H3BrO`. `explore_plan._composition` (first-seen order,
every count written, an atom-count refusal) is not a Hill formula and is
unchanged, and `CalcMolFormula`'s uses in `build/smiles.py` and `build/core.py`
keep their charged notation.

## Amended 2026-11-16: ring queries, replaced or retained one by one

Each ring query was held to its contract before a replacement was allowed;
`test_ring_migration_preserves_all_cycle_contracts` pins the contracts on
fused, spiro, bridged, chorded, tied and macrocyclic graphs.

- **`selection.ring_bonds`: replaced.** A bond is in a ring exactly when it is
  not a bridge, and RDKit's ring information on a supplied-bond molecule
  (`supplied_bond_mol`, which runs `FastFindRings`) says so: the same answer as
  an independent "do its ends still meet without it" test on 400 random graphs
  (and on 7,000 more in the investigation), and the 2000-atom chain still runs
  with no recursion. The Tarjan search is gone. It costs a molecule build per
  call (2000-atom chain: 7 ms against 2 ms), which only `ring_system` pays.
- **`selection.smallest_ring`: retained.** Its contract is the first strictly
  smallest ring by neighbour order, so a tie (the shared atom of a decalin) goes
  to the lowest neighbour's ring. RDKit's ring basis names its own member of a
  tie and no order.
- **`selection.small_ring`: retained.** The caller needs the ring's atoms, with
  the same tie rule; RDKit's `MinBondRingSize` gives only the size.
- **`selection.ring_system`: retained.** A walk over the ring bonds, which RDKit
  has no query for; it now sits on the replaced `ring_bonds`.
- **`rings.six_rings`: retained.** The contract is every simple six-atom cycle.
  RDKit's SSSR holds two rings for bicyclo[2.2.2]octane, which has three
  six-cycles, and for bicyclo[2.2.0]hexane the outer six-cycle is in no basis,
  so a basis cannot be the answer. `FindAllSubgraphsOfLengthN(mol, 6)` could
  be filtered to the cycles, but the canonical order the callers rely on
  would still be written here, so it replaces the path walk with a filter of the
  same size. Measured here: on a 74-atom steroid the walk takes 0.5 ms and the
  subgraph route 7 ms with its filter; on a 198-atom chain with one ring the
  walk takes 1.1 ms and the subgraph search alone under 1 ms. Performance does
  not decide it and there is nothing to delete, so the walk stays.
- `rings.is_chair` and `shape_changes` (the chair heuristic) are not replaced.

## Amended 2026-11-16: the edit turn, retained

`edit._turn` (Rodrigues' formula on the atoms of the already-chosen moving side)
stays. `test_rotation_migration_preserves_subset_and_sign` pins its contract with
closed-form expectations: right-hand rule, a non-unit or reversed axis, an
off-axis origin, 180, -270, 360 and 450 degrees, only the moved atoms changed
(the rest the same objects), order and elements kept, the input unchanged, and
`set_dihedral`, `rotate_bond` and `set_angle` through the same turn.

The RDKit route is `rdMolTransforms.TransformConformer` on a conformer of the
moved atoms built through `supplied_bond_mol`. It matched `_turn` to 4e-15 Å on
300 random subsets, axes, origins and angles up to 720 degrees, so parity is not
what decides it. Two things do. RDKit has no call that takes an axis, an origin
and an angle: `TransformConformer` takes a 4x4 numpy matrix, so the matrix is
Rodrigues' formula again, written with numpy, which the core may not import
(`geometry.principal_axes` says so); and `SetDihedralDeg` always moves the side
of the last atom, whatever its size (on a 6-atom chain it moved the 3-atom side
over the 2-atom one), where the edit's smaller-side, tie and `move=` policy is
the contract. The route deletes no code and costs more:
0.025 ms against 0.007 ms for 10 atoms and 0.14 ms against 0.05 ms for 100, near
parity (1.0 against 0.9 ms) at 1000 atoms. Nothing is gained, so the turn stays.
