# The agent workflow around a job (WF1–WF12) — Progress

Plan: `docs/plans/PLAN_ORCAMON_AGENT_WORKFLOW.md`. Branch `master` from `master` (`bc7130e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| WF1 orcamon files | DONE | ff2c87a | 1 | reviewer: test_monitor 424 pass/0 fail, test_orcamon 535 pass/0 fail; accepted deviation: plan's 534 arithmetic off by one (the required `orcamon files JOB` fenced skill example is executed by `test_the_skill_examples_run`), so WF2–WF12 plan counts are +1 |
| WF2 tail --grep whole log | DONE | ba1c269 | 1 | reviewer: test_monitor 424 pass/0 fail, test_orcamon 537 pass/0 fail; accepted deviation: test adds `--no-cache` (keeps it out of the caller's cache) |
| WF3 input setup facts | DONE | 2ada0df | 1 | reviewer: test_monitor 424 pass/0 fail, test_orcamon 543 pass/0 fail (plan's 542 + accepted +1 shift); no deviations |
| WF4 incomplete Hessian flag | DONE | 1baf565 | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 543 pass/0 fail; accepted deviation: `hessian_incomplete: bool = False` in the defaulted tail (five tests build `JobReport` by keyword; a non-default field would be a TypeError) |
| WF5 orcamon derive | DONE | 2247e90 | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 547 pass/0 fail (plan's 546 + accepted +1 shift); no deviations |
| WF6 check Hessian and cost | DONE | 5ee781e | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 552 pass/0 fail (plan's 551 + accepted +1 shift); no new deviation |
| WF7 recorded-pid liveness | DONE | 5db2b57 | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 557 pass/0 fail (plan's 556 + accepted +1 shift); status.py untouched |
| WF8 orcamon clean | DONE | d750a22 | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 562 pass/0 fail (plan's 561 + accepted +1 shift); accepted deviation: test adds `--no-cache` |
| WF9 drop the command palette | DONE | 7d40fcd | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 564 pass/0 fail (plan's 563 + accepted +1 shift); no deviations |
| WF10 derive --replace | DONE | f7494da | 1 | reviewer: test_monitor 427 pass/0 fail (one flaky CPU-timing run), test_orcamon 570 pass/0 fail (plan's 569 + accepted +1 shift); accepted deviation: in-place quoted-file warning reworded |
| WF11 edit --replace | DONE | 998a213 | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 573 pass/0 fail (plan's 572 + accepted +1 shift); accepted deviations: assertion (3) checks the single `!` line not "starts with" (WF10 prepends provenance), `_orca_only` also guards `--replace` |
| WF12 derive --inhess | DONE | 227a91d | 1 | reviewer: test_monitor 427 pass/0 fail, test_orcamon 578 pass/0 fail (plan's 577 + accepted +1 shift); no deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (424 pass) | 0 failure(s) (530 pass) |
| final (WF12) | 0 failure(s) (427 pass) | 0 failure(s) (578 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- Plan said `test_orcamon` rises to 534 after WF1 → measured 535, because the plan's own step 6 puts `orcamon files JOB` in a fenced skill block and `test_the_skill_examples_run` executes it (one extra `pass`) → design unchanged; reviewer PASS accepted and directed a +1 shift for WF2–WF12 (WF1 535, WF2 537, WF3 543, WF4 543, WF5 547, WF6 552, WF7 557, WF8 562, WF9 564, WF10 570, WF11 573, WF12 578).
- WF2/WF8 test argv omitted `--no-cache` in the plan → the committed tests pass it, matching the sibling direct-tempfile tests and avoiding cache writes → reviewer PASS accepted both.
- WF4 plan put `hessian_incomplete` among the non-default `JobReport` fields → five existing tests construct `JobReport(...)` by keyword without it, so a non-default field would raise `TypeError` and force forbidden test edits → declared `hessian_incomplete: bool = False` in the defaulted tail; `to_dict` carries it and the key-set test passes → reviewer PASS accepted.
- WF10 plan said reuse `write_draft`'s quoted-file warning verbatim → its "not in the draft" wording is false in place (nothing is copied away) → `write_replace` keeps the scan with "beside the input and not backed up" → reviewer PASS accepted.
- WF11 plan's assertion (3) said `job.inp` "starts with" the original `!` line → WF10's `write_replace` prepends `# orcamon replace:` provenance, so that literal cannot hold → the test checks instead that the file still holds exactly the original `!` line (the stated intent) → reviewer PASS accepted.
- WF11 plan's step 2 did not name `_orca_only` for the replace branch → it was applied to `args.replace` too, matching `cmd_derive` → reviewer PASS accepted.

## Log

- 2026-10-04T20:13:20Z WF1 DONE (ff2c87a), review PASS round 1; all 8 plan counts from WF2 on are +1 (535 measured vs 534 expected).
- 2026-10-04T20:18:36Z WF2 DONE (ba1c269), review PASS round 1; test_orcamon 537 (expected 536 + the +1 shift), test_monitor 424.
- 2026-10-04T20:24:47Z WF3 DONE (2ada0df), review PASS round 1; test_orcamon 543 (expected 542 + the +1 shift), test_monitor 424.
- 2026-10-04T20:33:29Z WF4 DONE (1baf565), review PASS round 1; test_monitor 427 (+3), test_orcamon 543 (unchanged, +1 shift).
- 2026-10-04T20:38:52Z WF5 DONE (2247e90), review PASS round 1; test_orcamon 547 (expected 546 + the +1 shift), test_monitor 427.
- 2026-10-04T20:56:36Z WF6 DONE (5ee781e), review PASS round 1; test_orcamon 552 (expected 551 + the +1 shift), test_monitor 427.
- 2026-10-04T21:03:40Z WF7 DONE (5db2b57), review PASS round 1; test_orcamon 557 (expected 556 + the +1 shift), test_monitor 427.
- 2026-10-04T21:09:36Z WF8 DONE (d750a22), review PASS round 1; test_orcamon 562 (expected 561 + the +1 shift), test_monitor 427.
- 2026-10-04T21:19:09Z WF9 DONE (7d40fcd), review PASS round 1; test_orcamon 564 (expected 563 + the +1 shift), test_monitor 427.
- 2026-10-04T21:28:40Z WF10 DONE (f7494da), review PASS round 1; test_orcamon 570 (expected 569 + the +1 shift), test_monitor 427 (one CPU-timing flake).
- 2026-10-04T21:38:37Z WF11 DONE (998a213), review PASS round 1; test_orcamon 573 (expected 572 + the +1 shift), test_monitor 427 (a TUI text flake on one reviewer run).
- 2026-10-04T21:49:15Z WF12 DONE (227a91d), review PASS round 1; test_orcamon 578 (expected 577 + the +1 shift), test_monitor 427. All 12 tasks DONE.

## Backlog

- `files` help string says "counts, bytes and the newest" but the command reports no newest file (verbatim from plan); reword or add it in a later task.
- Plan's expected `test_orcamon` counts for WF2–WF12 need +1 (WF1 measured 535 vs 534).
- `human_bytes(1048575)` renders `1024.0 kB` instead of `1.0 MB` (cosmetic).
- `README.md:1336` still prints the old "among the last 2000" `--grep` help (deferred to the README follow-up).
- `docs/plans/PLAN_ORCAMON.md:549` describes the old 2000-line window (historical plan document).
- WF3 `frozen     1 atoms: 5` reads awkwardly for a single atom (wording fixed by the plan).
- WF5's SKILL.md derive paragraph sits inside the `edit` flag material in `## Changing a geometry`; a short separate section would read better.
- WF6 `seed_hessian_displacements`/`final_hessian_displacements` are initialised before the `if atoms:` block that sets them (style only).
- WF6: `check_input` is shared by `cmd_run`, so a run now also refuses an input whose quoted Hessian is missing (a direct consequence of the plan).
- WF7 `write_pidfile` is not atomic (`write_text`); `read_pidfile` treats a half-written file as absent (harmless).
- WF8 `clean` is not in `REMOTE_REFUSED`, so on a `--root HOST:PATH` mirror it would delete only the local mirror's scratch; `derive` (WF5) has the same gap.
- WF8's prefix rule (`<stem>_*` in a scratch family) can match a sibling job's final wavefunction in the same directory when its stem begins with `<stem>_` (stem `opt` matches `opt_ts.gbw`) — follows D9 as written; a user decision on tightening is worthwhile.
- The `test_monitor.py` CPU-time render check ("140 atoms at 940x900 in under 250 ms") is flaky under CPU load (failed once in three reviewer runs); run the suite alone.
- WF10 `write_replace` has no atom-count check like `write_draft`'s "geometry has N atoms but the system has n", so a partial-system point could overwrite the seed.
- WF10 a `* xyzfile` naming a missing file is created by a replace with no backup (the plan only backs up "when it exists").
- WF10 if the input write fails after the geometry write, the seed geometry is already overwritten (the `.bak` copies exist, so nothing is lost).
- TUI test `test_w_asks_for_the_keywords` crashed once with `NoMatches: No nodes match '#geometry'` (passed on reruns) — timing flake worth a separate task.
- WF11 `edit --replace` JSON has no `next` field for `--rerun`, unlike `derive --replace` (the plan fixes it that way).
- WF12 `write_replace`'s quoted-name warning still names a source `InHessName` file that `--inhess` removed (plan step 2 asked for the skip only in `write_draft`).
- WF12 test passes the second derive's source as `"opt_done"`, not an absolute path (resolves through `--root`; no effect).
