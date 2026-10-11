# orcamon — the TUI, trimmed and polished — Progress

Plan: `docs/plans/PLAN_ORCAMON_TUI_POLISH.md`. Branch `master` from `master` (`ea94c5d`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| PX1 timing test and teardown race | DONE | fc5ce20 | 1 | monitor 306 pass/0 fail, orcamon 397 pass/0 fail (reviewer re-ran under parallel load: 131.4/130.9 ms CPU, best of 3); reviewer accepted guarding all five `_render_detail` query_one calls instead of four |
| PX2 herdr hiding test, typed value re-resolved | DONE | 6288789 | 1 | monitor 306 pass/0 fail, orcamon 401 pass/0 fail (3 herdr + 1 typed-value checks); reviewer re-ran both suites |
| PX3 header and folder counts | DONE | 1e19fef | 1 | monitor 306 pass/0 fail, orcamon 402 pass/0 fail; header `orcamon` + root subtitle, folder counts `{n} run/queued/fail/flag`; reviewer re-ran both suites |
| PX4 CPK, vdW, wireframe | DONE | bffdbad | 1 | monitor 306 pass/0 fail, orcamon 403 pass/0 fail; reprs renamed, licorice gone, wireframe boundary check measured exactly 13 (old 11–15 bound kept); reviewer re-ran both suites; accepted label renames |
| PX5 escape stops an animation | DONE | d66d669 | 1 | monitor 306 pass/0 fail, orcamon 405 pass/0 fail; `escape` order now preview → mode/rock → picks; new 2-check test; reviewer re-ran both suites |
| PX6 summary rows | DONE | 1257b96 | 1 | monitor 309 pass/0 fail, orcamon 405 pass/0 fail; `summary_lines`/`render_summary_plain`/`render_summary_markup` added, TUI `#summary` uses it; two hand-derived line sets byte-for-byte; reviewer's first attempt failed to launch (retried once), second PASS |
| PX7 two panels and t | DONE | ccfb176 | 1 | monitor 309 pass/0 fail, orcamon 408 pass/0 fail; `#convergence`/`#tail` removed, `#chart` 1fr, `#summary` max-height 20; `TailPanel` behind `t`; reviewer re-ran both suites |
| PX8 compact key panel | DONE | f1e3cfa | 1 | monitor 309 pass/0 fail, orcamon 410 pass/0 fail; three-column `KEY_PANEL`, box measured 73×20 (bound 100×26); action-set completeness check; reviewer re-ran both suites and accepted `KEY_PANEL_COLUMNS` + inner padding |
| PX9 core trash | DONE | e6d1cc1 | 1 | monitor 313 pass/0 fail, orcamon 410 pass/0 fail; `core/trash.py` (rename-only, no erase calls) + 4-check test; discovery already skips hidden dirs; reviewer re-ran and grepped |
| PX10 D moves a job to the trash | DONE | bc4c7c0 | 1 | monitor 313 pass/0 fail, orcamon 416 pass/0 fail; `D` binding + KEY_PANEL entry, `ConfirmPrompt`, `deletes_refused`/`delete_job` with D7 refusals; 6-check test; only pre-existing `unlink` in `app.py`; reviewer re-ran both suites |
| PX11 README and skill | DONE | bf85a12 | 1 | monitor 313 pass/0 fail, orcamon 416 pass/0 fail; README TUI section + snapshot `--help` block (diff empty) and SKILL.md `D`/trash sentence; four skill tests pass; reviewer independently diffed the help block and greps |
| PX12 the person tries it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 306 pass, 0 failure(s) | 397 pass, 0 failure(s) |
| after PX1 | 306 pass, 0 failure(s) | 397 pass, 0 failure(s) |
| after PX2 | 306 pass, 0 failure(s) | 401 pass, 0 failure(s) |
| after PX3 | 306 pass, 0 failure(s) | 402 pass, 0 failure(s) |
| after PX4 | 306 pass, 0 failure(s) | 403 pass, 0 failure(s) |
| after PX5 | 306 pass, 0 failure(s) | 405 pass, 0 failure(s) |
| after PX6 | 309 pass, 0 failure(s) | 405 pass, 0 failure(s) |
| after PX7 | 309 pass, 0 failure(s) | 408 pass, 0 failure(s) |
| after PX8 | 309 pass, 0 failure(s) | 410 pass, 0 failure(s) |
| after PX9 | 313 pass, 0 failure(s) | 410 pass, 0 failure(s) |
| after PX10 | 313 pass, 0 failure(s) | 416 pass, 0 failure(s) |
| after PX11 | 313 pass, 0 failure(s) | 416 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

- PX1: the plan said wrap the four `_render_detail` `query_one` calls → the method makes five (`#summary`, `#chart`, `#geometry`, `#convergence`, `#tail`) and teardown raises `NoMatches` for `#geometry` too → all five are inside the `try`, goal (return quietly when widgets are gone) unchanged. Reviewer accepted.
- PX4: the plan named only check labels → three stale announcement/label strings naming the old representations were renamed too (`four` → `three representations`, `space-filling is framed` → `vdW is framed`, `ball-and-stick` → `CPK`); function names and registrations unchanged → reviewer accepted.
- PX6: the plan did not name an import change → `render_markup` was dropped from `tui/app.py`'s import once `#summary` moved to `render_summary_markup` and nothing there used it → reviewer called it reasonable. Two corner readings the plan's examples do not exercise: a level row with basis and no method tokens renders the basis alone (no leading `" / "`), and `delta_kj_mol` is omitted from the energy row.
- PX7: the plan named "drop imports that become unused" → dead `_show_tail`, `_tail_state`, `_tail_seen` and the imports `islice`, `TAIL_LINES`, `JobState`, `render_steps_markup`, `steps_rows` were dropped too → reviewer accepted; `steps_rows`/`render_steps_*` stay in `core/report.py` for `orcamon conv`.
- PX8: the plan named only `(keys, actions, text)` groups and the columns `("jobs",)`, `("geometry",)`, `("chart", "app")` → `KEY_PANEL_COLUMNS` was added and `KEY_PANEL` made a dict keyed by group name; each inner `Vertical` got `padding: 0 1` for a column gap → reviewer accepted (box 73×20, goal met).

## Log

- 2026-10-03T10:19Z PX1 DONE (fc5ce20): renderer timing test uses `time.process_time()` (best of three, bound `< 250`, label ", CPU time"); `_render_detail` guards its lookups against `NoMatches`. Reviewer PASS (round 1).
- 2026-10-03T10:26Z PX2 DONE (6288789): `test_a_herdr_pane_hides_its_layer` (3 checks) and `test_a_typed_value_lands_on_the_geometry_shown` (1 check); `_value_entered` re-resolves `_edit_context()` at enter and the UX3 refusal is gone. Reviewer PASS (round 1).
- 2026-10-03T10:31Z PX3 DONE (1e19fef): `MonitorApp.TITLE = "orcamon"` with the root as the no-mirror subtitle; folder counts `{n} run`, `{n} queued`, `{n} fail`, `{n} flag`; named `"1 failed"` → `"1 fail"`; new header test. Reviewer PASS (round 1).
- 2026-10-03T10:35Z PX4 DONE (bffdbad): `REPRESENTATIONS = ("cpk", "vdw", "wireframe")`, `TEXT_REPRESENTATIONS`, `REPRESENTATION_NAMES`, `View.representation="cpk"`; licorice removed; snapshot default `cpk`; new monitor + snapshot-refusal checks. Reviewer PASS (round 1); accepted three label renames and removal of the licorice check.
- 2026-10-03T10:43Z PX5 DONE (d66d669): `action_back_out` stops a mode animation or the rocking before clearing picks (D5); `test_escape_stops_an_animation` (2 checks). Reviewer PASS (round 1).
- 2026-10-03T10:49Z PX6 DONE (1257b96): `summary_lines` + `render_summary_plain`/`render_summary_markup` in `core/report.py`; TUI `#summary` shows the labelled rows (D2); `test_the_summary_rows` (3 checks) reproduces both hand-derived line sets. Reviewer PASS (round 1; first launch attempt failed, retried once).
- 2026-10-03T10:55Z PX7 DONE (ccfb176): `#convergence` and `#tail` removed, `#chart` is `1fr`, `#summary` max-height 20; `TailPanel` behind `t` (90%×80%, 1 s follow) and `("t", "show_tail", "Output tail")`; `test_t_shows_the_output_tail` (3 checks). Reviewer PASS (round 1).
- 2026-10-03T11:01Z PX8 DONE (f1e3cfa): compact three-column `KEY_PANEL` (`KEY_PANEL_COLUMNS`), box 73×20; named `test_question_mark_lists_every_key` change and new completeness/size test. Reviewer PASS (round 1).
- 2026-10-03T11:06Z PX9 DONE (e6d1cc1): new `core/trash.py` (`TRASH_DIR`, `TrashError`, `trash_target`, `move_to_trash` by one `os.rename`, `dir_summary`, `format_size`); `test_a_job_moves_into_the_trash` (4 checks). Reviewer PASS (round 1).
- 2026-10-03T11:14Z PX10 DONE (bc4c7c0): `D` moves the selected job's directory to `<root>/.orcamon-trash/<stamp>/…` after `y`, with every D7 refusal; `ConfirmPrompt`; `test_d_moves_a_job_to_the_trash` (6 checks). Reviewer PASS (round 1).
- 2026-10-03T11:20Z PX11 DONE (bf85a12): README TUI section rewritten (two panels, `t`, CPK/vdW/wireframe, `escape` order, `D`/trash) and `snapshot --help` pasted at COLUMNS=90; SKILL.md `## Working beside a person` sentence added. Reviewer PASS (round 1).

## Backlog

- The Execution section forbids running the suites in parallel, but PX1's acceptance requires a parallel run; the rule could be relaxed now that the timing test uses CPU time. (reviewer PX1)
- `app.py`'s docstring near line 1063 still cites D12 for `_edit_context`; the citation may now be stale. (reviewer PX2)
- The plan's Verification table still says `397 pass lines` for `test_orcamon.py`, but the base after PX2 is 401 and after PX3 402. The plan text is stale. (reviewer PX3)
- Commit 1e19fef carries the implementer's `Co-Authored-By: DeepSeek V4.1 Flash` trailer; cosmetic. (reviewer PX3)
- `tests/test_orcamon.py:576` only checks that "licorice" appears in stderr, which argparse's invalid-choice message satisfies; the assertion could be stronger. (reviewer PX4)
- `core/report.py`'s new 169 lines duplicate `report_lines` for crash-line and scan-max rendering; a shared helper could remove that later. (reviewer PX6)
- `TailPanel._follow` skips the first fill if the job lock is momentarily held, so the panel can show empty for up to 1 s; harmless, matches the documented design. (reviewer PX7)
- `core/trash.py`'s `dir_summary` has no direct assertion in PX9's 4 checks; PX10's confirmation message is expected to exercise it. (reviewer PX9)
- Every PX commit ends with a `Co-Authored-By: DeepSeek V4.1 Flash` trailer after the `Task: PX<id>` line, so the task line is not the literal last line; cosmetic. (reviewer PX3, PX9)
- `MonitorApp.delete_job` returns silently when the row's job is not in `self.jobs`; harmless and unlikely. (reviewer PX10)
- README's one-sentence list of summary rows omits the `path` row `summary_lines` emits. (reviewer PX11)
- README's `v`/`h` geometry sentence reflows awkwardly (`hydrogens. \`i\`` alone on a line); cosmetic. (reviewer PX11)
