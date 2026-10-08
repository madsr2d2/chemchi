# orcamon — Panel polish: no regions row, resources always, calmer jobs scrollbars (PP1–PP2)

**Written:** 2026-10-08. **Verified against:** `master` at `984bc95` (`git status --porcelain`
empty; both suites run: 539 and 914 passes; `core/report.py` `summary_lines`/`build_report`,
`tui/app.py` `MonitorApp.CSS`/`JobTree`, Textual 8.2.8's `Widget._refresh_scrollbars` and
`ScrollBar.render`, the tests that pin the summary rows, the default-theme colour variables, and
a headless TUI run with 1 and 40 jobs).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_PANEL_POLISH_PROGRESS.md` (template at the end).

Two changes to the Textual TUI. First, the summary pane stops printing the `regions` row (the
`QM` row already states the QM atom count) and starts printing the `procs`/`threads` resources
row for every job whose input was read, not only before the job has run. Second, the jobs panel
loses its horizontal scrollbar and its vertical scrollbar track stops being painted the theme's
near-black, taking the pane's own background instead. The goal a deviation must still meet: the
JSON `regions` key, `orcamon show` and the CLI's `regions` line are untouched, every summary
fact stays on one labelled row, and the jobs panel still scrolls vertically.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (539 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (914 `pass` lines) | ~135 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout (it
exceeds opencode's default 120 s). Every task runs both suites. Neither suite starts ORCA or
reads real jobs. PP1 adds no test (counts stay 539/914); PP2 adds one (orcamon becomes 915).

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design (`overflow-x: hidden` does
  not hide the horizontal scrollbar in the installed Textual, or the scrollbar's colour does not
  come from the parent's `scrollbar-background`);
- an existing test's expected value has to change other than the ones PP1 names
  (`test_the_summary_shows_the_input`, `test_summary_rows_wrap_under_their_value`) or the new
  `test_the_jobs_panel_scrollbars` PP2 writes;
- a change would need `REPORT_SCHEMA` or a JSON key changed;
- at `(120, 40)` with 40 jobs the vertical scrollbar does not appear, so the new test cannot
  show the horizontal one being suppressed.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never change the CLI's `regions` output (`cli/commands.py:2771`, `:2794-2795`) or
  `orcamon show`'s `report_lines`; only `summary_lines` changes.
- Never set `scrollbar-color` (the thumb keeps its theme colour) and never change the
  `#geometry` block in PP2.
- Never define the same top-level name in both test files; never loosen, delete or skip an
  assertion other than the ones a task names; never `git push`.
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/`.

## Scope

**In scope:** the `regions` and resources rows of `core/report.py::summary_lines` and the tests
and README text that name them; `overflow-x` and the scrollbar background of `#job_table` in
`tui/app.py::MonitorApp.CSS`; one new TUI test.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | Remove the TUI summary's `regions` row entirely. | user, 2026-10-08 |
| D2 | Show the resources row (`procs`, or `threads` for xtb/CREST) for every job whose input was read, in its current position and format, not only for a not-run job. | user, 2026-10-08 |
| D3 | Hide the jobs panel's horizontal scrollbar with `overflow-x: hidden`; the vertical scrollbar stays. | planner, 2026-10-08 (user asked for the horizontal bar's removal) |
| D4 | The jobs panel's scrollbar track becomes `$surface` (base, hover, active); the thumb keeps its theme colour. | planner, 2026-10-08 (user asked the background to match the geometry pane) |
| D5 | PP1 then PP2, one commit each on `master` with its task ID in the message. | planner, 2026-10-08 |

## Facts (verified 2026-10-08)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8;
the default theme is `tokyo-night`, set in `tui/app.py` `__init__` (`app.py:2503`). Baseline
suites (measured): monitor `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` → `0 failure(s)`,
539 pass, 1.5 s; orcamon `… tests/test_orcamon.py` → `0 failure(s)`, 914 pass, 135 s.

**The summary rows** (`core/report.py::summary_lines`, `report.py:471-620`):
- the `regions` row is `report.py:537-539`, keyed on the private `report._regions`
  (`report.py:125`, filled in `build_report` at `report.py:169-176` and `:241`), emitted only
  for a multilayer (`%qmmm`) input;
- the `QM` row (`report.py:530-535`) shows `n_qm_atoms` and the high-level charge/mult, for a
  multilayer input only;
- the resources row is inside `if status is Status.NOT_RUN:` (`report.py:540-548`); `_resources`
  is built at `report.py:179-185` as `"{nprocs} · {maxcore_mb} MB/core"` for ORCA with
  `%maxcore`, `"{nprocs}"` otherwise, with the label `procs` for ORCA and `threads` otherwise.
- *Measured* (`DIMER_QMXTB_INP`, `tests/test_monitor.py:364-387`): a not-run job's
  `summary_lines` keys are `['status','run','level','system','QM','regions','frozen','coords','procs']`;
  after writing an empty `job.out` and refreshing the status is `running` and the keys are
  `['status','run','level','system','QM','regions']` — so `procs` currently disappears once a
  log exists. The not-run `render_summary_plain` is the 9 lines quoted in PP1's acceptance.
- `summary_lines` feeds only the TUI and its two test renderers. `orcamon show` uses
  `report_lines` (`report.py:253+`), whose resource text is `report.py:320-322`; the CLI's
  `regions` line is `cli/commands.py:2794-2795` and its JSON `regions` key is
  `cli/commands.py:2771` — none of these change. `_regions` is a `_`-prefixed field dropped by
  `to_dict`, so `REPORT_SCHEMA` does not move.
- *Grep* `grep -rn "regions" tests/`: the only summary expectations are the literal at
  `tests/test_monitor.py:3295` and the keys assertion at `tests/test_monitor.py:3306-3307`;
  `grep -n "regions" tests/test_orcamon.py` finds the label tuple at `tests/test_orcamon.py:2729`.
  `test_a_crest_job_shows_its_threads` (`tests/test_monitor.py:4993`) expects `coords` then
  `threads`, the order PP1 preserves.

**The jobs-panel scrollbars** (Textual 8.2.8):
- `MonitorApp.CSS` is `tui/app.py:2415-2468`; the `#job_table` block is `tui/app.py:2421-2434`.
- `Widget._refresh_scrollbars` (`textual/widget.py:2078-2137`) sets
  `show_horizontal_scrollbar = False` when `overflow_x == "hidden"` (`:2090-2091`) and only
  recomputes it while `overflow_x == "auto"` (`:2114-2117`); the vertical bar is unaffected.
- `ScrollBar.render()` (Textual 8.2.8) paints with the *parent's* `scrollbar_background`,
  `scrollbar_background_hover`/`_active` and `scrollbar_color`.
- *Measured theme values*: default `tokyo-night` `surface` `#24283B` `(36, 40, 59)`,
  `scrollbar-background` `#070817`; `textual-dark` `surface` `#1E1E1E`, `scrollbar-background`
  `#000000`.
- *Measured cause and fix* (headless, `size=(120, 40)`, text graphics): 1 job → container
  `34×20`, virtual `33×3`, `show_horizontal_scrollbar False`, `show_vertical_scrollbar False`;
  40 jobs → container `34×20`, virtual `33×81`, `show_horizontal_scrollbar True` and
  `show_vertical_scrollbar True` (the vertical bar drops the usable width to `32 < 33`). With
  `#job_table { overflow-x: hidden; scrollbar-background: $surface; scrollbar-background-hover:
  $surface; scrollbar-background-active: $surface; }` added: `overflow hidden/auto`,
  `show_horizontal_scrollbar False`, `show_vertical_scrollbar True`,
  `styles.scrollbar_background == surface == geometry.background_colors[0] == (36, 40, 59)`,
  hover and active the same, and `styles.scrollbar_color` unchanged `(79, 66, 112)`.
- The TUI tests drive the app with `async with app.run_test(size=...)` and a wait loop such as
  the one at `tests/test_orcamon.py:1603-1607`; `_water_job(root, name=...)` is
  `tests/test_orcamon.py:195`.

## Conventions

- The core and the CLI are standard library only at module level; Textual belongs to `tui/`.
- Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
  bottom of each test file; a test not in that list never runs.
- Never define the same top-level name in both test files; a fixture both need lives in
  `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.
- The core keeps Rich style words (`red`, `green`, …); the TUI themes them. Do not colour the
  new row in the core.
- Line numbers are as of the base commit and are given beside a name or a quoted line; an
  earlier task may move them.

---

# Phase 1 — The summary pane

### PP1 — Drop the regions row and always show the resources row

**Why:** the `regions` row (`report.py:537-539`) repeats the QM atom count the `QM` row already
shows (user decision D1), and the resources row (`report.py:546-548`) is hidden as soon as a log
exists, so the input's `%pal`/`%maxcore` request is invisible for running and finished jobs
(measured keys in § Facts; D2).

**Depends on:** none.
**Files:** `src/orcamon/core/report.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`,
`README.md`.

**Do:**
1. In `core/report.py::summary_lines`, delete the `if report._regions:` block
   (`report.py:537-539`). Change nothing else about `_regions` or `build_report` (the field
   stays; it is private and not in the JSON contract).
2. Hoist the resources row out of the not-run guard so it is emitted for every job whose input
   was read, in the same position it had. Keep `if status is Status.NOT_RUN:` around the
   `frozen` and `coords` rows only, then, at the same indent as that `if`, put:
   ```python
   if report._resources:
       label = "procs" if report.program == "orca" else "threads"
       lines.append(row(label, [(report._resources, None)]))
   ```
3. Update `summary_lines`'s docstring, which says resources are left out, to say the resources
   row is shown whenever the input set them.
4. `tests/test_monitor.py::test_the_summary_shows_the_input` (`test_monitor.py:3280`): change
   `expected` to the 8 lines in the acceptance below, and change the second check to
   `"procs" in keys and "regions" not in keys and not {"frozen", "coords"} & set(keys)` (and its
   message), so the check is that a log no longer removes the resources row.
5. `tests/test_orcamon.py::test_summary_rows_wrap_under_their_value` (`test_orcamon.py:2704`):
   remove `"regions"` from the `labels` tuple (`test_orcamon.py:2729`).
6. `README.md`: in the TUI bullet (`README.md:164-166`), replace
   `system and QM region, the reaction path (IRC, NEB)` with
   `system and QM region, the resources the input asks for (procs, or threads for xtb/CREST), the reaction path (IRC, NEB)`.
   No other README text changes.

**If unsure:** if hoisting the row changes the not-run line order (it must stay `frozen`,
`coords`, `procs`), place the resources block immediately after the `frozen`/`coords` block at
the same indent and say so as a deviation.

**Acceptance:**
- For the not-run `DIMER_QMXTB_INP` job, `render_summary_plain(build_report(job))` equals
  exactly:
  ```
  status   not run · -
  run      Opt
  level    QM/XTB · B97-3c
  system   6 atoms · charge 0 · singlet
  QM       3 atoms · charge 0 · singlet
  frozen   3 atoms
  coords   xyz
  procs    4 · 2000 MB/core
  ```
- After writing an empty `job.out` and refreshing (status `running`),
  `[key for key, _ in summary_lines(build_report(job))]` contains `procs` and not `regions`, and
  contains neither `frozen` nor `coords` (this is the updated second check in
  `test_the_summary_shows_the_input`).
- `test_the_summary_rows`, `test_a_crest_job_shows_its_threads`,
  `test_a_scan_summary_names_the_step_not_the_cycle`, `test_the_summary_shows_the_input` and
  `test_summary_rows_wrap_under_their_value` pass unchanged in value except as named above.
- `grep -n "resources the input asks for" README.md` prints the updated line.
- Both suites `0 failure(s)` (monitor 539, orcamon 914).

---

# Phase 2 — The jobs panel scrollbars

### PP2 — Hide the horizontal scrollbar and blend the vertical one

**Why:** measured (§ Facts) that once the list shows the vertical scrollbar, Textual also turns
on the horizontal one (virtual width 33 > usable 32), which the person resizes away with `<`/`>`
(D3); and the scrollbar track is painted `$scrollbar-background` (`#070817` on the default
theme) against the pane's `$surface` (`#24283B`), the near-black they see (D4).

**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `MonitorApp.CSS`'s `#job_table` block (`tui/app.py:2421-2434`), keep `height`, `border`
   and `border-title-color`, and add `overflow-x: hidden;`, `scrollbar-background: $surface;`,
   `scrollbar-background-hover: $surface;`, `scrollbar-background-active: $surface;`. Do not set
   `scrollbar-color` and do not touch the `#geometry` block.
2. Add `test_the_jobs_panel_scrollbars` to `tests/test_orcamon.py` near the other TUI tests and
   add its name to the explicit run list under `if __name__ == "__main__":` at the bottom of the
   file, beside the other `test_…()` calls, before the final `print(...)` / `raise SystemExit`.
3. The test: build a temporary tree of 40 jobs with `_water_job(root, name=f"j{i:02d}")`
   (`_water_job` in `tests/test_orcamon.py`), then run
   `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")` inside
   `async with app.run_test(size=(120, 40)) as pilot:`, wait until `app.jobs and all(job.parsed
   for job in app.jobs)` with a 5 s deadline and `await pilot.pause(0.05)`, and query
   `table = app.query_one("#job_table")`. Import `Color` from `textual.color` inside the test.

**If unsure:** if the vertical scrollbar is off at `(120, 40)` with 40 jobs, use 60 jobs or a
shorter height, because the point is to have the vertical bar on when the horizontal one is
checked; if `textual.color.Color` is unavailable, compare
`table.styles.scrollbar_background.hex.lower()` with `app.theme_variables["surface"].lower()`.

**Acceptance (`test_the_jobs_panel_scrollbars`, headless, `(120, 40)`, 40 jobs):**
- `table.styles.overflow_x == "hidden"` and `table.styles.overflow_y == "auto"`.
- `table.show_horizontal_scrollbar is False` and `table.show_vertical_scrollbar is True`.
- For each of `scrollbar_background`, `scrollbar_background_hover`, `scrollbar_background_active`,
  `getattr(table.styles, name).rgb == Color.parse(app.theme_variables["surface"]).rgb`.
- `table.styles.scrollbar_background.rgb == app.query_one("#geometry").background_colors[0].rgb`.
- Both suites `0 failure(s)` (monitor 539, orcamon 915).

---

## Out of scope

1. `orcamon show` and the CLI's `regions` line and JSON `regions` key (unchanged).
2. The chart, `#summary` and the geometry pane's own scrolling or scrollbars.
3. Showing the runtime processor count parsed from a log (only the input's request is shown).
4. Restyling the scrollbar thumb (`scrollbar-color`) or making the scrollbar background
   theme-dependent beyond `$surface`.
5. The side-column width behaviour and the `<`/`>` keys.

## Progress template

```markdown
# Panel polish (PP1–PP2) — Progress

Plan: `docs/plans/PLAN_ORCAMON_PANEL_POLISH.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PP1 drop regions, always show resources | TODO | | | |
| PP2 jobs panel scrollbars | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (914 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
