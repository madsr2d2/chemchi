# orcamon — CREST ORCA level fixes (CF1–CF3)

**Written:** 2026-10-07. **Verified against:** `master` at `c4a6538` (both suites run; code read; the installed CREST run in scratch on orcamon-written jobs with a stand-in `orca`).
**Branch:** `master` (this repo commits straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_CREST_ORCA_FIXES_PROGRESS.md` (template at the end).

`PLAN_ORCAMON_CREST_ORCA.md` (CO1–CO5) taught orcamon to write and check a CREST level that
calls ORCA. Measured afterwards, the installed CREST passes only an ORCA template's **first
line** to ORCA; every later line reaches ORCA as garbage, so every job `derive --method orca`
writes today is broken (§ Facts). This plan makes the template one line, drops the flags that
cannot work, makes `check` refuse a template of more than one line and warn when `PAL` needs a
missing `mpirun`, lifts the `--hold` refusal (measured to hold), and corrects the README and
the skill. **The goal a deviation must still meet:** every template orcamon writes is exactly
one `!` line, `check` reports every template the installed CREST would garble, and no
`--json` key set or `REPORT_SCHEMA` changes.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop
itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_cf/xdg XDG_STATE_HOME=/tmp/orcamon_cf/state XDG_CONFIG_HOME=/tmp/orcamon_cf/config .venv/bin/python tests/test_monitor.py` | 527 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_cf/xdg XDG_STATE_HOME=/tmp/orcamon_cf/state XDG_CONFIG_HOME=/tmp/orcamon_cf/config .venv/bin/python tests/test_orcamon.py` | 870 `pass` lines, last line `0 failure(s)` | ~75 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_cf/xdg /tmp/orcamon_cf/state
/tmp/orcamon_cf/config`. Count `pass` lines by piping a command's output into
`grep -c '^  pass'`. Every task runs both commands. test_monitor.py stays at 527 throughout;
each task's Acceptance gives the test_orcamon.py count it must end at.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a task would change an existing `--json` key set or `REPORT_SCHEMA`;
- a suite count differs from the task's Acceptance;
- a test outside the ones a task's **Do** names would have to change;
- the `job.toml` or `job.orcatemplate` bytes a task's test expects differ from the plan in
  anything but whitespace;
- a fact in § Facts is wrong in a way that changes a task's design.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start ORCA or CREST, real or fake, outside `test_run_and_stop_an_xtb_or_crest_job`,
  which starts only the stand-in `crest` from `_fake_program`. `_fake_orca` is only a path
  `runner.find_orca` accepts; nothing executes it.
- Never let a test reach `runner.find_orca`'s PATH fallback: pass `--orca-cmd` or set
  `ORCAMON_ORCA` (this machine has a real `orca` on PATH).
- Never write a template of more than one line, and never write `orca_input`, `orca_memory`,
  `orca_maxcore`, `ncores` or a level `threads` into a `job.toml` (§ Facts).
- Never change `REPORT_SCHEMA`, `orcamon show`'s lines, or any `--json` key set.
- Never put a project's paths, job names or chemistry into the package or the shipped skill.
- Never add an `orcamon …` line inside a fenced block in the skill.
- Never add a non-standard-library import to `orcamon.core` or `orcamon.cli` (`shutil` is
  standard library).

## Scope

**In scope:** the one-line template rule in `check` and `derive`; removing `--orca-memory`,
`--orca-threads` and `--orca-template`; the `mpirun` warning; lifting the `--hold` refusal under
`--method orca`; README, skill and the tests for all of it.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | An ORCA template is exactly one line, the `!` line. `derive` writes only that line; `check` reports any template of more than one line (blank lines count) as a `crest_orca_template` error. | user, 2026-10-07 |
| D2 | `--orca-memory`, `--orca-threads` and `--orca-template` are removed from `derive`. The person writes parallelism (`PALn`) and solvation (`CPCM(...)`) on the `--orca-input` line; ORCA's `%maxcore` cannot be passed through this CREST, so ORCA uses its own default. `check` still validates a hand-written template. | user, 2026-10-07 |
| D3 | `--hold` is allowed with `--method orca`: measured, CREST applies `job.xcontrol`'s `$constrain` on top of an ORCA level (§ Facts). Supersedes CO-plan D7. | user, 2026-10-07 |
| D4 | `check` warns (`crest_orca_mpirun`) when a template's `!` or `%` line contains `pal` (CREST's own rule for a parallel run) and `shutil.which("mpirun")` is None. A warning, not an error: the job may run on another machine. | planner, 2026-10-07 |
| D5 | `--orca-input` must be one line: a value holding `\n` or `\r` is refused. | planner, 2026-10-07 |
| D6 | Reporting the template bug to CREST upstream is the person's call and not part of this plan. | planner, 2026-10-07 |
| D7 | Workspace: the plan is committed on `master` by itself before the run; nothing else is untracked. | planner, 2026-10-07 |

## Facts (verified 2026-10-07)

### Environment

- `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3. Base `c4a6538` (CO1–CO5 done).
  Suites at `c4a6538`: test_monitor.py 527 `pass` / `0 failure(s)`; test_orcamon.py 870
  `pass` / `0 failure(s)` (run 2026-10-07). `/usr/bin/mpirun` exists on this machine.
- argparse refuses an unknown flag with `orcamon: error: unrecognized arguments: --… ` and
  orcamon exits 2 (measured).

### The installed CREST, measured (`/home/madsr2d2/crest-3.0.2/crest`, 3.0.2 at `cfdc301`)

Runs in a scratch directory on a job `orcamon derive --crest ancopt --method orca` wrote, with a
stand-in `orca` that logs its arguments, copies `ORCA.in` and writes `ORCA.engrad`:
- CREST accepts the `job.toml` (`orca_cmd`, `orca_template`), reads the template, and runs
  `<orca_cmd> ORCA.in > ORCA.out` inside `calculation.level.1/` under the job directory, which
  it deletes when it ends.
- Only the template's first line reaches `ORCA.in` intact; **every later line arrives as
  binary garbage**. Measured templates: `# comment` + `!` line (the comment survives, the `!`
  line is garbage: energy 0, "geometry optimization FAILED"); `!` + `%maxcore` + `%pal` (the
  `!` line survives, the rest garbage); `%maxcore` + `!`; `!` + `%pal` block; `!` + one blank
  line — all garbled after line 1. A template that is just `! r2scan-3c def2/J` (with or
  without a trailing newline) works: CREST appends ` EnGrad`, reads the energy and converges.
- `! r2scan-3c def2/J PAL2` as the one line works, and CREST then calls
  `<orca_cmd> ORCA.in --oversubscribe` (its parallel mode, which ORCA runs through `mpirun`).
- `--hold`: with a stand-in potential pulling O–H1 of water from 0.96 to 1.40 Å, an `ancopt`
  run without constraints ends at O–H1 1.405 Å; the same run with `constraints = "job.xcontrol"`
  holding `$constrain atoms: 1-2` (force 0.5, `reference=job.xyz`) ends at 0.981 Å, and CREST's
  log lists "constraint: distance atoms: 1,2". The `$metadyn` part of a search was not run.

### Code at `c4a6538`

- `src/orcamon/core/cresttoml.py`: imports 14-19 (no `shutil` yet); `read_template` 153;
  `template_problems(text, name)` 163-194 (loops lines; `$new_job`, `!` with `opt`/`freq`/`md`,
  `%` with `coords`; "no ! line" after the loop); `orca_template_text(line, memory, threads)`
  288-298 (writes a `# orcamon: …` comment line, the `!` line, `%maxcore`, `%pal`);
  `write_crest_job` 301 (takes `orca_cmd`, `orca_template` text; unchanged here);
  `check_crest_job` 370: the ORCA-level loop 426-462, whose template branch is 452-456
  (`text = read_template(...)`, then `template_problems`), and the cost warning 464-473.
- `src/orcamon/cli/__init__.py`, the `derive` parser: `--orca-cmd` 285-287; a mutually exclusive
  group `orca_input` 288-294 holding `--orca-input` and `--orca-template`; `--orca-memory`
  295-296; `--orca-threads` 297-298.
- `src/orcamon/cli/commands.py`, `_derive_command_job` 1269: the ORCA block 1294-1330
  (`orca_flags` tuple of five; refusals in order: not-orca, no input/template, `--solvent`,
  `--hold` (1307-1309), not a `!` line, template+memory/threads, memory < 1, threads < 1,
  missing template file; `runner.find_orca`; the template text 1326-1330). `cmd_derive`'s
  no-`--crest` guard 1427-1437 lists all five `args.orca_*`.
- `tests/test_orcamon.py`:
  - `test_check_reads_a_crest_toml` 10083: `ok` (an ORCA level naming `job.orcatemplate`)
    10199-10201; the `traps` list 10202-10209 and its one check with `trap_ok` 10210-10222;
    local `run(name, text, extra=None)`.
  - `test_derive_writes_a_crest_job` 10275: `fake`, `orca` 10391-10392; `mine.template` written
    10393; `orca_toml`/`orca_template` expected texts 10394-10412; the `o1` derive and check
    10413-10423; the `o2` (`--orca-template`) derive and check 10425-10437; the `o3`
    (`ORCAMON_ORCA`) check follows; the `refusals` list (ORCA entries 10472-10499); the "ls
    sees the ORCA-level job" check 10539.
  - `test_input_describes_a_crest_toml` 10545: the `x2` derive 10580-10584 (with
    `--orca-memory 3000 --orca-threads 4`) and its check asserting `orca line  ! r2scan-3c def2/J`
    10586-10591.
  - `test_the_docs_describe_running_xtb_and_crest` 11164: its two ORCA checks 11180-11190.
- `README.md`: the "**A level that calls ORCA.**" paragraph 820-836; the `### orcamon derive`
  help block between fences at 1336 and 1406.
- `src/orcamon/skill/crest.md` (92 lines): "## An ORCA level" 59-81, whose first paragraph
  61-68 names the removed flags and `%cpcm`; the checklist item at 49.
- Text that must go (grep at `c4a6538`): `--orca-memory`, `--orca-threads`, `--orca-template`
  and `%cpcm` appear in README.md (825-830, the help block) and crest.md (62-68) only.

## Conventions

- Tests are `check("<sentence>", <bool>, <evidence>)` calls; a pass count is the `^  pass`
  lines. Entries added to or removed from a list that is checked once (`traps`, `refusals`)
  change no count.
- A test that changes `os.environ` restores it in a `finally`.
- README `--help` blocks are pasted at `COLUMNS=90`, byte for byte from the parser.
- Line numbers in this plan are at `c4a6538`; an earlier task's edits shift them, so find the
  code by the function, check name or quoted text given beside each number.

---

# Phase 1 — the fixes

### CF1 — derive writes a one-line template, loses the flags that cannot work, allows --hold

**Why:** `orca_template_text` (cresttoml.py:288-298) writes a comment line plus `%maxcore` and
`%pal` lines, all of which CREST garbles (§ Facts), and it must be fixed before CF2 makes `check` refuse such templates (or the existing derive and run tests would fail); `--orca-template` copies multi-line files;
`--hold` is refused (commands.py:1307-1309) although it was measured to work.
**Depends on:** none.
**Files:** `src/orcamon/core/cresttoml.py`; `src/orcamon/cli/__init__.py`; `src/orcamon/cli/commands.py`; `tests/test_orcamon.py`.

**Do:**
1. `cresttoml.orca_template_text`: becomes `def orca_template_text(line: str) -> str:` returning
   `line.strip() + "\n"`; docstring: the one `!` line CREST passes to ORCA (D1), to which CREST
   adds EnGrad and the coordinates.
2. `cli/__init__.py`: delete `--orca-template`, `--orca-memory`, `--orca-threads` and the
   mutually exclusive group; `--orca-input LINE` becomes a plain `p.add_argument` with help
   `"with --method orca: the ORCA ! line, written to job.orcatemplate; put PALn and CPCM(...) on it"`.
3. `commands._derive_command_job`'s ORCA block (1294-1330) becomes, in this order:
   `orca_flags = (args.orca_cmd, args.orca_input)`; method not `orca` and any not None →
   `"--orca-cmd and --orca-input work with --method orca"`; then when `args.method == "orca"`:
   `args.orca_input is None` → `"--method orca needs --orca-input: the ORCA ! line"`;
   `args.solvent is not None` → `"--method orca takes no --solvent: put solvation on the --orca-input line, e.g. CPCM(water)"`;
   not `args.orca_input.strip().startswith("!")` → `'--orca-input must be an ORCA ! line, e.g. "! r2scan-3c"'`;
   `"\n" in args.orca_input or "\r" in args.orca_input` → `"--orca-input must be one line: CREST passes only a template's first line to ORCA"`;
   then `runner.find_orca` exactly as now; then
   `orca_template = cresttoml.orca_template_text(args.orca_input)`. Delete the `--hold` refusal
   and the memory/threads/template refusals.
4. `cmd_derive`'s guard (1427-1437): drop `args.orca_template`, `args.orca_memory` and
   `args.orca_threads` from `crest_only`; the message is unchanged.
5. `test_derive_writes_a_crest_job`:
   - delete the `mine.template` line (10393) and the whole `o2` derive and check (10425-10437);
   - the `o1` derive uses `"--orca-input", "! r2scan-3c def2/J PAL4"` and no `--orca-memory` or
     `--orca-threads`; `orca_template` (expected) becomes `"! r2scan-3c def2/J PAL4\n"`;
     `orca_toml` is unchanged;
   - in `refusals`: the "needs --orca-input or --orca-template" entry's substring becomes
     `"--method orca needs --orca-input"`; delete the `--hold`, `go with --orca-input`,
     `--orca-threads must be at least 1`, `no such file` and `not allowed with argument` entries;
     add `(["--crest","ancopt","--method","orca","--orca-cmd",str(fake),"--orca-input","! r2scan-3c\n%maxcore 3000"], "--orca-input must be one line")`,
     `(["--crest","ancopt","--method","orca","--orca-cmd",str(fake),"--orca-input","! x","--orca-memory","100"], "unrecognized arguments")`,
     `(["--crest","ancopt","--method","orca","--orca-cmd",str(fake),"--orca-template","t.inp"], "unrecognized arguments")`;
   - after the `o3` check add one check: derive `h1`
     (`--crest imtd-gc --method orca --orca-cmd <fake> --orca-input "! r2scan-3c" --hold 0:3`)
     exits 0; `h1/job.toml` has the lines `constraints = "job.xcontrol"` and `method = "orca"`;
     `h1/job.xcontrol` contains `$constrain` and `$metadyn`; `h1/job.orcatemplate` is
     `"! r2scan-3c\n"`.
6. `test_input_describes_a_crest_toml`: the `x2` derive uses `"--orca-input", "! r2scan-3c def2/J PAL4"`
   with no `--orca-memory`/`--orca-threads`, and its check asserts
   `orca line  ! r2scan-3c def2/J PAL4` instead of `orca line  ! r2scan-3c def2/J`.

**If unsure:** if `"unrecognized arguments"` is not in stderr for a removed flag, use the text
argparse prints for an unknown flag (exit 2 either way) and note the deviation.

**Acceptance:**
- `o1/job.orcatemplate` is exactly `! r2scan-3c def2/J PAL4` plus a newline, one line.
- `grep -n "orca_memory\|orca_threads\|orca_template is not None\|--orca-template\|%maxcore\|%pal" src/orcamon/cli/*.py src/orcamon/core/cresttoml.py`
  shows only `CREST_31_ORCA_KEYS`/`ORCA_KEYS` entries, `template_problems`/`template_is_parallel`
  text, and `write_crest_job`'s `orca_template` parameter: nothing that writes or parses the
  removed flags.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `870 pass` / `0 failure(s)`
  (one check removed, one added).

---

### CF2 — check refuses a template of more than one line and warns about mpirun

**Why:** the installed CREST garbles every template line after the first (§ Facts), yet
`template_problems` (src/orcamon/core/cresttoml.py:163-194) accepts any number of lines, and
nothing warns that a `PAL` run needs `mpirun`.
**Depends on:** CF1 (after it, every template `derive` writes is one line).
**Files:** `src/orcamon/core/cresttoml.py`; `tests/test_orcamon.py`.

**Do:**
1. In `template_problems`, after the loop and before the "no ! line" check, when
   `len(text.splitlines()) > 1` append
   `f"{name}: CREST passes only a template's first line to ORCA (the rest arrives garbled): put the whole ORCA input on one ! line"`.
   Add a sentence saying so to its docstring ("measured with CREST 3.0.2").
2. Add `import shutil` to the imports (14-19). Add
   `def template_is_parallel(text: str) -> bool:` True when any line's `lstrip().lower()` starts
   with `!` or `%` and contains `pal` (CREST's own test, § Facts).
3. In `check_crest_job`'s template branch (452-456), after the `template_problems` loop: when
   `template_is_parallel(text)` and `shutil.which("mpirun") is None`, append the warning
   `Finding("crest_orca_mpirun", f"{template}: PAL makes CREST run ORCA in parallel, which needs mpirun, and mpirun is not on PATH")`.
4. `test_check_reads_a_crest_toml`: add `"! r2scan-3c\n%maxcore 3000\n"` and
   `"! r2scan-3c\n\n"` to `traps`, and change the `trap_ok` template to
   `"! r2scan-3c def2/J PAL4\n"` (its check's sentence stays). Then add one check: with
   `os.environ["PATH"]` set to an empty directory `root / "nopath"`,
   `run("pal_nompi", ok, {"job.orcatemplate": "! r2scan-3c PAL4\n"})` has a `crest_orca_mpirun`
   warning and `run("serial", ok, {"job.orcatemplate": "! r2scan-3c\n"})` has none; with PATH set
   to a directory `root / "mpi"` holding an executable file `mpirun` (mode 755, any content),
   `run("pal_mpi", ok, {"job.orcatemplate": "! r2scan-3c PAL4\n"})` has none. Restore PATH in a
   `finally`.

**If unsure:** if another part of `check` needs PATH and fails with the empty PATH, keep the
assertions, set PATH to a directory holding only what that part needs, and note the deviation.

**Acceptance:**
- The modified traps check and the new mpirun check pass; no other check changed.
- `orcamon check` on a directory whose `job.toml` names a two-line template exits 1 with the
  "first line" error (the traps check shows it).
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `871 pass` / `0 failure(s)`.

---

### CF3 — the README and the skill say what really works

**Why:** README.md:820-836 and crest.md:61-68 describe `--orca-memory`, `--orca-threads`,
`--orca-template`, a `%cpcm` block and a refused `--hold`, none of which is true after CF1 and CF2.
**Depends on:** CF2.
**Files:** `README.md`; `src/orcamon/skill/crest.md`; `tests/test_orcamon.py`.

**Do:**
1. `README.md`: replace the "**A level that calls ORCA.**" paragraph (820-836) with (rewrap freely):

   > **A level that calls ORCA.** `--method orca` writes a level that runs ORCA for every energy
   > and gradient, with only the two keys every CREST 3 build reads: `orca_cmd` (`--orca-cmd PATH`;
   > default `$ORCAMON_ORCA`, else `orca` on PATH, written as an absolute path) and
   > `orca_template = "job.orcatemplate"`. `--orca-input "! …"` is written there as the whole
   > template: CREST passes only a template's first line to ORCA (the rest arrives garbled), so
   > parallelism (`PAL4`) and solvation (`CPCM(water)`) go on that line, and ORCA's memory stays at
   > its own default. CREST adds `EnGrad` and the coordinates, takes the charge and multiplicity
   > from the level, and runs ORCA in `calculation.level.1/`, which it removes afterwards.
   > `--solvent` is refused with it; `--hold` works as for a GFN level. `check` reports a template
   > of more than one line, and what else CREST would refuse (a `!` line containing `opt`, `freq`
   > or `md` anywhere, so `SMD` cannot be used; `$new_job`), warns when `PAL` needs an `mpirun`
   > that is not on PATH, and warns on every ORCA level (`crest_orca_cost`): an optimization is
   > faster as a plain ORCA job, and a search or dynamics makes thousands of ORCA calculations. A
   > hand-written level's CREST 3.1 keys (`orca_input`, `orca_memory`, `orca_maxcore`, `ncores`, a
   > level's `threads`) get a warning: CREST 3.0 stops on a key it does not know. `orcamon run`
   > starts ORCA under `crest`, and `orcamon stop` ends the whole tree.

2. Regenerate the `### orcamon derive` help block: replace the lines between its fences with the
   output of `COLUMNS=90 .venv/bin/orcamon derive --help`, byte for byte.
3. `src/orcamon/skill/crest.md`, "## An ORCA level": replace its first paragraph (61-68) with:

   > `--method orca` writes a level that calls ORCA: CREST runs one ORCA calculation for every
   > energy and gradient. `--orca-input "! …"` is the whole ORCA input, written to
   > `DIR/job.orcatemplate`: CREST passes only a template's first line to ORCA, so put
   > parallelism (`PAL4`) and solvation (`CPCM(water)`) on that line; ORCA's memory stays at its
   > default. `--orca-cmd PATH` is the ORCA binary (default `ORCAMON_ORCA`, else `orca` on PATH).
   > The charge and multiplicity come from the job. `--solvent` is refused with it, and because
   > CREST refuses a `!` line containing `opt`, `freq` or `md` anywhere, `SMD` cannot be used.
   > `--hold` works as for a GFN level.

   and in its last paragraph (79-81) replace "It also reports what CREST would refuse in the
   template," with "It also reports a template of more than one line and what else CREST would
   refuse, warns when `PAL` needs a missing `mpirun`,". Keep the file under 100 lines.
4. `test_the_docs_describe_running_xtb_and_crest`, its two ORCA checks (11180-11190): the README
   check requires `--method orca`, `--orca-input`, `job.orcatemplate`, `crest_orca_cost` and
   `first line`, and requires the absence of ``(`check` refuses it``, `--orca-memory`,
   `--orca-threads`, `--orca-template` and `%cpcm`; the skill check requires `--orca-input`,
   `job.orcatemplate`, `crest_orca_cost`, `explicit yes` and `first line`, and the absence of
   `--orca-memory`, `--orca-threads`, `--orca-template` and `%cpcm`. Same two checks, same names.

**If unsure:** the prose is given in full; change wording only to fit a line, never the facts
(one line, PAL and CPCM on it, memory at ORCA's default, `--hold` works, `SMD` cannot be used).

**Acceptance:**
- `grep -n -- "--orca-memory\|--orca-threads\|--orca-template\|%cpcm" README.md src/orcamon/skill/*.md`
  prints nothing.
- The README `### orcamon derive` block is byte-identical to `COLUMNS=90 .venv/bin/orcamon derive --help`
  (compare the lines between its fences with `diff`).
- `test_the_skill_examples_run`, `test_the_skill_reference_matches_the_parser`,
  `test_the_skill_follows_the_authoring_guide` pass.
- test_monitor ends `527 pass` / `0 failure(s)`; test_orcamon ends `871 pass` / `0 failure(s)`.

---

## Out of scope

1. Reporting the template bug to CREST upstream (D6).
2. Passing ORCA's `%maxcore` or any `%` block through CREST: impossible with the installed build.
3. Measuring `--hold`'s `$metadyn` part under an ORCA level (only `$constrain` in `ancopt` was run).
4. CREST 3.1's ORCA keys; reading ORCA's own files from a CREST run.

## Progress template

```markdown
# CREST ORCA level fixes — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA_FIXES.md`. Branch `master` from `master` (`c4a6538`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CF1 derive writes one line, drops three flags, allows --hold | TODO | | | |
| CF2 one-line templates and the mpirun warning in check | TODO | | | |
| CF3 README and skill | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 870 |
| CF1 | 527 | 870 |
| CF2 | 527 | 871 |
| CF3 | 527 | 871 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
