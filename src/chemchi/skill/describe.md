# `describe`: one structure, and what changed

Run it first on any new molecule or product -- `chemchi describe JOB` -- before
choosing a reaction or reading a search region. It is one report of what the
structure is: formula, fragments, rings with their atoms, canonical and
H-explicit SMILES, both InChIKeys, each stereocentre with its CIP label, the
objective bond and atom primitives, the named groups, and the candidate
reaction sites. `describe` says what a structure is; `energies` says how much.
TARGET may be an `.xyz` file: one a run wrote beside its input (`job_trj.xyz`,
xtb's `minB.xtbopt.xyz`) takes that run's charge and multiplicity and says so;
any other needs `--charge`.

A group name is a pattern match from a catalogue that is not exhaustive: it
is evidence, not a verdict, and no group match does not mean no functional
group. Add `--smarts` to check a motif the catalogue does not hold.

## Sites

A site is one symmetry class that holds at least one role, named by its lowest
atom and listing every atom of the class. Propose from the site classes, not
from single atoms: a rank within a class is not a chemical preference, and
equivalent atoms are one choice. The roles are strong nucleophile, weak
nucleophile, electrophile, H donor, H acceptor and radical, each with the
environment phrase that says what the atom looks like.

Skip a flagged site unless you say why not. The flags are "weak nucleophile
only" (its nucleophilic role needs deprotonation or activation the workflow
never does) and "H acceptor only" (it has no other role). The
weak-nucleophile flag names its role and is left off an oxygen whose hydrogen
can leave as an H donor, because that site's own reaction is the transfer.
Heavy atoms with no role are counted in the headline and listed only in the
JSON.

Each site also names `on` and `region_atoms`. `on` is the heavy atom an
H-donor site's hydrogen sits on (null for every other site). `region_atoms`
is the heavy atoms a Search region must mark for that site to react: the
site's own heavy atoms; every heavy atom of a group whose reaction opens the
ring (dioxirane, epoxide and the peroxide family); and, for an H site, only
the atom `on` names. Build a region from the `region_atoms` of the sites you
mean to react.

When several carbonyls, heteroatoms or bonds compete for one role, add `--qm`
(and `--solvent NAME` for the reaction's ALPB solvent): `chemchi describe JOB
--qm` runs GFN2-xTB `--vfukui` once, caches it, and prints a `qm sites` line
with the top heavy atoms by Fukui f+ (electrophilic) and f- (nucleophilic),
each with its partial charge, and the weakest heavy-atom or X-H bonds by
Wiberg order. Atom numbers are 0-based, as everywhere in `describe`. Without
xtb the line is left out with a warning. Rank sites within a role by it; it
does not add a role.

## Stereo

Read the CIP label `describe` prints for a centre. Never read a SMILES
`@`/`@@` as R/S: the marker is an atom-order convention, and a changed
substituent can flip it while the 3D handedness stays the same.

## What changed

Use `chemchi describe JOB --ref JOB` for every "what changed" question, rather
than comparing SMILES strings or atom numbers by eye. The report maps the two
structures, diffs bonds, hydrogens per mapped heavy atom, and rings in the
reference's numbering, and prints one verdict in a fixed order:

1. same species
2. stereo change
3. protomer
4. tautomer
5. resonance form
6. constitution change
7. partial map

A resonance form or a charge-separated structure is not a new species.
A protomer or a tautomer is the same constitution in another protonation or
tautomeric state, so it is not a new molecule to explore twice. A partial map
means the two structures do not map completely; read the unmapped atoms before
concluding that a bond formed or broke.

A CREST ensemble given without `--point` is summarised by species, by the
fixed-H InChIKey plus charge, with each group's point numbers, one
representative's headline and, with `--ref`, its verdict. Pass `--point N` to
read one member as a structure instead.

```sh
chemchi describe JOB
chemchi describe JOB --ref JOB
```
