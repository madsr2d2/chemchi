# Act-on-group fixes (AF1–AF5) — Progress

Plan: `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_FIXES.md`. Branch `master` from `master` (`d682b75`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AF1 xtb wbo namespace | DONE | 85a50a6 | 1 | reviewer PASS r1; monitor 475 pass / orcamon 633 pass, 0 failures; accepted deviation: fixture `test_bond_orders_map_and_classify` sets `xtb.state.namespace = "xtb_slurm"` (no assertion changed) |
| AF2 small-ring cuts | TODO | | | |
| AF3 timing bound | TODO | | | |
| AF4 TUI move polish | TODO | | | |
| AF5 --by with --until-clear | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (472 pass) | 0 failure(s) (633 pass) |
| AF1 | 0 failure(s) (475 pass) | 0 failure(s) (633 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T07:19Z AF1 DONE at 85a50a6 (round 1, reviewer PASS): xtb bond orders read `<namespace>.wbo` from `XtbState.namespace`, plain `wbo` when none; monitor 475 pass, orcamon 633 pass.

## Backlog
