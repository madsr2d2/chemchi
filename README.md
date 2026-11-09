# orcamon

Watch and query [ORCA](https://www.faccts.de/orca/) quantum-chemistry jobs
and the standalone xtb and CREST runs beside them, from the terminal. There
are two tiers, both built on one parser and one report model:

- **`orcamon tui`, for people**: every job under a directory, live, over
  ssh, with the job list, convergence charts, the geometry, and a
  notification when something needs you.
- **`orcamon <command>`, for agents** (and scripts, and people in a shell):
  short, bounded answers about a job, with `--json` on every command and
  meaningful exit codes. An agent no longer greps an 85 MB `.out` file.

A person and an agent always see the same numbers: the TUI's summary pane
and `orcamon show` are two renderings of one `JobReport`.

orcamon reads the live log, so its numbers are for monitoring and triage.
For numbers you will quote, read the finished job through ORCA's own
structured output (the property JSON) instead.

## Install

From a clone of this repository:

```
uv tool install '.[tui]'    # or: pipx install '.[tui]'
pip install .              # an agents-only server: standard library only
```

| extra | brings | for |
|---|---|---|
| (none) | nothing: the core and CLI are standard library only | every `orcamon <command>` |
| `tui` | textual, textual-plotext, plotext | `orcamon tui` |
| `procs` | psutil | liveness on a platform without `/proc` |
| `build` | rdkit | `orcamon build` (replace picked atoms with a fragment) |

Python 3.11 or later.

## ORCA, xtb and CREST are not included

orcamon ships no part of ORCA, xtb or CREST, and never downloads, installs or
redistributes them. It runs the binary you installed, in your own account,
under your own licence; `run` resolves the path and execs it.

That matters because ORCA is not open source. It is licensed by FACCTs and the
MPI für Kohlenforschung, free of charge for academic and private use only: work
for, with, or sponsored by a for-profit organization needs a commercial licence,
and so does a contract calculation for a third party. xtb and CREST are
LGPL-3.0. orcamon is not affiliated with, or endorsed by, FACCTs or the MPI für
Kohlenforschung.

The ORCA licence also governs the output ORCA writes, which it calls DATA: it
may be shared only for academic purposes, and software built on it must carry
the licence's conditions. So orcamon's tests, examples and documentation use
synthetic output only — never a real job's `.out` — and no command rewrites an
output file.

## For agents: the shipped skill

```
orcamon skill                        # print SKILL.md (the skill's instructions)
orcamon skill --file NAME            # print another of the skill's files (reference.md, …)
orcamon skill install                # write every file to ~/.claude/skills/orcamon/
orcamon skill install --project .    # or to ./.claude/skills/orcamon/
orcamon skill --check --project .    # 0 current, 1 stale or edited, 2 absent
```

The skill ships inside the package and is released with the commands it
describes: SKILL.md, its topic files and a generated `reference.md`. The
command reference is generated from the argparse parsers each time, so it
cannot list a flag that does not exist. The installed SKILL.md carries
`orcamon_version` in its frontmatter, and `--check` catches an upgrade that
was not followed by a reinstall, or a missing file.

## Status and attention flags

| status | meaning |
|---|---|
| `not run` | an input with no output |
| `queued` | the scheduler has it pending |
| `failed` | ORCA printed an error |
| `finished` | ORCA terminated normally; the flags say whether the result is good |
| `running` | alive, or output still fresh when liveness is unknown |
| `quiet` | liveness unknown and no output for `--quiet-after` seconds |
| `stopped` | gone without a termination line: killed, a time limit, a lost node |

Flag codes are part of the JSON contract: `failed`, `stopped`, `quiet`,
`opt_not_converged`, `scan_incomplete`, `irc_not_converged`,
`ts_hessian`, `ts_imaginary`, `minimum_imaginary`, `freq_missing`, `qm2_errors`,
`hessian_incomplete`, `docker_topology`, `no_log`.
A docking job that kept no pose because DOCKER's topology check rejected every
optimisation raises `docker_topology`; `dock --no-topology-check` keeps such a
pose, for a pair that reacts as it docks.
A finished job that asked for frequencies but produced no final frequency
block raises `freq_missing`: the negative-eigenvalue count it printed is the
optimizer's, not a frequency result.
A numerical frequency calculation that did not finish raises
`hessian_incomplete`: no frequencies were produced.
Imaginary modes are counted without a cutoff. Frequencies from a Hessian
computed mid-optimization are shown with their cycle and raise no
`ts_imaginary` or `minimum_imaginary` flag; a finished job left with only
such a block raises `freq_missing`.

An xtb or CREST run found without a log carries `no_log`: it has no
termination line to read, so its status comes from its process and the age
of its newest program file.

An IRC direction that stopped at MaxIter before reaching a minimum raises
`irc_not_converged`.

## Exit codes

| code | meaning |
|---|---|
| 0 | success; for `show` and `wait`, the job is not failed or stopped |
| 1 | the command worked, and the job (for `ls`: any listed job) is failed or stopped, or (`check`) the input has an error, or (`run`) ORCA exited at once |
| 2 | usage error, a job not found or ambiguous, or (view, focus) no TUI running |
| 4 | wait timed out, or focus was not taken by the TUI in time |
| 130 | interrupted |

## The JSON contract

Every command's `--json` prints one document, `{"schema": 1, ...}`, and
nothing else on stdout. That outer `schema` is the same for every
command, except `explore --status`: its document carries its own `schema`,
currently 4. Schema 2 added `candidates`, one row per Candidate; schema 3
reads every energy `explore` reports in kJ/mol, where schema 2 reported them
in kcal/mol; schema 4 names the route's `plan`, `scans`, `saddles`, `funnel`
and `reactions`, with each row's `rank`, `stage`, `scans`, `guesses`,
`saddles`, `ts` and `imaginary_modes`. `plan.json` is schema 5, with
`schema`, `solvent`, `ceiling`, `starts`, `pool`, `poses`, `scans`,
`charged_skipped`, `charged_concerted`, `conformers`, `crest` and
`nested_bound`; a scan has `kind`, `pose`, `bonds`, `answer`, `atoms`,
`changes` and `set`, and a Proton-transfer scan adds `held`, `proton` and
`held_separation`. `nested.json` is schema 1: `schema` and `attempts`, an
attempt holding the scan's keys plus `held`, `scanned` and
`held_separation`, and its `folder` once planned. `set.json` and `candidates.json`
each carry their own `schema`, currently 2: schema 2 removed the set's
`reacting_pair`, added the Candidates' `starts`, and stores energies and the
ceiling in kJ/mol, with a schema-1 file refused by every reader. A Candidate row whose TS job runs also carries `imaginary_modes`,
every imaginary mode that job holds. Units are in
the key names (`_eh`, `_kj_mol`, `_s`); an
absent value is `null`. `show --json` carries the full report under
`"job"`, with these keys:

`schema`, `label`, `path`, `stem`, `run_types`, `method`, `basis`,
`charge`, `mult`, `layers`, `multilayer`, `n_atoms`, `n_qm_atoms`,
`nprocs`, `maxcore_mb`, `status`, `liveness_source`, `sched_id`, `cycle`,
`max_cycles`, `scan_step`, `scan_total`, `scan_coordinate`,
`wall_time_s`, `last_output_age_s`, `opt_converged`,
`opt_maxiter_reached`, `phase`, `criteria`, `negative_eigenvalues`,
`imaginary_freqs`, `freq_cycle`, `hessian_done`, `hessian_total`,
`hessian_incomplete`, `xtbexe_set`, `energy_eh`, `energy_label`,
`delta_kj_mol`, `scan_max_kj_mol`, `scan_max_at`, `qm2_errors`,
`crash_lines`, `attention` (a list of `{code, message}`), `program`,
`conformers`.

`ls --json` gives `{"schema", "root", "jobs": [...]}`, the same keys
without `crash_lines` and `criteria`. The report has its own `schema`,
currently 7, and changing the report's key set bumps it; schema 2 added
`program` (`"orca"`, `"xtb"` or `"crest"`) and `conformers` (a CREST run's
final unique conformer count, else `null`). schema 3 added
`hessian_done` and `hessian_total`: a numerical Hessian's
displaced-geometry gradients started and its total, both `null` when no
such Hessian is running. schema 4 added `hessian_incomplete`, true when
ORCA printed that the numerical frequency calculation is not complete.
schema 5 added `phase`, a running job's current stage (`"SCF"`,
`"Optimization"`, `"Hessian"`, `"IRC"` or `"DLPNO triples"`) read from the
last recognized banner in its output, else `null`. schema 6 added
`xtbexe_set`, true when a run's output carries ORCA's line that it set
`XTBEXE` for xtb, false when the output shows an xtb call without that
line, and `null` when neither can be read. schema 7 removed the `stalled?`
status value and the `stalled` flag code, with the key set unchanged.

`freqs --json` gives the job's frequencies as `n_modes`, `imaginary` and
`lowest_real`, and `freq_cycle`. When the only frequency block is one an
optimisation computed on its way, such as an OptTS's `Calc_Hess` Hessian
before it stopped at MaxIter, `freq_cycle` is that block's cycle and the
other three are `null`: the block is not the job's result, and `freqs --mode`
refuses it too. The text names it as the starting Hessian's (cycle 1) or the
Hessian's at cycle N. `freq_cycle` is `null` for a final block.

`freqs --mode --json` carries `mode.share`, a multilayer mode's host share:
`{"qm_region": q, "host": h}`, each region's part of the mode's total squared
displacement as a fraction rounded to four decimals. It is `null` when the
job is not multilayer (whose text output has no share line), when its QM atoms
are not known, or when the log printed the mode on the QM region only -- the
host's part is then unknown, not zero. The text line reads
`share  QM region 85 % · host 15 %` with the percentages rounded.

`ls --levels --json` gives `{"schema", "root", "levels": [...]}`, each level
with `method`, `jobs`, `newest_age_s` and `newest_job`.

## Liveness: is the job running?

`--liveness auto|process|slurm|mtime` (default `auto`: `slurm` where
`squeue` is on PATH, `process` elsewhere).

- `process`: this machine's process table, read from `/proc` (psutil
  where there is none). A job is running when an `orca` driver or an
  `orca_*` module runs in its directory; where the driver names its input
  (`orca job.inp`), only that job is, and the directory's other jobs are
  not.
- `slurm`: `squeue --me`, matched to a job directory by working
  directory, exactly or as the ancestor of exactly one unfinished job. An
  ambiguous match is left unmatched and says so. A job squeue does not
  mention is looked up in the local process table. If no process is found,
  it is unknown while its output is fresh and not running after that.
- `mtime`: no process information (a copied or mounted tree). It never
  says a job is dead: a job is `running` while its output is fresh and
  `quiet` after `--quiet-after` (default 1800 s).

A job `orcamon run` started records `<stem>.orca.pid` beside it: the pid,
the host and the process's start time. When the probe cannot tell, that
file decides and `show` says `liveness: pidfile`: a process that is gone,
or a pid now used by another process, reads `stopped`, and a file from
another host is ignored. It speaks only for the run `orcamon run` started;
a job restarted some other way, where liveness cannot see it, can read
`stopped`.

## The TUI over ssh

- **The screen**: a narrow column on the left holds the job list, the
  selected job's summary and its convergence chart; the geometry pane takes
  the rest of the width and the full height, and names its job on its
  bottom border. `S` and `C` switch the summary and the chart off and on
  (the job list grows into the space), and `m` hides the column. `<` and `>`
  change the side column's width (24 to 72 cells, reset each launch). The
  summary is one labelled row per fact -- status, run types, level of
  theory, solvent, system and QM region, the resources the input asks for
  (procs, or threads for xtb/CREST), the reaction path (IRC, NEB),
  progress or result, imaginary modes, energy, then the flags. While
  a numerical Hessian is being built, a `hessian` row shows `x/N gradients`
  and disappears when the frequency block prints the result.

  The status column is short:

  | short | status |
  |---|---|
  | `run` | running |
  | `quiet` | quiet |
  | `queue` | queued |
  | `fin` | finished |
  | `fail` | failed |
  | `stop` | stopped |
  | `—` | not run |

  A folder row shows only its most severe kind and its count: `{n} fail`
  (failed or stopped) before `{n} run` (running or quiet) before
  `{n} queue`; empty when no job under it needs a look, and empty while a
  job's own folder is open, since the file row below it carries the status.

- **Geometry**: one pane, in text. Each cell is a braille character over a 2x4
  dot grid, so near atoms hide far ones, the atoms are shaded and distant
  atoms fade; the low-level (environment) layer fades harder with depth, so
  its near parts stay bright, and `x` shows the QM region through the
  environment. It is ordinary cell updates -- a few tens of KB a frame -- so
  it needs no graphics protocol and works in any terminal, inside tmux and
  over ssh. `v` cycles the representation -- CPK, vdW and wireframe -- and
  `h` hides hydrogens. Every job opens in CPK with fog on and the atom labels
  off, and a multilayer job (QM/MM, QM/XTB, ONIOM) also opens with
  see-through on; `v`, `f`, `x` and `l` change that until the next job. The
  pane's border title names the representation and what is on --
  `geometry (CPK · fog · see-through)` -- and never how it is drawn. `i`
  animates the job's imaginary normal modes, most negative first, and `n`
  steps through its real modes, lowest frequency first; `o` rocks the
  molecule. The pane paces its own frames, reads the depth of Textual's
  terminal writer queue and slows down while it is full, so a slow link
  settles at the rate it can carry. Atoms are depth-ordered shaded balls,
  filled at every size and shaded in three diffuse steps with a specular
  highlight, each dot from its own surface normal -- one under a dot across
  is a single braille dot -- with bonds as braille lines; a cell is one
  colour -- the mean of its ink snapped to its owner's ladder -- and goes to
  the atom that owns most of it, so a rim blends its ring and its fill, and
  fog fades by depth in three steps. The drawing is corrected for the
  terminal's cell shape, so the molecule keeps its proportions in any font.
  The pane draws the bond orders ORCA and xtb print -- dashed for a weak
  bond, two lines for a double, three for a triple -- for the geometry on
  screen; while following a job whose newest point has no orders block, the
  first printed geometry's block is drawn and the title says so
  (`orders: cycle 1`).
- **Theme**: `T` opens a theme picker of the 19 themes the chart and the
  geometry pane can draw with: the two ANSI ones are left out, because they
  draw with the terminal's own colours. Moving the highlight previews a theme, Enter
  keeps the previewed one and Escape puts back the one the picker opened on.
  Until a theme is chosen the TUI opens on `tokyo-night`. The choice is kept in
  `~/.config/orcamon/settings.json`
  (`$XDG_CONFIG_HOME/orcamon/settings.json` when the variable is set) and
  applied at the next start; an unknown saved name is ignored. Statuses, the
  summary, the chart's selected point, the geometry pane's background and the
  molecule's greys on a light theme all follow it; a status colour that would
  read too faintly on the theme's background is darkened or lightened until it
  stays readable.
- **The status line**: the jobs pane's bottom border holds the root (or a
  remote root's sync state) at rest. A refusal, a consequence or a warning
  takes it over, one message at a time, styled by severity; the next key
  that raises no message, or five seconds, returns it to its resting
  content. With the geometry pane maximized (`m`) the message moves to that
  pane's bottom border. The TUI raises no toasts.
- **Notifications**: `--notify off|bell|osc|all` (default `off`) announces a
  job that finishes, fails, stops or goes quiet, and a new flag.
  It uses the terminal bell and OSC 9 / OSC 777 desktop notifications.
  **Inside tmux the OSC sequences need `set -g allow-passthrough on`.**
  Off by default, and the TUI raises no toasts: a job event never takes the
  status line.
  `--on-event CMD` runs a command per event with `ORCAMON_EVENT`,
  `ORCAMON_JOB`, `ORCAMON_STATUS` and `ORCAMON_MESSAGE` set: ntfy, mail,
  a webhook.
- New jobs appear within a tick or two: a directory whose modification time
  changed is re-listed, and one that changed moments ago is looked at again
  on later ticks (`r` walks the whole tree). A job whose directory
  disappears is shown as `gone`.
- Keys: `q` quit, `r` refresh, `m` maximize the geometry, `<`/`>` narrow or
  widen the side column, `tab`/`shift+tab` move between the panes, `b`
  returns to where you were before the agent's last `orcamon focus`, `I`
  shows the selected job's input file, read-only; `I` or `esc` closes it, and
  `?` lists every key. Every pop-up — `?`, the theme picker, the atom prompt,
  the value prompts and the input pop-up — shares one frame and names on its
  bottom border the keys that close it. In the chart, left/right scrub through
  geometries, `end` follows the newest, and `a` shows all cycles of a scan. In
  the geometry pane, arrows rotate and tilt, Shift+arrows pan, `+`/`-`/`=`
  zoom unless the newest edit is live (then they step it), `l` toggles the
  atom labels, off by default (the atoms' index numbers, in both panes), `v`
  cycles the representation, `f` toggles fog, `x` shows the QM region through
  the environment, `i` animates the job's imaginary normal
  modes, `n` steps through its real modes, lowest frequency first, `s` picks
  atoms by number (up to four, as the labels show them; the pane title gives
  their distance, angle or dihedral, and picked atoms are ringed and labelled,
  environment atoms and hidden hydrogens included); ctrl+click adds or removes
  one atom in the group; `[`/`]` shrink and grow the group by a bond (`[`
  undoes the last `]` or `M`, then the outer layer), `M` makes it the whole
  molecule(s), and `g` moves the picks into it, or out, and clears them; `G`
  moves the group, or the picks when there is no group, between a multilayer
  job's QM region and its environment, previewed in the pane (`w` writes it,
  `escape` drops it); `t` adds a group move away from the picks, by a
  distance you type, to the pending edits; `e` asks for the picked distance,
  angle or dihedral with the current value filled in and adds what you type,
  so Enter at once adds an edit at the current value. The pane keeps the
  pending edits in the order they were made, each applied on top of the ones
  before it and drawing their composite; only the newest is live -- while the
  picks (and for a group move, the group) are the ones it was made with --
  and `+`/`-` step it by 0.05 Å, 1° or 5° (dihedral), or 0.25 Å for a group
  move, or zoom the camera when nothing is live. `E` lists the pending edits,
  oldest first, without changing any of them. `e` and `t` on the live edit
  retarget it from the geometry before it; on anything else they add another
  edit. `w` asks for the directory and then the keywords, pre-filled with the
  source job's, and writes every pending edit (and a pending QM change) as
  one new job beside the old one
  (the keywords replace the source's `!` lines, its
  geometry line points at the new XYZ, nothing is written into an existing
  directory; the draft drops a `%neb` or `%irc` block its keywords no
  longer run, and says so) and shows it, with `b` to go back. A TUI on a remote root does
  not edit. A click anywhere on an atom picks it — the one in front where
  atoms overlap, and on a bond the atom that half belongs to — and a second
  click drops it (a fifth drops the oldest); `escape` backs out one layer at a
  time: the newest pending edit first, then a pending QM change, then a
  running animation (a mode or the rocking molecule), then the picks, then
  the group.
  `h` toggles hydrogens, `p` steps through face-on principal-axis views,
  and `0` resets the camera. `o` rocks the molecule gently (+/-15 degrees
  over 6 s) to show it in the round; it is off by default, because a steady
  rock is noticeable over a slow ssh link. The pane rocks at up to about 24
  frames a second, fewer on a big system where a frame takes longer to build
  and fewer again when the link is behind its frames: the pane reads the
  depth of Textual's terminal writer queue and slows down while it is full,
  down to four frames a second, and it is back at full speed three frames
  after the queue drains, so a slow link settles at the rate it can carry
  instead of stalling the UI thread behind a backlog.
  The job list is a tree of folders and files: each job is the file it is
  read from — its log once it has one (`job.out`), else its input or job file
  (`job.inp`, `job.toml`) — under its directory's folder. The tree opens on
  the latest-started running job, else the job whose input or log changed most
  recently, its branch open and every other folder closed. It follows each
  pass's answer until the first full pass ends (on a remote root, until the
  first pass that starts after the first sync), or until the person presses
  a key, clicks or scrolls, or an agent focuses; `j`/`k` move,
  `l`/`h` open and close (or step in and out), `⏎`/space folds, `E` opens and
  `W` closes everything. A search field sits
  above the list: `/` focuses it, and typing filters live to a flat list of
  the jobs whose label or shown file matches as a case-insensitive
  subsequence (`mopt` finds `mol_opt`), substring matches before
  subsequence-only ones, each group in the jobs' order; a flat label too long
  for its column keeps the end, prefixed with `…`, so deep siblings stay
  apart; `escape` clears the query and returns focus to the tree. Pressing
  `s` sorts by the `status` column and `a` by `job`, just as a click on that
  column's header does — `status` puts the jobs that need a look first with
  running on top, `job` is A→Z — the first press sorts, a second reverses it
  and a third returns to the tree, with a ▲/▼ on the active header. An active
  sort overrides the search's ranking. Search and sort are independent: a
  query's matches come back in the sorted order, clearing the query keeps the
  sort, and leaving sort mode keeps the query. `d` (or the Delete key) asks to
  delete the selected row: one job's file, or a folder and everything under it
  (the popup names the exact path and, for a folder, its file and job counts).
  `⏎` removes it permanently and `esc` cancels, and the row leaves the list at
  once before a rescan runs. A job that may still be running — running,
  quiet or queued, or with a live driver — is never deleted: its row,
  or a folder holding one, opens a warning with no confirm. A row whose file is
  already gone says so and rescans. On a remote root `d` refuses, since deleting
  would only change the local mirror until the next sync restores it. A symlink
  row — file or folder — is unlinked: the link goes and nothing it points at is
  touched, and a linked directory is never walked into. A path that cannot be
  removed — permission denied, or vanished mid-delete — is reported as a count
  and the first reason, after removing everything else and rescanning.

## Jobs on another machine

**Which setup.** orcamon can watch jobs in three arrangements; the first is
the default, and the only one where the agent keeps working while the laptop
is closed:

- **orcamon and the agent on the machine that holds the jobs, the person
  attached over ssh.** A cluster login node, a homelab box or a workstation
  that is always on; nothing changes for people who work this way.
- **orcamon on another always-on machine, the jobs on a shared cluster.**
  `orcamon --root HOST:PATH` there, so the cluster installs and runs nothing
  extra.
- **orcamon and the agent on the laptop.** The same `HOST:PATH`; the agent
  works while the person does, and the jobs never depend on the laptop.

The rest of this section is the second and third arrangement: every read
command takes `--root HOST:PATH`, and `orcamon tui HOST:PATH` draws the TUI
on a directory of another machine.

**The TUI on another machine.** `orcamon tui HOST:PATH` (or `orcamon
HOST:PATH`) opens the ssh connection in the foreground first, so a password
or a second factor is typed in the terminal before the screen opens. Jobs
appear as the first sync arrives, and the TUI re-syncs every 15 seconds and
on `r`; the jobs pane's bottom border says when it last synced, or why it could not.

**The mirror.** orcamon keeps a local copy under
`$XDG_CACHE_HOME/orcamon/remote/<host>/<name>-<sha8>/` of only the files it
reads: each job's `.inp` (ORCA's own generated inputs excepted), its `.out`
where one exists, and its `.xyz` files up to 64 MiB; hidden directories are
not entered. The whole remote root is mirrored whatever `--exclude` says, so
two callers with different filters cannot delete each other's files. Each
sync sends a small standard-library Python script over the person's own ssh;
it lists the tree, returns the bytes appended since the last sync, asks the
machine's `squeue` and process table what is running, and exits. The
unchanged parser, TUI and commands then run on the mirror. Only a `.out`
grows: it is sent from its mirrored length onwards, while a re-run or any
other changed file is sent whole. Bytes travel zlib-compressed, at most
64 MiB of file bytes per ssh call. A 21 GB tree of ORCA output mirrors as
under 1 GB, and the first sync takes seconds to minutes; while it moves more
than 16 MB orcamon prints `orcamon: mirroring HOST:PATH: done of total MB`
to stderr. Later syncs send only what changed, so a quiet tree costs one
small listing. Nothing is installed there and nothing stays running: one
short script per sync.

**Freshness.** A one-shot command syncs first unless the mirror synced
completely less than ten seconds ago; `wait` syncs on every poll, and the TUI
every 15 seconds and on `r`. Two syncs of one mirror never overlap. Mirror
mtimes are the remote's own, moved by the measured clock offset, so
`--liveness mtime` reads the same ages as on the remote machine; `auto` uses
the remote's `squeue` where it has one and its process table otherwise.

**Read-only for now.** `orcamon edit`, `orcamon derive`, `orcamon check`,
`orcamon run`, `orcamon stop`, `orcamon clean`, `orcamon files`, `orcamon new`
and `orcamon build` exit 2 on a remote root: changing or judging a job needs
the machine that holds it, and that comes in later plans. The mirror holds
only inputs, outputs and `.xyz` files.

**The connection.** ssh is the person's own (`ORCAMON_SSH` overrides the
program), and one connection is shared for 30 minutes after its last use.
`orcamon connect HOST` opens it in the foreground, where a password or a
second factor can be typed; `orcamon connect HOST --check` only says whether
it is already open. A command that finds no connection fails at once with the
`orcamon connect HOST` line to run, instead of waiting at a prompt.
`ORCAMON_REMOTE_PYTHON` names the interpreter on the remote machine (default
`python3`; it must be Python 3.6 or newer, standard library only). The paths
`orcamon view` prints for a remote TUI are mirror paths, and every command
accepts them.

## Working beside an agent

While the TUI runs it publishes what it shows — the job, the geometry, the
atoms picked and their measurement — as `view-<host>-<pid>.json` under
`$XDG_STATE_HOME/orcamon/` (default `~/.local/state/orcamon/`), rewritten
only when what is on screen changes. `orcamon view` reads the view file of
the newest live TUI on this machine (a pid that no longer exists is
ignored) and prints it as text or `--json`; a TUI that exits removes its own
file. The view carries the number of atoms in the geometry shown, the picked
atoms' elements and ready `orcamon measure` and `orcamon geom` commands for
exactly that geometry, the person's group with a ready `orcamon select`
line (`as select`) when they have built one, and a pending change to a
multilayer job's QM region — made with `G` but not written — with an
`as derive` line that writes it (fill in a DIR, like `as edit`). **Nothing
written there touches a job**: these files are messages between the TUI and
the agent, never input to ORCA.

The TUI also writes `scan-<host>-<pid>.json` beside its view file after each
scan pass, so "why is the TUI slow?" can be answered without a profiler. Its
keys are `schema` (1), `pid`, `root`, `updated_unix_s`, `pass_s` (the whole
pass, in seconds), `full` (whether the pass is a full one: the walk at
start, or one `r` asked for), `discover_s` (that walk's seconds, `null` when
the pass is not a full one; a walk `r` asked for is part of `pass_s`, the
walk at start is not), `jobs`, one
`{"job": LABEL, "parse_s": SECONDS}` for every job the pass read in full,
slowest first (a job given only the cheap status is absent), and `last_full`,
the `updated_unix_s`, `pass_s`, `discover_s` and `jobs` of the last full
pass: a pass runs every few seconds and reads in full only the opened job and
the jobs that are running, so the last full pass is where a slow walk or a
slow finished job shows. The TUI
removes its own
scan file when it exits, and a starting TUI removes the scan files of dead
pids as it does their view files.

`orcamon focus JOB` goes the other way: it makes that TUI jump to the job,
with `--atoms` ringed and measured, `--group` highlighted, `--point`, `--step`
or `--cycle` for one geometry, and `--mode N` animated. A draft input the
agent has just written can be shown too — the TUI draws a job's input geometry
before there is any output — and a request it cannot match yet is kept for
10 s and one rescan, so a job found a moment later still arrives.
`--timeout S` is how long the command waits for the TUI to take it (default
5; `0` queues it and returns at once). Exit 4 means it was not taken in time
and stays queued, exit 2 that it could not be shown.

`orcamon notes JOB` prints the comment lines at the top of a job's input —
its Note, what its author wrote about the job, and its Provenance lines, the
drafts or new jobs its geometry came from — so an agent reads them without
opening the raw input.

## Saving a structure

`orcamon snapshot JOB` renders a job's latest geometry (or the file it wrote,
or its input geometry, when the log prints none or only a multilayer job's QM
subsystem) as text -- the same renderer the TUI's geometry pane draws with.
With no output flag the structure goes to standard output, which is how an
agent puts it into a transcript; `-o view.txt` saves it instead and prints a
one-line summary. `--size COLSxROWS` (default `100x40`) is in cells. On a
terminal the output is 256 colours; a redirected stream or a saved file is
plain braille, dots and numbers with no escape sequences, so it can be
grepped, mailed or diffed. It keeps every view option -- `--representation`,
`--no-labels`, `--no-fog`, `--see-through`, `--distances`, the
`--elev`/`--azim` view, `--point`, and `--mode N`/`--phase DEG` to draw one
phase of any normal mode, imaginary or real -- and needs the `tui` extra.

`orcamon freqs JOB --mode N` lists the atoms mode N moves most, by ORCA's
atom number, with `--json`.

## Reaction paths

On an IRC or NEB job, `orcamon energies JOB` is the path, one row per point:
the dE is from the TS (IRC) or from image 0 (NEB), and an IRC row carries its
monitored internals. `orcamon geom JOB --point N` gives one point's geometry:
N is the signed IRC point (0 is the TS, negative is backward) or the NEB
image. An NEB path is the CURRENT one: ORCA rewrites it every iteration. In
the TUI, the chart's dots are the path's points and left/right scrub the
geometry pane along it.

An ORCA-DOCKER job's optimized poses are a path too. `orcamon energies JOB` lists every pose
of every pose file the job wrote, numbered from 1 upward by ascending energy, so point 1 is
always the lowest pose. Each pose's label keeps ORCA's own structure number -- `structure N`
for a one-guest job, `guest G · structure N` when the job docked several -- and its dE is from
the lowest pose, with ORCA's interaction energy (`Einter_kcal_mol`, kcal/mol). The output
names the pose `<basename>.docker.xyz` holds. `orcamon geom JOB --point N` gives point N: the
energy-order number, not ORCA's structure number and not the frame's position in the file.
Without `--point`, `geom` gives the docked complex.

## xtb and CREST

A standalone [xtb](https://xtb-docs.readthedocs.io/) or
[CREST](https://crest-lab.github.io/crest-docs/) run beside an ORCA job is a
job too. orcamon finds it however it was launched: the log is recognized by
its contents -- the program's own banner in its first 64 KB -- so
`> crest.out`, a SLURM `slurm-123.out`, `nohup.out` and a name you chose
yourself all work. A run that has not written a log yet is still found from
the fixed-name files its program writes (`xtbopt.xyz`, `crest_best.xyz`,
`crest_conformers.xyz`, ...), and a launch script naming the program beside
an existing coordinate file is a job that has not run.

A CREST job orcamon writes is `job.toml`, CREST's own TOML input file, run as
`crest job.toml`. CREST copies that file into its log, so the log alone says
what ran.

CREST writes fixed file names, so it has one run per directory: the newest
CREST log is the run and older ones are ignored. xtb has one run per
directory and `--namespace`, again the newest log. A CREST run's scratch
directories (`MDFILES`, `OPTIM`, ...) are not entered. When a directory
holds an ORCA job or a CREST run, xtb runs there come only from xtb logs,
never from xtb's files alone; a CREST run in an ORCA job's directory needs a
log too.

The programs' files are not results. xtb writes `.xtboptok` even when the
optimization failed to converge, and a killed CREST run leaves the
`crest_conformers.xyz` of an earlier stage behind, so a termination line --
`normal termination of xtb`, `CREST terminated normally.` -- is what makes a
run finished. A run found without a log has no termination line to read: its
status comes from its process and the age of its newest program file
(`running`, `queued`, `quiet`, `stopped`, or `not run` when there is no file
at all), and it carries the `no_log` flag.

A finished CREST run's ensemble is a path like an IRC or an NEB: `orcamon
energies JOB` gives one row per conformer with its dE from the lowest,
`orcamon geom JOB --point N` gives conformer N (1 is the lowest), and the
TUI's chart draws the conformers and scrubs along them. There are no
Boltzmann populations: CREST weights rotamer degeneracy, and a second
number that disagreed with CREST's would mislead.

A CREST search still running is drawn live: the TUI's chart carries its
stage, iteration and metadynamics count, and the geometry pane keeps showing
the input geometry, both marked `provisional (not a result)`. Once CREST
writes conformers at its checkpoints, the chart plots the ones found so far
(`CREST ensemble so far: N conformers (running — not a result)`) and the pane
follows the lowest of them; the chart's arrows scrub along them. `orcamon
view` names such a conformer `provisional (not a result)` and gives no
command for it. Only `CREST
terminated normally.` makes the ensemble a result, so the CLI still reports
nothing for a running or killed run.

`show`, `ls`, `files`, `tail` (when the run has a log), `wait`, `energies`,
`geom`, `measure`, `select`, `freqs`, `snapshot`, `focus`, `view` and `edit`
without `--draft` answer for every program; `check` and `input` read a CREST
`job.toml`, and `derive --crest`, `run` and `stop` write, start and end one;
xtb runs are read but not written (`## Running CREST` below). Plain `derive`,
`errors`, `clean` and `edit --draft` still need ORCA and refuse an xtb or
CREST run with exit 2.
Remote roots (`HOST:PATH`) do not show xtb and CREST runs yet: the mirror
copies only ORCA files.

## A new job from an existing one

`orcamon derive SRC --draft DIR` makes a new job from an existing one without
editing its geometry: it takes SRC's input text, replaces the geometry with
the one `--cycle`/`--step`/`--point` names (the latest printed otherwise),
replaces every `!` line with `--keywords "! ..."` when given and keeps SRC's
run types otherwise, checks the new input and shows it in the person's TUI
unless `--no-focus`. Do not `mkdir`/`cp` a job or write the new input by
hand: a copy keeps the old run type and names a geometry nothing wrote, and a
hand-written header is where a wrong charge, multiplicity or method comes
from. A check error exits 1 and keeps the files.

Of the source's header the draft keeps only its Provenance lines — the ones
orcamon itself wrote when a draft or a new job was made, newest first — so a
job still says where its geometry came from after its parent's directory is
deleted. The source's Note, the comments saying what that job was for, is not
copied: say what the new job is for with `--note TEXT`, one comment line per
line of TEXT (at most two), and never edit a draft's comments by hand.

`--like TEMPLATE` takes the new job's input from TEMPLATE and its geometry
from SRC (with `--step`/`--cycle`/`--point`), with `--qm-atoms` and
`--keywords` as usual: a single-layer xtb scan's step at a QM/XTB job's
level, without a hand-written `%qmmm` block. TEMPLATE must be the same
system — the atom count, the element order, and the total charge and
multiplicity — and anything else is refused before a directory exists. Its
leading comment lines are not copied, because they describe its own job, not
the new one; `--note` gives the new job one of its own. It works with
`--draft` only.

To start an OptTS from a finished frequency job's Hessian, add
`--inhess HJOB`: the written input's `%geom` block gets `inhess Read` and an
`InHessName` path relative to the written input, and its `Calc_Hess` and old
`inhess` lines go, so `check` then confirms the file exists. It refuses HJOB
without a `<stem>.hess`. Never edit `%geom` Hessian lines by hand.

To follow a path from SRC to another job, add `--neb-ts PRODUCT` with
`--keywords` naming a NEB run type (`NEB`, `NEB-TS`, `ZOOM-NEB-TS`, ...): SRC's
addressed geometry is the input's, PRODUCT's latest geometry is written beside
the draft as `product.xyz`, and the input gets a `%neb` block whose
`NEB_End_XYZFile` names it. PRODUCT must be a job of the same system with its
atoms in the reactant's order — the first atom that differs is named — or
nothing is written. An end whose job is not a converged optimisation is
warned about, not refused: ORCA's own pre-optimisation of the ends is the
person's choice to add.

Add `--neb-images N` to write the path's image count, and
`--neb-ts-guess FILE` to give it a TS guess: the first record of an `.xyz` of
the same system is copied beside the draft as `tsguess.xyz` and named on the
`%neb` block's `TS` line. A guess of another size or atom order is refused
before anything is written, and neither flag works without `--neb-ts`.

`--replace` overwrites SRC's own seed in place instead, with `--keywords` and
the geometry flags working the same; it cannot be combined with `--draft` and
needs an explicit `--yes`. It refuses a job that may still be running and
keeps the old input and the geometry file as `<stem>.inp.bak` and
`<name>.bak`: the first backup is never overwritten, so it holds the seed as
it was before the first replace. The old output still describes the previous
run, so start the new one with `orcamon run SRC --rerun`, which keeps it as
`<stem>.out.N`.

Before making a new calculation from an existing job, always ask the person
whether to make a new directory (the default, `--draft`) or replace the seed
in place (`--replace`); an agent must never pass `--replace` or `--yes`
without their explicit yes.

A scan is a `derive` too: `--scan-distance I J END N` (also `--scan-angle` and
`--scan-dihedral`) writes a `%geom Scan` block from the geometry's current value
(or `--scan-from VALUE`) to END in N points, removes `Calc_Hess`/`Recalc_Hess`,
which a relaxed scan must not carry, and names what it removed. It refuses a
`!` line with no optimization; give one with `--keywords`. A draft scans only
when a `--scan-*` asks: deriving from a scan job without one drops the source's
`%geom Scan` block and says so, so an optimization from the scan's end point is
`derive SCAN --step N --keywords "! … Opt"` with no `--scan-*`.

## Changing a geometry

`orcamon edit JOB --rotate-bond I J DEG -o new.xyz` writes a copy of the job's
geometry with one side of the bond I-J turned, so every dihedral across it
grows by DEG degrees; `--set-dihedral A B C D DEG` and
`--set-distance I J ANGSTROM` set one value instead. The smaller side moves
(`--move ATOM` picks the other), the output names how many atoms moved — QM and
environment on a multilayer job — and the closest new contact, and an existing
file is never overwritten. It refuses atoms that are not bonded, a bond in a
ring, and an edit that makes a new bond; do not pass `--allow-new-bonds` unless
the person asked for that contact. A bond here is shorter than 1.2 × the sum
of the two atoms' covalent radii (C–C 1.82 Å, C–H 1.28 Å, O–H 1.16 Å, C–S
2.17 Å), and two hydrogens closer than 1.0 Å count too, so a hydrogen bond or
a long transition-state bond is not one.

`--set-angle A B C DEG` sets the angle at B: one arm turns about B,
perpendicular to the plane of the three atoms, so every bond keeps its length.
It is refused when B is not bonded to both A and C (the message names the bond
angle of those three atoms when there is one), when both arms are in a ring,
and when the atoms are in a line. `--draft DIR` in place of `-o FILE` writes a
new job: `DIR/<stem>.inp` is the job's input with its geometry line pointing at
`DIR/<stem>.xyz`, nothing else is copied (a file the input names beside the old
one is reported), the new input is checked as `orcamon check` would, and the
draft is shown in the person's TUI unless `--no-focus`. A check error exits 1
and keeps the files. `--replace` in place of `--draft` rewrites the source
job's own geometry instead: an inline `* xyz` block is rewritten in the
input, a `* xyzfile` input keeps its file line and overwrites the file that
line names, the input's own `!` lines stay, and the old input and geometry
are kept as `.bak` (the first backup is never overwritten). It needs an
explicit `--yes`, and the rule above applies: ask the person before replacing
the seed.

`orcamon check JOB` reads a job's input before it runs: the geometry (inline
or the `*xyzfile`), the whole system's electron count against the
multiplicity, every atom number the input uses (QM atoms, active atoms,
constraints, scans, TS modes) against the geometry, the machine's physical
cores and memory, and an output that a run would overwrite. A `PALn` on a `!`
line that ORCA has no keyword for (PAL takes 2-8, 16, 32, 64) is an error,
naming `%pal nprocs n end` as the form that takes any process count; more
processes than the machine's physical cores is a warning. It also validates
that the file a quoted `InHessName` reads exists, and, where ORCA must build
a Hessian numerically, estimates the seed (`Calc_Hess`) and final (frequency)
Hessians'
displaced gradients separately, so an `OptTS Freq` job's two Hessians can be
named before it runs. Exit 1 means an error: fix it before running. An input
whose blocks do not balance is an error too: an `end` line that closes no
block, or a `%geom`, `%irc`, `%neb`, `%qmmm`, `%coords` or `%basis` block
still open at the geometry line or the end of the file, so `run` refuses it.
On a
multilayer input it also warns about the QM region: `qm_parity` when its
electrons and multiplicity disagree, and `qm_boundary_cut` when a boundary cut
is not a plain C-C bond. Both are warnings, not errors, because the link-atom
count is orcamon's reading of the geometry's bonds; see `## Selecting groups of
atoms`.

`orcamon connectivity JOB` lists the bonds a run formed and broke, from the
first geometry the output printed to the latest (or `--cycle`, `--step`); on
an IRC or NEB, `--point N` compares the TS (image 0) with point N. Run it
after an optimization or a scan and before trusting the result: a bond nobody
asked for is the costliest mistake a run can hide. Distances are given before
and after, so a bond that only crossed the threshold is visible as one.
`--list` also prints every bond of the geometry it compared, with its
distance: use it to see a geometry's chemistry instead of measuring pairs
one by one.

Some geometries also carry bond orders: ORCA's Mayer block (printed for only
some geometries, often just the first optimization cycle, and for a multilayer
job only over the QM region) or an xtb run's Wiberg `wbo` file, for the run's
own optimized geometry. `connectivity` reads them for the geometry it
compared, when it has them, and names the pairs the distance rule reads
otherwise: a `weak` pair is bonded by distance but has an order under 0.5, and
a `partial` pair is not bonded by distance but has an order of at least 0.2 —
often a forming or breaking bond in a transition state, so never treat the
distance rule alone as proof that a bond exists there. A pair the block omits
counts as 0.0 between the atoms it covers (ORCA prints only orders above 0.1),
and `select` appends the order to every unclean cut row.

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

`orcamon displace JOB --mode N` writes the geometry pushed along a normal mode
as XYZ, to stdout or to `-o FILE` (an existing file is refused). It takes the
mode's printed displacement, undoes the mass weighting, and scales it so the
largest-moving atom travels `--amplitude` angstroms (default 0.5) in the
direction `--direction +` or `-` names. The mode is imaginary or real, by
ORCA's own mode number. A transition state's imaginary mode is its reaction
coordinate: `--draft DIR` writes a new checked job from the displaced geometry
(`DIR/<stem>.inp` and `DIR/<stem>.xyz`, ready for `orcamon run`), with
`--keywords` to set its `!` line (the written line must run an optimizer) and
`--inhess HJOB` to seed its optimisation from another job's finished Hessian
(`inhess Read` and an `InHessName` path relative to the draft; the source's own
`Calc_Hess`/`inhess` lines go). The draft is shown in the TUI unless
`--no-focus`. Or displace to a file and `orcamon derive` a job from the result
yourself.

`orcamon geom JOB --atoms 0:12,15` prints only those atoms, by ORCA's 0-based
numbers, as a valid XYZ; with `--region qm` it keeps those of them in the QM
region, and `--json` adds their `indices`.

`orcamon measure JOB --group 0,1 --group 1,0,2` takes several measurements in
one call: one line each, and a JSON `measurements` list. One measurement keeps
the usual output.

`orcamon compare A B` gives the RMSD (Å, no alignment) between two geometries,
the largest per-atom displacement and the atoms that moved most, by ORCA's atom
numbers. Either side is a job with its own geometry selection (`--a-cycle`,
`--a-step`, `--a-point` and the `b` equivalents; each defaults to that side's
latest), or a structure file — a `.xyz`, or a V2000 `.mol` or `.sdf` (its first
record) — read as given, from the working directory and never through
`--root`. A file side takes no geometry selection: giving it one is refused,
naming the flag and the file. It refuses two geometries of different atom
counts rather than mapping atoms; when a file is the mismatched side the
refusal names the file. `--top K` bounds the movers (default 8); `--json`
gives `{a, b, rmsd, max, atoms}`.

## Selecting groups of atoms

The geometry pane holds two selections. The **picks** are the 1-4 ordered
atoms a plain click or `s` adds by number; `measure` and the edit keys work
on them, and they are unchanged. The **group** is a second, unordered
selection of any size, drawn tinted amber (a picked atom keeps its ring and
wins the cell): the atoms a change should move or calculate as one piece. The
pane title says how many atoms it holds.

Ctrl+click adds or removes one atom in the group and leaves the picks alone.
`]` grows the group by one bond, starting from the picks when it is empty, and
`M` makes it the whole molecule(s) the group or the picks sit in. `[` undoes
the last `]` or `M`, exactly; with nothing to undo it removes the group's
outer layer, so repeated `[` shrinks it one shell at a time. `g` moves the
picks into the group, or out when every one of them is already in it, and
clears the picks. The pane can hold several pending edits, composed in the
order they were made; only the newest is live, and `w` writes them as one
draft. `escape` backs out one layer at a time: the newest pending edit first,
then a running animation (a mode or the rocking molecule), then the picks,
then the group.

Selection walks exactly the bonds the pane draws: two atoms are bonded when
they are closer than 1.2 × the sum of their covalent radii (C–C 1.82 Å, C–H
1.28 Å, O–H 1.16 Å, C–S 2.17 Å), the one bond rule everywhere (see
`## Changing a geometry` above).

`orcamon select JOB --atoms 5 --molecule` builds a group on the command line,
for an agent or a script. Its steps are applied to the set in the order they
are written, starting from the empty set: `--atoms SPEC` adds ORCA's 0-based
numbers and inclusive ranges (`0:12,15` or `{0:12 15}`), `--name NAME` adds a
saved selection, `--input` adds the input's `QMAtoms` and `--subtract SPEC`
removes atoms; `--molecule` adds every atom bonded to a selected one through
any path, `--grow N` adds the atoms within N bonds and `--shrink N` removes
the outer layer N times; `--side I J` adds J's side of the bond I-J,
`--ring ATOM` and `--ring-system ATOM` add a ring, `--within R` and
`--within-molecules R` add every atom, or every molecule, within R Å of a
selected one, and `--invert` selects every other atom. `--cut I J`
(repeatable) removes the bond I-J from the graph for every step, so no walk
crosses it. `--point`, `--step` and `--cycle` choose the geometry the numbers
belong to.

Before using a group as a QM or xtb layer, read its cut bonds: `select`
reports every bond the group boundary crosses with its distance and its
reasons, `hydrogen` (an end is H), `metal` (an end is a metal), `not C-C`,
`ring` (the bond lies on a ring of at most 8 atoms; a macrocycle's backbone is
not one), or `short C-C` (under 1.45 Å: a double or aromatic bond). A clean
cut is a single C-C bond outside a small ring, at least 1.45 Å long, where
link atoms work; `--clean-cuts` grows the group until every cut is clean. The
`electrons` row is the neutral count plus one hydrogen cap per cut bond, with
whether it is even or odd at charge 0; the charge is the person's to supply.

**Moving a group.** `orcamon edit JOB --move-group SPEC --away-from SPEC --by D`
moves the group as one rigid body along the direction from the centre
(unweighted mean) of the `--away-from` atoms to the group's centre; `--by` is
signed, and a negative distance moves the group toward the reference.
`--until-clear X` moves it instead by the smallest amount that leaves no atom
of the group closer than X Å to an atom outside it, and the command names the
atoms the move passes closer than X to on the way (`passed` in `--json`): it
is a placement, not a path, so a passer-by is reported, not avoided. For a
guest centred in a cavity, give the far rim's atoms as `--away-from`, not one
rim atom, whose centre would point through the wall. The move is refused when
the group is bonded to the rest (a rigid move would stretch that bond), when a
reference atom is inside the group, when the two centres are under 0.1 Å apart
(no direction), and, like every edit, when it would make a new bond unless
`--allow-new-bonds` says the contact was asked for. `-o`, `--draft`,
`--replace`, `--cycle`/`--step`/`--point` and `--json` work as for any edit;
`--move` does not apply. In the TUI the group is what moves and the picks are
the reference: `t` asks for a distance and adds the move to the pane's
pending edits, `+`/`-` step the newest one 0.25 Å at a time, `w` writes them
all as one draft job, and escape removes the newest edit.

**Putting a group in the QM region.** `orcamon derive SRC --qm-atoms SPEC`
sets a multilayer input's existing `QMAtoms { }` list, `--add-qm SPEC` adds to
it and `--remove-qm SPEC` removes from it — in a QM/XTB job that is how a
group goes back into the xtb layer. An input without a `QMAtoms { }` list is
refused: `--like JOB` takes a multilayer job's input for a single-layer
job's geometry. The `*` line's charge and multiplicity are the QM
region's on a multilayer job, so whenever the list changes `derive`
warns to check them again. `orcamon check` then reads the region itself:
`qm_parity` warns when
the QM atoms' nuclear charge plus one link hydrogen per cut bond, less the `*`
charge, does not have the parity the multiplicity needs, and `qm_boundary_cut`
warns for every boundary cut that is not a plain C-C bond, where a link atom
fits least. Both are warnings, not errors: the link atoms are orcamon's
reading of the geometry's bonds, not ORCA's count.

`--save NAME` saves the result under a name for this job and `--name NAME`
adds it to a later selection; `--list` shows this job's saved selections with
their ranges and says when one is stale (saved for a geometry with other
elements or another atom count), and `--delete NAME` removes one. They live
under `$XDG_STATE_HOME/orcamon/selections/` (default
`~/.local/state/orcamon/`), keyed by the job, never in a job directory.

The group travels both ways. The TUI's view file carries `group` and an
`as select` line — `orcamon view` prints both — so an agent can take the
person's group or picks and add steps to it. `select` prints an `as focus`
line back, and `orcamon focus --group 0:3,7` highlights that group in their
pane (`b` goes back). `select` exits 0 whatever the job's status, like `edit`.

## Building a molecule

`orcamon new FILE --charge C --mult M --draft DIR` turns a structure file into
a checked, not-run job: an `.xyz`, or a V2000 `.mol` or `.sdf` (its first
record), with `--keywords` (default `! XTB Opt`), `--stem` (default `job`) and
`--no-focus` as for the other writers. With a FILE, the charge and the
multiplicity are required: orcamon does not guess them.

`orcamon new --smiles SMILES --draft DIR` writes the same job from a SMILES
instead, and reads the charge and the multiplicity from it: the charge is the
sum of the formal charges, and the multiplicity is the radical electrons plus
one. RDKit (the `build` extra) embeds one ETKDGv3 conformer with a fixed seed,
and MMFF94 cleans it up — UFF, with a warning, when MMFF94 has no parameters
— so the structure is recognisable, not the lowest conformer: CREST searches
the conformers afterwards. A draft's Provenance line records the SMILES
verbatim with its canonical form, RDKit's version, the seed and the force
field. What the SMILES cannot state is refused rather than guessed: an
unassigned stereocentre or stereo double bond, an atom map, a second
molecule, and a `--charge` that disagrees with the SMILES. A disagreeing
`--mult` is used with a warning, so triplet O₂ can be written `O=O`; a
tautomer RDKit prefers is reported, and an allene's axial stereo is a
warning. For a macrocycle or a sugar, take the coordinates from a measured
structure — a database molfile, or a PDB extract whose bonds and hydrogens
were prepared — not from a SMILES: a conformer generated from SMILES puts the
rings out of the shape the measured structure has.

A build is split between the person and the agent. The person picks the atoms
to change in the TUI: one pick substitutes, two picks bridge. One rule covers
both: each picked atom, with everything on its far side, is replaced by one
end of a fragment written as SMILES with `[*:1]` (and `[*:2]`). The far side
is the part a single non-ring bond of the picked atom separates off, the
smallest such part, and it must not be the larger part of the molecule.
Picking a hydrogen replaces just that hydrogen; picking the first atom of a
group replaces the group. One pick with a `[*:1]` fragment substitutes; two
picks with a `[*:1]…[*:2]` fragment bridge.

`orcamon view` prints the person's picks and an `as build` line carrying their
numbers; the agent fills FRAGMENT in with exactly the fragment the person gave
— never an invented one — and DIR with a new directory beside the job. A
substitution is one pick with a one-ended fragment, e.g. `--fragment '[*:1]C'`
replaces that atom's group with a methyl; a bridge is two picks with a
two-ended fragment, e.g. `--fragment '[*:1]CC[*:2]'` joins them by a
two-carbon chain. `orcamon build JOB --at I [J] --fragment SMILES --draft DIR`
writes a checked draft job, shown in the person's TUI unless `--no-focus`;
`-o FILE` writes the XYZ alone. It reads bond orders at the job's charge and
works on a single-layer job only: build the single-layer system and set its
`QMAtoms` afterwards with `orcamon derive --qm-atoms`. It needs the `build`
extra (RDKit): without it, it exits 2 with
`orcamon build needs RDKit: pip install 'orcamon[build]'`.

`build` prints what it did: the atoms each pick removed, the new bonds and
their lengths, the fit onto the two picked sites (a bridge), the closest new
contact, the formula and charge before and after, and the atom ranges — kept
atoms come first and the new atoms after, so a later `orcamon select`,
`--qm-atoms` or `--cycle` can name them. Every kept atom stays exactly where
it was; only the new atoms were given coordinates.

The report names its atoms in two frames. `build.picks` — and the draft's
`build FRAGMENT at I J` provenance note — are **source-job indices**: the
numbers `--at` gave. Every picked atom is removed, so no pick is a product
atom. `build.kept_atoms` holds the **source** indices of the kept atoms in
product order, so product atom *i* is source atom `kept_atoms[i]` for every *i*
below `build.kept`. The rest is **product numbering**: `build.atoms`,
`build.kept`, `build.new`, `build.new_bonds`, `build.contact` and the printed
ranges line. The new atoms are the product range above
`build.kept`. `build.removed` is a count per pick, not an atom index.

Run nothing else until the person says so. After their run, `orcamon
connectivity` checks the relaxation: the bonds formed and broken from the
first printed geometry — an xtb optimisation's per-cycle geometries from its
`xtbopt.log` included — the bond orders where the run printed them, and every
six-membered ring whose shape changed between the two geometries, as `chair`
or `not a chair`. A ring that left its chair and a bond nobody asked for are
what to look for before trusting a built molecule.

## Running and stopping

`orcamon run JOB` starts ORCA on this machine, by its full path, in the job's
directory, with the output beside the input and detached from the shell that
asked for it. It checks the input first — the same findings as `orcamon check`
— and refuses a job that is already running, has errors, needs `mpirun` that
is missing, or already has an output: with `--rerun` the old output is kept as
`job.out.1` and the job runs again. `--dry-run` makes every check and says what
would run, starting nothing. An ORCA that dies within its first seconds is
reported at once (exit 1) with the output's last lines. On a cluster's login
node it refuses: `run` does not submit to a queue.

`run` gives the job the environment in `<root>/.orcamon.env`, or in the file
`--env-file FILE` names. The file holds plain `KEY=VALUE` lines, with
whole-line `#` comments and no shell: surrounding space is trimmed and the
value is otherwise verbatim, with no quoting or `$VAR` expansion; a line that
is not `KEY=VALUE` is refused with its line number.
The entries merge into the child's environment with the process environment
winning on a clash, so a one-off `XTBEXE=… orcamon run` still overrides the
file, and a missing file is not an error. This is where a project puts ORCA's
`XTBEXE` wrapper for its QM/XTB jobs. The merge applies to ORCA, xtb and CREST
alike, and `--dry-run` names the file used (or `none`) and the keys it sets.

`check` and `show` print an informational `external xtb  XTBEXE=…` line for a
job that calls external xtb (`QM/XTB` or `! XTB`). On a job whose output can
say what its run did, the line is that fact — `this run had XTBEXE set` when
the output carries ORCA's own line for it, `this run used ORCA's own xtb` when
the output shows an xtb call without it. Otherwise (no output, or an output
that has not reached the call) the line names the binary a run started now
would call: the process environment's `XTBEXE`, or the root's `.orcamon.env`
one, with that file as its source — or `XTBEXE unset`. It is information, not
an attention flag, so it never marks a job "needs a look"; `--json` carries
the run's fact as the report's `xtbexe_set` key and the coming run's binary as
the `external_xtb` key.

`orcamon wait JOB --until COND` blocks until the job meets COND (its default
timeout is under a ten-minute tool ceiling) and then shows it; on timeout it
exits 4 and says where each job stands and what moved. `--report` polls once
instead, through `orcamon wait JOB --report`, and prints where each job
stands without blocking — the way to report progress on a long job in place
of a `sleep` loop — and with `--until` each line says whether that job meets
it now. `--report` never sleeps and never exits 4; its exit code follows the
status, 1 when a reported job is failed or stopped.

`orcamon stop JOB` ends that job's ORCA run on this machine: the `orca` driver
running that job's input and its whole process tree, and nothing else on the
machine. It sends SIGTERM, waits `--grace` seconds (default 10), then SIGKILLs
anything still alive; `stop --json` reports which pids were terminated and
which needed SIGKILL. A job SLURM runs is refused with the `scancel` command
to use instead, since its processes are not on this node for `stop` to find.

`orcamon clean JOB --scratch` frees space in a job's directory: run it with
`--dry-run` first, then the same with `--yes`. It removes only the job's own
displaced-gradient, cosmo, gbw and tmp scratch files, and keeps the input,
output, Hessian, geometry and the final `<stem>.gbw`; it refuses a job that
may still be running. orcamon's commands never move, rename or delete job
files; the shipped skill lets an agent do it only after listing exactly what
will change and getting the person's explicit yes. The TUI deletes only what a
person selects and confirms, naming the exact path in the popup.

`orcamon files JOB` counts and sums a directory's files by kind, in place of
`ls -l` or `du`: a numerical Hessian's thousands of displacement scratch
files are a handful of lines, and no scratch name is printed.

## Running CREST

orcamon writes, checks, starts and stops a standalone CREST job: `DIR/job.toml`,
CREST's own input file, beside `DIR/job.xyz` and, with `--hold`,
`DIR/job.xcontrol`, in place of a hand-made run script and constraint file.
`orcamon run DIR` starts `crest job.toml` with the binary it resolved, with no
shell, and writes the output to a new `DIR/job.out`; orcamon never runs a
person's script (D1).

`orcamon derive SRC --crest RUNTYPE --method M --draft DIR` writes the job from
any program's job: the geometry `--cycle`/`--step`/`--point` names, the stem
`job`, and the runtype. The charge and multiplicity are SRC's unless `--charge C`
and `--mult M` say otherwise, and they are required when SRC does not know them.
`--threads N` sets CREST's threads (default: every CPU of this machine), and
`--solvent NAME` adds ALPB implicit solvent. `dynamics` needs `--md-length PS`
and takes `--md-temp K` (default 298.15). Every other setting is CREST's own
default; edit `DIR/job.toml` for more and run `orcamon check DIR` again after
any edit.

The eight runtypes, one line each:

- `imtd-gc` — conformer search (iMTD-GC metadynamics);
- `nci-mtd` — conformers of a non-covalent complex, kept together by a wall
  potential;
- `entropy` — conformer search plus conformational entropy, start from the
  lowest conformer;
- `protonate` — protonation sites;
- `deprotonate` — deprotonation sites;
- `tautomerize` — tautomers;
- `ancopt` — geometry optimization;
- `dynamics` — molecular dynamics for `--md-length` ps at `--md-temp` K.

The written file, for `--crest imtd-gc --method gfnff --solvent water
--threads 8`:

```
# orcamon crest job: diol · input geometry, job.xyz
input = "job.xyz"
runtype = "imtd-gc"
threads = 8

[calculation]

[[calculation.level]]
method = "gfnff"
chrg = 0
uhf = 0
alpb = "water"
```

`--hold SPEC` holds the chosen atoms' shape with a `$constrain` block on all
their pairwise distances: `force constant=` from `--hold-force` (default 0.5
Eh/bohr²) and `reference=job.xyz`, written to `job.xcontrol` and named by
`constraints = "job.xcontrol"` in the TOML. For `imtd-gc`, `nci-mtd` and
`entropy` the block also names the atoms left free in `$metadyn atoms:`, so the
search biases only the free part; `protonate`, `deprotonate` and `tautomerize`
refuse `--hold`, because they change the atoms. It is `$constrain`, not `$fix`,
because measured on xtb 6.7.1 with GFN-FF, `$fix atoms:` and `$fix freeze:`
left the atoms as free as no constraint at all, while `$constrain` held them
(D3). It holds the group's shape, not its absolute position. SPEC is ORCA's
0-based ranges — the ones `orcamon view` prints on its `as select` line.

The binary comes from `--crest PATH` on `run`, else `$ORCAMON_CREST`, else
`crest` on PATH; it must be an executable file whose `--version` says
`Conformer-Rotamer Ensemble Sampling Tool`, and a stand-in or a wrong program
is refused (D4). CREST takes its threads from `threads` in `job.toml`. The run
gets the parent's environment plus `OMP_STACKSIZE=4G` unless the parent sets
it, and the child's stack soft limit is raised to the hard limit (D5).

An existing `job.xtb` or `job.crest` job file still runs: the binary for it
comes from `--xtb PATH`/`--crest PATH` on `run`, else
`$ORCAMON_XTB`/`$ORCAMON_CREST`, else `xtb`/`crest` on PATH, and a one-line
command's thread flag (`-P N`/`--parallel N` for xtb, `-T N` for CREST) becomes
`OMP_NUM_THREADS`. `check` reads the job file before it runs. `run` refuses a
login node, a job already running, a check error or an existing `<stem>.out`
(`--rerun` keeps it as `<stem>.out.N`), makes every check with `--dry-run`,
reports a program that dies within `--settle` seconds with its exit status,
records `<stem>.<program>.pid` and shows the started job in the TUI. `stop`
ends the `xtb`/`crest` processes whose working directory is the job's and whose
command line names the job's input file (`job.toml`, or the coordinate file of
a one-line job), with their descendants; a job SLURM runs is refused with the
`scancel` command, as for ORCA. `run --json` carries `program` and `binary`
beside the ORCA keys (D6). Remote roots (`HOST:PATH`) refuse `derive --crest`,
`run` and `stop`.

orcamon writes no QCG explicit solvation (`--qcg` is CREST's command line
only) and none of the ensemble runtypes (`screen_ensemble`,
`ancopt_ensemble`), `sp` or `numhess`.

**A level that calls ORCA.** `--method orca` writes a level that runs ORCA for
every energy and gradient, with only the two keys every CREST 3 build reads:
`orca_cmd` (`--orca-cmd PATH`; default `$ORCAMON_ORCA`, else `orca` on PATH,
written as an absolute path) and `orca_template = "job.orcatemplate"`.
`--orca-input "! …"` is written there as the whole template: CREST passes only
a template's first line to ORCA (the rest arrives garbled), so parallelism
(`PAL4`) and solvation (`CPCM(water)`) go on that line, and ORCA's memory stays
at its own default. CREST adds `EnGrad` and the coordinates, takes the charge
and multiplicity from the level, and runs ORCA in `calculation.level.1/`, which
it removes afterwards. An ORCA level is closed-shell only: CREST 3.0.2 gives
ORCA the level's `uhf` as the multiplicity, so `derive --method orca` refuses a
multiplicity other than 1 and `check` reports an ORCA level whose `uhf` is not
0 (`crest_orca_spin`). A level with no `orca_cmd` is an error too: that CREST
then cannot start ORCA. `--solvent` is refused with it; `--hold` works as for a
GFN level. `check` reports a template of more than one line, and what else
CREST would refuse (a `!` line containing `opt`, `freq` or `md` anywhere, so
`SMD` cannot be used; `$new_job`), warns when `PAL` needs an `mpirun` that is
not on PATH, and warns on every ORCA level (`crest_orca_cost`): an optimization
is faster as a plain ORCA job, and a search or dynamics makes thousands of ORCA
calculations. A hand-written level's CREST 3.1 keys (`orca_input`,
`orca_memory`, `orca_maxcore`, `ncores`, a level's `threads`) get a warning:
CREST 3.0 stops on a key it does not know. `orcamon run` starts ORCA under
`crest`, and `orcamon stop` ends the whole tree.

## State cache

Parsed state is kept in `$XDG_CACHE_HOME/orcamon/` (default
`~/.cache/orcamon/`), so a finished job's output is read once. An entry is
dropped automatically when the parser's source changes or the output is
replaced or truncated. `--no-cache` bypasses it. The TUI writes the cache
after its first full scan, every 60 s, at exit, and on SIGHUP/SIGTERM (a
terminal or multiplexer pane can go away without a clean exit).

## Development

```
python3 -m venv .venv
.venv/bin/pip install -e '.[tui,procs,build]'
HERDR_ENV=0 .venv/bin/python tests/test_monitor.py    # last line "0 failure(s)"
HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py    # last line "0 failure(s)"
HERDR_ENV=0 .venv/bin/python tests/test_harness.py    # last line "0 failure(s)"
```

Each script runs its tests over worker processes: by default the smaller of 8
and the machine's CPU count. `--jobs N` or `ORCAMON_TEST_JOBS=N` sets the count,
and `--jobs 1` runs one test after another. Name patterns after the script run
only the tests whose names contain them. `--fast` runs the fast tier: every
test except the script's slow list, plus every test a pattern names. A full run
fails any test that itself starts 100 or more processes without being on that
list (its children's processes are not counted); `test_harness.py` has no fast
tier and says so when asked for one.

orcamon is a general ORCA tool, not a reader for any one project's jobs, so
its tests never read real jobs, and never start ORCA (a stand-in plays it).
Each file runs its tests from the list at its bottom: a new test must be added
there. They point the state cache and the TUI's state files at temporary
directories, so a run never touches your own TUI.

- **`test_monitor.py`** feeds the parser snippets of ORCA's own output. It
  holds the multilayer energy (the QM/QM2 total, not the QM1 region), scans
  keyed by step and cycle, the chunk parser against the line-by-line one,
  status and attention flags, and the text renderer (dots, cells, shading).
- **`test_orcamon.py`** runs every command, the report contract, the cache,
  the SLURM probe, a headless TUI and the shipped skill against a synthetic
  tree. After changing a command or a flag, reinstall the skill wherever it
  is installed (`orcamon skill --check --project DIR` says whether it is
  stale).
- **`test_harness.py`** runs the skill-eval runner and the benchmark in
  `docs/skill-evals` through their own processes. It is the slowest of the
  three, so run it after changing that code, or what a command accepts or
  prints.

Each run prints its slowest tests just before the summary line.
`ORCAMON_TEST_TIMES=PATH` also writes every test's time to that file as JSON.

`docs/plans/archive/` holds the old plans orcamon was built from, with their
progress files: the reasoning behind most decisions is there, dated. That
workflow has moved to GitHub issues (`docs/agents/issue-tracker.md`), so the
archive is history, not a queue.

`python -m orcamon.validate ROOT` runs the parser over a real tree, for a
person to read against the outputs, and checks that every marker line
reaches the parser past its prefilters.

## Command reference

Pasted from `--help`.

```
usage: orcamon [-h] [--version] [--root DIR] [--liveness {auto,process,slurm,mtime}]
               [--quiet-after S] [--no-cache]
               COMMAND ...

`orcamon` -- the command line. Standard library only.

    orcamon [ROOT]                 the TUI (needs the `tui` extra)
    orcamon tui [ROOT]             the same
    orcamon HOST:PATH              the TUI on a directory of another machine,
                                   mirrored over ssh (--root takes it too)
    orcamon <command> [args]       one bounded answer about a job, for agents,
                                   scripts and people in a shell

Every command takes `--json` and prints one JSON document; without it, plain
text of at most `--max-lines` lines. Exit status: 0 success, 1 the job (or,
for `ls`, any listed job) is failed or stopped, or (check) the input has an
error, or (run) ORCA exited at once, 2 usage error, no such job or no running
TUI, 4 `wait` timed out or `focus` not taken, 130 interrupted.

positional arguments:
  COMMAND
    tui                 the terminal UI: every job under ROOT, live
    ls                  list every job under the root with its status and flags
    show                one job's summary: identity, status, criteria, energy, flags
    files               a job directory's files grouped by kind: counts and bytes
    conv                the geometry convergence table, one row per cycle
    energies            the energy of every geometry, or of every scan step
    barrier             the reaction's barrier between two endpoints and their
                        transition state
    geom                a geometry as XYZ: the latest, or a given cycle or scan step
    measure             the distance, angle or dihedral between 2 to 4 atoms of a
                        geometry
    compare             compare two geometries: the RMSD and the atoms that moved most
    select              a group of atoms found by walking the bonds: a molecule, one
                        side of a bond, a ring, or everything near
    edit                write a changed copy of a geometry: rotate a bond, set a
                        distance, an angle or a dihedral, or move a group
    derive              write a new job from one of a job's geometries, optionally with
                        new keywords
    dock                write an xtb docking job per docked conformer, or an ORCA-DOCKER
                        job with --orca-docker (the xtb form needs xtb 6.7.0 or a build
                        containing PR #1089)
    new                 write a new job from a structure file or a SMILES, checked and
                        not run
    build               replace picked atoms (and what lies beyond them) with a
                        fragment: a substituent or a bridge
    displace            displace a geometry along one of a job's normal modes and write
                        it as XYZ
    check               what in a job's input would fail or mislead before it runs
    connectivity        the bonds a run formed and broke
    sites               the candidate reacting atoms of a job, by role and Fukui index
    propose             write a reaction's Bond-change set
    explore             run one tier of a Reaction folder's exploration, or report where
                        it stands
    changes             the bonds between two jobs' geometries, against a planned set
    run                 start ORCA on a job on this machine, after checking it
    stop                stop a job's ORCA run on this machine: its whole process tree
    clean               delete a job's own scratch files (displaced-gradient, cosmo,
                        gbw, tmp); its input, output, Hessian, geometry and final .gbw
                        stay
    connect             open the ssh connection a remote root uses, typing a password or
                        second factor if asked
    view                what the person's orcamon TUI shows: job, geometry, picked atoms
    focus               show a job in the person's orcamon TUI: a geometry, picked
                        atoms, a mode
    snapshot            render a job's geometry as text (needs the tui extra)
    freqs               imaginary and lowest real vibrational frequencies, or the atoms
                        one mode moves
    input               what the input asks for: run types, method, charge and
                        multiplicity
    notes               the input's own Note and Provenance lines: what its author wrote
                        about the job, and the drafts it came from
    errors              ORCA error and QM2-error lines with context
    tail                the last lines of the output, optionally filtered
    wait                block until a job meets a condition, then show it
    skill               print the agent skill, or install it for Claude Code

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
```

<details>
<summary>Every command's --help</summary>

### `orcamon tui`

```
usage: orcamon tui [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--exclude GLOB]
                   [--notify {off,bell,osc,all}] [--on-event CMD]
                   [ROOT]

the terminal UI: every job under ROOT, live

example: orcamon tui runs/

positional arguments:
  ROOT                  directory to watch, or HOST:PATH on another machine (default:
                        --root)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --exclude GLOB        skip jobs and directories matching GLOB (repeatable)
  --notify {off,bell,osc,all}
                        how finished/failed/stopped/quiet jobs and new flags are
                        announced: terminal bell, OSC 9/777 desktop notification, or
                        both. Inside tmux the OSC needs `set -g allow-passthrough on`
                        (default: off)
  --on-event CMD        run CMD through the shell per event, with ORCAMON_EVENT,
                        ORCAMON_JOB, ORCAMON_STATUS and ORCAMON_MESSAGE set (e.g. to
                        push to a phone)
```

### `orcamon ls`

```
usage: orcamon ls [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                  [--quiet-after S] [--no-cache] [--status S[,S]] [--attention]
                  [--since DUR] [--sort {path,age,status}] [--method TEXT] [--levels]
                  [--exclude GLOB] [--json] [--max-lines N]

list every job under the root with its status and flags

example: orcamon ls --attention

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --status S[,S]        only jobs with these statuses
  --attention           only jobs with attention flags
  --since DUR           only jobs whose output changed within DUR (30m, 2h, 1d)
  --sort {path,age,status}
                        row order (default: path)
  --method TEXT         only jobs whose method contains TEXT, case ignored (e.g. QM/XTB)
  --levels              one line per method instead of per job, newest first: its job
                        count and newest job (--sort does not apply)
  --exclude GLOB        skip jobs and directories matching GLOB (repeatable)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon show`

```
usage: orcamon show [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                    JOB

one job's summary: identity, status, criteria, energy, flags

example: orcamon show opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon files`

```
usage: orcamon files [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

a job directory's files grouped by kind: counts and bytes

example: orcamon files opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon conv`

```
usage: orcamon conv [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--last N] [--json] [--max-lines N]
                    JOB

the geometry convergence table, one row per cycle

example: orcamon conv opt/ts --last 20

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --last N              cycles to show (default: 10)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon energies`

```
usage: orcamon energies [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [--last N] [--json]
                        [--max-lines N]
                        JOB

the energy of every geometry, or of every scan step

example: orcamon energies scan

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --last N              rows to show (default: 50 for an optimization, every step for a
                        scan)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon barrier`

```
usage: orcamon barrier [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--ts-freq JOB] [--rc-freq JOB]
                       [--pc-freq JOB] [--temperature K] [--json] [--max-lines N]
                       TS RC PC

the reaction's barrier between two endpoints and their transition state

example: orcamon barrier ts rc pc

positional arguments:
  TS                    the transition-state job (a finished single point)
  RC                    the reactant-complex job (a finished single point)
  PC                    the product-complex job (a finished single point)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --ts-freq JOB         the transition state's geometry-tier Freq job; give all three
                        --*-freq for the free-energy barrier
  --rc-freq JOB         the reactant complex's geometry-tier Freq job
  --pc-freq JOB         the product complex's geometry-tier Freq job
  --temperature K       the temperature for the free-energy barrier when a frequency job
                        computed several (default: their one common temperature)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon geom`

```
usage: orcamon geom [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--cycle C] [--step S] [--point N]
                    [--region {all,qm}] [--atoms SPEC] [--json]
                    JOB

a geometry as XYZ: the latest, or a given cycle or scan step

example: orcamon geom opt/ts --cycle 12 > ts12.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --region {all,qm}     qm: only a multilayer job's high-level (QM1) atoms (default:
                        all)
  --atoms SPEC          only these atoms, by ORCA's 0-based numbers and inclusive ranges
                        (e.g. 0:12,15); with --region qm, those of them in the QM region
  --json                print one JSON document instead of text
```

### `orcamon measure`

```
usage: orcamon measure [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--group SPEC] [--atoms SPEC]
                       [--cycle C] [--step S] [--point N] [--json]
                       JOB [ATOM ...]

the distance, angle or dihedral between 2 to 4 atoms of a geometry

example: orcamon measure opt/ts 12 15

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label
  ATOM                  ORCA's atom numbers, 0-based as the TUI labels them: 2 give a
                        distance, 3 an angle, 4 a dihedral

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --group SPEC          one measurement of 2 to 4 comma-separated atoms instead of ATOM;
                        repeat it to measure several at once
  --atoms SPEC          the same as --group: the atoms as one comma- or space-separated
                        list, as geom and select take them; repeat it to measure several
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `orcamon compare`

```
usage: orcamon compare [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--a-cycle C] [--a-step S]
                       [--a-point N] [--b-cycle C] [--b-step S] [--b-point N] [--top K]
                       [--json] [--max-lines N]
                       A B

compare two geometries: the RMSD and the atoms that moved most

example: orcamon compare opt/ts opt/product

positional arguments:
  A                     the first job or a structure file
  B                     the second job or a structure file

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --a-cycle C           optimization cycle of A
  --a-step S            scan step of A (its last cycle unless --a-cycle)
  --a-point N           a path point of A: a point on an IRC or NEB path, a CREST
                        ensemble or an ORCA-DOCKER pose set: the signed IRC point (0 is
                        the TS, negative is backward), the NEB image, the conformer (1
                        is the lowest), or the DOCKER pose (1 is the lowest by energy)
  --b-cycle C           optimization cycle of B
  --b-step S            scan step of B (its last cycle unless --b-cycle)
  --b-point N           a path point of B: a point on an IRC or NEB path, a CREST
                        ensemble or an ORCA-DOCKER pose set: the signed IRC point (0 is
                        the TS, negative is backward), the NEB image, the conformer (1
                        is the lowest), or the DOCKER pose (1 is the lowest by energy)
  --top K               show at most K moved atoms (default: 8)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon select`

```
usage: orcamon select [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] [--atoms SPEC] [--name NAME]
                      [--input] [--subtract SPEC] [--molecule] [--grow N] [--shrink N]
                      [--side I J] [--ring ATOM] [--ring-system ATOM] [--within R]
                      [--within-molecules R] [--hydrogens] [--clean-cuts] [--invert]
                      [--cut I J] [--cycle C] [--step S] [--point N] [--save NAME]
                      [--list] [--delete NAME] [--json] [--max-lines N]
                      JOB

a group of atoms found by walking the bonds: a molecule, one side of a bond, a ring, or everything near

example: orcamon select opt/ts --atoms 42 --molecule

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --atoms SPEC          add these atoms: ORCA's 0-based numbers and inclusive ranges,
                        e.g. 0:12,15
  --name NAME           add a saved selection
  --input               add the input's QMAtoms
  --subtract SPEC       remove these atoms
  --molecule            add every atom bonded to a selected one, through any path
  --grow N              add the atoms within N bonds
  --shrink N            remove the outer layer N times
  --side I J            add J's side of the bond I-J
  --ring ATOM           add the smallest ring through ATOM
  --ring-system ATOM    add ATOM's fused ring system
  --within R            add every atom within R Å of a selected one
  --within-molecules R  add every molecule with an atom within R Å of a selected one
  --hydrogens           add the hydrogens bonded to selected atoms
  --clean-cuts          grow until every cut bond is a single C-C bond outside a ring of
                        up to 8 atoms
  --invert              select every other atom
  --cut I J             never cross the bond I-J (repeatable)
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --save NAME           save the result under NAME for this job
  --list                list this job's saved selections
  --delete NAME         delete the saved selection NAME
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon edit`

```
usage: orcamon edit [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache]
                    (--rotate-bond I J DEG | --set-dihedral A B C D DEG | --set-angle A B C DEG | --set-distance I J ANGSTROM | --move-group SPEC)
                    [--away-from SPEC] [--by ANGSTROM] [--until-clear ANGSTROM]
                    (-o FILE | --replace | --draft DIR) [--note TEXT] [--no-focus]
                    [--yes] [--move ATOM] [--allow-new-bonds] [--cycle C] [--step S]
                    [--point N] [--json]
                    JOB

write a changed copy of a geometry: rotate a bond, set a distance, an angle or a dihedral, or move a group

example: orcamon edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --rotate-bond I J DEG
                        turn the bond I-J: every dihedral across it grows by DEG degrees
  --set-dihedral A B C D DEG
                        turn the bond B-C until the dihedral A-B-C-D is DEG degrees
  --set-angle A B C DEG
                        turn one arm of the angle A-B-C about the vertex B until the
                        angle is DEG degrees
  --set-distance I J ANGSTROM
                        move one side along I-J until they are ANGSTROM apart
  --move-group SPEC     move these atoms as one rigid body: ORCA's 0-based numbers and
                        inclusive ranges, e.g. 12:30
  --away-from SPEC      with --move-group: the atoms whose centre the group moves away
                        from (a group, or one atom)
  --by ANGSTROM         with --move-group: how far to move; negative moves toward
  --until-clear ANGSTROM
                        with --move-group: move until no atom of the group is closer
                        than this to the rest
  -o FILE, --output FILE
                        the XYZ file to write; an existing file is refused
  --replace             replace the source job's geometry in place (needs --yes)
  --draft DIR           write a new job instead: DIR/<stem>.inp (the job's input, its
                        geometry line pointing at the new XYZ) and DIR/<stem>.xyz; check
                        it and show it in the TUI
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            with --draft: do not show the draft in the person's TUI
  --yes                 with --replace: confirm the overwrite
  --move ATOM           move the side of this atom: one of the edited bond's, or an
                        angle's outer atom (default: the smaller side)
  --allow-new-bonds     write the file even when the edit makes a new bond
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `orcamon derive`

```
usage: orcamon derive [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] (--replace | --draft DIR)
                      [--note TEXT] [--yes]
                      [--crest {imtd-gc,nci-mtd,entropy,protonate,deprotonate,tautomerize,ancopt,dynamics}]
                      [--hold SPEC] [--hold-force K]
                      [--method {gfn2,gfn1,gfn0,gfnff,orca}] [--solvent NAME]
                      [--threads N] [--charge C] [--mult M] [--md-length PS]
                      [--md-temp K] [--md-method {gfn2,gfn1,gfn0,gfnff}]
                      [--quick-mode {quick,squick,mquick}] [--orca-cmd PATH]
                      [--orca-input LINE] [--keywords LINE] [--like JOB] [--inhess JOB]
                      [--scan-distance I J END N | --scan-angle A B C END N | --scan-dihedral A B C D END N]
                      [--scan-from VALUE] [--neb-ts PRODUCT] [--neb-images N]
                      [--neb-ts-guess FILE] [--irc] [--irc-steps N] [--irc-step-size X]
                      [--single-point] [--constrain I J VALUE] [--from-set SET]
                      [--stage {aligned,target}] [--push K/N] [--push-hold I J]
                      [--push-start JOB]
                      [--qm-atoms SPEC | --add-qm SPEC | --remove-qm SPEC] [--no-focus]
                      [--cycle C] [--step S] [--point N] [--json]
                      JOB

write a new job from one of a job's geometries, optionally with new keywords

example: orcamon derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --replace             overwrite the source job's seed in place instead of making a new
                        directory; needs --yes
  --draft DIR           the new job directory; it must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --yes                 with --replace: confirm the overwrite
  --crest {imtd-gc,nci-mtd,entropy,protonate,deprotonate,tautomerize,ancopt,dynamics}
                        write a CREST input file (job.toml) instead of an ORCA job: the
                        CREST runtype
  --hold SPEC           with --crest: hold these atoms' shape with a $constrain block
                        (ORCA 0-based ranges)
  --hold-force K        the $constrain force constant, Eh/bohr² (default: 0.5)
  --method {gfn2,gfn1,gfn0,gfnff,orca}
                        with --crest: the GFN method, or orca for a level that calls
                        ORCA, as the person chooses (required)
  --solvent NAME        with --crest: ALPB implicit solvent, e.g. water; omit for none
  --threads N           with --crest: CREST's threads (default: this machine's CPUs)
  --charge C            with --crest: override the source's charge
  --mult M              with --crest: override the source's multiplicity
  --md-length PS        with --crest dynamics: the simulation length in ps (required)
  --md-temp K           with --crest dynamics: the temperature in K (default: 298.15)
  --md-method {gfn2,gfn1,gfn0,gfnff}
                        with --crest imtd-gc, nci-mtd or entropy: the GFN method the
                        dynamics runs at, as a second level; the ensemble optimisation
                        stays at --method
  --quick-mode {quick,squick,mquick}
                        with --crest imtd-gc: a bounded search, passed to CREST as
                        --quick, --squick or --mquick and recorded in job.toml
  --orca-cmd PATH       with --method orca: the ORCA binary (default: $ORCAMON_ORCA, or
                        the env file, else orca on PATH)
  --orca-input LINE     with --method orca: the ORCA ! line, written to
                        job.orcatemplate; put PALn and CPCM(...) on it
  --keywords LINE       replace the source's ! lines with this one (e.g. "! B97-3c
                        Freq"); omit to keep the source's
  --like JOB            take the new job's input from JOB, a job of the same system
                        (e.g. a multilayer one), and its geometry from the source
  --inhess JOB          read JOB's <stem>.hess as the initial Hessian (inhess Read);
                        replaces the input's Calc_Hess and inhess lines
  --scan-distance I J END N
                        write a relaxed scan of the distance I-J from the geometry's
                        value (or --scan-from) to END angstrom, N points with both ends;
                        removes Calc_Hess and Recalc_Hess
  --scan-angle A B C END N
                        the same for the angle A-B-C, END in degrees
  --scan-dihedral A B C D END N
                        the same for the dihedral A-B-C-D, END in degrees
  --scan-from VALUE     with a --scan-*: the start value (default: the value in the
                        chosen geometry)
  --neb-ts PRODUCT      write an NEB-TS job from the source to PRODUCT, a job of the
                        same system: PRODUCT's latest geometry is written beside the
                        draft as product.xyz and the input gets a %neb block naming it
  --neb-images N        with --neb-ts: the path's image count, written as NImages
  --neb-ts-guess FILE   with --neb-ts: an .xyz of the same system as the TS guess; its
                        first record is copied beside the draft as tsguess.xyz and named
                        on the %neb block's TS line
  --irc                 write an %irc block: an IRC that runs --irc-steps steps each
                        direction from the source's Hessian
  --irc-steps N         with --irc: the steps each direction (default: 1)
  --irc-step-size X     with --irc: the initial displacement, ORCA's DE_Init_Displ
                        (default: 0.1)
  --single-point        write a single point: drop the source's %geom, %irc and %neb
                        blocks, keeping the multilayer layer and the charge/multiplicity
  --constrain I J VALUE
                        constrain the distance I-J to VALUE angstrom, written as a %geom
                        Constraints line; repeatable
  --from-set SET        constrain from an encounter complex's resolved Bond-change set:
                        --stage aligned holds each forming bond between the partners at
                        its covalent sum + 1.2 A, --stage target each formed bond at its
                        sum and each broken bond at 1.6 x it
  --stage {aligned,target}
                        with --from-set: which stage of the chain to constrain for
  --push K/N            with --stage: write step K of N toward the stage, every bond it
                        holds at start + (target - start) x K/N
  --push-hold I J       with --push: also hold the pair I-J, outside the set, at its
                        length in the geometry the step starts from; repeatable
  --push-start JOB      with --push: the job whose geometry each start is measured in
                        (the optimised EC toward the Aligned EC, S toward the Target)
  --qm-atoms SPEC       set the input's QMAtoms to these atoms
  --add-qm SPEC         add these atoms to QMAtoms
  --remove-qm SPEC      remove these atoms from QMAtoms (in QM/XTB: put them in the xtb
                        layer)
  --no-focus            do not show the new job in the person's TUI
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `orcamon dock`

```
usage: orcamon dock [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--host-atom I] [--guest-atom J]
                    [--host-point N] [--host-points N,...] [--guest-points N,...]
                    [--add] [--method {gfn2,gfnff}] [--poses N] [--orca-docker]
                    [--solvent NAME] [--no-topology-check] --draft DIR [--note TEXT]
                    [--no-focus] [--json]
                    HOST GUEST

write an xtb docking job per docked conformer, or an ORCA-DOCKER job with --orca-docker (the xtb form needs xtb 6.7.0 or a build containing PR #1089)

example: orcamon dock host guest --guest-points 1,2,3 --draft dock

positional arguments:
  HOST                  the host job: its latest geometry (for a CREST job, its lowest
                        conformer), or --host-point
  GUEST                 the guest job: --guest-points' geometries (for a CREST job,
                        conformer numbers), or its latest geometry

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --host-atom I         with --orca-docker: the picked host atom, 0-based in HOST's own
                        numbering; give it with --guest-atom
  --guest-atom J        with --orca-docker: the picked guest atom, 0-based in GUEST's
                        own numbering; give it with --host-atom
  --host-point N        the host geometry to take: a path point as --point takes it
  --host-points N,...   the host conformers to dock against the guest's lowest: comma-
                        separated path points
  --guest-points N,...  the guest geometries to dock: path points as --point takes them,
                        comma-separated (default: GUEST's latest geometry)
  --add                 add the jobs a docking folder does not hold yet, keeping the
                        ones it does
  --method {gfn2,gfnff}
                        with --orca-docker: the docking method, gfn2 writing `! XTB` and
                        gfnff `! GFN-FF` (default: gfn2)
  --poses N             the default xtb job's --nfinal: poses to keep per guest
                        conformer (default: 15)
  --orca-docker         write today's ORCA-DOCKER job instead of an xtb one; only this
                        form takes --host-atom, --guest-atom, --method and --no-
                        topology-check
  --solvent NAME        ALPB implicit solvent, e.g. water; a plain name
  --no-topology-check   keep a pose whose bonds changed while DOCKER optimised it
                        (TOPOCHECK FALSE), for a pair that reacts as it docks: by
                        default DOCKER discards such a pose
  --draft DIR           the folder to write: one g<N> job per guest geometry, or with
                        --orca-docker the job directory; it must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            do not show the new job in the person's TUI
  --json                print one JSON document instead of text
```

### `orcamon new`

```
usage: orcamon new [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--smiles SMILES] [--charge C]
                   [--mult M] --draft DIR [--note TEXT] [--keywords LINE] [--stem STEM]
                   [--no-focus] [--json]
                   [FILE]

write a new job from a structure file or a SMILES, checked and not run

example: orcamon new mol.xyz --charge 0 --mult 1 --draft mol

positional arguments:
  FILE                  a structure file: an .xyz, or a V2000 .mol/.sdf (its first
                        record)

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --smiles SMILES       build the job from this SMILES instead of FILE: the charge and
                        multiplicity are read from it (needs the build extra)
  --charge C            the system's total charge (required with FILE, which orcamon
                        does not guess; read from the SMILES with --smiles)
  --mult M              the multiplicity (required with FILE; read from the SMILES with
                        --smiles)
  --draft DIR           the new job directory; it must not exist
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --keywords LINE       the input's keywords line (default: "! XTB Opt")
  --stem STEM           the files' stem (default: job)
  --no-focus            do not show the new job in the person's TUI
  --json                print one JSON document instead of text
```

### `orcamon build`

```
usage: orcamon build [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] --at ATOM [ATOM ...] --fragment
                     SMILES (-o FILE | --draft DIR) [--note TEXT] [--no-focus]
                     [--cycle C] [--step S] [--point N] [--json]
                     JOB

replace picked atoms (and what lies beyond them) with a fragment: a substituent or a bridge

example: orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --at ATOM [ATOM ...]  one or two atoms to replace, ORCA's 0-based numbers
  --fragment SMILES     the fragment, with [*:1] (and [*:2]) where it bonds
  -o FILE, --output FILE
                        the XYZ file to write; an existing file is refused
  --draft DIR           write a new job instead: DIR/<stem>.inp (the job's input, its
                        geometry line pointing at the new XYZ) and DIR/<stem>.xyz; check
                        it and show it in the TUI
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            with --draft: do not show the draft in the person's TUI
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
```

### `orcamon displace`

```
usage: orcamon displace [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] --mode N [--direction {+,-}]
                        [--amplitude ANGSTROM] [--cycle C] [--step S] [--point N]
                        [--keywords LINE] [--inhess JOB] [-o FILE | --draft DIR]
                        [--note TEXT] [--no-focus] [--json]
                        JOB

displace a geometry along one of a job's normal modes and write it as XYZ

example: orcamon displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --mode N              the normal mode to displace along, imaginary or real: ORCA's
                        mode number (the one `orcamon freqs` prints)
  --direction {+,-}     which way along the mode to move (default: +)
  --amplitude ANGSTROM  how far the largest-moving atom travels (default: 0.5)
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --keywords LINE       replace the draft's ! lines with this one (e.g. "! B97-3c Opt");
                        omit to keep the source's. The written line must run an
                        optimizer
  --inhess JOB          with --draft: seed the draft's optimisation from JOB's
                        <stem>.hess (inhess Read); replaces the input's Calc_Hess and
                        inhess lines
  -o FILE, --output FILE
                        write the displaced XYZ to FILE instead of stdout; an existing
                        file is refused
  --draft DIR           write a new job instead: DIR/<stem>.inp and DIR/<stem>.xyz from
                        the displaced geometry; check it and show it in the TUI
  --note TEXT           the draft's own Note: one comment line per line of TEXT (at most
                        two lines), written after its Provenance lines and before its
                        keywords; the source's Note is not copied
  --no-focus            with --draft: do not show the draft in the person's TUI
  --json                print one JSON document instead of text
```

### `orcamon check`

```
usage: orcamon check [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

what in a job's input would fail or mislead before it runs

example: orcamon check opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon connectivity`

```
usage: orcamon connectivity [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                            [--quiet-after S] [--no-cache] [--list] [--cycle C]
                            [--step S] [--point N] [--json] [--max-lines N]
                            JOB

the bonds a run formed and broke

example: orcamon connectivity opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --list                also list every bond of the geometry compared, with its distance
  --cycle C             optimization cycle (within --step for a scan)
  --step S              scan step (its last cycle unless --cycle)
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon sites`

```
usage: orcamon sites [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--point N | --step S] [--no-fukui]
                     [--pairs] [--xtb PATH] [--json]
                     JOB

the candidate reacting atoms of a job, by role and Fukui index

example: orcamon sites partners/benzyl-alcohol

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --step S              scan step (its last cycle)
  --no-fukui            skip the xtb Fukui calculation: list the roles, ordered by atom
                        number
  --pairs               also list candidate forming pairs within 4.5 Å (at most 12 per
                        group), with each pair's distance and the ring a formed bond
                        would close
  --xtb PATH            the xtb binary (default: $ORCAMON_XTB, or the env file, else xtb
                        on PATH)
  --json                print one JSON document instead of text
```

### `orcamon propose`

```
usage: orcamon propose [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache]
                       [--mapped REACTION | --product SMILES | --resolve EC_JOB]
                       [--enumerate] [--pick N] [--candidates FILE] [--max-form N]
                       [--max-break N] [--max-changes N] [--atoms ATOM [ATOM ...]]
                       [--set FILE] [--out FILE] [--json] [--max-lines N]
                       [PARTNER ...]

write a reaction's Bond-change set

example: orcamon propose partners/A partners/B --mapped '[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]'

positional arguments:
  PARTNER               the two partner jobs, A then B; one partner with --enumerate
                        runs the molecule's own reactions

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --mapped REACTION     an atom-mapped reaction SMILES: the reactant molecules, '>>',
                        the product molecules; every atom mapped
  --product SMILES      the product the step makes: the smallest Bond-change set that
                        explains it, up to --max-changes
  --resolve EC_JOB      write the set resolved onto an encounter complex's atoms,
                        choosing the nearest of its symmetry-equivalent atoms
  --enumerate           enumerate every Bond-change set the pair could undergo within
                        the bounds and write them as ranked Candidates
  --pick N              write Candidate N of the Candidates file as a set file
  --candidates FILE     with --pick: the Candidates file to read (default:
                        candidates.json)
  --max-form N          with --enumerate: the most bonds a set forms (default: 2)
  --max-break N         with --enumerate: the most bonds a set breaks (default: 3)
  --max-changes N       with --enumerate: the most bonds a set changes in all (default:
                        5)
  --atoms ATOM [ATOM ...]
                        with --enumerate: the Search region, the atoms whose bonds may
                        change, each a partner letter and a 0-based atom such as a3 b5
  --set FILE            with --resolve: the partner set to resolve (default: set.json)
  --out FILE            where to write the file (default: candidates.json with
                        --enumerate, set.json otherwise, in the reaction folder)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon explore`

```
usage: orcamon explore [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache]
                       (--screen | --status | --plan | --ts) [--all] [--solvent NAME]
                       [--open-shell] [--ceiling KJ] [--starts N] [--poses N]
                       [--conformers N] [--pool DIR] [--crest-ok A|B|all]
                       [--crest-floor N] [--refresh-crest A|B|all] [--charged-concerted]
                       [--no-irc] [--orca PATH] [--xtb PATH] [--crest PATH] [--cores N]
                       [--json] [--max-lines N]
                       REACTION_FOLDER

run one tier of a Reaction folder's exploration, or report where it stands

example: orcamon explore reaction --screen --solvent water

positional arguments:
  REACTION_FOLDER       the folder holding candidates.json

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --screen              run the product screen: optimise every product in the run's
                        solvent and record what held
  --status              print where the folder stands: the Candidates with something to
                        report (--all for every row)
  --plan                run the conformer search, the reference and, for two partners,
                        the docking, then plan the scans; a one-molecule plan uses its
                        conformers as the Start pool, or the search --pool names; starts
                        no ORCA job
  --ts                  run the planned scans, both OptTS stages, the gate, the merge
                        and one IRC per saddle; plans the folder first when it holds no
                        plan.json
  --all                 with --status: print every Candidate's row, not only the
                        findings
  --solvent NAME        for the first --screen: an ALPB solvent, or 'none' for gas
                        phase; later tiers read it from candidates.json
  --open-shell          with --screen: let Candidates whose product has unpaired
                        electrons run
  --ceiling KJ          with --plan or --ts: the Energy ceiling in kJ/mol (default: 250,
                        or the ceiling candidates.json already holds)
  --starts N            how many of a Candidate's closest poses the plan scans and the
                        TS search takes (default: 2, or 3 for one molecule), stored in
                        candidates.json
  --poses N             with --plan for two partners: the docking's --nfinal, the poses
                        each guest keeps (default: 15); a one-molecule plan has no
                        docking
  --conformers N        with --plan or --ts for two partners: conformers docked per
                        flexible partner, spread through its energy-sorted list
                        (default: 10); a one-molecule plan reads its pool directly
  --pool DIR            with --plan for one molecule: use a finished conformer search's
                        conformers as the Start pool instead of running one; the search
                        is copied in and named as supplied, so no --crest-ok is asked
                        and no CREST is needed
  --crest-ok A|B|all    with --plan or --ts: consent to run this conformer search
                        (repeatable): A, B or all; a one-molecule folder has only A
  --crest-floor N       with --plan or --ts: the fewest conformers a conformer search
                        must hold
  --refresh-crest A|B|all
                        with --plan or --ts: re-run this conformer search, keeping the
                        old one as crest/<name>.<n> (repeatable); a one-molecule folder
                        has only A
  --charged-concerted   with --plan: give a charged Candidate a concerted scan too
  --no-irc              with --ts: run both OptTS stages and stop at the merge, marking
                        its saddles unverified
  --orca PATH           the ORCA binary (default: $ORCAMON_ORCA, or the env file, else
                        orca on PATH)
  --xtb PATH            the xtb binary (default: $ORCAMON_XTB, or the env file, else xtb
                        on PATH)
  --crest PATH          the CREST binary (default: $ORCAMON_CREST, or the env file, else
                        crest on PATH)
  --cores N             physical cores to divide between the single-core xtb processes
                        (default: the machine's)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon changes`

```
usage: orcamon changes [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--against SET] [--json]
                       [--max-lines N]
                       A B

the bonds between two jobs' geometries, against a planned set

example: orcamon changes ts/irc/RC ts/irc/PC --against set.json

positional arguments:
  A                     the job or structure file the change starts from
  B                     the job or structure file it ends at: the same system as A

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --against SET         a set file `propose` wrote (a partner set or an EC's copy):
                        whether the change is the reaction it plans
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon run`

```
usage: orcamon run [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                   [--quiet-after S] [--no-cache] [--orca PATH] [--xtb PATH]
                   [--crest PATH] [--rerun] [--local] [--dry-run] [--settle S]
                   [--env-file FILE] [--no-focus] [--json]
                   JOB

start ORCA on a job on this machine, after checking it

example: orcamon run opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --orca PATH           the ORCA binary (default: $ORCAMON_ORCA, or the env file, else
                        orca on PATH)
  --xtb PATH            the xtb binary (default: $ORCAMON_XTB, or the env file, else xtb
                        on PATH)
  --crest PATH          the CREST binary (default: $ORCAMON_CREST, or the env file, else
                        crest on PATH)
  --rerun               run a job that has an output: the old one is kept as
                        <stem>.out.N
  --local               run here even where SLURM says this is not one of its nodes
  --dry-run             check everything and say what would run; start nothing
  --settle S            seconds to watch for ORCA exiting at once (default: 3.0)
  --env-file FILE       a KEY=VALUE environment file the job inherits (default:
                        <root>/.orcamon.env); the process environment wins on a clash
  --no-focus            do not show the started job in the person's TUI
  --json                print one JSON document instead of text
```

### `orcamon stop`

```
usage: orcamon stop [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--grace S] [--json]
                    JOB

stop a job's ORCA run on this machine: its whole process tree

example: orcamon stop opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --grace S             seconds between SIGTERM and SIGKILL (default: 10.0)
  --json                print one JSON document instead of text
```

### `orcamon clean`

```
usage: orcamon clean [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--scratch] [--dry-run] [--yes]
                     [--json]
                     JOB

delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); its input, output, Hessian, geometry and final .gbw stay

example: orcamon clean opt/ts --scratch --dry-run

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --scratch             the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except
                        <stem>.gbw, <stem>*.tmp (required)
  --dry-run             say what would be removed; remove nothing
  --yes                 confirm the deletion
  --json                print one JSON document instead of text
```

### `orcamon connect`

```
usage: orcamon connect [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                       [--quiet-after S] [--no-cache] [--check]
                       HOST

open the ssh connection a remote root uses, typing a password or second factor if asked

example: orcamon connect cluster

positional arguments:
  HOST

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --check               only say whether the connection is open
```

### `orcamon view`

```
usage: orcamon view [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--json] [--max-lines N]

what the person's orcamon TUI shows: job, geometry, picked atoms

example: orcamon view --json

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon focus`

```
usage: orcamon focus [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--atoms I,J,…] [--group SPEC]
                     [--point N] [--step S] [--cycle C] [--mode N] [--beside JOB]
                     [--beside-atoms J,…] [--timeout S] [--json]
                     JOB

show a job in the person's orcamon TUI: a geometry, picked atoms, a mode

example: orcamon focus opt/ts --atoms 12,15 --beside opt/rc --beside-atoms 3

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --atoms I,J,…         atoms to ring and measure: ORCA's 0-based numbers, comma-
                        separated, up to 4
  --group SPEC          a group to highlight: ORCA's 0-based numbers and inclusive
                        ranges, e.g. 0:12,15
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --step S              scan step (its last cycle unless --cycle)
  --cycle C             optimization cycle (within --step for a scan)
  --mode N              animate this normal mode (ORCA's mode number)
  --beside JOB          show a second job in the same pane, side by side: the pair view
  --beside-atoms J,…    the second job's own atoms to ring and measure: its own 0-based
                        numbers, comma-separated
  --timeout S           seconds to wait for the TUI to take it; 0 queues it and returns
                        (default: 5.0)
  --json                print one JSON document instead of text
```

### `orcamon snapshot`

```
usage: orcamon snapshot [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                        [--quiet-after S] [--no-cache] [-o FILE]
                        [--representation {cpk,vdw,wireframe}] [--size COLSxROWS]
                        [--elev DEG] [--azim DEG] [--no-labels] [--no-fog]
                        [--see-through] [--point N] [--mode N] [--phase DEG]
                        [--distances]
                        JOB

render a job's geometry as text (needs the tui extra)

example: orcamon snapshot opt/ts -o view.txt

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  -o FILE, --output FILE
                        write plain text to FILE instead of standard output
  --representation {cpk,vdw,wireframe}
                        how to draw the high-level region (default: cpk)
  --size COLSxROWS      structure size in cells (default: 100x40)
  --elev DEG            elevation angle (default: 20)
  --azim DEG            azimuth angle (default: -60)
  --no-labels           omit the atom index labels
  --no-fog              do not fade distant atoms
  --see-through         show the QM region through the environment where the environment
                        covers it
  --point N             a point on an IRC or NEB path, a CREST ensemble or an ORCA-
                        DOCKER pose set: the signed IRC point (0 is the TS, negative is
                        backward), the NEB image, the conformer (1 is the lowest), or
                        the DOCKER pose (1 is the lowest by energy)
  --mode N              animate a normal mode, imaginary or real: ORCA's mode number
                        (the one `orcamon freqs` prints)
  --phase DEG           where in the oscillation to draw, 0-360 degrees (default: 90.0)
  --distances           label the QM-QM bond distances
```

### `orcamon freqs`

```
usage: orcamon freqs [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--lowest K] [--mode N] [--top K]
                     [--json] [--max-lines N]
                     JOB

imaginary and lowest real vibrational frequencies, or the atoms one mode moves

example: orcamon freqs opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --lowest K            real modes to list (default: 6)
  --mode N              describe one mode, imaginary or real: the atoms it moves most,
                        by ORCA's atom number
  --top K               atoms to list with --mode (default: 8)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon input`

```
usage: orcamon input [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

what the input asks for: run types, method, charge and multiplicity

example: orcamon input opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon notes`

```
usage: orcamon notes [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--json] [--max-lines N]
                     JOB

the input's own Note and Provenance lines: what its author wrote about the job, and the drafts it came from

example: orcamon notes opt/ts

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon errors`

```
usage: orcamon errors [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                      [--quiet-after S] [--no-cache] [--context N] [--json]
                      [--max-lines N]
                      JOB

ORCA error and QM2-error lines with context

example: orcamon errors opt/ts --context 5

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --context N           lines around each match (default: 3)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon tail`

```
usage: orcamon tail [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [-n N] [--grep REGEX] [--json]
                    JOB

the last lines of the output, optionally filtered

example: orcamon tail opt/ts --grep 'FINAL SINGLE'

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  -n N                  lines (default: 40, at most 400)
  --grep REGEX          only lines matching REGEX; the whole output is searched
  --json                print one JSON document instead of text
```

### `orcamon wait`

```
usage: orcamon wait [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                    [--quiet-after S] [--no-cache] [--until COND] [--report] [--all]
                    [--interval S] [--timeout S] [--json] [--max-lines N]
                    JOB [JOB ...]

block until a job meets a condition, then show it

example: orcamon wait opt/ts --until done

positional arguments:
  JOB                   a job directory, a .inp/.out file, or (part of) a job's label

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --until COND          done | finished | change | attention | cycle>=N | step>=N |
                        mtd>=N | iteration>=N | stage=NAME (required unless --report)
  --report              poll once and print where each job stands, without blocking
  --all                 wait for every JOB, not the first
  --interval S          seconds between polls (default: 15.0)
  --timeout S           give up after S seconds, exit 4 (default: 540.0, under a
                        10-minute tool ceiling)
  --json                print one JSON document instead of text
  --max-lines N         cap on text output lines (default: 60)
```

### `orcamon skill`

```
usage: orcamon skill [-h] [--root DIR] [--liveness {auto,process,slurm,mtime}]
                     [--quiet-after S] [--no-cache] [--check] [--file NAME]
                     [--user | --project DIR] [--force]
                     [install]

print the agent skill, or install it for Claude Code

example: orcamon skill install --project .

positional arguments:
  install               write the skill to .claude/skills/orcamon/, dropping a topic
                        this orcamon no longer ships

options:
  -h, --help            show this help message and exit
  --root DIR            where jobs are looked for (default: $ORCAMON_ROOT or .)
  --liveness {auto,process,slurm,mtime}
                        how a job is known to be running (default: auto)
  --quiet-after S       seconds without output before a job of unknown liveness is
                        called quiet (default: 1800)
  --no-cache            parse every output from scratch; neither read nor write the
                        state cache
  --check               exit 0 if the installed skill is current, 1 if stale or edited,
                        2 if absent
  --file NAME           print one of the skill's other files (reference.md, …)
  --user                under ~/.claude (the default)
  --project DIR         under DIR/.claude instead
  --force               replace a SKILL.md orcamon did not write
```

</details>
