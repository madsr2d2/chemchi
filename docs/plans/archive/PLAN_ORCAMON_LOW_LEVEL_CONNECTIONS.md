# orcamon — draw multilayer connection atoms at the low level (LL1)

**Written:** 2026-10-03. **Verified against:** `master` at `de4115e` (the geometry-first run; 316 and 416 `pass`, 0 failures. `raster.py`'s boundary-ball block, its test and the README sentence were read at this commit).
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_LOW_LEVEL_CONNECTIONS_PROGRESS.md` (template at the end).

In a multilayer (QM/MM, QM/XTB, ONIOM) job orcamon gets only ORCA's high-level `QM1 Subsystem` set; every other atom is the low-level ("environment") layer, drawn as thin desaturated sticks. The one exception is a visible environment atom bonded to a visible QM atom — the connection atom at the QM1/QM2 boundary — which in CPK gets a small extra sphere (the "boundary ball"). The person asked for those atoms to be drawn as the low level, in every representation, with no special sphere. **The goal a deviation must still meet:** a connection atom draws exactly like every other environment atom (thin desaturated sticks, no sphere) in `cpk`, `vdw` and `wireframe`, and every existing command, JSON document and test passes except the one test this plan names.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser, renderer and core tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ll/xdg XDG_STATE_HOME=/tmp/orcamon_ll/state .venv/bin/python tests/test_monitor.py` | 316 `pass` lines, last line `0 failure(s)` | ~2 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_ll/xdg XDG_STATE_HOME=/tmp/orcamon_ll/state .venv/bin/python tests/test_orcamon.py` | 416 `pass` lines, last line `0 failure(s)` | ~70 s; give the bash call a timeout of at least 300000 ms |

Create the scratch directories first: `mkdir -p /tmp/orcamon_ll/xdg /tmp/orcamon_ll/state`. Count `pass` lines by piping either command into `grep -c '^  pass'`. Every task runs both commands and states the counts it must end at.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A renamed test must be renamed in that list too; a test not in the list never runs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- an existing test fails and the fix would mean changing its assertion, expected value or setup beyond LL1's "Named test changes";
- `orcamon show`'s text or any `--json` key set changes;
- the working tree has changes not made by this plan's task.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never touch `/home/madsr2d2/masterThesis`**. Every test builds a synthetic tree.
- **Never start ORCA**, real or fake, and never signal a process.
- Never let a test or a manual command read or write the person's own state or cache: TUI tests set `HERDR_ENV=0`; every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_ll/xdg` and `XDG_STATE_HOME=/tmp/orcamon_ll/state`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value or setup beyond LL1's "Named test changes".
- Never define the same top-level name in both test files.
- Never add a dependency; `core` and `cli` stay standard library only at module level.
- Never change `orcamon show` (`report_lines`, `render_plain`, `render_markup`), `REPORT_SCHEMA`, `steer.STEER_SCHEMA` or any `--json` key set.
- Never put a project's paths, job names or chemistry into the package or the shipped skill, and never add a fenced block with an `orcamon …` line to `src/orcamon/SKILL.md`.

## Scope

**In scope:** removing the CPK boundary ball from the pixel renderer (its constant, its drawing block and its comment); rewriting the one test that pins it into a guard for the new low-level rendering; the README sentence that names it.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | A connection atom (a visible non-QM atom bonded to a visible QM atom) is drawn as the low-level layer like every other environment atom, in every representation: the CPK boundary ball goes. The lower layer is everything outside ORCA's QM1 set, so QM2 and MM share it. | user, 2026-10-03 |
| D2 | The existing test `test_boundary_host_atoms_get_a_ball` is rewritten, not deleted, keeping 3 checks that guard the new behaviour. | user, 2026-10-03 |
| D3 | Commits go straight to `master`, one per task. The plan is committed by itself before the run; the orchestrator starts the progress file. | user, 2026-10-03 |

## Facts (verified 2026-10-03)

**Environment.** `/home/madsr2d2/dev/orcamon`, `.venv/bin/python` (Python 3.12.3), numpy and PIL for the pixel path. Suites: `tests/test_monitor.py` 316 `pass`, `tests/test_orcamon.py` 416 `pass`, both 0 failures at `de4115e`.

**The layers.** `core/parser.py` reads ORCA's one `QM1 Subsystem ...` line (and its digit continuations) into `state.qm_atom_indices`, 0-based indices within the full system; a job with a non-empty proper subset is multilayer and every other atom is the environment (`tui/raster.py`'s `is_qm`). The renderer always draws environment bonds as thin desaturated sticks: `ENV_BOND_RADIUS = 0.06` Å, colour `_desaturate(_rgb(element))`, in `_draw_geometry`. QM–QM bonds are thicker and coloured; QM atoms get spheres via `_atom_radius`.

**The boundary ball** (`tui/raster.py`, the only special connection-atom rendering):
- line 47: `BOUNDARY_BALL_SCALE = 0.6             # a host atom bonded to the QM region: this fraction of its CPK ball`
- comment lines 322–329, starting `# The environment never gets a full ball: …` and ending `# … rather than an atom in front of it.`
- lines 330–344: `if representation == "cpk" and not all(is_qm):` builds the set of visible non-QM atoms with a visible QM bond partner and draws each with `_draw_sphere(env.zbuf, env.color, env.owner, sx[i], sy[i], depth[i], BOUNDARY_BALL_SCALE * BALL_SCALE * VDW_RADII.get(element, DEFAULT_VDW_RADIUS), scale, _desaturate(_rgb(element)), i)`.
It fires only in `cpk`; `vdw` and `wireframe` already draw no boundary ball. `BOUNDARY_BALL_SCALE` is referenced nowhere else (checked across `src/` and `tests/`).

**The test** (`tests/test_monitor.py`): `test_boundary_host_atoms_get_a_ball()` at lines 1176–1208, registered at line 3056 in the `__main__` list. Fixture `[("O", 0.0, 0.0, 0.0), ("C", 1.4, 0.0, 0.0), ("C", 2.8, 0.0, 0.0)]`, `qm_atom_indices={0}`, `View(elev=90, azim=-90, fog=False, show_labels=False)`, `size_px=(400, 400)`. Its `column_rows(image, i)` counts pixels in the column at atom `i`'s projected x whose summed channel distance from 30 exceeds 6. Today: CPK atom 1 = 57–65 rows (the ball), CPK atom 2 = 11–15, wireframe atom 1 = 11–15. No other test renders a multilayer job's pixels; the pixel-pane TUI tests use `water`/`pair` (non-multilayer) and the `snapshot` tests only check the PNG's presence and shape.

**Hand-derived values after D1.** Frame: mean x = 1.4, radius = 1.4, extent = radius + 0.5 = 1.9, `scale = 400 / (2·1.9) = 105.26` px/Å. An environment stick of radius 0.06 Å is `0.06 · 105.26 = 6.3` px, so a column through its axis spans `2 · 6.3 ≈ 13` rows. With the ball gone, atom 1 (the connection atom) and atom 2 are both the same thin environment stick: each column reads 13 rows in CPK and wireframe. (The QM oxygen's own ball is at x 0 and does not reach either column.)

**README** lines 160–162: ``… wider the larger the depth gap, environment atoms bonded to the QM region are drawn as small balls in CPK, and `x` shows the QM region through the environment.``

## Conventions

- Test checks use the project's `check(label, condition, detail)` and register in the `__main__` list; the renderer tests live in `tests/test_monitor.py`.
- Tolerance: the boundary test uses the existing `11 <= rows <= 15` band (measured 13) and a `<= 2` difference between the two host columns.
- Comments say why and name the decision (`(D1)`), in the surrounding style.
- No new dependency; the pixel path keeps numpy and PIL.

---

# Phase 1 — the low-level connection atom

### LL1 — a connection atom is drawn at the low level (D1, D2)

**Why:** the CPK boundary ball puts a small sphere on the connection atom at a QM1/QM2 boundary; the person wants those atoms drawn as the low level, in wireframe, with no special sphere.
**Depends on:** none.
**Files:** `src/orcamon/tui/raster.py`, `tests/test_monitor.py`, `README.md`.

**Do:**
1. `src/orcamon/tui/raster.py`: delete the constant line `BOUNDARY_BALL_SCALE = 0.6 …`; delete the boundary-ball block (the `if representation == "cpk" and not all(is_qm):` through the `for i in sorted(boundary):` loop, lines 330–344). Replace the comment lines 322–329 with:
   ```
   # The environment never gets a ball: on vdW the host would bury the QM
   # region the pane exists to show, and on the other representations its
   # thin desaturated sticks are what marks it as the lower layer. This holds
   # for a host atom bonded to the QM region too (D1): the connection atom at
   # a multilayer boundary is drawn as the low level, like every other
   # environment atom, with no special sphere.
   ```
   Change nothing else in `_draw_geometry`: `env` is still drawn for environment bonds and `qm` for QM spheres.
2. `tests/test_monitor.py`, named test change: replace the function `test_boundary_host_atoms_get_a_ball()` and its body (lines 1176–1208) with `test_a_connection_atom_is_drawn_at_the_low_level()` below, and rename its line in the `__main__` list (line 3056) from `test_boundary_host_atoms_get_a_ball()` to `test_a_connection_atom_is_drawn_at_the_low_level()`:
   ```python
   def test_a_connection_atom_is_drawn_at_the_low_level():
       print("\na host atom bonded to the QM region is drawn at the low level (LL1)")
       import numpy as np
       from orcamon.core.geometry import View
       from orcamon.tui import raster

       # A QM oxygen with two host carbons along +x at 1.4 A spacing. The eye
       # is on +z (elev=90, azim=-90), so x runs to the screen's right. Atom 1
       # is bonded to the QM atom, so it is the connection atom; atom 2 is one
       # bond further out. The framing sphere's mean x is 1.4 and its extent
       # is 1.4 + 0.5 = 1.9, so scale = 400 / 3.8 = 105.26 px/A. An
       # environment stick of radius ENV_BOND_RADIUS = 0.06 A is 6.3 px, so
       # its cross-section is 2 * 6.3 = 13 rows. Before D1 atom 1 was a CPK
       # boundary ball of 61 rows; now both host atoms are the same thin stick.
       atoms = [("O", 0.0, 0.0, 0.0), ("C", 1.4, 0.0, 0.0), ("C", 2.8, 0.0, 0.0)]
       view = View(elev=90, azim=-90, fog=False, show_labels=False)
       sx, _sy, _depth, _scale = raster.project(atoms, view, (400, 400))

       def column_rows(image, i):
           column = np.asarray(image, float)[:, int(round(sx[i]))]
           return int((abs(column - 30.0).sum(axis=1) > 6).sum())

       cpk = raster.render(atoms, view, qm_atom_indices={0}, size_px=(400, 400))
       check("the connection carbon keeps only the environment stick end: 13 rows",
             11 <= column_rows(cpk, 1) <= 15, f"{column_rows(cpk, 1)}")
       check("and matches the carbon one bond further out: the same stick",
             abs(column_rows(cpk, 1) - column_rows(cpk, 2)) <= 2,
             f"{column_rows(cpk, 1)} vs {column_rows(cpk, 2)}")
       wire = raster.render(atoms, View(elev=90, azim=-90, representation="wireframe",
                                        fog=False, show_labels=False),
                            qm_atom_indices={0}, size_px=(400, 400))
       check("wireframe draws it the same: 13 rows",
             11 <= column_rows(wire, 1) <= 15, f"{column_rows(wire, 1)}")
   ```
3. `README.md`: in the Geometry bullet, replace ``… wider the larger the depth gap, environment atoms bonded to the QM region are drawn as small balls in CPK, and `x` shows the QM region through the environment.`` with ``… wider the larger the depth gap, and `x` shows the QM region through the environment.`` (the connection atom is no longer singled out).
4. Run both suites.

**If unsure:** if the two host columns differ by more than 2 rows after removing the block, stop and report the measured values — do not widen the tolerance. If `BOUNDARY_BALL_SCALE` is still referenced anywhere, stop and report the reference rather than deleting the constant.

**Acceptance:**
- `grep -rn "BOUNDARY_BALL\|boundary ball\|boundary balls\|small balls in CPK" src/ tests/ README.md` finds nothing.
- `test_a_connection_atom_is_drawn_at_the_low_level` passes its 3 checks (measured 13, a difference ≤ 2, 13); the diff removes the `BOUNDARY_BALL_SCALE` line and the CPK boundary block and adds no rendering branch; the other renderer tests (`test_host_fog_keeps_near_host_bright`, `test_halos_widen_with_the_depth_gap`, `test_see_through_shows_the_guest_behind_the_host`, `test_the_renderer_is_fast_enough`) pass unchanged.
- `tests/test_monitor.py`: 316 `pass` lines; `tests/test_orcamon.py`: 416 `pass` lines; both `0 failure(s)`.

---

## Out of scope

1. Any change to how the low-level layer is parsed or split beyond ORCA's QM1 set (QM2 and MM stay one environment layer).
2. Any new colour, ring or style for connection atoms; they are ordinary environment atoms.
3. Any `orcamon snapshot` or `--region` flag change; it uses the same renderer and follows automatically.
4. Any change to see-through (`x`), fog, halos or the QM-layer drawing.
5. Editing historical plans (`docs/plans/PLAN_ORCAMON_DEPTH_CUES*.md`, `PLAN_ORCAMON_SEE_THROUGH_GHOST.md`) that describe the removed ball.

## Progress template

```markdown
# orcamon — draw multilayer connection atoms at the low level — Progress

Plan: `docs/plans/PLAN_ORCAMON_LOW_LEVEL_CONNECTIONS.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| LL1 a connection atom is drawn at the low level | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor.py | test_orcamon.py |
|---|---|---|
| baseline | 316 pass, 0 failure(s) | 416 pass, 0 failure(s) |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
