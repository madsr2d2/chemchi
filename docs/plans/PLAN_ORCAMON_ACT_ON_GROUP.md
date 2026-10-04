# orcamon — act on a group: move it, put it in the QM region, read bond orders (AG1–AG10)

**Written:** 2026-10-04. **Verified against:** `master` at `244b02f`
(`git status --porcelain` empty; both suites run: 432 and 592 passes; `core/edit.py`,
`core/draft.py`, `core/inputcheck.py`, `core/orca_input.py`, `core/selection.py`,
`core/parser.py` (feed loop, prefilters, `GeometryPoint`, QM1 block), `core/job.py`
(`file_geometry`, `_namespace`), `cli/__init__.py` (edit, derive), `cli/commands.py`
(`cmd_edit`, `cmd_derive`, `cmd_select`, `cmd_connectivity`), `tui/app.py` (draft preview,
nudge, write, group actions, key panel) and `validate.py` read; the until-clear solver
prototyped; ORCA's Mayer block and xtb's `wbo` file read in real outputs of the person's
project for their format only).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP_PROGRESS.md` (template at the end).

The group selection (GS1–GS10) lets a person and an agent name a group of atoms. This plan
acts on it: **move** a group rigidly away from reference atoms (by a distance, or until nothing
is closer than X Å), from the command line and as a TUI preview; **rewrite an input's QMAtoms**
from a group (set, add, remove), with `check` now naming bad QM-boundary cuts and the QM
region's electron parity; and **read bond orders** (ORCA's Mayer, xtb's Wiberg) where a job
printed them, to name the bonds the distance rule reads differently — a forming bond in a
transition state above all. The goal a deviation must still meet: no edit or input change is
ever written that the person did not ask for, every written job is checked, and every atom
number printed is ORCA's 0-based number of the geometry it refers to.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (432 `pass` lines) | ~2 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (592 `pass` lines) | ~95 s |

Count passes with `... | grep -c '^  pass'`. `test_orcamon.py` takes about 95 s, close to
opencode's 120 s default: always run it with a 300 s timeout. Every task runs both suites.
Neither suite starts ORCA or reads real jobs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a fact in § Facts is wrong in a way that changes a task's design (a function or field named
  there does not exist or has another signature);
- an existing test's expected value has to change (none should in this plan);
- the `?` key panel exceeds 26 rows or 100 cells after AG3 even with AG3's fallback row;
- a change would need `REPORT_SCHEMA`, `STEER_SCHEMA` or an existing JSON key changed or
  removed (adding the keys this plan names is intended);
- a hand-derived expected value disagrees with the code while the code follows the task's
  algorithm exactly: report both numbers, do not edit the expectation.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job; never read real jobs in tests (repo rule).
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/` (`test_the_core_needs_only_the_standard_library`).
- Never write into a job directory except through the existing `--draft` / `--replace` paths.
- Never put a line starting `orcamon ` inside a fenced block in `src/orcamon/SKILL.md`.
- Never define the same top-level name in both test files; a fixture both need lives in
  `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.
- Never loosen, delete or skip an existing assertion; never `git push`.
- No project-specific paths, job names or chemistry in the package or the skill
  (`test_the_skill_is_general`).

## Scope

**In scope:** a rigid group move in `core/edit.py` and `orcamon edit --move-group`; a TUI
move preview (`t`, `+`/`-`, `w`); `orcamon derive --qm-atoms/--add-qm/--remove-qm`; two new
`check` warnings (bad QM-boundary cuts, QM-region parity); parsing ORCA's Mayer block and the
link-atom count, reading xtb's `wbo`; bond orders in `connectivity` and `select`; README and
skill text.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | A group move is a rigid **translation** of the group along the direction from the centre (unweighted mean) of the **reference** atoms to the centre of the group. The reference is one atom or many (a group), given by the person or agent. For a guest centred in a cavity the reference is the far rim's atoms, whose centre lies on the cavity axis; a single rim atom would point through the wall. Rotation and other direction rules are out of scope. | user, 2026-10-04 |
| D2 | The amount is either `--by D` (Å, signed: negative moves toward the reference) or `--until-clear X`: the smallest move ≥ 0 after which no atom of the group is closer than X Å to any atom outside it. It is a placement, not a path: atoms the group passes closer than X on the way are named, not avoided. | planner, 2026-10-04 |
| D3 | A group bonded to the rest (any `bonded_pairs` bond with one atom in the group) is refused: a rigid move would stretch that bond. A reference atom inside the group is refused. A group and reference whose centres are under 0.1 Å apart are refused (no direction). A move that makes a new bond is refused unless `--allow-new-bonds`, as every edit is. | planner, 2026-10-04 |
| D4 | In the TUI, the group is the moved atoms and the **picks** are the reference: `t` asks for a distance and previews the move; `+`/`-` step a live move preview by 0.25 Å; `w` writes it as a draft job; escape discards it. | planner, 2026-10-04 |
| D5 | Only **QMAtoms** is rewritten (set, add or remove), and only an existing `QMAtoms { }` list: an input without one is refused, because making a job multilayer is more than an atom list. In QM/XTB, "put these in the xtb layer" is `--remove-qm`. | user (QMAtoms only), planner (rest), 2026-10-04 |
| D6 | On a multilayer input the `*` line's charge and multiplicity are the QM region's (`JobInput.charge` says so). Whenever `derive` changes QMAtoms it warns that they must be re-checked, and `check` gains `qm_parity`: QM electrons = Σ Z(QM atoms) + one per bond the QM boundary cuts (ORCA puts a link hydrogen on each) − the `*` charge, against the `*` multiplicity. A warning, not an error: the link-atom count is orcamon's reading of the bonds. | planner, 2026-10-04 |
| D7 | `check` gains `qm_boundary_cut`: every bond the QM boundary cuts whose reasons (`selection.cuts`, GS D8) include anything other than `hydrogen`. Hydrogen cuts keep the existing `qm_boundary_h` finding unchanged, so no existing finding changes. | planner, 2026-10-04 |
| D8 | Bond orders are kept **as printed** on the `GeometryPoint` they follow and mapped when read. ORCA numbers a multilayer job's Mayer block over the QM subsystem: QM atoms in ascending order first, then the link atoms. When the point holds that subsystem (`len(point.atoms) == len(qm) + link_atoms`) the printed numbers are the point's; when it holds the whole system, local `k < len(qm)` maps to `sorted(qm)[k]` and pairs with a link atom are dropped, and only QM atoms are covered. | planner, 2026-10-04 (verified on a real QM/XTB output) |
| D9 | xtb's Wiberg orders come from the run's `wbo` file (`<namespace>.wbo` under a namespace), 1-based `i j order` lines, and only for the run's optimized geometry (the file geometry named by "optimized geometry written to"). CREST's `wbo` is not read. | planner, 2026-10-04 |
| D10 | A pair the bond-order block omits counts as order 0.0 when both atoms are covered (ORCA prints only orders above 0.1). Where the distance rule and the order disagree: **weak** = bonded by distance with order < 0.5; **partial** = not bonded by distance with order ≥ 0.2. Shown in `connectivity` (for the compared geometry that has orders) and on `select`'s cut rows. | planner, 2026-10-04 |
| D11 | New JSON keys are deliberate additions: `edit`'s `edit` object gains `away_from`, `until_clear`, `direction`, `passed` for a group move; `derive`'s `draft`/`replace` objects gain `qm_atoms`; `connectivity` gains `bond_orders`; each `select` cut gains `bond_order`. No existing key changes. | planner, 2026-10-04 |
| D12 | Tasks run AG1 → AG10 in order, each one commit on `master` with its task ID in the message. | planner, 2026-10-04 |

## Facts (verified 2026-10-04)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; `.venv/bin/python` (3.12); Textual 8.2.8.
Tests are plain functions run from the explicit list under `if __name__ == "__main__":` at the
bottom of each test file; `check(label, ok, detail)` records a pass or FAIL line.

**Edits** (`core/edit.py`). `bonded_pairs(atoms)` (line 48) = `geometry.bonds(atoms)` plus H–H
under 1.0 Å, sorted `(i, j)`, `i < j`. `_pairs_for(atoms)` (line 89) caches it for one list.
`EditError(ValueError)` (line 108). `EditResult` (line 116) has `atoms, moved, fixed, mover,
fixed_side, new_bonds, closest, before=None, after=None`. `_contacts(before_pairs, after,
moved, edited, near=None)` (line 244) returns `(new_bonds, closest)`: `new_bonds` sorted
`(a, b, distance)` pairs of `bonded_pairs(after)` that are new and have exactly one atom moved;
`closest` = `(distance, a, b)` (`a < b`) over moved × unmoved pairs not bonded before, skipping
pairs touching `edited` when `near` is None — pass `edited=(-1, -1)` to skip none.
`set_text(selection, result)` (line 494).

**Selection** (`core/selection.py`). `SelectionError(ValueError)`; `parse_ranges(text, n) ->
frozenset[int]`; `format_ranges(atoms, sep=" ")`, `orca_ranges(atoms)` (`{0:2 5}`),
`cli_ranges(atoms)` (`0:2,5`); `adjacency(n, pairs, cut=())`; `cuts(atoms, adj, sel, ring=None)
-> list[Cut]` with `Cut(inside, outside, distance, reasons)` and `.clean`; `REASON_TEXT` maps
`hydrogen, metal, not_cc, ring, short` to `hydrogen, metal, not C-C, ring, short C-C`;
`electrons(atoms, sel, caps)`. `geometry.ATOMIC_NUMBERS`, `geometry.bonds(atoms)`,
`geometry._check_in_range(indices, n)`.

**Drafts** (`core/draft.py`). `write_draft(job, atoms, directory, note, keywords=None,
inhess=None) -> Draft` (line 196) and `write_replace(job, atoms, note, keywords=None,
inhess=None) -> Replace` (line 274) both build `written_text` from the input text (keywords,
then `with_inhess`) before finding the geometry line; `DraftError(ValueError)`.
`orca_input.py`: `_QMATOMS_RE = re.compile(r"qmatoms\s*\{([^}]*)\}", re.I)`;
`qm_atoms(text) -> set | None` (first `QMAtoms {…}` after removing `#` comments with
`_COMMENT_RE`). A real input writes it over three lines: `QMATOMS` / `\t{61 64 120 …}` / `END`.

**Input check** (`core/inputcheck.py`). `check_input(job) -> InputCheck` (line 57); `Finding(code,
message)`; `inp.multilayer`, `inp.charge`/`inp.mult` (the QM region's on a multilayer job),
`atoms` (the input geometry or None); the existing `qm_boundary_h` loop (over
`bonded_pairs(atoms)` with `qm = qm_atoms(text)`) warns when a bond to hydrogen crosses the
boundary.

**CLI** (`cli/commands.py`). `cmd_edit(args, job)` (line 984): the edit kind comes from the
mutually exclusive `what` group in `cli/__init__.py` (line 206: `--rotate-bond`,
`--set-dihedral`, `--set-angle`, `--set-distance`), outputs `-o`/`--draft`/`--replace`; text
lines `[action, "moved …", "closest new contact: …", "new bond: …"]`; the JSON doc keys `job,
point, edit {kind, atoms, value}, before, after, moved, moved_qm, moved_environment,
fixed_side, closest, new_bonds, written, draft` (+ `replace`); a draft is focused with
`_queue_focus(view, file, atoms=edit_atoms)`. `_queue_focus(view, file, atoms=(), point=None,
step=None, cycle=None, mode=None, group=None)` (line 1718). `cmd_derive(args, job)` (line
1196): `--draft DIR | --replace`, `--keywords`, `--inhess`; text lines `wrote draft …` /
`replaced …`, then `warning: …` lines, then `_check_lines(found)`. `cmd_select` (line 884) builds
its cut rows (line 954) and JSON via `_cuts_doc(atoms, found)` (line 819). `cmd_connectivity`
(line 1371) compares `before_atoms` (the first printed geometry, `job.state.start_atoms`) with
the requested point; its text ends with the line `bonds: under 1.2 × the sum of the two covalent
radii (Cordero 2008), 1.0 Å between hydrogens`. `UsageError` exits 2; `_emit_json`, `Out`,
`describe_point`, `_point_doc`, `_requested_point`.

**Parser** (`core/parser.py`). `GeometryPoint` (line 238) fields `scan_step, cycle, atoms,
energy, energy_label`. `JobState` fields include `qm_atom_indices: set | None`, `points`,
`start_atoms`. Literal prefilters: `_RARE_MARKERS_RE` (line 158, lines reaching
`_feed_marker`) and `_LINE_OF_INTEREST_PARTS` (line 186, what `feed_text` lets through outside
a block); `_in_block()` (line 539) lists the block flags; `_process(line)` (line 547) routes
lines, e.g. `if self._in_qm1_composition or "QM1 Subsystem" in line: self._feed_qm1(...)`.
`current_point()` returns the point of the current `(scan_step, cycle)`. The cache key is a hash
of `parser.py`'s source, so new fields invalidate old cache entries by themselves.
`validate.MARKER_CASES` (line 64) is a list of `(line, predicate)`; `test_every_marker_reaches_its_parser`
runs it through `feed_line` and `feed_text`.

**Real formats** (read from the person's outputs; never used in tests). ORCA:
```
  Mayer bond orders larger than 0.100000
B(  0-O ,  1-H ) :   0.9963 B(  0-O ,  2-H ) :   0.9961 
B(  2-C ,  8-C ) :   0.8311 B(  5-C ,  6-H ) :   0.9747 B(  5-C ,  7-H ) :   0.9281

```
(rows of up to three pairs, the block ends at a blank line). A QM/XTB output prints
`Number of link atoms                   ... 2` and `QM1 Subsystem                          ...  61  64 120 …`;
per optimization cycle the whole system's coordinate block (140 atoms) comes first, then the
QM-subsystem blocks (22 = 20 QM + 2 link), then the SCF and, in cycle 1 only, the Mayer block
numbered over the subsystem (20 and 21 are the link hydrogens). xtb's `wbo`:
`           7           1  0.96244885145753034     ` (1-based atoms, then the order).

**Jobs** (`core/job.py`). `job.file_geometry` is a `FileGeometry(atoms, source)` when the log
printed no coordinates; for an xtb run its `source` is `job.state.result_geometry_file`
(e.g. `xtbopt.xyz`). An xtb run's namespace is `None if job.state.stem == job.state.program
else job.state.stem`. `job.state.program` is `"orca"`, `"xtb"` or `"crest"`.

**TUI** (`tui/app.py`). `GEOMETRY_BINDINGS` (line 422) ends with the group keys `{ } M g`.
`DraftEdit` (line 463) fields `job, base, picked, target, result, action, where`.
`RotatableGeometryImage`: `self.selection` (picks), `self.group`, `set_group(atoms,
keep_undo=False)` (line 998), `_edit_context()`, `action_edit_value` (prompt via
`ValuePrompt(label, start_text)` and callback `_value_entered`), `action_nudge_up/down` →
`_nudge(sign)` (line 1134; calls `_edit_context`, needs 2–4 picks), `preview(base, selection,
target)` (line 1148), `action_back_out`, `action_write_draft` → `_draft_path_entered` →
`_draft_keywords_entered` (writes `draft.result.atoms` with `write_draft` and calls
`self.app.show_draft(written.input, draft.picked)`), `drop_stale_draft`. `set_selection` drops a
draft whose `picked` differs. `self.app.drafts_refused()` says why a mirror cannot write.
`geometry_shown(job, point)` returns `(atoms, shown)`. `KEY_PANEL["geometry"]` rows are
`(keys, (actions…), text)`; `test_the_key_panel_is_compact_and_complete` holds the actions
equal to the bindings and the panel within 100 × 26. The TUI edit test pattern (answering a
prompt): `pilot.press("e")`, `backspace` ×5, `pilot.press(*"110")`, `pilot.press("enter")`
(`tests/test_orcamon.py` ~line 2412).

**Test fixtures.** `tests/test_monitor.py`: `SELECT_ATOMS` (10 atoms: C0 (0,0,0), C1 (1.5,0,0),
C2 (0.75,1.3,0), C3 (−1.5,0,0), S4 (−1.5,−1.82,0), H5 (−1.5,−3.16,0), H6 (−2.5,0.5,0),
O7 (5,0,0), H8 (5.96,0,0), H9 (4.76,0.93,0); bonds (0,1) (0,2) (0,3) (1,2) (3,4) (3,6) (4,5)
(7,8) (7,9)), `WATER_XYZ`, `XTB_OPT_LOG`. `tests/test_orcamon.py`: `_orcamon(argv)`,
`_json(argv)`, `_water_job(root, name)`, `_runs_tree(root)` (holds `xtb_slurm/` — an xtb run
whose log says `optimized geometry written to: xtbopt.xyz`, with `xtbopt.xyz` = `WATER_XYZ`, no
namespace).

**New fixture** `MOVE_ATOMS` (AG1 adds it to `tests/test_monitor.py`), 6 atoms:
`C (0,0,0)`, `C (1.5,0,0)`, `O (4,0,0)`, `H (4.6,0.75,0)`, `H (4.6,−0.75,0)`, `He (7.5,0,0)`;
bonds (0,1), (2,3), (2,4). Group {2,3,4}, reference {0,1}: direction (1,0,0) (centres
(4.4,0,0) and (0.75,0,0)). Prototype values: `--by 1.0` puts O at (5,0,0), closest new
contact H–He 2.0427 Å, no new bond; `--by -1.0` makes the new bond 1-2 at 1.5 Å (C–O limit
1.704); until-clear 2.8 → 6.3 Å, passing He (5); 3.0 → 6.5 Å, passing He; 2.5 → 0 (already
clear).

---

# Phase 1 — Move a group

### AG1 — The rigid group move

**Why:** moving a substrate out of a cavity, or a guest away from a host, is a rigid
translation of a group (D1–D3); `core/edit.py` only turns or slides one side of a bond.
**Depends on:** none.
**Files:** `src/orcamon/core/edit.py`, `tests/test_monitor.py`.

**Do:**
1. In `core/edit.py` add `@dataclass class GroupMove` with fields `atoms: list`,
   `moved: list` (sorted group), `distance: float` (signed Å moved along `direction`),
   `direction: tuple` (unit vector), `new_bonds: list`, `closest: tuple | None`,
   `passed: list` (sorted atoms the group passed closer than `until_clear`; `[]` for `--by`),
   `before: None = None`, `after: None = None`, `fixed_side: None = None` (so code that reads an
   `EditResult` reads these the same way). Extend the module docstring with the D1–D3 rules.
2. `move_group(atoms, group, reference, distance=None, until_clear=None) -> GroupMove`.
   Exactly one of `distance`/`until_clear` must be given (`ValueError` otherwise). Refusals,
   each `EditError`, in this order:
   empty group → `"the group is empty"`; empty reference → `"no reference atoms to move away from"`;
   `_check_in_range` of both (its `ValueError` propagates); an atom in both →
   `f"atom {i} is in both the group and the reference"` (smallest such i);
   bonds crossing the group boundary, over `_pairs_for(atoms)` →
   `"the group is bonded to the rest: " + ", ".join(f"{a} {ea}-{b} {eb} {d:.2f} Å" ...) + "; a rigid move would stretch it (select the whole molecule, or move a group that is not bonded)"`
   with `a` the group atom; centres under 0.1 Å apart →
   `f"the group's centre is {L:.2f} Å from the reference's centre, too close to give a direction: choose reference atoms off to one side (for a guest in a cavity, the far rim's atoms)"`;
   `distance == 0` → `"a move of 0 Å changes nothing"`; `until_clear <= 0` →
   `"--until-clear needs a distance above 0 Å"`.
3. `u` = unit vector from the reference centre to the group centre. For `until_clear = X`
   compute the move with this exact interval sweep (no stepping):
   ```python
   intervals = []
   for a in group:
       for b in range(len(atoms)):
           if b in group:
               continue
           p = (atoms[a][1] - atoms[b][1], atoms[a][2] - atoms[b][2], atoms[a][3] - atoms[b][3])
           s = u[0] * p[0] + u[1] * p[1] + u[2] * p[2]
           disc = s * s - (p[0] ** 2 + p[1] ** 2 + p[2] ** 2) + X * X
           if disc > 0:
               root = math.sqrt(disc)
               intervals.append((-s - root, -s + root, b))
   t = 0.0
   for lo, hi, _b in sorted(intervals):
       if lo >= t:
           break
       if hi > t:
           t = hi
   passed = sorted({b for lo, _hi, b in intervals if 0 <= lo < t})
   ```
   (Between `lo` and `hi`, atoms `a` and `b` are closer than X; `t` is the smallest move ≥ 0 in
   no such interval.) `t == 0` → `EditError(f"nothing is closer than {X:.2f} Å to the group already: it need not move")`.
   For `distance = D`, `t = D` and `passed = []`.
4. The new atoms: every group atom shifted by `t * u`, every other atom the same tuple; then
   `new_bonds, closest = _contacts(_pairs_for(atoms), after, sorted(group), (-1, -1))`.
5. `move_text(group, reference, move) -> str`:
   `f"move {len(group)} atoms ({cli_ranges(group)}) {move.distance:+.2f} Å away from {cli_ranges(reference)}"`
   (import `cli_ranges` from `.selection`).
6. Add the fixture `MOVE_ATOMS` (§ Facts) as a module-level constant in `tests/test_monitor.py`
   and `test_a_group_moves_rigidly` (and to the run list).

**Acceptance (`test_a_group_moves_rigidly`):**
- `move_group(MOVE_ATOMS, {2,3,4}, {0,1}, distance=1.0)`: `atoms[2] == ("O", 5.0, 0.0, 0.0)`
  (each coordinate within 1e-9), atoms 0, 1 and 5 are the same tuples as before, `direction`
  ≈ (1, 0, 0), `distance == 1.0`, `new_bonds == []`, `round(closest[0], 4) == 2.0427` and
  `closest[1:] in ((3, 5), (4, 5))`, `passed == []`; the input list is unchanged.
- `distance=-1.0`: `new_bonds == [(1, 2, 1.5)]` (distance within 1e-9).
- `until_clear=2.8`: `round(distance, 6) == 6.3`, `passed == [5]`; `until_clear=3.0`:
  `round(distance, 6) == 6.5`; `until_clear=2.5` raises `EditError` with
  `nothing is closer than 2.50 Å to the group already: it need not move`.
- Group {2,3}: raises `the group is bonded to the rest: 2 O-4 H 0.96 Å; a rigid move would stretch it (select the whole molecule, or move a group that is not bonded)`.
- Group {2,3,4}, reference {1,2}: raises `atom 2 is in both the group and the reference`.
- `[("C",-2.0,0.0,0.0), ("C",2.0,0.0,0.0), ("He",0.0,0.0,0.0)]` (no bonds), group {2},
  reference {0,1}: raises the centres message starting
  `the group's centre is 0.00 Å from the reference's centre`.
- `move_text({2,3,4}, {0,1}, move)` for the `distance=1.0` move ==
  `move 3 atoms (2:4) +1.00 Å away from 0:1`.
- Both suites `0 failure(s)`.

### AG2 — `orcamon edit --move-group`

**Why:** the agent's way to move a group the person named, with the same outputs and checks as
every other edit (D1–D3, D11).
**Depends on:** AG1.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`,
`tests/test_orcamon.py`.

**Do:**
1. `cli/__init__.py`, the `edit` parser: add to the `what` group
   `--move-group SPEC` "move these atoms as one rigid body: ORCA's 0-based numbers and
   inclusive ranges, e.g. 12:30"; as ordinary options `--away-from SPEC` "with --move-group: the
   atoms whose centre the group moves away from (a group, or one atom)", `--by ANGSTROM` (float)
   "with --move-group: how far to move; negative moves toward", `--until-clear ANGSTROM` (float)
   "with --move-group: move until no atom of the group is closer than this to the rest".
   Update the parser's help text to name moving a group.
2. `cmd_edit`: when `--away-from`, `--by` or `--until-clear` is given without `--move-group` →
   `UsageError("--away-from, --by and --until-clear go with --move-group")`. With
   `--move-group`: `--away-from` is required (`UsageError("--move-group needs --away-from")`),
   exactly one of `--by`/`--until-clear` (`UsageError("--move-group needs --by or --until-clear")`),
   and `--move` is refused (`UsageError("--move does not apply to --move-group")`). Parse both
   specs with `selection.parse_ranges(spec, n)` (`ValueError` → `UsageError`), call
   `edit.move_group` (`ValueError` → `UsageError`).
3. Output for a group move, through the existing paths (`-o`, `--draft`, `--replace`, the
   new-bond refusal, the QM/environment split): `action = edit.move_text(...)`; the second line
   `f"moved {len(moved)} of {n} atoms{split}, along ({ux:.3f}, {uy:.3f}, {uz:.3f})"`; the
   `closest new contact` and `new bond` lines as today; when `passed` is not empty a line
   `f"on the way it passes closer than {X:.2f} Å to: " + ", ".join(f"{b} {element}" ...)`.
   JSON: `"edit": {"kind": "move-group", "atoms": sorted(group), "value": round(distance, 4),
   "away_from": sorted(reference), "until_clear": X or None,
   "direction": [round(c, 4) for c in direction], "passed": passed}`; `before`, `after`,
   `fixed_side` null; every other key as for the other edits. A draft is focused with
   `_queue_focus(view, file, group=sorted(group))` (no picks).
4. `SKILL.md`, "Changing a geometry": one sentence naming the flags inline:
   "`orcamon edit JOB --move-group SPEC --away-from SPEC --by D` (or `--until-clear X`) moves a
   group rigidly away from the centre of other atoms." (AG10 writes the full text.)
5. Add `test_edit_moves_a_group` to `tests/test_orcamon.py` (and the run list): a job directory
   `mv` holding only `job.inp` = `"! B97-3c\n* xyz 0 1\n"` + the `MOVE_ATOMS` lines + `"*\n"`
   (import `MOVE_ATOMS` from `test_monitor`); argv
   `["--root", root, "--liveness", "mtime", "--no-cache", "edit", "mv", ...]`. Every `-o` file
   and `--draft` directory below is an absolute path inside the test's temporary directory.

**Acceptance:**
- `--move-group 2:4 --away-from 0:1 --by 1 -o out.xyz` exits 0; its text starts
  `move 3 atoms (2:4) +1.00 Å away from 0:1`, then
  `moved 3 of 6 atoms, along (1.000, 0.000, 0.000)`, then a line starting
  `closest new contact: ` and containing `-5 He 2.043 Å`; `out.xyz` has O at x = 5.0.
- `--by -1 -o out2.xyz` exits 2 with `refused: the edit makes 1 new bond` in stderr and no
  `out2.xyz`.
- `--until-clear 2.8 --json -o out3.xyz`: `edit.value == 6.3`, `edit.passed == [5]`,
  `edit.away_from == [0, 1]`, `edit.until_clear == 2.8`, `edit.direction == [1.0, 0.0, 0.0]`;
  the text form prints `on the way it passes closer than 2.80 Å to: 5 He`.
- `--move-group 2:3 --away-from 0:1 --by 1 -o x.xyz` exits 2 naming `the group is bonded to the rest`;
  `--by 1` without `--move-group` (with `--rotate-bond 0 1 10`) exits 2 with
  `--away-from, --by and --until-clear go with --move-group`; `--move-group 2:4 --by 1` exits 2
  with `--move-group needs --away-from`; `--move-group 2:4 --away-from 0:1` exits 2 with
  `--move-group needs --by or --until-clear`.
- `--move-group 2:4 --away-from 0:1 --by 1 --draft <root>/mv_out` writes a draft whose
  `job.xyz` has O at x = 5.0 and exits 0.
- `test_the_skill_names_every_command`, `test_the_skill_reference_matches_the_parser` pass;
  both suites `0 failure(s)`.

### AG3 — Preview a group move in the TUI

**Why:** the person moves the group they built by hand, sees it, and writes it as a draft (D4).
**Depends on:** AG1.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `DraftEdit` gains `group: frozenset | None = None` (None for a value edit; the moved atoms
   for a group move); its `result` may be an `EditResult` or a `GroupMove`. Add
   `GROUP_MOVE_STEP = 0.25` (Å) next to `NUDGE_STEP`.
2. Binding `("t", "move_group", "Move group")` appended to `GEOMETRY_BINDINGS`; `KEY_PANEL["geometry"]`
   gains `("t", ("move_group",), "move group")` after the `M g` row.
3. `action_move_group`: refuse with `self.app.drafts_refused()` as `e` does; no group or no picks →
   `self.notify("ctrl+click the atoms to move, then click the atoms to move them away from", severity="error")`
   and return. Prompt `ValuePrompt(f"move the group of {len(self.group)} atoms away from the picked atoms by, in Å (negative moves it closer); enter previews it, escape cancels", start)`
   with `start` the live move draft's `target` as `f"{target:.2f}"`, else `"1.00"`; callback
   `_move_entered(value)`: `None` → return; not a float → notify `f"not a number: {value!r}"`
   (error); else `self.preview_move(float(value))`.
4. `preview_move(distance)`: `base = geometry_shown(self._job, self._point)[0]`;
   `result = geometry_edit.move_group(base, self.group, set(self.selection), distance=distance)`
   (`ValueError` → notify the message as an error, return); stop modes as `preview` does; set
   `self.draft = DraftEdit(job=self._job, base=base, picked=tuple(self.selection),
   target=distance, result=result, action=geometry_edit.move_text(self.group, self.selection, result),
   where=describe_point(shown) or "latest", group=frozenset(self.group))`; warn about new bonds
   as `preview` does; request a redraw and `update_detail()`.
5. `_nudge(sign)`: when `self.draft is not None and self.draft.group is not None`, call
   `self.preview_move(self.draft.target + sign * GROUP_MOVE_STEP)` and return before the
   existing body. `set_group`: when a live draft has `group is not None` and
   `draft.group != frozenset(atoms)`, drop the draft (`self.draft = None`) before redrawing.
6. Add `test_the_tui_previews_a_group_move` to `tests/test_orcamon.py` (and the run list): an
   input-only job directory `mv` (as in AG2, `MOVE_ATOMS` inline) under the TUI root, the app as
   in the TUI edit test, `geometry.set_group(frozenset({2, 3, 4}))` and
   `geometry.set_selection((0, 1))`, then the keys.

**Acceptance (`test_the_tui_previews_a_group_move`):**
- `t`, backspace ×5, `2`, enter → `geometry.draft.group == {2, 3, 4}`, the previewed O
  (`geometry.draft.result.atoms[2]`) has x = 6.0 (within 1e-9), the pane title contains
  `DRAFT move 3 atoms (2:4) +2.00 Å away from 0:1`; the job directory still holds only `job.inp`.
- `plus` → O at x = 6.25; `minus` twice → O at x = 5.75.
- `escape` → `geometry.draft is None`, group and picks unchanged.
- `t` with no picks (after `geometry.set_selection(())`) leaves `geometry.draft is None`.
- A preview, then `geometry.set_group(frozenset({2, 3}))` → `geometry.draft is None`.
- `test_the_key_panel_is_compact_and_complete`, `test_question_mark_lists_every_key` and the
  existing TUI edit tests pass; both suites `0 failure(s)`.

**If unsure:** if the key panel exceeds 26 rows, replace the `M g` row and the new `t` row with
`("M g t", ("group_molecule", "group_picks", "move_group"), "group mol / picks / move")`; if it
still does, stop.

---

# Phase 2 — Put a group in the QM region

### AG4 — Rewrite QMAtoms in a written input

**Why:** "add these atoms to the xtb layer" is a change to the input's QMAtoms list (D5); the
draft writer can change keywords and the Hessian but not the regions.
**Depends on:** none.
**Files:** `src/orcamon/core/draft.py`, `tests/test_monitor.py`.

**Do:**
1. `with_qm_atoms(text: str, atoms) -> str` in `core/draft.py`: the first match of
   `orca_input._QMATOMS_RE` in `text` whose line, from its start to the match, holds no `#`
   (a commented-out list is skipped); none → `DraftError("the input has no QMAtoms { } list to change: make the job multilayer by hand first")`;
   empty `atoms` → `DraftError("the QM region would be empty")`; else the text with that
   match's brace contents replaced by `selection.format_ranges(atoms)` and everything else,
   including the `QMAtoms` spelling, whitespace and `end`, unchanged.
2. `write_draft` and `write_replace` gain `qm_atoms=None`; when given, apply
   `with_qm_atoms(written_text, qm_atoms)` right after the keywords and Hessian are applied and
   before the geometry line is searched. Extend both docstrings and the module docstring (D5).
3. Add `test_qm_atoms_are_rewritten` to `tests/test_monitor.py` (and the run list).

**Acceptance (`test_qm_atoms_are_rewritten`):**
- `with_qm_atoms("%qmmm\n  QMAtoms {0:2} end\nend\n", {0, 1, 2, 3})` ==
  `"%qmmm\n  QMAtoms {0:3} end\nend\n"`.
- `with_qm_atoms("%QMMM\nQMATOMS\n\t{61 64 120}\nEND\nEND\n", {61, 64, 120, 121})` ==
  `"%QMMM\nQMATOMS\n\t{61 64 120:121}\nEND\nEND\n"`.
- `with_qm_atoms("# QMAtoms {9}\n%qmmm QMAtoms {1 2} end end\n", {5})` ==
  `"# QMAtoms {9}\n%qmmm QMAtoms {5} end end\n"`.
- No list → `DraftError` with `the input has no QMAtoms { } list to change`; `frozenset()` →
  `the QM region would be empty`.
- `write_draft` on a temporary job (input with `%qmmm QMAtoms {0:2} end end` and an inline
  `* xyz` of `SELECT_ATOMS`, loaded as `Job(d, "job", d.parent)` and refreshed with
  `job.refresh(Liveness(False, "process"))`) with
  `qm_atoms={7, 8, 9}` writes an input containing `QMAtoms {7:9}`; `write_replace` with
  `qm_atoms={0}` rewrites the source input to `QMAtoms {0}` and keeps `job.inp.bak`.
- Both suites `0 failure(s)`.

### AG5 — `orcamon derive --qm-atoms / --add-qm / --remove-qm`

**Why:** the agent turns "put the selected groups in the xtb layer" into one checked command
(D5, D6, D11).
**Depends on:** AG4.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`,
`tests/test_orcamon.py`.

**Do:**
1. The `derive` parser gains a mutually exclusive (not required) group: `--qm-atoms SPEC`
   "set the input's QMAtoms to these atoms", `--add-qm SPEC` "add these atoms to QMAtoms",
   `--remove-qm SPEC` "remove these atoms from QMAtoms (in QM/XTB: put them in the xtb layer)".
2. `cmd_derive`: when one is given, `before = qm_atoms(job.inp_path.read_text(errors="replace"))`;
   `None` → `UsageError("the input has no QMAtoms { } list to change: make the job multilayer by hand first")`;
   `spec = selection.parse_ranges(value, len(point.atoms))` (`ValueError` → `UsageError`);
   `after` = `spec`, `before | spec` or `before - spec`; pass `qm_atoms=after` to
   `write_draft`/`write_replace` (`DraftError` → `UsageError` as today). Resolve `point` once,
   before the branch, for both paths.
3. Output when QMAtoms was given: text, after the `wrote draft …`/`replaced …` line,
   `f"QMAtoms {len(before)} -> {len(after)} atoms: {selection.orca_ranges(after)}"` and, when
   `after != before`,
   `f"warning: the * line's charge {c} and multiplicity {m} are the QM region's; QMAtoms changed, so check them"`
   (`c`, `m` from `job.input.charge` / `job.input.mult`, `?` when None). JSON: the `draft` or
   `replace` object gains `"qm_atoms": {"before": sorted(before), "after": sorted(after)}`
   (`null` when no QMAtoms option was given).
4. `SKILL.md`, the derive section: one sentence naming `--remove-qm` and `--add-qm` inline
   (AG10 writes the full text).
5. Add `test_derive_rewrites_qm_atoms` to `tests/test_orcamon.py` (and the run list): a job
   directory `qmx` holding only `job.inp` =
   `"! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 1\n"`
   + the `SELECT_ATOMS` lines + `"*\n"`, and an ordinary job `plain` (`"! B97-3c\n* xyz 0 1\n"` +
   the same lines).

**Acceptance:**
- `derive qmx --remove-qm 3 --draft <root>/d1` exits 0 (warnings only); the written input holds
  `QMAtoms {0:2}`; the text has `QMAtoms 4 -> 3 atoms: {0:2}` and
  `warning: the * line's charge 0 and multiplicity 1 are the QM region's; QMAtoms changed, so check them`.
- `derive qmx --add-qm 7:9 --draft <root>/d2 --json`: `draft.qm_atoms == {"before": [0,1,2,3], "after": [0,1,2,3,7,8,9]}`.
- `derive qmx --qm-atoms 0:3 --draft <root>/d3` prints no `QMAtoms changed` warning.
- `derive plain --add-qm 1 --draft <root>/d4` exits 2 with
  `the input has no QMAtoms { } list to change` and `d4` does not exist; `--remove-qm 0:3` on
  `qmx` exits 2 with `the QM region would be empty`; `--add-qm 12` exits 2 naming the range.
- `derive qmx --remove-qm 3 --replace --yes` rewrites `qmx/job.inp` to `QMAtoms {0:2}` and keeps
  `job.inp.bak`.
- Both suites `0 failure(s)`.

### AG6 — Check the QM boundary and the QM region's electrons

**Why:** changing QMAtoms is where a ring gets cut or the QM region's electron count stops
matching its multiplicity; `check` names neither today (D6, D7).
**Depends on:** none.
**Files:** `src/orcamon/core/inputcheck.py`, `tests/test_orcamon.py`.

**Do:**
1. In `check_input`, inside the existing `if qm:` branch (after the `qm_boundary_h` loop), when
   every QM index is in range for `atoms`:
   `adj = selection.adjacency(len(atoms), bonds(atoms))`, `found = selection.cuts(atoms, adj, qm)`.
2. `qm_boundary_cut`: for each cut whose reasons, without `hydrogen`, are not empty, a warning
   `f"the QM boundary cuts {c.inside} {ei}-{c.outside} {eo} ({c.distance:.2f} Å): {text}; a link atom fits a single C-C bond best"`
   with `text = ", ".join(selection.REASON_TEXT[r] for r in c.reasons if r != "hydrogen")`.
3. `qm_parity`: when `inp.charge` and `inp.mult` are known and every QM atom's element is in
   `ATOMIC_NUMBERS`: `z = Σ Z(qm)`, `caps = len(found)`, `e = z + caps - inp.charge`; when
   `(e - (inp.mult - 1)) % 2 != 0` a warning
   `f"the QM region has {e} electrons ({z} from its {len(qm)} atoms, {caps} from link atoms, charge {inp.charge}): multiplicity {inp.mult} needs an {'odd' if inp.mult % 2 == 0 else 'even'} number"`.
4. Add `test_check_reads_the_qm_boundary` to `tests/test_orcamon.py` (and the run list): job
   directories with inline `SELECT_ATOMS` and `"! QM/XTB B97-3c\n%qmmm\n  QMAtoms {…} end\n  Charge_Total 0\n  Mult_Total 1\nend\n* xyz 0 M\n"`,
   run `check --json`.

**Acceptance:**
- QMAtoms `{0:2}`, `* xyz 0 1`: a `qm_parity` warning with message
  `the QM region has 19 electrons (18 from its 3 atoms, 1 from link atoms, charge 0): multiplicity 1 needs an even number`;
  no `qm_boundary_cut` (the one cut, 0–3, is clean). The same with `* xyz 0 2`: no `qm_parity`.
- QMAtoms `{0:3}`, `* xyz 0 1`: no `qm_parity` (26 electrons); one `qm_boundary_cut`
  `the QM boundary cuts 3 C-4 S (1.82 Å): not C-C; a link atom fits a single C-C bond best`;
  the existing `qm_boundary_h` warning for 3–6 is still there.
- QMAtoms `{0}`, `* xyz 0 1`: two `qm_boundary_cut` warnings ending `: ring; a link atom fits a single C-C bond best`
  (for 0–1 and 0–2) and a `qm_parity` warning (9 electrons).
- The existing `check` tests pass unchanged; both suites `0 failure(s)`.

---

# Phase 3 — Bond orders

### AG7 — Parse ORCA's Mayer bond orders and the link-atom count

**Why:** the distance rule cannot tell a forming bond from a contact; ORCA's Mayer orders can,
where it printed them (D8).
**Depends on:** none.
**Files:** `src/orcamon/core/parser.py`, `src/orcamon/validate.py`, `tests/test_monitor.py`.

**Do:**
1. `GeometryPoint` gains `bond_orders: dict | None = None` — `{(i, j): order}`, `i < j`, in the
   numbering ORCA printed (D8). `JobState` gains `link_atoms: int = 0`,
   `_in_mayer_block: bool = False`, `_mayer_pending: dict = field(default_factory=dict)`.
2. Patterns: `_MAYER_HEADER = "Mayer bond orders larger than"`;
   `_MAYER_PAIR_RE = re.compile(r"B\(\s*(\d+)-\s*([A-Za-z]+)\s*,\s*(\d+)-\s*([A-Za-z]+)\s*\)\s*:\s*(-?\d+\.\d+)")`;
   `_LINK_ATOMS_RE = re.compile(r"^Number of link atoms\s*\.\.\.\s*(\d+)")`. Add
   `Number of link atoms` to `_RARE_MARKERS_RE` and set `self.link_atoms` in `_feed_marker`
   when `_LINK_ATOMS_RE.match(line.strip())`. Add `"Mayer bond orders larger than"` to
   `_LINE_OF_INTEREST_PARTS`, and `self._in_mayer_block` to `_in_block()`.
3. In `_process`, after the QM1 routing:
   `if self._in_mayer_block or _MAYER_HEADER in line: self._feed_mayer(line)`. `_feed_mayer`:
   on the header line, open the block (`_in_mayer_block = True`, `_mayer_pending = {}`) and
   return; inside, every `_MAYER_PAIR_RE` match adds `(min(i, j), max(i, j)) -> float`; a line
   with no match closes the block, and when `_mayer_pending` is not empty sets
   `self.current_point().bond_orders = self._mayer_pending`. A later block for the same point
   replaces the earlier one.
4. `validate.MARKER_CASES` gains
   `("Number of link atoms                   ... 2", lambda s: s.link_atoms == 2)` and
   `("  Mayer bond orders larger than 0.100000", lambda s: s._in_mayer_block)`.
5. Add `test_mayer_bond_orders_are_read` to `tests/test_monitor.py` (and the run list): a
   synthetic output (a `CARTESIAN COORDINATES (ANGSTROEM)` block of the water `O 0 0 0`,
   `H 0.96 0 0`, `H -0.24 0.93 0`, a blank line, then the two-pair Mayer block of § Facts'
   first row and a blank line) fed once through `feed_line` per line and once through
   `feed_text` into fresh `JobState(path=Path("/nonexistent"))` states.

**Acceptance (`test_mayer_bond_orders_are_read`):**
- Both paths give `points[-1].bond_orders == {(0, 1): 0.9963, (0, 2): 0.9961}` and leave
  `_in_mayer_block` False.
- A block of two rows (`B(  0-O ,  1-H ) :   0.9963 B(  2-C ,  8-C ) :   0.8311 ` then
  `B(  5-C , 13-O ) :   0.2359 `) gives three entries including `(5, 13): 0.2359`.
- `Number of link atoms                   ... 2` sets `link_atoms == 2`.
- `test_every_marker_reaches_its_parser` passes (with the two new cases); both suites
  `0 failure(s)`.

### AG8 — Bond orders for a geometry, mapped and classified

**Why:** the printed numbers need mapping to the geometry the person sees (D8), xtb runs have
their own file (D9), and the agent needs the disagreements named, not a matrix (D10).
**Depends on:** AG7.
**Files:** `src/orcamon/core/bondorders.py` (new), `tests/test_monitor.py`.

**Do:**
1. New standard-library module `core/bondorders.py` with a docstring stating D8–D10.
   `WEAK_BELOW = 0.5`, `PARTIAL_FROM = 0.2`.
   `@dataclass(frozen=True) class BondOrders: source: str; orders: dict; covered: frozenset`.
2. `read_wbo(path, n) -> dict | None`: lines of three tokens `i j order` (1-based), as
   `{(min(i, j) - 1, max(i, j) - 1): float}`; `None` when the file is missing or unreadable, a
   line does not parse, or an index is outside `1..n` (the file belongs to another geometry).
3. `for_point(job, point) -> BondOrders | None`:
   - `raw = getattr(point, "bond_orders", None)`; when not None (ORCA): `qm =
     job.state.qm_atom_indices`; `n = len(point.atoms)`; if `qm` is None, or
     `n == len(qm) + job.state.link_atoms`: `orders = raw`, `covered = frozenset(range(n))`;
     else `local = sorted(qm)` and `orders = {(min(local[a], local[b]), max(local[a], local[b])): v
     for (a, b), v in raw.items() if a < len(local) and b < len(local)}`,
     `covered = frozenset(qm)`. Drop pairs with an index ≥ n. Source `"Mayer"`.
   - xtb: `job.state.program == "xtb"`, `point` is `job.file_geometry`, and
     `job.state.result_geometry_file` equals `point.source`: `read_wbo(job.state.path /
     (f"{ns}.wbo" if ns else "wbo"), len(point.atoms))` with the namespace of § Facts; source
     `"Wiberg"`, covered = every atom.
   - otherwise `None`.
4. `order(bo, i, j) -> float | None`: `None` when either atom is not covered, else
   `bo.orders.get((min, max), 0.0)`.
5. `disagreements(atoms, pairs, bo) -> list[tuple]`: `(i, j, distance, order, kind)`, sorted by
   `(i, j)`: `kind = "weak"` for every pair of `pairs` (the distance rule's bonds) with both
   atoms covered and `order < WEAK_BELOW`; `kind = "partial"` for every pair of `bo.orders` not
   in `pairs` with `order ≥ PARTIAL_FROM`.
6. Add `test_bond_orders_map_and_classify` to `tests/test_monitor.py` (and the run list).

**Acceptance (`test_bond_orders_map_and_classify`):**
- `read_wbo` on a temporary file with `"           2           1  0.96244885145753034     \n           3           1  0.95\n"`
  and `n = 3` gives `{(0, 1): 0.96244885145753034, (0, 2): 0.95}`; with `n = 2` gives `None`; a
  missing file gives `None`.
- Mapping: construct `Job(d, "job", d.parent)` on a temporary directory holding
  `job.inp` = `"! B97-3c\n* xyz 0 1\nH 0 0 0\n*\n"` (no refresh needed), set
  `job.state.qm_atom_indices = {1, 3}` and `job.state.link_atoms = 1`, and take
  `GeometryPoint(None, 1, atoms=[("C", float(k), 0.0, 0.0) for k in range(5)],
  bond_orders={(0, 1): 1.2, (0, 2): 0.9})`: `for_point` gives `source == "Mayer"`,
  `orders == {(1, 3): 1.2}` and `covered == {1, 3}`. With a 3-atom point (`3 == 2 + 1`, the
  subsystem) it gives the raw `{(0, 1): 1.2, (0, 2): 0.9}` and `covered == {0, 1, 2}`. With
  `qm_atom_indices = None` and the 5-atom point it gives the raw orders and `covered == {0..4}`.
- `order(bo, 1, 3) == 1.2`, `order(bo, 0, 1) is None` for the mapped case.
- `disagreements` on `SELECT_ATOMS` with `bonds(SELECT_ATOMS)` and
  `BondOrders("Mayer", {(0, 1): 0.9, (3, 4): 0.3, (1, 7): 0.25}, frozenset(range(10)))`: weak
  includes `(0, 2, …, 0.0, "weak")` and `(3, 4, …, 0.3, "weak")` (every bonded pair without an
  order of 0.5 is weak), partial is exactly `(1, 7, 3.5, 0.25, "partial")` (distance within
  1e-9).
- Both suites `0 failure(s)`; `test_the_core_needs_only_the_standard_library` passes.

### AG9 — Bond orders in `connectivity` and `select`

**Why:** the two places an agent decides "is this a bond": what a run formed and broke, and what
a group would cut (D10, D11).
**Depends on:** AG8.
**Files:** `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `cmd_connectivity`: `bo = bondorders.for_point(job, last_point)`; when None and `--point` was
   not given, the point of `job.state.points` whose `atoms is job.state.start_atoms`, if any,
   and its orders; remember which point (`where = describe_point(that point) or "latest"`).
   With `bo`: `found = bondorders.disagreements(atoms_of_that_point, bonds(atoms_of_that_point), bo)`.
   Text: before the final `bonds: …` line, `f"bond orders ({bo.source}, {where}): " +
   ("the distance rule agrees" if not found else f"{len(found)} pair{'s' if len(found) != 1 else ''} the distance rule reads otherwise")`,
   then per entry `f"{kind:<9}{i} {ei}-{j} {ej} {d:.2f} Å: " + ("bonded by distance, bond order " if kind == "weak" else "not bonded by distance, bond order ") + (f"{o:.2f}" if o >= 0.1 else "under 0.1")`.
   JSON: `"bond_orders": null` or `{"source", "point": where, "weak": [...], "partial": [...]}`,
   each entry `{"atoms": [i, j], "elements": [ei, ej], "distance": round(d, 3), "order": round(o, 4)}`.
2. `cmd_select`: `bo = bondorders.for_point(job, point)`; each unclean cut row gets
   `f", bond order {o:.2f}"` (or `", bond order under 0.1"` for 0 < 0.1) when
   `bondorders.order(bo, inside, outside)` is not None; `_cuts_doc` gains `bo=None` and each cut
   gains `"bond_order"` (`round(o, 4)` or `None`).
3. Add `test_bond_orders_reach_connectivity_and_select` to `tests/test_orcamon.py` (and the run
   list): (a) an ORCA job `bo` whose `job.inp` is `_OPT_FREQ` and whose `job.out` is
   `_opt(2, [-80.00, -80.10])` + `"  Mayer bond orders larger than 0.100000\n"` +
   `"B(  0-O ,  1-H ) :   0.9963 B(  1-H ,  2-H ) :   0.3000 \n\n"` + `_CONVERGED + "\n" + _DONE + "\n"`
   (the helpers of `tests/test_orcamon.py`; `_opt` prints the water of `_coords`, O–H 0.96 and
   0.9605 Å, H–H 1.518 Å, at cycles 1 and 2, so the block follows cycle 2); (b) `_runs_tree(root)` with
   `xtb_slurm/wbo` = `"           2           1  0.96244885145753034\n           3           1  0.95\n"`.

**Acceptance:**
- (a) `connectivity bo` exits 0 and prints, directly before the `bonds:` line, the three lines
  `bond orders (Mayer, cycle 2): 2 pairs the distance rule reads otherwise`,
  `weak     0 O-2 H 0.96 Å: bonded by distance, bond order under 0.1` and
  `partial  1 H-2 H 1.52 Å: not bonded by distance, bond order 0.30`; `--json` has
  `bond_orders.source == "Mayer"`, `bond_orders.point == "cycle 2"`, one `weak` entry with
  `atoms == [0, 2]` and `order == 0.0`, and one `partial` entry with `atoms == [1, 2]` and
  `order == 0.3`.
- (b) `select xtb_slurm --atoms 0 --json`: two cuts, `bond_order` 0.9624 for 0–1 and 0.95 for
  0–2; the text rows end `, bond order 0.96` and `, bond order 0.95`.
- A job without bond orders prints no `bond orders` line and `"bond_orders": null`; the existing
  connectivity and select tests pass unchanged; both suites `0 failure(s)`.

---

# Phase 4 — Documentation

### AG10 — README and skill

**Why:** the person needs the `t` key and the workflow, and the agent needs to know when to
move, when to change QMAtoms and what the bond-order lines mean; the README's command reference
is pasted `--help` text.
**Depends on:** AG9.
**Files:** `README.md`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. README, `## Selecting groups of atoms`: a subsection on moving a group (D1–D4: the
   reference's centre, `--by` / `--until-clear` and the `passed` line, the refusals, `t` with
   `+`/`-` and `w` in the TUI, the cavity advice) and on QMAtoms (`derive --qm-atoms/--add-qm/--remove-qm`,
   D5, the charge warning and the two new `check` warnings D6, D7). The keys paragraph gains `t`.
2. README, `## Changing a geometry` (or the `connectivity` text): bond orders (D8–D10), what
   `weak` and `partial` mean, that ORCA prints Mayer orders only for some geometries (often the
   first cycle) and only for the QM region of a multilayer job.
3. README command reference: replace the `orcamon edit`, `orcamon derive` blocks with
   `COLUMNS=90 .venv/bin/python -m orcamon edit --help` and `... derive --help`.
4. `SKILL.md`, in prose with no fenced `orcamon` line: when the person asks to move "the
   selected substrate" out of or away from something, take the group from `orcamon view`'s
   `as select` line, ask which atoms to move away from when it is not clear, use the far rim's
   atoms for a guest in a cavity, prefer `--until-clear`, write a draft and show it; report
   `passed` atoms. When asked to put groups in the xtb layer or the QM region: `derive
   --remove-qm` / `--add-qm` with a draft, report the charge warning and the `qm_parity` /
   `qm_boundary_cut` findings, and ask about the `*` line's charge and multiplicity before
   running. Bond orders: a `partial` pair is often a forming or breaking bond; never treat the
   distance rule alone as proof that a bond exists in a transition state. Fold the AG2 and AG5
   sentences into this text.
5. Add `test_the_docs_name_group_moves` to `tests/test_orcamon.py` (and the run list).

**Acceptance:**
- The test passes, checking: README contains `--move-group`, `--until-clear`, `--remove-qm`,
  `qm_parity`, `partial`; `skill.body()` contains `--move-group`, `--remove-qm`, `partial` and
  `qm_boundary_cut`.
- The README's `orcamon edit` and `orcamon derive` blocks equal their `COLUMNS=90 … --help`
  output (check by eye in the diff).
- `test_the_skill_examples_run`, `test_the_skill_names_every_command`,
  `test_the_skill_is_general` pass; both suites `0 failure(s)`.

---

## Out of scope

1. Rotating a group, and directions other than "away from the reference's centre" (an axis,
   two atoms).
2. Rewriting QM2Atoms, ActiveAtoms or any other atom list; making a job multilayer.
3. Checking the path of a move for clashes beyond naming the atoms passed (D2).
4. Mayer orders of the xtb layer of a QM/XTB job (ORCA does not print them), CREST's `wbo`, and
   Löwdin bond orders.
5. Drawing partial bonds in the TUI.
6. Choosing the QM region's charge and multiplicity for the person.

## Progress template

```markdown
# Act on a group (AG1–AG10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_ACT_ON_GROUP.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| AG1 rigid group move | TODO | | | |
| AG2 edit --move-group | TODO | | | |
| AG3 TUI move preview | TODO | | | |
| AG4 rewrite QMAtoms | TODO | | | |
| AG5 derive QMAtoms flags | TODO | | | |
| AG6 QM boundary and parity checks | TODO | | | |
| AG7 parse Mayer bond orders | TODO | | | |
| AG8 map and classify bond orders | TODO | | | |
| AG9 bond orders in connectivity and select | TODO | | | |
| AG10 README and skill | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (432 pass) | 0 failure(s) (592 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
