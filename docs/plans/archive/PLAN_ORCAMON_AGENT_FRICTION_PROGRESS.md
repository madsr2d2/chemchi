# scanning, provenance and measurement friction (AF1–AF10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_AGENT_FRICTION.md`. Branch `master` from `ae3b8ef`.

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AF1 with_scan and the writers | DONE | e9edf1a | 1 | monitor 554 pass, orcamon 922 pass, both `0 failure(s)`; smoke checks: none for this task |
| AF2 derive --scan-distance/angle/dihedral | DONE | cc97bb2 | 1 | monitor 554 pass, orcamon 935 pass, both `0 failure(s)`; README check `all match`; smoke checks: none for this task |
| AF3 check: seed Hessian only when optimizing; scan_hessian | DONE | 4bcaf84 | 1 | monitor 554 pass (reviewer did not re-count), orcamon 941 pass, both `0 failure(s)`; skill-authoring test passes; smoke checks: none for this task |
| AF4 skill and README describe scanning | DONE | bcaf283 | 1 | monitor 554 pass, orcamon 941 pass, both `0 failure(s)`; skill guide/names/examples tests pass; scan.json parses; smoke checks: none |
| AF5 orcamon notes | DONE | 63173e2 | 1 | monitor 554 pass, orcamon 946 pass, both `0 failure(s)`; README check `all match`; skill names/reference tests pass; smoke checks: none |
| AF6 connectivity --list | DONE | ff2683d | 1 | monitor 554 pass (incl. `test_report_keys_are_stable`), orcamon 950 pass, both `0 failure(s)`; README check `all match`; smoke checks: none |
| AF7 geom --atoms | DONE | 2119cc4 | 1 | monitor 554 pass, orcamon 957 pass, both `0 failure(s)`; README check `all match`; smoke checks: none |
| AF8 measure --group | DONE | 50cfdfd | 1 | monitor 554 pass, orcamon 962 pass, both `0 failure(s)`; README check `all match`; existing measure assertions unchanged; smoke checks: none |
| AF9 skill checks prior runs, notes and bonds | DONE | 8e8a5d2 | 1 | monitor 554 pass, orcamon 962 pass, both `0 failure(s)`; the four named skill tests pass; monitoring.md 95 lines, no Contents needed; smoke checks: none |
| AF10 skill-eval scenario for notes and bonds | DONE | 64529f9 | 1 | monitor 554 pass, orcamon 962 pass, both `0 failure(s)`; notes.json parses; only the one file added; smoke checks: none |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 539 | 922 |
| expected at the end | 554 | 962 |

## Gates

## Deviations (plan said → evidence → what was done)

## Untested assumptions

- AF1: `_SCAN_BLOCK_RE` is non-greedy up to the first `end` line; an input with a `Scan` line but no closing `end` could remove more than the Scan block, and no test covers it (the plan fixes this regex).
- AF1: `_OPT_HESS_RE` has no comment guard, so a line that starts with `Calc_Hess` is removed; commented lines start with `#` and are untouched, which check (11) covers.
- AF2: a non-finite END such as `nan` or `inf` passes `float()` and would be written into the `Scan` line; no test or check covers it.
- AF2: the `--replace` path with `--scan-*` is only exercised by the implementer's manual run, not repeated by the reviewer; no test covers it.
- AF2: ORCA's actual handling of the written `Scan` block was not run; it relies on AF1's `with_scan`, out of scope here.
- AF3: the reviewer did not re-count the monitor suite's 554 pass lines; the unchanged count rests on the implementer's number and the diff touching no monitor code.
- AF3: the `scan_hessian` warning depends on `parse_input` listing `scan` in `run_types` for a `%geom ... Scan` block; the new test exercises this only with `Opt`, not with `OptTS`/`ScanTS`.
- AF4: the new prose claims `derive` checks atom numbers, removes `Calc_Hess`/`Recalc_Hess` and refuses a `!` line with no optimization; those behaviours come from AF1–AF3 and were not exercised in this task.
- AF4: `scan.json` has no runner (per the plan), so its expected behaviours are not exercised.
- AF5: a CREST job would be refused by `_orca_only(job, "notes")`; no test exercises it and the plan did not ask for one.
- AF6: `--list` on IRC, NEB or CREST ensemble points uses `last_point.atoms`, the same geometry the bond count uses; only the fixture job `c` is exercised.
- AF7: `selection.parse_ranges`/`format_ranges` signatures and the `atom 5 is out of range` text come from existing code; the new tests exercise them only for the cases listed.
- AF8: a `--group` spec with negative or out-of-range atom numbers behaves as `measure()` already did for positional atoms; that code is unchanged and the tests do not exercise it with `--group`.
- AF9: the prose rules (check for a prior run, ignore the view note for a relaxed scan) change how an agent behaves; no test exercises that.
- AF10: the scenario's expected behaviours are not run against a real agent; the JSON is only checked for validity and for matching the task text.

## Log

- 2026-10-08T14:02:46Z AF1 DONE (commit e9edf1a, 1 round); reviewer PASS. monitor 554 pass / orcamon 922 pass, both `0 failure(s)`; test diff only additions; no deviations.
- 2026-10-08T15:29:14Z AF2 DONE (commit cc97bb2, 1 round); reviewer PASS. monitor 554 pass / orcamon 935 pass, both `0 failure(s)`; README check `all match`; test diff only additions; no deviations.
- 2026-10-08T15:36:25Z AF3 DONE (commit 4bcaf84, 1 round); reviewer PASS. monitor 554 pass (not re-counted by reviewer) / orcamon 941 pass, both `0 failure(s)`; test diff only additions; no deviations.
- 2026-10-08T15:43:19Z AF4 DONE (commit bcaf283, 1 round); reviewer PASS. monitor 554 pass / orcamon 941 pass, both `0 failure(s)`; skill guide/names/examples tests pass; scan.json parses; no test files touched; no deviations.
- 2026-10-08T15:51:07Z AF5 DONE (commit 63173e2, 1 round); reviewer PASS. monitor 554 pass / orcamon 946 pass, both `0 failure(s)`; README check `all match`; test diff only additions; no deviations.
- 2026-10-08T16:03:16Z AF6 DONE (commit ff2683d, 1 round); reviewer PASS. monitor 554 pass / orcamon 950 pass, both `0 failure(s)`; README check `all match`; test diff only additions to the named test; no deviations.
- 2026-10-08T16:10:43Z AF7 DONE (commit 2119cc4, 1 round); reviewer PASS. monitor 554 pass / orcamon 957 pass, both `0 failure(s)`; README check `all match`; test diff only additions; no deviations.
- 2026-10-08T16:17:30Z AF8 DONE (commit 50cfdfd, 1 round); reviewer PASS. monitor 554 pass / orcamon 962 pass, both `0 failure(s)`; README check `all match`; test diff only additions to the named test; no deviations.
- 2026-10-08T16:28:41Z AF9 DONE (commit 8e8a5d2, 1 round); reviewer PASS. monitor 554 pass / orcamon 962 pass, both `0 failure(s)`; the four named skill tests pass; no test files touched; no deviations.
- 2026-10-08T16:34:56Z AF10 DONE (commit 64529f9, 1 round); reviewer PASS. monitor 554 pass / orcamon 962 pass, both `0 failure(s)`; notes.json parses; only the one file added; no deviations.

## Backlog

- AF1: `_INHESS_LINES_RE` and `_OPT_HESS_RE` both match `Calc_Hess` lines; combining a scan with `inhess` in the same draft would remove the Hessian lines twice, harmlessly.
- AF2: reject non-finite END values in `_scan_spec`.
- AF2: add a test for `--replace` combined with `--scan-distance`.
- AF2: add tests for `--inhess` combined with `--scan-*` and for duplicate atoms; both refusals are implemented but neither is tested.
- AF3: `inputcheck.py:27` is now over 100 characters long; it is the exact line the plan gave, so it was left as written.
- AF7: the error `none of the atoms … is in the QM region` names the QM region but is reachable only with `--region qm`; the plan specifies this text, so it stays.
- AF9: the `editing.md` rewrap touched three lines beyond the inserted sentence; harmless, matches the file's column width.
