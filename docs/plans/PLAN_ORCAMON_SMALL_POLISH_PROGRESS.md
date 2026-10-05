# Small polish (SP1–SP6) — Progress

Plan: `docs/plans/PLAN_ORCAMON_SMALL_POLISH.md`. Branch `master` from `master` (`41f6d79`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| SP1 readable chart dot | DONE | 865e513 | 1 | Reviewer PASS; suites 490/713 pass, 0 failures |
| SP2 keys panel fits 80 columns | DONE | ad3e894 | 1 | Reviewer PASS; suites 490/714 pass, 0 failures; content 74 wide in a ScrollableContainer |
| SP3 G reaches both renderers | DONE | 49a96bd | 1 | Reviewer PASS (mutation-checked); suites 490/716 pass, 0 failures; accepted deviation: text check sits at the second G on {7,8,9} (the first is followed by the group-toggle check) |
| SP4 title without the backend | DONE | f6c08e4 | 1 | Reviewer PASS; suites 490/720 pass, 0 failures; note notification fires in on_mount |
| SP5 display defaults by job type | DONE | d5978c5 | 1 | Reviewer PASS; suites 490/724 pass, 0 failures; accepted deviation: omitted the `update_detail()` call (title is rebuilt right after `show_job`; the call would be a no-op or recurse) |
| SP6 README | DONE | cbe6c7d | 1 | Reviewer PASS; suites 490/724 pass, 0 failures; README only |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (490 pass) | 0 failure(s) (712 pass) |
| after SP1 | 0 failure(s) (490 pass) | 0 failure(s) (713 pass) |
| after SP2 | 0 failure(s) (490 pass) | 0 failure(s) (714 pass) |
| after SP3 | 0 failure(s) (490 pass) | 0 failure(s) (716 pass) |
| after SP4 | 0 failure(s) (490 pass) | 0 failure(s) (720 pass) |
| after SP5 | 0 failure(s) (490 pass) | 0 failure(s) (724 pass) |
| after SP6 | 0 failure(s) (490 pass) | 0 failure(s) (724 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- SP5: plan said call `_apply_display_defaults` in each `show_job` "and request the title update the toggles already request" (`update_detail()`) → `_render_detail` calls `_title_geometry` immediately after `show_job`, so the title already reflects the defaults, while `update_detail()` there would be a no-op under the held job lock or recurse on the `job is None` path → the `update_detail()` call was omitted; reviewer accepted.

## Log

- 2026-10-05T11:36:54Z SP1 DONE (865e513), reviewer PASS round 1; suites 490/713 pass, 0 failures.
- 2026-10-05T11:44:38Z SP2 DONE (ad3e894), reviewer PASS round 1; suites 490/714 pass, 0 failures.
- 2026-10-05T11:52:43Z SP3 DONE (49a96bd), reviewer PASS round 1 with a mutation check; suites 490/716 pass, 0 failures.
- 2026-10-05T12:01:14Z SP4 DONE (f6c08e4), reviewer PASS round 1; suites 490/720 pass, 0 failures.
- 2026-10-05T12:10:46Z SP5 DONE (d5978c5), reviewer PASS round 1 (accepted deviation: no `update_detail()` in `show_job`); suites 490/724 pass, 0 failures.
- 2026-10-05T12:19:07Z SP6 DONE (cbe6c7d), reviewer PASS round 1; suites 490/724 pass, 0 failures. All SP1–SP6 DONE.

## Backlog

- `tests/test_orcamon.py:2236-2237` (`test_the_chart_marks_the_point_it_selected`): the "theme error colour" comment/expectation is stale — it holds on textual-dark only by coincidence and would break for a theme whose raw error is below 3:1.
- SP2: `test_the_keys_fit_a_narrow_pane` does not assert that the panel actually scrolls at narrower sizes (the implementer measured `max_scroll_x` 20 at 60 × 24 but the test does not).
- SP2: the new test's `virtual_size.width == 0` wait loop is a loose readiness guard.
- SP3: commit 49a96bd's body says "herdr test run" where it means the targeted `HERDR_ENV=0` run (wording typo, no code effect).
- SP4: the notification check only runs for the `text` backend with a note (acceptance met; a `kitty` case would be extra).
- SP6: the README sentence lists QM/MM, QM/XTB and ONIOM but not QM/QM2, which SP5 also treats as multilayer; the plan's own text lists only those three.
