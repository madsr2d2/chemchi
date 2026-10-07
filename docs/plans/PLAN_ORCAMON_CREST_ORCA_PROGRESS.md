# CREST jobs may call ORCA — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA.md`. Branch `master` from `master` (`fde14c3`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CO1 read an ORCA level and validate its keys | DONE | e9fdb03 | 1 | test_orcamon 857 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s) |
| CO2 check reads the template and warns the cost | DONE | 1fb9916 | 1 | test_orcamon 860 pass / 0 failure(s); test_monitor 527 pass / 0 failure(s) |
| CO3 derive writes the level and its template | TODO | | | |
| CO4 input shows the ORCA level | TODO | | | |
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

## Log

- 2026-10-07 01:56 UTC — CO1 DONE at e9fdb03. Reviewer PASS (round 1): seven new checks pass, old `crest_orca` check replaced as the plan allows; test_monitor 527/0, test_orcamon 857/0.
- 2026-10-07 02:03 UTC — CO2 DONE at 1fb9916. Reviewer PASS (round 1): three new checks pass, CO1's seven still pass; test_monitor 527/0, test_orcamon 860/0.

## Backlog

- CO1 note: the `crest_orca_level` "needs orca_template" message when neither key is present matches the plan text; no change needed.
- CO2 note: the new `test_check_reads_a_crest_toml` block asserts the `crest_orca_template` code, not the exact messages; this matches the plan, so no change needed.
