# orcamon — the review backlog — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_BACKLOG.md`. Branch `master` from `master` (`b45ac418b5c8e735e36b970eb1b2596d9bd0ebdb`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BL1 Singular counts | DONE | e391359 | 1 | reviewer PASS round 1; test_monitor 523 pass/0 fail, test_orcamon 842 pass/0 fail; deviations: none |
| BL2 TOML read cache | DONE | b2937ee a6afb93 | 2 | reviewer PASS round 2 (round 1 REVISE: cache lookup ran after read_text); test_monitor 525 pass/0 fail, test_orcamon 842 pass/0 fail; deviations: none |
| BL3 Reflow and docstring | DONE | df291f2 | 1 | reviewer PASS round 1; test_monitor 525 pass/0 fail, test_orcamon 842 pass/0 fail; deviations: none |
| BL4 ORCA quick finish test | DONE | eae51eb | 1 | reviewer PASS round 1; test_monitor 525 pass/0 fail, test_orcamon 843 pass/0 fail; deviations: none |
| BL5 derive --crest tests | DONE | 3090888 | 1 | reviewer PASS round 1; test_monitor 525 pass/0 fail, test_orcamon 847 pass/0 fail; deviations: none |
| BL6 Frames and input tests | DONE | efa3faa | 1 | reviewer PASS round 1; test_monitor 526 pass/0 fail, test_orcamon 850 pass/0 fail; deviations: none |
| BL7 Boundary and threads tests | DONE | c9651a5 | 1 | reviewer PASS round 1; test_monitor 527 pass/0 fail, test_orcamon 851 pass/0 fail; deviations: none |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 520 pass, 0 failure(s) | 842 pass, 0 failure(s) |
| BL1 | 523 pass, 0 failure(s) | 842 pass, 0 failure(s) |
| BL2 | 525 pass, 0 failure(s) | 842 pass, 0 failure(s) |
| BL3 | 525 pass, 0 failure(s) | 842 pass, 0 failure(s) |
| BL4 | 525 pass, 0 failure(s) | 843 pass, 0 failure(s) |
| BL5 | 525 pass, 0 failure(s) | 847 pass, 0 failure(s) |
| BL6 | 526 pass, 0 failure(s) | 850 pass, 0 failure(s) |
| BL7 | 527 pass, 0 failure(s) | 851 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-06T16:38Z — BL1 DONE at e391359 (reviewer PASS, round 1). Suite: test_monitor 523 pass/0 fail, test_orcamon 842 pass/0 fail. Deviations: none.
- 2026-10-06T16:53Z — BL2 DONE at b2937ee a6afb93 (reviewer PASS, round 2; round 1 REVISE for a cache lookup placed after `read_text`). Suite: test_monitor 525 pass/0 fail, test_orcamon 842 pass/0 fail. Deviations: none.
- 2026-10-06T17:04Z — BL3 DONE at df291f2 (reviewer PASS, round 1). Suite: test_monitor 525 pass/0 fail, test_orcamon 842 pass/0 fail. Deviations: none.
- 2026-10-06T17:23Z — BL4 DONE at eae51eb (reviewer PASS, round 1). Suite: test_monitor 525 pass/0 fail, test_orcamon 843 pass/0 fail. Deviations: none.
- 2026-10-06T17:31Z — BL5 DONE at 3090888 (reviewer PASS, round 1). Suite: test_monitor 525 pass/0 fail, test_orcamon 847 pass/0 fail. Deviations: none.
- 2026-10-06T17:40Z — BL6 DONE at efa3faa (reviewer PASS, round 1). Suite: test_monitor 526 pass/0 fail, test_orcamon 850 pass/0 fail. Deviations: none.
- 2026-10-06T17:50Z — BL7 DONE at c9651a5 (reviewer PASS, round 1). Suite: test_monitor 527 pass/0 fail, test_orcamon 851 pass/0 fail. Deviations: none. All seven tasks DONE; plan complete.

## Backlog

- BL2 reviewer: a committed test that counts `read_text` calls or patches `parse` would pin the no-reread behaviour more directly than the `is` check.
- BL3 reviewer: the plan's verification table still says test_monitor has 520 passes; it is now 525 (plan wording, out of scope per § Out of scope item 3).
