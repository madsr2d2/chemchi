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
