# orcamon — a numerical Hessian's progress (HP1–HP4)

**Written:** 2026-10-04. **Verified against:** `master` at `44459ee` (since `422459f` only
`docs/plans/PLAN_ORCAMON_GROUP_SELECT.md` was added, docs-only; both suites re-run at `422459f`:
`tests/test_monitor.py` **354** passes in ~2 s, `tests/test_orcamon.py` **468** passes in ~83 s;
the parser, report, validate, both test files and the README read; the ORCA marker format
confirmed against a real NumFreq output; a scratch probe confirmed the new fields are absent at
`422459f`). `git status --porcelain` is empty.
**Branch:** `master` (CLAUDE.md says commit straight to `master`, one commit per task).
**Progress file:** `docs/plans/PLAN_ORCAMON_HESSIAN_PROGRESS_PROGRESS.md` (template at the end).

A numerical Hessian is the one long ORCA phase orcamon shows no progress for: the status sits at
`running`, an Opt's convergence table may not exist, and the chart says "no energies yet".
ORCA itself prints `<< Calculating gradient on displaced geometry x (of N) >>` once per
displaced-geometry gradient. This plan reads those lines and shows `Hessian x/N gradients` in the
TUI summary, in `orcamon show`, and in `--json` (report schema 3). **The goal a deviation must
still meet:** a live numerical Hessian's gradient count is visible and monotonic, the finished
job's `imag` row and every existing report key are unchanged, and an analytic `Freq` (no
displacements) shows nothing new.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer, edits | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | 354 `pass`, last line `0 failure(s)` | ~2 s |
| CLI, TUI and skill | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | 468 `pass`, last line `0 failure(s)` | ~80–90 s; give the bash call a timeout of at least 180000 ms |
| marker coverage | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python -m orcamon.validate /home/madsr2d2/dev/orcamon` | last line `all read` (no `NOT READ`) | seconds |

Count `pass` lines with `… | grep -c '^  pass'`. Each task states the count it must end at.
`tests/test_monitor.py` and `tests/test_orcamon.py` run the tests in an explicit list in
`if __name__ == "__main__":` at the bottom; a new test that is not added there never runs.
The `validate` run above uses the repo root (which holds no jobs); its exit code is 1 when a
marker is not read, so read its last line, not its code.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- an existing test fails and the fix would mean changing that test's assertion, expected value or
  tolerance (report the failure; do not edit the test to make it pass — the only intended test-file
  contract edit is the one D2 names in HP2: adding the two keys to `test_report_keys_are_stable`'s
  `expected` set and changing `REPORT_SCHEMA == 2` to `== 3`, plus adding the two constructor
  kwargs to the hand-built `JobReport`s, which are not assertions);
- the real probe in HP1 prints anything other than `822 822` then `None None` (report the measured
  values; do not change the expected value or the design);
- the marker line in a real NumFreq output differs from § Facts in a way that changes a task's
  design (report the line, and say whether the file changed since `44459ee`).

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never edit `CLAUDE.md`.
- Never bump `commands.SCHEMA` (it stays `1`, the command document); only `report.REPORT_SCHEMA`
  changes, to `3`.
- Never change any `--help` text or the shipped skill (`src/orcamon/SKILL.md`): no command or flag
  changes here.
- Never change an existing test's assertion, expected value or tolerance.
- Never add a dependency; `core` and `cli` import only the standard library at module level.
- Never start, stop or signal ORCA, and never write into `computational/`: the real tree appears
  only in the read-only HP1 probe.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files a task lists, by path. Never push.
- Never run `orcamon` or `validate` against the user's cache: every manual run sets
  `XDG_CACHE_HOME=/tmp/orcamon_hessian/xdg`; anything that starts the TUI sets `HERDR_ENV=0`.

## Scope

**In scope:** the two `JobState` fields and their private set; the two regexes and the prefilter
literals; the `_feed_blocks` state machine and the freq-header clear; two `validate.MARKER_CASES`;
`JobReport.hessian_done/hessian_total`, `REPORT_SCHEMA = 3`, the `summary_lines` and `report_lines`
rows; tests in `tests/test_monitor.py` and `tests/test_orcamon.py`; the README key list, schema
note and one TUI sentence.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The row is labelled `Hessian x/N gradients` (the count is displaced-geometry gradient evaluations, not frequencies). | user, 2026-10-04 |
| D2 | The progress is a `JobReport` fact, surfaced in the TUI summary, `orcamon show` text and `--json`; `REPORT_SCHEMA` goes to `3` and the documented key list gains the two keys. | user, 2026-10-04 |
| D3 | `hessian_done` is the number of DISTINCT displacement lines seen (ORCA prints them out of order across its worker processes); `hessian_total` is `N` taken from the line's `(of N)`, never from `Number of displacements ... 411 - 3`, which does not equal the printed `(of 409)`. | planner, 2026-10-04 |
| D4 | `ORCA NUMERICAL FREQUENCIES` resets the count to `0`/`None`; `VIBRATIONAL FREQUENCIES` (the result) clears both to `None`, so the row disappears exactly when the `imag` row appears. A later Hessian starts over. | planner, 2026-10-04 |
| D5 | ORCA only. xtb's numerical Hessian prints no per-displacement counter (checked `computational/fixtures/xtb_water/xtb.out`). | planner, 2026-10-04 |
| D6 | Commits go straight to `master`, one per task. | CLAUDE.md |
| D7 | The workspace is clean at `44459ee` on `master`: no untracked files, nothing to exclude. The plan file is committed on its own before the run. | user, 2026-10-04 |

## Facts (verified 2026-10-04)

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3; orcamon 0.1.0 is
installed editable, console script `/home/madsr2d2/dev/orcamon/.venv/bin/orcamon`. The core and CLI
are standard-library only at module level; the `tui` extra brings Textual/plotext. `git status
--porcelain` at `44459ee` is empty.

**The ORCA output** (real `NumFreq`, read-only from
`/home/madsr2d2/masterThesis/computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/numfreq/job.out`,
137 atoms, 2.4 MB, exactly one `VIBRATIONAL FREQUENCIES`):
```
                           ORCA NUMERICAL FREQUENCIES
Number of displacements        ... 822 - 0
...
	<< Calculating gradient on displaced geometry   4 (of 822) >>
	<< Calculating gradient on displaced geometry   1 (of 822) >>
	...
	<< Calculating gradient on displaced geometry 822 (of 822) >>
-----------------------
VIBRATIONAL FREQUENCIES
```
- The per-displacement lines are printed in worker order, not index order (the first eight are
  `4,1,3,2,7,6,8,5`).
- The `(of N)` total is authoritative. Other real outputs: header `Number of displacements ... 411 - 3`
  followed by lines `(of 409)`; header `420 - 3` followed by lines `(of 418)`. Do not compute `N`
  from the header.
- The line's number is right-aligned (a `\t` then `<< … geometry ` then the number); match it with
  `\s+` so alignment does not matter.
- After the full file is fed, the `VIBRATIONAL FREQUENCIES` block clears the progress: the probe
  prints `822 822` for the file split before that header, and `None None` for the whole file.
- An analytic `Freq` prints no `ORCA NUMERICAL FREQUENCIES` section (e.g.
  `computational/fixtures/water_freq_3T/job.out`), so the fields stay `None`.

**The parser** (`src/orcamon/core/parser.py`):
- `_FREQ_HEADER_RE` (line 115), `_FREQ_LINE_RE` (116), `_NORMAL_MODES_HEADER_RE` (124);
  `_LINE_OF_INTEREST_PARTS` (173–180) is the union of literals the per-line patterns need, joined
  into `_LINE_OF_INTEREST_RE` (181) and `_LINE_OF_INTEREST_SCF_RE` (185). `feed_text` (484) only
  hands a line to `_process` when it matches one of those (or a block is open), so a marker's
  literal must be added to `_LINE_OF_INTEREST_PARTS` or `feed_text` never sees it.
- `_feed_blocks` (735) runs for every line `_process` reaches; it holds the frequency, geometry and
  `NORMAL MODES` state machines. The `_FREQ_HEADER_RE` branch (740) opens the block and resets
  `self.modes`/`self.normal_modes`.
- `JobState` public freq fields end at `freq_cycle` (364); private block-state fields and
  `_IDENTITY_FIELDS` follow (390–428). `reset_for_restart` (462) resets every field not in
  `_IDENTITY_FIELDS`, so new fields reset for free. The cache key is a hash of the parser sources
  (`core/cache.py`, `_PARSER_SOURCES`), so editing `parser.py` invalidates old entries on its own.

**The report** (`src/orcamon/core/report.py`): `REPORT_SCHEMA = 2` (28). `JobReport`'s first
defaulted field is `program` (107); every field before it has no default, and the three hand-built
`JobReport`s in tests pass them by keyword. `build_report` (131) constructs it with keywords.
`report_lines` (241) is `show`'s text; the status line is appended at 307. `summary_lines` (434) is
the TUI summary; the live-status `progress` block ends at 535 and the `imaginary_freqs` row begins
at 537. `to_dict` (118) drops underscore fields. `commands.SCHEMA = 1` is the command document;
`job.schema` is `REPORT_SCHEMA` (confirmed: `show --json` prints top-level `schema: 1` and
`job.schema: 2`).

**The tests.** `tests/test_monitor.py`: `check`, `_feed(state, text)` (line by line via
`feed_line`), `_report_job`, and the hand-built `JobReport`s in `test_the_summary_rows` (2389, 2408)
and `test_a_scan_summary_names_the_step_not_the_cycle` (2469). `test_report_keys_are_stable` (2493)
pins the key set and asserts `REPORT_SCHEMA == 2` (2510). `test_every_marker_reaches_its_parser`
(1850) is one `check` that calls `validate.check_markers()`, so new `MARKER_CASES` do not change the
pass count. `tests/test_orcamon.py`: `_Tree` (317) writes `_tree` (245) and runs with
`--liveness test`; `_json(argv)` returns `(code, doc, err)`; `_NUMFREQ_INPUT`, `_NUMFREQ_OUT` and a
`numfreq_running` job do not exist yet. Counts: `test_monitor.py` 354, `test_orcamon.py` 468.

## Conventions

- Match the surrounding code: comments explain WHY; docstrings are one line where the reason is not
  obvious. No comments where the code is self-evident.
- New tests use `check(...)`, build trees under `tempfile.TemporaryDirectory()`, are added to the
  file's `__main__` list right after the test named in the task, and compare hand-derived values.
- The ten new `check` calls are the ones the task blocks specify; do not add assertions to existing
  tests beyond the constructor kwargs and the key-set/schema edit D2 names.
- No network access.

---

# Phase 1 — read it and show it

### HP1 — Parse a numerical Hessian's displaced-geometry progress

**Why:** ORCA prints one `<< Calculating gradient on displaced geometry x (of N) >>` line per
displaced gradient under an `ORCA NUMERICAL FREQUENCIES` banner (§ Facts, the real sample), and the
parser throws all of it away, so a Hessian has no visible progress. The count must be distinct
indices because the lines come out of worker order, and `N` must come from the line because the
`Number of displacements` header is not the printed total (`411 - 3` vs `(of 409)`).
**Depends on:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/validate.py`, `tests/test_monitor.py`.

**Do:**
1. In `src/orcamon/core/parser.py`, after `_FREQ_LINE_RE` (line 118) add:
   ```python
   # A numerical Hessian (NumFreq, or Freq where ORCA falls back to numerical
   # differentiation) prints one line per displaced-geometry gradient, out of
   # order across its worker processes, under an `ORCA NUMERICAL FREQUENCIES`
   # banner. The running count is the only progress a Hessian offers.
   _NUMFREQ_HEADER_RE = re.compile(r"^ORCA NUMERICAL FREQUENCIES\s*$")
   _DISPLACEMENT_RE = re.compile(
       r"Calculating gradient on displaced geometry\s+(\d+)\s+\(of\s+(\d+)\)"
   )
   ```
2. Add the literals `"ORCA NUMERICAL FREQUENCIES"` and `"Calculating gradient on displaced geometry"`
   to `_LINE_OF_INTEREST_PARTS` (line 173). Do not touch `_RARE_MARKERS_RE`.
3. Add to `JobState`, after `freq_cycle: int | None = None` (line 364):
   ```python
   # A numerical Hessian's progress, read from the `<< Calculating gradient on
   # displaced geometry x (of N) >>` lines: how many DISTINCT displacements
   # have started since the last `ORCA NUMERICAL FREQUENCIES` banner, and that
   # banner's N (taken from the line, not the `Number of displacements` header,
   # whose `411 - 3` does not equal the `(of 409)` printed). 0/None before one;
   # None again once the frequency block prints the result.
   hessian_done: int | None = None
   hessian_total: int | None = None
   ```
   and beside the other private block-state fields (near line 390) add
   `_hessian_seen: set = field(default_factory=set)`.
4. In `_feed_blocks` (line 735), at the top of the function body, before
   `if _FREQ_HEADER_RE.match(stripped):`, add:
   ```python
   if _NUMFREQ_HEADER_RE.match(stripped):
       self._hessian_seen = set()
       self.hessian_done, self.hessian_total = 0, None
   else:
       m = _DISPLACEMENT_RE.search(line)
       if m:
           self._hessian_seen.add(int(m.group(1)))
           self.hessian_done = len(self._hessian_seen)
           self.hessian_total = int(m.group(2))
   ```
5. In the existing `_FREQ_HEADER_RE.match(stripped)` branch (line 740), where it opens the block and
   resets `self.modes`/`self.normal_modes`, also add:
   ```python
   self.hessian_done = None
   self.hessian_total = None
   self._hessian_seen = set()
   ```
6. In `src/orcamon/validate.py`, after the `("NORMAL MODES", …)` case (line 115) add:
   ```python
   ("                           ORCA NUMERICAL FREQUENCIES",
    lambda s: s.hessian_done == 0 and s.hessian_total is None),
   ("\t<< Calculating gradient on displaced geometry   3 (of 5) >>",
    lambda s: s.hessian_done == 1 and s.hessian_total == 5),
   ```
7. In `tests/test_monitor.py`, add this test and register it in the `__main__` list right after
   `test_every_imaginary_frequency_is_kept()` (line 390):
   ```python
   def test_a_numerical_hessian_reports_its_progress():
       print("\na numerical Hessian reports how many displaced gradients it has started")
       state = JobState(path=Path("/nonexistent"))
       state.feed_line("                           ORCA NUMERICAL FREQUENCIES")
       check("the banner starts it at 0 with no total yet",
             state.hessian_done == 0 and state.hessian_total is None,
             f"{state.hessian_done} {state.hessian_total}")
       state.feed_line("\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
       check("the first displacement sets the total from its own (of N)",
             state.hessian_done == 1 and state.hessian_total == 5,
             f"{state.hessian_done} {state.hessian_total}")
       state.feed_line("\t<< Calculating gradient on displaced geometry   1 (of 5) >>")
       check("a second distinct one advances the count", state.hessian_done == 2,
             f"{state.hessian_done}")
       state.feed_line("\t<< Calculating gradient on displaced geometry   2 (of 5) >>")
       check("and a third", state.hessian_done == 3, f"{state.hessian_done}")
       state.feed_line("\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
       check("a repeated displacement is counted once", state.hessian_done == 3,
             f"{state.hessian_done}")
       state.feed_line("VIBRATIONAL FREQUENCIES")
       check("the result block clears the progress",
             state.hessian_done is None and state.hessian_total is None,
             f"{state.hessian_done} {state.hessian_total}")
       state.feed_line("                           ORCA NUMERICAL FREQUENCIES")
       state.feed_line("\t<< Calculating gradient on displaced geometry   7 (of 9) >>")
       check("a second Hessian starts over with its own total",
             state.hessian_done == 1 and state.hessian_total == 9,
             f"{state.hessian_done} {state.hessian_total}")
   ```

**If unsure:** if `feed_text` and `feed_line` disagree because a literal is missing from a
prefilter, add it to `_LINE_OF_INTEREST_PARTS` and re-run; the `validate` command is the check.
**Network:** none.

**Acceptance:**
- `test_a_numerical_hessian_reports_its_progress` passes its 7 checks.
- `HERDR_ENV=0 .venv/bin/python -m orcamon.validate .` last line reads `all read` with no `NOT READ`.
- Real probe (read-only, uses no cache):
  ```
  cd /home/madsr2d2/dev/orcamon && .venv/bin/python -c "
  from pathlib import Path
  from orcamon.core.parser import JobState
  p = Path('/home/madsr2d2/masterThesis/computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/numfreq/job.out')
  s = JobState(path=p.parent, stem='job')
  s.feed_text(p.read_text().split('VIBRATIONAL FREQUENCIES')[0])
  print('mid', s.hessian_done, s.hessian_total)
  s.feed_text('VIBRATIONAL FREQUENCIES')
  print('after', s.hessian_done, s.hessian_total)"
  ```
  prints exactly `mid 822 822` then `after None None`.
- `tests/test_monitor.py`: **361** `pass`; `tests/test_orcamon.py`: **468** `pass`; both `0 failure(s)`.

### HP2 — Report and render it (schema 3)

**Why:** the summary pane and `orcamon show` are two renderings of one `JobReport`, so the count must
be a report field, and the JSON contract must record the new keys deliberately (D2).
**Depends on:** HP1.
**Files:** `src/orcamon/core/report.py`, `tests/test_monitor.py`.

**Do:**
1. `src/orcamon/core/report.py`: change `REPORT_SCHEMA = 2` to `REPORT_SCHEMA = 3` (line 28).
2. In `JobReport`, after `opt_maxiter_reached: bool` (line 89) add:
   ```python
   hessian_done: int | None
   hessian_total: int | None
   ```
   (Non-default, with the other contract fields before `program`.)
3. In `build_report`, after `opt_maxiter_reached=state.opt_maxiter_reached,` (line 192) add
   `hessian_done=state.hessian_done, hessian_total=state.hessian_total,`.
4. In `report_lines`, immediately after `lines.append(("status", segs))` (line 307) add:
   ```python
   if report.hessian_total is not None:
       done = report.hessian_done or 0
       lines.append(("hessian", [(f"Hessian    {done}/{report.hessian_total} gradients", None)]))
   ```
5. In `summary_lines`, after the live/else progress block (after line 535) and before the
   `if report.imaginary_freqs is not None:` row (line 537) add:
   ```python
   if report.hessian_total is not None:
       done = report.hessian_done or 0
       lines.append(row("hessian", [(f"{done}/{report.hessian_total} gradients", None)]))
   ```
6. `tests/test_monitor.py`: add `hessian_done=None, hessian_total=None` to the three hand-built
   `JobReport(...)` calls (lines 2389, 2408, 2469) — constructor arguments only.
7. `tests/test_monitor.py`: in `test_report_keys_are_stable`, add `"hessian_done", "hessian_total"`
   to `expected` and change the last check's `REPORT_SCHEMA == 2` to `REPORT_SCHEMA == 3`.
8. `tests/test_monitor.py`: add this test, registered right after `test_the_summary_rows()`:
   ```python
   def test_the_summary_and_show_report_hessian_progress():
       print("\na numerical Hessian's gradient count is in the summary and in show")
       import dataclasses

       report = JobReport(
           schema=REPORT_SCHEMA, label="a/b/freq", path="/roots/a/b/freq/job.out", stem="job",
           run_types=["NumFreq"], method="B97-3c", basis=None, charge=0, mult=1,
           layers={}, multilayer=False, n_atoms=3, n_qm_atoms=None,
           nprocs=None, maxcore_mb=None, status="running", liveness_source="process", sched_id=None,
           cycle=None, max_cycles=None, scan_step=None, scan_total=None, scan_coordinate=None,
           wall_time_s=300, last_output_age_s=2, opt_converged=False, opt_maxiter_reached=False,
           hessian_done=250, hessian_total=822,
           criteria=None, negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None,
           energy_eh=None, energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None,
           scan_max_at=None, qm2_errors=0, crash_lines=[], attention=[],
           _input_read=True, _liveness_note=None, _converged_reason=None,
           _path_summary=None, _path_progress=None,
       )
       check("the summary has a hessian row",
             "hessian  250/822 gradients" in render_summary_plain(report).split("\n"),
             render_summary_plain(report))
       check("and show prints the same fact",
             "Hessian    250/822 gradients" in render_plain(report).split("\n"),
             render_plain(report))
       empty = dataclasses.replace(report, hessian_done=None, hessian_total=None)
       check("with no numerical Hessian neither renders a gradients line",
             not any("gradients" in line for line in render_summary_plain(empty).split("\n"))
             and not any("gradients" in line for line in render_plain(empty).split("\n")),
             render_summary_plain(empty))
   ```

**If unsure:** if the summary line is placed differently and `test_the_summary_rows`'s exact rows
change, stop and report it; the row belongs after `progress` and before `imag`, and must not appear
for a report whose `hessian_total` is `None`.
**Network:** none.

**Acceptance:**
- `test_the_summary_and_show_report_hessian_progress` passes its 3 checks.
- `test_report_keys_are_stable` passes; its expected set includes `hessian_done` and
  `hessian_total` and `REPORT_SCHEMA` is `3`.
- `tests/test_monitor.py`: **364** `pass`; `tests/test_orcamon.py`: **468** `pass`; both `0 failure(s)`.

# Phase 2 — prove it through the CLI, and document it

### HP3 — CLI and cache proof

**Why:** `orcamon show` and the cache are the two paths a person and an agent actually use; the
count must survive the pickle and reach stdout (D2).
**Depends on:** HP2.
**Files:** `tests/test_orcamon.py`.

**Do:**
1. Near `_OPT_FREQ` (line 196) add:
   ```python
   _NUMFREQ_INPUT = "! B97-3c NumFreq\n* xyz 0 1\nO 0 0 0\n*\n"
   _NUMFREQ_OUT = (
       "                           ORCA NUMERICAL FREQUENCIES\n"
       "Number of displacements        ... 5 - 0\n"
       "\t<< Calculating gradient on displaced geometry   3 (of 5) >>\n"
       "\t<< Calculating gradient on displaced geometry   1 (of 5) >>\n"
       "\t<< Calculating gradient on displaced geometry   2 (of 5) >>\n"
   )
   ```
2. In `_tree`, add to the `jobs` dict (line 249): `"numfreq_running": (_NUMFREQ_INPUT, _NUMFREQ_OUT),`.
3. Add this test and register it in the `__main__` list right after `test_a_job_argument_names_one_job()`:
   ```python
   def test_a_numerical_hessian_job_reports_progress():
       print("\nshow reports a numerical Hessian's displaced-gradient progress, then drops it at the result")
       with _Tree() as t:
           code, doc, err = _json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                   "show", "numfreq_running", "--json"])
           check("the job's report carries the count, the total and report schema 3",
                 code == 0 and doc.get("schema") == 1 and doc["job"]["schema"] == 3
                 and doc["job"]["hessian_done"] == 3 and doc["job"]["hessian_total"] == 5,
                 err or str(doc.get("job", {}).get("hessian_done")))
           code, out, err = _orcamon(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                      "show", "numfreq_running"])
           check("show's text names the gradient count",
                 code == 0 and "Hessian    3/5 gradients" in out, out + err)
           code, doc, err = _json(["--root", str(t.root), "--liveness", "mtime", "--no-cache",
                                   "show", "opt_done", "--json"])
           check("a job whose Hessian printed its result carries no progress",
                 code == 0 and doc["job"]["hessian_done"] is None
                 and doc["job"]["hessian_total"] is None, err)
   ```

**If unsure:** if `_json`/`_orcamon` return shapes differ from § Facts, read a nearby test and
match it; the three properties (count 3, total 5, schema 3; text `3/5 gradients`; null after the
result) must hold.
**Network:** none.

**Acceptance:**
- `test_a_numerical_hessian_job_reports_progress` passes its 3 checks.
- `tests/test_orcamon.py`: **471** `pass`; `tests/test_monitor.py`: **364** `pass`; both `0 failure(s)`.
- The existing cache test (`test_a_cached_state_equals_a_fresh_parse`, which compares all
  `JobState` fields via `_state_fields`) passes unchanged, proving the new fields survive the pickle.

### HP4 — README

**Why:** the JSON key list and the schema note are the contract's documentation, and the TUI summary
sentence is where a person learns what the row means.
**Depends on:** HP3.
**Files:** `README.md`.

**Do:**
1. In the `show --json` key list (README lines 95–106), add `hessian_done`, `hessian_total` after
   `freq_cycle`.
2. In the schema paragraph (README lines 110–112), after the sentence about schema 2, add: "schema 3
   added `hessian_done` and `hessian_total`: a numerical Hessian's displaced-geometry gradients
   started and its total, both `null` when no such Hessian is running."
   Do **not** touch line 92 (`{"schema": 2, ...}`): `test_the_docs_name_xtb_and_crest` pins that
   string, and it is the command document, not the report.
3. In the TUI section, where the summary's rows are described (around README lines 138–143), add one
   sentence: "While a numerical Hessian is being built, a `hessian` row shows `x/N gradients` and
   disappears when the frequency block prints the result."
4. Do not touch any `--help` block (no command or flag changes).

**If unsure:** if README's line numbers have moved, match on the surrounding text given here.
**Network:** none.

**Acceptance:**
- `test_the_docs_name_xtb_and_crest` passes unchanged (README still contains `"schema": 2`).
- `README.md` contains `hessian_done`, `hessian_total` in the key list and a `schema 3` sentence.
- `tests/test_orcamon.py`: **471** `pass`; `tests/test_monitor.py`: **364** `pass`; both `0 failure(s)`.

---

## Out of scope

1. A progress bar or any drawing in the convergence chart pane for a Hessian (the summary row is
   this plan).
2. xtb/CREST Hessian progress; only ORCA prints the per-displacement line (D5).
3. Any change to the status/attention flags, notifications, or `wait`/`ls` filters.
4. Guessing a frequency count (`3N-6`) from the displacement total; the label stays gradients.
5. Any new command or flag; `orcamon show` and the TUI summary carry it.
6. Reading ORCA's `.lastgrad`/`.lastscf` scratch files.

## Progress template

```markdown
# orcamon — a numerical Hessian's progress — Progress

Plan: `docs/plans/PLAN_ORCAMON_HESSIAN_PROGRESS.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| HP1 Parse the displaced-gradient progress | TODO | | | |
| HP2 Report and render it (schema 3) | TODO | | | |
| HP3 CLI and cache proof | TODO | | | |
| HP4 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 354 | 468 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
