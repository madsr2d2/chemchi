# orcamon — the TUI: picking what you see, a job tree, pop-ups you can read, a key panel (UX1–UX11)

**Written:** 2026-10-02. **Verified against:** `master` at `8144703` (the direct-edit run, `PLAN_ORCAMON_DIRECT_EDIT.md`, complete and reviewed). Both suites were run at this commit; every hand-derived value below was produced by a prototype on it: the pixel picking against `tui/raster.py`'s own owner buffer, the contact rule on fixture F and on a real 137-atom geometry, the tree order through `discover`, and a kitty pane run headless under `run_test`.
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_TUI_UX_PROGRESS.md` (template at the end).

The person used the new editor and found the TUI in their way. A pop-up opened over the geometry pane is hidden under the pixel image (herdr and kitty draw it in a layer above Textual's cells), so they cannot see what they type. Clicking an atom picks the atom whose CENTRE is nearest, within 1.5 cells, whatever the zoom: a click on the edge of a zoomed-in ball misses, and where two atoms overlap a back atom whose centre is nearer wins over the one in front. There is no key to clear the picks; `d` (bond distances) is redundant now that picking measures; the job list truncates six-level paths into a 40-column cell; and the footer lists keys no one can read. This plan fixes those and the three follow-ups of the direct-edit review (misplaced documentation, an angle edit that reports no near miss for a one-atom arm, and `+`/`-` recomputing the bonds up to six times per press). **The goal a deviation must still meet:** a click picks the atom drawn under it, front first; every pop-up is readable over a pixel pane; the job list is a tree that folds; `?` shows every key; and no existing command, JSON document or test changes except where a task names the change.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ux/xdg XDG_STATE_HOME=/tmp/orcamon_ux/state .venv/bin/python tests/test_monitor.py` | 290 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ux/xdg XDG_STATE_HOME=/tmp/orcamon_ux/state .venv/bin/python tests/test_orcamon.py` | 374 `pass` lines, last line `0 failure(s)` | ~40 s; give the bash call a timeout of at least 240000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_ux/xdg /tmp/orcamon_ux/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs; each task names the test after which it is registered.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup — EXCEPT the three assertions UX2 names and the two cursor-moving setup lines UX8 names, which those tasks change on purpose;
- a Textual behaviour a task relies on does not hold in the installed Textual 8.2.8 (key names `question_mark`, `plus`, `minus`; `ModalScreen` mount and unmount; `DataTable.clear`, `ordered_rows`, `get_cell`, `move_cursor`; `pilot.click(selector, offset=…)`);
- a kitty pane cannot be driven under `run_test` the way § Facts says it can;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never touch `/home/madsr2d2/masterThesis`**. Every test builds a synthetic tree.
- **Never start ORCA**, real or fake, and never signal a process.
- Never let a test or a manual command read or write the person's own state or cache: TUI tests that publish or read a view document set `XDG_STATE_HOME` to their own temporary directory (as `test_the_tui_publishes_the_numbering_it_shows` does); every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_ux/xdg` and `XDG_STATE_HOME=/tmp/orcamon_ux/state`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value, tolerance or setup, except the three assertions UX2 names and the two setup lines UX8 names.
- Never define the same top-level name in both `tests/test_monitor.py` and `tests/test_orcamon.py`.
- Never add a dependency. `core` and `cli` import only the standard library at module level; numpy belongs to `tui/` (`tui/jobtree.py`, new in UX7, imports neither numpy nor Textual).
- Never change `REPORT_SCHEMA`, `steer.STEER_SCHEMA` or any `--json` key set.
- Never change `core/geometry.pick_atom`, `screen_positions`, `geometry.bonds()`, `BOND_CUTOFF` or `edit.bonded_pairs()`: the text pane and the fallback keep today's picking, and the bond rules are shared.
- Never remove `View.show_distances`, the renderer's distance labels or `orcamon snapshot --distances`: UX5 removes only the TUI key.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.

## Scope

**In scope:** README and skill paragraph placement; near-miss contacts for `set_angle`; caching the bond list an edit starts from; pop-ups that hide the pixel image; removing `d`; `escape` that clears the picks; picking from the renderer's owner buffer; the job tree (a pure row builder and the TUI widget); the `?` key panel replacing the footer; README and skill; tests.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | Clearing the picks is `escape`, layered: with a preview live, `escape` drops the preview and keeps the picks; with none, `escape` clears the picks. | user, 2026-10-02 |
| D2 | When the TUI starts, folders holding a job that needs a look are open and the rest are collapsed. "Needs a look": status running, stalled?, quiet, queued, failed or stopped, or any attention flag. The folders above the selected job are open too. This is decided ONCE, at the first scan after which every job is parsed; before that every folder is collapsed except those above the selected job. After it, only the person, a focus (agent or draft) and `E`/`W` change folds; a job that later needs a look does not open its folder, its folder row's count says so. | user (default), planner (details), 2026-10-02 |
| D3 | The follow-ups of the direct-edit review are in this plan (UX1–UX3). | user, 2026-10-02 |
| D4 | `d` (bond distances) leaves the TUI: picking two atoms measures them. The renderer keeps distance labels for `orcamon snapshot --distances`. | user, 2026-10-02 |
| D5 | A pixel pane picks from the owner buffer of the last frame it drew: the click's cell is mapped into that frame; the pixel at the cell's centre names the atom drawn there (a bond half names the atom it touches); when the centre pixel is background, the most frequent atom in the cell's pixels wins (ties to the lower index); when the cell holds no atom pixel at all, or the frame is stale (other atoms, another view, a mode animating), today's geometric `pick_atom` decides. The text pane keeps `pick_atom`. So a click anywhere on a ball picks it and the front atom wins. | user (asked), planner (method), 2026-10-02 |
| D6 | Every pop-up (`s`, `e`, `w`, `?`) is an `OverlayScreen`, which hides the pixel image while it is open (kitty: delete the image; herdr: clear the layer) and redraws it when it closes; while hidden, no push, self-heal or refresh may place it again. The text pane needs nothing: its cells are Textual's. | planner, 2026-10-02 |
| D7 | The job list becomes a tree inside the existing `DataTable`, so the status, cycle, neg eig and wall time columns stay. Folder rows are keyed `dir:<path>`, job rows by the job's label as today. A folder that is not a job and has exactly one child folder merges with it (`b/c/`). Children keep the order in which their jobs appear in `app.jobs` (discovery order, later discoveries last), so a tree with no folders lists exactly `app.jobs` in order. Display: two spaces per depth; a folder `▾ name/` or `▸ name/`; a job `  name` (two spaces where the marker would be); a job that is also a folder carries the marker and no slash. A name too long for the column ends in `…`. | user (asked for a tree), planner (design), 2026-10-02 |
| D8 | Tree keys on the job list: `j`/`down` and `k`/`up` move; `l`/`right` opens a closed folder, or moves into an open one's first row; `h`/`left` closes an open folder, or moves to the row's parent folder; `enter`/`space` toggles a folder; `E` opens every folder, `W` closes every folder. A highlighted folder row leaves the detail panes on the last job. A focus (agent `orcamon focus`, a draft written with `w`, `b`) opens the folders above its job. | planner, 2026-10-02 |
| D9 | A folder row's status cell counts what needs a look below it: `{n} running` (running, stalled?, quiet), `{n} queued`, `{n} failed` (failed, stopped), `{n} flagged` (any other status with a flag), joined by `, `, empty when nothing needs a look, ending in `…` past the column width; styled as the most severe present (failed, then running, then queued, then flagged). Unparsed and gone jobs are not counted. | planner, 2026-10-02 |
| D10 | `?` opens a key panel: a centred `OverlayScreen` listing the keys in four groups — jobs, chart, geometry, app — read from the widgets' own `BINDINGS`, so it cannot drift; `?` or `escape` closes it. The footer goes. | user (asked), planner (groups), 2026-10-02 |
| D11 | An angle edit's closest new contact ignores the pairs bonded or sharing a bonded neighbour (1-2 and 1-3) in the geometry before the edit, instead of every pair touching the edited bond's two atoms; so a one-atom arm (the hydrogen of the motivating edit) reports its approach to other atoms. Only `set_angle` changes; rotations, dihedrals and distances keep today's rule, whose results the existing tests pin. This deliberately changes three assertions (UX2). | planner, 2026-10-02 |
| D12 | The bond list an edit starts from is cached by the identity of the atom list (one entry, holding the list so its id cannot be reused); the TUI asks `selection_problem` once per (geometry, picks) and `preview` does not re-check what its caller checked. | planner, 2026-10-02 |
| D13 | Commits go straight to `master`, one per task. The plan is committed by itself before the run; the orchestrator starts the progress file. | user, 2026-10-02 |

## Facts (verified 2026-10-02)

**Environment.** Repository `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3), Textual 8.2.8: key names `question_mark`, `plus`, `minus` (`textual.keys._character_to_key`); `Widget.notify` reaches `App.notify`. App-level `escape` does nothing in this app (Textual's own escape only minimizes a widget maximized through `Screen.maximize`, which orcamon does not use; its `m` toggles a CSS class). `MonitorApp(root, liveness="mtime", graphics="kitty", notify_mode="off")` runs under `app.run_test(size=(180, 50))`: the geometry pane is a `KittyGeometryImage`, its content is 94×30 cells, `_pick_frame` returns `(900, 750)`, and its escape sequences go through `self._write(data)` to the headless driver.

**`src/orcamon/tui/kitty.py`.** `transmit(png, image_id, col, row, cols, rows)` writes chunks whose first carries `a=T`; `place(image_id, col, row, cols, rows)` carries `a=p`; `delete(image_id)` is `"\x1b_Ga=d,d=i,i={image_id}\x1b\\"`. **`src/orcamon/tui/herdr_graphics.py`.** `set_image(image, grid_cols=…, grid_rows=…, viewport_col=…, viewport_row=…, layer_id=…)`, `clear(layer_id)`.

**`src/orcamon/tui/raster.py`.** `render(atoms, view=None, *, qm_atom_indices=None, size_px=(900, 750), bond_list=None) -> Image` (line 491). It composites two `_Layer`s into `frame` (`frame.owner`: (h, w) int, −1 where nothing is drawn; `0..n-1` an atom's sphere; `n + i` a bond half touching atom i, `_bond_owner(i, n)`), adjusts `frame.owner` for see-through, then draws labels and rings onto the image without touching `owner`. `project(atoms, view, size_px) -> (sx, sy, depth, scale)`. `BALL_SCALE = 0.28`. `tui/geometry_render.render(...)` (line 38) forwards to `raster.render`.

**`src/orcamon/core/geometry.py`.** `pick_atom(atoms, view, frame, cells, click)` (line 374): nearest projected centre within `PICK_RADIUS_CELLS = 1.5` cells (rows counted double), ties to the nearest viewer; hidden hydrogens skipped. `screen_positions(atoms, view, frame)` equals `raster.project`. `View` is a dataclass (`elev, azim, zoom, pan, representation, fog, show_labels, show_distances, show_hydrogens, see_through, selected`).

**`src/orcamon/core/edit.py`.** `bonded_pairs(atoms)`; `_contacts(before_pairs, after, moved, edited) -> (new_bonds, closest)`, where `closest` skips every pair with an atom in `edited` and every pair in `before_pairs`; `set_angle` calls it with `edited = (min(b, mover), max(b, mover))`; `rotate_bond`, `set_distance`, `set_angle` each call `bonded_pairs(atoms)` once for the geometry they start from, and `_contacts` calls `bonded_pairs(after)` once. `selection_problem(atoms, selection)` runs `set_value` at the current value. Measured on a 14 739-atom water box: `bonded_pairs` 51 ms, one `set_value` 107 ms, one TUI `+` ≈ 320 ms (six `bonded_pairs`).

**`src/orcamon/tui/app.py`** (2367 lines). `GEOMETRY_BINDINGS` (line 407) holds `("d", "toggle_distances", "Distances")` and, from the last run, `e`, `plus`, `minus`, `escape` (`discard_draft`), `w`. `AtomPrompt(ModalScreen)` (462) and `ValuePrompt(ModalScreen)` (496). `RotatableGeometryImage` (529): `view()` (605), `set_selection` (920), `_edit_context` (929; calls `selection_problem`), `preview(target)` (1010; calls `_edit_context` again), `action_discard_draft` (1041), `on_click` (1117; `pick_atom` on `_pick_frame`). `KittyGeometryImage` (1169): `_heal` (1255), `_push` (1289; renders under no lock, writes `kitty.transmit` under `_write_lock` unless stale), and a `kitty.delete` under the lock at line 1225. `TextGeometry` (1331). `HerdrGeometryImage` (1382): `_push` (1496; `herdr_graphics.set_image` under the lock). `MonitorApp` (1548): `BINDINGS` `q r m b`; `_note_cache` (1691); `compose` (1702) yields `Header`, the `DataTable(id="job_table")`, the geometry pane, the detail column and `Footer()` (1721); `on_mount` (1723) adds the five columns (`job` 40, `status` 17, `cycle` 7, `neg eig` 9, `wall time` 10; keys `job status cycle neg_eig wall_time`) and one row per job keyed by its label, and sets `selected_label` to the first job; `_select_label` (1830) moves the cursor with `table.get_row_index(label)`; `_apply_discovery` (2051) appends new jobs and rows and marks gone ones; `_apply_scan` (2093) updates the four cells of changed jobs (cached in `_rendered_rows`); `on_data_table_row_highlighted` (2173) sets `selected_label` from the row key; `_publish_view` (2228) caches `selection_problem` in `_note_cache`. `ConvergencePlot.BINDINGS`: `left right end a`.

**`src/orcamon/core/status.py`.** `Status` values: `not run`, `queued`, `failed`, `finished`, `stalled?`, `running`, `quiet`, `stopped`. `STATUS_STYLE` and `FINISHED_WITH_FLAGS_STYLE` come from `core/report.py`.

**`src/orcamon/core/discovery.py`.** `discover(root, exclude)` returns jobs sorted by path: for the tree fixture of § Fixtures the order is `a/bad, a/ok, b/c/deep, top`.

**Fixtures and hand-derived values.**
- F = `[("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0), ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]`, bonds (0,1), (0,2), (1,3), (3,4).
  - `set_angle(F, 0, 1, 3, 90.0)`: after it, the pairs between the moved {3, 4} and the rest that are neither bonded nor 1-3 are (2,3) 2.0035 Å, (0,4) 2.1213, (2,4) 2.2392; (1,4) at 1.5 Å and (0,3) at 1.8708 Å are 1-3. D11's `closest` rounds to `(2.0035, 2, 3)` (today `(2.1213, 0, 4)`); the CLI line becomes `closest new contact: 2 H-3 O 2.003 Å` (today `closest new contact: 0 C-4 H 2.121 Å`). With `move=0` it stays `(2.0035, 2, 3)`.
  - `set_angle(F, 1, 3, 4, 120.0)` moves `[4]` only; H4 → (2.223607, 1.447214, 0.866025); today `closest is None`; under D11 it rounds to `(2.7909, 0, 4)`.
  - On the motivating real geometry (read-only prototype), `set_angle(…, 133, 134, 135, 100)` reports H135's closest new contact as H114 at 2.505 Å, where today it prints `none`.
- PAIR = `[("O", 1.0, 0.0, 0.0), ("C", -1.0, 0.3, 0.0)]`, `View(elev=0, azim=0)` (screen x = 100 + y·scale, depth = x), size (200, 100), cells (20, 10): `project` gives sx = (95.037, 104.963), sy = 50, scale 33.087; the front O's ball (radius 0.28 × 1.52 Å = 14.1 px) covers C's centre. Owner picking: cell (10, 5) → 0, (11, 5) → 1, (9, 5) → 0, (2, 5) → None, (10, 1) → None; `pick_atom` at (10, 5) gives 1. At `zoom=3.0`: cells (5, 5) and (6, 5) → 0 where `pick_atom` gives None. Rendered at (70, 35) and read with cells (20, 10): (10, 5) → 0, (11, 5) → 1, (2, 5) → None.
- CC = `[("C", 0.0, -0.75, 0.0), ("C", 0.0, 0.75, 0.0)]`, `View(elev=0, azim=0, representation="wireframe")`, size (200, 100), cells (20, 10): a bonded wireframe pair draws no spheres, only bond halves; cells (5..15, 5) → `[None, 0, 0, 0, 0, 1, 1, 1, 1, None, None]`.
- The tree fixture (`tests/test_orcamon.py` helpers): `_water_job(root, "top")`, `_water_job(root, "b/c/deep")`, `_water_job(root, "a/ok")` (finished), and `a/bad` with `job.inp` = `_OPT_FREQ`, `job.out` = `_ERROR_OUT` (failed, flag `failed`). Labels in discovery order: `a/bad, a/ok, b/c/deep, top`.
- The water fixture `_water_job`: latest geometry O0 (0.2, 0, 0), H1 (1.16, 0, 0), H2 (−0.04, 0.93, 0); angle 1-0-2 104.5°.

**Tests that pin today's behaviour and must keep passing:** `test_a_click_picks_the_atom_under_it` (`pick_atom`), `test_the_tui_picks_atoms_by_click` (text pane clicks), `test_the_tui_runs_headless` (on the `_tree` fixture, which is NESTED: `B97-3c_XTB /pair/freq`, `B97-3c_XTB /pair/opt` and `ts/final` beside flat jobs; it moves the table cursor with `table.move_cursor(row=app.jobs.index(mode_job))` at line 1262 and `table.move_cursor(row=app.jobs.index(no_freq))` at line 1277, which assume a row per job in `app.jobs` order, presses `r` and finds a later job), `test_the_tui_selects_atoms_by_number`, the focus and `b` tests, the DE6/DE7 preview and draft tests.

## Conventions

- Error and notice texts are the exact strings this plan gives.
- A TUI test that needs the notices wraps `app.notify`: `seen = []`, `real = app.notify`, `app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]`.
- A test that needs a kitty pane's writes wraps the pane's `_write` the same way into a list `writes`.
- Row keys of the job table in tests: `[row.key.value for row in table.ordered_rows]`; a cell: `str(table.get_cell(key, "job"))`, and the plain text of a `Text` cell via `.plain`.
- Docstrings and comments say why and name the decision (`(D5)`), in the surrounding style.

---

# Phase 1 — follow-ups from the direct-edit review

### UX1 — put the angle and draft text after the paragraph it interrupts

**Why:** DE8 inserted the `--set-angle`/`--draft` sentences inside the first paragraph of "Changing a geometry", so "The smaller side moves (`--move ATOM` picks the other) … It refuses atoms that are not bonded …" now reads as if it described `--draft` (`README.md` ≈ lines 296–310, `src/orcamon/SKILL.md` ≈ lines 155–170).
**Depends on:** none.
**Files:** `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. In each file, in the first paragraph under `## Changing a geometry`, cut the text from "`--set-angle A B C DEG`" (README: "`--set-angle A B C DEG` sets the angle at B"; skill: the same words) through "A check error exits 1 and keeps the files." inclusive.
2. Paste it as a paragraph of its own directly after that paragraph's last sentence (the one ending "…contact is not one."), with one blank line before and after. Re-wrap both paragraphs to the file's line width. Change no words.

**Acceptance:**
- In both files the paragraph that starts with "`orcamon edit JOB --rotate-bond I J DEG -o new.xyz`" no longer contains `--set-angle` or `--draft`, and the next paragraph starts with "`--set-angle A B C DEG`".
- No word changed, only their order: for each of the two files, `diff <(git show HEAD~1:README.md | tr -s ' \n' '\n\n' | sort) <(tr -s ' \n' '\n\n' < README.md | sort)` prints nothing (likewise with `src/orcamon/SKILL.md`).
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 374 `pass` lines; both `0 failure(s)`.

### UX2 — an angle edit reports its near misses (D11)

**Why:** `set_angle` passes `_contacts` the edited pair (vertex, mover), and `_contacts` skips every pair touching either atom; for a one-atom arm that is every pair, so the motivating edit printed `closest new contact: none` although H135 came to 2.50 Å of H114.
**Depends on:** none.
**Files:** `src/orcamon/core/edit.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. Add a keyword parameter to `_contacts`: `near: set | None = None`. When given, `closest` skips the pairs in `near` (and the pairs already in `before_pairs`) INSTEAD of every pair touching `edited`; `new_bonds` is computed exactly as today. Default None keeps today's behaviour for every other caller.
2. Add `_near_pairs(pairs, n) -> set[tuple[int, int]]`: every `(i, j)`, `i < j`, that is bonded or shares a bonded neighbour, from the bond list `pairs` of the geometry BEFORE the edit.
3. In `set_angle`, call `_contacts(pairs, after, moved, (min(b, mover), max(b, mover)), near=_near_pairs(pairs, len(atoms)))`. Update its docstring (D11: why only angles).
4. Change exactly these three existing assertions, and nothing else in them: `tests/test_monitor.py` in `test_set_angle_turns_one_arm`, `contact(wide) == (2.1213, 0, 4)` → `contact(wide) == (2.0035, 2, 3)`; `tests/test_orcamon.py` in `test_edit_sets_an_angle` and in `test_edit_drafts_a_job`, the expected line `"closest new contact: 0 C-4 H 2.121 Å"` → `"closest new contact: 2 H-3 O 2.003 Å"`.
5. In `tests/test_monitor.py` add `test_an_angle_edit_reports_near_misses()`, registered right after `test_set_angle_turns_one_arm`, with exactly 2 checks:
   1. `set_angle(F, 1, 3, 4, 120.0)`: `moved == [4]`, H4 rounds to `("H", 2.223607, 1.447214, 0.866025)`, and `closest` rounded to 4 is `(2.7909, 0, 4)` (it was None).
   2. `set_angle(F, 0, 1, 3, 90.0)`: `closest` rounded is `(2.0035, 2, 3)` — not the 1-3 pairs (1, 4) at 1.5 Å or (0, 3) at 1.8708 Å — and `rotate_bond(F, 0, 1, 90.0).closest` still rounds to `(2.8723, 2, 3)` (rotations keep today's rule).

**Acceptance:**
- The diff of `tests/` changes exactly the three named lines and adds the new test.
- `tests/test_monitor.py`: 292 `pass` lines; `tests/test_orcamon.py`: 374 `pass` lines; both `0 failure(s)`.

### UX3 — `+`/`-` stop recomputing the bonds (D12)

**Why:** one `+` press computes `bonded_pairs` six times (twice in each of `_edit_context`'s `selection_problem`, `preview`'s second `_edit_context`, and `set_value`): ≈320 ms on a 15 000-atom system, all on the UI thread.
**Depends on:** UX2.
**Files:** `src/orcamon/core/edit.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `edit.py` add `_pairs_for(atoms) -> list`: a one-entry module cache `_PAIRS = (atoms, pairs)`; when `_PAIRS[0] is atoms` return its pairs, else compute `bonded_pairs(atoms)` (the module-level name, looked up at call time), store `(atoms, pairs)` and return them. Use it where `rotate_bond`, `set_dihedral` (through `rotate_bond`), `set_distance` and `set_angle` take the bond list of the geometry they START from. `_contacts`' `bonded_pairs(after)` stays uncached. Callers must not mutate the returned list.
2. In `MonitorApp` add `selection_note(atoms, selection) -> str | None`, the `_note_cache` lookup `_publish_view` does today (moved, not copied); `_publish_view` and `RotatableGeometryImage._edit_context` both call `self.app.selection_note(...)`.
3. `preview` takes `(base, selection, target)` from its callers (`_value_entered` and `_nudge` already have them from `_edit_context`) and does not call `_edit_context` again. `_value_entered` keeps the `(base, selection)` the prompt was opened for, and checks `self.draft`-independent state only.
4. In `tests/test_monitor.py` add `test_an_edit_reuses_the_bonds_it_starts_from()`, registered right after `test_an_angle_edit_reports_near_misses`, with 1 check: with `edit.bonded_pairs` wrapped to count its calls (restored in a `finally`) and `edit._PAIRS` reset, `set_value(F, (0, 1, 3), 90.0)` twice on the SAME list makes 3 calls (1 for the start, 1 per `after`), where today it makes 4.
5. In `tests/test_orcamon.py` add `test_a_nudge_computes_the_bonds_once()`, registered right after `test_the_tui_previews_an_edit`, on the water job (own `XDG_STATE_HOME`): pick `1 0 2`, press `plus`, pause 0.3 s, then count `edit.bonded_pairs` calls (wrapped as above) over a second `plus` and a 0.3 s pause: exactly 1. 1 check.

**Acceptance:**
- Both new checks pass; `test_set_angle_turns_one_arm`, `test_edits_move_one_side_and_report_contacts` and every DE6/DE7 test pass unchanged.
- Manual: on the 14 739-atom water box of § Facts (O at 3.1 Å spacing, 17³, H at +0.96 x and (−0.24, +0.93)), `selection_problem(atoms, (1, 0, 2))` followed by `set_value(atoms, (1, 0, 2), 110.0)` twice on the same list: the second pair together takes under 150 ms (it was ≈214 ms). Report the measured time.
- `tests/test_monitor.py`: 293 `pass` lines; `tests/test_orcamon.py`: 375 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — the geometry pane

### UX4 — pop-ups hide the pixel image while they are open (D6)

**Why:** herdr and kitty draw the molecule in a layer above Textual's cells, so the `s`, `e` and `w` prompts — and the `?` panel to come — are drawn underneath it; the person cannot see what they type.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Add `class OverlayScreen(ModalScreen)`: `on_mount` calls `self.app.cover_graphics(True)`, `on_unmount` calls `self.app.cover_graphics(False)`. `AtomPrompt` and `ValuePrompt` derive from it instead of `ModalScreen`.
2. `MonitorApp.cover_graphics(covered: bool)`: keep a count `self._overlays` (never below 0) and call `self.query_one("#geometry").set_covered(self._overlays > 0)`; a missing pane (`NoMatches`) is ignored.
3. `RotatableGeometryImage`: `self._covered = False` in `__init__`; `set_covered(covered)` stores it and, only when it CHANGES, calls `self._hide_image()` (covered) or `self._show_image()` (uncovered). The base versions do nothing (the text pane).
4. `KittyGeometryImage`: `_hide_image` takes a fresh sequence number and writes `kitty.delete(self.IMAGE_ID)` under `_write_lock` (as line 1225 does) and forgets `_placed_region`; `_show_image` pushes a full frame (`self._push(self._next_seq(), quality="full")`). `_push` returns without writing when `self._covered` (checked under the lock, beside `_is_stale`), and `_heal` returns at once when covered.
5. `HerdrGeometryImage`: the same, with `herdr_graphics.clear(self.LAYER_ID)` to hide and a full push to show; `_push` writes nothing while covered.
6. In `tests/test_orcamon.py` add `test_a_pop_up_is_never_under_the_picture()`, registered right after `test_the_tui_picks_atoms_by_click`: the water job, `graphics="kitty"`, the pane's `_write` wrapped into `writes` (§ Conventions), waiting until a frame was transmitted (`any("a=T" in w for w in writes)`, up to 5 s). Exactly 4 checks:
   1. `s` opens the atom prompt: `geometry._covered is True` and `kitty.delete(geometry.IMAGE_ID)` is among the writes made after the key.
   2. With the prompt open, `app.refresh_all()` and a 1 s pause add no write containing `a=T` or `a=p`.
   3. `escape` closes it: `geometry._covered is False` and within 3 s a write containing `a=T` arrives.
   4. Pick `1 0 2`, press `e`: covered while the `ValuePrompt` is open, uncovered again after `escape`.

**If unsure:** if a prompt's `on_unmount` runs after its dismiss callback has already pushed another prompt (the count would drop to 0 while one is open), keep the count in `on_mount`/`on_unmount` as written — the count, not a flag, is what makes that order safe — and add a check for it only if it fails.

**Acceptance:**
- The new test's 4 checks pass; `test_the_tui_selects_atoms_by_number`, `test_the_tui_previews_an_edit` and `test_the_tui_writes_a_draft_job` pass unchanged.
- `tests/test_monitor.py`: 293 `pass` lines; `tests/test_orcamon.py`: 379 `pass` lines; both `0 failure(s)`.

### UX5 — `d` goes; `escape` clears the picks (D1, D4)

**Why:** two picked atoms already show their distance; and clearing four picks means four precise clicks.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Remove `("d", "toggle_distances", "Distances")` from `GEOMETRY_BINDINGS` and `action_toggle_distances`. Keep `self.show_distances = False` (the `View` still carries it, for `snapshot`).
2. Rename the `escape` binding's action to `back_out` with the description `"Discard / clear"`, and make `action_back_out`: a live preview → today's `action_discard_draft` (picks kept); else picks present → `self.set_selection(())`; else nothing.
3. In `tests/test_orcamon.py` add `test_escape_backs_out_one_step()`, registered right after `test_a_pop_up_is_never_under_the_picture`, on the water job (text pane), with 3 checks:
   1. No geometry binding has the key `d` or the action `toggle_distances`, and pressing `d` in the pane leaves `geometry.show_distances is False`.
   2. Pick `1 0 2`, `escape`: `geometry.selection == ()` and `angle` is not in the title.
   3. Pick `1 0 2`, `plus` (a preview), `escape`: `geometry.draft is None` and `geometry.selection == (1, 0, 2)`; `escape` again: `geometry.selection == ()`.

**Acceptance:**
- The 3 checks pass; `test_the_tui_previews_an_edit` passes unchanged (its `escape` still drops the preview).
- `tests/test_monitor.py`: 293 `pass` lines; `tests/test_orcamon.py`: 382 `pass` lines; both `0 failure(s)`.

### UX6 — a click picks the atom drawn under it, front first (D5)

**Why:** `pick_atom` takes the nearest CENTRE within 1.5 cells: at the PAIR fixture's overlap it picks the back atom (cell (10, 5) → 1) where the front one is drawn, and zoomed in it misses a ball's edge (cells (5, 5), (6, 5) → None). The renderer already knows which atom owns each pixel.
**Depends on:** UX4.
**Files:** `src/orcamon/tui/raster.py`, `src/orcamon/tui/geometry_render.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `raster.render(..., owner_out: list | None = None)`: when a list is given, append `frame.owner.copy()` once the see-through adjustment is done (before labels). The image is unchanged. `geometry_render.render` gains and forwards the same keyword.
2. `raster.atom_at(owner, n_atoms, cell, cells) -> int | None` (D5): `H, W = owner.shape`; a cell outside `cols × rows` → None; the centre pixel is `(min(W − 1, int((cx + 0.5) · W / cols)), min(H − 1, int((cy + 0.5) · H / rows)))`; a value `v ≥ 0` decodes to `v` when `v < n`, `v − n` when `v < 2n`, else None. Background at the centre → decode every non-negative value of the cell's block (`x` from `floor(cx · W / cols)` to `max(x0 + 1, floor((cx + 1) · W / cols))`, likewise `y`), take the most frequent, ties to the lower index; no atom pixel → None.
3. Pixel panes keep the last frame's map: in `_push` (kitty and herdr), render with `owner_out`, and in the same locked block that writes the frame set `self._pick_map = (atoms_drawn, view_drawn, owner)`, where `atoms_drawn` is the list `_atoms_for(job, point)` returned (before `_apply_mode`) and `view_drawn` is the `View` rendered with `selected=()` (`dataclasses.replace`). Only when no mode is animating; otherwise set `self._pick_map = None`.
4. `RotatableGeometryImage.on_click`: when `self._pick_map` is set, its atoms are `self._atoms_for(self._job, self._point)` (by `is`), its view equals `replace(self.view(), selected=())` and no mode animates, `atom = raster.atom_at(owner, len(atoms), (offset.x, offset.y), (width, height))`; when that is None, or the map is missing or stale, fall back to today's `pick_atom`. Import `raster` inside the method (the text pane must not need numpy).
5. In `tests/test_monitor.py` add `test_a_click_picks_what_is_drawn_there()`, registered right after `test_a_click_picks_the_atom_under_it`, with exactly 5 checks (values in § Facts; `render` is `raster.render`):
   1. `render(PAIR, View(elev=0, azim=0), size_px=(200, 100), owner_out=out)` appends one (100, 200) integer array, and the image's bytes equal those of the same call without `owner_out`.
   2. On that map with cells (20, 10): `atom_at` gives (10, 5) → 0, (11, 5) → 1, (9, 5) → 0, (2, 5) → None, (10, 1) → None; and `pick_atom(PAIR, View(elev=0, azim=0), (200, 100), (20, 10), (10, 5)) == 1` (the case it gets wrong).
   3. At `zoom=3.0`: `atom_at` (5, 5) → 0 and (6, 5) → 0, where `pick_atom` gives None for both.
   4. CC in wireframe: cells (5..15, 5) → `[None, 0, 0, 0, 0, 1, 1, 1, 1, None, None]`.
   5. PAIR rendered at (70, 35), read with cells (20, 10): (10, 5) → 0, (11, 5) → 1, (2, 5) → None.
6. In `tests/test_orcamon.py` add `test_a_pixel_pane_picks_the_front_atom()`, registered right after `test_escape_backs_out_one_step`: a job `pair` whose `job.inp` is `"! B97-3c\n* xyz 0 1\nO 1.0 0.0 0.0\nC -1.0 0.3 0.0\n*\n"`, `graphics="kitty"`; set `geometry.elev = 0.0`, `geometry.azim = 0.0`, request a redraw and wait until `geometry._pick_map` is set and current (up to 5 s). With `cols, rows = geometry.content_size` and `W, H = geometry._pick_frame(cols, rows)`, the cell of an `(x, y)` pixel is `(int(x / W * cols), int(y / H * rows))`; positions from `screen_positions(atoms, replace(geometry.view(), selected=()), (W, H))`; a click at cell `(cx, cy)` is `pilot.click("#geometry", offset=(cx + dx, cy + dy))` with `(dx, dy)` the content region's offset inside the widget's region. 2 checks:
   1. A click on the cell of C's centre picks `(0,)` (the O in front), and `pick_atom` at that cell gives 1.
   2. After `escape`, a click on the cell 0.8 × O's ball radius (`raster.BALL_SCALE × 1.52 × scale`, `scale` from `raster.project`) to the LEFT of O's centre picks `(0,)`, and `pick_atom` at that cell gives None.

**If unsure:** if `pilot.click` offsets turn out to be relative to the content region already, use `(cx, cy)` and report it.

**Acceptance:**
- The 5 + 2 checks pass; `test_a_click_picks_the_atom_under_it` and `test_the_tui_picks_atoms_by_click` pass unchanged.
- `tests/test_monitor.py`: 298 `pass` lines; `tests/test_orcamon.py`: 384 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — the job tree and the key panel

### UX7 — the tree's rows, as a pure function (D7)

**Why:** the TUI widget (UX8) needs one tested place that turns labels and open folders into rows; keeping it free of Textual lets `test_monitor.py` check every layout rule in a millisecond.
**Depends on:** none.
**Files:** `src/orcamon/tui/jobtree.py` (new), `tests/test_monitor.py`.

**Do:**
1. `src/orcamon/tui/jobtree.py`, standard library only. `@dataclass(frozen=True) class Row: key: str; text: str; depth: int; job: str | None; folder: str | None; is_open: bool` (`job` the job's label for a job row, `folder` the folder path a row folds, `is_open` only meaningful with `folder`).
2. `folders(labels) -> list[str]`: every folder path of the tree after D7's merging, in tree order. The tree: each label split on `/`; every proper prefix is a folder node; a label that is also a prefix of another label is a job node that folds. Merge: a folder node that is not a job and has exactly one child, which is a folder node that is not a job, becomes one node `parent/child` (repeat). Children keep the order of first appearance of their labels in `labels`.
3. `build_rows(labels, open_folders, width=40) -> list[Row]`: depth-first; a folder row: key `"dir:" + path`, text `"  " * depth + ("▾ " if open else "▸ ") + name + "/"`; a job row: key = label, text `"  " * depth + "  " + name`; a job that folds: key = label, text `"  " * depth + ("▾ " or "▸ ") + name`. `name` is the node's own path part (a merged folder's `b/c`). Children are emitted only below an open node. A text longer than `width` is cut to `width - 1` characters plus `…`.
4. `ancestors(label, labels) -> list[str]`: the folder paths (after merging) that must be open for `label`'s row to show, outermost first.
5. In `tests/test_monitor.py` add `test_the_job_tree_rows()`, registered right after `test_a_click_picks_what_is_drawn_there`, comparing `[(r.key, r.text) for r in build_rows(...)]`, with L = `["a/bad", "a/ok", "b/c/deep", "top"]`. Exactly 8 checks:
   1. `open {"a"}` → `[("dir:a", "▾ a/"), ("a/bad", "    bad"), ("a/ok", "    ok"), ("dir:b/c", "▸ b/c/"), ("top", "  top")]`.
   2. `open {"a", "b/c"}` → the same with `("dir:b/c", "▾ b/c/")` followed by `("b/c/deep", "    deep")`.
   3. `open set()` → `[("dir:a", "▸ a/"), ("dir:b/c", "▸ b/c/"), ("top", "  top")]`.
   4. Flat `["water", "water2"]`, `open set()` → `[("water", "  water"), ("water2", "  water2")]`.
   5. A job that folds: `["x", "x/y"]`, `open {"x"}` → `[("x", "▾ x"), ("x/y", "    y")]`; `open set()` → `[("x", "▸ x")]`.
   6. First appearance: `["b/1", "a/1", "b/2"]`, `open {"a", "b"}` → `[("dir:b", "▾ b/"), ("b/1", "    1"), ("b/2", "    2"), ("dir:a", "▾ a/"), ("a/1", "    1")]`.
   7. Merging and ancestors: L2 = `["p/q/r/s", "p/t"]`, `open {"p", "p/q/r"}` → `[("dir:p", "▾ p/"), ("dir:p/q/r", "  ▾ q/r/"), ("p/q/r/s", "      s"), ("p/t", "    t")]`; `ancestors("p/q/r/s", L2) == ["p", "p/q/r"]`, `ancestors("b/c/deep", L) == ["b/c"]`, `ancestors("top", L) == []`; `folders(L) == ["a", "b/c"]`.
   8. `build_rows(["a/" + "n" * 50], {"a"}, width=20)[1].text == "    " + "n" * 15 + "…"`.

**Acceptance:**
- The 8 checks pass; `jobtree.py` imports neither numpy nor Textual (`grep -E "^(import|from)" src/orcamon/tui/jobtree.py` shows only standard-library modules).
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 384 `pass` lines; both `0 failure(s)`.

### UX8 — the job list is a tree that folds (D2, D7, D8, D9)

**Why:** six-level labels are cut into a 40-column cell; a tree shows the path as folders, folds what needs no look, and counts what does.
**Depends on:** UX7.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `class JobTree(DataTable)` in `app.py`, yielded with `id="job_table"` in place of the plain `DataTable` (same columns, CSS id, cursor type and border title). Its `BINDINGS`: `("j", "cursor_down", "Down")`, `("k", "cursor_up", "Up")`, `("l", "open_or_enter", "Open")`, `("right", "open_or_enter", "Open")`, `("h", "close_or_leave", "Close")`, `("left", "close_or_leave", "Close")`, `("enter", "toggle_folder", "Fold")`, `("space", "toggle_folder", "Fold")`, `("E", "open_all", "Open all")`, `("W", "close_all", "Close all")`. The actions follow D8 and call the app to change `open_folders` and rebuild.
2. `MonitorApp`: `self.open_folders: set[str] = set()` and `self._folds_decided = False`. `_rebuild_rows()`: remember the cursor's row key; `table.clear()` (columns kept); add one row per `jobtree.build_rows([j.label for j in self.jobs], self.open_folders, JOB_COL_WIDTH)` — a job row with its cached cells (`_rendered_rows`, or `READING`/`-` for an unparsed job, `gone` for a gone one), a folder row with D9's status cell and empty cycle, neg eig and wall time; put the cursor back on the remembered key, or on the nearest ancestor folder row still shown.
3. `on_mount` builds the rows through `_rebuild_rows()` with `open_folders` = the ancestors of the first job. `_apply_discovery` appends the new jobs and calls `_rebuild_rows()`. `_apply_scan` updates a job's cells only when its row is shown (it still records every job's cells), refreshes the folder rows' status cells, and — the first time every job is parsed — sets `open_folders` per D2 (folders above a job needing a look, plus those above the selected job), sets `_folds_decided`, and rebuilds.
4. `on_data_table_row_highlighted` ignores row keys that start with `dir:` (the detail panes stay on the last job). `_select_label(label)` adds `jobtree.ancestors(label, …)` to `open_folders`, rebuilds when that changed, then moves the cursor to the label's row as today.
5. D9's folder status: a helper `_folder_status(jobs) -> Text` over the parsed, not-gone jobs under the folder.
6. In `test_the_tui_runs_headless`, change exactly two setup lines and nothing else: `table.move_cursor(row=app.jobs.index(mode_job))` → `app._select_label(mode_job.label)` and `table.move_cursor(row=app.jobs.index(no_freq))` → `app._select_label(no_freq.label)`. On the nested `_tree` fixture a closed folder makes a row index differ from the job's index in `app.jobs`; `_select_label` is how a focus selects a job, and every assertion after these lines stays as it is.
7. In `tests/test_orcamon.py` add `test_the_job_tree_folds()`, registered right after `test_the_tui_selects_atoms_by_number`, on the tree fixture of § Facts (text pane; own `XDG_STATE_HOME`), waiting until every job is parsed and 0.3 s more, with the table focused. `keys()` = the row keys in order. Exactly 9 checks:
   1. `keys() == ["dir:a", "a/bad", "a/ok", "dir:b/c", "top"]`; the job cell of `dir:a` is `"▾ a/"` and its status cell's plain text `"1 failed"`; `dir:b/c`'s status is `""`.
   2. Cursor on `dir:b/c` (`table.move_cursor(row=3)`), `l`: `keys()` has `"b/c/deep"` right after `"dir:b/c"`, whose job cell is now `"▾ b/c/"`.
   3. `l` again: the cursor's row key is `"b/c/deep"` and `app.selected_label == "b/c/deep"`.
   4. `h`: the cursor's row key is `"dir:b/c"` and `app.selected_label` is still `"b/c/deep"`.
   5. `h` again: `keys() == ["dir:a", "a/bad", "a/ok", "dir:b/c", "top"]`.
   6. `k` three times (to `dir:a`), `enter`: `keys() == ["dir:a", "dir:b/c", "top"]`.
   7. `E`: `keys() == ["dir:a", "a/bad", "a/ok", "dir:b/c", "b/c/deep", "top"]`; `W`: `["dir:a", "dir:b/c", "top"]`.
   8. `app._select_label("a/ok")`: `"a/ok"` is shown again and the cursor's row key is `"a/ok"`.
   9. A job written later into a closed folder: `W`, `_water_job(root, "b/c/later")`, `r`, wait (up to 5 s) until a job labelled `b/c/later` is in `app.jobs`: `keys() == ["dir:a", "dir:b/c", "top"]`; `E`: `"b/c/later"` comes right after `"b/c/deep"`.

**If unsure:** if `DataTable.clear()` also drops the columns in Textual 8.2.8, pass `columns=False` (its default) explicitly, or re-add the five columns in `_rebuild_rows`; report which.

**Acceptance:**
- The 9 checks pass; the diff of `test_the_tui_runs_headless` is exactly the two lines of step 6; `test_the_tui_runs_headless`, `test_the_tui_selects_atoms_by_number`, every focus and `b` test, and the DE7 draft test (which shows `water_edit1` beside `water`) pass unchanged.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 393 `pass` lines; both `0 failure(s)`.

### UX9 — `?` shows every key; the footer goes (D10)

**Why:** the footer shows a slice of the bindings of whatever has focus, cut to the terminal width; the person wants the keys in a panel.
**Depends on:** UX4, UX5, UX8.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `class KeysPanel(OverlayScreen)`: a centred box (`width: 80%`, `height: auto`, `max-height: 90%`, scrolling) with four groups, in this order and with these titles: `jobs` (`JobTree.BINDINGS`), `chart` (`ConvergencePlot.BINDINGS`), `geometry` (`GEOMETRY_BINDINGS`), `app` (`MonitorApp.BINDINGS`). One line per binding: the key, padded to 12 columns, then its description. Keys shown as people type them: `plus` `+`, `minus` `-`, `escape` `esc`, `question_mark` `?`, `left` `←`, `right` `→`, `up` `↑`, `down` `↓`, `ctrl+left` `ctrl+←` (likewise the other arrows), anything else as written. `escape` and `question_mark` dismiss it.
2. Add `("question_mark", "show_keys", "Keys")` to `MonitorApp.BINDINGS`; `action_show_keys` pushes `KeysPanel()`. Remove `yield Footer()` and the `Footer` import if unused.
3. In `tests/test_orcamon.py` add `test_question_mark_lists_every_key()`, registered right after `test_the_job_tree_folds`, on the water job, with 3 checks:
   1. `?` opens a `KeysPanel` whose text holds every description of `JobTree.BINDINGS`, `ConvergencePlot.BINDINGS`, `GEOMETRY_BINDINGS` and `MonitorApp.BINDINGS`, and the four titles.
   2. `?` again closes it (`app.screen` is not a `KeysPanel`); `?` then `escape` also closes it.
   3. The app has no `Footer` (`len(app.query(Footer)) == 0`).

**Acceptance:**
- The 3 checks pass.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 396 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — documentation and a try-out

### UX10 — README and the shipped skill

**Why:** the keys paragraph still lists `d`, describes clicks as "nearest" and has no tree or `?`; the skill's TUI sentences must match.
**Depends on:** UX1, UX5, UX6, UX8, UX9.
**Files:** `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. README keys paragraph (`- Keys: …` under the TUI section): remove "`d` shows distances,"; replace the click sentence with "a click anywhere on an atom picks it — the one in front where atoms overlap, and on a bond the atom that half belongs to — and a second click drops it (a fifth drops the oldest); `escape` drops a preview, and with none, clears the picks"; add after the `q` sentence: "`?` lists every key."; add a sentence on the job list: "The job list is a tree: folders holding a job that needs a look start open and the rest closed, a folder row counts what needs a look below it, `j`/`k` move, `l`/`h` open and close (or step in and out), `enter` folds, `E` opens and `W` closes everything."
2. README: if a sentence elsewhere says the TUI has a footer of keys, replace it with the `?` panel.
3. `SKILL.md` `## Working beside a person`: after the sentence about the person's own edits, add: "Their job list is a tree whose closed folders still count what needs a look, and `?` shows them every key; neither changes what `orcamon view` reports."

**Acceptance:**
- `grep -n '`d` shows distances' README.md` finds nothing; `grep -c '`?`' README.md` is at least 1; `grep -n "job list is a tree" README.md src/orcamon/SKILL.md` finds one line in each.
- `test_the_skill_names_every_command`, `test_the_skill_examples_run`, `test_the_skill_reference_matches_the_parser` and `test_the_skill_is_general` pass.
- `tests/test_monitor.py`: 306 `pass` lines; `tests/test_orcamon.py`: 396 `pass` lines; both `0 failure(s)`.

### UX11 — the person tries it `[HUMAN-GATE]`

**Why:** picking, pop-ups over pixels and a folding tree are judged at the keyboard and the mouse, in the person's own terminal; headless tests cannot say whether they feel right.
**Depends on:** UX10.
**Gate:** Ask the person, after they have used the TUI on their own tree (click overlapping atoms zoomed in and out; open `s`, `e`, `w` and `?` over the picture; `escape` twice; fold the tree with `h`/`l`/`enter`/`E`/`W`):
1. Does a click pick the atom you aimed at, front first? Default: yes.
2. Are the pop-ups readable over the picture, and does the picture come back after? Default: yes.
3. Is the tree's start state (open where something needs a look) right, and are the keys right? Default: yes.
4. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog for a follow-up plan; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_TUI_UX_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person: the keys that changed (`d` gone; `escape` layered; `?`; the tree's keys) and the four questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Sub-cell click precision (terminal pixel mouse reporting); a click is known to its cell.
2. Owner-buffer picking in the text pane; it keeps `pick_atom`.
3. Picking while a mode animates or the molecule rocks (the map is stale; `pick_atom` decides).
4. Remembering folds across restarts; per-folder sorting; filtering the tree by status.
5. The 1-3 contact rule for rotations, dihedrals and distances (D11 limits it to angles).
6. A configurable key map.
7. Anything outside the TUI, the edit core's contact and cache changes, README and skill.

## Progress template

```markdown
# orcamon — the TUI: picking, tree, pop-ups, key panel — Progress

Plan: `docs/plans/PLAN_ORCAMON_TUI_UX.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UX1 README/skill paragraph placement | TODO | | | |
| UX2 angle near misses | TODO | | | |
| UX3 bond cache for nudges | TODO | | | |
| UX4 pop-ups hide the picture | TODO | | | |
| UX5 d goes, escape clears | TODO | | | |
| UX6 pick what is drawn | TODO | | | |
| UX7 tree rows | TODO | | | |
| UX8 the job tree | TODO | | | |
| UX9 the ? key panel | TODO | | | |
| UX10 README and skill | TODO | | | |
| UX11 the person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
