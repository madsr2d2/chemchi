# orcamon — draw multilayer connection atoms at the low level — Progress

Plan: `docs/plans/PLAN_ORCAMON_LOW_LEVEL_CONNECTIONS.md`. Branch `master` from `master` (`fcb0c5e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| LL1 a connection atom is drawn at the low level | DONE | b6982f1 | 1 | reviewer PASS r1; 316/416 pass, 0 failure(s); accepted deviation: test comment says "boundary sphere" not "boundary ball" (acceptance grep forbids the latter) |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |
| after LL1 | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- LL1 test comment: the plan supplied `# boundary ball of 61 rows` in the new test body, but the plan's acceptance grep `boundary ball` forbids that literal. → reviewer confirmed the phrase is comment-only and no assertion/tolerance changed → the comment reads `# boundary sphere of 61 rows`; all three checks and expected values are exactly as the plan wrote them, and the acceptance grep is clean.

## Log

- 2026-10-03T22:30:16Z LL1 DONE: commit b6982f1 (refactor: draw connection atoms at the low level); reviewer PASS round 1; tests/test_monitor.py 316 pass 0 failure(s), tests/test_orcamon.py 416 pass 0 failure(s); connection carbon measured 13 rows in CPK and wireframe after the CPK boundary ball was removed.

## Backlog

- The plan's test comment says an environment stick is "6.3 px" and its cross-section "2 * 6.3 = 13 rows"; the old comment said 6 px. Rounding difference in a comment only.
