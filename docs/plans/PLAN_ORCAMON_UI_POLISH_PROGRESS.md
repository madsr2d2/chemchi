# UI polish (UP1–UP8) — Progress

Plan: `docs/plans/PLAN_ORCAMON_UI_POLISH.md`. Branch `master` from `master` (`b47f7f7`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UP1 keys without Ctrl or Alt | DONE | ef21621 | 1 | monitor 481 pass / orcamon 642 pass, 0 failure(s); deviation accepted (see below) |
| UP2 regrouped ? panel, README keys | DONE | 3ca595b | 1 | monitor 481 pass / orcamon 642 pass, 0 failure(s); panel 89×21 ≤ 100×26 |
| UP3 theme picker | DONE | 99f5846 | 1 | monitor 481 pass / orcamon 650 pass, 0 failure(s); settings.json at $XDG_CONFIG_HOME/orcamon |
| UP4 theme colours for statuses and chart | DONE | fd2d201 | 1 | monitor 481 pass / orcamon 654 pass, 0 failure(s); deviation accepted (SELECTION_COLOR test) |
| UP5 renderers on any background, group hue | DONE | 1542991 | 1 | monitor 484 pass / orcamon 655 pass, 0 failure(s) |
| UP6 cache saved early, at exit, on hang-up | DONE | 9a12ceb | 1 | monitor 484 pass / orcamon 660 pass, 0 failure(s); deviation accepted (import XDG_CACHE_HOME) |
| UP7 cheaper scans | DONE | 9cf5b58 | 1 | monitor 490 pass / orcamon 660 pass, 0 failure(s); 2 deviations accepted |
| UP8 README themes and cache | DONE | 73dbf06 | 1 | monitor 490 pass / orcamon 661 pass, 0 failure(s) |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (481 pass) | 0 failure(s) (637 pass) |
| after UP1 | 0 failure(s) (481 pass) | 0 failure(s) (642 pass) |
| after UP2 | 0 failure(s) (481 pass) | 0 failure(s) (642 pass) |
| after UP3 | 0 failure(s) (481 pass) | 0 failure(s) (650 pass) |
| after UP4 | 0 failure(s) (481 pass) | 0 failure(s) (654 pass) |
| after UP5 | 0 failure(s) (484 pass) | 0 failure(s) (655 pass) |
| after UP6 | 0 failure(s) (484 pass) | 0 failure(s) (660 pass) |
| after UP7 | 0 failure(s) (490 pass) | 0 failure(s) (660 pass) |
| after UP8 | 0 failure(s) (490 pass) | 0 failure(s) (661 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- UP1: plan said `action_more`/`action_less` nudge only when `self.draft is not None`, else zoom → the literal gate makes four existing tests fail (`test_the_tui_previews_an_edit`, `test_a_nudge_computes_the_bonds_once`, `test_the_tui_writes_a_draft_job`, `test_escape_backs_out_one_step`), reviewer reproduced in a throwaway worktree → implemented `self.draft is not None or len(self.selection) in (2, 3, 4)`; every acceptance bullet and all existing assertions hold (reviewer accepted). Trade-off logged to Backlog.
- UP4: plan said remove `SELECTION_COLOR` but its removal breaks `test_the_chart_marks_the_point_it_selected` (imported the constant) → reviewer confirmed it was unavoidable and no assertion weakened → edited that test to pin `Color.parse(app.theme_variables["error"]).rgb`, the value the code draws.
- UP6: plan's step 4 asked only the new test to set/restore `XDG_CACHE_HOME` → `on_unmount` now saves on every headless TUI test, so without import-level isolation every TUI test would write the person's `~/.cache/orcamon` (forbidden) → also set `XDG_CACHE_HOME` to a temp dir at import in `tests/test_orcamon.py`, like `XDG_STATE_HOME`/`XDG_CONFIG_HOME` (reviewer accepted).
- UP7: plan said the input text is 20 bytes and to rewrite it as `"x" * 19 + "\n"` → the text is 21 bytes and the cache keys on `st_size`, so a 20-byte rewrite would be a miss and contradict "still True (remembered)" → used `b"x" * (len(first) - 1) + b"\n"` (same size, mtime restored); reviewer accepted (plan's byte count was wrong).
- UP7: step 1 stops `SlurmProbe._processes()` calling `running_orca_cwds`, which `test_slurm_names_what_the_login_node_cannot_see` patched → that test failed → moved its injection to `liveness._orca_entries` (same entry shape), assertions and expected values unchanged; reviewer accepted. `tests/test_orcamon.py` was outside the task's Files list.

## Log

- 2026-10-05T08:36Z — UP1 DONE (ef21621), round 1 PASS. Reviewer accepted the picks-aware `action_more`/`action_less` deviation; both suites 0 failure(s).
- 2026-10-05T08:45Z — UP2 DONE (3ca595b), round 1 PASS. Panel regrouped to jobs/chart/app/geometry · view/geometry · picks (89×21), README keys rewritten, grep acceptance clean; both suites 0 failure(s).
- 2026-10-05T08:54Z — UP3 DONE (99f5846), round 1 PASS. Theme picker (`T`), `tui/settings.py`, saved theme applied at start, `XDG_CONFIG_HOME` scratch dir in tests, CLAUDE.md sentence; both suites 0 failure(s).
- 2026-10-05T09:01Z — UP4 DONE (fd2d201), round 1 PASS. Theme palette applied to statuses, folders, summary and the chart dot; re-theme on `theme_changed_signal`; reviewer accepted the one named-test edit forced by removing `SELECTION_COLOR`; both suites 0 failure(s).
- 2026-10-05T09:09Z — UP5 DONE (1542991), round 1 PASS. `View.background`, pixel/text renderers follow it, magenta group hue, light-theme greys; monitor 484 / orcamon 655, 0 failure(s).
- 2026-10-05T09:19Z — UP6 DONE (9a12ceb), round 1 PASS. Cache saved after the first full scan, at unmount and on SIGHUP/SIGTERM; reviewer accepted the import-level `XDG_CACHE_HOME`; monitor 484 / orcamon 660, 0 failure(s).
- 2026-10-05T09:28Z — UP7 DONE (9cf5b58), round 1 PASS. One process-table read per liveness snapshot, suffix tuple for candidate logs, memoized input probes; reviewer accepted the 21-byte input correction and the `test_slurm_names...` injection move; monitor 490 / orcamon 660, 0 failure(s).
- 2026-10-05T09:33Z — UP8 DONE (73dbf06), round 1 PASS. README names the theme picker, its settings file and all four cache write points; monitor 490 / orcamon 661, 0 failure(s). All tasks UP1–UP8 DONE.

## Backlog

- UP1: with 2–4 atoms picked and no preview, `+`/`-` start or step a value preview, so zoom is unavailable by key until the picks are cleared with `esc` (from the accepted gate deviation). A later task could add a dedicated zoom key or fix the gate.
- UP1: `action_nudge_up`/`action_nudge_down` and their `nudge_*` methods are no longer bound (kept per the task).
- UP1: README key text (`README.md:204–220`, `:527–530`) still describes the old keys; UP2 covers it. (Resolved by UP2.)
- UP2: the `KeysPanel` docstring and other comments still say `(D6)`; outside UP2's scope.
- UP3: `settings.save()` has `except BaseException: os.unlink(tmp)`, which could itself raise on an error path; cosmetic.
- UP3: the commit's `Co-Authored-By` line names DeepSeek rather than the session's attribution line; cosmetic.
- UP4: no test shows the chart dot changing colour after a theme switch; `_retheme` clearing the chart `_signature` is unverified by a test.
- UP6: the SIGHUP subprocess check cannot show that `_hang_up` itself saved, since the first-scan save already writes the entry; a stronger test would stub the first-scan save.
- UP6: `_first_save_done` is set only after `save_cache()` returns, so an exception inside it would retry every scan; harmless and matches the plan.
- UP7: `running_orca_stems` now has no callers in `src/` or tests; remove or keep it in a later cleanup.
- UP8: the test's `shift+arrows` check was already satisfied at base (README:216), so only `settings.json` and `SIGHUP` guard new text; matches what the task asked for.
