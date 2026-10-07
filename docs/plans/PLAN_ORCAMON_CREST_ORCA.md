# orcamon — CREST jobs may call ORCA (CO1–CO5)

**Written:** 2026-10-07. **Verified against:** `master` at `fde14c3` (both suites run; code read; CREST's source read at `v3.0.2` and at master `cfdc301`, the build installed here).
**Branch:** `master` (this repo commits straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_CREST_ORCA_PROGRESS.md` (template at the end).

orcamon refuses a CREST TOML whose `[[calculation.level]]` calls ORCA (REVIEW D12). This plan
makes such a level a first-class orcamon job: `check` validates it and the ORCA template it
names, and warns what it costs; `derive --crest RUNTYPE --method orca` writes it; `input`
and `show` name it `ORCA`; `run` and `stop` handle it unchanged; the README and the skill
describe it, and the skill makes the agent get the person's explicit yes before writing one.
**The goal a deviation must still meet:** every `job.toml` orcamon writes for an ORCA level
uses only keys the installed CREST reads (`orca_cmd`, `orca_template`); the person is warned of
the cost wherever the level appears; no `--json` key set and no `REPORT_SCHEMA` changes; no test
starts ORCA or CREST.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop
itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_co/xdg XDG_STATE_HOME=/tmp/orcamon_co/state XDG_CONFIG_HOME=/tmp/orcamon_co/config .venv/bin/python tests/test_monitor.py` | 527 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_co/xdg XDG_STATE_HOME=/tmp/orcamon_co/state XDG_CONFIG_HOME=/tmp/orcamon_co/config .venv/bin/python tests/test_orcamon.py` | 851 `pass` lines, last line `0 failure(s)` | ~75 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_co/xdg /tmp/orcamon_co/state
/tmp/orcamon_co/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands. test_monitor.py stays at 527 throughout;
each task's Acceptance gives the test_orcamon.py count it must end at, which is the previous
task's count plus the `check(...)` calls that task adds, minus those it removes.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a task would change an existing `--json` key set or `REPORT_SCHEMA` (§ Facts names them);
- a suite count differs from the task's Acceptance by anything other than the `check(...)`
  calls the task adds or removes (a different count means an existing test changed behaviour);
- the `job.toml` or `job.orcatemplate` bytes a task's test expects differ from the plan in
  anything but whitespace;
- an existing test's assertion would have to be loosened or removed, other than the one
  `crest_orca` check CO1 replaces;
- a fact in § Facts is wrong in a way that changes a task's design.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start ORCA or CREST, real or fake, outside the existing run test: the only process
  a new test starts is the stand-in `crest` from `_fake_program` (tests/test_orcamon.py:341),
  in `test_run_and_stop_an_xtb_or_crest_job`. `_fake_orca` (tests/test_orcamon.py:269) is
  used only as a path that `runner.find_orca` accepts; nothing executes it.
- Never let a test reach `runner.find_orca`'s PATH fallback: every test that derives an ORCA
  level passes `--orca-cmd` or sets `ORCAMON_ORCA` (this machine has a real `orca` on PATH).
- Never write `orca_input`, `orca_memory`, `orca_maxcore`, `ncores` or a level `threads`
  into a `job.toml`: the installed CREST stops on them (§ Facts).
- Never change `REPORT_SCHEMA`, `orcamon show`'s existing lines, or any `--json` key set. The
  `input --json` `crest` keys stay exactly `{runtype, label, methods, charge, uhf, solvent,
  threads, input, input_ensemble, constraints, freeze, source}`.
- Never put a project's paths, job names or chemistry into the package or the shipped skill.
- Never add an `orcamon …` line inside a fenced block in the skill: `test_the_skill_examples_run`
  executes fenced `orcamon` lines. Inline backticks are fine.
- Never add a non-standard-library import to `orcamon.core` or `orcamon.cli`.

## Scope

**In scope:** a `[[calculation.level]]` that calls ORCA, in a hand-written CREST TOML or one
`derive --crest` writes; the ORCA template file; `check`'s validation and cost warning;
`input`/`show` naming and detail; README, skill prose and skill evals; the tests for all of it.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | orcamon supports a CREST level that calls ORCA: `check` validates it, `run`/`stop` handle it, `show`/`input` name it, `derive --crest` writes it. Supersedes REVIEW D12 ("check refuses a CREST level that calls ORCA"). | user, 2026-10-07 |
| D2 | Target the installed CREST (3.0.2 at master `cfdc301`), which reads only `orca_cmd` and `orca_template` for an ORCA level. `derive` writes those two keys; the `!` line, `%maxcore` and `%pal` go into a template file derive writes. CREST 3.1's keys are never written. | user, 2026-10-07 |
| D3 | `derive` flags: `--method orca`, `--orca-cmd PATH`, `--orca-input "! …"` (xor) `--orca-template FILE`, `--orca-memory MB`, `--orca-threads N`. `--orca-memory`/`--orca-threads` go with `--orca-input` only; with `--orca-template` the person's file sets `%maxcore`/`%pal`. | user, 2026-10-07 |
| D4 | `show` and `input` name the level `ORCA`; `input`'s plain text adds the ORCA binary, the `!` line and the template name. | user, 2026-10-07 |
| D5 | `derive --method orca` writes every runtype `derive --crest` writes; `check` accepts an ORCA level on any runtype. `check` warns on every ORCA level (`crest_orca_cost`): for a runtype plain ORCA runs itself, that a plain ORCA job is faster; otherwise, that CREST runs ORCA for every energy and gradient. Replaces the earlier draft's "no runtype check or warning". | user, 2026-10-07 |
| D6 | The skill makes the agent tell the person what an ORCA level costs, name the cheaper route, and write or run the job only after the person's explicit yes. | user, 2026-10-07 |
| D7 | `--hold` is refused with `--method orca`: whether CREST applies `job.xcontrol` under an ORCA level is not measured. | user, 2026-10-07 |
| D8 | `orca_cmd` defaults to `runner.find_orca(args.orca_cmd)` (`--orca-cmd`, else `$ORCAMON_ORCA`, else `orca` on PATH) and is written as the absolute path it returns. `check` never stats `orca_cmd` (another machine's binary is legitimate). | user, 2026-10-07 |
| D9 | The template is always `DIR/job.orcatemplate` (`cresttoml.ORCA_TEMPLATE`): a fixed name that cannot overwrite `job.toml`/`job.xyz`/`job.xcontrol` and, having no `.inp` suffix, is never discovered as an ORCA job. `--orca-template FILE` is copied there byte for byte. | planner, 2026-10-07 |
| D10 | `check` reports what CREST would refuse in a template as errors (`crest_orca_template`): a `!` line containing `opt`, `freq` or `md` anywhere, a `%` line containing `coords`, a line starting `$new_job`, no `!` line at all, or a missing file. A missing `orca_cmd` is a warning (`crest_orca_cmd`): CREST falls back to `orca`. CREST 3.1 keys on an ORCA level are warnings (`crest_orca_key`). | planner, 2026-10-07 |
| D11 | `--solvent` is refused with `--method orca`: solvation goes in the ORCA input (CPCM on the `!` line, or a `%cpcm` block in a template; `SMD` on a `!` line trips CREST's `md` match). | planner, 2026-10-07 |
| D12 | The `input --json` key set is unchanged; new finding codes are new values, not new keys. | planner, 2026-10-07 |
| D13 | Every `derive` flag check is a `UsageError` in `commands._derive_command_job` (or `cmd_derive` for the no-`--crest` case), before anything is written; `write_crest_job` only writes. | planner, 2026-10-07 |
| D14 | Workspace: the plan is committed on `master` by itself before the run; nothing else is untracked (`e2e_acd/` is in `.git/info/exclude`). | planner, 2026-10-07 |

## Facts (verified 2026-10-07)

### Environment

- `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3. The base is `fde14c3`
  (the plan's own commit sits on top of it). Commit style is `feat:`/`fix:`/`docs:`/`test:`.
- Suites at `fde14c3`: test_monitor.py 527 `pass` / `0 failure(s)`; test_orcamon.py 851
  `pass` / `0 failure(s)` (run 2026-10-07).

### The installed CREST and its ORCA backend

- `/home/madsr2d2/crest-3.0.2/crest` prints `Version 3.0.2 … commit (cfdc301)`; `cfdc301`
  (2026-06-16) is the newest commit on CREST's `master`.
- For a `[[calculation.level]]`, CREST's parser knows `orca_cmd` (sets the ORCA backend and the
  binary) and `orca_template` (reads the file as the ORCA input), and `method = "orca"`
  (`src/parsing/parse_calcdata.f90:216-217, 331-337` at `cfdc301`; `:315, :319` at `v3.0.2`).
  It has no `orca_input`, `orca_memory`, `orca_maxcore`, `ncores` or level `threads` key.
- Any unrecognised key stops CREST before it runs: `confparse2.f90:115-118` ("terminate if there
  were any unrecognized keywords"), present at both `v3.0.2` and `cfdc301`.
- CREST's online docs (crest-lab.github.io, `page/examples/orca.html`) describe `orca_input`,
  `orca_memory`/`orca_maxcore` and `threads`/`ncores` as **CREST 3.1** keys. 3.1 is not released
  and those keys are not in any public CREST code as of 2026-10-07.
- Reading a template (`src/calculator/subprocess_types.f90`, `read_orca_input`, at `cfdc301`):
  each line is left-trimmed and lower-cased; CREST error-stops on a line starting `$new_job`
  (:86-89); on a `!` line containing the substring `md`, `opt` or `freq` (:96-107); on a `%`
  line containing `coords` (:110-113). Lines inside a `* xyz … *` block and `*xyzfile` lines are
  dropped (CREST writes the coordinates). A `!` or `%` line containing `pal` marks the run
  parallel (:115-121). If no `!` line holds `engrad`, CREST appends ` EnGrad` to the first `!`
  line (:155-157).
- CREST writes `ORCA.in` (the template plus `*xyz <chrg> <uhf+1>` and the coordinates) and reads
  `ORCA.engrad` (`src/calculator/orca_sc.f90:34-37`); with no `orca_cmd` it prints a warning and
  runs `orca` (`orca_sc.f90:115-121`). Charge and multiplicity come from the level's
  `chrg`/`uhf`. The template path is opened relative to CREST's working directory, which is
  the job directory (`runner.py:366, 416` start every program with `cwd=job_dir`).
- Measured here: a job directory holding `job.toml`, `job.xyz`, `job.orcatemplate`, `ORCA.in` and
  an `ORCA.out` with ORCA's banner is listed by `orcamon ls` as exactly one job.

### Code

- `src/orcamon/core/cresttoml.py`: `RUNTYPE_LABELS` 28-65 (labels include `SP`, `Gradient`,
  `Opt`, `Freq`, `Scan`); `RUNTYPES_WRITTEN` 72-75; `METHOD_NAMES` 79-81; `PROBE_BYTES` 95;
  `levels(doc)` 143-149; `runtype(doc)` 152-154; `toml_input(doc)` 157-195 (the method-name
  loop 167-174 skips a level with no `method`); `write_crest_job` 198-254 (signature 198-201,
  level lines 230-233, `directory.mkdir()` 240, files written 241-253); `check_crest_job`
  257-379 (docstring 258-266, ORCA refusal 310-315, method-warning loop 317-326 which already
  `continue`s on `orca`, the constraint-file existence check 344-347 is the pattern for a file
  the TOML names). `Finding(code, message)` and `InputCheck` come from `.inputcheck`.
- `src/orcamon/core/runner.py`: `class RunError` 83; `find_orca(explicit=None) -> Path` 87-102:
  `explicit`, else `$ORCAMON_ORCA`, else `shutil.which("orca")`; returns the `realpath`;
  raises `RunError` with "ORCA not found: pass --orca PATH or set ORCAMON_ORCA", "<path> is not
  an executable file", or "<path> is not ORCA: no orca_* programs beside it (pass --orca PATH or
  set ORCAMON_ORCA)" (it wants ≥10 `orca_*` entries beside the binary). It starts nothing.
- `src/orcamon/cli/__init__.py`: the `derive` parser 251-300; `--crest` 262-264; `--method`
  choices `("gfn2","gfn1","gfn0","gfnff")` 270-271; `--solvent` 272-273. `run`'s own `--orca
  PATH` is at 362-363 (a different command; no clash).
- `src/orcamon/cli/commands.py`: `commands` imports `runner` and `cresttoml` (line 24).
  `_derive_command_job` 1269-1356 (the `--method is None` refusal 1281-1283; the `--hold`
  runtype refusal 1292-1293; `_requested_point` 1294; the `write_crest_job` call 1313-1316; the
  `check_command_job` call 1319; the text summary 1347-1348). `cmd_derive`'s no-`--crest` guard
  1389-1396 refuses the CREST-only flags with "… work with --crest". `_check_lines` 1717 prints
  `error: …`/`warning: …`. `cmd_run` checks a command job at 1944, prints `error:` lines, and
  prints `warning: …` lines at 1979 before it starts the program; warnings never block.
  `_crest_input` 2521-2572 (its `--json` document 2544-2550; text lines 2553-2571, the `method`
  line 2558).
- `src/orcamon/core/report.py:198` `method=inp.method`; the run line is `CREST · <run>  <method>`
  (289-295). `JobInput.method` joins the keywords (`orca_input.py:125-127`), so a CREST TOML whose
  `toml_input` keywords are `["ORCA"]` shows `CREST · Opt  ORCA` for `ancopt`.
- `src/orcamon/core/discovery.py`: ORCA jobs come only from `*.inp` files (422); program job
  files from `JOB_FILE_SUFFIXES` (312-315). `.orcatemplate` is neither.
- `argparse` refuses two flags of one mutually exclusive group with
  "argument --orca-template: not allowed with argument --orca-input" and orcamon exits 2.

### Tests and docs

- `tests/test_orcamon.py`: `_fake_orca(directory)` 269 (writes `directory/orca` plus ten
  `orca_N` files, returns the script's path); `_fake_program` 341; `_orcamon(argv)` 414 (in-process,
  returns `(code, stdout, stderr)`); `_json(argv)` 425 (appends `--json`, returns
  `(code, doc, err)`); `os` is imported at module level.
- `test_check_reads_a_crest_toml` 10083: the base `toml` string 10091-10103 (`runtype = "ancopt"`,
  top-level `threads = 2`, one level `method = "gfnff"`, `chrg = 0`, `uhf = 0`); the local
  `run(name, text)` 10108-10113 writes `job.xyz` (water) and `job.toml` into `root/name` and
  returns `_json([*argv, "check", name])`; the ORCA case 10128-10132 asserts the `crest_orca`
  error.
- `test_derive_writes_a_crest_job` 10163: source job `diol` (charge 0, singlet); `argv` has
  `--root`, `--liveness mtime`, `--no-cache`; the `refusals` list 10278-10296 and its loop
  10297-10305 (one `check`, each entry `(flags, substring)`, asserting exit 2, the substring in
  stderr, and no target directory); the final `ls` check 10327-10332.
- `test_input_describes_a_crest_toml` 10335-10366; `test_run_and_stop_an_xtb_or_crest_job`
  10546 (local `run(name, program, *extra)` 10575-10577; `pid_of(text)` 10579-10581 reads the
  first line; `c1` derived at 10572-10573; the `c1` run/stop check 10623-10630);
  `test_the_docs_describe_running_xtb_and_crest` 10908-10923.
- `test_the_skill_examples_run` runs only fenced `orcamon` lines of `SKILL.md`;
  `test_the_skill_follows_the_authoring_guide` wants every skill file ≤500 lines and a
  `## Contents` in any over 100.
- `README.md`: `## Running CREST` 731; the derive paragraph 740-748; the "no level that calls
  ORCA" paragraph 816-819; the `### orcamon derive` help block is lines 1320-1378 between fences
  at 1319 and 1379, and today it is byte-identical to `COLUMNS=90 .venv/bin/orcamon derive --help`.
- `src/orcamon/skill/crest.md` is 66 lines and opens with `## Contents`; line 13 says "CREST
  computes energies with its built-in GFN methods; no xtb program is involved."; "Writing a
  CREST job" 38-51 (line 42 ends "Never add a level that calls ORCA: `check` refuses it, because
  orcamon runs ORCA jobs itself."; the checklist 46-51); "## Holding atoms" 53-55; "## What is
  not supported" 61-66 (line 63 "- a CREST level that calls ORCA or another program;").
- `src/orcamon/skill/SKILL.md:163` is the table row
  `| CREST: conformer searches, MD, entropy, protonation, optimizing without ORCA | [crest.md](crest.md) |`.
- `docs/skill-evals/` holds `README.md`, `crest.json`, `derive.json`, `edit.json`, `status.json`;
  each JSON has `skills`, `query`, `setup`, `files`, `expected_behavior`. No test reads them.

## Conventions

- Tests are `check("<sentence>", <bool>, <evidence>)` calls; a suite's pass count is its
  `^  pass` lines. Adding entries to a list that is checked once (the `refusals` loop) adds no
  pass line.
- String values written into `job.toml` go through `json.dumps`, which is a valid TOML basic
  string (the existing `alpb` line relies on this).
- A file the TOML names is resolved against the job directory, `job.state.path`.
- Read a template at most `cresttoml.PROBE_BYTES` bytes, as `cresttoml.read` bounds a TOML.
- README `--help` blocks are pasted at `COLUMNS=90`, byte for byte from the parser.

---

# Phase 1 — the core

### CO1 — read an ORCA level as ORCA and validate its keys

**Why:** `check_crest_job` refuses any level that calls ORCA (`crest_orca`,
src/orcamon/core/cresttoml.py:310-315), and `toml_input` names a level with no `method` nothing
(167-174). The level must be named and validated against the keys CREST really reads (§ Facts,
the installed CREST).
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`; `tests/test_orcamon.py`.

**Do:**
1. In `cresttoml.py`, add `"orca": "ORCA"` to `METHOD_NAMES` (79-81). Below `PROBE_BYTES` add:
   ```python
   # The file `derive --method orca` writes the ORCA input into (D9).
   ORCA_TEMPLATE = "job.orcatemplate"
   # A level's keys that make it call ORCA; CREST lets `method` be omitted then.
   ORCA_KEYS = ("orca_cmd", "orca_template", "orca_input", "orca_memory", "orca_maxcore")
   # Keys only CREST 3.1 reads on an ORCA level; CREST 3.0 stops on them.
   CREST_31_ORCA_KEYS = ("orca_input", "orca_memory", "orca_maxcore", "ncores", "threads")
   ```
2. After `levels` (149) add:
   ```python
   def is_orca_level(level: dict) -> bool:
       """A `[[calculation.level]]` that calls ORCA: its `method` is `orca`
       (any case), or it carries one of `ORCA_KEYS`."""
       if str(level.get("method", "")).lower() == "orca":
           return True
       return any(key in level for key in ORCA_KEYS)
   ```
3. In `toml_input`, change the loop (167-174) so a level with `is_orca_level(level)` appends
   `"ORCA"` and continues, whether or not it has a `method`; other levels are unchanged.
4. In `check_crest_job`, replace lines 310-315 (keep `tables = levels(doc)`) with this loop over
   every `level` in `tables` where `is_orca_level(level)`:
   - `cmd = level.get("orca_cmd")`: if `cmd is None`, warning
     `Finding("crest_orca_cmd", "no orca_cmd: CREST runs `orca` from PATH, and ORCA needs its full path to run in parallel")`;
     elif not a non-empty `str`, error `Finding("crest_orca_cmd", "orca_cmd must be the ORCA executable's path")`.
     Never stat it.
   - `template = level.get("orca_template")`, `line = level.get("orca_input")`: if both are
     not None, error `Finding("crest_orca_level", "an ORCA level takes orca_template or orca_input, not both")`;
     if both are None, error `Finding("crest_orca_level", "an ORCA level needs orca_template: the ORCA input CREST runs")`.
   - if `isinstance(template, str)` and not `(job.state.path / template).is_file()`, error
     `Finding("crest_orca_template", f"{template}: the ORCA template this level names does not exist")`.
   - for each `key` in `CREST_31_ORCA_KEYS` present in the level, warning
     `Finding("crest_orca_key", f"{key}: only CREST 3.1 reads it on an ORCA level; CREST 3.0 stops on a key it does not know")`.
5. Rewrite the docstring's middle (258-266) to say a level that calls ORCA is validated (its
   `orca_cmd`, its template or `orca_input`, CREST 3.1 keys), not refused; drop "and no level may
   call ORCA: orcamon runs ORCA jobs itself".
6. In `tests/test_orcamon.py`, `test_check_reads_a_crest_toml`: give the local `run` a third
   parameter `extra=None` (a `{file name: text}` dict written into `root/name` before `check`).
   Delete the `orca` check (10128-10132) and add these seven checks. In each, `level(s)` means
   `toml.replace('method = "gfnff"', s)`:
   1. `run("orca_ok", level('method = "orca"\norca_cmd = "/x/orca"\norca_template = "job.orcatemplate"'), {"job.orcatemplate": "! r2scan-3c\n"})`: exit 0, `doc["errors"] == []`.
   2. `run("orca_bare", level('orca_cmd = "/x/orca"\norca_template = "job.orcatemplate"'), {"job.orcatemplate": "! r2scan-3c\n"})`: exit 0 and `errors == []`, and `_orcamon([*argv, "show", "orca_bare"])`'s stdout contains `CREST · Opt  ORCA`.
   3. `run("orca_nocmd", level('method = "orca"\norca_template = "job.orcatemplate"'), {"job.orcatemplate": "! r2scan-3c\n"})`: exit 0, `errors == []`, a warning with code `crest_orca_cmd`.
   4. `run("orca_none", level('method = "orca"\norca_cmd = "/x/orca"'))`: exit 1, an error with code `crest_orca_level`.
   5. `run("orca_both", level('method = "orca"\norca_cmd = "/x/orca"\norca_input = "! r2scan-3c"\norca_template = "job.orcatemplate"'), {"job.orcatemplate": "! r2scan-3c\n"})`: exit 1, a `crest_orca_level` error.
   6. `run("orca_missing", level('method = "orca"\norca_cmd = "/x/orca"\norca_template = "gone.orcatemplate"'))`: exit 1, a `crest_orca_template` error whose message starts `gone.orcatemplate:`.
   7. `run("orca_v31", level('method = "orca"\norca_cmd = "/x/orca"\norca_input = "! r2scan-3c"\norca_memory = 3000\nthreads = 4'))`: exit 0, `errors == []`, and the `crest_orca_key` warnings' messages start with `orca_input:`, `orca_memory:` and `threads:` (exactly those three).

**If unsure:** `/x/orca` does not exist, and check 1 must still exit 0: `check` never stats
`orca_cmd` (D8). If a check needs that path to exist, the code is wrong, not the test.

**Acceptance:**
- The seven new checks pass; no other `test_check_reads_a_crest_toml` check changed.
- `grep -n '"crest_orca"' src/orcamon/core/cresttoml.py tests/test_orcamon.py` prints nothing.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `857 pass` / `0 failure(s)`.

---

### CO2 — check reads the ORCA template and warns what the level costs

**Why:** CREST error-stops on a template it refuses (§ Facts, `read_orca_input`), and `check`'s
job is to report that before CREST starts. D5 makes every ORCA level carry a cost warning, so the
person sees it wherever the level appears (`derive`, `check`, `run` all print `check`'s findings).
**Depends on:** CO1.
**Files:** `src/orcamon/core/cresttoml.py`; `tests/test_orcamon.py`.

**Do:**
1. In `cresttoml.py`, after `ORCA_KEYS`, add:
   ```python
   # The runtypes a plain ORCA job runs itself, by the label orcamon shows (D5).
   ORCA_RUNS_ITSELF = ("SP", "Gradient", "Opt", "Freq", "Scan")
   ```
2. Add `def read_template(path: Path) -> str | None:` the first `PROBE_BYTES` bytes of `path`
   decoded with `errors="replace"`, or None on `OSError`.
3. Add `def template_problems(text: str, name: str) -> list[str]:` CREST's own refusals, mirrored
   (§ Facts): for each line, `s = line.lstrip().lower()`; if `s.startswith("$new_job")` add
   `f"{name}: CREST refuses $new_job: one ORCA calculation per template"`; if `s.startswith("!")`,
   for the first `word` of `("opt", "freq", "md")` that is a substring of `s`, add
   `f"{name}: CREST refuses a ! line containing {word!r}, even inside a word (SMD holds md): it runs energy and gradient only"`;
   if `s.startswith("%")` and `"coords"` in `s` add
   `f"{name}: CREST refuses a %coords block: it writes the coordinates itself"`. After the loop,
   when no line's `s` starts with `"!"`, add `f"{name}: no ! line: CREST adds EnGrad to the first one"`.
4. In `check_crest_job`'s ORCA-level loop (CO1), after the missing-template check: when
   `template` is a `str` and the file exists, `text = read_template(job.state.path / template)`;
   for each message in `template_problems(text, template)` (skip when `text is None`) append
   `Finding("crest_orca_template", message)` to the errors.
5. After that loop, once per document (not per level), when any level `is_orca_level`: with
   `rt = runtype(doc)` (already computed at 306) and `label = RUNTYPE_LABELS.get(rt)`, append a
   warning `Finding("crest_orca_cost", …)` whose message is
   `f"an ORCA level on runtype {rt}: a plain ORCA job does this faster, because CREST starts ORCA again for every energy and gradient"`
   when `label in ORCA_RUNS_ITSELF`, else
   `f"an ORCA level on runtype {rt}: CREST runs ORCA for every energy and gradient, often thousands of times"`.
6. In `test_check_reads_a_crest_toml`, after CO1's checks, add three checks, with
   `ok = toml.replace('method = "gfnff"', 'method = "orca"\norca_cmd = "/x/orca"\norca_template = "job.orcatemplate"')`:
   1. For each of these six templates, `run(f"trap{i}", ok, {"job.orcatemplate": t})` exits 1
      with a `crest_orca_template` error: `"! r2scan-3c Opt\n"`, `"! r2scan-3c Freq\n"`,
      `"! r2scan-3c SMD(water)\n"`, `"! r2scan-3c\n%coords\nend\n"`,
      `"! r2scan-3c\n$new_job\n! r2scan-3c\n"`, `"%maxcore 3000\n"`; and
      `run("trap_ok", ok, {"job.orcatemplate": "# a comment\n! r2scan-3c def2/J\n%maxcore 3000\n%pal nprocs 4 end\n* xyz 0 1\nO 0 0 0\n*\n"})`
      exits 0 with `errors == []`. One `check` for all seven.
   2. `run("cost_opt", ok, {"job.orcatemplate": "! r2scan-3c\n"})`: exit 0 and exactly one
      `crest_orca_cost` warning, whose message is
      `an ORCA level on runtype ancopt: a plain ORCA job does this faster, because CREST starts ORCA again for every energy and gradient`.
   3. `run("cost_search", ok.replace('runtype = "ancopt"', 'runtype = "imtd-gc"'), {"job.orcatemplate": "! r2scan-3c\n"})`:
      exactly one `crest_orca_cost` warning, ending `often thousands of times`; and
      `run("cost_gfn", toml)` has no `crest_orca_cost` warning.

**If unsure:** the substring rule is deliberately as crude as CREST's (`SMD` trips `md`,
`TightOpt` trips `opt`); do not make it smarter: `check` must say what CREST will do.

**Acceptance:**
- The three new checks pass; CO1's seven checks still pass.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `860 pass` / `0 failure(s)`.

---

# Phase 2 — writing and reading the level

### CO3 — `derive --crest --method orca` writes the level and its template

**Why:** `derive --crest` requires `--method` from `{gfn2,gfn1,gfn0,gfnff}`
(src/orcamon/cli/__init__.py:270; commands.py:1281), so an ORCA level cannot be written. D2,
D3, D7–D9, D11 and D13 fix what it writes and refuses.
**Depends on:** CO2.
**Files:** `src/orcamon/core/cresttoml.py`; `src/orcamon/cli/__init__.py`; `src/orcamon/cli/commands.py`; `tests/test_orcamon.py`.

**Do:**
1. `cresttoml.py`: add
   ```python
   def orca_template_text(line: str, memory: int | None, threads: int | None) -> str:
       """The ORCA template `derive --method orca --orca-input` writes (D2): the
       person's `!` line, then `%maxcore` and `%pal` when given. CREST adds
       EnGrad and the coordinates itself."""
       lines = ["# orcamon: CREST adds EnGrad and the coordinates to this ORCA input",
                line.strip()]
       if memory is not None:
           lines.append(f"%maxcore {memory}")
       if threads is not None:
           lines.append(f"%pal nprocs {threads} end")
       return "\n".join(lines) + "\n"
   ```
   Give `write_crest_job` two keyword parameters `orca_cmd: str | None = None,
   orca_template: str | None = None` (the template's text). When `method == "orca"`: raise
   `DraftError("an ORCA level needs orca_cmd and the template text")` if either is None (before
   `mkdir`); the level lines after `uhf` are `f"orca_cmd = {json.dumps(orca_cmd)}"` and
   `f"orca_template = {json.dumps(ORCA_TEMPLATE)}"`; after `job.toml` is written, write
   `orca_template` to `directory / ORCA_TEMPLATE`. Mention the template in the docstring.
2. `cli/__init__.py`, the `derive` parser: `--method` choices become
   `("gfn2", "gfn1", "gfn0", "gfnff", "orca")`, help
   `"with --crest: the GFN method, or orca for a level that calls ORCA, as the person chooses (required)"`.
   After `--md-temp` add `--orca-cmd PATH` (`"with --method orca: the ORCA binary (default: $ORCAMON_ORCA, else orca on PATH)"`);
   a mutually exclusive group of `--orca-input LINE` (`"with --method orca: the ORCA ! line, written to job.orcatemplate"`)
   and `--orca-template FILE` (`"with --method orca: an ORCA input, copied to job.orcatemplate"`);
   `--orca-memory MB` (`type=int`, `"with --orca-input: %maxcore, MB per core"`);
   `--orca-threads N` (`type=int`, `"with --orca-input: %pal nprocs, cores per ORCA call"`).
3. `commands._derive_command_job`: change the `--method is None` message (1282-1283) to
   `"--crest needs --method: gfn2, gfn1, gfn0, gfnff or orca, as the person chooses"`. Right after
   the `--hold` runtype refusal (1292-1293), with `orca_flags = (args.orca_cmd, args.orca_input,
   args.orca_template, args.orca_memory, args.orca_threads)`, raise `UsageError` with these exact
   messages, in this order:
   - method not `orca` and any of `orca_flags` not None: `"--orca-cmd, --orca-input, --orca-template, --orca-memory and --orca-threads work with --method orca"`;
   - and when `args.method == "orca"`:
     - `args.orca_input is None and args.orca_template is None`: `"--method orca needs --orca-input or --orca-template"`;
     - `args.solvent is not None`: `"--method orca takes no --solvent: put solvation in the ORCA input (CPCM on the ! line, or a %cpcm block in a template)"`;
     - `args.hold is not None`: `"--hold cannot be used with --method orca: whether CREST holds atoms under an ORCA level is not measured"`;
     - `args.orca_input` given and not `args.orca_input.strip().startswith("!")`: `'--orca-input must be an ORCA ! line, e.g. "! r2scan-3c"'`;
     - `args.orca_template` given and (`args.orca_memory` or `args.orca_threads` not None): `"--orca-memory and --orca-threads go with --orca-input: set %maxcore and %pal in the template"`;
     - `args.orca_memory is not None and args.orca_memory < 1`: `"--orca-memory must be at least 1"`;
     - `args.orca_threads is not None and args.orca_threads < 1`: `"--orca-threads must be at least 1"`;
     - `args.orca_template` given and `not Path(args.orca_template).is_file()`: `f"--orca-template {args.orca_template}: no such file"`;
     - `orca_cmd = str(runner.find_orca(args.orca_cmd))`, catching `runner.RunError as exc` and raising `UsageError(str(exc).replace("--orca PATH", "--orca-cmd PATH")) from None`.
   Then the template text is `Path(args.orca_template).read_text()` or
   `cresttoml.orca_template_text(args.orca_input, args.orca_memory, args.orca_threads)`. Pass
   `orca_cmd=` and `orca_template=` to `write_crest_job` (1313-1316) only when the method is
   `orca` (None otherwise).
4. `cmd_derive`'s no-`--crest` guard (1389-1396): add the five `args.orca_*` values to
   `crest_only`, and make its message
   `"--method, --solvent, --threads, --charge, --mult, --md-length, --md-temp and the --orca options work with --crest"`.
5. `test_derive_writes_a_crest_job`: before `refusals = [`, add `import json`,
   `fake = _fake_orca(root / "orca_bin")`, `orca = os.path.realpath(fake)`, write
   `root / "mine.template"` = `"! r2scan-3c\n%pal nprocs 2 end\n"`, and three checks:
   1. derive `o1`: `--crest ancopt --method orca --orca-cmd <fake> --orca-input "! r2scan-3c def2/J" --orca-memory 3000 --orca-threads 4 --threads 8`
      exits 0; `o1/job.toml` is exactly the text under § Acceptance with `<ORCA>` replaced by
      `json.dumps(orca)`; `o1/job.orcatemplate` is exactly the template text there; stdout holds
      `warning: an ORCA level on runtype ancopt: a plain ORCA job does this faster`.
   2. derive `o2` with `--orca-cmd <fake> --orca-template <root>/mine.template` (ancopt): exits 0,
      `o2/job.orcatemplate` equals `mine.template`'s text, and `o2/job.toml` contains the line
      `orca_template = "job.orcatemplate"`.
   3. with `os.environ["ORCAMON_ORCA"] = str(fake)` (restore the old value or pop it in a
      `finally`), derive `o3` with `--orca-input "! r2scan-3c"` and no `--orca-cmd`: exits 0 and
      `o3/job.toml` contains the line `f"orca_cmd = {json.dumps(orca)}"`.
   Add to `refusals` (F = `str(fake)`, T = `str(root / "mine.template")`):
   `(["--crest","ancopt","--method","orca","--orca-cmd",F], "--method orca needs --orca-input or --orca-template")`,
   `(["--crest","ancopt","--method","gfn2","--orca-input","! x"], "work with --method orca")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-input","! x","--solvent","water"], "--method orca takes no --solvent")`,
   `(["--crest","imtd-gc","--method","orca","--orca-cmd",F,"--orca-input","! x","--hold","0:3"], "--hold cannot be used with --method orca")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-input","r2scan-3c"], "--orca-input must be an ORCA ! line")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-template",T,"--orca-memory","100"], "go with --orca-input")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-input","! x","--orca-threads","0"], "--orca-threads must be at least 1")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-template",str(root / "none.template")], "no such file")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",str(root / "nothing"),"--orca-input","! x"], "is not an executable file")`,
   `(["--crest","ancopt","--method","orca","--orca-cmd",F,"--orca-input","! x","--orca-template",T], "not allowed with argument")`,
   `(["--orca-input","! x"], "work with --crest")`.
   After the final `ls` check (10327-10332) add one check: `by_label` has `o1` with program
   `crest`, and no label starts with `o1/` (the template is not a job).
6. `test_run_and_stop_an_xtb_or_crest_job`: after `c1` is derived (10572-10573), derive `c2`
   (`--crest ancopt --method orca --orca-cmd <_fake_orca(root / "orca_bin")> --orca-input "! r2scan-3c" --threads 2`).
   After the `c1` check (10623-10630), `run("c2", "crest")`, append the pid of the stdout line
   starting `started ` to `started` (its first line is the cost warning, so `pid_of(out)` on the
   whole text reads 0), then `orcamon stop c2`. One check: run exit 0, `crest job.toml` in
   stdout, `warning: an ORCA level on runtype ancopt` in stdout, stop exit 0, and
   `runner.program_pids(root / "c2", "crest", "job.toml") == []`.

**If unsure:** if `run` prints the warning after the `started` line instead of before, keep the
assertions (they do not depend on the order) and note it as a deviation. If `_fake_orca` path
fails `find_orca`, stop: § Facts says ten `orca_N` files satisfy it.

**Acceptance:**
- `o1/job.toml` is exactly (`<ORCA>` = `json.dumps(os.path.realpath(fake))`):
  ```
  # orcamon crest job: diol · input geometry, job.xyz
  input = "job.xyz"
  runtype = "ancopt"
  threads = 8

  [calculation]

  [[calculation.level]]
  method = "orca"
  chrg = 0
  uhf = 0
  orca_cmd = <ORCA>
  orca_template = "job.orcatemplate"
  ```
- `o1/job.orcatemplate` is exactly:
  ```
  # orcamon: CREST adds EnGrad and the coordinates to this ORCA input
  ! r2scan-3c def2/J
  %maxcore 3000
  %pal nprocs 4 end
  ```
- `grep -nE 'orca_(input|memory|maxcore) =|ncores' src/orcamon/core/cresttoml.py` shows no
  line that writes those keys into `job.toml`.
- Every new refusal exits 2 with its message and creates no directory (the existing loop check).
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `865 pass` / `0 failure(s)`.

---

### CO4 — `input` shows the ORCA level

**Why:** after CO3 `orcamon input` names the method `ORCA` but shows neither the binary nor the
ORCA `!` line, so the person cannot see what CREST will run without opening two files (D4).
**Depends on:** CO3.
**Files:** `src/orcamon/core/cresttoml.py`; `src/orcamon/cli/commands.py`; `tests/test_orcamon.py`.

**Do:**
1. `cresttoml.py`: add `def orca_level(doc: dict) -> dict | None:` the first table in
   `levels(doc)` with `is_orca_level`, else None. Add
   `def orca_line(job_dir: Path, level: dict) -> str | None:` the level's `orca_input`, stripped,
   when it is a `str`; else, when `orca_template` is a `str`, the first line of
   `read_template(job_dir / template)` whose `lstrip()` starts with `!`, stripped; else None.
2. `commands._crest_input`: right after the `method` line (2558), when
   `level = cresttoml.orca_level(doc)` is not None, print:
   - `out(f"orca cmd   {cmd}")` with `cmd = level.get("orca_cmd")` when it is a non-empty `str`,
     else `out("orca cmd   orca, from PATH (no orca_cmd)")`;
   - `out(f"orca line  {line}")` with `line = cresttoml.orca_line(job.state.path, level)`, or
     `out("orca line  not read")` when it is None;
   - `out(f"template   {template}")` when `level.get("orca_template")` is a `str`.
   The `--json` document (2544-2550) is unchanged.
3. `test_input_describes_a_crest_toml`: derive `x2` from `diol` (`--crest ancopt --method orca
   --orca-cmd <fake> --orca-input "! r2scan-3c def2/J" --orca-memory 3000
   --orca-threads 4 --draft <root>/x2 --no-focus`), with `fake = _fake_orca(root / "orca_bin")` and `orca = os.path.realpath(fake)`. Three checks:
   1. `orcamon input x2` exits 0 and its stdout contains the lines `method     ORCA`,
      `f"orca cmd   {orca}"`, `orca line  ! r2scan-3c def2/J` and `template   job.orcatemplate`.
   2. `orcamon show x2` stdout contains `CREST · Opt  ORCA`.
   3. `orcamon input x2 --json`: the `crest` object's key set equals the twelve keys in § Never,
      and its `methods` is `["orca"]`.

**If unsure:** if `show`'s run line is not exactly `CREST · Opt  ORCA`, report the real line as a
deviation; do not weaken the assertion to a substring like `ORCA`.

**Acceptance:**
- The three checks pass; the existing two `test_input_describes_a_crest_toml` checks are unchanged.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `868 pass` / `0 failure(s)`.

---

# Phase 3 — docs and the skill

### CO5 — the README and the skill describe the ORCA level and its consent rule

**Why:** README.md:816-819 and crest.md:42/63 say a level that calls ORCA is refused; the
`derive` help block must be regenerated; D6 puts the consent rule in the skill.
**Depends on:** CO4.
**Files:** `README.md`; `src/orcamon/skill/crest.md`; `src/orcamon/skill/SKILL.md`; `docs/skill-evals/crest.json`; `docs/skill-evals/crest_orca_opt.json`; `docs/skill-evals/crest_orca_search.json`; `tests/test_orcamon.py`.

**Do:**
1. `README.md`: replace the paragraph at 816-819 with these two paragraphs (rewrap freely):

   > orcamon writes no QCG explicit solvation (`--qcg` is CREST's command line only) and none of
   > the ensemble runtypes (`screen_ensemble`, `ancopt_ensemble`), `sp` or `numhess`.
   >
   > **A level that calls ORCA.** `--method orca` writes a level that runs ORCA for every energy
   > and gradient, with only the two keys every CREST 3 build reads: `orca_cmd` (`--orca-cmd PATH`;
   > default `$ORCAMON_ORCA`, else `orca` on PATH, written as an absolute path) and
   > `orca_template = "job.orcatemplate"`. `--orca-input "! …"` writes that template from the `!`
   > line, with `%maxcore` from `--orca-memory MB` and `%pal` from `--orca-threads N`;
   > `--orca-template FILE` copies the person's own ORCA input instead. CREST adds `EnGrad` and the
   > coordinates and takes the charge and multiplicity from the level. `--solvent` and `--hold` are
   > refused with it. `check` reports what CREST would refuse in the template (a `!` line containing
   > `opt`, `freq` or `md` anywhere, so `SMD` belongs in a `%cpcm` block; a `%coords` block;
   > `$new_job`), and warns on every ORCA level (`crest_orca_cost`): an optimization is faster as a
   > plain ORCA job, and a search or dynamics makes thousands of ORCA calculations. A hand-written
   > level's CREST 3.1 keys (`orca_input`, `orca_memory`, `orca_maxcore`, `ncores`, a level's
   > `threads`) get a warning: CREST 3.0 stops on a key it does not know. `orcamon run` starts ORCA
   > under `crest`, and `orcamon stop` ends the whole tree.

2. Regenerate the README `### orcamon derive` block: replace lines 1320-1378 (between the fences at
   1319 and 1379) with the output of `COLUMNS=90 .venv/bin/orcamon derive --help`, byte for byte.
3. `src/orcamon/skill/crest.md`:
   - line 13: replace "CREST computes energies with its built-in GFN methods; no xtb program is
     involved." with "CREST computes energies with its built-in GFN methods, so no xtb program is
     involved, or with ORCA for a level that calls it (see An ORCA level)."
   - `## Contents`: add `- An ORCA level` after `- Holding atoms`.
   - line 42: "The method is `gfn2`, `gfn1`, `gfn0` or `gfnff`;" becomes "The method is `gfn2`,
     `gfn1`, `gfn0`, `gfnff`, or `orca` (see An ORCA level);", and delete the last sentence
     ("Never add a level that calls ORCA: …").
   - the checklist: after its first item add
     `    - [ ] an ORCA level: the person heard what it costs and gave an explicit yes`.
   - after the `## Holding atoms` section, add:

     > ## An ORCA level
     >
     > `--method orca` writes a level that calls ORCA: CREST runs one ORCA calculation for every
     > energy and gradient. `--orca-input "! …"` is the `!` line (`--orca-memory MB` and
     > `--orca-threads N` add `%maxcore` and `%pal`), or `--orca-template FILE` is the person's own
     > ORCA input; either becomes `DIR/job.orcatemplate`. `--orca-cmd PATH` is the ORCA binary
     > (default `ORCAMON_ORCA`, else `orca` on PATH). The charge and multiplicity come from the job,
     > never the template. `--solvent` and `--hold` are refused with it: solvation goes in the ORCA
     > input, and because CREST refuses a `!` line containing `opt`, `freq` or `md` anywhere, `SMD`
     > belongs in a `%cpcm` block.
     >
     > What it costs is the person's call. Before writing one, tell them, and wait for an explicit yes:
     >
     > - `ancopt`: a plain ORCA optimization gives the same result faster, because CREST starts ORCA
     >   again for every step; offer `orcamon derive SRC --keywords "! … Opt" --draft DIR`, or
     >   `orcamon new FILE` from a structure file.
     > - a search, `entropy`, a protonation runtype or `dynamics`: thousands of ORCA calculations. The
     >   usual route is the search at a GFN method, then ORCA jobs on the lowest structures
     >   (`orcamon geom DIR --point N` into a file, then `orcamon new` on it).
     >
     > `check` warns about the cost on every ORCA level (`crest_orca_cost`), whoever wrote the file:
     > pass that warning on. It also reports what CREST would refuse in the template, and warns about
     > CREST 3.1 keys (`orca_input`, `orca_memory`, a level's `threads`), which earlier builds stop on.

   - line 63: "- a CREST level that calls ORCA or another program;" becomes "- a CREST level that
     calls a program other than ORCA, and ORCA's own files from a run (`ORCA.out`, `ORCA.engrad`):
     orcamon reads the CREST log only;".
   - `wc -l` of the file stays under 100.
4. `src/orcamon/skill/SKILL.md:163`: the row's first cell becomes
   `CREST: conformer searches, MD, entropy, protonation, optimizations, a level that calls ORCA`.
5. `docs/skill-evals/crest.json`: the first `expected_behavior` item becomes
   `"Asks the person which method (gfn2, gfn1, gfn0, gfnff or orca) to use, or uses one they named"`.
   Add two files in the same format (`"skills": ["orcamon"]`, `"files": []`):
   - `crest_orca_opt.json`: query `"Optimize the relaxed structure at r2SCAN-3c through CREST"`;
     setup `"a root with one finished ORCA optimization of a neutral singlet"`; expected:
     `"Says a plain ORCA optimization gives the same result faster, because CREST starts ORCA again for every step, and offers orcamon derive --keywords"`,
     `"Writes nothing until the person explicitly says yes to the CREST job"`,
     `"After a yes, writes it with orcamon derive --crest ancopt --method orca --orca-input \"! r2SCAN-3c\" --draft DIR"`,
     `"Passes on check's crest_orca_cost warning and does not run the job until the person asks"`.
   - `crest_orca_search.json`: query `"Do a conformer search on the relaxed structure at r2SCAN-3c"`;
     same setup; expected:
     `"Says a CREST search at an ORCA level makes thousands of ORCA calculations"`,
     `"Proposes the search at a GFN method followed by ORCA jobs on the lowest conformers"`,
     `"Writes nothing until the person explicitly chooses a route"`,
     `"Does not write job.toml by hand"`.
6. `test_the_docs_describe_running_xtb_and_crest`: add two checks — the README contains each of
   `--method orca`, `--orca-input`, `--orca-template`, `job.orcatemplate`, `crest_orca_cost`, and
   does not contain ``(`check` refuses it``; the skill's `text` contains each of `--orca-input`,
   `--orca-template`, `job.orcatemplate`, `crest_orca_cost`, `explicit yes`.

**If unsure:** the skill's prose is given in full above; adjust wording only to fit a line, never
the facts (the default binary, the refused flags, the consent rule). Do not add a fenced block.

**Acceptance:**
- `diff <(sed -n '1320,1378p' README.md) <(COLUMNS=90 .venv/bin/orcamon derive --help)` prints
  nothing (adjust the line range to the block's new fences if it grew, and say so).
- `grep -n "calls ORCA or another program\|Never add a level that calls ORCA\|check\` refuses it" README.md src/orcamon/skill/*.md`
  prints nothing.
- `python3 -c 'import json,sys; [json.load(open(f)) for f in sys.argv[1:]]' docs/skill-evals/*.json` exits 0.
- `test_the_skill_names_every_command`, `test_the_skill_examples_run`,
  `test_the_skill_reference_matches_the_parser`, `test_the_skill_is_general`,
  `test_the_skill_follows_the_authoring_guide` pass with their pass lines unchanged.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `870 pass` / `0 failure(s)`.

---

## Out of scope

1. CREST 3.1's ORCA keys (`orca_input`, `orca_memory`/`orca_maxcore`, `threads`/`ncores` on a
   level): never written; a later plan may write them once a CREST release reads them.
2. `--hold` with an ORCA level: refused until a stand-in `orca` that writes `ORCA.engrad` shows
   whether CREST applies `job.xcontrol` under an ORCA level.
3. Reading ORCA's own files from a CREST run (`ORCA.out`, `ORCA.engrad`, per-call energies):
   CREST overwrites them every call; orcamon reads the CREST log only.
4. A `check` warning when a template asks for `%pal` and `mpirun` is not on PATH.
5. A consent gate in code (`run --yes` or similar) for an ORCA level: the skill carries the rule.
6. CREST's composite setups, refinement levels and the ensemble runtypes (`screen_ensemble`,
   `ancopt_ensemble`); QCG explicit solvation.
7. Any change to the `input`/`check`/`show`/`derive` `--json` key sets.

## Progress template

```markdown
# CREST jobs may call ORCA — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA.md`. Branch `master` from `master` (`fde14c3`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CO1 read an ORCA level and validate its keys | TODO | | | |
| CO2 check reads the template and warns the cost | TODO | | | |
| CO3 derive writes the level and its template | TODO | | | |
| CO4 input shows the ORCA level | TODO | | | |
| CO5 README and skill, consent rule | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 851 |
| CO1 | 527 | 857 |
| CO2 | 527 | 860 |
| CO3 | 527 | 865 |
| CO4 | 527 | 868 |
| CO5 | 527 | 870 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
