# orcamon — fixes from the review run's review, and file rows in the job list (RF1–RF9)

**Written:** 2026-10-06. **Verified against:** `master` at `245c9ed`. Both suites were run there: 509 and 830 passes, 0 failures. These were read at that commit: `core/cresttoml.py` (`toml_input`, `write_crest_job`), `core/crestlog.py` (`CrestState._process`, `crest_input`), `core/paths.py` (`path_summary`), `core/job.py` (`refresh`, `_newest_program_age`), `core/status.py` (`no_log_status`), `cli/commands.py` (`cmd_run`'s early-exit branch, `_energies_path`'s footer, `cmd_input`), `tests/test_orcamon.py` (`_FAKE_CREST`, `_fake_program`), and `src/orcamon/skill/SKILL.md` and `editing.md`. The faults were reproduced by reading real CREST 3.0.2 runs (methanol and water, scratch directory, 2026-10-06) with orcamon at `245c9ed`.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_REVIEW_FIXES_PROGRESS.md` (template at the end).

Reading real CREST runs after the RV plan showed six faults:
- a protonation or deprotonation run reports the charge of its products (+1 or -1) as the job's charge;
- `orcamon run` exits 1 ("exited with status 0") when CREST finishes normally inside the start-up watch;
- a second TOML file beside a finished CREST run becomes a job that reads `stopped`;
- a finished screen's summary says "initial optimization" instead of what it found, and `energies` calls its structures conformers;
- `--solvent` is written into the TOML unquoted;
- three skill sentences point at sections that moved to another file, and SKILL.md's contents list is out of order.

This plan fixes them, and then makes the TUI's job list name the file each job is read from (`job.out`, `job.inp`, `job.toml`, …) instead of only its directory, which the person asked for after the review.

**The goal a deviation must still meet:** orcamon says the charge the person asked for, a run that ended well is never reported as a failure, and a job file nobody ran never reads `stopped`. No existing JSON key set changes, and no test or agent starts the real CREST, xtb or ORCA.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself (rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, edits | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py 2>&1 \| tail -1` | `0 failure(s)` (509 passes) | ~5 s |
| CLI, TUI, skill | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| tail -1` | `0 failure(s)` (830 passes) | ~2.5 min |
| pass count | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| grep -c '^  pass'` (same for `test_monitor.py`) | 830 (509) | as above |

`test_orcamon.py` takes longer than opencode's default two-minute bash timeout: give that call a 600000 ms timeout. Every task runs both suites. A manual run of `orcamon` sets `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` to fresh directories under `/tmp`.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a test the task does not name under "Named test changes" fails and fixing it would need its assertion changed;
- a fact in § Facts is wrong in a way that changes a task's design (a line number that moved is not that: find the code by its name);
- a task would need behaviour of the real CREST that § Facts does not record;
- a change would alter an existing JSON document's key set or `REPORT_SCHEMA`.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never touch `e2e_acd/`. It holds the person's real CREST run, still running, whose result their thesis needs. It is excluded from git (`.git/info/exclude`).
- Never start the real ORCA, CREST or xtb, and never signal a process a test did not start; tests use `_fake_orca` and `_fake_program`.
- Never run `orcamon skill install` (it writes the person's `~/.claude`); never push; never edit a file under `docs/plans/` other than the progress file.
- Never define the same top-level name in both test files; never put an `orcamon …` line in a fenced block in a skill file.

## Scope

**In scope:** RF1–RF9 below.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | A CREST TOML job's charge is its first level's `chrg` (or `charge`), else 0 — CREST's default. The `Molecular charge` lines in the log are never used for a TOML job: a protonation or deprotonation run prints only its products' charge. | planner, 2026-10-06 |
| D2 | A command-line CREST run with `--protonate` or `--deprotonate` takes its charge from `--chrg`, else 0; its log's charge lines and `.CHRG` are not used. Every other command-line run keeps today's order (log, `--chrg`, `.CHRG`, 0). | planner, 2026-10-06 |
| D3 | `orcamon run` exits 0 when the program exits with status 0 inside `--settle` AND the job then reads `finished`; the text says so and names `orcamon show`. Any other early exit keeps today's exit 1 and message. The JSON document keeps its keys (`exited` and `tail`, as today). | planner, 2026-10-06 |
| D4 | A job whose job file (`<stem>.toml`, `.crest`, `.xtb`) exists and which has no log of its own ignores every program file that is not newer than that job file: such files belong to an earlier run, and a job file written after them has not run. | planner, 2026-10-06 |
| D5 | A finished protonation, deprotonation or tautomer screen reports the structure count and file of the last `structure ΔE(kcal/mol) Etot(Eh)` table CREST printed before renaming the result to `protonated.xyz`, `deprotonated.xyz` or `tautomers.xyz`; its energy is that table's first `Etot` (the lowest), labelled `lowest structure`. | planner, 2026-10-06 |
| D6 | `--solvent` is written as a TOML basic string with `json.dumps` (TOML accepts JSON's string escapes), so any name is a valid file. | planner, 2026-10-06 |
| D7 | The skill's three stale references are reworded word for word as RF6 gives; the person reinstalls the skill afterwards (`orcamon skill install`). | planner, 2026-10-06 |
| D8 | The job list names the file each job is read from: every job is a leaf row whose text is that file's name, under a folder row for its directory (`▾ acd_crest/` then `job.out`). The person chose this layout over a suffix or a column. | user, 2026-10-06 |
| D9 | The file named is the one being read: the log once there is one (`job.out`, `crest.out`, `slurm-7.out`), else the input or job file (`job.inp`, `job.toml`, `job.crest`, `job.xtb`), else the file a log-less run's geometry is drawn from (`crest_best.xyz`), else `-`. It changes from `job.inp` to `job.out` when the run starts. | user, 2026-10-06 |
| D10 | A job's own folder (the folder row directly above its file row) starts open and opens when the job is first discovered; every other fold rule (D2: folders above a job that needs a look start open, the rest closed; `E`/`W`; the person's folds) is unchanged. While a folder that directly holds a file row is open, its status cell is empty (the file row says the status); closed, it counts as every folder does. | planner, 2026-10-06 |
| D11 | Row keys do not change: a job row's key is still its label, a folder row's still `dir:<path>`. Folder paths are now prefixes of a job's tree path `<directory label>/<file>` (D7's merging still applies, and a file row never merges). | planner, 2026-10-06 |

## Facts (verified 2026-10-06)

- **Charge today.** `cresttoml.toml_input(doc, log_charge=None)` (`core/cresttoml.py:140`) uses the first level's `chrg`/`charge`, else `log_charge`, else 0. Its callers are `crestlog.crest_input` (`core/crestlog.py:398`, passes `state.log_charge`) and `cmd_input` (`cli/commands.py:2506`, passes `getattr(job.state, "log_charge", None)`). `CrestState.log_charge` is set by every ` :   Molecular charge    : N` line (`crestlog.py:161`; last wins). The command-line branch of `crest_input` (`crestlog.py:400-406`) uses `state.log_charge`, then `--chrg`, then `.CHRG`, then 0; `_run_types(tokens)` gives `["Conformers", …, "Protonate"]` for `--protonate`.
- **Measured:** a real `runtype = "protonate"` run on neutral methanol with no `chrg` key printed ` :   Molecular charge    : 1` three times and no other charge line; orcamon showed `charge +1`, `orcamon check` said charge 0. A `deprotonate` run printed only ` :   Molecular charge    : -1` and orcamon showed `charge -1`.
- **Run's early exit** (`cli/commands.py:1999-2008`): `if code is not None:` stores `doc["exited"] = code`, prints the tail (or the JSON), prints `orcamon: {name} exited with status {code} within {args.settle:g} s; the output's last lines are above` to stderr and returns `EXIT_JOB_BAD`, whatever the code. `name` is `"ORCA"` or the program (`crest`, `xtb`). `out` (computed earlier in `cmd_run`) is the output path; for a non-ORCA program it is `job.state.path / f"{stem}.out"`. `_load(args, arg)` (`commands.py:194`) resolves and refreshes a job. Tests assert `ORCA exited with status 1 within 0.5 s` (`test_orcamon.py:7278`) and `xtb exited with status 1 within 0.5 s` (`:10387`). Measured: a real CREST `ancopt` of water finished in 0.017 s; `orcamon run` exited 1 with no pid while `wait`/`show` then said finished.
- **The CREST stand-in** `_FAKE_CREST` (`test_orcamon.py:307`) prints the banner, ` Command line input:`, ` $ crest <args>`, two `ENV` lines, then: `FAKE_FAIL` in its arguments → prints ` CREST terminated abnormally.` and exits 1; otherwise it sleeps 60 s (`FAKE_STUBBORN` ignores SIGTERM). A TOML job's only argument is `job.toml`, so words in the arguments cannot steer it.
- **No-log status.** `Job.refresh` (`core/job.py`) computes `self.status = no_log_status(liveness, self._newest_program_age(now), quiet_after)` when `program != "orca"` and the state has no log. `no_log_status` (`core/status.py:94`): alive → RUNNING, queued → QUEUED, `newest_age is None` → NOT_RUN, unknown liveness → RUNNING/QUIET by age, else STOPPED. `_newest_program_age` (`job.py:187`) takes the newest mtime over `program_files(path, program, namespace)`. Measured: a copy of a finished run's `job.toml` saved as `echo.toml` in the same directory became a job `…/echo` reading `stopped` with the `no_log` flag.
- **`path_summary`** (`core/paths.py:300`), CREST branch: `conformer_count` set → `("ensemble   N conformers…", "N conformers…")`; else the stage from `crest_progress(state)` → `("CREST      <stage>", "<stage>")`. A finished screen has no conformer count, and its last stage is `initial optimization`.
- **A screen's end, measured** (protonate on methanol; deprotonate and tautomerize end the same way):

  ```
   written to file <unique.xyz.sorted>

   structure      ΔE(kcal/mol)                 Etot(Eh)
           1            0.0000            -8.2566672300

  > Sorted file was renamed to protonated.xyz
  > All other temporary protonate_*.xyz files are removed by default.
  ```

  Earlier stages print the same table and rename to `protonate_1.xyz` etc.; only the last rename names `protonated.xyz`. The deprotonate run's last table had 2 rows (Etot -1.7531691900 and -1.6194968900) before `> Sorted file was renamed to deprotonated.xyz`; the tautomerize run's had 1 row (-8.2261181900) before `tautomers.xyz`.
- **The energies footer** (`cli/commands.py:514-516`): `{"irc": "dE from the TS", "neb": "dE from image 0", "ensemble": "dE from the lowest conformer"}[view.kind]`. Screen points are labelled `structure N` (RV9); conformer points `conformer N`. `test_orcamon.py:8945` asserts `dE from the lowest conformer` for a conformer ensemble.
- **Solvent** (`cresttoml.py:214`): `lines.append(f'alpb = "{solvent}"')`. `tomllib` is available (Python ≥ 3.11).
- **Skill text** (`src/orcamon/skill/`):
  - `SKILL.md` lines 20-28: `## Contents` then `- Start here`, `- Status`, `- Attention flags`, `- Waiting`, `- Working beside a person`, `- Other rules`, `- Read next`; the file's headings are in the order `## Read next` (line 151) then `## Other rules` (line 170).
  - `SKILL.md` lines 107-108: `Never loop \`sleep\` and \`tail\` against the output. The conditions are listed` / `in the reference below. \`--until change\` returns on a new status or a new`.
  - `SKILL.md` line 183: `  and says so when it could not decide. See \`--liveness\` in the reference.`
  - `editing.md` lines 53-54: `overwritten). It needs an explicit \`--yes\`, and the ask rule above applies:` / `ask the person before replacing the seed.`
  - `test_the_skill_follows_the_authoring_guide` checks, among others, that no file other than SKILL.md contains a markdown link to a `.md` file.

- **The job list today** (`src/orcamon/tui/jobtree.py`, pure, no Textual): `Row(key, text, depth, job, folder, is_open)` (frozen dataclass); `_tree(labels)` builds a trie of the labels' `/`-parts, then `_merge` joins a chain of pure folders with a single pure-folder child into one node (`b/c`); `folders(labels)`, `build_rows(labels, open_folders, width=40)`, `ancestors(label, labels)`, `_cut(text, width)` (cut to `width - 1` and `…`). A job whose label is a prefix of another job's label is "a job that folds" (marker, no slash). Row text: a job leaf `"  " * depth + "  " + name`; a folder `"  " * depth + marker + name + "/"` (marker `▾ ` open, `▸ ` closed); a folding job the same without the slash.
- **Labels** (`core/discovery.py`): a job's label is its directory relative to the root (`"."` for the root itself); when the directory holds more than one job it is `<dir>/<stem>` (or `<stem>` at the root) — `label_for`, `_join`. A directory outside the root keeps its path as label.
- **The app's uses of `jobtree`** (`tui/app.py`): `on_mount` (initial folds: `jobtree.ancestors(self.jobs[0].label, labels)`), `_select_label` (`ancestors`), `_restore_cursor` (`ancestors(path, labels)` where `path` is a job label or a folder path with `dir:` stripped), `_rebuild_rows` (`build_rows([job.label …], self.open_folders, self._job_col_width())`), `open_all_folders` (`folders(labels)`), `_decide_folds` (`ancestors` of every job that needs a look and of the selected job), `_jobs_under(folder)` (`job.label.startswith(folder + "/")`), `_row_cells` (a folder row's cell is `_folder_status(self._jobs_under(row.folder), palette)`), `_apply_discovery` (appends new jobs, then `_rebuild_rows()`), `_apply_scan` (writes each shown job's status cell; never rebuilds rows).
- **Job files and logs** (`core/job.py`, `core/parser.py`): `JobState.log_path()` is `<stem>.out` for ORCA and `path / log_name` (or None) for another program; `JobState.has_out` is True once the log was read; `Job.inp_path` is `<stem>.inp`; `commandjob.job_file(dir, stem, program)` names `<stem>.toml`/`.crest`/`.xtb`; `Job.file_geometry.source` is a bare file name (`crest_best.xyz`) for a log-less run's drawn file.
- **Tests that assert the job table's keys, texts or positions** (they change in RF8): `test_the_job_tree_rows` (`test_monitor.py:2241`), `test_the_job_tree_folds` (`test_orcamon.py:1930`; its tree is jobs `top`, `b/c/deep`, `a/ok` made by `_water_job` — `job.inp` + `job.out` — and a failed `a/bad` with `job.inp` + `job.out`; discovery order `a/bad`, `a/ok`, `b/c/deep`, `top`; its first check today expects keys `["dir:a", "a/bad", "a/ok", "dir:b/c", "top"]`), `test_a_fold_keeps_the_last_job_selected` (`test_orcamon.py:3107`; jobs `aa` and `b/x`; it needs a job row at row 0). `test_the_job_list_is_name_and_status` reads cells by key (`top`, `a/bad`, `dir:a`) and is expected to pass unchanged.
- **README** lines 179-181 (folder rows' counts) and 264-266 (`The job list is a tree: folders holding a job that needs a look start open …`); **SKILL.md** line 130 (`job list is a tree whose closed folders still count what needs a look,`).

## Conventions

- New tests are top-level `def test_…()` functions with a one-line heading print and `check(name, condition, detail)` calls, added to the explicit run list at the bottom of their file. Core/parser tests go in `test_monitor.py`; CLI tests in `test_orcamon.py`.
- CLI errors are `UsageError` (exit 2). Messages and file contents in this plan are exact.
- No network in any task.

---

# Phase 1 — CREST correctness

### RF1 — A CREST job's charge is the one it was asked for

**Why:** a protonation run on a neutral molecule shows `charge +1`, a deprotonation `charge -1` — the log's only charge lines are the products' (§ Facts, Charge today; D1, D2).
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`, `src/orcamon/core/crestlog.py`, `src/orcamon/cli/commands.py`, `tests/test_monitor.py`.

**Do:**
1. `cresttoml.toml_input(doc)`: remove the `log_charge` parameter; the charge is the first level's `chrg` (or `charge`) when it is an int, else 0. Update the docstring's last sentence to: "A missing charge is CREST's default, 0; the log's `Molecular charge` lines are never used, because a protonation or deprotonation run prints only its products' (D1)."
2. Update both callers: `crestlog.crest_input` (`return cresttoml.toml_input(doc)`) and `cmd_input` (`cresttoml.toml_input(doc)`).
3. In `crest_input`'s command-line branch, compute `run_types = _run_types(tokens)` before the charge. When `"Protonate"` or `"Deprotonate"` is in `run_types`, the charge is `_int_value_after(tokens, "chrg")`, else 0 (no log, no `.CHRG`); otherwise keep today's order. Pass the same `run_types` to the `JobInput`. Add one sentence to the docstring saying so (D2).
4. Add `test_a_screen_keeps_its_asked_charge` to `test_monitor.py` and its run list, feeding `CrestState`s (built as `test_a_toml_crest_run_is_read` builds them) and calling `crest_input`:
   - a TOML-driven protonation: lines ` Command line input:`, ` $ /opt/crest/crest job.toml`, an echo block of `input = "job.xyz"`, `runtype = "protonate"`, `threads = 4`, `[calculation]`, `[[calculation.level]]`, `method = "gfnff"` (no `chrg`), then ` :   Molecular charge    : 1` → `charge == 0` and `mult == 1`;
   - a command-line deprotonation: ` $ crest mol.xyz --deprotonate --gfnff` then ` :   Molecular charge    : -1` → `charge == 0`;
   - a command-line conformer search: ` $ crest mol.xyz --gfn2` then ` :   Molecular charge    : -1` → `charge == -1` (today's rule kept).

**Named test changes:** none.

**Acceptance:**
- `grep -n "log_charge" src/orcamon/core/cresttoml.py src/orcamon/cli/commands.py` prints nothing.
- `test_a_screen_keeps_its_asked_charge`: 3 checks pass; `test_a_toml_crest_run_is_read` and `test_a_crest_log_is_read` pass unchanged.
- Both suites: `0 failure(s)`, test_monitor 512, test_orcamon 830.

### RF2 — `run` exits 0 when the program finished well inside the start-up watch

**Why:** a small CREST job finishes in milliseconds; `orcamon run` then exits 1 saying "crest exited with status 0", and an agent reports a failure that did not happen (§ Facts, Run's early exit; D3).
**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `cmd_run`'s `if code is not None:` branch, before today's code: when `code == 0`, reload the job with `done = _load(args, str(out))` (wrapped in `try/except UsageError`: on an exception, fall through to today's code). If `done.status is Status.FINISHED`:
   - JSON: emit `doc` (which already holds `exited` and `tail`) and return `EXIT_OK`;
   - text: print the tail lines as today, then print to stdout `f"{name} finished within {args.settle:g} s: orcamon show {job.label} has the result"`, and return `EXIT_OK`.
   No pid file is written (the process is gone).
2. Every other case (non-zero code, or code 0 without `finished`) keeps today's text, stderr line and exit 1.
3. In `_FAKE_CREST`, right after the two `ENV` prints, add: for each argument ending in `.toml` that names a readable file in the working directory, if its text contains `FAKE_DONE`, print ` CREST terminated normally.` and `sys.exit(0)`; if it contains `FAKE_QUIET`, `sys.exit(0)` without printing anything more.
4. Add `test_run_reports_a_quick_finish` to `test_orcamon.py` and its run list. Make a source with `new` from `WATER_XYZ`, then two jobs with `derive src --crest ancopt --method gfnff --threads 2 --draft DIR --no-focus`; append the line `# FAKE_DONE` to the first `job.toml` and `# FAKE_QUIET` to the second. Run each with `run DIR --crest <fake> --settle 2 --no-focus` (the fake from `_fake_program`). Checks:
   - the first exits 0 and its stdout contains `crest finished within 2 s: orcamon show `;
   - the second exits 1 and its stderr contains `crest exited with status 0 within 2 s`;
   - `run --json` on a third `FAKE_DONE` job exits 0 with `doc["exited"] == 0`.

**If unsure:** if `_load(args, str(out))` resolves to a different job than the one run (a directory with two jobs), compare `done.label` with `job.label` and fall through to today's code when they differ; report it.

**Named test changes:** none (`:7278` and `:10387` assert exit status 1, which is unchanged).

**Acceptance:**
- `test_run_reports_a_quick_finish`: 3 checks pass.
- Both suites: `0 failure(s)`, test_monitor 512, test_orcamon 833.

### RF3 — A job file written after a run's files has not run

**Why:** a copy of a finished run's `job.toml` in the same directory reads `stopped` with `no_log`: the other run's files are counted as its own (§ Facts, No-log status; D4).
**Depends on:** none.
**Files:** `src/orcamon/core/job.py`, `tests/test_orcamon.py`.

**Do:**
1. In `Job._newest_program_age(now)`: when the job has no log and its job file exists (`job_file(self.state.path, self.state.stem, self.state.program)` is a file — for ORCA this method is not called), skip every program file whose `st_mtime` is not greater than the job file's `st_mtime`. Add a sentence to the docstring: "Files no newer than the job's own job file belong to an earlier run: a job file written after them has not run (D4)."
2. Add `test_a_newer_job_file_has_not_run` to `test_orcamon.py` and its run list. In a temporary root, directory `d`: `job.xyz` (`WATER_XYZ`), `crest_best.xyz` and `crest_conformers.xyz` (any one-frame XYZ text), and `job.toml` (the RV8 TOML from `PLAN_ORCAMON_REVIEW.md`, `runtype = "ancopt"`, method gfnff). Set the two `crest_*` files' mtime to now − 600 s and `job.toml`'s to now − 60 s with `os.utime`. Checks with `orcamon --root ROOT --liveness process --no-cache ls --json`:
   - the job reads `not run` and its flags do not include `no_log`;
   - after `os.utime` makes the two `crest_*` files now − 10 s (newer than the job file), it reads `stopped` with the `no_log` flag (today's behaviour).

**If unsure:** if an existing test builds a job file and program files without setting times and expects `stopped`, the files are written after the job file and stay newer — the test should pass; if it fails, stop and report its name.

**Named test changes:** none.

**Acceptance:**
- `test_a_newer_job_file_has_not_run`: 2 checks pass.
- Both suites: `0 failure(s)`, test_monitor 512, test_orcamon 835.

### RF4 — A finished screen says what it found

**Why:** `ls` and `show` report a finished protonation, deprotonation or tautomer screen as `initial optimization`, and `energies` ends with "dE from the lowest conformer" for structures (§ Facts, path_summary, A screen's end; D5).
**Depends on:** none.
**Files:** `src/orcamon/core/crestlog.py`, `src/orcamon/core/paths.py`, `src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `CrestState` gets fields `screen_file: str | None = None`, `screen_count: int | None = None`, and private `_table: list = field(default_factory=list)` (Etot values of the table being read) and `_in_table: bool = False`, declared the way its existing fields are.
2. In `_process`: a line matching `^\s*structure\s+ΔE\(kcal/mol\)\s+Etot\(Eh\)\s*$` sets `_in_table = True` and `_table = []`; while `_in_table`, a line matching `^\s+(\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$` appends `float(group 3)`, and any other line sets `_in_table = False` (then is processed normally). A line matching `^> Sorted file was renamed to (protonated\.xyz|deprotonated\.xyz|tautomers\.xyz)\s*$` sets `screen_file` to the name, `screen_count = len(self._table)`, and, when `_table` is non-empty, `final_energy = self._table[0]` and `final_energy_label = "lowest structure"`.
3. In `paths.path_summary`'s CREST branch, after the conformer-count case and before the stage case: when `state.screen_count is not None`, return `(f"structures {n} in {state.screen_file}", f"{n} structures")`.
4. In `_energies_path`'s footer, use `"dE from the lowest structure"` instead of the conformer text when `view.kind == "ensemble"` and `view.points` and `view.points[0].label.startswith("structure")`.
5. Add `test_a_screen_counts_its_structures` to `test_monitor.py` and its run list: a `CrestState` fed the protonate block from § Facts (preceded by an earlier table of 2 rows that renames to `protonate_3.xyz`) has `screen_file == "protonated.xyz"`, `screen_count == 1`, `final_energy == -8.25666723`; a state fed the deprotonate end (2 rows, -1.7531691900 and -1.6194968900, renamed to `deprotonated.xyz`) has `screen_count == 2`, and `path_summary(state) == ("structures 2 in deprotonated.xyz", "2 structures")`.
6. Add `test_a_finished_screen_reads_as_one` to `test_orcamon.py` and its run list: a directory with `job.xyz` (`WATER_XYZ`), `job.toml` (`runtype = "deprotonate"`, method gfnff), `job.out` (banner line, ` Command line input:`, ` $ crest job.toml`, the deprotonate end above, ` CREST terminated normally.`) and a two-frame `deprotonated.xyz` (2 atoms each, comments `  -1.75316919  1.0` and `  -1.61949689  1.0`). Checks: `orcamon ls` prints the job's row containing `2 structures`; the last line of `orcamon energies JOB` is `dE from the lowest structure`.

**Named test changes:** none (`:8945` is a conformer ensemble and keeps its footer).

**Acceptance:**
- `test_a_screen_counts_its_structures`: 3 checks; `test_a_finished_screen_reads_as_one`: 2 checks.
- Both suites: `0 failure(s)`, test_monitor 515, test_orcamon 837.

### RF5 — `--solvent` is written as a valid TOML string

**Why:** `alpb = "{solvent}"` breaks the file for a name holding a quote or a backslash (D6).
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`, `tests/test_orcamon.py`.

**Do:**
1. In `write_crest_job`, write the solvent line as `f"alpb = {json.dumps(solvent)}"` (import `json` at module level). For `water` this is still `alpb = "water"`, so the RV11 text test is unchanged.
2. Add one check to `test_derive_writes_a_crest_job`: `derive diol --crest imtd-gc --method gfnff --threads 2 --solvent S --draft x9 --no-focus`, with S the Python string `'a"b\\c'` (a, double quote, b, backslash, c) passed as one argv element to `_orcamon`, exits 0 or 1 (the check may warn or err on other grounds — accept either), and `tomllib.loads((root / "x9" / "job.toml").read_text())["calculation"]["level"][0]["alpb"] == 'a"b\\c'`.

**Named test changes:** `test_derive_writes_a_crest_job` gains 1 check.

**Acceptance:**
- Both suites: `0 failure(s)`, test_monitor 515, test_orcamon 838.

---

# Phase 2 — Skill text

### RF6 — The skill's references and contents agree with its files

**Why:** after the split, SKILL.md's contents list is out of order and three sentences point at "the reference below", "the reference" and "the ask rule above", which are now in other files (§ Facts, Skill text; D7).
**Depends on:** none.
**Files:** `src/orcamon/skill/SKILL.md`, `src/orcamon/skill/editing.md`.

**Do:**
1. In `SKILL.md`'s `## Contents`, put `- Read next` before `- Other rules` (the file's order).
2. In `SKILL.md`, replace `The conditions are listed\nin the reference below.` with `The conditions are listed\nin reference.md.` (keep the line break where it is; the rest of both lines unchanged).
3. In `SKILL.md`, replace `See \`--liveness\` in the reference.` with `See \`--liveness\` in reference.md.`
4. In `editing.md`, replace `It needs an explicit \`--yes\`, and the ask rule above applies:\nask the person before replacing the seed.` with `It needs an explicit \`--yes\`: ask the person before replacing the seed,\nand never pass \`--yes\` without their explicit yes.`

**Named test changes:** none.

**Acceptance:**
- `grep -n "reference below\|in the reference\.\|rule above" src/orcamon/skill/*.md` prints nothing.
- `sed -n '/^## Contents/,/^## Start here/p' src/orcamon/skill/SKILL.md` lists `- Read next` before `- Other rules`.
- `test_the_skill_follows_the_authoring_guide`, `test_the_skill_examples_run` and `test_the_skill_names_every_command` pass.
- Both suites: `0 failure(s)`, test_monitor 515, test_orcamon 838.

---

# Phase 3 — The job list names its files

### RF7 — Every job knows the file it is read from

**Why:** the job list is to name the file each job is read from (D8, D9); the job must be able to say which file that is.
**Depends on:** RF3.
**Files:** `src/orcamon/core/job.py`, `tests/test_monitor.py`.

**Do:**
1. Add a property `Job.shown_file -> str` with the docstring "The file the job list names for this job (D9): its log once there is one, else its input or job file, else the file a log-less run is drawn from, else `-`." Rules, in order:
   - ORCA: `self.state.log_path().name` when `self.state.has_out`, else `self.inp_path.name`;
   - another program: `self.state.log_name` when it is set; else `job_file(self.state.path, self.state.stem, self.state.program).name` when that path is a file; else `self.file_geometry.source` when `self.file_geometry` is not None and its source contains no space; else `"-"`.
2. Add `test_a_job_names_the_file_it_is_read_from` to `test_monitor.py` and its run list. Build and refresh Jobs (`Job.from_ref(JobRef(path, stem, label), root)`, `refresh(Liveness(None, "mtime"))`, using `discover` where a ref with a log is needed) and check `shown_file`:
   1. an ORCA directory with only `job.inp` (`DIMER_QMXTB_INP`) → `"job.inp"`;
   2. the same with a `job.out` holding a few lines of any ORCA output fixture → `"job.out"`;
   3. a directory with `job.xyz` (`WATER_XYZ`) and a CREST `job.toml` (the RV8 TOML) and no log → `"job.toml"`;
   4. a directory with `slurm-7.out` holding `XTB_OPT_LOG` (an xtb run found by its log, through `discover`) → `"slurm-7.out"`;
   5. a directory with only a one-frame `crest_best.xyz` (a log-less CREST run, through `discover`) → `"crest_best.xyz"`.

**If unsure:** if case 4 or 5 needs other files for `discover` to find the run, copy what `test_xtb_and_crest_runs_are_jobs` writes for the same case and report it.

**Named test changes:** none.

**Acceptance:**
- `test_a_job_names_the_file_it_is_read_from`: 5 checks pass.
- Both suites: `0 failure(s)`, test_monitor 520, test_orcamon 838.

### RF8 — The job list is a tree of folders and files

**Why:** the list names a job by its directory only; the person cannot see whether a row is an input, a log, a CREST job file or a run found by its `.xyz` (D8-D11).
**Depends on:** RF7.
**Files:** `src/orcamon/tui/jobtree.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `tui/jobtree.py`, change every public function to take `entries: list[tuple[str, str]]` — `(label, tree_path)` — instead of `labels`. The trie is built from the tree paths; the node a tree path ends at is a leaf carrying `job = label` (a leaf never has children and never merges; `_merge` is otherwise unchanged). Give `Row` a new last field `holds_file: bool = False`.
   - `build_rows(entries, open_folders, width=40)`: a leaf row is `Row(label, _cut("  " * depth + "  " + leaf_name, width), depth, label, None, False)`; a folder row is `Row("dir:" + path, _cut("  " * depth + marker + name + "/", width), depth, None, path, is_open, holds_file)` with `holds_file` True when at least one direct child is a leaf. Remove the "job that folds" branch: a job is always a leaf.
   - `folders(entries)`: every folder path after merging, in tree order.
   - `ancestors(label, entries)`: the folder paths, outermost first, that are prefixes (`path + "/"`) of that label's tree path.
   - `folder_ancestors(path, entries)`: the folder paths strictly above the folder `path`, outermost first.
   - `own_folder(label, entries) -> str | None`: the last of `ancestors(label, entries)`, or None at the top level.
   Update the module docstring and `build_rows`' docstring to say that a job is the file it is read from, under its directory's folder.
2. In `tui/app.py`, add `MonitorApp._tree_entries(self) -> list[tuple[str, str]]`: for each job, `dir_label` is `job.label` when no other job in `self.jobs` has the same `state.path`, else `job.label.rsplit("/", 1)[0]` when the label holds a `/`, else `"."`; the tree path is `job.shown_file` when `dir_label == "."`, else `f"{dir_label}/{job.shown_file}"`. When two entries would have the same tree path, the second gets `f"{tree_path} [{job.state.stem}]"`. Store the result as `self._tree_paths = {label: tree_path}` and the shown files as `self._tree_files = {label: job.shown_file}` each time it is built.
3. Replace every `jobtree` call listed in § Facts ("The app's uses of jobtree") with the entry form, built once per call site with `self._tree_entries()`; `_restore_cursor` uses `folder_ancestors` for a `dir:` key and `ancestors` for a job key. `_jobs_under(folder)` counts a job when `self._tree_paths.get(job.label, "").startswith(folder + "/")`.
4. Folds (D10): `on_mount`'s initial set also holds `own_folder` of the first job; `_decide_folds` also opens `own_folder` of every job; `_apply_discovery` opens `own_folder` of each new job before it rebuilds. `_row_cells` returns `(Text(""),)` for a folder row that `is_open` and `holds_file`; otherwise unchanged.
5. In `_apply_scan`, after the loop: when any job's `shown_file` differs from `self._tree_files.get(job.label)` (a job started and gained its log), call `self._rebuild_rows()` once.
6. Rewrite `test_the_job_tree_rows` (`test_monitor.py`) for entries, keeping its intents, with exactly these checks (`E = [("a/bad", "a/bad/job.out"), ("a/ok", "a/ok/job.out"), ("b/c/deep", "b/c/deep/job.inp"), ("top", "top/job.out")]`, `rows(...)` as today returning `(key, text)`):
   1. `rows(E, {"a"}) == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▸ bad/"), ("dir:a/ok", "  ▸ ok/"), ("dir:b/c/deep", "▸ b/c/deep/"), ("dir:top", "▸ top/")]`;
   2. `rows(E, {"a", "a/bad", "b/c/deep"}) == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▾ bad/"), ("a/bad", "      job.out"), ("dir:a/ok", "  ▸ ok/"), ("dir:b/c/deep", "▾ b/c/deep/"), ("b/c/deep", "    job.inp"), ("dir:top", "▸ top/")]`;
   3. `rows(E, set()) == [("dir:a", "▸ a/"), ("dir:b/c/deep", "▸ b/c/deep/"), ("dir:top", "▸ top/")]`;
   4. a job in the root itself: `rows([(".", "job.out"), ("w", "w/job.inp")], {"w"}) == [(".", "  job.out"), ("dir:w", "▾ w/"), ("w", "    job.inp")]`;
   5. a job directory that holds another job's directory: `rows([("x", "x/job.out"), ("x/y", "x/y/job.out")], {"x", "x/y"}) == [("dir:x", "▾ x/"), ("x", "    job.out"), ("dir:x/y", "  ▾ y/"), ("x/y", "      job.out")]`;
   6. two jobs in one directory: `rows([("d/job", "d/job.out"), ("d/echo", "d/echo.toml")], {"d"}) == [("dir:d", "▾ d/"), ("d/job", "    job.out"), ("d/echo", "    echo.toml")]`;
   7. `jobtree.ancestors("a/bad", E) == ["a", "a/bad"]`, `jobtree.ancestors("b/c/deep", E) == ["b/c/deep"]`, `jobtree.folders(E) == ["a", "a/bad", "a/ok", "b/c/deep", "top"]`, `jobtree.own_folder("top", E) == "top"`, `jobtree.folder_ancestors("a/bad", E) == ["a"]`, and the `holds_file` of the `dir:a/bad` row in check 2 is True and of `dir:a` False;
   8. `jobtree.build_rows([("a/" + "n" * 50, "a/" + "n" * 50 + "/job.out")], {"a"}, width=20)[1].text == "  ▸ " + "n" * 15 + "…"`.
7. Update the TUI tests that assert the old keys (§ Facts) to the new layout, keeping each check's intent and its name:
   - `test_the_job_tree_folds`: after the first full scan the keys are `["dir:a", "dir:a/bad", "a/bad", "dir:a/ok", "a/ok", "dir:b/c/deep", "b/c/deep", "dir:top", "top"]`, `dir:a`'s status is `1 fail`, `dir:a/bad`'s and `dir:b/c/deep`'s are empty (open folders holding a file), and `str(table.get_cell("a/bad", "job"))` is `"      job.out"`; after `W` the keys are `["dir:a", "dir:b/c/deep", "dir:top"]`; after `E` they are the first list again. Rework the `l`/`h`/`enter` steps to act on `dir:b/c/deep` and `b/c/deep` with the same meanings (open a closed folder, step into its first row, step out, close it, fold with enter). In the discovery step, a new `b/c/later` splits the merged folder: after `E`, `"dir:b/c"`, `"dir:b/c/deep"`, `"b/c/deep"`, `"dir:b/c/later"`, `"b/c/later"` appear in that order.
   - `test_a_fold_keeps_the_last_job_selected`: add a job in the root directory itself (`job.inp` + `job.out` written directly into `root`, label `.`) so that row 0 is a job's file row; select `b/x`, press `k` (onto `dir:b/x`), press `enter`; then the keys are `[".", "dir:aa", "dir:b", "dir:b/x"]` or, if `.` sorts after `aa` in discovery, the same set in discovery order — report the order — with the cursor on `dir:b/x` and `selected_label == "b/x"`.
   - Any other test that fails ONLY because it names an old job-table key, row text or row index: update that expected value to the new layout, keep the check, and list the test in the progress file.
8. Add `test_the_job_list_names_files` to `test_orcamon.py` and its run list: a root with an ORCA job `orca1` (`job.inp` only) and a CREST job `crest1` (`job.xyz` + the RV8 `job.toml`), the app started as the other TUI tests do; after the first full scan, `str(table.get_cell("orca1", "job")).strip() == "job.inp"` and `str(table.get_cell("crest1", "job")).strip() == "job.toml"`; then write a `job.out` into `orca1` holding `_opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + _DONE + "\n"`, press `r`, wait up to 5 s, and check the cell reads `job.out`.

**If unsure:** if the `[stem]` suffix of step 2 or the `holds_file` empty-cell rule makes an unnamed test fail, stop and report it rather than change the rule.

**Named test changes:** `test_the_job_tree_rows` (rewritten, 8 checks as today), `test_the_job_tree_folds`, `test_a_fold_keeps_the_last_job_selected`, and any test step 7's last bullet lets through (each listed in the progress file).

**Acceptance:**
- `grep -n "def build_rows(labels\|def ancestors(label: str, labels" src/orcamon/tui/jobtree.py` prints nothing.
- `test_the_job_tree_rows`: 8 checks pass; `test_the_job_list_names_files`: 3 checks pass; `test_the_job_list_is_name_and_status` passes unchanged.
- A headless render (`MonitorApp.run_test(size=(160, 48))`) of a tree with one ORCA input-only job and one CREST `job.toml` job shows each job's folder row followed by its file row; paste the job pane's lines into the progress file.
- Both suites: `0 failure(s)`; report both counts.

### RF9 — The README and the skill say the list names files

**Why:** the README and the skill describe the job list as folders and job names (D8-D10).
**Depends on:** RF8.
**Files:** `README.md`, `src/orcamon/skill/SKILL.md`.

**Do:**
1. README lines 264-266: replace `The job list is a tree: folders holding a job that needs a look start open\n  and the rest closed,` with `The job list is a tree of folders and files: each job is the file it is\n  read from — its log once it has one (\`job.out\`), else its input or job file\n  (\`job.inp\`, \`job.toml\`) — under its directory's folder. A job's own folder\n  starts open, folders holding a job that needs a look start open and the rest\n  closed,` (the rest of the sentence unchanged).
2. README line 181: replace `empty when no job under it needs a look.` with `empty when no job under it needs a look, and empty while a job's own folder\n  is open, since the file row below it carries the status.`
3. SKILL.md line 130: replace `job list is a tree whose closed folders still count what needs a look,` with `job list is a tree whose rows name the file each job is read from (\`job.out\`,\n\`job.inp\`, \`job.toml\`) and whose closed folders still count what needs a look,` keeping the line breaks of the rest of the paragraph valid.

**Named test changes:** none.

**Acceptance:**
- `grep -n "tree of folders and files" README.md` and `grep -n "name the file each job is read from" src/orcamon/skill/SKILL.md` each print one line.
- `test_the_skill_follows_the_authoring_guide` passes (SKILL.md stays within 300 lines).
- Both suites: `0 failure(s)`, counts as after RF8.

---

## Out of scope

1. Tests the RV run left out (`--charge`/`--mult` overrides, the `--threads`/`--md-length` refusals, the CREST frame attach, the "and N more" boundary warning, identity from the log's echo, a `threads` summary row).
2. Moving the screen runtype names into one `cresttoml` constant.
3. Reading `sp`, `numhess`, the ensemble runtypes or a `dynamics` trajectory.
4. Reinstalling the person's skill (the person runs `orcamon skill install`).

## Progress template

```markdown
# orcamon — fixes from the review run's review, and file rows in the job list — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_FIXES.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RF1 Asked charge | TODO | | | |
| RF2 Quick finish exits 0 | TODO | | | |
| RF3 Newer job file has not run | TODO | | | |
| RF4 Screens say what they found | TODO | | | |
| RF5 Solvent as TOML string | TODO | | | |
| RF6 Skill references | TODO | | | |
| RF7 Job knows its shown file | TODO | | | |
| RF8 Job list of folders and files | TODO | | | |
| RF9 README and skill name files | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
