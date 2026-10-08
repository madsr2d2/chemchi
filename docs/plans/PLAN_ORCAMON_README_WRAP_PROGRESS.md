# orcamon — README JSON-contract rewrap — Progress

Plan: `docs/plans/PLAN_ORCAMON_README_WRAP.md`. Branch `master` from `master` (`a39b9d6`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RW1 README rewrap and wrapping-insensitive test | DONE | 04fd7b2 | 1 | Reviewer: test_monitor 539 pass, 0 failure(s); test_orcamon 914 pass, 0 failure(s); paragraph lines 68,70,71,74,58,57,71,71,70 (none >75). Temp-edit experiment: `FAIL  the README gives the report's own schema: the report's schema is missing or stale` (913 pass, 1 failure(s)); reverted by the same edit. |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |
| RW1 | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- RW1: plan said the width awk prints `too long <n>`/`too short <n>` per offending line → `$0==s` requires the whole line to equal `` `ls --json` gives ``, which never holds, so the awk is vacuous and printed nothing at base too; the prefix-match variant `index($0,s)==1` printed `too short 37` at base and nothing after the rewrap → the implementer ran the corrected variant as extra verification; the README text is exactly the plan's and measures 57–74 columns (reviewer accepted).

## Untested assumptions

- RW1: the `currently 5` experiment's FAIL line is the implementer's report; the reviewer did not reproduce it.

## Log

- 2026-10-08T10:05Z RW1 DONE (04fd7b2), reviewer PASS, 1 round.

## Backlog

- The plan's width awk uses `$0==s` and so can never fail. A prefix match (`index($0,s)==1`) would make it a real check.
