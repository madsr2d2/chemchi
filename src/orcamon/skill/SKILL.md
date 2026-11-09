---
name: orcamon
description: Monitors and inspects ORCA quantum-chemistry jobs and the CREST and xtb runs beside them (status, convergence, energies, geometries, frequencies, errors, waiting for a job), and prepares new ones: derives, edits, builds and checks ORCA inputs, writes CREST conformer searches, molecular dynamics, entropy and protonation jobs, explores a reaction from one molecule or two partners at xtb, and runs or stops a job when asked. Use instead of grep/tail/cat on ORCA or CREST output. Use it FIRST whenever the person refers to what is on their screen ("this", "these atoms", "the bond I picked", "what am I looking at", "the model I'm viewing", "show me"): run `orcamon view`, and use `orcamon focus` to put something in front of them.
---

# orcamon: ORCA jobs from the command line

`orcamon` reads ORCA inputs and outputs and answers in a few bounded lines.
Use it instead of `grep`, `tail` or `cat` on `.out` files. Those files run to
hundreds of MB and are easy to misread: a multilayer job prints several
energies per geometry, a relaxed scan restarts its cycle count at every step,
and an output ending "ORCA TERMINATED NORMALLY" can still hold an
unconverged optimization.

A JOB argument is a job directory, a `.inp`/`.out` file, or part of a job's
label as `orcamon ls` prints it; commands look under `--root` (default: the
current directory). Several matches are refused with the candidates (exit 2):
ask the person which they mean, or use the fuller label their words give.

## Contents

- Start here
- Status
- Attention flags
- Waiting
- Working beside a person
- Read next
- Other rules

## Start here

```
orcamon ls --attention        # every job with attention flags, and why
orcamon files JOB             # what its directory holds, one line per kind
orcamon show JOB              # one job: what it is, where it got, what is wrong
```

Use `orcamon files JOB` instead of `ls -l` or `du` on a job directory: a
numerical Hessian's thousands of displacement scratch files are counted in a
handful of lines, and no scratch name is printed.

`orcamon sites JOB` lists a geometry's candidate reacting atoms by role, with each role's Fukui index, its symmetry class and its formal charge, and whether the molecule is rigid: propose a reacting pair or a one-molecule reaction from that list, never by counting atoms. Atoms of one class are one site, so a rank within a class is not a chemical preference: prefer the class, and add `--pairs` to see which candidate pairs are within 4.5 Å in this geometry and the ring a formed bond would close — reachability, not a recommendation. A weak nucleophile (a neutral alcohol or ether O) needs deprotonation or activation the workflow never does: prefer a strong one, or run `sites` on the deprotonated protomer.

`orcamon explore FOLDER --screen`, `--plan` and `--ts` run one tier of a one-molecule or two-partner exploration each; `--status` says where it stands, printing only the Candidates with something to report, and `--status --all` prints every row. `orcamon changes JOB JOB_END --against SET` says whether a job's bond graph is the set's reaction.

In `ls`, PROGRESS `cyc 41/200` is cycle 41 of at most 200 (MaxIter), and
`step 4/15·7` is scan step 4 of 15, cycle 7 within it. IMAG counts the final
frequencies' imaginary modes (`0` none, `-` none read); `ls` exits 1 when a
listed job is failed or stopped, which is about the jobs, not the command.

`orcamon ls --levels` lists the methods a tree uses, newest first; `--method
TEXT` keeps the jobs at one.

Read the plain text yourself. Add `--json` when a program parses it: one JSON
document with a `schema` key, units in the key names (`_eh`, `_kj_mol`, `_s`),
and `attention` a list of `{code, message}`.

## Status

| status | means | look next |
|---|---|---|
| `running` | alive (or output still fresh when liveness is unknown) | `orcamon conv JOB` |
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

## Attention flags

| code | means | look next |
|---|---|---|
| `failed` | ORCA error, first error line quoted | `orcamon errors JOB` |
| `stopped` | ended without a termination line | `orcamon tail JOB` |
| `quiet` | no output for a long time | `orcamon tail JOB` |
| `opt_not_converged` | hit MaxIter (a scan names the step) | `orcamon conv JOB`, `orcamon energies JOB` |
| `scan_incomplete` | a relaxed scan terminated normally before its last step | `orcamon energies JOB`, `orcamon tail JOB` |
| `irc_not_converged` | an IRC direction hit MaxIter before reaching a minimum | `orcamon energies JOB` |
| `ts_hessian` | a TS search whose Hessian does not have exactly one negative eigenvalue | `orcamon conv JOB` (neg eig column) |
| `ts_imaginary` | final frequencies of a TS with other than one imaginary mode | `orcamon freqs JOB` |
| `minimum_imaginary` | final frequencies of a minimum search with an imaginary mode | `orcamon freqs JOB` |
| `freq_missing` | a finished job that asked for frequencies has no final frequency block (the negative-eigenvalue count is the optimizer's) | `orcamon show JOB`, `orcamon freqs JOB` |
| `qm2_errors` | the low-level (QM2) region's calculation reported errors | `orcamon errors JOB` |
| `hessian_incomplete` | a numerical frequency did not finish: no frequencies were produced | `orcamon errors JOB` |
| `docker_topology` | DOCKER kept no pose because its topology check rejected every optimisation, as when the pair reacts as it docks | `orcamon dock --no-topology-check` (new-jobs.md) |
| `no_log` | an xtb or CREST run found without a log: its status comes from its process and file ages | `orcamon show JOB` |

Imaginary modes are counted, and every one is reported, however small. Whether a
-15 cm⁻¹ mode matters is a chemistry judgement, so report it and let the
person decide. Frequencies from a Hessian computed mid-optimization are
shown as `(Hessian at cycle N, not the result)` and raise no flag; `freqs`
names such a block as the starting Hessian's, gives the job no frequencies,
and `freqs --mode` refuses it.

## Waiting

```
orcamon wait JOB --until done
```

`done` means finished, failed or stopped; `finished` means ORCA terminated
normally. The exit code follows the status only, so a job can finish, exit
0 and still carry a flag: read the flags in the summary `wait` prints.
`wait` blocks and polls. Its default timeout sits below a 10-minute
tool-call ceiling. On timeout it exits 4 and prints where each job stands
and what moved during the wait. The conditions are listed in
reference.md. `--until change` returns on a new status or a new flag.

Wait for a running job with `orcamon wait`, in one of the two ways below. A
`sleep` loop around `show`, `conv` or `tail` holds your turn, and the person
has to interrupt you to speak.
- If your shell can run a command in the background and wake you when it
  exits, run `wait` that way, with a timeout longer than the job needs.
- If it cannot, take one look and hand the turn back. Report where it stands
  with `orcamon wait JOB --report`: it polls once, prints one line per job and
  exits without blocking, so run it in place of a `sleep` loop before you
  tell the person what is running. It never exits 4; its exit code follows
  the status (1 when a reported job is failed or stopped), and with `--until`
  each line says whether the job meets it now. Then, in a few lines, say how far it has
  got, your estimate of the time left and what you will do when it ends; then
  end your turn, and check again when the person next writes.

## Working beside a person

A person may be watching the same jobs in `orcamon tui`, usually in the pane
beside yours. When they say "this", "these atoms", "the bond I picked" or
"what I'm looking at", run `orcamon view` first. It says which job and which
geometry their TUI shows and how many atoms that geometry has, the atoms they
picked — ORCA's 0-based numbers, as the TUI labels them — with their elements
and the distance, angle or dihedral between them, and two ready commands:
`as measure` for the picked atoms and `as XYZ` for the geometry. A geometry
`view` calls `provisional (not a result)` is a conformer of a CREST search
that is still running: it comes with no command, because nothing can address
it until the run ends, so say that instead of measuring or editing it. `view`'s
`group` line is the set the person gathered with `g`, and `as select` names
it. When they say they "selected the atoms for the QM region" of a job that
is not multilayer, that group is the region they mean, and `selection none`
beside it is normal. When the picked atoms can be edited, `view` also gives
an `as edit` line; when they
cannot (an angle whose middle atom is not bonded to both others, two atoms of
one fragment that are not bonded), a `note` says why. The person can make the
same edit themselves in the TUI (`e` adds an edit, `+`/`-` step the newest
one, `w` writes the pending edits as one draft job and sets its keywords as
they write it): edits they have not written show in `view` as a
`draft` line naming every pending edit, oldest first
(`3 edits: <a> · <b> · <c>`), and a written one is simply the job their TUI
shows. While any are pending,
`as measure`, `as edit` and the selection `note` are on the job's own geometry,
not the drafted one. The person can also move atoms between the QM
region and the environment of a multilayer job with `G` in the TUI; a change
they have not written shows in `view` as `QM region`, with an `as derive`
line that writes it (fill in a DIR, as `as edit`); `escape` drops it. Their
job list is a tree whose rows name the file each job is read from (`job.out`,
`job.inp`, `job.toml`) and whose closed folders still count what needs a look,
and `?` shows them every key; neither changes what `orcamon view` reports.
Delete, move or rename job files only when the person explicitly asks
for it (see Other rules). An atom number means
something only in the geometry it was picked in: a QM/MM job's printed
geometry can hold fewer atoms than the system, so keep the `--point`,
`--step` or `--cycle` those commands carry when you run `orcamon measure`,
`orcamon geom` or `orcamon snapshot` yourself. "Following
the job" means their pane follows the job's own newest geometry (an IRC's
TS); it never switches jobs by itself. `orcamon view` reads the newest live
TUI's view file, ignoring a pid that no longer exists. It exits 2 when no TUI
is running for this user on this machine: then ask which job and atoms they
mean, and work from their answer.

When the person asks why the TUI is slow, read the newest live TUI's scan
file (`scan-<host>-<pid>.json` under `$XDG_STATE_HOME/orcamon/`, or
`~/.local/state/orcamon/` when that variable is unset) and name the jobs with
the largest `parse_s`; its `pass_s` is how long the last scan took. A scan
every few seconds reads in full only the job the person opened and the jobs
that are running; every other row takes its status from the end of the job's
log. `last_full` holds the last full pass -- the walk at start or one `r`
asks for -- and its `discover_s` is how long finding the jobs in the tree
took; between full passes a directory is re-listed when its modification
time changed, and again while that change is still recent. No profiler is
needed.

`orcamon focus JOB` puts a job in front of the person: their TUI jumps to it,
with `--atoms 129,55` ringed and measured, `--point`, `--step` or `--cycle`
for one geometry, and `--mode N` animated. Use it to show what you are talking
about, and to show a proposed structure before anything runs: write the draft
input beside the others and focus it — the TUI draws a job's input geometry
before there is any output. It waits up to `--timeout` seconds (default 5) for
the TUI to take the request; a request it cannot match yet is kept for 10 s
and one rescan, so a job found a moment later still arrives, and `--timeout 0`
queues it and returns at once; exit 4 means it was not taken in time and is
still queued, exit 2 that it could not show it. The person can press `b` to
go back.

## Read next

Read the whole file named for the task before acting on it:

| task | file |
|---|---|
| reading a job closely: convergence, energies, frequencies, geometries, paths, errors | [monitoring.md](monitoring.md) |
| a new ORCA job from a job or a structure, checking an input, running a job | [new-jobs.md](new-jobs.md) |
| changing a geometry, measuring, selecting a group of atoms, connectivity | [editing.md](editing.md) |
| replacing atoms with a fragment | [building.md](building.md) |
| CREST: conformer searches, MD, entropy, protonation, optimizations, a level that calls ORCA | [crest.md](crest.md) |
| one molecule (a Unimolecular reaction: rearrangement, elimination, ring opening, sigmatropic shift, dissociation) or two partners, with or without a product or a mapped reaction, to a table of observed reactions and their Seed sets at the xtb level: the enumeration, the screen, the plan and the TS search | [explore.md](explore.md) — read its short path first |
| a reaction barrier from a TS job: its two endpoints, the single-point level, the free energy and rates | [barrier.md](barrier.md) |
| a transition state on a multilayer host: one QM-first round, a second only when the saddle was lost, the full `OptTS Freq` and the single point | [ts-multilevel.md](ts-multilevel.md) |
| relaxing a multilayer host around a minimum or a TS: the bounded CREST search, the discard, the ranking and the keeper | [host-relax.md](host-relax.md) |
| tidying the project while the exploration goes on: the tidy pass, `TREE.md`, keepers and the exploration archive | [canonical-layout.md](canonical-layout.md) |
| one command's flags | `orcamon CMD --help` first; [reference.md](reference.md) only when you need several commands at once |

`orcamon notes JOB` prints a job's Note -- the leading comments saying what
the job is for -- and its Provenance lines, the drafts or new jobs its
geometry came from: read it before reasoning about a job's mechanism, atom
roles or where its geometry came from, instead of opening the raw `.inp`
yourself.

`orcamon dock HOST GUEST --draft DIR` writes one xtb docking job per guest
conformer under `DIR/g<N>/`, or with `--orca-docker` an ORCA-DOCKER job. It
needs xtb 6.7.0 or a build containing PR #1089, and `--no-topology-check`
keeps a pose that reacts as it docks. Read [new-jobs.md](new-jobs.md).
Before changing anything:
- ask the person before `--replace`, and pass `--yes` only after their explicit yes;
- let `orcamon edit` and `orcamon select` compute coordinates and assemble atom lists;
- start a job only when the person asks for that job;
- delete, move or rename job files only with the person's explicit yes for
  those exact files, and only for a job `orcamon show` says has ended.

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
  and says so when it could not decide. See `--liveness` in reference.md.
- `orcamon tui` is the interactive view for a person. An agent should not
  start it.
- Only `orcamon tui` needs a terminal; every other command runs as it is from
  an agent's shell, with no special environment.
- Start a job with `orcamon run` and stop one with `orcamon stop` only when
  the person has asked for that job: `orcamon stop` is the one way to end a
  running job, and a running job's files stay as they are. `orcamon stop JOB`
  ends the job's whole ORCA process tree on this machine — SIGTERM, then
  SIGKILL after `--grace` seconds — and nothing else; a job SLURM runs is
  stopped with `scancel`.
- `orcamon run` gives the job the environment in the nearest `.orcamon.env`
  at or above the root (`--env-file FILE` for another file): `KEY=VALUE` lines,
  `#` comments, no shell, the process environment winning on a clash, and a
  missing file is fine. A project whose QM/XTB jobs need ORCA's `XTBEXE` wrapper
  puts it there, so the job starts with it without the caller exporting anything.
  The same file may also name the binary — `ORCAMON_ORCA`, `ORCAMON_CREST`,
  `ORCAMON_XTB` — when the process environment does not, so a machine that
  keeps CREST off the `PATH` records it once instead of passing `--crest`
  every call; when no binary is named anywhere, the refusal names that file.
  `orcamon run JOB --dry-run` names the file and the keys it sets.
- When the person names a wrapper for ORCA's xtb, or `orcamon run` reports a
  binary it cannot find, find the path once and then ask the person one
  question that names the exact `KEY=VALUE` lines you would add to the root's
  `.orcamon.env` or the nearest one above it (`XTBEXE=/abs/path/wrapper`, or
  `ORCAMON_CREST=/abs/path/crest`). Write them only on their yes. Use absolute
  paths: the file has no shell expansion, so `~` and `$VAR` stay literal. An
  existing `.orcamon.env` keeps its other lines: add yours beside them. The
  file is this machine's; whether it is committed is the person's call. With
  it recorded, start the job plainly with `orcamon run JOB`: the file gives it
  the variable. Afterwards `orcamon show JOB` says whether the run had it.
- To free space in a job's directory, run `orcamon clean JOB --scratch
  --dry-run` first, then the same with `--yes`. It removes only the job's own
  displaced-gradient, cosmo, gbw and tmp scratch files and keeps the input,
  output, Hessian, geometry and the final `<stem>.gbw`; it refuses a job that
  may still be running.
- orcamon's commands never delete results; the TUI deletes only what a person
  selects and confirms. When the person asks you to move or delete job files,
  first list exactly what will change: every path, its
  destination for a move, and for a directory what it holds (`orcamon files
  JOB`). Check with `orcamon show JOB` that the job is not running, and wait
  for their explicit yes to that list. Then change only those paths with
  `mv` or `rm`, each path named exactly as you listed it. When the person is
  unsure, offer to move rather than delete. That yes is for the person's own
  job files: a draft you have just written and not
  run is yours and holds no result, so replacing or removing it needs no
  confirmation.
- `orcamon` warns on stderr when the installed skill differs from the running
  orcamon (the TUI at start); `ORCAMON_NO_SKILL_CHECK=1` silences it, `orcamon skill --check` is the detailed form.
- Name a method in full when you report it: GFN2-xTB, not "GFN2", "XTB2"
  or "xtb". xtb is the program that runs the GFN-xTB methods, so a person
  asking for "xtb" may already have it; `orcamon input JOB` says which
  method each layer of a job uses.
