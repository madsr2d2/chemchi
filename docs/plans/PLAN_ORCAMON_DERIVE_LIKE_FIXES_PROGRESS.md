# orcamon — fixes after the derive --like run — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE_FIXES.md`. Branch `master` from `master` (`9a26684`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DF1 README states both schemas | DONE | 9fd8743 | 1 | Reviewer: test_monitor 539 pass, 0 failure(s); test_orcamon 914 pass, 0 failure(s); greps `"schema": 2`→0 and `{"schema": 1, ...}`→1. Temp-edit experiment: `FAIL  the README gives the outer document's schema: the outer document's schema is missing or stale` (913 pass, 1 failure(s)); undone before commit. |
| DF2 --levels help names its order | DONE | 7b677e4 | 1 | Reviewer: test_monitor 539 pass, 0 failure(s); test_orcamon 914 pass, 0 failure(s); README `ls` block matches `COLUMNS=90 ls --help` verbatim (diff empty), `--sort does not apply` grep→1. |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 pass, 0 failure(s) | 912 pass, 0 failure(s) |
| DF1 | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |
| DF2 | 539 pass, 0 failure(s) | 914 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- DF1: plan said undo the temporary README edit with `git checkout README.md` → that would also have discarded the uncommitted steps 1–2 README edits → the implementer re-edited the single literal back to `{"schema": 1, ...}`; the final diff and greps show only the intended changes (reviewer accepted).
- DF1: plan offered the `" ".join(readme.split())` fallback only if the report-schema sentence wrapped across lines → it did not wrap → the check compares against raw `readme` (reviewer accepted).

## Untested assumptions

- DF1: the commit trailer is `Co-Authored-By: DeepSeek V4.1 Flash`, which is cosmetic and does not affect the review.
- DF2: The README's wrapped line breaks at COLUMNS=90 are checked only by the diff against the live help. They would differ on a terminal that ignores `COLUMNS`, but that is how the plan defines the check.

## Log

- 2026-10-08T09:44Z DF1 DONE (9fd8743), reviewer PASS, 1 round.
- 2026-10-08T09:50Z DF2 DONE (7b677e4), reviewer PASS, 1 round.

## Backlog

- The README paragraph now has a line break after "`criteria`." that sits oddly with the surrounding wrapping; the content is correct.
- The plan's verification table still says 912 passes for `tests/test_orcamon.py`, while the DF2 acceptance says 914.
