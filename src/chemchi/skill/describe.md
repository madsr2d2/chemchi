# `describe`: one structure, and what changed

Run it first on any new molecule or product -- `chemchi describe JOB` -- before
choosing a reaction or reading a search region. It is one report of what the
structure is: formula, fragments, rings with their atoms, canonical and
H-explicit SMILES, both InChIKeys, each stereocentre with its CIP label, the
objective bond and atom primitives, the named groups, and the candidate
reaction sites. `describe` says what a structure is; `energies` says how much.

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
never does), "H acceptor only" (it has no other role) and "Fukui index ≤ 0"
(with `--fukui`, the index says it is not a site in this geometry). The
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

`--pairs` adds candidate forming pairs within 4.5 Å, each class pair once at
its shortest, at most 12 per group. A pair whose atoms share a bonded
neighbour would close a three-membered ring: it is in its own block, unranked
by distance, with a kind phrase such as "1,2-H shift". Reachability is not a
recommendation.

`--fukui` runs xtb (GFN2, gas phase) in a temporary folder and gives each
site's highest index for its role. It is analysis, not a job; a failed run
leaves the roles in place with a warning. `--xtb PATH` names the binary.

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
chemchi describe JOB --pairs
chemchi describe JOB --fukui
```
