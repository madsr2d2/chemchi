# orcamon — derive --like and ls --levels — Progress

Plan: `docs/plans/PLAN_ORCAMON_DERIVE_LIKE.md`. Branch `master` from `master` (`fc4aeac`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DL1 derive --like and the refusal | DONE | b59b491 | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 903 pass, 0 failure(s); grep and report-diff acceptance hold. DL1 smoke check is planner's, not run. |
| DL2 ls --method and --levels | DONE | 4f8364a | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 909 pass, 0 failure(s). DL2 smoke check is planner's, not run. |
| DL3 README | DONE | 1a7f8d4 | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 909 pass, 0 failure(s); help-block diffs empty, greps hold. |
| DL4 skill and evaluation scenario | DONE | ee4bc23 | 1 | reviewer PASS: test_monitor.py 539 pass, 0 failure(s); test_orcamon.py 912 pass, 0 failure(s), including the three new skill checks; json and skill-diff acceptance hold. |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 537 pass, 0 failure(s) | 895 pass, 0 failure(s) |
| DL1 | 539 pass, 0 failure(s) | 903 pass, 0 failure(s) |
| DL2 | 539 pass, 0 failure(s) | 909 pass, 0 failure(s) |
| DL3 | 539 pass, 0 failure(s) | 909 pass, 0 failure(s) |
| DL4 | 539 pass, 0 failure(s) | 912 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- DL3: plan § Facts said README.md line 635 says "so do it by hand first" in prose, so `grep -n` would match until step 2 removed it → evidence: the phrase wraps across lines 635–636 ("...so do it by hand" / "first."), so the grep already printed nothing at `fc4aeac` (`git show fc4aeac:README.md | sed -n '635,636p'`) → the "by hand first" prose was removed as step 2 requires; the acceptance grep still passes with the real prose gone.

## Untested assumptions

- DL1: The real-job post-run expectations (the `acd_hoo_dock` jobs) are a planner check and were not run.
- DL1: `_same_system`'s element check is skipped when the template's own geometry cannot be read (`UsageError` caught to `own = None`); no test covers a template with no readable geometry.
- DL2: The real-tree levels listing (the planner's post-run check) was not run by the reviewer.
- DL2: `--levels` text output goes through `Out(args.max_lines)`, but no test exercises truncation of a long levels table.
- DL3: README says a `--like` template's leading comments are not copied; the reviewer took this from the `commands.py` docstring and did not run `derive --like` to see it.
- DL4: The eval scenario in `derive_like.json` is only parsed as JSON; nothing runs it against an agent.
- DL4: The skill text says `--root` can be given to `ls --levels`; DL1 and DL2 own that behaviour, not this task.

## Log

- 2026-10-08T08:47:07Z DL1 DONE, commit b59b491, 1 round, reviewer PASS.
- 2026-10-08T08:54:43Z DL2 DONE, commit 4f8364a, 1 round, reviewer PASS.
- 2026-10-08T09:02:23Z DL3 DONE, commit 1a7f8d4, 1 round, reviewer PASS.
- 2026-10-08T09:11:53Z DL4 DONE, commit ee4bc23, 1 round, reviewer PASS.

## Backlog

- The unused `import json` in `test_derive_takes_the_input_of_a_like_job` is harmless but dead.
- The `--sort` help text does not say `--levels` ignores it (intended by D8).
- README.md ~line 98 shows `{"schema": 2, ...}` while `REPORT_SCHEMA` is 4; `test_the_docs_name_xtb_and_crest` pins the `"schema": 2` substring, so the doc and test need fixing together.
- The DL3 step-2 edit reflowed the surrounding paragraph into ragged line widths (cosmetic).
- The DL4 SKILL.md paragraph reflow leaves a short line, "an `as edit` line; when they" (cosmetic).
- Inline code that wraps across a line ("`orcamon\nls --method TEXT`") in SKILL.md renders awkwardly in some viewers.
