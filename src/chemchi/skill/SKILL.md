---
name: chemchi
description: Computational chemistry work from a terminal: monitors and inspects ORCA jobs and the CREST and xtb runs beside them (status, convergence, energies, geometries, frequencies, errors, waiting for a job), and prepares new ones: derives, edits, builds and checks ORCA inputs, writes CREST conformer searches, molecular dynamics, entropy and protonation jobs, explores a reaction from one molecule or two partners at xtb, and runs or stops a job when asked. Use instead of grep/tail/cat on ORCA or CREST output. Use it FIRST whenever the person refers to what is on their screen ("this", "these atoms", "the bond I picked", "what am I looking at", "the model I'm viewing", "show me"): run `chemchi view`, and use `chemchi focus` to put something in front of them.
---

# chemchi: computational chemistry from the command line

`chemchi` reads ORCA inputs and outputs and answers in a few bounded lines.
Use it instead of `grep`, `tail` or `cat` on `.out` files. Those files run to
hundreds of MB and are easy to misread: a multilayer job prints several
energies per geometry, a relaxed scan restarts its cycle count at every step,
and an output ending "ORCA TERMINATED NORMALLY" can still hold an
unconverged optimization.

A JOB argument is a job directory, a `.inp`/`.out` file, or part of a job's
label as `chemchi ls` prints it; commands look under `--root` (default: the
current directory). Several matches are refused with the candidates (exit 2):
ask the person which they mean, or use the fuller label their words give.

## Contents

- Start here
- Status
- Attention flags
- Waiting and long calls
- Working beside a person
- Read next
- Other rules

## Start here

```
chemchi ls --attention        # every job with attention flags, and why
chemchi files JOB             # what its directory holds, one line per kind
chemchi show JOB              # one job: what it is, where it got, what is wrong
```

Use `chemchi files JOB` instead of `ls -l` or `du` on a job directory: a
numerical Hessian's thousands of displacement scratch files are counted in a
handful of lines, and no scratch name is printed.

`chemchi describe JOB` is the one structure report: its constitution, named groups and candidate reaction sites, and with `--ref` what changed. Run it first on any new molecule or product, then read (describe.md) for the site classes, the flags, the seven verdicts and the stereo rule.

`chemchi pot status FOLDER` is the unified front door for single-step and multi-step reaction pots (`pot.toml`, optional `[conditions]`, and single-step `plan`/`ts`/`species` wrappers). `chemchi explore FOLDER --plan` and `--ts` run one tier of a one-molecule or two-partner exploration each; `--status` says where it stands (`--all` for every row) and `--species` lists distinct verified species. `chemchi campaign status FOLDER` inspects a multi-step `campaign.toml` over explore folders and state jobs. `chemchi changes JOB JOB_END --against SET` says whether a job's bond graph is the set's reaction.

In `ls`, PROGRESS `cyc 41/200` is cycle 41 of at most 200 (MaxIter), and
`step 4/15·7` is scan step 4 of 15, cycle 7 within it. IMAG counts the final
frequencies' imaginary modes (`0` none, `-` none read); `ls` exits 1 when a
listed job is failed or stopped, which is about the jobs, not the command.

`chemchi ls --levels` lists the methods a tree uses, newest first; `--method
TEXT` keeps the jobs at one.

Read the plain text yourself. Add `--json` when a program parses it: one JSON
document with a `schema` key, units in the key names (`_eh`, `_kj_mol`, `_s`),
and `attention` a list of `{code, message}`.

## Status

| status | means | look next |
|---|---|---|
| `running` | alive (or output still fresh when liveness is unknown) | `chemchi conv JOB` |
| `quiet` | liveness unknown and no output for a while; could be a long silent step | `chemchi tail JOB` |
| `queued` | the scheduler has it pending | nothing yet |
| `finished` | ORCA terminated normally. It does NOT mean the result is good: read the flags | the flags |
| `failed` | ORCA printed an error | `chemchi errors JOB` |
| `stopped` | gone without a termination line (killed, time limit, lost node) | `chemchi tail JOB` |
| `not run` | an input with no output | `chemchi input JOB` |

A job `chemchi run` started records its process, so where liveness cannot tell
(`liveness: pidfile` in `show`), a job whose process is gone reads `stopped`
rather than `running`. `liveness: pidfile` speaks only for the run
`chemchi run` started; if the person restarted the job some other way,
ask them before reporting it stopped.

## Attention flags

| code | means | look next |
|---|---|---|
| `failed` | ORCA error, first error line quoted | `chemchi errors JOB` |
| `stopped` | ended without a termination line | `chemchi tail JOB` |
| `quiet` | no output for a long time | `chemchi tail JOB` |
| `opt_not_converged` | hit MaxIter (a scan names the step) | `chemchi conv JOB`, `chemchi energies JOB` |
| `scan_incomplete` | a relaxed scan terminated normally before its last step | `chemchi energies JOB`, `chemchi tail JOB` |
| `irc_not_converged` | an IRC direction hit MaxIter before reaching a minimum | `chemchi energies JOB` |
| `ts_hessian` | a TS search whose Hessian does not have exactly one negative eigenvalue | `chemchi conv JOB` (neg eig column) |
| `ts_imaginary` | final frequencies of a TS with other than one imaginary mode | `chemchi freqs JOB` |
| `minimum_imaginary` | final frequencies of a minimum search with an imaginary mode | `chemchi freqs JOB` |
| `freq_missing` | a finished job that asked for frequencies has no final frequency block (the negative-eigenvalue count is the optimizer's) | `chemchi show JOB`, `chemchi freqs JOB` |
| `qm2_errors` | the low-level (QM2) region's calculation reported errors | `chemchi errors JOB` |
| `hessian_incomplete` | a numerical frequency did not finish: no frequencies were produced | `chemchi errors JOB` |
| `docker_topology` | DOCKER kept no pose because its topology check rejected every optimisation, as when the pair reacts as it docks | `chemchi dock --no-topology-check` (docking.md) |
| `crest_charge_mismatch` | a TOML CREST run whose log prints a molecular charge other than the job's (CREST 3.0.2's `tautomerize` runs at charge 0 whatever `chrg` says); not raised for `protonate` or `deprotonate` | `chemchi show JOB`, `chemchi input JOB` |
| `no_log` | an xtb or CREST run found without a log: its status comes from its process and file ages | `chemchi show JOB` |

Imaginary modes are counted, and every one is reported, however small. Whether a
-15 cm⁻¹ mode matters is a chemistry judgement, so report it and let the
person decide. Frequencies from a Hessian computed mid-optimization are
shown as `(Hessian at cycle N, not the result)` and raise no flag; `freqs`
names such a block as the starting Hessian's, gives the job no frequencies,
and `freqs --mode` refuses it.

## Waiting and long calls

```
chemchi wait JOB --until done
```

`done` means finished, failed or stopped; `finished` means ORCA terminated
normally. The exit code follows the status only, so read the flags in the
summary `wait` prints even when it exits 0. `wait` blocks and polls; its
default timeout sits below a 10-minute tool-call ceiling, and on timeout it
exits 4 with where each job stands and what moved during the wait. Conditions
are in reference.md; `--until change` returns on a new status or a new flag.

Run a call that does work in the background, where the shell wakes you when
it exits, and report the result then: `chemchi wait`; `chemchi explore FOLDER
--plan` and `--ts` (explore.md); any command on a `HOST:PATH`
root, whose mirror syncs first. A `sleep` loop around `show`, `conv` or
`tail` holds your turn too. A read that answers at once, `show` or `view`,
stays in place: its output is your next step.

If the shell cannot background and wake you, take one look and hand the turn
back: `chemchi wait JOB --report` polls once, prints one line per job and
exits without blocking, so it stands in for a `sleep` loop. It never exits 4;
its exit code follows the status (1 when a reported job is failed or stopped),
and with `--until` each line says whether the job meets it now. Then say how
far it has got, your estimate of the time left and what you will do when it
ends; end your turn, and check again when the person next writes.

## Working beside a person

A person may be watching the same jobs in `chemchi tui`, usually in the pane
beside yours. When they say "this", "these atoms", "the bond I picked" or
"what I'm looking at", run `chemchi view` first. It says which job and which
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
and `?` shows them every key; neither changes what `chemchi view` reports.
Delete, move or rename job files only when the person explicitly asks
for it (see Other rules). An atom number means
something only in the geometry it was picked in: a QM/MM job's printed
geometry can hold fewer atoms than the system, so keep the `--point`,
`--step` or `--cycle` those commands carry when you run `chemchi measure`,
`chemchi geom` or `chemchi snapshot` yourself. "Following
the job" means their pane follows the job's own newest geometry (an IRC's
TS); it never switches jobs by itself. `chemchi view` reads the newest live
TUI's view file, ignoring a pid that no longer exists. It exits 2 when no TUI
is running for this user on this machine: then ask which job and atoms they
mean, and work from their answer.

`chemchi focus JOB` puts a job in front of the person: their TUI jumps to it,
with `--atoms 129,55` ringed and measured, `--point`, `--step` or `--cycle`
for one geometry, and `--mode N` animated. Use it to show what you are talking
about, and to show a proposed structure before anything runs: write the draft
input beside the others and focus it — the TUI draws a job's input geometry
before there is any output. It waits up to `--timeout` seconds (default 5) for
the TUI to take the request; a request it cannot match yet is kept for 10 s
and one rescan, so a job found a moment later still arrives, and `--timeout 0`
queues it and returns at once; exit 4 means it was not taken in time and is
still queued, exit 2 that it could not show it (including if the person selects
another job or presses `b` while it waits — their navigation wins). The person
can press `b` to go back.

## Read next

Read the whole file named for the task first. Elemental files own one operation's mechanics: monitoring, new-jobs, docking, editing, building, crest.
Composite ones name that owner instead of its numbers: explore, barrier, ts-multilevel, host-relax, canonical-layout.

| task | file |
|---|---|
| reading a job closely: convergence, energies, frequencies, geometries, paths, errors, or the TUI's scan file when it is slow | [monitoring.md](monitoring.md) |
| a new ORCA job from a job or a structure, checking an input, running a job | [new-jobs.md](new-jobs.md) |
| docking two jobs: `chemchi dock`'s flags and point defaults, the folders it writes and the xtb build it needs | [docking.md](docking.md) |
| changing a geometry, measuring, selecting a group of atoms, connectivity | [editing.md](editing.md) |
| replacing atoms with a fragment | [building.md](building.md) |
| CREST: conformer searches, MD, entropy, protonation, optimizations, a level that calls ORCA | [crest.md](crest.md) |
| single-step and multi-step reaction pots (`pot.toml`): `[conditions]`, single-step `plan`/`ts`/`species`, `pot frontier` steering, `pot check-prep` isodesmic pH/pKa scoring, Target search, and minimax routes | [pot.md](pot.md) |
| one molecule (a Unimolecular reaction: rearrangement, elimination, ring opening, sigmatropic shift, dissociation) or two partners, with or without a product or a mapped reaction, to a table of observed reactions and their Seed sets at the xtb level: the enumeration, the plan and the Coordinate grids | [explore.md](explore.md) — read its short path first |
| legacy `campaign` alias for composing multi-step explore folders and state jobs (`protonate`, `deprotonate`, `tautomerize`, partner add/drop) into one layered species graph | [campaign.md](campaign.md) (unified workflow: [pot.md](pot.md)) |
| a reaction barrier from a TS job: its two endpoints, the single-point level, the free energy and rates | [barrier.md](barrier.md) |
| a transition state on a multilayer host: one QM-first round, a second only when the saddle was lost, the full `OptTS Freq` and the single point | [ts-multilevel.md](ts-multilevel.md) |
| relaxing a multilayer host around a minimum or a TS: the bounded CREST search, the discard, the ranking and the keeper | [host-relax.md](host-relax.md) |
| tidying the project while the exploration goes on: the tidy pass, `TREE.md`, keepers and the exploration archive | [canonical-layout.md](canonical-layout.md) |
| one command's flags | `chemchi CMD --help` first; [reference.md](reference.md) only when you need several commands at once |

`chemchi notes JOB` prints a job's Note -- the leading comments saying what
the job is for -- and its Provenance lines, the drafts or new jobs its
geometry came from: read it before reasoning about a job's mechanism, atom
roles or where its geometry came from, instead of opening the raw `.inp`
yourself.

Before changing anything:
- ask the person before `--replace`, and pass `--yes` only after their explicit yes;
- let `chemchi edit` and `chemchi select` compute coordinates and assemble atom lists;
- start a job only when the person asks for that job;
- delete, move or rename job files only with the person's explicit yes for
  those exact files, and only for a job `chemchi show` says has ended.

## Other rules

- Another machine: on a root of the form `HOST:PATH` (or `CHEMCHI_ROOT` set
  to one), every read command runs on a local mirror that chemchi brings up
  to date over ssh first. The paths `chemchi view` prints for such a TUI are
  mirror paths, which every command accepts. `chemchi edit`, `chemchi derive`,
  `chemchi check`, `chemchi run`, `chemchi stop`, `chemchi clean` and
  `chemchi files` refuse on a remote root for now. When a
  command says it cannot reach the host, ask the person to run
  `chemchi connect HOST` in a terminal.
- Where `squeue` is installed, liveness comes from SLURM, with this machine's
  own process table for anything SLURM does not list. `show` prints a
  `liveness:` line whenever the answer did not come from a local process,
  and says so when it could not decide. See `--liveness` in reference.md.
- `chemchi tui` is the interactive view for a person (an agent should not start it); every other command runs as it is from an agent's shell, with no special environment.
- Start a job with `chemchi run` and stop one with `chemchi stop` only when
  the person has asked for that job: `chemchi stop` is the one way to end a
  running job, and a running job's files stay as they are. `chemchi stop JOB`
  ends the job's whole ORCA process tree on this machine — SIGTERM, then
  SIGKILL after `--grace` seconds — and nothing else; a job SLURM runs is
  stopped with `scancel`.
- `chemchi run` gives the job the environment in the nearest `.chemchi.env`
  at or above the root (`--env-file FILE` for another file): `KEY=VALUE` lines,
  `#` comments, no shell, the process environment winning on a clash, and a
  missing file is fine. A project whose QM/XTB jobs need ORCA's `XTBEXE` wrapper
  puts it there, so the job starts with it without the caller exporting anything.
  The same file may also name the binary — `CHEMCHI_ORCA`, `CHEMCHI_CREST`,
  `CHEMCHI_XTB` — when the process environment does not, so a machine that
  keeps CREST off the `PATH` records it once instead of passing `--crest`
  every call; when no binary is named anywhere, the refusal names that file.
  `chemchi run JOB --dry-run` names the file and the keys it sets.
- When the person names a wrapper for ORCA's xtb, or `chemchi run` reports a
  binary it cannot find, find the path once and then ask the person one
  question that names the exact `KEY=VALUE` lines you would add to the root's
  `.chemchi.env` or the nearest one above it (`XTBEXE=/abs/path/wrapper`, or
  `CHEMCHI_CREST=/abs/path/crest`). Write them only on their yes. Use absolute
  paths: the file has no shell expansion, so `~` and `$VAR` stay literal. An
  existing `.chemchi.env` keeps its other lines: add yours beside them. The
  file is this machine's; whether it is committed is the person's call. With
  it recorded, start the job plainly with `chemchi run JOB`: the file gives it
  the variable. Afterwards `chemchi show JOB` says whether the run had it.
- To free space in a job's directory, run `chemchi clean JOB --scratch
  --dry-run` first, then the same with `--yes`. It removes only the job's own
  displaced-gradient, cosmo, gbw and tmp scratch files and keeps the input,
  output, Hessian, geometry and the final `<stem>.gbw`; it refuses a job that
  may still be running.
- chemchi's commands never delete results; the TUI deletes only what a person
  selects and confirms. When the person asks you to move or delete job files,
  first list exactly what will change: every path, its
  destination for a move, and for a directory what it holds (`chemchi files
  JOB`). Check with `chemchi show JOB` that the job is not running, and wait
  for their explicit yes to that list. Then change only those paths with
  `mv` or `rm`, each path named exactly as you listed it. When the person is
  unsure, offer to move rather than delete. That yes is for the person's own
  job files: a draft you have just written and not run is yours and holds no
  result, so replacing or removing it needs no confirmation.
- `chemchi` warns on stderr when the installed skill differs from the running
  chemchi (the TUI at start); `CHEMCHI_NO_SKILL_CHECK=1` silences it, `chemchi skill --check` is the detailed form.
- Name a method in full when you report it: GFN2-xTB, not "GFN2", "XTB2"
  or "xtb". xtb is the program that runs the GFN-xTB methods, so a person
  asking for "xtb" may already have it; `chemchi input JOB` says which
  method each layer of a job uses.
