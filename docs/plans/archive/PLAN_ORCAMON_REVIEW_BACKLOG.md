# orcamon — the review backlog: polish, a TOML read cache, and missing tests (BL1–BL7)

**Written:** 2026-10-06. **Verified against:** `master` at `025a3d8` (both suites run there: 520 and 842 passes, 0 failures). Read at that commit: `core/paths.py` (`path_summary`), `core/cresttoml.py` (`read`), `core/commandjob.py` (`job_file`, `read_job_file`), `cli/commands.py` (`_derive_command_job`, `_crest_input`, `cmd_input`, `cmd_run`), `tui/app.py` (`JobTree`), `README.md`, `src/orcamon/skill/editing.md`, and the tests named below. Every expected value below was produced by running orcamon at `025a3d8` on scratch trees and checked by hand.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_REVIEW_BACKLOG_PROGRESS.md` (template at the end).

The last two runs left a backlog. This plan clears the part worth doing:
- counts that read "1 structures" and "1 conformers";
- the TUI re-reading and re-parsing every CREST `job.toml` on each 3-second refresh;
- text that wraps unevenly, and a stale docstring;
- behaviour that works but has no test: ORCA's quick finish in `run`, `derive --crest`'s overrides and refusals, the CREST optimization frames, `input` read from the log's copy of the TOML, the "and N more" boundary warning, and the `threads` summary row.

**The goal a deviation must still meet:** behaviour changes only where BL1 and BL2 say. Every other task adds tests, or rewords text, for behaviour that already works.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself (rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, edits | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py 2>&1 \| tail -1` | `0 failure(s)` (520 passes) | ~5 s |
| CLI, TUI, skill | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| tail -1` | `0 failure(s)` (842 passes) | ~2.5 min |
| pass count | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py 2>&1 \| grep -c '^  pass'` (same for `test_monitor.py`) | 842 (520) | as above |

Notes:
- `test_orcamon.py` takes longer than opencode's default two-minute bash timeout: give that call a 600000 ms timeout.
- Every task runs both suites.
- A manual `orcamon` run sets `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_CONFIG_HOME` to fresh directories under `/tmp`.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a new check in BL4–BL7 fails against the code as it is. That is a bug the planner must see: do not change product code to make it pass;
- a test the task does not name fails, and fixing it would need its assertion changed;
- a change would alter an existing JSON key set or `REPORT_SCHEMA`.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never touch `e2e_acd/`: the person's real CREST run is going there, and their thesis needs the result. It is listed in `.git/info/exclude`.
- Never start the real ORCA, CREST or xtb; tests use `_fake_orca` and `_fake_program`.
- Never run `orcamon skill install` (it writes the person's `~/.claude`).
- Never push, and never edit a file under `docs/plans/` other than the progress file.
- Never define the same top-level name in both test files. Never put an `orcamon …` line in a fenced block in a skill file.

## Scope

**In scope:** BL1–BL7 below.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | A count of one is singular: `1 conformer`, `1 structure` (in `path_summary`'s second string, and after `ensemble   ` in its first). The first string of a screen stays `structures N in FILE`, a row label like `ensemble`. | planner, 2026-10-06 |
| D2 | `cresttoml.read(path)` caches its result by `(str(path), st_mtime_ns, st_size)` in a module dict of at most 256 entries, cleared when full. The returned dict is shared, so callers must not change it; none does today. | planner, 2026-10-06 |
| D3 | Text fixes are reflows and one docstring word, given word for word below. No meaning changes. | planner, 2026-10-06 |
| D4 | New tests pin behaviour that exists. A failing new check is reported, not fixed (§ Stop conditions). | planner, 2026-10-06 |

## Facts (verified 2026-10-06)

- **Counts.** `paths.path_summary(state)`, CREST branch (`core/paths.py:300-322`):
  - with `state.conformer_count` set, it returns `(f"ensemble   {n} conformers{entropy}", f"{n} conformers{entropy}")`;
  - with `state.screen_count` set, it returns `(f"structures {n} in {state.screen_file}", f"{n} structures")`.
  - Measured: a real tautomer screen with one structure lists as `finished  1 structures`, and an entropy run with one conformer as `1 conformers · S(total) …`.
  - Tests that assert the plural with n > 1 (`test_monitor.py:4885` `"2 structures"`, `:5041`/`:5052` `ensemble   3 conformers`, `test_orcamon.py:10777` `"2 structures"`) are unaffected.
- **TOML reads.** `cresttoml.read(path)` (`core/cresttoml.py:115`) stats, reads (at most `PROBE_BYTES` = 64 KiB) and `parse`s on every call. Its callers:
  - `commandjob.job_file` (`commandjob.py:39`) and `read_job_file` (`:54`);
  - `cmd_input` (`commands.py:2584`);
  - `crestlog.crest_input` (`crestlog.py:435`).

  `Job.shown_file` calls `job_file` for every non-ORCA job, and the TUI calls `shown_file` for every job on every 3-second refresh (`_apply_scan`). None of the callers changes the returned dict.
- **Text to reflow.**
  - `README.md` lines 179-183 read:
    ```
      A folder row shows only its most severe kind and its count: `{n} fail`
      (failed or stopped) before `{n} run` (running, stalled? or quiet) before
      `{n} queue` before `{n} flag`; empty when no job under it needs a look, and
      empty while a job's own folder
      is open, since the file row below it carries the status.
    ```
  - `README.md` lines 266-271 read:
    ```
      The job list is a tree of folders and files: each job is the file it is
      read from — its log once it has one (`job.out`), else its input or job file
      (`job.inp`, `job.toml`) — under its directory's folder. A job's own folder
      starts open, folders holding a job that needs a look start open and the rest
      closed, `j`/`k` move, `l`/`h` open and close (or step in and
      out), `⏎`/space folds, `E` opens and `W` closes everything.
    ```
  - `src/orcamon/skill/editing.md` lines 53-54 read:
    ```
    overwritten). It needs an explicit `--yes`: ask the person before replacing the seed,
    and never pass `--yes` without their explicit yes.
    ```
  - `tui/app.py:2190` is the `JobTree` docstring's first line: `"""The job list, as a tree of folders and jobs that folds (D7, D8).`
- **The ORCA stand-in.** `_FAKE_ORCA` (`test_orcamon.py:249`) reads its input's text and prints `fake ORCA running <input>`. With `FAKE_FAIL` in the text it prints an error line and exits 1; otherwise it sleeps 60 s. Measured at `025a3d8`: an ORCA job whose `job.out` holds only `fake ORCA running job.inp` and `                             ****ORCA TERMINATED NORMALLY****` reads `finished` in `orcamon ls`.
  - `cmd_run`'s quick-finish branch names the program `ORCA` for ORCA and prints `f"{name} finished within {args.settle:g} s: orcamon show {job.label} has the result"`.
  - `test_run_starts_orca_only_when_it_should` (`test_orcamon.py:7292`) runs ORCA as `_orcamon([*base, "run", *argv, "--orca", str(fake), …])` and writes inputs with a `draft(name, first="# FAKE_FAIL\n", …)` helper. `test_run_reports_a_quick_finish` (`:10541`) covers only CREST.
- **`derive --crest`** (`commands.py:1270-1345`):
  - refusals (exact): `"--md-length must be positive"` (with `--md-length <= 0`), `"--threads must be at least 1"` (with `--threads < 1`);
  - `threads = args.threads or os.cpu_count() or 1`;
  - `--charge`/`--mult` override the source's;
  - the JSON `draft` keys are `directory`, `program`, `command`, `hold`, `check`, `focus_queued`;
  - the text's first line is `f"wrote CREST job {args.draft}: job.toml, job.xyz ({n} atoms) · {runtype} · {method}"`.

  `test_derive_writes_a_crest_job` (`test_orcamon.py:10146`) uses the `diol` source (`DIOL_XYZ`, 26 atoms, charge 0, singlet). It writes `x1` with `--crest imtd-gc --method gfnff --solvent water --threads 8`, and tests its refusals in one loop of `(extra argv, expected message)` pairs.
- **The CREST frame attach.** `Job.refresh` gives a CREST run's points the frames of `crestopt.log`: frame c-1 is cycle c. The fixture `CREST_TOML_OPT_LOG` (`test_monitor.py`) is an `ancopt` log with cycles 1, 2 and 3 and an echoed TOML: `input = "job.xyz"`, `runtype = "ancopt"`, `threads = 4`, `constraints = "job.xcontrol"`, method `gfnff`, `alpb = "water"`.
- **`input` on CREST** (`cmd_input`, `_crest_input`). With the log's copy present, `source` is `"log"` and the header reads `{label}  (the run's log)`. Otherwise the file is read: `source` is `"file"`, and the header is the file name.
  - Plain lines include `held       {constraints}`, `frozen     {freeze}`, and `dynamics   {length_ps} ps at {temp} K` (printed when both keys exist).
  - The JSON is `{"job", "crest": {"runtype", "label", "methods", "charge", "uhf", "solvent", "threads", "input", "input_ensemble", "constraints", "freeze", "source"}}`.
- **The boundary warning, measured.** `orcamon check` on this input prints exactly `warning: 8 bonds to hydrogen cross the QM boundary: 0 C-3 H (1.09 Å), 0 C-4 H (1.09 Å), 0 C-5 H (1.09 Å), 1 C-6 H (1.09 Å), 1 C-7 H (1.09 Å), 2 C-8 H (1.09 Å) and 2 more`. By hand, the C-H distances are 1.0902, 1.0898 and 1.0900 Å. The input (`PROPANE_QMXTB_INP`):
  ```
  ! QM/XTB B97-3c Opt
  %qmmm
    QMAtoms {0:2} end
    Charge_Total 0
    Mult_Total 1
  end
  * xyz 0 1
  C   0.000  0.000  0.000
  C   1.520  0.000  0.000
  C   3.040  0.000  0.000
  H  -0.363  1.028  0.000
  H  -0.363 -0.514  0.890
  H  -0.363 -0.514 -0.890
  H   1.520  0.629  0.890
  H   1.520  0.629 -0.890
  H   3.403  1.028  0.000
  H   3.403 -0.514  0.890
  H   3.403 -0.514 -0.890
  *
  ```
- **The `threads` summary row, measured.** A not-run CREST job holds `job.xyz`, a 3-atom water whose second line is `src · input geometry, job.xyz`, and this `job.toml`:
  ```
  # t
  input = "job.xyz"
  runtype = "ancopt"
  threads = 2

  [calculation]

  [[calculation.level]]
  method = "gfnff"
  chrg = 0
  uhf = 0
  ```
  `render_summary_plain(build_report(job))` is exactly `'status   not run · -\nrun      CREST · Opt\nlevel    GFN-FF\nsystem   3 atoms · charge 0 · singlet\ncoords   job.xyz\nthreads  2'`.

## Conventions

- New tests are top-level `def test_…()` functions with a one-line heading print and `check(name, condition, detail)` calls, added to the explicit run list at the bottom of their file.
- Core tests go in `test_monitor.py`, and CLI tests in `test_orcamon.py`. A fixture both files need lives in `test_monitor.py`.
- No network in any task.

---

# Phase 1 — Behaviour

### BL1 — A count of one reads singular

**Why:** a one-structure screen lists as `1 structures`, and a one-conformer run as `1 conformers` (§ Facts, Counts; D1).
**Depends on:** none.
**Files:** `src/orcamon/core/paths.py`, `tests/test_monitor.py`.

**Do:**
1. In `path_summary`'s CREST branch, write the conformer word as `"conformer" if n == 1 else "conformers"`, in both strings.
2. Write the screen's second string as `f"{n} structure"` when `n == 1`, else `f"{n} structures"`. The first string (`structures {n} in {file}`) is unchanged.
3. Add `test_a_count_of_one_is_singular` to `test_monitor.py` and its run list. Build `CrestState`s the way `test_a_screen_counts_its_structures` does, or set the fields directly on a fresh `CrestState`:
   - `conformer_count = 1` gives `path_summary(state) == ("ensemble   1 conformer", "1 conformer")`;
   - `screen_count = 1` with `screen_file = "tautomers.xyz"` gives `("structures 1 in tautomers.xyz", "1 structure")`;
   - `screen_count = 2` still gives the second string `"2 structures"`.

**Named test changes:** none.

**Acceptance:**
- `test_a_count_of_one_is_singular`: 3 checks pass.
- Both suites: `0 failure(s)`, test_monitor 523, test_orcamon 842.

### BL2 — A CREST input file is parsed once until it changes

**Why:** every refresh of the TUI re-reads and re-parses each CREST `job.toml` (§ Facts, TOML reads; D2).
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`, `tests/test_monitor.py`.

**Do:**
1. In `cresttoml.py`, add `_READ_CACHE: dict[tuple, dict | None] = {}` and `READ_CACHE_SIZE = 256`. In `read(path)`:
   - after the `stat` and the size check, form `key = (str(path), st.st_mtime_ns, st.st_size)`;
   - return `_READ_CACHE[key]` when it is present;
   - otherwise read and `parse` as today, then clear the dict if it holds `READ_CACHE_SIZE` entries, store the result under `key`, and return it.

   A missing, unreadable or oversized file returns None without being cached.
2. Add to `read`'s docstring: "The result is cached by path, modification time and size, and the dict is shared: a caller must not change it (D2)."
3. Add `test_a_crest_input_is_parsed_once` to `test_monitor.py` and its run list. In a temporary directory, write `job.toml` with the TOML from § Facts "The `threads` summary row, measured".
   - Check that two `cresttoml.read(path)` calls return the same object (`is`).
   - Rewrite the file with `threads = 12` in place of `threads = 2` (a different size), and check that `read(path)["threads"] == 12`.

**Named test changes:** none.

**Acceptance:**
- `test_a_crest_input_is_parsed_once`: 2 checks pass.
- `grep -n "_READ_CACHE" src/orcamon/core/cresttoml.py` shows the dict and its use in `read`.
- Both suites: `0 failure(s)`, test_monitor 525, test_orcamon 842.

### BL3 — Reflow the uneven text and fix the tree docstring

**Why:** the RF runs pasted replacement text verbatim, and three passages wrap unevenly. The `JobTree` docstring still says "folders and jobs" (§ Facts, Text to reflow; D3).
**Depends on:** none.
**Files:** `README.md`, `src/orcamon/skill/editing.md`, `src/orcamon/tui/app.py`.

**Do:**
1. Replace README lines 179-183 with exactly:
   ```
     A folder row shows only its most severe kind and its count: `{n} fail`
     (failed or stopped) before `{n} run` (running, stalled? or quiet) before
     `{n} queue` before `{n} flag`; empty when no job under it needs a look,
     and empty while a job's own folder is open, since the file row below it
     carries the status.
   ```
2. Replace README lines 266-271 with exactly:
   ```
     The job list is a tree of folders and files: each job is the file it is
     read from — its log once it has one (`job.out`), else its input or job file
     (`job.inp`, `job.toml`) — under its directory's folder. A job's own folder
     starts open, folders holding a job that needs a look start open and the
     rest closed, `j`/`k` move, `l`/`h` open and close (or step in and out),
     `⏎`/space folds, `E` opens and `W` closes everything.
   ```
3. Replace `editing.md` lines 53-54 with exactly:
   ```
   overwritten). It needs an explicit `--yes`: ask the person before replacing
   the seed, and never pass `--yes` without their explicit yes.
   ```
4. In `tui/app.py`, change the `JobTree` docstring's first line to `"""The job list, as a tree of folders and files that folds (D7, D8).`

**Named test changes:** none.

**Acceptance:**
- `sed -n 53,54p src/orcamon/skill/editing.md | awk 'length > 80'` prints nothing.
- `grep -n "folders and jobs" src/orcamon/tui/app.py` prints nothing.
- `test_the_skill_follows_the_authoring_guide` and `test_the_docs_name_the_job_workflow` pass.
- Both suites: `0 failure(s)`, test_monitor 525, test_orcamon 842.

---

# Phase 2 — Tests for behaviour that already works

### BL4 — ORCA's quick finish in `run` is tested

**Why:** `run`'s exit-0-when-finished branch is tested only for CREST (§ Facts, The ORCA stand-in).
**Depends on:** none.
**Files:** `tests/test_orcamon.py`.

**Do:**
1. In `_FAKE_ORCA`, right after its `print("fake ORCA running", …)` line, add: if `"FAKE_DONE"` is in `text`, print `                             ****ORCA TERMINATED NORMALLY****` with `flush=True` and `sys.exit(0)`.
2. Add one check to `test_run_reports_a_quick_finish`, using `_fake_orca(root / "orca_bin")`:
   - write an ORCA job `orca_done/job.inp` holding `! B97-3c SP\n# FAKE_DONE\n* xyz 0 1\n` plus the `WATER_XYZ` atom lines and `*\n` (or write it with `new` and append `# FAKE_DONE`, whichever the implementer finds simpler);
   - run `run orca_done --orca <fake> --settle 2 --no-focus`;
   - check that it exits 0 and that its stdout contains `ORCA finished within 2 s: orcamon show `.

**Named test changes:** `test_run_reports_a_quick_finish` gains 1 check.

**Acceptance:**
- Both suites: `0 failure(s)`, test_monitor 525, test_orcamon 843.

### BL5 — `derive --crest`'s overrides, defaults and refusals are tested

**Why:** these have no test: the `--charge`/`--mult` overrides, the default thread count, the `--threads` and `--md-length` refusals, the exact first text line, and the JSON `draft` key set (§ Facts, `derive --crest`).
**Depends on:** none.
**Files:** `tests/test_orcamon.py`.

**Do:**
1. In `test_derive_writes_a_crest_job`, add these four checks:
   1. the text's first line of the existing `x1` derive is exactly `f"wrote CREST job {root / 'x1'}: job.toml, job.xyz (26 atoms) · imtd-gc · gfnff"`. Capture `x1`'s output where the test makes it;
   2. `derive diol --crest ancopt --method gfn2 --threads 2 --charge 1 --mult 2 --draft x10 --no-focus` exits 0, and `x10/job.toml` contains the lines `chrg = 1` and `uhf = 1`;
   3. `derive diol --crest ancopt --method gfn2 --draft x11 --no-focus` (no `--threads`) writes the line `f"threads = {os.cpu_count()}"`;
   4. the `--json` derive's `draft` keys are exactly `{"directory", "program", "command", "hold", "check", "focus_queued"}`.
2. Add two pairs to the test's refusal loop (no new check: the loop is one check), each with a fresh `--draft`:
   - `["--crest", "dynamics", "--method", "gfnff", "--md-length", "0"]` → `"--md-length must be positive"`;
   - `["--crest", "ancopt", "--method", "gfnff", "--threads", "0"]` → `"--threads must be at least 1"`.

**Named test changes:** `test_derive_writes_a_crest_job` gains 4 checks and two refusal cases.

**Acceptance:**
- Both suites: `0 failure(s)`, test_monitor 525, test_orcamon 847.

### BL6 — CREST optimization frames, and `input` from the log's copy, are tested

**Why:** the `crestopt.log` frame attach has only been checked by hand. So have the `input` paths that read the log's copy of the TOML and print the `frozen` and `dynamics` lines (§ Facts, The CREST frame attach; `input` on CREST).
**Depends on:** none.
**Files:** `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. Add `test_a_crest_optimization_has_its_frames` to `test_monitor.py` and its run list. In a temporary directory, write:
   - `job.out` with `CREST_TOML_OPT_LOG`;
   - `crestopt.log`: three 3-atom XYZ frames, each with comment ` Etot=   -13.6548632`, and the O line `O  {x}  0.000  0.000` with x = 0.1, 0.2, 0.3 for frames 1-3, followed by the two H lines of `WATER_XYZ`.

   Find the run with `discover`, build the Job with `Job.from_ref` and refresh it with `Liveness(None, "mtime")`. Check that the points of cycles 1, 2 and 3 have `atoms[0][1]` equal to 0.1, 0.2 and 0.3 (within 1e-9).
2. Add `test_input_reads_the_log_and_every_line` to `test_orcamon.py` and its run list:
   - directory `echoed` holds only `job.out` with `CREST_TOML_OPT_LOG`, imported from `test_monitor`. `orcamon input echoed --json` gives `crest.source == "log"`, `crest.runtype == "ancopt"`, `crest.threads == 4` and `crest.constraints == "job.xcontrol"`, and the plain text holds the lines `echoed  (the run's log)` and `held       job.xcontrol`;
   - directory `md1` holds `job.xyz` (`WATER_XYZ`) and a `job.toml` holding `input = "job.xyz"`, `runtype = "dynamics"`, `threads = 2`, `freeze = "1,2"`, `[calculation]`, a level with `method = "gfnff"`, `chrg = 0`, `uhf = 0`, and `[dynamics]` with `length_ps = 1.0` and `temp = 298.15`. Plain `orcamon input md1` holds the lines `frozen     1,2` and `dynamics   1.0 ps at 298.15 K`.

**Named test changes:** none.

**Acceptance:**
- `test_a_crest_optimization_has_its_frames`: 1 check passes.
- `test_input_reads_the_log_and_every_line`: 3 checks pass (the JSON, the plain log header and held line, and the md1 lines).
- Both suites: `0 failure(s)`, test_monitor 526, test_orcamon 850.

### BL7 — The "and N more" warning, and a CREST job's `threads` row, are tested

**Why:** the boundary warning's long form and the summary's `threads` row have only been checked by hand (§ Facts, The boundary warning, measured; The `threads` summary row, measured).
**Depends on:** none.
**Files:** `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. Add the fixture `PROPANE_QMXTB_INP` (§ Facts) to `test_monitor.py`.
2. Add one check to `test_boundary_hydrogens_are_one_warning` (`test_orcamon.py`):
   - write the fixture as `propane/job.inp`;
   - run `orcamon check propane --json`;
   - exactly one warning has code `qm_boundary_h`, and its message is `8 bonds to hydrogen cross the QM boundary: 0 C-3 H (1.09 Å), 0 C-4 H (1.09 Å), 0 C-5 H (1.09 Å), 1 C-6 H (1.09 Å), 1 C-7 H (1.09 Å), 2 C-8 H (1.09 Å) and 2 more`.
3. Add `test_a_crest_job_shows_its_threads` to `test_monitor.py` and its run list. Write the directory from § Facts "The `threads` summary row". The `job.xyz` is `WATER_XYZ` with its comment line replaced by `src · input geometry, job.xyz`; the comment does not affect the summary. Find the job with `discover`, refresh it with `Liveness(None, "mtime")`, and check that `render_summary_plain(build_report(job))` equals the measured string exactly.

**Named test changes:** `test_boundary_hydrogens_are_one_warning` gains 1 check.

**Acceptance:**
- Both new checks pass.
- Both suites: `0 failure(s)`, test_monitor 527, test_orcamon 851.

---

## Out of scope

1. Escaping DEL and characters outside the BMP in `--solvent` (far-fetched names).
2. `xtblog`'s use of `log_charge`: xtb has no protonation screens.
3. The reviewers' notes on plan wording and mutation checks.
4. Reinstalling the person's skill: the person runs `orcamon skill install` after BL3 changes `editing.md`.

## Progress template

```markdown
# orcamon — the review backlog — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_BACKLOG.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BL1 Singular counts | TODO | | | |
| BL2 TOML read cache | TODO | | | |
| BL3 Reflow and docstring | TODO | | | |
| BL4 ORCA quick finish test | TODO | | | |
| BL5 derive --crest tests | TODO | | | |
| BL6 Frames and input tests | TODO | | | |
| BL7 Boundary and threads tests | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 520 pass, 0 failure(s) | 842 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
