# orcamon — fixes from the build run review (BF1–BF4)

**Written:** 2026-10-05. **Verified against:** `master` at `97a8d18` (the build run, `PLAN_ORCAMON_BUILD.md`, complete). Tree clean; both suites re-run there: 493 and 762 passes, 0 failures. Every defect below was reproduced at that commit; the reproductions are quoted in § Facts.
**Branch:** `master` (the agents commit straight to `master`, per `CLAUDE.md`).
**Progress file:** `docs/plans/PLAN_ORCAMON_BUILD_FIXES_PROGRESS.md` (template at the end).

The review of the build run found two defects and two gaps:
- an xtb optimisation that grows between refreshes gets the wrong geometries, so `connectivity` can report "no bond formed or broken" by comparing the start geometry with itself;
- `build` accepts a picked atom joined to its anchor by a double bond and writes a geometry whose hydrogen count disagrees with the formula it reports;
- BD3's test compares the product without stereochemistry, because the plan's expected SMILES was the wrong diastereomer;
- a new file under `src/orcamon/build/` is git-ignored, and `new`/`build` are not refused on a remote root.

**The goal a deviation must still meet:** each defect's reproduction in § Facts now gives the correct answer under a test, and every existing test passes unchanged except BD3's named stereo check.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bf/xdg XDG_STATE_HOME=/tmp/orcamon_bf/state XDG_CONFIG_HOME=/tmp/orcamon_bf/cfg .venv/bin/python tests/test_monitor.py` | 493 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI, build and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_bf/xdg XDG_STATE_HOME=/tmp/orcamon_bf/state XDG_CONFIG_HOME=/tmp/orcamon_bf/cfg .venv/bin/python tests/test_orcamon.py` | 762 `pass` lines, last line `0 failure(s)` | ~140 s; give the bash call a timeout of at least 400000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_bf/xdg /tmp/orcamon_bf/state /tmp/orcamon_bf/cfg`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at. A new test function goes at the end of its file's run list (`if __name__ == "__main__":`) or it never runs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a reproduction in § Facts does not reproduce before the fix, or still fails after it as written;
- an existing test fails and the fix would mean changing its assertion, expected value, tolerance or setup beyond the task's "Named test changes";
- any `--json` document or `orcamon show` text changes;
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never read, list or touch `/home/madsr2d2/masterThesis`**; tests build synthetic trees.
- **Never start ORCA, xtb or CREST**, and never signal a process.
- Never import `rdkit` or `numpy` at module level in `src/orcamon/core/` or `src/orcamon/cli/`.
- Every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_bf/xdg`, `XDG_STATE_HOME=/tmp/orcamon_bf/state` and `XDG_CONFIG_HOME=/tmp/orcamon_bf/cfg`; anything that starts the TUI sets `HERDR_ENV=0`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path. Never push.
- Never change an existing test's assertion, expected value, tolerance or setup beyond the task's "Named test changes".
- Never define the same top-level name in both test files.
- Never change `REPORT_SCHEMA` or `steer.STEER_SCHEMA`.

## Scope

**In scope:** the xtb frame assignment; the single-bond rule in `build`; BD3's stereo check and the build plan's wrong SMILES; `.gitignore`'s `build/` pattern; `new` and `build` on a remote root.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | An xtb optimisation's frame for cycle c is frame c − 1 of its `xtbopt.log` (the build plan's D10), assigned by the cycle number, never by counting assignments, so a refresh after more cycles, and a state restored from the cache, give each cycle its own frame. | planner (review), 2026-10-05 |
| D2 | `build` replaces an atom only across a single bond, because a fragment always attaches by one single bond. A pick joined to its anchor by any other bond is refused, after the existing part-size refusal. | planner (review), 2026-10-05 |
| D3 | The bridged DIOL product is the meso diester `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1` (InChI stereo layer `t7-,8+`, the same as the cis source's), and BD3's check compares stereo-aware SMILES exactly. The build plan's `[C@H]…[C@@H]` string was the trans diastereomer; the planner's reference printed SMILES without assigning stereo from 3D. | planner (review), 2026-10-05 |
| D4 | `new` and `build` write files, so they join `derive` and `edit` in refusing a remote root. `.gitignore` ignores only the root's `build/` directory. | planner (review), 2026-10-05 |
| D5 | The user asked for this as a small plan for the agents. | user, 2026-10-05 |

## Facts (verified 2026-10-05)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3, RDKit 2026.3.6 from the `build` extra).

**Defect 1: xtb frames by count** (`src/orcamon/core/job.py`, `Job._attach_xtb_frames`, ≈lines 132–153). The loop is `k = 0; for point in self.state.points: if point.cycle >= 1 and k < len(geo_frames) and not point.atoms: point.atoms = geo_frames[k][1]; k += 1`. Reproduction, measured:
1. In a temporary dir, write `xtb.out` = `XTB_OPT_LOG[:cut]` with `cut = XTB_OPT_LOG.index("........................................................................\n.............................. CYCLE    3")` (cycles 1–2), and `xtbopt.log` = `_xtbopt_frame(RING_CHAIR, -5.07) + _xtbopt_frame(RING_CHAIR, -5.08)`.
2. `job = Job(d, "xtb", d, program="xtb", log="xtb.out")`; `job.refresh(Liveness(True, "process"))` gives points `[(1, 6 atoms), (2, 6 atoms)]`.
3. Append `XTB_OPT_LOG[cut:]` to `xtb.out` and `_xtbopt_frame(RING_BOAT, -5.085)` to `xtbopt.log`; `job.refresh(Liveness(False, "process"))`.

Cycle 3's atoms are then RING_CHAIR (frame 0), not RING_BOAT (frame 2). The fixtures are in `tests/test_monitor.py`: `XTB_OPT_LOG`, `RING_CHAIR`, `RING_BOAT`, `_xtbopt_frame`. `Job` is `orcamon.core.job.Job` and `Liveness` is `orcamon.core.liveness.Liveness`. The CLI's cache (`_load_ref`: `cache.restore`, then `refresh`, then `cache.save`) restores points that already have atoms in the same way. `test_an_xtb_optimisation_has_geometries` (`tests/test_orcamon.py` ≈line 9365) reads a finished log in one refresh and does not see it.

**Defect 2: a double-bonded pick** (`src/orcamon/build/core.py`, `_picked_parts`). It checks ring bonds, part size, a replaced anchor and overlap, but never the bond type. Reproduction, measured:
- `b = build(read_xyz(<DIOL_XYZ file>), 0, [1, 7], BRIDGE)`, then `build(b.atoms, 0, [17], "[*:1]C")`.
- It is not refused: `formula == ("C11H14O5", "C12H18O4")`, but the written atoms hold 17 H (33 atoms), and RDKit warns `Molecule does not have explicit Hs` during MMFF.

In `b`, atoms 16–25 are BRIDGE's heavy atoms in SMILES order: 16 C(=O), **17 its O**, 18 O, 19 CH2, 20 C(=O), 21 its O, 22 CH2, 23 O, 24 C(=O), 25 its O. Bond 16=17 is double.

**Gap 3: BD3's check** (`tests/test_orcamon.py` ≈lines 9071–9084, in `test_build_replaces_the_picked_atoms`). It builds the product's SMILES with `AssignStereochemistryFrom3D` and checks `smiles == Chem.MolToSmiles(expected) or flat == …(isomericSmiles=False)`, with `expected = Chem.MolFromSmiles("O=C1COC(=O)[C@H]2CCC[C@@H](C2)C(=O)OC1")`. Measured with RDKit 2026.3.6:
- The DIOL source is `OC[C@@H]1CCC[C@H](CO)C1` (InChI stereo `t7-,8+`).
- The built product is `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1` (`t7-,8+`, meso: it equals its mirror image).
- The plan's string is a chiral diastereomer (`t7-,8-/m0/s1`).

`docs/plans/PLAN_ORCAMON_BUILD.md` quotes the wrong string twice: in § Facts ("product canonical SMILES …") and in BD3's acceptance item 3.

**Gap 4.** `.gitignore` line 2 is `build/`, which matches `src/orcamon/build/` (its two files were added with `git add -f`). `cli/commands.py` line 53 has `REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean", "files"})`, and `attach_remote` refuses those before any ssh. Measured:
- `orcamon --root nohost:/tmp/x derive foo --draft D` exits 2 with ``orcamon: `orcamon derive` works only on a local root for now: nohost:/tmp/x is a mirror of another machine`` and no ssh attempt.
- `build` and `new` with that root try ssh instead (`cannot reach nohost over ssh: …`).

## Conventions

- Messages are the exact strings this plan gives.
- New tests follow the build tests' style in `tests/test_orcamon.py`: a `tempfile.TemporaryDirectory()` tree, fixtures imported from `test_monitor`, and `XDG_CACHE_HOME` set to a temporary directory and restored when a test uses the cache.
- Comments say why and name the decision (`(D1)`).

---

# Phase 1 — fixes

### BF1 — an xtb optimisation's frames by cycle (D1)

**Why:** § Facts, defect 1. A running or cached xtb optimisation shows the start geometry as its latest, and `connectivity` misses any change.
**Depends on:** none.
**Files:** `src/orcamon/core/job.py`, `tests/test_orcamon.py`.

**Do:**
1. `Job._attach_xtb_frames`: for every point with `cycle >= 1`, no atoms, and `cycle - 1 < len(geo_frames)`, set `point.atoms = geo_frames[point.cycle - 1][1]`. Drop the counter. Keep the `start_atoms` line and the no-file return. Docstring: frame c − 1 is cycle c, by number, so a later refresh or a restored cache gives each cycle its own frame (D1).
2. Test `test_an_xtb_optimisation_keeps_its_frames_as_it_grows` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `test_an_xtb_optimisation_keeps_its_frames_as_it_grows` passes:
  1. § Facts' reproduction (steps 1–3, `Job` directly): after the second refresh, cycle 3's atoms equal `RING_BOAT` and cycle 1's equal `RING_CHAIR`, coordinates within 1e-6.
  2. The same growth through the CLI, with the cache on. Write step 1's files in `<root>/ring`. Run `orcamon --root <root> --liveness mtime show ring` (which saves the cache). Append step 3's text to both files. Then `connectivity ring --json` (without `--no-cache`) gives `rings == [{"atoms": [0, 1, 2, 3, 4, 5], "before": "chair", "after": "not a chair"}]`.
- `test_an_xtb_optimisation_has_geometries` and `test_connectivity_names_a_ring_that_left_its_chair` pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 764 `pass` lines; both `0 failure(s)`.

### BF2 — `build` replaces only across a single bond (D2)

**Why:** § Facts, defect 2. A double-bonded pick gives a geometry with a missing hydrogen and a formula that does not match it.
**Depends on:** none.
**Files:** `src/orcamon/build/core.py`, `tests/test_orcamon.py`.

**Do:**
1. `_picked_parts`: after the part-size refusal for a pick, read `bond = source.GetBondBetweenAtoms(picked, anchor)`. When `bond.GetBondType() != Chem.BondType.SINGLE`, `raise BuildError(f"atom {picked} is joined to atom {anchor} by a {name} bond: build replaces an atom only across a single bond")`, where `name = str(bond.GetBondType()).lower()` (`double`, `triple`, `aromatic`). Update the docstring's refusal order: ring-only, part size, bond type, replaced anchor, overlap.
2. Test `test_build_replaces_only_across_a_single_bond` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `test_build_replaces_only_across_a_single_bond` passes:
  1. With `b = build(<DIOL_XYZ atoms>, 0, [1, 7], BRIDGE)`, `build(b.atoms, 0, [17], "[*:1]C")` raises `BuildError` with exactly `atom 17 is joined to atom 16 by a double bond: build replaces an atom only across a single bond`.
- `test_build_replaces_the_picked_atoms` (its six refusals included) and `test_build_writes_a_checked_draft` pass unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 765 `pass` lines; both `0 failure(s)`.

### BF3 — BD3 checks the product's stereochemistry (D3)

**Why:** § Facts, gap 3. The check falls back to comparing without stereo, so a build that inverted a centre would pass.
**Depends on:** none.
**Files:** `tests/test_orcamon.py`, `docs/plans/PLAN_ORCAMON_BUILD.md`.

**Do:**
1. Named test change in `test_build_replaces_the_picked_atoms`:
   - `expected` becomes `Chem.MolFromSmiles("O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1")`;
   - the check is `smiles == Chem.MolToSmiles(expected)` alone, with the `flat` variable and the `or` branch removed;
   - its label becomes `"the product is the meso diester: the kept ring keeps its cis configuration"`.
2. `docs/plans/PLAN_ORCAMON_BUILD.md`: in § Facts and in BD3's acceptance item 3, replace `O=C1COC(=O)[C@H]2CCC[C@@H](C2)C(=O)OC1` with `O=C1COC(=O)[C@@H]2CCC[C@@H](C2)C(=O)OC1`, adding `(the meso diester; corrected by PLAN_ORCAMON_BUILD_FIXES.md BF3)` after the first.

**Acceptance:**
- `grep -c "isomericSmiles=False" tests/test_orcamon.py` prints `0` (both uses were in this check).
- `grep -c "\[C@H\]2CCC" docs/plans/PLAN_ORCAMON_BUILD.md tests/test_orcamon.py` finds 0 in each file.
- `test_build_replaces_the_picked_atoms` passes with the same number of checks.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 765 `pass` lines; both `0 failure(s)`.

### BF4 — the build package is tracked; `new` and `build` refuse a remote root (D4)

**Why:** § Facts, gap 4.
**Depends on:** none.
**Files:** `.gitignore`, `src/orcamon/cli/commands.py`, `tests/test_orcamon.py`, `README.md`.

**Do:**
1. `.gitignore`: change the line `build/` to `/build/`.
2. `REMOTE_REFUSED` gains `"new"` and `"build"`.
3. README, the paragraph starting `**Read-only for now.**` in `## Jobs on another machine` (≈line 317), which lists the commands refused on a remote root: add `orcamon new` and `orcamon build` to its list.
4. Test `test_new_and_build_refuse_a_remote_root` in `tests/test_orcamon.py`, at the end of the run list.

**Acceptance:**
- `touch src/orcamon/build/_probe.py && git check-ignore -q src/orcamon/build/_probe.py; echo $?; rm src/orcamon/build/_probe.py` prints `1` (not ignored), and `git check-ignore -q build/x; echo $?` prints `0` (the root's `build/` is still ignored).
- `test_new_and_build_refuse_a_remote_root` passes:
  1. `orcamon --root nohost:/tmp/x build foo --at 1 --fragment '[*:1]C' -o <tmp>/b.xyz` and `orcamon --root nohost:/tmp/x new <tmp>/w.xyz --charge 0 --mult 1 --draft <tmp>/n` each exit 2, with ``works only on a local root`` and without `cannot reach` in stderr, and neither `<tmp>/b.xyz` nor `<tmp>/n` exists.
- `test_commands_answer_on_a_remote_root` passes unchanged.
- `tests/test_monitor.py`: 493; `tests/test_orcamon.py`: 766 `pass` lines; both `0 failure(s)`.

---

## Out of scope

1. `read_molfile` accepting a short atom line.
2. A test of a build that changes the charge.
3. Narrowing `except ImportError` around the build import.
4. A test comparing README `--help` blocks with the live parser.
5. The person's `! XTB Opt` relaxation of the bridged α-cyclodextrin.

## Progress template

```markdown
# orcamon — fixes from the build run review — Progress

Plan: `docs/plans/PLAN_ORCAMON_BUILD_FIXES.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| BF1 xtb frames by cycle | TODO | | | |
| BF2 single-bond picks | TODO | | | |
| BF3 BD3 checks stereo | TODO | | | |
| BF4 gitignore, remote refusal | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 493 pass, 0 failure(s) | 762 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
