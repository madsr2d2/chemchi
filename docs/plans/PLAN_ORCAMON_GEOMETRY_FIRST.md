# orcamon — geometry first: a side column, short statuses, keywords for a draft (LY1–LY8)

**Written:** 2026-10-03. **Verified against:** `master` at `843ab88` (the TUI-polish run plus the review's two fix commits; 314 and 419 `pass`, 0 failures). The chart's marker code, plotext's `vline`, the draft writer and every test this plan touches were read at this commit.
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_GEOMETRY_FIRST_PROGRESS.md` (template at the end).

orcamon sits beside a text editor and a shell, so it should show what they cannot — the molecule, how a job converges, where every job stands — and nothing they do better. This plan removes the output-tail pop-up and the trash (neovim and the shell read and delete files), and gives the screen to the geometry: the job list becomes a narrow column of names and short statuses on the left, with the summary and a small convergence chart beneath it, each switched off with one key, and the geometry pane takes the rest of the width, naming its job on its own border. It fixes the chart's selection marker, which sat up to half a cell off its point, and lets the person set a draft's keywords when they write it instead of inheriting the source job's. **The goal a deviation must still meet:** the geometry pane is the largest thing on screen and names its job; every job's state reads in its row; nothing in the TUI reads or deletes files an editor or shell should; and every existing command, JSON document and test passes, except the changes a task names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ly/xdg XDG_STATE_HOME=/tmp/orcamon_ly/state .venv/bin/python tests/test_monitor.py` | 314 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ly/xdg XDG_STATE_HOME=/tmp/orcamon_ly/state .venv/bin/python tests/test_orcamon.py` | 419 `pass` lines, last line `0 failure(s)` | ~70 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_ly/xdg /tmp/orcamon_ly/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs, and a removed one must leave the list too; each task names where a new test is registered.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup beyond the task's "Named test changes";
- `orcamon show`'s text or any `--json` key set changes;
- a Textual or plotext behaviour a task relies on does not hold (Textual 8.2.8: `border_subtitle`, CSS `display: none` by a screen class, `DataTable` columns; plotext: `vline(x, color)`);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never touch `/home/madsr2d2/masterThesis`**. Every test builds a synthetic tree.
- **Never start ORCA**, real or fake, and never signal a process.
- Never let a test or a manual command read or write the person's own state or cache: TUI tests that publish or read a view document set `XDG_STATE_HOME` to their own temporary directory; every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_ly/xdg` and `XDG_STATE_HOME=/tmp/orcamon_ly/state`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond the task's "Named test changes".
- Never define the same top-level name in both test files.
- Never add a dependency; `core` and `cli` stay standard library only at module level.
- Never change `orcamon show` (`report_lines`, `render_plain`, `render_markup`), `REPORT_SCHEMA`, `steer.STEER_SCHEMA` or any `--json` key set.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.

## Scope

**In scope:** removing the `t` tail pop-up and the `D` trash; the geometry pane's subtitle; the chart's selection marker; the job list's two columns and short statuses; the side-column layout with `S` and `C`; a keywords prompt when a draft is written; README and skill.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The output-tail pop-up (`t`, `TailPanel`) goes: an editor beside orcamon reads the output better. | user, 2026-10-03 |
| D2 | The trash goes: `D`, `ConfirmPrompt`, `delete_job`, `_busy_refusal`, `deletes_refused` and `core/trash.py`, with their tests; deleting is the shell's or the editor's. An existing `<root>/.orcamon-trash` stays hidden from discovery (hidden directories are skipped) and is not mentioned again. | user, 2026-10-03 |
| D3 | The geometry pane's bottom border (`border_subtitle`) shows the full label of the job it draws ("" with none), so a maximized pane still names its file. The summary loses its first row (the label): the geometry pane and the job list carry it. | user (asked), planner (where), 2026-10-03 |
| D4 | The chart marks the selected geometry in the chart's own braille resolution: the selected point drawn as a red braille dot and a red vertical line through it (`plt.vline`). The `○` marker goes: a character cell holds 2×4 braille dots, so a cell-sized marker sat up to half a cell off its dot. | user (reported), planner (fix), 2026-10-03 |
| D5 | The job list has two columns: `job` (22 wide) and `status` (7 wide). A job's status is short: `run` (running), `run?` (stalled?), `quiet`, `queue` (queued), `fin` (finished), `fail` (failed), `stop` (stopped), `—` (not run), with ` !` appended when it has attention flags; the styles stay `_status_style`'s. A folder row shows only its most severe kind and its count: `{n} fail` (failed or stopped) before `{n} run` (running, stalled?, quiet) before `{n} queue` before `{n} flag`; empty when none. Cycle, neg eig and wall time leave the list (the summary has them for the selected job). | user, 2026-10-03 |
| D6 | Layout: a side column `#side` 36 cells wide on the left holds the job list (height `1fr`), the summary (`height: auto; max-height: 16`) and the chart (`height: 10`); the geometry pane takes the rest of the width and the full height. `S` toggles the summary and `C` the chart (each by a screen class with `display: none`), and the job list grows into the space; `m` (maximize) hides the whole side column. Overlays drawn over the geometry are out: a pixel picture covers any widget placed on it. | user (layout, keys), planner (overlay constraint), 2026-10-03 |
| D7 | Writing a draft (`w`) asks two things in turn: the directory (refused at once when it exists or lies outside the root) and then the keywords, pre-filled with the source input's `!` lines joined into one (`keyword_line`). Enter writes the draft with that `!` line in place of the source's `!` lines; `escape` at either prompt writes nothing and keeps the preview; an empty line is refused. The draft warns when it keeps a `%neb` block its keywords no longer run (no keyword starting `NEB`, any case) or a `%irc` block without `IRC`. No note for the agent: the person tells the agent in its own window. | user, 2026-10-03 |
| D8 | Commits go straight to `master`, one per task. The plan is committed by itself before the run; the orchestrator starts the progress file. | user, 2026-10-03 |

## Facts (verified 2026-10-03)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3), Textual 8.2.8, plotext with `vline`/`vertical_line` and `hline`.

**What D1 and D2 remove (current names).** `tui/app.py`: `class TailPanel(OverlayScreen)`, `MonitorApp.BINDINGS` entry `("t", "show_tail", "Output tail")` and `action_show_tail`; `class ConfirmPrompt(OverlayScreen)`, `JobTree.BINDINGS` entry `("D", "delete_job", "Move to trash")` and `action_delete_job`, `MonitorApp._busy_refusal`, `deletes_refused`, `delete_job`, the `trash` import; `KEY_PANEL` entries `("t", (show_tail,), "output tail")` and `("D", (delete_job,), "move to trash")`. `src/orcamon/core/trash.py` (whole file). Tests: `tests/test_monitor.py::test_a_job_moves_into_the_trash` (4 checks); `tests/test_orcamon.py::test_t_shows_the_output_tail` (3 checks), `test_d_moves_a_job_to_the_trash` (6), `test_the_trash_asks_again_at_y_and_survives_errors` (3). README and `SKILL.md` mention `t`, `D` and `.orcamon-trash`.

**The chart** (`tui/app.py`, `ConvergencePlot`, ≈lines 140–300): `SELECTION_MARKER = "○"`, `SELECTION_COLOR = "red"`, `POINT_MARKER = "braille"`; `show_job` draws `self.plt.scatter(xs, ys, marker=POINT_MARKER)` and, when `selected_index is not None and len(points) > 1`, `self.plt.scatter([xs[i]], [ys[i]], marker=SELECTION_MARKER, color=SELECTION_COLOR)`. No test names the marker.

**The layout today** (`MonitorApp.CSS`, `compose`): `Header`; a `Horizontal` of `#left` (width 96: `#job_table` height 16, then the geometry pane height `1fr`) and `#detail` (width `1fr`: `#summary` `height: auto; max-height: 20`, `#chart` height `1fr`). `Screen.maximized` hides `#job_table` and `#detail` and widens `#left`. `on_mount` adds the columns `job` (`JOB_COL_WIDTH = 40`), `status` (`STATUS_COL_WIDTH = 17`), `cycle`, `neg_eig`, `wall_time`; `_apply_scan` fills the four cells per job, and `_folder_status(jobs)` writes the folder count. `_title_geometry` builds the geometry pane's `border_title`. The pixel panes size their frames from the pane (kitty: a fixed 900×750 frame scaled into it; herdr: the pane's own pixels), and every pixel-pane test reads `content_size` at run time.

**The summary** (`core/report.py::summary_lines`): row 1 is the full label (bold), then `status`, `run`, `level`, `solvent`, `system`, `QM`, `path`/`progress`/`result`, `imag`, `energy`, flags, crash lines. `test_the_summary_rows` pins two hand-derived line lists whose first element is the label; `test_the_tui_runs_headless` checks `label in summary and job.status.value in summary` (`summary = str(app.query_one("#summary").render())`, ≈line 1231).

**Drafts** (`core/draft.py`): `write_draft(job, atoms, directory, note) -> Draft(directory, input, geometry, warnings)` refuses an existing directory (`"{directory} exists: a draft never goes into an existing directory"`), a missing parent, a geometry form other than `* xyz`/`* xyzfile` and a geometry smaller than the system; it replaces the `*` geometry with `* xyzfile C M {stem}.xyz`, prepends `# orcamon draft: {note}` and warns per quoted file beside the source (`"the input names {name}, which is beside the source input and not in the draft"`). The TUI: `w` → `action_write_draft` pushes a `ValuePrompt` pre-filled with `default_draft_dir(...)`; `_draft_path_entered` refuses a path outside the root, calls `write_draft`, `check_draft`, notifies `draft written: {label} · {e} error(s), {w} warning(s)` and shows the draft. `test_the_tui_writes_a_draft_job` (≈line 2390) presses `w`, checks the pre-filled path, presses `enter` and reads `water_edit1/job.inp` (expected `"# orcamon draft: water · cycle 2 · set angle 1-0-2 to 110.0° (was 104.5°)\n! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyzfile 0 1 job.xyz\n"`), later refuses an existing directory and a path outside the root after `enter` at the path prompt. The water input is `"! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n"`.

**Hand-derived values.**
- `keyword_line("! B97-3c Opt\n! TightSCF # strict\n%maxcore 100\n") == "! B97-3c Opt TightSCF"` (each `!` line's text after `!`, a `#` comment cut, tokens joined by one space).
- Fixture F (`[("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0), ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]`) as job `f` with input `"! B97-3c Opt\n* xyz 0 1\n" + atom lines + "*\n"`: `write_draft(job_f, F, root / "k1", "n", keywords="! B97-3c OptTS Freq")` writes `"# orcamon draft: n\n! B97-3c OptTS Freq\n* xyzfile 0 1 job.xyz\n"` with no warnings; `keywords="B97-3c SP"` writes the line `! B97-3c SP`.
- An NEB source `"! XTB NEB-TS\n%neb\n  NEB_End_XYZFile \"end.xyz\"\nend\n* xyz 0 1\n" + F's atom lines + "*\n"` with `end.xyz` beside it: with `keywords="! XTB Opt"` the warnings are, in order, `"the input names end.xyz, which is beside the source input and not in the draft"` and `"the input keeps a %neb block, but its keywords run no NEB"`; with `keywords=None` only the first.
- The water job's summary after D3 starts with `status   finished · …`, and its geometry pane's `border_subtitle` is `water`.

## Conventions

- Notices and messages are the exact strings this plan gives.
- A TUI test that needs the notices wraps `app.notify`: `seen = []`, `real = app.notify`, `app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]`.
- Row keys of the job list in tests: `[row.key.value for row in table.ordered_rows]`; a cell's text: `str(table.get_cell(key, column))`, `.plain` for a `Text`.
- Docstrings and comments say why and name the decision (`(D5)`), in the surrounding style.

---

# Phase 1 — less

### LY1 — remove the tail pop-up and the trash (D1, D2)

**Why:** the person uses orcamon beside neovim and a shell, which read output and delete files better; the TUI should not duplicate them.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `src/orcamon/core/trash.py` (deleted), `tests/test_monitor.py`, `tests/test_orcamon.py`, `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. Remove everything § Facts lists under "What D1 and D2 remove" from `tui/app.py`, and imports that become unused. Delete `src/orcamon/core/trash.py` with `git rm`.
2. Named test changes: delete the four test functions § Facts names and their lines in the run lists at the bottom of both files. `test_the_key_panel_is_compact_and_complete` stays unchanged (its action sets now match without `t` and `D`).
3. README: remove the `t` sentence and the `D`/trash sentences. `SKILL.md`: remove the sentence "The person can move a finished or failed job's directory to `<root>/.orcamon-trash/` with `D`; never delete, move or rename job files yourself." and put back, in its place, "Never delete, move or rename job files yourself."

**Acceptance:**
- `grep -rn "TailPanel\|show_tail\|delete_job\|ConfirmPrompt\|orcamon-trash\|core.trash\|import trash" src/ tests/ README.md` finds nothing.
- `test_the_core_needs_only_the_standard_library` and the four skill tests pass.
- `tests/test_monitor.py`: 310 `pass` lines; `tests/test_orcamon.py`: 407 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — the geometry pane and the chart

### LY2 — the geometry pane names its job; the summary drops the label (D3)

**Why:** maximized (`m`), the geometry pane hides the job list, and nothing on screen says which file it draws.
**Depends on:** LY1.
**Files:** `src/orcamon/core/report.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `MonitorApp._title_geometry` (or `_render_detail`) sets `geometry.border_subtitle` to the job's full label, `""` with no job, and only when it differs.
2. `summary_lines` no longer emits the label row; its docstring says the geometry pane and the job list carry the label (D3).
3. Named test changes: in `test_the_summary_rows`, remove the first element (the label) of both `finished_plain` and `running_plain`, and change the two check labels' counts from 11 and 7 rows to 10 and 6; in `test_the_tui_runs_headless`, the check "the summary shows the selected job's label and status" becomes `label in app.query_one("#geometry").border_subtitle and job.status.value in summary` (its label text may say "the geometry pane names the job, the summary its status").
4. In `tests/test_orcamon.py` add `test_the_geometry_pane_names_its_job()`, registered right after `test_the_header_names_orcamon_and_the_root`, on `_water_job(root, "water")` and `_water_job(root, "water2")` (text pane): 1 check — `geometry.border_subtitle == "water"`, then after moving the list's cursor to `water2`, `geometry.border_subtitle == "water2"`.

**Acceptance:**
- The new check passes and the named checks pass.
- `tests/test_monitor.py`: 310 `pass` lines; `tests/test_orcamon.py`: 408 `pass` lines; both `0 failure(s)`.

### LY3 — the chart's marker sits on its point (D4)

**Why:** the selected geometry was marked by a `○` that fills a whole character cell, centred on it, while the point is one braille dot of the eight in that cell; the circle sat up to half a cell above or below the dot.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `ConvergencePlot.show_job`, replace the `○` scatter with `self.plt.vline(xs[i], SELECTION_COLOR)` and `self.plt.scatter([xs[i]], [ys[i]], marker=POINT_MARKER, color=SELECTION_COLOR)`, drawn after the series so the red dot is on top. Remove `SELECTION_MARKER` if nothing else uses it (the geometry pane's own ring is `geometry.py`'s, not this one).
2. In `tests/test_orcamon.py` add `test_the_chart_marks_the_point_it_selected()`, registered right after `test_the_geometry_pane_names_its_job`, on the water job (two cycles): wrap the chart's `plt.vline` and `plt.scatter` to record their arguments, then `chart.select_point(cycle=1)` and `app.update_detail()`. 1 check: a `vline` call at x `1` with colour `SELECTION_COLOR`, a `scatter` call with `([1], [y])`, `marker=POINT_MARKER` and `color=SELECTION_COLOR`, and no `scatter` call with a marker other than `POINT_MARKER`.

**Acceptance:**
- The new check passes; `test_the_tui_scrubs_a_path` and every chart test pass unchanged.
- `tests/test_monitor.py`: 310 `pass` lines; `tests/test_orcamon.py`: 409 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — the layout

### LY4 — the job list: names and short statuses (D5)

**Why:** five columns need 96 cells; a name and a short status fit in a column a third of that, and the rest is the summary's.
**Depends on:** LY1.
**Files:** `src/orcamon/tui/jobtree.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `tui/jobtree.py`: `STATUS_SHORT = {"running": "run", "stalled?": "run?", "quiet": "quiet", "queued": "queue", "finished": "fin", "failed": "fail", "stopped": "stop", "not run": "—"}` and `status_short(status_value: str, flagged: bool) -> str` (`STATUS_SHORT[status_value] + (" !" if flagged else "")`).
2. `tui/app.py`: `JOB_COL_WIDTH = 22`, `STATUS_COL_WIDTH = 7`; the list has only the `job` and `status` columns; `_apply_scan` and `_rebuild_rows` write `status_short(job.status.value, bool(job.flags))` in `_status_style(job)`'s style; the cycle, neg eig and wall time cells go. `_folder_status` writes only the most severe kind with its count, per D5, in that kind's style.
3. In `tests/test_monitor.py` add `test_a_status_reads_in_five_letters()`, registered right after `test_the_job_tree_rows`: 1 check — every value of `Status` maps (`status_short(s.value, False)` for all eight gives `run run? quiet queue fin fail stop —` in the order of D5), `status_short("finished", True) == "fin !"`, and no result is longer than 7.
4. In `tests/test_orcamon.py` add `test_the_job_list_is_name_and_status()`, registered right after `test_the_job_tree_folds`, on the UX8 tree fixture (`a/bad` failed, `a/ok`, `b/c/deep`, `top` finished): 2 checks —
   1. The list's column keys are exactly `["job", "status"]`; `top`'s status cell reads `fin`, `a/bad`'s reads `fail !`.
   2. `dir:a`'s status reads `1 fail` (it holds one failed and one finished job).

**Acceptance:**
- The 3 new checks pass; `test_the_job_tree_folds` (whose `dir:a` cell is still `1 fail`) and `test_the_tui_runs_headless` pass unchanged.
- `tests/test_monitor.py`: 311 `pass` lines; `tests/test_orcamon.py`: 411 `pass` lines; both `0 failure(s)`.

### LY5 — the side column, `S` and `C` (D6)

**Why:** the geometry and the job list need the space; the summary and the chart only need a corner.
**Depends on:** LY2, LY3, LY4.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `compose`: `Header`, then a `Horizontal` of `Vertical(id="side")` — the `JobTree` (`#job_table`), `#summary`, `#chart` — and the geometry pane. CSS: `#side { width: 36; }`, `#job_table { height: 1fr; }`, `#summary { height: auto; max-height: 16; }`, `#chart { height: 10; }`, the geometry pane `width: 1fr; height: 1fr;`; `Screen.no-summary #summary { display: none; }`, `Screen.no-chart #chart { display: none; }`, `Screen.maximized #side { display: none; }`, `Screen.maximized Header { display: none; }`. Remove the `#left`/`#detail` rules. Borders and focus styles as today.
2. `MonitorApp.BINDINGS` gains `("S", "toggle_summary", "Summary")` and `("C", "toggle_chart", "Chart")`, each flipping its screen class; `KEY_PANEL`'s app group gains `("S", (toggle_summary,), "summary")` and `("C", (toggle_chart,), "chart")`.
3. In `tests/test_orcamon.py` add `test_the_geometry_gets_the_screen()`, registered right after `test_the_job_list_is_name_and_status`, on the water job at `run_test(size=(200, 55))` (text pane). 3 checks:
   1. `#side`'s region width is 36 and holds `#job_table`, `#summary` and `#chart`; the geometry pane's region starts at x 36 and is at least 160 wide.
   2. `S` hides `#summary` (`display` False) and the job list's height grows; `S` again shows it. `C` does the same for `#chart`.
   3. `m` hides `#side` and the geometry pane's region spans the full width (200); `m` again restores it.

**Acceptance:**
- The 3 checks pass; `test_the_key_panel_is_compact_and_complete` passes with `S` and `C` in `KEY_PANEL` (and the panel stays within 100 × 26); every pixel-pane test (kitty, herdr) passes unchanged.
- `tests/test_monitor.py`: 311 `pass` lines; `tests/test_orcamon.py`: 414 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — a draft's keywords

### LY6 — `w` asks for the keywords (D7)

**Why:** a draft copies its source's input, so a draft made from an NEB-TS job is an NEB-TS job whatever the person meant to run.
**Depends on:** LY1.
**Files:** `src/orcamon/core/draft.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `core/draft.py`: `keyword_line(text) -> str` per § Facts; `write_draft(job, atoms, directory, note, keywords: str | None = None)`. With keywords: strip it; empty → `DraftError("the keywords line is empty")` before anything is created; prefix `! ` when it does not start with `!`; in the written input, every source line whose stripped text starts with `!` goes and the new line takes the first one's place. In all cases, after the quoted-file warnings: `"the input keeps a %neb block, but its keywords run no NEB"` when the input has a line matching `^\s*%neb\b` (any case) and the written `!` line has no token starting `NEB` (any case); the same for `%irc` and `IRC` (`"the input keeps a %irc block, but its keywords run no IRC"`).
2. `tui/app.py`: `_draft_path_entered` refuses an existing directory at once (the same `"{path} exists: a draft never goes into an existing directory"` notice) as well as a path outside the root, and otherwise pushes a second `ValuePrompt` — `"keywords for the draft (the source's are filled in); enter writes, escape cancels"`, pre-filled with `keyword_line` of the source input — whose answer calls `write_draft(..., keywords=answer)`; `None` (escape) writes nothing and keeps the preview; a `DraftError` is a notice and keeps the preview.
3. Named test change: in `test_the_tui_writes_a_draft_job`, after the `enter` that answers the path prompt before the check "enter writes the draft input and geometry under the source header", press `enter` once more (accepting the pre-filled keywords) with a 0.2 s pause. Nothing else in that test changes: its existing-directory and outside-root checks are now refused at the path prompt with the same messages.
4. In `tests/test_monitor.py` add `test_a_draft_takes_new_keywords()`, registered right after `test_a_draft_is_a_new_job_beside_the_old`, with exactly the 5 checks of § Facts' hand-derived values: `keyword_line`; the `OptTS Freq` draft's exact text and no warnings; the `!`-less `B97-3c SP` line; the NEB warnings with and without keywords; and `keywords="  "` raising `"the keywords line is empty"` with the directory not created.
5. In `tests/test_orcamon.py` add `test_w_asks_for_the_keywords()`, registered right after `test_the_tui_writes_a_draft_job`, on the water job (own `XDG_STATE_HOME`): the 110° preview of `test_the_tui_writes_a_draft_job`, `w`, `enter` (the default directory). 2 checks:
   1. A second `ValuePrompt` is open, pre-filled with `"! B97-3c Opt Freq PAL4"`; `escape` closes it, `root / "water_edit1"` does not exist and `geometry.draft` is still set.
   2. `w`, `enter`, the keywords field set to `"! B97-3c OptTS Freq"`, `enter`: `water_edit1/job.inp` is exactly `"# orcamon draft: water · cycle 2 · set angle 1-0-2 to 110.0° (was 104.5°)\n! B97-3c OptTS Freq\n%maxcore 2000\n* xyzfile 0 1 job.xyz\n"`.

**Acceptance:**
- The 5 + 2 new checks pass; `test_the_tui_writes_a_draft_job` passes with its one named change; `test_a_draft_is_a_new_job_beside_the_old` and `test_edit_drafts_a_job` (the CLI, which passes no keywords) pass unchanged.
- `tests/test_monitor.py`: 316 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

---

# Phase 5 — documentation and a try-out

### LY7 — README and the shipped skill

**Why:** the README describes a two-panel right column, five list columns and no `S`, `C` or keywords prompt.
**Depends on:** LY1–LY6.
**Files:** `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. README, the TUI section's screen bullet: the job list, summary and chart in a narrow column on the left (`S` and `C` switch the summary and the chart off and on, `m` hides the column), the geometry pane in the rest, naming its job on its bottom border. Add the short-status table of D5 (eight rows, plus ` !` for flags) and the folder rule.
2. README, the editor sentence: `w` asks for the directory and then the keywords, pre-filled with the source job's; the draft warns about a `%neb` or `%irc` block its keywords no longer run.
3. `SKILL.md` `## Working beside a person`: where it says the person can write a draft with `w`, add "and sets its keywords as they write it".

**Acceptance:**
- `grep -n "cycle, neg eig\|neg eig column\|output tail\|orcamon-trash" README.md` finds nothing; `grep -n "keywords" README.md src/orcamon/SKILL.md` finds the new sentences.
- The four skill tests pass.
- `tests/test_monitor.py`: 316 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

### LY8 — the person tries it `[HUMAN-GATE]`

**Why:** proportions and toggles are judged on the person's own screen, with herdr's pixels.
**Depends on:** LY7.
**Gate:** Ask the person, after they have used the TUI on their own tree (the side column, `S`, `C`, `m`, the chart's marker while scrubbing, a draft written with new keywords):
1. Is the side column's width right (36), and the chart's height (10)? Default: yes.
2. Do the short statuses read at a glance? Default: yes.
3. Is the geometry pane's redraw still quick enough at its new size over your connection? Default: yes.
4. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog for a follow-up plan; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_GEOMETRY_FIRST_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person what changed and the four questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Drawing the summary or the chart INTO the geometry picture (a heads-up display); D6 keeps them in the side column.
2. A note for the agent on a draft (D7).
3. Choosing which side the column sits on, or its width, at run time.
4. Any `orcamon edit --draft` keywords flag; the CLI keeps copying the source's keywords.
5. Restoring or emptying an old `.orcamon-trash`.

## Progress template

```markdown
# orcamon — geometry first — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_FIRST.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| LY1 remove tail and trash | TODO | | | |
| LY2 geometry names its job | TODO | | | |
| LY3 chart marker on its point | TODO | | | |
| LY4 name and short status | TODO | | | |
| LY5 side column, S and C | TODO | | | |
| LY6 keywords for a draft | TODO | | | |
| LY7 README and skill | TODO | | | |
| LY8 the person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 314 pass, 0 failure(s) | 419 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
