# Group selection (GS1–GS10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_GROUP_SELECT.md`. Branch `master` from `master` (`db8df5e`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 covalent bond rule | DONE | 86b06de | 1 | monitor 370/0, orcamon 471/0; explicit `sorted()` in `bonds()`; plan's 354/468 counts stale at this base |
| GS2 ranges and graph walks | DONE | d3b40d4 | 1 | monitor 390/0, orcamon 471/0; extra `_atom_token` import needed to name a bad token |
| GS3 rings, cuts, formula | DONE | f4dbebd | 1 | monitor 407/0, orcamon 471/0; Tarjan used verbatim |
| GS4 named selections | DONE | bb8a152 | 1 | monitor 418/0, orcamon 471/0 |
| GS5 orcamon select | DONE | dee422d | 1 | monitor 418/0, orcamon 499/0; `--list`+`--delete` lists (plan silent) |
| GS6 focus --group, view rows | DONE | bb494b0 | 1 | monitor 418/0, orcamon 504/0; `cmd_view` local `selection` renamed to `picks` |
| GS7 draw a group | DONE | 24848c9 | 1 | monitor 424/0, orcamon 504/0 |
| GS8 build a group in the TUI | DONE | 370cc10 | 1 | monitor 424/0, orcamon 522/0; key-panel fallback not needed |
| GS9 share the group | DONE | 49af6dd | 1 | monitor 424/0, orcamon 528/0; local `selection` in `_publish_view` renamed to `picked` |
| GS10 README and skill | DONE | 8f83884 | 1 | monitor 424/0, orcamon 530/0; three accepted doc-consistency deviations |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline (plan's 422459f) | 0 failure(s) (354 pass) | 0 failure(s) (468 pass) |
| baseline (this run, db8df5e) | 0 failure(s) (364 pass) | 0 failure(s) (471 pass) |
| GS1 | 0 failure(s) (370 pass) | 0 failure(s) (471 pass) |
| GS2 | 0 failure(s) (390 pass) | 0 failure(s) (471 pass) |
| GS3 | 0 failure(s) (407 pass) | 0 failure(s) (471 pass) |
| GS4 | 0 failure(s) (418 pass) | 0 failure(s) (471 pass) |
| GS5 | 0 failure(s) (418 pass) | 0 failure(s) (499 pass) |
| GS6 | 0 failure(s) (418 pass) | 0 failure(s) (504 pass) |
| GS7 | 0 failure(s) (424 pass) | 0 failure(s) (504 pass) |
| GS8 | 0 failure(s) (424 pass) | 0 failure(s) (522 pass) |
| GS9 | 0 failure(s) (424 pass) | 0 failure(s) (528 pass) |
| GS10 | 0 failure(s) (424 pass) | 0 failure(s) (530 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

- GS6: plan's `cmd_view` line `selection.orca_ranges(group)` → `cmd_view` had a local `selection = doc.get("selection") or []` shadowing the imported core module, raising `AttributeError: 'list' object has no attribute 'orca_ranges'` → renamed the local to `picks` (D1's term); output unchanged. Accepted by the GS6 reviewer.
- GS9: plan's `_publish_view` line `selection.cli_ranges(chosen)` → `_publish_view` had a local `selection = tuple(geometry.selection)` shadowing the imported `selection` module, so the plan's literal line could not work → renamed the local to `picked`; behaviour unchanged. Accepted by the GS9 reviewer.
- GS10: plan item 3 named only the `select` and `focus` blocks → the top-level `--help` block was also stale by the two `select` lines → pasted those rows too. Accepted by the GS10 reviewer.
- GS10: plan item 4 allows the existing skill sentence to stay or be folded → it was folded into the new `## Selecting atoms` section. Accepted by the GS10 reviewer.
- GS10: the README's every-program command list did not include `select`, which has no ORCA-only guard → added `select` to that sentence. Accepted by the GS10 reviewer.

## Log

- 2026-10-04T18:23Z GS1 DONE (86b06de), review PASS round 1: monitor 370 pass, orcamon 471 pass, 0 failures. No deviations accepted.
- 2026-10-04T18:29Z GS2 DONE (d3b40d4), review PASS round 1: monitor 390 pass, orcamon 471 pass, 0 failures. No deviations accepted.
- 2026-10-04T18:35Z GS3 DONE (f4dbebd), review PASS round 1: monitor 407 pass, orcamon 471 pass, 0 failures. No deviations accepted.
- 2026-10-04T18:43Z GS4 DONE (bb8a152), review PASS round 1: monitor 418 pass, orcamon 471 pass, 0 failures. No deviations accepted.
- 2026-10-04T18:53Z GS5 DONE (dee422d), review PASS round 1: monitor 418 pass, orcamon 499 pass, 0 failures. No deviations accepted.
- 2026-10-04T18:59Z GS6 DONE (bb494b0), review PASS round 1: monitor 418 pass, orcamon 504 pass, 0 failures. One deviation accepted (rename local `selection` -> `picks` in `cmd_view`).
- 2026-10-04T19:06Z GS7 DONE (24848c9), review PASS round 1: monitor 424 pass, orcamon 504 pass, 0 failures. No deviations accepted.
- 2026-10-04T19:14Z GS8 DONE (370cc10), review PASS round 1: monitor 424 pass, orcamon 522 pass, 0 failures. No deviations accepted. (The review command first returned "claude CLI not on PATH"; the retry succeeded.)
- 2026-10-04T19:21Z GS9 DONE (49af6dd), review PASS round 1: monitor 424 pass, orcamon 528 pass, 0 failures. One deviation accepted (rename local `selection` -> `picked` in `_publish_view`).
- 2026-10-04T19:36Z GS10 DONE (8f83884), review PASS round 1: monitor 424 pass, orcamon 530 pass, 0 failures. Three documentation-consistency deviations accepted. All GS1–GS10 DONE.

## Backlog

- Older plan files (`PLAN_ORCAMON_TUI_UX.md`, `PLAN_ORCAMON_DIRECT_EDIT.md`, `PLAN_ORCAMON_ACT_GEOMETRY.md`) still carry "never change `BOND_CUTOFF`" lines; historical and harmless. (GS1 reviewer)
- The plan's acceptance line "orcamon still 468" disagrees with the real baseline of 471. (GS2 reviewer)
- `smallest_ring` uses `queue.pop(0)` (O(n) per dequeue); `collections.deque` would be cleaner but is harmless at plan sizes. (GS3 reviewer)
- `ring_system` recomputes `ring_bonds` when passed an empty `ring` set because `ring or ...` treats an empty set as missing; verbatim from the plan and the result is correct. (GS3 reviewer)
- `named.py` `_named`: `isinstance(i, int)` also accepts JSON booleans in `atoms` (`bool` is an `int` subclass) and accepts negative indices; cosmetic, hand-edited-store only. (GS4 reviewer)
- Untested `select` edge cases (`--shrink 0`, `--within 0`, `--delete` of a missing name, `--list` staleness, `--point` in the focus line); not in the acceptance list. (GS5 reviewer)
- `select --list --delete` together lists and ignores `--delete`; the plan defines no priority. (GS5 reviewer)
- README `### orcamon focus` help block lacks `--group` until GS10 replaces it. (GS6 reviewer)
- `app.py` `on_click`: the comparison line is now over 100 characters (style nit). (GS7 reviewer)
- The GS7 pixel-centre test rounds projected coordinates and does not guard atom-1 equality against the bond's tint; holds here. (GS7 reviewer)
- The CPU-time test "140 atoms at 940x900 in under 250 ms" in `tests/test_monitor.py` flakes under load (1 of 3 reviewer runs). Its budget could be loosened or made robust. (GS8 reviewer)
- `action_grow_group` and `action_group_molecule` repeat the same base/notify block and could share a helper. (GS8 reviewer)
