# Building a molecule

To replace atoms of a job with a fragment, `chemchi build JOB --at I [J]
--fragment SMILES` writes a checked draft job (`--draft DIR`, shown in the
person's TUI unless `--no-focus`) or an XYZ (`-o FILE`): the picked atoms and
what lies beyond them give way to the fragment's `[*:1]` (and `[*:2]`) ends.
It reads bond orders at the job's charge and works on a single-layer job only:
build the single-layer system and set its `QMAtoms` afterwards with the
`--qm-atoms` flag of `derive`.
It uses RDKit, a declared dependency of chemchi.

A job from a SMILES is `chemchi new --smiles SMILES --draft DIR` (the `new`
workflow is in `new-jobs.md`). It reads the charge as the sum of the formal
charges and the multiplicity as the radical electrons plus one. RDKit embeds
one ETKDGv3
conformer with a fixed seed, and MMFF94 cleans it up -- UFF, with a warning,
when MMFF94 has no parameters -- so the structure is recognisable, not the
lowest conformer: CREST searches the conformers afterwards. A draft's
Provenance line records the SMILES verbatim with its canonical form, RDKit's
version, the seed and the force field. What the SMILES cannot state is refused
rather than guessed: an unassigned stereocentre or stereo double bond, an atom
map, a second molecule, and a `--charge` that disagrees with the SMILES. A
disagreeing `--mult` is used with a warning, so triplet O₂ can be written
`O=O`; a tautomer RDKit prefers is reported, and an allene's axial stereo is a
warning. For a macrocycle or a sugar, take the coordinates from a measured
structure -- a database molfile, or a PDB extract whose bonds and hydrogens
were prepared -- not from a SMILES: a conformer generated from SMILES puts the
rings out of the shape the measured structure has.

One rule covers one or two picks: each picked atom, with everything on its far
side, is replaced by one end of the fragment. The far side is the part a
single non-ring bond of the picked atom separates off, the smallest such part,
and it must not be the larger part of the molecule; picking a hydrogen
replaces just that hydrogen, and picking the first atom of a group replaces
the group.

When the person has picked the atoms to build on, they name the fragment — a
SMILES with `[*:1]`, and `[*:2]` to bridge two picks. Run `chemchi view` and
fill in the `as build` line it prints: FRAGMENT is exactly the fragment the
person gave (ask for it as SMILES with `[*:1]`/`[*:2]` when they have not)
and DIR a new directory beside the job for the
change. Relay what `chemchi build` prints — the atoms each pick replaced, the
kept and new ranges, the new bonds, the fit, the closest new contact, the
formula and the charge — and run nothing else until the person says so.

The build report names atoms in two frames. `picks` (and the draft's
`build FRAGMENT at I J` note) are source-job indices, exactly the numbers
`--at` gave; every picked atom is removed, so no pick is a product atom.
`atoms`, `kept`, `new`, `new_bonds`, `contact` and the printed ranges line are product
numbering, and `kept_atoms[i]` is the source index of product atom `i` for
every `i` below `kept`, so the new atoms are the product range above `kept`.
`removed` is a count per pick, not an atom index.

After they start the relaxation, `chemchi connectivity` reports the bonds
formed and broken and any six-membered ring whose heuristic chair reading
changed, as `ring 0-1-2-3-4-5 (C6): heuristic chair reading changed
(conformer warning): yes -> no`; the readings it prints are `heuristic chair
reading: yes` and `heuristic chair reading: no`. The chair reading is a binary
heuristic, not standard puckering classification or molecular identity: a
ring whose reading stays the same may still have changed shape, because chair
inversion keeps the reading and a non-chair-to-non-chair change can be
silent. Broken ring edges are reported as bond changes by `connectivity`, not
as this warning. Use it before trusting the result.
