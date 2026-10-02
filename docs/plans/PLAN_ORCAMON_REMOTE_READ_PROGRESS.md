# orcamon — watch jobs on another machine over ssh — Progress

Plan: `docs/plans/PLAN_ORCAMON_REMOTE_READ.md`. Branch `master` from `master` (`3515ecf`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RR1 the remote helper | DONE | 55549b6 | 1 | reviewer PASS; 309/266 pass; no deviations; backlog: orca_processes does not catch IndexError/ValueError from malformed /proc stat |
| RR2 the mirror and its sync | TODO | | | |
| RR3 liveness from the remote | TODO | | | |
| RR4 read commands, connect, README, skill | TODO | | | |
| RR5 the TUI on a remote root | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 266 | 302 |
| RR1 | 266 | 309 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-02T16:19Z RR1 DONE at 55549b6, reviewer PASS round 1; no human gate.

## Backlog

- RR1 review backlog: `orca_processes` does not catch `IndexError` or `ValueError` from a malformed `/proc/<pid>/stat` (unlikely; task text does not ask for it).
