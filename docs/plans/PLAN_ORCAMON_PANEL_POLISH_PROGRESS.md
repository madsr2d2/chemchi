# Panel polish (PP1–PP2) — Progress

Plan: `docs/plans/PLAN_ORCAMON_PANEL_POLISH.md`. Branch `master` from `master` (`5bbd02a`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PP1 drop regions, always show resources | BLOCKED | none | | Plan stop condition: the D2 resources row also changes the un-named `tests/test_monitor.py::test_an_xtb_and_a_crest_report`; first attempt's uncommitted changes discarded, baseline re-verified (539/914). Awaiting user decision. |
| PP2 jobs panel scrollbars | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (914 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

- 2026-10-08T10:26Z PP1 BLOCKED (no commit). Plan stop condition: hoisting the resources row out of the not-run guard (D2) also requires changing the expected value in the un-named `tests/test_monitor.py::test_an_xtb_and_a_crest_report` (a finished xtb job gains `threads  4` between `system` and `result`; a finished CREST job gains `threads  8` between `system` and `path`). The first attempt's uncommitted changes were discarded and the baseline re-verified (monitor 539/0, orcamon 914/0). Stopped for a user decision on expanding PP1's named test list.

## Backlog
