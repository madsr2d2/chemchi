# orcamon — fixes from the review run's review, and file rows in the job list — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_FIXES.md`. Branch `master` from `master` (`bf1b8fb`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RF1 Asked charge | DONE | 39ca94a | 1 | test_monitor 512/0, test_orcamon 830/0; deviation accepted: second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input` |
| RF2 Quick finish exits 0 | DONE | aae8478 | 1 | test_monitor 512/0, test_orcamon 833/0; 2 deviations accepted: catch `(UsageError, ResolveError)`, and `done.label == job.label` compared unconditionally |
| RF3 Newer job file has not run | DONE | f7cc62c | 1 | test_monitor 512/0, test_orcamon 835/0; no deviations |
| RF4 Screens say what they found | DONE | 394fa3b | 1 | test_monitor 515/0, test_orcamon 837/0; no deviations |
| RF5 Solvent as TOML string | DONE | 0d62c7d | 1 | test_monitor 515/0, test_orcamon 838/0; no deviations |
| RF6 Skill references | DONE | 41c82b9 | 1 | test_monitor 515/0, test_orcamon 838/0; no deviations |
| RF7 Job knows its shown file | DONE | 69b3adc | 1 | test_monitor 520/0, test_orcamon 838/0; no deviations (harmless unreachable `log_path() is not None` guard noted) |
| RF8 Job list of folders and files | TODO | | | |
| RF9 README and skill name files | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| after RF1 | 512 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| after RF2 | 512 pass, 0 failure(s) | 833 pass, 0 failure(s) |
| after RF3 | 512 pass, 0 failure(s) | 835 pass, 0 failure(s) |
| after RF4 | 515 pass, 0 failure(s) | 837 pass, 0 failure(s) |
| after RF5 | 515 pass, 0 failure(s) | 838 pass, 0 failure(s) |
| after RF6 | 515 pass, 0 failure(s) | 838 pass, 0 failure(s) |
| after RF7 | 520 pass, 0 failure(s) | 838 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-06T14:58Z RF1: DONE in 39ca94a. test_monitor 512 pass/0 fail, test_orcamon 830 pass/0 fail. Reviewer PASS (round 1). Deviation accepted: the second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input`.
- 2026-10-06T15:08Z RF2: DONE in aae8478. test_monitor 512 pass/0 fail, test_orcamon 833 pass/0 fail. Reviewer PASS (round 1). Deviations accepted: catch `(UsageError, ResolveError)` around the reload, and compare `done.label == job.label` unconditionally.
- 2026-10-06T15:15Z RF3: DONE in f7cc62c. test_monitor 512 pass/0 fail, test_orcamon 835 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:28Z RF4: DONE in 394fa3b. test_monitor 515 pass/0 fail, test_orcamon 837 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:37Z RF5: DONE in 0d62c7d. test_monitor 515 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:45Z RF6: DONE in 41c82b9. test_monitor 515 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:55Z RF7: DONE in 69b3adc. test_monitor 520 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations (a harmless unreachable `log_path() is not None` guard added).

## Backlog

- `xtblog.py` still reads `log_charge` (out of scope for RF1; the reviewer noted it).
- The ORCA `code == 0` quick-finish path of `cmd_run` has no test (RF2 only exercises the CREST path; the task did not ask for one).
- RF3's reviewer did not rerun the base-commit failure as a mutation check.
- `json.dumps` in `write_crest_job` leaves DEL (0x7f) raw and writes non-BMP characters as surrogate-pair escapes, both invalid in TOML basic strings; far-fetched solvent names, outside RF5's scope (reviewer noted).
- `src/orcamon/skill/editing.md:53` now runs past 80 columns after RF6's fixed edit text; cosmetic, no test limits line width (reviewer noted).
- RF7's new test inlines the RV8 TOML; test_monitor.py has no module-level copy to reuse (reviewer noted).
