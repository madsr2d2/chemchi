# Building a molecule

To replace atoms of a job with a fragment, `orcamon build JOB --at I [J]
--fragment SMILES` writes a checked draft job (`--draft DIR`, shown in the
person's TUI unless `--no-focus`) or an XYZ (`-o FILE`): the picked atoms and
what lies beyond them give way to the fragment's `[*:1]` (and `[*:2]`) ends.
It reads bond orders at the job's charge and works on a single-layer job only.

When the person has picked the atoms to build on, they name the fragment — a
SMILES with `[*:1]`, and `[*:2]` to bridge two picks. Run `orcamon view` and
fill in the `as build` line it prints: FRAGMENT is exactly the fragment the
person gave (ask for it as SMILES with `[*:1]`/`[*:2]` when they have not)
and DIR a new directory beside the job for the
change. Relay what `orcamon build` prints — the atoms each pick replaced, the
kept and new ranges, the new bonds, the fit, the closest new contact, the
formula and the charge — and run nothing else until the person says so.

The build report names atoms in two frames. `picks` (and the draft's
`build FRAGMENT at I J` note) are source-job indices, exactly the numbers
`--at` gave; every picked atom is removed, so no pick is a product atom.
`atoms`, `kept`, `new`, `new_bonds`, `contact` and the printed ranges line are product
numbering, and `kept_atoms[i]` is the source index of product atom `i` for
every `i` below `kept`, so the new atoms are the product range above `kept`.
`removed` is a count per pick, not an atom index.

After they start the relaxation, `orcamon connectivity` reports the bonds formed
and broken and any six-membered ring that changed shape (`chair` or `not a
chair`); use it before trusting the result.
