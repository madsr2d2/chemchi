# orcamon — a numerical Hessian's progress — Progress

Plan: `docs/plans/PLAN_ORCAMON_HESSIAN_PROGRESS.md`. Branch `master` from `master` (`2a780dd`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| HP1 Parse the displaced-gradient progress | DONE | 9f44513 | 1 | 361/468 pass, 0 failures; reviewer PASS. Accepted deviation: the plan's probe passes `'VIBRATIONAL FREQUENCIES'` without a trailing newline, which `feed_text` requires; run with `\n` it printed the expected `mid 822 822` / `after None None`. |
| HP2 Report and render it (schema 3) | DONE | 61ccf79 | 1 | 364/468 pass, 0 failures; reviewer PASS. Accepted deviation: a fourth hand-built `JobReport` in `tests/test_orcamon.py` (line 1046) needed the two constructor kwargs because the fields are non-default. |
| HP3 CLI and cache proof | DONE | 0c9cf8f | 1 | 364/471 pass, 0 failures; reviewer PASS. Accepted deviation: adding `numfreq_running` to `_tree`'s jobs dict would break `test_ls_lists_every_job_boundedly`'s pinned count, so the new test writes its own job under `t.root`; all three required properties hold. |
| HP4 README | DONE | 4aeb76b | 1 | 364/471 pass, 0 failures; reviewer PASS; README key list, schema 3 note and TUI sentence added. |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 354 | 468 |
| HP1 | 361 | 468 |
| HP2 | 364 | 468 |
| HP3 | 364 | 471 |
| HP4 | 364 | 471 |

## Gates

## Deviations (plan said → evidence → what was done)

- HP3: plan step 2 says add `"numfreq_running"` to `_tree`'s `jobs` dict, but that makes `test_ls_lists_every_job_boundedly` see 12 lines against its pinned `1 + 10` (`tests/test_orcamon.py:455`), and the Never list forbids editing that assertion (plan internally inconsistent). Evidence: the pinned count, and the suite failing for the 11-job dict. Done: the new test writes its own `numfreq_running` job under `t.root`; the plan's fixture strings and commands still check count 3 / total 5 / schema 3, the text `Hessian    3/5 gradients`, and null after `opt_done`. Reviewer accepted.
- HP2: plan step 6 lists three hand-built `JobReport(...)` calls, but a fourth exists in `tests/test_orcamon.py` (`test_events_announce_changes_not_the_first_scan`, line 1046). Evidence: the two new non-default fields make that call raise `TypeError` without the kwargs; `grep "JobReport("` finds no other caller. Done: added `hessian_done=None, hessian_total=None` to it (constructor kwargs only, no assertion touched; the plan's stop condition permits constructor kwargs). Reviewer accepted.
- HP1: plan's real probe calls `feed_text('VIBRATIONAL FREQUENCIES')` with no trailing newline, which `feed_text`'s contract requires ("A run of COMPLETE lines (`text` ends with a newline)"), so it never returns (pre-existing at base, not touched by HP1). Evidence: implementer confirmed the hang at base `a31f25b` and with the trailing newline the probe printed exactly `mid 822 822` / `after None None`. Done: ran the probe with `'VIBRATIONAL FREQUENCIES\n'`; no design or expected value changed. Reviewer accepted.

## Log

- 2026-10-04T13:26:39Z — HP1 DONE (commit 9f44513), reviewer PASS round 1; suites 361/468 pass, 0 failures.
- 2026-10-04T13:32:43Z — HP2 DONE (commit 61ccf79), reviewer PASS round 1; suites 364/468 pass, 0 failures; `REPORT_SCHEMA = 3`.
- 2026-10-04T13:37:32Z — HP3 DONE (commit 0c9cf8f), reviewer PASS round 1; suites 364/471 pass, 0 failures; cache test unchanged.
- 2026-10-04T13:41:29Z — HP4 DONE (commit 4aeb76b), reviewer PASS round 1; suites 364/471 pass, 0 failures. Plan complete.

## Backlog

- `feed_text` loops forever on a chunk whose last line lacks a trailing newline (pre-existing at base `a31f25b`; the plan's probe text should include `\n`).
- The plan's HP3 step 2 conflicts with its own Never list; fix the plan text if it is reused.
- The HP4 commit trailer is `Co-Authored-By: DeepSeek V4.1 Flash`. Cosmetic.
