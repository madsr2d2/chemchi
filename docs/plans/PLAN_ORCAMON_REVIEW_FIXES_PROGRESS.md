# orcamon — fixes from the review run's review, and file rows in the job list — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_FIXES.md`. Branch `master` from `master` (`bf1b8fb`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RF1 Asked charge | DONE | 39ca94a | 1 | test_monitor 512/0, test_orcamon 830/0; deviation accepted: second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input` |
| RF2 Quick finish exits 0 | TODO | | | |
| RF3 Newer job file has not run | TODO | | | |
| RF4 Screens say what they found | TODO | | | |
| RF5 Solvent as TOML string | TODO | | | |
| RF6 Skill references | TODO | | | |
| RF7 Job knows its shown file | TODO | | | |
| RF8 Job list of folders and files | TODO | | | |
| RF9 README and skill name files | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| after RF1 | 512 pass, 0 failure(s) | 830 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-06T14:58Z RF1: DONE in 39ca94a. test_monitor 512 pass/0 fail, test_orcamon 830 pass/0 fail. Reviewer PASS (round 1). Deviation accepted: the second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input`.

## Backlog

- `xtblog.py` still reads `log_charge` (out of scope for RF1; the reviewer noted it).
