# orcamon — labels off by default and tokyo-night on first open (DF1–DF3)

**Written:** 2026-10-05. **Verified against:** `master` at `6ee74cb`
(`git status --porcelain` empty; both suites run: 490 and 724 passes, 0 failures; the whole
change prototyped — `src/orcamon/tui/app.py` plus the four named tests — to 490 and 729 passes,
0 failures; `tui/app.py` `RotatableGeometryImage.__init__`/`_apply_display_defaults`,
`MonitorApp.__init__`'s theme block, `tui/settings.py`, Textual 8.2.8's built-in theme list and
`OptionList` wrap, and the four tests read).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_DEFAULTS_PROGRESS.md` (template at the end).

Two default changes left out of the small-polish plan. Atom labels open OFF, and are
re-applied every time the pane changes job, exactly like `v`, `f` and `x`; and a fresh app with
no saved theme opens on Textual's `tokyo-night` theme (the person's "tokio-nights"). The goal a
deviation must still meet: `l` still toggles the labels and a job change returns them to off; a
person's saved theme always still wins over the default.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (490 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (724 `pass` lines) | ~110 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout. Every
task runs both suites. Neither suite starts ORCA or reads real jobs; `tests/test_orcamon.py`
points every `XDG_*` directory at scratch.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design;
- an existing test's expected value or input has to change other than the ones a task names
  (DF1 names `test_the_tui_runs_headless` and `test_each_job_opens_in_its_defaults`; DF2 names
  `test_the_theme_picker_previews_and_remembers` and `test_every_theme_is_readable`);
- a hand-derived expected value disagrees with the code while the code follows the task exactly.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never write the person's own config, cache or state; the tokyo-night default is never saved
  to `settings.json` unless the person picks a theme in the picker.
- Never bind a key containing `ctrl+` or `alt+`; never drop a row from the `?` panel.
- Never define the same top-level name in both test files; never loosen, delete or skip an
  assertion other than the ones a task names; never `git push`.

## Scope

**In scope:** `show_labels` off in `RotatableGeometryImage.__init__` and in
`_apply_display_defaults`; the `tokyo-night` default in `MonitorApp.__init__`; the four existing
tests these change; the README sentences for labels, the `l` key and the default theme.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | Atom labels open off, and `_apply_display_defaults` sets `show_labels = False` on every job change, as it already does for `v`/`f`/`x`. `l` toggles them until the next job. | user, 2026-10-05 |
| D2 | With no valid saved theme, `MonitorApp.__init__` sets `self.theme = "tokyo-night"`. A valid saved theme still wins; an unknown name, a malformed file or a saved ANSI theme falls back to `tokyo-night` (the current fallback is Textual's own default, `textual-dark`). The user's "tokio-nights" is Textual 8.2.8's built-in theme `tokyo-night`; there is no `tokio-nights`. The default is in memory only — never written to settings. | user (the default), planner (the name and the fallback), 2026-10-05 |
| D3 | DF1 and DF2 are independent (each changes only its own source lines and its own tests), so either order is green; DF3 (README) depends on both. | planner, 2026-10-05 |
| D4 | DF1 → DF2 → DF3, each one commit on `master` with its task ID in the message. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8.
Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
bottom of each test file; `check(label, ok, detail)` records a pass or FAIL line. A test not in
that list never runs (these four are already listed).

**Labels.** `src/orcamon/tui/app.py:631-634`: the `RotatableGeometryImage.__init__` comment then
`self.show_labels = True`. `_apply_display_defaults` (line 693) sets `representation = "cpk"`,
`fog = True`, `see_through = is_multilayer(job)` and is called in all three `show_job`s under
`if job is not self._job:` (SP5). `action_toggle_labels` (line 818) is `self.show_labels = not
self.show_labels`. `l` is bound in `GEOMETRY_BINDINGS` (line 438). Changing the two defaults
makes exactly one existing check fail at base:
`tests/test_orcamon.py:1546` ("l on the geometry pane turns the atom labels off"): the pane now
opens off, so pressing `l` turns them on.

**Theme.** `src/orcamon/tui/app.py:2472-2477`:
```
        saved_theme = settings.load().get("theme")
        if isinstance(saved_theme, str) and saved_theme in pickable_themes(self):
            self.theme = saved_theme
```
`pickable_themes(app)` (line 2059) is `sorted(name for name in app.available_themes if not
name.startswith("ansi-"))` — 19 names. `settings.load()` (tui/settings.py:28) returns `{}` when
the file is missing, unreadable, malformed or not an object. Textual 8.2.8's built-in themes
are the 21 names; `tokyo-night` is a valid built-in. The sorted pickable list is
`atom-one-dark`, `atom-one-light`, `catppuccin-frappe`, `catppuccin-latte`,
`catppuccin-macchiato`, `catppuccin-mocha`, `dracula`, `flexoki`, `gruvbox`, `monokai`, `nord`,
`rose-pine`, `rose-pine-dawn`, `rose-pine-moon`, `solarized-dark`, `solarized-light`,
`textual-dark`, `textual-light`, `tokyo-night` (index 18, last). Textual's `OptionList` wraps:
from the last option, `down` highlights the first. So with `tokyo-night` as the opening theme,
`ThemePicker` highlights index 18 and one `down` previews `atom-one-dark` (verified by running
the changed code). `tokyo-night`'s raw `error` `#F7768E` is already 5.5:1 on its surface, so
`theme_palette(app)["red"]` equals it and `test_the_chart_marks_the_point_it_selected` does not
change. Changing the default makes exactly eight existing checks fail at base:

- `test_the_theme_picker_previews_and_remembers` (line 2631): 7 checks — the fresh-start theme
  (line 2650), the previewed theme (2658), the escape restore (2664), the kept theme and saved
  document (2671), the saved-theme-at-start (2687), the unknown saved name (2691) and the
  malformed file (2696). Expected `textual-dark`/`textual-light` become `tokyo-night`/
  `atom-one-dark`.
- `test_every_theme_is_readable` (line 2794): 1 check (line 2846), a saved ANSI theme now falls
  back to `tokyo-night`.

**Prototype.** With the two source changes and the named test edits applied and both suites run:
`test_monitor.py` last line `0 failure(s)`, 490 `pass`; `test_orcamon.py` last line
`0 failure(s)`, 729 `pass` (+5 checks: +1 in `test_the_tui_runs_headless`, +4 in
`test_each_job_opens_in_its_defaults`; the theme edits change values, not counts). The tree was
restored to `6ee74cb` afterwards.

## Conventions

- No new test function is needed: DF1 and DF2 edit existing, already-listed tests. Do not add a
  name to either run list.
- README prose is wrapped near 80 columns; keep the wrapping tidy but match the sentences, not
  the exact line breaks.
- No network.

---

# Phase 1 — Defaults

### DF1 — Atom labels open off

**Why:** the person wants labels disabled by default (D1). At base the pane opens with
`show_labels = True` (`app.py:634`) and only `l` turns them off.
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `RotatableGeometryImage.__init__` (`src/orcamon/tui/app.py`, line 634) change
   `self.show_labels = True` to `self.show_labels = False`. Leave the comment above it.
2. In `_apply_display_defaults` (line 693-699) add `self.show_labels = False` as the line after
   `self.see_through = is_multilayer(job)`, so a job change re-applies it. Do not touch the
   three `show_job`s: they already call `_apply_display_defaults` under `if job is not
   self._job:`.
3. In `test_the_tui_runs_headless` (`tests/test_orcamon.py`, the block at line 1543-1548)
   replace the single `l` check with the opening default plus the toggle:
```
            geometry = app.query_one("#geometry")
            geometry.focus()
            check("the atom labels are off when the pane opens",
                  geometry.show_labels is False, f"{geometry.show_labels}")
            await pilot.press("l")
            await pilot.pause(0.2)
            check("l on the geometry pane turns the atom labels on", geometry.show_labels is True)
            await pilot.press("l")
            await pilot.pause(0.2)
```
4. In `test_each_job_opens_in_its_defaults` (line 2256), add four checks with the existing
   `check(...)`/`press(...)` helpers:
   - after the "the multilayer job opens CPK, fog and see-through" check:
     `check("the multilayer job opens with atom labels off", pane.show_labels is False,
     f"{pane.show_labels}")`, then `await press("l")` and
     `check("l turns the atom labels on until the next job", pane.show_labels is True,
     f"{pane.show_labels}")`;
   - after the "the single-level job opens CPK and fog, without see-through" check:
     `check("the single-level job opens with atom labels off again", pane.show_labels is False,
     f"{pane.show_labels}")`;
   - after the "and going back to the multilayer job restores its defaults" check:
     `check("and the defaults include atom labels off again", pane.show_labels is False,
     f"{pane.show_labels}")`.
   Leave the existing `x`/`v` presses and checks in place; place the new `press("l")` before
   them.

**Acceptance:**
- Both suites `0 failure(s)`: `test_monitor.py` 490 `pass`; `test_orcamon.py` 729 `pass`
  (724 at base + the 5 new checks). The only changed existing check is
  `test_the_tui_runs_headless`'s label check (`test_each_job_opens_in_its_defaults` gains
  checks only).
- No source line other than the two in `RotatableGeometryImage` changes; no theme line changes.

### DF2 — A fresh app opens on tokyo-night

**Why:** the person wants `tokyo-night` when the app opens for the first time (D2). At base an
empty settings file leaves Textual's own default `textual-dark` (`app.py:2475-2477`).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. In `MonitorApp.__init__` (`src/orcamon/tui/app.py`, line 2475-2477) extend the saved-theme
   block with an `else`:
```
        saved_theme = settings.load().get("theme")
        if isinstance(saved_theme, str) and saved_theme in pickable_themes(self):
            self.theme = saved_theme
        else:
            self.theme = "tokyo-night"
```
   Do not write anything to settings; the picker's own save is unchanged.
2. In `test_the_theme_picker_previews_and_remembers` (`tests/test_orcamon.py`, line 2631) change
   the eight expected names:
   - line 2650-2651 label `a fresh app starts on tokyo-night when nothing is saved (D6)` and
     `app.theme == "tokyo-night"`;
   - line 2658-2662 the `down` preview: change the label to `the highlight previews the first
     theme when the last wraps, unsaved` and expect `app.theme == "atom-one-dark"` (the sorted
     list wraps from the last option);
   - line 2664-2669 escape: `app.theme == "tokyo-night"`;
   - line 2671-2680 enter: `app.theme == "atom-one-dark" and stored == {"theme":
     "atom-one-dark"}`;
   - line 2687-2689 saved-at-start: `app.theme == "atom-one-dark"`;
   - line 2691-2694 unknown name: `app.theme == "tokyo-night"`;
   - line 2696-2699 malformed file: `app.theme == "tokyo-night"`.
3. In `test_every_theme_is_readable` (line 2794) change the line 2846 check to label
   `a saved ANSI theme is ignored and tokyo-night stays (D3)` and
   `app.theme == "tokyo-night"`.

**If unsure:** if `down` from `tokyo-night` in the picker does not land on `atom-one-dark`,
read `ThemePicker.__init__`'s `options.highlighted` line and the sorted list in § Facts, and
use the name one step after `tokyo-night`'s position; report the change as a deviation rather
than guessing a second time.

**Acceptance:**
- Both suites `0 failure(s)`: `test_monitor.py` 490 `pass`; `test_orcamon.py` 729 `pass` (no
  count change from DF1; only the eight expected names above change).
- No labels line changes; `git diff` on `src/orcamon/tui/app.py` shows only the two `else`
  lines.

---

# Phase 2 — Documentation

### DF3 — README

**Why:** the README says labels are hidden by `l` (implying on by default) and does not name the
opening theme.
**Depends on:** DF1, DF2.
**Files:** `README.md`.

**Do:**
1. In the geometry bullet (around line 188-193), say every job opens in CPK, with fog on and the
   atom labels off, and that `v`, `f`, `x` and `l` change that until the next job. Keep the
   existing "multilayer job ... also opens with see-through on" sentence.
2. In the keys paragraph (around line 227), change "`l` hides the atom labels (the index numbers
   in pixel mode; in text mode atoms become dots)" to say `l` toggles the atom labels, off by
   default (the index numbers in pixel mode, element symbols in text mode).
3. In the Theme bullet (around line 199-205), after the sentence about Escape putting back the
   opening theme, add that until a theme is chosen the TUI opens on `tokyo-night`.

**Acceptance:**
- `grep -n "tokyo-night" README.md` shows the new Theme-bullet sentence.
- `grep -n "labels off" README.md` shows the geometry sentence; `grep -n "toggles the atom
  labels" README.md` shows the keys sentence.
- Both suites `0 failure(s)`: `test_monitor.py` 490 `pass`; `test_orcamon.py` 729 `pass`.

---

## Out of scope

1. Making the default theme configurable, or saving `tokyo-night` to settings without a pick.
2. Remembering a person's `l` across job switches or sessions.
3. A second default theme for light terminals.

## Progress template

```markdown
# Defaults (DF1–DF3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_DEFAULTS.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 labels off by default | TODO | | | |
| DF2 tokyo-night first open | TODO | | | |
| DF3 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (724 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
