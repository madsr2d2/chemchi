# Monitoring and reading results

## Contents

- Looking closer
- When the TUI is slow
- The log is for monitoring
- When the commands do not answer

## Looking closer

```
chemchi conv JOB --last 20     # convergence per cycle; * marks a criterion met
chemchi energies JOB           # energy per cycle, or the scan profile per step
chemchi freqs JOB              # imaginary modes, then the lowest real ones
chemchi input JOB              # run types, method, spin per layer, solvation model, QM/active groups, constraints, Hessian source
chemchi errors JOB             # error lines with context (--context N widens it), QM2 error count
chemchi geom JOB > latest.xyz  # the latest geometry as XYZ
```

`chemchi barrier TS RC PC` reads three finished single-point jobs — the
transition state and its two endpoint complexes — and gives the forward
(`E(TS)-E(RC)`) and reverse (`E(TS)-E(PC)`) electronic barriers in kJ/mol. Add
the three geometry-tier frequency jobs (`--ts-freq`, `--rc-freq`, `--pc-freq`)
and it also gives the free-energy barrier, built as the geometry tier's free
energy plus the single-point change, with `dH` and `T*dS` shown separately and
the 1 atm→1 M standard-state term (zero, as each endpoint is one species),
the Wigner tunnelling coefficient from the transition state's imaginary
frequency, and both TST rate constants (uncorrected and Wigner-corrected). When a frequency job computed several
temperatures, `--temperature` chooses. A job that did not terminate normally,
has no final energy, or — as a frequency job — no thermochemistry is refused
with the reason rather than quoted, as is a transition state without exactly
one imaginary mode.

On a multilayer (QM/MM, QM/XTB, ONIOM) job the energy is the combined total,
labelled `QM/QM2`, never the high-level region alone.

`chemchi show JOB` and `chemchi wait JOB --until COND` print a `phase` line for a running
job — `SCF`, `Optimization`, `Hessian`, `IRC` or `DLPNO triples` — read from
the last stage banner ORCA printed, so a long silent step (a big SCF, a DLPNO
triples pass) does not look hung. It is omitted when no banner can be read
or the job has ended.

For an unrestricted job (`UHF`/`UKS`, a multiplicity above 1, or
`STABPerform` in `%scf`), `chemchi show` adds the wavefunction: the stability
verdict (`unstable -> stable after restart`, with the restart's energy change
in kJ/mol and the lowest eigenvalue), `<S**2>` against its ideal value, and
the five atoms with the largest Mulliken and Loewdin spin populations. Read
those lines rather than the output file.

For a job that calls an external xtb (`QM/XTB` or `! XTB`), `chemchi show` and
`chemchi check` print an informational `external xtb …` line. On a job with
output, `show` says what that run did: `external xtb  this run had XTBEXE set`
when the output carries ORCA's own line for it, `external xtb  this run used
ORCA's own xtb` when the output shows xtb's banner without that line. On a job
whose output cannot say — none yet, or one that has not reached the call —
`check`, `run --dry-run` and `show` all name the binary a run started now
would call: the process environment's `XTBEXE`, or the file's, with the
nearest `.chemchi.env` as its source, or `XTBEXE unset`. It is information, not
an attention flag: it never marks the job needs-a-look. `show --json` carries
the run's fact as the report's `xtbexe_set` and the coming run's binary as the
top-level `external_xtb` key (`{"value", "source"}`); `check --json` carries
`external_xtb` too.

`chemchi snapshot JOB` renders the geometry as text for a person to look at
(needs the `tui` extra): the latest geometry, or the file the log names, or
the input geometry when the log prints none or only a multilayer job's QM
subsystem. It prints the structure — braille dots and filled
atoms — to standard output, so it lands in the transcript where they are
reading. On a terminal the output is 256 colours; a redirected stream or a
saved file is plain braille, dots and numbers with no escape sequences, so
`-o view.txt` saves it and prints a one-line summary, giving text for a
commit, a mail or a diff. It is for showing
someone a structure, not for answering a question about it; their TUI's
geometry pane shows the same renderer live.

`chemchi freqs JOB --mode N` names the atoms that move most in mode N — ORCA's
mode number, imaginary or real — each with its displacement relative to the
largest (`--top K`, default 8). Use it to say in words what a mode does.
`chemchi snapshot JOB --mode N` draws any of those modes for a person.

`chemchi measure JOB I J [K [L]]` gives the distance (2 atoms, Å), angle (3)
or dihedral (4, degrees, IUPAC sign) between atoms by ORCA's 0-based numbers
— the ones the TUI labels — on the latest geometry or on the one `--cycle`,
`--step` or `--point` names. Use it rather than computing from `chemchi geom`
output yourself. Measure several at once with `--atoms 0,1 1,2 1,0,2` (or
`--group 0,1 --group 1,0,2`) rather than one call per pair: one line each, and
a JSON `measurements` list. Bare numbers after `--atoms` are one measurement.

`chemchi compare A B` gives the RMSD between two geometries (Å, no alignment),
the largest per-atom displacement and the atoms that moved most (`--top K`,
default 8), by ORCA's atom numbers. Either side is a job with its own geometry
selection (`--a-cycle`/`--a-step`/`--a-point` and the `b` equivalents, default
each side's latest), or a structure file — a `.xyz`, or a V2000 `.mol`/`.sdf`
(its first record) — read as given, from the working directory. A file side
takes no geometry selection: giving it one is refused, naming the flag and the
file. Use it to see how far a product moved from its reactant, one cycle from
another, or whether a structure file on disk is the geometry a job ran, rather
than measuring pairs by hand or diffing coordinates. It refuses two geometries
of different atom counts (it does not map atoms); when a file is the
mismatched side the refusal names the file. `--json` gives
`{a, b, rmsd, max, atoms}`.

`chemchi geom` takes a cycle, or a scan step and its cycle. ORCA does not
print coordinates for every cycle. When the one asked for was not printed,
the command exits 2 and names the nearest earlier cycle that was. Report
that, and when you use the nearest printed cycle instead, say so. A job that
prints no coordinates at all (ORCA's SOLVATOR writes its cluster to a file) gives the
geometry file the log names, or else its input geometry. A multilayer job
(QM/MM, QM/XTB, ONIOM) whose log printed only its QM subsystem is given as the
whole system in the same way: the input geometry, for every cycle, so atom
numbers are ORCA's own whole-system numbers in `geom`, `measure`, `select`,
`edit`, `derive`, `build`, `focus` and the TUI alike; `connectivity` alone
compares the printed QM blocks. For an optimisation, that whole-system
geometry is the starting one, so say so and report it as the starting
geometry. The XYZ comment line and the pane title say which, so report it as
that file, not as a cycle. `--atoms 0:12,15` prints only those atoms, by ORCA's
numbers, still as an XYZ (the JSON adds their `indices`): read a large system's
reacting region without the whole geometry.

On an IRC or NEB job, `chemchi energies JOB` is the path, one row per point:
the dE is from the TS (IRC) or from image 0 (NEB), and an IRC row carries its
monitored internals. `chemchi geom JOB --point N` gives one point's geometry:
N is the signed IRC point (0 is the TS, negative is backward) or the NEB
image. An NEB path is the CURRENT one: ORCA rewrites it every iteration.
An NEB-TS job's path is still the NEB path (`job_MEP_trj.xyz`); the TS
optimisation ORCA runs after it writes a separate trajectory, read as cycles
with `chemchi geom JOB --cycle N`, so `--point N` never names a cycle.

On an ORCA-DOCKER job, `chemchi energies JOB` lists every pose of every pose file
the job wrote, numbered from 1 upward by ascending energy, so point 1 is always
the lowest pose. Each label keeps ORCA's own structure number -- `structure N`
for a one-guest job, `guest G · structure N` when it docked several -- with its
dE from the lowest pose and ORCA's interaction energy
(`Einter_kcal_mol`, kcal/mol), and the output names the pose
`<basename>.docker.xyz` holds. `--point N` is that
energy-order number for `geom`, `measure`, `connectivity`, `derive` and `focus`;
without `--point`, `geom` gives the docked complex;
ORCA's structure number is in the label, not the point. `show` and `ls` name
the docked guest of a job that docked several independently (`guest G docked`).
Use these rather than reading the pose files yourself.

On a relaxed scan, `chemchi energies JOB` ends with the largest energy
change between neighbouring steps. A jump much larger than the others
often means the structure changed abruptly between those steps: look at
both geometries (`chemchi geom JOB --step N`) and report the jump before
quoting a barrier from the profile.

Before reasoning about what a job is for, run `chemchi notes JOB` (its Note:
what its author wrote about the job -- mechanism, atom roles -- and its
Provenance lines: the drafts or new jobs its geometry came from) and
`chemchi connectivity JOB --list` (every bond of its geometry) rather than
reading the raw input or measuring pairs one by one.

## When the TUI is slow

When the person asks why the TUI is slow, read the newest live TUI's scan
file (`scan-<host>-<pid>.json` under `$XDG_STATE_HOME/chemchi/`, or
`~/.local/state/chemchi/` when that variable is unset) and name the jobs with
the largest `parse_s`; its `pass_s` is how long the last scan took. A scan
every few seconds reads in full only the job the person opened and the jobs
that are running; every other row takes its status from the end of the job's
log. `last_full` holds the last full pass -- the walk at start or one `r`
asks for -- and its `discover_s` is how long finding the jobs in the tree
took; between full passes a directory is re-listed when its modification
time changed, and again while that change is still recent. No profiler is
needed.

## The log is for monitoring

Energies and frequencies here are read off the live log: they are for
watching and triage. A number a project will quote, compare or publish
should come from the project's own reader of finished jobs, if it has one
(for example ORCA's property JSON), not from this tool.

## When the commands do not answer

When `chemchi errors` shows only ORCA's error line and nothing before it
explains it, the log records no cause. Report that line as the failure and
say the log gives no more: that line is the whole answer.

`chemchi tail JOB --grep REGEX` searches the whole output and is the
sanctioned way to look at raw lines. Read the `.out` directly only after that
and only a bounded slice of it (`sed -n A,Bp`).
