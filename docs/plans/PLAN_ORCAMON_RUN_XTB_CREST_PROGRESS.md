# orcamon — write, check, run and stop xtb and CREST jobs — Progress

Plan: `docs/plans/PLAN_ORCAMON_RUN_XTB_CREST.md`. Branch `master` from `master` (`7f6db4e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RX1 a job file is a job | DONE | bdb0388 | 1 | reviewer PASS; 493/770, 0 failure(s); no deviations |
| RX2 check an xtb or CREST job | DONE | 81d07b6 | 1 | reviewer PASS; 493/774, 0 failure(s); no deviations |
| RX3 derive --xtb/--crest, --hold | DONE | 2977b2f | 1 | reviewer PASS; 493/780, 0 failure(s); 2 deviations accepted (argparse join; --hold-force default) |
| RX4 finding, starting, stopping | DONE | 1d972a5 | 1 | reviewer PASS; 493/784, 0 failure(s); 1 deviation accepted (program_pids matches coordinate in any arg) |
| RX5 run and stop | DONE | 152c488 | 1 | reviewer PASS; 493/791, 0 failure(s); 2 deviations accepted (in-place test edit; --help wording) |
| RX6 README and skill | DONE | 8019010 | 1 | reviewer PASS; 493/793, 0 failure(s); no deviations |
| RX7 the person runs it | DONE | e6d286a | 1 | gate answers in `## Gates`; reviewer PASS; builds nothing, sole change the progress file |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 766 pass, 0 failure(s) |
| RX1 | 493 pass, 0 failure(s) | 770 pass, 0 failure(s) |
| RX2 | 493 pass, 0 failure(s) | 774 pass, 0 failure(s) |
| RX3 | 493 pass, 0 failure(s) | 780 pass, 0 failure(s) |
| RX4 | 493 pass, 0 failure(s) | 784 pass, 0 failure(s) |
| RX5 | 493 pass, 0 failure(s) | 791 pass, 0 failure(s) |
| RX6 | 493 pass, 0 failure(s) | 793 pass, 0 failure(s) |
| RX7 | 493 pass, 0 failure(s) | 793 pass, 0 failure(s) |

## Gates

RX7 gate, answered 2026-10-06 (the user's words verbatim): "I diod the checks. Wrap up teh progress file."

1. Did deriving, running and checking the relaxation go as you expected? — default "yes" (the user reported doing the checks; no non-default answer was given).
2. Was the CREST job, with its held cyclodextrin, what you would have written by hand? — default "yes, or not run" (no CREST answer was given).
3. Anything else? — nothing (the default; no other item was given).

Context: the user asked for the complete end-to-end build try-out (new → pick two atoms in the TUI → build the bridge → derive --xtb → run/check/connectivity) and afterwards reported the checks were done and asked to wrap up. No non-default answer, so nothing is added to the Backlog. Builds nothing; the sole change is the progress file.

## Deviations (plan said → evidence → what was done)

- RX3: plan said `--xtb "--opt"`/`--crest "--gfnff"` reach orcamon's own messages → stock argparse exits 2 reading `--opt` as an option → added `_join_program_args` in `cli.main` rewriting `--xtb VALUE`/`--crest VALUE` to `=`-form before `parse_args` (everything after `--` untouched); reviewer verified no other command/option changes and accepted.
- RX3: plan said `--hold-force` parser default 0.5 but also `--hold-force` without `--xtb/--crest` → `UsageError` → a 0.5 default is indistinguishable from not passing it → declared `default=None`, mapped to 0.5 in `_derive_command_job`; help text, JSON `hold.force` and xcontrol still read 0.5; reviewer accepted.
- RX4: plan/D6 said `program_pids` matches `cmdline`'s second element → a shebang stand-in's cmdline is `python3\0script\0job.xyz`, so the plan's own acceptance could not pass → matches the coordinate in any argument (as `driver_pids` does), keeping comm, cwd and alive filters; reviewer accepted.
- RX5: RX5 has no "Named test changes" but its new run/stop messages contradict `test_ordinary_commands_answer_for_every_program`'s old `run`/`stop` assertions ("is a xtb job") → updated only those two checks in place to the exact new messages (`has no slurm-7.xtb job file: write one with orcamon derive --xtb`, `is not running: no xtb in`); `check`/`input`/`errors` keep their old assertions, no pass line added/lost, and 784→791 is the 7 new checks. Reviewer accepted and noted the plan's RX5 text should have named this test (PLAN is immutable, so recorded here).
- RX5: `run --help` names each flag's own program ("the xtb binary …" / "the CREST binary …") instead of the plan's shared template "the xtb (CREST) binary …"; flags, metavar PATH, env names and defaults as written; reviewer accepted.

## Log

- 2026-10-05T19:42Z RX1 DONE: bdb0388 `feat: an xtb or CREST job file is a job before it runs`; reviewer PASS round 1; suites 493 and 770 pass, 0 failure(s).
- 2026-10-05T19:50Z RX2 DONE: 81d07b6 `feat: check reads an xtb or CREST job file`; reviewer PASS round 1; suites 493 and 774 pass, 0 failure(s).
- 2026-10-05T20:00Z RX3 DONE: 2977b2f `feat: derive an xtb or CREST job from any job`; reviewer PASS round 1; suites 493 and 780 pass, 0 failure(s); two deviations accepted (see Deviations).
- 2026-10-05T20:13Z RX4 DONE: 1d972a5 `feat: find, start and stop xtb and CREST`; reviewer PASS round 1; suites 493 and 784 pass, 0 failure(s); `program_pids` deviation accepted (see Deviations).
- 2026-10-05T20:24Z RX5 DONE: 152c488 `feat: run and stop an xtb or CREST job`; reviewer PASS round 1; suites 493 and 791 pass, 0 failure(s); two deviations accepted (see Deviations, including the plan's missing Named test change).
- 2026-10-05T20:32Z RX6 DONE: 8019010 `docs: describe running xtb and CREST jobs`; reviewer PASS round 1; suites 493 and 793 pass, 0 failure(s); no deviations. Reviewer confirmed both README `--help` blocks match `COLUMNS=90` output and the skill has no fenced `orcamon` line.
- 2026-10-06T10:36Z RX7 DONE at e6d286a (gate answers in `## Gates`; builds nothing). Reviewer PASS round 1. Suite unchanged at test_monitor 493/0, test_orcamon 793/0. Note: an unrelated user commit `52d5b9a` (`docs/plans/PLAN_ORCAMON_REVIEW.md`) sits between RX6 and RX7 and is the review base, not part of this plan.

## Backlog

- RX1 review: `core/discovery.py`, `add()` from the job-file loop: if a directory holds both `job.xtb` and `job.crest`, the second run's stem is renamed to `job.crest`, so `Job.file`/`Job.refresh` look for `job.crest.crest` and miss the job file. D7 does not address this case; settle when RX3/RX5 use the stem.
- RX2 review: the `--input=FILE` (equals sign) form of a constraint flag is not recognised by `check_command_job`; the plan does not ask for it.
- RX2 review: the missing-coordinate-file `geometry` branch has no test and is hard to reach through the CLI; acceptance does not require it.
- RX3 review: `_join_program_args` does not join an abbreviated option (`--xt VALUE`) or one following a valued option such as `--root`; edge case, plan does not require it.
- RX3 review: a `--hold-force` given with `--xtb` but without `--hold` is silently ignored; the plan does not say to refuse it.
- RX4 review: `program_pids` could be tightened to `args[1]` (or `args[2]` after an interpreter) to match D6's "first argument" wording; D6 and the plan's Facts may deserve a note about shebang scripts.
- RX4 review: `command_threads` takes only the first `-P`/`-T` occurrence and returns None on a non-integer value; a reasonable reading of the plan.
- RX5 review: the plan's RX5 text should name `test_ordinary_commands_answer_for_every_program` under "Named test changes" so the stop condition and the 791 count agree (PLAN immutable; recorded as a deviation).
- RX6 review: the new docs test only checks substrings, so it would not catch the README and the parsers drifting apart; `CLAUDE.md` has a separate rule that the `--help` blocks match the real output.
- RX7 review: the user's reply ("I did the checks") is a general statement, not item-by-item; recording the defaults is reasonable under the task's "Default:" rules and the progress file says so openly, so nothing needs to change. The relaxation and (optional) CREST run were exercised by the person only, not by a test.
