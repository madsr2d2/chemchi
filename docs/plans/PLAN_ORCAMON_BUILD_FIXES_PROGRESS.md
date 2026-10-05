# orcamon — fixes from the build run review — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD_FIXES.md`. Branch `master` from `master` (`b8ac0ab`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BF1 xtb frames by cycle | DONE | ef8128c | 1 | 493 / 764 pass, 0 failure(s); reviewer confirmed both acceptance paths |
| BF2 single-bond picks | TODO | | | |
| BF3 BD3 checks stereo | TODO | | | |
| BF4 gitignore, remote refusal | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 762 pass, 0 failure(s) |
| BF1 | 493 pass, 0 failure(s) | 764 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T18:25:07Z — BF1 DONE at ef8128c (round 1, reviewer PASS): `_attach_xtb_frames` assigns frame `cycle - 1` by cycle number; new tests `test_an_xtb_optimisation_keeps_its_frames_as_it_grows`; 493 / 764 pass, 0 failure(s).

## Backlog
