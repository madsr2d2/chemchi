# Defaults (DF1–DF3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_DEFAULTS.md`. Branch `master` from `master` (`eebbd40`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 labels off by default | DONE | 1fab08b | 1 | reviewer PASS; test_monitor 490 pass 0 fail; test_orcamon 729 pass 0 fail; no deviations |
| DF2 tokyo-night first open | TODO | | | |
| DF3 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (724 pass) |
| DF1 | 0 failure(s) (490 pass) | 0 failure(s) (729 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

2026-10-05T12:38Z — DF1 DONE: commit 1fab08b; reviewer round 1 PASS (test_monitor 490 pass/0 fail, test_orcamon 729 pass/0 fail); no deviations.

## Backlog

- The `_apply_display_defaults` docstring still names only v/f/x, not `l` (reviewer round 1, not fixed: plan forbids a third source line in DF1).
