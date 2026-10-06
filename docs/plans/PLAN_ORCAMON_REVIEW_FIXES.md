# orcamon — fixes from the review run's review (RF1–RF6)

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

This plan fixes them.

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

**In scope:** RF1–RF6 below.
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

## Out of scope

1. Tests the RV run left out (`--charge`/`--mult` overrides, the `--threads`/`--md-length` refusals, the CREST frame attach, the "and N more" boundary warning, identity from the log's echo, a `threads` summary row).
2. Moving the screen runtype names into one `cresttoml` constant.
3. Reading `sp`, `numhess`, the ensemble runtypes or a `dynamics` trajectory.
4. Reinstalling the person's skill (the person runs `orcamon skill install`).

## Progress template

```markdown
# orcamon — fixes from the review run's review — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_FIXES.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RF1 Asked charge | TODO | | | |
| RF2 Quick finish exits 0 | TODO | | | |
| RF3 Newer job file has not run | TODO | | | |
| RF4 Screens say what they found | TODO | | | |
| RF5 Solvent as TOML string | TODO | | | |
| RF6 Skill references | TODO | | | |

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
