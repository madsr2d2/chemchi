# orcamon — derive --like and ls --levels — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE.md`. Branch `master` from `master` (`fc4aeac`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DL1 derive --like and the refusal | DONE | b59b491 | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 903 pass, 0 failure(s); grep and report-diff acceptance hold. DL1 smoke check is planner's, not run. |
| DL2 ls --method and --levels | DONE | 4f8364a | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 909 pass, 0 failure(s). DL2 smoke check is planner's, not run. |
| DL3 README | TODO | | | |
| DL4 skill and evaluation scenario | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 537 pass, 0 failure(s) | 895 pass, 0 failure(s) |
| DL1 | 539 pass, 0 failure(s) | 903 pass, 0 failure(s) |
| DL2 | 539 pass, 0 failure(s) | 909 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

- DL1: The real-job post-run expectations (the `acd_hoo_dock` jobs) are a planner check and were not run.
- DL1: `_same_system`'s element check is skipped when the template's own geometry cannot be read (`UsageError` caught to `own = None`); no test covers a template with no readable geometry.
- DL2: The real-tree levels listing (the planner's post-run check) was not run by the reviewer.
- DL2: `--levels` text output goes through `Out(args.max_lines)`, but no test exercises truncation of a long levels table.

## Log

- 2026-10-08T08:47:07Z DL1 DONE, commit b59b491, 1 round, reviewer PASS.
- 2026-10-08T08:54:43Z DL2 DONE, commit 4f8364a, 1 round, reviewer PASS.

## Backlog

- The unused `import json` in `test_derive_takes_the_input_of_a_like_job` is harmless but dead.
- The `--sort` help text does not say `--levels` ignores it (intended by D8).
