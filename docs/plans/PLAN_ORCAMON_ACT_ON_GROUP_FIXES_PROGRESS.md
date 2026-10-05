# Act-on-group fixes (AF1–AF5) — Progress

Plan: `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_FIXES.md`. Branch `master` from `master` (`d682b75`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AF1 xtb wbo namespace | DONE | 85a50a6 | 1 | reviewer PASS r1; monitor 475 pass / orcamon 633 pass, 0 failures; accepted deviation: fixture `test_bond_orders_map_and_classify` sets `xtb.state.namespace = "xtb_slurm"` (no assertion changed) |
| AF2 small-ring cuts | DONE | bf13a39 | 1 | reviewer PASS r1; monitor 481 pass / orcamon 633 pass, 0 failures; accepted deviations: module docstring has no reason list so a `ring` sentence was added, `small_ring` signature wrapped for line length |
| AF3 timing bound | DONE | bf7f525 | 1 | reviewer PASS r1; monitor 481 pass / orcamon 633 pass, 0 failures; diff is only the condition, label and comment |
| AF4 TUI move polish | DONE | 4fc9c30 | 1 | reviewer PASS r1; monitor 481 pass / orcamon 636 pass (+3 new checks), 0 failures; no deviations |
| AF5 --by with --until-clear | DONE | 2c7a51d | 1 | reviewer PASS r1; monitor 481 pass / orcamon 637 pass (+1 new check), 0 failures; no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (472 pass) | 0 failure(s) (633 pass) |
| AF1 | 0 failure(s) (475 pass) | 0 failure(s) (633 pass) |
| AF2 | 0 failure(s) (481 pass) | 0 failure(s) (633 pass) |
| AF3 | 0 failure(s) (481 pass) | 0 failure(s) (633 pass) |
| AF4 | 0 failure(s) (481 pass) | 0 failure(s) (636 pass) |
| AF5 | 0 failure(s) (481 pass) | 0 failure(s) (637 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T07:19Z AF1 DONE at 85a50a6 (round 1, reviewer PASS): xtb bond orders read `<namespace>.wbo` from `XtbState.namespace`, plain `wbo` when none; monitor 475 pass, orcamon 633 pass.
- 2026-10-05T07:29Z AF2 DONE at bf13a39 (round 1, reviewer PASS): `ring` reason now means a bond on a ring of at most `SMALL_RING = 8` atoms, `clean_cuts` adds that smallest ring, not the whole ring system; monitor 481 pass, orcamon 633 pass.
- 2026-10-05T07:34Z AF3 DONE at bf7f525 (round 1, reviewer PASS): renderer timing bound 250 ms -> 500 ms with comment; monitor 481 pass, orcamon 633 pass.
- 2026-10-05T07:42Z AF4 DONE at 4fc9c30 (round 1, reviewer PASS): `_nudge` steps a move preview over 0 Å, `w` hint names `t`, `show_draft` carries the moved group; monitor 481 pass, orcamon 636 pass.
- 2026-10-05T07:47Z AF5 DONE at 2c7a51d (round 1, reviewer PASS): both `--by` and `--until-clear` now says they cannot be combined; monitor 481 pass, orcamon 637 pass. All tasks DONE.

## Backlog

- AF2 review: `ring_bonds` and `ring_system` are now only used by the `ring_system` selection step; `ring_bonds` still used internally by `ring_system`. No action needed.
- AF2 review: the monitor render-time test ("140 atoms at 940x900 in under 250 ms") is flaky under load (352 ms on the reviewer's machine in two of three runs). AF3 addresses this.
- AF2 review: the SKILL.md paragraph rewrap leaves `` `as `` / `` focus` `` on separate lines (cosmetic).
- AF3 review: the first of five renders measures 275–362 ms under load while the minimum is ~162 ms; within the new 500 ms bound.
- AF4 review / implementer out-of-scope: `test_the_tui_previews_a_group_move` does not set `XDG_STATE_HOME`, so the TUI writes and removes a view file under `~/.local/state/orcamon` during the run (pre-existing, not touched by AF4).
- AF5 review: the plan's Fact references `tests/test_orcamon.py:4633` and `cli/commands.py:1025–1027` are stale after AF1–AF4 (cosmetic).
