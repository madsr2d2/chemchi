# orcamon — write, check, run and stop xtb and CREST jobs — Progress

Plan: `docs/plans/PLAN_ORCAMON_RUN_XTB_CREST.md`. Branch `master` from `master` (`7f6db4e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RX1 a job file is a job | DONE | bdb0388 | 1 | reviewer PASS; 493/770, 0 failure(s); no deviations |
| RX2 check an xtb or CREST job | DONE | 81d07b6 | 1 | reviewer PASS; 493/774, 0 failure(s); no deviations |
| RX3 derive --xtb/--crest, --hold | DONE | 2977b2f | 1 | reviewer PASS; 493/780, 0 failure(s); 2 deviations accepted (argparse join; --hold-force default) |
| RX4 finding, starting, stopping | TODO | | | |
| RX5 run and stop | TODO | | | |
| RX6 README and skill | TODO | | | |
| RX7 the person runs it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 766 pass, 0 failure(s) |
| RX1 | 493 pass, 0 failure(s) | 770 pass, 0 failure(s) |
| RX2 | 493 pass, 0 failure(s) | 774 pass, 0 failure(s) |
| RX3 | 493 pass, 0 failure(s) | 780 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- RX3: plan said `--xtb "--opt"`/`--crest "--gfnff"` reach orcamon's own messages → stock argparse exits 2 reading `--opt` as an option → added `_join_program_args` in `cli.main` rewriting `--xtb VALUE`/`--crest VALUE` to `=`-form before `parse_args` (everything after `--` untouched); reviewer verified no other command/option changes and accepted.
- RX3: plan said `--hold-force` parser default 0.5 but also `--hold-force` without `--xtb/--crest` → `UsageError` → a 0.5 default is indistinguishable from not passing it → declared `default=None`, mapped to 0.5 in `_derive_command_job`; help text, JSON `hold.force` and xcontrol still read 0.5; reviewer accepted.

## Log

- 2026-10-05T19:42Z RX1 DONE: bdb0388 `feat: an xtb or CREST job file is a job before it runs`; reviewer PASS round 1; suites 493 and 770 pass, 0 failure(s).
- 2026-10-05T19:50Z RX2 DONE: 81d07b6 `feat: check reads an xtb or CREST job file`; reviewer PASS round 1; suites 493 and 774 pass, 0 failure(s).
- 2026-10-05T20:00Z RX3 DONE: 2977b2f `feat: derive an xtb or CREST job from any job`; reviewer PASS round 1; suites 493 and 780 pass, 0 failure(s); two deviations accepted (see Deviations).

## Backlog

- RX1 review: `core/discovery.py`, `add()` from the job-file loop: if a directory holds both `job.xtb` and `job.crest`, the second run's stem is renamed to `job.crest`, so `Job.file`/`Job.refresh` look for `job.crest.crest` and miss the job file. D7 does not address this case; settle when RX3/RX5 use the stem.
- RX2 review: the `--input=FILE` (equals sign) form of a constraint flag is not recognised by `check_command_job`; the plan does not ask for it.
- RX2 review: the missing-coordinate-file `geometry` branch has no test and is hard to reach through the CLI; acceptance does not require it.
- RX3 review: `_join_program_args` does not join an abbreviated option (`--xt VALUE`) or one following a valued option such as `--root`; edge case, plan does not require it.
- RX3 review: a `--hold-force` given with `--xtb` but without `--hold` is silently ignored; the plan does not say to refuse it.
