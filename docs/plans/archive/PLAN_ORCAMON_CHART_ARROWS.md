# orcamon — the chart's arrow keys follow what is plotted (CA1–CA1)

**Written:** 2026-10-08. **Verified against:** `master` at `2daf00e` (`git status --porcelain`
empty; both suites run: 539 and 915 passes; the chart's `_series`/`show_job`/`_select` code, the
scan parser, the existing scrub tests, and a headless probe of a decreasing-coordinate scan).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_CHART_ARROWS_PROGRESS.md` (template at the end).

In the TUI convergence chart, `left`/`right` currently step by the point's *series* index (scan
step, cycle, image), while the horizontal axis is each point's plotted *x* (the scanned
coordinate, the cycle, the point number). When the x values do not increase along the series —
a relaxed scan whose scanned coordinate falls, or an ORCA-DOCKER pose set whose x is ORCA's pose
number — the ring moves the opposite way on screen from the arrow. This plan makes the two arrow
actions pick the point immediately left or right *on the chart* instead. **The goal a deviation
must still meet:** pressing `right` moves the ring to the next dot to its right on the plotted
axis and `left` to the next dot on its left, for every chart mode; `end`, following, the dE
baseline and `orcamon focus` keep the series (step/cycle) meaning they have today.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (539 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (915 `pass` lines) | ~135 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout (it
exceeds opencode's default 120 s). The one task runs both suites. CA1 adds one test with seven
`check` calls, so the orcamon suite becomes 922 `pass`; the monitor suite stays 539.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- the decreasing-scan probe below does not give `scan_values {1: 2.0, 2: 1.5, 3: 1.0}` and the
  left-to-right index order `[2, 1, 0]` (report the measured values);
- the new test's expected scan steps differ from those CA1 writes (report the measured sequence;
  do not change the expected values to match the implementation);
- an existing test fails and the fix would mean changing its assertion, expected value or
  tolerance (the only test text change allowed is the docker check's message, D5);
- a change would need `REPORT_SCHEMA`, a JSON key, the plot's x-axis values, or a new import.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never change `end`/`select_latest`, `a`/`toggle_all_cycles`, `select_point`, `_place_selection`,
  `_select`'s following rule, the plotted `xs`, the dE baseline, or the BINDINGS action names.
- Never loosen, delete or skip an assertion other than the docker check's *message* (D5); never
  define the same top-level name in both test files.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files this task lists, by path.
  Never `git push`.
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/`; CA1 touches `src/orcamon/tui/` only.

## Scope

**In scope:** `src/orcamon/tui/app.py::ConvergencePlot`'s two arrow actions (a plotted-x ordering
of the points), the class docstring, and one new TUI test plus the reworded docker check message.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The arrow actions move the ring to the point immediately left/right on the chart, ordered by each point's plotted x with series-index ties; not by series index. | user, 2026-10-08 |
| D2 | `end` (and following) still anchors on the newest series point, i.e. the last index — which for a falling scan coordinate is the leftmost dot. That is deliberate and unchanged. | user, 2026-10-08 |
| D3 | The plot's x-axis is not flipped and no mode's x values change; only which point an arrow picks changes. | planner, 2026-10-08 |
| D4 | `select_point` (the `orcamon focus --step/--cycle/--point` path), the dE baseline, `a` and the BINDINGS action names are untouched. | planner, 2026-10-08 |
| D5 | `test_the_tui_scrubs_docker_poses`'s check *message* is reworded from "in file order" to "to the right"; its assertion (`structure 3`) is unchanged and still holds. | planner, 2026-10-08 |
| D6 | One task, one commit on `master` with the task ID in the message. | planner, 2026-10-08 |

## Facts (verified 2026-10-08)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` 3.12.3; Textual 8.2.8.
Baseline suites (measured): monitor `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` →
`0 failure(s)`, 539 pass, ~1.5 s; orcamon `… tests/test_orcamon.py` → `0 failure(s)`, 915 pass,
~135 s.

**The chart and its actions** (`src/orcamon/tui/app.py`):
- `ConvergencePlot` at `app.py:164`; `BINDINGS` at `app.py:181-186` maps `left`→`select_prev`,
  `right`→`select_next`, `end`→`select_latest`, `a`→`toggle_all_cycles`.
- `_series(job)` at `app.py:210` chooses the points: `scf` (no selector), a path kind
  (`irc`/`neb`/`ensemble`/`docker`; `PATH_MODES` at `app.py:161`), `scan`, `all`, or `opt`.
- `show_job` at `app.py:244` computes, per point, the plotted x: `xs = [p.index for p in points]`
  for the path modes (`app.py:282`); for scan, `state.scan_values[p.scan_step]` when every step
  has one, else `p.scan_step` (`app.py:302`, `:305`); `list(range(1, len(points) + 1))` for
  all-cycles (`app.py:310`); `[p.cycle for p in points]` for opt (`app.py:314`). SCF sets
  `selected_index = None` (`app.py:270`) and has no selector.
- `_place_selection` (`app.py:334`): while following, `selected_index = len(self._points) - 1`
  (`app.py:358`), the newest series point. `_select` (`app.py:381`) sets
  `_following_latest = index == len(self._points) - 1` (`app.py:389`).
- `selected_point` (`app.py:361`) returns `None` while following in non-path modes (`app.py:371`).
- `action_select_prev` (`app.py:408`) is `self._select(max(0, self.selected_index - 1))` and
  `action_select_next` (`app.py:414`) is `self._select(min(len(self._points) - 1,
  self.selected_index + 1))`: both step by series index.
- The x of every point comes from `GeometryPoint` (`core/parser.py:268`, fields `scan_step`,
  `cycle`) or a path `PathPoint.index`. `JobState.scan_values`/`scan_label`
  (`core/parser.py:353-354`) are filled only for a one-parameter scan, in
  `core/parser.py:806-808` (`_SCAN_VALUE_RE`).

**Measured — the reversal.** A headless probe on
`_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)])` (a falling scanned coordinate) gives
`state.scan_values == {1: 2.0, 2: 1.5, 3: 1.0}`, points in step order `1, 2, 3`, plotted x
`[2.0, 1.5, 1.0]`. So the newest step (step 3, selected while following) is the *leftmost* dot,
and today's `left` (index − 1) moves from step 3 to step 2 — to the **right** on screen. That is
the reported reversal. Ordering the indices left→right by `(x, index)` gives `[2, 1, 0]`.

**The other modes already satisfy D1.** For an optimization the x is the cycle, for a path the
signed/ordinal point index, for all-cycles `1..n` and for an ensemble the conformer number, so
series order already equals screen order. Existing tests that must keep passing:
`test_the_tui_scrubs_a_path` (`tests/test_orcamon.py:1985`, right→IRC forward 0, left→IRC
backward 0), `test_the_tui_scrubs_an_ensemble` (`:9511`, right→conformer 2),
`test_the_tui_tells_the_agent_what_it_shows` (`:4069`, left→cycle 1), and
`test_the_chart_marks_the_point_it_selected` (`:2906`, uses `select_point`, not arrows).

**The one non-monotonic existing fixture.** ORCA-DOCKER's x is ORCA's pose number, not file
order: `_docker_job` (`tests/test_orcamon.py:722-753`) writes poses numbered `2, 3, 1` in file
order, so `xs == [2, 3, 1]`. `test_the_tui_scrubs_docker_poses` (`:9559`) follows on structure 2
(index 0, x 2) and asserts right→structure 3 (`:9585`); the next-greater x after 2 is 3, so the
assertion still holds after the fix. Only the check message "in file order" (`:9585`) is wrong
under D1 and is reworded (D5).

**Grep.** `rg -n "select_prev|select_next" src tests` finds only `app.py:182,183,408,414,2268`
(BINDINGS, the two actions, the `KEY_PANEL` row `("← →", ("select_prev", "select_next"),
"prev / next")` at `app.py:2268`). No code or test calls the actions by name; tests drive them
with `pilot.press("left"/"right")`. `README.md:236,396` say "left/right scrub through
geometries", which stays true and is not changed.

**Test runner.** Both suites run the tests from the explicit list under
`if __name__ == "__main__":` (`tests/test_orcamon.py:11708`); a test not listed there never runs.
The `_scan` fixture is `tests/test_orcamon.py:179`; `_water_job` is `:195`.

## Conventions

- Match the surrounding code: one-line comments only where the reason is not obvious; docstrings
  say WHY. Do not add comments that restate the code.
- Tests are plain functions using `check(label, ok, detail="")`; a new test is added to the
  explicit run list at the bottom of `tests/test_orcamon.py`.
- Never define the same top-level name in both test files.
- Expected values are the hand-derived ones in this plan, never copied from a run.
- Line numbers are as of the base commit and are given beside a name or a quoted line.
- No network access.

---

# Phase 1 — Order the ring by what is plotted

### CA1 — Pick the neighbouring dot by its plotted x

**Why:** `action_select_prev`/`action_select_next` (`app.py:408`, `:414`) step by series index
while the axis is the plotted x, so on a falling-coordinate scan (measured: x `[2.0, 1.5, 1.0]`,
newest = leftmost) `left` moves the ring right and `right` moves it nowhere useful. The user
asked for the arrows to follow the graph (D1).

**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `ConvergencePlot.__init__` (`app.py:188`), beside `self._points: list = []`
   (`app.py:191`), add:
   ```python
   # The plotted x of each point, aligned with `_points`, for the arrow order.
   self._xs: list = []
   ```
2. In `show_job` (`app.py:244`), keep `self._xs` aligned with `self._points` everywhere the
   points are set:
   - in the `if job is None:` block (after `self._points = []`, `app.py:259`), add
     `self._xs = []`;
   - after `self._points = points` (`app.py:268`), add `self._xs = []`;
   - in the non-SCF branch, after the if/else that sets `xs` and just before
     `self.plt.ylabel("dE (kJ/mol)")` (`app.py:317`), add `self._xs = xs`. This covers both the
     path-mode branch and the scan/all/opt branches, since every one of them has set `xs`.
   Change nothing else in `show_job` (SCF keeps no selector, so its empty `_xs` is never read).
3. Replace the two action methods (`app.py:408-417`) with a plotted-x step; keep the method
   names and their BINDINGS entries:
   ```python
   def _visual_order(self) -> list:
       """The points left to right on the chart, by the x each is plotted at
       (series order breaks a tie), so the arrows follow the picture."""
       return sorted(range(len(self._points)), key=lambda i: (self._xs[i], i))

   def _step_visually(self, delta: int) -> None:
       if self.selected_index is None or len(self._points) <= 1:
           return
       order = self._visual_order()
       position = order.index(self.selected_index)
       target = position + delta
       if 0 <= target < len(order):
           self._select(order[target])

   def action_select_prev(self) -> None:
       self._step_visually(-1)

   def action_select_next(self) -> None:
       self._step_visually(1)
   ```
   Do not set `_following_latest` directly: `_select` (`app.py:381`) already sets it from the
   selected index, which is what makes `end`/following (D2) and the geometry pane follow the
   chosen point.
4. Extend the class docstring paragraph at `app.py:175-178`: after the sentence about left/right
   scrubbing, say the ring moves to the point immediately left or right *on the chart* (ordered
   by the plotted x), so the arrows follow the graph even when the scanned coordinate falls, and
   that `end` still returns to the newest point.
5. In `tests/test_orcamon.py::test_the_tui_scrubs_docker_poses`, change only the check message at
   `:9585` from `"right walks the pane to the next pose in file order"` to
   `"right walks the pane to the next pose to the right"`; the assertion
   `title().endswith("· structure 3")` is unchanged (D5).
6. Add this test after `test_the_tui_scrubs_a_path` (after `tests/test_orcamon.py:2029`) and add
   `test_the_chart_arrows_follow_the_plotted_x()` to the `__main__` list right after
   `test_the_tui_scrubs_a_path()` (`:11746`):
   ```python
   def test_the_chart_arrows_follow_the_plotted_x():
       print("\nthe chart's arrows move the ring to the dot left or right on screen, not by step")
       import asyncio
       import tempfile
       import time as _time
       from pathlib import Path

       from orcamon.tui.app import MonitorApp

       async def drive(root):
           app = MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")
           async with app.run_test(size=(180, 50)) as pilot:
               chart = app.query_one("#chart")
               deadline = _time.monotonic() + 5
               while not (app.jobs and all(j.parsed for j in app.jobs)
                          and chart._points) and _time.monotonic() < deadline:
                   await pilot.pause(0.05)

               def step():
                   point = chart.selected_point()
                   return None if point is None else point.scan_step

               check("the chart is the scan profile, one dot per step",
                     chart._mode == "scan" and len(chart._points) == 3,
                     f"{chart._mode} {len(chart._points)}")
               check("following starts on the newest step (step 3)",
                     chart.following and chart.selected_index == 2,
                     f"{chart.following} {chart.selected_index}")

               chart.focus()
               await pilot.press("right")
               await pilot.pause(0.2)
               check("right moves to the dot to its right, step 2 (the coordinate falls)",
                     step() == 2, f"{step()}")
               await pilot.press("right")
               await pilot.pause(0.2)
               check("right again moves to step 1, the rightmost dot",
                     step() == 1, f"{step()}")
               await pilot.press("right")
               await pilot.pause(0.2)
               check("right at the rightmost dot stays on step 1",
                     step() == 1, f"{step()}")
               await pilot.press("left")
               await pilot.pause(0.2)
               check("left moves back to step 2", step() == 2, f"{step()}")

               await pilot.press("end")
               await pilot.pause(0.2)
               await pilot.press("left")
               await pilot.pause(0.2)
               check("end follows the newest step again and left there does not move",
                     chart.following and chart.selected_index == 2,
                     f"{chart.following} {chart.selected_index}")

       with tempfile.TemporaryDirectory() as tmp:
           root = Path(tmp)
           d = root / "scan"
           d.mkdir(parents=True)
           (d / "job.inp").write_text("! B97-3c Scan\n%maxcore 1000\n* xyz 0 1\n"
                                      "O 0 0 0\nH 0.9 0 0\n*\n")
           (d / "job.out").write_text(_scan([(2.0, -80.0), (1.5, -80.1), (1.0, -80.2)]))
           asyncio.run(drive(root))
   ```
   The three steps decrease `2.0 → 1.5 → 1.0`, so the left-to-right order is steps `3, 2, 1`
   (indices `2, 1, 0`) and the seven expected values above are the hand-derived ones.
7. Run both verification commands.

**If unsure:** if `chart.selected_point()` is unexpectedly not `None` on the first two checks
for a non-path mode, keep the assertions on `chart.selected_index` and
`chart._points[chart.selected_index].scan_step` instead of `selected_point()`, and report the
change; the expected indices (2, then 2 after the first right, 1, 1, 2, and 2 while following)
do not change.

**Acceptance:**
- `test_the_chart_arrows_follow_the_plotted_x` passes all seven checks; its steps are exactly
  `right → 2, right → 1, right → 1, left → 2, end → following at 3, left there → still following`.
- `test_the_tui_scrubs_a_path`, `test_the_tui_scrubs_an_ensemble`,
  `test_the_tui_scrubs_docker_poses`, `test_the_tui_tells_the_agent_what_it_shows` and
  `test_the_chart_marks_the_point_it_selected` pass, with no change to any assertion or expected
  value (the docker check's message excepted, D5).
- `git diff HEAD -- '*test*'` shows one added test and the one reworded message; no other test
  assertion, value or tolerance changed.
- monitor suite: 539 `pass`, last line `0 failure(s)`. orcamon suite: 922 `pass`, last line
  `0 failure(s)`.
- The diff touches `src/orcamon/tui/app.py` and `tests/test_orcamon.py` only.

---

## Out of scope

1. Flipping a decreasing scan's x-axis (the alternative considered and rejected in favour of D1).
2. `end`/following, `a`/all-cycles, `select_point`, `_place_selection`, `_select`'s following
   rule, the plotted `xs`, or the dE baseline.
3. Renaming the BINDINGS actions or changing the `?` panel's or README's wording.
4. Docker or other non-monotonic-x behaviour beyond the one reworded check message.
5. Any new CLI command, flag or JSON key.

## Progress template

```markdown
# The chart's arrows follow what is plotted (CA1) — Progress

Plan: `docs/plans/PLAN_ORCAMON_CHART_ARROWS.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CA1 arrows pick the dot by plotted x | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (915 pass) |
| CA1 | 0 failure(s) (539 pass) | 0 failure(s) (922 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

## Backlog
```
