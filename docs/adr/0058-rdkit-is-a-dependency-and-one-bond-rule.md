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
- One bond rule: `core.geometry.bonds`, with its one radii table.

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
