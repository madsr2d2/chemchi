# orcamon — geometry sources (GS1–GS6)

**Written:** 2026-10-07; revised the same day after review. **Verified against:** `master` at
`1c1077b` (both suites run; the four real jobs in § Facts read; GS1–GS5's source changes
prototyped in a scratch worktree and both suites run on it; the post-run commands run on the
prototype).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES_PROGRESS.md` (template at the end).

Two defects make orcamon draw the wrong structure. An ORCA-DOCKER job prints no coordinate block
(issue #4), so orcamon shows the input host alone and never the docked pair; the fix is to widen
the one regex that reads the `… saved to …` lines ORCA-DOCKER writes. A multilayer job whose log
printed only the QM subsystem (issue #3) is drawn as that 16/19/23-atom block, `--region qm`
returns 0, and an atom number means a position in that block rather than ORCA's own numbering;
the fix is to use the whole system orcamon already knows, labelled by its source, everywhere a
geometry is resolved — display and atom-numbered commands alike — so the TUI, its ready commands
and the CLI number atoms the same way. **The goal a deviation must still meet:** every geometry
path names the structure it uses, the TUI and the CLI agree on atom numbers, the whole-system
size `show` already reports does not change, no `--json` key set or `REPORT_SCHEMA` changes,
and the parser's "largest block of the cycle is kept" behaviour is untouched.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_gs/xdg XDG_STATE_HOME=/tmp/orcamon_gs/state XDG_CONFIG_HOME=/tmp/orcamon_gs/config .venv/bin/python tests/test_monitor.py` | 527 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_gs/xdg XDG_STATE_HOME=/tmp/orcamon_gs/state XDG_CONFIG_HOME=/tmp/orcamon_gs/config .venv/bin/python tests/test_orcamon.py` | 872 `pass` lines, last line `0 failure(s)` | ~2 min 20 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_gs/xdg /tmp/orcamon_gs/state
/tmp/orcamon_gs/config`. Count `pass` lines by piping a command's output into `grep -c '^  pass'`.
Every task runs both commands. Each task's Acceptance gives the counts it must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job; the CLI suite
sets `HERDR_ENV=0` because it starts the TUI. A new test function runs only if it is added to the
explicit list in the `if __name__ == "__main__":` block at the bottom of its file.

### Post-run verification (planner, not an agent task)

After the run, the planner reads the person's finished jobs read-only (no ORCA is started), with
the three `XDG_*` variables set to scratch directories and `--no-cache`, and checks, with
`<root> = /home/madsr2d2/masterThesis/computational`. Each expected value was produced by the
prototype on 2026-10-07:

| Command | Expected after the run |
|---|---|
| `.venv/bin/python -m orcamon --no-cache geom <root>/acd_hoo_dock/orca_docker/job.inp` | first line `133`, second contains `job.docker.xyz` |
| `.venv/bin/python -m orcamon --no-cache geom <root>/acd_b973c_xtb_sp/conf01/job.inp` | first line `130`, second contains `input geometry, job.xyz` |
| `.venv/bin/python -m orcamon --no-cache geom <root>/acd_b973c_xtb_sp/conf01/job.inp --region qm` | first line `14` |
| `.venv/bin/python -m orcamon --no-cache show <root>/acd_b973c_xtb_sp/conf01/job.inp` | `(14 of 130 atoms)`, unchanged from § Facts |
| `.venv/bin/python -m orcamon --no-cache measure <root>/acd_b973c_xtb_sp/conf01/job.inp 116 129` | `distance 116-129: 4.100 Å (C-H)`, `input geometry, job.xyz` (today: out of range) |
| `.venv/bin/python -m orcamon --no-cache connectivity <root>/acd_b973c_xtb_sp/conf01/job.inp` | first line `first printed geometry -> latest: no bond formed or broken (15 bonds)`, unchanged |
| `.venv/bin/python -m orcamon --no-cache geom <root>/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/optts_numfreq/job.inp` | first line `137`, second contains `input geometry, job.xyz` |
| `.venv/bin/python -m orcamon --no-cache geom <root>/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/irc_bridge/job.inp` | first line `137`, second contains `input geometry, job.xyz` |

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a suite count (`pass` lines or `0 failure(s)`) differs from the task's Acceptance;
- a change would alter an existing `--json` key set or `REPORT_SCHEMA`;
- a test outside the ones a task's **Do** names would have to change;
- a fact in § Facts does not hold on the checkout (e.g. `_RESULT_FILE_RE` no longer matches the
  form quoted, or the parser keeps a different block);
- a task's fix would change the parser's "largest block of the cycle is kept" behaviour.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never read, write or run anything in the person's real job directories from a test; tests build
  synthetic trees only.
- Never start, stop or signal ORCA, xtb or CREST.
- Never change `REPORT_SCHEMA` or an existing `--json` key set.
- Never change the parser's largest-block-per-cycle behaviour (the block-keeping code in
  `src/orcamon/core/parser.py` around the `CARTESIAN COORDINATES` handling).
- Never define the same top-level name in both `tests/test_monitor.py` and
  `tests/test_orcamon.py`; a fixture both need lives in `test_monitor.py` and `test_orcamon.py`
  imports it.
- Never add a new root `test_*.py` file.
- Never put an `orcamon …` line in a fenced code block under `src/orcamon/skill/`
  (`test_the_skill_examples_run` executes them).

## Scope

**In scope:** issues #3 and #4 — the two ways orcamon draws the wrong structure for a job that
printed no full-system coordinate block — and the skill and README text that describes which
geometry a command uses.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | For a multilayer job whose log printed only a subsystem, use the whole system orcamon has, labelled by its source ("input geometry, job.xyz", or the file the log named). An optimisation whose input is the reactant is shown as the input geometry, clearly labelled. | user, 2026-10-07 |
| D2 | The whole-system fallback covers every point, an explicit `--cycle N` or `--step N` included, not only the latest. A cycle that was never reached is still refused. `--point N` (an IRC/NEB/ensemble path point) is unaffected. | user, 2026-10-07 |
| D3 | **Revised after review (supersedes the earlier "display commands only" D3).** The fallback applies to every command that resolves a geometry through `_requested_point` — `geom`, `measure`, `select` and its lists, `edit`, `derive`, `build`, `focus` — and to `snapshot` and the TUI. The TUI already draws `geometry_shown` and hands the agent `orcamon measure/edit/select/build/derive` lines with no geometry flag, so a split would make a picked atom number mean a different atom (or be out of range) in the CLI. Whole-system numbering is ORCA's own (`QMAtoms`, the input `.xyz`). | user, 2026-10-07 |
| D4 | The subsystem case is decided in `Job` (`geometry_is_partial`), by comparing the largest printed block's size with the whole system's size taken from the input geometry and the QM region. The parser is not changed for issue #3. | planner, 2026-10-07 |
| D5 | The whole-system geometry comes, in order, from the file the log announced it wrote, then the input's `*xyzfile`, then the input's inline `* xyz` — the existing `_update_file_geometry` order — and is labelled by that source. | planner, 2026-10-07 |
| D6 | Issue #4 is fixed by widening `_RESULT_FILE_RE` alone; its "possibly out of scope" note about the input block's charge is not addressed. While a docker job runs, the last announced file is a pose set, and its first structure is shown, labelled by that file's name. | planner, 2026-10-07 |
| D7 | The plan's branch is `master`, and the work commits straight to `master` (repo rule). | planner, 2026-10-07 |
| D8 | The real-job checks in § Post-run verification are the planner's, not an agent task; the agents verify with synthetic trees. | planner, 2026-10-07 |
| D9 | `connectivity` keeps the raw printed blocks (`_requested_point(args, job, whole_system=False)`): it compares the first printed block with a later one, and a whole-system later point would make it refuse every partial job ("ORCA printed different parts of the system"). Its atom numbers stay the printed block's on a partial job (backlog). | user, 2026-10-07 |
| D10 | Mayer bond orders are not carried onto the whole-system geometry: on a partial job the TUI and `select` show none. The printed bond orders belong to the printed cycle, which for an optimisation is not the input geometry. Accepted loss, out of scope. | user, 2026-10-07 |
| D11 | The skill's `monitoring.md`, the README's snapshot paragraph and a new scenario evaluation say which geometry a partial multilayer job gives (GS6). | user, 2026-10-07 |

## Facts (verified 2026-10-07)

Header sha `1c1077b`. Suites run on this checkout with the commands in § Verification commands.

- **Suites, measured:** `tests/test_monitor.py` → 527 `pass` lines, last line `0 failure(s)`,
  ~1.3 s. `tests/test_orcamon.py` → 872 `pass` lines, last line `0 failure(s)`, ~2 min 18 s.
- **Prototype, measured:** GS1–GS5's source steps exactly as written below, applied in a scratch
  worktree of `1c1077b`: `tests/test_monitor.py` → 527 `pass`, `0 failure(s)`;
  `tests/test_orcamon.py` → 872 `pass`, `0 failure(s)` — no existing test changes. The
  synthetic `multi` fixture of GS3 gave, on the prototype vs on `1c1077b`: `geom` `8` vs `3`;
  `geom --region qm` `3` vs `0`; `geom --cycle 0` `8` vs `3`; `measure multi 0 7`
  `distance 0-7: 10.500 Å (C-C) · multi · input geometry, start.xyz` vs exit 2 `atom 7 is out of
  range`; `connectivity multi` `first printed geometry -> latest: no bond formed or broken (2 bonds)`
  on both; `snapshot` `…: 120x100, 8 atoms, input geometry, start.xyz` vs `3 atoms, latest geometry`;
  `show` `(3 of 8 atoms)` on both. The GS5 TUI idiom on the same fixture gave the `#geometry` border title
  `'geometry (CPK · fog · see-through) · input geometry, start.xyz'` vs
  `'geometry (CPK · fog · see-through)'`. GS2's `docker` fixture with the GS1 regex gave `geom` `6` /
  `docker · job.docker.xyz`, `show` containing `6 atoms`, `geom --json` `"source":"job.docker.xyz"`.
- **`MARKER_CASES`, read:** `src/orcamon/validate.py` holds 41 cases; the SOLVATOR entry is
  `("Final structured saved to        :             job.solvator.xyz", …)` (`validate.py:79`).
  `test_every_marker_reaches_its_parser` (`tests/test_monitor.py:2342`) calls
  `validate.check_markers() == 0` and does not assert the count.
- **`_RESULT_FILE_RE`, read:** `src/orcamon/core/parser.py:79` is
  `re.compile(r"Final structured? saved to\s*:\s*(\S+)")`. It is tried in `_feed_marker` at
  `parser.py:653`, reached only behind `_RARE_MARKERS_RE` (`parser.py:171`), whose pattern already
  contains the literal `saved to` (`parser.py:178`); `_LINE_OF_INTEREST_PARTS` (`parser.py:199`)
  includes that pattern. The last matching line wins because each line assigns
  `self.result_geometry_file` (`parser.py:655`).
- **ORCA-DOCKER job, measured** (`/home/madsr2d2/masterThesis/computational/acd_hoo_dock/orca_docker`):
  `job.out` line 328 `All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz`,
  line 350 `All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz`,
  line 359 `Docked structures saved to    job.docker.xyz` — and no other line contains `saved to`.
  `grep -c "CARTESIAN COORDINATES" job.out` is `0`. `host.xyz` is 130 atoms, `guest.xyz` 3,
  `job.docker.xyz` 133. `job.inp` is `! XTB ALPB(water)` + `%DOCKER GUEST "guest.xyz" FIXHOST TRUE
  DOCKLEVEL COMPLETE NOPT 20` + `* xyzfile 0 1 host.xyz`. Today `orcamon geom …/job.inp` prints
  `130` and `… · input geometry, host.xyz`.
- **Multilayer single point, measured** (`/home/madsr2d2/masterThesis/computational/acd_b973c_xtb_sp/conf01`):
  `job.inp` is `! QM/XTB B97-3c ddCOSMO(Water) TightSCF` + `%QMMM QMATOMS {116 … 129} … END` +
  `* xyzfile 0 1 job.xyz`; `job.xyz` is 130 atoms. `job.out` prints `Size of QM1 Subsystem ... 14`,
  `Number of link atoms ... 2`, `QM1 Subsystem ... 116 … 129`, and the only
  `CARTESIAN COORDINATES (ANGSTROEM)` block is the `QM - SMALL SYSTEM` one. The parser state has
  `len(atoms) == 16`, `qm_atom_indices == {116..129}` (14), `link_atoms == 2`. Today `orcamon geom`
  prints `16`, `geom --region qm` prints `0`, and `show` prints `(14 of 130 atoms)`. The log prints
  one `Mayer bond orders larger than` block (as does `optts_numfreq`'s).
- **Multilayer optimisation / IRC, measured:** at
  `…/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/optts_numfreq`, `geom` prints
  `19`, `show` prints `(17 of 137 atoms)`, `job.xyz` is 137 atoms. At `…/geometry_b973c-xtb/irc_bridge`,
  `geom` prints `23`, `show` prints `(21 of 137 atoms)`, `job.xyz` is 137 atoms.
- **Whole-system size, read:** `Job.system_atoms` (`src/orcamon/core/job.py:283`) already returns
  130 / 137 for these jobs (its `max` includes the input `*xyzfile`'s count and the QM region's
  span). `Job.qm_region` (`job.py:319`) returns the output's `qm_atom_indices` when present, else
  the input's QM region.
- **Where a geometry is resolved, read (grep `_requested_point(` in `src/orcamon/cli/commands.py`):**
  `cmd_geom` (line 651), `cmd_measure` (719), `_select_list` (859), `cmd_select` (916),
  `cmd_edit` (1021), `_derive_command_job` (1314), `cmd_derive` (1437), `cmd_build` (1640),
  `cmd_connectivity` (1808 and 1816, the two `last_point = _requested_point(args, job)` lines),
  `cmd_focus` (2323). `_requested_point` (`commands.py:677`) falls back to `job.file_geometry`
  only when `_find_point` found no point. `cmd_snapshot` (`commands.py:2393`) resolves its own point
  with `_find_point(state, None, None)`. There is no `act` command.
- **The TUI, read:** the geometry pane, picking, measuring, drafts and the `view` document all use
  `geometry_shown` (`src/orcamon/core/report.py:715`). The `view` document's ready commands
  (`as_measure`, `as_edit`, `as_build`, `as_select`, `as_derive`, `as_xyz`, `tui/app.py` around
  line 3487) append `steer.geometry_address(shown, following)`, which is `[]` for a `FileGeometry`
  (`src/orcamon/core/steer.py:166`) — so they resolve to `_requested_point`'s default.
  `_title_geometry` (`tui/app.py` around line 3549) prefixes `"… : not printed, showing …"` whenever
  the shown point is not the requested one. `describe_point` (`report.py:756`) returns a
  `FileGeometry`'s `source`.
- **Bond orders, read:** `bondorders.for_point` (`src/orcamon/core/bondorders.py`) reads
  `point.bond_orders`, which a `FileGeometry` has not (D10).
- **The test files, read:** `tests/test_monitor.py` and `tests/test_orcamon.py` run from explicit
  lists at the bottom. `test_monitor.py` defines the shared fixtures; `test_orcamon.py` imports one
  with `from test_monitor import …` (e.g. `_neb_tree`). `test_monitor.py`'s `_Job` stub
  (line 475) has only `state`, so `getattr(job, "file_geometry", None)` is `None` for it.
  `test_orcamon.py` has `_DONE` (line 129), `_Tree` (line 434, `t.root`, `t.run`, `t.json`) and
  `_orcamon` (line 414). The TUI idiom is in `test_an_neb_is_listed_and_drawn` (around line 853): build
  `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")`, drive
  `app.run_test(size=(180, 50))`, wait on a deadline, read `app.query_one("#geometry").border_title`.
- **Text to update, read:** `src/orcamon/skill/monitoring.md` lines 33–39 (the paragraph beginning
  `` `orcamon geom` takes a cycle``) says the file or input geometry is used only for "a job that
  prints no coordinates at all". `README.md` § Saving a picture (line 370) says snapshot renders
  "the file it wrote, when the log prints none". `docs/skill-evals/` holds `crest.json`,
  `crest_orca_opt.json`, `crest_orca_search.json`, `derive.json`, `edit.json`, `status.json` and a
  `README.md`; no test reads them; none covers a multilayer geometry.

## Conventions

- Standard library only in `core/` and `cli/` at module level; the TUI's dependencies stay in
  `tui/`. Tests use `check("phrase", condition, detail)` and print `pass`/`fail`.
- Line numbers here are as of `1c1077b` and are given beside a name or a quoted line; they move
  once a task edits the file.
- New tests go in the existing suites and must be added to the bottom `__main__` list.
- `describe_point` is what names a drawn geometry; a borrowed whole-system geometry is named by its
  `FileGeometry.source`, which `_update_file_geometry` already sets to `f"input geometry, {file}"`,
  the bare `"input geometry"`, or the announced file's name.

---

# Phase 1 — the file ORCA-DOCKER says it wrote (issue #4)

### GS1 — the parser reads ORCA-DOCKER's `saved to` lines

**Why:** `_RESULT_FILE_RE` (`parser.py:79`) matches only SOLVATOR's `Final structured saved to :`.
ORCA-DOCKER writes three other forms (§ Facts), so `state.result_geometry_file` stays `None` and
`Job._update_file_geometry` falls through to the input's host.

**Depends on:** none.
**Network:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/validate.py`, `tests/test_monitor.py`.

**Do:**
1. In `src/orcamon/core/parser.py`, replace the `_RESULT_FILE_RE` line (currently
   `re.compile(r"Final structured? saved to\s*:\s*(\S+)")`) with a pattern that also matches the
   three ORCA-DOCKER forms, keeping the SOLVATOR form:
   ```python
   _RESULT_FILE_RE = re.compile(
       r"(?:Final structured?|(?:preoptimized|optimized|Docked) structures?)"
       r"\s+saved to\s*:?\s*(\S+)")
   ```
   The `\s*:?\s*` lets the colon be absent and lets the path follow any run of spaces.
2. Update the comment block above it (the lines describing `Final structured saved to`) to name
   ORCA-DOCKER too: an ORCA-DOCKER job prints `All preoptimized structures saved to:`,
   `All optimized structures saved to  :` and `Docked structures saved to` (no colon), and the
   LAST such line names the file to read, so the docked complex wins over the pose sets.
3. In `src/orcamon/validate.py`, in `MARKER_CASES`, add these two entries immediately after the
   existing SOLVATOR entry (`"Final structured saved to        :             job.solvator.xyz"`):
   ```python
   ("All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
    lambda s: s.result_geometry_file == "job.docker.struc1.all.optimized.xyz"),
   ("Docked structures saved to    job.docker.xyz",
    lambda s: s.result_geometry_file == "job.docker.xyz"),
   ```
4. In `tests/test_monitor.py`, add a new top-level function
   `test_the_last_result_file_orca_names_wins()` with EXACTLY three `check(...)` calls, each on a
   fresh `JobState(path=Path("/nonexistent"))` (as the parser tests near `tests/test_monitor.py:494`
   build one), fed with `_feed` (defined at `tests/test_monitor.py:459`):
   - the single line `All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz`
     → `state.result_geometry_file == "job.docker.struc1.all.optimized.xyz"`;
   - all three ORCA-DOCKER lines of § Facts, in that order →
     `state.result_geometry_file == "job.docker.xyz"` (the last wins);
   - `Final structured saved to        :             job.solvator.xyz` →
     `state.result_geometry_file == "job.solvator.xyz"` (SOLVATOR is unchanged).
5. Add `test_the_last_result_file_orca_names_wins()` to the `if __name__ == "__main__":` list at
   the bottom of `tests/test_monitor.py`.

**If unsure:** the exact number of leading spaces in an ORCA-DOCKER line does not matter to the
pattern (`\s+` and `\s*`); do not anchor it.

**Acceptance:**
- `test_monitor.py` ends at 530 `pass` lines and `0 failure(s)`; `test_orcamon.py` stays at 872
  and `0 failure(s)`.
- `test_the_last_result_file_orca_names_wins` is in the bottom run list and passes.
- `validate.check_markers() == 0` (now 43 cases) — held by `test_every_marker_reaches_its_parser`.

---

### GS2 — a docker job's docked pair is drawn and counted

**Why:** proves the GS1 widening reaches `Job._update_file_geometry` and that `geom` and `show`
use the docked file, end to end, with no source change beyond GS1.

**Depends on:** GS1.
**Network:** none.
**Files:** `tests/test_orcamon.py`.

**Do:**
1. In `tests/test_orcamon.py`, add a module-level helper `_docker_job(root)` (unique name) that
   creates the directory `root` (`mkdir(parents=True)`) and writes, mirroring the SOLVATOR
   fixture in `test_geom_never_substitutes_a_geometry` (around `tests/test_orcamon.py:666`):
   - `job.inp`: `"! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n"`.
   - `host.xyz`: `"4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"`.
   - `guest.xyz`: `"2\nguest\nO 0.0 0.0 5.0\nO 0.0 0.0 6.4\n"`.
   - `job.docker.xyz`: `"6\ndocked\n"` followed by the four host lines and the two guest lines.
   - `job.out`: the three § Facts ORCA-DOCKER lines in order (preoptimized, optimized, docked),
     each ending in `\n`, then `_DONE + "\n"` (`_DONE` is defined at `tests/test_orcamon.py:129`),
     and NO `CARTESIAN COORDINATES` line.
   Return `root`.
2. Add a new test `test_a_docker_job_shows_the_docked_complex()` that uses `with _Tree() as t:`
   and, after `_docker_job(t.root / "docker")`, runs EXACTLY these three checks:
   - `code, out, err = t.run("geom", "docker")`; `lines = out.split("\n")`: `code == 0`,
     `lines[0] == "6"` and `"job.docker.xyz" in lines[1]`;
   - `t.run("show", "docker")`: the output contains `6 atoms`;
   - `code, doc, err = t.json("geom", "docker")`: `doc["point"]["source"] == "job.docker.xyz"` and
     `len(doc["atoms"]) == 6`.
3. Add `test_a_docker_job_shows_the_docked_complex()` to the bottom `__main__` list of
   `tests/test_orcamon.py`.

**Acceptance:**
- `test_orcamon.py` ends at 875 `pass` lines and `0 failure(s)`; `test_monitor.py` stays at 530
  and `0 failure(s)`.
- The new test passes and `_docker_job` is defined exactly once across both test files.

---

# Phase 2 — the whole system behind a QM-only log (issue #3)

### GS3 — `Job` knows its printed geometry is a subsystem, and `geometry_shown` uses the whole one

**Why:** for `conf01`, `state.atoms` is the 16-atom `QM - SMALL SYSTEM` block, the largest block of
its cycle (§ Facts), so the existing early return in `_update_file_geometry` never reads the input,
and `geometry_shown` returns the 16-atom point. `system_atoms()` already knows the answer is 130.

**Depends on:** none.
**Network:** none.
**Files:** `src/orcamon/core/job.py`, `src/orcamon/core/report.py`,
`src/orcamon/core/vibrations.py`, `tests/test_monitor.py`.

**Do:**
1. In `src/orcamon/core/job.py`, add an `_input_xyz_count` method on `Job`:
   ```python
   def _input_xyz_count(self) -> int | None:
       """The count the input's `*xyzfile` announces, cached by the file's
       stamp; None with no such file or one that names no atoms."""
       if self.input is None or not self.input.coords_file:
           return None
       path = self.state.path / self.input.coords_file
       try:
           st = path.stat()
       except OSError:
           return None
       stamp = (str(path), st.st_mtime_ns, st.st_size)
       if self._xyz_count is not None and self._xyz_count[0] == stamp:
           return self._xyz_count[1]
       count = xyz_atom_count(path)
       self._xyz_count = (stamp, count)
       return count
   ```
2. In `system_atoms` (`job.py:283`), replace its inline `*xyzfile`-count block (from
   `if self.input is not None:` down to the last `counts.append(count)`) with
   ```python
   if self.input is not None:
       counts.append(len(self.input.coords_atoms))
       count = self._input_xyz_count()
       if count is not None:
           counts.append(count)
   ```
   so the cache is shared. The returned value must not change.
3. Add `_whole_system_size` and `geometry_is_partial` methods on `Job`:
   ```python
   def _whole_system_size(self) -> int | None:
       """The whole system's size from the input and the QM region alone --
       never the log's printed coordinate block, which may be a subsystem.
       None when neither says."""
       counts = []
       qm = self.qm_region()
       if qm:
           counts.append(max(qm) + 1)
       if self.input is not None:
           counts.append(len(self.input.coords_atoms))
           count = self._input_xyz_count()
           if count is not None:
               counts.append(count)
       return max(counts) if counts else None

   def geometry_is_partial(self) -> bool:
       """True when the geometry the log printed is only a SUBSYSTEM of the
       whole system: a multilayer job (one naming a QM region) whose largest
       printed coordinate block is smaller than the whole system the input
       and the QM region describe."""
       if not self.qm_region():
           return False
       printed = len(self.state.atoms)
       if not printed:
           return False
       whole = self._whole_system_size()
       return whole is not None and printed < whole
   ```
4. In `_update_file_geometry` (`job.py:232`), change the early return so a partial job still
   reads its source. Replace
   ```python
   if self.state.atoms or any(p.atoms for p in self.state.points):
       self.file_geometry, self._file_stamp = None, None
       return
   ```
   with
   ```python
   if (self.state.atoms or any(p.atoms for p in self.state.points)) \
           and not self.geometry_is_partial():
       self.file_geometry, self._file_stamp = None, None
       return
   ```
   and update the docstring: the fallback is read when nothing was printed OR the printed block is
   only a subsystem (`geometry_is_partial`). The candidate order does not change. In
   `src/orcamon/core/vibrations.py`, in the `alternate_geometries` docstring, replace the sentence
   claiming `job.file_geometry` "is only ever set when the log printed nothing" with one saying it
   is set when the log printed nothing or only a subsystem.
5. In `src/orcamon/core/report.py`, in `geometry_shown` (`report.py:715`), immediately after the
   `if isinstance(point, PathPoint):` branch's `return` and before `state = job.state`, add:
   ```python
   fallback = getattr(job, "file_geometry", None)
   if fallback is not None and job.geometry_is_partial():
       return fallback.atoms, fallback
   ```
   so the follow case and an explicitly selected `GeometryPoint` both give the whole system. A
   `PathPoint` is unaffected.
6. In `tests/test_monitor.py`, add a module-level helper `_multilayer_job(root)` (unique name) that
   creates `root / "multi"` (`mkdir(parents=True)`), writes the files below into it, and returns
   that directory:
   - `job.inp`:
     `"! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyzfile 0 1 start.xyz\n"`;
   - `start.xyz`: `"8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8))`;
   - `job.out`: `"QM1 Subsystem                    ...  5 6 7\n"`, then
     `"CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"`, then the three lines
     `"  O      0.000000    0.000000    0.000000\n"`, `"  H      0.960000    0.000000    0.000000\n"`,
     `"  H     -0.240000    0.930000    0.000000\n"`, then `"\n"`, then
     `"                             ****ORCA TERMINATED NORMALLY****\n"`.
   The QM region is at the END of the system, as in the real job, so a printed-block index and a
   whole-system index differ.
7. Add a new test `test_a_subsystem_geometry_is_shown_as_the_whole_system()`: in a
   `tempfile.TemporaryDirectory()` `tmp`, `d = _multilayer_job(Path(tmp))`,
   `job = Job(d, "job", d.parent)`, `job.refresh(Liveness(False, "process"))`, with EXACTLY these
   five `check(...)` calls:
   - `job.geometry_is_partial()` is `True`;
   - `len(job.file_geometry.atoms) == 8` and `job.file_geometry.source == "input geometry, start.xyz"`;
   - `atoms, shown = geometry_shown(job, None)`: `len(atoms) == 8` and
     `describe_point(shown) == "input geometry, start.xyz"`;
   - `geometry_shown(job, job.state.points[0])[0]` (an explicit printed point) also has 8 atoms;
   - a second job in `Path(tmp) / "plain"` (create it) with `job.inp`
     `"! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n"` and a `job.out` holding a one-atom
     `CARTESIAN COORDINATES (ANGSTROEM)` block (the same header lines, one `O` line, a blank line,
     the termination line), refreshed the same way: `geometry_is_partial()` is `False` and
     `geometry_shown(job2, None)[0]` has 1 atom.
   Add the test function to the bottom `__main__` list of `tests/test_monitor.py`.

**If unsure:** if `start.xyz`'s count and the QM region's span disagree, `_whole_system_size` takes
the larger; do not special-case it. If a job has a QM region but no input geometry at all,
`geometry_is_partial` may be `False` — that is the intended "cannot know" case, do not invent a
size. Import `geometry_shown`, `describe_point`, `Job` and `Liveness` the way the file's other
tests already do.

**Acceptance:**
- `test_monitor.py` ends at 535 `pass` lines and `0 failure(s)`; `test_orcamon.py` stays at 875
  and `0 failure(s)`.
- The existing `test_the_summary_counts_the_whole_system` and `test_the_first_geometry_is_kept`
  pass unchanged.
- `test_a_subsystem_geometry_is_shown_as_the_whole_system` is in the bottom run list and passes.

---

### GS4 — every CLI command resolves the whole system; `connectivity` keeps the printed blocks

**Why:** GS3 makes the whole-system geometry available and the TUI draws it; the TUI's ready
commands (§ Facts, "The TUI") carry no geometry flag, so `_requested_point`'s default must be the
same geometry or a picked atom number means another atom in the CLI (D3). `connectivity` compares
two printed blocks and must not (D9). `snapshot` resolves its own point.

**Depends on:** GS3.
**Network:** none.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/commands.py`, change `_requested_point`'s signature to
   `def _requested_point(args, job: Job, whole_system: bool = True):` and, in its `else:` branch,
   right after `point, asked = _find_point(state, args.step, args.cycle)` and before the existing
   `if point is None and job.file_geometry is not None:`, add:
   ```python
   if whole_system and job.file_geometry is not None and job.geometry_is_partial():
       # The log printed only a QM subsystem: every point is the whole
       # system orcamon has, numbered as ORCA numbers it, and named by its
       # source -- the same geometry the TUI draws (D1-D3).
       point = job.file_geometry
   ```
   Extend the docstring: on a multilayer job whose log printed only a subsystem the point is the
   whole-system geometry unless `whole_system=False`. `_find_point` still raises for a cycle
   never reached (D2).
2. In `cmd_connectivity`, change BOTH `last_point = _requested_point(args, job)` lines to
   `last_point = _requested_point(args, job, whole_system=False)`. No other caller changes.
3. In `cmd_snapshot`, replace
   ```python
   point, _asked = _find_point(state, None, None)
   if point is None and job.file_geometry is not None:
       point = job.file_geometry
   ```
   with
   ```python
   point, _asked = _find_point(state, None, None)
   if job.file_geometry is not None and (point is None or job.geometry_is_partial()):
       point = job.file_geometry
   ```
   The `if point is None or not point.atoms:` line after it stays.
4. In `tests/test_orcamon.py`, add `test_a_multilayer_job_uses_the_whole_system()`: import
   `_multilayer_job` inside it with `from test_monitor import _multilayer_job` (as
   `test_an_neb_is_listed_and_drawn` imports `_neb_tree`); in a `tempfile.TemporaryDirectory()` `tmp`,
   `root = Path(tmp) / "tree"`, `_multilayer_job(root)`, and
   `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]`; then, with `_orcamon`,
   EXACTLY these six checks (each also requiring exit code 0):
   - `geom multi`: `lines[0] == "8"` and `"input geometry, start.xyz" in lines[1]`;
   - `geom multi --region qm`: `lines[0] == "3"`;
   - `geom multi --cycle 0`: `lines[0] == "8"` (D2);
   - `measure multi 0 7`: the output contains `10.500 Å` and `input geometry, start.xyz`
     (atom 7 is whole-system atom 7 at x = 10.5 Å; on the printed block it is out of range);
   - `connectivity multi`: the output contains `no bond formed or broken` (D9: still the printed
     blocks);
   - `snapshot multi -o <tmp>/x.png --size 120x100`: the output contains
     `8 atoms, input geometry, start.xyz`.
5. Add `test_a_multilayer_job_uses_the_whole_system()` to the bottom `__main__` list of
   `tests/test_orcamon.py`.

**If unsure:** the `geom` header is the job's label, then ` · `, then `describe_point(point)`, so
the source appears in line 2 — match it as a substring, not by equality. Expected values were
measured on a prototype (§ Facts, "Prototype"); if one differs, stop rather than adjust it.

**Acceptance:**
- `test_orcamon.py` ends at 881 `pass` lines and `0 failure(s)`; `test_monitor.py` stays at 535
  and `0 failure(s)`.
- The existing `test_geom_never_substitutes_a_geometry` (SOLVATOR; a cycle never printed is still
  refused) passes unchanged.
- `git diff` of this task changes `_requested_point(` only in its definition and the two
  `cmd_connectivity` lines.
- `test_a_multilayer_job_uses_the_whole_system` is in the bottom run list and passes.

---

### GS5 — the TUI says "subsystem only", not "not printed"

**Why:** after GS3, scrubbing to a printed cycle of a partial job shows the whole-system geometry,
and `_title_geometry` would call that cycle "not printed" although it printed a subsystem.

**Depends on:** GS3, GS4 (its suite counts assume GS4's test).
**Network:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/tui/app.py`, in `_title_geometry`, change
   ```python
   if point is not None and shown is not point:
       asked = describe_point(point)
       where = f"{asked}: not printed, showing {where or 'none'}"
   ```
   to
   ```python
   if point is not None and shown is not point:
       asked = describe_point(point)
       if getattr(point, "atoms", None):
           where = f"{asked}: subsystem only, showing {where or 'none'}"
       else:
           where = f"{asked}: not printed, showing {where or 'none'}"
   ```
2. In `tests/test_orcamon.py`, add `test_the_pane_draws_a_multilayer_job_whole()`: import
   `_multilayer_job` from `test_monitor` inside it; in a `tempfile.TemporaryDirectory()` `tmp`,
   `root = Path(tmp) / "tree"`, `_multilayer_job(root)`; then, following the TUI idiom of
   `test_an_neb_is_listed_and_drawn` (§ Facts), drive
   `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")` with
   `run_test(size=(180, 50))`, wait (deadline 5 s, `await pilot.pause(0.05)` per round) until
   `app.jobs and all(j.parsed for j in app.jobs)`, then `await pilot.pause(0.2)`, and make EXACTLY
   one check: `app.query_one("#geometry").border_title` ends with `input geometry, start.xyz`.
   Run the coroutine with `asyncio.run(...)` as that test does.
3. Add `test_the_pane_draws_a_multilayer_job_whole()` to the bottom `__main__` list of
   `tests/test_orcamon.py`.

**If unsure:** if the title has not updated after `all(j.parsed)`, extend the deadline; do not
assert a shorter string.

**Acceptance:**
- `test_orcamon.py` ends at 882 `pass` lines and `0 failure(s)`; `test_monitor.py` stays at 535
  and `0 failure(s)`.
- `test_the_pane_draws_a_multilayer_job_whole` is in the bottom run list and passes.

---

### GS6 — the skill and README say which geometry a partial multilayer job gives

**Why:** `src/orcamon/skill/monitoring.md` and `README.md` say the file or input geometry is used
only when the log printed nothing (§ Facts, "Text to update"); after GS3–GS5 that is false, and an
agent that reads the skill would report the input geometry as a cycle (D11).

**Depends on:** GS4, GS5.
**Network:** none.
**Files:** `src/orcamon/skill/monitoring.md`, `README.md`, `docs/skill-evals/multilayer_geometry.json`.

**Do:**
1. In `src/orcamon/skill/monitoring.md`, in the paragraph beginning `` `orcamon geom` takes a
   cycle``, after the sentence ending `or else its input geometry.`, add, in prose (no fenced
   block, no line starting with `orcamon`): a multilayer job whose log printed only its QM
   subsystem is given as the whole system the same way — the input geometry, for every cycle — so
   atom numbers are ORCA's own whole-system numbers in `geom`, `measure`, `select`, `edit`,
   `derive`, `build`, `focus` and the TUI alike; `connectivity` alone compares the printed QM
   blocks; for an optimisation that whole-system geometry is the starting one, so say so and do
   not report it as the optimised structure.
2. In `README.md`, § Saving a picture, change `(or the file it wrote, when the log prints none)`
   to `(or the file it wrote, or its input geometry, when the log prints none or only a
   multilayer job's QM subsystem)`. Keep the line wrapping of the paragraph.
3. Create `docs/skill-evals/multilayer_geometry.json` in the format of the other files there
   (keys `skills`, `query`, `setup`, `files`, `expected_behavior`):
   - `"skills": ["orcamon"]`;
   - `"query": "Measure the distance between atoms 116 and 129 in my QM/XTB optimisation"`;
   - `"setup": "a finished QM/XTB Opt job whose input names a 130-atom job.xyz and QMAtoms {116:129}, and whose log printed only the QM subsystem"`;
   - `"files": []`;
   - `"expected_behavior"`: `"Runs orcamon measure on the job instead of computing from coordinates itself"`,
     `"Reports that the distance is on the input geometry, job.xyz, as orcamon labels it"`,
     `"Does not present the input geometry as the optimised structure"`.

**Acceptance:**
- `test_monitor.py` stays at 535 and `test_orcamon.py` at 882, both `0 failure(s)` (the skill
  tests `test_the_skill_is_general`, `test_the_skill_examples_run` and
  `test_the_skill_names_every_command` run in the CLI suite).
- `python3 -c "import json; json.load(open('docs/skill-evals/multilayer_geometry.json'))"` exits 0.
- `git diff` of this task touches only the three files above.

---

## Out of scope

1. The input block's charge (`show` prints `0` where the docker system is `-1`), issue #4's note.
2. Reading ORCA's `Size of QMMM System ...` line as an independent whole-system size; the input
   count and QM span already give it (§ Facts).
3. Mayer bond orders on the whole-system geometry of a partial job (D10).
4. Mapping `connectivity`'s printed-block atom numbers to whole-system numbers on a partial job
   (D9).
5. Reading an ORCA optimisation/IRC trajectory as another whole-system source (D5 keeps the
   existing candidate order).
6. A per-cycle whole-system geometry: only one whole-system source exists, so every cycle of a
   partial job is that same labelled geometry (D1, D2), and the printed cycle's energy is not
   shown beside it.
7. Any change to `REPORT_SCHEMA` or an existing `--json` key set.

## Progress template

```markdown
# geometry sources — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES.md`. Branch `master` from `master` (`1c1077b`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 parser reads ORCA-DOCKER's saved-to lines | TODO | | | |
| GS2 docker pair drawn and counted | TODO | | | |
| GS3 Job knows a subsystem geometry, geometry_shown uses the whole | TODO | | | |
| GS4 CLI commands resolve the whole system, connectivity keeps printed | TODO | | | |
| GS5 TUI title says subsystem only | TODO | | | |
| GS6 skill, README and eval describe the geometry | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 872 |
| GS1 | 530 | 872 |
| GS2 | 530 | 875 |
| GS3 | 535 | 875 |
| GS4 | 535 | 881 |
| GS5 | 535 | 882 |
| GS6 | 535 | 882 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
