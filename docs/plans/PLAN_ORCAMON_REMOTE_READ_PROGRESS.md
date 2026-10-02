# orcamon — watch jobs on another machine over ssh — Progress

Plan: `docs/plans/PLAN_ORCAMON_REMOTE_READ.md`. Branch `master` from `master` (`3515ecf`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RR1 the remote helper | DONE | 55549b6 | 1 | reviewer PASS; 309/266 pass; no deviations; backlog: orca_processes does not catch IndexError/ValueError from malformed /proc stat |
| RR2 the mirror and its sync | DONE | 9573200 | 1 | reviewer PASS; 319/266 pass; no deviations; backlog: stderr not drained during chunks; marker not rewritten on mid-chunk raise |
| RR3 liveness from the remote | DONE | cdab801 | 1 | reviewer PASS; 323/266 pass; no deviations; backlog: RemoteProbe.entries instance method overrides SlurmProbe classmethod (as the plan specifies) |
| RR4 read commands, connect, README, skill | DONE | 60a93bd | 1 | reviewer PASS; 331/266 pass; accepted deviation: check 1 `ls` exits 1 on both sides (plan said 0; plan text error) |
| RR5 the TUI on a remote root | DONE | c8525be | 1 | reviewer PASS; 334/266 pass; no deviations; plan-wide test diff additions only (+611/-0); backlog: on_mount scans empty mirror before first sync; README `orcamon HOST:PATH` form untested |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 266 | 302 |
| RR1 | 266 | 309 |
| RR2 | 266 | 319 |
| RR3 | 266 | 323 |
| RR4 | 266 | 331 |
| RR5 | 266 | 334 |

## Gates

## Deviations (plan said → evidence → what was done)

- RR4 check 1 said both `ls` calls "exit 0" → the synthetic tree's `broken` job is `failed` under `--liveness mtime` and `cmd_ls` returns 1 when any listed job failed (plan's own Facts; existing `test_ls_lists_every_job_boundedly`) → test asserts `code_r == code_l == 1`; all other parts of check 1 unchanged. Reviewer accepted it as a plan text error.
- RR4 manual comparison: remote and local `ls --json` both exited 1 (same reason); 80 jobs each, same order, 0 differences except `path`/`last_output_age_s` (max age delta 0.144 s); first sync 19.6 s, 15 `orcamon: mirroring …` stderr lines.

## Log

- 2026-10-02T16:19Z RR1 DONE at 55549b6, reviewer PASS round 1; no human gate.
- 2026-10-02T16:25Z RR2 DONE at 9573200, reviewer PASS round 1; no human gate.
- 2026-10-02T16:30Z RR3 DONE at cdab801, reviewer PASS round 1; no human gate.
- 2026-10-02T16:38Z RR4 DONE at 60a93bd, reviewer PASS round 1 (accepted the exit-code deviation as a plan text error); no human gate. Manual comparison: 80 jobs, 0 key differences, first sync 19.6 s with 15 progress lines.
- 2026-10-02T16:44Z RR5 DONE at c8525be, reviewer PASS round 1; no human gate. Plan complete: RR1–RR5 DONE, both suites 0 failure(s).

## Backlog

- RR1 review backlog: `orca_processes` does not catch `IndexError` or `ValueError` from a malformed `/proc/<pid>/stat` (unlikely; task text does not ask for it).
- RR2 review backlog: `Mirror._call` reads stderr only after the stdout chunks, so >64 KB of remote stderr could stall until `SYNC_TIMEOUT_S`; draining stderr in a thread would avoid it.
- RR2 review backlog: if `_call` raises mid-chunks the marker is not rewritten; the next sync resends those files whole (safe, conservative).
- RR3 review backlog: `RemoteProbe.entries` is an instance method that overrides `SlurmProbe.entries`, which is a classmethod — this is what the plan specifies, so no change is needed.
- RR4 review backlog: the README freshness paragraph already says the TUI re-syncs every 15 s and on `r`, but TUI syncing arrives in RR5; verify the wording once RR5 lands.
- RR4 review backlog: `/tmp/orcamon_remote` was recreated by the reviewer's suite run (the sandbox denied its removal there); it is scratch under `/tmp` only.
- RR5 review backlog: `on_mount` scans the still-empty mirror before the first sync, and the 15 s `_sync` interval keeps running with `exclusive=True` covering overlap (observation only).
- RR5 review backlog: the README's `orcamon HOST:PATH` form is not covered by a test; likely handled by existing argv routing, not verified.
