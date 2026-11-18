# CREST jobs

## Contents
- What chemchi writes and reads
- Runtypes
- Writing a CREST job
- Holding atoms
- An ORCA level
- Running it and reading the result
- What is not supported

## What chemchi writes and reads

chemchi writes a CREST job as CREST's own input file: `DIR/job.toml`, with the structure in `DIR/job.xyz` and, with `--hold`, `DIR/job.xcontrol`. A plain GFN job's written file is `input`, `runtype` and `threads` plus one `[[calculation.level]]` with `method`, `chrg` and `uhf`, and `alpb` when `--solvent` names one; `--hold` and a dynamics add their keys, a bounded search records its flag on one `# chemchi crest flags:` line, and every other setting is CREST's own default. CREST computes energies with its built-in GFN methods, so no xtb program is involved, or with ORCA for a level that calls it (see An ORCA level). The TOML file is the job: `chemchi run` starts `crest job.toml`, and CREST copies the whole file into its log, so the log alone says what ran; chemchi never runs a person's script.

An xtb or CREST run beside the ORCA jobs is a job too, found and listed the
same way. chemchi finds it however it was launched: the log is recognized by
its contents -- the program's own banner in its first 64 KB -- so a redirect
(`> crest.out`), a SLURM `slurm-123.out`, `nohup.out` and a name you chose
yourself all work. A run that has not written a log yet is still found from
the fixed-name files its program writes (`xtbopt.xyz`, `crest_best.xyz`,
`crest_conformers.xyz`, ...), and a launch script naming the program beside an
existing coordinate file is a job that has not run. `show` says which program
wrote the log, and `chemchi notes DIR` prints the Note and the Provenance
lines of its `job.toml`/`job.xtb` as it does of an ORCA input.

CREST writes fixed file names, so it has one run per directory: the newest
CREST log is the run and older ones are ignored. xtb has one run per directory
and `--namespace`, again the newest log. A CREST run's scratch directories
(`MDFILES`, `OPTIM`, ...) are not entered. When a directory holds an ORCA job
or a CREST run, xtb runs there come only from xtb logs, never from xtb's files
alone; a CREST run in an ORCA job's directory needs a log too.

The programs' files are not results. xtb writes `.xtboptok` even when the
optimization failed to converge, and a killed CREST run leaves the
`crest_conformers.xyz` of an earlier stage behind, so a termination line --
`normal termination of xtb`, `CREST terminated normally.` -- is what makes a
run finished. A run found without a log has no termination line to read: its
status comes from its process and the age of its newest program file
(`running`, `queued`, `quiet`, `stopped`, or `not run` when there is no file
at all), and it carries the `no_log` flag (a `not run` job with no file at
all has none).

A finished CREST run's ensemble is a path like an IRC or an NEB: `energies` is
one row per conformer with its dE from the lowest, `geom --point N` is
conformer N (1 is the lowest), and `crest_best.xyz` is that conformer 1 -- the
job's own `crest_best.xyz` is already the geometry compare reads; a
`crest_best.xyz` copied from elsewhere is checked against the job with
`chemchi compare DIR path/to/crest_best.xyz`, rather than needing a diff (or
`chemchi geom DIR --point 1` to reproduce the job's own file first). There are
no Boltzmann populations: CREST weights rotamer degeneracy, and a second
number that disagreed with CREST's would mislead.

A CREST search still running is drawn live: the TUI's chart carries its stage,
iteration and metadynamics count, and the geometry pane keeps showing the input
geometry, both marked `provisional (not a result)`. Once CREST writes conformers
at its checkpoints, the chart plots the ones found so far (`CREST ensemble so
far: N conformers (running — not a result)`) and the pane follows the lowest of
them; the chart's arrows scrub along them. `chemchi view` names such a
conformer `provisional (not a result)` and gives no command for it. Only
`CREST terminated normally.` makes the ensemble a result, so the CLI still
reports nothing for a running or killed run.

`show`, `ls`, `files`, `tail` (when the run has a log), `wait`, `energies`,
`geom`, `measure`, `select`, `freqs`, `snapshot`, `focus`, `view` and `edit`
without `--draft` answer for every program; `check` and `input` read a CREST
`job.toml`, and `derive --crest`, `run` and `stop` write, start and end one;
xtb runs are read but not written. Plain `derive`, `errors`, `clean` and
`edit --draft` still need ORCA and refuse an xtb or CREST run with exit 2.

A standalone xtb run is read like any other job, but chemchi no longer writes xtb jobs: an xtb optimization is a CREST `ancopt` job. A scan, an optimisation or a frequency job *at* the xtb level is the other case: that is an ORCA job (`! XTB`, i.e. GFN2-xTB), written by `chemchi derive`, not a CREST or standalone-xtb one.

## Runtypes

| runtype | what CREST does | result |
|---|---|---|
| `imtd-gc` | conformer search (iMTD-GC metadynamics) | the conformers, lowest first |
| `nci-mtd` | conformers of a non-covalent complex, kept together by a wall potential | the conformers |
| `entropy` | conformer search plus conformational entropy; start from the lowest conformer | the conformers; `show` gives S(total) |
| `protonate` | protonation sites | one structure per site |
| `deprotonate` | deprotonation sites | one structure per site |
| `tautomerize` | tautomers | one structure per tautomer |
| `ancopt` | geometry optimization | energy per cycle, the optimized geometry |
| `dynamics` | molecular dynamics for `--md-length` ps at `--md-temp` K | a trajectory chemchi does not read |

`tautomerize` at a charge other than 0 gives the wrong answer: measured on CREST 3.0.2, it runs at charge 0 whatever `chrg` says, and writes neutral radicals, with no warning of its own. `check` and `run` warn before it starts (`crest_charged_tautomerize`), and `derive` prints the same warning; pass it on, and offer the recipe the message gives. For charge -n, tautomerize the neutral form (n protons added), then deprotonate the tautomers with `--crest deprotonate`, n times. For charge +n, tautomerize the neutral form (n protons removed), then protonate the tautomers with `--crest protonate`, n times. Once a run has finished, `show` raises `crest_charge_mismatch` for any TOML CREST run whose log printed another charge than the job's, except `protonate` and `deprotonate`, whose logs print the products' charge by design.

## Writing a CREST job

`chemchi derive SRC --crest RUNTYPE --method M --draft DIR` writes a CREST job instead of an ORCA one: `DIR/job.toml`, CREST's own input file, beside SRC's geometry. The person chooses the runtype, the method and the solvent (`--solvent`); ask for any they have not named. `--hold SPEC` takes the person's group — the `as select` ranges of `chemchi view` — and holds its shape. Run such a job only when the person asks for it, with `chemchi run DIR`, then wait for it: a conformer search can run for hours, so run `wait` in the background with a `--timeout` longer than the search needs, or, where the shell cannot background a command, report with `chemchi wait DIR --report` and end your turn; a `wait` on a search always carries that timeout.

The geometry is SRC's latest, or the one `--cycle`, `--step` or `--point` names; the charge and multiplicity are SRC's -- for a multilayer SRC its whole system's `Charge_Total` and `Mult_Total`, since CREST moves every atom -- unless `--charge` and `--mult` say otherwise, and they are required when SRC does not know them. `--threads` defaults to every CPU of this machine. The method is `gfn2`, `gfn1`, `gfn0`, `gfnff`, or `orca` (see An ORCA level); `--solvent NAME` adds ALPB implicit solvent. `dynamics` needs `--md-length PS` and takes `--md-temp K` (default 298.15). With `imtd-gc`, `nci-mtd` or `entropy`, `--md-method {gfn2,gfn1,gfn0,gfnff}` runs the dynamics at a second level and the ensemble optimisation at `--method`. With `imtd-gc`, `--quick-mode {quick,squick,mquick}` writes a bounded search: CREST is started with the matching flag, and the job file records it on one `# chemchi crest flags:` line. Every other setting is CREST's own default. The person may edit `DIR/job.toml` for more; run `chemchi check DIR` again after any edit. A GFN level (`gfn2`, `gfn1`, `gfn0`, `gfnff`) has no memory setting, so there is none to look for, set or ask about; memory is a key of an ORCA level only, and only from CREST 3.1 (`orca_memory`, which `check` already warns an earlier build stops on).

The seed matters when the search relaxes the whole structure (no `--hold`). Before writing it, judge the geometry that seeds the search: where it comes from (a scan step, a path point, a mid-optimization cycle, a transition state) and how its energy compares with the relaxed structure it was derived from, using the commands the skill already names (`chemchi energies`, `chemchi show`). A seed that is strained or high in energy — a scan step or path point well above the start of its scan or path, or an unconverged geometry — is unusual: say so, ask the person one question with a recommendation (usually, seed the search from the relaxed minimum instead, unless the strained shape is what they want searched, in which case hold the group that defines it), and write and run the search only on their answer. A relaxed, converged seed needs no question.

Copy this checklist and keep it up to date:

    CREST job:
    - [ ] the person named the runtype, the method, the solvent (or none) and any group to hold
    - [ ] an ORCA level: the person heard what it costs and gave an explicit yes
    - [ ] judge the seed before a relaxed search: where it comes from and its energy against the relaxed structure it was derived from; ask one question with a recommendation when it is strained or high
    - [ ] derive SRC --crest RUNTYPE --method M --draft DIR; report the check's findings
    - [ ] after any edit of job.toml: check DIR again
    - [ ] run DIR only when the person says so, then wait for it the long-job way: background with a --timeout past the search's own, or, where the shell cannot, wait DIR --report and end the turn
    - [ ] read the result: energies DIR and geom DIR --point N; connectivity DIR after ancopt

## Holding atoms

`--hold SPEC` writes `job.xcontrol`: a `$constrain` block that holds the group's shape against `job.xyz` (force constant `--hold-force`, default 0.5 Eh/bohr²), and, for `imtd-gc`, `nci-mtd` and `entropy`, a `$metadyn` block over every other atom, so the search moves only them. The TOML names it with `constraints = "job.xcontrol"`, and the block's `reference=job.xyz` is the geometry it holds. It is `$constrain`, not `$fix`, because measured on xtb 6.7.1 with GFN-FF, `$fix atoms:` and `$fix freeze:` left the atoms as free as no constraint at all, while `$constrain` held them. It holds the group's shape, not its absolute position. `protonate`, `deprotonate` and `tautomerize` refuse `--hold`: they change the atoms. SPEC is ORCA's 0-based ranges; take it from the `as select` line of `chemchi view`.

## An ORCA level

`--method orca` writes a level that calls ORCA: CREST runs one ORCA calculation for every
energy and gradient. `--orca-input "! …"` is the whole ORCA input, written to
`DIR/job.orcatemplate`: CREST passes only a template's first line to ORCA, so put
parallelism (`PAL4`) and solvation (`CPCM(water)`) on that line; ORCA's memory stays at its
default. `--orca-cmd PATH` is the ORCA binary (default `CHEMCHI_ORCA`, else `orca` on PATH).
The charge comes from the job, and the job must be closed-shell: CREST 3.0.2 gives ORCA the
`uhf` value as the multiplicity, so `derive` refuses any other multiplicity than 1; for an
open-shell job, offer a plain ORCA job instead. `check` reports an ORCA level
whose `uhf` is not 0 (`crest_orca_spin`), and a level with no `orca_cmd` is an
error too: CREST then cannot start ORCA. `--solvent` is refused with it, and because
CREST refuses a `!` line containing `opt`, `freq` or `md` anywhere, `SMD` cannot be used.
`--hold` works as for a GFN level.

What it costs is the person's call. Before writing one, tell them, and wait for an explicit yes:

- `ancopt`: a plain ORCA optimization gives the same result faster, because CREST starts ORCA
  again for every step; offer `chemchi derive SRC --keywords "! … Opt" --draft DIR`, or
  `chemchi new FILE --charge C --mult M --draft DIR` from a structure file.
- a search, `entropy`, a protonation runtype or `dynamics`: thousands of ORCA calculations. The
  usual route is the search at a GFN method, then ORCA jobs on the lowest structures
  (`chemchi geom DIR --point N` into a file, then `chemchi new` on it).

`check` warns about the cost on every ORCA level (`crest_orca_cost`), whoever wrote the file:
pass that warning on. It also reports a template of more than one line and what else CREST would
refuse (`$new_job`), warns when `PAL` needs a missing `mpirun`, and warns about CREST 3.1 keys
(`orca_input`, `orca_memory`, `orca_maxcore`, `ncores`, a level's `threads`), which earlier builds stop on.

## Running it and reading the result

`chemchi run DIR` starts `crest job.toml` (the binary from `--crest PATH`, `CHEMCHI_CREST`, the nearest `.chemchi.env`, or PATH), detached; `chemchi wait DIR --until done` waits for it the long-job way — in the background with a timeout past the search's own, or reported with `chemchi wait DIR --report` — and `chemchi stop DIR` ends it. A conformer search has milestones besides `done`: `chemchi wait DIR --until "mtd>=N"` returns when N MTDs of the iteration it is in now are done, `--until "iteration>=N"` when it reaches metadynamics iteration N, and `--until "stage=NAME"` when it is in one of `initial optimization`, `MTD iteration N`, `ensemble optimization`, `final optimization` or `final ensemble` (the name ignores case, spaces, `-` and `_`, so `stage=final-ensemble` works). A CREST condition is refused for an ORCA job. A finished search's ensemble is a path: `chemchi energies DIR` is one row per structure with its dE from the lowest, and `chemchi geom DIR --point N` is structure N. An `ancopt` run reads like an optimization: `chemchi energies DIR` per cycle, then `chemchi connectivity DIR` before trusting it. `chemchi input DIR` says what the job file asks for. `chemchi check DIR` warns when an earlier run's state is still in the directory — a `crest.restart`, a name ending `.mdrestart`, a `METADYN*` or `calculation.level.*` directory, or a leftover ensemble — with the code `crest_run_state`; pass that warning on, because a new run may resume from it or be confused by it, and say that removing it is the person's call: a restart file is a resumable run, and chemchi removes nothing.

The binary must be an executable file whose `--version` says
`Conformer-Rotamer Ensemble Sampling Tool`, and a stand-in or a wrong program
is refused. CREST takes its threads from `threads` in `job.toml`. The run
gets the parent's environment plus `OMP_STACKSIZE=4G` unless the parent sets
it, and the child's stack soft limit is raised to the hard limit. `run`
refuses a login node, a job already running, a check error or an existing
`<stem>.out` (`--rerun` keeps it as `<stem>.out.N`), makes every check with
`--dry-run`, reports a program that dies within `--settle` seconds with its
exit status, records `<stem>.<program>.pid` and shows the started job in the
TUI. `run --json` carries `program` and `binary` beside the ORCA keys.

An existing `job.xtb` or `job.crest` job file still runs: the binary for it
comes from `--xtb PATH`/`--crest PATH` on `run`, else
`$CHEMCHI_XTB`/`$CHEMCHI_CREST`, else `xtb`/`crest` on PATH, and a one-line
command's thread flag (`-P N`/`--parallel N` for xtb, `-T N` for CREST)
becomes `OMP_NUM_THREADS`. `check` reads the job file before it runs. `stop`
ends the `xtb`/`crest` processes whose working directory is the job's and
whose command line names the job's input file (`job.toml`, or the coordinate
file of a one-line job), with their descendants; a job SLURM runs is refused
with the `scancel` command, as for ORCA. Remote roots (`HOST:PATH`) refuse
`derive --crest`, `run` and `stop`.

## What is not supported

- a CREST level that calls a program other than ORCA, and ORCA's own files from a run (`ORCA.out`, `ORCA.engrad`): chemchi reads the CREST log only;
- QCG explicit solvation: CREST takes it on the command line only, not in an input file;
- the ensemble runtypes (`screen_ensemble`, `ancopt_ensemble`), `sp` and `numhess`: CREST accepts them in a hand-written `job.toml`, but chemchi does not write them or read their results;
- an MD trajectory: `dynamics` writes `crest_dynamics.trj`, which chemchi does not show.
