# orcamon — TUI tweaks: convergence dot only, resizable side column (UW1–UW3)

**Written:** 2026-10-04. **Verified against:** `master` at `1bb0d42`
(`git status --porcelain` empty; `tui/app.py`, `tui/jobtree.py` and `tests/test_orcamon.py`
read; both suites run; the resize flow and column-width API probed in the headless driver).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_UI_TWEAKS_PROGRESS.md`.

Two small TUI corrections. The convergence plot should mark the displayed geometry only by
recolouring its dot red, with no vertical line adding clutter. The left side column (job list,
summary, chart) should be resizable with Alt+Left / Alt+Right so long job names stop being
clipped at 22 cells. The goal a deviation must still meet: the dot still marks exactly the
geometry the pane shows, and every name shown in the list is cut at the column's real width.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (354 `pass` lines) | ~1 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (463 `pass` lines) | ~80 s |

`test_orcamon.py` takes about 78 s, inside opencode's 120 s default; if it times out, ask for a
larger timeout. A task that changes only `tui/app.py` or `tests/test_orcamon.py` runs
`test_orcamon.py`; no task here touches `tests/test_monitor.py` or `src/orcamon/core/`, so
`test_monitor.py` is run for the UW1/UW2 acceptance as a regression guard. Neither suite starts
ORCA.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a value in § Facts is wrong in a way that changes a task's design (e.g. `event.key` for
  Alt+arrows is not `alt+left`/`alt+right`, or the DataTable column cannot be resized);
- an existing test's expected value other than the vline assertion in
  `test_the_chart_marks_the_point_it_selected` has to change;
- a fix would need `REPORT_SCHEMA`, the state/cache file or `orcamon view` output changed.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job (repo rule).
- Never edit `src/orcamon/core/` or `tests/test_monitor.py`: these are UI-only changes, and the
  core/CLI must stay standard-library-only.
- Never change `REPORT_SCHEMA`, the state/cache file, or what `orcamon view` publishes.
- Never `git push`; commit on `master` only.
- Do not add comments; match the dense explanatory style of the code being edited.

## Scope

**In scope:** removing the convergence selection vline; Alt+Left/Right resize of the `#side`
column with a matching job-column width and row rebuild; the `?` key-panel entry; the README key
text.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | Alt+Right widens the `#side` column, Alt+Left narrows it, 4 cells per press. | user, 2026-10-04 |
| D2 | Width clamped to `[24, 72]`, additionally capped so the geometry keeps >= 40 cells. Default stays 36. | user, 2026-10-04 |
| D3 | The width is session-only; it resets to 36 on launch. No state-file or view-contract change. | user, 2026-10-04 |
| D4 | The convergence plot keeps only the red braille dot on the displayed geometry; the red vline is removed. | user, 2026-10-04 |
| D5 | The job column's content width is `JOB_COL_WIDTH + (side_width - SIDE_WIDTH_DEFAULT)`, so each added side cell goes to the name (default 36 -> 22). | planner, 2026-10-04 |
| D6 | Tasks run UW1, UW2, UW3 in order; all commit to `master` with the plan's task ID in the message. | planner, 2026-10-04 |

## Facts (verified 2026-10-04)

- Repo `/home/madsr2d2/dev/orcamon`; interpreter `.venv/bin/python` (3.12); Textual 8.2.8,
  textual-plotext. `git status --porcelain` is empty at `1bb0d42`.
- `MonitorApp` lives in `src/orcamon/tui/app.py`. The side column is `Vertical(id="side")` in
  `compose` (`app.py:2078-2087`); its width is the CSS rule `#side { width: 36; }`
  (`app.py:1933`). `geometry` is `width: 1fr` (`app.py:1949`).
- Module constants near `app.py:75`: `JOB_COL_WIDTH = 22`, `STATUS_COL_WIDTH = 7`.
- `on_mount` adds the two columns with `table.add_column("job", width=JOB_COL_WIDTH, key="job")`
  and `table.add_column("status", width=STATUS_COL_WIDTH, key="status")` (`app.py:2103-2104`).
- `_rebuild_rows` (`app.py:2493-2513`) builds row text with
  `jobtree.build_rows(..., JOB_COL_WIDTH)` (`app.py:2503-2504`) and calls `table.add_row(row.text, ...)`.
- `jobtree.build_rows(labels, open_folders, width=40)` cuts each row text to `width` with a
  trailing `…` (`jobtree.py:105-136`). It is pure and exercised by `tests/test_monitor.py`.
- `ConvergencePlot.show_job` draws the selection at `app.py:301-308`: currently
  `self.plt.vline(xs[i], SELECTION_COLOR)` (`app.py:307`) and then
  `self.plt.scatter([xs[i]], [ys[i]], marker=POINT_MARKER, color=SELECTION_COLOR)`
  (`app.py:308`), with `POINT_MARKER = "braille"` and `SELECTION_COLOR = "red"` (`app.py:137-140`).
- `MonitorApp.BINDINGS` is at `app.py:1984-1992`; `KEY_PANEL` at `app.py:1824-1864` with groups
  `jobs`, `geometry`, `chart`, `app`. `KEY_PANEL_COLUMNS = (("jobs",), ("geometry",), ("chart", "app"))`
  (`app.py:1867`).
- Textual API: `table.columns[ColumnKey("job")].width = N` followed by `table.refresh()` re-lays
  that column out (probed: column-0 region width 24 -> 42). `ColumnKey` is imported from
  `textual.widgets.data_table`. `side.styles.width = N` reflows `#side` (probed: 36 -> 50).
  `self.size.width` is the screen width (probed: 200 at `run_test(size=(200, 55))`).
- Textual key events: `pilot.press("alt+right")` produces `event.key == "alt+right"`, and an App
  binding `("alt+right", "grow_side", ...)` fires `action_grow_side` while the `JobTree`
  (a `DataTable`) holds focus (probed). `JobTree` binds only unmodified `left`/`right`
  (`app.py:1771-1773`), so Alt+arrows reach the App.
- `tests/test_orcamon.py` runs only the tests named in its `__main__` list at the bottom; a test
  not in the list never runs. `_water_job(root, name)` builds a two-cycle three-atom job at
  `root/name` (`tests/test_orcamon.py:185-193`); a name with `/` builds a folder and a job.

## Conventions

- Tests use `check(text, condition, detail)` and print one line each; a new test is appended to
  the `__main__` list at the bottom of `tests/test_orcamon.py`. New test names must not collide
  with any top-level name in `tests/test_monitor.py`.
- Every test builds a synthetic tree with `_water_job` and never reads a real job.
- Anything that starts the TUI calls `app.run_test(...)`; tests set no real ORCA processes.
- Match the surrounding comment style; comments say why, not what.

---

# Phase 1 — The two corrections

### UW1 — Mark the displayed geometry with a red dot only

**Why:** `ConvergencePlot.show_job` draws a red vertical line through the selected point
(`app.py:307`) as well as recolouring the point's own dot (`app.py:308`). The user wants only the
recoloured dot; the line is clutter.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `ConvergencePlot.show_job`, delete the single line
   `self.plt.vline(xs[i], SELECTION_COLOR)` (currently `app.py:307`). Leave the following
   `self.plt.scatter([xs[i]], [ys[i]], marker=POINT_MARKER, color=SELECTION_COLOR)` unchanged.
2. Replace the comment at `app.py:303-306` so it no longer says "a red line through it and the
   dot itself red". It must still say the point is marked in the chart's own braille resolution
   and that the recoloured dot is drawn after the series so it is on top.
3. In `tests/test_orcamon.py`, rewrite `test_the_chart_marks_the_point_it_selected`
   (`tests/test_orcamon.py:1850-1893`):
   - keep the `vline` and `scatter` patches and the `select_point(cycle=1)` scrub;
   - delete the `vline = [args for args, _ in calls["vline"] ...]` list;
   - keep `marked` exactly as it is;
   - make the one `check(...)` assert `marked and not calls["vline"] and all(
     kw.get("marker") == POINT_MARKER for _, kw in calls["scatter"])`;
   - change the printed message to say the selection is a red braille dot and no vertical line.
   The test must still call `check` exactly once.

**If unsure:** if `calls["vline"]` is non-empty because textual-plotext calls `vline` internally
(rather than only the app), do not weaken the test: record the internal calls and assert no call
has `SELECTION_COLOR`, or report a deviation. Do not delete the patch.

**Acceptance:**
- `rg -n "plt\.vline" src/orcamon/tui/app.py` prints nothing.
- `rg -n "plt\.vline" tests/test_orcamon.py` still prints the patch line, and
  `rg -n "not calls\[\"vline\"\]" tests/test_orcamon.py` prints the assertion line.
- `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` last line is `0 failure(s)` and
  `test_the_chart_marks_the_point_it_selected` prints one `pass` line.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` last line is `0 failure(s)`.
- The only removed assertion in the test diff is the `vline and` term; the red-dot term remains.

---

### UW2 — Resize the side column with Alt+Left / Alt+Right

**Why:** the job column is fixed at 22 content cells (`app.py:75`, `app.py:2103`), so
`jobtree._cut` ends long names in `…`. Widening the `#side` column and the job column together
gives names room without touching the core.
**Depends on:** UW1.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Near `app.py:75`, add constants:
   ```python
   SIDE_WIDTH_DEFAULT = 36
   SIDE_WIDTH_MIN = 24
   SIDE_WIDTH_MAX = 72
   SIDE_WIDTH_STEP = 4
   GEOMETRY_MIN_WIDTH = 40
   ```
   Keep `JOB_COL_WIDTH = 22` and `STATUS_COL_WIDTH = 7` as they are.
2. Add to `MonitorApp.BINDINGS` (`app.py:1984`):
   ```python
   ("alt+left", "shrink_side", "Narrow side"),
   ("alt+right", "grow_side", "Widen side"),
   ```
3. In `MonitorApp.__init__` (anywhere near `self.maximized = False`, `app.py:2043`) add
   `self.side_width = SIDE_WIDTH_DEFAULT`.
4. Add a method:
   ```python
   def _job_col_width(self) -> int:
       return JOB_COL_WIDTH + (self.side_width - SIDE_WIDTH_DEFAULT)
   ```
5. Add method `_set_side_width(self, width: int) -> None`:
   - `limit = max(SIDE_WIDTH_MIN, min(SIDE_WIDTH_MAX, self.size.width - GEOMETRY_MIN_WIDTH))`
   - `width = max(SIDE_WIDTH_MIN, min(width, limit))`
   - return immediately if `width == self.side_width`
   - `self.side_width = width`
   - `side = self.query_one("#side"); side.styles.width = width`
   - `table = self.query_one("#job_table", JobTree)`;
     `table.columns[ColumnKey("job")].width = self._job_col_width()`; `table.refresh()`
   - `self._rebuild_rows()`
6. Add `action_grow_side` and `action_shrink_side` calling
   `self._set_side_width(self.side_width + SIDE_WIDTH_STEP)` and `... - SIDE_WIDTH_STEP`.
7. In `_rebuild_rows` (`app.py:2503-2504`) pass `self._job_col_width()` instead of
   `JOB_COL_WIDTH` to `jobtree.build_rows`.
8. Extend the import at `app.py:20` to
   `from textual.widgets.data_table import CellDoesNotExist, ColumnKey, RowDoesNotExist`.
9. Add to `KEY_PANEL["app"]` (`app.py:1855-1863`) an entry whose actions are exactly
   `("shrink_side", "grow_side")`, e.g. `("⌥← →", ("shrink_side", "grow_side"), "side width")`.
10. Add `test_the_side_column_resizes` to `tests/test_orcamon.py` (and to the `__main__` list
    near `test_the_geometry_gets_the_screen`). In it: build `_water_job(root,
    "long_label_directory/task")`, `run_test(size=(200, 55))`, wait until every job is parsed,
    then focus `#job_table` and check with `check(...)`:
    - at launch `side.region.width == 36`, `table.columns[ColumnKey("job")].width == 22`, and the
      folder row's text ends with `"…"` (`[r for r in app._rows if r.folder ==
      "long_label_directory"][0].text`);
    - after one `pilot.press("alt+right")` (pause ~0.1 s for layout), `side.region.width == 40`,
      job column width `== 26`, and that folder row's text `== "▾ long_label_directory/"` (no `…`);
    - after one `pilot.press("alt+left")`, `side.region.width == 36` again;
    - after ten `pilot.press("alt+left")`, `side.region.width == SIDE_WIDTH_MIN` (24);
    - after thirty `pilot.press("alt+right")`, `side.region.width == 72` (the max: `min(72,
      200 - 40)`) and job column width `== 58`.
    Import `SIDE_WIDTH_MIN` from `orcamon.tui.app` and `ColumnKey` from
    `textual.widgets.data_table`.

**If unsure:** if `alt+left`/`alt+right` do not fire `action_shrink_side`/`action_grow_side`
while the table has focus, stop: a Fact is wrong. If `side.styles.width` does not reflow in the
headless driver, fall back to setting the width in `on_mount`/`_set_side_width` via
`side.styles.width` plus `side.refresh(layout=True)` and record the deviation. If the exact
folder text differs because the fixture labels merge, assert only the ellipsis property
(`"…" in text` at 22, `"…" not in text` at 26) and record the deviation.

**Acceptance:**
- `rg -n "alt\+left|alt\+right" src/orcamon/tui/app.py` prints the two `BINDINGS` lines.
- `rg -n "shrink_side|grow_side" src/orcamon/tui/app.py` prints the two bindings, the two
  `action_` methods and the `KEY_PANEL` entry.
- `test_the_side_column_resizes` prints `pass` (5 checks, values as hand-derived above:
  36/22 -> 40/26 -> 36 -> 24 -> 72/58).
- `test_the_key_panel_is_compact_and_complete` still passes (its action set now includes
  `shrink_side` and `grow_side`, and the box stays <= 100x26).
- `test_the_geometry_gets_the_screen` still passes unchanged (default 36, geometry 164 at
  size 200).
- `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` last line is `0 failure(s)`.
- `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` last line is `0 failure(s)`.

---

### UW3 — Document the resize keys in the README

**Why:** README's TUI section lists every key (`README.md:185-187`) and describes the side
column (`README.md:134-141`); the new Alt+Left/Right keys must appear there.
**Depends on:** UW2.
**Files:** `README.md`.

**Do:**
1. In the screen paragraph (`README.md:134-141`), after the sentence about `S`, `C` and `m`,
   add one sentence: the side column's width is changed with Alt+Left and Alt+Right (24 to 72
   cells, reset each launch).
2. In the Keys sentence (`README.md:185-187`), after "`m` maximize the geometry", add
   "`alt+←`/`alt+→` narrow or widen the side column". Use the same `←`/`→` arrows already used
   for the chart and geometry keys.

**If unsure:** if the README uses different arrow glyphs in that sentence, match them.

**Acceptance:**
- `rg -n "alt\+|Alt\+" README.md` prints at least the new key line mentioning the side column.
- `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` last line is `0 failure(s)` (the README
  checks `test_the_docs_name_xtb_and_crest` and `test_the_skill_examples_run` stay green; no
  `--help` block changes because no CLI flag changes).
- The diff touches only `README.md`.

---

## Out of scope

1. Persisting the side width across restarts (the state/cache file and `orcamon view` contract).
2. Mouse-drag resizing of the divider, or a configurable default width.
3. Changing the default width (36), the chart height (10) or the summary max-height.
4. Any change to `src/orcamon/core/`, `src/orcamon/cli/`, the shipped skill, `REPORT_SCHEMA` or
   `tests/test_monitor.py`.
5. A `?`-panel change beyond the one new row.

## Progress template

```markdown
# TUI tweaks (UW1–UW3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_UI_TWEAKS.md`. Branch `master` from `master` (`1bb0d42`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UW1 convergence dot only | TODO | | | |
| UW2 resizable side column | TODO | | | |
| UW3 README keys | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (354 pass) | 0 failure(s) (463 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
