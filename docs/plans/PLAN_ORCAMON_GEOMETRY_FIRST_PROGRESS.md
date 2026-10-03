# orcamon — geometry first — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_FIRST.md`. Branch `master` from `master` (`0a92b94`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| LY1 remove tail and trash | DONE | f5d733e | 1 | Reviewer PASS round 1; suites 310/407 pass, 0 failures |
| LY2 geometry names its job | DONE | ba884d3 | 1 | Reviewer PASS round 1 (accepted deviation); suites 310/408 pass, 0 failures |
| LY3 chart marker on its point | DONE | 263ddea | 1 | Reviewer PASS round 1; suites 310/409 pass, 0 failures |
| LY4 name and short status | DONE | 034af36 | 1 | Reviewer PASS round 1; suites 311/411 pass, 0 failures |
| LY5 side column, S and C | DONE | 2bee0ba | 1 | Reviewer PASS round 1; suites 311/414 pass, 0 failures |
| LY6 keywords for a draft | DONE | 4648162 | 1 | Reviewer PASS round 1 (accepted deviation); suites 316/416 pass, 0 failures |
| LY7 README and skill | DONE | 55a8030 | 1 | Reviewer PASS round 1; suites 316/416 pass, 0 failures |
| LY8 the person tries it | DONE | 568ccdf | 1 | Reviewer PASS round 1; gate answers recorded (1-3 default, 4 filed to Backlog); no code changed |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 314 pass, 0 failure(s) | 419 pass, 0 failure(s) |
| after LY7/LY8 (final) | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |

## Gates

### LY8 — the person tries it `[HUMAN-GATE]`

Asked 2026-10-03, after the person had used the TUI on their own tree (the side column, `S`, `C`, `m`, the chart's marker while scrubbing, a draft written with new keywords). The person's answer, verbatim:

> All is fine, but the connection atoms beteween teh qm1 and qm2 regions in multilayer calculations should just be rendered at the lovel level - so in wireframe. No need for the extra weird special conection atom.

Recorded per question:

1. Is the side column's width right (36), and the chart's height (10)? — Yes (default).
2. Do the short statuses read at a glance? — Yes (default).
3. Is the geometry pane's redraw still quick enough at its new size over your connection? — Yes (default).
4. Anything else? — Non-default: the connection atoms between the QM1 and QM2 regions in multilayer calculations should be rendered at the low level (wireframe); no special connection-atom rendering. Filed to the Backlog for a follow-up plan; nothing built in LY8.

## Deviations (plan said → evidence → what was done)

- LY2: plan's named changes for `test_the_summary_rows` did not name the status-style index → with the label row gone `Text.from_markup(markup[1])` reads the `run` row and the "status styled" check fails (`styles == [[], []]`) → implementer changed it to `markup[0]`; reviewer accepted (mechanical consequence, assertion unchanged).
- LY6: D7's "escape keeps the preview" did not hold as written → `ValuePrompt.key_escape` dismissed without `event.stop()`, so escape bubbled to the geometry's `back_out` and discarded the draft (instrumented run: `ACTION_BACK_OUT called`, `draft: None`) → implementer added `event.stop()` to `ValuePrompt.key_escape`; reviewer accepted (needed for D7, same stop `KeysPanel.key_escape` already does).

## Log

- 2026-10-03T21:29Z — LY1 DONE (f5d733e), reviewer PASS round 1; test_monitor 310 pass / 0 failure(s), test_orcamon 407 pass / 0 failure(s).
- 2026-10-03T21:33Z — LY2 DONE (ba884d3), reviewer PASS round 1 (accepted deviation); test_monitor 310 pass / 0 failure(s), test_orcamon 408 pass / 0 failure(s).
- 2026-10-03T21:37Z — LY3 DONE (263ddea), reviewer PASS round 1; test_monitor 310 pass / 0 failure(s), test_orcamon 409 pass / 0 failure(s).
- 2026-10-03T21:44Z — LY4 DONE (034af36), reviewer PASS round 1; test_monitor 311 pass / 0 failure(s), test_orcamon 411 pass / 0 failure(s).
- 2026-10-03T21:50Z — LY5 DONE (2bee0ba), reviewer PASS round 1; test_monitor 311 pass / 0 failure(s), test_orcamon 414 pass / 0 failure(s).
- 2026-10-03T21:58Z — LY6 DONE (4648162), reviewer PASS round 1 (accepted deviation); test_monitor 316 pass / 0 failure(s), test_orcamon 416 pass / 0 failure(s).
- 2026-10-03T22:05Z — LY7 DONE (55a8030), reviewer PASS round 1; test_monitor 316 pass / 0 failure(s), test_orcamon 416 pass / 0 failure(s).
- 2026-10-03T22:18Z — LY8 DONE (568ccdf), reviewer PASS round 1; human gate answered (1-3 default yes, 4 non-default filed to Backlog); no code changed; suites 316/416 pass, 0 failures.

## Backlog

- `src/orcamon.egg-info/PKG-INFO` (build artifact) still says "output tail"; outside the acceptance grep scope.
- LY2: the `markup[0]` check in `test_the_summary_rows` could assert the row's plain text starts with `status` so it cannot silently drift to another row again.
- LY4: a folder cell with a count of ten million or more could overflow the 7-cell status column (needs an absurd number of jobs).
- LY6: `AtomPrompt.key_escape` (`src/orcamon/tui/app.py` ~line 508) lacks `event.stop()`; `s` then escape would discard a live draft preview by the same bubbling mechanism the LY6 deviation fixed. Reviewer confirmed the code shape, not reproduced at runtime.
- LY6: `_asks_for` is fed the raw `keywords` with any `#` comment still in it, so `"! XTB Opt # NEB"` would count `NEB` and suppress the warning (`keyword_line` cuts comments, the typed path does not). Rare edge case.
- LY6: `keywords="!"` (or `"! "`) passes the empty check after `strip()` and writes a bare `!` line.
- LY7: the stale "output tail" comment at `src/orcamon/tui/app.py:2641` remains (outside LY7's file list).
- LY7: the plan's "Expected now" verification-table counts (314 and 419) no longer match the suite after the earlier tasks; the per-task acceptance counts do.
- LY8 gate: in multilayer calculations, the connection atoms between the QM1 and QM2 regions should render at the low level (wireframe); no special connection-atom rendering. Person's answer to question 4 (non-default); a follow-up plan builds it — nothing was built in LY8.
