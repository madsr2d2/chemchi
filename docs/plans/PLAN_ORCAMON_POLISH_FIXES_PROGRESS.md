# Polish fixes and the QM layer (PF1–PF8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_POLISH_FIXES.md`. Branch `master` from `master` (`24b6dff`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PF1 +/- zoom unless a preview is live | DONE | 5310e7d | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 662 pass / 0 failure; new check's extra `minus` accepted |
| PF2 one pop-up template | DONE | 08f9e60 | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 672 pass / 0 failure; KeysPanel CSS selector adaptation accepted |
| PF3 readable themes | DONE | b1b1a9a | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 695 pass / 0 failure |
| PF4 G toggles the QM layer | DONE | af098e4 | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 702 pass / 0 failure; None-check-before-frozenset accepted as faithful to D7 |
| PF5 w writes the layer change | DONE | 7678f2b | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 706 pass / 0 failure; stale plan text (same refusal string in a 2nd test) accepted as adaptation |
| PF6 pending QM change in view | DONE | 51a4270 | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 710 pass / 0 failure |
| PF7 two cleanups | DONE | 9bcdd8d | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 711 pass / 0 failure; test pins the raw drawn dot colour, not a `readable` one (accepted) |
| PF8 README | DONE | c15ff3d | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 712 pass / 0 failure; extra shared-pop-ups sentence verified accurate and in scope |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (661 pass) |
| PF1 | 0 failure(s) (490 pass) | 0 failure(s) (662 pass) |
| PF2 | 0 failure(s) (490 pass) | 0 failure(s) (672 pass) |
| PF3 | 0 failure(s) (490 pass) | 0 failure(s) (695 pass) |
| PF4 | 0 failure(s) (490 pass) | 0 failure(s) (702 pass) |
| PF5 | 0 failure(s) (490 pass) | 0 failure(s) (706 pass) |
| PF6 | 0 failure(s) (490 pass) | 0 failure(s) (710 pass) |
| PF7 | 0 failure(s) (490 pass) | 0 failure(s) (711 pass) |
| PF8 | 0 failure(s) (490 pass) | 0 failure(s) (712 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- PF5: plan said `test_the_tui_writes_a_draft_job` holds the only expected value this task changes → the same old refusal string `nothing to write: e, +/- or t makes a draft first` is also asserted in `test_the_tui_previews_a_group_move` (line ~4410), so it had to change too → updated the same named value in both tests; reviewer accepted as a stale-count in the plan, not a stop condition.
- PF7: plan item 2 said the chart's dot colour is `Color.parse(theme_variables["error"]).rgb` "passed through `readable`" → the code (`tui/app.py:323`) passes the raw `.rgb` and PF7's Files exclude `tui/app.py` → the new check pins the colour the chart actually draws (nord `(190, 97, 106)`) rather than a `readable` colour; reviewer accepted, PF3 D4 (which covers `theme_palette` only) is met.

## Log

- 2026-10-05 10:00 UTC — PF1 DONE on reviewer PASS (5310e7d). test_monitor 490 pass / 0 failure(s); test_orcamon 662 pass / 0 failure(s).
- 2026-10-05 10:14 UTC — PF2 DONE on reviewer PASS (08f9e60). test_monitor 490 pass / 0 failure(s); test_orcamon 672 pass / 0 failure(s).
- 2026-10-05 10:20 UTC — PF3 DONE on reviewer PASS (b1b1a9a). test_monitor 490 pass / 0 failure(s); test_orcamon 695 pass / 0 failure(s).
- 2026-10-05 10:29 UTC — PF4 DONE on reviewer PASS (af098e4). test_monitor 490 pass / 0 failure(s); test_orcamon 702 pass / 0 failure(s).
- 2026-10-05 10:37 UTC — PF5 DONE on reviewer PASS (7678f2b). test_monitor 490 pass / 0 failure(s); test_orcamon 706 pass / 0 failure(s).
- 2026-10-05 10:45 UTC — PF6 DONE on reviewer PASS (51a4270). test_monitor 490 pass / 0 failure(s); test_orcamon 710 pass / 0 failure(s).
- 2026-10-05 10:56 UTC — PF7 DONE on reviewer PASS (9bcdd8d). test_monitor 490 pass / 0 failure(s); test_orcamon 711 pass / 0 failure(s).
- 2026-10-05 11:04 UTC — PF8 DONE on reviewer PASS (c15ff3d). test_monitor 490 pass / 0 failure(s); test_orcamon 712 pass / 0 failure(s).

## Backlog

- PF2 test: the new test's nested helper `popup` shares its name with the module-level `popup` in `app.py`; harmless (local to the test). (reviewer, PF2)
- PF3: several themes land only just above 3.0 contrast (atom-one-light yellow 3.003, solarized-light cyan 3.003); raising `minimum` would need a plan change. (reviewer, PF3)
- PF3: `readable()` steps 0.05 HSL-lightness at most 20 times and returns the colour anyway if it still misses `minimum`; all 19 themes reach it today. (reviewer, PF3)
- PF4: the test checks the title and `_layer_qm` but never inspects the rendered text pane or pixel `_push` output; the draw path is covered only by reading the code. (reviewer, PF4)
- PF4: `TextGeometry.show_job` still caches `_qm` from the job's own split; harmless because `render` uses `_layer_qm`. (reviewer, PF4)
- PF5: the plan's § Facts line ~143 still quotes the old refusal string `nothing to write: e, +/- or t makes a draft first`; the plan is immutable, so left as is. (reviewer, PF5)
- PF6: the plan's verification table still says 661 passes for test_orcamon; the current figure is 710. (reviewer, PF6)
- PF7: the chart's selected dot (`tui/app.py:323`) bypasses `readable()`; on nord its raw error `#BE616A` has ~2.45:1 contrast with the surface while the palette red is `#DA7A82`. Consider applying `readable` there in a later task that lists `tui/app.py`, and update the PF7 pin when it lands. (reviewer, PF7)
- PF8: `test_the_docs_name_g` only checks substrings (`` `G` ``, `as derive`, `ANSI`), so it would pass even if those words appeared in the wrong place; this is what the task asked for. (reviewer, PF8)
