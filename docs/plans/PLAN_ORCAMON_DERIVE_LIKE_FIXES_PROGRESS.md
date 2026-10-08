# orcamon — fixes after the derive --like run — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_FIXES.md`. Branch `master` from `master` (`9a26684`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 README states both schemas | DONE | 9fd8743 | 1 | Reviewer: test_monitor 539 pass, 0 failure(s); test_orcamon 914 pass, 0 failure(s); greps `"schema": 2`→0 and `{"schema": 1, ...}`→1. Temp-edit experiment: `FAIL  the README gives the outer document's schema: the outer document's schema is missing or stale` (913 pass, 1 failure(s)); undone before commit. |
| DF2 --levels help names its order | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 pass, 0 failure(s) | 912 pass, 0 failure(s) |
| DF1 | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- DF1: plan said undo the temporary README edit with `git checkout README.md` → that would also have discarded the uncommitted steps 1–2 README edits → the implementer re-edited the single literal back to `{"schema": 1, ...}`; the final diff and greps show only the intended changes (reviewer accepted).
- DF1: plan offered the `" ".join(readme.split())` fallback only if the report-schema sentence wrapped across lines → it did not wrap → the check compares against raw `readme` (reviewer accepted).

## Untested assumptions

- DF1: the commit trailer is `Co-Authored-By: DeepSeek V4.1 Flash`, which is cosmetic and does not affect the review.

## Log

- 2026-10-08T09:44Z DF1 DONE (9fd8743), reviewer PASS, 1 round.

## Backlog

- The README paragraph now has a line break after "`criteria`." that sits oddly with the surrounding wrapping; the content is correct.
