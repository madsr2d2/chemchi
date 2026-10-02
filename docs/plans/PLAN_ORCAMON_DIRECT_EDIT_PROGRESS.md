# orcamon — set an angle, draft a job, edit in the TUI — Progress

Plan: `docs/plans/PLAN_ORCAMON_DIRECT_EDIT.md`. Branch `master` from `master` (`5d35694`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DE1 set_angle and friends in the edit core | DONE | 8f8c8d0 | 1 | review PASS; test_monitor 279 pass / 0 failure(s), test_orcamon 334 pass / 0 failure(s); no deviations |
| DE2 orcamon edit --set-angle | DONE | ffc472e | 1 | review PASS; test_monitor 279 pass / 0 failure(s), test_orcamon 339 pass / 0 failure(s); no deviations |
| DE3 core/draft.py | DONE | 385f4d2 | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 339 pass / 0 failure(s); no deviations |
| DE4 orcamon edit --draft | DONE | 86b5694 | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 348 pass / 0 failure(s); no deviations |
| DE5 view: as edit, note, draft | DONE | 9a8b47b | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 355 pass / 0 failure(s); no deviations |
| DE6 TUI preview: e, +, -, escape | DONE | b423aae | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 364 pass / 0 failure(s); no deviations |
| DE7 TUI write: w | DONE | 6b05096 | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 374 pass / 0 failure(s); no deviations |
| DE8 README and skill | DONE | 3a7e41d | 1 | review PASS; test_monitor 290 pass / 0 failure(s), test_orcamon 374 pass / 0 failure(s); 2 deviations accepted (skill refusal wording, README capitalisation) |
| DE9 the person tries the editor | DONE | 23990b0 | 1 | HUMAN-GATE: user answered "all defaults" (nudge steps yes, default draft dir yes, new-bond edit yes, nothing else); review PASS |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 266 pass, 0 failure(s) | 334 pass, 0 failure(s) |
| after DE1 | 279 pass, 0 failure(s) | 334 pass, 0 failure(s) |
| after DE2 | 279 pass, 0 failure(s) | 339 pass, 0 failure(s) |
| after DE3 | 290 pass, 0 failure(s) | 339 pass, 0 failure(s) |
| after DE4 | 290 pass, 0 failure(s) | 348 pass, 0 failure(s) |
| after DE5 | 290 pass, 0 failure(s) | 355 pass, 0 failure(s) |
| after DE6 | 290 pass, 0 failure(s) | 364 pass, 0 failure(s) |
| after DE7 | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) |
| after DE8 | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) |
| after DE9 | 290 pass, 0 failure(s) | 374 pass, 0 failure(s) (DE9 changes only the progress file) |

## Gates

### DE9 — the person tries the editor

Asked 2026-10-02. The user's answer, verbatim: "all defaults".

- Nudge steps (0.05 Å, 1°, 5° for a dihedral): yes (default).
- Default draft directory name (`<job>_edit1`, `_edit2`, …): yes (default).
- TUI keeps writing an edit that makes a new bond (D8): yes (default).
- Anything else to change: nothing (default).

No non-default answers; nothing added to the Backlog.

## Deviations (plan said → evidence → what was done)

- DE8: plan said the skill's `--set-angle` refusal sentence starts "It is refused when B is not bonded…" → that would give `grep -c "set-angle"` = 1, below the ≥2 acceptance → wrote "`--set-angle` is refused when B is not bonded…", same facts, two lines name the flag. Accepted by the reviewer.
- DE8: README's pre-existing "a click on an atom" → capitalised to "A click on an atom" so it still reads as a sentence after the inserted TUI keys text; inserted text itself verbatim. Accepted by the reviewer.

## Log

- 2026-10-02T21:15:44Z DE1 DONE — commit 8f8c8d0, review PASS round 1; test_monitor 279 pass / 0 failure(s), test_orcamon 334 pass / 0 failure(s); no deviations.
- 2026-10-02T21:19:06Z DE2 DONE — commit ffc472e, review PASS round 1; test_monitor 279 pass / 0 failure(s), test_orcamon 339 pass / 0 failure(s); no deviations.
- 2026-10-02T21:23:31Z DE3 DONE — commit 385f4d2, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 339 pass / 0 failure(s); no deviations.
- 2026-10-02T21:27:48Z DE4 DONE — commit 86b5694, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 348 pass / 0 failure(s); no deviations.
- 2026-10-02T21:32:37Z DE5 DONE — commit 9a8b47b, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 355 pass / 0 failure(s); no deviations.
- 2026-10-02T21:41:19Z DE6 DONE — commit b423aae, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 364 pass / 0 failure(s); no deviations.
- 2026-10-02T21:46:44Z DE7 DONE — commit 6b05096, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 374 pass / 0 failure(s); no deviations.
- 2026-10-02T21:52:45Z DE8 DONE — commit 3a7e41d, review PASS round 1; test_monitor 290 pass / 0 failure(s), test_orcamon 374 pass / 0 failure(s); 2 deviations accepted.
- 2026-10-02T21:58:03Z DE9 DONE — human gate, commit 23990b0, user answered "all defaults" (nudge steps, default draft dir, new-bond edit, nothing else); review PASS; only the progress file changed.

## Backlog

- README `orcamon edit` help block was stale — resolved by DE8.
- DE8's commit message body contains the pasted `--help` outputs with shell-expanded backticks; cosmetic only.
- The plan's Execution table "Expected now" for `test_orcamon.py` (334) is stale; measured 355 after DE5.
- `preview()` re-runs `_edit_context()` after `_nudge`/`_value_entered` already did, so the refusal checks run twice (harmless, no visible effect).
- D9 says a preview is dropped "with a warning" when picks change or a mode starts, but DE6's task text says silently; the implementation follows the task. Worth a later plan revision.
