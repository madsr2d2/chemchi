# orcamon — xtb and CREST runs are jobs too (XC1–XC14)

**Written:** 2026-10-03. **Verified against:** `master` at `4d39ffb` (316 and 416 `pass`, 0 failures). The parser, status, liveness, discovery, resolve, cache, report, paths, `Job`, the CLI commands named below and the TUI chart were read at this commit. Every regex in § Facts was run against the fixtures below, against five xtb 6.7.1 runs made for this plan (opt, a 2-cycle opt that did not converge, a bad geometry, `--namespace`, `--hess`), and against six real CREST 3.0.2 logs (four finished, one killed, one SIGSEGV). Every regex produced the values this plan states.
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_XTB_CREST_PROGRESS.md` (template at the end).

orcamon watches ORCA jobs. xtb and CREST runs sit beside them in the same trees, and orcamon does not see them: `discovery.py` drops their `$constrain` inputs on purpose. This plan makes a standalone xtb or CREST run a job like any other: found under a root however it was launched (`> crest.out`, a SLURM `slurm-123.out`, `nohup.out`, or no log at all), listed with a status, read by `show`/`ls`/`energies`/`geom`/`wait`/the TUI, and a CREST ensemble scrubbed like an IRC path. **The goal a deviation must still meet:** every ORCA job, command, text output and test behaves exactly as before, except the report's two new keys and the help text this plan names. An xtb or CREST run is found by what the program itself writes, never by a launch convention or a file name containing "xtb". Its status comes from the program's own termination line, and a file left over from an earlier stage is never taken as a result.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/python tests/test_monitor.py` | 316 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/python tests/test_orcamon.py` | 416 `pass` lines, last line `0 failure(s)` | ~80 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_xc/xdg /tmp/orcamon_xc/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at. Each new test's checks are listed one per bullet, so a task's count is the previous count plus its bullets.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs; each task says which file and that the function goes at the end of that list.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup beyond the task's "Named test changes";
- `orcamon show`'s text or any `--json` document changes for an ORCA job, other than the two keys and the schema number XC10 adds;
- a regex in § Facts does not match its fixture line as stated;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never read, list or touch `/home/madsr2d2/masterThesis`**, and never run `orcamon` on any directory but a temporary one. Every test builds a synthetic tree from § Facts' fixtures.
- **Never start ORCA, xtb or CREST**, real or fake, and never signal a process.
- Never add an xtb or CREST job to the shared `_tree` in `tests/test_orcamon.py`: many tests count its rows. New tests build their own temporary trees.
- Never let a test or a manual command read or write the person's own state or cache: every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_xc/xdg` and `XDG_STATE_HOME=/tmp/orcamon_xc/state`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond the task's "Named test changes".
- Never define the same top-level name in both test files: the fixtures live in `tests/test_monitor.py`, and `tests/test_orcamon.py` imports them (`from test_monitor import XTB_OPT_LOG, ...`).
- Never add a dependency; `core` and `cli` stay standard library only at module level.
- Never change `steer.STEER_SCHEMA`, and never change `REPORT_SCHEMA` outside XC10.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.
- Never touch `src/orcamon/core/remote_helper.py`; `src/orcamon/core/remote.py` changes only where XC9 says.

## Scope

**In scope:** a job's program (`orca`, `xtb`, `crest`) and log file on the parsed state and on `JobRef`; an xtb log parser and a CREST log parser; finding xtb and CREST runs under a root (by banner, by the files the programs write, by a launch script); labels, resolution of a log path, the TUI's rediscovery; what a run IS, read from its command line; status for a run with no log; process liveness for `xtb` and `crest`; the report's `program` and `conformers` keys (schema 2); a CREST ensemble as a path (`energies`, `geom --point`, the TUI chart); ORCA-only commands refusing other programs; README and skill; the person's own try-out.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | orcamon reads standalone xtb and CREST runs. It does not run, stop or build them in this plan; `run`/`stop` for them is the next plan. | user, 2026-10-03 |
| D2 | A run is found however it was launched. The log is recognized by its CONTENTS (the program's banner in its first 64 KB), never by its name. A run with no log is still found from the fixed-name files the program writes. A launch script naming the program and an existing coordinate file makes a not-run job. | user (flexibility), planner (rules), 2026-10-03 |
| D3 | The parsed state gains `program` and `log_name`. An xtb run's state is `XtbState` (`core/xtblog.py`) and a CREST run's is `CrestState` (`core/crestlog.py`). Both subclass `parser.JobState` and fill the same fields the ORCA parser fills (`cycle`, `points`, `final_energy`, `normal_completion`, `crashed_marker`, `crash_lines`, `imaginary_freqs`, `wall_time_s`, ...), so status, report, cache and TUI work on them unchanged. | planner, 2026-10-03 |
| D4 | One CREST run per directory: CREST writes fixed file names, so a second run in a directory overwrites the first. The newest CREST log in a directory (by mtime) is the run, and older CREST logs there are ignored. xtb is the same per namespace: one run per (directory, `--namespace` or none), the newest log wins. | planner, 2026-10-03 |
| D5 | A CREST run claims its directory. xtb runs in it come only from xtb logs, never from xtb's fixed-name files alone. Its scratch subdirectories (§ Facts, "CREST scratch") are not entered. In a directory that holds an ORCA job, xtb and CREST runs also come only from their logs, never from files alone. | planner, 2026-10-03 |
| D6 | The `.xtboptok` marker is not evidence of convergence (xtb writes it after a 2-cycle opt that did not converge, § Facts). A CREST `crest_conformers.xyz` is not evidence of a result: the ensemble is shown only when the log ends with `CREST terminated normally.` | planner (measured), 2026-10-03 |
| D7 | What a run IS (run types, method, solvent, charge, multiplicity, threads, coordinate file) is read from its command line into the existing `JobInput`, so `show`, the summary and the flags use their existing code. The command comes from the log (xtb `program call :`, CREST `Command line input:`). | planner, 2026-10-03 |
| D8 | A run with no log: RUNNING when its process is alive, QUEUED when queued, NOT_RUN when none of the program's files exist, otherwise RUNNING or QUIET by its newest program file's age when liveness is unknown, and STOPPED when no process runs it. Every such job carries the new flag `no_log`. | planner, 2026-10-03 |
| D9 | The JSON contract changes deliberately. `REPORT_SCHEMA` becomes 2, and the report gains `program` (`"orca"`, `"xtb"`, `"crest"`) and `conformers` (CREST's final unique conformer count, else `null`). The flag codes gain `no_log`. | user (agreed the schema bump), 2026-10-03 |
| D10 | A finished CREST ensemble is a path of kind `"ensemble"`. Points are numbered from 1 in `crest_conformers.xyz` order, each with its comment-line energy and its dE from the lowest conformer in kJ/mol. `energies`, `geom --point N` and the TUI chart read it the way they read an IRC or an NEB. No Boltzmann populations: CREST weights rotamer degeneracy, and a second number that disagrees with CREST's would mislead. | planner, 2026-10-03 |
| D11 | `check`, `run`, `stop`, `input`, `errors` and `edit --draft` refuse a non-ORCA job with exit 2. `edit` without `--draft`, `geom`, `measure`, `energies`, `freqs`, `show`, `ls`, `tail`, `wait`, `snapshot`, `focus` and `view` work on every program. | planner, 2026-10-03 |
| D12 | Remote roots (`HOST:PATH`) are not extended: the mirror copies only ORCA files, so remote xtb and CREST runs stay unseen in this plan. README says so. | planner, 2026-10-03 |

## Facts (verified 2026-10-03)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12), console script `.venv/bin/orcamon`. Global options go before the command: `orcamon --root DIR --liveness mtime --no-cache ls`. `EH_TO_KJ_PER_MOL = 2625.4996394799` (`core/units.py`).

**The parsed state (`core/parser.py`).** `@dataclass class JobState` with `path: Path`, `stem: str = "job"`, `has_out`, `offset`, `inode`, `mtime`, then content fields. `_IDENTITY_FIELDS = frozenset({"path", "stem", "has_out", "offset", "inode", "mtime"})`. `reset_for_restart()` builds `JobState(path=self.path, stem=self.stem)` and copies every non-identity field from it. `feed_line(line)` appends to `tail`, counts `lines_seen` and calls `_process(line)`. `feed_text(text)` is an ORCA-specific fast path over complete lines (it ends with `\n`). `_in_block()` says whether a block is open; `cache.save` refuses to save inside one. `current_point()` opens or returns the `GeometryPoint` for `(scan_step, cycle)`. `update_job(state)` stats `state.path / f"{state.stem}.out"`, resets on a shrink or a new inode, and calls `read_appended`. `read_appended` feeds only complete lines, so a line still being written is not seen. `new_state(job_dir, stem="job")` returns `JobState(path=job_dir, stem=stem)`.

**The cache (`core/cache.py`).** `CACHE_KEY = _parser_key()`, the sha1 of `parser.py`'s source. `restore(state)` and `save(state)` key the entry on `state.path / f"{state.stem}.out"`. `restore` refuses an entry with `not isinstance(cached, JobState)`, then `state.__dict__.update(cached.__dict__)`.

**The job (`core/job.py`).** `Job(job_dir, stem, root, label=None)` holds `state = new_state(job_dir, stem)`. `out_path` is `state.path / f"{stem}.out"` and `inp_path` is `state.path / f"{stem}.inp"`. `refresh(liveness, now, quiet_after)` calls `_read_input()`, `update_job(state)`, `compute_status`, sets `wall_time_s`, `flags = attention(state, input, status, now)` and `_update_file_geometry()`. `_update_file_geometry` runs only while no point has atoms. Its candidates are `state.result_geometry_file` (source = the file name), then `input.coords_file` (source `f"input geometry, {name}"`), then inline input atoms. `Job` is built at `cli/commands.py::_load_ref` (≈line 176), `tui/app.py` ≈lines 2087 and 2425, `validate.py` ≈line 28, and `core/draft.py` ≈line 192 (ORCA only, unchanged). `job.inp_path` serves as the job's file handle at `tui/app.py` ≈2228 (focus) and ≈2741 (view), and at `cli/commands.py` ≈1207 (focus). `job.out_path` is used by `cmd_errors` ≈1522, `cmd_tail` ≈1569, `cmd_run` ≈973 and `inputcheck.py` ≈146.

**Discovery and resolution.** `discovery.discover(root, exclude)` walks with `os.walk`, skips hidden directories and excluded globs, and collects ORCA stems per directory (`.inp` files passing `looks_like_orca_input`, not `is_generated_input`). The label is the directory relative to the root (`.` for the root), plus `/stem` when the directory holds more than one job. `stems_in(dir)` is the ORCA stems of one directory; `label_for(root, dir, stem)` relabels by `len(stems_in(dir))`. `@dataclass(frozen=True) class JobRef: path, stem, label`. `resolve._from_path(path, root)` accepts a `.inp`/`.out` file or a directory: one ORCA stem resolves, several are refused with `f"{path} holds {n} jobs; name the file instead:\n"` plus the candidates, and none falls back to `*.out` stems. `liveness.SlurmProbe._job_dirs_under` and `remote.py` call `discover`.

**Liveness (`core/liveness.py`).** `_proc_entries()` keeps processes whose `/proc/<pid>/comm` passes `is_orca_process(name)` (`name == "orca" or name.startswith("orca_")`), as `(name, cwd, started, args)`. `cwds_from(entries)` maps a cwd to a start time and `stems_from(entries)` maps a cwd to the `.inp` stems an `orca` driver names. `@dataclass class Liveness: alive: bool | None, source, since=None, queued=False, sched_id=None, note=None, stems=None`. `ProcessProbe.snapshot` returns `Liveness(True, "process", since=t, stems=stems.get(cwd))` per cwd. `SlurmProbe._processes()` returns `(running_orca_cwds(), running_orca_stems())`, and `remote.py` overrides it (≈line 283) to return `cwds_from(entries), stems_from(entries)` and unpacks it at ≈line 309. `_looks_finished(job_dir)` checks the last 4096 bytes of every `*.out` for `b"ORCA TERMINATED NORMALLY"`. `lookup(snapshot, probe, job_dir, stem=None)` answers `Liveness(False, entry.source)` when `entry.stems` names other stems. `lookup` is called at `cli/commands.py` ≈180 and ≈1653, `tui/app.py` ≈2400, and `validate.py` ≈29.

**Status (`core/status.py`).** `compute_status(state, liveness, now, quiet_after)` gives NOT_RUN/QUEUED/RUNNING without an output, then FAILED on `crashed_marker`, FINISHED on `normal_completion`, then RUNNING/STALLED if alive, QUEUED, QUIET or RUNNING by output age if alive is None, else STOPPED. `FLAG_CODES` is a tuple ending `"minimum_imaginary", "qm2_errors"`. `attention()` writes the failed flag as `f"ORCA error: {first}"`. `OPT_RUN_TYPES` includes `"opt"`, and `minimum_imaginary` fires on a final frequency block with an imaginary mode when the run types include an opt and no TS type.

**The report (`core/report.py`).** `REPORT_SCHEMA = 1`. `@dataclass class JobReport` fields end with `qm2_errors: int`, `crash_lines`, `attention`, then the private `_input_read`, `_liveness_note`, `_converged_reason`, `_path_summary`, `_path_progress` (all with defaults). `to_dict()` drops `_` keys. Tests build `JobReport(...)` by keyword without the private fields (`test_the_summary_rows`, `test_a_scan_summary_names_the_step_not_the_cycle`), so new public fields need defaults. `report_lines` writes the `run` line as `" ".join(run_types) or "SP"` (bold) plus `f"  {method}"`, or `f"no {stem}.inp read"` (dim). `summary_lines` writes `row("run", [(_run_text(run_types), None)])` or the same "no … read". `_run_text` joins run types with ` + ` and puts `_RUN_STRICTNESS` (`looseopt`, `normalopt`, `tightopt`, `verytightopt`) after ` · `. `_level_parts` splits the method into multilayer, solvent (`_SOLVENT_RE`, which matches `alpb`, `gbsa`, `cosmo` with an optional `(...)`) and the rest. `test_report_keys_are_stable` (`tests/test_monitor.py` ≈2257) pins the key set and `REPORT_SCHEMA == 1`.

**Paths (`core/paths.py`).** `PathPoint(kind, index, label, energy, de_kj_mol, atoms, monitors={}, energy_label=None, source="")`, `PathView(kind, points, focus)`. `reaction_path(job)` returns the IRC view, else `_neb_reaction_path(job)`, caching `(signature, view)` on `job.path_view`. `_frames(path)` is `read_xyz_frames` memoised by file stamp and returns `[(comment, atoms), ...]`. `path_summary(state)` returns `(show line, progress)` or None, from parsed state only. `cli/commands.py`: `_energies_path` prints `"dE from the TS" if view.kind == "irc" else "dE from image 0"` (≈line 434). `_path_point` raises `"--point needs an IRC or NEB job; this job has no reaction path"` (≈line 550). The `--point` help, `"a point on an IRC or NEB path: the signed IRC point (0 is the TS, negative is backward) or the NEB image"`, is repeated at six places in `cli/__init__.py` (≈lines 127, 142, 175, 190, 233, 260), and README pastes it in six `--help` blocks (≈lines 688, 723, 774, 832, 974, 1021). `tui/app.py::ConvergencePlot` branches on `mode in ("irc", "neb")` at ≈lines 258, 306, 335, 352, 367, 388, and `show_job` sets the title and x label per mode.

**xtb log formats (xtb 6.7.1, measured).** The banner holds the line `     |                           x T B                           |` and `   * xtb version 6.7.1 ...`. The log never contains ORCA's `* O   R   C   A *`. With `--namespace NS`, xtb writes `NS.xtbopt.xyz`, `.NS.xtboptok`, `NS.xtbopt.log` and `NS.gfnff_topo`, yet its log still says `optimized geometry written to: xtbopt.xyz`. A run that fails while reading its geometry prints no `program call` line. `.xtboptok` is written even when the optimization FAILED TO CONVERGE (D6). `abnormal termination of xtb` contains `normal termination of xtb` as a substring, so the success regex is anchored. A `--hess` run writes `g98.out`, which is not a log. These regexes match the fixtures and the real outputs:

| what | regex (Python, applied to one line) | sets |
|---|---|---|
| command | `^\s*program call\s*:\s*(.+?)\s*$` | `command_line`; `namespace` = the token after `--namespace` |
| coordinate file | `^\s*coordinate file\s*:\s*(\S+)\s*$` | `coordinate_file` |
| threads | `^\s*omp threads\s*:\s*(\d+)\s*$` | `omp_threads` |
| charge | `^\s*:\s*net charge\s+(-?\d+)\s*:\s*$` | `log_charge` |
| unpaired | `^\s*:\s*unpaired electrons\s+(\d+)\s*:\s*$` | `log_uhf` |
| max cycles | `^\s*:\s*max\. optcycles\s+(\d+)\s*:\s*$` | `max_cycles` |
| cycle | `^\.+\s+CYCLE\s+(\d+)\s+\.+\s*$` | `cycle` |
| cycle energy | `^\s*\*\s+total energy\s*:\s*(-?\d+\.\d+)\s+Eh\b` | `current_point().energy` (only while `cycle > 0`) |
| converged | `GEOMETRY OPTIMIZATION CONVERGED AFTER\s+\d+\s+ITERATIONS` (search) | `opt_converged = True` |
| not converged | `FAILED TO CONVERGE GEOMETRY OPTIMIZATION` (search) | `opt_maxiter_reached = True` |
| result file | `^optimized geometry written to:\s*(\S+)\s*$` | `result_geometry_file` = `f"{namespace}.{name}"` with a namespace, else `name` |
| frequency header | `^\s*projected vibrational frequencies` | opens the frequency block |
| frequency row | `^eigval\s*:\s*(.*)$` | the block's values (floats, split on whitespace) |
| total energy | `^\s*\|\s*TOTAL ENERGY\s+(-?\d+\.\d+)\s+Eh\s*\|` | `final_energy` (label None); also `current_point().energy` when `cycle == 0` |
| timing header | `^\s*total:\s*$` | arms the next wall-time line |
| wall time | `^\s*\*\s+wall-time:\s+(\d+)\s+d,\s+(\d+)\s+h,\s+(\d+)\s+min,\s+(\d+(?:\.\d+)?)\s+sec` | `wall_time_s` = d·86400 + h·3600 + min·60 + sec, from the FIRST wall-time line after `total:`, once |
| success | `^\s*normal termination of xtb\s*$` | `normal_completion = True` |
| failure | `^\s*abnormal termination of xtb\s*$` | `crashed_marker = True`, the stripped line appended to `crash_lines` |
| error | `^\[ERROR\]` | `crashed_marker = True`, the stripped line appended; the `^-\d+-\s` lines right after it are appended too, until another line |

The frequency block closes at the first line that is not an `eigval` row once at least one row was read. It sets `frequencies` (every value in order), `imaginary_freqs = [v for v in values if v < 0]` (`-0.00` reads as `-0.0`, which is not `< 0`), `freqs_final = True` and `freq_cycle = None`. A later block replaces it.

**CREST log formats (CREST 3.0.2, measured).** The banner holds `Conformer-Rotamer Ensemble Sampling Tool`. Progress bars (`|>0.1% |>7.6%`) are written without a newline, so they are never fed (see `read_appended`). A killed run leaves `crest_conformers.xyz` from an earlier stage (D6). CREST spells its signal message `recieved SIGTERM, trying to terminate CREST...`. Every conformer frame's comment line is the bare total energy in Eh (`       -12.51234000`). These regexes match the fixtures and the real logs:

| what | regex | sets |
|---|---|---|
| command header | `^\s*Command line input:\s*$` | the next non-blank line, if it matches `^\s*\$\s+(.+?)\s*$`, is `command_line` |
| charge | `^\s*:\s+Molecular charge\s*:\s*(-?\d+)\s*$` | `log_charge` |
| MTD count | `\(\s*(\d+)\s+MTDs\)` (search) | `mtd_total` |
| iteration | `^\s*Meta-Dynamics Iteration\s+(\d+)\s*$` | `iteration`, `stage = f"MTD iteration {n}"`, `mtd_done = 0` |
| MTD done | `^\*MTD\s+\d+\s+completed successfully` | `mtd_done += 1` |
| stages (substring of the stripped line) | `Initial Geometry Optimization`, `Multilevel Ensemble Optimization`, `Final Geometry Optimization`, `Final Ensemble Information` | `stage` = `"initial optimization"`, `"ensemble optimization"`, `"final optimization"`, `"final ensemble"` |
| lowest energy | `^\s*(?:CREGEN>\s*)?E lowest\s*:\s*(-?\d+\.\d+)\s*$` | `final_energy`, `final_energy_label = "lowest conformer"` (the last one wins) |
| conformers | `number of unique conformers for further calc\s+(\d+)` (search) | `conformer_count` |
| runtime | `CREST runtime \(total\)\s+(\d+)\s+d,\s+(\d+)\s+h,\s+(\d+)\s+min,\s+(\d+(?:\.\d+)?)\s+sec` (search) | `wall_time_s` |
| success | `^\s*CREST terminated normally\.\s*$` | `normal_completion = True`, `result_geometry_file = "crest_best.xyz"` |
| interrupt | `rec(?:ie|ei)ved SIG(?:INT|TERM|QUIT)\b` (search) | `interrupted = True` |
| failure | `CREST terminated (?:abnormally|due to|with)|Program received signal|Safety termination of CREST|Error termination` (search) | only while `interrupted` is False: `crashed_marker = True`, the stripped line appended to `crash_lines` |

The interrupt test runs before the failure test on the same line. A failure printed before an interrupt (the SIGSEGV case) is a failure; `CREST terminated abnormally.` printed after `recieved SIGINT` is not, and that run is STOPPED.

**Fixed-name files** (written by the programs, never logs):
- `XTB_FILES = {"xtbopt.xyz", "xtbopt.log", ".xtboptok", "xtbrestart", "xtbout.json", "xtbtopo.mol", "xtbhess.xyz", "xtbscan.log", "xtbmdok", "xtb.trj", "xtbsiman.log"}`. With namespace NS they are `f"{NS}.{name}"`, except `.xtboptok`, which becomes `f".{NS}.xtboptok"`.
- `CREST_FILES = {"crest_input_copy.xyz", "crestopt.log", "crest_best.xyz", "crest_conformers.xyz", "crest.energies", "crest_rotamers.xyz", "crest_ensemble.xyz", "crest.restart", "crest_dynamics.trj"}`.
- `PROGRAM_LOGS = {"xtbopt.log", "crestopt.log", "ensemble_energies.log", "g98.out", "xtbscan.log", "xtbsiman.log"}`. A name equal to one of these, or ending with `"." + ` one of them, is never a candidate log.
- CREST scratch subdirectories (not entered inside a CREST run's directory): the globs `MDFILES`, `calculation.level.*`, `TMPCONF*`, `METADYN*`, `NORMMD*`, `OPTIM`, `MRMSD`, `PROP`.

**Measured on a real tree (for scale only; the agents never read it).** 406 directories hold 223 candidate log files once `*.property.txt` and ORCA `<stem>.out` files are excluded. Reading the first 64 KB of each took 0.03 s and found exactly the 6 CREST logs and 1 xtb log.

**Hand-derived values** (from the fixtures below):
- `XTB_OPT_LOG`: `command_line == "/opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water --chrg -1 --uhf 1 --json"`, `namespace is None`, `coordinate_file == "mol.xyz"`, `omp_threads == 4`, `log_charge == -1`, `log_uhf == 1`, `max_cycles == 200`, `cycle == 3`, point energies `[-5.07, -5.08, -5.085]` at cycles `[1, 2, 3]`, `opt_converged is True`, `opt_maxiter_reached is False`, `result_geometry_file == "xtbopt.xyz"`, `frequencies == [-0.0, -0.0, 0.0, 0.0, 0.0, 0.0, -183.34, 210.44, 1600.0]`, `imaginary_freqs == [-183.34]`, `freqs_final is True`, `final_energy == -5.085021281017`, `wall_time_s == 62.5`, `normal_completion is True`, `crashed_marker is False`. Its report's `delta_kj_mol` is `(-5.085 - -5.07) × 2625.4996394799 = -39.3825` (to 1e-3).
- `XTB_FAIL_LOG`: `namespace == "fast"`, `opt_maxiter_reached is True`, `opt_converged is False`, `result_geometry_file == "fast.xtbopt.xyz"`, `max_cycles == 2`, `omp_threads == 1`, `log_charge is None`.
- `XTB_ERROR_LOG`: `crashed_marker is True`, `normal_completion is False`, `command_line is None`, `crash_lines == ["[ERROR] Program stopped due to fatal error", "-2- reading geometry input 'bad.xyz' failed", "-1- Error: Cannot map symbol to atomic number", "abnormal termination of xtb"]`.
- `CREST_DONE_LOG`: `command_line == "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci"`, `log_charge == 1`, `final_energy == -12.51234`, `final_energy_label == "lowest conformer"`, `conformer_count == 3`, `wall_time_s == 3723.5`, `normal_completion is True`, `crashed_marker is False`, `stage == "final ensemble"`, `iteration == 1`, `mtd_total == 6`, `mtd_done == 2`, `result_geometry_file == "crest_best.xyz"`.
- `CREST_KILLED_LOG`: `normal_completion is False`, `crashed_marker is False`, `stage == "MTD iteration 2"`, `iteration == 2`, `mtd_done == 1`, `mtd_total == 6`, progress text `"MTD iteration 2 · 1/6 MTDs"`, `result_geometry_file is None`.
- `CREST_SEGV_LOG`: `crashed_marker is True`, `crash_lines == ["Program received signal SIGSEGV: Segmentation fault - invalid memory reference."]`, `interrupted is True`.
- `CREST_INTERRUPTED_LOG`: `crashed_marker is False`, `interrupted is True`, `normal_completion is False`.
- `CREST_CONFORMERS_XYZ` as an ensemble: energies `[-12.51234, -12.51, -12.505]`, dE from the lowest `[0.0, 6.1437, 19.2712]` kJ/mol (to 1e-3; `0.00234 × 2625.4996394799 = 6.14367`, `0.00734 × 2625.4996394799 = 19.27117`). Conformer 2's first atom is `["O", 0.0, 0.0, 0.1]`.

### Fixtures (verbatim; XC3 adds them to `tests/test_monitor.py` as module-level constants)

Each is a Python triple-quoted string exactly as below. Each starts at the character after the opening `'''` and keeps every space.

```python
XTB_BANNER = '''      -----------------------------------------------------------
     |                   =====================                   |
     |                           x T B                           |
     |                   =====================                   |
     |                         S. Grimme                         |
      -----------------------------------------------------------

   * xtb version 6.7.1 (edcfbbe) compiled by 'builder@host' on 2024-07-22

 * started run on 2026/10/03 at 12:00:00.000
'''

XTB_OPT_LOG = XTB_BANNER + '''
           -------------------------------------------------
          |                Calculation Setup                |
           -------------------------------------------------

          program call               : /opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water --chrg -1 --uhf 1 --json
          coordinate file            : mol.xyz
          omp threads                :                     4

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :  Hamiltonian                  GFN2-xTB          :
          :  net charge                         -1          :
          :  unpaired electrons                  1          :
          ...................................................

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :   optimization level            vtight          :
          :   max. optcycles                   200          :
          ...................................................

........................................................................
.............................. CYCLE    1 ..............................
........................................................................
 * total energy  :    -5.0700000 Eh     change        0.0000000E+00 Eh
   gradient norm :     0.0228180 Eh/α   predicted     0.0000000E+00 (-100.00%)

........................................................................
.............................. CYCLE    2 ..............................
........................................................................
 * total energy  :    -5.0800000 Eh     change       -0.1000000E-01 Eh
   gradient norm :     0.0050000 Eh/α   predicted    -0.9000000E-02 ( -10.00%)

........................................................................
.............................. CYCLE    3 ..............................
........................................................................
 * total energy  :    -5.0850000 Eh     change       -0.5000000E-02 Eh
   gradient norm :     0.0003000 Eh/α   predicted    -0.4000000E-02 ( -20.00%)

   *** GEOMETRY OPTIMIZATION CONVERGED AFTER 3 ITERATIONS ***

optimized geometry written to: xtbopt.xyz

 projected vibrational frequencies (cm⁻¹)
eigval :       -0.00    -0.00     0.00     0.00     0.00     0.00
eigval :     -183.34   210.44  1600.00

           -------------------------------------------------
          | TOTAL ENERGY               -5.085021281017 Eh   |
          | TOTAL FREE ENERGY          -5.070000000000 Eh   |
          | GRADIENT NORM               0.000300000000 Eh/α |
           -------------------------------------------------

------------------------------------------------------------------------
 * finished run on 2026/10/03 at 12:01:02.500
------------------------------------------------------------------------
 total:
 * wall-time:     0 d,  0 h,  1 min,  2.500 sec
 *  cpu-time:     0 d,  0 h,  4 min,  0.036 sec
 * ratio c/w:     3.841 speedup
 SCF:
 * wall-time:     0 d,  0 h,  0 min, 30.000 sec
 *  cpu-time:     0 d,  0 h,  2 min,  0.000 sec

normal termination of xtb
'''

XTB_FAIL_LOG = XTB_BANNER + '''
          program call               : xtb mol.xyz --opt --gfnff --namespace fast --cycles 2
          coordinate file            : mol.xyz
          omp threads                :                     1

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :   optimization level            normal          :
          :   max. optcycles                     2          :
          ...................................................

........................................................................
.............................. CYCLE    1 ..............................
........................................................................
 * total energy  :    -1.2100000 Eh     change        0.0000000E+00 Eh

........................................................................
.............................. CYCLE    2 ..............................
........................................................................
 * total energy  :    -1.2120000 Eh     change       -0.2000000E-02 Eh

   *** FAILED TO CONVERGE GEOMETRY OPTIMIZATION IN 2 ITERATIONS ***

optimized geometry written to: xtbopt.xyz

           -------------------------------------------------
          | TOTAL ENERGY               -1.212000000000 Eh   |
           -------------------------------------------------

 total:
 * wall-time:     0 d,  0 h,  0 min,  0.038 sec

normal termination of xtb
'''

XTB_ERROR_LOG = XTB_BANNER + '''########################################################################
[ERROR] Program stopped due to fatal error
-2- reading geometry input 'bad.xyz' failed
-1- Error: Cannot map symbol to atomic number
########################################################################
abnormal termination of xtb
'''

CREST_HEAD = '''       ╔════════════════════════════════════════════════╗
       ║                                                ║
       ║    Conformer-Rotamer Ensemble Sampling Tool    ║
       ║            based on the xTB methods            ║
       ║                                                ║
       ╚════════════════════════════════════════════════╝
        Version 3.0.2, Tue, 16 June 10:18:10, 06/16/2026

 Command line input:
 $ crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci

 ----------------
 Calculation info
 ----------------
> User-defined calculation level:
 : GFN2-xTB calculation via tblite lib
 :   Molecular charge    : 1
 :   Solvation model     : alpb
 :   Solvent             : water

 -----------------------------
 Initial Geometry Optimization
 -----------------------------
 Geometry successfully optimized.

 Σ(t(MTD)) / ps :    60.0 (6 MTDs)

 ------------------------------
 Meta-Dynamics Iteration 1
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
  |   MD simulation time   :    10.0 ps       |
*MTD   1 completed successfully ...        1 min,  2.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
*MTD   2 completed successfully ...        1 min,  3.000 sec
'''

CREST_DONE_LOG = CREST_HEAD + '''
 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
CREGEN> E lowest :   -12.50000

   ================================================
   |           Final Geometry Optimization        |
   ================================================
CREGEN> E lowest :   -12.51000

 --------------------------
 Final Ensemble Information
 --------------------------
E lowest                              :   -12.51234
 number of unique conformers for further calc            3
 list of relative energies saved as "crest.energies"

 -----------------
 Wall Time Summary
 -----------------
 CREST runtime (total)               0 d,  1 h,  2 min,  3.500 sec

 CREST terminated normally.
'''

CREST_KILLED_LOG = CREST_HEAD + '''
 ------------------------------
 Meta-Dynamics Iteration 2
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        1 min,  1.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
'''

CREST_SEGV_LOG = CREST_HEAD + '''
 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
Program received signal SIGSEGV: Segmentation fault - invalid memory reference.

Backtrace for this error:
 recieved SIGTERM, trying to terminate CREST...
'''

CREST_INTERRUPTED_LOG = CREST_HEAD + ''' recieved SIGINT, trying to terminate CREST...
 CREST terminated abnormally.
'''

CREST_CONFORMERS_XYZ = '''3
       -12.51234000
O     0.000000     0.000000     0.000000
H     0.957000     0.000000     0.000000
H    -0.240000     0.927000     0.000000
3
       -12.51000000
O     0.000000     0.000000     0.100000
H     0.957000     0.000000     0.100000
H    -0.240000     0.927000     0.100000
3
       -12.50500000
O     0.000000     0.000000     0.200000
H     0.957000     0.000000     0.200000
H    -0.240000     0.927000     0.200000
'''

WATER_XYZ = '''3
water
O     0.000000     0.000000     0.000000
H     0.957000     0.000000     0.000000
H    -0.240000     0.927000     0.000000
'''
```

## Conventions

- Messages are the exact strings this plan gives.
- Program display names (used in every message and row): `PROGRAM_NAMES = {"orca": "ORCA", "xtb": "xtb", "crest": "CREST"}`, defined once in `core/status.py` and imported where needed.
- New modules follow the core's style: a module docstring that says what the module reads and why; standard library only; `from __future__ import annotations`; regexes as module-level compiled constants named `_..._RE`; comments that say why and name the decision (`(D6)`).
- Feeding a fixture in a test: `state.feed_text(TEXT)` for the fast path; for the line path, `for line in TEXT.split("\n")[:-1]: state.feed_line(line)` (the fixtures end with `\n`).
- A temporary tree in a test: `tempfile.TemporaryDirectory()`, files written with `Path.write_text`, and mtimes set with `os.utime(path, (t, t))` where an order matters.
- CLI tests use `_orcamon([...])`/`_json([...])` from `tests/test_orcamon.py` with `["--root", str(root), "--liveness", "mtime", "--no-cache", ...]`, and set `os.environ["XDG_CACHE_HOME"]` to a temporary directory for the test's duration (restore it after), as `_Tree` does.

---

# Phase 1 — the state knows its program and its log

### XC1 — `program` and `log_name` on the parsed state (D3)

**Why:** every path to a job's output is `f"{stem}.out"` today (`parser.update_job`, `cache.restore`/`save`), and an xtb or CREST log is named however it was launched.
**Depends on:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/core/cache.py`, `tests/test_monitor.py`.

**Do:**
1. `JobState`: add, right after `stem`, `program: str = "orca"` and `log_name: str | None = None`. Add both names to `_IDENTITY_FIELDS`.
2. Add `JobState.log_path(self) -> Path | None`: `self.path / f"{self.stem}.out"` when `self.program == "orca"`, else `self.path / self.log_name` when `log_name` is not None, else `None`. Docstring: an ORCA log is `<stem>.out`; another program's log is whatever file its banner was found in (D2), and None means no log was found.
3. `reset_for_restart`: build the fresh instance with `type(self)(path=self.path, stem=self.stem)`, so a subclass resets to its own defaults.
4. `update_job`: use `out_path = state.log_path()`; when it is None, set `state.has_out = False` and return.
5. `new_state(job_dir, stem="job", program="orca", log_name=None) -> JobState`: for `"orca"`, `JobState(path=job_dir, stem=stem)`; any other program raises `ValueError(f"unknown program {program!r}")` (XC3 and XC4 add theirs). Set `state.log_name = log_name` before returning.
6. `cache.py`: `_PARSER_SOURCES = ("parser.py",)`. `_parser_key()` hashes the bytes of each file in that tuple, in order, from `Path(parser.__file__).parent` (a missing file contributes `b""`). `restore` and `save` key on `state.log_path()` and return False when it is None. `restore` refuses an entry unless `type(cached) is type(state)`.
7. Test `test_the_log_is_named_by_the_state` in `tests/test_monitor.py`, appended to the run list, with the checks below.

**Acceptance:**
- `test_the_log_is_named_by_the_state` passes these checks, one `check` each:
  1. `JobState(path=P, stem="job").log_path() == P / "job.out"`.
  2. `JobState(path=P, stem="run", program="xtb", log_name="run.log").log_path() == P / "run.log"`.
  3. `JobState(path=P, stem="x", program="xtb").log_path() is None`.
  4. With `P` a temporary directory holding `x.out` (any text), `update_job` on state 3 leaves `has_out is False` and `offset == 0`.
  5. A `JobState(path=P, stem="a", program="xtb", log_name="a.log")` with `cycle = 5`, after `reset_for_restart()`, has `program == "xtb"`, `log_name == "a.log"` and `cycle == 0`.
  6. `type(new_state(P, "job")) is JobState` and `new_state(P, "job").program == "orca"`, and `new_state(P, "x", "nwchem")` raises `ValueError`.
- `git diff` shows no change to any ORCA regex or to `feed_text`.
- `tests/test_monitor.py`: 322 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

### XC2 — `JobRef` and `Job` carry the program and the log (D3)

**Why:** a job is built from a `JobRef` in four places, and three places use `inp_path` as the job's file handle; a non-ORCA job has neither a `.inp` nor necessarily a `.out`.
**Depends on:** XC1.
**Files:** `src/orcamon/core/discovery.py`, `src/orcamon/core/job.py`, `src/orcamon/core/inputcheck.py`, `src/orcamon/cli/commands.py`, `src/orcamon/tui/app.py`, `src/orcamon/validate.py`, `tests/test_orcamon.py`.

**Do:**
1. `JobRef`: add `program: str = "orca"` and `log: str | None = None` after `label`. Comment: `log` is the log's file name in `path`, and None for ORCA (whose log is `<stem>.out`) or when none was found.
2. `Job.__init__(self, job_dir, stem, root, label=None, program="orca", log=None)`: `self.state = new_state(job_dir, stem, program, log)`. Add `@classmethod from_ref(cls, ref, root)` returning `cls(ref.path, ref.stem, root, label=ref.label, program=ref.program, log=ref.log)`. Add `set_log(self, log: str | None) -> None`, which, when `log != self.state.log_name`, sets `state.log_name = log`, calls `state.reset_for_restart()` and sets `state.offset = 0`, `state.inode = None`, `state.has_out = False` and `self.parsed = False`.
3. `Job.out_path` returns `self.state.log_path()` (`Path | None`). Add the property `file -> Path`: `inp_path` for ORCA, else `out_path` when not None, else `state.path`. `pending_bytes` returns 0 when `out_path` is None. `_read_input` runs only for ORCA; for other programs it leaves `self.input` alone (XC8 fills it).
4. Build jobs with `Job.from_ref(ref, root)` at `cli/commands.py::_load_ref`, both places in `tui/app.py` (`_rediscover` and where `self.jobs` is first built) and `validate.py`.
5. Replace `job.inp_path` as a handle with `job.file` at `tui/app.py` (the focus lookup ≈2228, which compares `j.file.resolve() == path`, and the view document ≈2741) and `cli/commands.py::cmd_focus` (≈1207).
6. `cmd_errors` and `cmd_tail`: when `job.out_path is None`, `raise UsageError(f"no log found for {job.label}")` before the existing `exists()` check. `inputcheck.py` ≈146: `if job.out_path is not None and job.out_path.exists():`.
7. Test `test_a_job_knows_its_program_and_log` in `tests/test_orcamon.py`, appended to the run list.

**Acceptance:**
- `test_a_job_knows_its_program_and_log` passes these checks:
  1. For a temporary dir `P` with `job.inp` (`"! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n"`), `Job.from_ref(JobRef(P, "job", "x"), P)` has `state.program == "orca"`, `file == P / "job.inp"` and `out_path == P / "job.out"`.
  2. A `JobState(path=P, stem="x", program="xtb")` (no log): `cache.save(state) is False` and `cache.restore(state) is False`.
  3. `Job(P, "job", P).set_log("job.out")` on an ORCA job whose `log_name` is None changes `state.log_name` to `"job.out"` and leaves `parsed is False`.
- `grep -n "Job(ref.path" src/` finds nothing.
- `tests/test_monitor.py`: 322; `tests/test_orcamon.py`: 419 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — the two log parsers

### XC3 — the xtb log parser (D3, D6)

**Why:** an xtb log's markers are its own (§ Facts, "xtb log formats"), and the ORCA fast path's prefilters would skip every one of them.
**Depends on:** XC1.
**Files:** `src/orcamon/core/xtblog.py` (new), `src/orcamon/core/parser.py`, `src/orcamon/core/cache.py`, `tests/test_monitor.py`.

**Do:**
1. Add § Facts' fixtures (all eleven constants, verbatim) to `tests/test_monitor.py` as module-level constants after the imports.
2. `core/xtblog.py`: `@dataclass class XtbState(JobState)` with `program: str = "xtb"`, `command_line: str | None = None`, `coordinate_file: str | None = None`, `namespace: str | None = None`, `omp_threads: int | None = None`, `log_charge: int | None = None`, `log_uhf: int | None = None`, and private `_in_freqs: bool = False`, `_freq_values: list = field(default_factory=list)`, `_in_error: bool = False`, `_after_total: bool = False`.
3. `XtbState.feed_text(text)`: `for line in text.split("\n")[:-1]: self.feed_line(line)`. xtb logs are small, so no fast path is needed. `_in_block()` returns `self._in_freqs`.
4. `XtbState._process(line)`: apply § Facts' xtb table in that row order, after first handling an open error block (a `^-\d+-\s` line while `_in_error` is appended to `crash_lines` and nothing else is done with it; any other line closes `_in_error` and is then processed). Split the namespace from `command_line` with `shlex.split`, falling back to `str.split` on `ValueError`. The namespace is the token after `--namespace`, if any. The frequency block and the wall time behave as § Facts says.
5. `parser.new_state`: for `"xtb"`, import `XtbState` inside the function (to avoid a circular import) and return `XtbState(path=job_dir, stem=stem)` with `log_name` set. `cache._PARSER_SOURCES = ("parser.py", "xtblog.py")`.
6. Test `test_an_xtb_log_is_read` in `tests/test_monitor.py`, appended to the run list.

**Acceptance:**
- `test_an_xtb_log_is_read` passes these checks (`P = Path("/nonexistent")`, a fresh `XtbState(path=P, stem="xtb")` per fixture fed with `feed_text`), with the values from § Facts' hand-derived list:
  1. `XTB_OPT_LOG`: `command_line`, `coordinate_file`, `omp_threads`, `log_charge`, `log_uhf`, `namespace`.
  2. `XTB_OPT_LOG`: `cycle == 3`, `max_cycles == 200`, `[p.cycle for p in points] == [1, 2, 3]`, `[p.energy for p in points] == [-5.07, -5.08, -5.085]`.
  3. `XTB_OPT_LOG`: `opt_converged is True`, `opt_maxiter_reached is False`, `result_geometry_file == "xtbopt.xyz"`.
  4. `XTB_OPT_LOG`: `frequencies`, `imaginary_freqs == [-183.34]`, `freqs_final is True`, `freq_cycle is None`.
  5. `XTB_OPT_LOG`: `final_energy == -5.085021281017`, `wall_time_s == 62.5`, `normal_completion is True`, `crashed_marker is False`.
  6. Feeding `XTB_OPT_LOG` line by line gives the same `_state_fields(...)` as `feed_text` (the existing helper in `tests/test_monitor.py`).
  7. `XTB_FAIL_LOG`: `namespace == "fast"`, `opt_maxiter_reached is True`, `opt_converged is False`, `result_geometry_file == "fast.xtbopt.xyz"`, `max_cycles == 2`.
  8. `XTB_ERROR_LOG`: `crashed_marker is True`, `normal_completion is False`, `command_line is None`, and `list(crash_lines)` equals the four lines in § Facts.
  9. `new_state(P, "xtb", "xtb", "xtb.out")` is an `XtbState` with `program == "xtb"` and `log_path() == P / "xtb.out"`.
  10. `pickle.loads(pickle.dumps(state))` of the `XTB_OPT_LOG` state has the same `_state_fields` and is an `XtbState`.
- `tests/test_monitor.py`: 332; `tests/test_orcamon.py`: 419 `pass` lines; both `0 failure(s)`.

### XC4 — the CREST log parser (D3, D6)

**Why:** a CREST log has its own markers, and its progress is metadynamics iterations and stages, not cycles (§ Facts, "CREST log formats").
**Depends on:** XC3 (the fixtures).
**Files:** `src/orcamon/core/crestlog.py` (new), `src/orcamon/core/parser.py`, `src/orcamon/core/cache.py`, `tests/test_monitor.py`.

**Do:**
1. `core/crestlog.py`: `@dataclass class CrestState(JobState)` with `program: str = "crest"`, `command_line: str | None = None`, `log_charge: int | None = None`, `stage: str | None = None`, `iteration: int | None = None`, `mtd_total: int | None = None`, `mtd_done: int = 0`, `conformer_count: int | None = None`, `interrupted: bool = False`, private `_expect_command: bool = False`.
2. `feed_text` as in XC3. `_in_block()` returns False.
3. `_process(line)`: apply § Facts' CREST table, interrupt before failure on the same line. The command header sets `_expect_command`. The next non-blank line is read as the command if it matches, and either way the flag clears.
4. `def crest_progress(state) -> str | None`: None when `stage` is None. When `stage` starts with `"MTD iteration"`, it is `f"{stage} · {mtd_done}/{mtd_total} MTDs"`, or `f"{stage} · {mtd_done} MTDs done"` when `mtd_total` is None. Otherwise it is `stage`.
5. `parser.new_state`: `"crest"` returns `CrestState` (imported inside the function). `cache._PARSER_SOURCES = ("parser.py", "xtblog.py", "crestlog.py")`.
6. Test `test_a_crest_log_is_read` in `tests/test_monitor.py`, appended to the run list.

**Acceptance:**
- `test_a_crest_log_is_read` passes these checks (fresh `CrestState(path=P, stem="crest")` per fixture), with § Facts' hand-derived values:
  1. `CREST_DONE_LOG`: `command_line`, `log_charge == 1`.
  2. `CREST_DONE_LOG`: `final_energy`, `final_energy_label`, `conformer_count == 3`, `wall_time_s == 3723.5`, `normal_completion is True`, `crashed_marker is False`, `result_geometry_file == "crest_best.xyz"`.
  3. `CREST_DONE_LOG`: `stage == "final ensemble"`, `iteration == 1`, `mtd_total == 6`, `mtd_done == 2`.
  4. `CREST_KILLED_LOG`: `normal_completion is False`, `crashed_marker is False`, `result_geometry_file is None`, `crest_progress(state) == "MTD iteration 2 · 1/6 MTDs"`.
  5. `CREST_SEGV_LOG`: `crashed_marker is True`, `list(crash_lines)` is the one SIGSEGV line, `interrupted is True`.
  6. `CREST_INTERRUPTED_LOG`: `crashed_marker is False`, `interrupted is True`, `normal_completion is False`.
  7. Feeding `CREST_DONE_LOG` line by line gives the same `_state_fields` as `feed_text`.
  8. `new_state(P, "crest", "crest", "crest.out")` is a `CrestState`, and a pickle round trip of the `CREST_DONE_LOG` state keeps its `_state_fields`.
- `tests/test_monitor.py`: 340; `tests/test_orcamon.py`: 419 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — finding runs

### XC5 — which xtb and CREST runs a directory holds (D2, D4, D5)

**Why:** a log's name depends on how the run was launched; its banner and the files the program writes do not.
**Depends on:** XC3, XC4.
**Files:** `src/orcamon/core/discovery.py`, `tests/test_orcamon.py`.

**Do:**
1. In `discovery.py`, add § Facts' `XTB_FILES`, `CREST_FILES` and `PROGRAM_LOGS`, plus `CREST_SCRATCH = ("MDFILES", "calculation.level.*", "TMPCONF*", "METADYN*", "NORMMD*", "OPTIM", "MRMSD", "PROP")`, `LOG_PROBE_BYTES = 64 * 1024`, `LOG_SUFFIXES = (".out", ".log", ".txt", ".stdout", ".stderr")`, `_LOG_NAME_RE = re.compile(r"^(?:slurm-.*|nohup\.out|.*\.[oe]\d+)$")` and `SCRIPT_SUFFIXES = (".sh", ".slurm", ".sbatch", ".job", ".pbs")`.
2. `probe_log(path: Path) -> tuple[str | None, str | None]` returns `(program, namespace)`. It reads the first `LOG_PROBE_BYTES` bytes and returns `(None, None)` if they contain `b"O   R   C   A"`. Otherwise it finds the earliest of `b"x T B"`/`b"xtb version"` (xtb) and `b"Conformer-Rotamer Ensemble Sampling Tool"` (crest); the earlier one wins and none gives `(None, None)`. For xtb, the namespace is the token after `--namespace` on the `program call :` line, when that line is in the head. Memoise in a module dict keyed `(str(path), st_ino, min(st_size, LOG_PROBE_BYTES))`, cleared when it passes 10000 entries. An unreadable file gives `(None, None)`.
3. `other_runs(directory: Path, names: list[str], orca_stems: list[str]) -> list[tuple[str, str, str | None]]` returns `(program, stem, log)` sorted by stem, by these rules:
   - **Candidate logs**: regular, non-empty, not hidden; not in `PROGRAM_LOGS` and not ending `"." + ` a member; not `*.property.txt`; not `f"{s}.out"` for an ORCA stem `s`; and either ending in `LOG_SUFFIXES` or matching `_LOG_NAME_RE`. Each is probed.
   - **CREST**: when there are CREST logs or any `CREST_FILES` name is present, there is one CREST run. Its log is the newest CREST log by `st_mtime`, ties going to the later name, or None. Its stem is `Path(log).stem`, or `"crest"` when there is no log. With ORCA stems present, it needs a log.
   - **xtb from logs**: group xtb logs by namespace; the newest in each group is the run. Its stem is the namespace, else `Path(log).stem`.
   - **xtb from files** (only when the directory has no ORCA stems and no CREST run): a present name `n` in `XTB_FILES` gives namespace None, `f".{NS}.xtboptok"` gives `NS`, and `f"{NS}.{m}"` with `m` in `XTB_FILES` gives `NS`. Each namespace that no log covers is a run with log None and stem NS, or `"xtb"` for None.
   - **Scripts**: when no run of a program was found, a `SCRIPT_SUFFIXES` file of at most 64 KB that has a non-comment line matching `(?:^|[\s;&|(/])(crest|xtb)\s+(\S+)`, whose second group (quotes stripped) is an existing file in the directory not starting with `-`, gives a not-run job `(program, program, None)`, at most one per program.
   - **Stem clash**: a stem equal to an ORCA stem or an earlier run's becomes `f"{stem}.{program}"`.
4. Test `test_a_directory_names_its_runs` in `tests/test_orcamon.py`, appended to the run list.

**Acceptance:**
- `test_a_directory_names_its_runs` passes these checks (fixtures imported from `test_monitor`; each case in its own temporary directory; `names = os.listdir(d)`):
  1. `probe_log` gives `("xtb", None)` for `XTB_OPT_LOG`, `("xtb", "fast")` for `XTB_FAIL_LOG`, `("crest", None)` for `CREST_DONE_LOG`, `(None, None)` for `"                                 * O   R   C   A *\n" + XTB_BANNER`, and `("crest", None)` for `CREST_HEAD + "   * xtb version 6.7.1\n"`.
  2. `crest.out` (`CREST_DONE_LOG`), `crest_conformers.xyz`, `wbo`, `xtbrestart` → `[("crest", "crest", "crest.out")]`.
  3. `slurm-123.out` (`XTB_OPT_LOG`), `xtbopt.xyz`, `.xtboptok` → `[("xtb", "slurm-123", "slurm-123.out")]`.
  4. `.fast.xtboptok`, `fast.xtbopt.xyz`, `xtbopt.xyz` (no log) → `[("xtb", "fast", None), ("xtb", "xtb", None)]`.
  5. `job.inp` (`"! XTB Opt\n* xyz 0 1\nH 0 0 0\n*\n"`), `job.out` (`XTB_OPT_LOG` text, to prove it is not probed), `xtbrestart`, with `orca_stems=["job"]` → `[]`.
  6. `run.sh` (`'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n'`) and `mol.xyz` → `[("crest", "crest", None)]`; the same `run.sh` without `mol.xyz` → `[]`.
  7. `old.out` (`CREST_KILLED_LOG`, mtime now−100 s) and `new.out` (`CREST_DONE_LOG`, mtime now) → `[("crest", "new", "new.out")]`.
  8. `run.log` (`XTB_OPT_LOG`) with `orca_stems=["run"]` → `[("xtb", "run.xtb", "run.log")]`.
  9. An empty `xtb.out` alone → `[]`.
  10. `xtbopt.log` holding `XTB_OPT_LOG` text, alone → `[("xtb", "xtb", None)]` (a program file, never a log).
- `tests/test_monitor.py`: 340; `tests/test_orcamon.py`: 429 `pass` lines; both `0 failure(s)`.

### XC6 — discovery, labels, resolution and the TUI's rediscovery find them (D2, D5)

**Why:** `discover`, `label_for` and `resolve` know only ORCA stems, so a found run would still have no label, and a log path would be refused.
**Depends on:** XC2, XC5.
**Files:** `src/orcamon/core/discovery.py`, `src/orcamon/core/resolve.py`, `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `discover`: per directory, call `other_runs(here, filenames, stems)`. A directory's job count is its ORCA stems plus its runs; the label is `rel` when the count is 1, else `_join(rel, stem)`. Runs become `JobRef(here, stem, label, program, log)`, and exclusion and sorting are unchanged. When a CREST run is in `here`, remove from `dirnames` every name matching a `CREST_SCRATCH` glob (`fnmatch.fnmatchcase`), together with the existing filter.
2. `refs_in(directory: Path, root: Path) -> list[JobRef]`: the refs `discover` would give for that one directory (ORCA stems and other runs, labelled as above), sorted by stem. `label_for(root, job_dir, stem)` counts `refs_in` instead of `stems_in`. `stems_in` stays ORCA-only and unchanged.
3. `resolve._from_path`: a file is resolved as an ORCA `.inp`/`.out` as today when its stem is an ORCA stem of its directory, or its suffix is `.inp`/`.out` and `probe_log(file)[0] is None`. Otherwise it resolves to the ref of `refs_in` whose `log` is the file name. Otherwise it raises `ResolveError(f"{path} is not a job's input or log")`. A directory uses `refs_in`: one ref resolves; several raise `f"{path} holds {n} jobs; name the file instead:\n"` plus candidates, each the `.inp` path for ORCA and otherwise the log path (or the directory when there is none). None falls back to `*.out` ORCA stems as today, then `_NoJobHere` as today.
4. `tui/app.py::_rediscover`: for each ref whose label is already known, find the job and call `job.set_log(ref.log)` when `ref.log != job.state.log_name`, so a run's log found later is read.
5. In `tests/test_orcamon.py`, a helper `_runs_tree(root: Path) -> None` that writes the tree below; XC11 and XC12 reuse it. Test `test_xtb_and_crest_runs_are_jobs`, appended to the run list.

**Acceptance:**
- `test_xtb_and_crest_runs_are_jobs` passes these checks on `_runs_tree(root)` under a temporary root. The tree (every `.xyz` not named otherwise is `WATER_XYZ`):
  - `crest_done/`: `crest.out` = `CREST_DONE_LOG`, `crest_conformers.xyz` = `CREST_CONFORMERS_XYZ`, `crest_best.xyz`, `MDFILES/xtbopt.xyz`.
  - `crest_killed/`: `crest.out` = `CREST_KILLED_LOG`, `crest_conformers.xyz` = `CREST_CONFORMERS_XYZ`.
  - `xtb_slurm/`: `slurm-7.out` = `XTB_OPT_LOG`, `xtbopt.xyz`, `mol.xyz`.
  - `mixed/`: `job.inp` = `"! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n"`, `run.log` = `XTB_FAIL_LOG`.
  - `notrun/`: `run.sh` = `'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n'`, `mol.xyz`.
  - `nothing/`: `mol.xyz`.
  - `orca/`: `job.inp` as in `mixed/`.

  The checks:
  1. `[r.label for r in discover(root)] == ["crest_done", "crest_killed", "mixed/fast", "mixed/job", "notrun", "orca", "xtb_slurm"]`.
  2. `{r.label: (r.program, r.log) for r in discover(root)}` gives `("crest", "crest.out")`, `("crest", "crest.out")`, `("xtb", "run.log")`, `("orca", None)`, `("crest", None)`, `("orca", None)`, `("xtb", "slurm-7.out")` for those labels.
  3. No label contains `MDFILES`.
  4. `orcamon show <root>/xtb_slurm/slurm-7.out` exits 0, and its first line is `xtb_slurm`.
  5. `orcamon show <root>/crest_done` exits 0, and its first line is `crest_done`.
  6. `orcamon show <root>/mixed` exits 2, and its stderr names both `job.inp` and `run.log`.
  7. `orcamon show fast` exits 0, and its first line is `mixed/fast`.
  8. `Job.from_ref(<the xtb_slurm ref>, root).set_log("other.out")` leaves `state.log_name == "other.out"` and `state.offset == 0`.
- `test_only_orca_inputs_are_jobs` and `test_a_job_argument_names_one_job` pass unchanged.
- `tests/test_monitor.py`: 340; `tests/test_orcamon.py`: 437 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — what a run is, and how it stands

### XC7 — a run's identity from its command line (D7)

**Why:** `show` and the summary read run types, method, charge and multiplicity from a `JobInput`, and an xtb or CREST run's only "input" is its command line.
**Depends on:** XC3, XC4.
**Files:** `src/orcamon/core/xtblog.py`, `src/orcamon/core/crestlog.py`, `tests/test_monitor.py`.

**Do:**
1. Shared rule for both: return None when `state.command_line` is None. Split with `shlex.split`, falling back to `str.split` on `ValueError`. Token 0 is the program. For CREST, a flag token is normalized with `tok.lstrip("-").lower()` when it starts with `-` (CREST accepts one dash or two). For xtb, flags are compared as written.
2. `xtb_input(state: XtbState) -> JobInput | None`:
   - method: `--gfnff` or `--gff` gives `"GFN-FF"`; `--gfn` followed by `0`/`1`/`2` gives `f"GFN{n}-xTB"`; `--ptb` gives `"PTB"`; the default is `"GFN2-xTB"`.
   - solvent: `--alpb`/`--gbsa`/`--cosmo`/`--cpcmx` followed by `S` gives `f"{NAME}({S})"` with NAME `ALPB`/`GBSA`/`COSMO`/`CPCMX`.
   - `keywords = [method] + ([solvent] if solvent else [])`.
   - `run_types`, in command order: `--opt` → `Opt`; `--ohess` → `Opt`, `Freq`; `--hess` → `Freq`; `--md` → `MD`; `--omd` → `Opt`, `MD`; `--grad` → `EnGrad`; `--metaopt` → `Opt`. When the token after `--opt`/`--ohess`/`--omd` is a level, append its mapped type LAST from `{"crude": "CrudeOpt", "sloppy": "SloppyOpt", "loose": "LooseOpt", "lax": "LaxOpt", "normal": None, "tight": "TightOpt", "vtight": "VeryTightOpt", "extreme": "ExtremeOpt"}` (`None` adds nothing).
   - charge: `state.log_charge`, else the value after `--chrg`/`-c`, else the first integer in `state.path / ".CHRG"` if readable, else 0.
   - unpaired: `state.log_uhf`, else the value after `--uhf`/`-u`, else `.UHF` the same way, else 0; `mult = unpaired + 1`.
   - `nprocs`: `state.omp_threads`, else the value after `-P`/`--parallel`, else None.
   - `coords_file`: `state.coordinate_file`, else token 1 when it exists and does not start with `-`, else None.
3. `crest_input(state: CrestState) -> JobInput | None`:
   - method by normalized flag: `gfnff` → `"GFN-FF"`; `gfn2` → `"GFN2-xTB"`; `gfn1` → `"GFN1-xTB"`; `gfn0` → `"GFN0-xTB"`; `gfn2//gfnff` → `"GFN2-xTB//GFN-FF"`; the default is `"GFN2-xTB"`.
   - solvent: `alpb`/`gbsa` followed by `S` gives `f"ALPB({S})"`/`f"GBSA({S})"`.
   - `run_types = ["Conformers"]` plus, in command order: `nci` → `NCI`, `quick` → `Quick`, `squick` → `SQuick`, `mquick` → `MQuick`, `entropy` → `Entropy`, `cregen` → `CREGEN`, `protonate` → `Protonate`, `deprotonate` → `Deprotonate`, `tautomerize` → `Tautomerize`, `qcg` → `QCG`.
   - charge: `state.log_charge`, else `chrg`'s value, else `.CHRG`, else 0. Unpaired: `uhf`'s value, else `.UHF`, else 0; `mult = unpaired + 1`.
   - `nprocs`: `t`'s value, else None. `coords_file`: token 1 when it does not start with `-`, else None.
4. Test `test_a_command_line_says_what_a_run_is` in `tests/test_monitor.py`, appended to the run list.

**Acceptance:**
- `test_a_command_line_says_what_a_run_is` passes these checks (each state fed its fixture with `feed_text`; `P = Path("/nonexistent")` unless stated):
  1. `XTB_OPT_LOG` → `keywords == ["GFN2-xTB", "ALPB(water)"]`, `run_types == ["Opt", "Freq", "VeryTightOpt"]`, `charge == -1`, `mult == 2`, `nprocs == 4`, `coords_file == "mol.xyz"`, `method == "GFN2-xTB ALPB(water)"`.
  2. `XTB_FAIL_LOG` → `keywords == ["GFN-FF"]`, `run_types == ["Opt"]`, `charge == 0`, `mult == 1`, `nprocs == 1`, `coords_file == "mol.xyz"`.
  3. An `XtbState` with only `command_line = "xtb coord --gfn 1 --gbsa h2o -c 2 -u 2 -P 6"` → `keywords == ["GFN1-xTB", "GBSA(h2o)"]`, `run_types == []`, `charge == 2`, `mult == 3`, `nprocs == 6`, `coords_file == "coord"`.
  4. In a temporary dir holding `.CHRG` = `"-2\n"`, an `XtbState(path=dir)` with `command_line = "xtb mol.xyz --sp"` → `charge == -2`, `mult == 1`.
  5. `CREST_DONE_LOG` → `keywords == ["GFN2-xTB", "ALPB(water)"]`, `run_types == ["Conformers", "NCI"]`, `charge == 1`, `mult == 1`, `nprocs == 8`, `coords_file == "mol.xyz"`.
  6. A `CrestState` with only `command_line = "/opt/crest/crest struc.xyz -gfnff -alpb h2o -T 4 -uhf 1 -mquick -cinp c.inp"` → `keywords == ["GFN-FF", "ALPB(h2o)"]`, `run_types == ["Conformers", "MQuick"]`, `charge == 0`, `mult == 2`, `nprocs == 4`, `coords_file == "struc.xyz"`.
  7. `xtb_input` of the `XTB_ERROR_LOG` state is None, and `crest_input` of a `CrestState` with no command is None.
- `tests/test_monitor.py`: 347; `tests/test_orcamon.py`: 437 `pass` lines; both `0 failure(s)`.

### XC8 — a run's status, flags and geometry (D6, D8)

**Why:** a run must say what it is, how it stands and what it looks like through the existing `Job.refresh`. A run with no log has no termination line to go by.
**Depends on:** XC2, XC5, XC7.
**Files:** `src/orcamon/core/job.py`, `src/orcamon/core/status.py`, `src/orcamon/core/discovery.py`, `tests/test_orcamon.py`.

**Do:**
1. `discovery.program_files(directory: Path, program: str, namespace: str | None) -> list[Path]`: the existing files of `CREST_FILES` (crest) or of `XTB_FILES` under that namespace (xtb), sorted by name.
2. `status.py`: add `PROGRAM_NAMES` (§ Conventions). In `attention()`, the failed flag's message becomes `f"{PROGRAM_NAMES[state.program]} error: {first}"`, which is unchanged for ORCA. Append `"no_log"` to the END of `FLAG_CODES`.
3. `status.no_log_status(liveness, newest_age: float | None, quiet_after: float) -> Status` (D8): alive True gives RUNNING; queued gives QUEUED; `newest_age is None` (no program files) gives NOT_RUN; alive None gives RUNNING when `newest_age < quiet_after`, else QUIET; otherwise STOPPED.
4. `Job.refresh` for `state.program != "orca"`:
   - `self.input` is `xtb_input(state)` or `crest_input(state)`.
   - When `state.log_name is None`, the status is `no_log_status(liveness, age, quiet_after)` instead of `compute_status`. `age` is `now` minus the newest `st_mtime` among `program_files(state.path, program, namespace)`, or None when there are none. `namespace` is None when `stem == program`, else `stem`.
   - After `attention(...)`, a no-log job whose status is not NOT_RUN gets `Flag("no_log", f"no log found: status from processes and file ages, not from {PROGRAM_NAMES[program]}'s termination line")` appended.
5. `Job._update_file_geometry` for a no-log job: after the existing candidates, try in order `f"{ns}.xtbopt.xyz"`/`"xtbopt.xyz"` (xtb), or `"crest_best.xyz"` then `"crest_input_copy.xyz"` (crest). The source is the file name.
6. Test `test_a_run_says_how_it_stands` in `tests/test_orcamon.py`, appended to the run list. Build each case in its own temporary dir and refresh `Job.from_ref(JobRef(dir, stem, "x", program, log), dir)` with `now=time.time()`, `quiet_after=1800`.

**Acceptance:**
- `test_a_run_says_how_it_stands` passes these checks:
  1. `xtb.out` = `XTB_OPT_LOG`, `mol.xyz` and `xtbopt.xyz` = `WATER_XYZ`, `Liveness(False, "process")` → FINISHED, flag codes `["minimum_imaginary"]`, `file_geometry.source == "xtbopt.xyz"`.
  2. `xtb.out` = `XTB_ERROR_LOG`, `Liveness(False, "process")` → FAILED, and the first flag's message is `"xtb error: [ERROR] Program stopped due to fatal error"`.
  3. `run.log` = `XTB_FAIL_LOG` (stem `fast`), `Liveness(False, "process")` → FINISHED, flags `[{"code": "opt_not_converged", "message": "optimization hit MaxIter (2) without converging"}]` as dicts.
  4. `crest.out` = `CREST_KILLED_LOG` and a stale `crest_conformers.xyz`, `Liveness(False, "process")` → STOPPED, flag codes `["stopped"]`.
  5. `crest.out` = `CREST_DONE_LOG` and `crest_best.xyz` = `WATER_XYZ`, `Liveness(False, "process")` → FINISHED, flags `[]`, `file_geometry.source == "crest_best.xyz"`.
  6. `xtbopt.xyz` = `WATER_XYZ` and `.xtboptok`, no log (stem `xtb`). With `Liveness(False, "process")` the status is STOPPED, flag codes `["stopped", "no_log"]`, and the geometry source is `"xtbopt.xyz"`. With `Liveness(None, "mtime")` the status is RUNNING and the flag codes are `["no_log"]`.
  7. `run.sh` (XC5's) and `mol.xyz`, no log, program crest, `Liveness(False, "process")` → NOT_RUN, flags `[]`.
- `test_the_irc_says_where_it_is` (which checks `FLAG_CODES` order) passes unchanged.
- `tests/test_monitor.py`: 347; `tests/test_orcamon.py`: 444 `pass` lines; both `0 failure(s)`.

### XC9 — `xtb` and `crest` processes are alive (D8)

**Why:** liveness counts only `orca*` processes, so every running xtb or CREST run would read as stopped.
**Depends on:** XC2.
**Files:** `src/orcamon/core/liveness.py`, `src/orcamon/core/remote.py`, `src/orcamon/cli/commands.py`, `src/orcamon/tui/app.py`, `src/orcamon/validate.py`, `tests/test_orcamon.py`.

**Do:**
1. `program_of(name: str) -> str | None`: `"orca"` when `is_orca_process(name)`, `"xtb"` for exactly `"xtb"`, `"crest"` for exactly `"crest"`, else None. `_proc_entries` and `_psutil_entries` keep a process when `program_of(name) is not None`. `is_orca_process` stays.
2. `programs_from(entries) -> dict[Path, frozenset[str]]`: the cwd mapped to the programs with a process there.
3. `Liveness` gains `programs: frozenset | None = None` (None means the source cannot tell which program, and answers for all). `ProcessProbe.snapshot` passes `programs=programs.get(cwd)`.
4. `SlurmProbe._processes()` returns `(cwds, stems, programs)`, and the process-found entries in `snapshot` pass `programs`. `remote.py`'s override returns `cwds_from(entries), stems_from(entries), programs_from(entries)`, and its non-SLURM `snapshot` unpacks three and passes `programs=programs.get(cwd)`.
5. `lookup(snapshot, probe, job_dir, stem=None, program="orca")`: when `entry.programs is not None and program not in entry.programs`, return `Liveness(False, entry.source)`. Apply the stems rule only when `program == "orca"`. Pass `program=job.state.program` at every call site (`commands.py` ×2, `app.py`, `validate.py`).
6. `_looks_finished`: a `*.out` counts as finished when its last 4096 bytes contain `b"ORCA TERMINATED NORMALLY"` or `b"CREST terminated normally."`, or match `rb"(?<!ab)normal termination of xtb"`.
7. Test `test_xtb_and_crest_processes_are_seen` in `tests/test_orcamon.py`, appended to the run list.

**Acceptance:**
- `test_xtb_and_crest_processes_are_seen` passes these checks:
  1. `program_of` gives `"orca"` for `orca` and `orca_scf_mpi`, `"xtb"` for `xtb`, `"crest"` for `crest`, and None for `orcamon` and `xtb_helper`.
  2. `programs_from([("crest", P, 1.0, []), ("orca_scf", Q, 2.0, []), ("xtb", Q, 3.0, [])]) == {P: frozenset({"crest"}), Q: frozenset({"orca", "xtb"})}`.
  3. With snapshot `{P: Liveness(True, "process", programs=frozenset({"crest"}))}` and a `ProcessProbe()`, `lookup(..., P, "job", program="orca").alive is False` and `lookup(..., P, "crest", program="crest").alive is True`.
  4. `lookup` of `{P: Liveness(True, "slurm")}` with `program="xtb"` has `alive is True`.
  5. `_looks_finished` is True for a dir whose only `crest.out` ends with `" CREST terminated normally.\n"`, False for one ending `"abnormal termination of xtb\n"`, and True for one ending `"normal termination of xtb\n"`.
- `test_liveness_names_the_job_not_only_the_directory`, `test_slurm_names_what_the_login_node_cannot_see` and `test_a_remote_root_knows_what_runs_there` pass unchanged.
- `tests/test_monitor.py`: 347; `tests/test_orcamon.py`: 449 `pass` lines; both `0 failure(s)`.

---

# Phase 5 — what orcamon says about a run

### XC10 — the report: `program`, `conformers`, schema 2 (D9)

**Why:** an agent must be able to tell an xtb or CREST job from an ORCA job, and a CREST run's result is an ensemble.
**Depends on:** XC4, XC7, XC8.
**Files:** `src/orcamon/core/report.py`, `src/orcamon/core/paths.py`, `tests/test_monitor.py`.

**Do:**
1. `REPORT_SCHEMA = 2`. `JobReport`: after `attention`, add `program: str = "orca"` and `conformers: int | None = None`, and a private `_log: str | None = field(default=None, repr=False)`. `build_report` fills `program=state.program`, `conformers=getattr(state, "conformer_count", None)` and `_log=state.log_name`.
2. `report_lines`, `run` line, for `program != "orca"`: prefix the segments with `(f"{PROGRAM_NAMES[program]} · ", None)`. Without an input, the dim text is `"no command line in the log"` when `_log` is set and `"no log found"` otherwise; ORCA's `f"no {stem}.inp read"` is unchanged.
3. `summary_lines`, `run` row, for `program != "orca"`: `f"{PROGRAM_NAMES[program]} · {_run_text(run_types)}"`, or `f"{PROGRAM_NAMES[program]} · no command line in the log"`/`"… · no log found"` without an input.
4. `paths.path_summary(state)` for `state.program == "crest"`, before the IRC logic:
   - with `conformer_count is not None`: `(f"ensemble   {n} conformers", f"{n} conformers")`;
   - with a non-None `crest_progress(state)`: `(f"CREST      {p}", p)`;
   - otherwise None.
5. Named test changes: in `test_report_keys_are_stable`, add `"program", "conformers"` to `expected`, and change `REPORT_SCHEMA == 1` to `REPORT_SCHEMA == 2`.
6. Test `test_an_xtb_and_a_crest_report` in `tests/test_monitor.py`, appended to the run list. Build each job without the disk: `job = Job(P, stem, Path("/"), label="x", program=..., log=...)`, `job.state = <fed state>`, `job.input = xtb_input(...)`/`crest_input(...)`, `job.liveness = Liveness(False, "process")`, `job.parsed = True`, `job.state.has_out = True` (a fed state never stat-ed its log; without it `compute_status` says NOT_RUN), `job.status = compute_status(job.state, job.liveness, now)`, `job.flags = attention(job.state, job.input, job.status, now)`, `job.wall_time_s = job.state.wall_time_s`.

**Acceptance:**
- `test_report_keys_are_stable` passes with its named changes (same 2 checks).
- `test_an_xtb_and_a_crest_report` passes these checks:
  1. `XTB_OPT_LOG` report: `program == "xtb"`, `run_types == ["Opt", "Freq", "VeryTightOpt"]`, `method == "GFN2-xTB ALPB(water)"`, `charge == -1`, `mult == 2`, `nprocs == 4`, `cycle == 3`, `max_cycles == 200`, `energy_eh == -5.085021281017`, `abs(delta_kj_mol - (-39.3825)) < 1e-3`, `imaginary_freqs == [-183.34]`, `conformers is None`.
  2. Its `render_summary_plain(report).split("\n")` is exactly `["status   finished · 0:01:02", "run      xtb · Opt + Freq · VeryTightOpt", "level    GFN2-xTB", "solvent  ALPB(water)", "system   charge -1 · doublet", "result   converged at cycle 3/200", "imag     1 imaginary: -183.3 cm⁻¹", "energy   -5.085021 Eh", "! 1 imaginary frequency after a minimum search"]`.
  3. Its `render_plain(report)` holds the line `"xtb · Opt Freq VeryTightOpt  GFN2-xTB ALPB(water)"`.
  4. `CREST_DONE_LOG` report: `program == "crest"`, `conformers == 3`, `energy_eh == -12.51234`, `energy_label == "lowest conformer"`, `run_types == ["Conformers", "NCI"]`, `_path_summary == "ensemble   3 conformers"`.
  5. Its summary is exactly `["status   finished · 1:02:03", "run      CREST · Conformers + NCI", "level    GFN2-xTB", "solvent  ALPB(water)", "system   charge +1 · singlet", "path     ensemble   3 conformers", "energy   -12.512340 Eh (lowest conformer)"]`.
  6. `CREST_KILLED_LOG` with `Liveness(True, "process")`: `report._path_progress == "MTD iteration 2 · 1/6 MTDs"` and `report.status == "running"`.
  7. An xtb job with `log=None` and `input None`: its summary's run row is `"run      xtb · no log found"`.
- `tests/test_monitor.py`: 354; `tests/test_orcamon.py`: 449 `pass` lines; both `0 failure(s)`.

**If unsure:** if a summary list differs only because a row this plan did not foresee appears (for example `progress` on a finished job), stop and report the measured list; do not edit the expected list.

### XC11 — a finished CREST ensemble is a path (D6, D10)

**Why:** an ensemble is a sequence of geometries with energies, which is what `energies`, `geom --point` and the TUI chart already read for an IRC or an NEB.
**Depends on:** XC6, XC8.
**Files:** `src/orcamon/core/paths.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/tui/app.py`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. `paths.reaction_path(job)`: when `job.state.program == "crest"`, return `_ensemble_path(job)`. That function returns None unless `state.normal_completion` (D6) and `crest_conformers.xyz` has frames. Each frame's energy is the first `-?\d+\.\d+` in its comment, and the path stops at the first frame without one. Points are `PathPoint(kind="ensemble", index=k + 1, label=f"conformer {k + 1}", energy=E, de_kj_mol=(E - min(energies)) * EH_TO_KJ_PER_MOL, atoms, source="crest_conformers.xyz")`, with `focus=0`. Cache it on `job.path_view` keyed `(state.normal_completion, _stamp(file))`, like the NEB.
2. `cli/__init__.py`: one constant `POINT_HELP = "a point on an IRC or NEB path, or a CREST ensemble: the signed IRC point (0 is the TS, negative is backward), the NEB image, or the conformer (1 is the lowest)"` used by all six `--point` arguments.
3. `commands.py`: `_energies_path`'s footer is `"dE from the lowest conformer"` for kind `"ensemble"`, with the IRC and NEB footers unchanged. `_path_point`'s message becomes `"--point needs an IRC, an NEB or a finished CREST ensemble; this job has none"`.
4. `tui/app.py::ConvergencePlot`: `PATH_MODES = ("irc", "neb", "ensemble")` replaces every `("irc", "neb")` tuple. In `show_job`, the `"ensemble"` mode plots `xs = [p.index ...]` and `ys = [p.de_kj_mol ...]` with the title `f"CREST ensemble: {len(points)} conformers, dE from the lowest"` and the x label `"conformer"`.
5. README: re-paste the six `--help` blocks that show `--point` from `COLUMNS=90 .venv/bin/orcamon <command> --help` (with § Never's XDG variables).
6. Tests in `tests/test_orcamon.py`, appended to the run list: `test_a_crest_ensemble_is_a_path` (CLI, on `_runs_tree`) and `test_the_tui_scrubs_an_ensemble` (TUI, modelled on `test_the_tui_scrubs_a_path`).

**Acceptance:**
- `test_a_crest_ensemble_is_a_path` passes these checks:
  1. `energies crest_done --json`: exit 0, `mode == "ensemble"`, `[r["point"] for r in rows] == [1, 2, 3]`, and the `dE_kj_mol` values within 1e-3 of `[0.0, 6.1437, 19.2712]`.
  2. `energies crest_done` (text): the last line is `"dE from the lowest conformer"`.
  3. `geom crest_done --point 2 --json`: exit 0, `point["energy_eh"] == -12.51` and `point["source"] == "crest_conformers.xyz"` (`_point_doc`'s keys), 3 atoms, the first `["O", 0.0, 0.0, 0.1]`; and `geom crest_done --point 2` (text) has `"conformer 2"` on its second line.
  4. `energies crest_killed --json` has `mode == "opt"` and no rows, and `geom crest_killed --point 1` exits 2 with `"finished CREST ensemble"` in stderr.
- `test_the_tui_scrubs_an_ensemble` passes these checks (root holding only `crest_done`, `liveness="mtime"`):
  1. `chart._mode == "ensemble"` and `len(chart._points) == 3`, and the geometry pane's `border_title` ends with `"· conformer 1"`.
  2. With the chart focused, after `right` the title ends with `"· conformer 2"`.
- `test_the_tui_scrubs_a_path` and `test_an_neb_is_listed_and_drawn` pass unchanged; `test_the_skill_reference_matches_the_parser` passes.
- `tests/test_monitor.py`: 354; `tests/test_orcamon.py`: 455 `pass` lines; both `0 failure(s)`.

**If unsure:** if the geometry pane's title does not end with the point label for a path point (its format is built by `_title_geometry`), use the IRC test's own assertion form on the same title, and report it as a deviation.

### XC12 — commands that need ORCA refuse other programs (D11)

**Why:** `check`, `run`, `stop`, `input`, `errors` and `edit --draft` read or write an ORCA input or ORCA's error markers. On an xtb or CREST job they would answer about a file that does not exist.
**Depends on:** XC6, XC8.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `_orca_only(job, command: str) -> None` raises `UsageError(f"{command} works on ORCA jobs; {job.label} is a {PROGRAM_NAMES[job.state.program]} job")`. For `input`, when the state has a `command_line`, it appends `f" (its command: {command_line})"`. For `errors`, it appends `"; show lists its crash lines"`.
2. Call it first in `cmd_check`, `cmd_run`, `cmd_stop`, `cmd_input` and `cmd_errors`, and in `cmd_edit` only when `--draft` is given.
3. Test `test_ordinary_commands_answer_for_every_program` in `tests/test_orcamon.py`, appended to the run list, on `_runs_tree` with `--liveness mtime`.

**Acceptance:**
- `test_ordinary_commands_answer_for_every_program` passes these checks:
  1. `check`, `run`, `stop`, `input` and `errors` on `xtb_slurm` each exit 2, with `"is a xtb job"` in stderr.
  2. `input xtb_slurm`'s stderr holds `"(its command: /opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water --chrg -1 --uhf 1 --json)"`.
  3. `edit xtb_slurm --rotate-bond 0 1 10 --draft <root>/d1` exits 2 with `"is a xtb job"`, and `<root>/d1` does not exist.
  4. `tail xtb_slurm` exits 0, and its last line is `"normal termination of xtb"`.
  5. `ls --json` exits 0 (under `mtime` liveness a freshly written unfinished log reads as running, so nothing is failed or stopped), and the `program` of each job by label is `crest_done: crest`, `crest_killed: crest`, `mixed/fast: xtb`, `mixed/job: orca`, `notrun: crest`, `orca: orca`, `xtb_slurm: xtb`.
  6. `freqs xtb_slurm --json` exits 0 with `imaginary == [{"mode": 6, "cm1": -183.34}]`.
- `tests/test_monitor.py`: 354; `tests/test_orcamon.py`: 461 `pass` lines; both `0 failure(s)`.

**If unsure:** check 3's flags are `edit`'s real syntax for a bond turn with a draft. If `--draft` takes no directory or the bond flag is spelled differently, use the syntax `orcamon edit --help` shows and report it.

---

# Phase 6 — documentation and the person's try-out

### XC13 — README and the shipped skill

**Why:** a person and an agent must know that xtb and CREST runs are jobs, how they are found, what `no_log` means, and that the JSON schema is now 2.
**Depends on:** XC11, XC12.
**Files:** `README.md`, `src/orcamon/SKILL.md`, `CLAUDE.md`, `tests/test_orcamon.py`.

**Do:**
1. `CLAUDE.md`'s first sentence: "orcamon watches and queries ORCA jobs, and the standalone xtb and CREST runs beside them: …" (the rest unchanged). README intro: orcamon watches ORCA jobs "and the standalone xtb and CREST runs beside them".
2. README, a new section `## xtb and CREST` after `## Reaction paths`, covering:
   - how a run is found (D2, with the banner rule, the fixed-name files and launch scripts);
   - one run per directory per program and namespace (D4) and D5;
   - that `.xtboptok` and a leftover ensemble are not results (D6);
   - D8's statuses and the `no_log` flag;
   - D10 (`energies`, `geom --point N`, the chart) and D11's refusals;
   - D12 (remote roots do not show them yet).
3. README `## The JSON contract`: `{"schema": 2, ...}`, add `program` and `conformers` to the key list, and say schema 2 added them. `## Status and attention flags`: add `no_log` to the flag codes.
4. `SKILL.md`: one paragraph of prose under the status table on xtb and CREST jobs (found like any job, `show` says which program, `energies`/`geom --point` read a finished ensemble, `no_log`), and a `no_log` row in the attention-flags table. No new fenced block.
5. Test `test_the_docs_name_xtb_and_crest` in `tests/test_orcamon.py`, appended to the run list.

**Acceptance:**
- `test_the_docs_name_xtb_and_crest` passes these checks:
  1. `README.md` contains `"## xtb and CREST"`, `"no_log"` and `'"schema": 2'`.
  2. `skill.full_text(build_parser())` contains `"CREST"` and `"no_log"`.
- `test_the_skill_is_general`, `test_the_skill_examples_run` and `test_the_skill_names_every_command` pass.
- `tests/test_monitor.py`: 354; `tests/test_orcamon.py`: 463 `pass` lines; both `0 failure(s)`.

### XC14 — the person tries it on their own tree `[HUMAN-GATE]`

**Why:** the agents never read the person's jobs; only the person can confirm that orcamon finds and reads their real runs correctly.
**Depends on:** XC13.
**Gate:** Give the person these two commands to run themselves, from `/home/madsr2d2/dev/orcamon`:
`XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/orcamon --root <their tree> --liveness process ls`
`HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/orcamon tui <their tree>`
Then ask:
1. Does `ls` list each of your xtb and CREST runs once, with the status you expect (finished, stopped, failed)? Default: yes.
2. Does a finished CREST run's chart show its conformers, and does scrubbing walk them? Default: yes.
3. Is anything listed that is not a job, or missing that is? Default: no.
4. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_XTB_CREST_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person what changed (one line per phase), the two commands and the four questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Running and stopping xtb and CREST from orcamon (`run`, `stop`). That is the next plan (D1).
2. Building geometries (fragments, bridges, a constrained re-embed): a later plan with an optional extra.
3. Remote roots (`HOST:PATH`) showing xtb and CREST runs: the mirror and the remote helper (D12).
4. A running xtb optimization's per-cycle geometry from `xtbopt.log` (the pane shows the input geometry until the run ends).
5. xtb normal modes (`g98.out`) for `freqs --mode` and the mode animation.
6. Turbomole `coord`, `.mol`, `.sdf` and `.pdb` coordinate files (only `.xyz` is drawn).
7. CREST ensembles other than `crest_conformers.xyz` (`crest_ensemble.xyz` from `--cregen`, `crest_rotamers.xyz`), constraint files (`-cinp`) in the report, and Boltzmann populations (D10).
8. Telling two concurrently running namespaced xtb runs in one directory apart by process (both read as alive when either is).
9. ORCA 5's external-xtb side files in an ORCA directory (D5 keeps them from becoming jobs on their own).

## Progress template

```markdown
# orcamon — xtb and CREST runs are jobs too — Progress

Plan: `docs/plans/PLAN_ORCAMON_XTB_CREST.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| XC1 program and log on the state | TODO | | | |
| XC2 JobRef and Job carry them | TODO | | | |
| XC3 xtb log parser | TODO | | | |
| XC4 CREST log parser | TODO | | | |
| XC5 runs in a directory | TODO | | | |
| XC6 discovery, labels, resolve | TODO | | | |
| XC7 identity from the command line | TODO | | | |
| XC8 status, flags, geometry | TODO | | | |
| XC9 xtb and crest processes | TODO | | | |
| XC10 report schema 2 | TODO | | | |
| XC11 CREST ensemble as a path | TODO | | | |
| XC12 ORCA-only commands refuse | TODO | | | |
| XC13 README and skill | TODO | | | |
| XC14 the person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
