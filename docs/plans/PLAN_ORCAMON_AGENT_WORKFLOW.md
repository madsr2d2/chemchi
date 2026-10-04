# orcamon — the agent workflow around a job (WF1–WF11)

**Written:** 2026-10-04. **Verified against:** `master` at `e58432b` (every file, signature and line below was read there; suite counts 424/530 were measured there).
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_AGENT_WORKFLOW_PROGRESS.md` (template at the end).

An ORCA agent session (`~/masterThesis/orcamon_session.md`, 2026-10-04) spent 80 tool calls and a large context on ONE transition state: 30 raw shell calls (`mkdir`, `cp`, `rg`, `ls`, `du`, `ps`) beside 39 `orcamon` calls, two `ls -la` dumps of a directory holding ~13,500 scratch files, four raw passes over a 60 MB `job.out` to recover facts orcamon did not print, and a killed Hessian that `show` still called `running`. This plan closes the gaps that cost those calls, without changing any number or behaviour a current test pins except the deliberate schema bump and the whole-log `--grep`. It also removes the TUI's stale command palette (the `?` keys panel replaced it) and adds an in-place replace path, so a retry can overwrite the seed instead of accumulating a new directory — always after the agent asks. **The goal a deviation must still meet:** an agent can start, inspect, derive, replace and clean up an ORCA job through `orcamon` alone — no hand-written geometry, no `ls` of scratch, no raw `grep` of the log, no `rm -rf` — and every existing read command answers exactly as it did.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and report tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | 424 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` | 530 `pass` lines, last line `0 failure(s)` | ~90 s; give the bash call a timeout of at least 300000 ms |

Count `pass` lines with `<command> | grep -c '^  pass'`. Each task states the count it must end at.

Every task runs both commands, with the stated environment variables. There is no `run_gates.py` in this repository; `tests/test_monitor.py` and `tests/test_orcamon.py` are the whole suite.

A new test is invisible until its name is added to the explicit list in `if __name__ == "__main__":` at the bottom of the file it lives in. Every task that adds a test must add its call to that list.

The two files never define the same top-level name; a fixture both need lives in `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- the measured baseline differs from `424`/`530` (`test_monitor`/`test_orcamon`) for a reason other than this plan's own earlier tasks (report the measured counts);
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing that test's assertion, expected value or tolerance — the ONLY exceptions are the two schema assertions this plan names in WF4;
- `test_the_skill_names_every_command` cannot pass without putting a state-changing example (`derive`, `clean`) into a fenced skill block (`test_the_skill_examples_run` would then run it);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never edit `CLAUDE.md`, the root `README.md` or a progress file of another plan; they are the user's. (`src/orcamon/SKILL.md` is orcamon's and every task that names it must edit it.)
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never add a new root `test_*.py` file; new tests go in `tests/test_monitor.py` or `tests/test_orcamon.py`.
- Never change an existing test's assertion, expected value or tolerance, except the two schema assertions WF4 names.
- Never add a dependency. `core` and `cli` import only the standard library at module level (`test_the_core_needs_only_the_standard_library`).
- Never put thesis paths, job names or chemistry names into orcamon's package code or its shipped skill (`test_the_skill_is_general`).
- Never change the JSON contract except where a task says so: WF4 adds `hessian_incomplete` and bumps `REPORT_SCHEMA` to `4`; WF3 adds keys to the `input` document (not the report); no other key is added or removed.
- Never touch a real job: every test builds a synthetic tree under `tempfile.TemporaryDirectory()`, and no task starts ORCA. Anything that would start the TUI sets `HERDR_ENV=0`.
- Never run `orcamon` against the user's cache or state: every manual command sets `XDG_CACHE_HOME` and `XDG_STATE_HOME` to `/tmp/orcamon_wf/`.

## Scope

**In scope:** `orcamon files` (WF1); whole-log `tail --grep` (WF2); the setup facts `input` prints (WF3); the incomplete-numerical-Hessian flag and the schema bump (WF4); `orcamon derive` (WF5); `check`'s quoted-Hessian validation and frequency-cost estimate (WF6); a launched job's recorded pid in liveness (WF7); `orcamon clean --scratch` (WF8); disabling the TUI command palette (WF9); `derive --replace` and `edit --replace` with backups and an explicit `--yes` (WF10–WF11); the tests for each; `src/orcamon/SKILL.md` where a task names it.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | One plan covers all eight fixes the session review proposed, in three phases: bounded reading (WF1–WF2), the setup facts (WF3–WF4), the manipulation workflow (WF5–WF8). | user, 2026-10-04 |
| D2 | `orcamon files JOB` reports per-family COUNTS and BYTES, never one line per file, so a directory of 13,500 scratch files costs a handful of lines. Families are matched by name; unmatched files roll into `other`. | planner, 2026-10-04 |
| D3 | `tail --grep` searches the WHOLE output, streamed in bounded chunks, keeping the last `n` matches; it stops being limited to the last 2000 lines. The text it prints for a match is unchanged, so existing tests hold. | planner, 2026-10-04 |
| D4 | The setup facts go in `orcamon input`: the solvation model and solvent, the QM/active atom groups, the constraints (frozen atoms), and the initial-Hessian source (`Calc_Hess true` or `inhess Read` + `InHessName`). The `input` JSON document gains keys; it is not the report and is not schema-pinned. | planner, 2026-10-04 |
| D5 | `show`/`ls --json` gain `hessian_incomplete` (bool) and a `hessian_incomplete` attention flag when ORCA printed `It seems that the Numerical calculation ISN'T COMPLETE!`. `REPORT_SCHEMA` goes `3` → `4`, and the two tests that pin `3` are edited in the same task (the only test edits this plan allows). | user, 2026-10-04 |
| D6 | `orcamon derive SRC --draft DIR` writes a NEW job from one of SRC's geometries using the source input's text: `--keywords "! ..."` replaces every `!` line, omitting it keeps the source's. It never edits geometry itself; the geometry comes from `_requested_point` (`--cycle`/`--step`/`--point`, else the latest printed, else the file/input geometry). It reuses `draft.write_draft`, checks the draft, and focuses it. | planner, 2026-10-04 |
| D7 | `check` treats a relative `InHessName "FILE"` that is not beside the input as an ERROR (`hessian_file`), and reports an estimated frequency cost `hessian_displacements = 6 × atoms` when the run types include a `*Freq` kind. The estimate is labelled "about": the observed full-system run printed 894 gradients for 150 atoms, `6 × 150 − 6`. | planner, 2026-10-04 |
| D8 | A job `orcamon run` started records its pid in `<stem>.orca.pid` beside the output; liveness reads that file first, so a recorded pid that is no longer alive makes the job STOPPED even where `auto` would otherwise call it `running` on unknown liveness. A job with no pidfile behaves exactly as now. | planner, 2026-10-04 |
| D9 | `orcamon clean JOB --scratch` deletes ONLY `job_D*`, `*.cosmo`, `*.gbw*` and `*.tmp` directly in the job's directory; it keeps the input, output, Hessian and geometry files. It refuses without `--yes`; `--dry-run` prints what it would remove and removes nothing. | user, 2026-10-04 |
| D10 | Every task that registers a command or changes a flag updates `src/orcamon/SKILL.md` in the same commit, because `test_the_skill_names_every_command` fails otherwise. New commands are named in inline backticks; `derive` and `clean` never go into a fenced block (`test_the_skill_examples_run` executes fenced lines). | planner, 2026-10-04 |
| D11 | The root `README.md` is left alone this plan (out of scope): the user is editing it, and two tests read it. README coverage of the new commands is a follow-up. | user, 2026-10-04 |
| D12 | The `input` document's `hessian` field reports the raw source; WF6's `check` consumes `orca_input.initial_hessian` so the parsing lives in one place. | planner, 2026-10-04 |
| D13 | Commits go straight to `master`, one per task. The workspace was clean of everything except the group-selection run's GS10 docs at planning time; the hand-off waits for that run to commit and the tree to be clean. | user, 2026-10-04 |
| D14 | The TUI's command palette is turned off (`MonitorApp.ENABLE_COMMAND_PALETTE = False`). The `?` keys panel is where keys are learned now, and the palette's system-command list (theme, quit) is stale beside it. | user, 2026-10-04 |
| D15 | A retry may REPLACE the seed in place instead of making a new directory: `derive --replace` (and `edit --replace`) rewrite the source job's `<stem>.inp` and the geometry it points at (or its inline `* xyz` block), backing up the old `.inp` as `<stem>.inp.bak` and the old geometry as `<name>.bak`. It needs an explicit `--yes`, and `--replace` and `--draft` are mutually exclusive; the default stays a new directory. | user, 2026-10-04 |
| D16 | When the agent is about to set up a new calculation from an existing job, it ALWAYS asks the person first whether to make a new directory or replace the seed in place, and never passes `--replace` without their explicit yes. This is a skill rule (`src/orcamon/SKILL.md`), enforced in the tool by the required `--yes`. | user, 2026-10-04 |

## Facts (verified 2026-10-04)

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3. orcamon is installed editable in that venv. The repository root is `/home/madsr2d2/dev/orcamon`; the package is `src/orcamon/`. No ORCA job is running. No network is needed or allowed.

**Suite baseline (after the group-selection run's GS10 lands).** `tests/test_monitor.py`: 424 `pass`, `0 failure(s)`, ~1 s. `tests/test_orcamon.py`: 530 `pass`, `0 failure(s)`, ~90 s. GS10 adds `test_the_docs_name_group_selection` (2 `check` calls) to `test_orcamon.py`, taking it from 528 to 530; if the tree is not at that state, stop per § Execution.

**Test harness.**
- `tests/test_orcamon.py`: `check(label, ok, detail="")` (line 36) prints `  pass`/`  FAIL` and appends to `FAILURES`; `_orcamon(argv) -> (exit code, stdout, stderr)` (line 323) runs the CLI in-process; `_json(argv) -> (code, doc|None, err)` (line 334); `class _Tree` (line 343) builds the synthetic tree in a temp dir, sets `XDG_CACHE_HOME` and `COLUMNS=120`, registers the `test` liveness probe, and offers `t.run(*argv)` and `t.json(*argv)`. `t.args` is `["--root", <tree>, "--liveness", "test"]`. `t.root` holds `opt_done`, `opt_maxiter`, `ts/final`, `scan_done`, `scan_running`, `scan_profile`, `broken`, `not_yet`, `spaced` (`_tree`, line 271). `_Tree.__exit__` is at line 365.
- `tests/test_monitor.py`: `check` (line 289), `_feed(state, text)` (line 295), `_report_job(state, inp_text, liveness, now=None)` (line 316).
- Both files run tests from the explicit `if __name__ == "__main__":` list at the bottom; a test not listed never runs.

**Skill tests.** `tests/test_orcamon.py`: `_skill_mentions(text)` (line 5880) counts `orcamon <word>` inline in backticks OR at the start of a line inside a fenced block; `_skill_examples(text)` (line 5897) extracts every `orcamon ...` line in a fenced block and `test_the_skill_examples_run` (line 5931) runs each against a "clean" tree holding `opt_done`, `scan_profile`, `ts`, asserting the stated exit code; `test_the_skill_names_every_command` (line 5919) requires the registered set and the mentioned set to be equal; `test_the_skill_reference_matches_the_parser` (line 5952) checks the generated reference lists every command and flag; `test_the_skill_is_general` (line 6012) forbids `masterThesis`, `computational/C`, `C8_`, `orca_io`, `homelab` in the skill text.

**Standard-library rule.** `tests/test_orcamon.py::test_the_core_needs_only_the_standard_library` (line 85) imports every `orcamon.core` and `orcamon.cli` module with `textual`, `rich`, `plotext`, `matplotlib`, `numpy`, `PIL` and `psutil` refused, then runs `ls`, `show` and `wait`. New core modules must be stdlib-only.

**Commands and CLI** (`src/orcamon/cli/__init__.py`): `subcommands(parser)` returns name → parser in registration order; `add(name, help_, example, func)` registers one. `src/orcamon/cli/commands.py` holds each `cmd_*`. `TAIL_CAP = 400` (line 43) and `TAIL_GREP_WINDOW = 2000` (line 44). `cmd_tail` (line 1865) uses `last_lines(job.out_path, TAIL_GREP_WINDOW)` for `--grep` (line 1877); the `--grep` help (line 340) says "among the last {commands.TAIL_GREP_WINDOW}". `_requested_point(args, job)` (line 614) returns the geometry point the flags name; `describe_point(point)` names it. `_load(args, path)` loads a job from an input path. `_check_lines(result)` (line 1106) is the shared check text. The `edit --draft` path (lines 1051–1088) is the template `derive` follows: `draft.write_draft`, `_load`, `inputcheck.check_input`, `steer.current_view`, `_queue_focus`, and `EXIT_JOB_BAD if found.errors else EXIT_OK`.

**Drafts** (`src/orcamon/core/draft.py`): `write_draft(job, atoms, directory, note, keywords=None) -> Draft` (line 107). `Draft(directory, input, geometry, warnings)` (line 42). It refuses an existing directory, copies the source input's text, replaces the `*` geometry with `* xyzfile <c> <m> <stem>.xyz`, writes `<stem>.xyz` via `xyz_text(atoms, note)`, and prefixes `# orcamon draft: <note>`. `keywords` replaces every `!` line (`_with_keywords`, line 70). `DraftError(ValueError)` (line 38). `check_draft(draft, root)` (line 188). `default_draft_dir(job_dir, root)` (line 197).

**Input parsing** (`src/orcamon/core/orca_input.py`): `parse_input(text) -> JobInput` (line 109); `read_input(path)` (line 101); `JobInput` fields at line 72 (keywords, run_types, charge, mult, multilayer, layers, nprocs, maxcore_mb, coords_kind, coords_file, coords_atoms). `_COMMENT_RE` (line 36) strips `#` comments. `qm_atoms(text)` (line 245) returns the first `QMAtoms { ... }` set. `atom_references(text)` (line 221) returns `(name, atoms)` for every `{...}` group and scan line. `_atoms_of(tokens)` (line 193) expands integers and `a:b` ranges; `_reference_atoms(content)` (line 205) reads a group using `_GROUP_ARITY` (line 69: B 2, A 3, D 4, C 1). `RUN_TYPE_KEYWORDS` (line 18) lists every run type; `Freq` kinds are `FREQ`, `NUMFREQ`, `ANFREQ`.

**Input check** (`src/orcamon/core/inputcheck.py`): `check_input(job) -> InputCheck` (line 50); `InputCheck` fields at line 32 (`atoms, electrons, charge, mult, errors, warnings`); `Finding(code, message)` (line 26). It reads `job.inp_path.read_text(errors="replace")` at line 61, and `job.state.path` is the job directory.

**Parser** (`src/orcamon/core/parser.py`): `JobState` (line 291); `has_out`, `crashed_marker`, `normal_completion`, `hessian_done`, `hessian_total` (lines 381–382). `_NUMFREQ_HEADER_RE` (line 123), `_DISPLACEMENT_RE` (line 124). `_RARE_MARKERS_RE` (line 154) is the literal prefilter; `_LINE_OF_INTEREST_PARTS` (line 181) joins it into `_LINE_OF_INTEREST_RE` (line 191); a marker whose literal is in neither is never read. `feed_line` (line 496), `feed_text` (line 503), `_feed_marker` (line 579). `reset_for_restart` copies every field from a fresh instance. `validate.py::MARKER_CASES` (line 64) is a `(line, predicate)` list; `validate.check_markers()` drives each through the whole path and `test_every_marker_reaches_its_parser` (test_monitor.py line 1941) asserts it returns 0.

**Status and report** (`src/orcamon/core/status.py`, `report.py`): `FLAG_CODES` (status.py line 128) is the JSON contract for flag codes; `attention(state, inp, status, now)` (line 139) builds the flags; `compute_status(state, liveness, now)` (line 68) returns RUNNING for `alive is None` while the output is younger than `QUIET_AFTER_S` (1800 s) — the cause of the session's stale `running`. `REPORT_SCHEMA = 3` (report.py line 28); `JobReport` fields end at line 106 with `attention`; `to_dict` drops keys starting with `_`; `build_report(job)` builds it; `report_lines(report)` renders text. `test_monitor.py::test_report_keys_are_stable` (line 2618) pins the key set and `REPORT_SCHEMA == 3` (line 2636); `tests/test_orcamon.py::test_a_numerical_hessian_job_reports_progress` (line 408) pins `doc["job"]["schema"] == 3` (line 420).

**Run and liveness** (`src/orcamon/core/runner.py`, `liveness.py`): `start_orca(orca, job_dir, stem, settle) -> (pid, returncode|None, tail)` (line 192); `alive(pid) -> bool` (line 120) reads `/proc/<pid>/stat` and counts a zombie as not alive; `driver_pids(job_dir, stem)` (line 127). `Status`/`QUIET_AFTER_S` in status.py. `Job.refresh` is where liveness and status are attached (`src/orcamon/core/job.py`).

**Where `derive`'s focus is queued** (`commands.py`): `steer.current_view()` returns the person's TUI view dict (with `root` and `pid`) or None; `_queue_focus(view, file, atoms=...)` queues the focus. The `edit --draft` path at lines 1059–1065 is the exact pattern.

## Conventions

- Match the surrounding code: one-line comments where the reason is not obvious; docstrings say WHY.
- New tests go in the file the task names, use `check(...)` for every assertion, build their trees under `tempfile.TemporaryDirectory()`, and are added to that file's `__main__` list.
- Expected values are the hand-derived ones written in this plan, never values copied from a run.
- Any environment variable or module attribute a test changes is restored in a `finally:`.
- When a `--json` document changes, add the key in `cmd_*` and assert it in the task's test, in the same commit.
- No network access.

---

# Phase 1 — read a job's setup without flooding

### WF1 — `orcamon files JOB`: a directory's files in a handful of lines

**Why:** In the session, `ls -l` of a TS directory holding `job_D*`, `.cosmo` and `.gbw` files returned ~470 lines (~50 KB) twice, and both stayed in context for the rest of the session (transcript lines 941–1414 and 1951–2421; 13,476 `job_D*` files counted later). Agents reach for `ls` because orcamon has no bounded way to see what a job directory holds.

**Depends on:** none.
**Files:** `src/orcamon/core/inventory.py` (new), `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/core/inventory.py` (stdlib only), define the families as an ordered list of `(name, compiled_regex)`; the FIRST family whose regex matches a file's name wins, so `job_D00001.cosmo` is `displaced`, not `cosmo`:
   - `displaced`: `job_D\d+` (any extension) — ORCA's per-displacement gradient scratch
   - `cosmo`: names ending `.cosmo`
   - `gbw`: names ending `.gbw`, `.gbw1` or `.gbw2`
   - `tmp`: names ending `.tmp`
   - `hessian`: names ending `.hess` or `.carthess` (including `<stem>.001.hess`)
   - `log`: names ending `.out` or `.out.<n>`
   - `input`: names ending `.inp`
   - `other`: everything else
   Expose `SCRATCH_FAMILIES = ("displaced", "cosmo", "gbw", "tmp")` at module level for WF8 to import.
2. Define `group_files(directory) -> Inventory` where `Inventory` is a dataclass with `total_files: int`, `total_bytes: int`, and `groups: list[Group]`; `Group(name: str, files: int, bytes: int)`; every group that matched is present, in the order above, and `other` is present only when non-zero. Walk with `os.scandir(directory)` only (no recursion) and skip directories.
3. In `cli/__init__.py`, register the command next to `show`:
   ```python
   p = add("files", "a job directory's files grouped by kind: counts, bytes and the newest",
           "orcamon files opt/ts", commands.cmd_files)
   _job(p)
   _output(p)
   ```
4. In `commands.py`, implement `cmd_files`: text lines, one per group, `f"{name:<10} {files:>7} file(s)  {human_bytes:>10}"` plus a `total` line and the input/log names with their bytes; `--json` emits `{"job", "dir", "total_files", "total_bytes", "groups": [{"name", "files", "bytes"}]}`. Use `Out(args.max_lines)` for text. The command is read-only and exits `_job_exit(job)`.
5. Add `human_bytes(n)` to `inventory.py` (`B`, `kB`, `MB`, `GB`, `TB`, base 1000 or 1024 — pick 1024 and say so in a comment) so text is bounded.
6. In `src/orcamon/SKILL.md`, add `orcamon files` to the `## Start here` fenced block as `orcamon files JOB` (read-only, exits 0 on the test tree) and one sentence: use it instead of `ls -l`/`du` on a job directory.
7. In `tests/test_orcamon.py`, add `test_files_summarises_a_job_directory` (near `test_the_other_commands_answer_boundedly`, and add its call to `__main__`). It opens `tempfile.TemporaryDirectory()`, creates a directory with exactly eight files (`job.inp`, `job.out`, `job.hess`, `job_D00001.gbw`, `job_D00002.gbw`, `job_D00003.gbw`, `job_L_QM2.xtb.cosmo`, `job_extra.tmp`), runs `_json(["--root", tmp, "--liveness", "mtime", "--no-cache", "files", tmp, "--json"])`, and makes exactly FOUR `check(...)` assertions: (1) the `displaced` group's `files == 3`; (2) the `cosmo` group's `files == 1` and the `tmp` group's `files == 1`; (3) `doc["total_files"] == 8`; (4) the text form (`_orcamon`) contains no scratch file name (no `job_D`, `.cosmo`, `.tmp` substring) and does contain `displaced`.

**If unsure:** if ORCA names its per-displacement files with a stem other than `job` (it uses the input stem), match the family by the `_D\d+` infix rather than by `job_D`; state the pattern used in the commit message.

**Acceptance:**
- `cd /home/madsr2d2/dev/orcamon && HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **4** checks this task adds, to **534** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **424** `pass` (unchanged).
- `orcamon files opt_done --json` on the synthetic tree has a `groups` key and no key per individual file.

---

### WF2 — `tail --grep` searches the whole log

**Why:** `tail --grep` searches only the last 2000 lines (`TAIL_GREP_WINDOW = 2000`, `commands.py:44`). In the session the agent needed setup lines near the TOP of the file (the solvation scheme, the constraints ORCA imposed, the `inhess Read` confirmation) and had to fall back to raw `rg` on the 60 MB file, four times. Retrieving a line by reading the whole log in chunks is bounded memory, not bounded meaning.

**Depends on:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `commands.py`, replace the tail-window use in `cmd_tail` with a whole-file streaming search. Add:
   ```python
   def grep_lines(path: Path, rx: "re.Pattern[str]", keep: int) -> list[str]:
       """Every line of `path` matching `rx`, streamed in bounded chunks, the
       last `keep` of them. Bounded memory: one chunk plus the kept lines."""
   ```
   Read the file in `READ_CHUNK_BYTES` blocks with a `carry` for the partial last line (copy the pattern in `scan_errors`, `commands.py:1753`), apply `rx.search` to each complete line, append to a `collections.deque(maxlen=keep)`. Return `list(deque)`.
2. In `cmd_tail`, when `args.grep`, compile the pattern as now and set `lines = grep_lines(job.out_path, rx, n) if n else []`. Delete `TAIL_GREP_WINDOW` and its uses.
3. Update the `--grep` help (`cli/__init__.py`, line 340) to `"only lines matching REGEX; the whole output is searched"`.
4. In `src/orcamon/SKILL.md`, change the "`orcamon tail JOB --grep REGEX` searches the end of the output" sentence (line ~155) to say the whole output is searched.
5. In `tests/test_orcamon.py`, add `test_tail_grep_searches_the_whole_log` (add its call to `__main__`): under `tempfile.TemporaryDirectory()`, write a job dir with `job.inp` (`! B97-3c Opt`) and a `job.out` whose FIRST line is `A_UNIQUE_SETUP_LINE`, followed by 2500 filler lines, followed by one final line. Run `_orcamon(["--root", tmp, "--liveness", "mtime", "tail", tmp, "--grep", "A_UNIQUE_SETUP_LINE"])` and make exactly TWO `check(...)` assertions: (1) exit 0 and stdout is exactly the one matching line (`out.strip() == "A_UNIQUE_SETUP_LINE"`); (2) a pattern matching nothing prints nothing and exits 0.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **536** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **424** `pass`.
- `grep -n "TAIL_GREP_WINDOW" src/orcamon` returns nothing.

---

# Phase 2 — surface the setup facts

### WF3 — `orcamon input` reports solvation, regions, constraints and the Hessian source

**Why:** In the session the agent read `job.out` with raw `rg`/`sed`/`read` to answer "which solvation scheme", "which atoms are frozen", and "was a Hessian read" (transcript lines 4195–4348, 4458–4631, 4663–4687). All four facts are in the INPUT, which orcamon already parses, and `input` prints none of them.

**Depends on:** none.
**Files:** `src/orcamon/core/orca_input.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `orca_input.py`, add four module functions (`named_atom_groups`, `initial_hessian` and `constraints` each strip comments with `_COMMENT_RE.sub("", text)` first):
   - `solvation(keywords: list[str]) -> dict | None`: match the first token whose base (text before any `(`) is, case-insensitively, one of `ddcosmo`, `cpcmx`, `cpcm-x`, `alpb`, `cpcm`, `smd`, `cosmo`; return `{"model": <as written>, "solvent": <inside the parentheses or None>}`. A token may be `ddCOSMO(Water)`.
   - `named_atom_groups(text) -> list[tuple[str, list[int]]]`: every `QMAtoms`, `ActiveAtoms`, `Hybrid_Hess` and `TS_Active_Atoms` `{ ... }` block, in file order, each with its atoms expanded by `_atoms_of` (None-safe: an unexpandable group is skipped). Case-insensitive.
   - `initial_hessian(text) -> dict | None`: if a line matches `^\s*inhess\s+(\S+)` return `{"kind": "inhess", "mode": <the word>, "file": <InHessName value or None>}`; else if a line matches `^\s*Calc_Hess\s+(true|false)\s*$` return `{"kind": "Calc_Hess", "value": <bool>}`; else None.
   - `constraints(text) -> list[list[int]]`: every group of the form `{ C <atoms> C }` (case-insensitive), atoms expanded by `_atoms_of`; a range `128:136` expands. A group that does not expand is skipped.
2. Add matching fields to `JobInput` (line 72): `solvation`, `region_groups`, `constraints`, `initial_hessian`, each defaulting to `None` (use `field(default=None)`), and populate them in `parse_input`: `job.solvation = solvation(job.keywords)`, `job.region_groups = named_atom_groups(text)`, `job.constraints = constraints(text)`, `job.initial_hessian = initial_hessian(text)` (the `text` already has its comments stripped at line 110).
3. In `commands.py::cmd_input` (line 1708), add to `doc`: `"solvation": inp.solvation`, `"regions": {name: atoms for name, atoms in inp.region_groups}` (a dict; if a name repeats, keep the LAST, matching ORCA's own override), `"constraints": inp.constraints`, `"hessian": inp.initial_hessian`.
4. Add text lines to `cmd_input`, before the closing `out.flush()`, only when the value is present:
   - `solvation  {model}({solvent})` or `solvation  {model}`
   - `regions    QMAtoms 11 · ActiveAtoms 150` (name and count per group; "all 150" when ActiveAtoms is absent but QMATOMS is present is NOT printed — print only what the input writes)
   - `frozen     N atoms: i,j,k` (one line per constraint group)
   - `hessian    inhess Read "file"` / `hessian    Calc_Hess true`
   These lines go after the existing `method`/`spin` lines and before `coords`.
5. In `src/orcamon/SKILL.md`, extend the `orcamon input JOB` bullet (`## Looking closer`, line ~87) to say it also reports the solvation model, the QM/active groups, the constraints and the initial-Hessian source.
6. In `tests/test_orcamon.py`, add `test_input_reports_the_setup` (add its call to `__main__`). Build a job under `tempfile.TemporaryDirectory()` with this input (4 atoms, so indices are in range):
   ```
   ! QM/XTB B97-3c ddCOSMO(Water) OptTS Freq TightSCF
   %qmmm
   QMATOMS { 0 1 }
   ActiveAtoms { 0 1 2 3 }
   END
   %geom
     Constraints
       { C 0 1 C }
     end
     Calc_Hess true
   end
   * xyz 0 1
   O 0 0 0
   H 0 0 1
   H 0 1 0
   H 1 0 0
   *
   ```
   Run `_json(["--root", dir, "--liveness", "mtime", "--no-cache", "input", dir, "--json"])` and make exactly SIX `check(...)` assertions: (1) `doc["input"]["solvation"] == {"model": "ddCOSMO", "solvent": "Water"}`; (2) `doc["input"]["regions"] == {"QMAtoms": [0, 1], "ActiveAtoms": [0, 1, 2, 3]}`; (3) `doc["input"]["constraints"] == [[0, 1]]`; (4) `doc["input"]["hessian"] == {"kind": "Calc_Hess", "value": True}`; (5) the text form contains `ddCOSMO(Water)`, `frozen`, and `Calc_Hess`; (6) a second crafted input with `inhess Read` / `InHessName "job.hess"` gives `doc["input"]["hessian"] == {"kind": "inhess", "mode": "Read", "file": "job.hess"}`.

**If unsure:** if `ActiveAtoms` and `QMAtoms` repeat in one input, keep the last group in `regions` and say which won in the commit message. If `_atoms_of` returns None for a group holding a value (a `TS_Mode`-like block), skip it — do not guess.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **6** checks this task adds, to **542** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **424** `pass`.
- `orcamon input <crafted-dir> --json` carries `solvation`, `regions`, `constraints` and `hessian`.

---

### WF4 — flag an incomplete numerical Hessian; bump `REPORT_SCHEMA` to 4

**Why:** The session's TS was killed during its trailing numerical frequency, and ORCA wrote `WARNING: It seems that the Numerical calculation ISN'T COMPLETE!` plus `failed to read Hessian file! Cannot open: job.hess` (transcript lines 5934–5955, 6380–6391). `show` reported `Hessian 894/894 gradients` and `running` — both true of the log, both misleading. An agent must be told the Hessian is incomplete.

**Depends on:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/core/status.py`, `src/orcamon/core/report.py`, `src/orcamon/validate.py`, `src/orcamon/SKILL.md`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `parser.py`, add `_NUMERIC_INCOMPLETE_RE = re.compile(r"Numerical calculation ISN'T COMPLETE")` near the Hessian patterns (after line 125). Add the literal `Numerical calculation` to `_RARE_MARKERS_RE` (line 154) so `_LINE_OF_INTEREST_RE` picks it up.
2. In `JobState` (line 291) add `numerical_incomplete: bool = False` next to `hessian_done`/`hessian_total`. In `_feed_marker` (line 579) add a branch that sets it True when `_NUMERIC_INCOMPLETE_RE.search(line)`. `reset_for_restart` needs no change (it copies a fresh instance).
3. In `validate.py::MARKER_CASES` (line 64) add `("WARNING: It seems that the Numerical calculation ISN'T COMPLETE!", lambda s: s.numerical_incomplete)`.
4. In `status.py`, add `"hessian_incomplete"` to `FLAG_CODES` (line 128) after `"qm2_errors"` (it is a job-quality flag, not a status flag), and in `attention` (line 139) add, before the final return:
   ```python
   if state.numerical_incomplete:
       flags.append(Flag("hessian_incomplete",
                         "the numerical Hessian did not finish: no frequencies were produced"))
   ```
   Place it after the frequency flags so the message reads after any `ts_imaginary`/`minimum_imaginary` it also has.
5. In `report.py`, set `REPORT_SCHEMA = 4` (line 28). Add a `hessian_incomplete: bool` field to `JobReport` (ending at line 106) and set it in `build_report` from `state.numerical_incomplete`. `to_dict` then carries it; there is nothing to add to `report_lines` (the flag is rendered through `attention`, line 568).
6. In `tests/test_monitor.py::test_report_keys_are_stable` (line 2618) add `"hessian_incomplete"` to `expected` (after `"hessian_done", "hessian_total"`) and change the line `REPORT_SCHEMA == 3` (line 2636) to `REPORT_SCHEMA == 4`. In `tests/test_orcamon.py::test_a_numerical_hessian_job_reports_progress` (line 408) change `doc["job"]["schema"] == 3` (line 420) to `== 4` and the label text "report schema 3" to "report schema 4". These two edits are the only allowed changes to an existing test.
7. In `tests/test_monitor.py`, add `test_an_incomplete_numerical_hessian_is_flagged` (add its call to `__main__`): feed `_NUMFREQ`-style progress lines and then `WARNING: It seems that the Numerical calculation ISN'T COMPLETE!` through `_feed`, build a report with `_report_job(state, "! B97-3c Freq\n* xyz 0 1\nH 0 0 0\n*\n", Liveness(False, "process"))`, and make exactly THREE `check(...)` assertions: (1) `state.numerical_incomplete` is True; (2) the report's `to_dict()["hessian_incomplete"]` is True; (3) `"hessian_incomplete" in {f["code"] for f in report.to_dict()["attention"]}`. The new `MARKER_CASES` entry adds no `pass` line (the whole list is one check).
8. In `src/orcamon/SKILL.md`, add a row to the attention-flags table: `hessian_incomplete` — "a numerical frequency did not finish: no frequencies were produced" → look next `orcamon errors JOB`.
9. Also in `src/orcamon/SKILL.md`, if the `## Status`/`show` prose mentions the Hessian progress, note that an incomplete one is flagged. Keep the edit to one sentence.

**If unsure:** if ORCA prints the warning with different punctuation, anchor on the stable substring `Numerical calculation` plus either `COMPLETE` or `ISN`; state the literal used in the commit message.

**Acceptance:**
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)`; the count rises by exactly the **3** checks the new test adds, to **427** `pass`.
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)` with **542** `pass` (this task changes two existing assertions, adding no check).
- `REPORT_SCHEMA == 4` and the key set contains `hessian_incomplete`.

---

# Phase 3 — the manipulation workflow

### WF5 — `orcamon derive SRC --draft DIR`

**Why:** Every retry in the session was hand-scaffolded: `mkdir`, `cp job.xyz`, write a 20–30 line `job.inp` header, `check`, `focus`, `run` (7 hand-written inputs; transcript lines 415–433, 1605–1639, 2474–2509, 3046–3081, 3584–3617, 3980–4013, 7413–7448). `draft.write_draft` already writes a checked new job with a short provenance line and accepts replacement `keywords` (`draft.py:107`), but no CLI command exposes it without a geometric edit (`edit` requires `--rotate-bond`/`--set-*`, `cli/__init__.py:201`).

**Depends on:** none.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `cli/__init__.py`, register the command after `edit`:
   ```python
   p = add("derive", "write a new job from one of a job's geometries, optionally with new keywords",
           "orcamon derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2", commands.cmd_derive)
   _job(p)
   p.add_argument("--draft", required=True, metavar="DIR",
                  help="the new job directory; it must not exist")
   p.add_argument("--keywords", metavar="LINE",
                  help="replace the source's ! lines with this one (e.g. \"! B97-3c Freq\"); "
                       "omit to keep the source's")
   p.add_argument("--no-focus", action="store_true",
                  help="do not show the new job in the person's TUI")
   p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
   p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
   p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
   _output(p, lines=False)
   ```
2. In `commands.py`, implement `cmd_derive` mirroring the `edit --draft` block (lines 1051–1088): call `_orca_only(job, "derive")`; refuse an existing `args.draft` with a `UsageError` before doing anything; `point = _requested_point(args, job)`; `note = f"{job.label} · {describe_point(point) or 'latest'}"`; `written = draft.write_draft(job, point.atoms, Path(args.draft), note, keywords=args.keywords)` inside a `try/except draft.DraftError -> UsageError`; then `_load(args, str(written.input))`, `inputcheck.check_input`, queue the focus unless `--no-focus` (same `file.is_relative_to(Path(view["root"]))` guard), and print `wrote draft {args.draft}: {input.name}, {geometry.name} ({len(point.atoms)} atoms)`, each warning, and `_check_lines(found)`. Return `EXIT_JOB_BAD if found.errors else EXIT_OK`. The JSON document is `{"job", "point": _point_doc(point), "draft": {"directory", "input", "warnings", "check": {"errors", "warnings"}, "focus_queued"}}`.
3. In `src/orcamon/SKILL.md`, add a paragraph under `## Changing a geometry` (or a new short section) explaining: to make a new job from an existing one, do NOT `mkdir`/`cp` or write the input by hand — run `orcamon derive SRC --draft DIR`, with `--keywords` to change the run type and the geometry flags to pick a cycle/step/point. Name `orcamon derive` in inline backticks (never in a fenced block).
4. In `tests/test_orcamon.py`, add `test_derive_writes_a_child_job` (add its call to `__main__`). With `_Tree()`, run `_orcamon([*t.args, "derive", "opt_done", "--keywords", "! B97-3c Freq", "--no-focus", "--draft", str(t.root / "opt_done_freq")])` and make exactly FOUR `check(...)` assertions: (1) exit 0 and the new directory holds `job.inp` and `job.xyz`; (2) the new `job.inp` has exactly one line starting `! B97-3c Freq`, none starting `! B97-3c Opt`, and a `* xyzfile` line naming `job.xyz`; (3) a second run into the same directory exits 2 (the draft refuses an existing directory); (4) a `_json` run into a second directory carries `doc["draft"]["directory"]` and `doc["check"]["errors"] == []`.

**If unsure:** the `note` string is free text; if `describe_point` returns `""`, use `"latest"`. If `write_draft` refuses the source (e.g. a `%coords` input), report it as a `UsageError`; do not add a second writer.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **4** checks this task adds, to **546** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `test_the_skill_names_every_command` and `test_the_skill_reference_matches_the_parser` pass with `derive` registered.

---

### WF6 — `check` validates the quoted Hessian and names the frequency cost

**Why:** In the session the agent hand-authored an `inhess Read` path and had to verify by hand that `../freq_fullgeom/job.hess` existed (transcript lines 3749–3760, 3889–3907). Separately, the user asked "Did you recalculate freq before the run started? Is that not what the optTS freq keyword does?" — a question the tool could answer before the run by naming the two Hessians an `OptTS Freq` job computes and their size. `check` reads the input already and checks `* xyzfile` existence; it does not check a quoted Hessian.

**Depends on:** WF3 (uses `orca_input.initial_hessian`).
**Files:** `src/orcamon/core/inputcheck.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `inputcheck.py`, import `initial_hessian` from `.orca_input` alongside the existing imports (line 22). After the geometry-file check (around line 79), add: if `initial_hessian(text)` is a dict with `kind == "inhess"` and a non-empty `file`, and the file is not absolute, and `(job.state.path / file).is_file()` is False, append `Finding("hessian_file", f'{file}: the Hessian this input reads is not beside it')` to `errors`. An absolute path that does not exist is an error too; use `Path(file).is_file()` for the absolute case.
2. Add `hessian_displacements: int | None` to `InputCheck` (line 32). Compute it after `electrons` is known and `atoms` is not None: `freq_runs = {r.lower() for r in inp.run_types} & {"freq", "numfreq", "anfreq"}`; when `freq_runs` and `atoms`, `hessian_displacements = 6 * len(atoms)`. Set it in the returned `InputCheck(...)`.
3. In `commands.py::_check_lines` (line 1106), append to the summary `detail` the clause `· numerical Hessian about {result.hessian_displacements} displaced gradients` when it is not None. Keep `edit --draft`'s use of `_check_lines` as is.
4. In `commands.py::cmd_check`, add `"hessian_displacements": result.hessian_displacements` to the JSON document (find where `cmd_check` builds `doc`; it currently carries `atoms`, `electrons`, `charge`, `mult`, `errors`, `warnings`).
5. In `src/orcamon/SKILL.md`, extend the `orcamon check JOB` paragraph (line ~185) to say it validates a quoted `InHessName` file and reports the estimated numerical-Hessian cost when the input asks for frequencies.
6. In `tests/test_orcamon.py`, add `test_check_names_a_missing_hessian_and_the_freq_cost` (add its call to `__main__`). Under `tempfile.TemporaryDirectory()`, write a job whose input is `! B97-3c OptTS Freq\n%geom\n inhess Read\n InHessName "job.hess"\nend\n* xyz 0 1\n` + four H atoms + `\n*`, with no `job.hess` beside it. Run `_json(["--root", dir, "--liveness", "mtime", "--no-cache", "check", dir, "--json"])` and make exactly THREE `check(...)` assertions: (1) an error carries `code == "hessian_file"`; (2) `doc["hessian_displacements"] == 24` (6 × 4 atoms); (3) after writing `job.hess` (any text) the error is gone and the exit is 0.

**If unsure:** the `6 × atoms` estimate is central-difference (`NumFreq`) and ORCA may print fewer (the session printed 894 for 150 atoms, i.e. `6 × 150 − 6`); keep the word "about" in the text and the exact `6 * atoms` in JSON. If the run types do not include a `*Freq` kind, leave `hessian_displacements` None.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **549** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `orcamon check` on an input reading a missing Hessian exits 1 and names `hessian_file`.

---

### WF7 — a launched job's recorded pid decides liveness

**Why:** The session's `optts_freq_from_freq` was killed during its Freq, but `orcamon show` reported `running · liveness: slurm` with `Hessian 894/894` (transcript lines 6031–6041), while `orcamon stop` correctly said "not running" (line 1909). Root cause: `auto` picks `SlurmProbe` where `squeue` exists, and `SlurmProbe.default` returns `alive=None` for a directory with no SLURM entry and no local process, which `compute_status` reports as `running` while the output is younger than `QUIET_AFTER_S` (status.py lines 88–90). The agent spent ~15 calls (`ps`, `pgrep`, `dmesg`, `df`) proving the job was dead.

**Depends on:** none.
**Files:** `src/orcamon/core/runner.py`, `src/orcamon/core/job.py`, `src/orcamon/core/liveness.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `runner.py`, add `PIDFILE_SUFFIX = ".orca.pid"` and `def write_pidfile(job_dir, stem, pid) -> Path` (writes `job_dir / f"{stem}{PIDFILE_SUFFIX}"` with the pid and a trailing newline) and `def read_pidfile(job_dir, stem) -> int | None` (returns the int, or None when the file is absent/unreadable/not an int).
2. In `cmd_run` (`commands.py:1211`), right after the success branch sets `doc["pid"] = pid` (after the `if code is not None: ... return` block), call `runner.write_pidfile(job.state.path, job.state.stem, pid)`. When `start_orca` reports the job exited at once (code not None), do not write it. When `--rerun` runs, the new pid overwrites the old.
3. In `liveness.py`, add `def recorded_alive(job_dir, stem) -> bool | None`: `pid = runner.read_pidfile(...)`; return None when there is no pidfile, else `runner.alive(pid)`. Import `runner` lazily inside the function to avoid a module cycle (`runner` imports `liveness`).
4. In `job.py::Job.refresh` (line 87), after `self.liveness = liveness` (line 101) and before the `compute_status` call (line 106): `recorded = liveness.recorded_alive(self.state.path, self.state.stem)`; when `recorded is not None`, set `liveness = Liveness(recorded, "process")` and `self.liveness = liveness`. This makes a recorded-but-dead pid yield `alive=False` → `compute_status` returns STOPPED, and a recorded-and-live pid yields RUNNING without the probe. `Liveness` is already imported in `job.py` (it types `self.liveness`).
5. In `src/orcamon/SKILL.md`, add one sentence under `## Status` or `## Other rules`: a job `orcamon run` started carries a recorded pid, so a job whose process is gone reads `stopped` even where liveness could not tell.
6. In `tests/test_orcamon.py`, add `test_a_launched_job_with_a_dead_pid_is_stopped` (add its call to `__main__`). Under `tempfile.TemporaryDirectory()`, build a job dir with `job.inp` (`! B97-3c Opt`) and a `job.out` that has NO termination line (a single `CARTESIAN COORDINATES (ANGSTROEM)` line is enough), spawn a child with `subprocess.Popen([sys.executable, "-c", "pass"])`, `wait()` it, and write its pid (guaranteed dead) to `job.orca.pid`. Make exactly THREE `check(...)` assertions: (1) `_json(["--root", dir, "--liveness", "mtime", "--quiet-after", "999999", "show", dir, "--json"])` gives `doc["job"]["status"] == "stopped"`; (2) the `stopped` flag is in `doc["job"]["attention"]`; (3) after overwriting `job.orca.pid` with `os.getpid()` (alive) the status is not `stopped`.

**If unsure:** apply the recorded-pid override before `compute_status` runs. If `read_pidfile` races a run that just started, treat an unreadable file as absent (None), never as dead.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **552** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- A job with a `<stem>.orca.pid` naming a dead pid and no termination line reads `stopped`.

---

### WF8 — `orcamon clean JOB --scratch`

**Why:** At the user's request the session ran `rm -rf` on 1.8 GB and then ~720 MB of job directories (transcript lines 5665–5697, 5774–5795), against the skill's own "Never delete, move or rename job files yourself" (SKILL.md line 243). There is no sanctioned cleanup, so the safest instruction the skill can give is the one the agent ignored. A `clean` that names exactly what it removes and can be dry-run makes the safe path the easy one.

**Depends on:** WF1 (imports `SCRATCH_FAMILIES`).
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/core/inventory.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `cli/__init__.py`, register `clean` after `stop`:
   ```python
   p = add("clean", "delete a job's scratch files (displaced-gradient, cosmo, gbw, tmp); the input, output, Hessian and geometry stay",
           "orcamon clean opt/ts --scratch --dry-run", commands.cmd_clean)
   _job(p)
   p.add_argument("--scratch", action="store_true",
                  help="the scratch families: job_D*, *.cosmo, *.gbw*, *.tmp (required)")
   p.add_argument("--dry-run", action="store_true", help="say what would be removed; remove nothing")
   p.add_argument("--yes", action="store_true", help="confirm the deletion")
   _output(p, lines=False)
   ```
   Do NOT use `required=True` on the `store_true` `--scratch`; `cmd_clean` refuses when it is absent, so `--help` still shows the flag as optional.
2. In `inventory.py`, add `scratch_files(directory) -> list[Path]`: every regular file directly in `directory` whose family (as classified in WF1) is in `SCRATCH_FAMILIES`. Expose the per-file list only here; the grouped summary stays `group_files`.
3. In `commands.py`, implement `cmd_clean`: require `args.scratch` (else `UsageError("clean removes only --scratch files; pass --scratch")`); compute `files = inventory.scratch_files(job.state.path)`; count and sum sizes; if `args.dry_run`, print `would remove {n} file(s), {human_bytes(total)}` and return `_job_exit(job)`; if not `args.yes`, return `_error("refusing to delete without --yes (use --dry-run to see what it would remove)")` without deleting; else unlink each file, printing `removed {n} file(s), {human_bytes(total)}`. Never delete outside the job directory (paths come from `os.scandir(directory)`, which yields names only). JSON: `{"job", "removed": n, "bytes": total, "dry_run": bool, "files": [...]}`.
4. In `src/orcamon/SKILL.md`, add a paragraph under `## Other rules` (or a new short section): to free space, `orcamon clean JOB --scratch --dry-run` first, then `--yes`; it removes only displaced-gradient, cosmo, gbw and tmp files and keeps the input, output, Hessian and geometry; never `rm -rf` a job directory. Name `orcamon clean` in inline backticks.
5. In `tests/test_orcamon.py`, add `test_clean_removes_only_scratch` (add its call to `__main__`). Under `tempfile.TemporaryDirectory()`, write `job.inp`, `job.out`, `job.hess`, `job_D00001.gbw`, `job_D00001.cosmo`, `job_extra.tmp`. Make exactly FOUR `check(...)` assertions: (1) `clean <dir> --scratch --dry-run` exits 0, all six files still exist, and the output says `would remove`; (2) `clean <dir> --scratch` without `--yes` exits non-zero and removes nothing; (3) `clean <dir> --scratch --yes` exits 0 and `job.inp`, `job.out`, `job.hess` remain while the three scratch files are gone; (4) its output names `3 file(s)`.

**If unsure:** `.hess` and `.carthess` are NOT scratch — keep them. If a family's regex and a kept file collide (e.g. something ending `.tmp` that is a Hessian), prefer keeping it: state the collision in the commit message.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **4** checks this task adds, to **556** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `test_the_skill_names_every_command` and `test_the_skill_reference_matches_the_parser` pass with `clean` registered.
- `orcamon clean <dir> --scratch --dry-run` removes nothing; without `--yes` it deletes nothing and exits non-zero.

---

# Phase 4 — the TUI

### WF9 — drop the command palette

**Why:** The `?` keys panel (`show_keys`, `app.py:2015`) is now where every key is learned. Textual's built-in command palette (`ctrl+p`/`super+p`, a search box at the top listing system commands such as theme and quit) is stale beside it and was never part of orcamon's design. It is on by default in Textual 8.2.8 (`App.ENABLE_COMMAND_PALETTE`, `textual/app.py:427`).

**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `MonitorApp` (`src/orcamon/tui/app.py:2020`) add, at the top of the class beside `BINDINGS`, `ENABLE_COMMAND_PALETTE = False` with a one-line comment: the `?` keys panel replaced it. Textual only installs the palette's `ctrl+p` binding when this is True (`textual/app.py:874`).
2. In `tests/test_orcamon.py`, add `test_the_command_palette_is_off` (add its call to `__main__`) making exactly TWO `check(...)` assertions: (1) `MonitorApp.ENABLE_COMMAND_PALETTE is False`; (2) with `_Tree()`, `MonitorApp(t.root, liveness="test", graphics="text")` run through `app.run_test(size=(180, 50))`, `app.use_command_palette is False` (Textual copies the class var onto the instance, `textual/app.py:712`).

**If unsure:** if a later Textual renames the class var, import the app and assert `getattr(MonitorApp, "ENABLE_COMMAND_PALETTE", None) is False`; state the name in the commit message.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **2** checks this task adds, to **558** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `MonitorApp.ENABLE_COMMAND_PALETTE` is `False`.

---

# Phase 5 — replace the seed instead of accumulating

### WF10 — `derive --replace`: overwrite the seed in place

**Why:** Every retry in the session made a new directory (7 hand-written `job.inp` files; transcript lines 415–433, 1605–1639, 2474–2509, 3046–3081, 3584–3617, 3980–4013, 7413–7448), and the user's review asked for the option to overwrite the seed instead. `draft.write_draft` refuses an existing directory by design (D15), so there is no in-place path at all.

**Depends on:** WF5.
**Files:** `src/orcamon/core/draft.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `draft.py`, add `Replace` (dataclass: `input: Path`, `geometry: Path | None`, `backups: list[Path]`, `warnings: list[str]`) and `write_replace(job, atoms, note, keywords=None) -> Replace`, reusing `_with_keywords`, `_COORDS_RE`, `_COMMENT_RE`-free span helpers (`_closing_star_end`), `xyz_text` and the `_QUOTED_RE`/`_NEB_RE`/`_IRC_RE` warning scan from `write_draft`. Behaviour:
   - Read `job.inp_path`; `written_text = text if keywords is None else _with_keywords(text, keywords)`; the `*` geometry must be `xyz` or `xyzfile` (else `DraftError`, same message as `write_draft`).
   - Back up the input: copy `job.inp_path` to `job.inp_path.with_suffix(".inp.bak")` (an existing `.bak` is overwritten — one backup only).
   - If `kind == "xyzfile"`: `geometry = job.state.path / m.group(4)` (the file the input names); copy it to `<geometry.name>.bak` when it exists; write `xyz_text(atoms, note)` over it; write `written_text` over `job.inp_path` (the `* xyzfile` line is unchanged; only `!` lines may differ).
   - If `kind == "xyz"`: `geometry = None`; replace the span from the `*` line through its closing `*` (`_closing_star_end`) with `f"* xyz {m.group(2)} {m.group(3)}\n" + "\n".join(f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms) + "\n*\n"`; write that.
   - Prepend `# orcamon replace: {note}\n` when the input has no leading `# orcamon ` line.
2. In `cli/__init__.py`, change `derive`'s output from `--draft` required to a required mutually-exclusive group: `--draft DIR` (the current behaviour) and `--replace` (store_true), plus `p.add_argument("--yes", action="store_true", help="with --replace: confirm the overwrite")`. `--replace` and `--draft` cannot be combined.
3. In `cmd_derive`, branch on `args.replace`: when set, refuse without `args.yes` with `UsageError("--replace overwrites the seed; pass --yes only after the person agreed")`, else call `draft.write_replace(job, point.atoms, note, keywords=args.keywords)`; print `replaced {job.inp_path.name} (backup {bak.name}); {n} atoms` and each warning, then `_load` the rewritten input and `_check_lines`. JSON is `{"job", "point", "replace": {"input", "geometry", "backups", "warnings", "check": {"errors", "warnings"}}}`. Return `EXIT_JOB_BAD if found.errors else EXIT_OK`. The `--draft` branch is unchanged.
4. In `src/orcamon/SKILL.md`: extend the derive paragraph with the replace option, and add the D16 rule — before making a new calculation from an existing job, ALWAYS ask the person whether to make a new directory (default) or replace the seed in place, and never pass `--replace`/`--yes` without their explicit yes.
5. In `tests/test_orcamon.py`, add `test_derive_replaces_the_seed_in_place` (add its call to `__main__`) making exactly FOUR `check(...)` assertions. Under `tempfile.TemporaryDirectory()`, build a job with `job.inp = "! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n"`, `seed.xyz` = 3 atoms, and `job.out = _opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n" + _DONE + "\n"` (the same helpers `_tree` uses). Then: (1) `derive <dir> --replace --keywords "! B97-3c Freq" --yes --no-focus` exits 0 and `job.inp` now has the `! B97-3c Freq` line; (2) `job.inp.bak` exists and holds the old `! B97-3c Opt` line; (3) `seed.xyz.bak` exists; (4) the same command without `--yes` exits non-zero and `job.inp` is unchanged.

**If unsure:** if the input's `* xyzfile` names a file that is not beside it, refuse with `DraftError` rather than writing outside the job directory. If the `.bak` copy fails, raise `DraftError` before any file is overwritten.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **4** checks this task adds, to **562** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `derive --replace` without `--yes` deletes and overwrites nothing.

---

### WF11 — `edit --replace`: the same in-place path for a geometry edit

**Why:** `edit --draft` (the other place a person's geometry edit becomes a job) still only writes a new directory (`cli/__init__.py:210-218`). A reviewer editing the worked-on job would accumulate directories the same way. D15 gives both commands the replace path.

**Depends on:** WF10.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `cli/__init__.py`, add to `edit`'s existing required mutually-exclusive output group (`cli/__init__.py:210-218`): `out.add_argument("--replace", action="store_true", help="replace the source job's geometry in place (needs --yes)")`, and `p.add_argument("--yes", action="store_true", help="with --replace: confirm the overwrite")`.
2. In `cmd_edit` (`commands.py:934`), after `result` is computed and before the `-o`/`--draft` branch, add the `args.replace` branch: refuse without `args.yes` with the same `UsageError` wording as WF10; call `draft.write_replace(job, result.atoms, comment, keywords=None)` (the source's `!` lines stay); print the replace summary, each warning, and `_check_lines`; return `EXIT_JOB_BAD if found.errors else EXIT_OK`. JSON is `{"job", "point", "edit": {...}, "replace": {"input", "geometry", "backups", "warnings", "check": {...}}}`.
3. In `src/orcamon/SKILL.md`, extend the `edit --draft` sentence to name `--replace` and point at the D16 ask rule (ask before replacing).
4. In `tests/test_orcamon.py`, add `test_edit_replaces_the_seed_in_place` (add its call to `__main__`) making exactly THREE `check(...)` assertions. Under `tempfile.TemporaryDirectory()`, build the small inline job the existing `test_edit_drafts_a_job` uses (`F = [("C",0,0,0),("C",1.5,0,0),("H",-0.5,1,0),("O",2,1,0),("H",2,1,1)]`, `job.inp = "! B97-3c Opt\n* xyz 0 1\n" + atoms + "*\n"`). Then: (1) `edit <dir> --set-angle 0 1 3 90 --replace --yes --no-focus` exits 0 and `job.inp.bak` exists; (2) `measure <dir> 0 1 3` reports `90.0°`; (3) `job.inp` still starts with the original `! B97-3c Opt` line (edit keeps the source's keywords).

**If unsure:** an inline input stays inline (the atom block is rewritten); a `* xyzfile` input keeps its file line and the file is overwritten. Never write outside the job directory.

**Acceptance:**
- `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_wf/xdg XDG_STATE_HOME=/tmp/orcamon_wf/state .venv/bin/python tests/test_orcamon.py` ends `0 failure(s)`; the count rises by exactly the **3** checks this task adds, to **565** `pass`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` ends `0 failure(s)` with **427** `pass`.
- `test_the_skill_names_every_command` and `test_the_skill_reference_matches_the_parser` pass with `edit --replace` registered.

---

## Out of scope

1. Root `README.md` updates for the new commands (D11): the user is editing it and two tests read it. A follow-up plan.
2. A cost model richer than `6 × atoms`, and any estimate of wall or CPU time.
3. Restarting a killed numerical Hessian from its completed `job_D*` displacements (ORCA-level; orcamon only reports the completeness).
4. `run_gates.py` does not exist in this repository; no gate work.
5. Behaviour change to `compute_status` for jobs orcamon did NOT start (WF7 is scoped to the recorded-pid file).
6. A `--json` key set for the `input` document pinned by a test (WF3 adds keys freely; pinning it is a later decision).
7. Any TUI change beyond disabling the command palette (WF9); the layout, panes and key handling are untouched.
8. Making `--replace` or `--yes` a prompt inside the CLI itself: the ask is the agent's (D16), and the tool stays non-interactive.

## Progress template

```markdown
# The agent workflow around a job (WF1–WF11) — Progress

Plan: `docs/plans/PLAN_ORCAMON_AGENT_WORKFLOW.md`. Branch `master` from `master` (`e58432b`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| WF1 orcamon files | TODO | | | |
| WF2 tail --grep whole log | TODO | | | |
| WF3 input setup facts | TODO | | | |
| WF4 incomplete Hessian flag | TODO | | | |
| WF5 orcamon derive | TODO | | | |
| WF6 check Hessian and cost | TODO | | | |
| WF7 recorded-pid liveness | TODO | | | |
| WF8 orcamon clean | TODO | | | |
| WF9 drop the command palette | TODO | | | |
| WF10 derive --replace | TODO | | | |
| WF11 edit --replace | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (424 pass) | 0 failure(s) (530 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
