# The agent-workflow backlog (BL1–BL8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_BACKLOG.md`. Branch `master` from `master` (`8afb046`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BL1 the --rerun hint names the job | DONE | 74687d7 | 1 | test_monitor 429, test_orcamon 586; reviewer PASS; no deviations |
| BL2 replace --inhess warning | DONE | 689439a | 1 | test_monitor 431, test_orcamon 586; reviewer PASS; helper variant (plan's "better still") |
| BL3 three wording slips | DONE | 1699c67 | 1 | test_monitor 432, test_orcamon 587; reviewer PASS; f-string wrapped over two lines (formatting only) |
| BL4 renderer timing test | DONE | 3eabf82 | 1 | test_monitor 432, test_orcamon 587; reviewer PASS; test procedure changed per D2, 250 ms bound and frame_png check unchanged |
| BL5 TUI geometry-pane guards | DONE | 5060134 | 1 | test_monitor 432, test_orcamon 590; reviewer PASS; `_time.monotonic()` alias deviation accepted |
| BL6 skill derive section and pidfile note | DONE | 64eb436 | 1 | test_monitor 432, test_orcamon 590; reviewer PASS; four derive paragraphs moved byte-identical, D4 sentence added |
| BL7 README help blocks | DONE | cbca076 | 1 | test_monitor 432, test_orcamon 590; reviewer PASS; help-block check all `same`, `order same`; changes below `## Command reference` |
| BL8 README prose | DONE | a5f50ea | 1 | test_monitor 432, test_orcamon 592; reviewer PASS; all docs and help-block checks pass |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (429 pass) | 0 failure(s) (584 pass) |
| BL1 | 0 failure(s) (429 pass) | 0 failure(s) (586 pass) |
| BL2 | 0 failure(s) (431 pass) | 0 failure(s) (586 pass) |
| BL3 | 0 failure(s) (432 pass) | 0 failure(s) (587 pass) |
| BL4 | 0 failure(s) (432 pass) | 0 failure(s) (587 pass) |
| BL5 | 0 failure(s) (432 pass) | 0 failure(s) (590 pass) |
| BL6 | 0 failure(s) (432 pass) | 0 failure(s) (590 pass) |
| BL7 | 0 failure(s) (432 pass) | 0 failure(s) (590 pass) |
| BL8 | 0 failure(s) (432 pass) | 0 failure(s) (592 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-04T22:44:01Z BL1 DONE — 74687d7; round 1 reviewer PASS; test_monitor 429 pass, test_orcamon 586 pass, 0 failures.
- 2026-10-04T22:51:54Z BL2 DONE — 689439a; round 1 reviewer PASS; test_monitor 431 pass, test_orcamon 586 pass, 0 failures.
- 2026-10-04T22:56:35Z BL3 DONE — 1699c67; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 587 pass, 0 failures.
- 2026-10-04T23:00:51Z BL4 DONE — 3eabf82; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 587 pass, 0 failures. No flaky rerun needed.
- 2026-10-04T23:05:58Z BL5 DONE — 5060134; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 590 pass, 0 failures. Deviation accepted: test uses `_time.monotonic()` (module alias) instead of `time.monotonic()`.
- 2026-10-04T23:14:06Z BL6 DONE — 64eb436; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 590 pass, 0 failures.
- 2026-10-04T23:19:01Z BL7 DONE — cbca076; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 590 pass, 0 failures; README help-block check all `same`, `order same`.
- 2026-10-04T23:26:47Z BL8 DONE — a5f50ea; round 1 reviewer PASS; test_monitor 432 pass, test_orcamon 592 pass, 0 failures; README help-block check all `same`, `order same`.

## Backlog

- BL1: no test covers a label containing a space, which is the quoting case the task's "Why" describes (reviewer, r1).
- BL5: the `action_agent_back` guard comes after `self._select_label(label)`, so on `NoMatches` the label is already selected and `_back` is left set (reviewer, r1).
- BL7: commit cbca076 carries a `Co-Authored-By: DeepSeek V4.1 Flash` trailer; not a rubric item (reviewer, r1).
- BL8: `## Changing a geometry`'s `--replace` sentence says "the rule above applies" where the skill says "the ask rule above applies"; harmless wording drift (reviewer, r1).
