# orcamon — fixes from the review run's review, and file rows in the job list — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW_FIXES.md`. Branch `master` from `master` (`bf1b8fb`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RF1 Asked charge | DONE | 39ca94a | 1 | test_monitor 512/0, test_orcamon 830/0; deviation accepted: second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input` |
| RF2 Quick finish exits 0 | DONE | aae8478 | 1 | test_monitor 512/0, test_orcamon 833/0; 2 deviations accepted: catch `(UsageError, ResolveError)`, and `done.label == job.label` compared unconditionally |
| RF3 Newer job file has not run | DONE | f7cc62c | 1 | test_monitor 512/0, test_orcamon 835/0; no deviations |
| RF4 Screens say what they found | DONE | 394fa3b | 1 | test_monitor 515/0, test_orcamon 837/0; no deviations |
| RF5 Solvent as TOML string | DONE | 0d62c7d | 1 | test_monitor 515/0, test_orcamon 838/0; no deviations |
| RF6 Skill references | DONE | 41c82b9 | 1 | test_monitor 515/0, test_orcamon 838/0; no deviations |
| RF7 Job knows its shown file | DONE | 69b3adc | 1 | test_monitor 520/0, test_orcamon 838/0; no deviations (harmless unreachable `log_path() is not None` guard noted) |
| RF8 Job list of folders and files | DONE | 030f88c | 1 | test_monitor 520/0, test_orcamon 842/0; 4 deviations accepted (see Deviations); extra tests updated: `test_the_side_column_resizes`, `test_the_geometry_pane_names_its_job`, `test_the_tui_selects_atoms_by_number` |
| RF9 README and skill name files | DONE | 67da8db | 1 | test_monitor 520/0, test_orcamon 842/0; no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| after RF1 | 512 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| after RF2 | 512 pass, 0 failure(s) | 833 pass, 0 failure(s) |
| after RF3 | 512 pass, 0 failure(s) | 835 pass, 0 failure(s) |
| after RF4 | 515 pass, 0 failure(s) | 837 pass, 0 failure(s) |
| after RF5 | 515 pass, 0 failure(s) | 838 pass, 0 failure(s) |
| after RF6 | 515 pass, 0 failure(s) | 838 pass, 0 failure(s) |
| after RF7 | 520 pass, 0 failure(s) | 838 pass, 0 failure(s) |
| after RF8 | 520 pass, 0 failure(s) | 842 pass, 0 failure(s) |
| after RF9 | 520 pass, 0 failure(s) | 842 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

### RF8 (reviewer accepted all four)

1. Plan check 8's single entry `("a/" + "n"*50, "a/" + "n"*50 + "/job.out")` makes `_merge` collapse `a` and the long folder into one depth-0 row `dir:a/nnn…`, so `[1]` does not exist. → the implementer's evidence: with the plan's exact input the rows are `[('dir:a/nnn…', '▸ a/nnnnnnnnnnnnnnn…')]` (one row). → kept the plan's expected string, added a sibling `("a/b", "a/b/job.out")` so the long folder stays at depth 1 and read row `[2]`.
2. Plan's `test_a_fold_keeps_the_last_job_selected` keys `[".", "dir:aa", "dir:b", "dir:b/x"]` cannot happen with D10 opening every job's own folder plus the existing `b/y` job. → actual keys `[".", "dir:aa", "aa", "dir:b", "dir:b/x", "dir:b/y", "b/y"]`, `.` sorts before `aa`; cursor on `dir:b/x`, `selected_label == "b/x"`. → the test asserts the actual order.
3. Step 4 names only `_row_cells`; `_apply_scan` calls `_refresh_folder_rows` every tick, which would overwrite an open file-holding folder's empty cell with `1 fail`. → without it the plan's own `dir:a/bad == ""` expectation breaks. → applied the same empty-cell rule in the refresh path.
4. `_tree_entries` treats a not-yet-recorded label in `_apply_scan` (`dict.get` → None) as differing, so a scan before the first rebuild still rebuilds once; harmless.

Additional tests updated under step 7's last bullet (each check and name kept): `test_the_side_column_resizes`, `test_the_geometry_pane_names_its_job`, `test_the_tui_selects_atoms_by_number`.

## RF8 headless render (acceptance)

`MonitorApp.run_test(size=(160, 48))`, a tree with one ORCA input-only job (`orca1`) and one CREST `job.toml` job (`crest1`), job pane:

```
╭─ jobs ───────────────────────────╮
│ job                     status   │
│ ▾ crest1/                        │
│     job.toml            —        │
│ ▾ orca1/                         │
│     job.inp             —        │
```

## Log

- 2026-10-06T14:58Z RF1: DONE in 39ca94a. test_monitor 512 pass/0 fail, test_orcamon 830 pass/0 fail. Reviewer PASS (round 1). Deviation accepted: the second caller is `_crest_input` (`cli/commands.py:2506`), not `cmd_input`.
- 2026-10-06T15:08Z RF2: DONE in aae8478. test_monitor 512 pass/0 fail, test_orcamon 833 pass/0 fail. Reviewer PASS (round 1). Deviations accepted: catch `(UsageError, ResolveError)` around the reload, and compare `done.label == job.label` unconditionally.
- 2026-10-06T15:15Z RF3: DONE in f7cc62c. test_monitor 512 pass/0 fail, test_orcamon 835 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:28Z RF4: DONE in 394fa3b. test_monitor 515 pass/0 fail, test_orcamon 837 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:37Z RF5: DONE in 0d62c7d. test_monitor 515 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:45Z RF6: DONE in 41c82b9. test_monitor 515 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations.
- 2026-10-06T15:55Z RF7: DONE in 69b3adc. test_monitor 520 pass/0 fail, test_orcamon 838 pass/0 fail. Reviewer PASS (round 1). No deviations (a harmless unreachable `log_path() is not None` guard added).
- 2026-10-06T16:11Z RF8: DONE in 030f88c. test_monitor 520 pass/0 fail, test_orcamon 842 pass/0 fail. Reviewer PASS (round 1), all 4 deviations accepted. Extra tests updated: `test_the_side_column_resizes`, `test_the_geometry_pane_names_its_job`, `test_the_tui_selects_atoms_by_number`.
- 2026-10-06T16:20Z RF9: DONE in 67da8db. test_monitor 520 pass/0 fail, test_orcamon 842 pass/0 fail. Reviewer PASS (round 1). No deviations.

## Backlog

- `xtblog.py` still reads `log_charge` (out of scope for RF1; the reviewer noted it).
- The ORCA `code == 0` quick-finish path of `cmd_run` has no test (RF2 only exercises the CREST path; the task did not ask for one).
- RF3's reviewer did not rerun the base-commit failure as a mutation check.
- `json.dumps` in `write_crest_job` leaves DEL (0x7f) raw and writes non-BMP characters as surrogate-pair escapes, both invalid in TOML basic strings; far-fetched solvent names, outside RF5's scope (reviewer noted).
- `src/orcamon/skill/editing.md:53` now runs past 80 columns after RF6's fixed edit text; cosmetic, no test limits line width (reviewer noted).
- RF7's new test inlines the RV8 TOML; test_monitor.py has no module-level copy to reuse (reviewer noted).
- The plan's RF8 check 8 input and its `test_a_fold_keeps_the_last_job_selected` key list are infeasible as written and should be corrected in the plan text (reviewer noted).
- `src/orcamon/tui/app.py:2190` docstring still says "a tree of folders and jobs"; it could say "folders and files" (implementer and RF9 reviewer noted).
- README lines 179-183 wrap unevenly after RF9's verbatim replacement; cosmetic, could be reflowed (RF9 reviewer noted).
