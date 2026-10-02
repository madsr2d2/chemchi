# orcamon — set an angle, draft a job in one command, and edit in the TUI (DE1–DE9)

**Written:** 2026-10-02. **Verified against:** `master` at `eb09222` (both suites run, every hand-derived value below checked against a prototype of `set_angle` on this commit, and the prototype run read-only on the real 137-atom geometry the motivating session edited).
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_DIRECT_EDIT_PROGRESS.md` (template at the end).

An agent asked to "enlarge the angle to 100" on atoms the person had picked in the TUI took 23 turns and 257 s of model time for a 1.8° change. The time went on four gaps: `orcamon edit` cannot set an angle (≈125 s of improvised numpy, an off-by-one atom line and a sign error); the person's pick put the vertex on an atom not bonded to both arms, and nothing said so (53 s plus a question); turning an edited XYZ into a runnable job is five manual steps (≈70 s); and the skill never says "do not compute coordinates yourself". This plan adds `orcamon edit --set-angle`, `orcamon edit --draft DIR` (a new, checked job directory, shown in the person's TUI, in one command), an `as edit` line and a `note` in `orcamon view`, and an editor in the TUI itself: with atoms picked, `e` types a value, `+`/`-` nudge it, the pane previews the result and `w` writes it as a draft job. **The goal a deviation must still meet:** the motivating request is one `orcamon view` and one `orcamon edit … --draft` for an agent, and a few keys for the person; nothing is ever written into an existing directory or file, nothing starts ORCA, and every existing command, key, output and JSON document behaves as before (the only JSON changes are the new keys of D6).

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_edit/xdg XDG_STATE_HOME=/tmp/orcamon_edit/state .venv/bin/python tests/test_monitor.py` | 266 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_edit/xdg XDG_STATE_HOME=/tmp/orcamon_edit/state .venv/bin/python tests/test_orcamon.py` | 334 `pass` lines, last line `0 failure(s)` | ~35 s; give the bash call a timeout of at least 180000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_edit/xdg /tmp/orcamon_edit/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs. A new test is added to the list right after the test the task names.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- any existing test fails and the fix would mean changing that test's assertion, expected value or tolerance;
- an existing command's text output or JSON keys change in a way this plan does not name (D6 lists every JSON change);
- a Textual behaviour the TUI tasks rely on (key names `plus`/`minus`, `Widget.notify` reaching `App.notify`, a modal screen's `Input`) does not hold in the installed Textual 8.2.8;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never touch `/home/madsr2d2/masterThesis`**: no reads, no writes, no `orcamon skill install` against it. Every test builds a synthetic tree.
- **Never start ORCA**, real or fake: no task here runs a job. Never signal a process.
- Never let a test or a manual command read or write the person's own state or cache: tests set `XDG_STATE_HOME` as § Conventions says; every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_edit/xdg` and `XDG_STATE_HOME=/tmp/orcamon_edit/state`. Anything that starts the TUI sets `HERDR_ENV=0`.
- Never write into an existing directory or over an existing file from `orcamon edit` or the TUI: a draft directory must not exist, and an `-o` file must not exist.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value or tolerance.
- Never define the same top-level name in both `tests/test_monitor.py` and `tests/test_orcamon.py`.
- Never add a dependency. `core` and `cli` import only the standard library at module level (`test_the_core_needs_only_the_standard_library` imports every `orcamon.core` and `orcamon.cli` module with the TUI's dependencies refused); `core/draft.py` is one of them.
- Never change `REPORT_SCHEMA` or `steer.STEER_SCHEMA`, and never remove or rename an existing JSON key. The only new keys are D6's.
- Never put a project's paths, job names or chemistry into orcamon's package code or its shipped skill (`test_the_skill_is_general`).
- Never add a fenced code block containing an `orcamon …` line to `src/orcamon/SKILL.md`: `test_the_skill_examples_run` executes every such line. Mention commands in prose, in backticks.
- Never change `geometry.bonds()`, `BOND_CUTOFF`, `edit.bonded_pairs()` or its cutoffs.

## Scope

**In scope:** `edit.set_angle`, `edit.set_value`, `edit.selection_problem`, `edit.set_text`; `orcamon edit --set-angle`; `core/draft.py` and `orcamon edit --draft`; the `as edit`, `note` and `draft` lines of `orcamon view` and the keys the TUI publishes for them; the TUI editor (`e`, `+`, `-`, `escape`, `w`); README and the shipped skill; tests.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | `--set-angle A B C DEG`: B is the vertex. One ARM (the side of the bond B–A holding A, or of B–C holding C) turns rigidly about the axis through B perpendicular to the A-B-C plane, so every bond length is kept. The arm with fewer atoms moves; a tie moves C's; an arm whose bond is in a ring cannot move; `--move A` or `--move C` picks the arm. The target lies strictly between 0 and 180 degrees. | user (asked for angle edits), planner (design), 2026-10-02 |
| D2 | An angle whose vertex is not bonded to both outer atoms is refused, and the message names the bond angle of the same three atoms when one exists (the motivating pick, 134-133-135, gets "the bond angle of these atoms is 133-134-135, now 98.2°"). Three atoms in a line are refused: the plane is undefined. | planner, 2026-10-02 |
| D3 | One dispatcher, `edit.set_value(atoms, selection, value, move=None)`, sets the distance (2 atoms), angle (3) or dihedral (4) between picked atoms; the TUI uses it, and `edit.selection_problem` (the refusal that edit would give at the current value, or None) feeds the TUI's refusals and the view's `note`. The TUI and the CLI cannot diverge. | planner, 2026-10-02 |
| D4 | A draft is a NEW directory (it must not exist; its parent must) holding `<stem>.inp` and `<stem>.xyz`, `<stem>` the source input's. The input is the source input's text with `# orcamon draft: <note>` as a new first line and its `*` geometry (a `* xyz` block through its closing `*`, or a `* xyzfile` line) replaced by `* xyzfile <charge> <mult> <stem>.xyz`. Nothing else is copied; a double-quoted name in the input that is a file beside the source input (a `%moinp` guess, a Hessian) is reported as a warning. Only `* xyz` and `* xyzfile` inputs; the geometry must hold the whole system (`Job.system_atoms()`), so a QM-only printed block is refused. | planner, 2026-10-02 |
| D5 | `orcamon edit --draft DIR` checks the draft with `orcamon check`'s findings, prints them, exits 1 on a check error but keeps the files, and — like `orcamon run` — queues a focus to a live TUI whose root holds the draft, with the edited atoms picked, unless `--no-focus`. `-o FILE` and `--draft DIR` are a required, mutually exclusive pair. | planner, 2026-10-02 |
| D6 | JSON changes, all additive and deliberate: `edit --json` gains `draft` (null with `-o`; `edit.kind` gains the value `set-angle`; `fixed_side` may be null for an angle); the TUI's view document gains `as_edit`, `selection_note` and `draft`. `REPORT_SCHEMA` and `STEER_SCHEMA` stay 1: older readers ignore the new keys and `orcamon view` prints an older document exactly as before. | planner, 2026-10-02 |
| D7 | The TUI editor: `e` (2-4 atoms picked) opens a prompt pre-filled with the value; enter previews. `+`/`-` step the target by 0.05 Å, 1° (angle) or 5° (dihedral), starting from the measured value when there is no preview. `escape` discards; `w` writes. A preview is always recomputed from the geometry the pane shows, never from the previous preview, so "was" always names the job's own value. Nothing is written before `w`. | user (asked for the editor), planner (keys and steps), 2026-10-02 |
| D8 | The TUI writes an edit that makes a new bond (the person sees it; the title and a warning say so). The CLI keeps refusing it without `--allow-new-bonds`, because an agent does not see the picture. | planner, 2026-10-02 |
| D9 | A preview is dropped, with a warning, when the pane stops showing the geometry it was made on (another job, a scrub, a new cycle of a running job), when a mode animation starts, and when the picked atoms change. | planner, 2026-10-02 |
| D10 | `w`'s prompt is pre-filled with `<job dir>_edit<N>` beside the job directory, N the first free from 1 (`<root>/edit<N>` when the job is the root itself). A path outside the TUI's root is refused: the TUI could not show it. After writing, the TUI shows the draft with the same atoms picked through its own focus path (`b` goes back) and does not touch the `focus` answer an agent's `orcamon focus` waits for. | planner, 2026-10-02 |
| D11 | A TUI on a remote mirror refuses `e`, `+`, `-` and `w` ("drafts are written on the machine that holds the jobs"), as the CLI already refuses `edit` on a remote root. | planner, 2026-10-02 |
| D12 | The skill gains the rule: if `orcamon edit` cannot make the change, say so and ask; never compute coordinates or write geometry code yourself. | planner, 2026-10-02 |
| D13 | This plan installs the skill nowhere: `src/orcamon/SKILL.md` changes, and the person refreshes installed copies themselves. | planner, 2026-10-02 |
| D14 | Commits go straight to `master`, one per task. The tree was clean at `eb09222`; the plan is committed by itself before the run, and the orchestrator starts the progress file. | user, 2026-10-02 |

## Facts (verified 2026-10-02)

**Environment.** Repository `/home/madsr2d2/dev/orcamon`, interpreter `.venv/bin/python` (Python 3.12.3), Textual 8.2.8. In Textual 8.2.8 the key names of `+` and `-` are `plus` and `minus` (`textual.keys._character_to_key`), `Widget.notify(...)` calls `self.app.notify(...)`, and `pilot.press("plus")` sends `+`.

**`src/orcamon/core/edit.py`** (333 lines). `bonded_pairs(atoms) -> list[tuple[int,int]]` (sorted, `i < j`). `class EditError(ValueError)`. `@dataclass EditResult(atoms, moved, fixed, mover, fixed_side: int, new_bonds, closest, before=None, after=None)`. Private helpers: `_component(n, pairs, start, cut) -> list[int]`; `_sides(atoms, pairs, i, j, need_bond) -> (i's side, j's side)`, raising `EditError(f"atoms {i} and {j} are not bonded: {d:.2f} Å apart")`, `EditError(f"the bond {i}-{j} is in a ring: both sides stay connected, so neither can move alone")` or `EditError(f"atoms {i} and {j} are {d:.2f} Å apart in one connected fragment: moving either would bend it")`; `_choose(side_i, side_j, i, j, move) -> (fixed, mover, moved)`; `_rotate(atoms, moved, fixed, mover, degrees) -> list` (Rodrigues about the axis fixed→mover through `fixed`); `_contacts(before_pairs, after, moved, edited) -> (new_bonds, closest)`. Public: `rotate_bond(atoms, i, j, degrees, move=None)`, `set_dihedral(atoms, a, b, c, d, target, move=None)`, `set_distance(atoms, i, j, target, move=None)`, `bond_changes(before_atoms, after_atoms)`. Atoms are `(element, x, y, z)` tuples. `edit.py` imports `bonds, measure` from `.geometry`.

**`src/orcamon/core/geometry.py`.** `measure(atoms, indices) -> (kind, value)` with kind `distance`/`angle`/`dihedral`; raises `ValueError` for a count outside 2-4, an atom out of range or a repeated atom. `measurement_text(kind, indices, value)` gives `distance 0-1: 0.960 Å` / `angle 1-0-2: 104.5°`. `describe_measurement(atoms, indices)`. `parse_atom_list(text, n)`. `read_xyz(path)`.

**`src/orcamon/core/report.py`.** `geometry_shown(job, point) -> (atoms, shown)` (line 461) and `describe_point(point) -> str` (line 502; `"cycle 2"`, `"input geometry"`, `"input geometry, job.xyz"`, or `""`).

**`src/orcamon/core/orca_input.py`.** `_COORDS_RE` (line 40) matches `^\s*\*\s*(xyzfile|xyz|internal|int|gzmtfile|gzmt|pdbfile)\s+(-?\d+)\s+(\d+)(?:[ \t]+(\S+))?` with `re.I | re.M`; group 1 the form, 2 charge, 3 multiplicity, 4 the file. Because of `^\s*` a match may START on a blank line before the `*` line. `JobInput.coords_kind` is the lowercased form or `"%coords"`.

**`src/orcamon/core/job.py`.** `Job(job_dir, stem, root, label=None)`; `job.refresh(liveness, now=None, quiet_after=...)`; `job.inp_path`, `job.out_path`, `job.state.path` (the directory), `job.state.stem`, `job.input`, `job.file_geometry`, `job.system_atoms() -> int | None` (the largest of every count the job offers). `Liveness(alive, source)` from `core/liveness.py` (`Liveness(None, "mtime")` is "cannot tell").

**`src/orcamon/core/inputcheck.py`.** `check_input(job) -> InputCheck(atoms, electrons, charge, mult, errors, warnings)`, each finding `Finding(code, message)`. Fixture F as an input (`! B97-3c Opt`, `* xyz 0 1`) checks as `0 error(s), 0 warning(s) · 5 atoms, 22 electrons, charge 0, multiplicity 1`; with `* xyz 0 2` it gives `error: 22 electrons cannot have multiplicity 2: it needs an odd number` and `1 error(s), 0 warning(s) · 5 atoms, 22 electrons, charge 0, multiplicity 2` (exit 1).

**`src/orcamon/cli/__init__.py`.** `build_parser()` (line 77). The `edit` parser (line 147): `add("edit", "write a changed copy of a geometry: rotate a bond, set a dihedral or a distance", "orcamon edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz", commands.cmd_edit)`, a required mutually exclusive group `what` with `--rotate-bond` (nargs 3), `--set-dihedral` (nargs 5), `--set-distance` (nargs 3), then `-o/--output` (`required=True`), `--move`, `--allow-new-bonds`, `--cycle`, `--step`, `--point`, `_output(p, lines=False)`.

**`src/orcamon/cli/commands.py`** (1669 lines). Imports `edit, inputcheck, steer` from `..core`, and `_check_in_range, measure, measurement_text, parse_atom_list` from `..core.geometry`. `class UsageError(Exception)` (exit 2 through `_error`); `EXIT_OK`, `EXIT_JOB_BAD` (1). `_load(args, arg) -> Job` (line 188) resolves a path or label under `--root`. `_requested_point(args, job)` (line 589). `cmd_edit` (line 659): refuses an existing `-o` first, parses the flag's values, checks the range, calls the edit, builds `lines` = [action, `moved {k} of {n} atoms, the {mover} side{split}; --move {fixed} moves the other {fixed_side}`, `closest new contact: …`, `new bond: …`…], builds `doc` (keys `job, point, edit, before, after, moved, moved_qm, moved_environment, fixed_side, closest, new_bonds, written`), refuses new bonds unless `--allow-new-bonds`, writes the XYZ with comment `f"{job.label} · {describe_point(point) or 'latest'} · {action}"` and atom lines `f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}"`, prints `wrote {args.output} ({n} atoms)`. `cmd_check` (line 783) prints `error: …`/`warning: …` lines and the summary line `{e} error(s), {w} warning(s) · {detail}`. `cmd_view` (line 1044) prints `selection`, `elements`, `as measure`, `as XYZ` rows with labels padded to 11 columns. `_queue_focus(view, file, atoms=(), …)` (line 1105) writes a focus request; `cmd_run` (line 880) shows how it is queued: `view = steer.current_view()`, `file = job.inp_path.resolve()`, only when `file.is_relative_to(Path(view["root"]))`, then prints `queued for the TUI (pid {view['pid']})`. `REMOTE_REFUSED` already contains `edit`.

**`src/orcamon/tui/app.py`** (2046 lines). `GEOMETRY_BINDINGS` (line 401): `left right up down d l f x i I s v h p o 0 [ ] ctrl+arrows`; the app binds `q r m b`; the chart binds `left right end a`. `e`, `w`, `plus`, `minus` and `escape` are free in the geometry pane. `class AtomPrompt(ModalScreen)` (line 433) is the model for a prompt: a `Static` text and an `Input`, `on_input_submitted` dismisses with the value, `key_escape` dismisses with None. `class RotatableGeometryImage(Widget)` (line 467) is the base of `KittyGeometryImage` (912), `TextGeometry` (1074) and `HerdrGeometryImage` (1125); every pane reads its atoms through `_atoms_for(job, point)` (a `@staticmethod` at line 581, returning `geometry_shown(job, point)[0]`), called as `self._atoms_for(...)` at lines 647, 839, 867, 991, 1039, 1106, 1214, 1242, and draws `self._apply_mode(atoms, job)`. `self.selection` is a tuple; `set_selection(atoms)` (848); `_start_mode_at` (747) starts every mode animation (`i`, `I`, `show_mode`); `clear_mode` (777); `_stop_modes`. `self._input.request()` asks for a redraw; `self.app.update_detail()` re-renders everything. `MonitorApp` (1291): `self.root`, `self.mirror` (a `remote.Mirror` with `.spec`, or None), `self._pending_focus`, `self._last_focus`, `self._back`; `_check_focus` (1561) takes a pending focus request, rescans once for a job not yet discovered, sets `_back`, selects the job, picks the atoms, notifies `agent: showing {label} (b goes back)` and calls `_finish_focus` (1623), which sets `_last_focus` (published as the view document's `focus`) and notifies `agent's focus not shown: …` on failure. `_render_detail` (line 1911) calls `chart.show_job(job)`, `point = chart.selected_point()`, `geometry.show_job(job, point)`, `self._title_geometry(geometry, job, point)` and `self._publish_view(job, point)`. `_publish_view` builds the view document (keys `schema pid host root job geometry mode selection measurement as_xyz atoms_shown selection_atoms as_measure focus`, plus `updated_unix_s`) and writes it only when it changed. `_title_geometry` measures the picked atoms on `geometry_shown(job, point)[0]`.

**Fixtures and hand-derived values** (each checked with a prototype at `eb09222`):

- F = `[("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0), ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]`; `bonded_pairs(F) == [(0, 1), (0, 2), (1, 3), (3, 4)]`.
  - angle 0-1-3 = 116.565051° (u = (−1.5, 0, 0), v = (0.5, 1, 0), cos = −1/√5).
  - `set_angle(F, 0, 1, 3, 90.0)`: arms {0, 2} and {3, 4} tie, so C's arm moves: `moved == [3, 4]`, `fixed == 0`, `mover == 3`, `fixed_side == 2`; axis (A−B)×(C−B) = (0, 0, −1.5); turn by 90 − 116.565051 = −26.565051°; O3 → (1.5, 1.118034, 0.0), H4 → (1.5, 1.118034, 1.0); atoms 0, 1, 2 unchanged; `after == 90.0`; distance 1-3 stays 1.118034 and 3-4 stays 1.0; `new_bonds == []`; `closest` rounds to (2.1213, 0, 4).
  - `set_angle(F, 0, 1, 3, 90.0, move=0)`: `moved == [0, 2]`; C0 → (0.158359, 0.67082, 0.0), H2 → (0.158359, 1.788854, 0.0); `after == 90.0`; `closest` rounds to (2.0035, 2, 3).
  - angle 1-3-4 = 90.0°; distance 1-4 = 1.5 Å; distance 2-4 = 2.692582 Å.
  - CLI text for `--set-angle 0 1 3 90`: `set angle 0-1-3 to 90.0° (was 116.6°)`, `moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2`, `closest new contact: 0 C-4 H 2.121 Å`.
- RING = `[("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]` (all three bonded).
- RING2 = RING + `[("H", 2.0, -0.9, 0.0)]`: H3 bonded to C1 only (1.0296 Å); `set_angle(RING2, 0, 1, 3, 100.0)` moves `[3]`, `fixed_side is None`, `after` rounds to 100.0.
- LINE = `[("C", 0.0, 0.0, 0.0), ("C", 1.2, 0.0, 0.0), ("H", 2.2, 0.0, 0.0)]`: bonds (0, 1), (1, 2); angle 0-1-2 = 180.0°.
- The water fixture `_water_job(root, name)` in `tests/test_orcamon.py` (line 185): input `! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n`, an output with two cycles. Latest geometry (`cycle 2`): O0 (0.2, 0, 0), H1 (1.16, 0, 0), H2 (−0.04, 0.93, 0); `system_atoms() == 3`; angle 1-0-2 = 104.4702941° (title `angle 1-0-2: 104.5°`); distance 0-1 = 0.960 Å; distance 1-2 = 1.518 Å (H-H, not bonded); `describe_point` of the latest is `cycle 2`. Setting distance 0-1 to 1.010 moves H1 (the smaller side) to (1.21, 0.0, 0.0).
- The motivating case (real geometry, read-only): `set_angle(atoms, 133, 134, 135, 100.0)` moves `[135]` only, from 98.175° to 100.0°, keeps O134–H135 at 0.9823 Å, and leaves angle 134-133-135 at 30.52°.

**Test helpers.** `tests/test_orcamon.py`: `check(label, ok, detail="")`, `_orcamon(argv)` (in-process: code, stdout, stderr), `_json(argv)` (code, doc, err), `_water_job`, `_DONE`; TUI tests drive `MonitorApp(root, liveness="mtime", graphics="text", notify_mode="off")` with `app.run_test(size=(180, 50))`, as `test_the_tui_selects_atoms_by_number` (line 1465) and `test_the_tui_publishes_the_numbering_it_shows` (line 1731) do, the latter also showing how a test points `XDG_STATE_HOME` at its own temporary directory and reads the published document with `steer.read_json(steer.view_path())`. `tests/test_monitor.py`: `check`, and the edit tests `test_the_edit_bond_rule` (line 2248) and `test_edits_move_one_side_and_report_contacts` (line 2269).

**README.** The `orcamon --help` block starts at line 386 and the `### \`orcamon edit\`` block at line 673; both are the exact output of `COLUMNS=90 .venv/bin/orcamon --help` and `COLUMNS=90 .venv/bin/orcamon edit --help` at `eb09222`. The TUI keys paragraph is at lines 152–169; `## Changing a geometry` at line 285.

## Conventions

- Error messages are the exact strings this plan gives, including `Å`, `°` and the em-free punctuation shown.
- Core functions raise `EditError` (edit) or `DraftError` (draft); the CLI turns them into `UsageError` (exit 2); the TUI shows them with `self.notify(str(exc), severity="error")` and changes nothing.
- Coordinates in tests are compared rounded to 6 decimals, distances in `closest` to 4, as the existing edit tests do.
- A TUI test that publishes or reads a view document, or runs `edit --draft` in-process, sets `os.environ["XDG_STATE_HOME"]` to its own `tempfile.TemporaryDirectory()` for its whole body and restores the old value in a `finally`, as `test_the_tui_publishes_the_numbering_it_shows` does.
- A TUI test that needs the messages the TUI showed wraps `app.notify` once the app runs: `seen = []`, `real = app.notify`, `app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]`.
- New docstrings and comments follow the surrounding style: say why, name the decision (`(D4)`).

---

# Phase 1 — angles

### DE1 — `set_angle`, `set_value`, `selection_problem` and `set_text` in the edit core

**Why:** `orcamon edit` has no angle setter (`src/orcamon/core/edit.py` offers rotate, dihedral and distance only), which cost the motivating session ≈125 s of hand-written rotations with a sign error; the TUI editor and the view's note need one function for 2, 3 or 4 picked atoms.
**Depends on:** none.
**Files:** `src/orcamon/core/edit.py`, `tests/test_monitor.py`.

**Do:**
1. Split `_rotate` into a general `_turn(atoms, moved, origin, axis, degrees) -> list` (Rodrigues' formula about the unit `axis` through the point `origin`, the same arithmetic `_rotate` does today) and keep `_rotate(atoms, moved, fixed, mover, degrees)` as `_turn(atoms, moved, atoms[fixed][1:], <the vector fixed→mover>, degrees)`. Existing results must not change.
2. Change `EditResult.fixed_side` to `int | None` and say in the docstring that it is None for an angle whose other arm is in a ring.
3. Add `set_angle(atoms, a, b, c, target, move=None) -> EditResult` (D1, D2), in this order:
   - `pairs = bonded_pairs(atoms)`. For `x` in `(a, c)`, in that order: if `(min(b, x), max(b, x))` is not in `pairs`, raise `EditError(f"the angle {a}-{b}-{c} is not a bond angle: {b} is not bonded to {x} ({d:.2f} Å)" + hint)` with `d` the b–x distance and `hint` = `f"; the bond angle of these atoms is {p}-{v}-{q}, now {value:.1f}°"` when some `v` in `(a, c)` is bonded to both other atoms of `{a, b, c}` (the first such `v` in the order a, c; `p < q` the other two; `value = measure(atoms, [p, v, q])[1]`), else `""`.
   - Each arm: `side_x, err_x` = `(_sides(atoms, pairs, b, x, True)[1], None)`, or `(None, exc)` when `_sides` raises `EditError` (a ring bond).
   - Choose the arm: `move is None` → C's arm when it can move and (A's cannot or `len(side_c) <= len(side_a)`), else A's; neither can → `EditError(f"the bonds {b}-{a} and {b}-{c} are both in a ring: neither arm can move alone")`. `move == c` or `move == a` → that arm, raising its `err_x` when it cannot move. Any other `move` → `EditError(f"--move takes {a} or {c}, the outer atoms of the angle")`.
   - `mover` = the chosen outer atom, `fixed` = the other outer atom, `moved` = the mover's side, `fixed_side` = `len` of the other arm's side or None when it cannot move.
   - `current = measure(atoms, [a, b, c])[1]`. If `abs(math.sin(math.radians(current))) < 1e-6`, raise `EditError(f"the angle {a}-{b}-{c} is {current:.1f}°: its atoms are in a line, so the plane to turn in is undefined")`.
   - If not `0 < target < 180`, raise `EditError("an angle must lie strictly between 0 and 180 degrees")`.
   - `axis` = (P_fixed − P_b) × (P_mover − P_b); `after = _turn(atoms, moved, atoms[b][1:], axis, target - current)`. (Turning the mover's arm by +δ about this axis opens the angle by δ.)
   - `new_bonds, closest = _contacts(pairs, after, moved, (min(b, mover), max(b, mover)))`; return `EditResult(atoms=after, moved=sorted(moved), fixed=fixed, mover=mover, fixed_side=fixed_side, new_bonds=new_bonds, closest=closest, before=current, after=measure(after, [a, b, c])[1])`.
4. Add `set_value(atoms, selection, value, move=None) -> EditResult`: 2 atoms → `set_distance(atoms, i, j, value, move)`, 3 → `set_angle(atoms, a, b, c, value, move)`, 4 → `set_dihedral(atoms, a, b, c, d, value, move)`; any other count → `EditError("pick 2, 3 or 4 atoms: a distance, an angle or a dihedral")`.
5. Add `selection_problem(atoms, selection) -> str | None` (D3): None when the count is not 2-4 or `measure(atoms, selection)` raises `ValueError` (out of range, repeated); otherwise `set_value(atoms, selection, measure(...)[1])` and the `EditError` message it raises, or None.
6. Add `set_text(selection, result) -> str`: `set distance {i}-{j} to {after:.3f} Å (was {before:.3f} Å)`, `set angle {a}-{b}-{c} to {after:.1f}° (was {before:.1f}°)`, `set dihedral {a}-{b}-{c}-{d} to {after:.1f}° (was {before:.1f}°)` by `len(selection)`, using `result.before`/`result.after`.
7. Extend the module docstring by one paragraph on the angle (D1). In `tests/test_monitor.py` add `test_set_angle_turns_one_arm()`, registered right after `test_edits_move_one_side_and_report_contacts`, with F, RING, RING2 and LINE of § Facts, and exactly these 13 checks:
   1. `set_angle(F, 0, 1, 3, 90.0)`: `moved == [3, 4]`, `fixed == 0`, `mover == 3`, `fixed_side == 2`, `round(before, 6) == 116.565051`, `round(after, 6) == 90.0`.
   2. Its atoms: O3 rounds to `("O", 1.5, 1.118034, 0.0)`, H4 to `("H", 1.5, 1.118034, 1.0)`, atoms 0, 1, 2 equal F's.
   3. Its bonds keep their lengths (distance 1-3 rounds to 1.118034, 3-4 to 1.0), `new_bonds == []` and `closest` rounded to 4 is `(2.1213, 0, 4)`.
   4. `set_angle(F, 0, 1, 3, 90.0, move=0)`: `moved == [0, 2]`, C0 `("C", 0.158359, 0.67082, 0.0)`, H2 `("H", 0.158359, 1.788854, 0.0)`, `round(after, 6) == 90.0`, closest `(2.0035, 2, 3)`.
   5. `set_angle(F, 3, 1, 4, 100.0)` raises `"the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); the bond angle of these atoms is 1-3-4, now 90.0°"`.
   6. `set_angle(F, 0, 1, 4, 100.0)` raises `"the angle 0-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å)"`.
   7. `set_angle(RING2, 0, 1, 3, 100.0)`: `moved == [3]`, `fixed_side is None`, `round(after, 6) == 100.0`; and `set_angle(RING2, 0, 1, 3, 100.0, move=0)` raises `"the bond 1-0 is in a ring: both sides stay connected, so neither can move alone"`.
   8. `set_angle(RING, 0, 1, 2, 70.0)` raises `"the bonds 1-0 and 1-2 are both in a ring: neither arm can move alone"`.
   9. `set_angle(LINE, 0, 1, 2, 120.0)` raises `"the angle 0-1-2 is 180.0°: its atoms are in a line, so the plane to turn in is undefined"`.
   10. `set_angle(F, 0, 1, 3, 180.0)` and `set_angle(F, 0, 1, 3, 0.0)` both raise `"an angle must lie strictly between 0 and 180 degrees"`, and `set_angle(F, 0, 1, 3, 90.0, move=2)` raises `"--move takes 0 or 3, the outer atoms of the angle"`.
   11. `set_value` dispatches: `set_value(F, (0, 1), 2.0).atoms == set_distance(F, 0, 1, 2.0).atoms`, `set_value(F, (0, 1, 3), 90.0).atoms == set_angle(F, 0, 1, 3, 90.0).atoms`, `round(set_value(F, (2, 0, 1, 3), -60.0).after, 6) == -60.0`, and `set_value(F, (0,), 1.0)` raises `"pick 2, 3 or 4 atoms: a distance, an angle or a dihedral"`.
   12. `selection_problem`: `(3, 1, 4)` gives check 5's message, `(0, 1, 3)` gives None, `(2, 4)` gives `"atoms 2 and 4 are 2.69 Å apart in one connected fragment: moving either would bend it"`, `(0,)` and `(0, 99)` give None.
   13. `set_text((0, 1, 3), set_angle(F, 0, 1, 3, 90.0)) == "set angle 0-1-3 to 90.0° (was 116.6°)"`, `set_text((0, 1), set_distance(F, 0, 1, 2.0)) == "set distance 0-1 to 2.000 Å (was 1.500 Å)"`, `set_text((2, 0, 1, 3), set_dihedral(F, 2, 0, 1, 3, -60.0)) == "set dihedral 2-0-1-3 to -60.0° (was 0.0°)"`.

**Acceptance:**
- `test_set_angle_turns_one_arm` passes all 13 checks; `test_edits_move_one_side_and_report_contacts` passes unchanged.
- `tests/test_monitor.py`: 279 `pass` lines, `0 failure(s)`. `tests/test_orcamon.py`: 334 `pass` lines, `0 failure(s)`.
- `git diff` of `tests/` adds lines only.

### DE2 — `orcamon edit --set-angle`

**Why:** the agent needs the angle setter on the command line (D1); the existing `edit` tests guard that the other three edits print exactly as before.
**Depends on:** DE1.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. In the `edit` parser: change the description to `"write a changed copy of a geometry: rotate a bond, set a distance, an angle or a dihedral"` and add to the `what` group, between `--set-dihedral` and `--set-distance`: `--set-angle`, `nargs=4`, `metavar=("A", "B", "C", "DEG")`, help `"turn one arm of the angle A-B-C about the vertex B until the angle is DEG degrees"`. Change `--move`'s help to `"move the side of this atom: one of the edited bond's, or an angle's outer atom (default: the smaller side)"`.
2. In `cmd_edit`: parse `args.set_angle` like the others (`kind = "set-angle"`, `edit_atoms = [a, b, c]`, `value` a float) and call `edit.set_angle(point.atoms, *edit_atoms, value, move=args.move)`.
3. Build the `action` text of the three set kinds with `edit.set_text(edit_atoms, result)` (rotate-bond keeps its own line). The existing outputs must be identical.
4. Line 2: when `result.fixed_side is None`, end it with `f"; the {result.fixed} side is in a ring and cannot move"` instead of `f"; --move {result.fixed} moves the other {result.fixed_side}"`.
5. In `tests/test_orcamon.py` add `test_edit_sets_an_angle()`, registered right after `test_edit_writes_a_checked_geometry`: a temp root with job `f` (fixture F as `test_edit_writes_a_checked_geometry` writes it: `"! B97-3c Opt\n* xyz 0 1\n" + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F) + "*\n"`) and job `r` (RING2 the same way), an `out` directory, `argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]`, and exactly these 5 checks:
   1. `edit f --set-angle 0 1 3 90 -o out/a.xyz` exits 0 and prints exactly `["set angle 0-1-3 to 90.0° (was 116.6°)", "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2", "closest new contact: 0 C-4 H 2.121 Å", f"wrote {out / 'a.xyz'} (5 atoms)"]`.
   2. `read_xyz(out / "a.xyz")[3]` rounds to `("O", 1.5, 1.118034, 0.0)`.
   3. `--json` with `-o out/b.xyz`: `doc["edit"] == {"kind": "set-angle", "atoms": [0, 1, 3], "value": 90.0}`, `doc["before"] == 116.5651`, `doc["after"] == 90.0`, `doc["fixed_side"] == 2`.
   4. `edit f --set-angle 3 1 4 100 -o out/c.xyz` exits 2, stderr holds `the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); the bond angle of these atoms is 1-3-4, now 90.0°`, and `out/c.xyz` does not exist.
   5. `edit r --set-angle 0 1 3 100 -o out/d.xyz` exits 0 and its second line is `"moved 1 of 4 atoms, the 3 side; the 0 side is in a ring and cannot move"`.

**Acceptance:**
- `test_edit_sets_an_angle` passes its 5 checks; `test_edit_writes_a_checked_geometry` passes unchanged.
- `XDG_CACHE_HOME=/tmp/orcamon_edit/xdg XDG_STATE_HOME=/tmp/orcamon_edit/state .venv/bin/orcamon edit --help` lists `--set-angle A B C DEG`.
- `tests/test_monitor.py`: 279 `pass` lines; `tests/test_orcamon.py`: 339 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — drafts

### DE3 — `core/draft.py`: a new job directory from an edited geometry

**Why:** turning an edited XYZ into a runnable job took the motivating session five manual steps (load a project skill, read the input, `mkdir`/`cp`, rewrite the geometry line, edit a header), ≈70 s. The CLI and the TUI need one implementation (D4).
**Depends on:** none.
**Files:** `src/orcamon/core/draft.py` (new), `tests/test_monitor.py`.

**Do:**
1. Create `src/orcamon/core/draft.py`, standard library only at module level, importing `Job` from `.job`, `Liveness` from `.liveness`, `check_input` from `.inputcheck` and `_COORDS_RE` from `.orca_input`. Module docstring: what a draft is (D4) and that nothing existing is ever written into.
2. `class DraftError(ValueError)`. `@dataclass Draft(directory: Path, input: Path, geometry: Path, warnings: list)`.
3. `xyz_text(atoms, comment) -> str`: `str(len(atoms))`, `comment`, then one `f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}"` line per atom, joined by `"\n"` with a final `"\n"` (exactly what `cmd_edit` writes today).
4. `write_draft(job, atoms, directory, note) -> Draft`, with every refusal before anything is created:
   - `directory = Path(directory)`; exists → `DraftError(f"{directory} exists: a draft never goes into an existing directory")`; `directory.parent` not a directory → `DraftError(f"{directory.parent} does not exist: a draft directory is made in an existing one")`.
   - `text = job.inp_path.read_text(errors="replace")`; `OSError` → `DraftError(f"no readable input: {job.inp_path}")`.
   - `m = _COORDS_RE.search(text)`. None → `DraftError("the input's geometry is `%coords`: a draft replaces only `* xyz` and `* xyzfile`")` when `job.input` is not None and `job.input.coords_kind == "%coords"`, else `DraftError("the input has no `*` geometry line to replace")`. `kind = m.group(1).lower()` not in `("xyz", "xyzfile")` → `DraftError(f"the input's geometry is `* {kind}`: a draft replaces only `* xyz` and `* xyzfile`")`.
   - `n = job.system_atoms()`; when `n is not None and len(atoms) < n` → `DraftError(f"the geometry has {len(atoms)} atoms but the system has {n}: a draft needs the whole system's geometry")`.
   - The span to replace: `star = text.index("*", m.start())`; `start = text.rfind("\n", 0, star) + 1`; `end` = just past the newline ending the `*` line (or `len(text)`). For `xyz`, `end` moves on to just past the first following line whose `.strip() == "*"`; none → `DraftError("the input's `* xyz` block has no closing `*` line")`.
   - `stem = job.inp_path.stem`; `content = f"# orcamon draft: {note}\n" + text[:start] + f"* xyzfile {m.group(2)} {m.group(3)} {stem}.xyz\n" + text[end:]`.
   - `warnings`: for each distinct match of `r'"([^"\n]+)"'` in `text`, in order, that is not an absolute path and is a file at `job.state.path / name`: `f"the input names {name}, which is beside the source input and not in the draft"`.
   - `directory.mkdir()`; write `directory / f"{stem}.xyz"` with `xyz_text(atoms, note)`, then `directory / f"{stem}.inp"` with `content`. Return `Draft(directory, directory / f"{stem}.inp", directory / f"{stem}.xyz", warnings)`.
5. `check_draft(draft, root) -> tuple[Job, InputCheck]`: `job = Job(draft.directory, draft.input.stem, Path(root))`, `job.refresh(Liveness(None, "mtime"))`, return `(job, check_input(job))`.
6. `default_draft_dir(job_dir, root) -> Path` (D10): when `Path(job_dir).resolve() == Path(root).resolve()`, `root/edit<N>`; else `<job_dir.parent>/<job_dir.name>_edit<N>`; N the first integer from 1 for which the path does not exist.
7. In `tests/test_monitor.py` add `test_a_draft_is_a_new_job_beside_the_old()`, registered right after `test_set_angle_turns_one_arm`. It builds a temp root; job `f` with fixture F's input (`"! B97-3c Opt\n* xyz 0 1\n" + F's atom lines + "*\n"`), loaded as `Job(root / "f", "job", root)` and refreshed with `Liveness(None, "mtime")`; `atoms = set_angle(F, 0, 1, 3, 90.0).atoms`; `note = "f · input geometry · set angle 0-1-3 to 90.0° (was 116.6°)"`. Exactly these 11 checks:
   1. `write_draft(job, atoms, root / "f_edit1", note)` returns `Draft(root / "f_edit1", root / "f_edit1" / "job.inp", root / "f_edit1" / "job.xyz", [])`.
   2. The draft input's text is exactly `"# orcamon draft: f · input geometry · set angle 0-1-3 to 90.0° (was 116.6°)\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n"`.
   3. The draft XYZ: line 1 `"5"`, line 2 `note`, and `read_xyz(...)[3]` rounds to `("O", 1.5, 1.118034, 0.0)`.
   4. `check_draft(draft, root)`: the job's label is `"f_edit1"`, `errors == []`, `atoms == 5`, `electrons == 22`.
   5. A `* xyzfile` source: job `s` with `"! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n* xyzfile -1 2 start.xyz\n"`, `start.xyz` holding F (via `xyz_text(F, "start")`) and a file `guess.gbw` (any bytes): `write_draft(job_s, F, root / "s_edit1", "n")` writes the input `"# orcamon draft: n\n! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n* xyzfile -1 2 job.xyz\n"` and returns `warnings == ["the input names guess.gbw, which is beside the source input and not in the draft"]`.
   6. Writing `root / "f_edit1"` again raises `f"{root / 'f_edit1'} exists: a draft never goes into an existing directory"` and leaves its input unchanged.
   7. `root / "nope" / "x"` raises `f"{root / 'nope'} does not exist: a draft directory is made in an existing one"` and creates nothing.
   8. Job `i` with `"! B97-3c\n* int 0 1\nC 0 0 0 0 0 0\n*\n"`: raises ``"the input's geometry is `* int`: a draft replaces only `* xyz` and `* xyzfile`"`` and `root / "i_edit1"` does not exist.
   9. `write_draft(job, atoms[:2], root / "f_two", note)` raises `"the geometry has 2 atoms but the system has 5: a draft needs the whole system's geometry"` and `root / "f_two"` does not exist.
   10. `default_draft_dir`: with `root / "a" / "ts"` created, it is `root / "a" / "ts_edit1"`; after creating that, `root / "a" / "ts_edit2"`; and `default_draft_dir(root, root) == root / "edit1"`.
   11. The source is untouched: `sorted(os.listdir(root / "f")) == ["job.inp"]` and its text is what the test wrote.

**If unsure:** if `Job.refresh` needs more than a liveness to load a job with no output, read how `_load_ref` in `src/orcamon/cli/commands.py` calls it and do the same; report it as a deviation.

**Acceptance:**
- `test_a_draft_is_a_new_job_beside_the_old` passes its 11 checks; `test_the_core_needs_only_the_standard_library` passes (it imports `orcamon.core.draft` with the TUI's dependencies refused).
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 339 `pass` lines; both `0 failure(s)`.

### DE4 — `orcamon edit --draft DIR`

**Why:** with `--draft` the motivating request becomes one command after `orcamon view`: the edit, the new job, its check and showing it to the person (D5).
**Depends on:** DE2, DE3.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. Add `draft` to `commands.py`'s `from ..core import …` line (the module; the local result is called `written`, never `draft`). Parser: replace the `-o/--output` argument by a required mutually exclusive group holding `-o/--output` (metavar `FILE`, help unchanged) and `--draft` (metavar `DIR`, help `"write a new job instead: DIR/<stem>.inp (the job's input, its geometry line pointing at the new XYZ) and DIR/<stem>.xyz; check it and show it in the TUI"`). Add `--no-focus` (`store_true`, help `"with --draft: do not show the draft in the person's TUI"`).
2. Extract from `cmd_check` a helper `_check_lines(result) -> list[str]` returning its `error: …`, `warning: …` and summary lines; `cmd_check` prints them. Its output must not change.
3. In `cmd_edit`: when `args.draft` is given and `os.path.exists(args.draft)`, raise `UsageError(f"{args.draft} exists: a draft never goes into an existing directory")` first, beside the existing `-o` check. Write the `-o` file with `draft.xyz_text(result.atoms, comment)` (same bytes as today). Add `"draft": None` to `doc` (D6).
4. After the new-bond refusal, when `args.draft` is given: `note` = the XYZ comment `cmd_edit` already builds; `written = draft.write_draft(job, result.atoms, Path(args.draft), note)` (`DraftError` → `UsageError`); `draft_job = _load(args, str(written.input))`; `found = inputcheck.check_input(draft_job)`. Unless `args.no_focus`, queue a focus as `cmd_run` does (`steer.current_view()`, the draft's resolved input inside the view's root) with `atoms=edit_atoms`.
5. Text output with `--draft`: the edit's `lines`, then `f"wrote draft {args.draft}: {written.input.name}, {written.geometry.name} ({n} atoms)"`, then `f"warning: {w}"` per `written.warnings`, then `_check_lines(found)`, then `f"queued for the TUI (pid {view['pid']})"` when queued. JSON: `doc["written"] = str(written.geometry)` and `doc["draft"] = {"directory": str(written.directory), "input": str(written.input), "warnings": written.warnings, "check": {"errors": [{"code": f.code, "message": f.message} for f in found.errors], "warnings": [same for found.warnings]}, "focus_queued": <bool>}`. Exit `EXIT_JOB_BAD` when `found.errors`, else `EXIT_OK`.
6. In `tests/test_orcamon.py` add `test_edit_drafts_a_job()`, registered right after `test_edit_sets_an_angle`. Its whole body runs with `XDG_STATE_HOME` set to its own temporary directory (§ Conventions). A temp root with jobs `f` (fixture F), `g` (fixture G of `test_edit_writes_a_checked_geometry`) and `bad` (F with `* xyz 0 2`), the same `argv` as DE2's test. Exactly these 9 checks:
   1. `edit f --set-angle 0 1 3 90 --draft <root/f_edit1>` exits 0 and prints exactly `["set angle 0-1-3 to 90.0° (was 116.6°)", "moved 2 of 5 atoms, the 3 side; --move 0 moves the other 2", "closest new contact: 0 C-4 H 2.121 Å", f"wrote draft {root / 'f_edit1'}: job.inp, job.xyz (5 atoms)", "0 error(s), 0 warning(s) · 5 atoms, 22 electrons, charge 0, multiplicity 1"]`.
   2. `root/f_edit1/job.inp` is exactly `"# orcamon draft: f · input geometry · set angle 0-1-3 to 90.0° (was 116.6°)\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n"`.
   3. `measure <root/f_edit1> 0 1 3` exits 0 and its line starts with `"angle 0-1-3: 90.0° (C-C-O) · f_edit1"`.
   4. `--json` with `--draft <root/f_edit2>`: `doc["written"] == str(root / "f_edit2" / "job.xyz")` and `doc["draft"] == {"directory": str(root / "f_edit2"), "input": str(root / "f_edit2" / "job.inp"), "warnings": [], "check": {"errors": [], "warnings": []}, "focus_queued": False}`.
   5. `--draft <root/f_edit1>` again exits 2, stderr holds `exists: a draft never goes into an existing directory`, and `f_edit1/job.inp` is unchanged.
   6. Both `-o x.xyz --draft y` and neither of them exit 2 (argparse).
   7. `edit g --rotate-bond 0 1 180 --draft <root/g_edit1>` exits 2 and `root / "g_edit1"` does not exist.
   8. `edit bad --set-distance 0 1 2.0 --draft <root/bad_edit1>` exits 1, `root/bad_edit1/job.inp` exists, and stdout holds `error: 22 electrons cannot have multiplicity 2: it needs an odd number`.
   9. With a view document for this process written by `steer.write_json(steer.view_path(), {...})` (the keys `test_view_names_the_geometry_its_numbers_belong_to` writes, `pid` = `os.getpid()`, `root` = `str(root.resolve())`, `updated_unix_s` = now), `--draft <root/f_edit3>` prints last line `f"queued for the TUI (pid {os.getpid()})"`, and `steer.read_json(steer.focus_path(os.getpid()))` has `file == str((root / "f_edit3" / "job.inp").resolve())` and `atoms == [0, 1, 3]`.

**Acceptance:**
- `test_edit_drafts_a_job` passes its 9 checks; `test_edit_writes_a_checked_geometry`, `test_edit_sets_an_angle` and `test_check_finds_what_would_fail` pass unchanged.
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 348 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — the view and the TUI editor

### DE5 — `orcamon view` hands over an edit command and says when the pick is not editable

**Why:** the agent should not derive the edit from scratch, and a pick whose vertex is not bonded to both arms (the motivating 134-133-135) should be named as such before anyone reasons about it (D2, D3).
**Depends on:** DE1.
**Files:** `src/orcamon/tui/app.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. Add `from ..core import edit as geometry_edit` to `src/orcamon/tui/app.py`'s imports (`measure`, `describe_point` and `geometry_shown` are already imported). In `MonitorApp._publish_view`, add the keys `"as_edit": None`, `"selection_note": None` and `"draft": None` to the document it starts from (D6).
2. When 2-4 atoms are picked and all in range: `doc["as_edit"] = shlex.join(["orcamon", "edit", file, flag, *(str(i) for i in selection), "VALUE", *args, "--draft", "DIR"])`, `flag` = `--set-distance`, `--set-angle` or `--set-dihedral` by count and `args` the geometry address `_publish_view` already computes; `doc["selection_note"] = geometry_edit.selection_problem(atoms, selection)` on the same `atoms` it measures.
3. Cache the note on the app: `self._note_cache = (atoms, selection, note)`, reused while the atom list is the same object (`is`) and the selection equal, so a redraw does not recompute the bonds.
4. In `cmd_view`, after the `elements` row and before `as measure`: `note` row with `selection_note` when set; `draft` row `f"{doc['draft']['action']}, in the TUI, not written"` when `draft` is set; `as edit` row with `as_edit` when set. Labels padded to 11 columns like the others. A document without these keys prints exactly as before.
5. In `tests/test_orcamon.py` add `test_view_hands_over_an_edit()`, registered right after `test_view_names_the_geometry_its_numbers_belong_to`, built like it (its own `XDG_STATE_HOME`, a hand-written document with `file = "/r/w/job.inp"`) with 3 checks:
   1. With `selection_note = "the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); the bond angle of these atoms is 1-0-2, now 104.5°"`, `draft = {"action": "set angle 1-0-2 to 110.0° (was 104.5°)"}`, `as_edit = "orcamon edit /r/w/job.inp --set-angle 1 0 2 VALUE --draft DIR"`, `as_measure` and `as_xyz` set: the last five lines are exactly `note       <note>`, `draft      set angle 1-0-2 to 110.0° (was 104.5°), in the TUI, not written`, `as edit    orcamon edit /r/w/job.inp --set-angle 1 0 2 VALUE --draft DIR`, `as measure …`, `as XYZ     …`.
   2. The same document without the three keys prints no line starting with `note`, `draft` or `as edit`.
   3. `view --json` returns the three keys with the values written.
6. Add `test_the_tui_publishes_an_edit_command()`, registered right after `test_the_tui_publishes_the_numbering_it_shows` and built like it (water job, its own `XDG_STATE_HOME`, `file = str((root / "water" / "job.inp").resolve())`), with 4 checks:
   1. Atoms `1 0 2` picked: `as_edit == shlex.join(["orcamon", "edit", file, "--set-angle", "1", "0", "2", "VALUE", "--draft", "DIR"])`, `selection_note is None`, `draft is None`.
   2. Atoms `0 1 2` picked: `selection_note == "the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); the bond angle of these atoms is 1-0-2, now 104.5°"`.
   3. Atoms `0 1`: `as_edit` holds `--set-distance 0 1 VALUE`; atom `0` alone: `as_edit is None` and `selection_note is None`.
   4. Atoms `1 0 2` picked and the chart scrubbed left once: `as_edit == shlex.join(["orcamon", "edit", file, "--set-angle", "1", "0", "2", "VALUE", "--cycle", "1", "--draft", "DIR"])`.

**Acceptance:**
- Both new tests pass (3 + 4 checks); `test_view_names_the_geometry_its_numbers_belong_to` and `test_the_tui_publishes_the_numbering_it_shows` pass unchanged.
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 355 `pass` lines; both `0 failure(s)`.

### DE6 — the TUI previews an edit: `e`, `+`, `-`, `escape`

**Why:** the person asked to make such changes directly: picking three atoms and typing 100 should be seconds, with no agent (D7).
**Depends on:** DE1, DE5.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Import `from dataclasses import dataclass` (`geometry_edit`, `measure`, `describe_point` and `geometry_shown` are already imported after DE5). Constant `NUDGE_STEP = {2: 0.05, 3: 1.0, 4: 5.0}`. A `@dataclass class DraftEdit` with `job`, `base` (the atom list it was made from), `picked` (tuple), `target` (float), `result` (`EditResult`), `action` (str, from `geometry_edit.set_text`) and `where` (`describe_point(shown) or "latest"`), docstring: a preview, never written until `w`.
2. A `ValuePrompt(ModalScreen)` modelled on `AtomPrompt`: `__init__(self, label, value)`, a `Static(label)` and an `Input(value=value)`, dismissing with the text on enter and None on escape; its box `width: 80%`.
3. Append to `GEOMETRY_BINDINGS`: `("e", "edit_value", "Set value")`, `("plus", "nudge_up", "Nudge +")`, `("minus", "nudge_down", "Nudge -")`, `("escape", "discard_draft", "Discard")`.
4. `RotatableGeometryImage`: `self.draft = None` in `__init__`; turn `_atoms_for` into an instance method returning `self.draft.result.atoms` when `self.draft` is not None, `self.draft.job is job` and `self.draft.base is geometry_shown(job, point)[0]`, and `geometry_shown(job, point)[0]` otherwise (it stays free of side effects: worker threads call it). `set_selection` drops the draft when the new selection differs from `draft.picked`; `_start_mode_at` drops it (D9).
5. Add `drop_stale_draft(job, point) -> bool` (drops it and returns True when the draft's job or base is not what `geometry_shown(job, point)` gives now) and the actions:
   - common start of `e`, `+`, `-`: `reason = self.app.drafts_refused()` → `notify(reason, severity="error")`; no job, or not 2-4 atoms picked → `notify("pick 2, 3 or 4 atoms first (s, or click them): a distance, an angle or a dihedral", severity="error")`; `problem = geometry_edit.selection_problem(base, selection)` → `notify(problem, severity="error")`; in each case return without a prompt or a change.
   - `action_edit_value`: `now = measure(base, selection)[1]`; `start` = the draft's target when a draft for this selection exists, else `now`; push `ValuePrompt(f"set {kind} {'-'.join(...)} (now {now_text}) to, in {unit}; enter previews it, escape cancels", start_text)`, `kind` distance/angle/dihedral, `unit` `Å` or `degrees`, `now_text`/`start_text` `.3f` (with ` Å` for `now_text`) for a distance and `.1f` (with `°`) otherwise. On the answer: None → nothing; not a float → `notify(f"not a number: {value!r}", severity="error")`; else `self.preview(target)`.
   - `action_nudge_up`/`action_nudge_down`: `target` = (the draft's target for this selection, else `now`) ± `NUDGE_STEP[len(selection)]`, wrapped into [−180, 180) for a dihedral; `self.preview(target)`.
   - `preview(target)`: `result = geometry_edit.set_value(base, selection, target)` (`EditError` → notify, nothing changes); stop a running mode (`_stop_modes()`, `_mode_alternates = []`); set `self.draft`; when `result.new_bonds`, `notify(f"the edit makes {k} new bond(s): " + ", ".join(f"{a}-{b} {d:.3f} Å" for a, b, d in result.new_bonds) + "; w still writes it", severity="warning")` (D8); `self._input.request()`; `self.app.update_detail()`.
   - `action_discard_draft`: no draft → nothing; else drop it, `notify("draft discarded")`, redraw and `update_detail()`.
6. `MonitorApp`: `drafts_refused(self) -> str | None` = `f"this TUI mirrors {self.mirror.spec}: drafts are written on the machine that holds the jobs"` when `self.mirror` is not None, else None (D11). In `_render_detail`, right after `point = chart.selected_point()`: `if geometry.drop_stale_draft(job, point): self.notify("draft discarded: the pane no longer shows the geometry it was made on", severity="warning")`. In `_title_geometry`, measure the picks on `geometry._atoms_for(job, point)` and, with a draft, append `f" · DRAFT {draft.action}"`, `f" · {k} NEW BOND{'S' if k != 1 else ''}"` when it makes any, and `" · +/- nudge, w write, esc discard"`. In `_publish_view`, `doc["draft"] = {"action": geometry.draft.action}` while a draft exists.
7. In `tests/test_orcamon.py` add `test_the_tui_previews_an_edit()`, registered right after `test_the_tui_selects_atoms_by_number`, driving the water job as that test does (its own `XDG_STATE_HOME`; the notify spy of § Conventions; atoms picked with `s`, five backspaces, the numbers, enter). Exactly these 9 checks:
   1. Pick `1 0 2`, press `e`, five backspaces, `110`, enter: `geometry.draft` is set, the title holds `DRAFT set angle 1-0-2 to 110.0° (was 104.5°)` and `angle 1-0-2: 110.0°`, and `round(measure(geometry._atoms_for(geometry._job, geometry._point), [1, 0, 2])[1], 4) == 110.0`.
   2. The job is untouched: `round(measure(geometry_shown(geometry._job, geometry._point)[0], [1, 0, 2])[1], 4) == 104.4703` and `sorted(os.listdir(root / "water")) == ["job.inp", "job.out"]`.
   3. `plus` gives a title with `to 111.0° (was 104.5°)`; then `minus` twice gives `to 109.0° (was 104.5°)`.
   4. The published view document's `draft == {"action": "set angle 1-0-2 to 109.0° (was 104.5°)"}`.
   5. `escape`: `geometry.draft is None`, `DRAFT` not in the title, `angle 1-0-2: 104.5°` in it, and the published `draft is None`.
   6. Pick `0 1 2`, press `e`: `geometry.draft is None`, `seen` holds `"the angle 0-1-2 is not a bond angle: 1 is not bonded to 2 (1.52 Å); the bond angle of these atoms is 1-0-2, now 104.5°"`, and `app.screen` is not a `ValuePrompt`.
   7. Pick `0 1`, press `plus`: the title holds `DRAFT set distance 0-1 to 1.010 Å (was 0.960 Å)` and the preview's atom 1 rounds to `("H", 1.21, 0.0, 0.0)`.
   8. Focus the chart and press `left`: `geometry.draft is None` and `seen` holds a message starting `draft discarded: the pane no longer shows the geometry it was made on`.
   9. `app.drafts_refused = lambda: "this TUI mirrors h:/x: drafts are written on the machine that holds the jobs"`; pick `1 0 2`, press `e`: `geometry.draft is None`, `seen` holds that message, `app.screen` is not a `ValuePrompt`; then `del app.drafts_refused`.

**If unsure:** if a check reads the title before the redraw settles, add `await pilot.pause(0.2)` after the key presses, as the existing TUI tests do; never loosen an expected string.

**Acceptance:**
- `test_the_tui_previews_an_edit` passes its 9 checks; every existing TUI test passes unchanged (they cover rotation, modes, picking, focus and `b`).
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 364 `pass` lines; both `0 failure(s)`.

### DE7 — the TUI writes the preview as a draft job: `w`

**Why:** a preview is only useful once it is a job the person (or the agent, with `orcamon run`) can start (D4, D10).
**Depends on:** DE3, DE6.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. Import `default_draft_dir`, `write_draft`, `check_draft` and `DraftError` from `..core.draft`. Append `("w", "write_draft", "Write draft")` to `GEOMETRY_BINDINGS`.
2. `action_write_draft`: `self.app.drafts_refused()` → notify error; no draft → `notify("nothing to write: e or +/- makes a draft first")`; else push `ValuePrompt("write the draft as a new job in this directory (it must not exist); enter writes, escape cancels", str(default_draft_dir(draft.job.state.path, self.app.root)))`.
3. On the answer (None → nothing): `path = Path(value.strip()).expanduser()`, relative → `self.app.root / path`; not `path.resolve().is_relative_to(Path(self.app.root).resolve())` → `notify(f"{path} is outside the TUI's root {self.app.root}: write the draft inside it", severity="error")`. Then `written = write_draft(draft.job, draft.result.atoms, path, f"{draft.job.label} · {draft.where} · {draft.action}")` (`DraftError` → notify error, the draft is kept); `job, found = check_draft(written, self.app.root)`; `notify(f"draft written: {job.label} · {len(found.errors)} error(s), {len(found.warnings)} warning(s)", severity="error" if found.errors else "information")`, plus one `notify(w, severity="warning")` per `written.warnings`; drop the draft; `self.app.show_draft(written.input, draft.picked)`.
4. `MonitorApp.show_draft(inp_path, atoms)`: when `self._pending_focus` is not None, `notify("draft written but not shown: an agent's focus request is waiting")` and return; else `self._pending_focus = {"id": None, "file": str(inp_path), "atoms": list(atoms), "_since": time.monotonic(), "_own": True}` and `self._check_focus()`.
5. In `_check_focus`, for a request with `_own`: the success notice is `f"showing the draft {job.label} (b goes back)"`. In `_finish_focus`, for `_own`: do not change `_last_focus` (D10), and the failure notice is `f"draft not shown: {message}"`.
6. In `tests/test_orcamon.py` add `test_the_tui_writes_a_draft_job()`, registered right after `test_the_tui_previews_an_edit`, on the water job (own `XDG_STATE_HOME`, notify spy, `doc = lambda: steer.read_json(steer.view_path())`). Make the 110° draft as DE6's check 1 does, then exactly these 10 checks:
   1. `w` opens a `ValuePrompt` whose `Input` value resolves to `(root / "water_edit1").resolve()`.
   2. Enter: `root/water_edit1/job.inp` is exactly `"# orcamon draft: water · cycle 2 · set angle 1-0-2 to 110.0° (was 104.5°)\n! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyzfile 0 1 job.xyz\n"`, and `read_xyz(root / "water_edit1" / "job.xyz")` has 3 atoms with angle 1-0-2 rounding to 110.0 (4 decimals).
   3. The source is untouched: `sorted(os.listdir(root / "water")) == ["job.inp", "job.out"]`.
   4. `seen` holds a message starting `draft written: water_edit1 · `.
   5. Within 10 s: `app.selected_label == "water_edit1"`, `geometry.selection == (1, 0, 2)`, `geometry.draft is None` and the title holds `angle 1-0-2: 110.0°`.
   6. `b` (app binding): `app.selected_label == "water"` and `geometry.selection == (1, 0, 2)`.
   7. `doc()["focus"] is None`: the TUI's own draft never answered as an agent's focus.
   8. With no draft, `w` adds `nothing to write: e or +/- makes a draft first` to `seen` and opens no prompt.
   9. `plus` (a 105.5° draft), `w`, set the prompt's `Input.value` to `str(root / "water_edit1")`, enter: `seen` holds a message containing `exists: a draft never goes into an existing directory` and `geometry.draft` is still set.
   10. `w`, set the value to `str(Path(tmp) / "outside")` (outside the TUI's root `root = Path(tmp) / "tree"`), enter: `seen` holds a message containing `is outside the TUI's root`, and that directory does not exist.

**Acceptance:**
- `test_the_tui_writes_a_draft_job` passes its 10 checks; `test_the_tui_takes_the_agents_focus`, `test_focus_waits_for_the_tui_to_take_it` and `test_b_does_not_leave_the_agents_mode_running` pass unchanged.
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 374 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — documentation and a try-out

### DE8 — README and the shipped skill

**Why:** the agent learns the new route only from the skill, and the skill must carry the rule that would have stopped the hand-written rotations (D12).
**Depends on:** DE4, DE5, DE7.
**Files:** `README.md`, `src/orcamon/SKILL.md`.

**Do:**
1. README: replace the fenced block under `### \`orcamon edit\`` with the output of `COLUMNS=90 XDG_CACHE_HOME=/tmp/orcamon_edit/xdg XDG_STATE_HOME=/tmp/orcamon_edit/state .venv/bin/orcamon edit --help`, and the block starting `usage: orcamon [-h]` with `COLUMNS=90 … .venv/bin/orcamon --help` (same environment), verbatim.
2. README `## Changing a geometry`, first paragraph: add after the `--set-distance` sentence: "`--set-angle A B C DEG` sets the angle at B: one arm turns about B, perpendicular to the plane of the three atoms, so every bond keeps its length. It is refused when B is not bonded to both A and C (the message names the bond angle of those three atoms when there is one), when both arms are in a ring, and when the atoms are in a line. `--draft DIR` in place of `-o FILE` writes a new job: `DIR/<stem>.inp` is the job's input with its geometry line pointing at `DIR/<stem>.xyz`, nothing else is copied (a file the input names beside the old one is reported), the new input is checked as `orcamon check` would, and the draft is shown in the person's TUI unless `--no-focus`. A check error exits 1 and keeps the files."
3. README, the paragraph starting "When the person asks for a change": replace it with the skill's paragraph of step 5, worded for a README reader.
4. README TUI keys paragraph: after the `s` picks… sentence add: "`e` sets the picked distance, angle or dihedral to a value you type and previews it in the pane; `+`/`-` nudge it by 0.05 Å, 1° or 5° (dihedral); `w` writes the preview as a new job beside the old one (its input copied, its geometry line pointing at the new XYZ, nothing written into an existing directory) and shows it, with `b` to go back; `escape` drops the preview. A TUI on a remote root does not edit."
5. `src/orcamon/SKILL.md`, `## Changing a geometry`: add `--set-angle A B C DEG` to the first paragraph with the same facts as step 2, and `--draft DIR` after it. Replace the paragraph starting "When the person asks for a change" with: "When the person asks for a change ("rotate this bond 60 degrees", "set this distance to 2.1", "open this angle to 100"): run `orcamon view`. If it prints a `note`, the atoms they picked do not make the edit they seem to: tell them what the note says, including the bond angle it names, and ask; do not work around it. Otherwise run its `as edit` line with VALUE and DIR filled in, DIR a new directory beside the job named for the change. `orcamon edit --draft` writes the job, checks it and shows it in their TUI: report the check's findings and any file it says the draft lacks. Start it with `orcamon run DIR` only when they say so, and follow it with `orcamon wait`; after the run, `orcamon connectivity` says what it did to the bonds. If `orcamon edit` cannot make the change, say so and ask. Never compute coordinates or write geometry code yourself: a hand-made rotation is where sign errors and wrong atom numbers come from."
6. `SKILL.md`, `## Working beside a person`, after the sentence about the two ready commands: "When the picked atoms can be edited, `view` also gives an `as edit` line; when they cannot (an angle whose middle atom is not bonded to both others, two atoms of one fragment that are not bonded), a `note` says why. The person can make the same edit themselves in the TUI (`e` types a value, `+`/`-` nudge it, `w` writes the draft job): a preview they have not written shows in `view` as `draft`, and a written one is simply the job their TUI shows."
7. No fenced block in `SKILL.md` may gain an `orcamon …` line; no project path, job name or chemistry.

**Acceptance:**
- `diff <(COLUMNS=90 XDG_CACHE_HOME=/tmp/orcamon_edit/xdg XDG_STATE_HOME=/tmp/orcamon_edit/state .venv/bin/orcamon edit --help) <(awk '/^### `orcamon edit`/{f=1;next} f&&/^```$/{if(++n==2)exit;next} f&&n==1' README.md)` prints nothing.
- `grep -c "set-angle" src/orcamon/SKILL.md` is at least 2, and `grep -n "Never compute coordinates" src/orcamon/SKILL.md` finds one line.
- `test_the_skill_names_every_command`, `test_the_skill_examples_run`, `test_the_skill_reference_matches_the_parser` and `test_the_skill_is_general` pass.
- `tests/test_monitor.py`: 290 `pass` lines; `tests/test_orcamon.py`: 374 `pass` lines; both `0 failure(s)`.

### DE9 — the person tries the editor `[HUMAN-GATE]`

**Why:** keys, steps and the prompt's wording are judged at the keyboard; tests cannot say whether `e`, `+`/`-` and `w` feel right.
**Depends on:** DE8.
**Gate:** Ask the person, after they have tried it on a copy of a job in their own TUI (pick three atoms, `e`, `+`/`-`, `w`, `b`; then ask the agent to make the same change and watch `orcamon view` and `orcamon edit --draft`):
1. Are the nudge steps right (0.05 Å, 1°, 5° for a dihedral)? Default: yes.
2. Is the default draft directory name (`<job>_edit1`, `_edit2`, …) right? Default: yes.
3. Should the TUI keep writing an edit that makes a new bond (D8)? Default: yes.
4. Anything else to change? Default: nothing.
Every answer other than the default goes into the progress file's Backlog for a follow-up plan; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_DIRECT_EDIT_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person: the commands to refresh their installed skill (`orcamon skill install --project .` in their project), the keys of DE6/DE7, and the four questions above with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Editing on a remote root (CLI or TUI); D11 keeps both refusing.
2. Moving several atoms freely (drag, translate a fragment), or an edit of two coordinates at once.
3. Edits of internal-coordinate (`* int`, `gzmt`), PDB or `%coords` inputs; D4 refuses them.
4. Copying other files the input names into the draft (they are reported, not copied).
5. Undo inside the TUI beyond `escape` (preview) and `b` (back to the source job); deleting drafts.
6. Submitting a draft through SLURM; `orcamon run` stays the only way to start one, and only when the person asks.
7. Showing a preview in `orcamon snapshot`.
8. Refreshing the installed skill in any project (D13).

## Progress template

```markdown
# orcamon — set an angle, draft a job, edit in the TUI — Progress

Plan: `docs/plans/PLAN_ORCAMON_DIRECT_EDIT.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| DE1 set_angle and friends in the edit core | TODO | | | |
| DE2 orcamon edit --set-angle | TODO | | | |
| DE3 core/draft.py | TODO | | | |
| DE4 orcamon edit --draft | TODO | | | |
| DE5 view: as edit, note, draft | TODO | | | |
| DE6 TUI preview: e, +, -, escape | TODO | | | |
| DE7 TUI write: w | TODO | | | |
| DE8 README and skill | TODO | | | |
| DE9 the person tries the editor | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 266 pass, 0 failure(s) | 334 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
