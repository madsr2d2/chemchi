# orcamon — small polish: readable chart dot, keys panel in narrow panes, G drawing, title, display defaults (SP1–SP6)

**Written:** 2026-10-05. **Verified against:** `master` at `6183e56`
(`git status --porcelain` empty; both suites run: 490 and 712 passes; the PF1–PF8 run reviewed;
`tui/app.py` (`_geometry_title`, `ConvergencePlot` dot colour, `KeysPanel`, `theme_palette`,
`readable`, the three `show_job`s, the display toggles), `tui/graphics_probe.py` and
`core/orca_input.py` read; the pop-up frame and keys content measured headless at 180 × 50,
100 × 30 and 80 × 24).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_SMALL_POLISH_PROGRESS.md` (template at the end).

Three items from the PF review and three from the person. The chart's selected dot uses the
raw theme colour (2.45:1 on nord) where statuses are made readable; the `?` panel is clipped in
a pane narrower than ~92 columns; no test shows that `G` changes what the panes draw. The
person asks for the graphics backend's name to leave the geometry title, and for display
defaults by job type: a multilayer (QM/MM, QM/XTB, ONIOM) job opens with fog, see-through and
CPK; a single-level job with fog and CPK. The goal a deviation must still meet: every key in
`?` is readable in an 80-column pane, and switching jobs shows each job in its type's defaults.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (490 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (712 `pass` lines) | ~110 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout. Every
task runs both suites. Neither suite starts ORCA or reads real jobs; `tests/test_orcamon.py`
points every `XDG_*` directory at scratch.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design;
- an existing test's expected value or input has to change other than the ones a task names;
- the keys panel cannot be made to fit 76 columns by the shortening SP2 allows;
- a hand-derived expected value disagrees with the code while the code follows the task exactly.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never write the person's own config, cache or state.
- Never bind a key containing `ctrl+` or `alt+`; never drop a row from the `?` panel.
- Never define the same top-level name in both test files; never loosen, delete or skip an
  assertion other than the ones a task names; never `git push`.

## Scope

**In scope:** the chart dot through `readable`; a keys panel that fits 80 columns and scrolls when
it cannot; tests that `G` reaches both renderers; a geometry title without the backend's name;
per-job display defaults; the README sentences these touch.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The chart's selected dot takes the readable palette colour: `theme_palette(app)["red"]` (PF3 D4), as statuses do. | planner, 2026-10-05 |
| D2 | The keys panel fits an 80 × 24 pane: row texts are shortened until its content is at most 76 columns wide (the 80-column frame minus border and padding), and its columns sit in a container that scrolls in both directions, so a pane narrower still loses nothing. | planner, 2026-10-05 |
| D3 | The geometry title no longer names the graphics backend (`herdr`, `kitty`, `text`) or its note; it reads `geometry (CPK · fog · see-through · <mode>)`. A non-empty `graphics_note` (e.g. `images extra not installed`) is shown once as a notification when the app mounts. | user (remove it), planner (the note), 2026-10-05 |
| D4 | Display defaults by job type, applied every time the pane changes job: representation `cpk` and fog on for every job; see-through on for a multilayer job and off for a single-level one. A person's `v`, `f`, `x` last until the next job change (as the hydrogens toggle already does). | user (defaults), planner (when applied), 2026-10-05 |
| D5 | A job is multilayer when its parsed output named QM atoms (`job.state.qm_atom_indices` is a non-empty set) or its input has a `%qmmm` block (`job.input.multilayer`); ORCA's QM/MM, QM/XTB, QM/QM2 and ONIOM all use `%qmmm`. | planner, 2026-10-05 |
| D6 | Tasks run SP1 → SP6 in order, each one commit on `master` with its task ID in the message. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8.
Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
bottom of each test file; `check(label, ok, detail)` records a pass or FAIL line.

**Chart dot.** `src/orcamon/tui/app.py:323` draws the selected point with
`color=Color.parse(self.app.theme_variables["error"]).rgb`. `theme_palette(app)` (line 2077)
returns `{"red", "green", "yellow", "cyan"}` already passed through `readable(hex, surface)`
(line 2061). On nord the raw error is `#BE616A` (2.45:1 against surface `#3B4252`); the palette's
red is `#DA7A82`. PF7's check in `test_statuses_take_the_theme_colours`
(`tests/test_orcamon.py` from line 2553) pins the raw `(190, 97, 106)`.

**Keys panel.** `KeysPanel` composes inside the shared `#popup` frame (96 × 24,
`max-width: 100%`, round border, `padding: 0 1`) a `Horizontal` of three `Vertical` columns from
`KEY_PANEL_COLUMNS`; each row is a `Static` of the keys padded to 6, bold, then the text.
Measured: at 180 × 50 and 100 × 30 the frame is 96 × 24 and the content 85 × 20 (the
`Horizontal`'s `virtual_size`); at 80 × 24 the frame shrinks to 80 × 24, its inner width is 76,
and the 85-wide content is clipped. `test_the_key_panel_is_compact_and_complete` measures
`panel.query_one(Horizontal).region` (≤ 100 × 26); `test_question_mark_lists_every_key` checks
every row's text is in the panel.

**G drawing.** `RotatableGeometryImage._layer_qm(job)` returns the pending `after` set while a
layer change is set, else `job.state.qm_atom_indices`. `TextGeometry.render()` (returns a Rich
`Text`) calls `geometry_text.render(atoms, w, h, self.view(), self._layer_qm(self._job),
self._bonds_for(atoms))`; `KittyGeometryImage._push` and `HerdrGeometryImage._push` call
`geometry_render.render(atoms, view, qm_atom_indices=self._layer_qm(job), ...)` (the module is
imported inside `_push` as `from . import geometry_render`). In the text renderer an atom's glyph
is bold when it is in the QM set and dim otherwise, and a bond whose two atoms are both QM uses
the QM bond style. `test_g_moves_atoms_between_the_layers` (from line 4615) builds the
input-only multilayer job `qmx` (`SELECT_ATOMS`, `QMAtoms {0:3}`) and does not inspect a render.

**Title.** `MonitorApp._geometry_title()` (line 2828) returns
`f"geometry ({self.graphics}{note} · {REPRESENTATION_NAMES[...]}{fog}{see_through}{mode})"`
with `note = f", {self.graphics_note}"` when set, and `f"geometry ({self.graphics}{note})"`
before the pane exists; `_title_geometry` appends the point, picks, draft and so on.
`graphics_note` comes from `graphics_probe.choose` and is `None` or
`"images extra not installed"`. No test asserts the backend's name in the title.

**Display state.** `RotatableGeometryImage.__init__` sets `representation = "cpk"`, `fog = True`,
`see_through = False` (lines 626–628); `action_toggle_fog`, `action_toggle_see_through`,
`action_next_representation` flip them and call `self.app.update_detail()`. The three
`show_job`s (Kitty, Text, Herdr) reset the picks, the group, its undo stack and the layer change
under `if job is not self._job:`; `TextGeometry.show_job` also resets `self._hydrogens = None`
there. `core/orca_input.py`: `JobInput.multilayer` is `bool(_QMMM_RE.search(text))` with
`_QMMM_RE = re.compile(r"%qmmm\b", re.I)` — True for the `qmx` input, False for `_water_job`'s.
`job.input` is a `JobInput` for ORCA jobs (it can be `None` before the input is read).
The existing see-through test (`x` on the single-level job `opt_maxiter`, ~line 1590) expects
`x` to turn see-through on, then off.

---

# Phase 1 — Review items

### SP1 — A readable chart dot

**Why:** the selected dot is the one theme colour left unguarded (§ Facts "Chart dot", D1).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. At `tui/app.py:323` use `color=Color.parse(theme_palette(self.app)["red"]).rgb`.
2. Update the PF7 check in `test_statuses_take_the_theme_colours` to expect
   `Color.parse(theme_palette(app)["red"]).rgb` (on nord `(218, 122, 130)`, `#DA7A82`) and add that
   its contrast with nord's surface is ≥ 3.0 (`contrast` from `tui/app.py`).

**Acceptance:**
- The updated check passes (the only expected value this task changes); both suites
  `0 failure(s)`.

### SP2 — A keys panel that fits an 80-column pane

**Why:** at 80 × 24 the panel's 85-column content is clipped by the 76-column frame interior
(§ Facts "Keys panel", D2).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Put the panel's `Horizontal` of columns inside a `ScrollableContainer` (textual.containers)
   that fills the frame and scrolls both ways (`overflow: auto auto`).
2. Shorten row texts (and the key padding from 6 to 5 if needed) until the `Horizontal`'s
   `virtual_size.width` is ≤ 76 at 80 × 24. Keep every row and every action; keep the four group
   titles' words (`jobs`, `chart`, `app`, `geometry`).
3. Add `test_the_keys_fit_a_narrow_pane` (and to the run list).

**Acceptance (`test_the_keys_fit_a_narrow_pane`):**
- Headless at 80 × 24 on `_water_job`: after `?`, the `Horizontal`'s `virtual_size.width` ≤ 76
  and `virtual_size.height` ≤ 22, and the panel is inside a `ScrollableContainer`.
- `test_the_key_panel_is_compact_and_complete` and `test_question_mark_lists_every_key` pass
  (their texts follow the new `KEY_PANEL`); both suites `0 failure(s)`.

### SP3 — `G` reaches both renderers

**Why:** no test shows that a pending layer change changes the picture (PF review).
**Depends on:** none.
**Files:** `tests/test_orcamon.py`.

**Do:**
1. In `test_g_moves_atoms_between_the_layers`, after `G` with the group `{7, 8, 9}`, clear the
   group and the picks (`geometry.set_group(frozenset())`, `geometry.set_selection(())` — neither
   drops the layer change) and check that `geometry.render()` equals
   `geometry_text.render(atoms, w, h, geometry.view(), {0,1,2,3,7,8,9}, geometry._bonds_for(atoms))`
   and differs from the same call with `{0,1,2,3}` (`atoms` from `geometry._atoms_for(...)`,
   `w, h` the content size).
2. Add a kitty-graphics run of the same job (`graphics="kitty"`): replace
   `orcamon.tui.geometry_render.render` with a wrapper that records its `qm_atom_indices`
   argument (restore it after); after `G` with the group `{7, 8, 9}` and one more redraw, the
   last recorded value is `{0,1,2,3,7,8,9}`.

**Acceptance:**
- Both new checks pass; no source file changes; both suites `0 failure(s)`.

---

# Phase 2 — Requests

### SP4 — The geometry title without the backend's name

**Why:** the person does not want `herdr`/`kitty`/`text` in the title (D3).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `_geometry_title()` returns `f"geometry ({REPRESENTATION_NAMES[...]}{fog}{see_through}{mode})"`
   with the same `fog`, `see_through`, `mode` parts (each starting `" · "` — drop the leading
   separator of the first part present so the text inside the parentheses never starts with
   `·`), and `"geometry"` before the pane exists.
2. In `MonitorApp.on_mount`, when `self.graphics_note` is set,
   `self.notify(f"graphics: {self.graphics_note}", timeout=8)`.
3. Add `test_the_geometry_title_names_the_view_only` (and to the run list).

**Acceptance (`test_the_geometry_title_names_the_view_only`):**
- For each of `graphics="text"` and `graphics="kitty"` on `_water_job`, the title starts
  `geometry (CPK · fog` and contains none of `text`, `kitty`, `herdr` before the closing `)`.
- With `graphics_note="images extra not installed"` a notification
  `graphics: images extra not installed` is shown (record `app.notify` as other tests do).
- Both suites `0 failure(s)`.

### SP5 — Display defaults by job type

**Why:** a multilayer job reads best with the environment ghosted, a single-level one without
(D4, D5).
**Depends on:** SP4.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Module-level `is_multilayer(job) -> bool` (D5): `False` for `None`; else
   `bool(job.state.qm_atom_indices)` or `bool(getattr(job.input, "multilayer", False))`.
2. `RotatableGeometryImage._apply_display_defaults(job)`: `self.representation = "cpk"`,
   `self.fog = True`, `self.see_through = is_multilayer(job)`. Call it in each of the three
   `show_job`s under `if job is not self._job:` (with the other resets) and request the title
   update the toggles already request.
3. Add `test_each_job_opens_in_its_defaults` (and to the run list): a root with `_water_job`
   (single level) and the input-only multilayer `qmx` job (as in
   `test_g_moves_atoms_between_the_layers`), text graphics; switch jobs with
   `app._select_label(label)` and wait until `geometry._job` is that job.

**Acceptance (`test_each_job_opens_in_its_defaults`):**
- On `qmx`: `representation == "cpk"`, `fog is True`, `see_through is True`, the title contains
  `see-through`. Then `x` and `v` (see-through off, wireframe).
- On the water job: `representation == "cpk"`, `fog is True`, `see_through is False`.
- Back on `qmx`: `see_through is True` and `representation == "cpk"` (the defaults again).
- The existing see-through test (`x` on `opt_maxiter`) passes unchanged; both suites
  `0 failure(s)`.

---

# Phase 3 — Documentation

### SP6 — README

**Why:** the README's TUI text should say what the title shows and how each job opens.
**Depends on:** SP5.
**Files:** `README.md`.

**Do:**
1. In the TUI keys/geometry text: the pane opens every job in CPK with fog, and a multilayer
   (QM/MM, QM/XTB, ONIOM) job with see-through on; `v`, `f`, `x` change that until the next job;
   the title names the representation and what is on, and the graphics mode is no longer in it.
2. If the README describes the `?` panel's layout or width, keep it accurate (it now scrolls in a
   narrow pane).

**Acceptance:**
- `grep -n "see-through" README.md` shows the new sentence; both suites `0 failure(s)`.

---

## Out of scope

1. Remembering a person's `v`/`f`/`x` per job across job switches or sessions.
2. A two-column or reflowing keys panel (SP2 shortens and scrolls instead).
3. A setting to turn the per-type defaults off.

## Progress template

```markdown
# Small polish (SP1–SP6) — Progress

Plan: `docs/plans/PLAN_ORCAMON_SMALL_POLISH.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| SP1 readable chart dot | TODO | | | |
| SP2 keys panel fits 80 columns | TODO | | | |
| SP3 G reaches both renderers | TODO | | | |
| SP4 title without the backend | TODO | | | |
| SP5 display defaults by job type | TODO | | | |
| SP6 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (712 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
