# Fixes from the agent-workflow run review (FX1–FX3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_WORKFLOW_FIXES.md`. Branch `master` from `master` (`53d6a0c`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| FX1 clean skips a sibling's files | DONE | 165661b | 1 | Reviewer PASS; test_monitor 427 pass/0 fail, test_orcamon 581 pass/0 fail; no deviations |
| FX2 remote root refuses derive, clean, files | DONE | 9050d0c | 1 | Reviewer PASS; test_monitor 427 pass/0 fail, test_orcamon 584 pass/0 fail; no deviations |
| FX3 replace refuses a partial geometry | DONE | 4594b1c | 1 | Reviewer PASS; test_monitor 429 pass/0 fail, test_orcamon 584 pass/0 fail; no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (427 pass) | 0 failure(s) (578 pass) |
| FX1 | 0 failure(s) (427 pass) | 0 failure(s) (581 pass) |
| FX2 | 0 failure(s) (427 pass) | 0 failure(s) (584 pass) |
| FX3 | 0 failure(s) (429 pass) | 0 failure(s) (584 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-04T22:03Z FX1 DONE at 165661b (round 1): reviewer PASS; test_monitor 427 pass/0 failure, test_orcamon 581 pass/0 failure; no deviations.
- 2026-10-04T22:09Z FX2 DONE at 9050d0c (round 1): reviewer PASS; test_monitor 427 pass/0 failure, test_orcamon 584 pass/0 failure; no deviations.
- 2026-10-04T22:17Z FX3 DONE at 4594b1c (round 1): reviewer PASS; test_monitor 429 pass/0 failure, test_orcamon 584 pass/0 failure; no deviations.

## Backlog

- FX1: `scratch_files` now calls `stems_in`, which reads every `.inp` in the directory (via `looks_like_orca_input`) on each call; fine at the current scale (reviewer).
- FX3: the plan's Execution table still lists a pre-FX1/FX2 test_orcamon count of 578; update it when the plan is closed (reviewer). PLAN is immutable during the run, so left unedited.
