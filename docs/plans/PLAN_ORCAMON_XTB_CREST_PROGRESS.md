# orcamon — xtb and CREST runs are jobs too — Progress

Plan: `docs/plans/PLAN_ORCAMON_XTB_CREST.md`. Branch `master` from `master` (`b5ade0e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| XC1 program and log on the state | DONE | b3d460f | 1 | monitor 322/0, orcamon 416/0; no deviations |
| XC2 JobRef and Job carry them | DONE | 5dbb108 | 1 | monitor 322/0, orcamon 419/0; deviation: also converted the fifth Job build site `cmd_wait` to `from_ref` (accepted) |
| XC3 xtb log parser | DONE | 626c94d | 1 | monitor 332/0, orcamon 419/0; no deviations |
| XC4 CREST log parser | DONE | 432b437 | 1 | monitor 340/0, orcamon 419/0; no deviations |
| XC5 runs in a directory | DONE | bc1ae19 | 1 | monitor 340/0, orcamon 429/0; no deviations |
| XC6 discovery, labels, resolve | DONE | 5e7d81c | 1 | monitor 340/0, orcamon 437/0; no deviations |
| XC7 identity from the command line | DONE | d2e6a5e | 1 | monitor 347/0, orcamon 437/0; no deviations |
| XC8 status, flags, geometry | DONE | 6a48197 | 1 | monitor 347/0, orcamon 444/0; deviation accepted: plan's `test_the_irc_says_where_it_is` is really `test_the_irc_is_summarised_and_flagged` (passes unchanged) |
| XC9 xtb and crest processes | DONE | 0c01fbb | 1 | monitor 347/0, orcamon 449/0; no deviations |
| XC10 report schema 2 | DONE | 1707a20 | 1 | monitor 354/0, orcamon 449/0; named test change to `test_report_keys_are_stable` as specified; no deviations |
| XC11 CREST ensemble as a path | DONE | 24be8bb | 1 | monitor 354/0, orcamon 455/0; 3 deviations accepted: updated 2 stale `--point` message substrings, skip "energies are…" label for ensemble, module-level `PATH_MODES` |
| XC12 ORCA-only commands refuse | DONE | be54c71 | 1 | monitor 354/0, orcamon 461/0; no deviations |
| XC13 README and skill | DONE | 3d4e836 | 1 | monitor 354/0, orcamon 463/0; no deviations |
| XC14 the person tries it | DONE | e483f53 | 1 | person accepted all four defaults; only the progress file changed; monitor 354/0, orcamon 463/0 |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |
| XC1 | 322 pass, 0 failure(s) | 416 pass, 0 failure(s) |
| XC2 | 322 pass, 0 failure(s) | 419 pass, 0 failure(s) |
| XC3 | 332 pass, 0 failure(s) | 419 pass, 0 failure(s) |
| XC4 | 340 pass, 0 failure(s) | 419 pass, 0 failure(s) |
| XC5 | 340 pass, 0 failure(s) | 429 pass, 0 failure(s) |
| XC6 | 340 pass, 0 failure(s) | 437 pass, 0 failure(s) |
| XC7 | 347 pass, 0 failure(s) | 437 pass, 0 failure(s) |
| XC8 | 347 pass, 0 failure(s) | 444 pass, 0 failure(s) |
| XC9 | 347 pass, 0 failure(s) | 449 pass, 0 failure(s) |
| XC10 | 354 pass, 0 failure(s) | 449 pass, 0 failure(s) |
| XC11 | 354 pass, 0 failure(s) | 455 pass, 0 failure(s) |
| XC12 | 354 pass, 0 failure(s) | 461 pass, 0 failure(s) |
| XC13 | 354 pass, 0 failure(s) | 463 pass, 0 failure(s) |
| XC14 | 354 pass, 0 failure(s) | 463 pass, 0 failure(s) |

## Gates

### XC14 — the person tries it

Plan gate (verbatim): the person runs, from `/home/madsr2d2/dev/orcamon`:
`XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/orcamon --root <their tree> --liveness process ls`
`HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_xc/xdg XDG_STATE_HOME=/tmp/orcamon_xc/state .venv/bin/orcamon tui <their tree>`

User reply (verbatim): `accepted` — the four proposed defaults are accepted.

The four answers:
1. Does `ls` list each xtb and CREST run once, with the status you expect? Default: yes. **Answer: yes.**
2. Does a finished CREST run's chart show its conformers, and does scrubbing walk them? Default: yes. **Answer: yes.**
3. Is anything listed that is not a job, or missing that is? Default: no. **Answer: no.**
4. Anything else? Default: nothing. **Answer: nothing.**

No non-default answer, so nothing was added to `## Backlog`.

## Deviations (plan said → evidence → what was done)

- XC2 → a fifth `Job(ref.path, ...)` build site existed in `cmd_wait` → converted it to `Job.from_ref` (ORCA-identical).
- XC8 → plan names `test_the_irc_says_where_it_is` → the real test is `test_the_irc_is_summarised_and_flagged`; it passes unchanged.
- XC8 → plan's `f"{ns}.xtbopt.xyz"`/`"xtbopt.xyz"` read as one name selected by namespace (xtb writes only one) → implemented that way.
- XC11 → required new `_path_point` message broke two tests asserting the old substring → updated only those two substrings; exit codes and the rest unchanged.
- XC11 → acceptance needs the text footer last, but the `energies are the … total` label line printed after it → the label line is skipped for `ensemble` only; IRC/NEB output unchanged.
- XC11 → bare `PATH_MODES` needs module scope → defined at module level just above `ConvergencePlot`; behaviour identical.

## Log

- 2026-10-03T23:12:10Z XC1 DONE (b3d460f), reviewed PASS round 1: monitor 322 pass/0 failure(s), orcamon 416 pass/0 failure(s); no deviations.
- 2026-10-03T23:19:00Z XC2 DONE (5dbb108), reviewed PASS round 1: monitor 322 pass/0 failure(s), orcamon 419 pass/0 failure(s); deviation accepted: `cmd_wait` also moved to `Job.from_ref`.
- 2026-10-03T23:26:10Z XC3 DONE (626c94d), reviewed PASS round 1: monitor 332 pass/0 failure(s), orcamon 419 pass/0 failure(s); no deviations.
- 2026-10-03T23:32:38Z XC4 DONE (432b437), reviewed PASS round 1: monitor 340 pass/0 failure(s), orcamon 419 pass/0 failure(s); no deviations.
- 2026-10-03T23:40:14Z XC5 DONE (bc1ae19), reviewed PASS round 1: monitor 340 pass/0 failure(s), orcamon 429 pass/0 failure(s); no deviations.
- 2026-10-03T23:46:45Z XC6 DONE (5e7d81c), reviewed PASS round 1: monitor 340 pass/0 failure(s), orcamon 437 pass/0 failure(s); no deviations.
- 2026-10-03T23:53:29Z XC7 DONE (d2e6a5e), reviewed PASS round 1: monitor 347 pass/0 failure(s), orcamon 437 pass/0 failure(s); no deviations.
- 2026-10-04T00:01:13Z XC8 DONE (6a48197), reviewed PASS round 1: monitor 347 pass/0 failure(s), orcamon 444 pass/0 failure(s); deviations accepted: plan's `test_the_irc_says_where_it_is` is `test_the_irc_is_summarised_and_flagged` (unchanged), namespaced xtb geometry name chosen by namespace.
- 2026-10-04T00:07:53Z XC9 DONE (0c01fbb), reviewed PASS round 1: monitor 347 pass/0 failure(s), orcamon 449 pass/0 failure(s); no deviations.
- 2026-10-04T00:15:12Z XC10 DONE (1707a20), reviewed PASS round 1: monitor 354 pass/0 failure(s), orcamon 449 pass/0 failure(s); named change to `test_report_keys_are_stable` as specified.
- 2026-10-04T00:24:50Z XC11 DONE (24be8bb), reviewed PASS round 1: monitor 354 pass/0 failure(s), orcamon 455 pass/0 failure(s); 3 deviations accepted (2 stale `--point` message substrings updated, ensemble label line skipped so the footer is last, `PATH_MODES` at module scope).
- 2026-10-04T00:34:00Z XC12 DONE (be54c71), reviewed PASS round 1: monitor 354 pass/0 failure(s), orcamon 461 pass/0 failure(s); no deviations.
- 2026-10-04T00:40:58Z XC13 DONE (3d4e836), reviewed PASS round 1: monitor 354 pass/0 failure(s), orcamon 463 pass/0 failure(s); no deviations.
- 2026-10-04T08:30:42Z XC14 DONE (e483f53), human gate accepted all four defaults, reviewed PASS round 1: only the progress file changed; monitor 354 pass/0 failure(s), orcamon 463 pass/0 failure(s).

## Backlog

- `cmd_run` (`commands.py:973-1018`) still uses `job.out_path` unguarded; ORCA-only, and XC12 refuses other programs.
- `inputcheck.py:61` and `draft.py` still use `inp_path` directly; ORCA-only paths.
- XC3: a frequency block still open at the end of a truncated xtb log is never finalized (matches the spec as written).
- XC5: a launch-script coordinate like `../x.xyz` or `sub/x.xyz` passes the "existing file in the directory" check (loose but harmless).
- XC5: `--namespace=foo` (equals form) is not parsed; the plan only specifies the token after `--namespace`.
- XC6: `refs_in` lists a directory twice (once directly, once via `stems_in`); negligible cost.
- XC6: docstring wrap in `resolve.py` (lines 3–6) is uneven; cosmetic.
- XC7: helpers `_tokens`/`_value_after`/`_int_value_after`/`_file_int`/`_INTEGER_RE` are duplicated across `xtblog.py` and `crestlog.py`; could be shared later.
- XC7: xtb `--metaopt` never reads an optimization level after it (the plan specified levels only for `--opt`, `--ohess`, `--omd`).
- XC8: `no_log_status` and `compute_status` duplicate the alive/queued unpacking; fine for now.
- XC8: implementer's first commit message was mangled and re-committed after a soft reset of its own in-progress commit; final history is one clean commit.
- XC9: `ProcessProbe.snapshot`/`SlurmProbe._processes` read the process table up to three times; an exit between reads yields `programs=None` (lenient, answers for all). A single read would be cleaner.
- XC10: `paths.path_summary`'s crest branch reads `state.conformer_count` directly while `build_report` uses `getattr`; safe because the branch only runs for crest.
- XC11: existing TUI tests build `MonitorApp` with caching on but without an isolated `XDG_CACHE_HOME`, so they can touch `~/.cache/orcamon`; pre-existing, the new TUI test isolates its cache.
- XC13: README gained two external documentation links (xtb, CREST docs); harmless but not asked for.
- XC14: the plan's verification table still says "Expected now" 316 / 416 passes; the real final counts are 354 / 463.
