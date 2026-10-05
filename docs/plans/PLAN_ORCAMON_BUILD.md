# orcamon — build a molecule from picked atoms: `new`, `build`, and checking the relaxation (BD1–BD9)

**Written:** 2026-10-05. **Verified against:** `master` at `db0da24`. The tree was clean; both suites were run (490 and 729 passes, 0 failures); `cli/commands.py` (`cmd_derive`, `cmd_connectivity`, `cmd_view`, `_check_lines`, `_emit_json`), `cli/__init__.py` (the `derive` and `connectivity` parsers), `core/draft.py` (`write_draft`, `check_draft`), `core/job.py` (`refresh`, `_update_file_geometry`), `core/geometry.py` (`bonds`, `read_xyz`, `read_xyz_frames`), `core/selection.py` (`side`, `formula`), `core/paths.py` (`_frames`) and `tui/app.py` (the view document, ≈lines 3355–3430) were read there. The build algorithm in § Facts was prototyped on RDKit 2026.3.6, the version `pip` installs into `.venv`, and checked twice: on the small test molecule DIOL_XYZ, where every hand-derived value and refusal message below was measured, and on α-cyclodextrin from PDB 5MTU, where it rebuilt a 6A,6D-bridged diester whose bonds and 30 stereocentres equal a reference model's. That build then relaxed in GFN-FF/ALPB(water) with every glucose ring still a chair.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_BUILD_PROGRESS.md` (template at the end).

A person who wants a new molecule (a substituent on a ring, a bridge across a macrocycle) builds it by hand in a molecular editor today. This plan splits that work three ways:
- **The person** picks the attachment atoms in the orcamon TUI and says what goes there.
- **The agent** runs one prepared command from `orcamon view` with the fragment the person named.
- **A tested script, `orcamon build`,** does the chemistry. Each picked atom is replaced, with everything on its far side, by one end of a fragment written as SMILES with `[*:1]`/`[*:2]`. Only the new atoms get 3D positions, every kept atom stays exactly where it was, and the result is written as a checked draft job.

Two supporting pieces come with it: `orcamon new` turns a structure file (an `.xyz` or a molfile from a database) into a job the person can open, and `connectivity` learns to check an xtb optimisation and to report a six-membered ring that lost its chair, which is how a relaxation of a built molecule is judged.

**The goal a deviation must still meet:**
- the agent writes no geometry code and spends a few commands per build;
- `build` never moves a kept atom and never writes into an existing file or directory;
- RDKit is an optional extra that the core and the CLI never import at module level;
- every existing command, JSON key and test behaves as before, except what a task names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bd/xdg XDG_STATE_HOME=/tmp/orcamon_bd/state XDG_CONFIG_HOME=/tmp/orcamon_bd/cfg .venv/bin/python tests/test_monitor.py` | 490 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, build and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bd/xdg XDG_STATE_HOME=/tmp/orcamon_bd/state XDG_CONFIG_HOME=/tmp/orcamon_bd/cfg .venv/bin/python tests/test_orcamon.py` | 729 `pass` lines, last line `0 failure(s)` | ~130 s; give the bash call a timeout of at least 400000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_bd/xdg /tmp/orcamon_bd/state /tmp/orcamon_bd/cfg`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at; each new test's checks are listed one per numbered item, so a task's count is the previous count plus its items.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom; a new test function goes at the end of that list or it never runs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value or an exact message in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the algorithm to make it pass);
- `pip install -e '.[tui,images,build]'` fails, or installs an RDKit whose `rdDetermineBonds.DetermineBonds`, `Chem.AddHs(..., addCoords=True, onlyOnAtoms=...)` or `AllChem.MMFFGetMoleculeForceField(...).AddFixedPoint` does not exist;
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup beyond the task's "Named test changes";
- `orcamon show`, `ls`, or any existing `--json` document changes, other than the `rings` key BD7 adds to `connectivity`;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never read, list or touch `/home/madsr2d2/masterThesis`**, and never run `orcamon` on any directory but a temporary one. Tests build synthetic trees from § Facts' fixtures; `docs/plans/data/alpha_cd_5MTU.xyz` is for the person's try-out (BD9) and no test reads it.
- **Never start ORCA, xtb or CREST**, real or fake, and never signal a process.
- Never import `rdkit` or `numpy` at module level in `src/orcamon/core/` or `src/orcamon/cli/`: RDKit is reached only through `src/orcamon/build/`, imported inside the function that needs it.
- Never put a project's paths, job names or chemistry (cyclodextrin, glucose, O6, a named linker) into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.
- Never let a test or a manual command read or write the person's own state, cache or settings: every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_bd/xdg`, `XDG_STATE_HOME=/tmp/orcamon_bd/state` and `XDG_CONFIG_HOME=/tmp/orcamon_bd/cfg`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never add a job to the shared `_tree` in `tests/test_orcamon.py`; new tests build their own temporary trees.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path. Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond the task's "Named test changes".
- Never define the same top-level name in both test files: new fixtures go in `tests/test_monitor.py` and `tests/test_orcamon.py` imports them.
- Never change `REPORT_SCHEMA` or `steer.STEER_SCHEMA`.

## Scope

**In scope:** the `build` extra (RDKit); `orcamon new FILE`; the build algorithm in `src/orcamon/build/`; `orcamon build JOB --at I [J] --fragment SMILES (-o FILE | --draft DIR)`; an `as build` line in `orcamon view`; an xtb optimisation's per-cycle geometries from its `xtbopt.log`; six-membered ring shape changes in `connectivity`; README, skill and `CLAUDE.md`; the person's try-out on α-cyclodextrin.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | This is an orcamon feature, general to any molecule; a project's molecule is only a try-out input and nothing about it enters the package or the skill. | user, 2026-10-05 |
| D2 | A human/agent collaboration, not an autonomous builder: the person picks the attachment atoms in the TUI and names the fragment; the agent runs `orcamon view`'s `as build` line with that fragment and relays what `build` prints; all chemistry is in the tested `build` command, so a build costs the agent a few commands and no geometry code. | user, 2026-10-05 |
| D3 | RDKit is an optional extra, `build = ["rdkit>=2024.3"]`, used only by the new package `src/orcamon/build/`. `orcamon build` imports it inside the command and, without it, exits 2 with `orcamon build needs RDKit: pip install 'orcamon[build]'`. | planner, 2026-10-05 |
| D4 | One rule for every operation: each picked atom, with everything on its far side, is replaced by one end of the fragment (`[*:k]` ↔ the k-th pick). The far side is the part a single non-ring bond of the picked atom separates off, the smallest such part, and it must not be the larger part of the molecule. Picking a hydrogen replaces just that hydrogen; picking the first atom of a group replaces the group. One pick with a `[*:1]` fragment substitutes; two picks with a `[*:1]…[*:2]` fragment bridge. | user (bridge and substitute), planner (rule), 2026-10-05 |
| D5 | The host is never re-embedded (measured: embedding a 130-atom macrocycle with its kept atoms pinned failed in every variant tried). Only the fragment is given 3D coordinates, with methyl stand-ins for its attachment atoms; it is fitted onto the picked sites; hydrogens are added to the new atoms; and MMFF relaxes the new atoms with every kept atom fixed (§ Facts, "The build algorithm"). | planner (measured), 2026-10-05 |
| D6 | Bond orders come from the geometry and the job's charge (`rdDetermineBonds.DetermineBonds`); a charge at which no valid bond ordering exists is refused, never guessed around. The new total charge is the source charge, minus the formal charges of the removed atoms, plus the fragment's. | planner, 2026-10-05 |
| D7 | The output is a draft job, as `derive` writes one (checked, shown in the TUI, never into an existing directory), or `-o FILE` for an XYZ alone. Kept atoms keep their order and come first; the new atoms follow (the fragment's heavy atoms in SMILES order, then their hydrogens), and `build` prints both ranges so selections and `derive --qm-atoms` can be written afterwards. | planner, 2026-10-05 |
| D8 | A multilayer source (an input with a `%QMMM`/`QMAtoms` block, `job.input.multilayer`) is refused in this version; the person builds the single-layer system and sets QMAtoms afterwards. | user, 2026-10-05 |
| D9 | `orcamon new FILE --charge C --mult M --draft DIR [--keywords LINE] [--stem STEM]` turns an `.xyz`, `.mol` or `.sdf` (V2000, first record) into a checked, not-run job: `<stem>.xyz` and `<stem>.inp` = `# orcamon new: <FILE as given>`, the keywords line (default `! XTB Opt`), `* xyzfile C M <stem>.xyz`. Charge and multiplicity are required: orcamon does not guess them. | user (the command), planner (form), 2026-10-05 |
| D10 | An xtb optimisation's `xtbopt.log` (or `<namespace>.xtbopt.log`) frames are its per-cycle geometries: frame k is cycle k+1 (measured on xtb 6.7.1: the first frame is the input geometry, with cycle 1's energy). Its first frame is the run's first geometry. So `connectivity`, `geom --cycle` and the TUI read an xtb optimisation like an ORCA one. | user (in this plan), planner (rule), 2026-10-05 |
| D11 | `connectivity` also reports every six-membered ring of the bond graph whose shape changed between its two geometries, as `chair` or `not a chair`. A ring is a chair when all six ring torsions exceed 30° in magnitude and consecutive torsions alternate in sign. It is a check after a relaxation, not inside `build`, whose kept atoms do not move. | planner, 2026-10-05 |
| D12 | The try-out molecule is α-cyclodextrin from RCSB PDB 5MTU (chain B, altloc A), with bonds and stereo from PubChem CID 444913 and every H added; PubChem has no 3D record for it, and RDKit conformers from its SMILES put most glucose rings out of the chair. It is kept, with its provenance, in `docs/plans/data/`. | user (PDB, 5MTU), planner (preparation), 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3, numpy 2.5.2). `pip install --dry-run "rdkit>=2024.3"` in `.venv` resolves to `rdkit-2026.3.6` (cp312 manylinux wheel, 38 MB, from files.pythonhosted.org). `pyproject.toml` `[project.optional-dependencies]` today: `tui`, `images`, `procs`. `tests/test_orcamon.py` line ≈56: `_FORBIDDEN = ("textual", "rich", "plotext", "textual_plotext", "matplotlib", "numpy", "PIL", "psutil")` — `test_the_core_needs_only_the_standard_library` imports every `orcamon.core` and `orcamon.cli` module with these refused.

**The CLI.** `cli/__init__.py::build_parser` registers each command with `add(name, help, example, func)`; `_job(p)` adds the JOB positional; `_output(p, lines=False)` adds `--json` (and `--max-lines` unless `lines=False`); the `derive` parser (≈line 251) is the model for `build`: `--draft DIR` in a required mutually exclusive group, `--no-focus`, `--cycle`, `--step`, `--point` (`POINT_HELP`). `commands.py`: `_emit_json(doc)` prints `{"schema": SCHEMA, **doc}`; `_error(msg)` prints `orcamon: {msg}` to stderr and returns 2; `UsageError` raised inside a `@_with_job` command becomes exit 2 with its message; `_requested_point(args, job)` gives the geometry `--cycle/--step/--point` names, else the latest printed, else the job's file geometry (a not-run job's is its input geometry, described as `input geometry, job.xyz`); `_orca_only(job, command)` refuses a non-ORCA job; `_check_lines(found)` is the findings plus `"{e} error(s), {w} warning(s) · {n} atoms, {el} electrons, charge {c}, multiplicity {m}"`; `cmd_derive` (≈line 1258) is the model for writing, checking (`inputcheck.check_input(_load(args, str(written.input)))`), focusing (`steer.current_view()`, `_queue_focus(view, file)` when the file is under the view's root) and exiting (`EXIT_JOB_BAD` on a check error, else `EXIT_OK`). Measured: `derive` on a not-run job made from DIOL_XYZ wrote `# orcamon draft: s · input geometry, job.xyz` as the new first line, and `check` on `! XTB Opt` / `* xyzfile 0 1 job.xyz` with DIOL_XYZ prints `0 error(s), 0 warning(s) · 26 atoms, 80 electrons, charge 0, multiplicity 1`.

**Drafts (`core/draft.py`).** `write_draft(job, atoms, directory, note, keywords=None, inhess=None, qm_atoms=None) -> Draft(directory, input, geometry, warnings)` refuses an existing directory (`f"{directory} exists: a draft never goes into an existing directory"`), a missing parent, a geometry form other than `* xyz`/`* xyzfile`, and **`len(atoms) < job.system_atoms()`** (`"the geometry has … atoms but the system has …: a draft needs the whole system's geometry"`); it writes `# orcamon draft: {note}` + the input with its `*` line replaced by `* xyzfile {charge} {mult} {stem}.xyz` (charge and mult from the source line), and `xyz_text(atoms, note)`.

**The view document.** `tui/app.py` (≈3355–3430) publishes keys including `selection` (the 1–4 picks), `as_edit` (`shlex.join(["orcamon", "edit", file, flag, *picks, "VALUE", *args, "--draft", "DIR"])` for 2–4 picks, `args = steer.geometry_address(shown, following)`), `as_select`, `as_derive`. `commands.cmd_view` prints `as edit`, `as derive`, `as select`, `as measure`, `as XYZ` rows (`f"{'as edit':<11}{doc['as_edit']}"`); a document without a key prints no row (the `as_derive` precedent: `test_view_hands_over_an_edit`-style tests write a view document with `steer.write_json(steer.view_path(), doc)` and run `view`). `test_the_tui_publishes_an_edit_command` shows how a TUI test picks atoms and reads the published document.

**xtb optimisations.** `XtbState` (`core/xtblog.py`) opens a `GeometryPoint` per `CYCLE` with that cycle's energy and no atoms, and has `namespace`. `Job.refresh` (≈line 95) calls `update_job`, sets `self.input`, the status and flags, then `_update_file_geometry()`, which draws a file only while no point has atoms. `connectivity` compares `state.start_atoms` with the requested point's atoms and raises `"this output has printed no geometry yet: nothing to compare"` when `start_atoms` is empty (measured on a real GFN-FF optimisation: that is what it says today). `paths._frames(path)` is `read_xyz_frames` memoised on the file's stamp. Measured on xtb 6.7.1: an optimisation of 5 cycles writes `xtbopt.log` with 5 frames; frame 1's coordinates are the input file's, and its comment ` energy: -11.394917837788 gnorm: 0.022818008990 xtb: 6.7.1 (edcfbbe)` matches cycle 1's ` * total energy  :   -11.3949178 Eh`.

**Bonds and rings.** `geometry.bonds(atoms)` is the one bond rule (1.2 × the sum of Cordero covalent radii); `selection.side(atoms, adj, i, j)`, `selection.formula(atoms, sel)` (Hill order, `"C6"` for six carbons). Measured: `select acd --atoms 5,38 --side 4 5` on the try-out file gives `{5 10 38 71:72 75}`, the 5-atom CH2OH beyond C5 at one site — the set D4's rule removes there.

**The build algorithm** (D4–D7; the reference implementation that produced every value below was this, step for step):
1. `molecule(atoms, charge)`: an RDKit molecule from an XYZ block of `atoms`; `rdDetermineBonds.DetermineBonds(m, charge=charge)`; its `ValueError` becomes `BuildError(f"the bond orders cannot be read at charge {charge}: {exc}")`.
2. The fragment: `Chem.MolFromSmiles(fragment)`, None → `BuildError(f"the fragment {fragment!r} is not SMILES")`. Its dummy atoms (atomic number 0) sorted by map number must be exactly `[*:1]` (one pick) or `[*:1]`,`[*:2]` (two picks), else `BuildError(f"{n} atom(s) given: the fragment needs exactly [*:1]")` / `"... exactly [*:1] and [*:2]"` (n = number of picks). Each dummy has exactly one neighbour by a single bond, else `BuildError("each [*:k] must have one single bond to the fragment")`; that neighbour is the end `k`.
3. For each pick p: over p's neighbours a, the part reached from p without crossing the bond p–a; a part containing a means the bond is in a ring and is skipped; the smallest remaining part wins (its a is the **anchor**). None → `BuildError(f"atom {p} has no bond whose far side can be replaced (every bond of it is in a ring)")`; a part of more than half the atoms → `BuildError(f"replacing atom {p} would remove {k} of {n} atoms: pick the atom that leaves, not one that stays")`. With two picks: an anchor inside the removed atoms → `BuildError(f"atom {p}'s attachment atom {a} is itself replaced by another pick")`; overlapping removed parts → `BuildError("the two picked atoms replace overlapping parts of the molecule")`. (The checks run per pick in pick order, the part-size check inside the per-pick step.)
4. Fragment conformers: the fragment with every dummy turned into carbon (map number 0), `Chem.AddHs`, `AllChem.EmbedMultipleConfs(proxy, 300, ETKDGv3 with randomSeed=11)`, `AllChem.MMFFOptimizeMoleculeConfs(proxy, maxIters=500)`. No conformer → `BuildError("the fragment could not be given 3D coordinates")`.
5. Placement, two picks: Kabsch-fit each conformer's (stand-in 1, end 1, end 2, stand-in 2) onto (anchor 1, pick 1, pick 2, anchor 2) of the source; keep the 10 fits with the smallest RMS (ties by conformer id). One pick: unit vector u from the anchor to the pick; fit the conformer's (stand-in, end) onto (anchor, anchor + L·u), L its own stand-in–end distance; turn the placed fragment about u through the anchor in 15° steps (0..345); score each turn by the smallest distance from a new heavy atom other than the end to a kept atom other than the anchor (`inf` when the fragment has no other heavy atom); keep the single highest score over all conformers and turns (the first on a tie).
6. The product: source + fragment, a single bond anchor_k–end_k, the removed atoms and the dummies deleted, conformers cleared; for each placement, kept atoms at their source coordinates in source order, the fragment's heavy atoms (SMILES order, dummies skipped) at their placed coordinates; `Chem.SanitizeMol`; `Chem.AddHs(mol, addCoords=True, onlyOnAtoms=<the new heavy atoms>)`; MMFF (`MMFFGetMoleculeProperties`; None → `BuildError("MMFF has no parameters for this molecule")`) with `AddFixedPoint` on every kept atom, `Minimize(maxIts=5000)`; the placement with the lowest MMFF energy wins.
7. Reported: kept count; atoms removed per pick; new bonds (anchor's new index, end's new index, length); fit RMS (two picks); the closest new non-bonded contact (from a new atom to any atom not bonded to it and not sharing a neighbour with it: distance, atom pair); formulas before/after (`rdMolDescriptors.CalcMolFormula`); charge before/after (D6).

**Hand-derived and measured values on DIOL_XYZ** (charge 0; RDKit 2026.3.6). Atoms: 0 O, 1 C (CH2), 2 C (ring), 3–6 C (ring), 7 C (CH2), 8 O, 9 C (ring), 10–25 H; 10 is O0's H, 11–12 on C1, 21–22 on C7, 23 on O8. Bonds: O0–C1, C1–C2, ring 2–3–4–5–6–9–2, C6–C7, C7–O8.
- `BRIDGE` at picks (1, 7): removes 5 + 5 atoms (C1, O0, H10, H11, H12; C7, O8, H21, H22, H23); 16 kept, = source atoms `[2, 3, 4, 5, 6, 9, 13, 14, 15, 16, 17, 18, 19, 20, 24, 25]` in that order with their exact coordinates; anchors 2 and 6 become 0 and 4; the fragment's heavy atoms become 16–25 (end 1 = 16, end 2 = 24), their 4 H 26–29; 30 atoms; formula C8H16O2 → C11H14O5 (hand-derived: C6H10 kept + C5H4O5 from the fragment); charge 0 → 0; new bonds (0, 16) 1.551 Å and (4, 24) 1.546 Å; fit 1.19 Å; closest new contact 1.99 Å (H27–H15); product canonical SMILES `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1` (the meso diester; corrected by PLAN_ORCAMON_BUILD_FIXES.md BF3).
- `[*:1]C` at pick 10: removes 1 atom; 25 kept; 29 atoms; C8H16O2 → C9H18O2; new bond (0, 25) 1.420 Å; contact 2.34 Å; SMILES `COC[C@@H]1CCC[C@H](CO)C1`.
- `[*:1]C(=O)C` at pick 10: 25 kept; C8H16O2 → C10H18O3; new bond (0, 25) 1.361 Å; contact 2.32 Å.
- Refusals, exact messages: picks `[3]` with `[*:1]C` → `replacing atom 3 would remove 25 of 26 atoms: pick the atom that leaves, not one that stays`; `[1]` with `BRIDGE` → `1 atom(s) given: the fragment needs exactly [*:1]`; `[1, 7]` with `[*:1]C` → `2 atom(s) given: the fragment needs exactly [*:1] and [*:2]`; `[1, 2]` with `[*:1]CC[*:2]` → `replacing atom 2 would remove 21 of 26 atoms: pick the atom that leaves, not one that stays`; `[1, 1]` with `[*:1]CC[*:2]` → `the two picked atoms replace overlapping parts of the molecule`; charge 1, `[1, 7]`, `[*:1]CC[*:2]` → a message starting `the bond orders cannot be read at charge 1: `.
- On the try-out file (`alpha_cd_5MTU.xyz`, picks 5 and 38, `BRIDGE`): 116 kept, 130 atoms, C36H60O30 → C39H58O33, new bonds (4, 116) 1.51 Å and (35, 124) 1.55 Å, fit 0.80 Å, contact 2.07 Å, ≈1.3 s.

**Ring shape (D11), measured:** RING_CHAIR's six torsions are −59, 59, −59, 59, −59, 59 (a chair); RING_BOAT's are 37, 0, −37, 37, 0, −37 (not a chair); both have six C–C bonds under 1.82 Å and every 1,3 distance 2.515 Å (no extra bond); `read_xyz_frames` of `XTBOPT_RINGS` gives 3 frames of 6 atoms with comment ` energy: -5.0700000 gnorm: 0.020000000000 xtb: 6.7.1 (edcfbbe)` first, and `bonds` gives 6 bonds in each.

### Fixtures (verbatim; BD2 adds the first two, BD3 the next two, BD6 the last three to `tests/test_monitor.py`)

```python
WATER_MOL = '''water
  orcamon

  3  2  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0
    0.9570    0.0000    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
   -0.2400    0.9270    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  1  0
  1  3  1  0
M  END
$$$$
'''

DIOL_XYZ = '''26

O     -2.963638    1.297439    0.005651
C     -2.656067    0.157323   -0.783664
C     -1.277208   -0.430144   -0.456373
C     -1.188014   -0.894004    1.009968
C      0.238935   -0.903513    1.564140
C      1.277226   -1.184548    0.484740
C      1.236604   -0.161262   -0.668982
C      2.374098    0.864642   -0.573031
O      2.274912    1.620573    0.624893
C     -0.133378    0.539549   -0.779955
H     -2.290221    1.975417   -0.170889
H     -2.715419    0.444749   -1.838878
H     -3.435036   -0.590571   -0.601853
H     -1.151901   -1.314152   -1.097486
H     -1.609470   -1.905275    1.076560
H     -1.804875   -0.269643    1.667117
H      0.314813   -1.649896    2.363245
H      0.452607    0.067069    2.028315
H      1.081659   -2.183646    0.072859
H      2.277466   -1.233859    0.930678
H      1.401602   -0.722151   -1.599383
H      2.338379    1.555559   -1.422056
H      3.345544    0.358830   -0.583171
H      3.037681    2.223462    0.647561
H     -0.247465    0.936220   -1.796496
H     -0.178835    1.401834   -0.103509
'''

BRIDGE = "[*:1]C(=O)OCC(=O)COC(=O)[*:2]"

RING_CHAIR = [("C", 1.452, 0.0, 0.25), ("C", 0.726, 1.2575, -0.25), ("C", -0.726, 1.2575, 0.25),
              ("C", -1.452, 0.0, -0.25), ("C", -0.726, -1.2575, 0.25), ("C", 0.726, -1.2575, -0.25)]
RING_BOAT = [("C", 1.452, 0.0, 0.0), ("C", 0.726, 1.2575, 0.45), ("C", -0.726, 1.2575, 0.0),
             ("C", -1.452, 0.0, 0.0), ("C", -0.726, -1.2575, 0.45), ("C", 0.726, -1.2575, 0.0)]


def _xtbopt_frame(atoms, energy):
    return (f"{len(atoms)}\n energy: {energy:.7f} gnorm: 0.020000000000 xtb: 6.7.1 (edcfbbe)\n"
            + "".join(f"{el} {x:14.8f} {y:14.8f} {z:14.8f}\n" for el, x, y, z in atoms))


XTBOPT_RINGS = (_xtbopt_frame(RING_CHAIR, -5.07) + _xtbopt_frame(RING_CHAIR, -5.08)
                + _xtbopt_frame(RING_BOAT, -5.085))
```

`WATER_XYZ`, `XTB_OPT_LOG` (3 cycles, `program call … mol.xyz --ohess vtight …`, no namespace) and `XTB_FAIL_LOG` (2 cycles, `--namespace fast`) already exist in `tests/test_monitor.py`.

## Conventions

- Messages and printed lines are the exact strings this plan gives.
- `src/orcamon/build/` follows the core's style: a module docstring saying what it does and why; `from __future__ import annotations`; comments that say why and name the decision (`(D5)`); `BuildError(ValueError)` for every refusal.
- CLI tests use `_orcamon([...])`/`_json([...])` with `["--root", str(root), "--liveness", "mtime", "--no-cache", ...]` on a `tempfile.TemporaryDirectory()` tree, set `XDG_CACHE_HOME`/`XDG_STATE_HOME` to temporary directories for the test's duration and restore them (as `_Tree` does), and pass `--no-focus` unless the test is about focusing.
- Numbers that depend on the force field (bond lengths, fit, contact) are checked by range in tests, never to the digit; counts, indices, formulas, messages and kept coordinates are checked exactly.

---

# Phase 1 — groundwork

### BD1 — the `build` extra (D3)

**Why:** the build needs RDKit, and the core and CLI must stay standard library only.
**Depends on:** none.
**Network:** pypi.org and files.pythonhosted.org, to install RDKit into `.venv` (step 2).
**Files:** `pyproject.toml`, `src/orcamon/build/__init__.py` (new), `CLAUDE.md`, `tests/test_orcamon.py`.

**Do:**
1. `pyproject.toml`: add `build = ["rdkit>=2024.3"]` to `[project.optional-dependencies]`.
2. Run `.venv/bin/pip install -e '.[tui,images,build]'` from the repository root; then `.venv/bin/python -c "import rdkit; print(rdkit.__version__)"` must print a version (2026.3.6 expected).
3. `src/orcamon/build/__init__.py`: a docstring (the build package: RDKit lives here and only here, D3), `class BuildError(ValueError)`, and `def rdkit_version() -> str` importing `rdkit` inside the function and returning `rdkit.__version__`. The package imports nothing outside the standard library at module level.
4. `CLAUDE.md`, the rule "The core and the CLI are standard library only…": its last sentence becomes "numpy, PIL and Textual belong to `tui/`; RDKit belongs to `build/`."
5. Named test changes: in `tests/test_orcamon.py`, `_FORBIDDEN` gains `"rdkit"` (last).
6. Test `test_the_build_extra_is_its_own_package` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `test_the_build_extra_is_its_own_package` passes:
  1. `orcamon.build.rdkit_version()` returns a string starting with `"20"`, and `issubclass(orcamon.build.BuildError, ValueError)`.
- `test_the_core_needs_only_the_standard_library` passes with `"rdkit"` refused.
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 730 `pass` lines; both `0 failure(s)`.

### BD2 — `orcamon new FILE` (D9)

**Why:** the person can only pick atoms on a job, and a structure from a database is a file, not a job; writing a seed input by hand is where a wrong charge or multiplicity comes from.
**Depends on:** BD1.
**Files:** `src/orcamon/core/geometry.py`, `src/orcamon/core/draft.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `geometry.read_molfile(path: Path) -> list | None`: a V2000 molfile's first record: line 4's columns 0–2 are the atom count, then each atom line is x = `line[0:10]`, y = `line[10:20]`, z = `line[20:30]`, element = `line[31:34].strip()`; returns `[(element, x, y, z), ...]`, None when the file cannot be read or does not parse (a `V3000` counts line is not parsed: None).
2. `draft.write_new(atoms, directory, source: str, keywords: str, charge: int, mult: int, stem: str = "job") -> Draft`: refuses an existing directory and a missing parent with `write_draft`'s messages and an empty keywords line with `"the keywords line is empty"`; writes `<stem>.xyz` (`xyz_text(atoms, f"orcamon new: {source}")`) and `<stem>.inp` = `f"# orcamon new: {source}\n{line}\n* xyzfile {charge} {mult} {stem}.xyz\n"`, `line` the keywords prefixed `! ` when they do not start with `!`; returns `Draft(directory, input, geometry, [])`.
3. `cli/__init__.py`: `add("new", "write a new job from a structure file (.xyz, .mol, .sdf), checked and not run", "orcamon new mol.xyz --charge 0 --mult 1 --draft mol", commands.cmd_new)` with a positional `FILE`, `--charge` (int, required), `--mult` (int, required), `--draft DIR` (required), `--keywords LINE` (default `"! XTB Opt"`), `--stem STEM` (default `job`), `--no-focus`, and `_output(p, lines=False)`.
4. `commands.cmd_new(args)`: a FILE whose suffix (lower case) is not `.xyz`, `.mol` or `.sdf` → `_error(f"{args.file}: orcamon new reads .xyz, .mol and .sdf files")`; atoms from `read_xyz` or `read_molfile`, empty or None → `_error(f"no atoms in {args.file}")`; `DraftError` → `_error(str(exc))`; then check and focus exactly as `cmd_derive`'s draft branch does. Text: `f"wrote job {args.draft}: {stem}.inp, {stem}.xyz ({n} atoms)"`, then `_check_lines`, then the `queued for the TUI` line when queued. JSON: `{"source": str(args.file), "draft": {"directory", "input", "geometry", "atoms": n, "check": {"errors": [...], "warnings": [...]}, "focus_queued": bool}}` with the finding dicts as `cmd_derive` writes them. Exit 1 on a check error, else 0.
5. Fixtures: add `WATER_MOL` and `DIOL_XYZ` (§ Facts, verbatim) to `tests/test_monitor.py`.
6. Test `test_new_makes_a_job_from_a_structure_file` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `test_new_makes_a_job_from_a_structure_file` passes (a temporary root; `water.xyz` = `WATER_XYZ`, `water.mol` = `WATER_MOL`, written in the root; `--no-focus` everywhere):
  1. `new water.xyz --charge 0 --mult 1 --draft <root>/w` (FILE given as the absolute path P) exits 0; `w/job.inp` is exactly `f"# orcamon new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n"`; `read_xyz(w/job.xyz)` equals `read_xyz(water.xyz)`.
  2. Its stdout is exactly `f"wrote job {root}/w: job.inp, job.xyz (3 atoms)"` and `"0 error(s), 0 warning(s) · 3 atoms, 10 electrons, charge 0, multiplicity 1"`.
  3. `new water.mol … --draft <root>/m` writes `m/job.xyz` whose atoms equal `WATER_XYZ`'s within 1e-6.
  4. The same command again with `--draft <root>/w` exits 2 with `exists: a draft never goes into an existing directory` in stderr, and `w/job.inp` is unchanged.
  5. `--charge -1 --mult 2 --keywords "B97-3c Opt" --stem water --draft <root>/a` writes `a/water.inp` = `f"# orcamon new: {P}\n! B97-3c Opt\n* xyzfile -1 2 water.xyz\n"`.
  6. `new <root>/notes.txt …` exits 2 with `orcamon new reads .xyz, .mol and .sdf files`, and an empty `empty.xyz` exits 2 with `no atoms in`.
  7. `--json`: exit 0, `doc["draft"]["atoms"] == 3`, `doc["draft"]["check"]["errors"] == []`, `doc["draft"]["focus_queued"] is False`, `set(doc) == {"schema", "source", "draft"}`.
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 737 `pass` lines; both `0 failure(s)`.

---

# Phase 2 — the build

### BD3 — the build algorithm (D4, D5, D6)

**Why:** this is the chemistry the person and the agent rely on; it must be one tested function, the same for a substitution and a bridge.
**Depends on:** BD1, BD2 (the fixtures).
**Files:** `src/orcamon/build/core.py` (new), `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `src/orcamon/build/core.py` (imports `rdkit` and `numpy` at module level — it is only ever imported by `orcamon build`): `@dataclass class Built` with `atoms: list` (`(element, x, y, z)` floats, kept atoms first, D7), `kept: int`, `removed: list[int]` (atoms removed per pick, in pick order), `new_bonds: list[tuple[int, int, float]]`, `fit: float | None`, `contact: tuple[float, int, int]`, `formula: tuple[str, str]`, `charge: tuple[int, int]`, `kept_atoms: list[int]` (the source indices kept, in order).
2. `build(atoms: list, charge: int, picks: list[int], fragment: str, seed: int = 11, conformers: int = 300, placements: int = 10) -> Built`, step for step as § Facts' "The build algorithm", with its exact `BuildError` messages. A pick outside `0..len(atoms)-1` → `BuildError(f"atom {p} is not in the geometry ({len(atoms)} atoms)")`; more than two picks or none → `BuildError("build takes one or two atoms")`.
3. Fixtures: add `BRIDGE` (§ Facts) to `tests/test_monitor.py`.
4. Test `test_build_replaces_the_picked_atoms` in `tests/test_orcamon.py`, at the end of the run list, calling `orcamon.build.core.build` on `read_xyz` of `DIOL_XYZ` (written to a temporary file).

**Acceptance:**
- `test_build_replaces_the_picked_atoms` passes, with § Facts' values on DIOL_XYZ:
  1. `BRIDGE` at `[1, 7]`: `kept == 16`, `removed == [5, 5]`, `len(atoms) == 30`, `formula == ("C8H16O2", "C11H14O5")`, `charge == (0, 0)`, `[(a, b) for a, b, _ in new_bonds] == [(0, 16), (4, 24)]`, every new bond length in 1.40–1.60 Å.
  2. `kept_atoms == [2, 3, 4, 5, 6, 9, 13, 14, 15, 16, 17, 18, 19, 20, 24, 25]` and `atoms[:16]` equals those source atoms exactly.
  3. The product's canonical SMILES (RDKit: the atoms as an XYZ block, `DetermineBonds(charge=0)`, `AssignStereochemistryFrom3D`, `MolToSmiles(RemoveHs(...))`) equals that of `Chem.MolFromSmiles("O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1")`.
  4. `contact[0] >= 1.5` and `0.0 <= fit < 2.0`.
  5. `[*:1]C` at `[10]`: `kept == 25`, `len(atoms) == 29`, `formula == ("C8H16O2", "C9H18O2")`, `[(a, b) for a, b, _ in new_bonds] == [(0, 25)]`, `fit is None`.
  6. `[*:1]C(=O)C` at `[10]`: `formula == ("C8H16O2", "C10H18O3")`, new bond `(0, 25)`, `contact[0] >= 1.5`.
  7. The six refusals in § Facts each raise `BuildError` with exactly that message (the charge case: starting with that text).
  8. `BRIDGE` at `[1, 7]` twice gives identical `atoms`.
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 745 `pass` lines; both `0 failure(s)`.

**If unsure:** if check 3's SMILES differ only in stereo marks, compare after `Chem.RemoveStereochemistry` on both and report it as a deviation with both strings — the kept atoms are copied, so their configuration cannot change; anything else differing is a stop.

### BD4 — `orcamon build` (D2, D3, D7, D8)

**Why:** the agent's one command: a job, the picks, the fragment, and a checked draft shown in the person's TUI.
**Depends on:** BD3.
**Files:** `src/orcamon/core/draft.py`, `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `write_draft` gains `whole_system: bool = True` (False skips the system-size refusal) and `charge: int | None = None` (when given, the `* xyzfile` line's charge); every existing call is unchanged.
2. Parser: `add("build", "replace picked atoms (and what lies beyond them) with a fragment: a substituent or a bridge", "orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged", commands.cmd_build)`, `_job(p)`, `--at` (`nargs="+"`, int, metavar `ATOM`, required, help "one or two atoms to replace, ORCA's 0-based numbers"), `--fragment SMILES` (required, help "the fragment, with [*:1] (and [*:2]) where it bonds"), a required mutually exclusive `-o FILE` / `--draft DIR`, `--no-focus`, `--cycle`, `--step`, `--point`, `_output(p, lines=False)`.
3. `cmd_build(args, job)` (`@_with_job`): with `--draft`, `_orca_only(job, "build --draft")`; `job.input is not None and job.input.multilayer` → `UsageError("build works on a single-layer job; set QMAtoms afterwards with orcamon derive --qm-atoms")`; then `from ..build import core` inside the function, an `ImportError` → `UsageError("orcamon build needs RDKit: pip install 'orcamon[build]'")`; the geometry from `_requested_point`; charge `job.input.charge` (None → `UsageError("the job's charge is not known: build reads bond orders at the job's charge")`); `BuildError` → `UsageError(str(exc))`. `-o FILE`: an existing FILE → `UsageError(f"{file} exists: build never writes over a file")`; write `xyz_text(atoms, note)`. `--draft`: `write_draft(job, atoms, dir, note, whole_system=False, charge=new charge)`, then check and focus as `cmd_derive`. `note = f"{job.label} · {describe_point(point) or 'latest'} · build {fragment} at {' '.join(map(str, picks))}"`.
4. Text output, in order:
   - `f"wrote draft {dir}: {stem}.inp, {stem}.xyz ({n} atoms: {kept} kept, {n - kept} new)"` — or `f"wrote {file} ({n} atoms: {kept} kept, {n - kept} new)"`;
   - `"replaced " + ", ".join(f"atom {p}" + (f" (and {r - 1} beyond it)" if r > 1 else "") for p, r in zip(picks, removed)) + f" with {fragment}"`;
   - `f"formula {before} -> {after}, charge {c0} -> {c1}"`;
   - `"new bonds " + ", ".join(f"{a}-{b} {el_a}-{el_b} {d:.2f} Å" ...)`;
   - with two picks, `f"fit onto the sites {fit:.2f} Å"`;
   - `f"closest new contact {d:.2f} Å ({el_i}{i}-{el_j}{j})"`, then `"warning: a new atom is closer than 1.5 Å to another"` when `d < 1.5`;
   - `f"kept atoms 0-{kept - 1} keep their order; new atoms {kept}-{n - 1}"`;
   - then (draft only) `_check_lines` and the queued line.
5. JSON: `{"job", "point": _point_doc(point), "build": {"picks", "fragment", "atoms": n, "kept": kept, "new": [kept, n - 1], "removed", "formula": [before, after], "charge": [c0, c1], "new_bonds": [{"atoms": [a, b], "distance": round(d, 3)}], "fit": round or null, "contact": {"atoms": [i, j], "distance": round(d, 3)}, "output": path, "check": {...} or null, "focus_queued": bool}}`.
6. Test `test_build_writes_a_checked_draft` in `tests/test_orcamon.py`, at the end of the run list. Its tree: `orcamon new` of DIOL_XYZ into `<root>/diol` (`--charge 0 --mult 1 --no-focus`).

**Acceptance:**
- `test_build_writes_a_checked_draft` passes:
  1. `build diol --at 1 7 --fragment BRIDGE --draft <root>/bridged --no-focus` exits 0, and its lines 1–3 are exactly `f"wrote draft {root}/bridged: job.inp, job.xyz (30 atoms: 16 kept, 14 new)"`, `"replaced atom 1 (and 4 beyond it), atom 7 (and 4 beyond it) with [*:1]C(=O)OCC(=O)COC(=O)[*:2]"`, `"formula C8H16O2 -> C11H14O5, charge 0 -> 0"`; line 4 starts with `"new bonds 0-16 C-C "` and contains `", 4-24 C-C "`; line 5 starts with `"fit onto the sites "`; line 6 starts with `"closest new contact "`; line 7 is `"kept atoms 0-15 keep their order; new atoms 16-29"`; the last line is `"0 error(s), 0 warning(s) · 30 atoms, 120 electrons, charge 0, multiplicity 1"`.
  2. `bridged/job.inp` is exactly `f"# orcamon draft: diol · input geometry, job.xyz · build {BRIDGE} at 1 7\n# orcamon new: {P}\n! XTB Opt\n* xyzfile 0 1 job.xyz\n"` (P the path `new` was given).
  3. `bridged/job.xyz` has 30 atoms, and its first 16 equal DIOL_XYZ's atoms `[2, 3, 4, 5, 6, 9, 13, 14, 15, 16, 17, 18, 19, 20, 24, 25]` within 1e-6.
  4. `--json` with `--draft <root>/b2`: `doc["build"]["atoms"] == 30`, `["kept"] == 16`, `["new"] == [16, 29]`, `["removed"] == [5, 5]`, `["formula"] == ["C8H16O2", "C11H14O5"]`, `[b["atoms"] for b in doc["build"]["new_bonds"]] == [[0, 16], [4, 24]]`.
  5. `--at 10 --fragment '[*:1]C' -o <root>/ether.xyz` exits 0; line 2 is exactly `"replaced atom 10 with [*:1]C"`; no line starts with `"fit onto"`; the file has 29 atoms; running it again exits 2 with `exists: build never writes over a file`.
  6. A multilayer source (`orcamon new`'d DIOL, then its `job.inp` rewritten as `"! QM/XTB B97-3c Opt\n%qmmm QMAtoms {0:9} end end\n* xyzfile 0 1 job.xyz\n"`) exits 2 with `build works on a single-layer job`; `--at 1 7 --fragment '[*:1]C'` exits 2 with `2 atom(s) given: the fragment needs exactly [*:1] and [*:2]`.
  7. In a subprocess where `rdkit` is unimportable (a `sys.meta_path` finder refusing `rdkit`, as `_STDLIB_ONLY_PROBE` does) `orcamon build … -o x.xyz` exits 2 and stderr contains `orcamon build needs RDKit: pip install 'orcamon[build]'`.
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 752 `pass` lines; both `0 failure(s)`.

### BD5 — `view` hands the agent the build command (D2)

**Why:** the person's picks are the build's `--at`; the agent should copy one line, not assemble atom numbers.
**Depends on:** BD4.
**Files:** `src/orcamon/tui/app.py`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`.

**Do:**
1. `tui/app.py`, the view document: a new key `as_build`, None by default; with 1 or 2 picks all inside the shown geometry, `shlex.join(["orcamon", "build", file, "--at", *picks, "--fragment", "FRAGMENT", *args, "--draft", "DIR"])` (`picks` as strings, `args` the same geometry address `as_edit` uses).
2. `cmd_view`: print `f"{'as build':<11}{doc['as_build']}"` right after the `as edit` row when the key is set; a document without it prints no row.
3. Test `test_view_hands_over_a_build` in `tests/test_orcamon.py`, at the end of the run list (the TUI part modelled on `test_the_tui_publishes_an_edit_command`, the view part on the `as_derive` test).

**Acceptance:**
- `test_view_hands_over_a_build` passes:
  1. With two atoms picked in the TUI, the published document's `as_build` is `f"orcamon build {file} --at {i} {j} --fragment FRAGMENT --draft DIR"` (plus any geometry arguments the document's `as_edit` carries), and with one pick it has one atom after `--at`.
  2. `orcamon view` on a written document with `as_build` prints the row `"as build   " + doc["as_build"]` directly after the `as edit` row.
  3. A document without `as_build` prints no `as build` row.
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 755 `pass` lines; both `0 failure(s)`.

---

# Phase 3 — checking the relaxation

### BD6 — an xtb optimisation's geometries (D10)

**Why:** a built molecule is relaxed next, often with standalone xtb, and today `connectivity` cannot compare an xtb optimisation at all.
**Depends on:** BD1.
**Files:** `src/orcamon/core/job.py`, `src/orcamon/core/paths.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `paths.py`: `frames(path: Path) -> list` as the public name of the memoised `_frames` (keep `_frames` as an alias for its callers).
2. `Job.refresh`, right after `update_job(self.state)`, for `state.program == "xtb"` with a log: `_attach_xtb_frames()` — the frames of `state.path / (f"{ns}.xtbopt.log" if ns else "xtbopt.log")` (ns = `state.namespace`); the optimisation points (`p.cycle >= 1`, in their order) get, in turn, frame k's atoms for point k (0-based) while k < the frame count and the point has none; when `state.start_atoms` is empty and there is a frame, `state.start_atoms` = frame 0's atoms. No file, no change. Comment: D10, frame k is cycle k+1, measured.
3. Fixtures: add `RING_CHAIR`, `RING_BOAT`, `_xtbopt_frame` and `XTBOPT_RINGS` (§ Facts) to `tests/test_monitor.py`.
4. Test `test_an_xtb_optimisation_has_geometries` in `tests/test_orcamon.py`, at the end of the run list: `ring/xtb.out` = `XTB_OPT_LOG`, `ring/xtbopt.log` = `XTBOPT_RINGS`; `fast/run.log` = `XTB_FAIL_LOG`, `fast/fast.xtbopt.log` = the first two frames of `XTBOPT_RINGS`.

**Acceptance:**
- `test_an_xtb_optimisation_has_geometries` passes:
  1. `geom ring --cycle 3 --json` exits 0 with the six atoms of `RING_BOAT`, and `--cycle 1` with `RING_CHAIR`'s (within 1e-6).
  2. `connectivity ring` exits 0 and its first line is `"first printed geometry -> cycle 3: no bond formed or broken (6 bonds)"`.
  3. `geom fast --cycle 2 --json` gives `RING_CHAIR`'s atoms (the namespaced file).
- `tests/test_monitor.py`: 490; `tests/test_orcamon.py`: 758 `pass` lines; both `0 failure(s)`.

### BD7 — a ring that lost its chair (D11)

**Why:** after relaxing a built molecule the question is not only "did a bond break" but "did a ring flip out of its chair"; the bond check alone passed every distorted structure the planner measured.
**Depends on:** BD6.
**Files:** `src/orcamon/core/rings.py` (new), `src/orcamon/cli/commands.py`, `tests/test_monitor.py`, `tests/test_orcamon.py`.

**Do:**
1. `core/rings.py` (standard library only): `six_rings(atoms) -> list[tuple[int, ...]]` — every simple cycle of exactly six atoms in `geometry.bonds(atoms)`'s graph, each once, as a tuple in ring order starting at its smallest atom and continuing toward the smaller of that atom's two ring neighbours, sorted; `is_chair(atoms, ring) -> bool` — the six torsions `ring[k], ring[k+1], ring[k+2], ring[k+3]` (indices mod 6), all `abs > 30` and every consecutive pair of opposite sign (D11); `shape_changes(before, after) -> list[tuple[tuple, bool, bool]]` — for each ring of `six_rings(before)` that is also a cycle in `after`'s bond graph, `(ring, is_chair(before), is_chair(after))` when they differ.
2. `cmd_connectivity`: for every change, a text line before the `bonds:` footer: `f"ring {'-'.join(map(str, ring))} ({formula}): {a} -> {b}"` with `formula = selection.formula(before_atoms, ring)` and `a`/`b` `"chair"` or `"not a chair"`; JSON gains `"rings": [{"atoms": list(ring), "before": a, "after": b}, ...]` (`[]` when none).
3. Test `test_a_ring_shape_is_read` in `tests/test_monitor.py`, and test `test_connectivity_names_a_ring_that_left_its_chair` in `tests/test_orcamon.py` on BD6's `ring` tree, each at the end of its run list.

**Acceptance:**
- `test_a_ring_shape_is_read` passes:
  1. `six_rings(RING_CHAIR) == [(0, 1, 2, 3, 4, 5)]` and `is_chair(RING_CHAIR, (0, 1, 2, 3, 4, 5)) is True`.
  2. `is_chair(RING_BOAT, (0, 1, 2, 3, 4, 5)) is False`.
  3. `shape_changes(RING_CHAIR, RING_BOAT) == [((0, 1, 2, 3, 4, 5), True, False)]` and `shape_changes(RING_CHAIR, RING_CHAIR) == []`.
- `test_connectivity_names_a_ring_that_left_its_chair` passes:
  1. `connectivity ring`'s text holds `"ring 0-1-2-3-4-5 (C6): chair -> not a chair"` as its second-to-last line.
  2. `--json` has `doc["rings"] == [{"atoms": [0, 1, 2, 3, 4, 5], "before": "chair", "after": "not a chair"}]`.
- Every existing `connectivity` test passes unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 760 `pass` lines; both `0 failure(s)`.

---

# Phase 4 — documentation and the person's try-out

### BD8 — README and the shipped skill

**Why:** a person and an agent must know the workflow and its split of work (D2), and the agent must never invent a fragment or write geometry code.
**Depends on:** BD5, BD7.
**Files:** `README.md`, `src/orcamon/SKILL.md`, `tests/test_orcamon.py`.

**Do:**
1. README: a section `## Building a molecule` after `## Selecting groups of atoms`: `orcamon new` (D9, from a database structure: take coordinates from a measured structure for macrocycles and sugars, not from a SMILES), the person's picks and D4's rule with one substitution and one bridge example (generic molecules), the `as build` line, what `build` prints (D7), the `[build]` extra, D8, and the check after a relaxation (`connectivity`: bonds, bond orders, ring shapes; D10, D11). Add `build` to the Install extras table. Add `### orcamon new` and `### orcamon build` to the command reference with their `--help` pasted at `COLUMNS=90`, and update the pasted `connectivity` help if it changed.
2. `SKILL.md`: a paragraph on building: the person picks the atoms and names the fragment; run `orcamon view`, fill the `as build` line's FRAGMENT with exactly the fragment the person gave (ask when they did not give one as SMILES with `[*:1]`/`[*:2]`; never invent one) and DIR; relay the printed lines; run nothing else until they say so; after a run, `orcamon connectivity` reads bonds and ring shapes. Name `orcamon new` and `orcamon build` in prose. No fenced `orcamon` line.
3. Test `test_the_docs_describe_building` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `test_the_docs_describe_building` passes:
  1. `README.md` contains `"## Building a molecule"`, `"orcamon[build]"` and `"### \`orcamon build\`"`.
  2. `skill.full_text(build_parser())` contains `"orcamon build"`, `"orcamon new"` and `"[*:1]"`.
- `test_the_skill_names_every_command`, `test_the_skill_examples_run`, `test_the_skill_is_general` and `test_the_skill_reference_matches_the_parser` pass.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 762 `pass` lines; both `0 failure(s)`.

### BD9 — the person builds the bridged α-cyclodextrin `[HUMAN-GATE]`

**Why:** only the person can judge whether picking in the TUI and handing over to the agent works, and whether the built molecule looks right.
**Depends on:** BD8.
**Gate:** Give the person these steps, run from `/home/madsr2d2/dev/orcamon` in a directory of their choosing (DIR):
1. `.venv/bin/orcamon new docs/plans/data/alpha_cd_5MTU.xyz --charge 0 --mult 1 --draft DIR/acd`
2. In `orcamon tui DIR`, pick two C6 atoms (the CH2 carbons outside the glucose rings) of glucose units on opposite sides of the ring (in this file, atoms 5 and 38), and ask the agent to bridge them with `[*:1]C(=O)OCC(=O)COC(=O)[*:2]`.
3. The agent runs `orcamon view`'s `as build` line with that fragment and `--draft DIR/acd_bridged`, and relays the output (expected: 130 atoms, 116 kept, C36H60O30 → C39H58O33).
4. If they want, they start the relaxation (`orcamon run DIR/acd_bridged`, the `! XTB Opt` job) and check it with `orcamon connectivity`.

Then ask:
1. Was picking the two atoms and handing over to the agent natural? Default: yes.
2. Does the built bridge look right in the TUI? Default: yes.
3. After a relaxation, did `connectivity` report what you expected (no bond changes, every glucose a chair)? Default: yes, or not run.
4. Anything else? Default: nothing.
Every non-default answer goes into the progress file's Backlog; nothing is built in this task.
**Files:** `docs/plans/PLAN_ORCAMON_BUILD_PROGRESS.md` (the Gates section only).

**Do:**
1. Print for the person what changed (one line per phase), the four steps and the four questions with their defaults.
2. Record the answers under `## Gates`, and every non-default answer under `## Backlog`.

**Acceptance:**
- The progress file's `## Gates` holds the four answers.
- No file other than the progress file changed.

---

## Out of scope

1. Fetching or preparing a database structure inside orcamon (choosing an alternate location, assigning bond orders from a PubChem template, adding hydrogens); `new` takes a prepared file.
2. A multilayer source with its QMAtoms remapped (D8).
3. Fragments with more than two attachment points, replacing a ring atom, and changing a bond order in place (oxidising a CH2 to C=O is done here by replacing the group with a fragment that holds the C=O).
4. Running xtb or CREST from orcamon, and a constraint file for the kept atoms.
5. A ring-shape check beyond six-membered chairs (five-membered envelopes, macrocycle collapse).
6. A TUI key that runs `build` itself.

## Progress template

```markdown
# orcamon — build a molecule from picked atoms — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BD1 the build extra | TODO | | | |
| BD2 orcamon new | TODO | | | |
| BD3 the build algorithm | TODO | | | |
| BD4 orcamon build | TODO | | | |
| BD5 view's as build | TODO | | | |
| BD6 xtb optimisation geometries | TODO | | | |
| BD7 ring shapes in connectivity | TODO | | | |
| BD8 README and skill | TODO | | | |
| BD9 the person builds it | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 490 pass, 0 failure(s) | 729 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
