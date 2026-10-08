# Panel polish (PP1–PP2) — Progress

Plan: `docs/plans/PLAN_ORCAMON_PANEL_POLISH.md`. Branch `master` from `master` (`5bbd02a`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PP1 drop regions, always show resources | BLOCKED | none | | Plan stop condition: the D2 resources row also changes the un-named `tests/test_monitor.py::test_an_xtb_and_a_crest_report`; first attempt's uncommitted changes discarded, baseline re-verified (539/914). Awaiting user decision. |
| PP2 jobs panel scrollbars | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (914 pass) |

## Gates

## Plan amendments (user-authorised)

- **PP1 test list — authorised 2026-10-08.** User's decision, verbatim: "yes" (to authorising the update of `tests/test_monitor.py::test_an_xtb_and_a_crest_report`).
  - Plan text said: PP1's stop conditions name only `test_the_summary_shows_the_input` and `test_summary_rows_wrap_under_their_value` as existing tests whose expected values may change.
  - Amendment (in force for PP1): `tests/test_monitor.py::test_an_xtb_and_a_crest_report` may also have its two exact `render_summary_plain` lists updated for D2 — `threads  4` added between `system   charge -1 · doublet` and `result   converged at cycle 3/200` (xtb), and `threads  8` added between `system   charge +1 · singlet` and `path     ensemble   3 conformers` (CREST). Every check stays an exact-equality assertion; nothing else in that test changes.
  - The plan file itself is not edited (the orchestrator may write only the progress file and `.git/claude-review/` messages); the amended test list is passed verbatim to the PP1 implementer and reviewer with this authorisation.

## Deviations (plan said → evidence → what was done)

## Untested assumptions

## Log

- 2026-10-08T10:26Z PP1 BLOCKED (no commit). Plan stop condition: hoisting the resources row out of the not-run guard (D2) also requires changing the expected value in the un-named `tests/test_monitor.py::test_an_xtb_and_a_crest_report` (a finished xtb job gains `threads  4` between `system` and `result`; a finished CREST job gains `threads  8` between `system` and `path`). The first attempt's uncommitted changes were discarded and the baseline re-verified (monitor 539/0, orcamon 914/0). Stopped for a user decision on expanding PP1's named test list.
- 2026-10-08T10:31Z PP1 unblocked; user authorised (verbatim: "yes") updating `tests/test_monitor.py::test_an_xtb_and_a_crest_report` for the D2 `threads` rows, recorded under `## Plan amendments (user-authorised)`. Re-running PP1 from the clean tree at 1063815.

## Backlog
