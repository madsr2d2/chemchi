# Defaults (DF1–DF3) — Progress

Plan: `docs/plans/PLAN_ORCAMON_DEFAULTS.md`. Branch `master` from `master` (`eebbd40`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 labels off by default | DONE | 1fab08b | 1 | reviewer PASS; test_monitor 490 pass 0 fail; test_orcamon 729 pass 0 fail; no deviations |
| DF2 tokyo-night first open | DONE | 30abc00 | 1 | reviewer PASS; test_monitor 490 pass 0 fail; test_orcamon 729 pass 0 fail; no deviations |
| DF3 README | DONE | f907f28 | 1 | reviewer PASS; test_monitor 490 pass 0 fail; test_orcamon 729 pass 0 fail; no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (724 pass) |
| DF1 | 0 failure(s) (490 pass) | 0 failure(s) (729 pass) |
| DF2 | 0 failure(s) (490 pass) | 0 failure(s) (729 pass) |
| DF3 | 0 failure(s) (490 pass) | 0 failure(s) (729 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

2026-10-05T12:38Z — DF1 DONE: commit 1fab08b; reviewer round 1 PASS (test_monitor 490 pass/0 fail, test_orcamon 729 pass/0 fail); no deviations.
2026-10-05T12:44Z — DF2 DONE: commit 30abc00; reviewer round 1 PASS (test_monitor 490 pass/0 fail, test_orcamon 729 pass/0 fail); no deviations.
2026-10-05T12:49Z — DF3 DONE: commit f907f28; reviewer round 1 PASS (test_monitor 490 pass/0 fail, test_orcamon 729 pass/0 fail); no deviations. Plan complete.

## Backlog

- The `_apply_display_defaults` docstring still names only v/f/x, not `l` (reviewer round 1, not fixed: plan forbids a third source line in DF1).
- The comment above the saved-theme block still says an unknown name "is ignored" and does not mention the tokyo-night fallback (reviewer DF2 round 1; optional later cleanup).
- README geometry bullet "text pane ... atoms as element symbols": with labels off by default the text pane may show atoms as dots, so that sentence could say labels are needed for the symbols (reviewer DF3 round 1; not confirmed against the code).
- README.md:203 is about 81 columns (trivial; reviewer DF3 round 1).
