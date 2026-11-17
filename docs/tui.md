# The TUI

Part of the chemchi manual; the front door is [README.md](../README.md).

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

A job `chemchi run` started records `<stem>.orca.pid` beside it: the pid,
the host and the process's start time. When the probe cannot tell, that
file decides and `show` says `liveness: pidfile`: a process that is gone,
or a pid now used by another process, reads `stopped`, and a file from
another host is ignored. It speaks only for the run `chemchi run` started;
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
  `~/.config/chemchi/settings.json`
  (`$XDG_CONFIG_HOME/chemchi/settings.json` when the variable is set) and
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
  `--on-event CMD` runs a command per event with `CHEMCHI_EVENT`,
  `CHEMCHI_JOB`, `CHEMCHI_STATUS` and `CHEMCHI_MESSAGE` set: ntfy, mail,
  a webhook.
- New jobs appear within a tick or two: a directory whose modification time
  changed is re-listed, and one that changed moments ago is looked at again
  on later ticks (`r` walks the whole tree). A job whose directory
  disappears is shown as `gone`.
- Keys: `q` quit, `r` refresh, `m` maximize the geometry, `<`/`>` narrow or
  widen the side column, `tab`/`shift+tab` move between the panes, `b`
  returns to where you were before the agent's last `chemchi focus`, `I`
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
  quiet or queued, or with a live driver — still warns: its row, or a folder
  holding one, says what is running and asks to delete anyway, so `⏎` removes
  it once the person insists. A row whose file is
  already gone says so and rescans. On a remote root `d` refuses, since deleting
  would only change the local mirror until the next sync restores it. A symlink
  row — file or folder — is unlinked: the link goes and nothing it points at is
  touched, and a linked directory is never walked into. A path that cannot be
  removed — permission denied, or vanished mid-delete — is reported as a count
  and the first reason, after removing everything else and rescanning.

## Working beside an agent

While the TUI runs it publishes what it shows — the job, the geometry, the
atoms picked and their measurement — as `view-<host>-<pid>.json` under
`$XDG_STATE_HOME/chemchi/` (default `~/.local/state/chemchi/`), rewritten
only when what is on screen changes. `chemchi view` reads the view file of
the newest live TUI on this machine and prints it as text or `--json`; a TUI
that exits removes its own file. The view carries the geometry's atom count,
the picked atoms' elements and ready `chemchi measure` and `chemchi geom`
commands, the person's group with a ready `chemchi select` line, and a
pending change to a multilayer job's QM region — made with `G` but not
written — with an `as derive` line that writes it. **Nothing written there
touches a job**: these files are messages between the TUI and the agent,
never input to ORCA.

The TUI also writes `scan-<host>-<pid>.json` beside its view file after each
scan pass, so "why is the TUI slow?" can be answered without a profiler. Its
keys are `schema` (1), `pid`, `root`, `updated_unix_s`, `pass_s` (the whole
pass, in seconds), `full` (whether the pass is a full one), `discover_s`
(that walk's seconds, `null` when the pass is not a full one), `jobs` (one
`{"job": LABEL, "parse_s": SECONDS}` for every job read in full, slowest
first) and `last_full` (those fields for the last full pass). The TUI
removes its own scan file when it exits.

How an agent uses these — `chemchi view`, `chemchi focus` and the requests a
TUI takes — is `SKILL.md`'s `## Working beside a person`; read it with
`chemchi skill --file SKILL.md`.
