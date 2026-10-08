# Panel polish (PP1–PP2) — Progress

Plan: `docs/plans/PLAN_ORCAMON_PANEL_POLISH.md`. Branch `master` from `master` (`5bbd02a`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PP1 drop regions, always show resources | DONE | bf33128 | 1 | Reviewer PASS round 1; monitor 0 failure(s) (539 pass), orcamon 0 failure(s) (914 pass), both re-run by the reviewer; accepted deviations: README re-wrap, descriptive `print`-text edit |
| PP2 jobs panel scrollbars | DONE | 4f133d8 | 1 | Reviewer PASS round 1; monitor 0 failure(s) (539 pass), orcamon 0 failure(s) (915 pass) counted by the reviewer; accepted deviations: new test pauses 0.2 s not 0.05 s (harmless), six conditions in one compound `check`; no smoke checks |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (539 pass) | 0 failure(s) (914 pass) |
| PP1 | 0 failure(s) (539 pass) | 0 failure(s) (914 pass) |
| PP2 | 0 failure(s) (539 pass) | 0 failure(s) (915 pass) |

## Gates

## Plan amendments (user-authorised)

- **PP1 test list — authorised 2026-10-08.** User's decision, verbatim: "yes" (to authorising the update of `tests/test_monitor.py::test_an_xtb_and_a_crest_report`).
  - Plan text said: PP1's stop conditions name only `test_the_summary_shows_the_input` and `test_summary_rows_wrap_under_their_value` as existing tests whose expected values may change.
  - Amendment (in force for PP1): `tests/test_monitor.py::test_an_xtb_and_a_crest_report` may also have its two exact `render_summary_plain` lists updated for D2 — `threads  4` added between `system   charge -1 · doublet` and `result   converged at cycle 3/200` (xtb), and `threads  8` added between `system   charge +1 · singlet` and `path     ensemble   3 conformers` (CREST). Every check stays an exact-equality assertion; nothing else in that test changes.
  - The plan file itself is not edited (the orchestrator may write only the progress file and `.git/claude-review/` messages); the amended test list is passed verbatim to the PP1 implementer and reviewer with this authorisation.

## Deviations (plan said → evidence → what was done)

- PP1: plan said "No other README text changes" → the inserted phrase `resources the input asks for` must sit on one line for the acceptance `grep`, so the surrounding line breaks moved (no wording changed) → accepted by the round-1 reviewer.
- PP1: the plan named no `print`-text edit → the descriptive `print(...)` of `test_the_summary_shows_the_input` no longer says "regions" (assertions untouched) → accepted by the round-1 reviewer.
- PP1: plan's stop conditions named only two existing tests whose expected values may change → D2 also required `tests/test_monitor.py::test_an_xtb_and_a_crest_report`'s two exact summary lists to gain `threads  4` and `threads  8` → user authorised 2026-10-08 (verbatim "yes"); see `## Plan amendments (user-authorised)`.
- PP2: plan named `await pilot.pause(0.05)` in the new test → the test pauses 0.2 s → reviewer found it harmless (accepted).
- PP2: plan's acceptance lists six conditions → the test asserts them in one compound `check`, so a failure reports the combined detail string rather than the single failing condition (all conditions still asserted) → reviewer accepted; granularity noted in Backlog.

## Untested assumptions

- PP1: nothing was run in the real TUI; the wrapping of the always-present `procs` row in a narrow side column is covered only by `test_summary_rows_wrap_under_their_value`.
- PP2: visual rendering was not checked by eye; the test checks the computed styles and the `show_*_scrollbar` flags.
- PP2: `test_an_neb_is_listed_and_drawn` can fail on a startup race (one failure in four orcamon runs); not caused by PP2.

## Log

- 2026-10-08T10:26Z PP1 BLOCKED (no commit). Plan stop condition: hoisting the resources row out of the not-run guard (D2) also requires changing the expected value in the un-named `tests/test_monitor.py::test_an_xtb_and_a_crest_report` (a finished xtb job gains `threads  4` between `system` and `result`; a finished CREST job gains `threads  8` between `system` and `path`). The first attempt's uncommitted changes were discarded and the baseline re-verified (monitor 539/0, orcamon 914/0). Stopped for a user decision on expanding PP1's named test list.
- 2026-10-08T10:31Z PP1 unblocked; user authorised (verbatim: "yes") updating `tests/test_monitor.py::test_an_xtb_and_a_crest_report` for the D2 `threads` rows, recorded under `## Plan amendments (user-authorised)`. Re-running PP1 from the clean tree at 1063815.
- 2026-10-08T10:45Z PP1 DONE (bf33128); round 1 reviewer PASS. monitor 0 failure(s) (539 pass), orcamon 0 failure(s) (914 pass), both re-run by the reviewer; `grep "resources the input asks for" README.md` → line 165. Not-run `DIMER_QMXTB_INP` summary is the 8 acceptance lines; the resources row survives a log and `regions` is gone.
- 2026-10-08T11:00Z PP2 DONE (4f133d8); round 1 reviewer PASS. monitor 0 failure(s) (539 pass), orcamon 0 failure(s) (915 pass) counted by the reviewer; the new test's pre-fix run failed the six conditions (overflow auto/auto, both bars on, backgrounds `(7,8,23) != surface (36,40,59)`), post-fix passes. The reviewer saw one unrelated flaky failure in `test_an_neb_is_listed_and_drawn` (startup race) in one of four orcamon runs. **Plan complete.**

## Backlog

- PP2 reviewer: flaky `#job_table` startup race in `test_an_neb_is_listed_and_drawn` (`tests/test_orcamon.py:1064`): it queries before the screen has mounted.
- PP2 reviewer: the six scrollbar conditions sit in one compound `check`, so a failure points at the combined detail string rather than the single failing condition.
