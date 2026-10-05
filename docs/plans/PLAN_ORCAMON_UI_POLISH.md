# orcamon — UI polish: keys without Ctrl or Alt, themes, a sturdier cache, cheaper scans (UP1–UP8)

**Written:** 2026-10-05. **Verified against:** `master` at `b47f7f7`
(`git status --porcelain` empty; both suites run: 481 and 637 passes; `tui/app.py` (every
`BINDINGS`, `KEY_PANEL`, `KeysPanel`, `on_click`, `_folder_status`, `_status_style`,
`_apply_scan`, `_refresh_folder_rows`, `_show_text`, `save_cache`, `_scan`, `on_mount`,
`on_unmount`, `run`), `tui/raster.py`, `tui/geometry_text.py`, `core/geometry.py` (`View`),
`core/liveness.py`, `core/discovery.py` and the README read; Textual's key names, themes and
theme variables probed in the venv; the TUI profiled headless on the person's 90-job tree with
scratch cache and state directories).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_UI_POLISH_PROGRESS.md` (template at the end).

The person runs orcamon inside a terminal multiplexer (herdr), where Ctrl and Alt chords are
the multiplexer's. This plan gives the TUI a key map with no Ctrl or Alt keys and a regrouped
`?` panel; a theme picker whose choice is remembered and which every colour in the TUI follows
(statuses, summary, chart, the pixel background, light-theme atom colours); a parse cache that
survives a killed pane; and two cheap scan savings. The goal a deviation must still meet: every
action stays reachable from the keyboard without Ctrl or Alt, the `?` panel lists exactly the
bound actions, and nothing the person sees changes colour except through the theme.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (481 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (637 `pass` lines) | ~95 s |

Count passes with `... | grep -c '^  pass'`. Run `test_orcamon.py` with a 300 s timeout. Every
task runs both suites. Neither suite starts ORCA or reads real jobs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design (a Textual key name or API
  behaves otherwise, a function named there has another signature);
- an existing test's expected value has to change other than the ones a task names;
- the `?` panel exceeds 100 × 26 cells after the shortening a task's **If unsure** allows;
- a change would need `REPORT_SCHEMA`, `STEER_SCHEMA` or a JSON key changed;
- a hand-derived expected value disagrees with the code while the code follows the task exactly.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never write the person's own config, cache or state: every test and manual run sets
  `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and `XDG_STATE_HOME` to scratch directories.
- Never bind a key containing `ctrl+` or `alt+` (Ctrl+click on an atom stays: it is a mouse
  gesture with `g` as its keyboard equivalent).
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/`.
- Never define the same top-level name in both test files; never loosen, delete or skip an
  assertion other than the ones a task names; never `git push`.

## Scope

**In scope:** the geometry, app and panel key maps; the `?` panel layout; a settings file and a
theme picker; theme-derived colours in the job list, summary, chart and both geometry
renderers; a separate group hue; saving the cache after the first scan, at exit and on
SIGHUP/SIGTERM; one process-table read per scan; cheaper job discovery; README text.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | No key binding uses Ctrl or Alt. Pan moves to **Shift+arrows**; the side column width to **`<` `>`**. | user, 2026-10-05 |
| D2 | **`+` and `-` zoom**, `=` zooms in too (no Shift needed). While a preview is live (`e` or `t`), `+`/`-` step the preview instead, as the title already says. | planner, 2026-10-05 (user agreed to the proposal) |
| D3 | Group grow/shrink move from `}`/`{` to **`]`/`[`** (US layout: plain keys). `{`/`}` are no longer bound. | user (layout), planner, 2026-10-05 |
| D4 | Tab / Shift+Tab move between panes and are listed in `?`. The fold keys stay Enter and Space; the panel shows them as `⏎/␣` so they do not read as a chord. | planner, 2026-10-05 |
| D5 | The `?` panel has three columns: jobs, chart and app; geometry · view; geometry · picks. | planner, 2026-10-05 |
| D6 | **`T`** opens a theme picker listing Textual's themes; moving the highlight previews a theme, Enter keeps it, Escape restores the one before. The choice is saved as `{"theme": NAME}` in `$XDG_CONFIG_HOME/orcamon/settings.json` (`~/.config/orcamon/` when unset) and applied at start; an unknown saved name is ignored. | user (picker), planner (details), 2026-10-05 |
| D7 | The TUI's status colours come from the theme: the style words `red`, `green`, `yellow`, `cyan` that `core/report.py` uses become the theme's `error`, `success`, `warning` and `primary`. The core keeps its words (the CLI does not change). The chart's selected dot takes `error`. | planner, 2026-10-05 |
| D8 | Both geometry renderers know the pane's background (`View.background`, the theme's `surface`, default `(30, 30, 30)`, which is textual-dark's). The pixel renderer paints and fogs toward it; on a light background (luminance > 128) the text renderer draws H, C and bonds in darker greys. | planner, 2026-10-05 |
| D9 | The group's tint and text style become magenta (`(230, 60, 230)`), so they no longer look like the yellow of "stalled" and "finished with flags". Picks stay cyan. | planner, 2026-10-05 |
| D10 | The parse cache is saved once right after the first scan in which every job is parsed, at unmount, and on SIGHUP/SIGTERM before exiting, in addition to every 60 s. | planner, 2026-10-05 (measured: a cold start re-parses 1.2 M lines, 15 s CPU) |
| D11 | One process-table read per liveness snapshot; discovery's name test uses a precomputed suffix tuple and `looks_like_orca_input` remembers its answer per `(path, inode, size, mtime_ns)`. Discovery's results are otherwise unchanged. | planner, 2026-10-05 |
| D12 | Tasks run UP1 → UP8 in order, each one commit on `master` with its task ID in the message. | planner, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8,
textual-plotext. Tests are plain functions run from the explicit list under
`if __name__ == "__main__":` at the bottom of each test file; `check(label, ok, detail)`
records a pass or FAIL line. `tests/test_orcamon.py` sets `XDG_STATE_HOME` to a temporary
directory at import (near its top); it does not set `XDG_CONFIG_HOME`.

**Textual key names** (`textual.keys._character_to_key`): `<` `less_than_sign`, `>`
`greater_than_sign`, `=` `equals_sign`, `+` `plus`, `-` `minus`, `[` `left_square_bracket`,
`]` `right_square_bracket`; Shift+arrows are `shift+left` etc.; `pilot.press("shift+right")`
sends one.

**Bindings today** (`src/orcamon/tui/app.py`). `ConvergencePlot.BINDINGS` (line 173): `left`,
`right`, `end`, `a`. `GEOMETRY_BINDINGS` (line 425): arrows rotate; `l f x i I s v h p o 0`;
`[` `zoom_out`, `]` `zoom_in`; `ctrl+left/right/up/down` → `pan_left/right/up/down`; `e`
`edit_value`; `plus` `nudge_up`, `minus` `nudge_down`; `escape` `back_out`; `w` `write_draft`;
`right_curly_bracket` `grow_group`, `left_curly_bracket` `shrink_group`; `M` `group_molecule`;
`g` `group_picks`; `t` `move_group`. `JobTree.BINDINGS` (line 1938): `j k l right h left`,
`enter`/`space` `toggle_folder`, `E` `open_all`, `W` `close_all`. `MonitorApp.BINDINGS` (line
2162): `q r m S C`, `alt+left` `shrink_side`, `alt+right` `grow_side`, `b`, `question_mark`.
`ZOOM_STEP = 1.2`; `action_zoom_in/out` multiply/divide `self.zoom` (clamped) and redraw.
`_nudge(sign)` steps a live move preview, else a live value preview (it needs 2–4 picks).

**Key panel.** `KEY_PANEL` (line 1995) is a dict `group name -> ((keys, (actions…), text), …)`;
`KEY_PANEL_COLUMNS = (("jobs",), ("geometry",), ("chart", "app"))`; `KeysPanel.compose` writes
each group's name as a title and each row as `f"{keys:<6}"` bold + text.
`test_the_key_panel_is_compact_and_complete` holds the set of panel actions equal to the set of
actions bound in `JobTree.BINDINGS`, `ConvergencePlot.BINDINGS`, `GEOMETRY_BINDINGS` and
`MonitorApp.BINDINGS`, and the panel within 100 × 26 cells;
`test_question_mark_lists_every_key` checks that the titles `jobs`, `chart`, `geometry`, `app`
and every row's text appear in the panel.

**Tests that press keys this plan moves.** `test_the_side_column_resizes` (`tests/test_orcamon.py`
~1975) presses `alt+right` / `alt+left`; `test_the_tui_grows_a_group` (~3656) presses
`right_curly_bracket` / `left_curly_bracket`. No test presses `ctrl+` arrows or `[`/`]` for zoom.
README keys text: `README.md:204–220` and the group paragraph `:527–530`.

**Themes.** `App.available_themes` holds 21 names (`ansi-dark`, `ansi-light`, `atom-one-dark`,
`atom-one-light`, `catppuccin-frappe`, `catppuccin-latte`, `catppuccin-macchiato`,
`catppuccin-mocha`, `dracula`, `flexoki`, `gruvbox`, `monokai`, `nord`, `rose-pine`,
`rose-pine-dawn`, `rose-pine-moon`, `solarized-dark`, `solarized-light`, `textual-dark`,
`textual-light`, `tokyo-night`). `app.theme` is the current name (default `textual-dark`);
`app.current_theme.dark` says dark or light; `app.theme_variables` maps `surface`, `primary`,
`error`, `success`, `warning`, `accent`, … to `#RRGGBB` strings — it reflects a new theme only
after the next refresh (`await pilot.pause()` in a test). Measured values: textual-dark surface
`#1E1E1E`, primary `#0178D4`, error `#B93C5B`, success `#4EBF71`, warning `#FEA62B` (accent is
the same as warning there, so "running" must not use accent); nord surface `#3B4252`, primary
`#88C0D0`, error `#BE616A`, success `#A3BE8C`, warning `#EACB8B`; textual-light surface
`#D8D8D8`, dark False. `app.theme_changed_signal` is an instance attribute (textual-plotext
subscribes to it with `subscribe(widget, callback)`); textual-plotext already re-themes the
chart canvas by itself. `textual.color.Color.parse(hex).rgb` gives an `(r, g, b)` tuple;
plotext accepts an `(r, g, b)` tuple as a colour.

**Status colours.** `core/report.py`: `STATUS_STYLE` (line 32) maps statuses to `"dim"`,
`"cyan"`, `"bold red"`, `"bold green"`, `"bold yellow"`, `"bold cyan"`, `"yellow"`;
`FINISHED_WITH_FLAGS_STYLE = "bold yellow"`; `render_summary_markup(report)` returns Rich-style
markup whose tags are style words, written `[{style}]text[/{style}]`, with literal `[` escaped
as `\[`. `tui/app.py`: `_folder_status(jobs) -> Text` (line 1904, module level) styles folder
counts with `STATUS_STYLE[...]`/`FINISHED_WITH_FLAGS_STYLE`; `_status_style(job)` (line 1890)
styles a job's status cell; both are called from `MonitorApp` methods (lines ~2686, 2692, 2783,
2849). `_apply_scan` rewrites a status cell only when `self._rendered_rows[label]` changed;
`_refresh_folder_rows` only when `self._rendered_folders[key]` changed; `_show_text(widget,
text)` only when `self._rendered_text[widget.id]` changed. The summary is shown with
`self._show_text(summary, render_summary_markup(build_report(job)))` (~line 2932).
`ConvergencePlot` draws the selected point with `color=SELECTION_COLOR` (`"red"`, line 146) and
skips redrawing while `self._signature_of(job) == self._signature`.

**Renderers.** `core/geometry.py` `View` (dataclass) ends with `selected: tuple = ()` and
`group: frozenset = frozenset()`. `tui/raster.py`: `BACKGROUND = (30, 30, 30)` (line 36) is
used by `_apply_fog` (line ~464, fades toward it), by the see-through blend (line ~571) and to
fill empty pixels (line ~588); `GROUP_RGB = (255, 196, 0)`, `GROUP_TINT = 0.55` (line 59).
`tui/geometry_text.py`: `TEXT_ELEMENT_COLORS` (C lifted to `#a8a8a8`), `QM_BOND_STYLE =
Style(color="#cccccc")`, `ENV_BOND_STYLE = Style(color="#6a6a6a")` (the code compares
`bond_style[k] is not QM_BOND_STYLE`), `GROUP_STYLE = Style(color="black", bgcolor="#ffc400",
bold=True)`. `RotatableGeometryImage.view()` builds the `View` every render.

**Cache.** `CACHE_SAVE_S = 60.0`; `_scan` (worker thread) calls `self.save_cache()` when 60 s
passed since the last save; `save_cache(lock_timeout=None)` writes every parsed job whose
offset changed; `run()` (end of `tui/app.py`) calls `app.save_cache(lock_timeout=1.0)` in a
`finally` after `app.run()` — a headless test never reaches it, and a pane killed by SIGHUP never
returns from `app.run()` cleanly. `MonitorApp.on_unmount` (~line 2312) only removes the view
and focus files. `core/cache.py`: `entry_path(out_path)`, entries are pickles of
`(CACHE_KEY, state)`. Profile on the person's tree: warm start 1.0 s for 90 jobs; cold start
15 s CPU (1.18 M lines through `_process`).

**Scans.** `core/liveness.py`: `SlurmProbe._processes()` (line 298) returns
`(running_orca_cwds(), running_orca_stems(), programs_from(_orca_entries()))` and
`ProcessProbe.snapshot()` (line 218) calls the same three — three `/proc` walks each;
`cwds_from(entries)`, `stems_from(entries)`, `programs_from(entries)` take one entry list.
`core/discovery.py`: `_is_candidate_log(name, orca_out)` (line 165) builds
`"." + p` for every `p in PROGRAM_LOGS` per call (41,472 calls per rediscovery on the person's
tree); `looks_like_orca_input(path)` (line 67) opens and reads every `.inp` on every
rediscovery; `_LOG_PROBE_CACHE` / `_LOG_PROBE_CACHE_LIMIT = 10000` is the existing memo
pattern (cleared when it grows past the limit).

---

# Phase 1 — Keys

### UP1 — A key map without Ctrl or Alt

**Why:** Ctrl+arrows and Alt+arrows are the multiplexer's; `+`/`-` do not zoom; group keys need
Shift (D1–D4).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `GEOMETRY_BINDINGS`: replace the four `ctrl+` arrows with `shift+left/right/up/down` (same
   actions); remove `[`/`]` zoom, `plus`/`minus` nudge and the two curly-bracket bindings; add
   `("plus", "more", "Zoom + / step +")`, `("equals_sign", "more", "Zoom +")`,
   `("minus", "less", "Zoom - / step -")`, `("right_square_bracket", "grow_group", "Group +")`,
   `("left_square_bracket", "shrink_group", "Group -")`.
2. `action_more`: when `self.draft is not None`, `self._nudge(1.0)`; else
   `self.action_zoom_in()`. `action_less` likewise with `-1.0` / `action_zoom_out()`. Keep the
   `nudge_*` and `zoom_*` methods (they are what these call).
3. `MonitorApp.BINDINGS`: replace `alt+left`/`alt+right` with `("less_than_sign", "shrink_side",
   "Narrow side")` and `("greater_than_sign", "grow_side", "Widen side")`; add
   `("tab", "focus_next", "Next pane")` and `("shift+tab", "focus_previous", "Previous pane")`.
4. `KEY_PANEL`: keep it valid for UP1 (UP2 regroups it): pan row keys `⇧←→↑↓`; zoom row
   `("+ = -", ("more", "less"), "zoom; a preview: step")`; drop the `+ -` nudge row; group row
   `("[ ]", ("shrink_group", "grow_group"), "group − / +")`; app side row
   `("< >", ("shrink_side", "grow_side"), "side width")`; add
   `("tab ⇧tab", ("focus_next", "focus_previous"), "next / prev pane")` to `app`; the fold row's
   keys become `⏎/␣`.
5. Tests: in `test_the_side_column_resizes` press `greater_than_sign` / `less_than_sign` where it
   pressed `alt+right` / `alt+left`; in `test_the_tui_grows_a_group` press
   `right_square_bracket` / `left_square_bracket` where it pressed the curly brackets (the only
   expected inputs this task changes). Add `test_the_keys_need_no_ctrl_or_alt` (and to the run
   list).

**Acceptance (`test_the_keys_need_no_ctrl_or_alt`, on `_water_job`, text graphics):**
- No key in `JobTree.BINDINGS`, `ConvergencePlot.BINDINGS`, `GEOMETRY_BINDINGS` or
  `MonitorApp.BINDINGS` contains `ctrl+` or `alt+`.
- Geometry focused, no draft: `plus` → `zoom == 1.2`; `minus` → `zoom == 1.0`; `equals_sign` →
  `zoom == 1.2` (each within 1e-9); `shift+right` → `pan != (0.0, 0.0, 0.0)`.
- With picks `1 0 2` and a preview made with `e` `110` enter (as the existing TUI edit test
  does), `plus` → the title contains `to 111.0° (was 104.5°)` and `zoom` is unchanged.
- `tab` moves focus from the job list to another pane (`app.focused` changes).
- `test_the_side_column_resizes`, `test_the_tui_grows_a_group`, the key-panel tests and the
  existing TUI edit/move tests pass; both suites `0 failure(s)`.

### UP2 — Regroup the `?` panel and the README key text

**Why:** the geometry column is 21 rows of a 26-row limit and mixes viewing with editing (D5);
the README still names the old keys.
**Depends on:** UP1.
**Files:** `src/orcamon/tui/app.py`, `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. `KEY_PANEL` groups: `"jobs"` (unchanged rows), `"chart"` (unchanged), `"app"` (from UP1),
   `"geometry · view"`: rotate, pan, `+ = -`, `0`, `p`, `o`, `v`, `l`, `h`, `f`, `x`, `i I`;
   `"geometry · picks"`: `s`, `[ ]`, `M g`, `t`, `e`, `w`, `esc`. Every row keeps the actions it
   had. `KEY_PANEL_COLUMNS = (("jobs", "chart", "app"), ("geometry · view",),
   ("geometry · picks",))`. Update the comment above `KEY_PANEL` (D5).
2. README: rewrite the TUI "Keys:" bullet (lines ~204–220) and the group paragraph (~527–530)
   with the new keys: Shift+arrows pan, `+`/`-`/`=` zoom (or step a live preview), `[`/`]` group
   grow/shrink, `<`/`>` side width, Tab/Shift+Tab panes, `⏎`/Space fold. Search README and
   `SKILL.md` for `ctrl+arrows`, `alt+`, `` `{` ``, `` `}` ``, `[`/`]` zoom and fix every hit.
3. No code other than `KEY_PANEL`/`KEY_PANEL_COLUMNS` and their comment changes.

**Acceptance:**
- `test_the_key_panel_is_compact_and_complete` (≤ 100 × 26) and
  `test_question_mark_lists_every_key` pass.
- `grep -n "ctrl+arrows\|alt+←\|\`}\`/\`{\`" README.md src/orcamon/SKILL.md` finds nothing.
- Both suites `0 failure(s)`.

**If unsure:** if the panel is wider than 100 cells, shorten row texts (never drop a row) until
it fits; if it still does not, stop.

---

# Phase 2 — Themes

### UP3 — A theme picker that remembers

**Why:** the person wants to choose the colour scheme, like the `?` panel (D6).
**Depends on:** UP2.
**Files:** `src/orcamon/tui/settings.py` (new), `src/orcamon/tui/app.py`, `tests/test_orcamon.py`,
`CLAUDE.md`.

**Do:**
1. `tui/settings.py`: `config_dir()` = `$XDG_CONFIG_HOME/orcamon` when the variable is set and
   not empty, else `~/.config/orcamon`; `load() -> dict` reads `settings.json` there (`{}` when
   missing, unreadable, malformed or not an object); `save(changes: dict) -> None` merges
   `changes` into `load()` and writes it atomically (temporary file in the same directory, then
   `os.replace`), creating the directory; it raises `OSError` on failure.
2. `ThemePicker(OverlayScreen)` in `tui/app.py`: a bordered box titled `theme`, subtitle
   `↑↓ preview · ⏎ keep · esc cancel`, holding an `OptionList` of `sorted(app.available_themes)`
   with the current theme highlighted on mount. Highlighting an option sets `self.app.theme`
   to it; selecting dismisses with the name; Escape sets the theme back to the one current when
   the picker opened and dismisses with `None` (stop the key as `KeysPanel.key_escape` does).
3. `MonitorApp`: binding `("T", "pick_theme", "Theme")`; `action_pick_theme` pushes the picker
   with a callback that, for a name, calls `settings.save({"theme": name})` (an `OSError` →
   `self.notify(f"the theme is used but not saved: {exc}", severity="warning")`). In `__init__`,
   after `super().__init__()`, apply a saved `theme` when it is a string in
   `self.available_themes`. `KEY_PANEL["app"]` gains `("T", ("pick_theme",), "theme")`.
4. `tests/test_orcamon.py`: set `os.environ["XDG_CONFIG_HOME"]` to its own temporary directory
   at import, next to `XDG_STATE_HOME`. Add `test_the_theme_picker_previews_and_remembers` (and to
   the run list).
5. `CLAUDE.md`'s rule on manual runs names `XDG_CONFIG_HOME` along with `XDG_CACHE_HOME` and
   `XDG_STATE_HOME`.

**Acceptance (`test_the_theme_picker_previews_and_remembers`, `_water_job`, text graphics):**
- The app starts on `textual-dark` with no settings file. `T` → `app.screen` is a `ThemePicker`;
  `down` → `app.theme == "textual-light"` (the next sorted name); `escape` → `app.theme ==
  "textual-dark"` and no `settings.json` exists.
- `T`, `down`, `enter` → `app.theme == "textual-light"` and `settings.json` holds
  `{"theme": "textual-light"}`; a new `MonitorApp(...)` built afterwards has
  `theme == "textual-light"`.
- With `settings.json` = `{"theme": "no-such-theme"}` a new app keeps `textual-dark`.
- The key-panel tests pass (100 × 26); both suites `0 failure(s)`.

### UP4 — Statuses, summary and chart in the theme's colours

**Why:** a theme that only recolours borders is not a theme; statuses use fixed Rich colour
words (D7).
**Depends on:** UP3.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `theme_palette(app) -> dict[str, str]` = `{"red": v["error"], "green": v["success"],
   "yellow": v["warning"], "cyan": v["primary"]}` with `v = app.theme_variables`.
   `themed(style: str, palette) -> str`: the style's space-separated words with each word that
   is a palette key replaced by its colour. `themed_markup(markup, palette) -> str`:
   `re.sub(r"(?<!\\)\[(/?)([a-z][a-z #0-9]*)\]", lambda m: f"[{m.group(1)}{themed(m.group(2), palette)}]", markup)`.
2. `_status_style(job, palette)` and `_folder_status(jobs, palette)` return themed styles; their
   callers pass `theme_palette(self)`. The summary is shown as
   `themed_markup(render_summary_markup(...), theme_palette(self))`. `ConvergencePlot` draws the
   selected point with `color=Color.parse(self.app.theme_variables["error"]).rgb` (remove
   `SELECTION_COLOR`).
3. Re-theme on change: in `MonitorApp.on_mount`, `self.theme_changed_signal.subscribe(self,
   self._on_theme_changed)`; `_on_theme_changed(theme)` calls
   `self.call_after_refresh(self._retheme)`; `_retheme()` clears `self._rendered_rows`,
   `self._rendered_folders` and `self._rendered_text`, sets the chart's `_signature = None`,
   calls `self._apply_scan()` and requests a geometry redraw (`geometry._input.request()`).
4. Add `test_statuses_take_the_theme_colours` (and to the run list).

**Acceptance:**
- `themed("bold red", {"red": "#BF616A"}) == "bold #BF616A"`; `themed("dim", {...}) == "dim"`;
  `themed_markup("[bold green]finished[/bold green] \\[x]", {"green": "#A3BE8C"}) ==
  "[bold #A3BE8C]finished[/bold #A3BE8C] \\[x]"`.
- Headless on `_water_job` (finished): after `app.theme = "nord"` and two `pilot.pause()`, the
  job's status cell style (`table.get_cell(label, "status").style`) contains `#A3BE8C`, and the
  summary text last shown (`app._rendered_text["summary"]`) contains `#A3BE8C`.
- Both suites `0 failure(s)`.

**If unsure:** if `theme_variables` still holds the old theme inside `_retheme`, schedule
`_retheme` with `self.set_timer(0.05, self._retheme)` instead and say so as a deviation.

### UP5 — The molecule on any background; a group hue of its own

**Why:** the pixel pane paints a fixed dark grey, and white H / light-grey C vanish in text
mode on a light theme (D8); the group's amber reads like a warning (D9).
**Depends on:** UP4.
**Files:** `src/orcamon/core/geometry.py`, `src/orcamon/tui/raster.py`,
`src/orcamon/tui/geometry_text.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`,
`tests/test_orcamon.py`.

**Do:**
1. `View` gains `background: tuple = (30, 30, 30)` after `group` (comment: the pane's
   background, D8).
2. `raster.py`: every use of `BACKGROUND` inside `render` and its helpers uses `view.background`
   (`_apply_fog` gains a `background` parameter); `BACKGROUND` stays as the documented default.
   `GROUP_RGB = (230, 60, 230)` with a D9 comment.
3. `geometry_text.py`: `_is_light(rgb)` = `0.299 r + 0.587 g + 0.114 b > 128`;
   `TEXT_ELEMENT_COLORS_LIGHT = {**ELEMENT_COLORS, "H": "#707070", "C": "#383838"}`,
   `QM_BOND_STYLE_LIGHT = Style(color="#333333")`, `ENV_BOND_STYLE_LIGHT = Style(color="#9a9a9a")`;
   `render` picks the element colours and both bond styles once from `view.background` and uses
   the chosen QM bond style everywhere the code compares with `QM_BOND_STYLE`. `GROUP_STYLE`
   becomes `Style(color="black", bgcolor="#e63ce6", bold=True)`.
4. `RotatableGeometryImage.view()` passes `background=Color.parse(self.app.theme_variables["surface"]).rgb`
   (any exception → `(30, 30, 30)`).
5. Tests: `test_a_light_background_redraws_the_molecule` in `tests/test_monitor.py` and a check in
   `test_statuses_take_the_theme_colours` (UP4's test) for the pane.

**Acceptance:**
- Water `W = [("O",0,0,0), ("H",0.96,0,0), ("H",-0.24,0.9295,0)]`:
  `geometry_text.render(W, 40, 12, View(background=(240, 240, 240)))` has an `H` span whose
  style colour's triplet is `(112, 112, 112)` (`#707070`); with the default `View()` it is
  `(255, 255, 255)` (as today). Compare `span.style.color.triplet` (parse a string style with
  `rich.style.Style.parse` first), not the colour's spelling.
- `raster.render(W, View(show_labels=False, background=(240, 240, 240)), size_px=(200, 160))`
  has pixel `(0, 0) == (240, 240, 240)`; with `View(show_labels=False)` it is `(30, 30, 30)`.
- `test_a_group_is_drawn_tinted` (GS7) still passes with the magenta hue.
- Headless: after `app.theme = "textual-light"` and two pauses, `geometry.view().background ==
  (216, 216, 216)`.
- Both suites `0 failure(s)`.

---

# Phase 3 — Cache and scans

### UP6 — Save the cache early, at exit and on a hang-up

**Why:** a cold start re-parses 1.2 M lines (15 s CPU) and the cache is written only every 60 s
and when `app.run()` returns; closing a herdr pane sends SIGHUP and loses it (D10).
**Depends on:** none.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `MonitorApp.__init__`: `self._first_save_done = False`. In `_scan`, next to the 60 s check:
   when `self.use_cache and not self._first_save_done and self.jobs and all(job.parsed for job in
   self.jobs)`, call `self.save_cache()` and set the flag.
2. `on_mount`: for `signal.SIGHUP` and `signal.SIGTERM`,
   `asyncio.get_running_loop().add_signal_handler(sig, self._hang_up)`, ignoring
   `NotImplementedError`, `RuntimeError` and `ValueError`. `_hang_up()`: when `use_cache`,
   `self.save_cache(lock_timeout=1.0)`; then `self.exit()`.
3. `on_unmount`: first, when `use_cache`, `self.save_cache(lock_timeout=1.0)`; remove the two
   signal handlers (ignoring the same errors); then the existing file removal. Remove the
   `save_cache` call from `run()`'s `finally` (unmount now does it).
4. Add `test_the_tui_saves_its_cache_early` (and to the run list), with `XDG_CACHE_HOME` set to a
   temporary directory for the test and restored after.

**Acceptance (`test_the_tui_saves_its_cache_early`):**
- Headless on `_water_job` (`use_cache` default True): within 5 s of every job being parsed, and
  while the app still runs, `cache.entry_path(job.state.log_path())` exists.
- After appending `"\n"` to `water/job.out`, waiting until the job's `state.offset` equals the
  new size, and leaving `run_test`, the pickled entry's state has that offset.
- A subprocess (`sys.executable`, env with `HERDR_ENV=0` and scratch `XDG_*` directories,
  timeout 60 s) runs a script that starts `MonitorApp` on a water tree with `run_test`, waits
  until it is parsed, sends itself `SIGHUP` (`os.kill(os.getpid(), signal.SIGHUP)`), sleeps 1 s
  with `asyncio.sleep`, leaves `run_test` and prints `exited`: return code 0, stdout contains
  `exited`, and the cache entry exists.
- Both suites `0 failure(s)`.

**If unsure:** if leaving `run_test` after `self.exit()` raises in the subprocess, catch it in the
script and still print `exited`; the check is that the process was not killed by the signal
(return code not `-1`) and the entry exists.

### UP7 — Read the process table once; discover more cheaply

**Why:** every liveness snapshot walks `/proc` three times, and every rediscovery rebuilds the
same suffix strings 41,000 times and re-reads every `.inp` (D11).
**Depends on:** none.
**Files:** `src/orcamon/core/liveness.py`, `src/orcamon/core/discovery.py`, `tests/test_monitor.py`.

**Do:**
1. `SlurmProbe._processes()` and `ProcessProbe.snapshot()`: `entries = _orca_entries()` once,
   then `cwds_from(entries)`, `stems_from(entries)`, `programs_from(entries)`.
2. `discovery.py`: `_PROGRAM_LOG_SUFFIXES = tuple("." + p for p in PROGRAM_LOGS)` at module level;
   `_is_candidate_log` uses `name in PROGRAM_LOGS or name.endswith(_PROGRAM_LOG_SUFFIXES)` in
   place of the `any(...)`; its result is unchanged for every name.
3. `looks_like_orca_input(path)`: stat first (an `OSError` → `True`, as an unreadable file is
   today); remember the answer in `_INPUT_PROBE_CACHE[(str(path), st.st_ino, st.st_size,
   st.st_mtime_ns)]`, cleared when it grows past `_INPUT_PROBE_CACHE_LIMIT = 10000` (the
   `_LOG_PROBE_CACHE` pattern).
4. Add `test_scans_read_less` to `tests/test_monitor.py` (and the run list).

**Acceptance (`test_scans_read_less`):**
- With `liveness._orca_entries` replaced by a stub that counts its calls and returns `[]` (and
  restored after): one `ProcessProbe().snapshot()` makes 1 call; one `SlurmProbe()._processes()`
  makes 1 call.
- `looks_like_orca_input` on a temporary `job.inp` holding `"! B97-3c\n* xyz 0 1\n*\n"` (20
  bytes) is True; after rewriting it in place with `"x" * 19 + "\n"` and restoring its
  `st_mtime_ns` with `os.utime(path, ns=(atime_ns, mtime_ns))` it is still True (remembered);
  after writing `"hello\n"` it is False.
- `_is_candidate_log(name, set())` gives the same answer as before for `crest.out`, `xtbopt.log`,
  `run.xtbopt.log`, `slurm-12.out`, `job.property.txt`, `notes.md` (True, False, False, True,
  False, False).
- Both suites `0 failure(s)`.

---

# Phase 4 — Documentation

### UP8 — README: themes and the cache

**Why:** the person and the next agent need to know `T`, where the choice is kept, and when the
cache is written.
**Depends on:** UP7.
**Files:** `README.md`, `tests/test_orcamon.py`.

**Do:**
1. README TUI section: `T` opens the theme picker (preview, Enter keeps, Escape restores), the
   choice is kept in `~/.config/orcamon/settings.json` (`$XDG_CONFIG_HOME`), and everything —
   statuses, chart, the pixel background and the molecule's greys on light themes — follows it.
2. README `## State cache`: the TUI writes the cache after its first full scan, every 60 s, at
   exit and when its terminal goes away (SIGHUP/SIGTERM).
3. Add `test_the_docs_name_the_polish` (and to the run list): README contains `settings.json`,
   `Shift+arrows` (any case) and `SIGHUP`.

**Acceptance:**
- The test passes; both suites `0 failure(s)`.

---

## Out of scope

1. Per-pane hints for what the arrows do (the `?` panel says it).
2. Remapping the job list's fold keys (they stay Enter and Space; only their panel text changes).
3. A theme for `orcamon snapshot` PNGs (the CLI keeps the dark background).
4. Caching discovery's directory walk beyond the two savings of UP7.
5. Profiling and changing the pixel panes' frame cost in herdr/kitty.

## Progress template

```markdown
# UI polish (UP1–UP8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_UI_POLISH.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UP1 keys without Ctrl or Alt | TODO | | | |
| UP2 regrouped ? panel, README keys | TODO | | | |
| UP3 theme picker | TODO | | | |
| UP4 theme colours for statuses and chart | TODO | | | |
| UP5 renderers on any background, group hue | TODO | | | |
| UP6 cache saved early, at exit, on hang-up | TODO | | | |
| UP7 cheaper scans | TODO | | | |
| UP8 README themes and cache | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (481 pass) | 0 failure(s) (637 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
