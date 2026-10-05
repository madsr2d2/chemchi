# orcamon — polish fixes and the QM layer in the TUI (PF1–PF8)

**Written:** 2026-10-05. **Verified against:** `master` at `34c2ba7`
(`git status --porcelain` empty; both suites run: 490 and 661 passes; the UP1–UP8 run reviewed
(`docs/plans/PLAN_ORCAMON_UI_POLISH_PROGRESS.md`); the vanishing geometry image reproduced
headless in kitty and herdr modes and its cause found; every Textual theme's colours measured;
`tui/app.py` (pop-ups, `_steps_a_preview`, `action_write_draft` and its prompts, `_title_geometry`,
`_publish_view`, the three `show_job`s, the two pixel `_push`es, the text pane's `render`),
`core/orca_input.py`, `core/draft.py`, `cli/commands.py` (`cmd_view`) read).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_POLISH_FIXES_PROGRESS.md` (template at the end).

Four fixes from the UI-polish review and the person's testing, and one feature. Fixes: `+`/`-`
must zoom unless a preview is live (today two picked atoms turn them into edit keys); the
geometry image disappears after the theme picker is used (it counts itself twice as an open
pop-up); every pop-up should share one template — same size, frame and style; the ANSI themes
draw the chart's text invisibly and several themes give status colours too little contrast.
Feature: `G` moves the picked atoms (or the group) between the QM region and the environment of
a multilayer job, previewed in the pane and written as a checked draft job with `w`, and shown
to the agent through `orcamon view`. The goal a deviation must still meet: a zoom key never
starts an edit, closing any pop-up always gives the picture back, and a QM-region change is never
written without `w`.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (490 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (661 `pass` lines) | ~100 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout. Every
task runs both suites. Neither suite starts ORCA or reads real jobs; `tests/test_orcamon.py`
already points `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` at scratch directories.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design;
- an existing test's expected value or input has to change other than the ones a task names;
- the `?` panel or any pop-up does not fit 100 × 26 cells;
- a change would need `REPORT_SCHEMA`, `STEER_SCHEMA` or an existing JSON key changed or removed
  (adding the view keys PF6 names is intended);
- a hand-derived expected value disagrees with the code while the code follows the task exactly.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never write the person's own config, cache or state (every test and manual run uses scratch
  `XDG_*` directories).
- Never bind a key containing `ctrl+` or `alt+`.
- Never write a job file except through `w` (a draft directory) — `G` only previews.
- Never put a line starting `orcamon ` inside a fenced block in `src/orcamon/SKILL.md`.
- Never define the same top-level name in both test files; never loosen, delete or skip an
  assertion other than the ones a task names; never `git push`.

## Scope

**In scope:** the `+`/`-` gate; one pop-up template for the keys panel, the theme picker and the
two prompts; dropping the ANSI themes; readable status colours; `G` with its preview, drawing,
title, escape, `w` write and view keys; two small cleanups from the review; README and skill.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | `+`/`-`/`=` step a preview only while one is live (`self.draft is not None`); otherwise they zoom, whatever is picked. A value preview is started with `e` (its prompt is pre-filled with the current value, so `e` Enter starts one at the current value), a move with `t`. | planner, 2026-10-05 (option 1 of the review; the person asked for the plan without choosing otherwise) |
| D2 | Every pop-up is an `OverlayScreen` whose content sits in one frame `Vertical(id="popup")`, styled once on the base class: centred, `width: 96; height: 24; max-width: 100%; max-height: 100%`, `border: round $accent`, `padding: 0 1`, a `border_title` naming it and a `border_subtitle` naming its keys. No subclass overrides `on_mount`/`on_unmount` of the base without letting Textual call the base's handler exactly once. | user (same size and style), planner (numbers), 2026-10-05 |
| D3 | The theme picker does not offer `ansi-dark`/`ansi-light` (their surface is `transparent` and their text `ansi_default`, so the chart and the pixel background have no colour to use), and a saved ANSI theme is ignored. | planner, 2026-10-05 (measured) |
| D4 | Status colours keep the theme's hue but are made readable: each palette colour whose WCAG contrast with the theme's `surface` is under 3.0 is darkened (light surface) or lightened (dark surface) in steps of 0.05 until it reaches 3.0, at most 20 steps. | planner, 2026-10-05 |
| D5 | `G` toggles the QM-region membership of the group (or of the picks when there is no group) of an ORCA multilayer job: all of them in the region → all out, else all in. Only `QMAtoms` exists (AG D5), so "cycling the layers" is QM ⇄ environment; QM2 layers are out of scope. | user (G on selected atoms), planner (toggle rule), 2026-10-05 |
| D6 | A `G` change is a pending **layer change** `(before, after)` on the pane, separate from a geometry preview: the pane draws `after` as the QM region, the title says `QM n → m · w writes · esc drops`, Escape drops it (after a live preview, before an animation), a new job drops it, a scrub keeps it. `w` writes it as a draft job (`write_draft(..., qm_atoms=after)`) together with a live geometry preview if there is one; the draft's QM findings (`qm_parity`, `qm_boundary_cut`, `qm_boundary_h`) are shown as notifications. | planner, 2026-10-05 |
| D7 | `G` is refused, with a notification and no change, on: a mirror TUI; a job that is not ORCA's; an input without a `QMAtoms { }` list; a pane geometry smaller than the system (a QM-only block); nothing picked and no group; a change that would leave the region empty. `before` is the input's `QMAtoms` (`orca_input.qm_atoms`), never the output's. | planner, 2026-10-05 |
| D8 | The view document gains `qm_change` (`{"before": [...], "after": [...]}` or null) and `as_derive` (`orcamon derive FILE --qm-atoms RANGES <geometry flags> --draft DIR`, or null); `orcamon view` prints `QM region` and `as derive` rows when present. A deliberate addition, no schema bump (as GS D12). | planner, 2026-10-05 |
| D9 | Tasks run PF1 → PF8 in order, each one commit on `master` with its task ID in the message. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8.
Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
bottom of each test file; `check(label, ok, detail)` records a pass or FAIL line.

**The `+`/`-` gate.** `src/orcamon/tui/app.py`: `_steps_a_preview()` (line ~1190) returns
`self.draft is not None or len(self.selection) in (2, 3, 4)`; `action_more`/`action_less` step
when it is true and zoom otherwise. Four tests rely on a `plus` with picks and no live preview
starting one: `test_the_tui_previews_an_edit` (`tests/test_orcamon.py` ~2802: `pick("0 1")`
then `plus`, expecting `DRAFT set distance 0-1 to 1.010 Å (was 0.960 Å)`),
`test_a_nudge_computes_the_bonds_once` (~2943: picks `1 0 2`, then a "warming" `plus`),
`test_the_tui_writes_a_draft_job` (~3090: `plus` after the picks, then `w`),
`test_escape_backs_out_one_step` (~4591: `pick("1 0 2")`, `plus`, expects a live preview).
`action_edit_value` (`e`) opens `ValuePrompt` pre-filled with the current value; Enter previews
that value (`preview(base, selection, target)`), which makes `self.draft` live. README line ~216
and the `?` panel already describe the D1 behaviour.

**The vanishing image.** Reproduced headless with kitty and herdr graphics: after `T`, `down`,
`enter` the pane has `_covered == True` and `app._overlays == 1`, so no frame is ever placed
again. Counting `cover_graphics` calls: `?` then Escape → `True`, `False` (0 left); `T` then
Escape, or `T` Enter, or `T` down Escape → `True`, `True`, `False` (1 left). Cause:
`ThemePicker.on_mount` (line ~2195) calls `super().on_mount()` itself, and Textual also calls
the base class's `on_mount` handler, so `OverlayScreen.on_mount` runs twice
(`cover_graphics(True)` twice) and `on_unmount` once.

**Pop-ups today** (`tui/app.py`): `OverlayScreen(ModalScreen)` (line ~480, `on_mount` →
`self.app.cover_graphics(True)`, `on_unmount` → `cover_graphics(False)`); `AtomPrompt` (`s`;
a `Vertical` 64 wide, `padding: 1 2`, a label `Static` and `Input(id="atoms")`); `ValuePrompt(label,
value)` (`e`, `t`, `w` directory, `w` keywords; a `Vertical` 80% wide, a label and
`Input(id="value")`); `KeysPanel` (`?`; a `Horizontal` with border title `keys`, subtitle
`esc close`, three `Vertical` columns — measured 89 × 21 cells); `ThemePicker` (`T`; a
`Vertical` with border title `theme`, an `OptionList` of `sorted(app.available_themes)`).
`test_the_key_panel_is_compact_and_complete` measures `panel.query_one(Horizontal).region`
(≤ 100 × 26). Tests address prompt inputs by id (`#value`, `#atoms`).

**Themes.** `App.available_themes`: 21 names including `ansi-dark` and `ansi-light`, whose
`theme_variables` give `surface = "transparent"` and `foreground = "ansi_default"`. WCAG contrast
(`(L1 + 0.05) / (L2 + 0.05)`, sRGB relative luminance) of the palette colours against `surface`,
the ones under 3.0: atom-one-light error 2.88, success 1.10, warning 1.15; catppuccin-latte
success 2.75, warning 2.16; flexoki error 2.67, primary 2.63; nord error 2.45; rose-pine-dawn
warning 2.17; solarized-dark error 2.79, warning 2.80; solarized-light success 2.62;
textual-light success 1.63, warning 1.38; every other colour of every non-ANSI theme ≥ 3.0
(nord success `#A3BE8C`, which `test_statuses_take_the_theme_colours` pins, is ≥ 3.0).
`theme_palette(app)` (UP4) maps `red/green/yellow/cyan` to `error/success/warning/primary` from
`app.theme_variables`. `textual.color.Color` has `.lighten(amount)`, `.darken(amount)`, `.rgb`,
`.hex`. `tui/settings.py` `load()`; the app applies a saved theme in `__init__` when it is in
`self.available_themes`.

**QM region.** `core/orca_input.py`: `qm_atoms(text) -> set | None` (the first `QMAtoms {…}`).
`core/draft.py`: `write_draft(job, atoms, directory, note, keywords=None, inhess=None,
qm_atoms=None) -> Draft`; `check_draft(draft, root) -> (Job, InputCheck)`; `InputCheck.warnings`
are `Finding(code, message)`. `Job.system_atoms()`, `Job.inp_path`, `job.state.program`.
`selection.cli_ranges`, `selection.orca_ranges`. The panes take the QM split from
`job.state.qm_atom_indices` in four places: `KittyGeometryImage._push` (line ~1670,
`qm_atom_indices=job.state.qm_atom_indices`), `HerdrGeometryImage._push` (~1905, same),
`TextGeometry.show_job` (~1727, caches `self._qm`, used by `render` at ~1742) and
`action_next_axis` (~808). The three `show_job`s clear `selection`, `group` and `_group_undo`
under `if job is not self._job:`. `action_back_out` order today: draft → animation → picks →
group. `action_write_draft` (~1317) refuses with `"nothing to write: e, +/- or t makes a draft
first"` when `self.draft is None` (asserted in `test_the_tui_writes_a_draft_job` ~3086);
`_draft_path_entered` and `_draft_keywords_entered` (~1370) read `self.draft` (job, atoms,
action, where, picked, group) and call `write_draft(draft.job, draft.result.atoms, path, note,
keywords=value)`, then `check_draft`, notify counts and the draft's own warnings, and
`self.app.show_draft(written.input, draft.picked, group=draft.group)`.
`MonitorApp._title_geometry` builds the pane title; `_publish_view` builds the view document
(defaults dict at its top; `file` and geometry `args` computed for `as_xyz`).
`cli/commands.py` `cmd_view` prints rows in the order TUI, job, file, geometry, atoms, mode,
selection, elements, group, note, draft, as edit, as select, as measure, as XYZ, each only when
the document has it; a view test checks the last five rows of a document without the new keys.

**Fixture.** `tests/test_monitor.py` `SELECT_ATOMS` (10 atoms; bonds (0,1) (0,2) (0,3) (1,2)
(3,4) (3,6) (4,5) (7,8) (7,9)). The AG5 tests build an input-only multilayer job with
`"! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n"`
+ the `SELECT_ATOMS` lines + `"*\n"`; the TUI draws such a job's input geometry. For QMAtoms
{0,1,2,3,7,8,9} the QM boundary cuts 3–4 (`not C-C`) and 3–6 (`hydrogen`), electrons 24 + 8 + 2
+ 2 caps = 36 (even, no `qm_parity` at multiplicity 1).

**Measured on the person's tree** (headless, scratch dirs): after the UP run the cache is written
while running (72 of 73 logs) and a real `orcamon tui` given SIGHUP in a pseudo-terminal exits 0
with its cache written — nothing to change there.

---

# Phase 1 — Fixes

### PF1 — `+`/`-` zoom unless a preview is live

**Why:** with two to four atoms picked, `+`/`-` start editing instead of zooming (the UP1
deviation), so a person measuring a distance cannot zoom by key (D1).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `_steps_a_preview()` returns `self.draft is not None`; update its docstring and those of
   `action_more`/`action_less` (D1).
2. In the four tests of § Facts, where `plus` is pressed with picks and no live preview, press
   `e` and then `enter` first (accepting the pre-filled current value), with the same pauses the
   test uses after `e` elsewhere. Change no assertion and no other input.
3. Add to `test_the_keys_need_no_ctrl_or_alt` (UP1): with picks `0 1` and no preview, `plus` →
   `zoom == 1.2` and `geometry.draft is None`.

**Acceptance:**
- The four tests pass with their assertions unchanged; the new check passes.
- `git diff` of `tests/test_orcamon.py` shows only added `e`/`enter` presses (and their pauses)
  in those four tests plus the new check.
- Both suites `0 failure(s)`.

### PF2 — One pop-up template; closing any pop-up gives the picture back

**Why:** the four pop-ups have four sizes and styles (D2), and the theme picker leaves the
geometry image hidden after it closes (§ Facts "The vanishing image").
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `OverlayScreen` gains the shared `DEFAULT_CSS`: `OverlayScreen { align: center middle; }` and
   `OverlayScreen #popup { width: 96; height: 24; max-width: 100%; max-height: 100%; border: round
   $accent; padding: 0 1; }` with the popup title styled like the keys panel's (`border-title-color:
   $accent; border-title-style: bold`). Add a helper `popup(title: str, keys: str) -> Vertical`
   that returns `Vertical(id="popup")` with `border_title = title` and `border_subtitle = keys`.
2. Each pop-up composes inside `with popup(...)`: `KeysPanel` — title `keys`, keys `esc close`,
   its `Horizontal` of columns inside (no border of its own); `ThemePicker` — `theme`,
   `↑↓ preview · ⏎ keep · esc cancel`; `AtomPrompt` — `pick atoms`, `⏎ pick · esc cancel`;
   `ValuePrompt` gains a `title` argument (default `"value"`) and uses keys `⏎ ok · esc cancel`;
   its callers pass `set value` (`e`), `move group` (`t`), `draft directory` and `draft keywords`
   (`w`). Remove each subclass's own frame CSS; keep the ids `#atoms`, `#value` and the
   `Horizontal`.
3. `ThemePicker.on_mount`: remove the explicit `super().on_mount()` call (Textual calls the base
   handler); keep its own work. Check every `OverlayScreen` subclass for the same pattern.
4. Add `test_every_popup_shares_one_frame` (and to the run list): headless on `_water_job`, text
   graphics, size 180 × 50.

**Acceptance (`test_every_popup_shares_one_frame`):**
- Opening each pop-up in turn (`?`; `T`; `s` on the geometry pane; `e` after picking `1 0 2`)
  and reading `app.screen.query_one("#popup").region`: all four have size 96 × 24, and each has a
  non-empty `border_title`.
- After each pop-up is closed (Escape), `app._overlays == 0`; after `T`, `down`, `enter`,
  `app._overlays == 0` and `geometry._covered is False`.
- With kitty graphics (`graphics="kitty"`) and the pane's `_write` wrapped to record what it
  writes: after `T`, `down`, `enter`, a transmit (`a=T`) is written after the delete (`a=d`).
- `test_the_key_panel_is_compact_and_complete`, `test_question_mark_lists_every_key` and every
  prompt test pass; both suites `0 failure(s)`.

### PF3 — Themes that draw everything readably

**Why:** `ansi-dark` shows no text on the chart (§ Facts "Themes", D3), and several themes give
statuses under 3:1 contrast — textual-light's warning is 1.38 (D4).
**Depends on:** PF2.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `pickable_themes(app) -> list[str]`: `sorted(name for name in app.available_themes if not
   name.startswith("ansi-"))`. The picker lists these; the saved-theme check in `__init__` uses
   them.
2. `contrast(a, b) -> float` (WCAG, sRGB relative luminance) and
   `readable(hex_color, surface_hex, minimum=3.0) -> str`: the colour unchanged when its contrast
   with the surface is ≥ `minimum`; else, up to 20 times, `.darken(0.05)` when the surface's
   luminance is above 0.5 and `.lighten(0.05)` otherwise, stopping at the first step that reaches
   `minimum`; return `.hex`. `theme_palette` passes every colour through `readable` with the
   theme's `surface`.
3. Add `test_every_theme_is_readable` (and to the run list).

**Acceptance (`test_every_theme_is_readable`):**
- `pickable_themes` has 19 names and no `ansi-` one; a saved `{"theme": "ansi-dark"}` leaves a new
  app on `textual-dark`.
- Headless, for every pickable theme (set `app.theme`, two `pilot.pause()`), each of the four
  palette colours has `contrast(colour, surface) >= 3.0`.
- For `nord`, the palette's `green` is still `#A3BE8C` (unchanged, already readable);
  `test_statuses_take_the_theme_colours` passes unchanged.
- Both suites `0 failure(s)`.

---

# Phase 2 — The QM layer in the TUI

### PF4 — `G` toggles atoms between the QM region and the environment

**Why:** the agent can rewrite QMAtoms (`derive --qm-atoms/--add-qm/--remove-qm`) but the person
cannot from the TUI (D5–D7).
**Depends on:** PF1.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `RotatableGeometryImage`: `self.layer_change: tuple[frozenset, frozenset] | None = None`
   (before, after). `set_layer_change(change)` stores it, requests a redraw and calls
   `self.app.update_detail()`. `_layer_qm(job)`: `set(after)` when a change is set and `job is
   self._job`, else `job.state.qm_atom_indices` (None for no job). Use `_layer_qm(...)` in both
   pixel `_push`es, in `TextGeometry.render` (instead of the cached `self._qm`) and in
   `action_next_axis`.
2. `action_cycle_layer` (binding `("G", "cycle_layer", "QM layer")`; `KEY_PANEL["geometry ·
   picks"]` gains `("G", ("cycle_layer",), "QM ⇄ environment")`), refusing in D7's order with
   these notifications (severity error): `self.app.drafts_refused()`'s text;
   `"G changes an ORCA job's QM region; this is a {program} job"`;
   `"this input has no QMAtoms list: G changes the QM region of a multilayer job"`;
   `"the pane shows {n} of the system's {N} atoms: pick a geometry of the whole system"`;
   `"pick atoms (click them) or build a group first"`; `"the QM region would be empty"`.
   `before` = `frozenset(qm_atoms(self._job.inp_path.read_text(errors="replace")))`; `current` =
   the pending `after` or `before`; `target` = the group, else the picks; `after = current -
   target` when `target <= current`, else `current | target`; `after == before` →
   `set_layer_change(None)`, else `set_layer_change((before, after))`.
3. Escape: in `action_back_out`, after the live-preview branch, `elif self.layer_change is not
   None: self.set_layer_change(None)`; update its docstring. In the three `show_job`s, next to the
   group clearing under `if job is not self._job:`, set `self.layer_change = None`.
4. `MonitorApp._title_geometry`: when `geometry.layer_change` is set, append
   `f" · QM {len(before)} → {len(after)} · w writes · esc drops"`.
5. Add `test_g_moves_atoms_between_the_layers` (and to the run list): an input-only multilayer job
   `qmx` (§ Facts "Fixture") under the TUI root, text graphics.

**Acceptance (`test_g_moves_atoms_between_the_layers`):**
- With `geometry.set_group(frozenset({7, 8, 9}))`, `G` → `layer_change == ({0,1,2,3},
  {0,1,2,3,7,8,9})`, `geometry._layer_qm(geometry._job) == {0,1,2,3,7,8,9}`, the title contains
  `QM 4 → 7 · w writes · esc drops`; `G` again → `layer_change is None`.
- Group cleared, picks `(3,)`: `G` → `after == {0, 1, 2}`; `escape` → `layer_change is None` and
  the picks are still `(3,)`.
- Picks `(0, 1, 2, 3)` (all of the region), `G` → the notification
  `the QM region would be empty` and no change.
- On the water job (no QMAtoms) with a pick, `G` → the `no QMAtoms list` notification and no
  change; `qmx/` holds only `job.inp` throughout.
- The key-panel tests pass; both suites `0 failure(s)`.

### PF5 — `w` writes the layer change as a checked draft

**Why:** a previewed QM region has to become a job the person can run, with the boundary and
parity findings in front of them (D6).
**Depends on:** PF4.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `action_write_draft`: proceed when a live preview or a layer change exists; otherwise notify
   `"nothing to write: e, t or G makes a change first"` (update the expectation in
   `test_the_tui_writes_a_draft_job`, the only expected value this task changes). The job is
   `self.draft.job` when there is a preview, else `self._job`.
2. `_draft_path_entered` and `_draft_keywords_entered` work from that job when `self.draft` is
   None. The written atoms are `self.draft.result.atoms` when there is a preview, else
   `geometry_shown(self._job, self._point)[0]`; the note's action is the preview's action, the
   layer change's `f"QMAtoms {len(before)} -> {len(after)}"`, or both joined with `" · "`; call
   `write_draft(..., keywords=value, qm_atoms=after if self.layer_change else None)`.
3. After a successful write: notify, as a warning each, the check findings whose code is
   `qm_parity`, `qm_boundary_cut` or `qm_boundary_h`; clear both the preview and the layer
   change; show the draft as today.
4. Add to `test_g_moves_atoms_between_the_layers` the write checks below.

**Acceptance:**
- With the group `{7, 8, 9}`, `G`, `w`, the directory prompt answered with `<root>/qmx_qm` and the
  keywords prompt with Enter: `qmx_qm/job.inp` exists and contains `QMAtoms {0:3 7:9}`; a
  notification contains `the QM boundary cuts 3 C-4 S`; `layer_change is None`; `qmx/` still
  holds only `job.inp`.
- `w` with no preview and no change notifies `nothing to write: e, t or G makes a change first`.
- Both suites `0 failure(s)`.

### PF6 — The pending QM change in `orcamon view`

**Why:** the agent must see the person's pending change and be able to make it the same way
(D8).
**Depends on:** PF5.
**Files:** `src/orcamon/tui/app.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`,
`tests/test_orcamon.py`.

**Do:**
1. `_publish_view`: defaults gain `"qm_change": None` and `"as_derive": None`; with a job and a
   layer change, `qm_change = {"before": sorted(before), "after": sorted(after)}` and
   `as_derive = shlex.join(["orcamon", "derive", file, "--qm-atoms", cli_ranges(after), *args,
   "--draft", "DIR"])`.
2. `cmd_view`: after the `draft` row, when `qm_change` is set,
   `f"{'QM region':<11}{len(before)} -> {len(after)} atoms {orca_ranges(after)}, in the TUI, not written"`;
   after the `as edit` row, when `as_derive` is set, `f"{'as derive':<11}{doc['as_derive']}"`.
3. `SKILL.md`, "Working beside a person": the person can move atoms between the QM region and
   the environment with `G` in the TUI; a pending change shows in `orcamon view` as `QM region`
   with an `as derive` line to write it, which needs DIR filled in, like `as edit`.
4. Add `test_view_shows_a_pending_qm_change` (and to the run list): a written view document with
   both keys and one without, as the existing view tests do, plus the headless publication.

**Acceptance:**
- A document with `"qm_change": {"before": [0,1,2,3], "after": [0,1,2,3,7,8,9]}` and
  `"as_derive": "orcamon derive /r/w/job.inp --qm-atoms 0:3,7:9 --draft DIR"` prints
  `QM region  4 -> 7 atoms {0:3 7:9}, in the TUI, not written` and
  `as derive  orcamon derive /r/w/job.inp --qm-atoms 0:3,7:9 --draft DIR`; a document without them
  prints neither row and the existing view tests pass unchanged.
- Headless on `qmx` after `G` with the group `{7, 8, 9}`: the view file's `qm_change` and
  `as_derive` (ending `--qm-atoms 0:3,7:9 --draft DIR`) are as above; after Escape both are null.
- `test_the_skill_examples_run` and `test_the_skill_is_general` pass; both suites `0 failure(s)`.

---

# Phase 3 — Cleanups and documentation

### PF7 — Two cleanups from the review

**Why:** `running_orca_stems` lost its last caller in UP7, and nothing tests that the chart's
selected dot follows a theme change (UP4 backlog).
**Depends on:** PF3.
**Files:** `src/orcamon/core/liveness.py`, `tests/test_orcamon.py`.

**Do:**
1. Delete `running_orca_stems` when `grep -rn "running_orca_stems" src tests` shows only its
   definition; otherwise leave it and report where it is used.
2. In `test_statuses_take_the_theme_colours`, add: after switching to `nord`, the chart's next
   draw of the selected point uses `Color.parse(app.theme_variables["error"]).rgb` passed through
   `readable` (record the `color` the chart passes, as `test_the_chart_marks_the_point_it_selected`
   does).

**Acceptance:**
- The grep finds nothing (or the report says why not); the new check passes; both suites
  `0 failure(s)`.

### PF8 — README

**Why:** the person's reference must name `G`, the shared pop-ups, the readable themes and the
`+`/`-` rule as it now is.
**Depends on:** PF7.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:**
1. The TUI keys text: `G` (QM ⇄ environment of the group or the picks, previewed, `w` writes a
   draft, Escape drops), `+`/`-` zoom unless a preview is live, `e` Enter to start a value preview
   at the current value.
2. The theme text: the picker lists 19 themes (the two ANSI ones are left out: they draw with the
   terminal's own colours, which the chart and the pixel pane cannot use), and status colours are
   adjusted to stay readable on the theme's background.
3. "Working beside an agent": the view carries a pending QM change and an `as derive` line.
4. Add `test_the_docs_name_g` (and to the run list): README contains `` `G` ``, `as derive`
   and `ANSI`.

**Acceptance:**
- The test passes; both suites `0 failure(s)`.

---

## Out of scope

1. QM2Atoms, ActiveAtoms or any second layer for `G` (AG D5).
2. Changing the `*` line's charge or multiplicity from the TUI (the draft's check reports parity).
3. Custom themes or per-element colour settings.
4. Re-sizing pop-ups to their content (D2 fixes one size).

## Progress template

```markdown
# Polish fixes and the QM layer (PF1–PF8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_POLISH_FIXES.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PF1 +/- zoom unless a preview is live | TODO | | | |
| PF2 one pop-up template | TODO | | | |
| PF3 readable themes | TODO | | | |
| PF4 G toggles the QM layer | TODO | | | |
| PF5 w writes the layer change | TODO | | | |
| PF6 pending QM change in view | TODO | | | |
| PF7 two cleanups | TODO | | | |
| PF8 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (661 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
