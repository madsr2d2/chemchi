# orcamon — review fixes, CREST input files, the skill split — Progress

Plan: `docs/plans/PLAN_ORCAMON_REVIEW.md`. Branch `master` from `master` (`52d5b9a`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RV1 Drop the header bar | DONE | fe42320 | 1 | test_monitor 493, test_orcamon 795; reviewer PASS, no findings; two in-scope docstring edits accepted |
| RV2 Input QM region | DONE | 9b28a1b | 1 | test_monitor 497, test_orcamon 796; reviewer PASS, no findings |
| RV3 Summary shows the input | DONE | 04652d8 | 1 | test_monitor 499, test_orcamon 796; reviewer PASS, no findings; second check read status `running` |
| RV4 Summary wrapping, CREST progress once | DONE | f519ec8, 4dee48a | 2 | test_monitor 500, test_orcamon 798; reviewer PASS. Accepted deviations: cache key is themed markup (not the plan's tuple), and `test_the_tui_runs_headless` reads the widget's `.content` |
| RV5 One boundary-hydrogen warning | DONE | 7ec2a7a | 1 | test_monitor 500, test_orcamon 800; reviewer PASS, no findings |
| RV6 conv and files for xtb/CREST | DONE | 44a5afd | 1 | test_monitor 500, test_orcamon 802; reviewer PASS, no findings |
| RV7 Python 3.11, CREST TOML reader | DONE | 66ea120 | 1 | test_monitor 505, test_orcamon 802; reviewer PASS, no findings |
| RV8 A CREST TOML file is a job | DONE | 938388b | 1 | test_monitor 505, test_orcamon 808; reviewer PASS, no findings; `test_monitor.py` in the Files list was not needed |
| RV9 Read a TOML-driven CREST run | DONE | 0eb993f | 1 | test_monitor 509, test_orcamon 808; reviewer PASS, no findings |
| RV10 check reads a CREST TOML | DONE | 6a754d6 | 1 | test_monitor 509, test_orcamon 815; reviewer PASS, no findings |
| RV11 derive --crest RUNTYPE | DONE | 4ecaa55 | 1 | test_monitor 509, test_orcamon 817 (815-6+8); reviewer PASS. Deviations accepted: no `metavar` so `--help` shows choices; `x1/job.xtb` hand-written with `--chrg 0 --uhf 0` |
| RV12 input describes a CREST TOML | DONE | e7b7b0b | 1 | test_monitor 509, test_orcamon 819; reviewer PASS. Deviation accepted: `_crest_input` takes `source` and optional `name` so the header/JSON can say file vs log |
| RV13 README for CREST and the header | DONE | 8bf9f22 | 1 | test_monitor 509, test_orcamon 819; reviewer PASS. Deviations accepted: reworded a second stale sentence in `## xtb and CREST`; run/input help blocks were already current |
| RV14 Skill directory, print, install, check | DONE | e0a196b | 1 | test_monitor 509, test_orcamon 822 (+3); reviewer PASS, no findings |
| RV15 Split the skill | DONE | 67830e8, c02dd48 | 2 | test_monitor 509, test_orcamon 830; reviewer PASS. `wc -l`: building 19, crest 66, editing 119, monitoring 63, new-jobs 78, SKILL.md 201 (546 total). Round 1 REVISE: editing-checklist was misplaced; moved. Deviation accepted: unnamed test heading string updated to `## Deriving a job` |
| RV16 Skill evaluations | DONE | 4b69789 | 1 | test_monitor 509, test_orcamon 830; reviewer PASS, no findings |
| RV17 The person tries it | DONE | b639bf4 | 1 | Human gate. Q1 yes; Q2 run by the orchestrator: `show` = `CREST · Opt  GFN-FF`, `energies` = cycles 1–4, yes; Q3 "does not look like the CREST is being picked up" → Backlog (a stale project skill shadows the install). Reviewer PASS |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 793 pass, 0 failure(s) |
| RV1 | 493 pass, 0 failure(s) | 795 pass, 0 failure(s) |
| RV2 | 497 pass, 0 failure(s) | 796 pass, 0 failure(s) |
| RV3 | 499 pass, 0 failure(s) | 796 pass, 0 failure(s) |
| RV4 | 500 pass, 0 failure(s) | 798 pass, 0 failure(s) |
| RV5 | 500 pass, 0 failure(s) | 800 pass, 0 failure(s) |
| RV6 | 500 pass, 0 failure(s) | 802 pass, 0 failure(s) |
| RV7 | 505 pass, 0 failure(s) | 802 pass, 0 failure(s) |
| RV8 | 505 pass, 0 failure(s) | 808 pass, 0 failure(s) |
| RV9 | 509 pass, 0 failure(s) | 808 pass, 0 failure(s) |
| RV10 | 509 pass, 0 failure(s) | 815 pass, 0 failure(s) |
| RV11 | 509 pass, 0 failure(s) | 817 pass, 0 failure(s) |
| RV12 | 509 pass, 0 failure(s) | 819 pass, 0 failure(s) |
| RV13 | 509 pass, 0 failure(s) | 819 pass, 0 failure(s) |
| RV14 | 509 pass, 0 failure(s) | 822 pass, 0 failure(s) |
| RV15 | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |
| RV16 | 509 pass, 0 failure(s) | 830 pass, 0 failure(s) |

## Gates

### RV17 — The person tries it (asked 2026-10-06)

Each answer, verbatim.

1. *Start `orcamon tui` on a tree with a multilayer input that has not run. Is the ⭘ bar gone, does the jobs pane's bottom border show the root, and is the QM region drawn with the summary listing regions, frozen atoms, coords and procs?* — **"yes."**
2. *In a scratch directory, `orcamon new` → `orcamon derive --crest ancopt` → `orcamon run` → `orcamon wait` → `show` → `energies`. Does `show` say `CREST · Opt` with `GFN-FF`, and does `energies` list cycles?* — **"you do the test yourself."** The orchestrator ran it (real CREST 3.0.2, water, gfnff, 4 threads) in `/tmp/opencode/rv17-scratch` with scratch XDG dirs:
   - `derive src --crest ancopt --method gfnff --threads 4` exited 0 with 0 errors, 0 warnings (no `geometry_unread` warning).
   - `orcamon run opt` exited 1 without a pid: CREST finished in 0.017 s, inside the default 3 s `--settle` window. A second identical job run with `--settle 0` printed a pid and exited 0.
   - `orcamon wait opt --until done` exited 0 and reported `finished · cycle 4/200 · optimization converged`.
   - `orcamon show opt` printed `CREST · Opt  GFN-FF`, `charge 0 · singlet · 3 atoms   4 procs`.
   - `orcamon energies opt` printed one row per cycle 1–4: -0.327261300, -0.327630600, -0.327654400, -0.327656000 Eh.
   - `opt/job.out` contains the echo block `* INPUT FILE job.toml content (without comments):` with every TOML line, so the log alone says what ran.
   Result: **yes** — `show` names `CREST · Opt` with `GFN-FF`, and `energies` lists cycles.
3. *Run `orcamon skill install` and start a fresh Claude session. Does it find the CREST section when you ask for a conformer search?* — **"does not look like the CREST is being picked up."** (the person's fresh session reported no CREST section in `.claude/skills/orcamon/SKILL.md` and mentioned a separate `run-crest-xtb` skill). The RV17 reviewer found the cause: a stale **project-level** skill at `/home/madsr2d2/masterThesis/.claude/skills/orcamon/SKILL.md` (Oct 2, 522 lines, no "crest") shadows the user-level install. **Resolved 2026-10-06 by the person: "I reinstalled teh skill and now see it when I open a agtent in mkasteThesis".** Recorded as a "no" per the plan → Backlog (now closed).

## Deviations (plan said → evidence → what was done)

- RV4: plan step 3 said the summary cache key is `(plain text, sorted palette items)` stored in `self._rendered_text["summary"]` → `test_statuses_take_the_theme_colours` reads that entry as a string → the themed markup is stored instead; the reviewer accepted it (the key still changes with rows and palette).
- RV4: "Named test changes: none" → the summary is now a Rich `Group`, so `str(render())` returned its repr → `test_the_tui_runs_headless` reads `app.query_one("#summary").content` rendered through a `Console`; the assertion `job.status.value in summary` is unchanged; reviewer accepted.
- RV11: plan step 2 wrote `--crest RUNTYPE` → `metavar="RUNTYPE"` hides the choices that the acceptance requires in `--help` → the option has no metavar, so argparse prints the choices list; no behaviour change; reviewer accepted.
- RV11: the run test's `x1` assertion `"job.xyz --opt --chrg 0 --uhf 0, output "` needed arguments only the old `derive --xtb` wrote → the hand-written `x1/job.xtb` carries `--chrg 0 --uhf 0`; the plan's "If unsure" branch covers this; reviewer accepted.
- RV12: plan step 1's `_crest_input(args, job, doc)` cannot carry the file-vs-log source steps 2 and 3 need → it takes `source` and an optional `name`; behaviour unchanged; reviewer accepted.
- RV13: the plan named only the first stale sentence in `## xtb and CREST` → the next sentence still claimed `--xtb`/`input` need ORCA, false after RV11/RV12 → reworded to `Plain derive, errors, clean and edit --draft`; reviewer accepted.
- RV15: "Named test changes: none" → the plan's own rename of `## A new job from an existing one` to `## Deriving a job` broke `test_the_docs_name_the_job_workflow`'s heading assertion → that string was updated, the `liveness: pidfile` half kept; reviewer accepted.
- RV15: "If unsure" asked for cross-file references to be listed in the progress file (the implementer cannot edit it) → three moved paragraphs now name a section in another file: `editing.md` "the ask rule above" → `new-jobs.md ## Deriving a job`; `SKILL.md` "The conditions are listed in the reference below" and "See `--liveness` in the reference." → `reference.md`; all left verbatim.

## Log

- 2026-10-06T10:42Z RV1 DONE at fe42320, 1 round, reviewer PASS. test_monitor 493, test_orcamon 795.
- 2026-10-06T10:50Z RV2 DONE at 9b28a1b, 1 round, reviewer PASS. test_monitor 497, test_orcamon 796.
- 2026-10-06T10:59Z RV3 DONE at 04652d8, 1 round, reviewer PASS. test_monitor 499, test_orcamon 796.
- 2026-10-06T11:25Z RV4 DONE at f519ec8, 4dee48a, 2 rounds (round 1 REVISE: test read the app cache instead of the widget; fixed), reviewer PASS. test_monitor 500, test_orcamon 798.
- 2026-10-06T11:31Z RV5 DONE at 7ec2a7a, 1 round, reviewer PASS. test_monitor 500, test_orcamon 800.
- 2026-10-06T11:41Z RV6 DONE at 44a5afd, 1 round, reviewer PASS. test_monitor 500, test_orcamon 802. Phase 1 complete.
- 2026-10-06T11:52Z RV7 DONE at 66ea120, 1 round, reviewer PASS. test_monitor 505, test_orcamon 802.
- 2026-10-06T12:05Z RV8 DONE at 938388b, 1 round, reviewer PASS. test_monitor 505, test_orcamon 808.
- 2026-10-06T12:16Z RV9 DONE at 0eb993f, 1 round, reviewer PASS. test_monitor 509, test_orcamon 808.
- 2026-10-06T12:26Z RV10 DONE at 6a754d6, 1 round, reviewer PASS. test_monitor 509, test_orcamon 815.
- 2026-10-06T12:40Z RV11 DONE at 4ecaa55, 1 round, reviewer PASS. test_monitor 509, test_orcamon 817 (derive test 6 -> 8 checks).
- 2026-10-06T12:49Z RV12 DONE at e7b7b0b, 1 round, reviewer PASS. test_monitor 509, test_orcamon 819.
- 2026-10-06T13:02Z RV13 DONE at 8bf9f22, 1 round, reviewer PASS. test_monitor 509, test_orcamon 819. Phase 2 complete.
- 2026-10-06T13:15Z RV14 DONE at e0a196b, 1 round, reviewer PASS. test_monitor 509, test_orcamon 822.
- 2026-10-06T13:35Z RV15 DONE at 67830e8, c02dd48, 2 rounds (round 1 REVISE: editing checklist misplaced; moved), reviewer PASS. test_monitor 509, test_orcamon 830.
- 2026-10-06T13:44Z RV16 DONE at 4b69789, 1 round, reviewer PASS. test_monitor 509, test_orcamon 830.
- 2026-10-06T14:16Z RV17 DONE at b639bf4 (gate record), 1 round, reviewer PASS. Suites unchanged: test_monitor 509, test_orcamon 830. All 17 tasks DONE.
- 2026-10-06: RV17 gate 3 closed by the person — after reinstalling the skill in masterThesis they now see the CREST section there.

## Backlog

- RV1: the README line about the jobs pane's bottom border is ~90 chars wide while the surrounding paragraph wraps at ~75; it could be re-wrapped.
- RV2: `build_report` calls `job.qm_region()` twice; a local variable would be cleaner (harmless).
- RV3: the `threads` (non-ORCA resources) row is not covered by a test, since the fixture is an ORCA job.
- RV4: the plan's step 3 wording (a tuple in `_rendered_text["summary"]`) conflicts with `test_statuses_take_the_theme_colours`; the plan text should be corrected.
- RV4: `summary_lines` skips `progress` by setting `progress = ""` rather than an explicit early skip (behaves the same).
- RV5: the `k > 6` ("and N more") branch has no automated test; it was checked by hand only.
- RV7: `toml_input` accepts `True` for `chrg`, `uhf` or `threads`, since `bool` subclasses `int` (unlikely edge case).
- RV9: the CREST frame attach (`crestopt.log`, frame c-1 = cycle c) has no test; checked by hand only.
- RV9: `_ensemble_path`'s `("Protonate", "Deprotonate", "Tautomerize")` tuple duplicates knowledge next to `cresttoml.ENSEMBLE_FILES`; it could be a `cresttoml` constant.
- RV10: the `doc is None` → `job_file` error branch in `check_crest_job` cannot be reached through the dispatch (harmless; the task asked for it).
- RV10: `freeze` parsing scans every digit run in the string, so unusual syntaxes like `"atoms: 1,2"` would also be scanned (within the spec).
- RV11: the new derive test no longer checks the exact first text line, the check-summary last line, or the JSON `draft` key set (the plan's 8 checks do not list them).
- RV11: no test coverage for `--charge`/`--mult` overrides, the `--threads < 1` refusal, the `--md-length <= 0` refusal, or `--solvent` (the plan did not list them).
- RV12: `_crest_input` also reads `ensemble_input` as a fallback for `input_ensemble` (undocumented extra, harmless).
- RV12: the log-echo path (`source: "log"`) and the dynamics/freeze lines have no test; checked by hand only.
- RV14: `orcamon skill --file SKILL.md` is accepted because `--file` reads `all_files`, though the help says "other files".
- RV14: a directory at a skill file's path hits `--check`'s generic `OSError` branch ("cannot read", exit 1); reasonable but undocumented.
- RV15: the plan's RV15 "Named test changes: none" should have listed `test_the_docs_name_the_job_workflow`.
- RV15: three moved paragraphs name a section now in another file (see Deviations); the planner should reword them.
- RV16: the implementer's commit trailer reads `Co-Authored-By: DeepSeek V4.1 Flash`; the reviewer noted this as a plan-loop matter, not a rubric failure.
- RV17 gate 2: `orcamon run` exits 1 (and prints no pid) when a CREST job genuinely finishes inside the default 3 s `--settle` window (water ancopt finishes in 0.017 s); `wait`/`show` then report it finished. Documented design, but UX friction.
- RV17 gate 3 (the person's words): "does not look like the CREST is being picked up." — their fresh session found no CREST section. Cause found by the RV17 reviewer: `/home/madsr2d2/masterThesis/.claude/skills/orcamon/SKILL.md` is a project-level skill (last written Oct 2 22:01, 522 lines, zero "crest" mentions, shown as modified in git) that Claude Code prefers over the user-level `~/.claude/skills/orcamon/`. **CLOSED 2026-10-06: the person reinstalled the skill and now sees it in a masterThesis agent ("I reinstalled teh skill and now see it when I open a agtent in mkasteThesis").** The user-level install was already current (`crest.md` present, `SKILL.md` links `(crest.md)`).
- RV17: a future gate wording for question 3 should say which directory to start the fresh session in, and warn that project-level skill copies shadow the installed one.
