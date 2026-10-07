# geometry sources — Progress

Plan: `docs/plans/PLAN_ORCAMON_GEOMETRY_SOURCES.md`. Branch `master` from `master` (`58c64d9`). Run started 2026-10-07.

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 parser reads ORCA-DOCKER's saved-to lines | TODO | | | |
| GS2 docker pair drawn and counted | TODO | | | |
| GS3 Job knows a subsystem geometry, geometry_shown uses the whole | TODO | | | |
| GS4 geom/snapshot/TUI draw the whole system | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 872 |
| GS1 | 530 | 872 |
| GS2 | 530 | 875 |
| GS3 | 535 | 875 |
| GS4 | 535 | 880 |

## Gates

## Deviations (plan said → evidence → what was done)

- Plan Acceptance counts for `test_orcamon.py` are one low on this checkout:
  the plan was verified at `58c64d9` with `871` `pass` lines, but
  `PLAN_ORCAMON_CREST_ORCA_SPIN` CS1 (`9b61629`, after the plan was written)
  added one `check(...)` to `test_check_reads_a_crest_toml`, so the baseline
  is `872`. → same plan tasks, expected `test_orcamon.py` counts shifted by
  exactly +1 (`872 / 875 / 875 / 880`); `test_monitor.py` is untouched. User
  approved the shift before the run started.

## Untested assumptions

## Log

## Backlog
