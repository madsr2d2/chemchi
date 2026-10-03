# orcamon — the TUI: picking, tree, pop-ups, key panel — Progress

Plan: `docs/plans/PLAN_ORCAMON_TUI_UX.md`. Branch `master` from `master` (`e121c72`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| UX1 README/skill paragraph placement | DONE | 13ec2ed | 1 | 290/374 pass, 0 failure(s); reviewer accepted wrap width unstated (README 79, SKILL 78 cols) |
| UX2 angle near misses | DONE | fc06d00 | 1 | 292/374 pass, 0 failure(s); all hand-derived values held, no deviation |
| UX3 bond cache for nudges | DONE | 5ecaa41 | 1 | 293/375 pass, 0 failure(s); manual second pair 127.8–138.2 ms (<150 ms bar held); reviewer accepted no plan text for the new `_value_entered` refusal and the ≈214 ms baseline not reproducing |
| UX4 pop-ups hide the picture | DONE | 04f4f67 | 1 | 293/379 pass, 0 failure(s); 4 new checks pass; herdr hide/show path untested (backlog) |
| UX5 d goes, escape clears | DONE | bcd4ef6 | 1 | 293/382 pass, 0 failure(s); 3 new checks pass; README `d` line left for UX10 (backlog) |
| UX6 pick what is drawn | DONE | b75c5aa | 1 | 298/384 pass, 0 failure(s); 5+2 new checks pass; `pilot.click` needed the content offset (reported); foreign user commit 6cd9ab1 (LANDSCAPE.md) sat under the task commit, not reviewed |
| UX7 tree rows | DONE | 29af552 | 1 | 306/384 pass, 0 failure(s); 8 checks pass; stdlib-only imports confirmed |
| UX8 the job tree | DONE | 1a2a4f0, 12dc2c0 | 2 | 306/394 pass, 0 failure(s); round 1 REVISE (fold reset selected_label), fixed Option A + regression test accepted; test_orcamon +1 over plan (393→394) |
| UX9 the ? key panel | DONE | e28c041 | 1 | 306/397 pass, 0 failure(s); 3 checks pass; reviewer accepted VerticalScroll, Static.content, event.stop(), Footer CSS removal; pre-existing `#summary` teardown flake noted |
| UX10 README and skill | DONE | 8a1abe0 | 1 | 306/397 pass, 0 failure(s); greps pass; reviewer accepted dropping the duplicate `escape` clause; render timing test flaked once under load (relaxed on rerun) |
| UX11 the person tries it | DONE | f67ae41 | 1 | Human gate: the person tried the TUI and answered all four gate questions with the defaults (`yes` / `yes` / `yes` / nothing); no non-default answers, so no backlog. Files: the progress file only. |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) |
| UX1 | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) |
| UX2 | 292 pass, 0 failure(s) | 374 pass, 0 failure(s) |
| UX3 | 293 pass, 0 failure(s) | 375 pass, 0 failure(s) |
| UX4 | 293 pass, 0 failure(s) | 379 pass, 0 failure(s) |
| UX5 | 293 pass, 0 failure(s) | 382 pass, 0 failure(s) |
| UX6 | 298 pass, 0 failure(s) | 384 pass, 0 failure(s) |
| UX7 | 306 pass, 0 failure(s) | 384 pass, 0 failure(s) |
| UX8 | 306 pass, 0 failure(s) | 394 pass, 0 failure(s) |
| UX9 | 306 pass, 0 failure(s) | 397 pass, 0 failure(s) |
| UX10 | 306 pass, 0 failure(s) | 397 pass, 0 failure(s) |

## Gates

### UX11 — the person tries it (2026-10-03)

The person used the TUI on their own tree and answered the four gate questions. Reply, verbatim: `yes`.

1. Does a click pick the atom you aimed at, front first? **yes** (default).
2. Are the pop-ups readable over the picture, and does the picture come back after? **yes** (default).
3. Is the tree's start state (open where something needs a look) right, and are the keys right? **yes** (default).
4. Anything else? **nothing** (default).

No non-default answer, so nothing is added to the `## Backlog` from this gate.

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-02T22:38Z UX1 DONE in 13ec2ed (1 round). Reviewer PASS; tests 290/374 pass, 0 failure(s).
- 2026-10-02T22:42Z UX2 DONE in fc06d00 (1 round). Reviewer PASS; tests 292/374 pass, 0 failure(s).
- 2026-10-02T22:49Z UX3 DONE in 5ecaa41 (1 round). Reviewer PASS; tests 293/375 pass, 0 failure(s); 2 backlog items recorded.
- 2026-10-02T22:56Z UX4 DONE in 04f4f67 (1 round). Reviewer PASS; tests 293/379 pass, 0 failure(s).
- 2026-10-02T23:00Z UX5 DONE in bcd4ef6 (1 round). Reviewer PASS; tests 293/382 pass, 0 failure(s).
- 2026-10-02T23:09Z UX6 DONE in b75c5aa (1 round). Reviewer PASS; tests 298/384 pass, 0 failure(s). Environment: an unrelated user commit 6cd9ab1 (`LANDSCAPE.md` only, author madsr2d2, 23:04:39Z) landed on master under the task commit; the review was scoped to b75c5aa and the reviewer was told to ignore it.
- 2026-10-02T23:09Z NOTE: a second writer (the user `madsr2d2`) committed to master during UX6, so this checkout was not exclusive. The loop continued with the foreign commit excluded from review; if it recurs, the run should stop.
- 2026-10-02T23:14Z UX7 DONE in 29af552 (1 round). Reviewer PASS; tests 306/384 pass, 0 failure(s).
- 2026-10-02T23:24Z UX8 round 1 REVISE: fold/discovery rebuild let a transient row-0 highlight reset `selected_label`. 
- 2026-10-02T23:29Z UX8 DONE in 1a2a4f0 + 12dc2c0 (2 rounds). Reviewer PASS; tests 306/394 pass, 0 failure(s). Accepted deviation: one extra regression test (`test_a_fold_keeps_the_last_job_selected`) the reviewer requested, so test_orcamon is 394, one above the plan's 393. Later tasks' plan counts are therefore +1.
- 2026-10-02T23:29Z NOTE for later tasks: actual base counts are test_monitor 306, test_orcamon 394. UX9/UX10 expected ends become 397/397 rather than the plan's 396/396.
- 2026-10-02T23:40Z UX9 DONE in e28c041 (1 round). Reviewer PASS; tests 306/397 pass, 0 failure(s); NO tests added, so UX10's expected end stays 306/397 (plan says 396).
- 2026-10-02T23:40Z UX9 note: implementer also removed the dead `Screen.maximized Footer { display: none; }` CSS rule; reviewer accepted. The implementer observed a pre-existing `NoMatches '#summary'` teardown flake once in 4 full runs; both reviewer runs were clean.
- 2026-10-02T23:47Z UX10 DONE in 8a1abe0 (1 round). Reviewer PASS; tests 306/397 pass, 0 failure(s). Reviewer's first two monitor runs hit the 250 ms render timing test (295.1 ms) under load, then passed on rerun; README/skill-only change, not the diff.
- 2026-10-03T09:14Z UX11 DONE in f67ae41 (human gate). The person used the TUI and answered all four gate questions with the defaults; no non-default answers, so no new backlog. No code changed; the task's only file is the progress file.

## Backlog

- UX3 reviewer: `app.py` `_value_entered` refuses with a notice when a live job parses a new point while the prompt is open; the old code re-resolved the geometry at answer time. Consider previewing the stored `base` in that case.
- UX3 reviewer: there is no test for the new stale-context refusal path in `_value_entered`.
- UX4 reviewer: the Herdr `_hide_image` and `_show_image` paths have no test (only kitty is driven under `run_test`, as the plan specified).
- UX5 reviewer: `README.md:157` still says "`d` shows distances" — to be updated in UX10.
- UX6 reviewer: `_push` does not clear `_pick_map` when the atom list is empty, or when it returns early on a stale or covered frame; the `is`/view guard in `on_click` makes this harmless today.
- UX7 reviewer: `folders()` and `ancestors()` re-build the trie on every call; consider caching if the job list grows large.
- UX8 reviewer: update the plan's UX8 acceptance count from 393 to 394 (plan is immutable; recorded here instead). The TUI `JobTree` reaches into `self.app._rows`, a private attribute; works but couples the widget to the app. `test_the_tui_runs_headless` keeps an unused `table = app.query_one("#job_table")` local, which the task forbids changing.
- UX9 reviewer: the `Coalescer._fire`/`_render_detail` teardown race can raise `NoMatches` after `run_test` empties the default screen; guard it in a later task.
- UX10 reviewer: the `140 atoms at 940x900 in under 250 ms` timing test in `tests/test_monitor.py` fails intermittently under load (295–310 ms vs the 250 ms limit); consider a looser bound or a retry.
