# orcamon — review fixes, CREST input files, the skill split — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW.md`. Branch `master` from `master` (`52d5b9a`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RV1 Drop the header bar | DONE | fe42320 | 1 | test_monitor 493, test_orcamon 795; reviewer PASS, no findings; two in-scope docstring edits accepted |
| RV2 Input QM region | DONE | 9b28a1b | 1 | test_monitor 497, test_orcamon 796; reviewer PASS, no findings |
| RV3 Summary shows the input | DONE | 04652d8 | 1 | test_monitor 499, test_orcamon 796; reviewer PASS, no findings; second check read status `running` |
| RV4 Summary wrapping, CREST progress once | TODO | | | |
| RV5 One boundary-hydrogen warning | TODO | | | |
| RV6 conv and files for xtb/CREST | TODO | | | |
| RV7 Python 3.11, CREST TOML reader | TODO | | | |
| RV8 A CREST TOML file is a job | TODO | | | |
| RV9 Read a TOML-driven CREST run | TODO | | | |
| RV10 check reads a CREST TOML | TODO | | | |
| RV11 derive --crest RUNTYPE | TODO | | | |
| RV12 input describes a CREST TOML | TODO | | | |
| RV13 README for CREST and the header | TODO | | | |
| RV14 Skill directory, print, install, check | TODO | | | |
| RV15 Split the skill | TODO | | | |
| RV16 Skill evaluations | TODO | | | |
| RV17 The person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 793 pass, 0 failure(s) |
| RV1 | 493 pass, 0 failure(s) | 795 pass, 0 failure(s) |
| RV2 | 497 pass, 0 failure(s) | 796 pass, 0 failure(s) |
| RV3 | 499 pass, 0 failure(s) | 796 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-06T10:42Z RV1 DONE at fe42320, 1 round, reviewer PASS. test_monitor 493, test_orcamon 795.
- 2026-10-06T10:50Z RV2 DONE at 9b28a1b, 1 round, reviewer PASS. test_monitor 497, test_orcamon 796.
- 2026-10-06T10:59Z RV3 DONE at 04652d8, 1 round, reviewer PASS. test_monitor 499, test_orcamon 796.

## Backlog

- RV1: the README line about the jobs pane's bottom border is ~90 chars wide while the surrounding paragraph wraps at ~75; it could be re-wrapped.
- RV2: `build_report` calls `job.qm_region()` twice; a local variable would be cleaner (harmless).
- RV3: the `threads` (non-ORCA resources) row is not covered by a test, since the fixture is an ORCA job.
