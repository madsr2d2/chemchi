# orcamon — geometry sources (GS1–GS4)

**Written:** 2026-10-07. **Verified against:** `master` at `58c64d9` (both suites run; the four real
jobs in § Facts read; the parser state for `conf01` printed).
**Branch:** `master` (this repo commits straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES_PROGRESS.md` (template at the end).

Two defects make orcamon draw the wrong structure. An ORCA-DOCKER job prints no coordinate block
(issue #4), so orcamon shows the input host alone and never the docked pair; the fix is to widen
the one regex that reads the `… saved to …` lines ORCA-DOCKER writes. A multilayer job whose log
printed only the QM subsystem (issue #3) is drawn as that 16/19/23-atom block, and `--region qm`
returns 0; the fix is to show the whole system orcamon already knows, with the QM layer
highlighted. **The goal a deviation must still meet:** every geometry-display path names the
structure it draws, the whole-system size `show` already reports does not change, no `--json` key
set or `REPORT_SCHEMA` changes, and the parser's "largest block of the cycle is kept" behaviour is
untouched.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_gs/xdg XDG_STATE_HOME=/tmp/orcamon_gs/state XDG_CONFIG_HOME=/tmp/orcamon_gs/config .venv/bin/python tests/test_monitor.py` | 527 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_gs/xdg XDG_STATE_HOME=/tmp/orcamon_gs/state XDG_CONFIG_HOME=/tmp/orcamon_gs/config .venv/bin/python tests/test_orcamon.py` | 871 `pass` lines, last line `0 failure(s)` | ~2 min 15 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_gs/xdg /tmp/orcamon_gs/state
/tmp/orcamon_gs/config`. Count `pass` lines by piping a command's output into `grep -c '^  pass'`.
Every task runs both commands. Each task's Acceptance gives the counts it must end at.

Every test builds a synthetic tree in a temporary directory and reads no real job; the CLI suite
sets `HERDR_ENV=0` because it starts the TUI. A new test function runs only if it is added to the
explicit list in the `if __name__ == "__main__":` block at the bottom of its file.

### Post-run verification (planner, not an agent task)

After the run, the planner reads the person's finished jobs read-only (no ORCA is started) and
checks, with `<root> = /home/madsr2d2/masterThesis`:

| Command | Expected after the run |
|---|---|
| `.venv/bin/python -m orcamon geom <root>/computational/acd_hoo_dock/orca_docker/job.inp` | first line `133`, second contains `job.docker.xyz` |
| `.venv/bin/python -m orcamon geom <root>/computational/acd_b973c_xtb_sp/conf01/job.inp` | first line `130`, second contains `input geometry, job.xyz` |
| `.venv/bin/python -m orcamon geom <root>/computational/acd_b973c_xtb_sp/conf01/job.inp --region qm` | first line `14` |
| `.venv/bin/python -m orcamon show <root>/computational/acd_b973c_xtb_sp/conf01/job.inp` | `(14 of 130 atoms)`, unchanged from § Facts |
| `.venv/bin/python -m orcamon geom <root>/computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/optts_numfreq/job.inp` | first line `137`, second contains `input geometry, job.xyz` |
| `.venv/bin/python -m orcamon geom <root>/computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/irc_bridge/job.inp` | first line `137`, second contains `input geometry, job.xyz` |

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

## Scope

**In scope:** issues #3 and #4 — the two ways orcamon draws the wrong structure for a job that
printed no full-system coordinate block.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | For a multilayer job whose log printed only a subsystem, display the whole system orcamon has, labelled by its source ("input geometry, job.xyz", or the file the log named). An optimisation whose input is the reactant is shown as the input geometry, clearly labelled. | user, 2026-10-07 |
| D2 | The whole-system fallback covers every displayed point, an explicit `--cycle N` included, not only the latest. | user, 2026-10-07 |
| D3 | The fallback applies to display commands only: `geom`, `snapshot` and the TUI. `measure`, `select`, `edit`, `act`, `build` and `focus` keep using the raw latest printed point, so an atom number under an editing command never silently changes meaning. | user, 2026-10-07 |
| D4 | The subsystem case is decided in `Job` (`geometry_is_partial`), by comparing the largest printed block's size with the whole system's size taken from the input geometry and the QM region. The parser is not changed for issue #3. | planner, 2026-10-07 |
| D5 | The whole-system geometry comes, in order, from the file the log announced it wrote, then the input's `*xyzfile`, then the input's inline `* xyz` — the existing `_update_file_geometry` order — and is labelled by that source. | planner, 2026-10-07 |
| D6 | Issue #4 is fixed by widening `_RESULT_FILE_RE` alone; its "possibly out of scope" note about the input block's charge is not addressed. | planner, 2026-10-07 |
| D7 | The plan's branch is `master`, and the work commits straight to `master` (repo rule). | planner, 2026-10-07 |
| D8 | The real-job checks in § Post-run verification are the planner's, not an agent task; the agents verify with synthetic trees. | planner, 2026-10-07 |

## Facts (verified 2026-10-07)

Header sha `58c64d9`. Suites run on this checkout with the commands in § Verification commands.

- **Suites, measured:** `tests/test_monitor.py` → 527 `pass` lines, last line `0 failure(s)`,
  ~1.4 s. `tests/test_orcamon.py` → 871 `pass` lines, last line `0 failure(s)`, ~2 min 15 s.
- **`MARKER_CASES`, read:** `src/orcamon/validate.py` holds 41 cases; `test_every_marker_reaches_its_parser`
  (`tests/test_monitor.py:2342`) calls `validate.check_markers() == 0` and does not assert the count.
- **`_RESULT_FILE_RE`, read:** `src/orcamon/core/parser.py:79` is
  `re.compile(r"Final structured? saved to\s*:\s*(\S+)")`. It is tried in `_feed_marker` at
  `parser.py:653`, reached only behind `_RARE_MARKERS_RE`, whose pattern (`parser.py:178`) already
  contains the literal `saved to`; the same literal is in `_LINE_OF_INTEREST_PARTS` (`parser.py:178`,
  inside `_RARE_MARKERS_RE.pattern` at `parser.py:199`). The last matching line wins because each
  line assigns `self.result_geometry_file` (`parser.py:655`).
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
  `* xyzfile 0 1 job.xyz`; `job.xyz` is 130 atoms. `job.out` prints (lines 303–312)
  `Size of QMMM System ... 130`, `Size of QM1 Subsystem ... 14`, `Number of link atoms ... 2`,
  `QM1 Subsystem ... 116 117 118 119 120 121 122 123 124 125` continued by `126 127 128 129`, and
  the only `CARTESIAN COORDINATES (ANGSTROEM)` block begins at line 343 under the title
  `QM - SMALL SYSTEM`. The parser state has `len(atoms) == 16`, `qm_atom_indices == {116..129}`
  (14), `link_atoms == 2`. Today `orcamon geom` prints `16`, `geom --region qm` prints `0`, and
  `show` prints `(14 of 130 atoms)`.
- **Multilayer optimisation / IRC, measured:** at
  `…/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/optts_numfreq`, `geom` prints
  `19`, `show` prints `(17 of 137 atoms)`, `job.xyz` is 137 atoms. At `…/geometry_b973c-xtb/irc_bridge`,
  `geom` prints `23`, `show` prints `(21 of 137 atoms)`, `job.xyz` is 137 atoms.
- **Whole-system size, read:** `Job.system_atoms` (`src/orcamon/core/job.py:283`) already returns
  130 / 137 for these jobs (its `max` includes the input `*xyzfile`'s count and the QM region's
  span). `Job.qm_region` (`job.py:319`) returns the output's `qm_atom_indices` when present, else
  the input's QM region.
- **Where geometry is shown, read:** the TUI and `view` use `geometry_shown`
  (`src/orcamon/core/report.py:715`); `describe_point` (`report.py:756`) returns a `FileGeometry`'s
  `source`. `cmd_geom` (`src/orcamon/cli/commands.py:649`) resolves its point with `_requested_point`
  (`commands.py:677`), which falls back to `job.file_geometry` only when no point was found.
  `cmd_snapshot` (`commands.py:2389`) resolves its own point with `_find_point(state, None, None)`.
  `_title_geometry` (`src/orcamon/tui/app.py:3550`) prefixes `"… : not printed, showing …"` whenever
  the shown point is not the requested one.
- **The test files, read:** `tests/test_monitor.py` and `tests/test_orcamon.py` run from explicit
  lists at the bottom. `test_monitor.py` defines the shared fixtures; `test_orcamon.py` imports one
  with `from test_monitor import …` (e.g. `_neb_tree`).

## Conventions

- Standard library only in `core/` and `cli/` at module level; the TUI's dependencies stay in
  `tui/`. Tests use `check("phrase", condition, detail)` and print `pass`/`fail`.
- Line numbers here are as of `58c64d9` and are given beside a name or a quoted line; they move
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
   existing SOLVATOR entry:
   ```python
   ("All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
    lambda s: s.result_geometry_file == "job.docker.struc1.all.optimized.xyz"),
   ("Docked structures saved to    job.docker.xyz",
    lambda s: s.result_geometry_file == "job.docker.xyz"),
   ```
4. In `tests/test_monitor.py`, add a new top-level function
   `test_the_last_result_file_orca_names_wins()` with EXACTLY three `check(...)` calls:
   - feed the single line `All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz`
     to a fresh `JobState` via `_feed` (defined at `tests/test_monitor.py:459`) and check
     `state.result_geometry_file == "job.docker.struc1.all.optimized.xyz"`;
   - feed all three ORCA-DOCKER lines in the order of § Facts and check
     `state.result_geometry_file == "job.docker.xyz"` (the last wins);
   - feed `Final structured saved to        :             job.solvator.xyz` and check
     `state.result_geometry_file == "job.solvator.xyz"` (SOLVATOR is unchanged).
5. Add `test_the_last_result_file_orca_names_wins()` to the `if __name__ == "__main__":` list at
   the bottom of `tests/test_monitor.py`.

**If unsure:** the exact number of leading spaces in an ORCA-DOCKER line does not matter to the
pattern (`\s+` and `\s*`); do not anchor it. If the `Docked …` line you use somehow contains a
colon, keep the same pattern — it still matches.

**Acceptance:**
- `test_monitor.py` ends at 530 `pass` lines and `0 failure(s)`; `test_orcamon.py` stays at 871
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
   writes a job directory under `root` (create `root` first), mirroring the SOLVATOR fixture at
   `tests/test_orcamon.py:666`:
   - `job.inp`: `"! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n"`.
   - `host.xyz`: 4 atoms (`"4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"`).
   - `guest.xyz`: 2 atoms.
   - `job.docker.xyz`: 6 atoms (the host plus the guest), so the docked pair is 4 + 2.
   - `job.out`: the three § Facts lines in order (preoptimized, optimized, docked), then
     `_DONE` (defined at `tests/test_orcamon.py:129`), and NO `CARTESIAN COORDINATES` line.
   Return the directory.
2. Add a new test `test_a_docker_job_shows_the_docked_complex()` that uses `_Tree()` and, after
   `_docker_job(t.root / "docker")`, runs EXACTLY these three checks:
   - `t.run("geom", "docker")`: `lines[0] == "6"` and `"job.docker.xyz" in lines[1]`;
   - `t.run("show", "docker")`: the output contains `6 atoms` (the report's `n_atoms`);
   - `t.json("geom", "docker")`: `doc["point"]["source"] == "job.docker.xyz"` and
     `len(doc["atoms"]) == 6`.
3. Add `test_a_docker_job_shows_the_docked_complex()` to the bottom `__main__` list of
   `tests/test_orcamon.py`.

**Acceptance:**
- `test_orcamon.py` ends at 874 `pass` lines and `0 failure(s)`; `test_monitor.py` stays at 530
  and `0 failure(s)`.
- The new test passes and `_docker_job` is defined exactly once (the duplicate guard runs in the
  CLI suite).

---

# Phase 2 — the whole system behind a QM-only log (issue #3)

### GS3 — `Job` knows its printed geometry is a subsystem, and `geometry_shown` uses the whole one

**Why:** for `conf01`, `state.atoms` is the 16-atom `QM - SMALL SYSTEM` block, the largest block of
its cycle (§ Facts), so the existing early return in `_update_file_geometry` never reads the input,
and `geometry_shown` returns the 16-atom point. `system_atoms()` already knows the answer is 130.

**Depends on:** none.
**Network:** none.
**Files:** `src/orcamon/core/job.py`, `src/orcamon/core/report.py`, `tests/test_monitor.py`.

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
2. In `system_atoms` (`job.py:283`), replace its inline `*xyzfile`-count block (the `if self.input
   is not None: … counts.append(count)` part) with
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
   only a subsystem. The candidate order does not change.
5. In `src/orcamon/core/report.py`, in `geometry_shown` (`report.py:715`), after the `PathPoint`
   branch and before the `if point is None:` branch, add:
   ```python
   fallback = getattr(job, "file_geometry", None)
   if fallback is not None and job.geometry_is_partial():
       return fallback.atoms, fallback
   ```
   so the follow case and an explicitly selected `GeometryPoint` both show the whole system. A
   `PathPoint` is unaffected.
6. In `tests/test_monitor.py`, add a module-level helper `_multilayer_job(root)` (unique name) that
   writes and returns a job directory:
   - `job.inp`:
     `"! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n  QMAtoms {0:2} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyzfile 0 1 start.xyz\n"`;
   - `start.xyz`: 8 atoms;
   - `job.out`: `"QM1 Subsystem                    ...  0 1 2\n"` then a standard
     `CARTESIAN COORDINATES (ANGSTROEM)` block of 3 `H` atoms then a blank line then
     `"                             ****ORCA TERMINATED NORMALLY****\n"`.
7. Add a new test `test_a_subsystem_geometry_is_shown_as_the_whole_system()` using
   `_multilayer_job` in a `tempfile.TemporaryDirectory`, a `Job(d, "job", d.parent)`, and
   `job.refresh(Liveness(False, "process"))`, with EXACTLY these five `check(...)` calls:
   - `job.geometry_is_partial()` is `True`;
   - `len(job.file_geometry.atoms) == 8` and `job.file_geometry.source == "input geometry, start.xyz"`;
   - `geometry_shown(job, None)` returns 8 atoms and `describe_point(shown) == "input geometry, start.xyz"`;
   - `geometry_shown(job, state.points[0])` (an explicit printed point) also returns 8 atoms;
   - a second job built from an input with no QM region (`"! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n"`)
     and a 1-atom printed block: `job.geometry_is_partial()` is `False` and `geometry_shown(job, None)`
     returns that 1-atom block.
8. Add `test_a_subsystem_geometry_is_shown_as_the_whole_system()` and `_multilayer_job` to
   `tests/test_monitor.py`. Add the test function to the bottom `__main__` list.

**If unsure:** if `start.xyz`'s count and the QM region's span disagree, `_whole_system_size` takes
the larger; do not special-case it. If a job has a QM region but no input geometry at all,
`geometry_is_partial` may be `False` — that is the intended "cannot know" case, do not invent a
size.

**Acceptance:**
- `test_monitor.py` ends at 535 `pass` lines and `0 failure(s)`; `test_orcamon.py` stays at 874
  and `0 failure(s)`.
- The existing `test_the_summary_counts_the_whole_system` still passes unchanged (it exercises the
  same shape).
- `test_the_first_geometry_is_kept` still reaches `0 failure(s)` (the parser is untouched).
- `test_a_subsystem_geometry_is_shown_as_the_whole_system` is in the bottom run list and passes.

---

### GS4 — `geom`, `snapshot` and the TUI draw the whole system

**Why:** GS3 makes the whole-system geometry available; the display commands must choose it. The
TUI's title would otherwise say "not printed" for a point that DID print a subsystem.

**Depends on:** GS3.
**Network:** none.
**Files:** `src/orcamon/cli/commands.py`, `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `src/orcamon/cli/commands.py`, add `_shown_point` just above `cmd_geom` (unique name):
   ```python
   def _shown_point(args, job: Job):
       """The point a DISPLAY command draws. A multilayer job whose log printed
       only a subsystem is shown as the whole system orcamon has -- the file
       the log named, the input's `*xyzfile`, or its inline `* xyz` -- labelled
       by its source. Editing commands keep `_requested_point`, so an atom
       number never silently means another atom."""
       point = _requested_point(args, job)
       if args.point is None and job.geometry_is_partial() and job.file_geometry is not None:
           return job.file_geometry
       return point
   ```
2. In `cmd_geom` (`commands.py:649`), change `point = _requested_point(args, job)` to
   `point = _shown_point(args, job)`. Nothing else in `cmd_geom` changes; `--region qm` then
   filters the whole-system atoms by `state.qm_atom_indices`.
3. In `cmd_snapshot` (`commands.py:2389`), change the resolution block to:
   ```python
   point, _asked = _find_point(state, None, None)
   if job.file_geometry is not None and (point is None or job.geometry_is_partial()):
       point = job.file_geometry
   if point is None or not point.atoms:
       raise UsageError("no geometry to draw")
   ```
4. In `src/orcamon/tui/app.py`, in `_title_geometry` (`app.py:3550`), change the branch
   ```python
   if point is not None and shown is not point:
       asked = describe_point(point)
       where = f"{asked}: not printed, showing {where or 'none'}"
   ```
   so "not printed" is said only when the requested point has no atoms:
   ```python
   if point is not None and shown is not point:
       asked = describe_point(point)
       if getattr(point, "atoms", None):
           where = f"{asked}: subsystem only, showing {where or 'none'}"
       else:
           where = f"{asked}: not printed, showing {where or 'none'}"
   ```
5. In `tests/test_orcamon.py`, import `_multilayer_job` from `test_monitor` (like the existing
   `from test_monitor import _neb_tree` in `test_the_neb_path_is_drawn`). Add a new test
   `test_a_multilayer_job_shows_the_whole_system()` that builds the job in a fresh
   `tempfile.TemporaryDirectory` and uses
   `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]` with `_orcamon`, with
   EXACTLY these five checks:
   - `geom multi`: `lines[0] == "8"` and `"input geometry, start.xyz" in lines[1]`;
   - `geom multi --region qm`: `lines[0] == "3"`;
   - `geom multi --cycle 0`: `lines[0] == "8"` (every point falls back, D2);
   - `snapshot multi -o <tmp>/x.png --size 120x100`: exit 0 and the one line contains
     `8 atoms, input geometry, start.xyz`;
   - the TUI: `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")` driven with
     `run_test(size=(180, 50))`, waiting until `app.jobs and all(j.parsed for j in app.jobs)`,
     then `await pilot.pause(0.2)` and checking the `#geometry` border title ends with
     `input geometry, start.xyz`.
6. Add `test_a_multilayer_job_shows_the_whole_system()` to the bottom `__main__` list of
   `tests/test_orcamon.py`.

**If unsure:** the `geom` header is the job's label, then ` · `, then `describe_point(point)`, so
the source appears in line 2 — match it as a substring, not by equality. If the TUI has not
updated the title after `all(j.parsed)`, extend the deadline, do not assert a shorter string.

**Acceptance:**
- `test_orcamon.py` ends at 879 `pass` lines and `0 failure(s)`; `test_monitor.py` stays at 535
  and `0 failure(s)`.
- The existing `test_geom_never_substitutes_a_geometry` (non-multilayer, SOLVATOR) still passes.
- `test_a_multilayer_job_shows_the_whole_system` is in the bottom run list and passes.

---

## Out of scope

1. The input block's charge (`show` prints `0` where the docker system is `-1`), issue #4's note.
2. Reading ORCA's `Size of QMMM System ...` line as an independent whole-system size; the input
   count and QM span already give it (§ Facts).
3. Falling back for `measure`, `select`, `edit`, `act`, `build` and `focus` (D3).
4. Reading an ORCA optimisation/IRC trajectory as another whole-system source (D5 keeps the
   existing candidate order).
5. A per-cycle whole-system geometry: only one whole-system source exists, so every cycle of a
   partial job is shown as that same labelled geometry (D1, D2).
6. Any change to `REPORT_SCHEMA` or an existing `--json` key set.

## Progress template

```markdown
# geometry sources — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES.md`. Branch `master` from `master` (`58c64d9`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 parser reads ORCA-DOCKER's saved-to lines | TODO | | | |
| GS2 docker pair drawn and counted | TODO | | | |
| GS3 Job knows a subsystem geometry, geometry_shown uses the whole | TODO | | | |
| GS4 geom/snapshot/TUI draw the whole system | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 871 |
| GS1 | 530 | 871 |
| GS2 | 530 | 874 |
| GS3 | 535 | 874 |
| GS4 | 535 | 879 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
