# Changing a geometry and selecting atoms

## Contents

- Changing a geometry
- Escaping a saddle
- Selecting atoms

## Changing a geometry

`chemchi edit JOB --rotate-bond I J DEG -o new.xyz` writes a copy of the job's
geometry with one side of the bond I-J turned so that every dihedral across it
grows by DEG degrees; `--set-dihedral A B C D DEG` and
`--set-distance I J ANGSTROM` set one value instead. The smaller side moves
(`--move ATOM` picks the other), the output names how many atoms moved — QM
and environment on a multilayer job — and the closest new contact, and an
existing file is never overwritten. It refuses atoms that are not bonded, a
bond in a ring, and an edit that makes a new bond. Pass
`--allow-new-bonds` only when the person asked for that contact. A bond here is
shorter than 1.2 × the sum of the two atoms' covalent radii (C–C 1.82 Å, C–H
1.28 Å, O–H 1.16 Å, C–S 2.17 Å), and two hydrogens closer than 1.0 Å count
too, so a hydrogen bond or a long transition-state bond is not one.

`chemchi edit JOB --move-group SPEC --away-from SPEC --by D --draft DIR` (or
`--until-clear X`) moves a group rigidly away from the centre of other atoms.
When the person says "move the selected substrate" out of or away from
something, take the group from `chemchi view`'s `as select` line; ask which
atoms to move away from when it is not clear, and for a guest in a cavity use
the far rim's atoms, whose centre lies on the cavity axis (one rim atom would
point through the wall). Prefer `--until-clear X`: it moves by the smallest
amount that leaves nothing outside the group closer than X Å and names the
atoms it passes on the way. `--by D` is signed, and a negative distance moves
toward the reference. Write a draft and show it; report the move, the `passed`
atoms, the closest new contact and any new bond. It is refused when the group
is bonded to the rest (a rigid move would stretch the bond), when the
reference is inside the group, and when the two centres are under 0.1 Å apart,
and a move that makes a new bond is refused unless the person asked for that
contact.

`--set-angle A B C DEG` sets the angle at B: one arm turns about B,
perpendicular to the plane of the three atoms, so every bond keeps its length.
`--set-angle` is refused when B is not bonded to both A and C (the message
names the bond angle of those three atoms when there is one), when both arms
are in a ring, and when the atoms are in a line. `--draft DIR` in place of
`-o FILE` writes a new job: `DIR/<stem>.inp` is the job's input with its
geometry line pointing at `DIR/<stem>.xyz`, nothing else is copied (a file the
input names beside the old one is reported), the new input is checked as
`chemchi check` would, and the draft is shown in the person's TUI unless
`--no-focus`. A check error exits 1 and keeps the files. `--replace` in place
of `--draft` rewrites the source job's own geometry instead: an inline
`* xyz` block is rewritten in the input, a `* xyzfile` input keeps its file
line and overwrites the file that line names, the input's own `!` lines stay,
and the old input and geometry are kept as `.bak` (the first backup is never
overwritten). It needs an explicit `--yes`: ask the person before replacing
the seed, and pass `--yes` only after their explicit yes.

`chemchi displace JOB --mode N` writes the geometry pushed along normal mode N
as XYZ, to stdout or to `-o FILE` (an existing file is refused): the mode's own
printed vector with the mass weighting undone (`D/sqrt(m)`), scaled so the
largest-moving atom travels `--amplitude` angstroms (default 0.5), in the
direction `--direction +` or `-` names. The mode is imaginary or real, by
ORCA's own mode number. A transition state's imaginary mode is its reaction
coordinate: `--draft DIR` writes a new checked job from the displaced geometry
— `DIR/<stem>.inp` and `DIR/<stem>.xyz`, ready for `chemchi run` — with
`--keywords` to set its `!` line (the written line must run an optimizer, so a
draft that only recomputes a frequency is refused; without `--keywords` the
source's own `!` line is kept). The draft is shown in the TUI unless
`--no-focus`. Or displace to a file and `chemchi derive` a job from the result
yourself.

`chemchi connectivity JOB` lists the bonds a run formed and broke, from the
first geometry the output printed to the latest (or `--cycle`, `--step`; an xtb
optimisation's per-cycle geometries come from its `xtbopt.log`); on
an IRC or NEB, `--point N` compares the TS (image 0) with point N. Run it
after an optimization or a scan and before trusting the result: a bond nobody
asked for is the costliest mistake a run can hide. Distances are given before
and after, so a bond that only crossed the threshold is visible as one.
`--list` also prints every bond of the geometry it compared, with its distance:
use it to see a geometry's chemistry instead of measuring pairs one by one.

`connectivity` also reads the bond orders the run printed, where they belong
to the geometry it compared: ORCA's Mayer block (some geometries only, often
the first cycle, and only the QM region of a multilayer job) or xtb's `wbo`
file for the run's own optimized geometry. A `weak` pair is bonded by distance
with an order under 0.5; a `partial` pair is not bonded by distance but has an
order of at least 0.2 — often a forming or breaking bond. A pair the block
omits counts as 0.0 between the atoms it covers (ORCA prints only orders above
0.1), and `select` appends the order to every unclean cut row. In a transition
state, judge a bond by its order as well as its distance.

When the person asks for a change ("rotate this bond 60 degrees", "set this
distance to 2.1", "open this angle to 100"): run `chemchi view`. If it prints
a `note`, the atoms they picked do not make the edit they seem to: tell them
what the note says, including the bond angle it names, and ask how they want
to go on. The note is about a rigid `edit`: a relaxed scan of the same
coordinate goes ahead as asked. Otherwise run
its `as edit` line with VALUE and DIR filled in, DIR a new directory beside
the job named for the change. `chemchi edit --draft`
writes the job, checks it and shows it in their TUI: report the check's
findings and any file it says the draft lacks. Start it with `chemchi run DIR`
only when they say so, and follow it with `chemchi wait`; after the run,
`chemchi connectivity` says what it did to the bonds. If `chemchi edit` cannot
make the change, say so and ask. Coordinates come from chemchi: a hand-made
rotation is where sign errors and wrong atom numbers come from.

Copy this checklist and keep it up to date:

    Geometry change:
    - [ ] view: read its note, if any, and ask about it
    - [ ] run the as edit line with VALUE and a new DIR
    - [ ] report the check's findings and any file the draft lacks
    - [ ] run DIR only when the person says so, then wait
    - [ ] connectivity on the result before trusting it

## Escaping a saddle

A finished `OptTS Freq` job with one imaginary mode is a transition state. When
the person wants to leave the saddle and reoptimise, displace along the
imaginary mode and reoptimise from the job's own Hessian, in one command.

`chemchi freqs JOB` lists the imaginary modes, most negative first; take the
one that matters (usually the only one) and its ORCA mode number N.

```
chemchi freqs JOB --mode N              # the atoms the imaginary mode moves most
chemchi displace JOB --mode N --direction + --amplitude 0.5 --keywords "! B97-3c Opt Freq TightOpt" --draft DIR --inhess JOB
```

`--direction +` moves one way along the reaction coordinate and `--direction -`
the other; try `+` first. `--inhess JOB` reads the finished job's own
`<stem>.hess` as the seed Hessian, so the reoptimisation starts from the
saddle's curvature, and the source's `Calc_Hess` and `inhess` lines are removed.
`--keywords` sets the reoptimisation's `!` line and must run an optimizer. The
draft is checked and shown in the person's TUI unless `--no-focus`. Report the
check's findings and the files it wrote, and start it with `chemchi run DIR`
only when the person says so, then `chemchi wait`.

## Selecting atoms

When the person says "the selected substrate", "this fragment", "these
groups" or means a set of atoms rather than one, run `chemchi view` first.
Take the `as select` line it prints — the group's atoms, or the picks when
the group is empty — and add the steps that turn it into the set they mean:
`--molecule` for the whole molecule an atom sits in, `--side I J` for the
substituent on J's side of the bond I-J, `--within R` or
`--within-molecules R` for every atom, or every molecule, within R Å of the
set, and `--hydrogens` to complete it. The steps apply in the order they are
written, starting from the empty set. Before using a group as a QM or xtb
layer, add `--clean-cuts`: it grows the group until every bond it cuts is a
single C-C bond outside a small ring, at least 1.45 Å long, where a link atom
is safe.

In the geometry pane the **picks** are the 1-4 ordered atoms a plain click or
`s` adds by number; the **group** is a second, unordered selection of any
size, drawn tinted amber, that a change moves or calculates as one piece.
Ctrl+click adds or removes one atom in the group and leaves the picks alone.
`]` grows the group by one bond, starting from the picks when it is empty, and
`M` makes it the whole molecule(s) the group or the picks sit in. `[` undoes
the last `]` or `M`, exactly; with nothing to undo it removes the group's
outer layer, so repeated `[` shrinks it one shell at a time. `g` moves the
picks into the group, or out when every one of them is already in it, and
clears the picks. `escape` backs out one layer at a time: the newest pending
edit first, then a pending change to a multilayer job's QM region, then a
running animation, then the picks, then the group.
Selection walks exactly the bonds the pane draws, with the same bond rule as
`edit` above.

`chemchi select` reports the `cuts` and `electrons` rows and prints a ready
`as focus` line. Read the cut bonds and their reasons — `hydrogen`, `metal`,
`not C-C`, `ring` (a bond on a ring of at most 8 atoms), `short C-C` (under
1.45 Å: a double or aromatic bond) — and
when a cut is not clean say what it is and ask before using the group as a
layer: the boundary changes the chemistry. The `electrons` row counts the
neutral atoms plus one hydrogen cap per cut bond and gives the parity at
charge 0; the charge is the person's to supply. Show the group with the `as
focus` line (`chemchi focus JOB --group SPEC` with the same geometry
flags), and use `--save NAME` to keep a group the
person names and `--name NAME` to add it to a later selection. `--list` shows
this job's saved selections with their ranges and flags one saved for a
geometry with other elements or another atom count; `--delete NAME` removes
one. Saved selections live under `$XDG_STATE_HOME/chemchi/selections/` (default
`~/.local/state/chemchi/`), keyed by the job, never in a job directory;
`select` exits 0 whatever the job's status, like `edit`. Atom lists come from
the walks in `chemchi select`: a hand-made list is where wrong atom numbers
come from.
