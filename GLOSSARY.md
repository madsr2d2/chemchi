# chemchi

The vocabulary of watching and querying ORCA, xtb and CREST jobs: how the
monitor names a job, where it stands, and what about it needs attention.

## Language

**Job**:
One ORCA, xtb or CREST calculation found under the monitored root.
_Avoid_: run, calculation

**Label**:
The path a job or a `compare` side is named by: a job's directory relative to
the root (`calc/opt1`), or a structure file's path as given; how a job is named
in the list.
_Avoid_: name, id, key

**Structure file**:
A file holding one geometry that `new` and `compare` read from the path as
given: an `.xyz` (its first frame), or a V2000 `.mol`/`.sdf` (its first record).
_Avoid_: geometry file, input file

**Stem**:
The base name of a job's input, without extension (`opt1` from `opt1.inp`);
a job's identity within its directory.
_Avoid_: name, basename

**Shown file**:
The file the job list names for a job: its log once there is one, else its
input or job file.
_Avoid_: output, filename

**Needs a look**:
A job that is not at rest: status running, quiet, queued, failed or
stopped. In the Jobs list it is the status alone, so a folder row counts only
these; `chemchi ls` also counts attention flags.
_Avoid_: interesting, flagged

**Attention flag**:
One finding about a job a person should look at, independent of its status;
a finished job may carry any number of them. The Jobs list shows flags for the
opened Job only, in its summary; `chemchi ls` lists them for every job.
_Avoid_: warning, error

**Phase**:
The stage a running job is in, read from the last recognized banner in its
output -- `SCF`, `Optimization`, `Hessian`, `IRC` or the `DLPNO triples`;
`show` and `wait` report it so a long silent stage does not look hung, and
omit it when no banner can be read.
_Avoid_: stage, step

**Level**:
The method a job's input runs at -- what `chemchi ls --levels` groups jobs by
and `show` prints: a functional and basis, a GFN method, or a level that calls
ORCA, with its solvent. It is not the program: `! XTB` is a level ORCA runs,
and `xtb` is also a program chemchi can start, so "the xtb level" is the ORCA
job `! XTB` (GFN2-xTB) and not a standalone run. Report a level in full
(`GFN2-xTB`, `B97-3c`), whatever a directory happens to be called. A
multilayer job's level reads as its layers, e.g. `QM/XTB B97-3c`.
_Avoid_: method, program, theory

**Project level**:
The level a project optimises its geometries at, as distinct from the higher
level of a single point on them.
_Avoid_: production level

**Note**:
The leading comment lines of a job's input that say what the job is for; what
`chemchi notes` shows, together with the job's Provenance lines. A draft does
not inherit its source's note, and its own is what `--note TEXT` gives.
_Avoid_: comment, header

**Provenance line**:
A leading `# chemchi` line -- `draft:`, `new:` (of a structure file, or
`new: smiles …` of a SMILES), `replace:` in an ORCA input, `crest job:` in a
job file -- that names the job a new job was made from by its
Label, followed by the geometry it used: the point (`· cycle N`,
`· structure N`, `· latest`). A draft carries its ancestors' lines, newest
first, so its lineage survives a deleted parent. When a person reorganises the
root, every such line under the root that names a moved job is rewritten to
that job's new Label with its point kept, so the lineage still resolves. A
Note's wording is never rewritten.
_Avoid_: draft comment, step

## The canonical layout

**Canonical layout**:
The target shape of a project's directories: one keeper per role in its tier,
the exploration archive beside the tiers, and nothing else inside the scope.
A pass may leave it partial -- filled roles beside empty ones -- as long as
each empty slot is visible in the role map. It is not the **Tree**, which is a
shape of the jobs list.
_Avoid_: canonical tree, clean tree

**Tier**:
A level plus a purpose, as a project's `TREE.md` declares it: the directory
that holds the roles sharing that level. A single-level project's tier names
its level and no QM region.
_Avoid_: level, folder, group

**Layer**:
One method region of a multilayer job -- QM1, QM2 or the solvent -- which a
project's `TREE.md` records in its Levels table beside the level chemchi
reports. A single-level job has one level and no separate layers.
_Avoid_: level, region

**QM region**:
The atoms a multilayer job computes at its high level, ORCA's `%qmmm QMAtoms`
set, which `chemchi input JOB` reports as a region. A tier carries a default
QM region and a role may override it; the role's effective region is its own,
else its tier's. It is not `%qmmm ActiveAtoms`, which names the atoms the
optimiser may move, nor the TS-active atoms.
_Avoid_: active atoms, QM layer, guest

**Host**:
The atoms of a multilayer job outside its QM region, whatever molecule they
belong to. A QM region that takes in some of a host molecule's residues leaves
only the rest of it as the host.
_Avoid_: framework, environment, MM region

**Role**:
One scientific place in a tier that one job fills: a job kind (`opt`, `ts`,
`irc`, `crest`, `energy` or `scan`) plus the keeper gate a job must pass, with
the parent job whose chosen geometry seeds it. Its status is empty, provisional
or final.
_Avoid_: slot, step, task

**Keeper**:
The one job that fills a role; a tidy pass promotes it into the role's
directory only after its gate passes.
_Avoid_: winner, best job, result

**Provisional keeper**:
A keeper a pass has promoted because it passes the role's gate, which the
person has not called final. It becomes final only on the person's say-so and
only once its parent role is final. A later pass may replace it with a better
passing candidate, archiving the old one and rewriting its Provenance
references; if its parent's keeper changes after it was seeded, it is marked
stale and cannot be made final.
_Avoid_: candidate, temporary keeper

**Final keeper**:
A keeper the person has called final once its parent role was final. A pass
never makes one final on its own, a stale keeper cannot be made final, and one
is replaced only on the person's explicit say-so, with the replacement left
provisional.
_Avoid_: settled result, confirmed job

**Tidy pass**:
One run of the procedure that reads `TREE.md`, inventories the root with
`chemchi`, writes a move plan, moves only after the person's explicit yes,
rewrites Provenance lines and relative references, verifies the keepers and
ends with the role map and a dated Record entry. It archives, never deletes, and
is not `chemchi clean`.
_Avoid_: cleanup, cleanup pass, canonicalisation

**Role map**:
One row per role -- tier, kind, effective QM region, status, whether it is
stale, keeper and what an empty or provisional slot still needs -- reported at
the end of a pass and written to that pass's Record entry; it says where the
next work goes.
_Avoid_: status table, summary

**Exploration archive**:
The directory beside the tiers where a pass puts the jobs no role needs --
failed or superseded attempts, throwaway checks, finished scratch scans and old
keepers -- under the name the project's `TREE.md` declares, `_explore/` by
default. A name starting with `.` is refused because discovery hides it. Its
jobs stay visible to chemchi and are never deleted by a pass.
_Avoid_: trash, bin, cleaned tree

## The jobs list

**Jobs list**:
The state that fixes a Job's place in the list apart from the terminal
drawing it, and the owner of what each row shows: a Job row's status fact --
the short status text, its status value and whether it carries Attention
flags, which the application styles with one shared rule -- and a folder
row's rollup, the most severe status kind among the jobs below it and that
kind's count, which the application words and styles. It also holds each
Job's Label and Shown file, the folder that holds it, the folders folded open,
the active Search, Sort and selection, and the mark naming the rows the pane
has yet to repaint. The Tree and the Flat list are its two shapes. It opens
on the latest-started running Job, else the Job with the newest input or log,
and follows each pass's answer until the first full pass ends -- on a
remote root, the first pass that starts after the first sync -- or the
person acts.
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
job that may still be running is warned about first, and the person may still
confirm (ADR 0053).
_Avoid_: remove, clean, trash

**Removed job**:
A job discovery no longer finds under the root because its directory or input
was deleted; the jobs list drops its row on the next scan and moves the
selection past it. The act is deleting the job; the state is that it has been
removed.
_Avoid_: gone, missing

## Modes and geometry

**Geometry pane**:
The pane of the TUI that draws the selected job's molecule, and the only one: text, in 256 colours, drawn from the shared drawing facts and the `View`. A click on it picks an atom.
_Avoid_: geometry view, viewer, canvas

**Text pane**:
The geometry pane's renderer: each cell is one braille character over a 2x4 dot grid, and a filled atom is a shaded disc in four tones, however small it is drawn -- one under a dot across is that dot. It is the whole rendering -- there is no pixel mode to switch to.
_Avoid_: braille pane, terminal renderer, text mode

**Braille cell**:
One terminal cell of the geometry pane: a 2x4 grid of dots, drawn as one braille character, that carries one depth and one colour. A dot is the pane's smallest drawn thing, and a nearer dot replaces a farther one.
_Avoid_: character cell, glyph, pixel

**Geometry energy**:
The electronic energy of one geometry of a job -- an optimization cycle, a
scan step, a conformer, an IRC point or an NEB image -- as opposed to the job's
final energy, the one result it ends at. Its relative value is quoted against a
baseline named with it: the TS for an IRC, image 0 for an NEB, the lowest
conformer or pose for an ensemble, the first geometry otherwise -- or, once a
long run has outgrown the kept history, the oldest geometry kept.
_Avoid_: per-frame energy, step energy

**Selection**:
The ordered list of atoms selected in the geometry pane (any size, highlighted
in electric cyan with atom numbers). Two measure a distance, three an angle and
four a dihedral in selection order; `]` and `g` grow it along bonds and `[`
undoes or peels it.
_Avoid_: picks, separate group

**Edit**:
One pending change to a geometry's atoms in the geometry pane, made on top of
the edits before it.
_Avoid_: change, modification, nudge

**Live edit**:
The newest edit, while the picks — and for a group move, the group — are the
ones it was made with; `e` and `+`/`-` act on it. No other edit is ever live.
_Avoid_: current edit, active edit

**Step**:
One press of `+`/`-` on a live edit: 0.05 Å, 1°, or 5° for a dihedral,
according to what the picks name, and 0.25 Å for a group move.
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
The per-atom Cartesian motion a normal mode describes and `chemchi displace`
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
A geometry with a mode's displacement applied -- what `chemchi displace` writes
and a draft optimizes from.
_Avoid_: distorted geometry

**RMSD**:
The root-mean-square Cartesian displacement (Å) between two geometries of the
same atoms, with no alignment -- the one number `chemchi compare` reports.
_Avoid_: drift, deviation

**Mover**:
An atom, by ORCA's number, whose per-atom displacement between two geometries
is among the largest; `chemchi compare` lists the top movers.
_Avoid_: change, delta

## CREST runs

**Provisional geometry**:
A geometry of a CREST search that is still running, drawn before the run's normal
termination; it is never a result.
_Avoid_: live result, partial ensemble

**Conformer search**:
The CREST job that finds a flexible partner's ensemble for an exploration, one
per partner in its pool folder `pools/<name>/`. Its identity is the inputs that determine
what it finds — the partner, its geometry, charge and multiplicity, the
solvent, the dynamics and optimisation levels, the runtype and the search
options — and not the machine that ran it.
_Avoid_: conformer run, ensemble job

**Reused search**:
A finished conformer search the plan takes as this run's ensemble because its
identity matches what the plan would derive, and, when a floor is declared,
because it holds enough conformers. No new CREST job is started for it.
_Avoid_: cached search, warm start

**Quality floor**:
The fewest conformers a conformer search must hold to be reused. Declared with
the plan; it never refuses a search that has just run.
_Avoid_: minimum, threshold

**Unverified search**:
A search whose own record of what it was asked to do is missing or unreadable,
or names an input other than its own `job.xyz`, so the plan cannot tell whether
it is the search it would derive. It is never reused.
_Avoid_: legacy search

## Reactions and barriers

**Unimolecular reaction**:
A reaction whose only reactant is one molecule (plainly, a one-molecule
reaction) — a rearrangement, elimination, ring opening, sigmatropic shift or
dissociation.
_Avoid_: intramolecular reaction, self-reaction

**Start pool**:
The starts a one-molecule Candidate may begin from: the conformers under
`pools/A` (its CREST search, its ETKDG ensemble or a supplied search's),
numbered from 1 upward as they are first read.
A Candidate grids from a shortlist of its closest distinct starts: a set that
forms a bond takes the lowest sums of its forming bonds' distances, ties by
energy, and a set that forms no bond the lowest energies. The shortlist holds
3 starts unless `--starts` says otherwise. The pool's duplicate rule counts two
starts as one when their energies are within 0.4 kJ/mol and their sorted
heavy-atom distances inside the molecule agree within 0.15 Å. Two partners
have no Start pool: each Candidate starts from its own Aligned ECs.
_Avoid_: docking pool, pose set, guest list

**Aligned EC**:
Two partners placed for one Candidate: each bond the set forms between them
held at its covalent sum + 1.2 Å, no other contact between them under the
clash limit (2.8 Å between heavy atoms, 2.0 Å with a hydrogen), then relaxed
in xtb with those distances held. It belongs to its Candidate, and it is built
from one conformer of each partner: the first takes the lowest summed-energy
pair and each next the lowest pair whose conformers no earlier start has used;
`--starts` says how many. Its strain is the fit's cost, the weighted squared
deviation of those distances plus the squared overlap of every contact under
its clash limit, and an Aligned EC whose cost is above 2.0 is marked strained
and still runs.
_Avoid_: aligned start, aligned pose, encounter pose

**Pose**:
One optimised structure of a docking job. A pair docking's pose is named by
the upstream conformers of the pair it docked, A's first: `A7 · B1, structure
3` is the third structure of the job `dock/a7-b1/`, and the pool pins its
number by `(a, b, structure)` the first time it is read (`dock/pool.json`).
The number never changes once pinned, so a late arrival takes the next one. A
standalone docking without `--labels` names its poses by side, `guest 2 ·
structure 1`. An exploration does not dock and reads no pose.
_Avoid_: guest pose, host pose, docked conformer

**Supplied pool**:
A Start pool copied from a finished conformer search the plan did not derive,
its search's origin and recipe recorded as the inputs of its **Pool record**:
a one-molecule plan's whole pool under `pools/A/`, or one partner's conformers
under `pools/<name>/` for two,
which its Aligned ECs are then built from. Its line says supplied, and never that it is the
plan's own search.
_Avoid_: imported pool, external search, stand-in pool

**Pool record**:
The one record a step keeps of a partner's pool in its `pools` section,
whatever the pool's source: `supplied`, `crest` (the step's own Conformer
search) or `etkdg` (a lone rigid molecule's ensemble). It holds the source,
that source's inputs, each frame's energy and an identity digested from the
source, the inputs and the frames file, which the reference names: a pool
whose source or inputs changed is another pool, and the reference is measured
again. A rigid partner of a pair has none; its own draft is its pose.
_Avoid_: pool provenance, ensemble record

**Reacting pair**:
Retired; a Candidate's start is an **Aligned EC** for two partners, a member of
the **Start pool** for one molecule.

**Bond**:
Two atoms of a geometry closer than 1.2 times the sum of their covalent radii
(Cordero 2008), except two hydrogens, which are bonded under 1.0 Å. An element
outside the radii table takes part in no bond, and every cutoff is strict.
One rule (`geometry.bonds`) gives the bonds the geometry pane draws, a
selection walks, and `connectivity`, `check`, `describe` and the exploration read.
_Avoid_: contact, connection

**Bond-change set**:
Every bond a step forms or breaks, between the partners or within either, or
within the one molecule, named on its atoms up to symmetry. In an exploration
its Drivers set its Coordinate grid. In a known-reaction run it is the
reaction the person asked for. For two partners
at least one bond forms between them; applied to their bond graphs it gives
the planned CGR.
_Avoid_: coordinate, reaction template, bond-change list

**Candidate**:
A Bond-change set that enumeration proposes for one or two partners: one entry
in a ranked list whose Drivers the route grids, not a prediction of a
reaction.
_Avoid_: trial, guess, option

**Consent block**:
The `consent` section of a step's `step.json`: for each of the five
exploration inputs, whether it was ever explicitly supplied in the folder, is
a known default or is unknown, and the partners whose conformer search is
accepted. It records explicitness, not a person's approval. It is not a
conformer search's recorded acceptance (`pools/consent.json`, which `crest_ok`
reads) and not the skill's approval points.
_Avoid_: approval log, mode

**One-bond scan**:
Retired; see **Coordinate grid**.

**Concerted scan**:
Retired; see **Coordinate grid**.

**Proton-transfer scan**:
Retired; see **Coordinate grid**.

**Nested scan**:
Retired; see **Coordinate grid**.

**Driver**:
A changed bond of a Candidate that its Coordinate grid moves: every formed
bond between heavy atoms, and each Transferred hydrogen. With more than two,
the grid moves the two with the largest change from its start,
and the rest are Consequences for that grid. A set that forms no bond drives
its broken heavy-atom bond or bonds with the largest change.
_Avoid_: scanned bond, active bond

**Driver set**:
The atom pairs a Candidate's grids drive, read without geometry: each
Transferred hydrogen by its H, acceptor and donor, each formed bond between
heavy atoms by its pair, and, when the set has neither, its broken bonds
between heavy atoms. A plan grids one Candidate per Driver set: the one that
breaks the weakest bonds, then the lowest rank. Another Candidate with that
set reads `same Drivers as c<N>` (ADR 0071).
_Avoid_: reaction coordinate, scan set

**Consequence**:
A changed bond of a Candidate that is not a Driver. It is never driven and
relaxes freely as the drivers move.
_Avoid_: passive bond, follower bond

**Transferred hydrogen**:
A hydrogen that a Candidate's set both breaks from one atom and forms to
another. It is one Driver whose axis moves both its bonds together: the H
leaves its donor as it reaches its acceptor, since driving the formed bond
alone can pull the two heavy atoms together with the H still bridging them.
_Avoid_: proton (unless charge is meant), H shift

**Coordinate grid**:
The relaxed xtb surface over a Candidate's one or two Drivers from one start
(an Aligned EC for two partners, a member of the Start pool for one molecule):
an approach axis from the start's distance to the covalent sum + 0.3 Å, and a
Transferred hydrogen's axis that moves the H···acceptor distance from the
start's to the H–Y covalent sum while the donor–H distance moves from the
start's to its broken target, 1.6 × its covalent sum (never past the start's
H···acceptor distance; an H–H donor keeps that distance), in steps of about
0.15 Å. It is built from a scan of the outer axis and one scan of the inner
axis per row. A grid with a Transferred hydrogen that ends with no Found
saddle is scanned once more with each donor end at the start's
H···acceptor distance, and its guesses run after the grid's own.
For two partners a grid belongs to its Aligned EC's Candidate and is shared
with none. It stops early once a whole row lies above the Energy ceiling plus
the guess margin plus a further margin.
_Avoid_: 2D scan, PES scan, nested scan

**Found saddle**:
A verified saddle whose IRC ends differ in a bond and, in a run with no
solvent, neither of whose ends is an ion pair (two fragments with opposite net
formal charge, read by RDKit bond perception at the system's charge). Ylides,
zwitterions and ends RDKit cannot perceive still count. Only a Found saddle
ends its grid's guesses, and only a grid with none gets the long-donor rescan.
_Avoid_: hit (a hit is a Found saddle of the grid's own Candidate)

**TS guess**:
The highest point on a Coordinate grid's lowest path, from its start to the
points where every Driver is formed (the bottleneck path): the geometry an
OptTS attempt starts from. A grid gives up to three guesses, tried in turn
until a Found saddle passes the gate: a saddle with no change, or a gas-phase
saddle with an ion-pair end, does not end the grid. After a failed attempt the next guess is
the highest point of the path with every earlier guess and its neighbours
blocked. A grid with no such path, or whose highest point is its start, gives
no guess. A TS-active stage that fails retries once from the next point along
that path on the product side.
_Avoid_: transition-state candidate, peak geometry

**TS-active OptTS**:
The first OptTS stage: `OptTS Freq`, `Calc_Hess true`, `MaxIter 100`, with
`TS_Active_Atoms` and `Hybrid_Hess` over the answering Candidate's atoms. The
active set widens ORCA's bond detection around those atoms, so a long forming
bond becomes an internal coordinate rather than a non-bonded contact, and the
Hessian is taken over those atoms alone, so the host's soft modes never enter
its curvature. Its surface is modified (a model Hessian for the rest) and its
in-job `Freq` is skipped: it is a guess, not a saddle, and it is not a gate.
_Avoid_: constrained OptTS, first OptTS

**full OptTS**:
The second OptTS stage: `OptTS Freq`, `Calc_Hess true`, `MaxIter 300`, with no
active-atom limit and the exact Hessian of every atom, starting from the
TS-active stage's geometry. The gate reads it, and only its frequencies are
quoted.
_Avoid_: free OptTS, second OptTS

**Verified**:
A saddle with one imaginary mode whose IRC ran with both ends minimised and
identified; a second imaginary mode, however soft, leaves it unverified. It
says nothing about which reaction it is; the IRC ends do. The route's IRC
stops at a 10-step cap, its ends minimised from there; one that barely left
the TS runs once more on its short direction(s) with tight thresholds and a
larger initial displacement before the verdict, which combines the retry's
direction(s) with any direction already resolved. Nor does the verdict say
the IRC that stands was sound: a retry that hit its MaxIter while still short
(`irc_not_converged`), an IRC that still barely left the TS (`irc_short`),
and an OptTS converged on ORCA's relaxed rule (`ts_relaxed`) leave the saddle
verified and are flagged on the species its route reaches.
_Avoid_: confirmed, validated

**Hit**:
A saddle whose IRC ends are the reaction of any Candidate whose guess is that
saddle -- its grid's answer, or a guess the merge folded into it -- up to
symmetry. A verified saddle that is not a hit is still in `pot status` as
another reaction.
_Avoid_: match, success

**no peak**:
A Candidate's stage when every grid it has, a shared one included, has
finished and none gave a TS guess. A Candidate whose grids the early stop
cut, or whose guesses lie above the Energy ceiling, reads "above the
ceiling" instead. It never means barrierless.
_Avoid_: barrierless, no barrier

**Charge separation**:
A molecule's formal-charge separation: the sum of its atoms' absolute formal
charges, with every bond between two atoms of opposite charge counted as
neutral, so a dative or resonance pair such as `[N+]–[O-]`, `[C-]#[O+]` or
`[B-]–[N+]` adds nothing. It is not the net charge: an anion that keeps its
−1 has separation 1, while a neutral molecule with a remote `[C-]` and `[O+]`
has separation 2. A product is kept by an Enumeration only when its charge
separation does not exceed the partners' own, read the same way, with one
exception: with a solvent, a set forming and breaking at most one bond each
may add one closed-shell heteroatom `(+1, −1)` pair inside one molecule (a
stabilised zwitterion, such as an oxocarbenium alkoxide). From partners with
no separation of their own, a pair split over two fragments is an ion pair
and is never proposed (ADR 0078).
_Avoid_: over-valent, formal-charge count

**Enumeration**:
Proposing every Bond-change set within a bound on how many bonds form and
break — for two partners at least one bond forms between them, for one
molecule a set may form none — keeping those whose products are valid
molecules and whose Charge separation does not exceed the partners' own: for
two partners, counting symmetry-equivalent sets once; for one molecule every
symmetry image is its own Candidate.
_Avoid_: template search, reaction prediction

**Search region**:
The atoms a person allows to change bonding in an enumeration: every bond a
Candidate forms or breaks has both its atoms in it, and a heavy atom in it
brings its own hydrogens. Built from the region atoms of the `describe` sites
chosen to react: a site's own heavy atom, and the whole group for a group that
opens. Optional; without one every atom may change, and a small molecule needs
none.
_Avoid_: reactive atoms, reacting pair, active site

**Energy ceiling**:
The highest barrier, against the step's reference at the xtb level, in kJ/mol,
that the search looks for. A TS guess lies above the saddle OptTS reaches from
it, so OptTS starts for a guess up to the ceiling plus a guess margin; a guess
above that is listed, not run. It also sets where a Coordinate grid stops
early. It no longer judges a product's energy.
_Avoid_: cutoff, threshold, filter

**Reaction folder**:
The folder an exploration writes, named for the two partners or the one
molecule: a step. Its one document, `step.json`, holds the partners (each
with its role, substrate or catalyst), the ranked Candidates, the Consent
block, each partner's Pool record, the plan, the reference every saddle is
measured from and the parent step. The plan names the Candidates it was made
from and the reference the pools it was read from, so a changed input drops
them. Beside it are the partners' pools (`pools/A` and `pools/B`, one source
each: a CREST search for a flexible partner, a lone rigid molecule's ETKDG
ensemble, or a supplied search), for two partners each Candidate's Aligned ECs under
`starts/`, and one grid folder per start and Driver list under `grids/` (its
one record `grid.json`, its outer scan, one folder per row, the full OptTS,
one IRC and both minimised ends). It holds no view of its own: `pot status`
reads it.
_Avoid_: project folder, run folder

**Seed set**:
What a reaction run hands over for refinement. For each distinct TS, its
start, the TS, and its IRC ends, all at the xtb level. Not a result.
_Avoid_: results, final geometries

**First step**:
An exploration step with one end in the reactants: the step itself makes the
partners' own reaction. `pot status` ranks first steps apart, and a step
between two products or two unrelated species is not one.
_Avoid_: primary reaction, entry step

**Later step**:
An exploration step with one end in a species another connected step already
reaches. Connection is read through chains, so a later step's own later step
is still connected. Its start is not the partners, so `pot status` prints its
IRC-local barrier and no height from the partners, with `Later step` as a mark.
_Avoid_: secondary reaction, downstream step

**Not connected**:
An exploration step neither end of which is the reactants or an end of a
connected step. It is a saddle between two minima the partners' reaction
network does not link, so its route is not one the partners can take:
`pot status` prints its IRC-local barrier and no height from the partners, with
`Not connected` as a mark.
_Avoid_: unrelated reaction, side reaction

**Ranked saddle**:
A verified First step with a finite height above the step's reference, in
the `ranked` list of a step's `pot status`. Every saddle of a step, ranked
or not, is numbered from 0 in one order by its height above the step's
reference (ties by its IRC-local barrier, then the TS energy, then the grid
name); a saddle with no such height -- a Later step, a Not connected saddle,
a null height -- comes after every one with a height, in the same tie order.
The number is its `ts`: `ts-00` is the lowest, with any quality flag beside
it, and for a Later step, Not connected, unverified, H-atom-lost or
no-change saddle, listed under `unranked`, why it has no rank. The number is
provisional until the step is pruned, when it names the saddle's `ts-NN/`
folder.
_Avoid_: rank (a Candidate's), global saddle order

**Pruned step**:
A finished step that `pot prune` cut down to what it found: its step
document, partners and pools, and every saddle the gate passed (verified,
flagged or not) in its own `ts-NN/` folder holding its `full/` and `irc/`,
numbered as the Ranked saddles are and the other kept saddles after them.
Its grids, starts and scratch files are gone; every grid's record lives on
in the step document, so `pot status` and `pot species` read it as before,
and a rename map takes each old `grids/<name>/...` path to its `ts-NN/`.
A pruned step is final: a wider search is a new step folder.
_Avoid_: archived step, cleaned step

**Reactant complex (RC)**:
The minimum an IRC reaches in one direction from a transition state: the
species the forward reaction starts from. The person says which endpoint is
the reactant, not the IRC's forward or backward sign — except in a
reaction run, where the reactant is the end at which fewer of the set's
formed bonds are bonded, and on a tie the end whose formed bonds are farther
apart.
_Avoid_: reagent, reactant

**Product complex (PC)**:
The minimum an IRC reaches in the other direction: the species the forward
reaction ends at. On a multilayer host without an IRC, it is the minimum an
all-free descent reaches from the first point past the ridge on the product
side of the relaxed scan; it is the reverse barrier's endpoint, labelled not
IRC-confirmed, and it shares the transition state's host framework rather
than one found by a host search.
_Avoid_: adduct, product

**Candidate site**:
a symmetry class `describe` lists (the atom's orbit in the bond graph, named by
its smallest atom — the enumeration's own class): every atom of the class, all
its roles (strong nucleophile, weak nucleophile, electrophile, H donor, H
acceptor, radical) with their environment phrases, its catalogue group, its
formal charge, its role's Fukui index when `--fukui` runs xtb, and each flag
with its reason. A strong nucleophile can act in the protomer as drawn; a weak
one (a neutral alcohol or ether O) needs deprotonation or activation first,
which a workflow that never changes the protomer cannot do, so it is flagged
"weak nucleophile only". A site with no role but H acceptor is flagged "H
acceptor only".
_Avoid_: reactive centre, hot spot

**Condensed graph of reaction (CGR)**:
The reactant and product complexes' bond graphs as one graph: its nodes are
the atoms, labelled by element, and its edges are the bonds, marked kept
(when both complexes hold it), formed (only the product) or broken (only the
reactant). Two CGRs are the same reaction when an isomorphism carries one
onto the other, labels and all, so symmetry-equivalent atoms count as the
same. Bond orders, charges and stereochemistry are not in it. The CGR read
from an IRC's endpoints is the observed one; a Bond-change set applied to the
partners gives the planned one.
_Avoid_: reaction fingerprint, bond-change list (the Bond-change set is the plan, not the observation)

**Miss stage**:
The one step a benchmark run stopped at when it did not reach the Level's
answer: job failed, built failed, no barrier, gate failed, endpoints failed or
another reaction, where another reaction includes reaching a sibling entry's
reaction rather than the one planned, job failed names the job and the reason
it died, and the wall-clock limit is a row of its own.
Barrierless, product reached and no stable product are not miss stages: they
are the Level's answer.
A run's stage is the most advanced any of its encounter complexes reached, so
a run that stopped at one EC's gate is still scored from another EC that
reached a TS.
A benchmark table's `not finished: <job> (<status>)` is not a miss stage and
not in the list: it is the line for an encounter complex whose furthest job is
running or was killed, so nothing has ended it yet, and the scorer never sees
it.
_Avoid_: failure kind, error stage

**Level's answer**:
What the exploration's level (GFN2-xTB, with its solvent) says about a
planned reaction, as a benchmark run ends: a TS whose IRC is the planned
reaction (hit), the pair reaching the planned product with no barrier
(barrierless, product reached), or a product that is not a minimum at that
level (no stable product). It is a correct verdict even where the reference
gives a barrier; every other end is a chain failure, to be fixed or filed.
No barrier is not one: the chain does not confirm the product there.
_Avoid_: correct result, success (a level's answer may disagree with the reference)

**Pair view**:
Two jobs drawn in the one geometry pane for picking, each in its own
numbering; read-only apart from the picks.
_Avoid_: split pane, two panes

**Scan endpoint**:
The minimum an optimization reaches from a step of a relaxed scan once the
scan's constraint is released. It is the reaction's reactant or product
complex only when an IRC from the transition state reaches the same minimum,
or -- on a multilayer host -- when it is the product-side descent minimum the
multilevel TS procedure names the PC. A barrier quoted from one before that is
not IRC-confirmed.
_Avoid_: scan product; "product side" as a name for the minimum (the scan's
direction is fine); PC for any scan endpoint but the multilevel product-side
descent minimum

**Barrier height**:
The energy a reaction climbs from an endpoint complex to its transition state:
forward `E(TS)-E(RC)`, reverse `E(TS)-E(PC)`. The electronic barrier is the
difference of the single-point energies; the free-energy barrier is the
difference of the two species' composite free energies. In a reaction run,
an exploratory barrier from the geometry-tier jobs themselves is reported only
for a Seed set, and is always labelled exploratory. An exploration's headline
is not this local barrier: it is E(TS) − E(separated partners), and the
IRC-local `E(TS)-E(RC)` stands beside it, labelled as such.
_Avoid_: activation energy, Ea

**Round**:
One pass of a TS search on a multilayer host: a relaxed scan of the reaction
coordinate, an `OptTS` with only the QM region free, and an `Opt` with only
the host free. One round is the rule; a second runs only when the first lost
the saddle.
_Avoid_: alternation, iteration, cycle

**Partial Hessian**:
A Hessian computed with some atoms frozen, from `3n+1` gradients for the `n`
free atoms rather than `3N+1` for all of them. It describes a saddle of the
frozen system, never a result.
_Avoid_: guest Hessian, frozen Hessian

**Host share**:
The fraction of a normal mode's squared displacement that falls on host atoms;
the rest is the QM region's share.
_Avoid_: host character, host amplitude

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
The 1 atm→1 M change of a free-energy difference, `Δn · RT ln(RT/p)`, with
`Δn` the change in the number of species: each species' G at 1 M is its G at
1 atm plus `RT ln(RT/p)`. Zero for a Barrier height, whose RC, TS and PC are
one species each; no solvent-concentration term.
_Avoid_: concentration correction

## Pots and campaigns

**Pot**:
A named reaction study directory holding a `pot.json` document (a directory
holding an older `pot.toml` or `campaign.toml` is refused). A Pot is
the one exploration interface, for a single step (a one-step Pot) and for a
multi-step mechanism search: its document records optional Conditions, an
optional Target, its registered CREST state or supplied jobs, and the typed
preparation edges declared or inferred between them. Its steps are not
listed: each folder under the Pot holding a `step.json`, at any depth, not
inside another step and not in a hidden folder, is one of its steps, so a
step moved out of the Pot leaves it and a copied Pot keeps to its own steps.
Managed via `chemchi pot`: `pot propose` writes a step's Candidates, `pot
ts` plans one step (stopping there with `--plan-only`) and searches it, and
`pot species` and `pot status` read it. `pot add` registers a job and walks
its recorded provenance to the step it came from, adding the job ancestors it
finds inside the Pot directory; one outside it is named, never added. A
step's `parent` section (the step it starts from and that species' id)
derives its `add_partner` or `drop_fragment` edge.
_Avoid_: workspace, project, session

**Pot step**:
A Reaction folder under a Pot, found by its `step.json`: `pot ts` and `pot
species` act on one, and the Pot's queries read it as a member. Not a **Step** (an
edit press) and not a **First step** or **Later step** (a reaction found inside
one Pot step's network).
_Avoid_: step (alone, for this meaning), exploration, explore run

**Conditions**:
The reaction environment stored in the optional `conditions` section of
`pot.json`: `solvent`, `temperature_k` (default `298.15`), acid-base `medium`
(`acidic`, `neutral`, or `basic`), optional `ph`, named `reagents` (each a
SMILES or job path with an optional role tag such as `substrate`, `reagent`,
`catalyst`, `acid`, `base`, or `solvent`), and an optional custom conjugate
reference pair (`acid_ref`, `base_ref`, `ref_pka`) for isodesmic proton-transfer
thermodynamics.
_Avoid_: settings, config, environment

**Target**:
What a Pot is looking for, stored in its document: either a Motif
or an exact SMILES. An exact SMILES of one molecule is found as that molecule
in any fragment of a species; one of several molecules (written with `.`) is
the whole species. A Pot has at most one Target at a time.
_Avoid_: goal, query, search

**Motif**:
A substructure a Target names, as a `describe` catalogue name or a SMARTS,
matched against a species' perceived structure in any of its fragments and at
any charge the pattern allows.
_Avoid_: pattern, fragment, functional group (for a SMARTS the catalogue does not hold)

**Target species**:
A verified species of a Pot's explore members that its Target picks out:
it holds the motif, it holds the one-molecule exact Target as a fragment, or
it is the exact several-molecule species.
_Avoid_: hit, match, result
