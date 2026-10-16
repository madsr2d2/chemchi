# orcamon

The vocabulary of watching and querying ORCA, xtb and CREST jobs: how the
monitor names a job, where it stands, and what about it needs attention.

## Language

**Job**:
One ORCA, xtb or CREST calculation found under the monitored root.
_Avoid_: run, calculation

**Label**:
The path of a job's directory relative to the root, e.g. `calc/opt1`; how a
job is named in the list.
_Avoid_: name, id, key

**Stem**:
The base name of a job's input, without extension (`opt1` from `opt1.inp`);
a job's identity within its directory.
_Avoid_: name, basename

**Shown file**:
The file the job list names for a job: its log once there is one, else its
input or job file.
_Avoid_: output, filename

**Needs a look**:
A job that is not at rest, or carries any attention flag: status running,
stalled?, quiet, queued, failed or stopped, or any flag.
_Avoid_: interesting, flagged

**Attention flag**:
One finding about a job a person should look at, independent of its status;
a finished job may carry any number of them.
_Avoid_: warning, error

**Phase**:
The stage a running job is in, read from the last recognized banner in its
output -- `SCF`, `Optimization`, `Hessian`, `IRC` or the `DLPNO triples`;
`show` and `wait` report it so a long silent stage does not look stalled, and
omit it when no banner can be read.
_Avoid_: stage, step

**Level**:
The method a job's input runs at -- what `orcamon ls --levels` groups jobs by
and `show` prints: a functional and basis, a GFN method, or a level that calls
ORCA, with its solvent. It is not the program: `! XTB` is a level ORCA runs,
and `xtb` is also a program orcamon can start, so "the xtb level" is the ORCA
job `! XTB` (GFN2-xTB) and not a standalone run. Report a level in full
(`GFN2-xTB`, `B97-3c`), whatever a directory happens to be called.
_Avoid_: method, program, theory

**Note**:
The leading comment lines of a job's input that say what the job is for; what
`orcamon notes` shows, together with the job's Provenance lines. A draft does
not inherit its source's note, and its own is what `--note TEXT` gives.
_Avoid_: comment, header

**Provenance line**:
A leading line of a draft's input naming the job and the geometry the draft was
made from. A draft carries its ancestors' lines, newest first, so its lineage
survives a deleted parent.
_Avoid_: draft comment

## The jobs list

**Jobs list**:
The state that fixes a Job's place in the list apart from the terminal
drawing it: its Label and Shown file, the folder that holds it, the folders
folded open, and the active Search, Sort and selection. The Tree and the Flat
list are its two shapes.
_Avoid_: view model, table, widget

**Tree**:
The default jobs list, each job folded under the folder of its directory.
_Avoid_: hierarchy, structure

**Flat list**:
The jobs list with its Tree folded away, each row showing a job's Label, cut
from the front with a leading `…` when too long for its column; shown while a
Search or a Sort is active.
_Avoid_: sorted view, filtered list

**Search**:
Filtering the jobs list to the jobs whose Label or Shown file matches a typed
query, by case-insensitive subsequence, with substring matches listed first.
_Avoid_: find, filter

**Sort**:
Ordering the Flat list by the status column (needs a look first) or the job
column (by Label), chosen by clicking that column's header or pressing its
key.
_Avoid_: order, group

**Delete**:
Removing a jobs-list row from the machine that holds it: one file, or a folder
with everything under it, permanently and only once the person confirms it. A
job that may still be running is never deleted.
_Avoid_: remove, clean, trash

**Removed job**:
A job discovery no longer finds under the root because its directory or input
was deleted; the jobs list drops its row on the next scan and moves the
selection past it. The act is deleting the job; the state is that it has been
removed.
_Avoid_: gone, missing

## Modes and geometry

**Geometry energy**:
The electronic energy of one geometry of a job -- an optimization cycle, a
scan step, a conformer, an IRC point or an NEB image -- as opposed to the job's
final energy, the one result it ends at. Its relative value is quoted against a
baseline named with it: the TS for an IRC, image 0 for an NEB, the lowest
conformer or pose for an ensemble, the first geometry otherwise.
_Avoid_: per-frame energy, step energy

**Picks**:
The 1–4 ordered atoms a person selects in the geometry pane: two measure a
distance, three an angle and four a dihedral, in the order picked.
_Avoid_: selection, selected atoms

**Group**:
The geometry pane's second selection, unordered and of any size, separate from
the picks; a QM layer, a move and a written `select` spec are made of it.
_Avoid_: selection, set

**Edit**:
One pending change to a geometry's atoms in the geometry pane, made on top of
the edits before it.
_Avoid_: change, modification, nudge

**Step**:
One press of `+`/`-` on a live edit: 0.05 Å, 1°, or 5° for a dihedral,
according to what the picks name.
_Avoid_: nudge, increment, decrement

**Preview**:
The edits pending in the geometry pane, drawn in place of the job's own
geometry; nothing is written until `w` writes a draft.
_Avoid_: staged changes, buffer

**Normal mode**:
One numbered vibrational mode of a job's final Hessian, named everywhere by
ORCA's own mode number; a mode is real when its frequency is above zero and
imaginary when below.
_Avoid_: frequency, vibration

**Displacement**:
The per-atom Cartesian motion a normal mode describes and `orcamon displace`
applies: ORCA's printed vector with the mass weighting undone (`D/sqrt(m)`),
scaled to a chosen amplitude, in a chosen direction.
_Avoid_: mode vector, eigenvector

**Amplitude**:
How far the largest-moving atom travels when a mode's displacement is applied,
in angstroms; `--amplitude`, default 0.5.
_Avoid_: scale, distortion

**Direction**:
Which way along a mode a displacement moves -- the `+` or `-` sense of ORCA's
printed vector, chosen by `--direction`.
_Avoid_: sign, orientation

**Displaced geometry**:
A geometry with a mode's displacement applied -- what `orcamon displace` writes
and a draft optimizes from.
_Avoid_: distorted geometry

**RMSD**:
The root-mean-square Cartesian displacement (Å) between two geometries of the
same atoms, with no alignment -- the one number `orcamon compare` reports.
_Avoid_: drift, deviation

**Mover**:
An atom, by ORCA's number, whose per-atom displacement between two geometries
is among the largest; `orcamon compare` lists the top movers.
_Avoid_: change, delta

## CREST runs

**Provisional geometry**:
A geometry of a CREST search that is still running, drawn before the run's normal
termination; it is never a result.
_Avoid_: live result, partial ensemble

## Reactions and barriers

**Reactant complex (RC)**:
The minimum an IRC reaches in one direction from a transition state: the
species the forward reaction starts from. It is the person who says which
endpoint is the reactant, not the IRC's forward or backward sign.
_Avoid_: reagent, reactant

**Product complex (PC)**:
The minimum an IRC reaches in the other direction: the species the forward
reaction ends at.
_Avoid_: adduct, product

**Scan endpoint**:
The minimum an optimization reaches from the last step of a relaxed scan once
the scan's constraint is released. It is the reaction's reactant or product
complex only when an IRC from the transition state reaches the same minimum; a
barrier quoted from one before that is not IRC-confirmed.
_Avoid_: product side, scan product, PC

**Barrier height**:
The energy a reaction climbs from an endpoint complex to its transition state:
forward `E(TS)-E(RC)`, reverse `E(TS)-E(PC)`. The electronic barrier is the
difference of the single-point energies; the free-energy barrier is the
difference of the two species' composite free energies, plus a fixed
1 atm→1 M term.
_Avoid_: activation energy, Ea

**One-step IRC**:
An IRC run for a single step in each direction from a transition state, used
only to yield the two endpoint geometries. It is not a result and, on the
quick path, its directory is deleted once the barrier is quoted.
_Avoid_: quick IRC

**Wigner correction**:
A tunnelling correction to a TST rate, `κ = 1 + (1/24)(h·ν‡/k_B·T)²`, from the
transition state's imaginary frequency `ν‡`; the corrected rate is the
uncorrected one times `κ`.
_Avoid_: tunnelling factor

**Standard-state correction**:
The fixed 1 atm→1 M term `RT ln(RT/p)` orcamon adds once to a reported
free-energy barrier; no solvent-concentration term.
_Avoid_: concentration correction
