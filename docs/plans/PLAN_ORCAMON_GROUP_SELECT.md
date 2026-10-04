# orcamon — group selection by walking the bond graph (GS1–GS10)

**Written:** 2026-10-04. **Verified against:** `master` at `422459f`
(both suites re-run there: 354 and 468 passes; UW3 changed only the README and its progress file since the
prototypes at `2c23b57`; `git status --porcelain` empty; `core/geometry.py`, `core/edit.py`, `core/steer.py`,
`core/orca_input.py`, `cli/__init__.py`, `cli/commands.py` (view, focus, measure, connectivity),
`tui/app.py` (geometry pane, click, escape, focus, view publishing, key panel),
`tui/geometry_text.py`, `tui/raster.py`, `SKILL.md` and the README read; both suites run; the
bond rule of GS1 and every selection algorithm of GS2–GS3 prototyped in a scratch clone and
both suites run against the GS1 prototype).
**Branch:** `master` (current branch; CLAUDE.md says commit straight to master).
**Progress file:** `docs/plans/PLAN_ORCAMON_GROUP_SELECT_PROGRESS.md` (template at the end).

A person or an agent often means a whole group of atoms: "move the selected substrate out of
the cavity", "put these groups in the xtb layer". Today the TUI holds only 1–4 picked atoms for
measuring, and an agent has to read the connectivity and reason its way to an atom list, which
costs many tokens and goes wrong easily. This plan adds a second, unordered **group** selection,
built by walking the bond graph: in the TUI (Ctrl+click, `{` `}`, `M`, `g`) and in a new
`orcamon select` command that the agent drives step by step, with the bonds a group cuts checked
for use as a QM/xtb boundary, ORCA-ready `{0:12 15}` ranges, named selections an agent can save,
and the group passed both ways between TUI and agent. The goal a deviation must still meet: what
the panes draw as bonded is exactly what every selection step walks, and every atom list the
tools print is ORCA's 0-based numbering of the geometry it was made on.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself
(rounds, review, progress updates, commit trailers) belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| monitor suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_monitor.py` | last line `0 failure(s)` (354 `pass` lines) | ~1 s |
| orcamon suite | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 .venv/bin/python tests/test_orcamon.py` | last line `0 failure(s)` (468 `pass` lines) | ~85 s |

Count passes with `... | grep -c '^  pass'`. `test_orcamon.py` takes about 85 s, near opencode's
120 s default: always run it with a 300 s timeout. Every task runs both suites; a task's
acceptance names the new `pass` count it adds where it is known. Neither suite starts ORCA or
reads real jobs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a value in § Facts is wrong in a way that changes a task's design (a function named there does
  not exist or has another signature, Textual does not report `ctrl` on a click);
- an existing test's expected value has to change, other than the two GS1 names explicitly;
- the `?` key panel exceeds 26 rows or 100 cells after GS8 even with the GS8 fallback row;
- a change would need `REPORT_SCHEMA`, `STEER_SCHEMA`, the state cache or an existing JSON key
  changed or removed (adding the keys this plan names is intended);
- a hand-derived expected value in a task disagrees with what the code produces and the code
  follows the task's algorithm exactly: report both numbers, do not edit the expectation.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- Never start, stop or signal a real ORCA job, and never read real jobs in tests (repo rule).
- Never import numpy, PIL, Textual or Rich at module level in `src/orcamon/core/` or
  `src/orcamon/cli/` (`test_the_core_needs_only_the_standard_library`).
- Never write into a job directory: named selections live under the state directory (D4).
- Never put a line starting `orcamon ` inside a fenced block in `src/orcamon/SKILL.md`
  (`test_the_skill_examples_run` executes them); name commands inline in prose.
- Never define the same top-level name in both test files; a fixture both need lives in
  `tests/test_monitor.py` and `tests/test_orcamon.py` imports it.
- Never loosen, delete or skip an existing assertion; never `git push`.
- Do not add project-specific paths, job names or chemistry to the package or the skill
  (`test_the_skill_is_general`).

## Scope

**In scope:** one covalent-radii bond rule for drawing, edits, connectivity, checks and
selection; a standard-library selection core (ranges, molecule, grow/shrink, side of a bond,
within R, rings, hydrogens, set operations, cut checks, formula, electron count); named
selections under the state directory; `orcamon select`; `orcamon focus --group`; group rows in
`orcamon view`; the TUI group (state, drawing, Ctrl+click, `{` `}` `M` `g`, escape, title, key
panel, view publishing, focus, `b`); README and skill text.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The **group** is a second selection, an unordered set of any size, separate from the 1–4 ordered **picks** (measurement, edits), which keep working exactly as today. | user, 2026-10-04 |
| D2 | One bond rule everywhere: atoms i, j are bonded when their distance is **< 1.2 × (r_i + r_j)** with r the Cordero 2008 covalent radii (§ Facts table). An element not in the table bonds nothing. `geometry.bonds()` becomes this rule, so the panes, `snapshot`, selection, and (through `bonded_pairs`) edits, `connectivity` and `check` share it. Edits keep one extra: two hydrogens under 1.0 Å also count (a clash an edit must see). Consequences accepted: hydrogen bonds are no longer drawn; C–S, C–Cl, C–Br, Si and metal–ligand bonds now are. | user (1.2 ×), planner (rest), 2026-10-04 |
| D3 | ORCA's Mayer and xtb's Wiberg bond orders are **not** read in this plan (Out of scope 1). | planner, 2026-10-04 |
| D4 | Named selections live in `$XDG_STATE_HOME/orcamon/selections/<key>.json` (`~/.local/state/orcamon/...` when unset), keyed by the job, never in a job directory. A saved selection records the atom count and an element fingerprint of its geometry and is refused, as stale, on any other. | user, 2026-10-04 |
| D5 | TUI keys: `}` grows the group by one bond, `{` shrinks it; Ctrl+[ is not used because terminals send it as Escape. `}` and `M` push the previous group on an undo stack and `{` pops it, so `{` exactly undoes them; with nothing to pop, `{` removes the group's boundary layer. Any other change to the group empties the stack. | user (keys), planner (stack), 2026-10-04 |
| D6 | A plain click picks as today; **Ctrl+click** adds or removes one atom in the group and leaves the picks alone. `g` moves the picks into the group (or out, when all are already in it) and clears the picks: the keyboard way to adjust a group where a terminal swallows Ctrl+click. `M` sets the group to the whole molecule(s). `}` and `M` start from the picks when the group is empty. | user (Ctrl+click), planner (`g`, `M`), 2026-10-04 |
| D7 | Escape backs out in this order: a live preview, an animation, the picks, then the group. | planner, 2026-10-04 |
| D8 | A **clean cut** is a bond between two carbons, not in a ring, at least 1.45 Å long. Every other cut bond carries reasons, in this order: `hydrogen` (either end H), `metal` (either end a metal), `not_cc` (neither of those, and not both carbon), `ring` (the bond is in a ring), `short` (C–C under 1.45 Å: double or aromatic). | planner, 2026-10-04 |
| D9 | The electron count of a group is that of the neutral atoms plus one hydrogen cap per cut bond, reported with its parity "at charge 0"; the charge is the person's to supply. | planner, 2026-10-04 |
| D10 | `orcamon select` applies its steps in **command-line order** to a set that starts empty; `--cut I J` (repeatable) removes bond I–J for every step; it exits 0 on success whatever the job's status (like `edit`). | planner, 2026-10-04 |
| D11 | Agent hand-off: the TUI publishes `group` and an `as_select` command (the group's atoms, or the picks when the group is empty) in its view file, which `orcamon view` prints; `orcamon select` prints an `as focus` command; `orcamon focus --group SPEC` shows a group in the TUI. | planner, 2026-10-04 |
| D12 | The view document gains the keys `group` (sorted list) and `as_select` (string or null) without a `STEER_SCHEMA` bump, as DE5 added `selection_note`/`draft`/`as_edit`: `orcamon view` prints only the keys a document has. This is a deliberate contract addition. | planner, 2026-10-04 |
| D13 | Drawing: pixel panes tint every pixel a group atom owns (its sphere and its bond halves) 55 % toward amber `(255, 196, 0)`, using the owner map, so the owner map and picking do not change; the text pane draws a group atom's glyph black on amber. Picks keep their cyan ring / reverse video and win over the group. | planner, 2026-10-04 |
| D14 | The group is cleared when the pane changes job and kept when it scrubs to another geometry of the same job; indices out of range for the geometry shown are not drawn. | planner, 2026-10-04 |
| D15 | Tasks run GS1 → GS10 in order, each one commit on `master` with its task ID in the message. The run starts only after the UI-tweaks run (UW3) has finished and `git status --porcelain` is empty. | user, 2026-10-04 |

## Facts (verified 2026-10-04)

**Environment.** Repo `/home/madsr2d2/dev/orcamon`; interpreter `.venv/bin/python` (3.12);
Textual 8.2.8. `Pilot.click(widget, offset=(x, y), shift=False, meta=False, control=False,
times=1, button=1)`; `textual.events.Click` has `ctrl`, `shift`, `meta`. Textual's key names:
`{` is `left_curly_bracket`, `}` is `right_curly_bracket`, `M` is `M`
(`pilot.press("right_curly_bracket")`). Tests are plain functions run from the explicit list
under `if __name__ == "__main__":` at the bottom of each test file; `check(label, ok, detail)`
records a pass or FAIL line.

**Bonds today.** `core/geometry.py`: `BOND_CUTOFF = 1.7` (line 30); `bonds(atoms)` (line 147)
returns `(i, j)` pairs, `i < j`, closer than 1.7 Å, H–H skipped, by grid binning. Users:
`tui/raster.py:543`, `tui/geometry_text.py:107`, `tui/app.py:679` (`_bonds_for`, cached by list
identity), `core/edit.py:62`. `core/edit.py`: `X_H_BOND_CUTOFF = 1.4`, `H_H_BOND_CUTOFF = 1.0`,
`bonded_pairs(atoms)` = `bonds()` minus X–H pairs ≥ 1.4 Å plus H–H pairs < 1.0 Å, sorted; used
by edits, `inputcheck.py:124` and `cmd_connectivity`. `cmd_connectivity` ends its text with the
line `bonds: under 1.7 Å between heavy atoms, 1.4 Å to a hydrogen, 1.0 Å between hydrogens`
(`cli/commands.py:941`). The same rule is quoted in `src/orcamon/SKILL.md:169-172` and
`README.md:386-388`.

**GS1 prototype result** (scratch clone at `2c23b57`, code identical to `422459f`, `bonds()` = D2 rule, `bonded_pairs()` =
`bonds()` ∪ H–H < 1.0 Å): `test_monitor.py` 1 failure, `two hydrogens closer than 1.0 Å are
bonded` in `test_the_edit_bond_rule` (got `[(0, 1), (4, 5)]`: the O–H pair at 1.39 Å is no
longer a bond, O–H limit 1.164 Å); `test_orcamon.py` 0 failures (its connectivity rule-line
assertion still passed only because the line was not changed). Timing, pure Python: 300 atoms
1.1 ms, 2000 atoms 8.3 ms (old rule 0.9 / 7.9 ms).

**Covalent radii** (Å; Cordero et al., Dalton Trans. 2008, 2832; identical to `ase.data.covalent_radii`
3.29; Mn, Fe, Co are the low-spin values):

```
H 0.31  He 0.28  Li 1.28  Be 0.96  B 0.84  C 0.76  N 0.71  O 0.66  F 0.57  Ne 0.58
Na 1.66 Mg 1.41  Al 1.21  Si 1.11  P 1.07  S 1.05  Cl 1.02 Ar 1.06  K 2.03  Ca 1.76
Sc 1.70 Ti 1.60  V 1.53   Cr 1.39  Mn 1.39 Fe 1.32 Co 1.26 Ni 1.24 Cu 1.32 Zn 1.22
Ga 1.22 Ge 1.20  As 1.19  Se 1.20  Br 1.20 Kr 1.16 Rb 2.20 Sr 1.95 Y 1.90  Zr 1.75
Nb 1.64 Mo 1.54  Tc 1.47  Ru 1.46  Rh 1.42 Pd 1.39 Ag 1.45 Cd 1.44 In 1.42 Sn 1.39
Sb 1.39 Te 1.38  I 1.39   Xe 1.40  Cs 2.44 Ba 2.15 La 2.07 Ce 2.04 Pr 2.03 Nd 2.01
Pm 1.99 Sm 1.98  Eu 1.98  Gd 1.96  Tb 1.94 Dy 1.92 Ho 1.92 Er 1.89 Tm 1.90 Yb 1.87
Lu 1.87 Hf 1.75  Ta 1.70  W 1.62   Re 1.51 Os 1.44 Ir 1.41 Pt 1.36 Au 1.36 Hg 1.32
Tl 1.45 Pb 1.46  Bi 1.48  Po 1.40  At 1.50 Rn 1.50
```

Derived limits (1.2 × sum): C–C 1.824, C–H 1.284, O–H 1.164, N–H 1.224, H–H 0.744,
C–S 2.172, C–O 1.704, O–O 1.584, Fe–N 2.436 Å.

**Non-metals** (D8; every other element of `ATOMIC_NUMBERS` is a metal):
`H He B C N O F Ne Si P S Cl Ar Ge As Se Br Kr Sb Te I Xe At Rn`.

**The fixture `SELECT_ATOMS`** (GS1 adds it to `tests/test_monitor.py`), 10 atoms, a
cyclopropyl-methanethiol and a water 3.5 Å away:

```
0 C  0.0   0.0   0.0      5 H -1.5  -3.16  0.0
1 C  1.5   0.0   0.0      6 H -2.5   0.5   0.0
2 C  0.75  1.3   0.0      7 O  5.0   0.0   0.0
3 C -1.5   0.0   0.0      8 H  5.96  0.0   0.0
4 S -1.5  -1.82  0.0      9 H  4.76  0.93  0.0
```

Prototype values on it (each also derivable by hand from the radii): `bonds` =
`[(0,1),(0,2),(0,3),(1,2),(3,4),(3,6),(4,5),(7,8),(7,9)]`; molecule of {5} = {0..6}, of {8} =
{7,8,9}; grow {4} once = {3,4,5}, twice = {0,3,4,5,6}; shrink {0,3,4,5,6} = {3,4,5,6};
side(0→3) = {3,4,5,6}, side(3→0) = {0,1,2}; side 0–1 refused `the bond 0-1 is in a ring`;
side 0–4 refused `atoms 0 and 4 are not bonded: 2.36 Å apart`; smallest ring of 0 = {0,1,2};
ring system of 1 = {0,1,2}; ring of 3 refused `atom 3 is in no ring`; hydrogens of {3,4} =
{3,4,5,6}; within 3.6 Å of {7} = {1,7,8,9}; whole molecules within 3.6 Å of {7} = {0..9};
ring bonds = {(0,1),(0,2),(1,2)}; cuts of {0,1,2} = `[(0, 3, 1.5, ())]`; cuts of {0,1,2,3} =
`[(3, 4, 1.82, ('not_cc',)), (3, 6, 1.118, ('hydrogen',))]`; cuts of {0,3} =
`[(0,1,1.5,('ring',)), (0,2,1.501,('ring',)), (3,4,1.82,('not_cc',)), (3,6,1.118,('hydrogen',))]`;
clean_cuts of {0,1,2,3} = {0..6}, of {0,1,2} = {0,1,2}; formula of {0..6} `C4H2S`, of {7,8,9}
`H2O`, of {0,1,2,3} `C4`; ranges of [0,1,2,3,5,7,8,9] `0:3 5 7:9`, of [4,5] `4:5`, of [] ``.
Second fixture (two fused squares and a tail): `B = [C(0,0,0), C(1.5,0,0), C(1.5,1.5,0),
C(0,1.5,0), C(3,0,0), C(3,1.5,0), C(-1.5,0,0)]` → bonds `[(0,1),(0,3),(0,6),(1,2),(1,4),(2,3),
(2,5),(4,5)]`, smallest ring of 0 = {0,1,2,3}, ring system of 0 = {0..5}, ring bonds = all
bonds but (0,6). `[C(0,0,0), C(1.34,0,0)]` cut of {0}: `(0, 1, 1.34, ('short',))`.
`[Fe(0,0,0), N(2.0,0,0)]`: bonded; cut of {1}: `(1, 0, 2.0, ('metal',))`.

**Range syntax.** `core/orca_input.py`: `_atom_token(token)` reads an integer or an inclusive
range `a:b` (backwards when `a > b`), `None` otherwise; `_atoms_of(tokens)` expands a token
list or returns `None`. `qm_atoms(text)` returns the set of the input's first `QMAtoms {…}` or
`None`. `core/geometry.py`: `_check_in_range(indices, n)` raises
`ValueError("atom 12 is out of range: the geometry has 10 atoms (0-9)")`, and for `n == 0`
`ValueError("there is no geometry to pick atoms from")`. `ATOMIC_NUMBERS` maps H…Rn (86).

**Steering.** `core/steer.py`: `state_dir()` (`$XDG_STATE_HOME/orcamon` or
`~/.local/state/orcamon`), `write_json(path, doc)` (atomic, makes parents), `read_json(path)`
(None for missing/malformed/non-dict). `cli/commands.py`: `cmd_view(args)` prints rows
`f"{'label':<11}{value}"` in the order TUI line, job, file, geometry, atoms, mode, selection,
elements, note, draft, as edit, as measure, as XYZ, each printed only when the document has it;
`_queue_focus(view, file, atoms=(), point=None, step=None, cycle=None, mode=None)` writes the
focus request; `cmd_focus(args, job)` validates and queues it. `_requested_point(args, job)`
reads `args.point`, `args.step`, `args.cycle` and returns the geometry (a job with only an input
`* xyz` returns its input geometry, described as `input geometry`). `_point_doc(point)`,
`describe_point(point)`, `_emit_json(doc)` (adds `"schema": 1`), `Out(max_lines)`,
`UsageError` (exit 2), `EXIT_OK`, decorator `_with_job`. `Job.file` is the `.inp` for ORCA and the
log (or directory) for xtb/CREST; `Job.inp_path`; `job.state.path` (directory),
`job.state.stem`, `job.state.program` (`"orca"`, `"xtb"`, `"crest"`), `job.label`.

**TUI.** `tui/app.py`: `GEOMETRY_BINDINGS` (list of `(key, action, description)`, line 416);
`RotatableGeometryImage` (line 564) holds `self.selection` (picks), `self.draft`, `self._job`,
`self._point`, `self._input` (a `Coalescer`; `.request()` redraws), `view()` builds the `View`,
`_bonds_for(atoms)` returns the cached `bonds(atoms)`, `_atoms_for(job, point)` the atoms drawn,
`set_selection(atoms)` sets the picks and calls `self._input.request()` and
`self.app.update_detail()`; `action_back_out` (escape); `_shown_map(atoms, view, owner)` stores
`(atoms, replace(view, selected=()), owner[0])`; `on_click(event)` finds the atom under the
click (pixel owner map when `pick_map[1] == replace(self.view(), selected=())`, else
`pick_atom`) and ends `self.set_selection(toggle_selection(self.selection, atom))`. Three
subclasses each have `show_job(job, point)` with `self.selection = ()` under
`if job is not self._job:` — `KittyGeometryImage` (line 1309), `TextGeometry` (line 1497),
`HerdrGeometryImage` (line 1548). `MonitorApp` (line 1931): `_publish_view(job, point)` builds
the view document (defaults dict at the top, filled under `if job is not None:`);
`_check_focus()` applies a focus request (`doc["_back"] = (self.selected_label,
geometry.selection, geometry.mode_index)`, then atoms, then mode); `action_agent_back()` unpacks
`label, selection, mode = self._back`; `_title_geometry(geometry, job, point)` builds the pane
title (`picked = describe_measurement(...)`, then the draft). `KEY_PANEL["geometry"]` is a tuple of
`(keys, (actions...), text)`; `test_the_key_panel_is_compact_and_complete` holds the panel's
actions equal to the bound ones and the panel within 100 × 26 cells. `geometry_shown(job, point)`
returns `(atoms, shown)`.

**Renderers.** `core/geometry.py` `View` dataclass (line 82) ends with `selected: tuple = ()`.
`tui/geometry_text.py` `render(atoms, width, height, view=None, qm_atom_indices=None,
bond_list=None) -> rich.text.Text`; glyphs go into `glyphs[k] = (ch, style)` and
`cell_depth[k]`; the picked-atom loop (`for i in view.selected:`, line 148) runs last with
`SELECTED_STYLE` and `cell_depth = math.inf` (fog never dims it); the wireframe/labels glyph rule
is `chars = ATOM_DOT if representation == "wireframe" or not view.show_labels else el[:2]`.
`tui/raster.py` `render(atoms, view=None, *, qm_atom_indices=None, size_px=(900, 750),
bond_list=None, owner_out=None) -> PIL.Image`; after `frame, env_wins = _composite(env, qm)` and
the `if view.see_through:` block, `owner_out.append(frame.owner.copy())`; `frame.owner` is
`(h, w)` int: -1 nothing, `0..n-1` an atom's sphere, `n..2n-1` a bond half of atom `value - n`;
`frame.color` is `(h, w, 3)` float. `raster.project(atoms, view, size_px)` returns
`(sx, sy, depth, scale)`.

**Test helpers.** `tests/test_orcamon.py`: `_orcamon(argv) -> (code, stdout, stderr)`
in-process, `_json(argv) -> (code, doc, err)`, `_water_job(root, name)` (a 3-atom water opt job:
atom 0 O, 1 and 2 H; bonds (0,1), (0,2)), `test_the_tui_picks_atoms_by_click` (how to wait for
the pane and click an atom's cell: `pilot.click("#geometry", offset=(col + 1, row + 1))`), the
module sets `XDG_STATE_HOME` to a temporary directory at import. `tests/test_monitor.py` does not
set `XDG_STATE_HOME`.

## Conventions

- Match the surrounding code: module docstrings that state the rules with decision tags, dense
  explanatory comments only where a reader would ask why, `from __future__ import annotations`.
- New core modules are standard library only. Errors a person causes are `ValueError`
  subclasses with a message that names the atoms and numbers; the CLI turns them into
  `UsageError(str(exc))`.
- Atom numbers are ORCA's 0-based numbers everywhere. Sets of atoms are `frozenset[int]` in the
  core; every printed or stored list is sorted ascending.
- New tests go in the file the task names, are added to that file's run list at the bottom
  (after the last existing call), and use only synthetic geometries. A test that sets
  `XDG_STATE_HOME` restores the old value in `finally`.
- Text output rows follow `orcamon view`'s style: `f"{'label':<11}{value}"`.
- Distances print with two decimals and ` Å`; JSON distances are rounded to 3 decimals.

---

# Phase 1 — One bond rule

### GS1 — Bond by covalent radii

**Why:** `bonds()` uses one 1.7 Å cutoff for every heavy-atom pair, so a C–S (1.82 Å), C–Cl
(1.77 Å), C–Br or metal–ligand bond is not a bond and a walk along the graph stops in the middle
of a molecule; the renderer also draws hydrogen bonds (X···H < 1.7 Å) as bonds, while edits use a
different rule (`bonded_pairs`). Prototype: § Facts "GS1 prototype result".
**Depends on:** none.
**Files:** `src/orcamon/core/geometry.py`, `src/orcamon/core/edit.py`,
`src/orcamon/tui/geometry_text.py` (docstring only), `src/orcamon/cli/commands.py`,
`src/orcamon/SKILL.md`, `README.md`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. In `core/geometry.py` replace `BOND_CUTOFF = 1.7` with `COVALENT_RADII: dict[str, float]`
   holding exactly the 86 values of § Facts "Covalent radii" (comment: Cordero et al., Dalton
   Trans. 2008, 2832; low-spin Mn, Fe, Co) and `BOND_TOLERANCE = 1.2`.
2. Rewrite `bonds(atoms)` (same name and signature, still returns a sorted list of `(i, j)`,
   `i < j`): atoms whose element is not in `COVALENT_RADII` take part in no bond; the grid cell
   is `2 * BOND_TOLERANCE * max(radius of the elements present)` (return `[]` when no atom has
   a radius); bin with `math.floor(coordinate / cell)`, look in the 27 neighbouring cells, and
   keep a pair when `distance² < (BOND_TOLERANCE * (r_i + r_j))²`. H–H pairs are no longer
   skipped (they bond under 0.744 Å by the rule). Rewrite its docstring: the one rule (D2) that
   the panes, `snapshot`, selection, edits, `connectivity` and `check` share.
3. In `core/edit.py`: delete `X_H_BOND_CUTOFF` and its comment; `bonded_pairs(atoms)` returns
   `bonds(atoms)` plus every H–H pair closer than `H_H_BOND_CUTOFF` (1.0 Å) that `bonds()` did
   not already give, as `(min, max)`, sorted and without duplicates (keep the existing
   1 Å-grid search for the H–H part). Rewrite the D3 paragraph of the module docstring and the
   `bonded_pairs` docstring to say: edits use the drawing rule plus close H–H pairs, because two
   hydrogens an edit pushes under 1.0 Å are a clash it must see; a hydrogen bond is not a bond
   under the covalent rule (O–H limit 1.164 Å).
4. In `tui/geometry_text.py`'s module docstring replace "BOND_CUTOFF-sized cells" with "cells
   sized by the longest bond the geometry's elements can make".
5. `cmd_connectivity`'s last text line becomes exactly
   `bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), 1.0 Å between hydrogens`.
6. In `SKILL.md` (the "Changing a geometry" paragraph) and `README.md` (the same sentence in
   "Changing a geometry"), replace the sentence starting "A bond here is under 1.7 Å" with:
   "A bond here is shorter than 1.2 × the sum of the two atoms' covalent radii (C–C 1.82 Å, C–H
   1.28 Å, O–H 1.16 Å, C–S 2.17 Å), and two hydrogens closer than 1.0 Å count too, so a hydrogen
   bond or a long transition-state bond is not one."
7. Tests. In `tests/test_monitor.py`: add the module-level constant `SELECT_ATOMS` (§ Facts, as a
   list of `(element, x, y, z)` tuples with float coordinates) next to the other fixtures. In
   `test_the_edit_bond_rule` change the first check's label to
   `"an atom and a hydrogen bond under 1.2 × their covalent radii, so a hydrogen bond is not one"`
   (expected value unchanged) and the second check to label
   `"two hydrogens closer than 1.0 Å are bonded, and an O-H at 1.39 Å is not"` with expected
   `[(0, 1), (4, 5)]`. Add `test_the_covalent_bond_rule` (and to the run list) with the checks of
   the acceptance list. In `tests/test_orcamon.py` change the connectivity assertion's expected
   last line to the step 5 text.

**Acceptance:**
- `test_the_covalent_bond_rule` checks, and they pass:
  `bonds(SELECT_ATOMS) == [(0,1),(0,2),(0,3),(1,2),(3,4),(3,6),(4,5),(7,8),(7,9)]`;
  `bonds([("O",0,0,0),("H",1.6,0,0)]) == []` (a hydrogen bond);
  `bonds([("Fe",0,0,0),("N",2.0,0,0)]) == [(0, 1)]`;
  `bonds([("Xx",0,0,0),("C",1.0,0,0)]) == []`;
  `bonds([("H",0,0,0),("H",0.74,0,0)]) == [(0, 1)]` and
  `bonds([("H",0,0,0),("H",0.75,0,0)]) == []`;
  `set(COVALENT_RADII) == set(ATOMIC_NUMBERS)` and `COVALENT_RADII["C"] == 0.76`,
  `["H"] == 0.31`, `["Fe"] == 1.32`, `["Cs"] == 2.44`.
- `grep -rn "X_H_BOND_CUTOFF\|[^_]BOND_CUTOFF" src` finds nothing (only `H_H_BOND_CUTOFF` remains).
- `grep -n "1.7 Å between heavy" -r src README.md` finds nothing.
- Both suites: `0 failure(s)`; monitor ≥ 354 + the new checks, orcamon 468.

---

# Phase 2 — The selection core

### GS2 — Ranges and graph walks

**Why:** every selection feature (TUI keys, `orcamon select`, focus, view) needs one
standard-library implementation of "which atoms": ORCA-style ranges and the walks over the bond
graph. None exists; `edit._component` is private and tied to one cut bond.
**Depends on:** GS1.
**Files:** `src/orcamon/core/selection.py` (new), `tests/test_monitor.py`.

**Do:**
1. Create `core/selection.py` with a module docstring stating the rules (group = unordered set of
   ORCA 0-based numbers; graph = `geometry.bonds()`, D2; ranges are ORCA's `a:b`, inclusive).
   Import only the standard library, `from .geometry import _check_in_range` and
   `from .orca_input import _atoms_of`. Define `class SelectionError(ValueError)`.
2. `parse_ranges(text: str, n: int) -> frozenset[int]`: strip one pair of surrounding braces if
   present, split on whitespace and commas, expand with `_atoms_of`; a token that is neither an
   integer nor a range raises `SelectionError(f"not an atom number or range: {token!r}")`
   (find the token with `_atom_token` one by one); no tokens raises
   `SelectionError("no atoms given")`; then `_check_in_range(atoms, n)` (its `ValueError`
   propagates).
3. `format_ranges(atoms, sep: str = " ") -> str`: sorted unique; every run of two or more
   consecutive numbers is `a:b`, a lone number is itself; joined by `sep`; `""` for none.
   `orca_ranges(atoms) -> str` is `"{" + format_ranges(atoms) + "}"`; `cli_ranges(atoms)` is
   `format_ranges(atoms, ",")`.
4. `adjacency(n: int, pairs, cut=()) -> list[list[int]]`: neighbour lists, each sorted
   ascending, leaving out every pair of `cut` (given in either order).
5. Walks, each returning a new `frozenset[int]` and never mutating its input:
   `molecule(adj, sel)` — every atom reachable from `sel` (iterative stack);
   `grow(adj, sel, steps=1)` — `steps` times add every neighbour of the set;
   `shrink(adj, sel, steps=1)` — `steps` times keep only atoms whose neighbours are all in the
   set; `side(atoms, adj, i, j)` — the atoms reachable from `j` with the bond i–j removed:
   when `j not in adj[i]` raise
   `SelectionError(f"atoms {i} and {j} are not bonded: {d:.2f} Å apart")`, when `i` is reached
   raise `SelectionError(f"the bond {i}-{j} is in a ring")`;
   `within(atoms, sel, radius)` — `sel` plus every atom at distance ≤ `radius` from a selected
   atom; `within_molecules(atoms, adj, sel, radius)` — `molecule(adj, within(atoms, sel, radius))`;
   `hydrogens(atoms, adj, sel)` — `sel` plus every H bonded to a selected atom;
   `invert(n, sel)` — every atom `0..n-1` not in `sel`.
6. In `tests/test_monitor.py` add `test_atom_ranges_read_and_write` and
   `test_selection_walks_the_bond_graph` (both to the run list), with the checks below; build
   `adj = adjacency(10, bonds(SELECT_ATOMS))`.

**Acceptance:**
- `test_atom_ranges_read_and_write` passes with: `format_ranges([0,1,2,3,5,7,8,9]) == "0:3 5 7:9"`;
  `format_ranges([4,5]) == "4:5"`; `format_ranges([]) == ""`;
  `orca_ranges({9, 0, 1}) == "{0:1 9}"`; `cli_ranges([0,1,2,5]) == "0:2,5"`;
  `parse_ranges("{0:3 5}", 10) == parse_ranges("0:3,5", 10) == frozenset({0,1,2,3,5})`;
  `parse_ranges("3:1", 10) == frozenset({1,2,3})`; `parse_ranges("0:12", 10)` raises with
  message `atom 10 is out of range: the geometry has 10 atoms (0-9)`; `parse_ranges("1 x", 10)`
  raises `not an atom number or range: 'x'`; `parse_ranges(" ", 10)` raises `no atoms given`.
- `test_selection_walks_the_bond_graph` passes with the § Facts prototype values: molecule {5} →
  {0..6}, {8} → {7,8,9}; grow {4} → {3,4,5}, `steps=2` → {0,3,4,5,6}; shrink {0,3,4,5,6} →
  {3,4,5,6}; `side(SELECT_ATOMS, adj, 0, 3)` → {3,4,5,6}, `(3, 0)` → {0,1,2}; `(0, 1)` raises
  `the bond 0-1 is in a ring`; `(0, 4)` raises `atoms 0 and 4 are not bonded: 2.36 Å apart`;
  hydrogens {3,4} → {3,4,5,6}; within {7} 3.6 → {1,7,8,9}; within_molecules {7} 3.6 →
  {0..9}; invert(10, {7,8,9}) → {0..6}; and with `adjacency(10, bonds(SELECT_ATOMS), cut=[(3, 0)])`
  molecule {5} → {3,4,5,6} (a cut given as (3, 0) removes the pair (0, 3)).
- `test_the_core_needs_only_the_standard_library` (in `test_orcamon.py`; it imports every
  `orcamon.core` module with numpy, PIL, Textual and Rich refused) passes.
- Both suites `0 failure(s)`; orcamon still 468.

### GS3 — Rings, cut bonds and what a group holds

**Why:** a group meant for a QM or xtb layer is only safe when the bonds it cuts are cut where
link atoms work; the person and the agent need those bonds named, the ring structure to select
or avoid, the formula and the electron parity (D8, D9).
**Depends on:** GS2.
**Files:** `src/orcamon/core/selection.py`, `tests/test_monitor.py`.

**Do:**
1. Add `NON_METALS = frozenset({...})` (the 24 symbols of § Facts), `CLEAN_CC_MIN = 1.45`, and
   `REASON_TEXT = {"hydrogen": "hydrogen", "metal": "metal", "not_cc": "not C-C",
   "ring": "ring", "short": "short C-C"}`. `is_metal(element)` is
   `element in ATOMIC_NUMBERS and element not in NON_METALS` (import `ATOMIC_NUMBERS` from
   `.geometry`).
2. `ring_bonds(adj) -> set[tuple[int, int]]`: every bond `(min, max)` that is not a bridge.
   Use exactly this iterative Tarjan bridge search (no recursion; a 2000-atom geometry must not
   hit the recursion limit):
   ```python
   n = len(adj)
   order, low = [-1] * n, [0] * n
   bridges, counter = set(), 0
   for root in range(n):
       if order[root] != -1:
           continue
       order[root] = low[root] = counter
       counter += 1
       stack = [(root, -1, iter(adj[root]))]
       while stack:
           v, parent, neighbours = stack[-1]
           advanced = False
           for w in neighbours:
               if w == parent:
                   continue
               if order[w] == -1:
                   order[w] = low[w] = counter
                   counter += 1
                   stack.append((w, v, iter(adj[w])))
                   advanced = True
                   break
               low[v] = min(low[v], order[w])
           if not advanced:
               stack.pop()
               if parent != -1:
                   low[parent] = min(low[parent], low[v])
                   if low[v] > order[parent]:
                       bridges.add((min(parent, v), max(parent, v)))
   every = {(min(a, b), max(a, b)) for a in range(n) for b in adj[a]}
   return every - bridges
   ```
3. `smallest_ring(adj, atom) -> frozenset[int]`: for each neighbour `b` of `atom` in ascending
   order, breadth-first search from `b` to `atom` without using the bond `b`–`atom`
   (neighbours visited in ascending order, parents recorded); the path from `b` back to `atom`
   plus `atom` is a ring; keep the first strictly smallest. None found raises
   `SelectionError(f"atom {atom} is in no ring")`.
   `ring_system(adj, atom, ring=None) -> frozenset[int]`: `ring = ring or ring_bonds(adj)`;
   when no ring bond touches `atom` raise the same message; else every atom reachable from
   `atom` through ring bonds only.
4. `@dataclass(frozen=True) class Cut: inside: int; outside: int; distance: float;
   reasons: tuple[str, ...]` with property `clean` (`not self.reasons`).
   `cuts(atoms, adj, sel, ring=None) -> list[Cut]`: for each selected atom `i` ascending, each
   neighbour `o` ascending not in `sel`, a `Cut` with the unrounded distance and the D8 reasons
   in D8's order (`hydrogen`, `metal`, `not_cc`, `ring`, `short`).
5. `clean_cuts(atoms, adj, sel) -> frozenset[int]`: `ring = ring_bonds(adj)` once; repeat: the
   unclean cuts of the current set; none → return it; else add each one's `outside` atom, and
   for a cut whose reasons include `ring` also `ring_system(adj, outside, ring)`.
6. `formula(atoms, sel) -> str`: Hill order — when carbon is present C, then H, then the other
   elements alphabetically; without carbon every element alphabetically (H included); a count
   of 1 is not written; `""` for none. `electrons(atoms, sel, caps: int) -> int | None`: the sum
   of `ATOMIC_NUMBERS` over the selected atoms plus `caps`, or `None` when an element is
   unknown. `pieces(adj, sel) -> int`: connected components of the subgraph the selected atoms
   make (0 for none).
7. Add `test_selection_rings_and_cuts` to `tests/test_monitor.py` (and the run list).

**Acceptance:**
- `test_selection_rings_and_cuts` passes with the § Facts values; cuts compared as
  `[(c.inside, c.outside, round(c.distance, 3), c.reasons) for c in cuts(...)]`:
  ring_bonds on `SELECT_ATOMS` = {(0,1),(0,2),(1,2)}; smallest_ring 0 = {0,1,2}; ring_system 1 =
  {0,1,2}; smallest_ring 3 and ring_system 3 raise `atom 3 is in no ring`; cuts {0,1,2} =
  `[(0, 3, 1.5, ())]` and that cut is `clean`; cuts {0,1,2,3} =
  `[(3, 4, 1.82, ('not_cc',)), (3, 6, 1.118, ('hydrogen',))]`; cuts {0,3} =
  `[(0, 1, 1.5, ('ring',)), (0, 2, 1.501, ('ring',)), (3, 4, 1.82, ('not_cc',)), (3, 6, 1.118, ('hydrogen',))]`;
  clean_cuts {0,1,2,3} = {0..6}; clean_cuts {0,1,2} = {0,1,2}; the second fixture `B`:
  smallest_ring 0 = {0,1,2,3}, ring_system 0 = {0,1,2,3,4,5}, ring_bonds = the 7 bonds other than
  (0,6); `[C(0,0,0), C(1.34,0,0)]` cuts {0} = `[(0, 1, 1.34, ('short',))]`;
  `[Fe(0,0,0), N(2.0,0,0)]` cuts {1} = `[(1, 0, 2.0, ('metal',))]`; formula {0..6} = `C4H2S`,
  {7,8,9} = `H2O`, {0,1,2,3} = `C4`, {} = ``; electrons {0,1,2} with 1 cap = 19,
  {0,1,2,3} with 2 caps = 26, {7,8,9} with 0 = 10, `[("Xx",0,0,0)]` {0} = None;
  pieces {0,1,2,7} = 2, {} = 0.
- A 2000-atom chain `[("C", 1.5 * k, 0.0, 0.0) for k in range(2000)]` gives `ring_bonds == set()`
  without `RecursionError` (a check in the same test).
- Both suites `0 failure(s)`.

### GS4 — Named selections

**Why:** "the substrate" or "qm" should mean the same atoms to the person and the agent across
commands and sessions (D4); no store exists.
**Depends on:** GS2.
**Files:** `src/orcamon/core/named.py` (new), `tests/test_monitor.py`.

**Do:**
1. Create `core/named.py` (standard library; imports `steer` for `state_dir`, `write_json`,
   `read_json`) with a docstring stating D4. `NAMED_SCHEMA = 1`;
   `NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")`.
2. `job_key(job_dir: Path, stem: str) -> str`: `str(Path(job_dir).resolve() / stem)`.
   `store_path(key: str) -> Path`:
   `steer.state_dir() / "selections" / (hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")`.
   `fingerprint(atoms) -> str`:
   `hashlib.sha1(" ".join(a[0] for a in atoms).encode()).hexdigest()[:16]`.
3. `@dataclass(frozen=True) class Named: name: str; atoms: tuple[int, ...]; n_atoms: int;
   fingerprint: str; saved_unix_s: float`.
   `load_all(key) -> dict[str, Named]`: `{}` when the file is missing or malformed, or its
   `schema` is not `NAMED_SCHEMA`; entries that are not well-formed are skipped.
4. `save(key, name, sel, geometry_atoms) -> bool`: `NAME_RE.fullmatch(name)` or raise
   `ValueError(f"not a selection name: {name!r} (letters, digits, _ . -, at most 40)")`; an
   empty `sel` raises `ValueError("nothing selected: nothing to save")`; writes the whole
   document `{"schema": 1, "key": key, "selections": {name: {"atoms": [...sorted],
   "n_atoms": len(geometry_atoms), "fingerprint": fingerprint(geometry_atoms),
   "saved_unix_s": time.time()}, ...}}` with `steer.write_json`; returns True when it replaced an
   existing name. `delete(key, name) -> bool` (False when absent; the file is rewritten without
   it).
5. `stale(named, geometry_atoms) -> str | None`: when `named.n_atoms != len(geometry_atoms)`:
   `f"saved for a geometry of {named.n_atoms} atoms; this one has {len(geometry_atoms)}"`; when
   the fingerprint differs: `"saved for a geometry with other elements"`; else None.
6. Add `test_named_selections_are_kept_per_job` to `tests/test_monitor.py` (and the run list):
   set `XDG_STATE_HOME` to a `tempfile.TemporaryDirectory()` and restore it in `finally`.

**Acceptance:**
- The test passes, checking: `save(key, "guest", {7,8,9}, SELECT_ATOMS)` returns False and a
  second save of the same name returns True; `load_all(key)["guest"].atoms == (7, 8, 9)`;
  `store_path(key)` is under `<tmp>/orcamon/selections/` and nothing is written elsewhere
  (the job directory used in `job_key` stays empty); another `key` sees `{}`;
  `stale(named, SELECT_ATOMS) is None`, `stale(named, SELECT_ATOMS[:9])` ==
  `"saved for a geometry of 10 atoms; this one has 9"`, and with atom 4 changed to `("O", ...)`
  == `"saved for a geometry with other elements"`; `save(key, "bad name", ...)` and
  `save(key, "x", frozenset(), ...)` raise `ValueError`; `delete(key, "guest")` returns True and
  then False; a store file holding `not json` gives `load_all == {}`.
- Both suites `0 failure(s)`.

---

# Phase 3 — The command line

### GS5 — `orcamon select`

**Why:** the agent needs one bounded command that turns "the atom the person picked" into the
group they mean, checks it as a layer boundary and prints ORCA-ready ranges, instead of reading
the connectivity itself (D10).
**Depends on:** GS3, GS4.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`,
`src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. In `cli/__init__.py`, after the `measure` parser, add
   `add("select", "a group of atoms found by walking the bonds: a molecule, one side of a bond, a ring, or everything near",
   "orcamon select opt/ts --atoms 42 --molecule", commands.cmd_select)` with `_job(p)`, and a
   module-level `class _Step(argparse.Action)` whose `__call__` does
   `steps = list(getattr(namespace, "steps", None) or []); steps.append((self.dest, values));
   setattr(namespace, "steps", steps)`; `p.set_defaults(steps=[])`. Steps (each
   `action=_Step`, `dest` = the name given):
   `--atoms SPEC` (dest `atoms`) "add these atoms: ORCA's 0-based numbers and inclusive ranges,
   e.g. 0:12,15"; `--name NAME` (`name`) "add a saved selection"; `--input` (`input`, nargs=0)
   "add the input's QMAtoms"; `--subtract SPEC` (`subtract`) "remove these atoms";
   `--molecule` (`molecule`, nargs=0) "add every atom bonded to a selected one, through any
   path"; `--grow N` (`grow`, type=int) "add the atoms within N bonds"; `--shrink N` (`shrink`,
   type=int) "remove the outer layer N times"; `--side I J` (`side`, nargs=2, type=int) "add J's
   side of the bond I-J"; `--ring ATOM` (`ring`, type=int) "add the smallest ring through ATOM";
   `--ring-system ATOM` (`ring_system`, type=int) "add ATOM's fused ring system";
   `--within R` (`within`, type=float) "add every atom within R Å of a selected one";
   `--within-molecules R` (`within_molecules`, type=float) "add every molecule with an atom
   within R Å of a selected one"; `--hydrogens` (`hydrogens`, nargs=0) "add the hydrogens bonded
   to selected atoms"; `--clean-cuts` (`clean_cuts`, nargs=0) "grow until every cut bond is a
   single C-C bond outside a ring"; `--invert` (`invert`, nargs=0) "select every other atom".
   Non-step options: `--cut I J` (`action="append"`, nargs=2, type=int, dest `cuts`,
   `default=[]`) "never cross the bond I-J (repeatable)"; `--point`/`--step`/`--cycle` exactly
   as `measure` has them; `--save NAME` "save the result under NAME for this job";
   `--list` (store_true) "list this job's saved selections"; `--delete NAME`; `_output(p)`.
2. In `cli/commands.py` add `@_with_job def cmd_select(args, job)`. `--list` or `--delete` with
   any step → `UsageError("--list and --delete take no selection steps")`; no steps →
   `UsageError("say what to select: --atoms, --name or --input, then the steps that change it")`.
   Key: `named.job_key(job.state.path, job.state.stem)`.
3. Otherwise: `point = _requested_point(args, job)`, `atoms = point.atoms`, `n = len(atoms)`,
   `pairs = bonds(atoms)`; each `--cut I J`: both in range (`_check_in_range`) and
   `(min, max)` in `pairs`, else
   `UsageError(f"--cut {i} {j}: atoms {i} and {j} are not bonded: {d:.2f} Å apart")`;
   `adj = selection.adjacency(n, pairs, args.cuts)`. Apply `args.steps` in order to
   `sel = frozenset()`: `atoms` → `sel | parse_ranges(value, n)`; `name` → the saved atoms
   (absent → `UsageError(f"no selection named {value} for {job.label}")`; stale →
   `UsageError(f"the selection {value} was {reason}")` where reason is `stale()`'s text);
   `input` → `job.state.program != "orca"` →
   `UsageError(f"--input reads an ORCA input's QMAtoms; {job.label} is a {PROGRAM_NAMES[job.state.program]} job")`,
   else `qm_atoms(job.inp_path.read_text(errors="replace"))`, `None` →
   `UsageError("the input has no QMAtoms")`, then `_check_in_range`; `subtract` →
   `sel - parse_ranges`; `molecule`, `grow`, `shrink`, `side` (`sel | side(...)`), `ring`,
   `ring_system` (both `sel | ...`), `within`, `within_molecules`, `hydrogens`, `clean_cuts`,
   `invert` → the functions of the same names in `core/selection.py`. `grow`/`shrink` need N ≥ 1 and `within*` R > 0, else
   `UsageError`; atom arguments are range-checked. Any `ValueError` from the core →
   `UsageError(str(exc))`.
4. Report: `ring = ring_bonds(adj)`, `found = cuts(atoms, adj, sel, ring)`,
   `caps = len(found)`, `e = electrons(atoms, sel, caps)`. `--save NAME` →
   `replaced = named.save(key, NAME, sel, atoms)` (`ValueError` → `UsageError`). JSON:
   `{"job": job.label, "point": _point_doc(point), "atoms": sorted(sel), "count": len(sel),
   "formula": formula(...), "orca": orca_ranges(sel), "pieces": pieces(adj, sel),
   "cuts": [{"inside", "outside", "inside_element", "outside_element", "distance" (round 3),
   "clean", "reasons"} ...], "electrons": e, "caps": caps, "saved": NAME or None,
   "replaced": bool}`. Text, through `Out(args.max_lines)`:
   - `f"{count} atom{'s' if count != 1 else ''}{' ' + formula if formula else ''} · {job.label}"`
     plus `f" · {where}"` when `describe_point(point)` is not empty;
   - `f"{'atoms':<11}{orca_ranges(sel)}"`;
   - when `pieces > 1`: `f"{'pieces':<11}{pieces}, not bonded to each other"`;
   - `f"{'cuts':<11}none"`, or `f"{'cuts':<11}{len(found)} bond{'s' if len(found) != 1 else ''}, {k} clean"`
     followed, for each unclean cut, by
     `f"{'':<11}{c.inside} {el_in}-{c.outside} {el_out} {c.distance:.2f} Å: {', '.join(REASON_TEXT[r] for r in c.reasons)}"`;
   - `f"{'electrons':<11}{e} with {caps} H cap{'s' if caps != 1 else ''}: {'even' if e % 2 == 0 else 'odd'} at charge 0"`
     (`f"{'electrons':<11}unknown: an element is not in the periodic table"` when `e` is None);
   - when saved: `f"{'saved':<11}{NAME}{' (replaced)' if replaced else ''}"`;
   - when `sel` is not empty: `f"{'as focus':<11}"` + `shlex.join(["orcamon", "focus",
     str(job.file), "--group", cli_ranges(sel), *geometry_flags])`, where `geometry_flags` are
     `--point N` / `--step S` / `--cycle C` for each of those given on this command line.
   Exit `EXIT_OK`.
5. `--list`: text one line per name, sorted:
   `f"{name:<16}{len(atoms)} atoms {orca_ranges(atoms)}"` plus `f"  STALE: {reason}"` when
   `stale` against the requested geometry (resolve the geometry only for `--list`; if there is
   none, report no staleness), or `f"no saved selections for {job.label}"`; JSON
   `{"job", "selections": [{"name", "atoms", "count", "stale", "saved_unix_s"}]}`.
   `--delete NAME`: `f"deleted {NAME}"`, JSON `{"job", "deleted": NAME}`; absent →
   `UsageError(f"no selection named {NAME} for {job.label}")`.
6. `SKILL.md`, "Working beside a person": add one sentence after the paragraph's `as XYZ`
   sentence naming `orcamon select` inline (GS10 writes the full text):
   "`orcamon select JOB --atoms N --molecule` turns picked atoms into the group they belong to."
7. Tests in `tests/test_orcamon.py` (both to the run list): `test_select_builds_a_group_step_by_step`
   and `test_select_saves_and_lists_named_groups`. Fixture: a job directory `sel` holding only
   `job.inp` = `"! B97-3c\n* xyz 0 1\n"` + the `SELECT_ATOMS` lines + `"*\n"` (import
   `SELECT_ATOMS` from `test_monitor`); a second job `qm` whose input also has
   `"%qmmm QMAtoms {7:9} end end\n"` before the geometry; argv
   `["--root", root, "--liveness", "mtime", "--no-cache", "select", ...]`.

**Acceptance:**
- `select sel --atoms 5 --molecule` exits 0 and prints, in order:
  `7 atoms C4H2S · sel · input geometry`, `atoms      {0:6}`, `cuts       none`,
  `electrons  42 with 0 H caps: even at charge 0`, then a line starting
  `as focus   orcamon focus ` and ending ` --group 0:6`.
- `select sel --atoms 0 --ring 0 --json`: `atoms == [0, 1, 2]`, `formula == "C3"`, one cut
  `{"inside": 0, "outside": 3, "inside_element": "C", "outside_element": "C", "distance": 1.5,
  "clean": true, "reasons": []}`, `electrons == 19`, `caps == 1`, `orca == "{0:2}"`.
- `select sel --atoms 0:3` text has `cuts       2 bonds, 0 clean` followed by
  `           3 C-4 S 1.82 Å: not C-C` and `           3 C-6 H 1.12 Å: hydrogen`, and
  `electrons  26 with 2 H caps: even at charge 0`.
- Order matters: `--atoms 4 --grow 1 --hydrogens` gives {3,4,5,6} (grow reaches C3, then its
  H6 joins), while `--atoms 4 --hydrogens --grow 1` gives {3,4,5}; `--atoms 0 --grow 1
  --subtract 1` gives {0,2,3}.
- `--atoms 5 --molecule --cut 0 3` gives {3,4,5,6}; `--cut 0 4` exits 2 with
  `--cut 0 4: atoms 0 and 4 are not bonded: 2.36 Å apart`.
- `--atoms 7 --within 3.6` gives {1,7,8,9}; `--atoms 7 --invert` gives {0..6,8,9};
  `--atoms 0 --side 0 1` exits 2 with `the bond 0-1 is in a ring`; `--atoms 3 --ring 3` exits 2
  with `atom 3 is in no ring`; `--atoms 0:12` exits 2 naming the range; no steps exits 2;
  `--atoms 0:3 --clean-cuts` gives {0..6}; `--atoms 0 --molecule` on `sel` text has no `pieces`
  row while `--atoms 0,7` has `pieces     2, not bonded to each other`.
- `select qm --input --json` gives `atoms == [7, 8, 9]`; `select sel --input` exits 2 with
  `the input has no QMAtoms`.
- Saved selections (with `XDG_STATE_HOME` pointing at a temporary directory for the test):
  `--atoms 7:9 --save guest` prints `saved      guest`, again prints `saved      guest (replaced)`;
  `--list` prints a line starting `guest` with `3 atoms {7:9}`; `--name guest --hydrogens --json`
  gives `[7, 8, 9]`; `--delete guest` prints `deleted guest` and `--name guest` then exits 2;
  `--list --atoms 1` exits 2; nothing appears under the `sel` job directory but `job.inp`.
- `test_the_skill_names_every_command`, `test_the_skill_reference_matches_the_parser` and
  `test_the_core_needs_only_the_standard_library` pass; both suites `0 failure(s)`.

### GS6 — `focus --group` and the group in `orcamon view`

**Why:** the group has to travel both ways: the agent shows a group to the person, and reads
the person's group and its ready `select` command (D11, D12).
**Depends on:** GS5.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `focus` gains `--group SPEC` "a group to highlight: ORCA's 0-based numbers and inclusive
   ranges, e.g. 0:12,15". `cmd_focus` parses it with `selection.parse_ranges(args.group,
   len(point.atoms))` (`ValueError` → `UsageError`), and passes `group=sorted(...)` (or None) to
   `_queue_focus`, which gains `group=None` and writes `"group": group` into the request.
2. `cmd_view` text: after the `elements` row, when `doc.get("group")`:
   `f"{'group':<11}{len(group)} atom{'s' if len(group) != 1 else ''} {selection.orca_ranges(group)}"`;
   immediately before the `as measure` row, when `doc.get("as_select")`:
   `f"{'as select':<11}{doc['as_select']}"`. `view --json` already prints the whole document.
3. Add `test_focus_and_view_carry_a_group` to `tests/test_orcamon.py` (and the run list),
   following the existing view test that writes a document with `steer.write_json(steer.view_path(), doc)`
   under a temporary `XDG_STATE_HOME`: a document with `"group": [0, 1, 2, 5]` and
   `"as_select": "orcamon select /r/w/job.inp --atoms 0:2,5"`, and one without both keys.
   For focus, write a fake live view document for this process's pid whose `root` contains the
   `sel` job (as `test_focus_waits_for_the_tui_to_take_it` writes its `fake` document), run
   `focus sel --group 0:2 --timeout 0`, and read the queued request with
   `steer.read_json(steer.focus_path(os.getpid()))`. The `sel` job is the GS5 fixture: a
   directory holding only `job.inp` with the `SELECT_ATOMS` geometry inline.

**Acceptance:**
- `view` on the document with both keys prints `group      4 atoms {0:2 5}` after the
  `elements` row and `as select  orcamon select /r/w/job.inp --atoms 0:2,5` directly before the
  `as measure` row; on the document without them neither row appears.
- `focus sel --group 0:2 --timeout 0` exits 0 and the queued request has `"group": [0, 1, 2]`;
  `focus sel --group 0:12` exits 2 with `atom 10 is out of range: the geometry has 10 atoms (0-9)`;
  a request without `--group` has `"group": null`.
- The existing view tests pass unchanged; both suites `0 failure(s)`.

---

# Phase 4 — The TUI

### GS7 — Draw a group

**Why:** a person must see the group, and both renderers draw from one `View` (D13).
**Depends on:** GS1.
**Files:** `src/orcamon/core/geometry.py`, `src/orcamon/tui/geometry_text.py`,
`src/orcamon/tui/raster.py`, `src/orcamon/tui/app.py`, `tests/test_monitor.py`.

**Do:**
1. `View` gains `group: frozenset = frozenset()` after `selected`, with a comment: the person's
   group (D13), drawn tinted, never ringed.
2. `geometry_text.py`: `GROUP_STYLE = Style(color="black", bgcolor="#ffc400", bold=True)` with
   a D13 comment. After the glyph loop and before the picked-atom loop, for each `i` in
   `sorted(view.group)` with `0 <= i < n` and `visible[i]` and its cell on screen: write the
   atom's glyph — the same `chars` rule as the glyph loop (`ATOM_DOT` in wireframe or with labels
   off, else `el[:2]`) — with `GROUP_STYLE` and `cell_depth = math.inf`, including in wireframe
   for bonded atoms. The picked-atom loop stays last.
3. `raster.py`: `GROUP_RGB = (255, 196, 0)` and `GROUP_TINT = 0.55` next to `SELECTION_RGB`.
   In `render`, after the `if view.see_through:` block and before
   `if owner_out is not None:`, when `atoms and view.group`:
   `ids = frame.owner`; `atom_ids = np.where(ids >= n, ids - n, ids)`;
   `members = np.array(sorted(i for i in view.group if 0 <= i < n), dtype=int)`;
   `mask = (ids >= 0) & np.isin(atom_ids, members)`;
   `frame.color[mask] = (1 - GROUP_TINT) * frame.color[mask] + GROUP_TINT * np.asarray(GROUP_RGB, dtype=float)`.
   The owner map is not changed. (`n = len(atoms)` is in scope inside `if atoms:`; recompute it
   if needed.)
4. `app.py`: `_shown_map` stores `replace(view, selected=(), group=frozenset())`, and `on_click`
   compares `pick_map[1] == replace(self.view(), selected=(), group=frozenset())`, so a group
   change does not invalidate picking (the tint changes no owner).
5. Add `test_a_group_is_drawn_tinted` to `tests/test_monitor.py` (and the run list) with water
   `W = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]`.

**Acceptance:**
- Text: `geometry_text.render(W, 40, 12, View(group=frozenset({1})))` has a span whose style is
  `GROUP_STYLE` covering the text `H`; with `View(group=frozenset({1}), selected=(1,))` no span
  has `GROUP_STYLE` (the pick wins the cell) and one has `SELECTED_STYLE` over `1`; with
  `View(group=frozenset({7}))` (out of range) the output equals `render(W, 40, 12, View())`.
- Pixels: with `size_px=(200, 160)` and `View(show_labels=False)` versus
  `View(show_labels=False, group=frozenset({0}))`, the two `owner_out` maps are
  `np.array_equal`; at atom 0's projected centre (`raster.project(W, view, (200, 160))`) the
  grouped image's green channel is higher than the plain image's; at atom 1's centre the two
  pixels are equal.
- `test_the_tui_picks_atoms_by_click` and `test_a_pixel_pane_picks_the_front_atom` still pass;
  both suites `0 failure(s)`.

### GS8 — Build a group in the TUI

**Why:** the person builds the group by hand: Ctrl+click atoms, `{` `}` to shrink and grow, `M`
for the molecule, `g` from the picks (D5, D6, D7, D14).
**Depends on:** GS2, GS7.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `RotatableGeometryImage.__init__`: `self.group: frozenset = frozenset()` and
   `self._group_undo: list[frozenset] = []` beside `self.selection`, with a comment (D1, D5).
   `view()` passes `group=self.group`.
2. `set_group(self, atoms, keep_undo: bool = False)`: `self.group = frozenset(atoms)`; unless
   `keep_undo`, `self._group_undo.clear()`; `self._input.request()`;
   `self.app.update_detail()`.
   A helper `_group_graph(self)` returns `(n, adj)` for the atoms drawn:
   `atoms = self._atoms_for(self._job, self._point)`,
   `adj = selection.adjacency(len(atoms), self._bonds_for(atoms))`.
3. Actions: `action_grow_group` — `base = self.group or frozenset(self.selection)`; empty →
   `self.notify("pick an atom first (click it), or ctrl+click to start a group",
   severity="error")` and return; else push `self.group` on `_group_undo` and
   `set_group(grow(adj, base), keep_undo=True)`. `action_group_molecule` — the same with
   `molecule(adj, base)`. `action_shrink_group` — pop `_group_undo` into
   `set_group(..., keep_undo=True)` when it is not empty; else when the group is not empty
   `set_group(shrink(adj, self.group), keep_undo=True)`. `action_group_picks` — no picks →
   notify `"pick atoms first (s, or click them)"` (error) and return; picks all in the group →
   `set_group(self.group - picks)`, else `set_group(self.group | picks)`; then
   `self.set_selection(())`.
4. Bindings, appended to `GEOMETRY_BINDINGS` after the `w` entry:
   `("right_curly_bracket", "grow_group", "Group +")`,
   `("left_curly_bracket", "shrink_group", "Group -")`, `("M", "group_molecule", "Group molecule")`,
   `("g", "group_picks", "Group picks")`. `KEY_PANEL["geometry"]` gains, after the `s` row,
   `("{ }", ("shrink_group", "grow_group"), "group − / +")` and
   `("M g", ("group_molecule", "group_picks"), "group molecule / picks")`.
5. `on_click`: when `event.ctrl` is true, finish with
   `self.set_group(self.group ^ {atom})` instead of changing the picks.
   `action_back_out`: after the `elif self.selection:` branch add
   `elif self.group: self.set_group(frozenset())`, and add "then the group" to its docstring.
   In each of the three `show_job` methods (Kitty, Text, Herdr), next to `self.selection = ()`
   under `if job is not self._job:`, add `self.group = frozenset()` and
   `self._group_undo = []`.
6. `MonitorApp._title_geometry`: after the `picked` part,
   `if geometry.group: title += f" · group {len(geometry.group)}"`.
7. Add `test_the_tui_grows_a_group` to `tests/test_orcamon.py` (and the run list), built like
   `test_the_tui_picks_atoms_by_click` on `_water_job(root, "water")` with `graphics="text"`; a
   Ctrl+click is `pilot.click("#geometry", offset=(col + 1, row + 1), control=True)`.

**Acceptance (all in `test_the_tui_grows_a_group`):**
- Ctrl+click atom 2 → `group == {2}` and `selection == ()`; `right_curly_bracket` → `{0, 2}`;
  again → `{0, 1, 2}` and the pane title contains `group 3`; `left_curly_bracket` → `{0, 2}`;
  again → `{2}`; again (nothing to undo) → `frozenset()`.
- Ctrl+click atom 1 twice → back to `frozenset()`.
- Plain click atom 1 → `selection == (1,)`; `M` → `group == {0, 1, 2}`; `left_curly_bracket` →
  `frozenset()`; `M` again → `{0, 1, 2}`; `escape` → `selection == ()` and the group unchanged;
  `escape` → `group == frozenset()`.
- Plain click atom 1, `g` → `group == {1}` and `selection == ()`; click atom 1, `g` →
  `group == frozenset()`.
- With no group and no picks, `right_curly_bracket` leaves `group == frozenset()`.
- `geometry.view().group == geometry.group` after the last step.
- `test_the_key_panel_is_compact_and_complete`, `test_question_mark_lists_every_key` and
  `test_escape_backs_out_one_step` pass; both suites `0 failure(s)`.

**If unsure:** if the key panel is taller than 26 rows with two new rows, replace them with the
single row `("{ } M g", ("shrink_group", "grow_group", "group_molecule", "group_picks"),
"group −/+/mol/picks")`; if it is still too tall, stop (Stop conditions).

### GS9 — Share the group with the agent

**Why:** the person's group must reach the agent as a ready command, and the agent's
`focus --group` must reach the pane (D11, D12).
**Depends on:** GS6, GS8.
**Files:** `src/orcamon/tui/app.py`, `tests/test_orcamon.py`.

**Do:**
1. `_publish_view`: the defaults dict gains `"group": []` and `"as_select": None`. Under
   `if job is not None:` set `doc["group"] = sorted(geometry.group)` and, for
   `chosen = geometry.group or frozenset(geometry.selection)` when not empty,
   `doc["as_select"] = shlex.join(["orcamon", "select", file, "--atoms",
   selection.cli_ranges(chosen), *args])` (`file` and `args` as the function already computes
   them for `as_xyz`).
2. `_check_focus`: `doc["_back"]` becomes `(self.selected_label, geometry.selection,
   geometry.mode_index, geometry.group)`. After the atoms block: when `doc.get("group")` is a
   non-empty list, with `n = len(geometry_shown(job, chart.selected_point())[0])`, if every
   entry is an int in `0 <= i < n` call `geometry.set_group(frozenset(group))`, else append
   `f"group not shown: an atom is out of range (the geometry has {n} atoms)"` to `notes`.
3. `action_agent_back`: unpack `label, selection, mode, group = self._back` and call
   `geometry.set_group(group)` after `geometry.set_selection(selection)`.
4. Add `test_the_tui_shares_its_group_with_an_agent` to `tests/test_orcamon.py` (and the run
   list), using the headless app on `_water_job` and the CLI in-process as
   `test_the_tui_takes_the_agents_focus` does (follow its structure for waiting on the view
   file and for the focus round trip).

**Acceptance:**
- After Ctrl+clicking atoms 0 and 2, the view document has `"group": [0, 2]` and
  `"as_select"` ending with `--atoms 0,2`; with no group and atom 1 picked, `as_select` ends
  with `--atoms 1`; with neither, `as_select` is null and `group` is `[]`.
- `orcamon focus <water job> --group 0:1` is taken by the TUI and the pane's group becomes
  `{0, 1}`; `b` restores the group held before (`frozenset()` when there was none).
- The existing focus, view and back tests pass; both suites `0 failure(s)`.

---

# Phase 5 — Documentation

### GS10 — README and skill

**Why:** the person needs the keys and the agent needs the workflow; the README's command
reference is pasted `--help` text that now has a new command and a new `focus` flag.
**Depends on:** GS9.
**Files:** `README.md`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. README: a new section `## Selecting groups of atoms` after `## Changing a geometry`: the group
   versus the picks (D1); Ctrl+click, `}` `{` (undo of `}`/`M`, then the outer layer), `M`, `g`,
   escape's order (D7); the one bond rule (D2) and that drawn bonds are what selection walks;
   `orcamon select` with its steps applied in order, `--cut`, the cut reasons (D8), the electron
   parity (D9), `--save`/`--name`/`--list`/`--delete` and where they are kept (D4); the `as
   select` / `as focus` hand-off and `focus --group` (D11). Use only synthetic atom numbers.
2. README keys paragraph (the "Keys:" bullet of the TUI section): add the group keys and
   Ctrl+click; "Working beside an agent": the view carries the group and an `as select` line.
3. README command reference: add `### orcamon select` after `### orcamon measure` and replace
   the `### orcamon focus` block, each pasted from
   `COLUMNS=90 .venv/bin/python -m orcamon select --help` (resp. `focus --help`), in the same
   fenced format as the neighbouring entries.
4. `SKILL.md`: a new section `## Selecting atoms` before `## Other rules`, in prose without any
   fenced `orcamon` line: when the person says "the selected substrate", "this fragment", "these
   groups", run `orcamon view`; take its `as select` line and add steps (`--molecule` for a
   whole molecule, `--side I J` for a substituent, `--within R` / `--within-molecules R` for
   what is near, `--hydrogens`, `--clean-cuts` before using a group as a QM or xtb layer);
   report the `cuts` and `electrons` rows, and ask before using a group whose cuts are not
   clean; show it with the `as focus` line; `--save NAME` / `--name NAME` for groups the person
   names; never assemble an atom list by reading coordinates or connectivity yourself. The
   existing sentence in "Working beside a person" that names `orcamon select` may stay or be
   folded into this section.
5. Add `test_the_docs_name_group_selection` to `tests/test_orcamon.py` (and the run list).

**Acceptance:**
- The test passes, checking: README contains `## Selecting groups of atoms`, `orcamon select`,
  `--clean-cuts`, `ctrl+click` (case-insensitive) and `focus --group`; `skill.body()` contains
  `## Selecting atoms`, `as select`, `--molecule` and `--clean-cuts`.
- The README's `orcamon select` block equals the output of
  `COLUMNS=90 .venv/bin/python -m orcamon select --help` (check by eye in the diff).
- `test_the_skill_examples_run`, `test_the_skill_names_every_command`,
  `test_the_skill_is_general` pass; both suites `0 failure(s)`.

---

## Out of scope

1. Reading ORCA's Mayer or xtb's Wiberg bond orders to mark or settle ambiguous bonds (D3).
2. Acting on a group: moving or rotating it rigidly (e.g. out of a cavity) with a clash check,
   and writing it into an input's QM / QM2 / xtb layer (the next plan).
3. Functional-group (SMARTS) selection; it needs RDKit and waits for the `[build]` extra.
4. Saving, loading or naming groups from inside the TUI.
5. `snapshot --group`.
6. Cut bonds (`--cut`) in the TUI.
7. A charge-aware electron count.

## Progress template

```markdown
# Group selection (GS1–GS10) — Progress

Plan: `docs/plans/PLAN_ORCAMON_GROUP_SELECT.md`. Branch `master` from `master` (`<sha>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| GS1 covalent bond rule | TODO | | | |
| GS2 ranges and graph walks | TODO | | | |
| GS3 rings, cuts, formula | TODO | | | |
| GS4 named selections | TODO | | | |
| GS5 orcamon select | TODO | | | |
| GS6 focus --group, view rows | TODO | | | |
| GS7 draw a group | TODO | | | |
| GS8 build a group in the TUI | TODO | | | |
| GS9 share the group | TODO | | | |
| GS10 README and skill | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor | test_orcamon |
|---|---|---|
| baseline | 0 failure(s) (354 pass) | 0 failure(s) (468 pass) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
