# orcamon — fixes from the build run review — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD_FIXES.md`. Branch `master` from `master` (`b8ac0ab`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BF1 xtb frames by cycle | DONE | ef8128c | 1 | 493 / 764 pass, 0 failure(s); reviewer confirmed both acceptance paths |
| BF2 single-bond picks | DONE | 15011b8 | 1 | 493 / 765 pass, 0 failure(s); exact refusal message checked |
| BF3 BD3 checks stereo | DONE | 7a1a5ed | 1 | 493 / 765 pass, 0 failure(s); named test change to meso SMILES |
| BF4 gitignore, remote refusal | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 762 pass, 0 failure(s) |
| BF1 | 493 pass, 0 failure(s) | 764 pass, 0 failure(s) |
| BF2 | 493 pass, 0 failure(s) | 765 pass, 0 failure(s) |
| BF3 | 493 pass, 0 failure(s) | 765 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T18:25:07Z — BF1 DONE at ef8128c (round 1, reviewer PASS): `_attach_xtb_frames` assigns frame `cycle - 1` by cycle number; new tests `test_an_xtb_optimisation_keeps_its_frames_as_it_grows`; 493 / 764 pass, 0 failure(s).
- 2026-10-05T18:34:32Z — BF2 DONE at 15011b8 (round 1, reviewer PASS): `_picked_parts` refuses a pick joined to its anchor by a non-single bond; new test `test_build_replaces_only_across_a_single_bond`; 493 / 765 pass, 0 failure(s).
- 2026-10-05T18:40:16Z — BF3 DONE at 7a1a5ed (round 1, reviewer PASS): `test_build_replaces_the_picked_atoms` compares stereo-aware meso SMILES exactly; the wrong `[C@H]` string corrected in PLAN_ORCAMON_BUILD.md § Facts and BD3 item 3; 493 / 765 pass, 0 failure(s).

## Backlog

- The plan's verification table says 762 `pass` lines for `test_orcamon.py`, but the actual baseline is 764. Cosmetic (reviewer, BF2).
- The new test imports `BRIDGE` and `DIOL_XYZ` from `test_monitor`; believed an existing pattern and harmless (reviewer, BF2).
