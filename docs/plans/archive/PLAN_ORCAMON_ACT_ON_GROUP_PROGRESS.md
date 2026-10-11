# Act on a group (AG1–AG10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP.md`. Branch `master` from `master` (`ab57e5c`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AG1 rigid group move | DONE | 2a4044e | 1 | reviewer PASS; monitor 444 pass/0 fail, orcamon 592 pass/0 fail |
| AG2 edit --move-group | DONE | 283760c | 1 | reviewer PASS; monitor 444 pass/0 fail, orcamon 603 pass/0 fail |
| AG3 TUI move preview | DONE | ecf7f63, 4ed1185 | 2 | reviewer PASS; round 1 REVISE: group-move target leaked into `e` prompt, fixed; monitor 444 pass/0 fail, orcamon 610 pass/0 fail |
| AG4 rewrite QMAtoms | DONE | 8c890f4 | 1 | reviewer PASS; monitor 451 pass/0 fail, orcamon 610 pass/0 fail |
| AG5 derive QMAtoms flags | DONE | d7b5997 | 1 | reviewer PASS, accepted `_requested_point` moving before `--replace` checks; monitor 451 pass/0 fail, orcamon 617 pass/0 fail |
| AG6 QM boundary and parity checks | DONE | ca6a816 | 1 | reviewer PASS; monitor 451 pass/0 fail (reviewer saw one unrelated flaky timing failure), orcamon 624 pass/0 fail |
| AG7 parse Mayer bond orders | DONE | 8472ca4 | 1 | reviewer PASS; monitor 457 pass/0 fail, orcamon 624 pass/0 fail |
| AG8 map and classify bond orders | DONE | a207ba1 | 1 | reviewer PASS; monitor 472 pass/0 fail, orcamon 624 pass/0 fail |
| AG9 bond orders in connectivity and select | DONE | a021596 | 1 | reviewer PASS, accepted 2 deviations (wbo named `<stem>.wbo`, select cut dict gained `bond_order: None`); monitor 472 pass/0 fail, orcamon 631 pass/0 fail |
| AG10 README and skill | DONE | d6794b1 | 1 | reviewer PASS, accepted regenerating the stale top `--help` block; monitor 472 pass/0 fail, orcamon 633 pass/0 fail |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (432 pass) | 0 failure(s) (592 pass) |
| after AG1 | 0 failure(s) (444 pass) | 0 failure(s) (592 pass) |
| after AG2 | 0 failure(s) (444 pass) | 0 failure(s) (603 pass) |
| after AG3 | 0 failure(s) (444 pass) | 0 failure(s) (610 pass) |
| after AG4 | 0 failure(s) (451 pass) | 0 failure(s) (610 pass) |
| after AG5 | 0 failure(s) (451 pass) | 0 failure(s) (617 pass) |
| after AG6 | 0 failure(s) (451 pass) | 0 failure(s) (624 pass) |
| after AG7 | 0 failure(s) (457 pass) | 0 failure(s) (624 pass) |
| after AG8 | 0 failure(s) (472 pass) | 0 failure(s) (624 pass) |
| after AG9 | 0 failure(s) (472 pass) | 0 failure(s) (631 pass) |
| after AG10 | 0 failure(s) (472 pass) | 0 failure(s) (633 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- AG5: the plan says "resolve `point` once, before the branch" → `_requested_point` now runs before the `--replace` `--yes`/running-job checks → only error precedence for a geometry-less job changes; reviewer accepted, all existing derive tests pass.
- AG9: plan says the test writes `xtb_slurm/wbo` → AG8's `for_point` reads `<stem>.wbo`, so a discovered run opens `slurm-7.wbo` → test writes `xtb_slurm/slurm-7.wbo`; acceptance values unchanged, reviewer reproduced and accepted.
- AG9: plan says existing select tests pass unchanged, but D11 adds `bond_order` to every cut → the exact cut-dict equality in `test_select_builds_a_group_step_by_step` gained `"bond_order": None` (title reworded); equality still exact, reviewer accepted.
- AG10: plan step 3 names only the `edit`/`derive` help blocks → the top `orcamon --help` block was stale by AG2's edit-description line and was regenerated too → matches `COLUMNS=90` output, reviewer accepted. (README/SKILL `check` paragraphs also corrected to name `qm_parity`/`qm_boundary_cut`.)

## Log

- 2026-10-05T00:02:10Z — AG1 DONE (2a4044e), 1 round, reviewer PASS: monitor 444 pass/0 fail, orcamon 592 pass/0 fail.
- 2026-10-05T00:10:09Z — AG2 DONE (283760c), 1 round, reviewer PASS: monitor 444 pass/0 fail, orcamon 603 pass/0 fail.
- 2026-10-05T00:26:29Z — AG3 DONE (ecf7f63, 4ed1185), 2 rounds, reviewer PASS: monitor 444 pass/0 fail, orcamon 610 pass/0 fail.
- 2026-10-05T00:35:17Z — AG4 DONE (8c890f4), 1 round, reviewer PASS: monitor 451 pass/0 fail, orcamon 610 pass/0 fail.
- 2026-10-05T00:43:35Z — AG5 DONE (d7b5997), 1 round, reviewer PASS: monitor 451 pass/0 fail, orcamon 617 pass/0 fail.
- 2026-10-05T00:49:40Z — AG6 DONE (ca6a816), 1 round, reviewer PASS: monitor 451 pass/0 fail (one unrelated flaky timing test failed on the reviewer's first run), orcamon 624 pass/0 fail.
- 2026-10-05T00:55:51Z — AG7 DONE (8472ca4), 1 round, reviewer PASS: monitor 457 pass/0 fail, orcamon 624 pass/0 fail.
- 2026-10-05T01:01:46Z — AG8 DONE (a207ba1), 1 round, reviewer PASS: monitor 472 pass/0 fail, orcamon 624 pass/0 fail.
- 2026-10-05T01:10:40Z — AG9 DONE (a021596), 1 round, reviewer PASS: monitor 472 pass/0 fail, orcamon 631 pass/0 fail.
- 2026-10-05T01:19:28Z — AG10 DONE (d6794b1), 1 round, reviewer PASS: monitor 472 pass/0 fail, orcamon 633 pass/0 fail. All AG1–AG10 DONE.

## Backlog

- AG2 reviewer: `until_clear` in `edit` JSON uses `args.until_clear or None`, so `--until-clear 0` reports null (plan says "X or None", so it follows the spec).
- AG2 reviewer: giving both `--by` and `--until-clear` yields "needs --by or --until-clear" (the wording the plan fixes).
- AG3 reviewer: the `w` hint "nothing to write: e or +/- makes a draft first" does not mention `t`.
- AG3 reviewer: `_move_entered` previews on `self.selection` and `self.group` as they are when enter is pressed, not when the prompt opened (harmless; `preview_move` re-resolves against the current pane).
- AG5 reviewer: the `--qm-atoms 0:3` check is titled "warns about no change" but asserts no warning (cosmetic).
- AG6 reviewer: the "140 atoms … under 250 ms" timing assertion in `tests/test_monitor.py` is flaky under load (failed once in two runs).
- AG7 reviewer: a Mayer block still open at end of input is never stored (only a non-pair line commits it); consistent with the task text, noted only.
- AG9 reviewer: `core/bondorders.for_point` names the xtb `wbo` after `job.state.stem` (e.g. `slurm-7`) instead of the parsed namespace, so a real un-namespaced `xtb mol.xyz > slurm-7.out` run never finds its plain `wbo`. AG8's convention; worth a follow-up fix in `bondorders.py` with AG8's stem test updated.
- AG10 reviewer: the README/SKILL `check` paragraphs were edited to drop the now-false "does not check the QM region's electrons" sentence (correct, but not in the task text).
