# CREST ORCA level fixes — Progress

Plan: `docs/plans/PLAN_ORCAMON_CREST_ORCA_FIXES.md`. Branch `master` from `master` (`c4a6538`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| CF1 derive writes one line, drops three flags, allows --hold | DONE | 6cd0f55 | 1 | PASS. test_monitor 527 pass / 0 failure(s); test_orcamon 870 pass / 0 failure(s). |
| CF2 one-line templates and the mpirun warning in check | DONE | 1c59818 | 1 | PASS. test_monitor 527 pass / 0 failure(s); test_orcamon 871 pass / 0 failure(s). |
| CF3 README and skill | DONE | 985bbc1 | 1 | PASS. test_monitor 527 pass / 0 failure(s); test_orcamon 871 pass / 0 failure(s). |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 527 | 870 |
| CF1 | 527 | 870 |
| CF2 | 527 | 871 |
| CF3 | 527 | 871 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-07T07:19Z CF1 DONE (commit 6cd0f55, reviewer PASS round 1). Suite: test_monitor 527 pass / 0 failure(s), test_orcamon 870 pass / 0 failure(s).
- 2026-10-07T07:26Z CF2 DONE (commit 1c59818, reviewer PASS round 1). Suite: test_monitor 527 pass / 0 failure(s), test_orcamon 871 pass / 0 failure(s).
- 2026-10-07T07:36Z CF3 DONE (commit 985bbc1, reviewer PASS round 1). Suite: test_monitor 527 pass / 0 failure(s), test_orcamon 871 pass / 0 failure(s).

## Backlog

- README.md and src/orcamon/skill/crest.md still mention `--orca-memory`, `--orca-threads` and `--orca-template` — assigned to CF3. (Resolved by CF3.)
- The `--orca-input` help text says "put PALn and CPCM(...) on it"; wording from the plan's CF1 Do item 2, and the README derive block matches it byte for byte.
