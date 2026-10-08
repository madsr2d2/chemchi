# The chart's arrows follow what is plotted (CA1) — Progress

Plan: `docs/plans/PLAN_ORCAMON_CHART_ARROWS.md`. Branch `master` from `master` (`bdc5b7b`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CA1 arrows pick the dot by plotted x | DONE | e46d135 | 1 | reviewer PASS (PASS, 1 round); monitor 539 pass / orcamon 922 pass, both last line `0 failure(s)`; no smoke checks |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (915 pass) |
| CA1 | 0 failure(s) (539 pass) | 0 failure(s) (922 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

- CA1: `_step_visually` calls `order.index(self.selected_index)`. If `selected_index` were stale after the series shrank, this would raise `ValueError`. No test covers that, and `show_job` appears to reset the selection on a signature change.
- CA1: Ties in x fall back to series index. This is untested, since the new test uses distinct x values.

## Log

- 2026-10-08T12:48:17Z CA1 DONE (e46d135), reviewer PASS round 1; monitor 539 pass, orcamon 922 pass, both `0 failure(s)`.

## Backlog
