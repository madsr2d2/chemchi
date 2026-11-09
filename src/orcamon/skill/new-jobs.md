# New jobs: derive, new, check, run

## Contents

- Choosing the ORCA module
- Docking
- Deriving a job
- Scanning a coordinate
- Checking an input
- Running a job

## Choosing the ORCA module

ORCA 6 has its own modules for several tasks that are otherwise built by
hand around it: `%DOCKER` docks a guest onto a host, `SOLVATOR` adds
explicit solvent, `GOAT` searches conformers, and NEB-TS and IRC follow a
reaction path. Before building such a workflow from CREST runs, scripts or
hand-placed geometries, check whether the installed ORCA has a module for
the task (search its manual for the keyword), and tell the person which
you chose and why.

## Docking

`orcamon dock HOST GUEST --draft DIR` writes one xtb docking job per guest
conformer under `DIR/g<N>/`, as `job.xtb` running `xtb dock host.xyz
guest.xyz --gfn2 --nfinal N` with the complex's charge, multiplicity and ALPB
solvent; `--host-points` docks the host's conformers under `DIR/h<N>/`,
`--add` writes only the missing jobs, and `--poses N` sets the `--nfinal`
(default 15). It needs xtb 6.7.0 or a build containing PR #1089.
`--orca-docker` writes the ORCA-DOCKER job instead, with `--host-atom` and
`--guest-atom` biasing it guest atom first and `--no-topology-check` keeping
a pose whose bonds changed while DOCKER optimised it: what a pair that
reacts as it docks needs, and the pose DOCKER otherwise discards (a failed
job then reports `docker_topology`). It never starts the job.

## Deriving a job

`orcamon derive SRC --draft DIR` makes a new job from an existing one without
editing its geometry: it takes SRC's input text, replaces the geometry with the
one `--cycle`/`--step`/`--point` names (the latest printed otherwise), replaces
every `!` line with `--keywords "! ..."` when given and keeps SRC's run types
otherwise, checks the new input and shows it in the person's TUI unless
`--no-focus`. Every new job comes from an orcamon command: a copied directory
keeps the old run type and names a geometry nothing wrote, and a hand-written
header is where a wrong charge, multiplicity or method comes from. A check
error exits 1 and keeps the files.

Every command that writes a draft (`derive`, `new`, `edit --draft`,
`build --draft`, `displace --draft`) takes `--note TEXT`: give the draft its
purpose that way -- at most two lines, and only what its Provenance lines and
its keywords do not already say. A draft keeps its ancestors' Provenance
lines (the `# orcamon draft:`, `# orcamon new:` and `# orcamon replace:` lines
orcamon itself wrote) but not its source's Note, so the source's purpose is
not this job's; a draft's comments come from `--note` alone.

A CREST (`job.toml`) or xtb (`job.xtb`) SRC has no ORCA input text to take, so
deriving an ORCA job from one needs `--keywords` for the `!` line, or `--like`
an ORCA job of the same system (which brings its `%geom`, `%pal` and the rest).
SRC still gives what it has: its geometry and its charge and multiplicity.
`--replace` is refused for such a source, which has no ORCA input to rewrite.

To start from a structure file rather than an existing job, `orcamon new FILE
--charge C --mult M --draft DIR` writes `DIR/<stem>.inp` and
`DIR/<stem>.xyz` from an `.xyz`, `.mol` or `.sdf` (V2000, its first record),
with `--keywords` (default `! XTB Opt`) and `--stem` (default `job`), checks
it and shows it in the person's TUI unless `--no-focus`. With a FILE, charge
and multiplicity are required: orcamon does not guess them. `orcamon new
--smiles SMILES --draft DIR` writes the job from a SMILES instead (needs the
`build` extra): RDKit embeds one conformer and MMFF94 cleans it up, and the
charge and multiplicity are read from the SMILES. An unassigned
stereocentre is refused; a tautomer RDKit prefers is reported.

Put atoms in the QM region of a multilayer job with `--add-qm SPEC`, or move
them to the xtb layer of a QM/XTB job with `--remove-qm SPEC`
(`--qm-atoms SPEC` sets the whole list): the input's existing `QMAtoms { }`
list is rewritten, and an input without one is refused; take a multilayer
job's input with `--like`. Write a draft and show it; a changed
list makes `derive` warn that the `*` line's charge and multiplicity are the
QM region's, so check them. `orcamon check` then reports the `qm_parity`
finding when the region's electrons and multiplicity disagree, and
`qm_boundary_cut` for a boundary cut that is not a plain C-C bond. Report both
and ask the person about the charge and multiplicity before running the job.

When the person asks for a geometry "at the level we have been using", first
run `orcamon ls --levels` with `--root` set to the project's directory, or to
the directory that holds the job: its first rows are the most recently used
levels, and if two different levels are both recent, ask which one. `orcamon
ls --method TEXT` then lists the jobs at that level. Pick a job of the
same system as the template. `orcamon derive SRC --step S --cycle C --like
TEMPLATE --qm-atoms SPEC --keywords "! …" --draft DIR` writes SRC's geometry
into TEMPLATE's input. The two must be the same system — the atom count, the
element order, and the total charge and multiplicity — and a template of
another system is refused before a directory exists; it works with `--draft`
only. The `%qmmm`
block always comes from a template this way. Report the template's `%geom`
settings (`Calc_Hess`, `Recalc_Hess`, `MaxIter`) with the draft: they come
from the template, not from the new run type.

To start an OptTS from a finished frequency job's Hessian, add
`--inhess HJOB` to `orcamon derive`: the written input's `%geom` block gets
`inhess Read` and an `InHessName` path relative to the written input, and its
`Calc_Hess` and old `inhess` lines go, so `check` then confirms the file
exists. It refuses HJOB without a `<stem>.hess`. The `%geom` Hessian lines
come from `--inhess` alone.

To follow a reaction path from a TS, add `--irc` to `orcamon derive` with
`--keywords` naming IRC: the written input gets an `%irc` block that runs
`--irc-steps` steps each direction (default 1 — a single large step off the
saddle), reads the source job's own `<stem>.hess`, and starts from
`--irc-step-size` (default 0.1). The source must have a Hessian and the written
`!` line must run IRC, or the draft is refused; the `%irc` block comes from
`--irc` alone. Any draft drops a source's `%neb` or `%irc` block its `!` line
does not run, and says so, so an IRC from an NEB-TS job and an optimisation
from an IRC point name no file the draft lacks.

To follow a path between two geometries, add `--neb-ts PRODUCT` with
`--keywords` naming a NEB run type (`NEB`, `NEB-TS`, `ZOOM-NEB-TS`, ...): the
written input gets a `%neb` block whose `NEB_End_XYZFile` names `product.xyz`,
PRODUCT's latest geometry written beside the draft, and PRODUCT must be a job
of the same system with its atoms in the reactant's order, or the draft is
refused and the first atom that differs is named. The `%neb` block and the
end geometry come from `--neb-ts`; `--neb-images N` adds the path's image
count, and `--neb-ts-guess FILE` copies the first record of an `.xyz` of the
same system beside the draft as `tsguess.xyz` and names it on the block's
`TS` line. Neither new flag works without `--neb-ts`. An end whose job is not
a converged optimisation is warned about, not refused: relax it first, or say
that ORCA's own pre-optimisation of the ends is wanted.

To make a single point at another level from a finished job's geometry, add
`--single-point` with `--keywords` naming only the level: the written input
drops the source's `%geom`, `%irc` and `%neb` blocks whole -- a block that
nests another `end` goes entirely, never leaving its tail -- and keeps its
multilayer layer and its charge and multiplicity. It is for a single point or
a frequency-only job, not for taking a scan's constraint off; a frequency job
from a scan step is `--step N --single-point` with `--keywords` naming `Freq`.

Deriving from a job that scans a coordinate without a `--scan-*` drops the
source's `Scan` block and says so: a draft scans only when a `--scan-*` asks,
so a job from a scan step is `orcamon derive SCAN --step N --keywords
"! … Opt" --draft DIR`, an optimization from that step's geometry.

`--replace` overwrites SRC's own seed in place instead, with `--keywords` and
the geometry flags working the same; it cannot be combined with `--draft` and
needs an explicit `--yes`. It refuses a job that may still be running and keeps
the old input and the geometry file as `<stem>.inp.bak` and `<name>.bak`: the
first backup is never overwritten, so it holds the seed as it was before the
first replace. The old output still describes the previous run, so start the
new one with `orcamon run SRC --rerun`, which keeps it as `<stem>.out.N`.

Before making a new calculation from an existing job, ALWAYS ask the person
whether to make a new directory (the default, `--draft`) or replace the seed
in place (`--replace`), and pass `--replace` or `--yes` only after their
explicit yes.

## Scanning a coordinate

`orcamon derive SRC --scan-distance I J END N --draft DIR` writes a relaxed
scan of a bond length, `--scan-angle A B C END N` of an angle and
`--scan-dihedral A B C D END N` of a dihedral, from the value the chosen
geometry already has (or `--scan-from VALUE`) to END, N points with both
ends. The `%geom Scan` block comes from `derive`, which writes it, removes
`Calc_Hess` and `Recalc_Hess` and says so (a relaxed scan is driven by the
model Hessian), checks the atom numbers against the geometry, checks the
input and shows it. It refuses a `!` line with no optimization: from a
frequency job, pass `--keywords` with `Opt` and the job's level. A draft scans
only when a `--scan-*` asks: deriving from a scan job without one drops its
`Scan` block and says so. When the
person scans atoms their TUI shows, seed from that job's geometry and take
the start from the `orcamon view` or `orcamon measure` value.

When the person gives no end value ("scan this, 30 steps"), fill it in from
three commands and say what you chose: `orcamon view` for the job, its picked
atoms and their distance (or the job and atoms the person names, when no TUI is
running); `orcamon ls` of that job's folder for a sibling scan at the same
Level; and `orcamon show` of that sibling for its wall time per step. Those
outputs and the person's words are the whole input to the decision. The start
is the chosen geometry's own value. Two atoms that are apart end at that
element pair's bonded distance; two that are already bonded have no direction
to read off, so ask one question about which way to scan. Run at that job's
Level, unless the person names one, and say which Level that is. The expected
time is the sibling's wall time per step times the step count. At ten minutes
or less for the whole scan, write it: say the end, the Level and the expected
time and start it, because "scan this" is a request to run the scan. Above
that, or with no sibling scan in the job's folder, ask one question first, with
the proposed end as the first option. An angle or a dihedral with no end value
is always that question: a bonded distance is no end for those. A request to
write or prepare a scan's input instead writes the draft and starts nothing.

Before offering a scan above the ten minutes, look for a prior run of the same
system and coordinate: `orcamon ls` of the job's folder first, then
`orcamon ls --method TEXT` across the root. Report its status and wall time:
an earlier scan may have been stopped partway. State the expected cost once,
then do what the person chose. When a prior scan of the same coordinate
exists, say so and ask whether to repeat its grid or run the other way: a scan
starts from the chosen geometry's own value, so one seeded from the product
runs in the opposite direction from one seeded from the reactant.

## Checking an input

`orcamon check JOB` reads a job's input before it runs: the geometry (inline
or the `*xyzfile`), the whole system's electron count against the
multiplicity, every atom number the input uses (QM atoms, active atoms,
constraints, scans, TS modes) against the geometry, a `PALn` that ORCA has no
keyword for (PAL takes 2-8, 16, 32, 64; `%pal nprocs n end` takes any
count), the machine's physical cores and memory, and an output that a run
would overwrite. It also validates that the file a quoted `InHessName` reads
exists, and, where ORCA must build a Hessian numerically, estimates the seed
(`Calc_Hess`) and final (frequency) Hessians' displaced gradients separately,
so an `OptTS Freq` job's two Hessians can be named before it runs. Exit 1
means an error: fix it before running. On a multilayer input it also warns
about the QM region: `qm_parity` when the
region's electrons and multiplicity disagree, and `qm_boundary_cut` for a
boundary cut that is not a plain C-C bond. Both are warnings, not errors: the
link atoms are orcamon's reading of the geometry's bonds, not ORCA's count.

The seed Hessian is counted only when the job optimizes: ORCA reads
`Calc_Hess` in the optimizer, so a frequency-only job computes one Hessian
whether or not its `%geom` sets it. `check` warns `scan_hessian` when a
relaxed scan keeps `Calc_Hess` or `Recalc_Hess` (a scan uses the model
Hessian, so remove them); a warning does not stop the job from starting. It
refuses an input whose blocks do not balance, the `unbalanced_block` error:
an `end` line that closes no block, or a `%geom` and its like still open at
the geometry line or the end of the file. Fix the input; `run` refuses it too.

## Running a job

`orcamon run JOB` starts ORCA on this machine, by its full path, in the job's
directory, with the output beside the input and detached from your shell. It
checks the input first and refuses a job that is already running, has errors,
needs `mpirun` that is missing, or already has an output — `--rerun` keeps the
old output as `job.out.1` and runs again. `--dry-run` says what it would do.
An ORCA that dies in its first seconds is reported at once (exit 1) with the
output's last lines. On a cluster's login node it refuses: `run` does not
submit to a queue.

`run` gives the job the environment in the nearest `.orcamon.env` at the root
or in a directory above it, or in the file
`--env-file FILE` names: plain `KEY=VALUE` lines, whole-line `#` comments and
no shell, so surrounding space is trimmed and the value is otherwise verbatim,
with no quoting or `$VAR` expansion, and a line that is not `KEY=VALUE` is
refused with its line number. The entries merge into the child's environment
with the process environment winning on a clash, so a one-off `XTBEXE=…
orcamon run` still overrides the file, and a missing file is not an error.
This is where a project puts ORCA's `XTBEXE` wrapper for its QM/XTB jobs. The
merge applies to ORCA, xtb and CREST alike, and `--dry-run` names the file used
(or `none`) and the keys it sets.

`orcamon stop JOB` ends that job's ORCA run on this machine: the `orca` driver
running that job's input and its whole process tree, and nothing else on the
machine. It sends SIGTERM, waits `--grace` seconds (default 10), then SIGKILLs
anything still alive; `stop --json` reports which pids were terminated and
which needed SIGKILL. A job SLURM runs is refused with the `scancel` command to
use instead, since its processes are not on this node for `stop` to find.

`orcamon clean JOB --scratch` frees space in a job's directory: run it with
`--dry-run` first, then the same with `--yes`. It removes only the job's own
displaced-gradient, cosmo, gbw and tmp scratch files, and keeps the input,
output, Hessian, geometry and the final `<stem>.gbw`; it refuses a job that may
still be running. orcamon's commands never move, rename or delete job files;
the shipped skill lets an agent do it only after listing exactly what will
change and getting the person's explicit yes. The TUI deletes only what a
person selects and confirms, naming the exact path in the popup.

`orcamon files JOB` counts and sums a directory's files by kind, in place of
`ls -l` or `du`: a numerical Hessian's thousands of displacement scratch files
are a handful of lines, and no scratch name is printed.
