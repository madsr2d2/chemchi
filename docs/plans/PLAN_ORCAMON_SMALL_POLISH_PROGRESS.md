# Small polish (SP1–SP6) — Progress

Plan: `docs/plans/PLAN_ORCAMON_SMALL_POLISH.md`. Branch `master` from `master` (`41f6d79`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| SP1 readable chart dot | DONE | 865e513 | 1 | Reviewer PASS; suites 490/713 pass, 0 failures |
| SP2 keys panel fits 80 columns | DONE | ad3e894 | 1 | Reviewer PASS; suites 490/714 pass, 0 failures; content 74 wide in a ScrollableContainer |
| SP3 G reaches both renderers | TODO | | | |
| SP4 title without the backend | TODO | | | |
| SP5 display defaults by job type | TODO | | | |
| SP6 README | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (712 pass) |
| after SP1 | 0 failure(s) (490 pass) | 0 failure(s) (713 pass) |
| after SP2 | 0 failure(s) (490 pass) | 0 failure(s) (714 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-05T11:36:54Z SP1 DONE (865e513), reviewer PASS round 1; suites 490/713 pass, 0 failures.
- 2026-10-05T11:44:38Z SP2 DONE (ad3e894), reviewer PASS round 1; suites 490/714 pass, 0 failures.

## Backlog

- `tests/test_orcamon.py:2236-2237` (`test_the_chart_marks_the_point_it_selected`): the "theme error colour" comment/expectation is stale — it holds on textual-dark only by coincidence and would break for a theme whose raw error is below 3:1.
- SP2: `test_the_keys_fit_a_narrow_pane` does not assert that the panel actually scrolls at narrower sizes (the implementer measured `max_scroll_x` 20 at 60 × 24 but the test does not).
- SP2: the new test's `virtual_size.width == 0` wait loop is a loose readiness guard.
