# CREST jobs may call ORCA — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA.md`. Branch `master` from `master` (`fde14c3`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CO1 read an ORCA level and validate its keys | DONE | e9fdb03 | 1 | test_orcamon 857 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s) |
| CO2 check reads the template and warns the cost | DONE | 1fb9916 | 1 | test_orcamon 860 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s) |
| CO3 derive writes the level and its template | DONE | 38442e5 | 1 | test_orcamon 865 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s); two deviations accepted |
| CO4 input shows the ORCA level | DONE | 4a9bab3 | 1 | test_orcamon 868 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s) |
| CO5 README and skill, consent rule | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 851 |
| CO1 | 527 | 857 |
| CO2 | 527 | 860 |
| CO3 | 527 | 865 |
| CO4 | 527 | 868 |
| CO5 | 527 | 870 |

## Gates

## Deviations (plan said → evidence → what was done)

- CO3: plan's `--orca-memory`/`--orca-threads` help text written literally (`%maxcore`, `%pal`) → argparse %-formats help, so `orcamon derive --help` crashed with `ValueError: unsupported format character 'm'` → wrote `%%maxcore`/`%%pal` in the source; displayed help matches the plan's text exactly. Reviewer accepted.
- CO3: acceptance grep `'orca_(input|memory|maxcore) =|ncores'` was expected to print nothing → it matches CO1's bare `CREST_31_ORCA_KEYS = (...)` constant, which is not a write → no line writes those keys into `job.toml`; reviewer accepted.

## Log

- 2026-10-07 01:56 UTC — CO1 DONE at e9fdb03. Reviewer PASS (round 1): seven new checks pass, old `crest_orca` check replaced as the plan allows; test_monitor 527/0, test_orcamon 857/0.
- 2026-10-07 02:03 UTC — CO2 DONE at 1fb9916. Reviewer PASS (round 1): three new checks pass, CO1's seven still pass; test_monitor 527/0, test_orcamon 860/0.
- 2026-10-07 02:14 UTC — CO3 DONE at 38442e5. Reviewer PASS (round 1): 5 new checks and 11 new refusals pass; two deviations accepted (argparse `%%` help escape; acceptance grep matches CO1's key constant, not a write); test_monitor 527/0, test_orcamon 865/0.
- 2026-10-07 02:23 UTC — CO4 DONE at 4a9bab3. Reviewer PASS (round 1): three new checks pass, the two existing ones unchanged, `--json` twelve crest keys intact; test_monitor 527/0, test_orcamon 868/0.

## Backlog

- CO1 note: the `crest_orca_level` "needs orca_template" message when neither key is present matches the plan text; no change needed.
- CO2 note: the new `test_check_reads_a_crest_toml` block asserts the `crest_orca_template` code, not the exact messages; this matches the plan, so no change needed.
