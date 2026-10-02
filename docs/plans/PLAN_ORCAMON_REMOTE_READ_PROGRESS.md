# orcamon — watch jobs on another machine over ssh — Progress

Plan: `docs/plans/PLAN_ORCAMON_REMOTE_READ.md`. Branch `master` from `master` (`3515ecf`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RR1 the remote helper | DONE | 55549b6 | 1 | reviewer PASS; 309/266 pass; no deviations; backlog: orca_processes does not catch IndexError/ValueError from malformed /proc stat |
| RR2 the mirror and its sync | DONE | 9573200 | 1 | reviewer PASS; 319/266 pass; no deviations; backlog: stderr not drained during chunks; marker not rewritten on mid-chunk raise |
| RR3 liveness from the remote | DONE | cdab801 | 1 | reviewer PASS; 323/266 pass; no deviations; backlog: RemoteProbe.entries instance method overrides SlurmProbe classmethod (as the plan specifies) |
| RR4 read commands, connect, README, skill | TODO | | | |
| RR5 the TUI on a remote root | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 266 | 302 |
| RR1 | 266 | 309 |
| RR2 | 266 | 319 |
| RR3 | 266 | 323 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

- 2026-10-02T16:19Z RR1 DONE at 55549b6, reviewer PASS round 1; no human gate.
- 2026-10-02T16:25Z RR2 DONE at 9573200, reviewer PASS round 1; no human gate.
- 2026-10-02T16:30Z RR3 DONE at cdab801, reviewer PASS round 1; no human gate.

## Backlog

- RR1 review backlog: `orca_processes` does not catch `IndexError` or `ValueError` from a malformed `/proc/<pid>/stat` (unlikely; task text does not ask for it).
- RR2 review backlog: `Mirror._call` reads stderr only after the stdout chunks, so >64 KB of remote stderr could stall until `SYNC_TIMEOUT_S`; draining stderr in a thread would avoid it.
- RR2 review backlog: if `_call` raises mid-chunks the marker is not rewritten; the next sync resends those files whole (safe, conservative).
- RR3 review backlog: `RemoteProbe.entries` is an instance method that overrides `SlurmProbe.entries`, which is a classmethod — this is what the plan specifies, so no change is needed.
