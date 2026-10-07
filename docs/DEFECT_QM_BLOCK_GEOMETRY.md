# orcamon defect — a QM-only coordinate block is drawn as the whole geometry

**Found:** 2026-10-07 by the person, watching a `! QM/XTB` single-point
conformer campaign.
**Verified against:** `master` at `58c64d9` (orcamon installed editable from
`/home/madsr2d2/dev/orcamon`; `.venv/bin/python` is Python 3.12.3). Suite
baseline there: `tests/test_monitor.py` **527** `pass`, `tests/test_orcamon.py`
**871** `pass`, both `0 failure(s)`.
**Status:** open. This is the seed for a plan — the decisions and the task
breakdown belong in the plan, not here.

## Symptom

For a multilayer job (`! QM/XTB`, QM/MM, ONIOM) whose `.out` prints **no
full-system `CARTESIAN COORDINATES` block**, `orcamon geom JOB` and the TUI
draw only the high-level subsystem (QM1 + link atoms). `geom --region qm`
returns **0 atoms**, not the QM region. `show` already reports the true system
size, so the size was fixed (STEER_FIXES) but the geometry was not.

No `! QM/XTB` **single point** prints the full system: there is no optimiser
driving the full-system coordinate printer. Same for the ONIOM jobs whose log
prints only the `QM - SMALL SYSTEM` block all the way through (an `OptTS`, an
`IRC`). A `! QM/XTB Opt` that *does* print the full system each cycle (e.g.
`geometry_r2scan3c-xtb/rc`, 140 atoms) draws correctly — so the defect is
specific to subsystem-only output.

## Reproduction (real jobs, read-only)

Root `/home/madsr2d2/masterThesis`. `system` = `orcamon show`'s count; the
printed block is what ORCA's log holds.

| job | system | QM | block(s) printed | `geom` | `geom --region qm` |
|---|---|---|---|---|---|
| `computational/acd_b973c_xtb_sp/conf01` (…/conf10) | 130 | 14 | one 16-atom `QM - SMALL SYSTEM` | **16** | **0** |
| `computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/ts/optts_numfreq` | 137 | 17 | one 19-atom `QM - SMALL SYSTEM` | **19** | **0** |
| `computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_b973c-xtb/irc_bridge` | 137 | 21 | one 23-atom `QM - SMALL SYSTEM` | **23** | **0** |
| `computational/C8_perhydrate_trap/K+H2O2_water-relay_to_KP/geometry_r2scan3c-xtb/rc` | 140 | 20 | full system **and** QM subsets | 140 | 20 ✓ |

```console
$ orcamon geom computational/acd_b973c_xtb_sp/conf01/job.inp
16
acd_b973c_xtb_sp/conf01 · E = -783.392196205 Eh (QM/QM2)
C       1.60453800     -1.76635900      2.05163900
...
$ orcamon geom computational/acd_b973c_xtb_sp/conf01/job.inp --region qm
0
acd_b973c_xtb_sp/conf01 · E = -783.392196205 Eh (QM/QM2) · QM1 region
$ orcamon show computational/acd_b973c_xtb_sp/conf01/job.inp | head -1
system charge 0 · singlet   QM region charge 0 · singlet (14 of 130 atoms) ...
```

The `conf01` numbers are exact: `Size of QMMM System ... 130`, `Size of QM1
Subsystem ... 14`, `Number of link atoms ... 2`, `QM1 Subsystem ... 116 … 129`,
and `job.xyz` is 130 atoms, named by the input's `* xyzfile 0 1 job.xyz`. The
only `CARTESIAN COORDINATES (ANGSTROEM)` block in `job.out` is at the `QM -
SMALL SYSTEM` banner and holds 16 atoms (14 QM + 2 link).

`irc_bridge` shows the split cleanly: `geom` (latest) gives 23, but
`orcamon geom …/irc_bridge --point 0` gives **137** and its `--region qm`
gives **21** — the IRC/NEB path already reads the full-system trajectory
(`core/paths.py`), so the defect is in the "latest geometry" path, not the
path feature.

## Root cause

- `core/parser.py:863-895` keeps the **largest** coordinate block of a cycle,
  to stop a later QM-only subset overwriting the full system. When the log
  prints **only** a subset, the largest block *is* the subset, so
  `state.atoms` / `point.atoms` become QM1+link.
- `core/job.py:232-244` `_update_file_geometry` returns early as soon as
  `state.atoms` or any point has atoms, so the full-system fallback
  (`result_geometry_file`, the input's `*xyzfile`/inline geometry, a
  trajectory) is never consulted.
- `core/report.py:715-753` `geometry_shown` draws `point.atoms` for a live
  point and only reaches `file_geometry` when nothing was printed.
- `cli/commands.py:653-657` (and the TUI's `_layer_qm`) filter that
  subsystem list by `qm_atom_indices`, which are **full-system** 0-based
  indices (`116…129`), so the filter matches nothing → `--region qm` = 0.

Adjacent work already in place, and not the fix: `show`'s count
(`Job.system_atoms`, `PLAN_ORCAMON_STEER_FIXES.md`); `G` refusing a "pane
geometry smaller than the system" (`PLAN_ORCAMON_POLISH_FIXES.md` D7); the
normal-mode mapping's fit check (`PLAN_ORCAMON_MODE_MAP_FIX.md`). This defect
is the pane/`geom` geometry itself, which none of them touched.

## Expected behaviour

A multilayer job whose log printed only a subsystem should present the **whole
system** in `geom` and the TUI, with the QM layer highlighted, and
`--region qm` should return the QM atoms (`14` / `17` / `21`), not `0`.
Numbering stays ORCA's 0-based numbering into the full system, which `view`,
`measure`, `select`, `edit`, `snapshot`, `connectivity` and `freqs --mode`
already assume.

## What a fix must preserve

- An optimisation that prints the full system each cycle keeps showing the
  moving full geometry read from the log (e.g. `geometry_r2scan3c-xtb/rc`).
- IRC/NEB `--point N` keeps returning the full system from its trajectory.
- The JSON key sets and `REPORT_SCHEMA` do not change.
- `test_monitor.test_the_first_geometry_is_kept`'s "largest block of the
  cycle is kept" behaviour still holds for jobs that print a full system.

## Open questions the plan must settle (not prescriptions)

1. **Where** the subsystem case is decided — a parser flag on the block /
   point, or `geometry_shown`/`Job` comparing the printed count with
   `system_atoms()` at draw time.
2. **Which** full-system source is preferred, and in what order: the log's
   `result_geometry_file`, the input's `*xyzfile` / inline `* xyz`, an ORCA
   trajectory (`<stem>_trj.xyz`, `<stem>_IRC_*_trj.xyz`), or the last
   full-system source that is current for the point. Note the hard case: an
   `OptTS` like `optts_numfreq` ships **only** `job.xyz`, and that file is the
   *input* geometry, not the converged structure — the plan must say whether
   to draw it (and label it) or to refuse rather than imply a converged
   geometry.
3. **Link atoms.** The output's subset includes them; the full-system source
   does not. Highlighting the QM layer must use `qm_atom_indices` alone, never
   the subset block, or the two extra pseudo-atoms follow along.
4. **`--region qm` when only the output knows the region** (no `QMAtoms` in
   the input): which indices are authoritative.
5. **Labelling.** A borrowed full-system geometry should name its source the
   way `FileGeometry.source` already does, so a pane never passes the input
   off as a later cycle.

## Evidence

- The three real job trees above; exact `orcamon` commands and output.
- `PLAN_ORCAMON_STEER_FIXES.md` (system-size fix), `PLAN_ORCAMON_MODE_MAP_FIX.md`
  (the same class on the mode mapping), `PLAN_ORCAMON_POLISH_FIXES.md` D7.
- Suite baseline `527` / `871`.
