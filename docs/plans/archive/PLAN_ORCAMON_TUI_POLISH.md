# orcamon — the TUI, trimmed and polished: summary rows, a tail on demand, CPK/vdW, a trash, a compact key panel (PX1–PX12)

**Written:** 2026-10-03. **Verified against:** `master` at `8cf44d8` (the TUI-UX run, `PLAN_ORCAMON_TUI_UX.md`, complete and reviewed: 306 and 397 `pass`, 0 failures, reproduced). A headless screenshot of the TUI on 21 copied real jobs, the renderer's timing, the wireframe boundary rows and the summary's formatting helpers were measured at this commit.
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_TUI_POLISH_PROGRESS.md` (template at the end).

The person used the TUI and asked for less and better: drop the geometry-steps and output-tail panels (the convergence chart says what the steps table says, and the tail matters only sometimes); make the summary lead with what the job IS — run, level of theory, solvent, system — in labelled rows; rename the representations the way VMD does (CPK, vdW, wireframe; licorice goes); let `escape` also stop a mode animation; let them move a dead job to a trash from the job tree; and make the `?` panel compact. The planner's own review adds: the header says "MonitorApp", folder counts are cut off, two tests flake under load, the herdr image hiding is untested, and a value typed while a running job prints a new cycle is refused. **The goal a deviation must still meet:** the TUI shows a job in two panels (summary, chart) beside the tree and the molecule, with the tail one key away; nothing is ever erased (a deleted job is moved, inside the root, and only by the person); `orcamon show` and every `--json` document are unchanged; and every existing test passes except the assertions this plan names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_px/xdg XDG_STATE_HOME=/tmp/orcamon_px/state .venv/bin/python tests/test_monitor.py` | 306 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_px/xdg XDG_STATE_HOME=/tmp/orcamon_px/state .venv/bin/python tests/test_orcamon.py` | 397 `pass` lines, last line `0 failure(s)` | ~60 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_px/xdg /tmp/orcamon_px/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at. Run the two suites one after the other, never in parallel with each other or with a reviewer's run: the renderer timing test measures this machine.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs; each task names the test after which it is registered.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup, other than the changes a task names under "Named test changes";
- `orcamon show`'s text, or any `--json` key set, changes;
- a Textual behaviour a task relies on does not hold in Textual 8.2.8 (containers with `width: auto`, `ModalScreen` key handling, `RichLog.write`, `App.title`/`sub_title`);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never touch `/home/madsr2d2/masterThesis`**. Every test builds a synthetic tree.
- **Never erase a job's files.** Deleting moves a job's directory inside the root (D8); no code path in this plan calls `shutil.rmtree`, `os.remove` or `unlink` on a job's files. There is no CLI command for it: only the person, in the TUI.
- **Never start ORCA**, real or fake, and never signal a process.
- Never let a test or a manual command read or write the person's own state or cache (§ Conventions); anything that starts the TUI sets `HERDR_ENV=0`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond a task's "Named test changes".
- Never define the same top-level name in both test files.
- Never add a dependency; `core` and `cli` stay standard library only at module level.
- Never change `orcamon show`'s output (`report_lines`, `render_plain`, `render_markup` stay as they are), `REPORT_SCHEMA`, `steer.STEER_SCHEMA` or any `--json` key set.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.

## Scope

**In scope:** test reliability (renderer timing, a teardown race, the herdr hide/show path, a refused value); the header and the folder counts; the representations; `escape` and animations; the summary panel's rows; removing the steps and tail panels and adding a `t` tail pop-up; the compact key panel; moving a job to the root's trash; README and skill.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The geometry-steps panel (`#convergence`) goes; the convergence chart takes its height. `steps_rows`/`render_steps_*` stay in `core/report.py` for `orcamon conv`. | user, 2026-10-03 |
| D2 | The summary panel shows labelled rows (§ Facts, "summary rows"): the full label, then `status`, `run`, `level`, `solvent`, `system`, `QM` (and other layers), `progress`/`result`/`path`, `imag`, `energy`, then the flags and crash lines. Criteria, the Hessian line, liveness and resources are dropped (the chart, the tree's neg eig column and the input carry them). It is a TUI-only renderer; `orcamon show` is unchanged. | user (chose labelled rows), planner (rules), 2026-10-03 |
| D3 | The output-tail panel goes. `t` opens the selected job's last lines in a pop-up that follows the job while open; `t` or `escape` closes it. | user (questioned the panel), planner (pop-up), 2026-10-03 |
| D4 | Representations, as VMD names them: `cpk` (ball-and-stick), `vdw` (spheres at the van der Waals radius, today's space-filling) and `wireframe`; licorice goes. Shown as `CPK`, `vdW`, `wireframe`. The text pane offers `cpk` and `wireframe`. `orcamon snapshot --representation` takes the new names only (the old names appear in nothing outside this package). The multilayer drawing (environment as thin desaturated sticks, boundary balls in CPK) is unchanged. | user, 2026-10-03 |
| D5 | `escape` backs out one layer at a time: a live preview first (picks kept), then a running animation — a mode and rocking stop together, picks kept — then the picks. | user, 2026-10-03 |
| D6 | `?` shows a compact panel sized to its content: three columns (jobs; geometry; chart then app), one line per action group from `KEY_PANEL` (§ Facts), keys bold, group titles in the accent colour, border title `keys`, border subtitle `esc close`. A test holds `KEY_PANEL`'s actions equal to the actions of the four `BINDINGS` lists, so the panel cannot drift. | user (chose compact columns), planner (content), 2026-10-03 |
| D7 | `D` on a job row moves that job's directory to the trash after a `y`/`n` confirmation naming the directory, its file count and size. Refused (a notice, no prompt): a folder row; a TUI on a remote mirror; a job whose status is running, stalled?, quiet or queued, or whose input has ORCA processes (`runner.driver_pids`); a job directory that is the root; a directory that holds more than one job (`discover(dir)` finds more than one). | user (job directories only), planner (refusals), 2026-10-03 |
| D8 | The trash is `<root>/.orcamon-trash/<stamp>/<the job directory's path relative to the root>`, `<stamp>` the local time as `%Y-%m-%dT%H-%M-%S`. A move is one `os.rename` (same filesystem, instant); discovery and the mirror skip it (hidden directory); restoring is moving it back. Nothing empties it. | user (root trash), planner (layout), 2026-10-03 |
| D9 | The header reads `orcamon`, with the root (or, as today, the mirror's state) as the subtitle. Folder counts use the short form `{n} run`, `{n} queued`, `{n} fail`, `{n} flag`, joined by ` · ` (D9 of the UX plan otherwise unchanged). | planner, 2026-10-03 |
| D10 | Test reliability: the renderer timing test measures CPU time (`time.process_time`), best of three, against the same 250 ms bound (wall time doubled under a reviewer's parallel load); `_render_detail` returns quietly when its widgets are gone (the `NoMatches '#summary'` teardown race). | planner, 2026-10-03 |
| D11 | A value typed into `e`'s prompt is previewed on the geometry the pane shows WHEN the person presses enter (re-resolved), as before the UX plan; only a selection that can no longer be edited is refused. | planner, 2026-10-03 |
| D12 | Commits go straight to `master`, one per task. The plan is committed by itself before the run; the orchestrator starts the progress file. | user, 2026-10-03 |

## Facts (verified 2026-10-03)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3), Textual 8.2.8. The renderer test's workload (140 atoms at 940×900) takes 127–166 ms of wall time on an idle machine and was measured at 295–310 ms while a reviewer ran the suites in parallel.

**`src/orcamon/tui/app.py`** (≈2700 lines). `Coalescer` (≈line 105) fires `update_detail` from a timer. `GEOMETRY_BINDINGS` (407) has the actions `rotate_left rotate_right rotate_up rotate_down toggle_labels toggle_fog toggle_see_through cycle_modes cycle_real_modes select_atoms next_representation toggle_hydrogens next_axis toggle_rock reset_view zoom_out zoom_in pan_left pan_right pan_up pan_down edit_value nudge_up nudge_down back_out write_draft`. `ConvergencePlot.BINDINGS`: `select_prev select_next select_latest toggle_all_cycles`. `JobTree(DataTable)` (≈1726) `BINDINGS`: `cursor_down cursor_up open_or_enter close_or_leave toggle_folder open_all close_all`; it reads the app's displayed rows from `self.app._rows` (a list of `jobtree.Row`: `key, text, depth, job, folder, is_open`). `KEY_LABELS`, `binding_line` and `KeysPanel(OverlayScreen)` (≈1790–1855) build today's one-column panel (`VerticalScroll`, `width: 80%`). `MonitorApp.CSS` (≈1859) sizes `#summary` (`height: auto; max-height: 16`), `#chart` (`height: 16`), `#convergence` (`max-height: 10`) and `#tail` (`height: 1fr`). `MonitorApp.BINDINGS`: `quit refresh_now toggle_maximize agent_back show_keys`. `compose` yields `Header()`, `#left` (the `JobTree` `#job_table` and the geometry pane) and `#detail` (`#summary` Static, `#chart` ConvergencePlot, `#convergence` Static, `#tail` RichLog). `_render_detail(job)` (≈2669) queries those four and calls `_show_text(summary, render_markup(build_report(job)))`, `_show_text(convergence, render_steps_markup(...))` and `_show_tail(tail, job)` (≈2595). `self.sub_title` is set only for a mirror (`"{spec} · connecting"`, `"· synced …"`, `"· sync failed: …"`). `RotatableGeometryImage.action_back_out` (≈1097): preview, else picks. `action_toggle_rock`/`_stop_rock`, `clear_mode()`, `mode_index`, `_rock_timer`. `_value_entered` refuses with a notice when the pane's geometry changed while the prompt was open (UX3). The representation cycle is `action_next_representation` over `self.SUPPORTED`; the pane's title prints `self.representation`. `_folder_status(jobs) -> Text` (≈1694) writes `{n} running`, `{n} queued`, `{n} failed`, `{n} flagged` joined by `, `.

**`src/orcamon/tui/herdr_graphics.py`.** `available()`, `cell_size(*, refresh=False) -> CellSize | None` (`CellSize(width_px, height_px)`), `set_image(image, *, grid_cols, grid_rows, viewport_col, viewport_row, layer_id, …) -> bool`, `clear(layer_id)`. `HerdrGeometryImage` calls exactly these four.

**Representations today.** `core/geometry.py`: `REPRESENTATIONS = ("ball-and-stick", "licorice", "space-filling", "wireframe")`, `TEXT_REPRESENTATIONS = ("ball-and-stick", "wireframe")`, `View.representation = "ball-and-stick"`, `screen_positions` pads for `"space-filling"`. `tui/raster.py`: `BOND_RADIUS = {"ball-and-stick": 0.10, "licorice": 0.16, "wireframe": 0.09}`, `LICORICE_RADIUS`, `_framing_pad` and `_atom_radius` branch on `"space-filling"`/`"licorice"`, the boundary-ball code on `"ball-and-stick"`. `tui/geometry_text.py` maps anything but wireframe to `"ball-and-stick"`. `cli/__init__.py` line 248: `snapshot --representation`, `choices=REPRESENTATIONS`, default `"ball-and-stick"`. Outside the package the names appear only in this repository's README, skill and plans. Measured: in `test_boundary_host_atoms_get_a_ball`'s fixture rendered in `wireframe` with `qm_atom_indices={0}`, `column_rows(image, 1) == 13` (the same 11–15 band the licorice check used).

**Summary rows (D2), with the formatting helpers as they are:** `describe_spin(0, 1) == "charge 0 · singlet"`, `describe_spin(-1, 2) == "charge -1 · doublet"`, `describe_spin(None, None) == "charge ? · mult ?"` (`core/orca_input.py`); `format_wall_time(4598) == "1:16:38"`, `format_wall_time(723) == "0:12:03"`, `format_age(4) == "<1 min"` (`core/units.py`). `JobReport` (`core/report.py` line 60) fields: `schema label path stem run_types method basis charge mult layers multilayer n_atoms n_qm_atoms nprocs maxcore_mb status liveness_source sched_id cycle max_cycles scan_step scan_total scan_coordinate wall_time_s last_output_age_s opt_converged opt_maxiter_reached criteria negative_eigenvalues imaginary_freqs freq_cycle energy_eh energy_label delta_kj_mol scan_max_kj_mol scan_max_at qm2_errors crash_lines attention`, plus the non-JSON `_input_read=True _liveness_note _converged_reason _path_summary _path_progress`. `report.py` already has `Line`, `_plain(lines)`, `_markup(lines)`, `status_style(report)`, `RED_FLAGS`, `CRASH_LINES_SHOWN`, `TS_RUN_TYPES` via status. The rules, each row's label padded to 9 columns (`f"{label:<9}"`):
- row 1: the full `report.label`, bold.
- `status`: the status (styled `status_style(report)`), `· {format_wall_time(wall_time_s)}`, and, unless the status is finished, failed, stopped or not run, `· output {format_age(last_output_age_s)} ago` when that age is known.
- `run`: `run_types` split into strictness (`LooseOpt NormalOpt TightOpt VeryTightOpt`, any case) and the rest; the rest joined by ` + ` (or `SP` when empty), then ` · ` and the strictness tokens joined by a space when there are any. An unread input: `run      no {stem}.inp read` (dim), and no `level`, `solvent`, `system` or `QM` rows.
- `level`: `method.split()` into multilayer tokens (starting `QM/` or `ONIOM`, any case), solvent tokens (`^(CPCM|CPCMC|SMD|ddCOSMO|COSMO|ALPB|GBSA)(\(.*\))?$`, any case), dropped tokens (`^\w*SCF$`, `^(Def|Final)?Grid\d+$`, `^NoFinalGrid$`, any case) and the rest in order; `level` = the multilayer tokens and, when any rest remains, the rest joined by spaces, all joined by ` · `; then ` / {basis}` when `basis` is set and is not one of the rest tokens (any case). No row when empty.
- `solvent`: the solvent tokens joined by spaces; no row when none.
- `system`: `{n_atoms} atoms · ` (when known) + `describe_spin` of the `total` layer for a multilayer job (`total charge/mult not set`, dim, when it has none), of `charge`/`mult` otherwise.
- `QM` (multilayer only): `{n_qm_atoms} atoms · ` (when known) + `describe_spin(charge, mult)`; then one row per other layer (`medium` …) with `describe_spin` of it.
- `path`: `_path_summary` when set.
- `progress` (status running, stalled?, quiet or queued): `_path_progress` when set; else `scan step {s}/{t}` (when a scan step is known) and `cycle {c}/{max}` (`cycle {c}` without a max) joined by ` · `; no row when empty.
- `result` (any other status): `converged at cycle {c}/{max}` (green) plus ` (relaxed rule)` when `_converged_reason` is set; else, with `opt_maxiter_reached`, `not converged: MaxIter at cycle {c}/{max}` (red); else, for a scan, `scan step {s}/{t}`; else no row.
- `imag`: none when `imaginary_freqs is None`; `none` for an empty list; else `{n} imaginary: {values} cm⁻¹` (values `.1f`, joined by `, `), plus ` (Hessian at cycle {freq_cycle}, not the result)` (dim) when `freq_cycle` is set.
- `energy`: `{energy_eh:.6f} Eh`, ` ({energy_label})` when set, and ` · scan max {scan_max_kj_mol:+.1f} kJ/mol at {where}` as `report_lines` writes it; no "since first geometry".
- then `! {message}` per flag (bold red for `RED_FLAGS`, else yellow) and the crash lines exactly as `report_lines` writes them.

Hand-derived: a finished multilayer report with `label="computational/x/ts/optts_bridge"`, `run_types=["OptTS", "Freq", "TightOpt"]`, `method="QM/XTB B97-3c ddCOSMO(Water) TightSCF"`, `basis="def2-mTZVP"`, `charge=0`, `mult=1`, `layers={"total": {"charge": 0, "mult": 1}}`, `multilayer=True`, `n_atoms=137`, `n_qm_atoms=21`, `status="finished"`, `wall_time_s=4598`, `last_output_age_s=670000`, `cycle=88`, `max_cycles=400`, `opt_converged=True`, `_converged_reason="gradient overachieved"`, `imaginary_freqs=[-490.3, -9.8]`, `energy_eh=-1011.288478`, `energy_label="QM/QM2"`, `attention=[{"code": "ts_imaginary", "message": "2 imaginary frequencies (a TS wants 1)"}]` and every other field empty (`None`, `[]`, `{}`, `False`, `qm2_errors=0`) renders as exactly these plain lines:
```
computational/x/ts/optts_bridge
status   finished · 1:16:38
run      OptTS + Freq · TightOpt
level    QM/XTB · B97-3c / def2-mTZVP
solvent  ddCOSMO(Water)
system   137 atoms · charge 0 · singlet
QM       21 atoms · charge 0 · singlet
result   converged at cycle 88/400 (relaxed rule)
imag     2 imaginary: -490.3, -9.8 cm⁻¹
energy   -1011.288478 Eh (QM/QM2)
! 2 imaginary frequencies (a TS wants 1)
```
A running single-layer report (`label="a/b/c"`, `run_types=["Opt"]`, `method="B97-3c"`, `basis=None`, `charge=0`, `mult=1`, `n_atoms=3`, `status="running"`, `wall_time_s=723`, `last_output_age_s=4`, `cycle=6`, `max_cycles=200`, `energy_eh=-76.1`, the rest empty) renders as:
```
a/b/c
status   running · 0:12:03 · output <1 min ago
run      Opt
level    B97-3c
system   3 atoms · charge 0 · singlet
progress cycle 6/200
energy   -76.100000 Eh
```

**`KEY_PANEL` (D6)** — groups of `(keys shown, actions, text)`; columns `("jobs",)`, `("geometry",)`, `("chart", "app")`:
- jobs: `("j k", (cursor_down, cursor_up), "move")`, `("h l", (close_or_leave, open_or_enter), "close / open")`, `("⏎ ␣", (toggle_folder,), "fold")`, `("E W", (open_all, close_all), "open / close all")`, and from PX10 `("D", (delete_job,), "move to trash")`.
- geometry: `("←→↑↓", (rotate_left, rotate_right, rotate_up, rotate_down), "rotate / tilt")`, `("[ ]", (zoom_out, zoom_in), "zoom")`, `("^←→↑↓", (pan_left, pan_right, pan_up, pan_down), "pan")`, `("0", (reset_view,), "reset view")`, `("p", (next_axis,), "principal axes")`, `("o", (toggle_rock,), "rock")`, `("v", (next_representation,), "CPK · vdW · wire")`, `("l", (toggle_labels,), "labels")`, `("h", (toggle_hydrogens,), "hydrogens")`, `("f", (toggle_fog,), "fog")`, `("x", (toggle_see_through,), "see-through")`, `("i I", (cycle_modes, cycle_real_modes), "modes / real modes")`, `("s", (select_atoms,), "pick atoms")`, `("e", (edit_value,), "set value")`, `("+ -", (nudge_up, nudge_down), "nudge value")`, `("w", (write_draft,), "write draft")`, `("esc", (back_out,), "back out")`.
- chart: `("← →", (select_prev, select_next), "prev / next")`, `("end", (select_latest,), "newest")`, `("a", (toggle_all_cycles,), "all cycles")`.
- app: `("?", (show_keys,), "keys")`, `("t", (show_tail,), "output tail")`, `("r", (refresh_now,), "refresh")`, `("m", (toggle_maximize,), "maximize")`, `("b", (agent_back,), "back")`, `("q", (quit,), "quit")`.

**Tests this plan touches** (current line numbers): `tests/test_monitor.py` — `test_representations_change_what_is_drawn` lines 927–931 (`space, ball, wire, licorice = …` and the check `"licorice differs from ball-and-stick"`), line 943 and 1136 (`representation="space-filling"`), `test_boundary_host_atoms_get_a_ball` lines 1193–1197 (the licorice render and check), `test_the_renderer_is_fast_enough` (line 1305; `time.perf_counter`, best of 3, `< 250`). `tests/test_orcamon.py` — lines 570–571 (`--representation space-filling`), 1251–1252 (`"ball-and-stick"` after the `v` wrap), 1573 (`"1 failed"`), `test_question_mark_lists_every_key` (≈1680–1720; the first check compares the panel text with every BINDINGS description), the summary check at 1231 (`label in summary and job.status.value in summary` — must keep passing unchanged). The `mode_ts` job that `test_the_tui_runs_headless` (line 1202) writes is the model for a job with normal modes.

## Conventions

- Notices and messages are the exact strings this plan gives.
- A TUI test that publishes or reads a view document sets `XDG_STATE_HOME` to its own temporary directory for its whole body (as `test_the_tui_publishes_the_numbering_it_shows` does); every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_px/xdg` and `XDG_STATE_HOME=/tmp/orcamon_px/state`.
- A TUI test that needs the notices wraps `app.notify`: `seen = []`, `real = app.notify`, `app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]`.
- A test that stubs a module function (herdr) restores it in a `finally`.
- Docstrings and comments say why and name the decision (`(D7)`), in the surrounding style.

---

# Phase 1 — reliability and small fixes

### PX1 — the timing test and the teardown race stop flaking (D10)

**Why:** reviewers re-ran suites because `test_the_renderer_is_fast_enough` read 295–310 ms of WALL time under a parallel run (127–166 ms idle), and `_render_detail` raised `NoMatches '#summary'` when a coalesced update fired after `run_test` emptied the screen.
**Depends on:** none.
**Files:** `tests/test_monitor.py`, `src/orcamon/tui/app.py`.

**Do:**
1. Named test change: in `test_the_renderer_is_fast_enough`, measure each run with `time.process_time()` instead of `time.perf_counter()`; keep best of three, the bound `< 250` and the check's label (append ", CPU time" to the label's parenthesis). Update its comment: CPU time is what the renderer costs; wall time measures the machine's load.
2. In `MonitorApp._render_detail`, wrap the four `query_one` calls in `try: … except NoMatches: return` with a one-line comment (a coalesced update can fire after the screen is torn down).

**Acceptance:**
- `HERDR_ENV=0 … tests/test_monitor.py` passes twice in a row while `tests/test_orcamon.py` runs in parallel in another shell (report both monitor runs' timing line).
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 397 `pass` lines; both `0 failure(s)`.

### PX2 — test the herdr image hiding; preview a value on the geometry shown at enter (D11)

**Why:** the person's terminal uses herdr, whose `_hide_image`/`_show_image` path has no test; and since UX3 a value typed while a running job printed a new cycle is refused instead of applied.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `_value_entered`: on a valid number, re-resolve the context (`self._edit_context()`, which notifies and returns None when the picks can no longer be edited) and preview the value on the geometry it returns. Remove the refusal that compared it with the geometry the prompt opened on.
2. In `tests/test_orcamon.py` add `test_a_herdr_pane_hides_its_layer()`, registered right after `test_a_pop_up_is_never_under_the_picture`: stub `herdr_graphics.available` (→ True), `herdr_graphics.cell_size` (→ `CellSize(10, 20)`), `herdr_graphics.set_image` (records its `layer_id`, returns True) and `herdr_graphics.clear` (records its argument); `MonitorApp(root, liveness="mtime", graphics="herdr", notify_mode="off")` on the water job; wait until `set_image` was called once. 3 checks:
   1. `s` opens the prompt: `geometry._covered is True` and `clear` was called with `geometry.LAYER_ID`.
   2. With the prompt open, `app.refresh_all()` and a 1 s pause make no `set_image` call.
   3. `escape`: `geometry._covered is False` and `set_image` is called again within 3 s.
3. Add `test_a_typed_value_lands_on_the_geometry_shown()`, registered right after `test_the_tui_previews_an_edit`, on the water job (text pane): pick `1 0 2`, press `e`, then — with the prompt open — `app.query_one("#chart").select_point(cycle=1)` and `app.update_detail()`; five backspaces, `110`, enter. 1 check: `geometry.draft is not None`, `geometry.draft.where == "cycle 1"` and the title holds `DRAFT set angle 1-0-2 to 110.0°`.

**Acceptance:**
- The 3 + 1 checks pass; every DE6/DE7 and UX3/UX4 test passes unchanged.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 401 `pass` lines; both `0 failure(s)`.

### PX3 — the header says orcamon; folder counts fit (D9)

**Why:** the header reads "MonitorApp"; a folder row's count is cut to `1 running, 1 fai…` in the 17-column status cell.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `MonitorApp.TITLE = "orcamon"`; in `on_mount`, when there is no mirror, `self.sub_title = str(self.root)` (a mirror keeps today's subtitles).
2. `_folder_status`: the parts become `{n} run`, `{n} queued`, `{n} fail`, `{n} flag`, joined by ` · `; counting, ordering, styling and the cut at the column width unchanged.
3. Named test change: `tests/test_orcamon.py` line 1573, `"1 failed"` → `"1 fail"`.
4. Add `test_the_header_names_orcamon_and_the_root()`, registered right after `test_the_job_tree_folds`, on the water job: 1 check, `app.title == "orcamon"` and `app.sub_title == str(app.root)`.

**Acceptance:**
- The new check passes; `test_the_job_tree_folds` passes with the one named change.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 402 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — the geometry pane

### PX4 — CPK, vdW and wireframe (D4)

**Why:** the person works in VMD's terms and needs only three representations; licorice adds nothing for multilayer systems.
**Depends on:** none.
**Files:** `src/orcamon/core/geometry.py`, `src/orcamon/tui/raster.py`, `src/orcamon/tui/geometry_text.py`, `src/orcamon/tui/app.py`, `src/orcamon/cli/__init__.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `core/geometry.py`: `REPRESENTATIONS = ("cpk", "vdw", "wireframe")`, `TEXT_REPRESENTATIONS = ("cpk", "wireframe")`, `REPRESENTATION_NAMES = {"cpk": "CPK", "vdw": "vdW", "wireframe": "wireframe"}`, `View.representation = "cpk"`; `screen_positions` pads for `"vdw"`. Update comments that name the old representations.
2. `tui/raster.py`: `"ball-and-stick"` → `"cpk"`, `"space-filling"` → `"vdw"`; remove licorice (`BOND_RADIUS`'s entry, `LICORICE_RADIUS`, the `_atom_radius` branch). Every other number unchanged.
3. `tui/geometry_text.py`: anything but `wireframe` draws as `cpk`.
4. `tui/app.py`: the pane starts at `"cpk"`; its title shows `REPRESENTATION_NAMES[self.representation]`.
5. `cli/__init__.py`: `snapshot --representation` default `"cpk"` (choices stay `REPRESENTATIONS`).
6. Named test changes, renames only: `tests/test_monitor.py` lines 927–930 become `space, ball, wire = (ink(r) for r in ("vdw", "cpk", "wireframe"))` with the same `space > ball > wire` check, and the check `"licorice differs from ball-and-stick"` (line 931) is REMOVED; lines 943 and 1136 `"space-filling"` → `"vdw"`; lines 1193–1197 render `representation="wireframe"` instead of `"licorice"` and the check becomes `"wireframe gets no boundary ball: the same 13 rows"` with the same `11 <= … <= 15` bound (measured 13). `tests/test_orcamon.py` lines 570–571 `"space-filling"` → `"vdw"` (label too); line 1251–1252 `"ball-and-stick"` → `"cpk"` (label too). Check labels that only name a representation may be renamed the same way.
7. In `tests/test_monitor.py` add `test_the_representations_are_cpk_vdw_and_wireframe()`, registered right after `test_space_filling_is_framed`: 1 check, `REPRESENTATIONS == ("cpk", "vdw", "wireframe")`, `TEXT_REPRESENTATIONS == ("cpk", "wireframe")`, `View().representation == "cpk"` and `not hasattr(raster, "LICORICE_RADIUS")`.
8. In `tests/test_orcamon.py` add, inside `test_snapshot_writes_a_png` right after the `vdw` check, 1 check: `snapshot … --representation licorice` exits 2.

**Acceptance:**
- The two new checks pass; every renamed check passes with its old bound; `grep -rn "ball-and-stick\|space-filling\|licorice" src/orcamon --include=*.py` finds nothing.
- `tests/test_monitor.py`: 306 `pass` lines (one removed, one added); `tests/test_orcamon.py`: 403 `pass` lines; both `0 failure(s)`.

### PX5 — `escape` also stops an animation (D5)

**Why:** with a mode animating (or the molecule rocking) the person wants one key back to a still picture.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `action_back_out`: a live preview → drop it (picks kept); else a mode animating (`mode_index is not None`) or rocking (`_rock_timer is not None`) → `clear_mode()` and stop the rocking (as `o` does), picks kept; else picks → clear them; else nothing.
2. In `tests/test_orcamon.py` add `test_escape_stops_an_animation()`, registered right after `test_escape_backs_out_one_step`, on a job with normal modes written as `test_the_tui_runs_headless` writes `mode_ts` (text pane). 2 checks:
   1. Pick `0 1`, `i`: `mode_index == 0`; `escape`: `mode_index is None` and `selection == (0, 1)`.
   2. `o`: `_rock_timer is not None`; `escape`: `_rock_timer is None` and `selection == (0, 1)`; `escape` again: `selection == ()`.

**Acceptance:**
- The 2 checks pass; `test_escape_backs_out_one_step` and `test_the_tui_previews_an_edit` pass unchanged.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 405 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — the panels

### PX6 — the summary in labelled rows (D2)

**Why:** the method and level are in the summary but buried in a dense first block after the label; the person wants what the job IS at a glance, one fact per row.
**Depends on:** none.
**Files:** `src/orcamon/core/report.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`.

**Do:**
1. In `core/report.py` add `summary_lines(report) -> list[Line]` implementing § Facts' "summary rows" exactly, and `render_summary_plain(report)` / `render_summary_markup(report)` as `_plain`/`_markup` of it. Helpers for the run and level splits are private (`_run_text`, `_level_parts`). `report_lines`, `render_plain` and `render_markup` do not change.
2. `MonitorApp._render_detail` shows `render_summary_markup(build_report(job))` in `#summary`.
3. In `tests/test_monitor.py` add `test_the_summary_rows()`, registered right after `test_plain_and_markup_say_the_same_thing`, building the two `JobReport`s of § Facts directly (every field given). 3 checks:
   1. The finished multilayer report's `render_summary_plain(...).split("\n")` equals § Facts' 11 lines exactly.
   2. The running report's equals § Facts' 7 lines exactly.
   3. For both, `[Text.from_markup(line).plain for line in render_summary_markup(r).split("\n")]` equals the plain lines, and the markup's status segment carries `status_style(r)`.

**Acceptance:**
- The 3 checks pass; `test_plain_and_markup_say_the_same_thing` and `test_report_keys_are_stable` pass unchanged; `orcamon show` on the `_tree` fixture prints the same as before (the CLI tests pass).
- `test_the_tui_runs_headless`'s check "the summary shows the selected job's label and status" passes unchanged (the full label stays row 1).
- `tests/test_monitor.py`: 309 `pass` lines; `tests/test_orcamon.py`: 405 `pass` lines; both `0 failure(s)`.

### PX7 — two panels on the right; the tail behind `t` (D1, D3)

**Why:** the steps table repeats the chart, and the tail panel takes half the column for lines that matter only on a running or failed job.
**Depends on:** PX6.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Remove the `#convergence` Static and the `#tail` RichLog from `compose`, their CSS and border titles, and `_show_tail`'s use from `_render_detail`; `#summary` keeps `height: auto` with `max-height: 20`; `#chart` becomes `height: 1fr`. Drop imports that become unused.
2. `class TailPanel(OverlayScreen)`: a box of `width: 90%`, `height: 80%`, round accent border, border title `f"output · {label}"`, border subtitle `"t or esc close"`, holding a `RichLog` (no wrap, no markup) with the job's `state.tail` lines; every 1 s, when `state.lines_seen` changed, it rewrites the lines (scrolled to the end). `t` and `escape` dismiss it (stopping the key, as `KeysPanel` does).
3. `MonitorApp.BINDINGS` gains `("t", "show_tail", "Output tail")`; `action_show_tail` pushes `TailPanel(job)` for the selected job, or notifies `"no job selected"`.
4. In `tests/test_orcamon.py` add `test_t_shows_the_output_tail()`, registered right after `test_question_mark_lists_every_key`, on the water job. 3 checks:
   1. The app has no widget with id `convergence` or `tail` (`len(app.query("#convergence")) == 0` and likewise `#tail`).
   2. `t` opens a `TailPanel` whose border title is `"output · water"` and whose log's lines include one containing `ORCA TERMINATED NORMALLY`.
   3. `t` closes it; `t` then `escape` closes it too.

**Acceptance:**
- The 3 checks pass; `test_the_tui_runs_headless` and every pop-up test pass unchanged.
- `tests/test_monitor.py`: 309 `pass` lines; `tests/test_orcamon.py`: 408 `pass` lines; both `0 failure(s)`.

### PX8 — a compact key panel (D6)

**Why:** today's panel is one column at 80% of the width and ~45 rows tall, lists `l` and `→` as two "Open" lines, and scrolls on an ordinary terminal; the person likes herdr's compact proportions.
**Depends on:** PX7.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Replace `KEY_LABELS`/`binding_line` and `KeysPanel`'s body with `KEY_PANEL` exactly as § Facts gives it (without the PX10 `D` entry) and a layout of three columns (`Horizontal` of `Vertical`s, `width: auto`), each group a title line (accent colour, bold) and one line per entry: the keys bold, padded to 6 columns, then the text. The box: `width: auto`, `height: auto`, `padding: 0 1`, round accent border, `border_title = "keys"`, `border_subtitle = "esc close"`, centred. `escape` and `?` close it as today.
2. Named test change: in `test_question_mark_lists_every_key`, the first check's `descriptions` become the texts of `KEY_PANEL`'s entries (label and the rest of the check unchanged).
3. Add `test_the_key_panel_is_compact_and_complete()`, registered right after `test_question_mark_lists_every_key`. 2 checks:
   1. The set of actions in `KEY_PANEL` equals the set of actions in `JobTree.BINDINGS`, `ConvergencePlot.BINDINGS`, `GEOMETRY_BINDINGS` and `MonitorApp.BINDINGS` together.
   2. At `run_test(size=(180, 50))`, after `?`, the panel's box region is at most 100 cells wide and 26 rows tall.

**Acceptance:**
- The 2 new checks pass and the named check passes.
- `tests/test_monitor.py`: 309 `pass` lines; `tests/test_orcamon.py`: 410 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — the trash

### PX9 — `core/trash.py`: move a job directory into the root's trash (D8)

**Why:** the person wants to clear dead jobs from the tree without leaving the TUI; the move must be instant, reversible and unable to reach outside the root.
**Depends on:** none.
**Files:** `src/orcamon/core/trash.py` (new), `tests/test_monitor.py`.

**Do:**
1. `src/orcamon/core/trash.py`, standard library only: `TRASH_DIR = ".orcamon-trash"`; `class TrashError(ValueError)`; `trash_target(root, job_dir, stamp) -> Path` = `root / TRASH_DIR / stamp / job_dir.relative_to(root)` (both resolved); `move_to_trash(root, job_dir, stamp=None) -> Path` — `stamp` defaults to `time.strftime("%Y-%m-%dT%H-%M-%S")`; refuses `job_dir` equal to the root (`TrashError("the root itself cannot go to the trash")`), not inside the root (`TrashError(f"{job_dir} is not inside {root}")`), already inside the trash (`TrashError("it is already in the trash")`), and an existing target (`TrashError(f"{target} exists: nothing moved")`); creates the target's parent and `os.rename`s. `dir_summary(path) -> tuple[int, int]` (files, bytes, walking the tree) and `format_size(n) -> str` (`B` under 1024, then `KB`, `MB`, `GB` with one decimal).
2. In `tests/test_monitor.py` add `test_a_job_moves_into_the_trash()`, registered right after `test_a_draft_is_a_new_job_beside_the_old`, on a temp root with `a/j/job.inp` and `b/job.inp`. 4 checks:
   1. `move_to_trash(root, root / "a" / "j", stamp="T1")` returns `root / ".orcamon-trash" / "T1" / "a" / "j"`, which holds `job.inp`, and `root / "a" / "j"` no longer exists.
   2. `[r.label for r in discover(root, ())] == ["b"]` (the trash is hidden from discovery).
   3. The root, a path outside it and a path inside the trash raise the three messages of step 1, and nothing moves.
   4. A second job at `a/j` moved with the same stamp raises `f"{target} exists: nothing moved"` and stays in place; `format_size(512) == "512 B"`, `format_size(1536) == "1.5 KB"`, `format_size(5 * 1024 ** 2) == "5.0 MB"`.

**Acceptance:**
- The 4 checks pass; `test_the_core_needs_only_the_standard_library` passes (it imports `orcamon.core.trash`).
- `grep -nE "rmtree|os\.remove|unlink" src/orcamon/core/trash.py` finds nothing.
- `tests/test_monitor.py`: 313 `pass` lines; `tests/test_orcamon.py`: 410 `pass` lines; both `0 failure(s)`.

### PX10 — `D` moves a job to the trash, after a `y` (D7)

**Why:** the delete itself, with every refusal that keeps it from touching a running job, a shared directory or a remote machine.
**Depends on:** PX8, PX9.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `JobTree.BINDINGS` gains `("D", "delete_job", "Move to trash")`; add the PX10 entry to `KEY_PANEL`'s jobs group. `action_delete_job` asks the app: `self.app.delete_job(row)` for the current row.
2. `MonitorApp.deletes_refused() -> str | None`: `f"this TUI mirrors {self.mirror.spec}: delete jobs on the machine that holds them"` with a mirror, else None. `delete_job(row)` refuses with a notice (severity error) and no prompt, in this order: the mirror; a folder row (`"D moves a job, not a folder: open it and pick the job"`); status running, stalled?, quiet or queued, or `runner.driver_pids(job.state.path, job.state.stem)` non-empty (`f"{label} is {status}: stop it before moving it to the trash"`); the job directory is the root (`f"{label} sits in the root itself: move its files by hand"`); `discover(job_dir, ())` finds more than one job (`f"{rel} holds {k} jobs: D moves only a directory with one job in it"`, `rel` the directory relative to the root). Otherwise it pushes `ConfirmPrompt` (an `OverlayScreen`) reading `f"move {rel} ({files} files, {format_size(bytes)}) to .orcamon-trash/? y moves it, n or esc keeps it"`; `y` dismisses True, `n`/`escape` False.
3. On True: `trash.move_to_trash(self.root, job_dir)` (`TrashError` → notice); notify `f"moved {rel} to {target relative to the root}"`; remove the job from `self.jobs`, `_rendered_rows`, `_gone` and `_cached_offsets`; when it was selected, select the job of the row the cursor lands on after `_rebuild_rows()` (or none).
4. In `tests/test_orcamon.py` add `test_d_moves_a_job_to_the_trash()`, registered right after `test_the_job_tree_folds`: a root with `_water_job(root, "water")`, `_water_job(root, "water2")`, a directory `pair` with `opt.inp` and `freq.inp` (both `_OPT_FREQ`, no output) and `_water_job(root, "f/x")`; text pane; notify spy; `E` to open every folder. 6 checks:
   1. Cursor on `water2`, `D`: a `ConfirmPrompt` whose text contains `move water2 (2 files,` and `to .orcamon-trash/`; `n`: closed, `root / "water2"` still exists.
   2. `D`, `y`: `root / "water2"` is gone; exactly one `root / ".orcamon-trash" / * / "water2"` exists and holds `job.inp`; no job labelled `water2` in `app.jobs` and no row keyed `water2`; `seen` holds a message starting `moved water2 to .orcamon-trash/`.
   3. Cursor on `pair/opt`, `D`: no prompt; `seen` holds `pair holds 2 jobs: D moves only a directory with one job in it`.
   4. Cursor on `dir:f`, `D`: no prompt; `seen` holds `D moves a job, not a folder: open it and pick the job`.
   5. `water`'s job status set to `Status.RUNNING` by the test, cursor on `water`, `D`: no prompt; `seen` holds `water is running: stop it before moving it to the trash`.
   6. `app.deletes_refused = lambda: "this TUI mirrors h:/x: delete jobs on the machine that holds them"`, cursor on `water`, `D`: no prompt; `seen` holds that message; then `del app.deletes_refused`.

**Acceptance:**
- The 6 checks pass; `test_the_key_panel_is_compact_and_complete` passes with `D` added; `grep -nE "rmtree|os\.remove|\.unlink\(" src/orcamon/tui/app.py` shows no new call on a job's files (the view-file cleanup in `on_unmount` is the only `unlink`).
- `tests/test_monitor.py`: 313 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

---

# Phase 5 — documentation and a try-out

### PX11 — README and the shipped skill

**Why:** the README describes four panels, `ball-and-stick`/`space-filling`/`licorice`, and no `t`, `D` or trash; the skill must tell an agent it never deletes jobs.
**Depends on:** PX4, PX5, PX7, PX8, PX10.
**Files:** `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. README: regenerate the `orcamon snapshot` `--help` block with `COLUMNS=90 XDG_CACHE_HOME=/tmp/orcamon_px/xdg XDG_STATE_HOME=/tmp/orcamon_px/state .venv/bin/orcamon snapshot --help`, verbatim.
2. README TUI section: the layout is the job tree and the molecule on the left, the summary and the convergence chart on the right; the summary's rows (one sentence); `t` shows the output tail; representations `CPK`, `vdW` and `wireframe` (the text pane: CPK and wireframe); `escape` order (preview, animation, picks); `D` moves a job's directory to `<root>/.orcamon-trash/<time>/…` after a `y`, refusing running jobs, shared directories and remote roots; nothing empties the trash and a job is restored by moving it back. Remove every mention of the steps panel, the tail panel, `ball-and-stick`, `space-filling` and `licorice`.
3. `SKILL.md` `## Working beside a person`: add "The person can move a finished or failed job's directory to `<root>/.orcamon-trash/` with `D`; never delete, move or rename job files yourself." Replace any representation names with CPK, vdW and wireframe.

**Acceptance:**
- `grep -n "ball-and-stick\|space-filling\|licorice\|geometry steps\|output tail panel" README.md src/orcamon/SKILL.md` finds nothing; `grep -n "orcamon-trash" README.md src/orcamon/SKILL.md` finds at least one line in each.
- The README `snapshot` block equals `COLUMNS=90 … orcamon snapshot --help` (diff empty).
- The four skill tests pass.
- `tests/test_monitor.py`: 313 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

### PX12 — the person tries it `[HUMAN-GATE]`

**Why:** layout, proportions and the key panel's look are judged in the person's own terminal.
**Depends on:** PX11.
**Gate:** Ask the person, after they have used the TUI on their own tree (summary, `t`, `?`, `v` through CPK/vdW/wireframe, `escape` on a mode, `D` then `n` on a job they keep):
1. Does the summary show what you need, in the right order? Default: yes.
2. Is the `?` panel's size and look right? Default: yes.
3. Are the representations right, including the environment's look on a multilayer job? Default: yes.
4. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog for a follow-up plan; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_TUI_POLISH_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person: what changed (two panels on the right, `t`, `D` and the trash, CPK/vdW/wireframe, `escape`, the compact `?`) and the four questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Emptying or browsing the trash, and restoring from the TUI.
2. Deleting folders, single files, or outputs only (D7 moves one job's directory).
3. A CLI command that deletes or moves jobs; agents never delete.
4. Per-layer representation choices (QM in one style, environment in another) beyond today's multilayer drawing.
5. Changing `orcamon show`'s text or any JSON document.
6. Theme or colour customisation.

## Progress template

```markdown
# orcamon — the TUI, trimmed and polished — Progress

Plan: `docs/plans/PLAN_ORCAMON_TUI_POLISH.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PX1 timing test and teardown race | TODO | | | |
| PX2 herdr hiding test, typed value re-resolved | TODO | | | |
| PX3 header and folder counts | TODO | | | |
| PX4 CPK, vdW, wireframe | TODO | | | |
| PX5 escape stops an animation | TODO | | | |
| PX6 summary rows | TODO | | | |
| PX7 two panels and t | TODO | | | |
| PX8 compact key panel | TODO | | | |
| PX9 core trash | TODO | | | |
| PX10 D moves a job to the trash | TODO | | | |
| PX11 README and skill | TODO | | | |
| PX12 the person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 306 pass, 0 failure(s) | 397 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
