# The agent workflow around a job (WF1–WF12) — Progress

Plan: `docs/plans/PLAN_ORCAMON_AGENT_WORKFLOW.md`. Branch `master` from `master` (`bc7130e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| WF1 orcamon files | DONE | ff2c87a | 1 | reviewer: test_monitor 424 pass/0 fail, test_orcamon 535 pass/0 fail; accepted deviation: plan's 534 arithmetic off by one (the required `orcamon files JOB` fenced skill example is executed by `test_the_skill_examples_run`), so WF2–WF12 plan counts are +1 |
| WF2 tail --grep whole log | TODO | | | |
| WF3 input setup facts | TODO | | | |
| WF4 incomplete Hessian flag | TODO | | | |
| WF5 orcamon derive | TODO | | | |
| WF6 check Hessian and cost | TODO | | | |
| WF7 recorded-pid liveness | TODO | | | |
| WF8 orcamon clean | TODO | | | |
| WF9 drop the command palette | TODO | | | |
| WF10 derive --replace | TODO | | | |
| WF11 edit --replace | TODO | | | |
| WF12 derive --inhess | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (424 pass) | 0 failure(s) (530 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-04T20:13:20Z WF1 DONE (ff2c87a), review PASS round 1; all 8 plan counts from WF2 on are +1 (535 measured vs 534 expected).

## Backlog

- `files` help string says "counts, bytes and the newest" but the command reports no newest file (verbatim from plan); reword or add it in a later task.
- Plan's expected `test_orcamon` counts for WF2–WF12 need +1 (WF1 measured 535 vs 534).
- `human_bytes(1048575)` renders `1024.0 kB` instead of `1.0 MB` (cosmetic).
