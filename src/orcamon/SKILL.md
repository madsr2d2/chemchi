---
name: orcamon
description: Monitor and inspect ORCA quantum-chemistry jobs (running or finished) from the terminal -- status, convergence, energies, geometries, frequencies, errors, and waiting for a job to finish -- and see what the person is looking at in their orcamon TUI. Use instead of grep/tail/cat on ORCA .out files. Use it FIRST whenever the person refers to what is on their screen ("this", "these atoms", "the bond I picked", "what am I looking at", "the model I'm viewing", "show me"): run `orcamon view`, and use `orcamon focus` to put something in front of them.
---

# orcamon: ORCA jobs from the command line

`orcamon` reads ORCA inputs and outputs and answers in a few bounded lines.
Use it instead of `grep`, `tail` or `cat` on `.out` files. Those files run to
hundreds of MB and are easy to misread: a multilayer job prints several
energies per geometry, a relaxed scan restarts its cycle count at every step,
and an output ending "ORCA TERMINATED NORMALLY" can still hold an
unconverged optimization.

A JOB argument is a job directory, a `.inp`/`.out` file, or part of a job's
label as `orcamon ls` prints it. Several matches are refused, with the
candidates listed. Exit 2 means "name it more precisely", so do not pick one
yourself. Commands look under `--root` (default: the current directory).

## Start here

```
orcamon ls --attention        # every job that needs a look, and why
orcamon files JOB             # what its directory holds, one line per kind
orcamon show JOB              # one job: what it is, where it got, what is wrong
```

Use `orcamon files JOB` instead of `ls -l` or `du` on a job directory: a
numerical Hessian's thousands of displacement scratch files are counted in a
handful of lines, and no scratch name is printed.

In `ls`, PROGRESS `cyc 41/200` is cycle 41 of at most 200 (MaxIter), and
`step 4/15·7` is scan step 4 of 15, cycle 7 within it. IMAG counts the
imaginary modes of the job's final frequencies: `0` means none, `-` means
there are no final frequencies. `ls` exits 1 when any listed job is failed or
stopped. That is information about the jobs, not an error in the command.

Read the plain text yourself. Add `--json` when a program parses the output.
Each command then prints one JSON document with a `schema` key; units are in
the key names (`_eh`, `_kj_mol`, `_s`), and `attention` is a list of
`{code, message}`.

## Status

| status | means | look next |
|---|---|---|
| `running` | alive (or output still fresh when liveness is unknown) | `orcamon conv JOB` |
| `stalled?` | alive, but the RMS gradient has stopped improving | `orcamon conv JOB`, `orcamon energies JOB` |
| `quiet` | liveness unknown and no output for a while; could be a long silent step | `orcamon tail JOB` |
| `queued` | the scheduler has it pending | nothing yet |
| `finished` | ORCA terminated normally. It does NOT mean the result is good: read the flags | the flags |
| `failed` | ORCA printed an error | `orcamon errors JOB` |
| `stopped` | gone without a termination line (killed, time limit, lost node) | `orcamon tail JOB` |
| `not run` | an input with no output | `orcamon input JOB` |

A job `orcamon run` started records its process, so where liveness cannot tell
(`liveness: pidfile` in `show`), a job whose process is gone reads `stopped`
rather than `running`. `liveness: pidfile` speaks only for the run
`orcamon run` started; if the person restarted the job some other way,
ask them before reporting it stopped.

An xtb or CREST run beside the ORCA jobs is a job too, found and listed the
same way; `show` says which program wrote the log. A finished CREST run's
ensemble is a path like an IRC or an NEB: `energies` is one row per
conformer with its dE from the lowest, and `geom --point N` is conformer N
(1 is the lowest). A run found without a log carries the `no_log` flag: its
status comes from its process and the age of its newest program file, not
from a termination line, so do not report a result from its files alone.

## Attention flags

| code | means | look next |
|---|---|---|
| `failed` | ORCA error, first error line quoted | `orcamon errors JOB` |
| `stopped` | ended without a termination line | `orcamon tail JOB` |
| `stalled` | gradient not improving | `orcamon conv JOB --last 30` |
| `quiet` | no output for a long time | `orcamon tail JOB` |
| `opt_not_converged` | hit MaxIter (a scan names the step) | `orcamon conv JOB`, `orcamon energies JOB` |
| `scan_incomplete` | a relaxed scan terminated normally before its last step | `orcamon energies JOB`, `orcamon tail JOB` |
| `irc_not_converged` | an IRC direction hit MaxIter before reaching a minimum | `orcamon energies JOB` |
| `ts_hessian` | a TS search whose Hessian does not have exactly one negative eigenvalue | `orcamon conv JOB` (neg eig column) |
| `ts_imaginary` | final frequencies of a TS with other than one imaginary mode | `orcamon freqs JOB` |
| `minimum_imaginary` | final frequencies of a minimum search with an imaginary mode | `orcamon freqs JOB` |
| `qm2_errors` | the low-level (QM2) region's calculation reported errors | `orcamon errors JOB` |
| `hessian_incomplete` | a numerical frequency did not finish: no frequencies were produced | `orcamon errors JOB` |
| `no_log` | an xtb or CREST run found without a log: its status comes from its process and file ages | `orcamon show JOB` |

Imaginary modes are counted and never excused as "small". Whether a
-15 cm⁻¹ mode matters is a chemistry judgement, so report it and let the
person decide. Frequencies from a Hessian computed mid-optimization are
shown as `(Hessian at cycle N, not the result)` and raise no flag.

## Looking closer

```
orcamon conv JOB --last 20     # convergence per cycle; * marks a criterion met
orcamon energies JOB           # energy per cycle, or the scan profile per step
orcamon freqs JOB              # imaginary modes, then the lowest real ones
orcamon input JOB              # run types, method, spin per layer, solvation model, QM/active groups, constraints, Hessian source
orcamon errors JOB             # error lines with context (--context N widens it), QM2 error count
orcamon geom JOB > latest.xyz  # the latest geometry as XYZ
```

On a multilayer (QM/MM, QM/XTB, ONIOM) job the energy is the combined total,
labelled `QM/QM2`, never the high-level region alone.

`orcamon snapshot JOB -o view.png` renders the geometry to a PNG for a person
to look at (needs the `images` extra). It is for showing someone a structure,
not for answering a question about it.

`orcamon freqs JOB --mode N` names the atoms that move most in mode N — ORCA's
mode number, imaginary or real — each with its displacement relative to the
largest (`--top K`, default 8). Use it to say in words what a mode does.
`orcamon snapshot JOB --mode N -o file.png` draws any of those modes for a
person.

`orcamon measure JOB I J [K [L]]` gives the distance (2 atoms, Å), angle (3)
or dihedral (4, degrees, IUPAC sign) between atoms by ORCA's 0-based numbers
— the ones the TUI labels — on the latest geometry or on the one `--cycle`,
`--step` or `--point` names. Use it rather than computing from `orcamon geom`
output yourself.

`orcamon geom` takes a cycle, or a scan step and its cycle. ORCA does not
print coordinates for every cycle. When the one asked for was not printed,
the command exits 2 and names the nearest earlier cycle that was. Report
that; do not quietly use the other geometry in its place. A job that prints
no coordinates at all (ORCA's SOLVATOR writes its cluster to a file) gives the
geometry file the log names, or else its input geometry. The XYZ comment line
and the pane title say which, so report it as that file, not as a cycle.

On an IRC or NEB job, `orcamon energies JOB` is the path, one row per point:
the dE is from the TS (IRC) or from image 0 (NEB), and an IRC row carries its
monitored internals. `orcamon geom JOB --point N` gives one point's geometry:
N is the signed IRC point (0 is the TS, negative is backward) or the NEB
image. An NEB path is the CURRENT one: ORCA rewrites it every iteration.

## Waiting

```
orcamon wait JOB --until done
```

`done` means finished, failed or stopped; `finished` means ORCA terminated
normally. The exit code follows the status only, so a job can finish, exit
0 and still carry a flag: read the flags in the summary `wait` prints.
Waiting blocks and polls. Its default timeout sits below a 10-minute
tool-call ceiling. On timeout it exits 4 and prints where each job stands.
To wait longer, run the command in the background and let its exit wake you.
Never loop `sleep` and `tail` against the output. The conditions are listed
in the reference below. `--until change` returns on a new status or a new
flag.

## The log is for monitoring

Energies and frequencies here are read off the live log: they are for
watching and triage. A number a project will quote, compare or publish
should come from the project's own reader of finished jobs, if it has one
(for example ORCA's property JSON), not from this tool.

## When the commands do not answer

When `orcamon errors` shows only ORCA's error line and nothing before it
explains it, the log records no cause. Report that line as the failure and
say the log gives no more; do not go looking for a cause the output does
not contain.

`orcamon tail JOB --grep REGEX` searches the whole output and is the
sanctioned way to look at raw lines. Read the `.out` directly only after that
and only a bounded slice of it, never the whole file.

## A new job from an existing one

`orcamon derive SRC --draft DIR` makes a new job from an existing one without
editing its geometry: it takes SRC's input text, replaces the geometry with the
one `--cycle`/`--step`/`--point` names (the latest printed otherwise), replaces
every `!` line with `--keywords "! ..."` when given and keeps SRC's run types
otherwise, checks the new input and shows it in the person's TUI unless
`--no-focus`. Do not `mkdir`/`cp` a job or write the new input by hand: a copy
keeps the old run type and names a geometry nothing wrote, and a hand-written
header is where a wrong charge, multiplicity or method comes from. A check
error exits 1 and keeps the files.

To start from a structure file rather than an existing job, `orcamon new FILE
--charge C --mult M --draft DIR` writes `DIR/<stem>.inp` and
`DIR/<stem>.xyz` from an `.xyz`, `.mol` or `.sdf` (V2000, its first record),
with `--keywords` (default `! XTB Opt`) and `--stem` (default `job`), checks
it and shows it in the person's TUI unless `--no-focus`. Charge and
multiplicity are required: orcamon does not guess them.

To replace atoms of a job with a fragment, `orcamon build JOB --at I [J]
--fragment SMILES` writes a checked draft job (`--draft DIR`, shown in the
person's TUI unless `--no-focus`) or an XYZ (`-o FILE`): the picked atoms and
what lies beyond them give way to the fragment's `[*:1]` (and `[*:2]`) ends.
It reads bond orders at the job's charge and works on a single-layer job only.

When the person has picked the atoms to build on, they name the fragment — a
SMILES with `[*:1]`, and `[*:2]` to bridge two picks. Run `orcamon view` and
fill in the `as build` line it prints: FRAGMENT is exactly the fragment the
person gave (ask for it as SMILES with `[*:1]`/`[*:2]` when they have not;
never invent a fragment) and DIR a new directory beside the job for the
change. Relay what `orcamon build` prints — the atoms each pick replaced, the
kept and new ranges, the new bonds, the fit, the closest new contact, the
formula and the charge — and run nothing else until the person says so. After
they start the relaxation, `orcamon connectivity` reports the bonds formed
and broken and any six-membered ring that changed shape (`chair` or `not a
chair`); use it before trusting the result.

Put atoms in the QM region of a multilayer job with `--add-qm SPEC`, or move
them to the xtb layer of a QM/XTB job with `--remove-qm SPEC`
(`--qm-atoms SPEC` sets the whole list): the input's existing `QMAtoms { }`
list is rewritten, and an input without one is refused — making a job
multilayer is more than an atom list. Write a draft and show it; a changed
list makes `derive` warn that the `*` line's charge and multiplicity are the
QM region's, so check them. `orcamon check` then reports the `qm_parity`
finding when the region's electrons and multiplicity disagree, and
`qm_boundary_cut` for a boundary cut that is not a plain C-C bond. Report both
and ask the person about the charge and multiplicity before running the job.

To start an OptTS from a finished frequency job's Hessian, add
`--inhess HJOB` to `orcamon derive`: the written input's `%geom` block gets
`inhess Read` and an `InHessName` path relative to the written input, and its
`Calc_Hess` and old `inhess` lines go, so `check` then confirms the file
exists. It refuses HJOB without a `<stem>.hess`. Never edit `%geom` Hessian
lines by hand.

`--replace` overwrites SRC's own seed in place instead, with `--keywords` and
the geometry flags working the same; it cannot be combined with `--draft` and
needs an explicit `--yes`. It refuses a job that may still be running and keeps
the old input and the geometry file as `<stem>.inp.bak` and `<name>.bak`: the
first backup is never overwritten, so it holds the seed as it was before the
first replace. The old output still describes the previous run, so start the
new one with `orcamon run SRC --rerun`, which keeps it as `<stem>.out.N`.

Before making a new calculation from an existing job, ALWAYS ask the person
whether to make a new directory (the default, `--draft`) or replace the seed
in place (`--replace`), and never pass `--replace` or `--yes` without their
explicit yes.

`orcamon derive SRC --xtb "ARGS"` (or `--crest "ARGS"`) writes a standalone
xtb or CREST job instead of an ORCA one. The person names the program and its
arguments, and you pass them as they gave them — never compose method,
solvent or thread flags yourself — so `--xtb "--opt --gfnff --alpb water
-P 4"`, not `--xtb "--opt --gfnff"` plus a guess; ARGS may not name
`--namespace`. `--hold SPEC` takes the person's group — the `as select`
ranges of `orcamon view`, ORCA's 0-based numbers — and holds its shape, not
its position. Run such a job only when the person asks for it, with
`orcamon run JOB`, then `orcamon wait`, then `orcamon connectivity` to check
the bonds it formed and broke.

## Changing a geometry

`orcamon edit JOB --rotate-bond I J DEG -o new.xyz` writes a copy of the job's
geometry with one side of the bond I-J turned so that every dihedral across it
grows by DEG degrees; `--set-dihedral A B C D DEG` and
`--set-distance I J ANGSTROM` set one value instead. The smaller side moves
(`--move ATOM` picks the other), the output names how many atoms moved — QM
and environment on a multilayer job — and the closest new contact, and an
existing file is never overwritten. It refuses atoms that are not bonded, a
bond in a ring, and an edit that makes a new bond. Do not pass
`--allow-new-bonds` unless the person asked for that contact. A bond here is
shorter than 1.2 × the sum of the two atoms' covalent radii (C–C 1.82 Å, C–H
1.28 Å, O–H 1.16 Å, C–S 2.17 Å), and two hydrogens closer than 1.0 Å count
too, so a hydrogen bond or a long transition-state bond is not one.

`orcamon edit JOB --move-group SPEC --away-from SPEC --by D` (or
`--until-clear X`) moves a group rigidly away from the centre of other atoms.
When the person says "move the selected substrate" out of or away from
something, take the group from `orcamon view`'s `as select` line; ask which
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
`orcamon check` would, and the draft is shown in the person's TUI unless
`--no-focus`. A check error exits 1 and keeps the files. `--replace` in place
of `--draft` rewrites the source job's own geometry instead: an inline
`* xyz` block is rewritten in the input, a `* xyzfile` input keeps its file
line and overwrites the file that line names, the input's own `!` lines stay,
and the old input and geometry are kept as `.bak` (the first backup is never
overwritten). It needs an explicit `--yes`, and the ask rule above applies:
ask the person before replacing the seed.

`orcamon check JOB` reads a job's input before it runs: the geometry (inline
or the `*xyzfile`), the whole system's electron count against the
multiplicity, every atom number the input uses (QM atoms, active atoms,
constraints, scans, TS modes) against the geometry, the machine's CPUs and
memory, and an output that a run would overwrite. It also validates that the
file a quoted `InHessName` reads exists, and, where ORCA must build a Hessian
numerically, estimates the seed (`Calc_Hess`) and final (frequency) Hessians'
displaced gradients separately, so an `OptTS Freq` job's two Hessians can be
named before it runs. Exit 1 means an error: fix it before running. On a
multilayer input it also warns about the QM region: `qm_parity` when the
region's electrons and multiplicity disagree, and `qm_boundary_cut` for a
boundary cut that is not a plain C-C bond. Both are warnings, not errors: the
link atoms are orcamon's reading of the geometry's bonds, not ORCA's count.

`orcamon connectivity JOB` lists the bonds a run formed and broke, from the
first geometry the output printed to the latest (or `--cycle`, `--step`); on
an IRC or NEB, `--point N` compares the TS (image 0) with point N. Run it
after an optimization or a scan and before trusting the result: a bond nobody
asked for is the costliest mistake a run can hide. Distances are given before
and after, so a bond that only crossed the threshold is visible as one.

`connectivity` also reads the bond orders the run printed, where they belong
to the geometry it compared: ORCA's Mayer block (some geometries only, often
the first cycle, and only the QM region of a multilayer job) or xtb's `wbo`
file for the run's own optimized geometry. A `weak` pair is bonded by distance
with an order under 0.5; a `partial` pair is not bonded by distance but has an
order of at least 0.2 — often a forming or breaking bond. Never treat the
distance rule alone as proof that a bond exists in a transition state.

When the person asks for a change ("rotate this bond 60 degrees", "set this
distance to 2.1", "open this angle to 100"): run `orcamon view`. If it prints
a `note`, the atoms they picked do not make the edit they seem to: tell them
what the note says, including the bond angle it names, and ask; do not work
around it. Otherwise run its `as edit` line with VALUE and DIR filled in, DIR
a new directory beside the job named for the change. `orcamon edit --draft`
writes the job, checks it and shows it in their TUI: report the check's
findings and any file it says the draft lacks. Start it with `orcamon run DIR`
only when they say so, and follow it with `orcamon wait`; after the run,
`orcamon connectivity` says what it did to the bonds. If `orcamon edit` cannot
make the change, say so and ask. Never compute coordinates or write geometry
code yourself: a hand-made rotation is where sign errors and wrong atom
numbers come from.

`orcamon run JOB` starts ORCA on this machine, by its full path, in the job's
directory, with the output beside the input and detached from your shell. It
checks the input first and refuses a job that is already running, has errors,
needs `mpirun` that is missing, or already has an output — `--rerun` keeps the
old output as `job.out.1` and runs again. `--dry-run` says what it would do.
An ORCA that dies in its first seconds is reported at once (exit 1) with the
output's last lines. On a cluster's login node it refuses: `run` does not
submit to a queue.

## Working beside a person

A person may be watching the same jobs in `orcamon tui`, usually in the pane
beside yours. When they say "this", "these atoms", "the bond I picked" or
"what I'm looking at", run `orcamon view` first. It says which job and which
geometry their TUI shows and how many atoms that geometry has, the atoms they
picked — ORCA's 0-based numbers, as the TUI labels them — with their elements
and the distance, angle or dihedral between them, and two ready commands:
`as measure` for the picked atoms and `as XYZ` for the geometry. When the
picked atoms can be edited, `view` also gives an `as edit` line; when they
cannot (an angle whose middle atom is not bonded to both others, two atoms of
one fragment that are not bonded), a `note` says why. The person can make the
same edit themselves in the TUI (`e` types a value, `+`/`-` nudge it, `w`
writes the draft job and sets its keywords as they write it): a preview
they have not written shows in `view` as `draft`, and a written one is
simply the job their TUI shows. The person can also move atoms between the QM
region and the environment of a multilayer job with `G` in the TUI; a change
they have not written shows in `view` as `QM region`, with an `as derive`
line that writes it (fill in a DIR, as `as edit`); `escape` drops it. Their
job list is a tree whose closed folders still count what needs a look,
and `?` shows them every key; neither changes what `orcamon view` reports.
Never delete, move or rename job files yourself. An atom number means
something only in the geometry it was picked in: a QM/MM job's printed
geometry can hold fewer atoms than the system, so keep the `--point`,
`--step` or `--cycle` those commands carry when you run `orcamon measure`,
`orcamon geom` or `orcamon snapshot` yourself. "Following
the job" means their pane follows the job's own newest geometry (an IRC's
TS); it never switches jobs by itself. `orcamon view` exits 2 when no TUI
is running for this user on this machine: then ask which job and atoms they
mean; do not guess.

`orcamon focus JOB` puts a job in front of the person: their TUI jumps to it,
with `--atoms 129,55` ringed and measured, `--point`, `--step` or `--cycle`
for one geometry, and `--mode N` animated. Use it to show what you are talking
about, and to show a proposed structure before anything runs: write the draft
input beside the others and focus it — the TUI draws a job's input geometry
before there is any output. It waits up to `--timeout` seconds (default 5) for
the TUI to take the request; exit 4 means it did not, exit 2 that it could not
show it. The person can press `b` to go back.

## Selecting atoms

When the person says "the selected substrate", "this fragment", "these
groups" or means a set of atoms rather than one, run `orcamon view` first.
Take the `as select` line it prints — the group's atoms, or the picks when
the group is empty — and add the steps that turn it into the set they mean:
`--molecule` for the whole molecule an atom sits in, `--side I J` for the
substituent on J's side of the bond I-J, `--within R` or
`--within-molecules R` for every atom, or every molecule, within R Å of the
set, and `--hydrogens` to complete it. Before using a group as a QM or xtb
layer, add `--clean-cuts`: it grows the group until every bond it cuts is a
single C-C bond outside a small ring, where a link atom is safe.

`orcamon select` reports the `cuts` and `electrons` rows and prints a ready
`as focus` line. Read the cut bonds and their reasons — `hydrogen`, `metal`,
`not C-C`, `ring` (a bond on a ring of at most 8 atoms), `short C-C` — and
when a cut is not clean say what it is and ask before using the group as a
layer: the boundary changes the chemistry. The `electrons` row counts the
neutral atoms plus one hydrogen cap per cut bond and gives the parity at
charge 0; the charge is the person's to supply. Show the group with the `as
focus` line (`orcamon focus JOB --group
...` with the same geometry flags), and use `--save NAME` to keep a group the
person names and `--name NAME` to add it to a later selection. Never assemble
an atom list by reading coordinates or connectivity yourself: the walks in
`orcamon select` are the tool for it, and a hand-made list is where wrong
atom numbers come from.

## Other rules

- Another machine: on a root of the form `HOST:PATH` (or `ORCAMON_ROOT` set
  to one), every read command runs on a local mirror that orcamon brings up
  to date over ssh first. The paths `orcamon view` prints for such a TUI are
  mirror paths, which every command accepts. `orcamon edit`, `orcamon derive`,
  `orcamon check`, `orcamon run`, `orcamon stop`, `orcamon clean` and
  `orcamon files` refuse on a remote root for now. When a
  command says it cannot reach the host, ask the person to run
  `orcamon connect HOST` in a terminal.
- Where `squeue` is installed, liveness comes from SLURM, with this machine's
  own process table for anything SLURM does not list. `show` prints a
  `liveness:` line whenever the answer did not come from a local process,
  and says so when it could not decide. See `--liveness` in the reference.
- `orcamon tui` is the interactive view for a person. An agent should not
  start it.
- Only `orcamon tui` needs a terminal; every other command runs as it is from
  an agent's shell, with no special environment.
- Start a job with `orcamon run` and stop one with `orcamon stop` only when
  the person has asked for that job. Never kill, signal, edit or resubmit a
  running job any other way. `orcamon stop JOB` ends the job's whole ORCA
  process tree on this machine — SIGTERM, then SIGKILL after `--grace`
  seconds — and nothing else; a job SLURM runs is stopped with `scancel`.
- To free space in a job's directory, run `orcamon clean JOB --scratch
  --dry-run` first, then the same with `--yes`. It removes only the job's own
  displaced-gradient, cosmo, gbw and tmp scratch files and keeps the input,
  output, Hessian, geometry and the final `<stem>.gbw`; it refuses a job that
  may still be running. orcamon never removes a whole job directory: when the
  person wants one gone, ask them to delete it themselves — never `rm -rf`
  it.
- `orcamon skill --check` says whether this copy of the skill matches the
  installed orcamon; if it is stale, `orcamon skill install` refreshes it.
