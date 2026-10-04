# Group selection (GS1–GS10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_GROUP_SELECT.md`. Branch `master` from `master` (`db8df5e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 covalent bond rule | DONE | 86b06de | 1 | monitor 370/0, orcamon 471/0; explicit `sorted()` in `bonds()`; plan's 354/468 counts stale at this base |
| GS2 ranges and graph walks | TODO | | | |
| GS3 rings, cuts, formula | TODO | | | |
| GS4 named selections | TODO | | | |
| GS5 orcamon select | TODO | | | |
| GS6 focus --group, view rows | TODO | | | |
| GS7 draw a group | TODO | | | |
| GS8 build a group in the TUI | TODO | | | |
| GS9 share the group | TODO | | | |
| GS10 README and skill | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline (plan's 422459f) | 0 failure(s) (354 pass) | 0 failure(s) (468 pass) |
| baseline (this run, db8df5e) | 0 failure(s) (364 pass) | 0 failure(s) (471 pass) |
| GS1 | 0 failure(s) (370 pass) | 0 failure(s) (471 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-04T18:23Z GS1 DONE (86b06de), review PASS round 1: monitor 370 pass, orcamon 471 pass, 0 failures. No deviations accepted.

## Backlog

- Older plan files (`PLAN_ORCAMON_TUI_UX.md`, `PLAN_ORCAMON_DIRECT_EDIT.md`, `PLAN_ORCAMON_ACT_GEOMETRY.md`) still carry "never change `BOND_CUTOFF`" lines; historical and harmless. (GS1 reviewer)
