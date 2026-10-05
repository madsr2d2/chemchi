# orcamon — write, check, run and stop xtb and CREST jobs (RX1–RX7)

**Written:** 2026-10-05. **Verified against:** `master` at `f17b221`. The tree was clean and both suites were run there (493 and 766 passes, 0 failures). These were read at that commit:
- `core/runner.py` (`find_orca`, `start_orca`, the pidfile functions, `driver_pids`, `descendants`, `stop_tree`);
- `core/discovery.py` (`other_runs`, `_refs_here`, `refs_in`, `discover`);
- `core/job.py` (`refresh`, `file`);
- `core/liveness.py` (`recorded_alive`);
- `core/inputcheck.py` (`InputCheck`, the parity check);
- `core/resolve.py`;
- `cli/commands.py` (`cmd_derive`, `cmd_run`, `cmd_stop`, `cmd_check`, `REMOTE_REFUSED`);
- `tests/test_orcamon.py` (`_FAKE_ORCA`, `_fake_orca`).

The xtb and CREST facts were measured with the real programs (xtb 6.7.1 at `~/xtb-6.7.1/bin/xtb`, CREST 3.0.2 at `~/crest-3.0.2/crest`) on ethanol in a scratch directory: a run started without a shell, the `$fix` and `$constrain` blocks with and without a reference, CREST with `-cinp`, and `--version`.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_RUN_XTB_CREST_PROGRESS.md` (template at the end).

orcamon reads xtb and CREST runs but cannot start one: the person writes a `run.sh` with the command, the charge and spin, and a hand-typed constraint file (`atoms: 1-130`). This plan gives xtb and CREST the same loop ORCA has:
- `orcamon derive SRC --xtb "ARGS"` or `--crest "ARGS"` writes a new job directory: the source's geometry, a one-line job file holding the full command (charge and spin filled in from the source), and, with `--hold SPEC`, a `$constrain` file built from the atoms the person chose;
- `orcamon check` reads that job before it runs;
- `orcamon run` starts the program without a shell, detached, into a new `job.out`;
- `orcamon stop` ends its whole process tree.

The person names the program's arguments, and the agent copies them.

**The goal a deviation must still meet:**
- every argument orcamon adds (coordinate file, charge, spin, constraint file) comes from the source job or the person's selection, never from a guess;
- nothing starts without passing the check, and no output is overwritten;
- no test or agent ever starts the real xtb, CREST or ORCA, or signals a process it did not start;
- every existing command, JSON key and test behaves as before, except what a task names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_rx/xdg XDG_STATE_HOME=/tmp/orcamon_rx/state XDG_CONFIG_HOME=/tmp/orcamon_rx/cfg .venv/bin/python tests/test_monitor.py` | 493 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, build and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_rx/xdg XDG_STATE_HOME=/tmp/orcamon_rx/state XDG_CONFIG_HOME=/tmp/orcamon_rx/cfg .venv/bin/python tests/test_orcamon.py` | 766 `pass` lines, last line `0 failure(s)` | ~140 s; give the bash call a timeout of at least 400000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_rx/xdg /tmp/orcamon_rx/state /tmp/orcamon_rx/cfg`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at; a new test's checks are its numbered acceptance items. A new test function goes at the end of `tests/test_orcamon.py`'s run list (`if __name__ == "__main__":`) or it never runs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value or an exact message or file content in this plan does not hold after the change is implemented as written;
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup beyond the task's "Named test changes";
- `orcamon show` or `ls` changes for an ORCA job, or any `--json` document changes other than the `program` and `binary` keys RX5 adds to `run`'s;
- a test needs the real xtb, CREST or ORCA, or a process the test did not start;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never run the real xtb (`~/xtb-6.7.1/...`), CREST (`~/crest-3.0.2/...`) or ORCA**, and never signal a process a test did not start. Tests use the stand-ins RX4 adds; the real programs are for the person's try-out (RX7).
- **Never read, list or touch `/home/madsr2d2/masterThesis`**; tests build synthetic trees.
- Never import `rdkit` or `numpy` at module level in `src/orcamon/core/` or `src/orcamon/cli/`.
- Every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_rx/xdg`, `XDG_STATE_HOME=/tmp/orcamon_rx/state` and `XDG_CONFIG_HOME=/tmp/orcamon_rx/cfg`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.
- Never add a job to the shared `_tree` in `tests/test_orcamon.py`; new tests build their own temporary trees.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path. Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond the task's "Named test changes".
- Never define the same top-level name in both test files.
- Never change `REPORT_SCHEMA` or `steer.STEER_SCHEMA`.

## Scope

**In scope:** the xtb and CREST job file (`<stem>.xtb`, `<stem>.crest`) as a job; `derive --xtb/--crest` with `--hold`/`--hold-force`; `check` for such a job; finding, starting and stopping the xtb and CREST programs; `run` and `stop` for such a job; README and skill; the person's try-out on the bridged α-cyclodextrin.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | An xtb or CREST job is defined by an orcamon-written job file: `<stem>.xtb` or `<stem>.crest` beside `<stem>.xyz`, holding comment lines (`#`) and exactly one command line, `<program> <stem>.xyz ARGS…`. `run` starts that command (program replaced by the resolved binary) with no shell, its output into a new `<stem>.out`. orcamon never runs a person's script. | user, 2026-10-05 |
| D2 | `orcamon derive SRC --xtb "ARGS"` / `--crest "ARGS"` writes the job from any program's job (ORCA, xtb, CREST): the geometry `--cycle/--step/--point` names, and the stem `job`. The person gives ARGS; orcamon adds the coordinate file first, `--chrg C --uhf M−1` from the source's charge and multiplicity when ARGS name neither, and the constraint file when `--hold` is given. ARGS must start with a flag and must not name `--namespace` (orcamon names the run's files). | user (job file), planner (rules), 2026-10-05 |
| D3 | `--hold SPEC` (ORCA 0-based ranges) holds those atoms' shape with an xtb/CREST `$constrain` block on all their pairwise distances, `force constant` from `--hold-force` (default 0.5 Eh/bohr²) and `reference=<stem>.xyz`, in `<stem>.xcontrol`, passed as `--input` (xtb) or `-cinp` (CREST). For CREST the block also has `$metadyn atoms:` = every other atom, so the search biases only the free part. It is `$constrain`, not `$fix`, because measured on xtb 6.7.1 with GFN-FF, `$fix atoms:` and `$fix freeze:` left the atoms as free as no constraint at all, while `$constrain` held them. It holds the group's shape, not its absolute position. | user (hold), planner (measured form), 2026-10-05 |
| D4 | The binary: `--xtb PATH` / `--crest PATH` on `run`, else `$ORCAMON_XTB` / `$ORCAMON_CREST`, else `xtb` / `crest` on PATH, realpath'd, executable, and its `--version` output must contain `xtb version` (xtb) or `Conformer-Rotamer Ensemble Sampling Tool` (CREST), else refused. | user (flag, env, PATH), planner (identity check), 2026-10-05 |
| D5 | The run's environment: the parent's, plus `OMP_NUM_THREADS` = the command's thread count (`-P N`/`--parallel N` for xtb, `-T N` for CREST) when it names one, plus `OMP_STACKSIZE=4G` unless the parent already sets it; the stack's soft limit is raised to its hard limit in the child (xtb's large-molecule advice). | planner, 2026-10-05 |
| D6 | `run` and `stop` work as for ORCA: a login-node refusal, a running-job refusal, the check's errors refuse, an existing `<stem>.out` needs `--rerun` (moved to `<stem>.out.N`), `--dry-run`, the settle watch, a pid file, the TUI focus. The pid file is `<stem>.<program>.pid` (ORCA's stays `<stem>.orca.pid`). `stop` signals the processes named `xtb`/`crest` whose working directory is the job's and whose first argument is the job's coordinate file, plus their descendants. `run`'s JSON gains `program` and `binary` (for ORCA: `"orca"` and the ORCA path), deliberately. | planner, 2026-10-05 |
| D7 | A job file is found by discovery as that program's run (stem = the file's stem) whether or not it has run. Its log is `<stem>.out` when that file's banner is the program's. A run defined by a job file takes the place of the log, CREST-files and xtb-files rules for the same program in that directory, so a job is never listed twice. A job file whose stem is an ORCA stem of the directory, whose command names another program, or whose coordinate file is missing is not a job. | planner, 2026-10-05 |
| D8 | `new` and `build` were the last writers to join `REMOTE_REFUSED`; `derive --xtb/--crest` is refused there with `derive`, and `run`/`stop` already are. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3). The real binaries are not on PATH (`which xtb crest` finds nothing).

**Measured with the real programs** (planner only; agents must not repeat this):
- `xtb job.xyz --opt --gfnff --input job.xcontrol --chrg 0 --uhf 0 -P 2`, started with `subprocess.Popen(..., stdin=DEVNULL, stdout=<new file>, stderr=STDOUT, start_new_session=True, env=…, preexec_fn=<raise RLIMIT_STACK soft to hard>)`, ran and printed `program call : <binary> job.xyz --opt --gfnff --input job.xcontrol --chrg 0 --uhf 0 -P 2` and `normal termination of xtb`. The stack's hard limit here is unlimited (`-1`).
- The largest change in the distances among ethanol's atoms 1–3 (C, C, O) over an optimisation:

  | constraint | GFN-FF | GFN2 |
  |---|---|---|
  | none | 0.0631 Å | 0.0169 Å |
  | `$fix atoms: 1-3` | 0.0659 Å | 0.0113 Å |
  | `$fix freeze: 1-3` | 0.0631 Å | — |
  | `$constrain atoms: 1-3, force constant=1.0` | 0.0045 Å | — |
  | `$constrain atoms: 1-3, force constant=0.5, reference=job.xyz` | 0.0083 Å | — |

  xtb read the file (a `$chrg 1` in it was used: `net charge 1`) but printed nothing about `$fix`.
- CREST 3.0.2: `crest job.xyz --gfnff --quick -T 4 --chrg 0 --uhf 0 -cinp job.xcontrol` with `$constrain atoms: 1-3 / force constant=0.5 / reference=job.xyz` + `$metadyn atoms: 4-9` + `$end` printed `content of the constraining file (sorted):`, the blocks, `User-defined constraints:` with `constraint: distance atoms: 1,2` etc., and `CREST terminated normally.`; no xtb binary was on PATH.
- `xtb --version` prints `   * xtb version 6.7.1 (edcfbbe) …`; `crest --version` prints the banner with `Conformer-Rotamer Ensemble Sampling Tool` and `Version 3.0.2, …`; each takes ~2 ms and writes no file.

**Code.** `runner.find_orca(explicit)` (`--orca`, `$ORCAMON_ORCA`, `which("orca")`, realpath, `os.access(X_OK)`, ≥10 `orca_*` beside it) raises `RunError` with messages `"ORCA not found: pass --orca PATH or set ORCAMON_ORCA"`, `f"{path} is not an executable file"`. `runner.start_orca(orca, job_dir, stem, settle) -> (pid, returncode | None, tail)` opens `<stem>.out` with mode `"x"`. `PIDFILE_SUFFIX = ".orca.pid"`; `write_pidfile(job_dir, stem, pid)` writes `"{pid} {host} {ticks}\n"`; `read_pidfile(job_dir, stem)`; `liveness.recorded_alive(job_dir, stem)` reads it (called from `Job.refresh` when the probe cannot tell); tests at `tests/test_orcamon.py` ≈7142/7161 use `f"job{runner.PIDFILE_SUFFIX}"` and `write_pidfile(d, "job", pid)`. `runner.driver_pids(job_dir, stem)` matches `comm == "orca"`, cwd and the `.inp` argument; `descendants(pid)`; `stop_tree(roots, grace) -> (terminated, killed)`. `cmd_run` (≈1767) and `cmd_stop` (≈1872) start with `_orca_only(job, …)`; `cmd_run`'s flow: login node (`runner.slurm_login_node()`, `--local`), binary, running, input check (errors refuse), output exists (`--rerun`, `_first_free_output`), the JSON doc `{"job", "dry_run", "orca", "output", "previous_output", "pid", "exited", "tail", "warnings", "focus_queued"}`, `--dry-run`, start, `ORCA exited with status {code} within {settle:g} s; the output's last lines are above` (stderr, exit 1), pidfile, `started {label}: pid {pid}, {orca} {stem}.inp, output {out}`, focus. `cmd_check` refuses non-ORCA jobs with `_orca_only`. `inputcheck.InputCheck(atoms, electrons, charge, mult, errors, warnings, …)` and `Finding(code, message)`; its parity rule: `electrons = sum(Z) - charge`; `mult < 1 or mult - 1 > electrons` → `parity` error `f"multiplicity {mult} is impossible with {electrons} electrons"`; `(electrons - (mult - 1)) % 2 != 0` → `parity` error `f"{electrons} electrons cannot have multiplicity {mult}: it needs an {'odd' if mult % 2 == 0 else 'even'} number"`; unknown element → `unknown_element` `f"atom {i}: unknown element {el!r}"`. `geometry.ATOMIC_NUMBERS`, `read_xyz`. `xtblog.xtb_input(state)` / `crestlog.crest_input(state)` build a `JobInput` from `state.command_line` (None → None), reading `.CHRG`/`.UHF` beside `state.path`. `selection.parse_ranges(text, n) -> frozenset` (ORCA ranges like `0:15,20`; raises `ValueError`), `selection.orca_ranges(atoms)` (e.g. `{0:15}`).

**Discovery** (`other_runs(directory, names, orca_stems) -> [(program, stem, log)]`) builds, in order: candidate logs probed for banners; CREST (newest CREST log or CREST files; beside an ORCA job only from a log); xtb from logs grouped by namespace; xtb from fixed-name files (no ORCA stem, no CREST run); scripts for a program not yet found; `add()` renames a stem clashing with an ORCA stem or an earlier run to `f"{stem}.{program}"`.

**The fakes' pattern** (`tests/test_orcamon.py`, `_FAKE_ORCA`/`_fake_orca`): a Python script that renames itself with `ctypes.CDLL(None).prctl(15, b"orca", 0, 0, 0)` so `/proc/<pid>/comm` reads `orca`, prints a line, obeys words in its input (`FAKE_FAIL` exits 1 after an error line, `FAKE_STUBBORN` ignores SIGTERM), starts `sleep 60` as a child and sleeps 60 s.

**Hand-derived values.**
- A `derive --xtb` from a job made by `orcamon new` of DIOL_XYZ (`tests/test_monitor.py`, 26 atoms, charge 0, mult 1, label `diol`): the note is `diol · input geometry, job.xyz` (measured on `derive` at `db0da24`).
- `--hold 0:15` on 26 atoms → `$constrain atoms: 1-16` and, for CREST, `$metadyn atoms: 17-26`.
- Water (`WATER_XYZ`, Z = 8 + 1 + 1 = 10) at `--chrg 1 --uhf 0`: electrons 9, multiplicity 1 → `9 electrons cannot have multiplicity 1: it needs an even number`. At `--chrg 0 --uhf 0`: 10 electrons, multiplicity 1, no finding.

## Conventions

- Messages, file contents and printed lines are the exact strings this plan gives.
- 1-based xtb ranges are written as comma-joined runs, `a-b` for a run of two or more and `a` alone, in ascending order (`1-16,20`).
- New core code is standard library only, in the core's style (a module docstring saying why; `from __future__ import annotations`; comments naming the decision, `(D3)`).
- Tests use stand-in programs only (RX4): never `~/xtb-6.7.1` or `~/crest-3.0.2`. A test that starts a stand-in stops it (or waits for it) before it ends, as the ORCA run tests do.

---

# Phase 1 — the job file

### RX1 — a job file is a job (D1, D7)

**Why:** `run` needs something to start, and the person must see the job (`ls`, `show`, the TUI) before it runs.
**Depends on:** none.
**Files:** `src/orcamon/core/commandjob.py` (new), `src/orcamon/core/discovery.py`, `src/orcamon/core/job.py`, `src/orcamon/core/resolve.py`, `tests/test_orcamon.py`.

**Do:**
1. `core/commandjob.py`:
   - `JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest"}`.
   - `read_job_file(path: Path, program: str) -> list[str] | None`:
     - the file's text (None when unreadable or over 64 KB);
     - the lines that are neither blank nor start with `#` after stripping, which must be exactly one;
     - that line split with `shlex.split` (`ValueError` → None);
     - at least two tokens, `tokens[0] == program`, and `tokens[1]` not starting with `-`;
     - returns the tokens.
   - `job_file(directory: Path, stem: str, program: str) -> Path` is `directory / f"{stem}.{program}"`.
2. `discovery.other_runs`: first, the job-file runs (D7). For each name with a suffix in `JOB_FILE_SUFFIXES` whose stem is not in `orca_stems` and whose `read_job_file` gives tokens with `tokens[1]` in `names`, the run is `(program, stem, f"{stem}.out" if that log was probed as this program else None)`, added through `add()` before the other rules. Then:
   - the CREST rule is skipped when a CREST job-file run exists;
   - xtb logs used by a job-file run are left out of the namespace groups;
   - the xtb fixed-files rule skips namespace None when an xtb job-file run exists;
   - the script rule sees the job-file programs as found.
3. `Job`: for a program `xtb`/`crest` whose `state.command_line` is None, `refresh` reads the job file. With tokens, `self.input` is `xtb_input`/`crest_input` of a fresh `XtbState`/`CrestState` at the job's path with `command_line = shlex.join(tokens)`. `Job.file` is the job file when it exists and the job has no log.
4. `resolve._from_path`: a file with a suffix in `JOB_FILE_SUFFIXES` resolves to the ref in `refs_in` with that program and stem; otherwise the existing rules.
5. Test `test_a_job_file_is_a_job`, at the end of the run list. Tree (each a directory of a temporary root):
   - `a/`: `job.xyz` = `WATER_XYZ`, `job.xtb` = `"# orcamon xtb job: test\nxtb job.xyz --opt --gfnff --chrg 0 --uhf 0\n"`;
   - `b/`: `job.xyz`, `job.crest` = `"crest job.xyz --gfnff --chrg 0 --uhf 0\n"`, `job.out` = `CREST_DONE_LOG`, `crest_conformers.xyz` = `CREST_CONFORMERS_XYZ`;
   - `c/`: `job.xyz`, `job.xtb` as in a, `job.out` = `XTB_OPT_LOG`, `xtbopt.xyz` = `WATER_XYZ`;
   - `d/`: `job.xtb` as in a without `job.xyz`;
   - `e/`: `job.xyz`, `job.xtb` = `"crest job.xyz --gfnff\n"`.

**Acceptance:**
- `test_a_job_file_is_a_job` passes:
  1. `[r.label for r in discover(root)] == ["a", "b", "c"]`, with `(program, log)` `("xtb", None)`, `("crest", "job.out")` and `("xtb", "job.out")`.
  2. `show a --json` (with `--liveness mtime --no-cache`): `status == "not run"`, `program == "xtb"`, `run_types == ["Opt"]`, `method == "GFN-FF"`, `charge == 0`, `mult == 1`.
  3. `show <root>/a/job.xtb` exits 0, and its first line is `a`.
  4. `ls --json`: the job labelled `b` has `status == "finished"` and `c` has `program == "xtb"`.
- `test_xtb_and_crest_runs_are_jobs` and `test_a_directory_names_its_runs` pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 770 `pass` lines; both `0 failure(s)`.

### RX2 — `check` reads an xtb or CREST job (D1)

**Why:** a wrong charge or spin, a missing constraint file or a missing geometry should be caught before the program runs, the way ORCA inputs are.
**Depends on:** RX1.
**Files:** `src/orcamon/core/commandjob.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `commandjob.check_command_job(job) -> InputCheck` (an xtb/CREST job; the job file read as in RX1). Findings:
   - no tokens → error `job_file`, `f"{stem}.{program}: no command line"`;
   - `tokens[1]` missing → error `geometry`, `f"{tokens[1]}: the coordinate file does not exist"`;
   - a `.xyz` with no atoms → error `geometry`, `f"{tokens[1]}: no atoms read"`;
   - another suffix → warning `geometry_unread`, `f"{tokens[1]}: only .xyz is read here; atoms and electrons are not checked"`;
   - unknown elements and parity exactly as `inputcheck` writes them, with charge and multiplicity from the job's `JobInput` (RX1);
   - a file named after `--input`/`-I` (xtb) or `-cinp`/`--cinp` (CREST) that does not exist → error `constraint_file`, `f"{name}: the file the command names does not exist"`;
   - `<stem>.out` existing → warning `output_exists`, `f"{stem}.out exists: run --rerun keeps it as {stem}.out.N"`.
   Returns `InputCheck(atoms, electrons, charge, mult, errors, warnings)`.
2. `cmd_check`: a job whose program is `xtb`/`crest` and whose job file exists is checked with `check_command_job` and printed with `_check_lines` (JSON as for ORCA); any other non-ORCA job is refused as today.
3. Test `test_check_reads_an_xtb_or_crest_job`, at the end of the run list.

**Acceptance:**
- `test_check_reads_an_xtb_or_crest_job` passes (each a temporary job dir with `job.xyz` = `WATER_XYZ`):
  1. `job.xtb` = `"xtb job.xyz --opt --chrg 0 --uhf 0\n"` → `check` exits 0, and its last line is `"0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1"`.
  2. `"xtb job.xyz --opt --chrg 1 --uhf 0\n"` → exits 1, with the line `"error: 9 electrons cannot have multiplicity 1: it needs an even number"`.
  3. `"xtb job.xyz --opt --chrg 0 --uhf 0 --input c.xcontrol\n"` without `c.xcontrol` → exits 1 with `"error: c.xcontrol: the file the command names does not exist"`; the same for `crest … -cinp c.xcontrol`.
  4. With `job.out` present (any text without a banner), check 1's job also has the warning line `"warning: job.out exists: run --rerun keeps it as job.out.N"`.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 774 `pass` lines; both `0 failure(s)`.

### RX3 — `derive --xtb/--crest`, with `--hold` (D2, D3, D8)

**Why:** the job file must come from orcamon, with the charge, spin and constraint atoms taken from the source and the person's selection.
**Depends on:** RX2.
**Files:** `src/orcamon/core/commandjob.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `derive` parser: a mutually exclusive `--xtb ARGS` / `--crest ARGS` (help: "write an xtb (CREST) job instead of an ORCA one: the program's arguments, without the coordinate file"), `--hold SPEC` (help: "with --xtb/--crest: hold these atoms' shape with a $constrain block (ORCA 0-based ranges)"), `--hold-force K` (float, default 0.5, help: "the $constrain force constant, Eh/bohr² (default: 0.5)").
2. `commandjob.write_command_job(atoms, directory, program, args: list[str], note, charge, mult, hold=None, force=0.5) -> Draft` (`draft.Draft`), refusing with `DraftError`:
   - an existing directory or a missing parent (the draft messages);
   - `args` empty or `args[0]` not starting with `-` → `"the arguments start with a flag: orcamon puts the coordinate file first"`;
   - `--namespace` in args → `"orcamon names the run's files: leave out --namespace"`;
   - with `hold`, `--input`/`-I` (xtb) or `-cinp`/`--cinp` (CREST) in args → `f"--hold writes the constraint file: leave out {flag}"`;
   - with `hold` for CREST covering every atom → `"--hold covers every atom: nothing is left for CREST to search"`.
   It writes:
   - `job.xyz` = `xyz_text(atoms, note)`;
   - `job.{program}` = `f"# orcamon {program} job: {note}\n" + shlex.join([program, "job.xyz", *args, *added]) + "\n"`. `added` is `["--chrg", str(charge), "--uhf", str(mult - 1)]` unless args name a charge flag (xtb `--chrg`/`-c`, CREST `--chrg`/`-chrg`) or a spin flag (xtb `--uhf`/`-u`, CREST `--uhf`/`-uhf`); only the missing one of the two is added. Then, with `hold`, `["--input", "job.xcontrol"]` (xtb) or `["-cinp", "job.xcontrol"]` (CREST);
   - with `hold`, `job.xcontrol` = `"$constrain\n   atoms: {held}\n   force constant={force:g}\n   reference=job.xyz\n"`, plus for CREST `"$metadyn\n   atoms: {free}\n"`, plus `"$end\n"`. `held` and `free` are 1-based ranges (§ Conventions).
3. `cmd_derive`: with `--xtb`/`--crest`:
   - `--replace`, `--keywords`, `--inhess`, `--qm-atoms`, `--add-qm` or `--remove-qm` → `UsageError("--xtb and --crest write a new xtb or CREST job: --replace, --keywords, --inhess and the QM options are for ORCA inputs")`;
   - no `_orca_only`, so any program's job is a source;
   - the geometry from `_requested_point`;
   - charge and multiplicity from `job.input`. When either is None and the args do not name both flags → `UsageError("the source's charge and multiplicity are not known: give --chrg and --uhf in the arguments")`;
   - `--hold` parsed with `selection.parse_ranges` (`ValueError` → `UsageError`);
   - `--hold`/`--hold-force` without `--xtb`/`--crest` → `UsageError("--hold works with --xtb or --crest")`;
   - write, then check the written job with `check_command_job`, then focus `draft_job.file` as `cmd_derive` focuses.

   Text: `f"wrote {program} job {dir}: job.{program}, job.xyz ({n} atoms)"`; with hold, `f"holding atoms {selection.orca_ranges(hold)} ({len(hold)} atoms) with force constant {force:g}: job.xcontrol"`; then `_check_lines`, then the queued line. JSON: `{"job", "point": _point_doc(point), "draft": {"directory", "program", "command": <the job file's tokens>, "hold": {"atoms": sorted list, "force": force} or null, "check": {"errors": [...], "warnings": [...]}, "focus_queued"}}`. Exit 1 on a check error, else 0.
4. Test `test_derive_writes_an_xtb_or_crest_job`, at the end of the run list; its source is `orcamon new` of DIOL_XYZ into `<root>/diol` (`--charge 0 --mult 1 --no-focus`), and every derive passes `--no-focus`.

**Acceptance:**
- `test_derive_writes_an_xtb_or_crest_job` passes:
  1. `derive diol --xtb "--opt --gfnff --alpb water -P 4" --draft <root>/x1` exits 0. `x1/job.xtb` is exactly `"# orcamon xtb job: diol · input geometry, job.xyz\nxtb job.xyz --opt --gfnff --alpb water -P 4 --chrg 0 --uhf 0\n"`, and `x1/job.xyz` has 26 atoms. Stdout's first line is `f"wrote xtb job {root}/x1: job.xtb, job.xyz (26 atoms)"`, and its last is `"0 error(s), 0 warning(s) · 26 atoms, 80 electrons, charge 0, multiplicity 1"`.
  2. `derive diol --crest "--gfnff --alpb water -T 8 -mquick" --hold 0:15 --draft <root>/c1` exits 0. `c1/job.crest`'s command line is `"crest job.xyz --gfnff --alpb water -T 8 -mquick --chrg 0 --uhf 0 -cinp job.xcontrol"`. `c1/job.xcontrol` is exactly `"$constrain\n   atoms: 1-16\n   force constant=0.5\n   reference=job.xyz\n$metadyn\n   atoms: 17-26\n$end\n"`, and stdout has `"holding atoms {0:15} (16 atoms) with force constant 0.5: job.xcontrol"`.
  3. `--xtb "--opt --chrg 1 --uhf 1"` writes the command line `"xtb job.xyz --opt --chrg 1 --uhf 1"`, with nothing added.
  4. Each exits 2 with its message:
     - `--xtb "--namespace n --opt"` → `leave out --namespace`;
     - `--xtb "--opt --input c.x" --hold 0:3` → `leave out --input`;
     - `--crest "--gfnff" --hold 0:25` → `--hold covers every atom`;
     - `--xtb "job.xyz --opt"` → `the arguments start with a flag`;
     - `--xtb "--opt" --keywords "! XTB"` → `are for ORCA inputs`.

     None of them creates its directory.
  5. `ls --json` lists `x1` with `program == "xtb"` and `status == "not run"`.
  6. `--json` for a `--xtb` derive: `set(doc["draft"]) == {"directory", "program", "command", "hold", "check", "focus_queued"}`, `doc["draft"]["command"][:2] == ["xtb", "job.xyz"]`, `doc["draft"]["hold"] is None`.
- `test_edit_drafts_a_job` and the existing `derive` tests pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 780 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — running and stopping

### RX4 — finding, starting and stopping xtb and CREST (D4, D5, D6)

**Why:** the runner knows only ORCA's binary, process name and pid file.
**Depends on:** RX1.
**Files:** `src/orcamon/core/runner.py`, `src/orcamon/core/liveness.py`, `src/orcamon/core/job.py`, `tests/test_orcamon.py`.

**Do:**
1. `runner.find_program(program, explicit=None) -> Path` for `xtb`/`crest` (D4). The candidate is `explicit`, else `os.environ.get(f"ORCAMON_{program.upper()}")`, else `shutil.which(program)`; none → `RunError(f"{program} not found: pass --{program} PATH or set ORCAMON_{program.upper()}")`. Then realpath and an executable file (`find_orca`'s message). `--version` runs in a `tempfile.TemporaryDirectory()` with `stdin=DEVNULL`, `capture_output=True`, `timeout=10`. When its stdout plus stderr lacks `VERSION_MARKERS[program]` (`{"xtb": "xtb version", "crest": "Conformer-Rotamer Ensemble Sampling Tool"}`), or it times out or fails to start → `RunError(f"{path} is not {program}: its --version does not say so (pass --{program} PATH or set ORCAMON_{program.upper()})")`.
2. `runner.command_threads(program, tokens) -> int | None`: the integer after `-P`/`--parallel` (xtb) or `-T` (CREST), else None.
3. `runner.start_program(binary, job_dir, stem, tokens, settle) -> (pid, returncode | None, tail)`. It runs `[str(binary), *tokens[1:]]` as `start_orca` runs ORCA (mode-`"x"` `<stem>.out`, `stdin=DEVNULL`, stderr to stdout, `start_new_session=True`, `close_fds=True`), with the D5 environment (`env=` a copy of `os.environ`, `OMP_NUM_THREADS` when `command_threads` gives one, `OMP_STACKSIZE="4G"` when absent) and `preexec_fn` raising `RLIMIT_STACK`'s soft limit to its hard limit (errors ignored). It watches `settle` seconds as `start_orca` does.
4. Pid files per program: `pidfile_path(job_dir, stem, program="orca")` is `<stem>.orca.pid` for ORCA (unchanged; `PIDFILE_SUFFIX` stays) and `<stem>.<program>.pid` otherwise. `write_pidfile`, `read_pidfile` and `liveness.recorded_alive` gain `program: str = "orca"`, and `Job.refresh` passes its program.
5. `runner.program_pids(job_dir, program, coordinate) -> list[int]`: the processes whose `/proc/<pid>/comm` is `program`, whose cwd resolves to `job_dir`, whose `cmdline`'s second element is `coordinate`, and which are alive. Sorted; unreadable processes are skipped, as in `driver_pids`.
6. Stand-ins in `tests/test_orcamon.py`: `_FAKE_XTB` and `_FAKE_CREST`, Python scripts in `_FAKE_ORCA`'s pattern.
   - Each renames itself `xtb`/`crest` with `prctl(15, …)`.
   - With `--version` as its only argument, it prints `"   * xtb version 6.7.1 (fake)"` (xtb) or `"       ║    Conformer-Rotamer Ensemble Sampling Tool    ║"` (CREST) and exits 0.
   - Otherwise it prints `XTB_BANNER` plus `f"          program call               : xtb {' '.join(sys.argv[1:])}"` (xtb), or `CREST_HEAD`'s first seven lines plus `" Command line input:"` and `f" $ crest {' '.join(sys.argv[1:])}"` (CREST); then `f"ENV OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS')}"` and `f"ENV OMP_STACKSIZE={os.environ.get('OMP_STACKSIZE')}"`, all flushed.
   - `FAKE_FAIL` among its arguments: print `"abnormal termination of xtb"` (xtb) or `" CREST terminated abnormally."` and exit 1. `FAKE_STUBBORN`: ignore SIGTERM.
   - Then `subprocess.Popen(["sleep", "60"])` and `time.sleep(60)`.

   `_fake_program(directory, program)` writes it as `directory/<program>` (mode 755). The banners come from `test_monitor`'s fixtures inside the script text.
7. Test `test_the_runner_starts_and_stops_xtb_and_crest`, at the end of the run list.

**Acceptance:**
- `test_the_runner_starts_and_stops_xtb_and_crest` passes:
  1. `find_program("xtb", <fake xtb>)` returns its realpath. A stand-in printing nothing on `--version` raises `RunError` with `is not xtb: its --version does not say so`. With no explicit path, an unset `ORCAMON_CREST` and a PATH without `crest`, it raises `crest not found: pass --crest PATH or set ORCAMON_CREST`.
  2. `start_program(<fake xtb>, d, "job", ["xtb", "job.xyz", "--opt", "-P", "4"], 0.5)` returns a pid with `returncode None`. `d/job.out` holds `"program call               : xtb job.xyz --opt -P 4"`, `"ENV OMP_NUM_THREADS=4"`, and `"ENV OMP_STACKSIZE=4G"` (the test unsets `OMP_STACKSIZE` for the call); `/proc/<pid>/comm` is `xtb`.
  3. `program_pids(d, "xtb", "job.xyz") == [pid]`. `write_pidfile(d, "job", pid, "xtb")` writes `d/job.xtb.pid`, and `recorded_alive(d, "job", "xtb") is True`. After `stop_tree([pid], 2.0)`, `program_pids` is `[]` and `recorded_alive` is False.
  4. The same for `crest` with `-T 2`: `job.out` holds `"ENV OMP_NUM_THREADS=2"`, and it is stopped.
- The existing pidfile and runner tests (≈7142, ≈7161, `test_the_runner_finds_orca_and_stops_what_it_started`) pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 784 `pass` lines; both `0 failure(s)`.

### RX5 — `run` and `stop` for an xtb or CREST job (D6)

**Why:** the agent starts and stops the person's xtb and CREST jobs with the same two commands, the same refusals and the same report as ORCA's.
**Depends on:** RX3, RX4.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `run` parser: `--xtb PATH` and `--crest PATH` (help: "the xtb (CREST) binary (default: $ORCAMON_XTB, else xtb on PATH)").
2. `cmd_run` for `xtb`/`crest` jobs (ORCA's path unchanged except the two JSON keys):
   - no job file → `UsageError(f"{job.label} has no {stem}.{program} job file: write one with orcamon derive --{program}")`;
   - the login node as for ORCA;
   - `runner.find_program`, with `RunError` → `UsageError`;
   - running when liveness is alive or queued, or `program_pids` (the job file's `tokens[1]`) is non-empty → `UsageError(f"{job.label} is already running: orcamon stop it first, if the person asks")`;
   - `check_command_job` errors printed and refused as ORCA's are (`orcamon check {label}` in the message), and warnings other than `output_exists` printed;
   - `<stem>.out` and `--rerun` as ORCA's;
   - `--dry-run` prints `f"would start: {binary} {shlex.join(tokens[1:])} in {dir}"`;
   - `start_program`; an exit within settle prints the tail and `f"{program} exited with status {code} within {settle:g} s; the output's last lines are above"` to stderr, exit 1;
   - `write_pidfile(..., program)`;
   - `f"started {job.label}: pid {pid}, {binary} {shlex.join(tokens[1:])}, output {out}"`;
   - focus with `job.file`.

   The JSON doc gains `"program"` and `"binary"` for every program (ORCA: `"orca"` and the ORCA path; xtb/CREST: `"orca": null`).
3. `cmd_stop` for `xtb`/`crest` jobs: the SLURM refusal as for ORCA. The roots are `program_pids(dir, program, tokens[1])` (no job file: `tokens[1]` from the log's `coordinate_file`, else `job.xyz`); none → `UsageError(f"{job.label} is not running: no {program} in {job.state.path} runs {coordinate}")`. Then ORCA's `stop_tree` and report.
4. Test `test_run_and_stop_an_xtb_or_crest_job`, at the end of the run list: `orcamon new` of `WATER_XYZ` (charge 0, mult 1) as the source; jobs derived with `--xtb "--opt"` and `--crest "--gfnff -T 2"`; every `run` passes `--xtb`/`--crest <fake>`, `--settle 0.5` and `--no-focus`; the test stops whatever it started.

**Acceptance:**
- `test_run_and_stop_an_xtb_or_crest_job` passes:
  1. `run x1 --xtb <fake>` exits 0. Stdout starts `"started x1: pid "` and contains `"job.xyz --opt --chrg 0 --uhf 0, output "`. `x1/job.xtb.pid` exists, and `ls --json` (`--liveness process`) gives `x1` `status == "running"` and `program == "xtb"`.
  2. A second `run x1` exits 2 with `is already running`.
  3. `stop x1` exits 0; afterwards `program_pids(x1, "xtb", "job.xyz") == []`.
  4. `run x1` again exits 2 with `job.out exists: --rerun`; `run x1 --rerun` exits 0, `x1/job.out.1` exists, and that run is stopped.
  5. A derived `--xtb "--opt FAKE_FAIL"` job: `run` exits 1, and stderr has `xtb exited with status 1 within 0.5 s`.
  6. The CREST job: `run c1 --crest <fake>` exits 0 with `"-T 2"` in the started line, and `stop c1` exits 0.
  7. On an xtb job found from a log alone (a dir with `xtb.out` = `XTB_OPT_LOG`), `run` exits 2 with `has no xtb.xtb job file: write one with orcamon derive --xtb`; and `run --dry-run` on a fresh derived job prints `would start: ` with no process started.
- `test_run_starts_orca_only_when_it_should` and `test_stop_ends_the_whole_run` pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 791 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — documentation and the person's try-out

### RX6 — README and the shipped skill

**Why:** a person and an agent must know how xtb and CREST jobs are written, held, run and stopped, and the agent must not invent arguments.
**Depends on:** RX5.
**Files:** `README.md`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. README, a section `## Running xtb and CREST` after `## Running and stopping`, covering:
   - the job file (D1);
   - `derive --xtb/--crest` and what orcamon adds (D2);
   - `--hold` and why it is `$constrain` (D3, with the measured `$fix` finding in one sentence);
   - the binaries and `ORCAMON_XTB`/`ORCAMON_CREST` (D4);
   - the environment (D5);
   - `check`/`run`/`stop` (D6);
   - that remote roots refuse them (D8).

   Re-paste the `--help` blocks of `derive` and `run` at `COLUMNS=90`, and add `program` and `binary` to the description of `run`'s JSON if the README has one.
2. `SKILL.md`, one paragraph:
   - the person names the program and its arguments, and the agent passes them as given to `orcamon derive SRC --xtb "…"`/`--crest "…"`, never composing method, solvent or thread flags itself;
   - `--hold` takes the person's group (the `as select` ranges of `orcamon view`);
   - run only when they say so, then `orcamon wait`, then `orcamon connectivity`.

   No fenced `orcamon` line.
3. Test `test_the_docs_describe_running_xtb_and_crest`, at the end of the run list.

**Acceptance:**
- `test_the_docs_describe_running_xtb_and_crest` passes:
  1. `README.md` contains `"## Running xtb and CREST"`, `"ORCAMON_XTB"` and `"$constrain"`.
  2. `skill.full_text(build_parser())` contains `"--xtb"`, `"--crest"` and `"--hold"`.
- The four skill tests pass.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 793 `pass` lines; both `0 failure(s)`.

### RX7 — the person relaxes and searches the bridged α-cyclodextrin `[HUMAN-GATE]`

**Why:** only the person runs the real programs, and only they can judge the relaxation and the conformer search.
**Depends on:** RX6.
**Gate:** Give the person these steps, run from `/home/madsr2d2/dev/orcamon` with `ORCAMON_XTB=~/xtb-6.7.1/bin/xtb` and `ORCAMON_CREST=~/crest-3.0.2/crest` exported. DIR is a directory of their choosing, and `acd_bridged` is the build from the previous plan's try-out (rebuild it with `orcamon new docs/plans/data/alpha_cd_5MTU.xyz --charge 0 --mult 1 --draft DIR/acd` and `orcamon build acd --at 5 38 --fragment '[*:1]C(=O)OCC(=O)COC(=O)[*:2]' --draft DIR/acd_bridged` if it is gone).
1. Ask the agent for a GFN2 relaxation in water, e.g. arguments `--opt --alpb water -P 8`. The agent runs `orcamon derive acd_bridged --xtb "<their arguments>" --draft DIR/acd_relax`, then `orcamon run`, `orcamon wait` and `orcamon connectivity acd_relax`. Expected: no bond formed or broken, and no ring leaves its chair.
2. If they want, a CREST search with the cyclodextrin held (atoms `0:115` in the built numbering): `orcamon derive acd_relax --crest "<their arguments, e.g. --gfnff --alpb water -T 8 -mquick>" --hold 0:115 --draft DIR/acd_crest`, then `orcamon run`. This can take a long time; `orcamon stop` ends it.

Then ask:
1. Did deriving, running and checking the relaxation go as you expected? Default: yes.
2. Was the CREST job, with its held cyclodextrin, what you would have written by hand? Default: yes, or not run.
3. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_RUN_XTB_CREST_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person what changed (one line per phase), the steps and the three questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the three answers.
- No file other than the progress file changed.

---

## Out of scope

1. Running a person's own launch script, and SLURM submission (`sbatch`) of xtb or CREST jobs.
2. Remote roots for any of this (D8).
3. Several xtb runs in one directory (namespaces) started by orcamon; a job file is one run per directory (stem `job`).
4. `$fix`, `$wall`, `$scan` or any other xcontrol block than D3's; a `--hold` that also pins the absolute position.
5. Validating the program's own arguments (a misspelled flag fails in the program, and the settle watch reports it).
6. A TUI key that derives or runs an xtb or CREST job.

## Progress template

```markdown
# orcamon — write, check, run and stop xtb and CREST jobs — Progress

Plan: `docs/plans/PLAN_ORCAMON_RUN_XTB_CREST.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RX1 a job file is a job | TODO | | | |
| RX2 check an xtb or CREST job | TODO | | | |
| RX3 derive --xtb/--crest, --hold | TODO | | | |
| RX4 finding, starting, stopping | TODO | | | |
| RX5 run and stop | TODO | | | |
| RX6 README and skill | TODO | | | |
| RX7 the person runs it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 766 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
