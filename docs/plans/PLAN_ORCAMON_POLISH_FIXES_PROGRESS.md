# Polish fixes and the QM layer (PF1–PF8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_POLISH_FIXES.md`. Branch `master` from `master` (`24b6dff`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PF1 +/- zoom unless a preview is live | DONE | 5310e7d | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 662 pass / 0 failure; new check's extra `minus` accepted |
| PF2 one pop-up template | DONE | 08f9e60 | 1 | reviewer PASS; test_monitor 490 pass / 0 failure, test_orcamon 672 pass / 0 failure; KeysPanel CSS selector adaptation accepted |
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
| PF1 | 0 failure(s) (490 pass) | 0 failure(s) (662 pass) |
| PF2 | 0 failure(s) (490 pass) | 0 failure(s) (672 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05 10:00 UTC — PF1 DONE on reviewer PASS (5310e7d). test_monitor 490 pass / 0 failure(s); test_orcamon 662 pass / 0 failure(s).
- 2026-10-05 10:14 UTC — PF2 DONE on reviewer PASS (08f9e60). test_monitor 490 pass / 0 failure(s); test_orcamon 672 pass / 0 failure(s).

## Backlog

- PF2 test: the new test's nested helper `popup` shares its name with the module-level `popup` in `app.py`; harmless (local to the test). (reviewer, PF2)
