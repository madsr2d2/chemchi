"""
The contract orcamon -- the terminal ORCA viewer -- holds ORCA output to.

    python tests/test_monitor.py

The monitor is a GENERAL viewer, not a reader for any one project's jobs, so
every case here is a few lines of ORCA's own output fed through the parser,
not a job in the tree. Each is a way the viewer showed the wrong thing:

- the ENERGY of a multilayer job was the high-level region alone. QM/XTB
  prints four `FINAL SINGLE POINT ENERGY` lines per geometry and the pattern
  could only match the unlabelled one, which is the QM1 region's;
- a relaxed SCAN was keyed by cycle, which ORCA restarts at every step, so
  the chart's x-axis ran 1..9, 1..16, ... and scrubbing to "cycle 3" of a late
  step drew step 1's geometry;
- the GEOMETRY STEPS pane rendered 41 lines into 8 and so showed only the
  oldest of the cycles it listed, never the one running;
- a point whose coordinates ORCA never printed silently borrowed another
  geometry.
"""
import contextlib
import io
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from array import array
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
# Test this checkout, not whichever one the editable install points at: a run
# from a git worktree must import the worktree's own `src`.
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
# A child Python process a test starts without setting PYTHONPATH (a stand-in
# program, or an `orcamon` child) must import this checkout too, so a green run
# says something about this tree (#325). A test that sets its own still wins.
os.environ["PYTHONPATH"] = os.pathsep.join(
    filter(None, [os.path.join(os.path.dirname(HERE), "src"),
                  os.environ.get("PYTHONPATH")]))

from orcamon import validate  # noqa: E402
from orcamon.core.orca_input import describe_spin, parse_input  # noqa: E402
from orcamon.core.parser import IrcRow, JobState, NebRow  # noqa: E402
from orcamon.core.report import (  # noqa: E402
    REPORT_SCHEMA, STEP_ROWS, JobReport, build_report, geometry_shown, render_markup,
    render_plain, render_steps_markup, render_steps_plain, render_summary_markup,
    render_summary_plain, scan_profile, status_style, steps_rows, summary_lines,
)
from orcamon.core.job import InputText, Job  # noqa: E402
from orcamon.core.liveness import Liveness  # noqa: E402
from orcamon.core.status import QUIET_AFTER_S, Status, attention, compute_status  # noqa: E402


def geometry_fixture():
    """A deterministic 133-atom synthetic system for the geometry budgets
    (#155 gates item 5): C, H, N and O, 63 of the atoms H, `bonds` joining it
    into one component and the molecule about 15 angstrom across. It is built
    here with the standard library only, because `tests/bench_geometry.py`
    imports it and neither the suite nor a benchmark may read a real job."""
    rng = random.Random(155)
    heavy = ["C", "C", "N", "C", "O"]
    atoms = [("C", 0.0, 0.0, 0.0)]

    def direction():
        while True:
            u = [rng.uniform(-1.0, 1.0) for _ in range(3)]
            length = math.sqrt(sum(c * c for c in u))
            if length > 0.2:
                return [c / length for c in u]

    while len(atoms) < 70:
        parent = atoms[rng.randrange(len(atoms))]
        u = direction()
        point = (parent[1] + u[0] * 1.42, parent[2] + u[1] * 1.42,
                 parent[3] + u[2] * 1.42)
        if any(math.dist(point, atom[1:]) < 1.15 for atom in atoms):
            continue
        atoms.append((heavy[len(atoms) % len(heavy)],) + point)
    while len(atoms) < 133:
        parent = atoms[rng.randrange(70)]
        u = direction()
        point = (parent[1] + u[0] * 1.02, parent[2] + u[1] * 1.02,
                 parent[3] + u[2] * 1.02)
        if min(math.dist(point, atom[1:]) for atom in atoms) < 0.9:
            continue
        atoms.append(("H",) + point)
    return atoms


def geometry_qm_region(atoms):
    """The multilayer variant of `geometry_fixture`: its first two fifths as
    the QM region, so the rest is the environment layer."""
    return frozenset(range(len(atoms) * 2 // 5))


XTB_BANNER = '''      -----------------------------------------------------------
     |                   =====================                   |
     |                           x T B                           |
     |                   =====================                   |
     |                         S. Grimme                         |
      -----------------------------------------------------------

   * xtb version 6.7.1 (edcfbbe) compiled by 'builder@host' on 2024-07-22

 * started run on 2026/10/03 at 12:00:00.000
'''

XTB_OPT_LOG = XTB_BANNER + '''
           -------------------------------------------------
          |                Calculation Setup                |
           -------------------------------------------------

          program call               : /opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water --chrg -1 --uhf 1 --json
          coordinate file            : mol.xyz
          omp threads                :                     4

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :  Hamiltonian                  GFN2-xTB          :
          :  net charge                         -1          :
          :  unpaired electrons                  1          :
          ...................................................

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :   optimization level            vtight          :
          :   max. optcycles                   200          :
          ...................................................

........................................................................
.............................. CYCLE    1 ..............................
........................................................................
 * total energy  :    -5.0700000 Eh     change        0.0000000E+00 Eh
   gradient norm :     0.0228180 Eh/α   predicted     0.0000000E+00 (-100.00%)

........................................................................
.............................. CYCLE    2 ..............................
........................................................................
 * total energy  :    -5.0800000 Eh     change       -0.1000000E-01 Eh
   gradient norm :     0.0050000 Eh/α   predicted    -0.9000000E-02 ( -10.00%)

........................................................................
.............................. CYCLE    3 ..............................
........................................................................
 * total energy  :    -5.0850000 Eh     change       -0.5000000E-02 Eh
   gradient norm :     0.0003000 Eh/α   predicted    -0.4000000E-02 ( -20.00%)

   *** GEOMETRY OPTIMIZATION CONVERGED AFTER 3 ITERATIONS ***

optimized geometry written to: xtbopt.xyz

 projected vibrational frequencies (cm⁻¹)
eigval :       -0.00    -0.00     0.00     0.00     0.00     0.00
eigval :     -183.34   210.44  1600.00

           -------------------------------------------------
          | TOTAL ENERGY               -5.085021281017 Eh   |
          | TOTAL FREE ENERGY          -5.070000000000 Eh   |
          | GRADIENT NORM               0.000300000000 Eh/α |
           -------------------------------------------------

------------------------------------------------------------------------
 * finished run on 2026/10/03 at 12:01:02.500
------------------------------------------------------------------------
 total:
 * wall-time:     0 d,  0 h,  1 min,  2.500 sec
 *  cpu-time:     0 d,  0 h,  4 min,  0.036 sec
 * ratio c/w:     3.841 speedup
 SCF:
 * wall-time:     0 d,  0 h,  0 min, 30.000 sec
 *  cpu-time:     0 d,  0 h,  2 min,  0.000 sec

normal termination of xtb
'''

XTB_FAIL_LOG = XTB_BANNER + '''
          program call               : xtb mol.xyz --opt --gfnff --namespace fast --cycles 2
          coordinate file            : mol.xyz
          omp threads                :                     1

          ...................................................
          :                      SETUP                      :
          :.................................................:
          :   optimization level            normal          :
          :   max. optcycles                     2          :
          ...................................................

........................................................................
.............................. CYCLE    1 ..............................
........................................................................
 * total energy  :    -1.2100000 Eh     change        0.0000000E+00 Eh

........................................................................
.............................. CYCLE    2 ..............................
........................................................................
 * total energy  :    -1.2120000 Eh     change       -0.2000000E-02 Eh

   *** FAILED TO CONVERGE GEOMETRY OPTIMIZATION IN 2 ITERATIONS ***

optimized geometry written to: xtbopt.xyz

           -------------------------------------------------
          | TOTAL ENERGY               -1.212000000000 Eh   |
           -------------------------------------------------

 total:
 * wall-time:     0 d,  0 h,  0 min,  0.038 sec

normal termination of xtb
'''

XTB_ERROR_LOG = XTB_BANNER + '''########################################################################
[ERROR] Program stopped due to fatal error
-2- reading geometry input 'bad.xyz' failed
-1- Error: Cannot map symbol to atomic number
########################################################################
abnormal termination of xtb
'''

CREST_HEAD = '''       ╔════════════════════════════════════════════════╗
       ║                                                ║
       ║    Conformer-Rotamer Ensemble Sampling Tool    ║
       ║            based on the xTB methods            ║
       ║                                                ║
       ╚════════════════════════════════════════════════╝
        Version 3.0.2, Tue, 16 June 10:18:10, 06/16/2026

 Command line input:
 $ crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci

 ----------------
 Calculation info
 ----------------
> User-defined calculation level:
 : GFN2-xTB calculation via tblite lib
 :   Molecular charge    : 1
 :   Solvation model     : alpb
 :   Solvent             : water

 -----------------------------
 Initial Geometry Optimization
 -----------------------------
 Geometry successfully optimized.

 Σ(t(MTD)) / ps :    60.0 (6 MTDs)

 ------------------------------
 Meta-Dynamics Iteration 1
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
  |   MD simulation time   :    10.0 ps       |
*MTD   1 completed successfully ...        1 min,  2.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
*MTD   2 completed successfully ...        1 min,  3.000 sec
'''

CREST_DONE_LOG = CREST_HEAD + '''
 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
CREGEN> E lowest :   -12.50000

   ================================================
   |           Final Geometry Optimization        |
   ================================================
CREGEN> E lowest :   -12.51000

 --------------------------
 Final Ensemble Information
 --------------------------
E lowest                              :   -12.51234
 number of unique conformers for further calc            3
 list of relative energies saved as "crest.energies"

 -----------------
 Wall Time Summary
 -----------------
 CREST runtime (total)               0 d,  1 h,  2 min,  3.500 sec

 CREST terminated normally.
'''

CREST_KILLED_LOG = CREST_HEAD + '''
 ------------------------------
 Meta-Dynamics Iteration 2
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        1 min,  1.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
'''

# A search still running: the parser cannot tell it from a killed one without
# liveness -- the stage and iteration lines are the same -- so the tests make
# it live with a liveness that sees the run, or a file that is still fresh.
CREST_RUNNING_LOG = CREST_HEAD + '''
 ------------------------------
 Meta-Dynamics Iteration 2
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        1 min,  1.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
*MTD   2 completed successfully ...        1 min,  2.000 sec
'''

CREST_SEGV_LOG = CREST_HEAD + '''
 ======================================
 |  Multilevel Ensemble Optimization  |
 ======================================
Program received signal SIGSEGV: Segmentation fault - invalid memory reference.

Backtrace for this error:
 recieved SIGTERM, trying to terminate CREST...
'''

CREST_INTERRUPTED_LOG = CREST_HEAD + ''' recieved SIGINT, trying to terminate CREST...
 CREST terminated abnormally.
'''

# A TOML-driven CREST `ancopt` run (D11, RV9): the TOML CREST copied into its
# log, then the per-cycle boxes, the convergence line and the file it wrote.
CREST_TOML_OPT_LOG = '''       ║    Conformer-Rotamer Ensemble Sampling Tool    ║
 Command line input:
 $ /opt/crest/crest job.toml
********************************************************************************
* INPUT FILE job.toml content (without comments):
********************************************************************************
* input = "job.xyz"
* runtype = "ancopt"
* threads = 4
* constraints = "job.xcontrol"
*
* [calculation]
*
* [[calculation.level]]
* method = "gfnff"
* chrg = 0
* uhf = 0
* alpb = "water"
********************************************************************************
 :   Molecular charge    : 0
          │   max. optcycles                   200          │
          │                                 CYCLE    0                                 │
 * total energy  :   -13.6548632 Eh     change        0.0000000E+00 Eh
          │                                 CYCLE    1                                 │
 * total energy  :   -13.6548632 Eh     change        0.0000000E+00 Eh
          │                                 CYCLE    2                                 │
 * total energy  :   -13.6623109 Eh     change       -0.7447700E-02 Eh
          │                                 CYCLE    3                                 │
 * total energy  :   -13.6632798 Eh     change       -0.9689000E-03 Eh

   *** GEOMETRY OPTIMIZATION CONVERGED AFTER 3 ITERATIONS ***

> Optimized geometry written to crestopt.xyz

 CREST runtime (total)               0 d,  0 h,  0 min,  0.118 sec

 CREST terminated normally.
'''

CREST_CONFORMERS_XYZ = '''3
       -12.51234000
O     0.000000     0.000000     0.000000
H     0.957000     0.000000     0.000000
H    -0.240000     0.927000     0.000000
3
       -12.51000000
O     0.000000     0.000000     0.100000
H     0.957000     0.000000     0.100000
H    -0.240000     0.927000     0.100000
3
       -12.50500000
O     0.000000     0.000000     0.200000
H     0.957000     0.000000     0.200000
H    -0.240000     0.927000     0.200000
'''

# The same ensemble after CREST's next checkpoint wrote one more conformer:
# the live view must grow with it, not be served stale.
CREST_CONFORMERS_MORE_XYZ = CREST_CONFORMERS_XYZ + '''3
       -12.50000000
O     0.000000     0.000000     0.300000
H     0.957000     0.000000     0.300000
H    -0.240000     0.927000     0.300000
'''

WATER_XYZ = '''3
water
O     0.000000     0.000000     0.000000
H     0.957000     0.000000     0.000000
H    -0.240000     0.927000     0.000000
'''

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

# The dimer an input-only QM/XTB job names: six atoms, a `%qmmm` block with
# QMAtoms {0:2} and ActiveAtoms {0:5}, and two frozen-atom constraint groups
# (RV2, RV3).
DIMER_QMXTB_INP = '''! QM/XTB B97-3c Opt
%pal nprocs 4 end
%maxcore 2000
%qmmm
  QMAtoms {0:2} end
  ActiveAtoms {0:5} end
  Charge_Total 0
  Mult_Total 1
end
%geom
  Constraints
    { C 3 C }
    { C 4:5 C }
  end
end
* xyz 0 1
O 0.000 0.000 0.000
H 0.757 0.586 0.000
H -0.757 0.586 0.000
O 0.000 0.000 3.000
H 0.757 0.586 3.000
H -0.757 0.586 3.000
*
'''

# The propane QM/XTB input BL7 checks: the QM region is all three carbons, so
# all eight C-H bonds cross the boundary and the one warning lists the first
# six, cut short with "and 2 more".
PROPANE_QMXTB_INP = '''! QM/XTB B97-3c Opt
%qmmm
  QMAtoms {0:2} end
  Charge_Total 0
  Mult_Total 1
end
* xyz 0 1
C   0.000  0.000  0.000
C   1.520  0.000  0.000
C   3.040  0.000  0.000
H  -0.363  1.028  0.000
H  -0.363 -0.514  0.890
H  -0.363 -0.514 -0.890
H   1.520  0.629  0.890
H   1.520  0.629 -0.890
H   3.403  1.028  0.000
H   3.403 -0.514  0.890
H   3.403 -0.514 -0.890
*
'''

# The bridge fragment BD3's build test fits onto two picked atoms (D4).
BRIDGE = "[*:1]C(=O)OCC(=O)COC(=O)[*:2]"

# The two six-membered ring shapes BD7's chair check tells apart, and the
# frames BD6's xtb test reads: each frame is one optimisation cycle, frame 0
# the input geometry, so frame k is cycle k+1 (D10).
RING_CHAIR = [("C", 1.452, 0.0, 0.25), ("C", 0.726, 1.2575, -0.25), ("C", -0.726, 1.2575, 0.25),
              ("C", -1.452, 0.0, -0.25), ("C", -0.726, -1.2575, 0.25), ("C", 0.726, -1.2575, -0.25)]
RING_BOAT = [("C", 1.452, 0.0, 0.0), ("C", 0.726, 1.2575, 0.45), ("C", -0.726, 1.2575, 0.0),
             ("C", -1.452, 0.0, 0.0), ("C", -0.726, -1.2575, 0.45), ("C", 0.726, -1.2575, 0.0)]


def _xtbopt_frame(atoms, energy):
    return (f"{len(atoms)}\n energy: {energy:.7f} gnorm: 0.020000000000 xtb: 6.7.1 (edcfbbe)\n"
            + "".join(f"{el} {x:14.8f} {y:14.8f} {z:14.8f}\n" for el, x, y, z in atoms))


XTBOPT_RINGS = (_xtbopt_frame(RING_CHAIR, -5.07) + _xtbopt_frame(RING_CHAIR, -5.08)
                + _xtbopt_frame(RING_BOAT, -5.085))

# The group-selection fixture: cyclopropyl-methanethiol and a water 3.5 Å
# away, ten atoms whose bonds and walks the GS tests share.
SELECT_ATOMS = [
    ("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0),
    ("C", -1.5, 0.0, 0.0), ("S", -1.5, -1.82, 0.0), ("H", -1.5, -3.16, 0.0),
    ("H", -2.5, 0.5, 0.0), ("O", 5.0, 0.0, 0.0), ("H", 5.96, 0.0, 0.0),
    ("H", 4.76, 0.93, 0.0),
]

# The rigid-group-move fixture: an O-H2 group strung along +x away from a
# C-C pair, with a helium atom beyond the group, six atoms the group-move
# tests share (D1-D3).
MOVE_ATOMS = [
    ("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 4.0, 0.0, 0.0),
    ("H", 4.6, 0.75, 0.0), ("H", 4.6, -0.75, 0.0), ("He", 7.5, 0.0, 0.0),
]

FAILURES = []


def check(label, ok, detail=""):
    print(f"  {'pass' if ok else 'FAIL'}  {label}" + (f": {detail}" if detail else ""))
    if not ok:
        FAILURES.append(label)


# A test that runs a whole test script as a program sets this in the child's
# environment; tests that would themselves start another whole run skip when
# they see it, so a suite run cannot recurse into itself.
_NESTED_SUITE = "ORCAMON_NESTED_SUITE"


def select_tests(tests, patterns):
    """The tests to run, from their ordered names and the name substrings
    given on the command line. A test runs when one pattern is part of its
    name; with no patterns, every listed test runs. Returns (selected,
    unmatched), where unmatched lists the patterns that matched no test, so a
    typo is named rather than mistaken for a pass."""
    if not patterns:
        return list(tests), []
    selected = [name for name in tests if any(p in name for p in patterns)]
    unmatched = [p for p in patterns
                 if not any(p in name for name in tests)]
    return selected, unmatched


def registration_failures(defined, listed):
    """What would silently never run: a top-level `test_*` function absent from
    the ordered list, or a listed name with no function. Returns a failure
    label naming each."""
    listed_names = set(listed)
    defined_names = set(defined)
    return ([f"unregistered test {name}" for name in defined
             if name not in listed_names]
            + [f"no test named {name}" for name in listed
               if name not in defined_names])


_SLOWEST_SHOWN = 15
_HARNESS_PATH = "skill-evals"


@contextlib.contextmanager
def _counting_processes():
    """Count the processes started while the block runs, and keep the command
    line of each: `subprocess.Popen` is wrapped, and restored on the way out.
    asyncio's subprocesses go through Popen too; `os.system` does not, and
    the suites do not use it. Yields the list each start appends to."""
    import threading

    original = subprocess.Popen.__init__
    started = []
    lock = threading.Lock()

    def counting(self, args, *rest, **kwargs):
        line = " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)
        with lock:
            started.append(line)
        return original(self, args, *rest, **kwargs)

    subprocess.Popen.__init__ = counting
    try:
        yield started
    finally:
        subprocess.Popen.__init__ = original


def _reaches_the_harness(test, commands):
    """Whether a test exercises the skill-eval harness (docs/skill-evals): it
    started a process naming a file there, or its own source names the path,
    as the tests that import the harness in-process do (#303)."""
    import inspect

    if any(_HARNESS_PATH in line for line in commands):
        return True
    try:
        return _HARNESS_PATH in inspect.getsource(test)
    except (OSError, TypeError):
        return False


def _print_times(rows):
    """The slowest tests, and the shares of the time spent in the harness's
    tests and in tests that start a process (#303)."""
    total = sum(row["seconds"] for row in rows) or 1e-9
    shown = sorted(rows, key=lambda row: row["seconds"], reverse=True)[:_SLOWEST_SHOWN]
    print(f"\nslowest {len(shown)} of {len(rows)} tests, {total:.1f} s in all:")
    for row in shown:
        print(f"{row['seconds']:9.2f} s {100 * row['seconds'] / total:5.1f} % "
              f"{row['processes']:5d} proc  {row['test']}")
    for label, kept in (("skill-eval harness", [r for r in rows if r["harness"]]),
                        ("tests that start a process", [r for r in rows if r["processes"]])):
        seconds = sum(row["seconds"] for row in kept)
        print(f"{label}: {len(kept)} test{'s' if len(kept) != 1 else ''}, "
              f"{seconds:.1f} s ({100 * seconds / total:.1f} %)")


def _runnable_tests(tests, patterns, namespace, failures, slow=None, fast=False):
    """The registered tests `patterns` selects that have a function. What would
    silently never run, a slow-list name that is not a listed test, and a
    pattern matching no test, go into `failures`. `fast` adds the fast tier:
    every listed test that is not slow, plus every test a pattern names."""
    defined = [name for name, value in namespace.items()
               if name.startswith("test_") and callable(value)]
    failures.extend(registration_failures(defined, tests))
    defined_names = set(defined)
    if slow is not None:
        failures.extend(f"unregistered slow test {name}"
                        for name in slow if name not in tests)
    selected, unmatched = select_tests(tests, patterns)
    for pattern in unmatched:
        print(f"no test matches {pattern!r}")
        failures.append(f"no test matches {pattern!r}")
    if fast:
        named = set(selected) if patterns else set()
        selected = [name for name in tests
                    if name not in set(slow or ()) or name in named]
    return [name for name in selected if name in defined_names]


def _timed_test(name, namespace, started):
    """Run one test and return its row for the time record. `started` is the
    list `_counting_processes` appends to."""
    import time

    before = len(started)
    begun = time.perf_counter()
    namespace[name]()
    seconds = time.perf_counter() - begun
    commands = started[before:]
    return {"test": name, "seconds": round(seconds, 3),
            "processes": len(commands),
            "harness": _reaches_the_harness(namespace[name], commands)}


def _finish_run(rows, failures):
    """The end of every run: the slowest tests, the time record, and the
    `N failure(s)` summary, which stays the last line. Returns the exit status."""
    import json

    if rows:
        _print_times(rows)
    record = os.environ.get("ORCAMON_TEST_TIMES")
    if record:
        with open(record, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=1)
    print(f"\n{len(failures)} failure(s)"
          + (": " + ", ".join(failures) if failures else ""))
    return 1 if failures else 0


def run_tests(tests, patterns, namespace, failures, slow=None, fast=False,
              check_processes=False):
    """Run the tests named by `patterns` from the ordered `tests` list, one
    after another in this process, calling each test in `namespace` (a module's
    globals). With no patterns every listed test runs. A pattern matching no
    test is printed and recorded in `failures`, so a typo fails the run. Times
    each test and prints the slowest before the `N failure(s)` summary, which
    stays the last line; `ORCAMON_TEST_TIMES=path` also writes every test's time
    as JSON (#303). Returns the exit status."""
    runnable = _runnable_tests(tests, patterns, namespace, failures, slow, fast)
    return _run_these(runnable, namespace, failures, slow, check_processes)


def _run_these(runnable, namespace, failures, slow, check_processes):
    """Run already-selected tests one after another, and finish the run."""
    rows = []
    with _counting_processes() as started:
        for name in runnable:
            rows.append(_timed_test(name, namespace, started))
    if check_processes:
        failures.extend(_process_failures(rows, slow))
    return _finish_run(rows, failures)


# A test that starts this many processes costs a fast tier its speed, and
# process count is deterministic where wall time is not (#325).
_PROCESS_LINE = 100


def _process_failures(rows, slow):
    """The tests a full run refuses: a test over the process line that is not
    on the script's slow list. It counts what the test starts itself, not what
    its children start."""
    declared = set(slow or ())
    return [f"{row['test']}: starts {row['processes']} processes, over the "
            f"{_PROCESS_LINE}-process line, and is not on the slow list"
            for row in rows
            if row["processes"] >= _PROCESS_LINE and row["test"] not in declared]


# The most worker processes a suite starts unless told otherwise: the suites
# are CPU-bound, and this machine and most others have fewer real cores than
# threads.
_MAX_DEFAULT_JOBS = 8
_JOBS_VARIABLE = "ORCAMON_TEST_JOBS"
# A worker finds its channel to the parent through this variable.
_WORKER_CHANNEL = "ORCAMON_TEST_WORKER_CHANNEL"


def _cpu_count():
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def _jobs_from(text):
    """A process count from its text, or None when it is not a whole number
    above zero."""
    try:
        jobs = int(text)
    except ValueError:
        return None
    return jobs if jobs > 0 else None


def _parse_run_arguments(argv):
    """(process count, name patterns, fast, error) from a script's arguments.
    `--jobs` wins over the environment variable. `--fast` picks the fast tier
    and is not a name, so `--fast NAME` runs the tier plus what `NAME`
    selects. A script a test starts as a whole run stays one process by
    default, so a nested run cannot multiply workers."""
    jobs_text = os.environ.get(_JOBS_VARIABLE) or None
    source = _JOBS_VARIABLE
    patterns = []
    fast = False
    words = iter(argv)
    for word in words:
        if word == "--jobs":
            jobs_text, source = next(words, ""), "--jobs"
        elif word.startswith("--jobs="):
            jobs_text, source = word.split("=", 1)[1], "--jobs"
        elif word == "--fast":
            fast = True
        else:
            patterns.append(word)
    if jobs_text is None:
        nested = os.environ.get(_NESTED_SUITE) == "1"
        return (1 if nested else min(_MAX_DEFAULT_JOBS, _cpu_count())), patterns, fast, None
    jobs = _jobs_from(jobs_text)
    if jobs is None:
        return 1, patterns, fast, f"{source} needs a whole number above zero, not {jobs_text!r}"
    return jobs, patterns, fast, None


def _no_fast_tier(namespace):
    """Why a script that declares no slow list cannot run `--fast`."""
    return (f"{os.path.basename(namespace['__file__'])} declares no slow list, "
            "so it has no fast tier to run")


def run_script(tests, argv, namespace, failures, slow=None):
    """A test script's whole command line: `[--jobs N] [--fast] [NAME ...]`.
    Selects as `run_tests` does, and runs the selection over worker processes,
    one at a time as workers free up. One process, or one selected test, is
    exactly `run_tests`. `slow` is the script's slow list, or None where a
    script has no fast tier. A full run fails a test over the process line that
    is not on the slow list; `--fast` and a named selection are not full runs,
    and a script with no slow list has no process check. Returns the exit
    status."""
    channel = os.environ.pop(_WORKER_CHANNEL, None)
    if channel is not None:
        return _serve_tests(int(channel), namespace, failures)
    jobs, patterns, fast, error = _parse_run_arguments(argv)
    if error:
        print(error)
        return _finish_run([], [error])
    if fast and slow is None:
        reason = _no_fast_tier(namespace)
        print(reason)
        return _finish_run([], [reason])
    full = not patterns and not fast and slow is not None
    runnable = _runnable_tests(tests, patterns, namespace, failures, slow, fast)
    if jobs == 1 or len(runnable) <= 1:
        return _run_these(runnable, namespace, failures, slow, full)
    script = os.path.abspath(namespace["__file__"])
    rows, lost = _run_in_workers(script, runnable, jobs)
    for name in runnable:
        failures.extend(lost.get(name, ()))
    ordered = [rows[name] for name in runnable if name in rows]
    if full:
        failures.extend(_process_failures(ordered, slow))
    return _finish_run(ordered, failures)


def _serve_tests(channel, namespace, failures):
    """A worker: run each test the parent names, and answer with its row, its
    failures and how far its output reaches in the worker's log. A blank line
    ends the worker. A parent that is gone, however it went, ends the worker's
    whole process group at once, so nothing outlives the run."""
    import json
    import queue
    import signal
    import socket
    import threading

    link = socket.socket(fileno=channel)
    sys.stdout.reconfigure(line_buffering=True)
    names = queue.Queue()

    def listen():
        for line in link.makefile("r", encoding="utf-8"):
            names.put(line.strip())
        os.killpg(os.getpgrp(), signal.SIGKILL)

    threading.Thread(target=listen, daemon=True).start()
    while True:
        name = names.get()
        if not name:
            return 0
        before = len(failures)
        with _counting_processes() as started:
            row = _timed_test(name, namespace, started)
        sys.stdout.flush()
        sys.stderr.flush()
        answer = {"row": row, "failures": failures[before:],
                  "end": os.fstat(sys.stdout.fileno()).st_size}
        link.sendall((json.dumps(answer) + "\n").encode("utf-8"))


class _Worker:
    """One worker process, as the parent sees it: its process, its channel, its
    log, how much of the log has been printed, and the test it is running."""

    def __init__(self, script, folder):
        import socket

        for name in ("cache", "state", "config", "tmp"):
            os.makedirs(os.path.join(folder, name))
        self.log = os.path.join(folder, "log")
        self.printed = 0
        self.test = None
        self.pending = b""
        self.link, theirs = socket.socketpair()
        env = {**os.environ,
               _WORKER_CHANNEL: str(theirs.fileno()),
               # A script a test starts inside a worker stays one process.
               _JOBS_VARIABLE: "1",
               "XDG_CACHE_HOME": os.path.join(folder, "cache"),
               "XDG_STATE_HOME": os.path.join(folder, "state"),
               "XDG_CONFIG_HOME": os.path.join(folder, "config"),
               "TMPDIR": os.path.join(folder, "tmp")}
        env.pop("ORCAMON_TEST_TIMES", None)
        with open(self.log, "wb") as out:
            self.process = subprocess.Popen(
                [sys.executable, script], stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, env=env, pass_fds=(theirs.fileno(),),
                start_new_session=True)
        theirs.close()

    def give(self, name):
        """Hand over a test. A worker already gone shows as an end of input on
        its channel, which fails the test by name."""
        self.test = name
        try:
            self.link.sendall((name + "\n").encode("utf-8"))
        except OSError:
            pass

    def finish(self):
        """Ask an idle worker to end. One already gone needs no asking."""
        try:
            self.link.sendall(b"\n")
        except OSError:
            pass

    def kill(self):
        """End the worker and every process still in its group."""
        import signal

        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.process.wait()
        self.link.close()

    def output(self, end=None):
        """The log's next stretch: up to `end`, or all of it."""
        with open(self.log, "rb") as handle:
            handle.seek(self.printed)
            text = handle.read() if end is None else handle.read(end - self.printed)
        self.printed += len(text)
        return text.decode("utf-8", errors="replace")


def _print_output(text):
    if text:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    sys.stdout.flush()


def _stop_on_signal():
    """Turn the signals that end a run into SystemExit, so the workers are
    stopped on the way out, and return what to put back. SIGINT is included
    because a shell's background job starts with it ignored."""
    import signal

    def stop(number, _frame):
        raise SystemExit(128 + number)

    numbers = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
    return {number: signal.signal(number, stop) for number in numbers}


def _run_in_workers(script, runnable, jobs):
    """Run `runnable` over `jobs` workers and print each test's output whole as
    it finishes. Returns (rows by test, failure labels by test). Every test ends
    up in one or the other: a dead worker fails its test by name and the others
    go on, and a test no worker was left to run fails as never run."""
    import collections
    import json
    import selectors
    import signal

    waiting = collections.deque(runnable)
    rows, lost = {}, {}
    base = tempfile.mkdtemp(prefix="orcamon-workers-")
    live = []
    chooser = selectors.DefaultSelector()
    started = 0

    def start():
        nonlocal started
        worker = _Worker(script, os.path.join(base, f"w{started}"))
        started += 1
        live.append(worker)
        chooser.register(worker.link, selectors.EVENT_READ, worker)

    def answered(worker, line):
        answer = json.loads(line)
        _print_output(worker.output(answer["end"]))
        rows[worker.test] = answer["row"]
        if answer["failures"]:
            lost[worker.test] = answer["failures"]
        worker.test = None

    def died(worker):
        chooser.unregister(worker.link)
        live.remove(worker)
        code = worker.process.wait()
        _print_output(worker.output())
        if worker.test is not None:
            lost[worker.test] = [f"{worker.test}: its worker died (exit {code})"]
            worker.kill()
            if waiting:
                start()
        else:
            worker.kill()
            print(f"a worker died before it ran a test (exit {code})")

    put_back = _stop_on_signal()
    try:
        for _ in range(min(jobs, len(waiting))):
            start()
        while True:
            for worker in [w for w in live if w.test is None]:
                if waiting:
                    worker.give(waiting.popleft())
            if not any(worker.test is not None for worker in live):
                break
            for key, _events in chooser.select():
                worker = key.data
                try:
                    data = worker.link.recv(65536)
                except ConnectionError:
                    data = b""
                if not data:
                    died(worker)
                    continue
                worker.pending += data
                while b"\n" in worker.pending:
                    line, worker.pending = worker.pending.split(b"\n", 1)
                    answered(worker, line)
        for name in waiting:
            lost[name] = [f"{name}: never ran, no worker was left"]
        for worker in live:
            worker.finish()
        for worker in live:
            try:
                worker.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
    finally:
        for number, handler in put_back.items():
            signal.signal(number, handler)
        for worker in live:
            worker.kill()
        chooser.close()
        shutil.rmtree(base, ignore_errors=True)
    return rows, lost


def _run_script(script, *patterns):
    """Run a test script as a program from the checkout root and return
    (exit code, output). The child is told not to recurse into this test."""
    done = subprocess.run(
        [sys.executable, str(Path(HERE) / script), *patterns],
        capture_output=True, text=True, cwd=Path(HERE).parent,
        env={**os.environ, "HERDR_ENV": "0", _NESTED_SUITE: "1"})
    return done.returncode, done.stdout + done.stderr


def _feed(state, text):
    for line in text.strip("\n").split("\n"):
        state.feed_line(line)


def _geometry(state, n_atoms, x=0.0):
    _feed(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
    for i in range(n_atoms):
        state.feed_line(f"  H      {x + i:.6f}    0.000000    0.000000")
    state.feed_line("")


def _cycle(state, n):
    state.feed_line(f"         *                GEOMETRY OPTIMIZATION CYCLE  {n:>2}            *")


def _session_job(atoms=None, cycles=1, stem="job", root=None, inp=None,
                 program="orca", qm=None):
    """A parsed Job holding `cycles` optimizations of `atoms`, for the
    edit-session tests: real geometry, an optional input file and QM region,
    no terminal. With no `root` it lives off the disk (D15, #75)."""
    where = Path("/nonexistent") if root is None else Path(root) / stem
    if root is not None:
        where.mkdir(parents=True, exist_ok=True)
        if inp is not None:
            (where / f"{stem}.inp").write_text(inp)
    state = JobState(path=where, stem=stem)
    state.program = program
    for n in range(1, cycles + 1):
        _cycle(state, n)
        _feed(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
        for el, x, y, z in (SELECT_ATOMS if atoms is None else atoms):
            state.feed_line(f"  {el:<2} {x:16.9f} {y:16.9f} {z:16.9f}")
        state.feed_line("")
        state.feed_line(f"FINAL SINGLE POINT ENERGY     -{100 + n:.6f}")
    if qm is not None:
        state.qm_atom_indices = set(qm)
    job = Job(where, stem, Path("/"), label=stem)
    job.state, job.parsed = state, True
    return job


class _Job:
    def __init__(self, state):
        self.state = state


def _report_job(state, inp_text, liveness, now=None):
    """A Job around a fed state and an input text, with status and flags
    derived exactly as `Job.refresh` derives them -- without the disk."""
    state.has_out = True
    job = Job(state.path, state.stem, Path("/"), label="x")
    job.state, job.liveness, job.parsed = state, liveness, True
    job.input = parse_input(inp_text) if inp_text is not None else None
    job.status = compute_status(state, liveness, now)
    job.flags = attention(state, job.input, job.status, now)
    return job


def test_a_multilayer_energy_is_the_total():
    print("\na multilayer energy is the total, not the high-level region")
    state = JobState(path=Path("/nonexistent"))
    _cycle(state, 1)
    _geometry(state, 5)
    _feed(state, """
FINAL SINGLE POINT ENERGY (L-QM2)     -266.681990679470
FINAL SINGLE POINT ENERGY (S-QM2)      -40.834442837800
FINAL SINGLE POINT ENERGY      -647.909099472771
FINAL SINGLE POINT ENERGY (QM/QM2)     -873.756647314441
""")
    check("the job's energy is the QM/QM2 total",
          state.final_energy == -873.756647314441, f"{state.final_energy}")
    check("and says which it is", state.final_energy_label == "QM/QM2")
    check("the plotted point carries the same", state.points[-1].energy == -873.756647314441)

    plain = JobState(path=Path("/nonexistent"))
    plain.feed_line("FINAL SINGLE POINT ENERGY      -75.959340")
    check("an ordinary job's unlabelled energy is still read",
          plain.final_energy == -75.959340 and plain.final_energy_label is None)


def test_the_parser_reads_thermochemistry_per_temperature():
    # Two temperatures, as a job with a several-temperature %freq block prints
    # them. The barrier command only ever shows DIFFERENCES between two jobs,
    # so the per-temperature parse -- and that the entropy term is the product
    # ORCA prints (T*S) and not the entropy -- is pinned here; no command's
    # observable would show one job's own G, H, S and ZPE side by side.
    print("\nthe parser reads each temperature's thermochemistry")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
 THERMOCHEMISTRY AT 298.15K
 --------------------------
 Temperature         ...   298.15 K
Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol
 Total Enthalpy                    ...    -75.93457827 Eh
 Final entropy term                ...      0.02052854 Eh     12.88 kcal/mol
 Final Gibbs free energy         ...    -75.95510681 Eh
 G-E(el)                           ...      0.00623168 Eh      3.91 kcal/mol

 THERMOCHEMISTRY AT 313.15K
 --------------------------
 Temperature         ...   313.15 K
Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol
 Total Enthalpy                    ...    -75.93426030 Eh
 Final entropy term                ...      0.02264098 Eh     14.21 kcal/mol
 Final Gibbs free energy         ...    -75.95690128 Eh
 G-E(el)                           ...      0.00623168 Eh      3.91 kcal/mol
""")
    temps = [t.temperature for t in state.thermochemistry]
    check("one entry per temperature", temps == [298.15, 313.15], f"{temps}")
    first = state.thermochemistry[0]
    check("the first temperature's G, H, T*S and ZPE",
          (first.free_energy, first.enthalpy, first.entropy_term, first.zpe)
          == (-75.95510681, -75.93457827, 0.02052854, 0.02310887),
          f"{first}")
    check("the second temperature's G is its own",
          state.thermochemistry[1].free_energy == -75.95690128,
          f"{state.thermochemistry[1]}")
    check("the entropy term is the T*S product ORCA prints, not S",
          first.entropy_term > 0
          and abs(first.enthalpy - first.entropy_term - first.free_energy) < 1e-8,
          f"{first}")


def test_a_scan_is_keyed_by_step_and_cycle():
    print("\na scan is keyed by (step, cycle), not by the cycle ORCA restarts")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
There is 1 parameter to be scanned.
There will be   2 constrained geometry optimizations.
""")
    for step, value, cycles in ((1, 1.40, 2), (2, 1.50, 1)):
        _feed(state, f"""
         *************************************************************
         *               RELAXED SURFACE SCAN STEP   {step}               *
         *                                                           *
         *                 Bond (130, 128)  :   {value:.8f}           *
         *************************************************************
""")
        for c in range(1, cycles + 1):
            _cycle(state, c)
            _geometry(state, 3, x=10 * step + c)
            state.feed_line(f"FINAL SINGLE POINT ENERGY     -{100 + step + c / 10:.6f}")

    keys = [p.key for p in state.points]
    check("three distinct geometries, not two", keys == [(1, 1), (1, 2), (2, 1)], f"{keys}")
    check("one profile point per step", sorted(state.scan_points) == [1, 2])
    check("the profile point is the step's LAST geometry",
          state.scan_points[1].key == (1, 2))
    check("the scanned coordinate is read per step",
          state.scan_values == {1: 1.40, 2: 1.50} and state.scan_label == "Bond (130, 128)",
          f"{state.scan_label} {state.scan_values}")
    check("and the total step count", state.scan_total == 2)
    step2 = state.points[-1]
    atoms, shown = geometry_shown(_Job(state), step2)
    check("step 2's cycle 1 draws step 2's geometry, not step 1's",
          shown is step2 and atoms[0][1] == 21.0, f"x0 = {atoms[0][1]}")


def test_a_scan_step_stays_on_the_profile_between_its_cycles():
    print("\na scan step stays on the profile while its next cycle is printing")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
There is 1 parameter to be scanned.
There will be   2 constrained geometry optimizations.
""")
    counts = []
    for step in (1, 2):
        _feed(state, f"""
         *************************************************************
         *               RELAXED SURFACE SCAN STEP   {step}               *
         *                                                           *
         *                 Bond (130, 128)  :   {1.3 + step / 10:.8f}           *
         *************************************************************
""")
        for cycle in (1, 2, 3):
            _cycle(state, cycle)
            _geometry(state, 3, x=10 * step + cycle)
            # The coordinate block opens the new cycle's point, which has no
            # energy yet. The chart's profile must keep the step's last point
            # rather than letting the step fall out of it.
            counts.append(len(scan_profile(state)))
            if (step, cycle) == (2, 3):
                check("step 2 is still plotted while its third cycle has no "
                      "energy yet, against its last energized geometry",
                      [p.scan_step for p in scan_profile(state)] == [1, 2]
                      and state.scan_points[2].key == (2, 2),
                      f"{[(p.scan_step, p.key) for p in scan_profile(state)]}")
            state.feed_line(f"FINAL SINGLE POINT ENERGY     -{100 + step + cycle / 10:.6f}")
            counts.append(len(scan_profile(state)))
    check("the number of profile points never falls -- the chart never steps "
          "back while a cycle is being printed", counts == sorted(counts),
          f"{counts}")
    check("each step's profile point is its newest geometry with an energy",
          state.scan_points[1].key == (1, 3) and state.scan_points[2].key == (2, 3),
          f"{state.scan_points[1].key} {state.scan_points[2].key}")


def test_a_missing_geometry_is_labelled_not_borrowed_silently():
    print("\na geometry that was never printed is labelled")
    state = JobState(path=Path("/nonexistent"))
    _cycle(state, 1)
    _geometry(state, 3)
    state.feed_line("FINAL SINGLE POINT ENERGY     -100.0")
    _cycle(state, 2)
    state.feed_line("FINAL SINGLE POINT ENERGY     -100.1")
    first, second = state.points
    atoms, shown = geometry_shown(_Job(state), second)
    check("the point exists, with its energy", second.energy == -100.1 and not second.atoms)
    check("the pane is handed the geometry it really draws", shown is first and atoms is first.atoms)


def test_every_imaginary_frequency_is_kept():
    print("\nevery imaginary frequency is kept, with its value")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

     0:       0.00 cm**-1
     6:    -229.18 cm**-1  ***imaginary mode***
     7:     -10.30 cm**-1  ***imaginary mode***
     8:       8.88 cm**-1

------------
""")
    check("both modes, the small one included", state.imaginary_freqs == [-229.18, -10.30],
          f"{state.imaginary_freqs}")
    check("and the count agrees", state.n_imaginary == 2)
    check("every mode is kept too, zero and real ones included, in ORCA's order",
          state.frequencies == [0.0, -229.18, -10.30, 8.88], f"{state.frequencies}")


def test_a_numerical_hessian_reports_its_progress():
    print("\na numerical Hessian reports how many displaced gradients it has started")
    state = JobState(path=Path("/nonexistent"))
    state.feed_line("                           ORCA NUMERICAL FREQUENCIES")
    check("the banner starts it at 0 with no total yet",
          state.hessian_done == 0 and state.hessian_total is None,
          f"{state.hessian_done} {state.hessian_total}")
    state.feed_line("\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
    check("the first displacement sets the total from its own (of N)",
          state.hessian_done == 1 and state.hessian_total == 5,
          f"{state.hessian_done} {state.hessian_total}")
    state.feed_line("\t<< Calculating gradient on displaced geometry   1 (of 5) >>")
    check("a second distinct one advances the count", state.hessian_done == 2,
          f"{state.hessian_done}")
    state.feed_line("\t<< Calculating gradient on displaced geometry   2 (of 5) >>")
    check("and a third", state.hessian_done == 3, f"{state.hessian_done}")
    state.feed_line("\t<< Calculating gradient on displaced geometry   3 (of 5) >>")
    check("a repeated displacement is counted once", state.hessian_done == 3,
          f"{state.hessian_done}")
    state.feed_line("VIBRATIONAL FREQUENCIES")
    check("the result block clears the progress",
          state.hessian_done is None and state.hessian_total is None,
          f"{state.hessian_done} {state.hessian_total}")
    state.feed_line("                           ORCA NUMERICAL FREQUENCIES")
    state.feed_line("\t<< Calculating gradient on displaced geometry   7 (of 9) >>")
    check("a second Hessian starts over with its own total",
          state.hessian_done == 1 and state.hessian_total == 9,
          f"{state.hessian_done} {state.hessian_total}")


def test_an_incomplete_numerical_hessian_is_flagged():
    print("\nan interrupted numerical Hessian is flagged as incomplete")
    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, """
ORCA NUMERICAL FREQUENCIES
\t<< Calculating gradient on displaced geometry 1 (of 6) >>
\t<< Calculating gradient on displaced geometry 2 (of 6) >>
WARNING: It seems that the Numerical calculation ISN'T COMPLETE!
""")
    report = build_report(_report_job(
        state, "! B97-3c NumFreq\n* xyz 0 1\nH 0 0 0\n*\n", Liveness(False, "process")))
    check("the parser records ORCA's incomplete warning",
          state.numerical_incomplete is True)
    check("the report carries it", report.to_dict()["hessian_incomplete"] is True)
    check("and it is an attention flag",
          "hessian_incomplete" in {f["code"] for f in report.to_dict()["attention"]})
    check("with freq_missing silent: the more specific flag speaks",
          "freq_missing" not in {f["code"] for f in report.to_dict()["attention"]})


def test_the_steps_pane_shows_the_latest_cycle():
    print("\nthe geometry-steps pane shows the latest cycle")
    state = JobState(path=Path("/nonexistent"))
    for c in range(1, 11):
        _cycle(state, c)
        _feed(state, f"""
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        {0.01 / c:.10f}            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      YES
""")
    lines = render_steps_markup(steps_rows(state)).split("\n")
    check("one row per cycle, header and tolerances above",
          len(lines) == STEP_ROWS + 2, f"{len(lines)} lines")
    check("and the last row is the newest cycle", lines[-1].lstrip().startswith("10 "),
          lines[-1])


def test_the_input_names_charge_and_multiplicity():
    print("\nthe input names charge and multiplicity, in each syntax")
    job = parse_input("""
# a comment with * xyz 9 9 in it
! B3LYP def2-SVP OptTS Freq PAL8
* xyz -1 2
H 0 0 0
*
""")
    check("the * xyz line", (job.charge, job.mult) == (-1, 2), f"{job.charge} {job.mult}")
    check("run types split from the method",
          job.run_types == ["OptTS", "Freq"] and job.method == "B3LYP def2-SVP",
          f"{job.run_types} / {job.method}")
    check("PAL8 is the processor count", job.nprocs == 8)

    job = parse_input("! r2SCAN-3c Opt\n*xyzfile 0 3 geom.xyz\n")
    check("*xyzfile with no space", (job.charge, job.mult) == (0, 3))

    job = parse_input("! HF\n%coords\n  CTyp xyz\n  Charge 1\n  Mult 2\n  coords\n  end\nend\n")
    check("the %coords block", (job.charge, job.mult) == (1, 2))

    job = parse_input("""
! QM/XTB r2SCAN-3c Opt
%qmmm
  QMAtoms {0:5} end
  Charge_Total -1
  Mult_Total 1
end
%geom
  Scan
    B 0 1 = 1.0, 2.0, 5
  end
end
* xyz 0 1
*
""")
    check("a multilayer job carries the whole system's charge and multiplicity too",
          job.multilayer and job.layers == {"total": (-1, 1)} and (job.charge, job.mult) == (0, 1),
          f"{job.layers}")
    check("and a %geom Scan is a run type", "Scan" in job.run_types)
    check("the spin is named", describe_spin(-1, 2) == "charge -1 · doublet")


def test_the_basis_is_the_one_orca_reports():
    print("\nthe basis is the orbital basis ORCA reports, a composite method's included")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
----- Orbital basis set information -----
Your calculation utilizes the basis: def2-mTZVP
   Stefan Grimme, ...

----- AuxJ basis set information -----
Your calculation utilizes the auxiliary basis: def2-mTZVP/J
""")
    check("the orbital basis, and not the RI auxiliary one",
          state.basis == "def2-mTZVP", f"{state.basis}")

    job = _report_job(state, "! B97-3c Opt\n* xyz 0 1\n*\n", Liveness(True, "process"))
    text = render_markup(build_report(job))
    check("and the summary names it alone",
          "basis  def2-mTZVP\n" in text and "/J" not in text, text)


SYNTHETIC_OUTPUT = """\
----- Orbital basis set information -----
Your calculation utilizes the basis: def2-SVP
QM1 Subsystem      ...  0 1
                         2
Composition done
   1   -75.9000000000   0.000000e+00  0.1
   2   -75.9500000000  -5.000000e-02  0.01
There is 1 parameter to be scanned.
There will be   2 constrained geometry optimizations.
         *************************************************************
         *               RELAXED SURFACE SCAN STEP   1               *
         *                 Bond (0, 1)  :   1.00000000           *
         *************************************************************
some ordinary line that mentions a gradient and a step
         *                GEOMETRY OPTIMIZATION CYCLE   1            *
CARTESIAN COORDINATES (ANGSTROEM)
---------------------------------
  O      0.000000    0.000000    0.000000
  H      0.960000    0.000000    0.000000
  H     -0.240000    0.930000    0.000000

FINAL SINGLE POINT ENERGY (L-QM2)     -1.000000
FINAL SINGLE POINT ENERGY      -75.960000
FINAL SINGLE POINT ENERGY (QM/QM2)     -80.000000
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        0.0004500000            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      YES
        Hessian has     1 negative eigenvalue
   3   -80.1000000000   0.000000e+00  0.1
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

     0:       0.00 cm**-1
     6:    -229.18 cm**-1  ***imaginary mode***
     7:     155.00 cm**-1

------------
                 ****ORCA TERMINATED NORMALLY****
"""


def _state_fields(state):
    import dataclasses
    from collections import deque

    def norm(v):
        if dataclasses.is_dataclass(v):
            return tuple((f.name, norm(getattr(v, f.name))) for f in dataclasses.fields(v))
        if isinstance(v, (list, tuple, deque)):
            return tuple(norm(x) for x in v)
        if isinstance(v, dict):
            return tuple(sorted((k, norm(x)) for k, x in v.items()))
        if isinstance(v, set):
            return tuple(sorted(v))
        return v
    return {f.name: norm(getattr(state, f.name)) for f in dataclasses.fields(state)}


def test_the_fast_path_reads_what_the_line_path_reads():
    print("\nfeed_text and chunked reads leave the state feed_line would")
    import tempfile
    from orcamon.core.parser import read_appended

    reference = JobState(path=Path("/nonexistent"))
    for line in SYNTHETIC_OUTPUT.split("\n")[:-1]:
        reference.feed_line(line)
    expected = _state_fields(reference)
    check("the reference parse read what it should",
          reference.basis == "def2-SVP" and reference.qm_atom_indices == {0, 1, 2}
          and reference.final_energy == -80.0 and reference.imaginary_freqs == [-229.18]
          and len(reference.convergence_history) == 1 and len(reference.scf_iterations) == 2
          and reference.scan_values == {1: 1.0} and reference.normal_completion,
          f"{reference.basis} {reference.qm_atom_indices} {reference.final_energy} "
          f"{reference.imaginary_freqs} {len(reference.scf_iterations)}")

    whole = JobState(path=Path("/nonexistent"))
    whole.feed_text(SYNTHETIC_OUTPUT)
    differ = [k for k, v in _state_fields(whole).items() if v != expected[k]]
    check("one feed_text of the whole output", not differ, f"{differ}")

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "job.out"
        out.write_text(SYNTHETIC_OUTPUT)
        for chunk in (1, 7, 64, 1 << 20):
            state = JobState(path=Path("/nonexistent"))
            read_appended(state, out, chunk_bytes=chunk)
            got = _state_fields(state)
            differ = [k for k, v in got.items() if k != "offset" and v != expected[k]]
            check(f"read in {chunk}-byte chunks", not differ and state.offset == out.stat().st_size,
                  f"{differ}")


MAYER_OUT = """\
CARTESIAN COORDINATES (ANGSTROEM)
---------------------------------
  O      0.000000    0.000000    0.000000
  H      0.960000    0.000000    0.000000
  H     -0.240000    0.930000    0.000000

  Mayer bond orders larger than 0.100000
B(  0-O ,  1-H ) :   0.9963 B(  0-O ,  2-H ) :   0.9961 

"""


def test_mayer_bond_orders_are_read():
    print("\nORCA's Mayer bond orders and link-atom count are read")
    line_state = JobState(path=Path("/nonexistent"))
    for line in MAYER_OUT.split("\n")[:-1]:
        line_state.feed_line(line)
    text_state = JobState(path=Path("/nonexistent"))
    text_state.feed_text(MAYER_OUT)
    for path, state in (("feed_line", line_state), ("feed_text", text_state)):
        check(f"{path} keeps the two pairs ORCA printed",
              state.points[-1].bond_orders == {(0, 1): 0.9963, (0, 2): 0.9961},
              f"{state.points[-1].bond_orders}")
        check(f"{path} closes the block at its blank line",
              state._in_mayer_block is False)

    rows = JobState(path=Path("/nonexistent"))
    rows.feed_text(
        "  Mayer bond orders larger than 0.100000\n"
        "B(  0-O ,  1-H ) :   0.9963 B(  2-C ,  8-C ) :   0.8311 \n"
        "B(  5-C , 13-O ) :   0.2359 \n"
        "\n"
    )
    check("a second row's pair joins the first row's two",
          rows.points[-1].bond_orders == {(0, 1): 0.9963, (2, 8): 0.8311, (5, 13): 0.2359},
          f"{rows.points[-1].bond_orders}")

    link = JobState(path=Path("/nonexistent"))
    link.feed_line("Number of link atoms                   ... 2")
    check("the link-atom count is read", link.link_atoms == 2, f"{link.link_atoms}")


def test_bond_orders_map_and_classify():
    print("\nbond orders map to the shown geometry and name the disagreements (D8-D10)")
    import tempfile

    from orcamon.core.bondorders import (
        BondOrders, disagreements, for_point, order, read_wbo,
    )
    from orcamon.core.geometry import FileGeometry, bonds
    from orcamon.core.parser import GeometryPoint

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)

        wbo = d / "xtb_slurm.wbo"
        wbo.write_text("           2           1  0.96244885145753034     \n"
                       "           3           1  0.95\n")
        check("an xtb wbo maps 1-based pairs to 0-based with i < j",
              read_wbo(wbo, 3) == {(0, 1): 0.96244885145753034, (0, 2): 0.95},
              f"{read_wbo(wbo, 3)}")
        check("an index outside the geometry refuses the whole file",
              read_wbo(wbo, 2) is None, f"{read_wbo(wbo, 2)}")
        check("a missing file has no orders", read_wbo(d / "absent.wbo", 3) is None)
        bad = d / "bad.wbo"
        bad.write_text("1 2 not-a-number\n")
        check("a line that does not parse refuses the whole file",
              read_wbo(bad, 3) is None, f"{read_wbo(bad, 3)}")

        (d / "job.inp").write_text("! B97-3c\n* xyz 0 1\nH 0 0 0\n*\n")
        job = Job(d, "job", d.parent)
        atoms = [("C", float(k), 0.0, 0.0) for k in range(5)]
        point = GeometryPoint(None, 1, atoms=atoms,
                              bond_orders={(0, 1): 1.2, (0, 2): 0.9})
        job.state.qm_atom_indices = {1, 3}
        job.state.link_atoms = 1
        bo = for_point(job, point)
        check("a whole-system point maps the printed QM numbers through sorted(qm)",
              bo is not None and bo.source == "Mayer" and bo.orders == {(1, 3): 1.2}
              and bo.covered == frozenset({1, 3}),
              f"{bo.source} {bo.orders} {bo.covered}")
        check("order() answers for a covered pair and refuses an uncovered one",
              order(bo, 1, 3) == 1.2 and order(bo, 0, 1) is None,
              f"{order(bo, 1, 3)} {order(bo, 0, 1)}")

        subsystem = GeometryPoint(
            None, 1, atoms=[("C", float(k), 0.0, 0.0) for k in range(3)],
            bond_orders={(0, 1): 1.2, (0, 2): 0.9})
        sub_bo = for_point(job, subsystem)
        check("the subsystem point keeps the printed numbers and covers it whole",
              sub_bo.orders == {(0, 1): 1.2, (0, 2): 0.9}
              and sub_bo.covered == frozenset({0, 1, 2}),
              f"{sub_bo.orders} {sub_bo.covered}")

        job.state.qm_atom_indices = None
        plain = for_point(job, point)
        check("a job with no QM layer keeps the raw orders and covers every atom",
              plain.orders == {(0, 1): 1.2, (0, 2): 0.9}
              and plain.covered == frozenset(range(5)),
              f"{plain.orders} {plain.covered}")

        xtb = Job(d, "xtb_slurm", d.parent, program="xtb")
        xtb.file_geometry = FileGeometry([("O", 0.0, 0.0, 0.0),
                                          ("H", 0.96, 0.0, 0.0),
                                          ("H", -0.24, 0.93, 0.0)], "xtbopt.xyz")
        xtb.state.result_geometry_file = "xtbopt.xyz"
        xtb.state.namespace = "xtb_slurm"
        xtb_bo = for_point(xtb, xtb.file_geometry)
        check("an xtb run's own result geometry reads its namespace's wbo",
              xtb_bo is not None and xtb_bo.source == "Wiberg"
              and xtb_bo.orders == {(0, 1): 0.96244885145753034, (0, 2): 0.95}
              and xtb_bo.covered == frozenset({0, 1, 2}),
              f"{xtb_bo.source} {xtb_bo.orders} {xtb_bo.covered}")
        check("a point with no printed block has no orders",
              for_point(job, GeometryPoint(None, 1, atoms=atoms)) is None)

    both = BondOrders("Mayer", {(0, 1): 0.9, (3, 4): 0.3, (1, 7): 0.25},
                      frozenset(range(10)))
    found = disagreements(SELECT_ATOMS, bonds(SELECT_ATOMS), both)
    rows = {(i, j): (distance, value, kind) for i, j, distance, value, kind in found}
    check("a distance bond at or above WEAK_BELOW is not named",
          (0, 1) not in rows, f"{rows.get((0, 1))}")
    check("a distance bond the block omits is weak at 0.0",
          rows.get((0, 2), (None, None, None))[1:] == (0.0, "weak"),
          f"{rows.get((0, 2))}")
    check("a distance bond below WEAK_BELOW is weak with its printed order",
          rows.get((3, 4), (None, None, None))[1:] == (0.3, "weak"),
          f"{rows.get((3, 4))}")
    partial = [row for row in found if row[4] == "partial"]
    check("an unbonded pair at PARTIAL_FROM is partial at its distance",
          len(partial) == 1 and partial[0][:2] == (1, 7)
          and abs(partial[0][2] - 3.5) < 1e-9 and partial[0][3:] == (0.25, "partial"),
          f"{partial}")
    check("the rows are sorted by (i, j)",
          [(i, j) for i, j, *_ in found] == sorted((i, j) for i, j, *_ in found),
          f"{[(i, j) for i, j, *_ in found]}")


def test_xtb_bond_orders_follow_the_namespace():
    print("\nan xtb run's wbo is named by its command line, not the job's stem (D9)")
    import tempfile

    from orcamon.core.bondorders import for_point

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "slurm-7.out").write_text(XTB_OPT_LOG)
        (d / "xtbopt.xyz").write_text(WATER_XYZ)
        (d / "wbo").write_text("           2           1  0.9\n")
        job = Job(d, "slurm-7", d.parent, program="xtb", log="slurm-7.out")
        job.refresh(Liveness(False, "process"))
        bo = for_point(job, job.file_geometry)
        check("a run whose command line named no namespace reads the plain wbo",
              bo is not None and bo.source == "Wiberg"
              and bo.orders == {(0, 1): 0.9} and bo.covered == frozenset({0, 1, 2}),
              f"{bo and (bo.source, bo.orders, bo.covered)}")

        job.state.namespace = "fast"
        (d / "fast.wbo").write_text("           3           1  0.7\n")
        fast = for_point(job, job.file_geometry)
        check("a run with a namespace reads <namespace>.wbo",
              fast is not None and fast.orders == {(0, 2): 0.7},
              f"{fast and fast.orders}")

        (d / "fast.wbo").unlink()
        check("a namespaced run does not fall back to the plain wbo",
              for_point(job, job.file_geometry) is None)


def test_normal_modes_are_parsed():
    print("\nan imaginary mode's printed displacement vector is read from NORMAL MODES")
    state = JobState(path=Path("/nonexistent"))
    state.feed_text("""\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:     10.00 cm**-1
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.100000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       0.200000   0.000000   0.000000   0.000000   0.000000   0.000000
      2      -0.300000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       0.400000   0.000000   0.000000   0.000000   0.000000   0.000000
      4      -0.500000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       0.600000   0.000000   0.000000   0.000000   0.000000   0.000000

""")
    check("one imaginary mode is stored",
          state.modes is not None and len(state.modes) == 1, f"{state.modes}")
    check("with ORCA's own mode number and its signed frequency",
          state.modes is not None and state.modes[0].index == 0 and state.modes[0].cm1 == -100.0,
          f"{state.modes}")
    check("and the 3N printed values, coordinate-major",
          state.modes is not None
          and state.modes[0].vector == [0.1, 0.2, -0.3, 0.4, -0.5, 0.6],
          f"{state.modes[0].vector if state.modes else None}")


def test_normal_modes_keep_only_imaginary():
    print("\nonly the imaginary modes' columns of a NORMAL MODES block are kept")
    state = JobState(path=Path("/nonexistent"))
    state.feed_text("""\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:    -50.00 cm**-1  ***imaginary mode***
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.100000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       0.200000   0.000000   0.000000   0.000000   0.000000   0.000000
      2      -0.300000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       0.400000   0.000000   0.000000   0.000000   0.000000   0.000000
      4      -0.500000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       0.600000   0.000000   0.000000   0.000000   0.000000   0.000000

""")
    check("both imaginary modes, and neither real one",
          state.modes is not None and [m.index for m in state.modes] == [0, 1], f"{state.modes}")


def test_normal_modes_take_the_last_block():
    print("\na later Hessian's NORMAL MODES block replaces the earlier one's")
    state = JobState(path=Path("/nonexistent"))
    state.feed_text("""\
VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:   -100.00 cm**-1  ***imaginary mode***
    1:     10.00 cm**-1
    2:     20.00 cm**-1
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      1       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      2       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      3       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      4       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000
      5       1.000000   0.000000   0.000000   0.000000   0.000000   0.000000

VIBRATIONAL FREQUENCIES
-----------------------

Scaling factor for frequencies =  1.000000000  (already applied!)

    0:     10.00 cm**-1
    1:     20.00 cm**-1
    2:   -200.00 cm**-1  ***imaginary mode***
    3:     30.00 cm**-1
    4:     40.00 cm**-1
    5:     50.00 cm**-1

NORMAL MODES
------------

These modes are the Cartesian displacements weighted by the diagonal matrix
M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom
Thus, these vectors are normalized but *not* orthogonal

                  0          1          2          3          4          5
      0       0.000000   0.000000   0.100000   0.000000   0.000000   0.000000
      1       0.000000   0.000000   0.200000   0.000000   0.000000   0.000000
      2       0.000000   0.000000   0.300000   0.000000   0.000000   0.000000
      3       0.000000   0.000000   0.400000   0.000000   0.000000   0.000000
      4       0.000000   0.000000   0.500000   0.000000   0.000000   0.000000
      5       0.000000   0.000000   0.600000   0.000000   0.000000   0.000000

""")
    check("only the second Hessian's mode 2 survives",
          state.modes is not None and state.modes[0].index == 2 and state.modes[0].cm1 == -200.0,
          f"{state.modes}")


_MODE_FREQS = [0.0, 0.0, 0.0, -150.0, 100.0, 50.0, 300.0, 200.0, 400.0]
_MODE_VECTORS = {
    0: [0.0] * 9, 1: [0.0] * 9, 2: [0.0] * 9,
    3: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3],
    4: [0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0],
    5: [0.0, 0.0, 0.4, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0],
    6: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.2, 0.0],
    7: [0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    8: [0.0, 0.1, 0.0, 0.0, 0.1, 0.0, 0.0, 0.1, 0.0],
}


def _modes_block(freqs, vectors):
    """A VIBRATIONAL FREQUENCIES block and its NORMAL MODES block as ORCA
    prints them: six mode columns per sub-block, every coordinate repeated."""
    lines = ["VIBRATIONAL FREQUENCIES", "-----------------------", "",
             "Scaling factor for frequencies =  1.000000000  (already applied!)", ""]
    for i, f in enumerate(freqs):
        lines.append(f"{i:5d}:  {f:8.2f} cm**-1" + ("  ***imaginary mode***" if f < 0 else ""))
    lines += ["", "NORMAL MODES", "------------", "",
              "These modes are the Cartesian displacements weighted by the diagonal matrix",
              "M(i,i)=1/sqrt(m[i]) where m[i] is the mass of the displaced atom",
              "Thus, these vectors are normalized but *not* orthogonal", ""]
    n = len(freqs)
    for start in range(0, n, 6):
        cols = list(range(start, min(start + 6, n)))
        lines.append("            " + "".join(f"{c:11d}" for c in cols))
        for coord in range(n):
            lines.append(f"{coord:6d}     " + "".join(f"{vectors[c][coord]:11.6f}" for c in cols))
    lines += ["", ""]
    return "\n".join(lines) + "\n"


def test_every_mode_of_a_final_block_is_kept():
    print("\nevery non-zero mode of a final Hessian is kept, packed")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, _modes_block(_MODE_FREQS, _MODE_VECTORS))
    state.feed_line("")  # `_feed` strips the fixture's trailing blank line
    check("every non-zero mode of the final block, by ORCA's index",
          state.normal_modes is not None
          and [m.index for m in state.normal_modes] == [3, 4, 5, 6, 7, 8],
          f"{state.normal_modes}")
    check("mode 5's printed vector, in a packed array",
          state.normal_modes is not None
          and state.normal_modes[2].vector
          == array("d", [0.0, 0.0, 0.4, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0])
          and state.normal_modes[2].vector.typecode == "d")
    check("while the imaginary mode stays a list in `modes`",
          state.modes is not None and [m.index for m in state.modes] == [3]
          and isinstance(state.modes[0].vector, list))

    interim = JobState(path=Path("/nonexistent"))
    _feed(interim, "         *                GEOMETRY OPTIMIZATION CYCLE   3            *")
    _feed(interim, _modes_block(_MODE_FREQS, _MODE_VECTORS))
    interim.feed_line("")
    check("an intermediate Hessian's block keeps only the imaginary modes",
          interim.freqs_final is False and interim.normal_modes is None
          and interim.modes is not None and [m.index for m in interim.modes] == [3])

    second = dict(_MODE_VECTORS)
    second[4] = [0.0, 0.0, 0.0, 0.0, 0.7, 0.0, 0.0, 0.0, 0.0]
    replaced = JobState(path=Path("/nonexistent"))
    _feed(replaced, _modes_block(_MODE_FREQS, _MODE_VECTORS))
    _feed(replaced, _modes_block(_MODE_FREQS, second))
    replaced.feed_line("")
    check("a later final block replaces the earlier one's modes",
          replaced.normal_modes is not None and replaced.normal_modes[1].vector[4] == 0.7)

    whole = JobState(path=Path("/nonexistent"))
    whole.feed_text(_modes_block(_MODE_FREQS, _MODE_VECTORS))
    check("feed_text keeps the same modes as feeding the lines",
          whole.normal_modes is not None and state.normal_modes is not None
          and [m.index for m in whole.normal_modes] == [m.index for m in state.normal_modes]
          and all(a.vector == b.vector for a, b in zip(whole.normal_modes, state.normal_modes)))

    lines = _modes_block(_MODE_FREQS, _MODE_VECTORS).split("\n")
    after = lines.index("NORMAL MODES")
    row4 = next(i for i, ln in enumerate(lines) if i > after and ln[:6].strip() == "4")
    partial = JobState(path=Path("/nonexistent"))
    _feed(partial, "\n".join(lines[: row4 + 1]))
    partial.feed_line("")
    check("a block cut off mid-print stores no modes",
          partial.normal_modes is None)


def test_modes_are_found_and_described():
    print("\nany mode of a final Hessian is found by ORCA's number and its atoms ranked")
    from orcamon.core import vibrations

    atoms3 = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    rnd = lambda rows: [(a, e, round(r, 4)) for a, e, r in rows]

    state = JobState(path=Path("/nonexistent"))
    _feed(state, _modes_block(_MODE_FREQS, _MODE_VECTORS))
    state.feed_line("")  # `_feed` strips the fixture's trailing blank line

    check("real_modes lists the final Hessian's real modes lowest frequency first",
          [m.index for m in vibrations.real_modes(state)] == [5, 4, 7, 6, 8],
          f"{[m.index for m in vibrations.real_modes(state)]}")
    found = [vibrations.find_mode(state, i) for i in (3, 5)]
    check("find_mode returns ORCA's own mode, imaginary or real, and None otherwise",
          all(m is not None for m in found)
          and found[0].cm1 == -150.0 and found[1].cm1 == 50.0
          and vibrations.find_mode(state, 0) is None
          and vibrations.find_mode(state, 99) is None,
          f"{found}")
    check("participation ranks the imaginary mode's atoms largest first",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 3)))
          == [(2, "H", 1.0), (1, "H", 0.6667), (0, "O", 0.3333)])
    check("an atom the mode leaves still is dropped, not ranked last",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 5)))
          == [(0, "O", 1.0), (1, "H", 0.75)])
    check("equal displacements tie by atom index",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 8)))
          == [(0, "O", 1.0), (1, "H", 1.0), (2, "H", 1.0)])
    check("top keeps only the largest atom",
          rnd(vibrations.participation(atoms3, None, vibrations.find_mode(state, 3), top=1))
          == [(2, "H", 1.0)])
    check("available_text starts with the imaginary list, then the real range",
          vibrations.available_text(state) == "available: [3] imaginary; real: 5 modes, 4-8",
          f"{vibrations.available_text(state)!r}")

    interim = JobState(path=Path("/nonexistent"))
    _feed(interim, "         *                GEOMETRY OPTIMIZATION CYCLE   3            *")
    _feed(interim, _modes_block(_MODE_FREQS, _MODE_VECTORS))
    interim.feed_line("")
    check("an intermediate Hessian offers no real mode",
          vibrations.real_modes(interim) == []
          and vibrations.find_mode(interim, 5) is None)


def test_measurements_follow_the_iupac_convention():
    print("\nmeasure: distances, angles and dihedrals by ORCA's 0-based atom numbers")
    from orcamon.core.geometry import describe_measurement, measure, parse_atom_list

    check("two atoms give their distance in angstroms",
          measure([("H", 0.0, 0.0, 0.0), ("H", 3.0, 4.0, 0.0)], (0, 1)) == ("distance", 5.0))

    kind, value = measure([("H", 1.0, 0.0, 0.0), ("H", 0.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)], (0, 1, 2))
    check("three atoms give the angle at the middle one",
          kind == "angle" and round(value, 4) == 90.0, f"{kind} {value}")

    a, b, c = ("H", 1.0, 0.0, 0.0), ("H", 0.0, 0.0, 0.0), ("H", 0.0, 0.0, 1.0)
    check("a dihedral of 60 degrees stays positive",
          round(measure([a, b, c, ("H", 0.5, 0.8660254037844386, 1.0)], (0, 1, 2, 3))[1], 4) == 60.0)
    check("its eclipsed mirror is -120 degrees",
          round(measure([a, b, c, ("H", -0.5, -0.8660254037844386, 1.0)], (0, 1, 2, 3))[1], 4) == -120.0)
    check("measuring the same four atoms backwards leaves the sign",
          round(measure([a, b, c, ("H", 0.5, 0.8660254037844386, 1.0)], (3, 2, 1, 0))[1], 4) == 60.0)

    w = [("O", 0.2, 0.0, 0.0), ("H", 1.16, 0.0, 0.0), ("H", -0.04, 0.93, 0.0)]

    def refusal(indices):
        try:
            measure(w, indices)
        except ValueError as exc:
            return str(exc)
        return "<no error>"

    check("a count outside 2-4, an absent atom and a repeat are refused",
          refusal([0]) == "measure takes 2 to 4 atoms, got 1"
          and refusal([0, 5]) == "atom 5 is out of range: the geometry has 3 atoms (0-2)"
          and refusal([0, 0]) == "an atom is named twice"
          and refusal([0, 1, 2, 0, 1]) == "measure takes 2 to 4 atoms, got 5")

    check("a description names one atom by element, 2-4 by measurement",
          describe_measurement(w, [1, 0, 2]) == "angle 1-0-2: 104.5°"
          and describe_measurement(w, [0, 1]) == "distance 0-1: 0.960 Å"
          and describe_measurement(w, [2]) == "atom 2 H"
          and describe_measurement(w, [0, 9]) == "")

    def parse(text, n=None):
        try:
            return parse_atom_list(text, n)
        except ValueError as exc:
            return str(exc)

    check("an atom list is split on spaces and commas and bounded to four",
          parse("129, 55", 200) == (129, 55)
          and parse("  ", 3) == ()
          and parse("1 2 3 4 5", 200) == "at most 4 atoms: 2 measure a distance, 3 an angle, 4 a dihedral"
          and parse("a", 3) == "not an atom number: 'a'"
          and parse("1 1", 3) == "an atom is named twice"
          and parse("7", 3) == "atom 7 is out of range: the geometry has 3 atoms (0-2)")


def test_mode_offsets_fill_the_whole_structure():
    print("\na whole-structure mode moves its largest atom by MODE_AMPLITUDE_ANGSTROM")
    import math
    from orcamon.core import vibrations
    from orcamon.core.parser import NormalMode

    mode = NormalMode(index=0, cm1=-100.0, vector=[0.0, 0.0, 0.0, 3.0, 4.0, 0.0])
    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)]
    offs = vibrations.offsets(atoms, None, mode)
    check("a mode over two atoms maps directly onto the two displayed atoms",
          offs is not None)
    length = math.sqrt(sum(c * c for c in offs[1])) if offs else 0.0
    check("the 3-4-0 atom travels MODE_AMPLITUDE_ANGSTROM",
          abs(length - vibrations.MODE_AMPLITUDE_ANGSTROM) < 1e-12, f"{length}")
    check("and the atom the mode does not move stays at zero",
          offs is not None and offs[0] == (0.0, 0.0, 0.0),
          f"{offs[0] if offs else None}")


def test_mode_offsets_map_onto_the_qm_subset():
    print("\na QM-layer mode lands on the displayed QM atoms, not the environment")
    import math
    from orcamon.core import vibrations
    from orcamon.core.parser import NormalMode

    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
             ("H", 2.0, 0.0, 0.0), ("H", 3.0, 0.0, 0.0)]
    mode = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5])
    offs = vibrations.offsets(atoms, {1, 3}, mode)
    check("a two-atom mode maps through the two QM atoms of four",
          offs is not None)
    first = math.sqrt(sum(c * c for c in offs[1])) if offs else 0.0
    second = math.sqrt(sum(c * c for c in offs[3])) if offs else 0.0
    check("atom 1 carries the largest row at the amplitude and atom 3 the smaller one",
          abs(first - vibrations.MODE_AMPLITUDE_ANGSTROM) < 1e-12
          and 0.0 < second < vibrations.MODE_AMPLITUDE_ANGSTROM,
          f"{first} {second}")
    check("and the two environment atoms are unmoved",
          offs is not None and offs[0] == (0.0, 0.0, 0.0) and offs[2] == (0.0, 0.0, 0.0),
          f"{offs}")


def test_mode_offsets_refuse_a_mismatched_mode():
    print("\na mode matching neither the structure nor its QM subset is refused")
    from orcamon.core import vibrations
    from orcamon.core.parser import NormalMode

    mode = NormalMode(index=0, cm1=-100.0, vector=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0])
    atoms = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 2.0, 0.0, 0.0)]
    check("three displayed atoms, no QM set, a two-atom mode: None",
          vibrations.offsets(atoms, None, mode) is None)


def test_the_sine_phase_displaces_atoms():
    print("\nthe sine phase starts at zero and displaces the atoms by the offsets")
    from orcamon.core import vibrations

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.5, 0.0, 0.0)]
    offs = [(0.0, 0.0, 0.0), (0.25, -0.5, 0.0)]
    check("sin at t=0 is zero", vibrations.phase_sine(0.0) == 0.0)
    check("at sine 1 the atoms land on atoms + offsets",
          vibrations.displaced(atoms, offs, 1.0)
          == [("O", 0.0, 0.0, 0.0), ("H", 0.75, -0.5, 0.0)],
          f"{vibrations.displaced(atoms, offs, 1.0)}")


def test_two_geometries_compare_by_rmsd_and_movers():
    print("\ncompare: the RMSD and the atoms that moved most, with no alignment")
    import math

    from orcamon.core import geometry

    a = [("O", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0), ("H", 0.0, 1.0, 0.0)]
    b = [("O", 0.0, 0.0, 0.0), ("H", 1.0, 1.0, 0.0), ("H", 0.0, 1.0, 0.0)]
    moves = geometry.displacements(a, b)
    check("per-atom displacement, largest first, ties by atom number",
          moves == [(1, "H", 1.0), (0, "O", 0.0), (2, "H", 0.0)],
          f"{moves}")
    check("the RMSD is the root-mean-square of those displacements",
          abs(geometry.rmsd(a, b) - math.sqrt(1.0 / 3.0)) < 1e-12,
          f"{geometry.rmsd(a, b)}")
    check("a geometry compared with itself is zero",
          geometry.rmsd(a, a) == 0.0 and geometry.displacements(a, a)[0][2] == 0.0,
          f"{geometry.rmsd(a, a)}")
    try:
        geometry.rmsd(a, b[:2])
        error = ""
    except ValueError as exc:
        error = str(exc)
    check("a count mismatch is refused, never mapped",
          "3" in error and "2" in error, f"{error!r}")


def test_the_mode_geometry_falls_back_to_an_alternate():
    print("\na mode that misses the pane's geometry is drawn on the alternate")
    from orcamon.core import vibrations
    from orcamon.core.parser import NormalMode

    pane = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0)]
    alternate = [("H", 0.0, 0.0, 0.0), ("H", 1.0, 0.0, 0.0),
                 ("H", 2.0, 0.0, 0.0), ("H", 3.0, 0.0, 0.0)]
    mode4 = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5,
                                                     0.0, 0.0, 0.0, 0.0, 0.0, 1.0])
    mode2 = NormalMode(index=0, cm1=-100.0, vector=[3.0, 4.0, 0.0, 0.0, 0.0, 2.5])
    check("a four-atom mode takes the four-atom alternate over the two-atom pane",
          vibrations.mode_geometry([pane, alternate], None, mode4) == (alternate, None),
          f"{vibrations.mode_geometry([pane, alternate], None, mode4)}")
    check("with only the pane it is refused",
          vibrations.mode_geometry([pane], None, mode4) is None)
    check("and a two-atom mode still takes the pane",
          vibrations.mode_geometry([pane, alternate], None, mode2) == (pane, None),
          f"{vibrations.mode_geometry([pane, alternate], None, mode2)}")


def test_the_qm_map_needs_indices_that_fit():
    print("\nQM indices that run past the drawn structure do not map onto it")
    from orcamon.core import vibrations
    from orcamon.core.parser import NormalMode

    pane = [("H", float(i), 0.0, 0.0) for i in range(19)]
    alternate = [("H", float(i), 0.0, 0.0) for i in range(137)]
    mode = NormalMode(index=6, cm1=-379.28, vector=[0.01] * 51)
    qm = {61, 64, 120, 121, 122, 124, 125, 126, 128, 129, 130, 131, 132, 133, 134, 135, 136}
    check("a 17-index QM map running to 136 does not fit a 19-atom pane",
          vibrations.target_indices(19, 17, qm) is None,
          f"{vibrations.target_indices(19, 17, qm)}")
    check("so the mode is drawn on the 137-atom alternate instead",
          vibrations.mode_geometry([pane, alternate], qm, mode) == (alternate, qm),
          f"{vibrations.mode_geometry([pane, alternate], qm, mode)}")


def _mode_job(root, stem, atoms=None, *, freqs=None, vectors=None, qm=None,
              inp=None, xyz=None, written=None):
    """A parsed Job for the resolver tests: the geometry the log printed
    (`atoms` -- the QM block of a multilayer job), a final Hessian of `freqs`
    and `vectors`, the input `inp` with its coordinates file `xyz` (a name and
    the atoms in it), and the whole-system geometry `written` as `(atoms,
    source)`, standing in for what a refresh would have read from the file the
    job wrote or the input names. No terminal and no refresh, so the file
    geometry is exactly the one given."""
    from orcamon.core.geometry import FileGeometry

    where = Path(root) / stem
    where.mkdir(parents=True)
    if inp is not None:
        (where / f"{stem}.inp").write_text(inp)
    if xyz is not None:
        name, coords = xyz
        (where / name).write_text(
            f"{len(coords)}\n{name}\n"
            + "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n" for el, x, y, z in coords))
    state = JobState(path=where, stem=stem)
    if atoms:
        _feed(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
        for el, x, y, z in atoms:
            state.feed_line(f"  {el:<2} {x:16.9f} {y:16.9f} {z:16.9f}")
        state.feed_line("")
    if freqs:
        _feed(state, _modes_block(list(freqs), vectors))
        state.feed_line("")
    if qm is not None:
        state.qm_atom_indices = set(qm)
    job = Job(where, stem, Path("/"), label=stem)
    job.state, job.parsed = state, True
    job.input = parse_input(inp) if inp is not None else None
    if written is not None:
        job.file_geometry = FileGeometry(list(written[0]), written[1])
    return job


def test_resolve_mode_names_the_structure_a_mode_is_drawn_on():
    print("\nresolve_mode returns the structure a mode is drawn on, or the refusal")
    import tempfile
    from orcamon.core import vibrations

    def hessian(n_modes, n_atoms, moving):
        """`(freqs, vectors)`: `n_modes` all-real frequencies -- one per mode,
        ORCA's own numbering -- of which `moving` carries a displacement
        pattern for `n_atoms`, the rest print nothing."""
        freqs = [float(i + 1) for i in range(n_modes)]
        vectors = {i: [0.0] * (3 * n_atoms) for i in range(n_modes)}
        vectors[moving] = [0.1] * (3 * n_atoms)
        return freqs, vectors

    atoms3 = [("C", float(i), 0.0, 0.0) for i in range(3)]
    atoms4 = [("C", float(i), 0.0, 0.0) for i in range(4)]
    atoms8 = [("C", float(i), 0.0, 0.0) for i in range(8)]
    f9, v9 = hessian(9, 3, 3)
    f12, v12 = hessian(12, 4, 11)
    f24, v24 = hessian(24, 8, 23)
    multilayer = ("! QM/XTB r2SCAN-3c Opt\n%qmmm\n  QMAtoms {5:7} end\nend\n"
                  "* xyzfile 0 1 start.xyz\n")

    with tempfile.TemporaryDirectory() as tmp:
        plain = _mode_job(tmp, "one", atoms3, freqs=f9, vectors=v9)
        got = vibrations.resolve_mode(plain, 3, atoms3)
        check("the structure the caller has in hand, when it holds the mode, comes back",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms3
              and got.mode.index == 3 and got.qm_atom_indices is None, f"{got}")

        multi = _mode_job(tmp, "multi", atoms3, freqs=f24, vectors=v24, qm={5, 6, 7},
                          inp=multilayer, xyz=("start.xyz", atoms8),
                          written=(atoms8, "job.multi.xyz"))
        got = vibrations.resolve_mode(multi, 23, atoms3)
        check("a caller's subsystem gives way to the geometry file the job wrote",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms8
              and got.qm_atom_indices == {5, 6, 7}, f"{got}")

        asked = vibrations.resolve_mode(multi, 23)
        check("asked with nothing, the whole system comes back with its QM indices",
              isinstance(asked, vibrations.ModeOnGeometry) and asked.atoms == atoms8
              and asked.qm_atom_indices == {5, 6, 7}, f"{asked}")

        fromfile = _mode_job(tmp, "fromfile", atoms3, freqs=f12, vectors=v12,
                             inp="! B97-3c Opt Freq\n* xyzfile 0 1 start.xyz\n",
                             xyz=("start.xyz", atoms4))
        got = vibrations.resolve_mode(fromfile, 11, atoms3)
        check("with no file the job wrote, the input's coordinates file holds it",
              isinstance(got, vibrations.ModeOnGeometry) and got.atoms == atoms4
              and got.qm_atom_indices is None, f"{got}")

        got = vibrations.resolve_mode(plain, 99)
        check("a mode number the job does not have is a refusal naming the ones it has",
              isinstance(got, vibrations.ModeRefusal) and got.kind == "no-such-mode"
              and got.message == "no mode 99 in this job; available: none imaginary; "
                                 "real: 9 modes, 0-8", f"{got}")

        loose = _mode_job(tmp, "loose", atoms3, freqs=f12, vectors=v12)
        got = vibrations.resolve_mode(loose, 11, atoms3)
        check("a mode no structure holds is a refusal naming the mode's atoms",
              isinstance(got, vibrations.ModeRefusal) and got.kind == "no-geometry"
              and got.message == "no geometry in this job holds mode 11 (4 atoms)", f"{got}")
        check("and asking with nothing refuses it the same way",
              vibrations.resolve_mode(loose, 11).message
              == "no geometry in this job holds mode 11 (4 atoms)")


def test_whole_system_point_is_the_logs_or_the_files():
    print("\nwhole_system_point returns the log's point, the file's geometry, or nothing")
    import tempfile
    from orcamon.core import vibrations

    atoms3 = [("C", float(i), 0.0, 0.0) for i in range(3)]
    atoms8 = [("C", float(i), 0.0, 0.0) for i in range(8)]
    multilayer = ("! QM/XTB r2SCAN-3c Opt\n%qmmm\n  QMAtoms {5:7} end\nend\n"
                  "* xyzfile 0 1 start.xyz\n")

    with tempfile.TemporaryDirectory() as tmp:
        plain = _mode_job(tmp, "plain", atoms3)
        check("the log's latest point when the job is not partial",
              vibrations.whole_system_point(plain) is plain.state.points[-1],
              f"{vibrations.whole_system_point(plain)}")

        # This job's log printed only the QM block of a multilayer job, so the
        # whole system is the file its input names, not the point it printed.
        multi = _mode_job(tmp, "multi", atoms3, qm={5, 6, 7}, inp=multilayer,
                          xyz=("start.xyz", atoms8),
                          written=(atoms8, "input geometry, start.xyz"))
        check("the file geometry when the log printed only a subsystem",
              vibrations.whole_system_point(multi) is multi.file_geometry,
              f"{vibrations.whole_system_point(multi)}")

        silent = _mode_job(tmp, "silent", written=(atoms8, "job.silent.xyz"))
        check("the file geometry when the log printed nothing",
              vibrations.whole_system_point(silent) is silent.file_geometry,
              f"{vibrations.whole_system_point(silent)}")

        empty = _mode_job(tmp, "empty")
        check("and nothing when there is neither",
              vibrations.whole_system_point(empty) is None,
              f"{vibrations.whole_system_point(empty)}")


def test_the_representations_are_cpk_vdw_and_wireframe():
    print("\nthe representations are VMD's three (D4, D7)")
    from orcamon.core.geometry import REPRESENTATIONS, View

    check("cpk, vdW and wireframe; one list for the pane; the view starts CPK",
          REPRESENTATIONS == ("cpk", "vdw", "wireframe")
          and View().representation == "cpk")


def test_principal_axes_face_a_plane_on():
    print("\nprincipal axes: the small one is the plane normal, and views face-on")
    import math
    from orcamon.core.geometry import View, principal_axes, screen_positions, view_along

    normal = (1 / math.sqrt(3),) * 3
    u = (1 / math.sqrt(2), -1 / math.sqrt(2), 0.0)
    w = (1 / math.sqrt(6), 1 / math.sqrt(6), -2 / math.sqrt(6))
    coords = [tuple(1.4 * (math.cos(t) * u[i] + math.sin(t) * w[i]) for i in range(3))
              for t in (k * math.pi / 3 for k in range(6))]
    axes = principal_axes(coords)  # largest variance first
    smallest = axes[-1][0]
    dot = abs(sum(smallest[i] * normal[i] for i in range(3)))
    check("the smallest-variance axis is the plane normal", dot > 0.999, f"dot {dot}")

    n = len(coords)
    mean = [sum(p[i] for p in coords) / n for i in range(3)]
    covariance = [[sum((p[i] - mean[i]) * (p[j] - mean[j]) for p in coords) / n
                   for j in range(3)] for i in range(3)]
    ok = True
    for axis, variance in axes:
        for i in range(3):
            av = sum(covariance[i][j] * axis[j] for j in range(3))
            if abs(av - variance * axis[i]) > 1e-9:
                ok = False
    check("every axis satisfies A v = lambda v", ok)

    elev, azim = view_along(smallest)
    atoms = [("C",) + c for c in coords]
    positions = screen_positions(atoms, View(elev=elev, azim=azim), (300, 240))
    extent_x = max(p[0] for p in positions) - min(p[0] for p in positions)
    extent_y = max(p[1] for p in positions) - min(p[1] for p in positions)
    check("viewing along it is face-on: screen extents within 20%",
          abs(extent_x - extent_y) / max(extent_x, extent_y) < 0.2,
          f"{extent_x:.1f} vs {extent_y:.1f}")


def test_the_camera_tumbles_over_the_pole():
    print("\nthe camera turns smoothly over the pole instead of snapping upside down")
    from orcamon.core.geometry import camera_basis, camera_forward

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    worst_step, worst_hand = 1.0, 0.0
    for azim in (-60, 30, 110):
        for pole in (90, 270):
            previous = camera_basis(pole - 10, azim)
            for elev in range(pole - 9, pole + 11):
                right, up = camera_basis(elev, azim)
                worst_step = min(worst_step, dot(right, previous[0]), dot(up, previous[1]))
                normal = cross(right, up)
                worst_hand = max(worst_hand, max(abs(n - f) for n, f in
                                                 zip(normal, camera_forward(elev, azim))))
                previous = (right, up)
    # One degree of elevation turns `up` by one degree: cos(1 deg) = 0.99985.
    check("right and up move by about a degree per degree, through both poles",
          worst_step > 0.999, f"worst dot {worst_step:.4f}")
    check("and stay right-handed there", worst_hand < 1e-9, f"{worst_hand:.2e}")


def test_human_bytes_rounds_into_the_next_unit():
    print("\nhuman_bytes: the printed figure never reads 1024")
    from orcamon.core.inventory import human_bytes

    check("1048575 bytes climbs to 1.0 MB instead of rounding to 1024.0 kB",
          [human_bytes(n) for n in (0, 1023, 1024, 1536, 1048575, 1048576)]
          == ["0 B", "1023 B", "1.0 kB", "1.5 kB", "1.0 MB", "1.0 MB"])


def test_the_view_is_not_mirrored():
    print("\nthe camera basis is right-handed: screen right really is right")
    from orcamon.core.geometry import camera_basis, camera_forward

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1],
                a[2] * b[0] - a[0] * b[2],
                a[0] * b[1] - a[1] * b[0])

    for elev, azim in [(0, 0), (20, -60), (35, 110), (-40, 200)]:
        right, up = camera_basis(elev, azim)
        forward = camera_forward(elev, azim)
        normal = cross(right, up)
        check(f"cross(right, up) == forward at ({elev}, {azim})",
              max(abs(normal[i] - forward[i]) for i in range(3)) < 1e-9,
              f"{normal} vs {forward}")


def test_text_mode_draws_the_right_enantiomer():
    print("\ntext mode draws the molecule's own enantiomer, not its mirror")
    from orcamon.tui import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0), ("N", 0.0, 1.0, 0.0), ("S", 0.0, 0.0, 1.0)]
    # Atoms are numbers now (D9), so the enantiomer is read from where each
    # atom's dots are drawn.
    frame = geometry_text.render_dots(atoms, 21, 11,
                                      geometry_text.View(elev=0, azim=0,
                                                         show_labels=False))
    o, n, s = frame.projected
    check("with the eye on +x, +y is screen right: the N atom is right of the O",
          n[0] > o[0], f"O {o} N {n}")
    check("and +z is screen up: the S atom is above the O",
          s[1] < o[1], f"O {o} S {s}")


def test_the_selection_is_ringed_and_labelled():
    print("\npicked atoms are ringed and labelled, whatever the options say")
    from rich.color import ColorTriplet
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    w = [("O", 0.2, 0.0, 0.0), ("H", 1.16, 0.0, 0.0), ("H", -0.04, 0.93, 0.0)]

    def picked_frame(view):
        frame = geometry_text.render_dots(w, 40, 12, view)
        text = frame.to_text()
        labels = [span for span in text.spans
                  if span.style is not None and span.style.color is not None
                  and span.style.color.triplet == ColorTriplet(255, 255, 255)
                  and "2" in text.plain[span.start:span.end]]
        ring = {frame.colour[k] for k in range(len(frame.owner))
                if frame.colour[k] is not None and frame.ink[k]}
        return ring, labels

    ring, labels = picked_frame(View(selected=(2,), show_labels=False))
    check("a picked atom is ringed in the shared cyan and labelled, show_labels off",
          (0, 229, 255) in ring and bool(labels), f"{ring} {labels}")

    ring, labels = picked_frame(View(show_hydrogens=False, selected=(2,)))
    check("and it does so for a hidden hydrogen", (0, 229, 255) in ring and bool(labels),
          f"{ring} {labels}")

    ring, labels = picked_frame(View(selected=(7,)))
    check("a selection outside the geometry draws nothing", (0, 229, 255) not in ring,
          f"{ring} {labels}")


def test_a_group_is_drawn_tinted():
    print("\na group is tinted amber, and a pick wins its cell (D13)")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    W = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]

    from orcamon.core.geometry import GROUP_RGB, GROUP_TINT

    def group_colours(frame, atom):
        return {frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] == atom and frame.ink[k]}

    plain_frame = geometry_text.render_dots(W, 40, 12, View(show_labels=False))
    grouped_frame = geometry_text.render_dots(W, 40, 12,
                                              View(show_labels=False, group=frozenset({1})))
    untinted = group_colours(plain_frame, 1)
    tinted = group_colours(grouped_frame, 1)
    expected = {(c[0] * (1 - GROUP_TINT) + GROUP_RGB[0] * GROUP_TINT,
                 c[1] * (1 - GROUP_TINT) + GROUP_RGB[1] * GROUP_TINT,
                 c[2] * (1 - GROUP_TINT) + GROUP_RGB[2] * GROUP_TINT)
                for c in untinted}
    check("text mode mixes every dot the group atom owns toward GROUP_RGB",
          tinted == expected, f"{tinted} vs {expected}")

    picked_frame = geometry_text.render_dots(W, 40, 12, View(show_labels=False,
                                                             group=frozenset({1}),
                                                             selected=(1,)))
    cyan = 0
    mixed = []
    for row in range(picked_frame.height):
        for col in range(picked_frame.width):
            c = row * picked_frame.width + col
            if not picked_frame.cell_bits[c]:
                continue
            colours = set()
            for dy in range(row * 4, min(row * 4 + 4, picked_frame.dots_h)):
                for dx in range(col * 2, min(col * 2 + 2, picked_frame.dots_w)):
                    k = dy * picked_frame.dots_w + dx
                    if picked_frame.ink[k]:
                        colours.add(picked_frame.colour[k])
            if (0, 229, 255) in colours:
                cyan += 1
                if len(colours) > 1:
                    mixed.append((col, row))
    check("a pick's ring owns the cells it shares with a group atom, so its "
          "cyan is the only colour in them", cyan and not mixed,
          f"{cyan} cyan cells, mixed {mixed[:4]}")

    out_of_range = geometry_text.render(W, 40, 12, View(group=frozenset({7})))
    check("a group index outside the geometry draws nothing",
          out_of_range == geometry_text.render(W, 40, 12, View()),
          f"{out_of_range.plain!r}")


def test_a_light_background_redraws_the_molecule():
    print("\na light pane background darkens H (D8)")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    W = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]

    from orcamon.core.geometry import element_color

    def atom_colour(frame, atom):
        return next(frame.colour[k] for k in range(len(frame.owner))
                    if frame.owner[k] == atom and frame.ink[k])

    light_frame = geometry_text.render_dots(
        W, 40, 12, View(fog=False, show_labels=False, background=(240, 240, 240)))
    check("a light background draws H in (112, 112, 112) rather than white (D12)",
          atom_colour(light_frame, 1) == (112, 112, 112)
          and element_color("H", (240, 240, 240)) == (112, 112, 112))

    dark_frame = geometry_text.render_dots(W, 40, 12, View(fog=False, show_labels=False))
    check("the default dark background keeps today's white H",
          atom_colour(dark_frame, 1) == (255, 255, 255))


def test_the_geometry_pane_has_one_home_for_its_visual_facts():
    print("\nP2: the pane's radii, colours, tints and fog live once, in the core")
    import re
    from orcamon.core import geometry
    import orcamon.tui.geometry_text as text_renderer

    names = sorted(
        "BALL_SCALE BALL_BOND_RGB LABEL_RGB SELECTION_RGB SELECTION_RING_SCALE "
        "GROUP_RGB GROUP_TINT ENV_DESATURATE FOG HOST_FOG HOST_FOG_POWER "
        "SEE_THROUGH_ALPHA DISTANCE_RGB LIGHT AMBIENT DIFFUSE SPECULAR SHININESS "
        "VIEWER HALF_VECTOR".split())
    source = Path(HERE).parent / "src" / "orcamon"
    assignments = []
    for path in sorted(source.rglob("*.py")):
        for line in path.read_text().splitlines():
            # A tuple assignment is a copy too, so read every name on the
            # left of the `=`, not just the first.
            found = re.match(r"([A-Z][A-Z0-9_]*(?: *, *[A-Z][A-Z0-9_]*)*) *=", line)
            if found:
                for name in re.split(r" *, *", found.group(1)):
                    if name in names:
                        assignments.append((name, path.name))
    check("each of the twenty shared facts has exactly one assignment in src/orcamon, "
          "in core/geometry.py",
          sorted(name for name, _ in assignments) == names
          and all(where == "geometry.py" for _, where in assignments),
          f"{assignments}")

    definitions = []
    for path in sorted(source.rglob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if re.match(r"def (_atom_radius|atom_radius)\b", line):
                definitions.append((path.name, number))
    check("the atom-radius rule is one function, in core/geometry.py",
          len(definitions) == 1 and definitions[0][0] == "geometry.py",
          f"{definitions}")

    check("the renderer reads the same objects, not copies",
          text_renderer.ENV_DESATURATE is geometry.ENV_DESATURATE
          and text_renderer.FOG is geometry.FOG
          and text_renderer.DISTANCE_RGB is geometry.DISTANCE_RGB)

    lighting = ("LIGHT", "AMBIENT", "DIFFUSE", "SPECULAR", "SHININESS",
                "HALF_VECTOR")

    def reads(module, name):
        return (hasattr(geometry, name)
                and getattr(module, name, None) is getattr(geometry, name))

    # The renderer reads every lighting term it names from the core. The
    # viewer is not named by it: it consumes the eye only through HALF_VECTOR,
    # which it imports from the core (#187).
    unshared = [name for name in lighting if not reads(text_renderer, name)]
    check("the pane reads the shared lighting terms, not copies",
          not unshared, f"{unshared}")

    for path in sorted(source.rglob("*.py")):
        body = path.read_text()
        check(f"{path.name}: no dark-theme text palette of its own",
              not re.search(r"\bTEXT_ELEMENT_COLORS\b|\bQM_BOND_STYLE\b|\bENV_BOND_STYLE\b", body))


def test_text_atoms_are_outline_circles_sized_by_radius():
    print("\nD1: an atom is a ring sized by its radius, and zoom doubles it")
    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, -1.2, 0.0), ("H", 0.0, 1.2, 0.0)]
    # Zoomed out half, so both rings stay inside the pane when the zoom
    # doubles -- at zoom 1 the frame already fills the pane.
    view = View(elev=0, azim=0, zoom=0.5, show_labels=False)
    frame = geometry_text.render_dots(atoms, 20, 10, view)
    check("both atoms are wide enough to measure a ring",
          min(atom_radius(atom[0], "cpk", False) * frame.scale for atom in atoms) >= 1.5)

    def owned(i):
        return [k for k in range(len(frame.owner)) if frame.owner[k] == i]

    def radius_of(f, i):
        # The renderer addresses dots from the rounded projected centre, so
        # the test measures a ring the same way.
        sx, sy = int(round(f.projected[i][0])), int(round(f.projected[i][1]))
        return max(math.hypot(k % f.dots_w - sx, k // f.dots_w - sy)
                   for k in range(len(f.owner)) if f.owner[k] == i)

    def maximum_radius(i):
        return radius_of(frame, i)

    carbon, hydrogen = len(owned(0)), len(owned(1))
    ratio = carbon / hydrogen
    expected = (atom_radius("C", "cpk") / atom_radius("H", "cpk")) ** 2
    check("the carbon's disc encloses (r_C / r_H)^2 times the hydrogen's area (+/-15%)",
          abs(ratio - expected) <= 0.15 * expected,
          f"{carbon} vs {hydrogen} dots = {ratio:.2f}, expected {expected:.2f}")
    r1, r2 = maximum_radius(0), maximum_radius(1)
    zoomed = geometry_text.render_dots(atoms, 20, 10, View(elev=0, azim=0, zoom=1.0,
                                                           show_labels=False))
    def zoomed_radius(i):
        return radius_of(zoomed, i)
    check("doubling the zoom doubles each ring's radius in dots (+/-1)",
          abs(zoomed_radius(0) - 2 * r1) <= 1 and abs(zoomed_radius(1) - 2 * r2) <= 1,
          f"C {r1:.1f} -> {zoomed_radius(0):.1f}, H {r2:.1f} -> {zoomed_radius(1):.1f}")


def test_text_draws_every_atom_as_braille_however_small():
    print("\nD2: an atom of any size is braille dots, never a glyph")
    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    lone = [("C", 0.0, 0.0, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots(lone, 2, 1, view)
    text = frame.to_text().plain
    radius = atom_radius("C", "cpk", False) * frame.scale
    owned = sum(1 for owner in frame.owner if owner == 0)
    check("a small atom is a ring of its own dots and no glyph",
          radius < 1.6 and "●" not in text and owned > 1
          and any(0x2800 < ord(ch) <= 0x28FF for ch in text),
          f"R {radius:.2f}, {owned} dots, {text!r}")

    tiny_view = View(elev=0, azim=0, zoom=0.25, show_labels=False)
    tiny = geometry_text.render_dots(lone, 2, 1, tiny_view)
    tiny_text = tiny.to_text().plain
    tiny_radius = atom_radius("C", "cpk", False) * tiny.scale
    check("an atom under one dot is that one dot, in its own colour, no glyph",
          tiny_radius < 1.0 and "●" not in tiny_text
          and sum(1 for owner in tiny.owner if owner == 0) == 1
          and sum(1 for ch in tiny_text if 0x2800 < ord(ch) <= 0x28FF) == 1,
          f"R {tiny_radius:.2f}, {tiny_text!r}")

    wire = [("C", 0.0, -1.5, 0.0), ("C", 0.0, 0.0, 0.0), ("C", 0.0, 3.5, 0.0)]
    bare = geometry_text.render(wire, 20, 10,
                                View(elev=0, azim=0, representation="wireframe",
                                     show_labels=False)).plain
    check("wireframe: a bonded atom draws only its bonds; an unbonded one a dot",
          "●" not in bare and any(0x2800 < ord(ch) <= 0x28FF for ch in bare),
          repr(bare))


def test_text_depth_hides_what_lies_behind():
    print("\nD3/D4: a nearer atom's ring and inside win the dots; a bond behind it is not drawn")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    atoms = [("C", 1.0, 0.0, 0.0), ("C", -1.0, 0.6, 0.0)]
    frame = geometry_text.render_dots(atoms, 24, 12, view)
    cx0, cy0 = frame.projected[0][0], frame.projected[0][1]
    cx1, cy1 = frame.projected[1][0], frame.projected[1][1]
    # The drawn radius, rounded to the tenth of a dot the renderer caches,
    # addressed from each rounded projected centre like the renderer does.
    reach = round(0.28 * 1.70 * frame.scale * 10.0) / 10.0

    def inside(k, cx, cy):
        sx, sy = int(round(cx)), int(round(cy))
        return math.hypot(k % frame.dots_w - sx, k // frame.dots_w - sy) <= reach

    shared = [k for k in range(len(frame.owner))
              if inside(k, cx0, cy0) and inside(k, cx1, cy1)]
    check("where the two rings overlap, the nearer carbon owns every dot",
          shared and all(frame.owner[k] == 0 for k in shared), f"{len(shared)} shared dots")

    swapped = geometry_text.render_dots([("C", -1.0, 0.0, 0.0), ("C", 1.0, 0.6, 0.0)],
                                        24, 12, view)
    cx0, cy0 = swapped.projected[0][0], swapped.projected[0][1]
    cx1, cy1 = swapped.projected[1][0], swapped.projected[1][1]
    shared = [k for k in range(len(swapped.owner))
              if inside(k, cx0, cy0) and inside(k, cx1, cy1)]
    check("swapping which carbon is near swaps which one owns them",
          shared and all(swapped.owner[k] == 1 for k in shared), f"{len(shared)} shared dots")

    def centre_cell(frame):
        sx, sy = frame.projected[0][0], frame.projected[0][1]
        return int(sx), int(sy)

    behind = [("C", 1.0, 0.0, 0.0),
              ("C", -1.0, 0.0, 0.7), ("C", -1.0, 0.0, -0.7)]
    frame = geometry_text.render_dots(behind, 24, 12, view)
    dx, dy = centre_cell(frame)
    inside_ring = round(0.28 * 1.70 * frame.scale * 10.0) / 10.0 - 1.0
    centre = (int(round(frame.projected[0][0])), int(round(frame.projected[0][1])))
    inside_dots = [k for k in range(len(frame.owner))
                   if math.hypot(k % frame.dots_w - centre[0],
                                 k // frame.dots_w - centre[1]) < inside_ring]
    check("a bond running behind a near atom sets no bond-stick dot inside its ring",
          inside_dots and all(frame.ink[k] for k in inside_dots)
          and all(frame.dots.kind[k] != geometry_text._STICK for k in inside_dots),
          f"{frame.dot(dx, dy)}, "
          f"{sum(1 for k in inside_dots if frame.dots.kind[k] == geometry_text._STICK)} "
          f"stick dots")

    front = [("C", 1.0, 0.0, 0.0),
             ("C", 2.0, 0.0, 0.7), ("C", 2.0, 0.0, -0.7)]
    frame = geometry_text.render_dots(front, 24, 12, view)
    dx, dy = centre_cell(frame)
    depth, ink, _colour, owner = frame.dot(dx, dy)
    check("the same bond in front of the atom is drawn there",
          ink != 0 and owner in (1, 2), f"{frame.dot(dx, dy)}")


def test_text_cells_keep_one_atom():
    print("\ntext mode: a cell is one colour, so the atom that owns most of it "
          "keeps it and the other atom's dots in it are left out")
    from orcamon.core.geometry import View, element_color
    from orcamon.tui import geometry_text

    def cells(frame):
        """`{(col, row): ([(owner, colour)], cell colour)}` for inked cells."""
        out = {}
        for row in range(frame.height):
            for col in range(frame.width):
                c = row * frame.width + col
                if not frame.cell_bits[c]:
                    continue
                dots = []
                for dy in range(row * 4, min(row * 4 + 4, frame.dots_h)):
                    for dx in range(col * 2, min(col * 2 + 2, frame.dots_w)):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            dots.append((frame.owner[k], frame.colour[k]))
                out[(col, row)] = (dots, frame.cell_colour[c])
        return out

    def mixed(drawn):
        return [(col, row) for (col, row), (dots, _colour) in drawn.items()
                if len({owner for owner, _c in dots}) > 1]

    # An oxygen in front of a carbon, concentric in projection: their rings
    # land in the same braille cells.
    view = View(elev=0, azim=0, show_labels=False, fog=False)
    atoms = [("O", 1.0, 0.0, 0.0), ("C", -1.0, 0.0, 0.0)]
    drawn = cells(geometry_text.render_dots(atoms, 26, 13, view))
    check("no cell holds dots of two atoms", not mixed(drawn), f"{mixed(drawn)[:5]}")

    carbon = element_color("C", view.background)
    behind = [colour for dots, colour in drawn.values()
              if any(owner == 1 for owner, _c in dots)]
    check("the circle behind keeps its own colour, never the front atom's",
          behind and all(colour == carbon for colour in behind),
          f"{sorted(set(behind))} vs {carbon}")
    kept = {0: 0, 1: 0}
    for dots, _colour in drawn.values():
        for owner in {owner for owner, _c in dots}:
            kept[owner] += 1
    check("and both atoms keep cells: the loser's dots, not its circle, are lost",
          kept[0] > 0 and kept[1] > 0, f"{kept}")

    # On a real molecule every cell is one atom's, and its colour is on that
    # owner's four-step ladder (#188). A cell used to keep the colour of a dot
    # a nearer ball had already erased.
    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, fog=False,
                                 representation=representation))
        drawn = cells(frame)
        off = []
        for (col, row), (dots, colour) in drawn.items():
            owners = {owner for owner, _c in dots}
            if len(owners) != 1:
                continue
            owner = next(iter(owners))
            cell = row * frame.width + col
            ks = _cell_dot_indices(frame, cell)
            # A bond-only cell keeps the stick's grey (#188), off the ladder.
            if all(frame.dots.kind[k] == geometry_text._STICK for k in ks):
                continue
            tones = _tones(element_color(atoms[owner][0], frame.background))
            if _tone(colour, tones) is None:
                off.append((col, row, colour))
        check(f"{representation}: on 133 atoms every cell holds one atom's dots "
              f"and a colour on that atom's ladder", not mixed(drawn) and not off,
              f"{mixed(drawn)[:3]} {off[:3]}")


def _fill_disc(frame, atom, radius):
    """`(inside, ring)` dots the atom owns, split at its rounded ring radius."""
    cx = int(round(frame.projected[atom][0]))
    cy = int(round(frame.projected[atom][1]))
    inside, ring = [], []
    for k in range(len(frame.owner)):
        if frame.owner[k] != atom:
            continue
        d = math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
        if d < radius - 1:
            inside.append(k)
        elif d <= radius:
            ring.append(k)
    return inside, ring, (cx, cy)


def test_the_text_fill_inks_every_dot_inside_a_ring():
    print("\n#182: a filled atom inks every dot it owns inside its ring")
    from orcamon.core.geometry import View, atom_radius, bonds
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view)
    radius = atom_radius("C", "cpk", False) * frame.scale
    inside, ring, _centre = _fill_disc(frame, 0, radius)
    check("a lone atom's inside dots are all inked",
          inside and all(frame.ink[k] for k in inside),
          f"{sum(1 for k in inside if frame.ink[k])} of {len(inside)}")

    atoms = geometry_fixture()
    bonded = set()
    for i, j in bonds(atoms):
        bonded.add(i)
        bonded.add(j)
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, representation=representation))
        uninked = []
        for i, (element, *_rest) in enumerate(atoms):
            r = atom_radius(element, representation, i in bonded)
            if r is None:
                continue
            inside, _ring, _centre = _fill_disc(frame, i, r * frame.scale)
            # A dot the one-owner rule left out of its cell keeps its owner
            # but loses its depth; the fill inks every dot the atom keeps.
            uninked.extend(k for k in inside
                           if frame.depth[k] != -math.inf and not frame.ink[k])
        check(f"{representation}: every owned dot inside every ring is inked",
              not uninked, f"{len(uninked)} uninked")


def _tones(base):
    """The four tones a filled atom's dots are drawn in (#187), built from the
    lighting terms the pane reads: three diffuse steps of the atom's own
    colour and the specular step, the own colour mixed 0.55 toward white.

    The test builds them from `core.geometry`'s shared ambient and diffuse
    rather than from the renderer's own ladder, so a private copy of the
    shading terms in the text pane fails here."""
    from orcamon.core.geometry import AMBIENT, DIFFUSE
    from orcamon.tui import geometry_text

    full = tuple(base)
    return (tuple(c * AMBIENT for c in full),
            tuple(c * (AMBIENT + DIFFUSE / 2.0) for c in full),
            full,
            geometry_text._mix(full, (255.0, 255.0, 255.0), 0.55))


def _tone(colour, tones):
    """Which ladder step `colour` is, or None when it is off the ladder."""
    for step, tone in enumerate(tones):
        if colour is not None and all(abs(c - t) <= 1e-9
                                      for c, t in zip(colour, tone)):
            return step
    return None


def _fill_dots(frame, atom, kind=None):
    """The inked dots `atom` owns, of one kind when `kind` is given."""
    return [k for k in range(len(frame.owner))
            if frame.owner[k] == atom and frame.ink[k]
            and (kind is None or frame.dots.kind[k] == kind)]


def _drawing_matches_screen_positions(frame, atoms, view):
    """Whether the dot buffer draws every atom where `screen_positions` puts
    it, up to the one uniform inset the drawing applies to keep rings inside
    the pane. The depth is exact."""
    from orcamon.core.geometry import screen_positions

    cx, cy = frame.dots_w / 2, frame.dots_h / 2
    pixels = screen_positions(atoms, view, (frame.dots_w, frame.dots_h))
    j = max(range(len(pixels)), key=lambda i: abs(pixels[i][0] - cx))
    if abs(pixels[j][0] - cx) < 1e-9:
        return False
    k = (frame.projected[j][0] - cx) / (pixels[j][0] - cx)
    return k > 0 and all(
        abs((f[0] - cx) - k * (p[0] - cx)) <= 1e-9
        and abs((f[1] - cy) - k * (p[1] - cy)) <= 1e-9
        and abs(f[2] - p[2]) <= 1e-9
        for f, p in zip(frame.projected, pixels))


def test_every_fill_dot_sits_on_its_atoms_four_step_ladder():
    print("\n#187: every inked fill dot is one of its own atom's four tones")
    from orcamon.core.geometry import View, element_color
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, fog=False,
                                 representation=representation))
        off, seen = [], set()
        for k in range(len(frame.owner)):
            if not frame.ink[k] or frame.dots.kind[k] != geometry_text._FILL:
                continue
            base = element_color(atoms[frame.owner[k]][0], frame.background)
            step = _tone(frame.colour[k], _tones(base))
            if step is None:
                off.append((frame.owner[k], frame.colour[k]))
            else:
                seen.add(step)
        check(f"{representation}: every inked fill dot is on its owner's ladder",
              not off, f"{len(off)} off; first {off[:2]}")
        check(f"{representation}: the fixture's balls use all four tones",
              seen == {0, 1, 2, 3}, f"{sorted(seen)}")


def test_a_fill_dots_tone_follows_its_own_normal():
    print("\n#187: on a lone ball each dot's tone follows its own surface normal, "
          "so a ramp runs across the ball and the highlight sits upper left")
    from orcamon.core.geometry import LIGHT, View, atom_radius, element_color
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False, fog=False)
    cells = (40, 20)
    # A lone atom at zoom 1 is far larger than nine dots, so zoom out until
    # its radius is twelve: a ball a person reads as a ball, not a speck.
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], *cells, view)
    zoom = 12.0 / (atom_radius("C", "cpk", False) * full.scale)
    frame = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], *cells,
        View(elev=0, azim=0, zoom=zoom, show_labels=False, fog=False))
    radius = atom_radius("C", "cpk", False) * frame.scale
    check("the lone carbon is at least nine dots across", radius >= 9.0,
          f"{radius:.1f}")
    base = element_color("C", view.background)
    tones = _tones(base)
    _inside, ring, (cx, cy) = _fill_disc(frame, 0, radius)
    fill = _fill_dots(frame, 0, geometry_text._FILL)
    steps = {}
    off = []
    for k in fill:
        steps[k] = _tone(frame.colour[k], tones)
        if steps[k] is None:
            off.append((k, frame.colour[k]))
    check("every inside dot is on the lone atom's ladder", not off,
          f"{len(off)} off; first {off[:2]}")
    check("the ball uses three diffuse steps at least",
          len({steps[k] for k in fill}) >= 3,
          f"{sorted({steps[k] for k in fill if steps[k] is not None})}")
    check("the ring keeps the atom's own colour, the ladder's top diffuse step",
          ring and all(frame.colour[k] == base for k in ring)
          and _tone(base, tones) == 2,
          f"{set(frame.colour[k] for k in ring)}")

    x_of = lambda k: k % frame.dots_w - cx
    y_of = lambda k: k // frame.dots_w - cy
    upper = [k for k in fill if x_of(k) <= -0.5 * radius and y_of(k) <= -0.5 * radius]
    lower = [k for k in fill if x_of(k) >= 0.5 * radius and y_of(k) >= 0.5 * radius]
    mean = lambda group: sum(steps[k] for k in group) / len(group)
    check("the dots nearest the light are brighter than those away from it",
          upper and lower and mean(upper) - mean(lower) >= 1.0,
          f"{mean(upper):.2f} vs {mean(lower):.2f}")

    # One band of equal distance from the centre: every dot there faces the
    # viewer alike, so what is left is the angle from the light. The mean
    # tone falls as a dot turns away from it.
    lx, ly = LIGHT[0], -LIGHT[1]
    band = [k for k in fill
            if 0.45 * radius <= math.hypot(x_of(k), y_of(k)) <= 0.9 * radius]
    angle = {}
    for k in band:
        cos = ((x_of(k) * lx + y_of(k) * ly)
               / (math.hypot(x_of(k), y_of(k)) * math.hypot(lx, ly)))
        angle[k] = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    means = []
    for low, high in ((0.0, 45.0), (45.0, 90.0), (90.0, 135.0), (135.0, 181.0)):
        group = [k for k in band if low <= angle[k] < high]
        means.append(sum(steps[k] for k in group) / len(group) if group else None)
    check("the tones run in order across the ball, from the light away",
          all(value is not None for value in means)
          and all(a >= b - 0.15 for a, b in zip(means, means[1:]))
          and means[0] - means[-1] >= 0.75, f"{means}")

    specular = [k for k in fill if steps[k] == 3]
    check("a bright highlight shows, and covers a minority of the fill",
          specular and len(specular) < len(fill) / 4.0,
          f"{len(specular)} of {len(fill)}")
    check("and it sits in the upper left, where the light reflects",
          specular and all(y_of(k) < 0 for k in specular)
          and sum(x_of(k) for k in specular) / len(specular) < 0,
          f"{len(specular)} specular dots")


def test_a_ball_of_four_dots_is_still_shaded():
    print("\n#187: there is no size threshold: the smallest filled ball is shaded too")
    from orcamon.core.geometry import View, atom_radius, element_color
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False, fog=False)
    cells = (40, 20)
    full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], *cells, view)
    zoom = 4.0 / (atom_radius("C", "cpk", False) * full.scale)
    frame = geometry_text.render_dots(
        [("C", 0.0, 0.0, 0.0)], *cells,
        View(elev=0, azim=0, zoom=zoom, show_labels=False, fog=False))
    radius = atom_radius("C", "cpk", False) * frame.scale
    check("the lone ball is about four dots across", 3.5 <= radius <= 4.5,
          f"{radius:.1f}")
    tones = _tones(element_color("C", view.background))
    steps = [_tone(frame.colour[k], tones)
             for k in _fill_dots(frame, 0, geometry_text._FILL)]
    check("its fill is drawn from more than one of its tones",
          None not in steps and len(set(steps)) > 1, f"{steps}")


def test_a_ball_at_the_panes_edge_is_shaded_too():
    print("\n#187: an atom whose disc leaves the pane is shaded by the dot-buffer "
          "path as well as by the inlined one")
    from orcamon.core.geometry import View, element_color
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, zoom=2.0, show_labels=False, fog=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 8, 4, view)
    tones = _tones(element_color("C", view.background))
    steps = [_tone(frame.colour[k], tones)
             for k in _fill_dots(frame, 0, geometry_text._FILL)]
    check("the on-screen part of the ball is inked in its four tones",
          None not in steps and len(set(steps)) > 1, f"{steps}")


def test_a_fogged_ball_fades_and_is_still_shaded():
    print("\n#187: a distant ball takes the fog and is still shaded from its own "
          "fogged colour")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    atoms = [("C", -2.5, 0.0, 0.0), ("C", 2.5, 0.0, 0.0)]
    frame = geometry_text.render_dots(
        atoms, 80, 40, View(elev=20, azim=-60, show_labels=False, fog=True))
    rings = {i: {frame.colour[k]
                 for k in _fill_dots(frame, i, geometry_text._RING)}
             for i in (0, 1)}
    check("each ball's ring is one colour, its fogged own colour",
          all(len(colours) == 1 for colours in rings.values()), f"{rings}")
    distant = min((0, 1), key=lambda i: math.dist(
        next(iter(rings[i])), frame.background))
    base = next(iter(rings[distant]))
    check("the far ball is faded further toward the background",
          math.dist(base, frame.background)
          < math.dist(next(iter(rings[1 - distant])), frame.background),
          f"{base} vs {next(iter(rings[1 - distant]))}")
    tones = _tones(base)
    steps = [_tone(frame.colour[k], tones)
             for k in _fill_dots(frame, distant, geometry_text._FILL)]
    check("and its fill is still shaded from that fogged colour",
          None not in steps and len(set(steps)) > 1, f"{steps}")


def test_a_stretched_cell_keeps_the_light_upper_left():
    print("\n#187: a pane whose dots are not square keeps the light upper left")
    from orcamon.core.geometry import View, atom_radius, element_color
    from orcamon.tui import geometry_text

    for aspect in (0.6, 1.7):
        view = View(elev=0, azim=0, show_labels=False, fog=False)
        full = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view,
                                         dot_aspect=aspect)
        zoom = 12.0 / (atom_radius("C", "cpk", False) * full.scale)
        frame = geometry_text.render_dots(
            [("C", 0.0, 0.0, 0.0)], 40, 20,
            View(elev=0, azim=0, zoom=zoom, show_labels=False, fog=False),
            dot_aspect=aspect)
        radius = atom_radius("C", "cpk", False) * frame.scale
        tones = _tones(element_color("C", view.background))
        fill = _fill_dots(frame, 0, geometry_text._FILL)
        steps = {k: _tone(frame.colour[k], tones) for k in fill}
        cx = int(round(frame.projected[0][0]))
        cy = int(round(frame.projected[0][1]))
        x_of = lambda k: k % frame.dots_w - cx
        y_of = lambda k: k // frame.dots_w - cy
        upper = [k for k in fill if x_of(k) <= -0.5 * radius
                 and y_of(k) <= -0.5 * radius * aspect]
        lower = [k for k in fill if x_of(k) >= 0.5 * radius
                 and y_of(k) >= 0.5 * radius * aspect]
        mean = lambda group: sum(steps[k] for k in group) / len(group)
        check(f"dot aspect {aspect}: its fill is on the ladder",
              None not in steps.values(), f"{sorted(set(steps.values()))}")
        check(f"dot aspect {aspect}: the light still falls on the upper left",
              upper and lower and mean(upper) - mean(lower) >= 1.0,
              f"{mean(upper):.2f} vs {mean(lower):.2f}")


def test_the_text_fill_keeps_the_spheres_surface_depth():
    print("\n#182: a fill dot's depth is the sphere's surface there")
    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False, fog=False)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 40, 20, view)
    r = atom_radius("C", "cpk", False)
    radius = round(r * frame.scale * 10.0) / 10.0
    atom_depth = frame.projected[0][2]
    inside, _ring, (cx, cy) = _fill_disc(frame, 0, radius)
    wrong = []
    for k in inside:
        d = math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
        expected = atom_depth + r * math.sqrt(max(0.0, 1.0 - (d / radius) ** 2))
        if abs(frame.depth[k] - expected) > 1e-6:
            wrong.append((frame.depth[k], expected))
    check("every fill dot keeps the surface depth, so occlusion still holds",
          inside and not wrong, f"{len(wrong)} wrong; {wrong[:3]}")


def test_an_atom_crossing_the_edge_fills_its_on_screen_inside():
    print("\n#182: an atom crossing the pane's border fills the part on screen")
    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False, fog=False, zoom=2.0)
    frame = geometry_text.render_dots([("C", 0.0, 0.0, 0.0)], 8, 4, view)
    r = atom_radius("C", "cpk", False)
    radius = r * frame.scale
    cx = int(round(frame.projected[0][0]))
    cy = int(round(frame.projected[0][1]))
    on_screen = [k for k in range(len(frame.owner))
                 if frame.owner[k] == 0
                 and math.hypot(k % frame.dots_w - cx, k // frame.dots_w - cy)
                 < radius - 1]
    check("the disc does cross the pane's edge", on_screen, f"{len(on_screen)} dots")
    check("and the on-screen part of its inside is inked",
          all(frame.ink[k] for k in on_screen),
          f"{sum(1 for k in on_screen if frame.ink[k])} of {len(on_screen)}")


def test_the_text_fill_picking_answers_the_atom_drawn():
    print("\n#182: with filled atoms, every click answers an atom the cell draws")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        for elev, azim in ((20, -60), (0, 0), (60, 120)):
            frame = geometry_text.render_dots(
                atoms, 100, 40, View(elev=elev, azim=azim, show_labels=False,
                                     representation=representation))
            bad = []
            for row in range(frame.height):
                for col in range(frame.width):
                    cell = row * frame.width + col
                    if not frame.cell_bits[cell]:
                        continue
                    x0, y0 = col * 2, row * 4
                    centre = [(x0, y0 + 1), (x0 + 1, y0 + 1),
                              (x0, y0 + 2), (x0 + 1, y0 + 2)]
                    if not any(frame.ink[dy * frame.dots_w + dx]
                               for dx, dy in centre):
                        continue
                    picked = geometry_text.atom_at(frame, (col, row),
                                                   (frame.width, frame.height))
                    drawn = {frame.owner[dy * frame.dots_w + dx]
                             for dy in range(y0, y0 + 4)
                             for dx in range(x0, x0 + 2)
                             if frame.ink[dy * frame.dots_w + dx]}
                    if picked not in drawn:
                        bad.append((col, row, picked, drawn))
            check(f"{representation} at ({elev}, {azim}): every inked centre dot picks "
                  f"an atom the cell draws", not bad,
                  f"{len(bad)}; first {bad[:3]}")


def test_the_text_fill_inks_the_dots_it_covers_wherever_the_atom_sits():
    print("\n#182: a filled atom's dots carry the braille bit of where they are on "
          "screen, and every cell draws exactly the dots inked in it, with "
          "see-through off as well as on")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    def wrong_cells(frame):
        """Cells whose braille bits are not exactly their inked dots' bits,
        and dots whose bit is not the one their position on screen has."""
        bad_cells, bad_dots = [], []
        for row in range(frame.height):
            for col in range(frame.width):
                bits = 0
                for dy in range(row * 4, row * 4 + 4):
                    for dx in range(col * 2, col * 2 + 2):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            if frame.ink[k] != geometry_text._BRAILLE_BIT[(dx & 1, dy & 3)]:
                                bad_dots.append((dx, dy))
                            bits |= frame.ink[k]
                if bits != frame.cell_bits[row * frame.width + col]:
                    bad_cells.append((col, row))
        return bad_cells, bad_dots

    # One atom, nudged so its centre falls on every dot column parity and
    # every row within a cell: the fill's bits are those of the screen.
    for shift in range(8):
        atoms = [("C", 0.05 * shift, 0.02 * shift, 0.0)]
        frame = geometry_text.render_dots(
            atoms, 20, 10, View(elev=0, azim=0, zoom=0.3, show_labels=False, fog=False))
        cells, dots = wrong_cells(frame)
        check(f"a lone filled atom, centre shifted {shift}: every dot and cell is right",
              not cells and not dots, f"cells {cells[:3]} dots {dots[:3]}")

    atoms = geometry_fixture()
    qm = set(range(40))
    for representation in ("cpk", "vdw"):
        for see_through, subset in ((False, None), (False, qm), (True, qm)):
            frame = geometry_text.render_dots(
                atoms, 100, 40, View(show_labels=False, representation=representation,
                                     see_through=see_through), subset)
            cells, dots = wrong_cells(frame)
            check(f"{representation}, see-through {'on' if see_through else 'off'}, "
                  f"{'a QM subset' if subset else 'all QM'}: every cell draws exactly "
                  f"its inked dots", not cells and not dots,
                  f"{len(cells)} cells, {len(dots)} dots; first {cells[:2]} {dots[:2]}")


def test_the_text_fill_respects_the_pick_and_the_group():
    print("\n#182: a pick's ring and number stay readable over a fill, and a "
          "group's fill carries its tint")
    from orcamon.core.geometry import (
        GROUP_RGB, GROUP_TINT, LABEL_RGB, SELECTION_RGB, View, element_color,
    )
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    picked = geometry_text.render_dots(
        atoms, 100, 40, View(show_labels=False, selected=(3,)))
    ring_cells = [cell for cell in range(picked.width * picked.height)
                  if picked.cell_depth[cell] == math.inf and picked.cell_bits[cell]]
    check("every cell of the pick's ring is SELECTION_RGB",
          ring_cells and all(picked.cell_colour[cell] == SELECTION_RGB
                             for cell in ring_cells),
          f"{len(ring_cells)} cells")
    label_style = geometry_text._style(LABEL_RGB, picked.background)
    numbered = [glyph for glyph in picked.glyphs.values() if glyph[0] == "3"]
    check("and its number is in LABEL_RGB",
          numbered and any(glyph[1] == label_style for glyph in numbered),
          f"{numbered[:1]}")

    group = frozenset({10, 11, 12})
    frame = geometry_text.render_dots(
        atoms, 100, 40, View(show_labels=False, group=group, fog=False))
    wrong = []
    for k in range(len(frame.owner)):
        if frame.owner[k] not in group or not frame.ink[k] or frame.dots.kind[k] != geometry_text._FILL:
            continue
        element = atoms[frame.owner[k]][0]
        raw = element_color(element, frame.background)
        # The tint mixes each of the atom's four tones, as it mixes every dot
        # the group owns (#187).
        tinted = tuple(geometry_text._mix(tone, GROUP_RGB, GROUP_TINT)
                       for tone in _tones(raw))
        if _tone(frame.colour[k], tinted) is None:
            wrong.append((frame.owner[k], frame.colour[k]))
    check("a group atom's fill dots carry the group tint", not wrong,
          f"{len(wrong)}; {wrong[:3]}")


def _cell_dot_indices(frame, cell):
    """The inked dot indices of a cell."""
    row, col = cell // frame.width, cell % frame.width
    return [dy * frame.dots_w + dx
            for dy in range(row * 4, min(row * 4 + 4, frame.dots_h))
            for dx in range(col * 2, min(col * 2 + 2, frame.dots_w))
            if frame.ink[dy * frame.dots_w + dx]]


def _ink_mean(frame, dots):
    """The mean of a cell's inked dots in 8-bit sRGB, rounded to 8 bits."""
    n = len(dots)
    return tuple(int(round(sum(int(round(frame.colour[k][c])) for k in dots) / n))
                 for c in range(3))


def _nearest_tone(mean, tones):
    """The ladder tone nearest `mean`, in 8-bit RGB."""
    return min(tones, key=lambda tone: sum((m - t) ** 2 for m, t in zip(mean, tone)))


def test_every_cell_takes_the_ladder_tone_nearest_its_ink():
    print("\n#188: a cell's colour is the mean of its ink, snapped to its "
          "owner's four-step ladder")
    from orcamon.core.geometry import (
        GROUP_RGB, GROUP_TINT, View, element_color,
    )
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    group = frozenset({10, 11, 12})
    qm = set(range(40))
    for representation in ("cpk", "vdw"):
        for elev, azim in ((20, -60), (0, 0), (60, 120)):
            for see_through, subset, tint in (
                    (False, None, None),
                    (False, qm, None),
                    (False, qm, group),
                    (True, qm, None),
                    (True, qm, group)):
                frame = geometry_text.render_dots(
                    atoms, 100, 40,
                    View(elev=elev, azim=azim, show_labels=False, fog=False,
                         representation=representation, see_through=see_through,
                         group=() if tint is None else tint), subset)
                checked, wrong = 0, []
                for cell in range(frame.width * frame.height):
                    if not frame.cell_bits[cell]:
                        continue
                    dots = _cell_dot_indices(frame, cell)
                    owners = {frame.owner[k] for k in dots}
                    if len(owners) != 1:
                        continue
                    owner = next(iter(owners))
                    # A cell inked only by bond sticks keeps the stick's own
                    # colour; one holding a dot another atom drew keeps its
                    # ghosted mix (#188).
                    if all(frame.dots.kind[k] == geometry_text._STICK for k in dots):
                        continue
                    if any(frame.dots.drawn_by[k] != owner for k in dots):
                        continue
                    tones = _tones(element_color(atoms[owner][0], frame.background))
                    if tint is not None and owner in tint:
                        tones = tuple(geometry_text._mix(tone, GROUP_RGB, GROUP_TINT)
                                      for tone in tones)
                    want = _nearest_tone(_ink_mean(frame, dots), tones)
                    got = frame.cell_colour[cell]
                    if got is None or max(abs(a - b) for a, b in zip(got, want)) > 1e-9:
                        wrong.append((cell, got, want))
                    checked += 1
                check(f"{representation} at ({elev}, {azim}), see-through "
                      f"{'on' if see_through else 'off'}"
                      f"{', a QM subset' if subset else ''}"
                      f"{', with a group' if tint else ''}: every cell's colour "
                      f"is the ladder tone nearest its ink's mean",
                      checked and not wrong,
                      f"{len(wrong)} of {checked}; first {wrong[:3]}")


def test_a_ghost_cell_keeps_its_ghosted_mix():
    print("\n#188: a cell holding a host stick's dot in front of a QM ball keeps "
          "the unsnapped mean of its ink, so the ghost survives")
    from orcamon.core.geometry import View, element_color
    from orcamon.tui import geometry_text

    scene = [("C", -2.0, 0.0, 0.0),
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]
    frame = geometry_text.render_dots(
        scene, 50, 25, View(elev=0, azim=0, show_labels=False, fog=False,
                            see_through=True), {0})
    ghosts = []
    for cell in range(frame.width * frame.height):
        if not frame.cell_bits[cell]:
            continue
        dots = _cell_dot_indices(frame, cell)
        ghost = [k for k in dots
                 if frame.dots.kind[k] == geometry_text._STICK
                 and frame.dots.drawn_by[k] in (1, 2) and frame.owner[k] == 0]
        behind = [k for k in dots
                  if frame.dots.kind[k] == geometry_text._RING
                  and frame.dots.drawn_by[k] == 0 and frame.owner[k] == 0]
        if ghost and behind:
            ghosts.append((cell, dots))
    wrong = [(cell, frame.cell_colour[cell], _ink_mean(frame, dots))
             for cell, dots in ghosts
             if frame.cell_colour[cell] != _ink_mean(frame, dots)]
    check("a host stick crossing a QM ball keeps its cell's unsnapped mean",
          ghosts and not wrong, f"{len(ghosts)} cells; {wrong[:3]}")
    tones = _tones(element_color("C", frame.background))
    snapped = [cell for cell, dots in ghosts
               if frame.cell_colour[cell] != _nearest_tone(_ink_mean(frame, dots), tones)]
    check("and that mix is not a ladder tone, so the ghost is not snapped away",
          ghosts and len(snapped) == len(ghosts), f"{len(snapped)} of {len(ghosts)}")


def test_a_stick_only_cell_keeps_the_sticks_colour():
    print("\n#188: a cell whose ink is bond sticks only keeps the stick's own colour")
    from orcamon.core.geometry import BALL_BOND_RGB, View, element_color
    from orcamon.tui import geometry_text

    pair = [("C", 0.0, -0.75, 0.0), ("O", 0.0, 0.75, 0.0)]
    frame = geometry_text.render_dots(
        pair, 40, 20, View(elev=0, azim=0, show_labels=False, fog=False))
    sticks = []
    for cell in range(frame.width * frame.height):
        if not frame.cell_bits[cell]:
            continue
        dots = _cell_dot_indices(frame, cell)
        if dots and all(frame.dots.kind[k] == geometry_text._STICK for k in dots):
            sticks.append((cell, dots))
    wrong = [(cell, frame.cell_colour[cell], _ink_mean(frame, dots))
             for cell, dots in sticks
             if frame.cell_colour[cell] != _ink_mean(frame, dots)]
    check("a bond-only cell keeps the mean of its own stick dots",
          sticks and not wrong, f"{len(sticks)} cells; {wrong[:3]}")
    off_ladder = []
    for cell, dots in sticks:
        owner = frame.owner[next(k for k in dots if frame.owner[k] is not None)]
        tones = _tones(element_color(pair[owner][0], frame.background))
        if frame.cell_colour[cell] not in tones:
            off_ladder.append(cell)
    check("and it is the stick's grey, not a tone on its owner's ladder",
          sticks and len(off_ladder) == len(sticks)
          and frame.cell_colour[sticks[0][0]] == BALL_BOND_RGB,
          f"{len(off_ladder)} of {len(sticks)}")


def test_text_fog_mixes_by_depth_third():
    print("\nD5: fog is three bins of the framing sphere, mixing toward the background")
    from orcamon.core.geometry import FOG, HOST_FOG, HOST_FOG_POWER, View, element_color
    from orcamon.tui import geometry_text

    view = View(elev=0, azim=0, show_labels=False)
    atoms = [("N", -3.0, 0.0, 0.0), ("O", 0.0, 2.0, 0.0), ("S", 3.0, -2.0, 0.0)]
    frame = geometry_text.render_dots(atoms, 30, 15, view)

    def drawn_colour(i):
        return next(frame.colour[k] for k in range(len(frame.owner))
                    if frame.owner[k] == i and frame.ink[k])

    def expected(element, step, fog=FOG, power=1.0):
        rgb = element_color(element, view.background)
        return geometry_text._mix(rgb, view.background, fog * step ** power)

    for i, (element, step) in enumerate([("N", 5 / 6), ("O", 1 / 2), ("S", 1 / 6)]):
        got, want = drawn_colour(i), expected(element, step)
        check(f"{element}: mixed {FOG * step:.2f} toward the background",
              max(abs(g - w) for g, w in zip(got, want)) <= 1, f"{got} vs {want}")

    clear = geometry_text.render_dots(atoms, 30, 15, View(elev=0, azim=0, fog=False,
                                                          show_labels=False))
    check("with fog off nothing is mixed",
          max(abs(g - w) for g, w in zip(
              next(clear.colour[k] for k in range(len(clear.owner))
                   if clear.owner[k] == 0 and clear.ink[k]),
              element_color("N", view.background))) == 0)

    multilayer = [("O", -3.0, 0.7, 0.0), ("O", -3.0, -0.7, 0.0), ("C", 3.0, 0.0, 0.0)]
    frame = geometry_text.render_dots(multilayer, 30, 15, view, {2})
    drawn = {frame.colour[k] for k in range(len(frame.owner))
             if frame.owner[k] in (0, 1) and frame.ink[k]}
    base = geometry_text._desaturate(element_color("O", view.background))
    want = geometry_text._mix(base, view.background,
                              HOST_FOG * (5 / 6) ** HOST_FOG_POWER)
    check("an environment bond in the far third takes the host fog",
          len(drawn) == 1
          and max(abs(g - w) for g, w in zip(next(iter(drawn)), want)) <= 1,
          f"{drawn} vs {want}")

    for fog in (True, False):
        for view_fog in (View(elev=0, azim=0, fog=fog), View(elev=20, azim=-60, fog=fog)):
            text = geometry_text.render(atoms, 30, 15, view_fog)
            check(f"no span carries dim with fog={fog}",
                  all(not (span.style and span.style.dim) for span in text.spans))


def test_text_draws_the_environment_as_thin_desaturated_bonds():
    print("\nD6, gates 7: the environment is thin desaturated bonds and nothing else")
    from orcamon.core.geometry import View, element_color
    from orcamon.tui import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0),                      # environment, unbonded
             ("C", -2.5, 0.0, 0.9), ("C", -2.5, 0.0, -0.9),  # a QM bond behind it
             ("O", 0.0, 4.0, 1.4), ("O", 0.0, 4.0, 2.8),     # an environment bond
             ("O", 0.0, -4.0, 0.0)]                          # environment, alone
    qm = {1, 2}
    view = View(elev=0, azim=0, show_labels=False, fog=False)
    frame = geometry_text.render_dots(atoms, 30, 15, view, qm)

    zero_screen = (int(frame.projected[0][0]), int(frame.projected[0][1]))
    lone_screen = (int(frame.projected[5][0]), int(frame.projected[5][1]))
    lone_cell = (lone_screen[1] // 4) * 30 + lone_screen[0] // 2
    check("an unbonded environment atom draws nothing, not even a dot",
          not any(frame.owner[k] in (0, 5) for k in range(len(frame.owner)))
          and lone_cell not in frame.glyphs)

    env_bond = {frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] in (3, 4) and frame.ink[k]}
    expected = geometry_text._desaturate(element_color("O", view.background))
    check("an environment bond is the desaturated element colour",
          len(env_bond) == 1
          and max(abs(g - w) for g, w in zip(next(iter(env_bond)), expected)) <= 1,
          f"{env_bond} vs {expected}")

    depth, ink, _colour, owner = frame.dot(*zero_screen)
    check("an environment atom's inside occludes nothing: the QM bond behind shows",
          ink != 0 and owner in (1, 2), f"{frame.dot(*zero_screen)}")

    text = geometry_text.render(atoms, 30, 15, view, qm)
    check("bold and dim no longer mark the layers",
          all(not (span.style and (span.style.bold or span.style.dim)) for span in text.spans))


def test_vdw_draws_no_bond_sticks_in_text():
    print("\nD7: vdW is drawn in text, with no bond sticks, framed so its spheres never clip")
    from orcamon.core.geometry import BALL_BOND_RGB, View, atom_radius
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, -0.9, 0.0), ("C", 0.0, 0.9, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    cpk = geometry_text.render_dots(atoms, 30, 15, view)
    vdw = geometry_text.render_dots(atoms, 30, 15,
                                    View(elev=0, azim=0, show_labels=False,
                                         representation="vdw"))
    mid = (int((cpk.projected[0][0] + cpk.projected[1][0]) / 2),
           int((cpk.projected[0][1] + cpk.projected[1][1]) / 2))
    check("CPK draws the bond at the midpoint between two discs", cpk.dot(*mid)[1] != 0)
    check("vdW draws no bond there, only the atoms' discs",
          vdw.dot(*mid)[2] != BALL_BOND_RGB and vdw.dot(*mid)[3] in (0, 1))

    frame = geometry_text.render_dots(
        geometry_fixture(), 50, 25,
        View(elev=0, azim=0, show_labels=False, representation="vdw"))
    out = []
    for atom_index, atom in enumerate(geometry_fixture()):
        R = atom_radius(atom[0], "vdw", False) * frame.scale
        sx, sy = frame.projected[atom_index][0], frame.projected[atom_index][1]
        if not (R <= sx <= frame.dots_w - 1 - R and R <= sy <= frame.dots_h - 1 - R):
            out.append(atom_index)
    check("every vdW atom's ring is inside the pane", not out, f"{out[:5]}")


def test_vdw_keeps_the_environment_in_text():
    print("\nD6/D7: vdW drops the QM bond sticks in text, not the "
          "environment's thin desaturated sticks")
    from orcamon.core.geometry import BALL_BOND_RGB, View, element_color
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0),          # QM
             ("C", 0.0, 4.0, 0.0), ("C", 1.5, 4.0, 0.0), ("C", 3.0, 4.0, 0.0)]
    qm = {0, 1}
    cells = (60, 30)

    def environment_dots(representation):
        view = View(elev=90, azim=0, representation=representation,
                    show_labels=False, fog=False)
        frame = geometry_text.render_dots(atoms, *cells, view, qm)
        return (frame, sum(1 for k in range(len(frame.owner))
                           if frame.owner[k] in (2, 3, 4) and frame.ink[k]))

    cpk, cpk_env = environment_dots("cpk")
    vdw, vdw_env = environment_dots("vdw")
    check("CPK draws the environment's bond dots", cpk_env > 0, f"{cpk_env}")
    check("vdW draws them too", vdw_env > 0, f"{vdw_env}")

    x0, y0 = int(round(vdw.projected[0][0])), int(round(vdw.projected[0][1]))
    x1, y1 = int(round(vdw.projected[1][0])), int(round(vdw.projected[1][1]))
    middle = vdw.dot((x0 + x1) // 2, (y0 + y1) // 2)
    check("the QM C-O pair draws no stick of its own",
          middle[2] != BALL_BOND_RGB and middle[3] in (0, 1), f"{middle}")

    env_rgb = geometry_text._desaturate(element_color("C", View().background))
    colours = {vdw.colour[k] for k in range(len(vdw.owner))
               if vdw.owner[k] in (2, 3, 4) and vdw.ink[k]}
    check("the environment's vdW dots are its desaturated colour",
          colours and all(max(abs(a - b) for a, b in zip(colour, env_rgb)) <= 1
                          for colour in colours),
          f"{colours}")
    check("and no QM bond stick is drawn in CPK's grey",
          not any(vdw.colour[k] == BALL_BOND_RGB and vdw.ink[k]
                  for k in range(len(vdw.owner))))


def test_text_vdw_framing_agrees_with_picking():
    print("\nD7: in vdW the drawing is screen_positions' rule, so drawing and "
          "picking agree")
    import orcamon.tui.geometry_text as _text
    from orcamon.core.geometry import View, atom_radius, screen_positions

    atoms = geometry_fixture()
    view = View(representation="vdw", show_labels=False)
    cells = (60, 30)
    frame = _text.render_dots(atoms, cells[0], cells[1], view)
    positions = screen_positions(atoms, view, (cells[0] * 2, cells[1] * 4))
    check("every atom is drawn where screen_positions projects it",
          _drawing_matches_screen_positions(frame, atoms, view),
          f"{frame.projected[:2]} vs {positions[:2]}")

    def owns_dot(atom, cell):
        x0, y0 = cell[0] * 2, cell[1] * 4
        return atom is not None and any(
            frame.owner[(y0 + dy) * frame.dots_w + x0 + dx] == atom
            for dy in range(4) for dx in (0, 1))

    in_pane = 0
    bad = []
    for i in range(len(atoms)):
        cell = (int(positions[i][0]) // 2, int(positions[i][1]) // 4)
        if not (0 <= cell[0] < cells[0] and 0 <= cell[1] < cells[1]):
            continue
        in_pane += 1
        picked = _text.atom_at(frame, cell, cells)
        if not owns_dot(picked, cell):
            bad.append((i, cell, picked))
    check("every vdW atom's centre cell picks an atom it draws in that cell",
          in_pane and not bad, f"{in_pane} checked, {bad[:5]}")

    outside = []
    for azim in range(0, 360, 30):
        for elev in (-60, 0, 60):
            turned = _text.render_dots(atoms, 50, 25, View(
                elev=elev, azim=azim, representation="vdw", show_labels=False))
            for i, (element, *_rest) in enumerate(atoms):
                R = atom_radius(element, "vdw", False) * turned.scale
                sx, sy = turned.projected[i][0], turned.projected[i][1]
                if not (R <= sx <= turned.dots_w - 1 - R
                        and R <= sy <= turned.dots_h - 1 - R):
                    outside.append((azim, elev, i))
    check("no atom's vdW ring leaves the pane at 12 rotations",
          not outside, f"{outside[:5]}")


def test_text_see_through_ghosts_the_environment():
    print("\nD8: x ghosts the environment and hands the dot to the QM atom behind it")
    from orcamon.core.geometry import SEE_THROUGH_ALPHA, View, element_color
    from orcamon.tui import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),            # QM, behind the host bond
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]  # the host bond in front
    qm = {0}
    view = View(elev=0, azim=0, show_labels=False, fog=False)
    solid = geometry_text.render_dots(atoms, 50, 25, view, qm)
    cx, cy = int(round(solid.projected[0][0])), int(round(solid.projected[0][1]))
    depth, ink, colour, owner = solid.dot(cx, cy)
    check("with x off the host bond in front owns the centre dot",
          ink != 0 and owner in (1, 2), f"{solid.dot(cx, cy)}")

    ghosted = geometry_text.render_dots(atoms, 50, 25,
                                        View(elev=0, azim=0, show_labels=False,
                                             fog=False, see_through=True), qm)
    _depth, ink, colour, owner = ghosted.dot(cx, cy)
    host = geometry_text._desaturate(element_color("O", view.background))
    # What lies behind is a dot of the QM atom, one of its four shaded tones
    # (#187), so the ghost mix carries whichever tone is drawn under it.
    expected = [tuple(SEE_THROUGH_ALPHA * h + (1 - SEE_THROUGH_ALPHA) * b
                      for h, b in zip(host, tone))
                for tone in _tones(element_color("C", view.background))]
    check("with x on the host dot is ghosted toward the QM colour behind it",
          ink != 0 and any(max(abs(a - b) for a, b in zip(colour, want)) <= 1
                           for want in expected),
          f"{colour} vs {expected}")
    check("and the QM atom behind owns the dot, so a click picks it",
          owner == 0 and geometry_text.atom_at(ghosted, (cx // 2, cy // 4), (50, 25)) == 0,
          f"{owner} {geometry_text.atom_at(ghosted, (cx // 2, cy // 4), (50, 25))}")

    far = None
    for k in range(len(ghosted.owner)):
        # An environment-owned dot has no QM atom behind it.
        if ghosted.owner[k] in (1, 2) and ghosted.ink[k]:
            far = ghosted.colour[k]
            break
    expected = tuple(SEE_THROUGH_ALPHA * h + (1 - SEE_THROUGH_ALPHA) * b
                     for h, b in zip(host, view.background))
    check("a host dot with no QM atom behind it fades toward the background",
          far is not None and max(abs(a - b) for a, b in zip(far, expected)) <= 1,
          f"{far} vs {expected}")


def test_text_labels_are_the_visible_unpicked_qm_atoms_numbers():
    print("\nD9: l writes the visible, unpicked QM atoms' numbers")
    from orcamon.core.geometry import LABEL_RGB, View
    from orcamon.tui import geometry_text

    atoms = [("C", 2.0, 0.0, 0.0),      # 0: near, picked
             ("C", -2.0, 0.0, 0.0),     # 1: hidden directly behind 0
             ("C", 0.0, 2.0, 0.0),      # 2: visible, labelled
             ("O", 0.0, -4.0, 1.6), ("O", 0.0, -4.0, -1.6),  # environment
             ("H", 0.0, 0.0, 0.0)]      # hidden by show_hydrogens
    qm = {0, 1, 2}
    view = View(elev=0, azim=0, show_labels=True, show_hydrogens=False, selected=(0,))
    cells = (60, 30)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view, qm)
    labels = {chars: style for chars, style, _depth in frame.glyphs.values()}
    check("only the visible unpicked QM atom and the pick are labelled",
          labels == {"0": geometry_text._style(LABEL_RGB, view.background),
                     "2": geometry_text._style(LABEL_RGB, view.background)},
          f"{labels}")
    check("a hidden QM atom and a hidden hydrogen get no label",
          "1" not in labels and "5" not in labels)

    check("a label sits at its atom's own cell",
          all(frame.glyphs.get(int(projected[1]) // 4 * cells[0]
                               + int(projected[0]) // 2) is not None
              for projected in (frame.projected[0], frame.projected[2])))

    wire = [("C", 0.0, -0.9, 0.0), ("C", 0.0, 0.9, 0.0)]
    wire_view = View(elev=0, azim=0, representation="wireframe", show_labels=True)
    wire_frame = geometry_text.render_dots(wire, cells[0], cells[1], wire_view)
    wire_labels = {chars for chars, _style, _depth in wire_frame.glyphs.values()}
    check("in wireframe a bonded QM atom is labelled through its bond halves",
          wire_labels == {"0", "1"}, f"{wire_labels}")


def test_distance_labels_are_the_qm_qm_bond_lengths():
    print("\ndistances: each visible QM-QM bond's length, two decimals, centred on "
          "its midpoint")
    from orcamon.core.geometry import DISTANCE_RGB, View
    from orcamon.tui import geometry_text

    cells = (60, 30)

    def midpoint(frame, i, j):
        """The cell holding the pair's projected midpoint."""
        return (int((frame.projected[i][0] + frame.projected[j][0]) / 2) // 2,
                int((frame.projected[i][1] + frame.projected[j][1]) / 2) // 4)

    def written(frame, i, j, length):
        """The glyphs of a `length`-character label centred on the pair's
        midpoint cell, from the cell the centring starts at."""
        col, row = midpoint(frame, i, j)
        start = col - (length - 1) // 2
        out = []
        for offset in range(length):
            glyph = frame.glyphs.get(row * cells[0] + start + offset)
            if glyph is None:
                break
            out.append(glyph)
        return out

    def label(frame, i, j):
        glyphs = written(frame, i, j, 4)
        return "".join(chars for chars, _style, _depth in glyphs)[:4], glyphs

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.0, 0.96, 0.0),      # the QM pair
             ("C", 5.0, 0.0, 0.0), ("C", 5.0, 1.4, 0.0)]        # an environment pair
    view = View(elev=0, azim=0, show_labels=False, fog=False)
    measured = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                            show_distances=True), {0, 1})
    digits, glyphs = label(measured, 0, 1)
    check("the QM O-H distance is written at the pair's midpoint cell, two decimals",
          digits == "0.96", f"{digits!r} {glyphs}")
    check("in the shared distance colour",
          glyphs and all(style == geometry_text._style(DISTANCE_RGB, view.background)
                         for _chars, style, _depth in glyphs))
    col, row = midpoint(measured, 0, 1)
    start = col - (len("0.96") - 1) // 2
    check("the number straddles the midpoint: it starts left of it, and the "
          "midpoint cell holds its middle character",
          start == col - 1
          and measured.glyphs[col + row * cells[0]][0] == "0.96"[col - start]
          and set(measured.glyphs) == {row * cells[0] + start + offset
                                       for offset in range(len("0.96"))},
          f"midpoint {col}, start {start}, glyphs {measured.glyphs}")
    env = geometry_text.render_dots(
        [("O", 0.0, 0.0, 0.0), ("C", 5.0, 0.0, 0.0), ("C", 5.0, 1.4, 0.0)],
        *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                     show_distances=True), {0})
    check("an environment pair draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in env.glyphs.values()),
          f"{env.glyphs}")

    silent = geometry_text.render_dots(atoms, *cells, view, {0, 1})
    check("without show_distances nothing is written at the same cell",
          not written(silent, 0, 1, 4), f"{written(silent, 0, 1, 4)}")

    pair = [("H", 0.0, 0.0, 0.0), ("H", 0.0, 0.70, 0.0)]
    shown = geometry_text.render_dots(
        pair, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                           show_distances=True), {0, 1})
    check("a QM H-H pair draws its distance when the hydrogens are shown",
          label(shown, 0, 1)[0] == "0.70", f"{shown.glyphs}")

    hidden = geometry_text.render_dots(
        pair, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                           show_hydrogens=False, show_distances=True), {0, 1})
    check("a pair with show_hydrogens off draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in hidden.glyphs.values()),
          f"{hidden.glyphs}")

    # Occlusion: a much nearer, larger vdW ball covers atoms behind it.
    def vdw(pair_atoms):
        return geometry_text.render_dots(
            pair_atoms, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                                     see_through=False, show_distances=True,
                                     representation="vdw"))

    covered = vdw([("K", 4.0, 0.0, 0.0), ("C", 0.0, -0.7, 0.0), ("C", 0.0, 0.7, 0.0)])
    check("a pair with both ends hidden behind a nearer atom draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in covered.glyphs.values()),
          f"{covered.glyphs}")
    one_shown = vdw([("K", 4.0, 0.0, 0.0), ("C", 0.0, 0.0, 0.0), ("C", 0.0, 1.7, 0.0)])
    check("with one end visible the same pair draws it",
          label(one_shown, 1, 2)[0] == "1.70", f"{one_shown.glyphs}")


def test_a_pick_is_ringed_and_labelled_in_text():
    print("\nD11: a pick is a cyan ring at the shared ring scale, with its number at the centre")
    import math as _math
    from orcamon.core.geometry import (
        BALL_SCALE, DEFAULT_VDW_RADIUS, LABEL_RGB, SELECTION_RGB,
        SELECTION_RING_SCALE, VDW_RADII, View,
    )
    from orcamon.tui import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    for hidden in (False, True):
        view = View(elev=0, azim=0, show_labels=False, show_hydrogens=not hidden,
                    selected=(1,))
        frame = geometry_text.render_dots(atoms, 40, 12, view)
        sx, sy = frame.projected[1][0], frame.projected[1][1]
        ring = [k for k in range(len(frame.owner))
                if frame.colour[k] == SELECTION_RGB and frame.ink[k]]
        radii = [_math.hypot(k % frame.dots_w - sx, k // frame.dots_w - sy) for k in ring]
        expected = max(2.5, SELECTION_RING_SCALE * BALL_SCALE
                       * VDW_RADII.get("H", DEFAULT_VDW_RADIUS) * frame.scale)
        check(f"the pick's ring is at the shared scale, hidden={hidden}",
              ring and abs(max(radii) - expected) <= 1,
              f"{max(radii) if radii else None:.2f} vs {expected:.2f}")
        labels = {chars for chars, style, _depth in frame.glyphs.values()
                  if style == geometry_text._style(LABEL_RGB, view.background)}
        check(f"and the picked atom's number is at its centre, hidden={hidden}",
              "1" in labels, f"{labels}")

    atoms = geometry_text.render_dots(
        [("O", 0.0, 0.0, 0.0), ("C", -2.5, 0.0, 0.0), ("C", -2.5, 1.4, 0.0)],
        40, 12, View(elev=0, azim=0, show_labels=False, selected=(0,)), {1, 2})
    check("a picked atom behind the host is still ringed and labelled",
          atoms is not None
          and any(chars == "0" for chars, _style, _depth in atoms.glyphs.values()))


def test_a_pick_ring_leaves_the_owner_map_alone():
    print("\nD11/D14: a pick's ring paints over the frame, it takes no dot in "
          "the owner map")
    from orcamon.core.geometry import SELECTION_RGB, View
    from orcamon.tui import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),   # 0: the picked atom, at the back
             ("O", 2.0, 0.0, 0.62)]   # 1: nearer, under the pick's ring
    cells = (40, 20)
    plain_view = View(elev=0, azim=0, show_labels=False, fog=False)
    plain = geometry_text.render_dots(atoms, *cells, plain_view)
    picked = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                            selected=(0,)))
    changed = [((col, row),
                geometry_text.atom_at(plain, (col, row), cells),
                geometry_text.atom_at(picked, (col, row), cells))
               for row in range(cells[1]) for col in range(cells[0])
               if geometry_text.atom_at(plain, (col, row), cells)
               != geometry_text.atom_at(picked, (col, row), cells)]
    check("atom_at answers the same in every cell with atom 0 picked as without",
          not changed, f"{changed[:8]}")
    check("the pick's ring is still drawn in its cyan",
          any(picked.colour[k] == SELECTION_RGB and picked.ink[k]
              for k in range(len(picked.owner))))

    grouped = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                            group=frozenset({0, 1})))
    changed_owners = [(k, grouped.owner[k], plain.owner[k])
                      for k in range(len(plain.owner))
                      if grouped.owner[k] != plain.owner[k]]
    check("the group's tint leaves every dot's owner alone",
          grouped.owner == plain.owner, f"{changed_owners[:5]}")


def test_a_pick_ring_owns_the_cells_it_touches():
    print("\ntext mode: a pick's ring owns every cell it touches, so its cyan "
          "never repaints the picture it crosses")
    from orcamon.core.geometry import SELECTION_RGB, View
    from orcamon.tui import geometry_text

    def cyan_cells(frame):
        """`{cell: the colours of its inked dots}` for every cyan cell."""
        out = {}
        for row in range(frame.height):
            for col in range(frame.width):
                c = row * frame.width + col
                if not frame.cell_bits[c]:
                    continue
                colours = set()
                for dy in range(row * 4, min(row * 4 + 4, frame.dots_h)):
                    for dx in range(col * 2, min(col * 2 + 2, frame.dots_w)):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            colours.add(frame.colour[k])
                if SELECTION_RGB in colours:
                    out[(col, row)] = colours
        return out

    def check_a_pick(frame, label):
        cells = cyan_cells(frame)
        leaks = [(cell, colours) for cell, colours in cells.items()
                 if len(colours) > 1]
        check(f"{label}: the ring is drawn and mixes with no other colour",
              cells and not leaks, f"{len(cells)} cells, leaks {leaks[:4]}")

    # A water molecule: the picked hydrogen's ring passes through cells that
    # hold the oxygen's ring.
    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]
    view = View(elev=0, azim=0, show_labels=False, selected=(1,))
    frame = geometry_text.render_dots(water, 40, 12, view)
    check_a_pick(frame, "a picked hydrogen")
    check("the picked atom's own circle is still drawn in its colour",
          any(frame.ink[k] and frame.owner[k] == 1
              and frame.colour[k] != SELECTION_RGB for k in range(len(frame.owner))))

    # And on a real molecule, where the ring crosses bonds and neighbours.
    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, representation=representation,
                                 selected=(20,)))
        check_a_pick(frame, f"{representation}: 133 atoms")


def test_the_group_tints_an_environment_atoms_bonds():
    print("\nD11: an environment atom in the group has its bond halves tinted")
    from orcamon.core.geometry import GROUP_RGB, GROUP_TINT, View, element_color
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 0.0, 3.0, 0.0), ("O", 0.0, 4.4, 0.0)]
    qm = {0}
    view = View(elev=0, azim=0, show_labels=False, fog=False, group=frozenset({1}))
    frame = geometry_text.render_dots(atoms, 50, 25, view, qm)
    colours = {frame.colour[k] for k in range(len(frame.owner))
               if frame.owner[k] == 1 and frame.ink[k]}
    base = geometry_text._desaturate(element_color("O", view.background))
    expected = tuple(c * (1 - GROUP_TINT) + g * GROUP_TINT for c, g in zip(base, GROUP_RGB))
    check("the environment bond half is drawn mixed toward GROUP_RGB",
          colours and max(max(abs(a - b) for a, b in zip(colour, expected))
                          for colour in colours) <= 1,
          f"{colours} vs {expected}")


def test_the_group_tints_once_with_see_through():
    print("\nD11/D8: a group atom's dots get one GROUP_TINT mix, after the "
          "see-through composite")
    from orcamon.core.geometry import GROUP_RGB, GROUP_TINT, View
    from orcamon.tui import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),           # QM, behind the host bond
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]  # the host bond
    qm = {0}
    for see_through in (False, True):
        base = dict(elev=0, azim=0, show_labels=False, fog=False,
                    see_through=see_through)
        plain = geometry_text.render_dots(atoms, 50, 25, View(**base), qm)
        for member in (0, 1):
            grouped = geometry_text.render_dots(
                atoms, 50, 25, View(**base, group=frozenset({member})), qm)
            seen = bad = 0
            for k in range(len(plain.owner)):
                if plain.owner[k] != member or not plain.ink[k]:
                    continue
                seen += 1
                want = tuple((1 - GROUP_TINT) * c + GROUP_TINT * g
                             for c, g in zip(plain.colour[k], GROUP_RGB))
                got = grouped.colour[k]
                if max(abs(a - b) for a, b in zip(want, got)) > 1:
                    if bad == 0:
                        first = (plain.colour[k], want, got)
                    bad += 1
            check(f"group atom {member} is tinted exactly once, x={see_through}",
                  seen > 0 and bad == 0,
                  f"{bad}/{seen} differ" + (f", e.g. {first}" if bad else ""))


def test_the_text_palette_is_one_shared_contrast_rule():
    print("\nD12: one contrast function, no text-only styles left")
    import re
    from orcamon.core.geometry import (
        MIN_CONTRAST_LUMA, View, element_color, luma,
    )
    from orcamon.tui import geometry_text

    source = Path(HERE).parent / "src" / "orcamon"
    stale = []
    helpers = []
    for path in sorted(source.rglob("*.py")):
        body = path.read_text()
        for name in ("SELECTED_STYLE", "GROUP_STYLE", "_STYLE_LIGHT",
                     "TEXT_ELEMENT_COLORS_LIGHT", "SHOW_HYDROGENS_UP_TO"):
            if re.search(r"\b%s\b" % re.escape(name), body):
                stale.append((path.name, name))
        if path.name == "geometry_text.py":
            helpers += [(path.name, name) for name in re.findall(r"def (\w+)", body)
                        if name in ("_is_light", "element_color", "contrast")]
    check("the text-only styles and the old hydrogen cap are gone", not stale, f"{stale}")
    check("the renderer defines no colour-contrast helper of its own",
          not helpers, f"{helpers}")

    for element in ("H", "C", "N", "O", "S", "Cl", "Br", "P"):
        adjusted = element_color(element, (240, 240, 240))
        gap = abs(240 - luma(adjusted))
        check(f"{element} on a 240 surface: a {gap:.0f} luma gap",
              gap >= MIN_CONTRAST_LUMA - 0.5 or element in ("H", "C"),
              f"{adjusted} {gap:.0f}")
    check("H keeps its (112, 112, 112) override",
          element_color("H", (240, 240, 240)) == (112, 112, 112))
    light = (216, 216, 216)
    check("on textual-light's 216 surface H keeps its override and C its #383838",
          element_color("H", light) == (112, 112, 112)
          and element_color("C", light) == (56, 56, 56))
    check("and every other listed element is adjusted to a 120 luma gap",
          all(abs(216 - luma(element_color(element, light))) >= MIN_CONTRAST_LUMA
              for element in ("N", "O", "S", "Cl", "Br", "P")),
          {element: element_color(element, light) for element in ("N", "O", "S", "Cl", "Br", "P")})
    check("a dark background adjusts nothing",
          all(element_color(element, (30, 30, 30))
              == tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
              for element, h in (("H", "#FFFFFF"), ("C", "#909090"), ("S", "#FFFF30"))))

    # On a light surface the renderer draws every element in the adjusted
    # colour, on its four-step ladder.
    elements = ["H", "C", "N", "O", "S", "Cl", "Br", "P"]
    atoms = [(element, 5.0 * math.cos(2 * math.pi * k / len(elements)),
              5.0 * math.sin(2 * math.pi * k / len(elements)), 0.0)
             for k, element in enumerate(elements)]
    view = View(fog=False, show_labels=False, background=(240, 240, 240))
    cells = (40, 20)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view)
    for i, element in enumerate(elements):
        # Shaded in four tones (#187): the ring draws the atom's own colour,
        # the ladder's top diffuse step.
        colours = {frame.colour[k]
                   for k in _fill_dots(frame, i, geometry_text._RING)}
        check(f"{element} on a light surface: one ring colour", len(colours) == 1,
              f"{colours}")
        own = next(iter(colours))
        off = [_tone(frame.colour[k], _tones(own))
               for k in _fill_dots(frame, i, geometry_text._FILL)]
        check(f"{element} on a light surface: its fill shares the four-step ladder",
              None not in off, f"{sorted(step for step in off if step is not None)}")
        check(f"{element} on a light surface: drawn in its adjusted colour",
              max(abs(a - b) for a, b in zip(own, element_color(element, (240, 240, 240)))) <= 1,
              f"{own} vs {element_color(element, (240, 240, 240))}")

    # The public styles the text pane had are no longer its own.
    check("geometry_text no longer carries a palette of its own",
          not hasattr(geometry_text, "TEXT_ELEMENT_COLORS_LIGHT")
          and not hasattr(geometry_text, "QM_BOND_STYLE_LIGHT"))


def _bresenham(x0, y0, x1, y1):
    """The dots the renderers' line walks, in order."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    dots = []
    while True:
        dots.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return dots
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def test_bond_orders_draw_the_lines_the_reading_names():
    print("\nD15: an order is one reading, drawn as the lines it names")
    from orcamon.core.bondorders import BondOrders, lines
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, -0.8, 0.0), ("O", 0.0, 0.8, 0.0)]
    view = View(elev=0, azim=0, show_labels=False, fog=False)

    def orders(value, covered=(0, 1)):
        return BondOrders("Mayer", {} if value is None else {(0, 1): value}, frozenset(covered))

    check("the reading: None solid, 0.3 and 0.0 dashed, 1.0 one, 1.5 solid+dashed, 2.0 two, 3.0 three",
          lines(None) == ("solid",) and lines(0.3) == ("dashed",)
          and lines(0.0) == ("dashed",) and lines(1.0) == ("solid",)
          and lines(1.5) == ("solid", "dashed") and lines(2.0) == ("solid", "solid")
          and lines(3.0) == ("solid", "solid", "solid"),
          f"{lines(None)} {lines(0.3)} {lines(1.5)} {lines(2.0)} {lines(3.0)}")

    single = geometry_text.render_dots(atoms, 40, 20, view)
    double = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(2.0))
    mx = int((single.projected[0][0] + single.projected[1][0]) / 2)
    my = int((single.projected[0][1] + single.projected[1][1]) / 2)
    check("text: a 2.0 order sets a dot 2.5 dots perpendicular to the midpoint, "
          "and 1.0 leaves it empty",
          double.dot(mx, my + 2)[1] != 0
          and single.dot(mx, my + 2)[1] == 0
          and geometry_text.render_dots(atoms, 40, 20, view,
                                        bond_orders=orders(1.0)).dot(mx, my + 2)[1] == 0,
          f"{double.dot(mx, my + 2)} {single.dot(mx, my + 2)}")

    triple = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(3.0))
    check("text: 3.0 sets both perpendicular offsets",
          triple.dot(mx, my + 2)[1] != 0 and triple.dot(mx, my - 2)[1] != 0,
          f"{triple.dot(mx, my + 2)} {triple.dot(mx, my - 2)}")

    def axis_dots(frame):
        return sum(1 for x, y in _bresenham(int(frame.projected[0][0]), int(frame.projected[0][1]),
                                            int(frame.projected[1][0]), int(frame.projected[1][1]))
                   if frame.dot(x, y)[1])

    solid, dashed = axis_dots(single), axis_dots(
        geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(0.3)))
    check("text: 0.3 and a covered pair the block omits draw a dashed axis, fewer dots than 1.0",
          dashed < solid
          and axis_dots(geometry_text.render_dots(atoms, 40, 20, view,
                                                  bond_orders=orders(0.0))) == dashed,
          f"solid {solid}, dashed {dashed}")

    aromatic = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(1.5))
    line = list(_bresenham(int(aromatic.projected[0][0]), my + 2,
                           int(aromatic.projected[1][0]), my + 2))
    aromatic_dots = sum(1 for x, y in line if aromatic.dot(x, y)[1])
    solid_line = sum(1 for x, y in _bresenham(int(double.projected[0][0]), my + 2,
                                              int(double.projected[1][0]), my + 2)
                     if double.dot(x, y)[1])
    check("text: 1.5 draws one solid line and one dashed, the dashed line sparser",
          aromatic_dots > 0 and aromatic_dots < solid_line,
          f"{aromatic_dots} vs {solid_line}")

    uncovered = geometry_text.render_dots(atoms, 40, 20, view,
                                          bond_orders=BondOrders("Mayer", {}, frozenset({0})))
    check("text: an uncovered pair draws one solid line, the same as 1.0",
          uncovered.to_text() == geometry_text.render_dots(
              atoms, 40, 20, view, bond_orders=orders(1.0)).to_text())
    check("text: no orders block at all draws the same as order 1.0",
          single.to_text() == geometry_text.render_dots(
              atoms, 40, 20, view, bond_orders=orders(1.0)).to_text())


def test_bond_orders_come_from_the_core():
    print("\nD15: the renderer owns no rule for reading an order")
    import re
    source = Path(HERE).parent / "src" / "orcamon"
    body = (source / "tui" / "geometry_text.py").read_text()
    found = [definition for definition in re.findall(r"def (\w+)", body)
             if "order" in definition]
    check("no order-to-drawing function lives in the renderer", not found, f"{found}")
    from orcamon.core import bondorders
    check("the one reading is the core's", callable(bondorders.lines))


def test_a_dot_aspect_keeps_a_rings_shape():
    print("\nD13: a terminal cell's dot aspect stretches a ring and keeps it round")
    import math

    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0)]
    # Dots are 120x160 here, so the width frames the ring at both aspects and
    # a row's growth is the aspect's alone.
    cells = (60, 40)
    view = View(elev=0, azim=0, zoom=0.1, show_labels=False)

    def ring(aspect):
        frame = geometry_text.render_dots(atoms, cells[0], cells[1], view,
                                          dot_aspect=aspect)
        dots = [(k % frame.dots_w, k // frame.dots_w) for k in range(len(frame.owner))
                if frame.owner[k] == 0 and frame.ink[k]]
        return (max(x for x, _ in dots) - min(x for x, _ in dots),
                max(y for _, y in dots) - min(y for _, y in dots)), frame

    (wide, tall), frame = ring(1.0)
    R = atom_radius("C", "cpk", False) * frame.scale
    check("the carbon's ring is at least 3 dots across", R >= 3 and wide >= 3,
          f"R {R:.1f}, {wide} dots")
    (wide12, tall12), _frame = ring(1.2)
    check("at dot_aspect 1.2 the ring's row extent is ceil(1.2 x) its 1.0 extent (+/-1)",
          abs(tall12 - math.ceil(1.2 * tall)) <= 1 and wide12 == wide,
          f"x {wide} -> {wide12}, rows {tall} -> {tall12}")


def test_the_default_dot_aspect_draws_the_stage_four_frame():
    print("\nD13: no aspect is byte-for-byte the 2x4 cell's frame")
    from orcamon.core.geometry import REPRESENTATIONS, View
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    layer = geometry_qm_region(atoms)
    same = []
    for qm in (None, layer):
        for representation in REPRESENTATIONS:
            view = View(representation=representation, show_labels=True)
            placed = geometry_text.render(atoms, 50, 25, view, qm)
            explicit = geometry_text.render(atoms, 50, 25, view, qm, dot_aspect=1.0)
            same.append(placed.plain == explicit.plain
                        and list(placed.spans) == list(explicit.spans))
    check("every representation and layer renders the same text and spans with "
          "the argument omitted and with 1.0", all(same), f"{same}")


def test_no_atom_leaves_the_pane_at_any_dot_aspect():
    print("\nD13: an aspect stretches the frame so an atom's ring still fits the pane")
    import math

    from orcamon.core.geometry import View, atom_radius
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    cells = (60, 30)
    outside = []
    for aspect in (0.8, 1.2, 1.5):
        for representation in ("cpk", "vdw"):
            for azim in range(0, 360, 30):
                for elev in (-60, 0, 60):
                    frame = geometry_text.render_dots(
                        atoms, cells[0], cells[1],
                        View(elev=elev, azim=azim, representation=representation,
                             show_labels=False), dot_aspect=aspect)
                    for i, (element, *_rest) in enumerate(atoms):
                        R = atom_radius(element, representation) * frame.scale
                        across, down = math.ceil(R), math.ceil(R * aspect)
                        cxi, cyi = (int(round(frame.projected[i][0])),
                                    int(round(frame.projected[i][1])))
                        if not (across <= cxi < frame.dots_w - across
                                and down <= cyi < frame.dots_h - down):
                            outside.append((aspect, representation, azim, elev, i))
    check("every atom's ring stays inside the pane, at 12 azimuths x 3 elevations",
          not outside, f"{outside[:5]}")


def test_picking_follows_the_dot_aspect():
    print("\nD13: the fallback pick follows the aspect the frame was drawn with")
    from orcamon.core.geometry import View, pick_atom, screen_positions
    from orcamon.tui import geometry_text

    # World z is screen y at elev 0, azim 0, and these hydrogens are about a
    # dot and a half across here, so each is a couple of braille dots.
    atoms = [("H", 0.0, 0.0, 6.4), ("H", 0.0, 0.0, -6.4)]
    view = View(elev=0, azim=0, show_labels=False)
    frame, cells = (64, 100), (32, 25)
    click = (16, 3)  # the cell the aspect-1.2 position is drawn in
    drawn = geometry_text.render_dots(atoms, cells[0], cells[1], view, dot_aspect=1.2)
    check("at dot_aspect 1.2 this small atom's own dots are in the clicked cell",
          geometry_text.atom_at(drawn, click, cells) == 0,
          f"{[drawn.dot(dx, dy) for dx, dy in ((32, 15), (32, 14))]}")
    check("at dot_aspect 1.2 the fallback picks the atom drawn under the click",
          pick_atom(atoms, view, frame, cells, click, dot_aspect=1.2) == 0)
    check("at the default aspect the same click picks nothing: only the corrected "
          "position reaches PICK_RADIUS_CELLS",
          pick_atom(atoms, view, frame, cells, click) is None)

    plain = screen_positions(atoms, view, frame)
    stretched = screen_positions(atoms, view, frame, 1.2)
    check("screen_positions stretches y about the frame's centre by the aspect",
          abs((frame[1] / 2 - stretched[0][1])
              - 1.2 * (frame[1] / 2 - plain[0][1])) <= 1e-9,
          f"{plain[0]} vs {stretched[0]}")


def test_a_label_never_writes_over_a_picks_number():
    print("\nD4/D11: picks draw last, so with `l` on no neighbour's label "
          "writes over a pick's number")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    cells = (60, 30)
    view = View(elev=0, azim=0, show_labels=True, fog=False, selected=(12,))
    # Twelve carbons spread out below, so the pick has a two-digit number;
    # atom 12 at the origin and atom 13 one cell to its right.
    placed = None
    for gap in (0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5):
        atoms = [("C", 0.0, -10.0 + 20.0 * k / 11, -6.0) for k in range(12)]
        atoms += [("C", 0.0, 0.0, 0.0), ("C", 0.0, gap, 0.0)]
        frame = geometry_text.render_dots(atoms, *cells, view)
        c12 = (int(frame.projected[12][0]) // 2, int(frame.projected[12][1]) // 4)
        c13 = (int(frame.projected[13][0]) // 2, int(frame.projected[13][1]) // 4)
        if c13 == (c12[0] + 1, c12[1]):
            placed = (atoms, c12)
            break
    check("a separation puts atom 13's label in the second cell of pick 12's number",
          placed is not None)
    if placed is not None:
        atoms, c12 = placed
        line = geometry_text.render(atoms, *cells, view).plain.split("\n")[c12[1]]
        check("the pick's cells read 12, not the neighbour's label",
              line[c12[0]:c12[0] + 2] == "12", repr(line[c12[0]:c12[0] + 3]))

    atoms = geometry_fixture()
    wrong = []
    for i in range(len(atoms)):
        picked = View(show_labels=True, selected=(i,))
        frame = geometry_text.render_dots(atoms, 100, 40, picked)
        col, row = int(frame.projected[i][0]) // 2, int(frame.projected[i][1]) // 4
        line = geometry_text.render(atoms, 100, 40, picked).plain.split("\n")[row]
        if line[col:col + len(str(i))] != str(i)[:100 - col]:
            wrong.append((i, line[col:col + 3]))
    check("on the 133-atom fixture with `l` on, every single pick shows its own number",
          not wrong, f"{len(wrong)} of {len(atoms)}, e.g. {wrong[:5]}")


def test_a_glyph_outside_the_pane_is_not_written():
    print("\nD11/D9: a glyph outside the pane's columns is dropped, and one "
          "that runs past the right edge is clipped")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    cells = (30, 12)
    atoms = [("C", 1.5 * k, 1.5 * k, 0.0) for k in range(-6, 7)]
    for azim in (0, 90):
        view = View(elev=0, azim=azim, show_labels=False, fog=False, zoom=3.0,
                    selected=(12,))
        text = geometry_text.render(atoms, *cells, view).plain
        lines = text.split("\n")
        check(f"atom 12's label is outside the pane at azim {azim} and is not written",
              "12" not in text, f"{[(r, line.index('12')) for r, line in enumerate(lines) if '12' in line]}")

    # A label that starts in the last column keeps its first character and
    # drops the second, so the row stays exactly the pane's width.
    line = [("C", 0.0, 1.5 * k, 0.0) for k in range(-6, 7)]
    zoom = None
    for tenth in range(80, 200):
        candidate = tenth / 100.0
        frame = geometry_text.render_dots(
            line, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                               zoom=candidate, selected=(12,)))
        if int(frame.projected[12][0]) // 2 == cells[0] - 1:
            zoom = candidate
            break
    check("a zoom puts atom 12's centre in the pane's last column", zoom is not None,
          f"{zoom}")
    if zoom is not None:
        text = geometry_text.render(
            line, *cells, View(elev=0, azim=0, show_labels=False, fog=False,
                               zoom=zoom, selected=(12,))).plain
        rows = text.split("\n")
        row = int(frame.projected[12][1]) // 4
        check("its clipped label writes the first digit in the last column",
              rows[row][cells[0] - 1] == "1" and "12" not in text,
              f"{rows[row]!r}")
        check("and no row wraps past the pane's width",
              all(len(each) == cells[0] for each in rows),
              f"{[len(each) for each in rows]}")


def test_the_text_owner_map_picks_the_atom_it_drew():
    print("\nD14: the dot owner map names the atom drawn under the click")
    from orcamon.core.geometry import View
    from orcamon.tui import geometry_text

    atoms = geometry_fixture()
    view = View(show_labels=False)
    cells = (60, 30)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view)

    def owns_dot(atom, cell):
        x0, y0 = cell[0] * 2, cell[1] * 4
        return atom is not None and any(
            frame.owner[(y0 + dy) * frame.dots_w + x0 + dx] == atom
            for dy in range(4) for dx in (0, 1))

    checked = 0
    bad = []
    for i, (sx, sy, _depth) in enumerate(frame.projected):
        cell = (int(sx) // 2, int(sy) // 4)
        if not (0 <= cell[0] < cells[0] and 0 <= cell[1] < cells[1]):
            continue
        checked += 1
        picked = geometry_text.atom_at(frame, cell, cells)
        if not owns_dot(picked, cell):
            bad.append((i, cell, picked))
    check("every visible atom's centre cell is checked",
          checked == sum(1 for sx, sy, _d in frame.projected
                         if 0 <= int(sx) // 2 < cells[0]
                         and 0 <= int(sy) // 4 < cells[1]),
          f"{checked} checked of {len(atoms)}")
    check("the pick names an atom that draws in the clicked cell", not bad, f"{bad[:5]}")

    hidden = View(show_labels=False, show_hydrogens=False)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], hidden)
    hydrogen = next(i for i, atom in enumerate(atoms) if atom[0] == "H")
    check("a hidden hydrogen owns no dot and cannot be clicked",
          not any(owner_index == hydrogen for owner_index in frame.owner)
          and geometry_text.atom_at(
              frame, (int(frame.projected[hydrogen][0]) // 2,
                      int(frame.projected[hydrogen][1]) // 4), cells) != hydrogen)

    check("with no atoms there is no frame and no pick",
          geometry_text.render_dots([], 20, 10) is None
          and geometry_text.atom_at(None, (1, 1), (20, 10)) is None)


def test_a_click_picks_the_atom_under_it():
    print("\na click picks the atom its projection is nearest, and toggles it")
    from orcamon.core.geometry import (
        REPRESENTATIONS, View, pick_atom, screen_positions, toggle_selection,
    )
    from orcamon.tui import geometry_text

    molecules = [("C", 0.1, 0.2, 0.3), ("O", 1.3, -0.4, 0.2), ("H", -0.9, 0.8, -0.5),
                 ("N", 0.4, 1.5, 1.1), ("K", -1.2, -1.0, 0.6)]
    # The picking fixture of the plan: one atom on each axis, so the camera's
    # sign and the cell aspect can both be read off its positions.
    five = [("C", 0, 0, 0), ("O", 0, 2, 0), ("H", 0, -2, 0), ("N", 1, 0, 0), ("S", -1, 0, 0)]

    def matches(atoms, view):
        return _drawing_matches_screen_positions(
            geometry_text.render_dots(atoms, 45, 37, view), atoms, view)

    views = [View(), View(elev=35, azim=110, zoom=1.7, pan=(0.3, -0.2, 0.1))]
    agree = True
    for representation in REPRESENTATIONS:
        for view in views:
            view.representation = representation
            agree = agree and matches(molecules, view)
    check("the drawing uses screen_positions to 1e-9 in every representation and view",
          agree)

    positions = [tuple(round(c, 6) for c in p)
                 for p in screen_positions(five, View(elev=0, azim=0), (100, 100))]
    check("at (100, 100) the five fixture lands on the frame's own grid",
          positions == [(50.0, 50.0, 0.0), (90.0, 50.0, 0.0), (10.0, 50.0, 0.0),
                        (50.0, 50.0, 1.0), (50.0, 50.0, -1.0)], f"{positions}")

    def pick(click, view=None):
        return pick_atom(five, view if view is not None else View(elev=0, azim=0),
                         (100, 100), (20, 10), click)

    clicks = [(9, 4), (17, 5), (14, 5), (1, 4)]
    picked = [pick(click) for click in clicks]
    check("the nearest projected centre within 1.5 cells wins, ties to the nearest viewer",
          picked == [3, 1, None, 2], f"{picked}")

    check("a hidden hydrogen cannot be clicked",
          pick((1, 4), View(elev=0, azim=0, show_hydrogens=False)) is None)

    check("toggle_selection adds, drops, and drops the oldest past MAX_PICKED",
          toggle_selection((), 3) == (3,)
          and toggle_selection((3,), 3) == ()
          and toggle_selection((0, 1, 2, 3), 4) == (1, 2, 3, 4)
          and toggle_selection((0, 1), 2) == (0, 1, 2))

    check("nothing to pick, or no size to pick in, is None",
          pick_atom([], View(), (100, 100), (20, 10), (1, 1)) is None
          and pick_atom(five, View(), (100, 100), (0, 10), (1, 1)) is None)


def test_the_job_tree_rows():
    print("\nthe job list's rows are a pure function of entries and open folders (D7, D8)")
    from orcamon.tui import jobtree

    E = [("a/bad", "a/bad/job.out"), ("a/ok", "a/ok/job.out"),
         ("b/c/deep", "b/c/deep/job.inp"), ("top", "top/job.out")]

    def rows(entries, open_folders, width=40):
        return [(r.key, r.text) for r in jobtree.build_rows(entries, open_folders, width)]

    got = rows(E, {"a"})
    check("an open folder shows its children and a closed one hides them",
          got == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▸ bad/"),
                  ("dir:a/ok", "  ▸ ok/"), ("dir:b/c/deep", "▸ b/c/deep/"),
                  ("dir:top", "▸ top/")], f"{got}")

    opened = jobtree.build_rows(E, {"a", "a/bad", "b/c/deep"})
    got = [(row.key, row.text) for row in opened]
    check("opening a job's own folder shows the file it is read from",
          got == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▾ bad/"),
                  ("a/bad", "      job.out"), ("dir:a/ok", "  ▸ ok/"),
                  ("dir:b/c/deep", "▾ b/c/deep/"), ("b/c/deep", "    job.inp"),
                  ("dir:top", "▸ top/")], f"{got}")

    got = rows(E, set())
    check("folders start closed and their jobs are not rows",
          got == [("dir:a", "▸ a/"), ("dir:b/c/deep", "▸ b/c/deep/"),
                  ("dir:top", "▸ top/")], f"{got}")

    got = rows([(".", "job.out"), ("w", "w/job.inp")], {"w"})
    check("a job in the root itself is a file row at the top level",
          got == [(".", "  job.out"), ("dir:w", "▾ w/"),
                  ("w", "    job.inp")], f"{got}")

    got = rows([("x", "x/job.out"), ("x/y", "x/y/job.out")], {"x", "x/y"})
    check("a job directory holding another job's directory nests",
          got == [("dir:x", "▾ x/"), ("x", "    job.out"),
                  ("dir:x/y", "  ▾ y/"), ("x/y", "      job.out")], f"{got}")

    got = rows([("d/job", "d/job.out"), ("d/echo", "d/echo.toml")], {"d"})
    check("two jobs in one directory are two file rows",
          got == [("dir:d", "▾ d/"), ("d/job", "    job.out"),
                  ("d/echo", "    echo.toml")], f"{got}")

    holds = {row.key: row.holds_file for row in opened}
    check("the ancestors of a file row, the merged folders and own_folder (D10)",
          jobtree.ancestors("a/bad", E) == ["a", "a/bad"]
          and jobtree.ancestors("b/c/deep", E) == ["b/c/deep"]
          and jobtree.folders(E) == ["a", "a/bad", "a/ok", "b/c/deep", "top"]
          and jobtree.own_folder("top", E) == "top"
          and jobtree.folder_ancestors("a/bad", E) == ["a"]
          and holds["dir:a/bad"] is True and holds["dir:a"] is False, f"{holds}")

    got = jobtree.build_rows(
        [("a/b", "a/b/job.out"), ("a/" + "n" * 50, "a/" + "n" * 50 + "/job.out")],
        {"a"}, width=20)[2].text
    check("a name too long for the column is cut and ends in an ellipsis",
          got == "  ▸ " + "n" * 15 + "…", f"{got!r}")


def test_a_row_names_its_path():
    print("\na selected row names the exact path it stands for, inside the "
          "root, ignoring a colliding tree path's [stem] suffix")
    from orcamon.tui import jobtree

    root = Path("/tmp/opencode/rowpath")
    tree_paths = {
        "calc/opt1": "calc/opt1.out",
        "collide": "out.log [collide]",
        "top": "top.out [top]",
    }
    shown_files = {"calc/opt1": "opt1.out", "collide": "out.log", "top": "top.out"}
    row = lambda label: jobtree.Row(label, "  " + label, 0, label, None, False)
    folder = jobtree.Row("dir:a/b/c", "▾ a/b/c/", 0, None, "a/b/c", True)
    nameless = jobtree.Row("", "  ", 0, None, None, False)
    path = lambda label: jobtree.row_path(row(label), root, tree_paths, shown_files)

    check("a file row names its Shown file's real path under the root",
          path("calc/opt1") == root / "calc/opt1.out", f"{path('calc/opt1')}")

    check("a colliding file row ignores the [stem] display suffix",
          path("collide") == root / "out.log" and path("top") == root / "top.out",
          f"{path('collide')} {path('top')}")

    check("a folder row names that directory, including a merged path",
          jobtree.row_path(folder, root, tree_paths, shown_files) == root / "a/b/c",
          f"{jobtree.row_path(folder, root, tree_paths, shown_files)}")

    check("a row that names nothing returns None",
          jobtree.row_path(nameless, root, tree_paths, shown_files) is None, "")

    named = [path("calc/opt1"), path("collide"), path("top"),
             jobtree.row_path(folder, root, tree_paths, shown_files)]
    check("every returned path is inside the root",
          all(one == root or root in one.parents for one in named), f"{named}")


def test_the_job_list_searches():
    print("\nthe jobs list searches label and shown file by case-insensitive "
          "subsequence, as a flat list in order (search)")
    from orcamon.tui import jobtree

    E = [("calc/mol_opt", "calc/mol_opt/opt.out"),
         ("calc/scan", "calc/scan/scan.log"),
         ("mol_opt", "mol_opt/job.inp")]
    files = {"calc/mol_opt": "opt.out", "calc/scan": "scan.log", "mol_opt": "job.inp"}

    check("a query matches a label as a case-insensitive subsequence",
          jobtree.matches("calc/mol_opt", "opt.out", "MOPT")
          and jobtree.matches("calc/mol_opt", "opt.out", "mopt")
          and not jobtree.matches("calc/scan", "scan.log", "mopt"),
          "")

    check("a query matches the shown file as well as the label",
          jobtree.matches("calc/mol_opt", "opt.out", "opt.out")
          and not jobtree.matches("calc/scan", "scan.log", "opt.out"),
          "")

    got = [(r.key, r.text, r.depth, r.job, r.folder) for r in
           jobtree.build_flat_rows(E, "o", files)]
    check("every match is a flat row naming the job's full label, in order",
          got == [(label, label, 0, label, None) for label, _ in E], f"{got}")

    check("a query that matches nothing gives no rows",
          jobtree.build_flat_rows(E, "zzz", files) == [], "")

    folds = {"calc", "calc/mol_opt"}
    check("with no query the view is the tree, unchanged",
          jobtree.build_view(E, folds, "", files) == jobtree.build_rows(E, folds),
          "")

    check("with a query the view is the flat list",
          jobtree.build_view(E, folds, "scan", files)
          == jobtree.build_flat_rows(E, "scan", files), "")


def test_the_job_list_sorts():
    print("\nthe jobs list sorts by status (needs a look first) or label, and "
          "reverses, as a flat list (sort)")
    from orcamon.tui import jobtree

    E = [
        ("run_b", "run_b/job.out"), ("quiet", "quiet/job.out"),
        ("plateau", "plateau/job.out"), ("failed", "failed/job.out"),
        ("stopped", "stopped/job.out"), ("queued", "queued/job.out"),
        ("fin_flag", "fin_flag/job.out"), ("finished", "finished/job.out"),
        ("not_run", "not_run/job.out"), ("run_a", "run_a/job.out"),
    ]
    files = {label: "job.out" for label, _ in E}
    statuses = {
        "run_b": "running", "run_a": "running", "plateau": "running",
        "quiet": "quiet", "failed": "failed", "stopped": "stopped",
        "queued": "queued", "fin_flag": "finished", "finished": "finished",
        "not_run": "not run",
    }
    order = lambda sort: [r.key for r in
                          jobtree.build_view(E, set(), "", files, sort=sort,
                                             statuses=statuses)]
    expected = ["plateau", "run_a", "run_b", "quiet", "failed", "stopped",
                "queued", "fin_flag", "finished", "not_run"]
    check("a status sort runs running first, ties by label, and ends at not run",
          order(("status", False)) == expected, f"{order(('status', False))}")
    check("the order has no stalled? slot", "stalled?" not in jobtree.STATUS_ORDER,
          f"{jobtree.STATUS_ORDER}")

    check("a reversed status sort flips the whole order",
          order(("status", True)) == list(reversed(expected)),
          f"{order(('status', True))}")

    check("a job sort is A to Z, reversed Z to A",
          order(("job", False)) == sorted(files)
          and order(("job", True)) == sorted(files, reverse=True),
          f"{order(('job', False))} {order(('job', True))}")

    check("the status rank puts running at the top and ranks by status alone",
          jobtree.status_rank("running") == 0
          and jobtree.status_rank("finished") < jobtree.status_rank("not run")
          and jobtree.status_rank("not run")
          == max(jobtree.status_rank(value) for value in statuses.values()),
          f"{jobtree.status_rank('finished')} "
          f"{jobtree.status_rank('not run')}")

    query = lambda sort: [r.key for r in
                          jobtree.build_view(E, set(), "e", files, sort=sort,
                                             statuses=statuses)]
    check("a search and a sort compose: the matches come back ordered",
          query(None) == ["quiet", "plateau", "failed", "stopped", "queued",
                          "finished"]
          and query(("job", False))
          == ["failed", "finished", "plateau", "queued", "quiet", "stopped"]
          and query(("status", False))
          == ["plateau", "quiet", "failed", "stopped", "queued", "finished"],
          f"{query(None)} {query(('job', False))} {query(('status', False))}")

    check("with no query and no sort the view is the tree, unchanged",
          jobtree.build_view(E, {"run_a"}, "", files, statuses=statuses)
          == jobtree.build_rows(E, {"run_a"}), "")


def test_the_job_list_ranks_substring_matches():
    print("\na search puts jobs whose label or shown file holds the query as "
          "one piece before subsequence-only matches, stably; a sort drops "
          "that ranking (search, sort)")
    from orcamon.tui import jobtree

    E = [("a_b", "a_b/job.out"), ("abinitio", "abinitio/job.out"),
         ("axb", "axb/job.out"), ("scan", "run_ab.log"),
         ("a__b", "a__b/job.out")]
    files = {label: shown for label, shown in E}

    order = [r.key for r in jobtree.build_flat_rows(E, "ab", files)]
    check("jobs holding the query as one piece come first, each group in the "
          "entries' order",
          order == ["abinitio", "scan", "a_b", "axb", "a__b"], f"{order}")

    check("the ranking ignores case, as the predicate does",
          [r.key for r in jobtree.build_flat_rows(E, "AB", files)] == order, "")

    got = [r.key for r in
           jobtree.build_view(E, set(), "ab", files, sort=("job", False))]
    check("an active sort orders every match by its column and drops the "
          "ranking", got == sorted(files), f"{got}")


def test_the_flat_list_shows_the_tail_of_a_long_label():
    print("\na flat row too long for the job column ends in the job's own "
          "label tail, so deep siblings stay distinguishable (search, sort)")
    from orcamon.tui import jobtree

    E = [("a/deep/very_long_directory/calc_a",
          "a/deep/very_long_directory/calc_a/job.out"),
         ("a/deep/very_long_directory/calc_b",
          "a/deep/very_long_directory/calc_b/job.out"),
         ("short", "short/job.out")]
    files = {label: "job.out" for label, _ in E}

    got = jobtree.build_flat_rows(E, "", files, width=20)
    check("a flat label too long for the column starts with an ellipsis and "
          "ends with its tail",
          got[0].text == "…ng_directory/calc_a", f"{got[0].text!r}")
    check("two jobs under one long prefix differ in the tail their rows show",
          got[1].text == "…ng_directory/calc_b"
          and got[0].text != got[1].text, f"{got[0].text!r} {got[1].text!r}")
    check("a flat label that fits is shown whole, with no ellipsis",
          got[2].text == "short", f"{got[2].text!r}")


def test_the_jobs_list_owns_the_list():
    print("\nthe JobsList owns the Job list, Search, Sort, folds and selection, "
          "and derives the rows from a job-column width (search, sort, D7, "
          "D8, D10)")
    from types import SimpleNamespace

    from orcamon.tui.jobslist import JobsList
    from orcamon.tui import jobtree

    root = Path("/tmp/opencode/jobslist-owns")

    def job(label, status=Status.FINISHED):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = []
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    jobs = [job("a/bad", status=Status.FAILED), job("a/ok"),
            job("b/c/deep"), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    listing.entries()
    # The status sort reads the fact each row shows, recorded when a scan is
    # applied (#201); the first apply is also the first hand-out.
    listing.apply_scan([(one.label, report(one)) for one in jobs])

    check("entries() names each job's tree path",
          listing.entries() == [("a/bad", "a/bad/job.inp"),
                                ("a/ok", "a/ok/job.inp"),
                                ("b/c/deep", "b/c/deep/job.inp"),
                                ("top", "top/job.inp")],
          f"{listing.entries()}")

    rows = listing.rows(40)
    check("with no query or sort, rows(width) is the tree, folders closed",
          [row.key for row in rows] == ["dir:a", "dir:b/c/deep", "dir:top"]
          and listing.shown_keys == {"dir:a", "dir:b/c/deep", "dir:top"},
          f"{[row.key for row in rows]} {listing.shown_keys}")

    listing.set_query("deep")  # not built yet: reading must not build for us
    check("visible_rows is the last built view, so reading it rebuilds nothing",
          [row.key for row in listing.visible_rows]
          == ["dir:a", "dir:b/c/deep", "dir:top"],
          f"{[row.key for row in listing.visible_rows]}")

    rows = listing.rows(40)
    check("a query shows the flat list of matches and fills shown_keys",
          [row.key for row in rows] == ["b/c/deep"]
          and listing.shown_keys == {"b/c/deep"}, f"{[row.key for row in rows]}")
    listing.set_query("")

    check("cycle_sort activates, then reverses, then clears, saying if a sort "
          "is active",
          listing.cycle_sort("status") is True
          and listing.sort_column == "status" and not listing.sort_reverse
          and listing.cycle_sort("status") is True and listing.sort_reverse
          and listing.cycle_sort("status") is False
          and listing.sort_column is None and not listing.sort_reverse,
          f"{listing.sort_column!r} {listing.sort_reverse}")

    listing.cycle_sort("status")
    rows = listing.rows(40)
    check("a status sort runs the failed job first, ties by label",
          [row.key for row in rows] == ["a/bad", "a/ok", "b/c/deep", "top"],
          f"{[row.key for row in rows]}")
    listing.cycle_sort("status")
    rows = listing.rows(40)
    check("a second cycle_sort reverses the order",
          [row.key for row in rows] == ["top", "b/c/deep", "a/ok", "a/bad"],
          f"{[row.key for row in rows]}")
    listing.clear_sort()

    check("open_folder, close_folder and toggle_folder report each change",
          listing.open_folder("a") is True and "a" in listing.open_folders
          and listing.close_folder("a") is True and "a" not in listing.open_folders
          and listing.toggle_folder("a") is True and "a" in listing.open_folders,
          f"{listing.open_folders}")
    check("open_all_folders opens every folder; close_all_folders closes them",
          listing.open_all_folders() is True
          and listing.open_folders == set(jobtree.folders(listing.entries()))
          and listing.close_all_folders() is True and listing.open_folders == set(),
          f"{listing.open_folders}")

    check("select opens the folders above a job and sets the selection",
          listing.select("b/c/deep") is True
          and listing.selected == "b/c/deep"
          and "b/c/deep" in listing.open_folders,
          f"{listing.selected!r} {listing.open_folders}")

    listing.open_all_folders()
    listing.rows(40)
    listing.select("a/ok")
    check("the successor is the next shown job when one remains",
          listing.successor({"a/ok"}) == "b/c/deep", "")
    listing.select("top")
    check("selecting the last job and removing it falls back to the previous",
          listing.successor({"top"}) == "b/c/deep", "")

    check("jobs_under counts the Jobs with a status under a folder path",
          [one.label for one in listing.jobs_under("a")] == ["a/bad", "a/ok"],
          f"{[one.label for one in listing.jobs_under('a')]}")
    listing.jobs[0].status_known = False
    check("jobs_under can include a Job with no status when asked",
          [one.label for one in listing.jobs_under("a")] == ["a/ok"]
          and [one.label for one in listing.jobs_under("a", parsed_only=False)]
          == ["a/bad", "a/ok"], "")

    listing.entries()
    check("a record carries each job's shown file and tree path, and the list "
          "its status fact",
          listing.status_fact("a/bad") == ("fail", "failed", False)
          and listing.shown_files().get("a/bad") == "job.inp"
          and listing.tree_paths().get("a/bad") == "a/bad/job.inp",
          f"{listing.status_fact('a/bad')} {listing.tree_paths()}")
    check("removing a job deletes its one record, and add() takes a new one",
          listing.remove("a/bad") is True
          and "a/bad" not in listing.records
          and [one.label for one in listing.jobs] == ["a/ok", "b/c/deep", "top"]
          and listing.remove("a/bad") is False
          and listing.status_fact("a/bad") is None,
          f"{list(listing.records)}")
    listing.add(job("z/new"))
    check("an added job is recorded on the next build",
          "z/new" in [label for label, _ in listing.entries()]
          and "z/new" in listing.records, f"{list(listing.records)}")

    listing.set_offsets({"a/ok": 42, "gone": 7})
    check("set_offsets records the cache offset of a Job it holds, ignoring others",
          listing.offsets().get("a/ok") == 42 and "gone" not in listing.offsets(),
          f"{listing.offsets()}")
    listing.apply_discovery([job("w/extra")], {"a/ok"})
    check("apply_discovery drops a removed Job's record and takes in a new one",
          "a/ok" not in listing.records
          and "w/extra" in [one.label for one in listing.jobs],
          f"{list(listing.records)} {[one.label for one in listing.jobs]}")
    listing.close_all_folders()
    listing.apply_discovery([job("v/fresh")], set())
    check("apply_discovery opens a newly discovered Job's own folder at once (D10)",
          listing.open_folders == {"v/fresh"}, f"{listing.open_folders}")
    # Two Jobs in one directory at the root share the root itself, so their
    # tree paths name a file with no folder row above it.
    listing.apply_discovery(
        [Job(root / "shared", "job", root, label="s1"),
         Job(root / "shared", "job", root, label="s2")], set())
    check("a newly discovered top-level Job has no own folder to open (D10)",
          listing.open_folders == {"v/fresh"}, f"{listing.open_folders}")
    check("apply_scan ignores a result for a Label not in the list",
          listing.apply_scan([("ghost", object())]) == [], "")


def test_the_jobs_list_owns_the_status_facts():
    print("\nthe JobsList hands out the unthemed status fact each visible job "
          "row shows and the rows whose fact changed since its last hand-out "
          "(#201)")
    from types import SimpleNamespace

    from orcamon.core.status import Flag
    from orcamon.tui.jobslist import JobsList

    root = Path("/tmp/opencode/jobslist-facts")

    def job(label, status=Status.FINISHED, flags=()):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = list(flags)
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    def scan(listing, ones):
        listing.entries()
        listing.apply_scan([(one.label, report(one)) for one in ones])

    jobs = [job("a/bad", status=Status.FAILED), job("a/ok"),
            job("a/flag", flags=[Flag("conv", "not converged")]), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    scan(listing, jobs)
    listing.take_changed()  # the first facts are the first hand-out

    listing.open_all_folders()
    listing.rows(40)
    check("each visible job row hands out its short status text, the status "
          "value the application styles and a flag that is always False (#209)",
          listing.facts() == {"a/bad": ("fail", "failed", False),
                              "a/ok": ("fin", "finished", False),
                              "a/flag": ("fin", "finished", False),
                              "top": ("fin", "finished", False)},
          f"{listing.facts()}")
    check("status_fact names one job's fact, or None when it has none",
          listing.status_fact("a/flag") == ("fin", "finished", False)
          and listing.status_fact("gone") is None,
          f"{listing.status_fact('a/flag')!r} {listing.status_fact('gone')!r}")
    check("the first build marks every row with a fact, and every folder whose "
          "opening emptied its count (D10)",
          listing.take_changed() == {"a/bad", "a/ok", "a/flag", "top", "dir:a",
                                     "dir:a/bad"},
          "the first hand-out is empty; showing marks every row with a fact")

    scan(listing, jobs)
    unchanged = listing.take_changed()
    check("a scan that changed no fact marks no row",
          unchanged == set(), f"{unchanged}")
    listing.rows(40)
    reread = listing.take_changed()
    check("reading the same rows again marks nothing",
          reread == set(), f"{reread}")

    jobs[1].status = Status.FAILED
    listing.apply_scan([("a/ok", report(jobs[1]))])
    moved = listing.take_changed()
    check("a scan that moves one job's status marks that row and the folder "
          "that counts it",
          moved == {"a/ok", "dir:a"}, f"{moved}")
    check("the moved row shows its new short status",
          listing.facts()["a/ok"] == ("fail", "failed", False),
          f"{listing.facts().get('a/ok')!r}")

    jobs[2].flags = []
    listing.apply_scan([("a/flag", report(jobs[2]))])
    unflagged = listing.take_changed()
    check("a job that loses its Attention flag marks no row: the fact is its "
          "status alone (#209)",
          unflagged == set()
          and listing.facts()["a/flag"] == ("fin", "finished", False),
          f"{unflagged} {listing.facts().get('a/flag')!r}")

    listing.close_all_folders()
    listing.rows(40)
    hidden = listing.take_changed()
    check("a fold that hides every job row marks only the folders whose "
          "opening had emptied them (D10)",
          hidden == {"dir:a/bad", "dir:a/ok"}, f"{hidden}")
    listing.open_folder("a")
    listing.open_folder("a/bad")
    listing.rows(40)
    revealed = listing.take_changed()
    check("a fold that reveals rows marks the revealed job row and the folder "
          "rows it brings on screen",
          revealed == {"a/bad", "dir:a/bad", "dir:a/ok"}, f"{revealed}")

    listing.close_all_folders()
    listing.rows(40)
    listing.take_changed()
    jobs[3].status = Status.FAILED
    listing.apply_scan([("top", report(jobs[3]))])
    listing.take_changed()  # the app skips a hidden row; its fact stays
    listing.open_folder("top")
    listing.rows(40)
    check("a hidden job keeps its last fact, so opening it shows current data "
          "without a rescan",
          listing.facts()["top"] == ("fail", "failed", False),
          f"{listing.facts().get('top')!r}")

    late = job("a/late")
    late.status_known = False
    listing.add(late)
    listing.entries()
    listing.apply_scan([("a/late", report(late))])
    listing.open_all_folders()
    listing.rows(40)
    check("a Job with no status has no fact, so its row keeps reading READING",
          listing.status_fact("a/late") is None
          and "a/late" not in listing.facts(),
          f"{listing.status_fact('a/late')!r} {sorted(listing.facts())}")

    listing.remove("a/bad")
    after_remove = listing.take_changed()
    check("removing a job drops its fact with its one record",
          listing.status_fact("a/bad") is None
          and "a/bad" not in after_remove,
          f"{listing.status_fact('a/bad')!r} {after_remove}")

    listing.mark_all_changed()
    again = listing.take_changed()
    check("a theme change makes every held job fact and folder count count as "
          "handed out again",
          again == {"a/ok", "a/flag", "top", "dir:a"}, f"{again}")


def test_the_jobs_list_owns_the_folder_facts():
    print("\nthe JobsList hands out every visible folder row's rollup and marks "
          "the folders whose kind or count changed since its last hand-out "
          "(#202, D5, D9, D10)")
    from types import SimpleNamespace

    from orcamon.tui.jobslist import JobsList

    root = Path("/tmp/opencode/jobslist-folder-facts")

    def job(label, status=Status.FINISHED, flags=()):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = list(flags)
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    def scan(listing, ones):
        listing.entries()
        listing.apply_scan([(one.label, report(one)) for one in ones])

    jobs = [job("a/one", status=Status.FAILED), job("a/two"),
            job("a/three"), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    scan(listing, jobs)
    recorded = listing.take_changed()
    check("the first recording marks every job row and each folder with a count; "
          "a folder showing nothing marks nothing",
          recorded == {"a/one", "a/two", "a/three", "top", "dir:a", "dir:a/one"},
          f"{recorded}")

    listing.rows(40)
    first = listing.take_changed()
    check("a folder row hands out the rollup's kind and count, not its cell "
          "text, and only the rows on screen are handed out",
          first == {"dir:a"}
          and listing.folder_facts() == {"dir:a": ("failed", 1),
                                         "dir:top": None},
          f"{first} {listing.folder_facts()}")
    check("a folder a fold hides keeps its recorded rollup",
          listing.folder_fact("a/one") == ("failed", 1)
          and listing.folder_fact("a/two") is None,
          f"{listing.folder_fact('a/one')!r} {listing.folder_fact('a/two')!r}")

    scan(listing, jobs)
    unchanged = listing.take_changed()
    check("a scan that changed no status or count marks no row",
          unchanged == set(), f"{unchanged}")

    listing.open_folder("a")
    listing.rows(40)
    opened = listing.take_changed()
    check("a fold that reveals a folder row with a count marks it, one showing "
          "nothing marks nothing",
          opened == {"dir:a/one"}
          and listing.folder_facts() == {"dir:a": ("failed", 1),
                                         "dir:a/one": ("failed", 1),
                                         "dir:a/two": None, "dir:a/three": None,
                                         "dir:top": None},
          f"{opened} {listing.folder_facts()}")

    listing.open_folder("a/one")
    listing.rows(40)
    emptied = listing.take_changed()
    check("a folder open directly over a file row rolls up to nothing, while a "
          "folder open over folders keeps counting (D10)",
          emptied == {"a/one", "dir:a/one"}
          and listing.folder_fact("a/one") is None
          and listing.folder_fact("a") == ("failed", 1),
          f"{emptied} {listing.folder_fact('a/one')!r} "
          f"{listing.folder_fact('a')!r}")

    jobs[1].status = Status.FAILED
    listing.apply_scan([("a/two", report(jobs[1]))])
    counted = listing.take_changed()
    check("a scan that changes what a folder counts marks that folder, and one "
          "that starts counting marks too",
          counted == {"a/two", "dir:a", "dir:a/two"}
          and listing.folder_fact("a") == ("failed", 2),
          f"{counted} {listing.folder_fact('a')!r}")

    listing.close_folder("a/one")
    listing.rows(40)
    restored = listing.take_changed()
    check("closing the folder over a file row brings its count back (D10)",
          restored == {"dir:a/one"}
          and listing.folder_fact("a/one") == ("failed", 1),
          f"{restored} {listing.folder_fact('a/one')!r}")

    listing.close_folder("a")
    listing.rows(40)
    hidden_rows = listing.take_changed()
    check("a fold that hides folder rows without changing a count marks nothing",
          hidden_rows == set(), f"{hidden_rows}")

    jobs[0].status = Status.RUNNING
    listing.apply_scan([("a/one", report(jobs[0]))])
    hidden = listing.take_changed()
    check("a scan records a hidden folder's new rollup and marks the folder a "
          "later fold will show",
          hidden == {"a/one", "dir:a", "dir:a/one"}
          and listing.folder_fact("a/one") == ("running", 1),
          f"{hidden} {listing.folder_fact('a/one')!r}")

    listing.open_folder("a")
    listing.rows(40)
    check("opening the folders shows the counts they recorded without a "
          "rescan",
          listing.take_changed() == {"dir:a/one", "dir:a/two"}
          and listing.folder_facts().get("dir:a/one") == ("running", 1),
          f"{listing.folder_facts()}")

    listing.apply_discovery([], {"a/two"})
    listing.rows(40)
    removed = listing.take_changed()
    check("a removal recomputes the folders above the Job it drops",
          removed == {"dir:a"} and listing.folder_fact("a") == ("running", 1),
          f"{removed} {listing.folder_fact('a')!r}")

    listing.mark_all_changed()
    again = listing.take_changed()
    check("a theme change makes every job fact and every folder count count as "
          "handed out again",
          again == {"a/one", "a/three", "top", "dir:a", "dir:a/one"},
          f"{again}")


def test_the_jobs_list_names_the_job_to_open_on():
    print("\nthe JobsList names the Job the TUI opens on: the latest-started "
          "running Job, else the newest file (#212, #215)")
    from orcamon.tui.jobslist import JobsList

    listing = JobsList()

    def opening(facts):
        return listing.opening([(label, status, start, newest)
                                for label, status, start, newest in facts])

    check("nothing runs: the newest-file Job wins",
          opening([("a", None, None, 10.0), ("b", None, None, 30.0),
                   ("c", None, None, 20.0)]) == "b", "")

    check("several run: the latest start wins, and a quiet and a queued Job "
          "with a later start and a newer file are ignored",
          opening([("a", "running", 100.0, 10.0),
                   ("quiet", "quiet", 900.0, 900.0),
                   ("b", "running", 300.0, 20.0),
                   ("queued", "queued", 800.0, 800.0)]) == "b", "")

    check("a running Job with a known start beats a running Job with an "
          "unknown start whose file is newer",
          opening([("unknown", "running", None, 900.0),
                   ("known", "running", 100.0, 10.0)]) == "known", "")

    check("when every running Job's start is unknown, the newest file wins",
          opening([("a", "running", None, 20.0),
                   ("b", "running", None, 40.0)]) == "b", "")

    check("two running Jobs at the same second: the newer file wins",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.0, 20.0)]) == "b", "")
    check("starts 0.4 s apart within one second tie on their whole second, "
          "and the newer file wins",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.4, 20.0)]) == "b", "")
    check("a same-second tie with the same file time goes to the earlier Job",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.9, 10.0)]) == "a", "")

    check("nothing runs: a Job with a newest-file time beats one with None",
          opening([("a", None, None, None),
                   ("b", None, None, 10.0)]) == "b", "")
    check("nothing runs and no Job has a file time: the first Job in order",
          opening([("a", None, None, None),
                   ("b", None, None, None)]) == "a", "")
    check("an empty list names nothing", opening([]) is None, "")


def test_the_edit_session_shows_a_job_and_a_point():
    print("\nthe EditSession owns the shown job and path point, with no terminal "
          "(#75)")
    from orcamon.tui.editsession import EditSession

    first = _session_job(cycles=2)
    second = _session_job(stem="other", cycles=2)
    _, late = first.state.points
    other_early, _ = second.state.points

    session = EditSession()
    check("a fresh session shows nothing",
          session.job is None and session.point is None,
          f"{session.job!r} {session.point!r}")

    session.show(first, late)
    check("show records the job and point it is given",
          session.job is first and session.point is late,
          f"{session.job!r} {session.point!r}")

    outcome = session.show(second, None)
    check("another job reports a change of job and of what is shown",
          outcome.job_changed and outcome.shown_changed, f"{outcome}")
    check("and the session now shows that job",
          session.job is second and session.point is None, f"{session.job!r}")

    outcome = session.show(second, other_early)
    check("another point of the same job reports a change of what is shown, "
          "not of the job",
          not outcome.job_changed and outcome.shown_changed, f"{outcome}")

    outcome = session.show(second, other_early)
    check("the same job and point report no change",
          not outcome.job_changed and not outcome.shown_changed, f"{outcome}")


def test_the_edit_session_owns_the_edit_state():
    print("\nthe EditSession owns the picks, the group, the pending QM-region "
          "change and the pending edits, and drops them by its rules (#75)")
    from orcamon.core import edit as geometry_edit
    from orcamon.tui.editsession import EditSession, PendingEdit

    job = _session_job(cycles=2)
    other = _session_job(stem="other")
    early, late = job.state.points
    base = early.atoms

    picks = (3, 4)

    def value_edit(target=1.2):
        result = geometry_edit.set_value(base, picks, target)
        return PendingEdit(job=job, base=base, picked=picks, target=target,
                           result=result, action=geometry_edit.set_text(picks, result),
                           where="latest")

    def move_edit(distance=1.0):
        result = geometry_edit.move_group(base, {7, 8, 9}, {0, 1}, distance=distance)
        return PendingEdit(job=job, base=base, picked=picks, target=distance,
                           result=result, where="latest", group=frozenset({7, 8, 9}),
                           action=geometry_edit.move_text({7, 8, 9}, {0, 1}, result))

    session = EditSession()
    session.show(job, early)
    check("a fresh session has no picks, group, pending change or edits",
          session.picks == () and session.group == frozenset()
          and session.qm_change is None and not session.edits,
          f"{session.picks} {session.group} {session.qm_change} {session.edits}")

    session.set_picks(picks)
    session.set_group(frozenset({3, 4}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.set_preview(value_edit())
    check("the picks, group, pending change and edits are public state",
          session.picks == picks and session.group == frozenset({3, 4})
          and session.qm_change == (frozenset({0}), frozenset({0, 1}))
          and session.edits,
          f"{session.picks} {session.group} {session.qm_change} {session.edits}")

    check("the drawn QM region is the pending change's `after` for the shown job",
          session.qm_region(job) == {0, 1}, f"{session.qm_region(job)}")
    check("and the job's own split for another job",
          session.qm_region(other) is None, f"{session.qm_region(other)}")

    session.show(other, None)
    check("a new job clears the picks, the group and the pending change",
          session.picks == () and session.group == frozenset()
          and session.qm_change is None,
          f"{session.picks} {session.group} {session.qm_change}")

    session.show(job, late)
    session.set_picks(picks)
    session.set_group(frozenset({3, 4}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.show(job, early)
    check("another point of the same job keeps the picks, the group and the "
          "pending change",
          session.picks == picks and session.group == frozenset({3, 4})
          and session.qm_change is not None,
          f"{session.picks} {session.group} {session.qm_change}")

    session.set_preview(value_edit())
    dropped = session.drop_stale_preview(job, late)
    check("the pending edits are dropped, and the count reported, when the "
          "shown geometry is no longer the one they were made on",
          dropped.edits_dropped == 1 and not session.edits, f"{dropped}")

    session.set_preview(value_edit())
    dropped = session.drop_stale_preview(other, None)
    check("another job drops them the same way",
          dropped.edits_dropped == 1 and not session.edits, f"{dropped}")

    session.edits[:] = [value_edit(), value_edit(1.4)]
    dropped = session.drop_stale_preview(job, late)
    check("several edits are dropped together and report their count",
          dropped.edits_dropped == 2 and not session.edits, f"{dropped}")

    session.set_preview(value_edit())
    kept = session.drop_stale_preview(job, early)
    check("pending edits made on the geometry shown are kept and not reported",
          not kept.edits_dropped and session.edits, f"{kept}")

    session.set_picks((0, 1))
    check("setting other picks keeps a value edit",
          session.edits, f"{session.edits}")

    session.set_picks(picks)
    session.set_preview(value_edit())
    session.set_picks(picks)
    check("setting the same picks keeps a value edit",
          session.edits, f"{session.edits}")

    session.set_preview(move_edit())
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps a group-move edit",
          session.edits, f"{session.edits}")

    session.set_preview(value_edit())
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps a value edit",
          session.edits, f"{session.edits}")

    edit = value_edit()
    session.set_preview(edit)
    check("atoms is the list's newest edit while it is anchored",
          session.atoms is edit.result.atoms, f"{session.atoms}")
    session.set_preview(None)
    check("atoms is the job's own once the list is dropped",
          session.atoms is early.atoms, f"{session.atoms}")


def test_the_edit_session_walks_the_group():
    print("\nthe EditSession's group walks -- grow, take the molecule, shrink and "
          "move the picks -- and their refusals (#75)")
    from orcamon.core.geometry import bonds as geometry_bonds
    from orcamon.tui.editsession import EditSession

    wires = geometry_bonds(SELECT_ATOMS)
    session = EditSession()
    session.show(_session_job(), None)

    session.set_picks((7,))
    session.grow(wires)
    check("] grows from the picks when the group is empty",
          session.group == frozenset({7, 8, 9}), f"{session.group}")

    session.shrink(wires)
    check("then [ restores the group exactly",
          session.group == frozenset(), f"{session.group}")

    session.molecule(wires)
    check("M takes the molecule the picks sit in",
          session.group == frozenset({7, 8, 9}), f"{session.group}")
    session.shrink(wires)
    check("then [ restores M exactly",
          session.group == frozenset(), f"{session.group}")

    session.set_group(frozenset({0, 1, 2}))
    session.shrink(wires)
    check("with nothing to undo, [ takes the group's outer layer off",
          session.group == frozenset({1, 2}), f"{session.group}")

    session.set_picks((7,))
    session.grow(wires)
    session.set_group(frozenset({0, 1, 2}))
    session.shrink(wires)
    check("a group set from outside clears the undo, so the next [ peels",
          session.group == frozenset({1, 2}), f"{session.group}")

    session.set_group(frozenset())
    session.set_picks((7,))
    session.move_picks()
    check("g moves the picks into the group and clears them",
          session.group == frozenset({7}) and session.picks == (),
          f"{session.group} {session.picks}")

    session.set_group(frozenset({7, 8, 9}))
    session.set_picks((7,))
    session.move_picks()
    check("g moves the picks out when every one is already in the group",
          session.group == frozenset({8, 9}) and session.picks == (),
          f"{session.group} {session.picks}")

    session.set_picks(())
    session.set_group(frozenset())
    grew = session.grow(wires)
    check("] with nothing picked and no group refuses, unchanged",
          grew.refusal == "pick an atom first (click it), or ctrl+click to start a group"
          and session.group == frozenset() and not grew.changed,
          f"{grew.refusal!r} {session.group}")
    check("M refuses the same way, unchanged",
          session.molecule(wires).refusal
          == "pick an atom first (click it), or ctrl+click to start a group"
          and session.group == frozenset(), f"{session.group}")
    moved = session.move_picks()
    check("g with nothing picked refuses, unchanged",
          moved.refusal == "pick atoms first (s, or click them)"
          and session.picks == () and session.group == frozenset(),
          f"{moved.refusal!r} {session.picks} {session.group}")


def test_the_edit_session_cycles_the_qm_region():
    print("\nthe EditSession's G cycle toggles the QM region from the input's own "
          "QMAtoms, and refuses with today's wording (#75)")
    import tempfile

    from orcamon.tui.editsession import EditSession

    input_line = "! B97-3c\n%pal nprocs 1 end\nQMAtoms {0:3}\n* xyz 0 1\n*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = _session_job(stem="qmx", root=root, inp=input_line)

        session = EditSession()
        session.show(job, None)
        session.set_group(frozenset({7, 8, 9}))
        session.cycle_qm()
        check("G puts the group into the QM region, from the input's own QMAtoms",
              session.qm_change == (frozenset({0, 1, 2, 3}),
                                    frozenset({0, 1, 2, 3, 7, 8, 9})),
              f"{session.qm_change}")
        session.cycle_qm()
        check("a second G on the same atoms returns to no pending change",
              session.qm_change is None, f"{session.qm_change}")

        session.set_group(frozenset())
        session.set_picks(())
        refusal = session.cycle_qm()
        check("G with nothing picked and no group refuses, unchanged",
              refusal.refusal == "pick atoms (click them) or build a group first"
              and session.qm_change is None, f"{refusal.refusal!r}")

        empty = _session_job(stem="empty", root=root, inp="QMAtoms {7:9}\n")
        session.show(empty, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G refuses a QM region that would be empty, unchanged",
              refusal.refusal == "the QM region would be empty"
              and session.qm_change is None, f"{refusal.refusal!r}")

        plain = _session_job(stem="plain", root=root, inp="! B97-3c\n* xyz 0 1\n*\n")
        session.show(plain, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G on an input without a QMAtoms list refuses, unchanged",
              refusal.refusal == "this input has no QMAtoms list: G changes the QM "
                                 "region of a multilayer job" and session.qm_change is None,
              f"{refusal.refusal!r}")

        xtb = _session_job(stem="xtb", root=root, inp=input_line, program="xtb")
        session.show(xtb, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G on a job that is not ORCA refuses, naming the program",
              refusal.refusal == "G changes an ORCA job's QM region; this is a xtb job"
              and session.qm_change is None, f"{refusal.refusal!r}")

        big = _session_job(stem="big", root=root, inp=input_line, qm=range(12))
        session.show(big, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G refuses when the pane shows fewer atoms than the system has",
              refusal.refusal == "the pane shows 10 of the system's 12 atoms: "
                                 "pick a geometry of the whole system"
              and session.qm_change is None, f"{refusal.refusal!r}")


def test_the_edit_session_previews_and_steps_an_edit():
    print("\nthe EditSession previews a value edit and a group move, steps a "
          "live preview, and refuses with today's wording (#75)")
    from orcamon.core.geometry import measure
    from orcamon.tui.editsession import GROUP_MOVE_STEP, NUDGE_STEP, EditSession

    bad_picks = ("pick 2, 3 or 4 atoms first (s, or click them): a distance, "
                 "an angle or a dihedral")

    session = EditSession()
    session.show(_session_job(), None)
    session.set_picks((0,))
    check("fewer than 2 picks are refused with today's text",
          session.value_prompt().refusal == bad_picks
          and session.step(1.0).refusal == bad_picks, "")

    session.set_picks((0, 1, 2, 3, 4))
    check("more than 4 picks are refused with today's text",
          session.value_prompt().refusal == bad_picks
          and session.step(1.0).refusal == bad_picks, "")

    session.set_picks((3, 4))
    check("the e prompt names the kind, the job's value and the pre-fill",
          (session.value_prompt().info.kind,
           session.value_prompt().info.now,
           session.value_prompt().info.start) == ("distance", 1.82, 1.82),
          f"{session.value_prompt().info}")

    outcome = session.preview_value(1.2)
    check("a value edit that makes a new bond warns with today's text and "
          "still appends the edit",
          outcome.changed and session.edits
          and outcome.warning == ("the edit makes 1 new bond(s): 0-4 1.921 Å; "
                                  "w still writes it"),
          f"{outcome.warning!r}")
    check("atoms becomes the newest edit's own edited atoms",
          session.atoms is session.edits[-1].result.atoms, f"{session.atoms}")

    session.preview_value(1.4)
    check("a second e on the live edit replaces it, computed from the job's "
          "atoms rather than on top of itself",
          session.edits[-1].result.before == 1.82
          and session.edits[-1].result.after == 1.4,
          f"{session.edits[-1].result.before} {session.edits[-1].result.after}")

    kept = session.edits[-1]
    refused = session.preview_value(0.0)
    check("a refused value edit returns its message and leaves the list as it was",
          refused.refusal == "a distance must be positive" and session.edits[-1] is kept,
          f"{refused.refusal!r}")

    moved = EditSession()
    moved.show(_session_job(atoms=MOVE_ATOMS), None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    outcome = moved.preview_move(1.0)
    check("a group-move edit names its group",
          outcome.changed and moved.edits[-1].group == frozenset({2, 3, 4})
          and moved.edits[-1].target == 1.0, f"{moved.edits}")
    check("the t prompt is pre-filled with the live move's distance",
          moved.move_prompt().info.start == 1.0, f"{moved.move_prompt().info}")

    refused = moved.preview_move(0.0)
    check("a refused move returns its message and leaves the list as it was",
          refused.refusal == "a move of 0 Å changes nothing"
          and moved.edits[-1].group == frozenset({2, 3, 4}),
          f"{refused.refusal!r} {moved.edits}")

    session.set_preview(None)
    session.step(1.0)
    check("a step with no edit starts from the job's value",
          session.edits[-1].target == 1.82 + NUDGE_STEP[2],
          f"{session.edits[-1].target}")
    session.step(1.0)
    check("a step with an edit starts from its target",
          session.edits[-1].target == 1.82 + 2 * NUDGE_STEP[2],
          f"{session.edits[-1].target}")

    session.set_picks((0, 3, 4))
    session.step(1.0)
    check("an angle steps by its own size",
          session.edits[-1].target == measure(session.edits[-1].base, (0, 3, 4))[1]
          + NUDGE_STEP[3], f"{session.edits[-1].target}")

    session.set_picks((2, 0, 3, 4))
    session.step(1.0)
    check("a dihedral steps by its own size and wraps past 180° to the "
          "negative side",
          session.edits[-1].target == -175.0, f"{session.edits[-1].target}")

    moved.set_group(frozenset({2, 3, 4}))
    moved.set_picks((0, 1))
    moved.preview_move(1.0)
    moved.step(1.0)
    check("a group move steps by its own size",
          moved.edits[-1].target == 1.0 + GROUP_MOVE_STEP, f"{moved.edits[-1].target}")
    moved.preview_move(-GROUP_MOVE_STEP)
    moved.step(1.0)
    check("a group-move step through zero lands on the other side",
          moved.edits[-1].target == GROUP_MOVE_STEP, f"{moved.edits[-1].target}")


def test_the_edit_session_backs_out_in_order():
    print("\nthe EditSession backs out one step at a time: the newest edit, the "
          "pending QM-region change, then -- past the widget's animation -- "
          "the picks, then the group (#75)")
    from orcamon.tui.editsession import EditSession

    job = _session_job(cycles=2)
    early, _ = job.state.points

    session = EditSession()
    session.show(job, early)
    session.set_picks((3, 4))
    session.set_group(frozenset({7, 8, 9}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.preview_value(2.0)

    first = session.back_out()
    check("with an edit, a pending change, picks and a group all set, back-out "
          "removes the edit first and keeps the rest",
          first.backed_out == "edit" and first.changed
          and not session.edits
          and session.qm_change == (frozenset({0}), frozenset({0, 1}))
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{first} {session.edits} {session.qm_change} {session.picks} "
          f"{session.group}")

    second = session.back_out()
    check("then the pending QM-region change, keeping the picks and the group",
          second.backed_out == "qm_change" and second.changed
          and session.qm_change is None
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{second} {session.qm_change} {session.picks} {session.group}")

    third = session.back_out()
    check("then it reports nothing of its own: the widget's animation comes "
          "before the picks",
          third.backed_out is None and not third.changed
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{third} {session.picks} {session.group}")

    fourth = session.back_out(past_animation=True)
    check("asked for the later steps it clears the picks first",
          fourth.backed_out == "picks" and fourth.changed
          and session.picks == () and session.group == frozenset({7, 8, 9}),
          f"{fourth} {session.picks} {session.group}")

    fifth = session.back_out(past_animation=True)
    sixth = session.back_out(past_animation=True)
    check("then the group, then reports nothing to do",
          fifth.backed_out == "group" and fifth.changed
          and session.group == frozenset()
          and sixth.backed_out is None and not sixth.changed,
          f"{fifth} {sixth} {session.group}")


def test_escape_removes_one_edit_at_a_time():
    print("\nescape removes the newest pending edit, leaving the rest drawn and "
          "the picks and the group untouched; with none left the order goes on "
          "to the QM change, the widget's animation, the picks and the group "
          "(#122)")
    from orcamon.tui.editsession import EditSession

    job = _session_job(atoms=SELECT_ATOMS)
    session = EditSession()
    session.show(job, None)
    session.set_group(frozenset({9}))
    for picks, target in (((0, 3), 1.6), ((3, 4), 1.7), ((4, 5), 1.5)):
        session.set_picks(picks)
        session.preview_value(target)
    first, second, third = session.edits
    check("three edits are pending before the first press, the newest live",
          len(session.edits) == 3 and session.live_edit is third,
          f"{[edit.picked for edit in session.edits]} {session.live_edit}")

    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the first press removes the newest edit and draws the one before it, "
          "keeping the picks and the group",
          outcome.backed_out == "edit" and len(session.edits) == 2
          and session.edits == [first, second]
          and session.atoms is second.result.atoms
          and session.picks == picks and session.group == group,
          f"{outcome} {[edit.picked for edit in session.edits]} "
          f"{session.picks} {session.group}")
    check("it reports two edits remaining with the one now newest not live",
          outcome.info.remaining == 2 and not outcome.info.newest_live,
          f"{outcome.info}")

    # The first edit's picks are the ones the second was made away from:
    # re-picking them leaves the first live, so the next press removes the
    # second and reports a live newest.
    session.set_picks(first.picked)
    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the second press removes the next newest, draws the last, and keeps "
          "the picks and the group",
          outcome.backed_out == "edit" and session.edits == [first]
          and session.atoms is first.result.atoms
          and session.picks == picks and session.group == group,
          f"{outcome} {[edit.picked for edit in session.edits]} "
          f"{session.picks} {session.group}")
    check("it reports one edit remaining and that it is live",
          outcome.info.remaining == 1 and outcome.info.newest_live,
          f"{outcome.info}")

    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the third press removes the last edit and the pane draws the job "
          "again, keeping the picks and the group",
          outcome.backed_out == "edit" and not session.edits
          and session.atoms is geometry_shown(job, None)[0]
          and session.picks == picks and session.group == group,
          f"{outcome} {session.edits} {session.picks} {session.group}")
    check("it reports that no edit remains",
          outcome.info.remaining == 0, f"{outcome.info}")

    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    outcome = session.back_out()
    check("with no edits left the next press drops the pending QM change, "
          "keeping the picks and the group",
          outcome.backed_out == "qm_change" and session.qm_change is None
          and session.picks == picks and session.group == group,
          f"{outcome} {session.qm_change} {session.picks} {session.group}")

    outcome = session.back_out()
    check("then the session reports nothing of its own: the widget's running "
          "animation comes before the picks",
          outcome.backed_out is None and not outcome.changed
          and session.picks == picks and session.group == group,
          f"{outcome} {session.picks} {session.group}")

    outcome = session.back_out(past_animation=True)
    check("then the picks clear, keeping the group",
          outcome.backed_out == "picks" and session.picks == ()
          and session.group == group,
          f"{outcome} {session.picks} {session.group}")

    outcome = session.back_out(past_animation=True)
    check("then the group clears",
          outcome.backed_out == "group" and session.group == frozenset(),
          f"{outcome} {session.group}")


def test_the_edit_session_says_what_w_would_write():
    print("\nthe EditSession says what w would write -- the job, the atoms, the "
          "note, the QM atoms and the selection -- or that there is nothing to "
          "write (#75)")
    import tempfile

    from orcamon.tui.editsession import EditSession

    with tempfile.TemporaryDirectory() as tmp:
        job = _session_job(stem="qmx", root=tmp, cycles=2,
                           inp="! B97-3c\nQMAtoms {0:3}\n* xyz 0 1\n*\n")
        early, _ = job.state.points

        session = EditSession()
        session.show(job, early)
        check("with no edit and no pending change there is nothing to write",
              session.write_target().info is None, f"{session.write_target()}")

        session.set_picks((3, 4))
        session.set_group(frozenset({7, 8, 9}))
        session.preview_value(2.0)
        edit = session.edits[-1]
        plan = session.write_target().info
        check("an edit alone names the job, the cycle and its action, and "
              "writes the edit's own atoms",
              plan.job is job and plan.atoms is edit.result.atoms
              and plan.note == ("qmx · cycle 1 · set distance 3-4 to 2.000 Å "
                                "(was 1.820 Å)")
              and plan.qm_atoms is None and plan.picked == (3, 4)
              and plan.group == frozenset({7, 8, 9})
              and plan.atoms is not early.atoms,
              f"{plan}")

        session.set_preview(None)
        session.set_qm_change((frozenset({0, 1, 2, 3}),
                               frozenset({0, 1, 2, 3, 7, 8, 9})))
        plan = session.write_target().info
        check("a pending QM-region change alone writes the geometry shown, the "
              "note naming it, the new QM atoms, and the picks and group the "
              "written job is shown with",
              plan.job is job and plan.atoms is early.atoms
              and plan.note == "qmx · cycle 1 · QMAtoms 4 -> 7"
              and plan.qm_atoms == frozenset({0, 1, 2, 3, 7, 8, 9})
              and plan.picked == (3, 4) and plan.group == frozenset({7, 8, 9}),
              f"{plan}")

        session.preview_value(2.0)
        plan = session.write_target().info
        check("with both, the note names the edit's action first and the "
              "QM-region change second",
              plan.note == ("qmx · cycle 1 · set distance 3-4 to 2.000 Å "
                            "(was 1.820 Å) · QMAtoms 4 -> 7")
              and plan.atoms is session.edits[-1].result.atoms
              and plan.qm_atoms == frozenset({0, 1, 2, 3, 7, 8, 9}),
              f"{plan.note!r}")

        session.written()
        check("once the write is reported the edits and the pending change "
              "are gone",
              not session.edits and session.qm_change is None,
              f"{session.edits} {session.qm_change}")

        moved = EditSession()
        moved.show(_session_job(atoms=MOVE_ATOMS), None)
        moved.set_picks((0, 1))
        moved.set_group(frozenset({2, 3, 4}))
        moved.preview_move(1.0)
        plan = moved.write_target().info
        check("a group-move edit writes its own moved atoms and names the "
              "group the new job is shown with",
              plan.atoms is moved.edits[-1].result.atoms
              and plan.note.endswith("move 3 atoms (2:4) +1.00 Å away from 0:1")
              and plan.group == frozenset({2, 3, 4})
              and plan.picked == (0, 1), f"{plan}")


def test_one_pending_edit_composites_like_the_single_edit():
    print("\na session's one-element list of pending edits draws and writes the "
          "atoms the single preview did (#120)")
    from orcamon.core import edit as geometry_edit
    from orcamon.tui.editsession import EditSession, PendingEdit

    job = _session_job(cycles=2)
    early, late = job.state.points
    session = EditSession()
    session.show(job, late)
    session.set_picks((3, 4))
    outcome = session.preview_value(1.2)

    expected = geometry_edit.set_value(late.atoms, (3, 4), 1.2)
    check("a value edit appends one PendingEdit to the session's list",
          outcome.changed and len(session.edits) == 1
          and isinstance(session.edits[0], PendingEdit)
          and session.edits[0].base is late.atoms
          and session.edits[0].job is job,
          f"{session.edits}")
    check("the one edit composites to the atoms set_value makes directly",
          session.atoms_for(job, late) == expected.atoms
          and session.atoms is session.edits[-1].result.atoms,
          f"{session.atoms} {expected.atoms}")
    check("and the list does not composite on another point",
          session.atoms_for(job, early) is early.atoms,
          f"{session.atoms_for(job, early)}")

    plan = session.write_target().info
    check("w writes that one edit's atoms and names its action",
          plan.atoms is session.edits[-1].result.atoms
          and plan.atoms == expected.atoms
          and plan.note == ("job · cycle 2 · set distance 3-4 to 1.200 Å "
                            "(was 1.820 Å)"),
          f"{plan}")

    moved = EditSession()
    move_job = _session_job(atoms=MOVE_ATOMS)
    moved.show(move_job, None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    moved.preview_move(1.0)
    base, _ = geometry_shown(move_job, None)
    expected = geometry_edit.move_group(base, {2, 3, 4}, {0, 1}, distance=1.0)
    check("a group move appended one PendingEdit that composites to move_group's atoms",
          len(moved.edits) == 1
          and moved.atoms_for(move_job, None) == expected.atoms
          and moved.atoms is moved.edits[-1].result.atoms,
          f"{moved.atoms} {expected.atoms}")
    plan = moved.write_target().info
    check("w writes the move's atoms and its group",
          plan.atoms is moved.edits[-1].result.atoms
          and plan.atoms == expected.atoms
          and plan.picked == (0, 1)
          and plan.group == frozenset({2, 3, 4}),
          f"{plan}")


def test_the_edit_session_composes_several_edits():
    print("\nthe EditSession composes its pending edits in order, draws the "
          "composite, and steps only the newest (#121)")
    from orcamon.core.geometry import measure
    from orcamon.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water, cycles=2)
    early, late = job.state.points
    session = EditSession()
    session.show(job, late)

    session.set_picks((0, 1))
    session.preview_value(1.1)
    session.set_picks((1, 0, 2))
    session.preview_value(120.0)
    session.set_picks((0, 1))
    session.preview_value(0.9)

    check("three edits compose in the order they were made, each computed from "
          "the geometry before it",
          len(session.edits) == 3
          and session.edits[0].base is late.atoms
          and session.edits[1].base is session.edits[0].result.atoms
          and session.edits[2].base is session.edits[1].result.atoms,
          f"{[edit.base for edit in session.edits]}")
    check("the pane draws the composite of all three",
          session.atoms is session.edits[-1].result.atoms
          and round(measure(session.atoms, (0, 1))[1], 6) == 0.9
          and round(measure(session.atoms, (1, 0, 2))[1], 6) == 120.0,
          f"{measure(session.atoms, (0, 1))[1]} "
          f"{measure(session.atoms, (1, 0, 2))[1]}")

    first, second = session.edits[0], session.edits[1]
    outcome = session.step(1.0)
    check("with the newest edit live, a step replaces only it, recomputed from "
          "the geometry before it",
          outcome.changed and len(session.edits) == 3
          and session.edits[0] is first and session.edits[1] is second
          and session.edits[-1] is not second
          and session.edits[-1].base is second.result.atoms
          and abs(session.edits[-1].target - 0.95) < 1e-9
          and abs(session.edits[-1].result.before - 1.1) < 1e-9,
          f"{session.edits[-1].target} {session.edits[-1].result.before}")

    session.set_picks((1, 0, 2))
    check("an older edit's picks are not live",
          session.live_edit is None and not session.has_live_edit,
          f"{session.live_edit} {session.picks}")
    session.set_picks((7, 8))
    check("nor are a pair that made no edit",
          session.live_edit is None, f"{session.live_edit}")


def test_setting_the_picks_or_group_discards_no_edits():
    print("\nre-picking and regrouping discard no pending edit, g keeps them, "
          "and e on an older edit's atoms appends (#121)")
    from orcamon.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water, stem="qmx", cycles=2)
    session = EditSession()
    session.show(job, None)
    session.set_picks((0, 1))
    session.preview_value(1.1)
    session.set_picks((1, 0, 2))
    session.preview_value(120.0)
    edits = tuple(session.edits)

    session.set_picks((1, 2))
    check("setting other picks keeps every edit",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_picks((0, 1))
    check("re-picking an older edit's atoms keeps every edit",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps them",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_picks((1, 2))
    session.move_picks()
    check("g moves the picks into the group, clears them, and keeps the edits",
          session.picks == () and session.group == frozenset({1, 2, 3})
          and tuple(session.edits) == edits,
          f"{session.picks} {session.group} {session.edits}")

    session.set_picks((0, 1))
    before = session.atoms
    session.preview_value(0.9)
    check("re-picking an older edit's atoms and pressing e appends a new edit "
          "on the composite",
          len(session.edits) == 3
          and session.edits[-1].base is before
          and session.edits[-1].picked == (0, 1)
          and abs(session.edits[-1].target - 0.9) < 1e-9,
          f"{session.edits[-1].base is before} {session.edits[-1].target}")


def test_only_the_newest_edit_is_live_with_its_own_picks_and_group():
    print("\nthe newest edit is live only while the picks -- and for a group "
          "move, the group -- equal the ones it was made with (#121)")
    from orcamon.tui.editsession import EditSession

    job = _session_job(cycles=2)
    session = EditSession()
    session.show(job, None)
    session.set_picks((3, 4))
    session.preview_value(1.2)
    newest = session.edits[-1]
    check("a value edit is live with the ordered picks it was made with",
          session.live_edit is newest and session.has_live_edit,
          f"{session.live_edit}")
    session.set_picks((4, 3))
    check("the same atoms in the other order are not the live edit",
          session.live_edit is None, f"{session.live_edit}")
    session.set_picks((3, 4))
    check("and picking them in the edit's order makes it live again",
          session.live_edit is newest, f"{session.live_edit}")

    moved = EditSession()
    moved.show(_session_job(atoms=MOVE_ATOMS), None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    moved.preview_move(1.0)
    move = moved.edits[-1]
    check("a group move is live while the picks and the group are its own",
          moved.live_edit is move, f"{moved.live_edit}")
    moved.set_group(frozenset({2, 3}))
    check("another group leaves it not live",
          moved.live_edit is None, f"{moved.live_edit}")
    moved.set_group(frozenset({2, 3, 4}))
    check("the group it was made with makes it live again",
          moved.live_edit is move, f"{moved.live_edit}")
    moved.set_picks((1, 0))
    check("and so do the picks in the other order",
          moved.live_edit is None, f"{moved.live_edit}")


def test_the_edit_prompts_measure_the_composite_and_the_geometry_before_the_live_edit():
    print("\na new edit's now is on the drawn composite, a live edit's now is on "
          "the geometry before it, and ten steps land half an angstrom on (#121)")
    from orcamon.core.geometry import measure
    from orcamon.tui.editsession import NUDGE_STEP, EditSession

    job = _session_job(atoms=MOVE_ATOMS)
    session = EditSession()
    session.show(job, None)
    session.set_picks((0, 1))
    session.set_group(frozenset({2, 3, 4}))
    session.preview_move(1.0)
    session.set_picks((1, 2))

    composite_now = measure(session.atoms, (1, 2))[1]
    job_now = measure(job.state.points[0].atoms, (1, 2))[1]
    prompt = session.value_prompt().info
    check("a new edit's prompt measures the composite the pane draws",
          prompt.now == composite_now and prompt.start == composite_now
          and abs(job_now - composite_now) > 1e-6,
          f"{prompt} {composite_now} {job_now}")

    session.preview_value(3.0)
    live_base = session.edits[-2].result.atoms
    prompt = session.value_prompt().info
    check("the live edit's prompt measures the geometry before it and "
          "pre-fills its target",
          prompt.now == measure(live_base, (1, 2))[1]
          and prompt.start == 3.0,
          f"{prompt} {measure(live_base, (1, 2))[1]}")

    stepped = EditSession()
    stepped.show(_session_job(cycles=2), None)
    stepped.set_picks((3, 4))
    stepped.preview_value(1.2)
    for _ in range(10):
        stepped.step(1.0)
    edit = stepped.edits[-1]
    check("ten + steps of 0.05 Å land 0.5 Å from where the edit started, and "
          "its action names that start",
          abs(edit.target - (1.2 + 10 * NUDGE_STEP[2])) < 1e-9
          and abs(edit.result.before - 1.82) < 1e-9
          and "(was 1.820 Å)" in edit.action,
          f"{edit.target} {edit.result.before} {edit.action!r}")


def test_write_target_names_every_edit_and_the_session_selection():
    print("\nw's plan takes the composite, names every edit oldest first, then "
          "the QM change, and holds the session's picks and group (#121)")
    import tempfile

    from orcamon.tui.editsession import EditSession

    with tempfile.TemporaryDirectory() as tmp:
        water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
                 ("H", -0.24, 0.93, 0.0)]
        job = _session_job(atoms=water, stem="qmx", root=tmp, cycles=2,
                           inp="! B97-3c\nQMAtoms {0:3}\n* xyz 0 1\n*\n")
        session = EditSession()
        session.show(job, None)
        session.set_picks((0, 1))
        session.preview_value(1.1)
        session.set_picks((1, 0, 2))
        session.preview_value(120.0)
        session.set_picks((0, 1))
        session.preview_value(0.9)
        session.set_picks((1, 2))
        session.set_group(frozenset({0, 1}))

        plan = session.write_target().info
        actions = [edit.action for edit in session.edits]
        check("w writes the composite and names the three edits in order",
              plan.atoms is session.edits[-1].result.atoms
              and plan.note == f"qmx · cycle 2 · {' · '.join(actions)}",
              f"{plan.note!r} {actions!r}")
        check("the written job is shown with the session's picks and group, not "
              "the newest edit's",
              plan.picked == (1, 2) and plan.group == frozenset({0, 1}),
              f"{plan.picked} {plan.group}")

        after = frozenset(range(8))
        session.set_qm_change((frozenset({0, 1, 2, 3}), after))
        plan = session.write_target().info
        check("a pending QM change follows every edit in the note",
              plan.note.endswith(f" · {' · '.join(actions)} · QMAtoms 4 -> 8")
              and plan.atoms is session.edits[-1].result.atoms
              and plan.qm_atoms == after,
              f"{plan.note!r}")


def test_twenty_edits_have_no_cap_and_write_in_order():
    print("\ntwenty pending edits are kept and w names all twenty in order (#121)")
    from orcamon.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water)
    session = EditSession()
    session.show(job, None)
    pairs = ((0, 1), (0, 2))
    for k in range(20):
        session.set_picks(pairs[k % 2])
        session.preview_value(1.0 + k * 0.005)

    plan = session.write_target().info
    check("twenty edits are all kept, each on the geometry before it",
          len(session.edits) == 20
          and all(session.edits[i].base is session.edits[i - 1].result.atoms
                  for i in range(1, 20)),
          f"{len(session.edits)}")
    check("w's plan names all twenty in order and writes the composite",
          plan.atoms is session.edits[-1].result.atoms
          and plan.note.split(" · ")[2:] == [edit.action for edit in session.edits],
          f"{plan.note!r}")


def test_a_status_reads_in_five_letters():
    print("\nthe job list's status is short enough for its column (D5)")
    from orcamon.tui import jobtree

    order = (Status.RUNNING, Status.QUIET, Status.QUEUED,
             Status.FINISHED, Status.FAILED, Status.STOPPED, Status.NOT_RUN)
    short = [jobtree.status_short(status.value) for status in order]
    check("every status maps to its D5 word and none overflows",
          short == ["run", "quiet", "queue", "fin", "fail", "stop", "—"]
          and all(len(text) <= 7 for text in short),
          f"{short}")
    check("the table has no stalled? row", "stalled?" not in jobtree.STATUS_SHORT,
          f"{sorted(jobtree.STATUS_SHORT)}")


def test_a_folder_row_counts_its_worst_kind():
    print("\na folder row shows only its worst kind below it and that kind's "
          "count, or nothing (D5, D9)")
    from orcamon.tui import jobtree

    folder = jobtree.Row("dir:a", "a/", 0, None, "a", False)
    rollup = lambda *pairs: jobtree.folder_rollup(folder, list(pairs))

    check("failed or stopped is the worst kind, counted together",
          rollup("failed", "stopped", "running") == ("failed", 2),
          f"{rollup('failed', 'stopped')}")

    check("running and quiet are one kind, counted together",
          rollup("running", "quiet", "queued") == ("running", 2),
          f"{rollup('running', 'quiet')}")

    check("queued comes after every running kind",
          rollup("queued", "queued", "not run") == ("queued", 2),
          f"{rollup('queued', 'queued')}")

    check("a finished or never-started job is no kind, whatever it carries "
          "in its flags (#209)",
          rollup("finished", "not run", "finished") is None,
          f"{rollup('finished', 'not run')}")

    check("nothing that needs a look is no kind at all",
          rollup("finished", "not run") is None and rollup() is None,
          f"{rollup('finished')} {rollup()}")

    open_over_a_file = jobtree.Row("dir:a/b", "b/", 0, None, "a/b", True, True)
    check("a row open directly over a file row carries nothing (D10)",
          jobtree.folder_rollup(open_over_a_file, ["failed"]) is None,
          f"{jobtree.folder_rollup(open_over_a_file, ['failed'])}")
    check("a closed folder holding a file still counts what is below it (D10)",
          jobtree.folder_rollup(
              jobtree.Row("dir:a", "a/", 0, None, "a", False, True),
              ["failed"]) == ("failed", 1), "")

    # Every folder row's rollup, as the list memoises them: a folder a fold
    # hides needs one too, so the reopened row shows the count it now has.
    entries = [("a/one", "a/one/job.inp"), ("a/two", "a/two/job.inp"),
               ("b/p/deep", "b/p/deep/job.inp"), ("b/q/late", "b/q/late/job.inp")]
    statuses = {"a/one": "failed", "a/two": "finished",
                "b/p/deep": "running", "b/q/late": "finished"}
    check("every folder row, open or hidden under a closed one, has its rollup "
          "keyed by its merged folder path",
          jobtree.folder_rollups(entries, set(), statuses)
          == {"a": ("failed", 1), "a/one": ("failed", 1), "a/two": None,
              "b": ("running", 1), "b/p/deep": ("running", 1),
              "b/q/late": None},
          f"{jobtree.folder_rollups(entries, set(), statuses)}")
    check("only a folder open directly over a file row empties; open over "
          "folders it keeps counting (D10)",
          jobtree.folder_rollups(entries, {"a"}, statuses)["a"] == ("failed", 1)
          and jobtree.folder_rollups(entries, {"a/one", "b"}, statuses)
          == {"a": ("failed", 1), "a/one": None, "a/two": None,
              "b": ("running", 1), "b/p/deep": ("running", 1),
              "b/q/late": None},
          f"{jobtree.folder_rollups(entries, {'a/one', 'b'}, statuses)}")
    check("a job with no fact -- not parsed yet -- counts as nothing",
          jobtree.folder_rollups(entries, set(), {"a/one": "failed"})
          == {"a": ("failed", 1), "a/one": ("failed", 1), "a/two": None,
              "b": None, "b/p/deep": None, "b/q/late": None},
          f"{jobtree.folder_rollups(entries, set(), {'a/one': 'failed'})}")
    check("each rollup is worded as its count and its kind's word, and an "
          "empty cell stays empty (D5, D9, D10)",
          [jobtree.folder_text(("failed", 2)), jobtree.folder_text(("running", 1)),
           jobtree.folder_text(("queued", 3)), jobtree.folder_text(None)]
          == ["2 fail", "1 run", "3 queue", ""],
          f"{[jobtree.folder_text(f) for f in (('failed', 2), ('running', 1), ('queued', 3), None)]}")


def test_every_marker_reaches_its_parser():
    print("\nevery marker line reaches its parser past the prefilter")
    check("validate.MARKER_CASES all read", validate.check_markers() == 0)


def test_the_phase_is_read_from_the_last_banner():
    print("\nthe job's phase is the last recognized banner in its output")

    def phase(*lines):
        state = JobState(path=Path("/nonexistent"), stem="job")
        _feed(state, "\n".join(lines))
        return state.phase

    check("SCF, Optimization, Hessian, IRC and the triples each read",
          phase("------------\nSCF SETTINGS") == "SCF"
          and phase("------------\n-------S-O-S-C-F-------") == "SCF"
          and phase("         *                GEOMETRY OPTIMIZATION CYCLE   1            *")
          == "Optimization"
          and phase("                           ORCA NUMERICAL FREQUENCIES") == "Hessian"
          and phase("         *                          FORWARD IRC                      *") == "IRC"
          and phase("Number of Triples that are to be computed   ...      1487")
          == "DLPNO triples",
          f"{phase('SCF SETTINGS')}")

    check("the LAST banner is the phase, however many precede it",
          phase("SCF SETTINGS",
                "         *                GEOMETRY OPTIMIZATION CYCLE   1            *",
                "                           ORCA NUMERICAL FREQUENCIES") == "Hessian",
          f"{phase('SCF SETTINGS', 'ORCA NUMERICAL FREQUENCIES')}")

    check("a job that prints no phase banner reads as None",
          phase("FINAL SINGLE POINT ENERGY      -1.0",
                "CARTESIAN COORDINATES (ANGSTROEM)") is None,
          f"{phase('FINAL SINGLE POINT ENERGY      -1.0')}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    state.feed_text("SCF SETTINGS\nNumber of Triples that are to be computed   ...      1487\n")
    check("the same phase is read past the feed_text prefilter",
          state.phase == "DLPNO triples", f"{state.phase!r}")


_IRC_OUT = """
Max. no of cycles        MaxIter    .... 3
Storing full IRC trajectory in      .... job_IRC_Full_trj.xyz
Storing forward trajectory in       .... job_IRC_F_trj.xyz
Storing backward trajectory in      .... job_IRC_B_trj.xyz
FINAL SINGLE POINT ENERGY      -100.000000000000

         *************************************************************
         *                          FORWARD IRC                      *
         *************************************************************

Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1) B(O 0,H 2)
Convergence thresholds                0.002000  0.000500
    0     -100.001594   -1.000000    0.010000  0.001000      0.97         0.96
    1     -100.003187   -2.000000    0.008000  0.000800      0.98         0.95
    2     -100.004781   -3.000000    0.006000  0.000600      0.99         0.94

         *************************************************************
         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *
         *************************************************************


         *************************************************************
         *                          BACKWARD IRC                     *
         *************************************************************

Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1) B(O 0,H 2)
Convergence thresholds                0.002000  0.000500
    0     -100.000797   -0.500000    0.010000  0.001000      0.95         0.97
    1     -100.002390   -1.500000    0.008000  0.000800      0.94         0.98

                             ****ORCA TERMINATED NORMALLY****
"""


def _irc_frame(z):
    """One frame of the synthetic tree, identified by the O atom's z."""
    lines = ["3", "Coordinates from ORCA-job job E -100.000000"]
    for el, x, y in (("O", 0.0, 0.0), ("H", 0.96, 0.0), ("H", -0.24, 0.93)):
        lines.append(f"{el} {x:.6f} {y:.6f} {z:.6f}")
    return "\n".join(lines) + "\n"


def _irc_tree(d: Path):
    """§ Facts' synthetic IRC tree: the finished output and four trajectories
    whose frame order is read off the O atom's z."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.inp").write_text("! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n")
    (d / "job.out").write_text(_IRC_OUT.strip("\n") + "\n")
    (d / "start.xyz").write_text(_irc_frame(2.0))
    (d / "job_IRC_Full_trj.xyz").write_text("".join(_irc_frame(z) for z in range(6)))
    (d / "job_IRC_F_trj.xyz").write_text("".join(_irc_frame(z) for z in (3, 4, 5)))
    (d / "job_IRC_B_trj.xyz").write_text("".join(_irc_frame(z) for z in (1, 0)))


def test_irc_rows_are_parsed():
    print("\nan IRC's rows, monitors and trajectory files are read")
    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, _IRC_OUT)

    check("the three trajectory files the log names",
          state.irc_files == {"full": "job_IRC_Full_trj.xyz",
                              "forward": "job_IRC_F_trj.xyz",
                              "backward": "job_IRC_B_trj.xyz"})
    check("the monitored internals the header names",
          state.irc_monitors == ["B(O 0,H 1)", "B(O 0,H 2)"])
    check("the per-direction rows, with ORCA's own dE and monitors",
          len(state.irc_rows["forward"]) == 3 and len(state.irc_rows["backward"]) == 2
          and state.irc_rows["forward"][2] == IrcRow(2, -100.004781, -3.0, [0.99, 0.94]))
    check("and the backward block keeps its own rows in printed order",
          state.irc_rows["backward"][0].monitors == [0.95, 0.97])
    check("only the direction whose MaxIter banner was printed is listed",
          state.irc_maxiter == ["forward"])

    fast = JobState(path=Path("/nonexistent"), stem="job")
    fast.feed_text(_IRC_OUT.strip("\n") + "\n")
    check("the whole-chunk path reads the same rows",
          fast.irc_rows == state.irc_rows and fast.irc_maxiter == state.irc_maxiter
          and fast.irc_files == state.irc_files)

    lines = _IRC_OUT.strip("\n").split("\n")
    cut = next(i for i, line in enumerate(lines)
               if line.startswith("    0     -100.000797")) + 1
    partial = JobState(path=Path("/nonexistent"), stem="job")
    _feed(partial, "\n".join(lines[:cut]))
    check("a direction still being written holds only what has been read",
          len(partial.irc_rows["backward"]) == 1 and partial._in_block())


def test_the_irc_path_is_built():
    print("\nan IRC's path is built from its rows and trajectories, once")
    import tempfile

    from orcamon.core.geometry import read_xyz_frames
    from orcamon.core.paths import PathPoint, reaction_path
    from orcamon.core.report import describe_point

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _irc_tree(d)
        job = Job(d, "job", d.parent, label="irc")
        job.refresh(gone)
        view = reaction_path(job)

        check("the path is an IRC, in signed point order",
              view is not None and view.kind == "irc"
              and [p.index for p in view.points] == [-2, -1, 0, 1, 2, 3])
        check("labelled as ORCA numbers the iterations",
              [p.label for p in view.points] == [
                  "IRC backward 1", "IRC backward 0", "IRC TS",
                  "IRC forward 0", "IRC forward 1", "IRC forward 2"])
        check("with ORCA's own dE, converted from kcal/mol",
              [round(p.de_kj_mol, 3) for p in view.points]
              == [-6.276, -2.092, 0.0, -4.184, -8.368, -12.552])
        check("and each point's geometry from the full trajectory, in path order",
              [p.atoms[0][3] for p in view.points] == [0, 1, 2, 3, 4, 5])
        check("the TS carries the job's energy and is the focus of a finished job",
              view.focus == 2 and view.points[2].energy == -100.0)
        check("the last point's monitors are the row's, named by the header",
              view.points[-1].monitors == {"B(O 0,H 1)": 0.99, "B(O 0,H 2)": 0.94})
        check("a second build with nothing changed is the same object",
              reaction_path(job) is view)

        (d / "job_IRC_Full_trj.xyz").unlink()
        per_direction = reaction_path(job)
        check("without the full trajectory, the per-direction files and the input's TS",
              per_direction is not view and per_direction is not None
              and [p.atoms[0][3] for p in per_direction.points] == [0, 1, 2, 3, 4, 5])

        partial = d / "partial.xyz"
        partial.write_text(_irc_frame(0.0) + _irc_frame(1.0) + "3\ncomment\nO 0 0\n")
        check("a half-written frame is dropped, not read as atoms",
              len(read_xyz_frames(partial)) == 2)

        p = view.points[2]
        check("the panes take a path point's own geometry and label",
              geometry_shown(job, p) == (p.atoms, p) and describe_point(p) == "IRC TS"
              and geometry_shown(job, PathPoint("irc", 9, "IRC forward 8", None, 0.0, []))
              == ([], None))

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        lines = _IRC_OUT.strip("\n").split("\n")
        end = next(i for i, line in enumerate(lines)
                   if line.startswith("    2     -100.004781")) + 1
        (d / "job.inp").write_text("! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n")
        (d / "job.out").write_text("\n".join(lines[:end]) + "\n")
        job = Job(d, "job", d.parent, label="irc")
        job.refresh(gone)
        running = reaction_path(job)
        check("an unfinished IRC follows its newest point, not the TS",
              running is not None and len(running.points) == 4 and running.focus == 3)


def test_the_irc_is_summarised_and_flagged():
    print("\nan IRC says where it is, and a direction that hit MaxIter is flagged")
    from orcamon.core.paths import path_summary
    from orcamon.core.status import FLAG_CODES

    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, _IRC_OUT)

    summary = ("IRC        backward 2 points, end -6.3 kJ/mol · "
               "forward 3 points (MaxIter), end -12.6 kJ/mol (from the TS)", "irc B2/F3")
    check("the summary names each direction, its size and its end",
          path_summary(state) == summary)

    inp = "! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n"
    report = build_report(_report_job(state, inp, Liveness(False, "process")))
    check("`show` prints the summary line", summary[0] in render_plain(report))
    check("a direction that hit MaxIter raises irc_not_converged",
          {"code": "irc_not_converged", "message": "IRC forward hit MaxIter (3) before a minimum"}
          in report.attention, f"{report.attention}")

    # ORCA's own MaxIter banner is the only evidence a direction stopped
    # short; without it a finished IRC raises nothing.
    lines = _IRC_OUT.strip("\n").split("\n")
    start = next(i for i, line in enumerate(lines)
                 if "MAXIMUM NUMBER OF ITERATIONS REACHED" in line) - 1
    clean = JobState(path=Path("/nonexistent"), stem="job")
    _feed(clean, "\n".join(lines[:start] + lines[start + 3:]))
    clean_report = build_report(_report_job(clean, inp, Liveness(False, "process")))
    check("without the banner the direction is not called unconverged",
          "irc_not_converged" not in [f["code"] for f in clean_report.attention],
          f"{clean_report.attention}")

    check("and the code sits beside scan_incomplete in the contract",
          FLAG_CODES.index("irc_not_converged") == FLAG_CODES.index("scan_incomplete") + 1)


_NEB_OUT = """
Current trajectory will be written to    ....  job_MEP_trj.xyz

Starting iterations:

Optim.  Iteration  HEI  E(HEI)-E(0)  max(|Fp|)   RMS(Fp)    dS
Switch-on CI threshold               0.020000
   LBFGS     0      2    0.010000    0.050000   0.005000  2.0000
   LBFGS     1      2    0.009000    0.030000   0.004000  1.9000

Image  2 will be converted to a climbing image in the next iteration (max(|Fp|) < 0.0200)

Optim.  Iteration  CI   E(CI)-E(0)   max(|Fp|)   RMS(Fp)    dS     max(|FCI|)   RMS(FCI)
Convergence thresholds               0.020000   0.010000            0.002000    0.001000
   LBFGS     2      2    0.008000    0.015000   0.003000  1.8000    0.010000    0.002000
"""

_NEB_ENERGIES = ("-100.000000000000", "-99.995000000000",
                 "-99.992000000000", "-99.998000000000")


def _neb_frame(z, energy):
    """One frame of the synthetic NEB tree, identified by the O atom's z and
    carrying the image's energy in the comment."""
    lines = ["3", f"Coordinates from ORCA-job job_MEP E {energy}"]
    for el, x, y in (("O", 0.0, 0.0), ("H", 0.96, 0.0), ("H", -0.24, 0.93)):
        lines.append(f"{el} {x:.6f} {y:.6f} {z:.6f}")
    return "\n".join(lines) + "\n"


def _neb_tree(d: Path):
    """§ Facts' synthetic NEB tree: a running NEB-CI whose current MEP
    trajectory holds four images, the O atom's z identifying each."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.inp").write_text(
        '! B97-3c NEB-CI\n%neb NEB_End_XYZFile "product.xyz" end\n* xyzfile 0 1 start.xyz\n')
    (d / "job.out").write_text(_NEB_OUT.strip("\n") + "\n")
    (d / "start.xyz").write_text(_neb_frame(0.0, _NEB_ENERGIES[0]))
    (d / "job_MEP_trj.xyz").write_text(
        "".join(_neb_frame(z, e) for z, e in enumerate(_NEB_ENERGIES)))


def test_the_neb_is_parsed_and_built():
    print("\nan NEB's iteration rows and its current path are read")
    import tempfile

    from orcamon.core.paths import path_summary, reaction_path

    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, _NEB_OUT)

    check("the three iteration rows, the last with its image, barrier and forces",
          len(state.neb_rows) == 3
          and state.neb_rows[-1] == NebRow(2, "CI", 2, 0.008, 0.015, 0.003),
          f"{state.neb_rows}")
    check("each row carries the phase its block's header named",
          [r.phase for r in state.neb_rows] == ["HEI", "HEI", "CI"])
    check("and the MEP trajectory the log names",
          state.neb_file == "job_MEP_trj.xyz", f"{state.neb_file}")

    summary = ("NEB        iteration 2 · climbing image 2 · E(CI)-E(0) +21.0 kJ/mol",
               "neb 2 CI2")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _neb_tree(d)
        job = Job(d, "job", d.parent, label="neb")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)

        check("the current path is an NEB, one point per image, CI on the latest row's",
              view is not None and view.kind == "neb"
              and [p.index for p in view.points] == [0, 1, 2, 3]
              and [p.label for p in view.points] == [
                  "NEB image 0", "NEB image 1", "NEB image 2 (CI)", "NEB image 3"])
        check("its dE is measured from image 0",
              view is not None
              and [round(p.de_kj_mol, 4) for p in view.points]
              == [0.0, 13.1275, 21.004, 5.251])
        check("the image the latest row names is the focus",
              view is not None and view.focus == 2)
        check("the summary says which image and what barrier it has",
              path_summary(state) == summary)

        trj = d / "job_MEP_trj.xyz"
        trj.write_text("".join(_neb_frame(z, e) for z, e in enumerate(_NEB_ENERGIES[:3]))
                       + "3\nCoordinates from ORCA-job job_MEP E -99.998000000000\n"
                         "O 0.000000 0.000000 3.000000\n")
        cut = reaction_path(job)
        check("a half-written frame ends the path there",
              cut is not None and [p.index for p in cut.points] == [0, 1, 2])

        trj.unlink()
        check("without the MEP file there is no path, but the summary still says where it is",
              reaction_path(job) is None and path_summary(state) == summary)


def test_an_neb_ts_keeps_its_path_after_the_ts_optimisation():
    print("\nan NEB-TS's path stays the MEP after its TS optimisation names its own "
          "trajectory")
    import tempfile

    from orcamon.core.paths import reaction_path

    # NEB-TS writes the path, then starts an OptTS from the climbing image,
    # which prints its own trajectory line.
    ts_out = (_NEB_OUT.strip("\n") + "\n\n"
              + "Current trajectory will be written to    ....  job_trj.xyz\n")
    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, ts_out)
    check("the path file is still the MEP trajectory",
          state.neb_file == "job_MEP_trj.xyz", f"{state.neb_file}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _neb_tree(d)
        (d / "job.out").write_text(ts_out)
        # The OptTS cycles: a falling energy, highest first, which read as the
        # path would put its maximum at an end.
        (d / "job_trj.xyz").write_text(
            "".join(_neb_frame(z, e) for z, e in
                    enumerate(("-99.992000000000", "-99.992500000000"))))
        job = Job(d, "job", d.parent, label="neb")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)
        check("the path is the four MEP images, its highest inside",
              view is not None and [p.energy for p in view.points]
              == [float(e) for e in _NEB_ENERGIES],
              f"{[p.energy for p in view.points] if view else view}")


_TERMINATED = "                 ****ORCA TERMINATED NORMALLY****"
_MAXITER = ("       The optimization did not converge but reached the maximum \n"
            "       number of optimization cycles.")
_OLD = QUIET_AFTER_S + 60


def _freq_block(freqs):
    lines = ["VIBRATIONAL FREQUENCIES", "-----------------------", "",
             "Scaling factor for frequencies =  1.000000000  (already applied!)", ""]
    for i, f in enumerate(freqs):
        tag = "  ***imaginary mode***" if f < 0 else ""
        lines.append(f"   {i:>3}:   {f:>9.2f} cm**-1{tag}")
    return "\n".join(lines + ["", "------------"])


def _fed(text, mtime_age=0.0, now=1_000_000.0):
    state = JobState(path=Path("/nonexistent"))
    _feed(state, text)
    state.has_out, state.mtime = True, now - mtime_age
    return state


def test_status_names_the_outcome():
    print("\nstatus says where the job is; it does not call a bad result a success")
    now = 1_000_000.0
    alive, gone, unknown = Liveness(True, "process"), Liveness(False, "process"), Liveness(None, "mtime")

    state = _fed(f"{_MAXITER}\n{_freq_block([-40.0, 10.0])}\n{_TERMINATED}")
    job = _report_job(state, "! B97-3c Opt Freq\n* xyz 0 1\n*\n", gone, now)
    check("normal termination after MaxIter is FINISHED, not converged",
          job.status is Status.FINISHED, job.status.value)
    check("and carries opt_not_converged", "opt_not_converged" in [f.code for f in job.flags],
          f"{[f.code for f in job.flags]}")

    state = _fed("some output\n")
    check("a process gone without a termination line is STOPPED, not FAILED",
          compute_status(state, gone, now) is Status.STOPPED)
    state = _fed("ORCA finished by error termination in SCF\n")
    check("an ORCA error marker is FAILED", compute_status(state, gone, now) is Status.FAILED)
    check("even while a process is still there", compute_status(state, alive, now) is Status.FAILED)
    live_done = _fed(f"some output\n{_TERMINATED}")
    check("a normal termination is FINISHED even while the process is still there",
          compute_status(live_done, alive, now) is Status.FINISHED,
          f"{compute_status(live_done, alive, now)}")
    state = _fed("some output\n", mtime_age=_OLD)
    check("unknown liveness and old output is QUIET", compute_status(state, unknown, now) is Status.QUIET)
    state = _fed("some output\n", mtime_age=10)
    check("unknown liveness and fresh output is RUNNING", compute_status(state, unknown, now) is Status.RUNNING)
    check("unknown liveness never gives STOPPED",
          compute_status(_fed("x\n", mtime_age=10 * _OLD), unknown, now) is not Status.STOPPED)

    empty = JobState(path=Path("/nonexistent"))
    check("no output and no process is NOT_RUN", compute_status(empty, gone, now) is Status.NOT_RUN)
    check("no output and the scheduler has it pending is QUEUED",
          compute_status(empty, Liveness(False, "slurm", queued=True), now) is Status.QUEUED)
    check("no output yet but a live process is RUNNING", compute_status(empty, alive, now) is Status.RUNNING)


def test_a_gstep_abort_reads_as_failed():
    print("\n#334: ORCA's GSTEP abort is a failure, and its flag quotes the "
          "reason")
    now = 1_000_000.0
    gone = Liveness(False, "process")
    reason = "GSTEP: could not impose initial constraints"
    state = _fed(f"some output\n{reason}\n")
    job = _report_job(state, "! XTB Opt\n* xyz 0 1\n*\n", gone, now)
    check("the GSTEP abort reads FAILED, not STOPPED",
          job.status is Status.FAILED, job.status.value)
    check("its reason is the flag's text",
          [flag.message for flag in job.flags if flag.code == "failed"]
          == [f"ORCA error: {reason}"],
          f"{[(flag.code, flag.message) for flag in job.flags]}")


def test_a_job_that_ends_during_its_refresh_is_not_stopped():
    print("\n#284: liveness is settled before the output is read, so a program that "
          "writes its last line and exits mid-refresh reads FINISHED, not STOPPED")
    import tempfile
    from orcamon.core import job as job_module

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "j"
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        out = d / "job.out"
        out.write_text("some output\n")
        # Only the order inside one refresh decides this, so the pidfile
        # check is stood in for: the program finishes and exits exactly when
        # it is asked about, as CREST did between the read and the check.
        original = job_module.resolved

        def finishing(entry, job_dir, stem, program="orca"):
            with out.open("a") as handle:
                handle.write(f"{_TERMINATED}\n")
            return Liveness(False, "pidfile")

        job_module.resolved = finishing
        try:
            job = Job(d, "job", d.parent)
            job.refresh(Liveness(None, "mtime"))
        finally:
            job_module.resolved = original
        check("the job reads FINISHED", job.status is Status.FINISHED, job.status.value)


def _plateau(state, cycles=20, rms=4.5e-4):
    for c in range(1, cycles + 1):
        _cycle(state, c)
        _feed(state, f"""
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        {rms if rms else 0.01 / c:.10f}            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      NO
""")


def _codes(state, inp, liveness, now=1_000_000.0):
    return [f.code for f in _report_job(state, inp, liveness, now).flags]


def test_attention_flags():
    print("\nevery attention flag fires on its case and only on it")
    alive, gone, unknown = Liveness(True, "process"), Liveness(False, "process"), Liveness(None, "mtime")
    opt, optts = "! B97-3c Opt Freq\n* xyz 0 1\n*\n", "! B97-3c OptTS Freq\n* xyz 0 1\n*\n"
    plain = "! B97-3c Opt\n* xyz 0 1\n*\n"

    codes = _codes(_fed("ORCA finished by error termination in SCF\n"), opt, gone)
    check("failed", codes == ["failed"], f"{codes}")
    flag = _report_job(_fed("ORCA finished by error termination in SCF\n"), opt, gone).flags[0]
    check("and it quotes the error line", "error termination in SCF" in flag.message, flag.message)
    check("stopped", _codes(_fed("x\n"), opt, gone) == ["stopped"])
    check("not stopped while alive", _codes(_fed("x\n"), opt, alive) == [])

    state = JobState(path=Path("/nonexistent"))
    _plateau(state)
    check("a plateaued live Job carries no flags",
          _codes(state, opt, alive) == [], f"{_codes(state, opt, alive)}")

    check("quiet", _codes(_fed("x\n", mtime_age=_OLD), opt, unknown) == ["quiet"])
    check("not quiet while fresh", _codes(_fed("x\n", mtime_age=5), opt, unknown) == [])

    state = _fed(f"{_MAXITER}\n{_TERMINATED}")
    check("opt_not_converged", _codes(state, plain, gone) == ["opt_not_converged"],
          f"{_codes(state, plain, gone)}")
    state = _fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n{_TERMINATED}")
    check("a converged optimization has none", _codes(state, plain, gone) == [])
    state = _fed(f"""
         *               RELAXED SURFACE SCAN STEP   4               *
         *************************************************************
{_MAXITER}
         *               RELAXED SURFACE SCAN STEP   5               *
         *************************************************************
      ***        THE OPTIMIZATION HAS CONVERGED     ***
{_TERMINATED}""")
    job = _report_job(state, plain, gone)
    check("a scan step that hit MaxIter is flagged though later steps converged",
          [f.code for f in job.flags] == ["opt_not_converged"] and "step 4" in job.flags[0].message,
          f"{[(f.code, f.message) for f in job.flags]}")

    running_ts = "        Hessian has     2 negative eigenvalues\n"
    check("ts_hessian", _codes(_fed(running_ts), optts, alive) == ["ts_hessian"])
    check("a TS Hessian with one negative eigenvalue has none",
          _codes(_fed("        Hessian has     1 negative eigenvalue\n"), optts, alive) == [])
    check("a minimum search's Hessian is not a TS's business", _codes(_fed(running_ts), opt, alive) == [])
    ended = _fed(f"{running_ts}{_MAXITER}\n{_TERMINATED}")
    check("a TS search that ended at MaxIter with no final frequencies is judged by its Hessian",
          _codes(ended, optts, gone) == ["opt_not_converged", "ts_hessian", "freq_missing"],
          f"{_codes(ended, optts, gone)}")
    judged = _fed(f"{running_ts}      ***        THE OPTIMIZATION HAS CONVERGED     ***\n"
                  f"{_freq_block([0.0, -300.0, 50.0])}\n{_TERMINATED}")
    check("but a final frequency block supersedes the Hessian", _codes(judged, optts, gone) == [])

    two = _fed(f"{_freq_block([0.0, -300.0, -20.0, 50.0])}\n{_TERMINATED}")
    one = _fed(f"{_freq_block([0.0, -300.0, 50.0])}\n{_TERMINATED}")
    none = _fed(f"{_freq_block([0.0, 50.0])}\n{_TERMINATED}")
    check("ts_imaginary", _codes(two, optts, gone) == ["ts_imaginary"], f"{_codes(two, optts, gone)}")
    check("a TS with exactly one imaginary mode has none", _codes(one, optts, gone) == [])
    check("a TS with none is flagged", _codes(none, optts, gone) == ["ts_imaginary"])
    check("minimum_imaginary", _codes(one, opt, gone) == ["minimum_imaginary"])
    check("a minimum with none has none", _codes(none, opt, gone) == [])
    check("a small imaginary mode is not excused",
          _codes(_fed(f"{_freq_block([-5.0, 50.0])}\n{_TERMINATED}"), opt, gone) == ["minimum_imaginary"])
    check("without a readable input, no run-type flags", _codes(two, None, gone) == [])
    state = JobState(path=Path("/nonexistent"))
    _cycle(state, 1)
    _feed(state, _freq_block([-300.0, -40.0, -20.0, 50.0]))
    _cycle(state, 2)
    state.has_out = True
    check("an intermediate Hessian's frequencies are not flagged", _codes(state, optts, gone) == ["stopped"],
          f"{_codes(state, optts, gone)}")
    check("and are labelled with their cycle", state.freq_cycle == 1 and not state.freqs_final
          and "Hessian at cycle 1" in render_plain(build_report(_report_job(state, optts, gone))))

    check("qm2_errors", _codes(_fed(f"There was an error in the QM2 calculation\n{_TERMINATED}"), plain, gone)
          == ["qm2_errors"])
    scan_head = "There will be   3 constrained geometry optimizations.\n"
    step = "         *               RELAXED SURFACE SCAN STEP   {}               *\n"
    short = _fed(scan_head + step.format(1) + _TERMINATED)
    whole = _fed(scan_head + step.format(1) + step.format(2) + step.format(3) + _TERMINATED)
    check("scan_incomplete: a scan that terminated normally short of its last step",
          _codes(short, plain, gone) == ["scan_incomplete"], f"{_codes(short, plain, gone)}")
    check("a scan that reached its last step has none", _codes(whole, plain, gone) == [])
    check("a clean finished optimization has no flags at all",
          _codes(_fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n{_freq_block([0.0, 40.0])}\n{_TERMINATED}"),
                 opt, gone) == [])


def test_a_finished_freq_job_with_no_result_is_flagged():
    print("\na finished job that asked for frequencies and produced none says so")
    alive, gone = Liveness(True, "process"), Liveness(False, "process")
    opt_freq = "! B97-3c Opt Freq\n* xyz 0 1\n*\n"
    state = _fed(f"        Hessian has     1 negative eigenvalue\n"
                 f"      *** OPTIMIZATION RUN DONE ***\n{_TERMINATED}")
    job = _report_job(state, MEASURED_TS_FREQ_INPUT, gone)
    check("the measured shape: a finished OptTS Freq with no frequency block",
          [f.code for f in job.flags] == ["freq_missing"],
          f"{[(f.code, f.message) for f in job.flags]}")
    message = job.flags[0].message if job.flags else ""
    check("the message says the negative-eigenvalue count is the optimizer's, not a result",
          "negative-eigenvalue count is the optimizer's" in message
          and "not a frequency result" in message, message or f"{[f.code for f in job.flags]}")

    anfreq = "! B97-3c ANFREQ\n* xyz 0 1\n*\n"
    check("a finished ANFREQ job with no frequency block is flagged too",
          _codes(state, anfreq, gone) == ["freq_missing"], f"{_codes(state, anfreq, gone)}")

    plain = _codes(state, "! B97-3c OptTS\n* xyz 0 1\n*\n", gone)
    check("a plain OptTS that did not ask for frequencies raises nothing",
          plain == [], f"{plain}")

    finished = _fed(f"      ***        THE OPTIMIZATION HAS CONVERGED     ***\n"
                    f"{_freq_block([0.0, 40.0])}\n{_TERMINATED}")
    check("a finished Opt Freq with a final frequency block raises nothing",
          _codes(finished, opt_freq, gone) == [], f"{_codes(finished, opt_freq, gone)}")

    mid = JobState(path=Path("/nonexistent"))
    _cycle(mid, 1)
    _feed(mid, _freq_block([0.0, -300.0, 50.0]))
    _cycle(mid, 2)
    _feed(mid, _TERMINATED)
    mid.has_out, mid.mtime = True, 1_000_000.0
    check("a frequency block computed mid-optimization is not a result: the flag stays on",
          _codes(mid, opt_freq, gone) == ["freq_missing"], f"{_codes(mid, opt_freq, gone)}")
    _feed(mid, "      ***        THE OPTIMIZATION HAS CONVERGED     ***")
    _feed(mid, _freq_block([0.0, 50.0]))
    check("an intermediate block and a final one is a result: no flag",
          _codes(mid, opt_freq, gone) == [], f"{_codes(mid, opt_freq, gone)}")

    running = _fed("x\n")
    check("a running Freq job is not judged before it ends",
          _codes(running, opt_freq, alive) == [], f"{_codes(running, opt_freq, alive)}")
    stopped = _fed("x\n")
    check("a stopped Freq job says only that it stopped",
          _codes(stopped, opt_freq, gone) == ["stopped"], f"{_codes(stopped, opt_freq, gone)}")
    failed = _fed("ORCA finished by error termination in SCF\n")
    check("a failed Freq job says only that it failed",
          _codes(failed, opt_freq, gone) == ["failed"], f"{_codes(failed, opt_freq, gone)}")

    from orcamon.core.parser import new_state
    for program in ("xtb", "crest"):
        other = new_state(Path("/nonexistent"), "x", program=program)
        other.has_out, other.normal_completion = True, True
        check(f"a finished {program} run never carries an ORCA flag",
              _codes(other, opt_freq, gone) == [], f"{_codes(other, opt_freq, gone)}")

    incomplete = _fed("ORCA NUMERICAL FREQUENCIES\n"
                      "WARNING: It seems that the Numerical calculation ISN'T COMPLETE!\n"
                      f"{_TERMINATED}")
    numfreq = "! B97-3c NumFreq\n* xyz 0 1\n*\n"
    check("an incomplete numerical Hessian raises hessian_incomplete, not freq_missing",
          _codes(incomplete, numfreq, gone) == ["hessian_incomplete"],
          f"{_codes(incomplete, numfreq, gone)}")


def test_orca_says_why_it_converged():
    print("\nwhen ORCA converges on its relaxed rule, the report names which one")
    B = "         *              GEOMETRY OPTIMIZATION CYCLE   5            *"
    B6 = "         *              GEOMETRY OPTIMIZATION CYCLE   6            *"
    H = "      ***        THE OPTIMIZATION HAS CONVERGED     ***"

    first = JobState(path=Path("/nonexistent"), stem="job")
    _feed(first, B)
    _feed(first, "       The step convergence is overachieved with ")
    _feed(first, H)
    check("the step overachievement is named",
          first.opt_converged_reason == "step overachieved", f"{first.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, B)
    _feed(state, "       Everything but the energy has converged. However, the energy")
    _feed(state, H)
    check("the energy-only convergence is named",
          state.opt_converged_reason == "energy nearly converged", f"{state.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, B)
    _feed(state, "       The gradient convergence is overachieved with ")
    _feed(state, H)
    check("the gradient overachievement is named",
          state.opt_converged_reason == "gradient overachieved", f"{state.opt_converged_reason}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    _feed(state, B)
    _feed(state, "       The step convergence is overachieved with ")
    _feed(state, B6)
    _feed(state, H)
    check("a reason from an earlier cycle is not carried over",
          state.opt_converged is True and state.opt_converged_reason is None,
          f"{state.opt_converged} {state.opt_converged_reason}")

    report = build_report(_report_job(first, "! B97-3c Opt\n* xyz 0 1\n*\n",
                                      Liveness(False, "process")))
    check("the text report names the rule",
          "optimization converged (on ORCA's relaxed rule: step overachieved)" in render_plain(report))
    check("and the JSON contract does not change", not any("reason" in k for k in report.to_dict()))


_MULTILAYER_INPUT = """
! QM/XTB r2SCAN-3c OptTS Freq PAL8
%maxcore 4000
%qmmm
  QMAtoms {0:2} end
  Charge_Total -1
  Mult_Total 1
end
* xyz 0 1
*
"""

# The measured shape: a multilayer OptTS Freq whose only Hessian was the
# optimizer's, so the job ended with no frequency block at all.
MEASURED_TS_FREQ_INPUT = """! QM/XTB r2SCAN-3c OptTS Freq
%qmmm
  ActiveAtoms { 0 1 }
end
%geom
  TS_Mode {B 0 1}
end
* xyz 0 1
H 0 0 0
H 0 0 1
H 0 1 0
*
"""


def test_plain_and_markup_say_the_same_thing():
    print("\nthe plain and the markup renderings say the same thing")
    from rich.text import Text
    state = JobState(path=Path("/nonexistent"))
    state.feed_text(SYNTHETIC_OUTPUT.replace("                 ****ORCA TERMINATED NORMALLY****\n", ""))
    _feed(state, "There was an error in the QM2 calculation\nAborting the run [because of x]")
    job = _report_job(state, _MULTILAYER_INPUT, Liveness(False, "process"))
    job.label = "rxn/[odd] label/ts"
    report = build_report(job, now=1_000_000.0)
    plain = render_plain(report).split("\n")
    markup = render_markup(report).split("\n")
    stripped = [Text.from_markup(line).plain for line in markup]
    check("line for line, once the markup is stripped", stripped == plain,
          f"{[(a, b) for a, b in zip(stripped, plain) if a != b][:3]}")
    check("with the attention flags in both", any("QM2 error" in line for line in plain)
          and any(line.startswith("! ") for line in plain))
    check("and a literal '[' survives the markup", "rxn/[odd] label/ts" in stripped[0], stripped[0])

    rows = steps_rows(state)
    steps_plain = render_steps_plain(rows).split("\n")
    steps_markup = [Text.from_markup(line).plain.rstrip() for line in render_steps_markup(rows).split("\n")]
    check("and the steps table too", steps_markup == steps_plain, f"{steps_markup} / {steps_plain}")
    check("which marks the met criterion in the text, not only in colour",
          any("*" in line for line in steps_plain[2:]))


def test_the_summary_rows():
    print("\nthe summary rows label what the job is, one fact per line")
    from rich.text import Text

    # Built by hand, every field given (D2): the plain lines below are the
    # plan's hand-derived ones, so a change in `summary_lines` that reshuffles
    # or drops a row has to be meant.
    finished = JobReport(
        schema=REPORT_SCHEMA, label="computational/x/ts/optts_bridge",
        path="/roots/x/ts/optts_bridge/optts_bridge.out", stem="optts_bridge",
        run_types=["OptTS", "Freq", "TightOpt"],
        method="QM/XTB B97-3c ddCOSMO(Water) TightSCF", basis="def2-mTZVP",
        charge=0, mult=1, layers={"total": {"charge": 0, "mult": 1}}, multilayer=True,
        n_atoms=137, n_qm_atoms=21, nprocs=None, maxcore_mb=None,
        status="finished", liveness_source=None, sched_id=None,
        cycle=88, max_cycles=400, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=4598, last_output_age_s=670000, opt_converged=True,
        opt_maxiter_reached=False, hessian_done=None, hessian_total=None,
        criteria=None, negative_eigenvalues=None,
        imaginary_freqs=[-490.3, -9.8], freq_cycle=None, energy_eh=-1011.288478,
        energy_label="QM/QM2", delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None,
        qm2_errors=0, crash_lines=[],
        attention=[{"code": "ts_imaginary",
                    "message": "2 imaginary frequencies (a TS wants 1)"}],
        _input_read=True, _liveness_note=None, _converged_reason="gradient overachieved",
        _path_summary=None, _path_progress=None,
    )
    running = JobReport(
        schema=REPORT_SCHEMA, label="a/b/c", path="/roots/a/b/c/job.out", stem="job",
        run_types=["Opt"], method="B97-3c", basis=None, charge=0, mult=1,
        layers={}, multilayer=False, n_atoms=3, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="running", liveness_source=None, sched_id=None,
        cycle=6, max_cycles=200, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=723, last_output_age_s=4, opt_converged=False,
        opt_maxiter_reached=False, hessian_done=None, hessian_total=None,
        criteria=None, negative_eigenvalues=None,
        imaginary_freqs=None, freq_cycle=None, energy_eh=-76.1, energy_label=None,
        delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None, qm2_errors=0,
        crash_lines=[], attention=[],
        _input_read=True, _liveness_note=None, _converged_reason=None,
        _path_summary=None, _path_progress=None,
    )

    finished_plain = [
        "status   finished · 1:16:38",
        "run      OptTS + Freq · TightOpt",
        "level    QM/XTB · B97-3c / def2-mTZVP",
        "solvent  ddCOSMO(Water)",
        "system   137 atoms · charge 0 · singlet",
        "QM       21 atoms · charge 0 · singlet",
        "result   converged at cycle 88/400 (relaxed rule)",
        "imag     2 imaginary: -490.3, -9.8 cm⁻¹",
        "energy   -1011.288478 Eh (QM/QM2)",
        "! 2 imaginary frequencies (a TS wants 1)",
    ]
    running_plain = [
        "status   running · 0:12:03 · output <1 min ago",
        "run      Opt",
        "level    B97-3c",
        "system   3 atoms · charge 0 · singlet",
        "progress cycle 6/200",
        "energy   -76.100000 Eh",
    ]
    check("a finished multilayer job renders its 10 rows exactly",
          render_summary_plain(finished).split("\n") == finished_plain,
          render_summary_plain(finished))
    check("a running job renders its 6 rows exactly",
          render_summary_plain(running).split("\n") == running_plain,
          render_summary_plain(running))

    both = [(finished, finished_plain), (running, running_plain)]
    stripped, status_styles = [], []
    for report, _ in both:
        markup = render_summary_markup(report).split("\n")
        stripped.append([Text.from_markup(line).plain for line in markup])
        status_styles.append([str(span.style) for span in Text.from_markup(markup[0]).spans])
    check("and the markup strips back to the plain rows, with the status styled",
          stripped == [plain for _, plain in both]
          and all(status_style(report) in styles
                  for (report, _), styles in zip(both, status_styles)),
          f"{stripped} / {status_styles}")


def test_the_summary_and_show_report_hessian_progress():
    print("\na numerical Hessian's gradient count is in the summary and in show")
    import dataclasses

    report = JobReport(
        schema=REPORT_SCHEMA, label="a/b/freq", path="/roots/a/b/freq/job.out", stem="job",
        run_types=["NumFreq"], method="B97-3c", basis=None, charge=0, mult=1,
        layers={}, multilayer=False, n_atoms=3, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="running", liveness_source="process", sched_id=None,
        cycle=None, max_cycles=None, scan_step=None, scan_total=None, scan_coordinate=None,
        wall_time_s=300, last_output_age_s=2, opt_converged=False, opt_maxiter_reached=False,
        hessian_done=250, hessian_total=822,
        criteria=None, negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None,
        energy_eh=None, energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None,
        scan_max_at=None, qm2_errors=0, crash_lines=[], attention=[],
        _input_read=True, _liveness_note=None, _converged_reason=None,
        _path_summary=None, _path_progress=None,
    )
    check("the summary has a hessian row",
          "hessian  250/822 gradients" in render_summary_plain(report).split("\n"),
          render_summary_plain(report))
    check("and show prints the same fact",
          "Hessian    250/822 gradients" in render_plain(report).split("\n"),
          render_plain(report))
    empty = dataclasses.replace(report, hessian_done=None, hessian_total=None)
    check("with no numerical Hessian neither renders a gradients line",
          not any("gradients" in line for line in render_summary_plain(empty).split("\n"))
          and not any("gradients" in line for line in render_plain(empty).split("\n")),
          render_summary_plain(empty))


def test_a_scan_summary_names_the_step_not_the_cycle():
    print("\na finished scan's result row names the scan step, not the last step's cycle")
    import dataclasses

    # The real case: a 15-step relaxed scan whose last step converged at its
    # own cycle 27. "converged at cycle 27/200" read as if the whole job had.
    scan = JobReport(
        schema=REPORT_SCHEMA, label="x/scan_anion", path="/roots/x/scan_anion/job.out",
        stem="job", run_types=["Opt", "Scan", "TightOpt"], method="B97-3c", basis=None,
        charge=-1, mult=1, layers={}, multilayer=False, n_atoms=17, n_qm_atoms=None,
        nprocs=None, maxcore_mb=None, status="finished", liveness_source=None,
        sched_id=None, cycle=27, max_cycles=200, scan_step=15, scan_total=15,
        scan_coordinate=None, wall_time_s=3510, last_output_age_s=None,
        opt_converged=True, opt_maxiter_reached=False,
        hessian_done=None, hessian_total=None, criteria=None,
        negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None,
        energy_eh=None, energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None,
        scan_max_at=None, qm2_errors=0, crash_lines=[], attention=[],
        _converged_reason="gradient overachieved",
    )
    rows = [line for line in render_summary_plain(scan).split("\n")
            if line.startswith("result")]
    stopped = dataclasses.replace(scan, status="stopped", scan_step=4, opt_converged=False)
    stopped_rows = [line for line in render_summary_plain(stopped).split("\n")
                    if line.startswith("result")]
    check("the result is the scan step, with the last step's convergence after it",
          rows == ["result   scan step 15/15 · last step converged"]
          and stopped_rows == ["result   scan step 4/15"],
          f"{rows} {stopped_rows}")


def test_report_keys_are_stable():
    print("\nthe report's JSON keys are a contract")
    keys = set(build_report(_report_job(JobState(path=Path("/nonexistent")), None,
                                        Liveness(False, "process"))).to_dict())
    expected = {
        "schema", "label", "path", "stem", "program", "conformers",
        "run_types", "method", "basis", "charge", "mult", "layers", "multilayer",
        "n_atoms", "n_qm_atoms", "nprocs", "maxcore_mb",
        "status", "liveness_source", "sched_id", "cycle", "max_cycles",
        "scan_step", "scan_total", "scan_coordinate", "wall_time_s", "last_output_age_s",
        "opt_converged", "opt_maxiter_reached",
        "hessian_done", "hessian_total", "hessian_incomplete",
        "xtbexe_set",
        "criteria", "negative_eigenvalues", "imaginary_freqs", "freq_cycle", "energy_eh", "energy_label",
        "delta_kj_mol", "scan_max_kj_mol", "scan_max_at", "qm2_errors", "crash_lines", "attention",
        "phase",
    }
    check(f"the key set of schema {REPORT_SCHEMA} is unchanged (change it deliberately: "
          "bump REPORT_SCHEMA and edit this set)", keys == expected,
          f"added {sorted(keys - expected)}, removed {sorted(expected - keys)}")
    check("and the schema is in the document", REPORT_SCHEMA == 7)


def test_the_last_result_file_orca_names_wins():
    print("\nthe last file an ORCA job says it saved wins")
    state = JobState(path=Path("/nonexistent"))
    _feed(state, "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz")
    check("an ORCA-DOCKER pose set is read from its saved-to line",
          state.result_geometry_file == "job.docker.struc1.all.optimized.xyz",
          f"{state.result_geometry_file}")

    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
Docked structures saved to    job.docker.xyz
""")
    check("the last saved-to line wins, so the docked complex is read",
          state.result_geometry_file == "job.docker.xyz",
          f"{state.result_geometry_file}")

    state = JobState(path=Path("/nonexistent"))
    _feed(state, """
All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)
Docked structures saved to    job.docker.xyz
""")
    check("the optimized pose set is kept beside the docked complex",
          state.docker_poses_file == "job.docker.struc1.all.optimized.xyz"
          and state.result_geometry_file == "job.docker.xyz",
          f"{state.docker_poses_file} {state.result_geometry_file}")
    check("the lowest interaction energy and ORCA's structure number are read",
          state.docker_lowest_ie_kcal == -14.621521 and state.docker_lowest_structure == 1,
          f"{state.docker_lowest_ie_kcal} {state.docker_lowest_structure}")

    state = JobState(path=Path("/nonexistent"))
    _feed(state, "Final structured saved to        :             job.solvator.xyz")
    check("SOLVATOR's line is unchanged",
          state.result_geometry_file == "job.solvator.xyz",
          f"{state.result_geometry_file}")


def test_a_job_that_prints_no_geometry_shows_the_one_it_wrote():
    print("\na job that prints no coordinates shows the file it wrote, or its input, and says which")
    import os
    import tempfile
    from orcamon.core.report import describe_point

    def xyz(path, atoms):
        path.write_text(f"{len(atoms)}\ncomment\n" + "".join(f"{e} {x} 0.0 0.0\n" for e, x in atoms))

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text("! XTB ALPB(Water) SOLVATOR\n* xyzfile 0 1 start.xyz\n")
        xyz(d / "start.xyz", [("O", 0.0), ("H", 0.96), ("H", -0.24)])
        xyz(d / "job.solvator.xyz", [("O", 0.0), ("H", 0.96), ("H", -0.24), ("O", 3.0), ("H", 3.9), ("H", 2.7)])
        # What SOLVATOR prints: no coordinate block, one line naming the file.
        (d / "job.out").write_text("                       * ORCA Solvator *\n"
                                   "Final structured saved to        :             job.solvator.xyz\n"
                                   "		****ORCA-SOLVATOR TERMINATED NORMALLY****\n"
                                   f"{_TERMINATED}\n")
        job = Job(d, "job", d.parent)
        gone = Liveness(False, "process")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("the file the log names is drawn", len(atoms) == 6 and describe_point(shown) == "job.solvator.xyz",
              f"{len(atoms)} {describe_point(shown)!r}")
        check("and counted in the summary", build_report(job).n_atoms == 6)
        first = job.file_geometry
        job.refresh(gone)
        check("an unchanged file is the same object, so the pane does not redraw",
              job.file_geometry is first)

        os.remove(d / "job.solvator.xyz")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("without it, the input's *xyzfile, named as the input",
              len(atoms) == 3 and describe_point(shown) == "input geometry, start.xyz", describe_point(shown))

        (d / "job.inp").write_text("! XTB SP\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n*\n")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("an inline * xyz block is the input geometry too",
              len(atoms) == 2 and describe_point(shown) == "input geometry", describe_point(shown))

        with open(d / "job.out", "a") as f:
            f.write("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
                    "  O      0.000000    0.000000    0.000000\n\n")
        job.refresh(gone)
        atoms, shown = geometry_shown(job, None)
        check("a printed geometry always wins", len(atoms) == 1 and job.file_geometry is None
              and not describe_point(shown).startswith("input"), f"{len(atoms)} {describe_point(shown)!r}")


def _multilayer_job(root):
    """A synthetic QM/XTB job whose log printed only its QM subsystem: the
    QMAtoms region sits at the END of an 8-atom input, so a printed-block
    atom number and a whole-system one differ (D4). Returns the job
    directory."""
    d = root / "multi"
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n"
        "  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        "8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8)))
    (d / "job.out").write_text(
        "QM1 Subsystem                    ...  5 6 7\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
        "  O      0.000000    0.000000    0.000000\n"
        "  H      0.960000    0.000000    0.000000\n"
        "  H     -0.240000    0.930000    0.000000\n"
        "\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")
    return d


def test_a_subsystem_geometry_is_shown_as_the_whole_system():
    print("\na multilayer log's subsystem geometry is shown as the whole system")
    import tempfile
    from orcamon.core.report import describe_point

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = _multilayer_job(Path(tmp))
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        check("a multilayer job whose log printed only its QM block is partial",
              job.geometry_is_partial() is True, f"{job.geometry_is_partial()}")
        check("its whole system is read from the input *xyzfile, named as the input",
              len(job.file_geometry.atoms) == 8
              and job.file_geometry.source == "input geometry, start.xyz",
              f"{len(job.file_geometry.atoms)} {job.file_geometry.source!r}")

        atoms, shown = geometry_shown(job, None)
        check("following the job shows the whole system too",
              len(atoms) == 8 and describe_point(shown) == "input geometry, start.xyz",
              f"{len(atoms)} {describe_point(shown)!r}")
        check("so does an explicitly selected printed point",
              len(geometry_shown(job, job.state.points[0])[0]) == 8,
              f"{len(geometry_shown(job, job.state.points[0])[0])}")

        plain = Path(tmp) / "plain"
        plain.mkdir()
        (plain / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (plain / "job.out").write_text(
            "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            "  O      0.000000    0.000000    0.000000\n"
            "\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        job2 = Job(plain, "job", plain.parent)
        job2.refresh(gone)
        check("a job with no QM region is not partial, and its printed block wins",
              job2.geometry_is_partial() is False
              and len(geometry_shown(job2, None)[0]) == 1,
              f"{job2.geometry_is_partial()} {len(geometry_shown(job2, None)[0])}")


def test_the_summary_counts_the_whole_system():
    print("\nthe summary counts the whole system, not only the block the log printed")
    import tempfile
    from orcamon.core.geometry import xyz_atom_count

    def xyz(path, n):
        path.write_text(f"{n}\nc\n" + "".join(f"C {i * 1.5} 0.0 0.0\n" for i in range(n)))

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(
            "! QM/XTB r2SCAN-3c Opt PAL8\n%maxcore 4000\n%qmmm\n"
            "  QMAtoms {0:2} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
            "* xyzfile 0 1 start.xyz\n")
        out = ("QM1 Subsystem                    ...  0 1 2\n"
               "CARTESIAN COORDINATES (ANGSTROEM)\n"
               "---------------------------------\n"
               "  O      0.000000    0.000000    0.000000\n"
               "  H      0.960000    0.000000    0.000000\n"
               "  H     -0.240000    0.930000    0.000000\n"
               "\n"
               "                             ****ORCA TERMINATED NORMALLY****\n")
        (d / "job.out").write_text(out)
        xyz(d / "start.xyz", 8)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        report = build_report(job)

        check("the input *xyzfile's own count is taken over the printed QM block",
              report.n_atoms == 8, f"{report.n_atoms}")
        check("while the QM count stays the log's", report.n_qm_atoms == 3)
        check("so the summary says both", "(3 of 8 atoms)" in render_plain(report))

        xyz(d / "start.xyz", 10)
        job.refresh(gone)
        check("a rewritten input file is re-read, not served from the cache",
              build_report(job).n_atoms == 10)

        (d / "hello.xyz").write_text("hello\n")
        (d / "zero.xyz").write_text("0\n")
        check("the count is the first line alone, and only when it names an atom",
              xyz_atom_count(d / "start.xyz") == 10
              and xyz_atom_count(d / "missing.xyz") is None
              and xyz_atom_count(d / "hello.xyz") is None
              and xyz_atom_count(d / "zero.xyz") is None)

        d2 = d / "second"
        d2.mkdir()
        (d2 / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (d2 / "job.out").write_text(out.split("\n", 1)[1])
        job2 = Job(d2, "job", d2.parent)
        job2.refresh(gone)
        check("a log that prints the whole system still beats the input's one atom",
              build_report(job2).n_atoms == 3, f"{build_report(job2).n_atoms}")


def test_an_input_names_its_qm_region():
    print("\nan input names the QM region the pane draws before the output does (D2)")
    import tempfile

    gone = Liveness(None, "mtime")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        check("the input's last QMAtoms group is the region",
              job.qm_region() == {0, 1, 2}, f"{job.qm_region()}")
        first = job.qm_region()
        job.refresh(gone)
        check("an unchanged input keeps the same set object, so the pane does not redraw",
              job.qm_region() is first)

        check("and the QM count reaches the report",
              build_report(job).n_qm_atoms == 3, f"{build_report(job).n_qm_atoms}")

        (d / "job.inp").write_text(DIMER_QMXTB_INP.replace(
            "%qmmm\n  QMAtoms {0:2} end\n  ActiveAtoms {0:5} end\n"
            "  Charge_Total 0\n  Mult_Total 1\nend\n", ""))
        job.refresh(gone)
        check("an input without a %qmmm block names no QM region",
              job.qm_region() is None, f"{job.qm_region()}")


def test_the_summary_shows_the_input():
    print("\nthe summary shows the frozen atoms, coordinates and resources the input sets up (D3)")
    import tempfile

    gone = Liveness(None, "mtime")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job(d, "job", d.parent)
        job.refresh(gone)
        expected = ("status   not run · -\n"
                    "run      Opt\n"
                    "level    QM/XTB · B97-3c\n"
                    "system   6 atoms · charge 0 · singlet\n"
                    "QM       3 atoms · charge 0 · singlet\n"
                    "frozen   3 atoms\n"
                    "coords   xyz\n"
                    "procs    4 · 2000 MB/core")
        shown = render_summary_plain(build_report(job))
        check("an input-only job's summary is the input's own setup",
              shown == expected, f"{shown!r}")

        (d / "job.out").write_text("")
        job.refresh(gone)
        keys = [key for key, _ in summary_lines(build_report(job))]
        check("once a log exists, the resources row stays and the regions row is gone",
              "procs" in keys and "regions" not in keys and not {"frozen", "coords"} & set(keys),
              f"{keys} (status {job.status.value})")


def test_a_crest_run_says_its_progress_once():
    print("\na live CREST run says its stage once, not in both the path and progress rows")
    from orcamon.core.crestlog import CrestState, crest_input

    P = Path("/nonexistent")
    state = CrestState(path=P, stem="crest")
    state.feed_text(CREST_KILLED_LOG)
    job = Job(P, "crest", Path("/"), label="x", program="crest", log="crest.out")
    job.state = state
    job.input = crest_input(state)
    job.liveness = Liveness(True, "process")
    job.parsed = True
    state.has_out = True
    job.status = compute_status(state, job.liveness, None)
    job.flags = attention(state, job.input, job.status, None)
    job.wall_time_s = state.wall_time_s
    report = build_report(job)
    keys = [key for key, _ in summary_lines(report)]
    check("a live CREST run has a path row and no repeated progress row",
          report._path_progress is not None
          and report._path_progress in (report._path_summary or "")
          and "path" in keys and "progress" not in keys,
          f"{keys} from {report._path_summary!r} and {report._path_progress!r}")


def test_the_steer_files_name_one_live_tui():
    print("\nthe steer files name the one live TUI on this host")
    import subprocess
    import tempfile
    from orcamon.core import steer
    from orcamon.core.geometry import FileGeometry
    from orcamon.core.parser import GeometryPoint
    from orcamon.core.paths import PathPoint

    saved = {name: os.environ.get(name) for name in ("XDG_STATE_HOME", "HOME")}
    try:
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        dead = dead.pid
        me, parent = os.getpid(), os.getppid()
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as home:
            os.environ["XDG_STATE_HOME"] = tmp
            under_xdg = steer.state_dir() == Path(tmp) / "orcamon"
            os.environ["XDG_STATE_HOME"] = ""
            os.environ["HOME"] = home
            check("the state directory follows XDG_STATE_HOME, falling back to ~/.local/state",
                  under_xdg and steer.state_dir() == Path(home) / ".local" / "state" / "orcamon",
                  f"{under_xdg} {steer.state_dir()}")

            os.environ["XDG_STATE_HOME"] = tmp
            p = steer.state_dir() / "probe.json"
            steer.write_json(p, {"a": 1})
            check("a document round-trips atomically, with no temporary file left",
                  steer.read_json(p) == {"a": 1} and sorted(os.listdir(p.parent)) == [p.name],
                  f"{sorted(os.listdir(p.parent))}")

            bad = steer.state_dir() / "bad.json"
            bad.write_text("not json")
            array = steer.state_dir() / "array.json"
            array.write_text("[1]")
            check("a malformed, non-object or missing file reads as None",
                  steer.read_json(bad) is None and steer.read_json(array) is None
                  and steer.read_json(steer.state_dir() / "missing.json") is None)

            check("a live pid answers alive, a finished one does not",
                  steer.alive(me) is True and steer.alive(dead) is False)

            steer.write_json(steer.view_path(me), {"pid": me, "updated_unix_s": 100.0})
            steer.write_json(steer.view_path(parent), {"pid": parent, "updated_unix_s": 200.0})
            steer.write_json(steer.view_path(dead), {"pid": dead, "updated_unix_s": 300.0})
            otherhost = steer.state_dir() / f"view-otherhost-{me}.json"
            steer.write_json(otherhost, {"pid": me, "updated_unix_s": 400.0})
            pids = [doc["pid"] for doc in steer.live_views()]
            check("only this host's live views count, the newest first",
                  pids == [parent, me] and steer.current_view()["pid"] == parent, f"{pids}")

            steer.write_json(steer.focus_path(me), {"id": "x"})
            check("a focus request is claimed by rename, so exactly one reader gets it",
                  steer.take_focus(me) == {"id": "x"}
                  and steer.focus_path(me).exists() is False
                  and steer.take_focus(me) is None)

            steer.write_json(steer.focus_path(dead), {})
            check("remove_stale takes a dead pid's two files and leaves the live ones",
                  steer.remove_stale() == 2
                  and not steer.view_path(dead).exists()
                  and not steer.focus_path(dead).exists()
                  and steer.view_path(me).exists()
                  and steer.view_path(parent).exists()
                  and otherhost.exists())

            irc = PathPoint(kind="irc", index=-2, label="IRC backward 1",
                            energy=None, de_kj_mol=0.0, atoms=[])
            scan = GeometryPoint(scan_step=3, cycle=7)
            check("geometry_address uses geom's own flags for what the pane shows",
                  steer.geometry_address(irc, False) == ["--point", "-2"]
                  and steer.geometry_address(scan, False) == ["--step", "3", "--cycle", "7"]
                  and steer.geometry_address(scan, True) == []
                  and steer.geometry_address(GeometryPoint(scan_step=None, cycle=4), False)
                  == ["--cycle", "4"]
                  and steer.geometry_address(FileGeometry([], "input geometry"), False) == []
                  and steer.geometry_address(None, False) == [])
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def test_steering_writes_a_focus_request():
    print("\nthe steering module writes a focus request beside the code that takes one")
    import tempfile
    from orcamon.core import steer

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["XDG_STATE_HOME"] = tmp
            view = {"pid": os.getpid(), "root": str(Path(tmp) / "root")}
            file = Path(tmp) / "root" / "water_edit1" / "job.inp"
            request_id = steer.write_focus(view, file, atoms=(2, 3), point=4, mode=7,
                                           group=(2, 3, 4))
            taken = steer.take_focus(os.getpid())
            check("the written request carries today's keys and values",
                  taken is not None
                  and sorted(taken) == sorted(["schema", "id", "file", "point", "step",
                                               "cycle", "mode", "atoms", "group",
                                               "requested_unix_s"])
                  and taken["schema"] == steer.STEER_SCHEMA
                  and taken["id"] == request_id
                  and taken["file"] == str(file)
                  and taken["atoms"] == [2, 3] and taken["group"] == [2, 3, 4]
                  and taken["point"] == 4 and taken["step"] is None and taken["cycle"] is None
                  and taken["mode"] == 7
                  and isinstance(taken["requested_unix_s"], float),
                  f"{taken}")
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_a_check_result_renders_itself():
    print("\na check result renders its document form and its text lines once")
    from orcamon.core.inputcheck import Finding, InputCheck

    result = InputCheck(
        atoms=5, electrons=22, charge=0, mult=1,
        errors=[Finding("parity", "multiplicity 3 is impossible with 22 electrons")],
        warnings=[Finding("nprocs", "nprocs 64 is more than this machine's 8 CPUs")],
        seed_hessian_displacements=15, final_hessian_displacements=30)
    check("the document form is errors then warnings, each a code and a message",
          result.document() == {
              "errors": [{"code": "parity",
                          "message": "multiplicity 3 is impossible with 22 electrons"}],
              "warnings": [{"code": "nprocs",
                            "message": "nprocs 64 is more than this machine's 8 CPUs"}],
          },
          f"{result.document()}")
    check("the lines are one per finding then the summary with both Hessian counts",
          result.lines() == [
              "error: multiplicity 3 is impossible with 22 electrons",
              "warning: nprocs 64 is more than this machine's 8 CPUs",
              "1 error(s), 1 warning(s) · 5 atoms, 22 electrons, charge 0, multiplicity 1 "
              "· numerical Hessian seed about 15, final about 30 displaced gradients",
          ],
          f"{result.lines()}")

    unread = InputCheck(
        atoms=None, electrons=None, charge=None, mult=None, errors=[],
        warnings=[Finding("geometry_not_read",
                          "a %coords geometry is not read: the atom checks are skipped")])
    check("a check whose atoms were not read says so, with no Hessian counts",
          unread.lines() == [
              "warning: a %coords geometry is not read: the atom checks are skipped",
              "0 error(s), 1 warning(s) · atoms not read",
          ]
          and unread.document() == {
              "errors": [],
              "warnings": [{"code": "geometry_not_read",
                            "message": "a %coords geometry is not read: "
                                       "the atom checks are skipped"}],
          },
          f"{unread.lines()} {unread.document()}")


def test_finishing_a_written_draft():
    print("\na written draft is loaded, checked and queued for a live TUI in one call")
    import tempfile
    from orcamon.core import steer
    from orcamon.core.draft import (
        FocusIntent, finish_draft, load_written, write_draft, write_replace,
    )

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    source = ("! B97-3c Opt\n* xyz 0 1\n"
              + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F) + "*\n")

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as state:
            os.environ["XDG_STATE_HOME"] = state
            root = Path(tmp)
            (root / "f").mkdir()
            (root / "f" / "job.inp").write_text(source)
            job = Job(root / "f", "job", root)
            job.refresh(Liveness(None, "mtime"))
            pid = os.getpid()

            def loader(path):
                return load_written(path, root)

            def tui(watching):
                steer.write_json(steer.view_path(pid),
                                 {"pid": pid, "root": str(watching), "updated_unix_s": 1.0})

            draft = write_draft(job, F, root / "f_edit1", "f · latest")

            outcome = finish_draft(draft, loader, FocusIntent())
            check("with no TUI the draft is loaded and checked, nothing queued",
                  outcome.job.label == "f_edit1" and outcome.findings.errors == []
                  and outcome.findings.atoms == 5 and outcome.findings.electrons == 22
                  and outcome.queued is False and outcome.tui_pid is None
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            tui(root)
            outcome = finish_draft(draft, loader, FocusIntent())
            taken = steer.take_focus(pid)
            check("a TUI whose root holds the draft is queued its resolved input",
                  outcome.queued is True and outcome.tui_pid == pid and taken is not None
                  and taken["file"] == str((root / "f_edit1" / "job.inp").resolve())
                  and taken["atoms"] == [] and taken["group"] is None,
                  f"{outcome} {taken}")

            tui(root / "elsewhere")
            outcome = finish_draft(draft, loader, FocusIntent())
            check("a TUI whose root does not hold the draft is not queued",
                  outcome.queued is False and outcome.tui_pid is None
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            tui(root)
            outcome = finish_draft(draft, loader, None)
            check("intent none queues nothing even when the TUI watches the draft",
                  outcome.queued is False and not steer.focus_path(pid).exists(),
                  f"{outcome}")

            outcome = finish_draft(draft, loader, FocusIntent(atoms=(2, 4)))
            taken = steer.take_focus(pid)
            check("the picked atoms are carried into the request",
                  outcome.queued and taken is not None
                  and taken["atoms"] == [2, 4] and taken["group"] is None,
                  f"{outcome} {taken}")

            outcome = finish_draft(draft, loader, FocusIntent(group=(0, 1, 2)))
            taken = steer.take_focus(pid)
            check("the group is carried into the request",
                  outcome.queued and taken is not None
                  and taken["group"] == [0, 1, 2] and taken["atoms"] == [],
                  f"{outcome} {taken}")

            (root / "bad").mkdir()
            (root / "bad" / "job.inp").write_text("! B97-3c Opt\n* xyz 5 1\n"
                                                  + "".join(f"{el} {x} {y} {z}\n"
                                                            for el, x, y, z in F) + "*\n")
            bad_job = Job(root / "bad", "job", root)
            bad_job.refresh(Liveness(None, "mtime"))
            bad = write_draft(bad_job, F, root / "bad_edit1", "bad")
            outcome = finish_draft(bad, loader, FocusIntent())
            check("a draft with a check error returns its findings and keeps its files",
                  [f.code for f in outcome.findings.errors] == ["parity"]
                  and outcome.job.label == "bad_edit1"
                  and (root / "bad_edit1" / "job.inp").is_file(),
                  f"{outcome.findings}")
            steer.take_focus(pid)  # the bad draft queued one too; drain it

            replaced = write_replace(job, F, "f · replace")
            outcome = finish_draft(replaced, loader, None)
            check("a replaced seed is loaded and checked, and queues nothing",
                  outcome.job.label == "f" and outcome.findings.errors == []
                  and outcome.findings.atoms == 5 and outcome.queued is False
                  and not steer.focus_path(pid).exists(),
                  f"{outcome}")
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_a_followed_path_point_is_addressed():
    print("\na path point the pane follows is still addressed by its own flag")
    from orcamon.core import steer
    from orcamon.core.geometry import FileGeometry
    from orcamon.core.parser import GeometryPoint
    from orcamon.core.paths import PathPoint

    check("following a path still names the point the pane draws",
          steer.geometry_address(
              PathPoint(kind="irc", index=0, label="IRC TS", energy=None,
                        de_kj_mol=0.0, atoms=[]), True) == ["--point", "0"])
    check("following an optimization cycle has no address: the default is what is drawn",
          steer.geometry_address(GeometryPoint(scan_step=None, cycle=4), True) == [])
    check("a file geometry has nothing to address",
          steer.geometry_address(FileGeometry([], "input geometry"), False) == [])


def test_the_edit_bond_rule():
    print("\nthe edit bond rule drops hydrogen bonds and finds close H-H pairs")
    from orcamon.core.edit import bonded_pairs
    from orcamon.core.geometry import ATOMIC_NUMBERS

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    HH = [("H", 0.0, 0.0, 0.0), ("H", 0.9, 0.0, 0.0), ("H", 5.0, 0.0, 0.0),
          ("H", 6.1, 0.0, 0.0), ("O", 5.0, 1.39, 0.0), ("O", 6.1, 1.41, 0.0)]

    check("an atom and a hydrogen bond under 1.2 × their covalent radii, so a hydrogen bond is not one",
          bonded_pairs(F) == [(0, 1), (0, 2), (1, 3), (3, 4)], f"{bonded_pairs(F)}")
    check("two hydrogens closer than 1.0 Å are bonded, and an O-H at 1.39 Å is not",
          bonded_pairs(HH) == [(0, 1), (4, 5)], f"{bonded_pairs(HH)}")
    check("the atomic numbers run H through Rn in periodic-table order",
          ATOMIC_NUMBERS["H"] == 1 and ATOMIC_NUMBERS["C"] == 6
          and ATOMIC_NUMBERS["O"] == 8 and ATOMIC_NUMBERS["K"] == 19
          and ATOMIC_NUMBERS["Rn"] == 86 and len(ATOMIC_NUMBERS) == 86,
          f"{len(ATOMIC_NUMBERS)} elements")


def test_the_covalent_bond_rule():
    print("\nbonds come from the two covalent radii, and only from them (D2)")
    from orcamon.core.geometry import ATOMIC_NUMBERS, COVALENT_RADII, bonds

    check("the fixture bonds under 1.2 × the sum of the two covalent radii",
          bonds(SELECT_ATOMS) == [(0, 1), (0, 2), (0, 3), (1, 2), (3, 4), (3, 6),
                                  (4, 5), (7, 8), (7, 9)],
          f"{bonds(SELECT_ATOMS)}")
    check("an O-H at 1.6 Å is a hydrogen bond, not a bond: the O-H limit is 1.164 Å",
          bonds([("O", 0.0, 0.0, 0.0), ("H", 1.6, 0.0, 0.0)]) == [])
    check("a metal-ligand pair bonds: Fe-N at 2.0 Å is under 1.2 × (1.32 + 0.71)",
          bonds([("Fe", 0.0, 0.0, 0.0), ("N", 2.0, 0.0, 0.0)]) == [(0, 1)])
    check("an element outside the table takes part in no bond",
          bonds([("Xx", 0.0, 0.0, 0.0), ("C", 1.0, 0.0, 0.0)]) == [])
    check("two hydrogens bond at 0.74 Å (the H-H limit) but not at 0.75 Å",
          bonds([("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)]) == [(0, 1)]
          and bonds([("H", 0.0, 0.0, 0.0), ("H", 0.75, 0.0, 0.0)]) == [])
    check("the radii table covers the periodic table, with Cordero's values",
          set(COVALENT_RADII) == set(ATOMIC_NUMBERS)
          and COVALENT_RADII["C"] == 0.76 and COVALENT_RADII["H"] == 0.31
          and COVALENT_RADII["Fe"] == 1.32 and COVALENT_RADII["Cs"] == 2.44)


def test_atom_ranges_read_and_write():
    print("\nthe selection core reads and writes ORCA's atom ranges")
    from orcamon.core.selection import (SelectionError, cli_ranges, format_ranges,
                                        orca_ranges, parse_ranges)

    def message(call):
        try:
            call()
        except ValueError as error:
            return str(error)
        return None

    check("a range error is a ValueError, the CLI's UsageError source",
          issubclass(SelectionError, ValueError))
    check("a run of two or more consecutive numbers is written as a:b",
          format_ranges([0, 1, 2, 3, 5, 7, 8, 9]) == "0:3 5 7:9"
          and format_ranges([4, 5]) == "4:5" and format_ranges([]) == "")
    check("ORCA wraps the ranges in braces; the CLI joins them with commas",
          orca_ranges({9, 0, 1}) == "{0:1 9}" and cli_ranges([0, 1, 2, 5]) == "0:2,5")
    check("braces, commas and whitespace all separate the same tokens",
          parse_ranges("{0:3 5}", 10) == parse_ranges("0:3,5", 10)
          == frozenset({0, 1, 2, 3, 5}))
    check("a backwards range reads the same as its forward form",
          parse_ranges("3:1", 10) == frozenset({1, 2, 3}))
    check("an atom past the end of the geometry is refused by number",
          message(lambda: parse_ranges("0:12", 10))
          == "atom 10 is out of range: the geometry has 10 atoms (0-9)")
    check("a word that is neither an atom nor a range names itself",
          message(lambda: parse_ranges("1 x", 10)) == "not an atom number or range: 'x'")
    check("a spec that names nothing says so",
          message(lambda: parse_ranges(" ", 10)) == "no atoms given")


def test_selection_walks_the_bond_graph():
    print("\nthe selection core walks the bond graph in both directions")
    from orcamon.core.geometry import bonds
    from orcamon.core.selection import (SelectionError, adjacency, grow, hydrogens,
                                        invert, molecule, shrink, side, within,
                                        within_molecules)

    def message(call):
        try:
            call()
        except SelectionError as error:
            return str(error)
        return None

    adj = adjacency(10, bonds(SELECT_ATOMS))
    check("adjacency lists every bond from both ends, ascending",
          adj == [[1, 2, 3], [0, 2], [0, 1], [0, 4, 6], [3, 5], [4], [3],
                  [8, 9], [7], [7]], f"{adj}")

    check("a molecule is every atom reachable from any selected one",
          molecule(adj, {5}) == frozenset(range(7))
          and molecule(adj, {8}) == frozenset({7, 8, 9})
          and molecule(adj, ()) == frozenset())
    sel = frozenset({4})
    check("grow adds each atom's neighbours once per step and leaves its input alone",
          grow(adj, sel) == frozenset({3, 4, 5})
          and grow(adj, sel, 2) == frozenset({0, 3, 4, 5, 6}) and sel == frozenset({4}))
    check("shrink drops the atoms with a neighbour outside the set",
          shrink(adj, frozenset({0, 3, 4, 5, 6})) == frozenset({3, 4, 5, 6}))

    check("a bond's side is what j reaches from it once the bond is gone",
          side(SELECT_ATOMS, adj, 0, 3) == frozenset({3, 4, 5, 6})
          and side(SELECT_ATOMS, adj, 3, 0) == frozenset({0, 1, 2}))
    check("a bond in a ring has no side to take",
          message(lambda: side(SELECT_ATOMS, adj, 0, 1)) == "the bond 0-1 is in a ring")
    check("a side needs a bond, and the refusal names the distance",
          message(lambda: side(SELECT_ATOMS, adj, 0, 4))
          == "atoms 0 and 4 are not bonded: 2.36 Å apart")

    check("hydrogens adds the H atoms bonded to the selection",
          hydrogens(SELECT_ATOMS, adj, {3, 4}) == frozenset({3, 4, 5, 6}))
    check("within R takes every atom at most R from a selected atom",
          within(SELECT_ATOMS, {7}, 3.6) == frozenset({1, 7, 8, 9}))
    check("within_molecules then takes the whole molecules that were touched",
          within_molecules(SELECT_ATOMS, adj, {7}, 3.6) == frozenset(range(10)))
    check("invert is every atom the geometry has that the set does not",
          invert(10, {7, 8, 9}) == frozenset(range(7)))

    cut = adjacency(10, bonds(SELECT_ATOMS), cut=[(3, 0)])
    check("a cut bond removes the pair from both neighbour lists",
          molecule(cut, {5}) == frozenset({3, 4, 5, 6}))


def test_selection_rings_and_cuts():
    print("\nthe selection core names rings, cut bonds and what a group holds (D8, D9)")
    from orcamon.core.geometry import bonds
    from orcamon.core.selection import (NON_METALS, SelectionError, adjacency,
                                        clean_cuts, cuts, electrons, formula,
                                        is_metal, pieces, ring_bonds, ring_system,
                                        smallest_ring)

    def message(call):
        try:
            call()
        except SelectionError as error:
            return str(error)
        return None

    def cut_rows(found):
        return [(c.inside, c.outside, round(c.distance, 3), c.reasons) for c in found]

    adj = adjacency(10, bonds(SELECT_ATOMS))

    check("D8's non-metals are the 24 the plan lists; every other table element is a metal",
          len(NON_METALS) == 24 and "S" in NON_METALS and "Fe" not in NON_METALS
          and is_metal("Fe") and not is_metal("Xx"))
    check("a ring bond is a bond that is not a bridge",
          ring_bonds(adj) == {(0, 1), (0, 2), (1, 2)}, f"{sorted(ring_bonds(adj))}")
    check("the smallest ring through an atom is the first shortest cycle found",
          smallest_ring(adj, 0) == frozenset({0, 1, 2})
          and smallest_ring(adj, 1) == frozenset({0, 1, 2}))
    check("a ring system is every atom reachable through ring bonds alone",
          ring_system(adj, 1) == frozenset({0, 1, 2}))
    check("an atom in no ring is refused by number, for both ring walks",
          message(lambda: smallest_ring(adj, 3)) == "atom 3 is in no ring"
          and message(lambda: ring_system(adj, 3)) == "atom 3 is in no ring")

    found = cuts(SELECT_ATOMS, adj, {0, 1, 2})
    check("a group whose one cut is clean keeps it",
          cut_rows(found) == [(0, 3, 1.5, ())] and found[0].clean
          and not found[0].reasons, f"{cut_rows(found)}")
    check("a cut into a ring carries D8's reasons in D8's order",
          cut_rows(cuts(SELECT_ATOMS, adj, {0, 3}))
          == [(0, 1, 1.5, ("ring",)), (0, 2, 1.501, ("ring",)),
              (3, 4, 1.82, ("not_cc",)), (3, 6, 1.118, ("hydrogen",))])
    check("a cut to a sulfur and a cut to a hydrogen are named too",
          cut_rows(cuts(SELECT_ATOMS, adj, {0, 1, 2, 3}))
          == [(3, 4, 1.82, ("not_cc",)), (3, 6, 1.118, ("hydrogen",))])
    check("clean_cuts grows until every cut bond is clean",
          clean_cuts(SELECT_ATOMS, adj, {0, 1, 2, 3}) == frozenset(range(7))
          and clean_cuts(SELECT_ATOMS, adj, {0, 1, 2}) == frozenset({0, 1, 2}))

    B = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 1.5, 1.5, 0.0),
         ("C", 0.0, 1.5, 0.0), ("C", 3.0, 0.0, 0.0), ("C", 3.0, 1.5, 0.0),
         ("C", -1.5, 0.0, 0.0)]
    badj = adjacency(7, bonds(B))
    check("two fused squares: the smallest ring is one square, the ring system both",
          smallest_ring(badj, 0) == frozenset({0, 1, 2, 3})
          and ring_system(badj, 0) == frozenset({0, 1, 2, 3, 4, 5}))
    check("the tail bond is the only bridge of the fused squares",
          ring_bonds(badj) == {(0, 1), (0, 3), (1, 2), (1, 4), (2, 3), (2, 5), (4, 5)},
          f"{sorted(ring_bonds(badj))}")

    two = [("C", 0.0, 0.0, 0.0), ("C", 1.34, 0.0, 0.0)]
    check("a C-C cut under 1.45 Å is short: a double or aromatic bond",
          cut_rows(cuts(two, adjacency(2, bonds(two)), {0}))
          == [(0, 1, 1.34, ("short",))])
    metal = [("Fe", 0.0, 0.0, 0.0), ("N", 2.0, 0.0, 0.0)]
    check("a metal end makes a cut unclean whatever the other end is",
          cut_rows(cuts(metal, adjacency(2, bonds(metal)), {1}))
          == [(1, 0, 2.0, ("metal",))])

    check("formula is Hill order, a count of one is unwritten, empty for none",
          formula(SELECT_ATOMS, range(7)) == "C4H2S"
          and formula(SELECT_ATOMS, {7, 8, 9}) == "H2O"
          and formula(SELECT_ATOMS, {0, 1, 2, 3}) == "C4"
          and formula(SELECT_ATOMS, ()) == "")
    check("electrons adds the neutral atoms and one cap per cut bond",
          electrons(SELECT_ATOMS, {0, 1, 2}, 1) == 19
          and electrons(SELECT_ATOMS, {0, 1, 2, 3}, 2) == 26
          and electrons(SELECT_ATOMS, {7, 8, 9}, 0) == 10
          and electrons([("Xx", 0.0, 0.0, 0.0)], {0}, 0) is None)
    check("pieces counts the connected components the selected atoms make",
          pieces(adj, {0, 1, 2, 7}) == 2 and pieces(adj, ()) == 0)

    chain = [("C", 1.5 * k, 0.0, 0.0) for k in range(2000)]
    try:
        chain_rings = ring_bonds(adjacency(len(chain), bonds(chain)))
    except RecursionError:
        chain_rings = None
    check("a 2000-atom chain has no ring and the bridge search does not recurse",
          chain_rings == set())


def test_a_macrocycle_bond_is_not_a_ring_cut():
    print("\na cut is a ring cut only when the ring through it is small (D2)")
    import math

    from orcamon.core.geometry import bonds
    from orcamon.core.selection import (SMALL_RING, adjacency, clean_cuts, cuts,
                                        small_ring)

    def ngon(n):
        radius = 1.5 / (2 * math.sin(math.pi / n))
        return [("C", radius * math.cos(2 * math.pi * k / n),
                 radius * math.sin(2 * math.pi * k / n), 0.0) for k in range(n)]

    def rows(found):
        return [(c.inside, c.outside, c.reasons) for c in found]

    adj6, adj8 = adjacency(6, bonds(ngon(6))), adjacency(8, bonds(ngon(8)))
    n9, n12 = ngon(9), ngon(12)
    adj9, adj12 = adjacency(9, bonds(n9)), adjacency(12, bonds(n12))

    check("the small-ring limit is the eight atoms D2 names",
          SMALL_RING == 8)
    check("the smallest ring through the bond is the whole ring up to eight atoms",
          small_ring(adj6, 0, 1) == frozenset(range(6))
          and small_ring(adj8, 0, 1) == frozenset(range(8))
          and small_ring(adj9, 0, 1) is None
          and small_ring(adj12, 0, 1) is None)

    macro = cuts(n12, adj12, {0})
    check("a macrocycle's backbone bond is not a ring cut",
          rows(macro) == [(0, 1, ()), (0, 11, ())]
          and all(abs(c.distance - 1.5) < 1e-9 for c in macro)
          and all(c.clean for c in macro), f"{rows(macro)}")
    check("an eight-membered ring is a ring cut, a nine-membered one is not",
          rows(cuts(ngon(8), adj8, {0})) == [(0, 1, ("ring",)), (0, 7, ("ring",))]
          and rows(cuts(n9, adj9, {0})) == [(0, 1, ()), (0, 8, ())])

    pendant = ngon(6) + [("C", 3.0, 0.0, 0.0)]
    padj = adjacency(7, bonds(pendant))
    check("the hexagon-plus-pendant fixture has the seven bonds of the plan",
          bonds(pendant) == [(0, 1), (0, 5), (0, 6), (1, 2), (2, 3), (3, 4), (4, 5)],
          f"{bonds(pendant)}")
    check("clean_cuts takes the small ring through a cut, not the whole macrocycle",
          clean_cuts(pendant, padj, {0}) == frozenset(range(6))
          and clean_cuts(n12, adj12, {0}) == frozenset({0}),
          f"{sorted(clean_cuts(pendant, padj, {0}))} "
          f"{sorted(clean_cuts(n12, adj12, {0}))}")


def test_named_selections_are_kept_per_job():
    print("\nnamed selections live under the state directory, per job (D4)")
    import tempfile
    from orcamon.core import named

    saved = os.environ.get("XDG_STATE_HOME")
    try:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as job_dir:
            os.environ["XDG_STATE_HOME"] = tmp
            key = named.job_key(Path(job_dir), "job")
            path = named.store_path(key)

            check("the first save of a name is not a replacement, the second is",
                  named.save(key, "guest", {7, 8, 9}, SELECT_ATOMS) is False
                  and named.save(key, "guest", {7, 8, 9}, SELECT_ATOMS) is True)

            store = named.load_all(key)
            guest = store.get("guest")
            check("a selection round-trips with its atoms ascending and its geometry's shape",
                  guest is not None and guest.atoms == (7, 8, 9) and guest.n_atoms == 10
                  and guest.fingerprint == named.fingerprint(SELECT_ATOMS))
            check("the store is one file under $XDG_STATE_HOME/orcamon/selections",
                  path.parent == Path(tmp) / "orcamon" / "selections"
                  and path.suffix == ".json" and path.exists(), f"{path}")
            check("nothing is written into the job the key names",
                  os.listdir(job_dir) == [], f"{os.listdir(job_dir)}")
            check("another job's key sees no selections",
                  named.load_all(named.job_key(Path(job_dir), "other")) == {})

            changed = list(SELECT_ATOMS)
            changed[4] = ("O", -1.5, -1.82, 0.0)
            check("a selection is stale on another atom count and on other elements",
                  guest is not None
                  and named.stale(guest, SELECT_ATOMS) is None
                  and named.stale(guest, SELECT_ATOMS[:9])
                  == "saved for a geometry of 10 atoms; this one has 9"
                  and named.stale(guest, changed)
                  == "saved for a geometry with other elements")

            def message(call):
                try:
                    call()
                except ValueError as error:
                    return str(error)
                return None

            check("a name with a space and an empty selection are refused, by message",
                  message(lambda: named.save(key, "bad name", {0}, SELECT_ATOMS))
                  == "not a selection name: 'bad name' (letters, digits, _ . -, at most 40)"
                  and message(lambda: named.save(key, "x", frozenset(), SELECT_ATOMS))
                  == "nothing selected: nothing to save")

            check("deleting names the selection once, then says it is not there",
                  named.delete(key, "guest") is True and named.delete(key, "guest") is False)

            path.write_text('{"schema": 2, "selections": {}}')
            check("a store of another schema reads as nothing", named.load_all(key) == {})
            path.write_text('{"schema": 1, "selections": {"good": {"atoms": [1],'
                            ' "n_atoms": 2, "fingerprint": "abc", "saved_unix_s": 1.0},'
                            ' "bad": 1}}')
            found = named.load_all(key)
            check("a malformed entry is skipped, not the whole store",
                  list(found) == ["good"] and found["good"].atoms == (1,))

            path.write_text("not json")
            check("a store that is not JSON reads as nothing", named.load_all(key) == {})
    finally:
        if saved is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = saved


def test_edits_move_one_side_and_report_contacts():
    print("\nan edit moves one side rigidly and reports the contacts it makes")
    from orcamon.core.edit import (EditError, bond_changes, rotate_bond,
                                   set_dihedral, set_distance)
    from orcamon.core.geometry import measure

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    G = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 2.1, 1.2, 0.0),
         ("O", 2.1, -1.9, 0.0), ("H", -0.5, 0.9, 0.0), ("H", -0.5, -0.9, 0.0)]
    RING = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    ninety = rotate_bond(F, 0, 1, 90.0)
    check("rotate_bond turns the smaller side and names both sides",
          ninety.moved == [0, 2] and ninety.fixed == 1 and ninety.mover == 0
          and ninety.fixed_side == 3
          and coord(ninety.atoms, 2) == ("H", -0.5, 0.0, -1.0)
          and [coord(ninety.atoms, k) for k in (0, 1, 3, 4)]
          == [coord(F, k) for k in (0, 1, 3, 4)])

    turned = rotate_bond(F, 0, 1, 90.0, move=1)
    check("every dihedral across the bond grows by the angle, whichever side moves",
          round(measure(F, [2, 0, 1, 3])[1], 6) == 0.0
          and round(measure(ninety.atoms, [2, 0, 1, 3])[1], 6) == 90.0
          and turned.moved == [1, 3, 4]
          and coord(turned.atoms, 3) == ("O", 2.0, 0.0, 1.0)
          and coord(turned.atoms, 4) == ("H", 2.0, -1.0, 1.0)
          and round(measure(turned.atoms, [2, 0, 1, 3])[1], 6) == 90.0)

    check("a rotation that forms no bond still reports the closest new contact",
          ninety.new_bonds == [] and contact(ninety) == (2.8723, 2, 3))

    torsion = set_dihedral(F, 2, 0, 1, 3, -60.0)
    check("set_dihedral turns the bond by the difference to its target",
          torsion.moved == [0, 2] and round(torsion.before, 6) == 0.0
          and round(torsion.after, 6) == -60.0
          and coord(torsion.atoms, 2) == ("H", -0.5, 0.5, 0.866025))

    stretched = set_distance(F, 0, 1, 2.0)
    check("set_distance slides one side along the line between the atoms",
          stretched.moved == [0, 2] and round(stretched.before, 6) == 1.5
          and round(stretched.after, 6) == 2.0
          and coord(stretched.atoms, 0) == ("C", -0.5, 0.0, 0.0)
          and coord(stretched.atoms, 2) == ("H", -1.0, 1.0, 0.0))

    flipped = rotate_bond(F, 1, 3, 180.0)
    check("a half turn about the other bond moves only its far side",
          flipped.moved == [3, 4] and coord(flipped.atoms, 4) == ("H", 2.0, 1.0, -1.0)
          and contact(flipped) == (2.4495, 0, 4))

    g_flipped = rotate_bond(G, 0, 1, 180.0)
    check("a rotation that forms a bond says which, and where the sides nearly touch",
          g_flipped.moved == [1, 2] and coord(g_flipped.atoms, 2) == ("O", 2.1, -1.2, 0.0)
          and [(a, b, round(d, 4)) for a, b, d in g_flipped.new_bonds] == [(2, 3, 0.7)]
          and contact(g_flipped) == (0.7, 2, 3))

    g_quarter = rotate_bond(G, 0, 1, 90.0)
    check("a quarter turn of the same bond forms nothing and misses further out",
          coord(g_quarter.atoms, 2) == ("O", 2.1, 0.0, 1.2)
          and g_quarter.new_bonds == []
          and contact(g_quarter) == (2.2472, 2, 3))

    pulled = set_distance(G, 2, 3, 2.5)
    check("a distance across separate fragments pulls one of them along the line",
          pulled.moved == [3] and round(pulled.before, 6) == 3.1
          and round(pulled.after, 6) == 2.5
          and coord(pulled.atoms, 3) == ("O", 2.1, -1.3, 0.0)
          and [(a, b, round(d, 4)) for a, b, d in pulled.new_bonds] == [(1, 3, 1.4318)]
          and pulled.closest is None)

    calls = [lambda: rotate_bond(F, 0, 3, 10),
             lambda: rotate_bond(F, 0, 1, 10, move=4),
             lambda: set_dihedral(F, 3, 0, 1, 2, 10),
             lambda: set_distance(F, 2, 3, 2.0),
             lambda: set_distance(F, 0, 1, 0),
             lambda: rotate_bond(RING, 0, 1, 10)]
    expected = ["atoms 0 and 3 are not bonded: 2.24 Å apart",
                "--move takes 0 or 1, the atoms of the edited bond",
                "atoms 3 and 2 must lie on opposite sides of the bond 0-1",
                "atoms 2 and 3 are 2.50 Å apart in one connected fragment: moving either would bend it",
                "a distance must be positive",
                "the bond 0-1 is in a ring: both sides stay connected, so neither can move alone"]
    messages = []
    for call in calls:
        try:
            call()
        except EditError as error:
            messages.append(str(error))
        else:
            messages.append(None)
    check("an impossible edit is refused with the reason",
          messages == expected, f"{messages}")

    formed, broken, bonds_after = bond_changes(G, g_flipped.atoms)
    check("bond_changes names the bond a change formed with both distances",
          [(a, b, round(d0, 4), round(d1, 4)) for a, b, d0, d1 in formed]
          == [(2, 3, 3.1, 0.7)]
          and broken == [] and bonds_after == 5)


def test_set_angle_turns_one_arm():
    print("\nset_angle turns one arm about the vertex and keeps every bond length")
    from orcamon.core.edit import (EditError, selection_problem, set_angle, set_dihedral,
                                   set_distance, set_text, set_value)
    from orcamon.core.geometry import measure

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    RING = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0)]
    RING2 = RING + [("H", 2.0, -0.9, 0.0)]
    LINE = [("C", 0.0, 0.0, 0.0), ("C", 1.2, 0.0, 0.0), ("H", 2.2, 0.0, 0.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    def message(call):
        try:
            call()
        except EditError as error:
            return str(error)
        return None

    wide = set_angle(F, 0, 1, 3, 90.0)
    check("set_angle turns C's arm when the two arms tie, naming both sides",
          wide.moved == [3, 4] and wide.fixed == 0 and wide.mover == 3
          and wide.fixed_side == 2
          and round(wide.before, 6) == 116.565051
          and round(wide.after, 6) == 90.0)

    check("the moving arm turns rigidly and the fixed atoms stay put",
          coord(wide.atoms, 3) == ("O", 1.5, 1.118034, 0.0)
          and coord(wide.atoms, 4) == ("H", 1.5, 1.118034, 1.0)
          and [coord(wide.atoms, k) for k in (0, 1, 2)]
          == [coord(F, k) for k in (0, 1, 2)])

    check("the arm's bond lengths are kept and the new contacts reported",
          round(measure(wide.atoms, [1, 3])[1], 6) == 1.118034
          and round(measure(wide.atoms, [3, 4])[1], 6) == 1.0
          and wide.new_bonds == [] and contact(wide) == (2.0035, 2, 3))

    moved_a = set_angle(F, 0, 1, 3, 90.0, move=0)
    check("move=0 turns A's arm instead, by the same angle",
          moved_a.moved == [0, 2]
          and coord(moved_a.atoms, 0) == ("C", 0.158359, 0.67082, 0.0)
          and coord(moved_a.atoms, 2) == ("H", 0.158359, 1.788854, 0.0)
          and round(moved_a.after, 6) == 90.0
          and contact(moved_a) == (2.0035, 2, 3))

    check("a vertex not bonded to an outer atom is refused with the bond angle when one exists",
          message(lambda: set_angle(F, 3, 1, 4, 100.0))
          == "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); "
             "the bond angle of these atoms is 1-3-4, now 90.0°")

    check("the hint is left out when the three atoms hold no bond angle",
          message(lambda: set_angle(F, 0, 1, 4, 100.0))
          == "the angle 0-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å)")

    ring_arm = set_angle(RING2, 0, 1, 3, 100.0)
    check("an arm whose bond is in a ring stays put and the other moves alone",
          ring_arm.moved == [3] and ring_arm.fixed_side is None
          and round(ring_arm.after, 6) == 100.0
          and message(lambda: set_angle(RING2, 0, 1, 3, 100.0, move=0))
          == "the bond 1-0 is in a ring: both sides stay connected, so neither can move alone")

    check("both arms in a ring is refused",
          message(lambda: set_angle(RING, 0, 1, 2, 70.0))
          == "the bonds 1-0 and 1-2 are both in a ring: neither arm can move alone")

    check("three atoms in a line have no plane to turn in",
          message(lambda: set_angle(LINE, 0, 1, 2, 120.0))
          == "the angle 0-1-2 is 180.0°: its atoms are in a line, "
             "so the plane to turn in is undefined")

    check("a target outside (0, 180) or a foreign move atom is refused",
          message(lambda: set_angle(F, 0, 1, 3, 180.0))
          == "an angle must lie strictly between 0 and 180 degrees"
          and message(lambda: set_angle(F, 0, 1, 3, 0.0))
          == "an angle must lie strictly between 0 and 180 degrees"
          and message(lambda: set_angle(F, 0, 1, 3, 90.0, move=2))
          == "--move takes 0 or 3, the outer atoms of the angle")

    check("set_value dispatches on the count to distance, angle and dihedral",
          set_value(F, (0, 1), 2.0).atoms == set_distance(F, 0, 1, 2.0).atoms
          and set_value(F, (0, 1, 3), 90.0).atoms == set_angle(F, 0, 1, 3, 90.0).atoms
          and round(set_value(F, (2, 0, 1, 3), -60.0).after, 6) == -60.0
          and message(lambda: set_value(F, (0,), 1.0))
          == "pick 2, 3 or 4 atoms: a distance, an angle or a dihedral")

    check("selection_problem names what set_value would refuse and nothing else",
          selection_problem(F, (3, 1, 4))
          == "the angle 3-1-4 is not a bond angle: 1 is not bonded to 4 (1.50 Å); "
             "the bond angle of these atoms is 1-3-4, now 90.0°"
          and selection_problem(F, (0, 1, 3)) is None
          and selection_problem(F, (2, 4))
          == "atoms 2 and 4 are 2.69 Å apart in one connected fragment: "
             "moving either would bend it"
          and selection_problem(F, (0,)) is None
          and selection_problem(F, (0, 99)) is None)

    check("set_text names the edit, its target and the value it started from",
          set_text((0, 1, 3), set_angle(F, 0, 1, 3, 90.0))
          == "set angle 0-1-3 to 90.0° (was 116.6°)"
          and set_text((0, 1), set_distance(F, 0, 1, 2.0))
          == "set distance 0-1 to 2.000 Å (was 1.500 Å)"
          and set_text((2, 0, 1, 3), set_dihedral(F, 2, 0, 1, 3, -60.0))
          == "set dihedral 2-0-1-3 to -60.0° (was 0.0°)")


def test_an_angle_edit_reports_near_misses():
    print("\nan angle edit reports near misses beyond the pairs it already holds (D11)")
    import math

    from orcamon.core.edit import rotate_bond, set_angle

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 6), round(y, 6), round(z, 6)

    def contact(result):
        if result.closest is None:
            return None
        distance, a, b = result.closest
        return round(distance, 4), a, b

    one_atom = set_angle(F, 1, 3, 4, 120.0)
    check("a one-atom arm now reports the near miss that touching the vertex hid",
          one_atom.moved == [4]
          and coord(one_atom.atoms, 4) == ("H", 2.223607, 1.447214, 0.866025)
          and contact(one_atom) == (2.7909, 0, 4))

    wide = set_angle(F, 0, 1, 3, 90.0)
    check("an angle skips its 1-2 and 1-3 pairs; a rotation keeps today's rule",
          round(math.dist(wide.atoms[1][1:], wide.atoms[4][1:]), 4) == 1.5
          and round(math.dist(wide.atoms[0][1:], wide.atoms[3][1:]), 4) == 1.8708
          and contact(wide) == (2.0035, 2, 3)
          and contact(rotate_bond(F, 0, 1, 90.0)) == (2.8723, 2, 3))


def test_an_edit_reuses_the_bonds_it_starts_from():
    print("\nan edit asks once for the bonds of the geometry it starts from (D12)")

    from orcamon.core import edit
    from orcamon.core.edit import set_value

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    calls = []
    real_bonded_pairs = edit.bonded_pairs
    saved_cache = edit._PAIRS

    def counted(atoms):
        calls.append(atoms)
        return real_bonded_pairs(atoms)

    edit.bonded_pairs = counted
    edit._PAIRS = (None, [])
    try:
        set_value(F, (0, 1, 3), 90.0)
        set_value(F, (0, 1, 3), 90.0)
    finally:
        edit.bonded_pairs = real_bonded_pairs
        edit._PAIRS = saved_cache

    check("two set_values on the same list search its bonds once, plus once per new geometry",
          len(calls) == 3, f"{len(calls)} calls")


def test_a_group_moves_rigidly():
    print("\na group moves rigidly away from the reference atoms (D1-D3)")
    import math

    from orcamon.core.edit import move_group, move_text

    def coord(atoms, index):
        element, x, y, z = atoms[index]
        return element, round(x, 9), round(y, 9), round(z, 9)

    def message(call):
        try:
            call()
        except ValueError as error:
            return str(error)
        return None

    before = [tuple(atom) for atom in MOVE_ATOMS]
    move = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=1.0)
    check("a distance move shifts only the group, along the reference->group line",
          coord(move.atoms, 2) == ("O", 5.0, 0.0, 0.0)
          and [tuple(move.atoms[k]) for k in (0, 1, 5)]
          == [before[k] for k in (0, 1, 5)]
          and all(abs(a - b) < 1e-9 for a, b in zip(move.direction, (1.0, 0.0, 0.0)))
          and move.moved == [2, 3, 4] and move.distance == 1.0
          and move.new_bonds == [] and move.passed == []
          and round(move.closest[0], 4) == 2.0427
          and move.closest[1:] in ((3, 5), (4, 5)))
    check("the input list is unchanged", [tuple(atom) for atom in MOVE_ATOMS] == before)

    back = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=-1.0)
    check("a negative distance moves toward the reference and names the bond it forms",
          len(back.new_bonds) == 1
          and [(a, b, round(d, 9)) for a, b, d in back.new_bonds] == [(1, 2, 1.5)])

    clear = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=2.8)
    check("until-clear finds the first clear placement and names what it passed",
          round(clear.distance, 6) == 6.3 and clear.passed == [5]
          and abs(math.dist(clear.atoms[2][1:], clear.atoms[5][1:]) - 2.8) < 1e-9)

    wider = move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=3.0)
    check("a wider clear distance moves further and passes the same atom",
          round(wider.distance, 6) == 6.5 and wider.passed == [5])

    check("a group already clear need not move",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=2.5))
          == "nothing is closer than 2.50 Å to the group already: it need not move")

    check("a group bonded to the rest is refused with the bond it would stretch",
          message(lambda: move_group(MOVE_ATOMS, {2, 3}, {0, 1}, distance=1.0))
          == "the group is bonded to the rest: 2 O-4 H 0.96 Å; a rigid move would stretch it "
             "(select the whole molecule, or move a group that is not bonded)")

    check("an atom in both the group and the reference is refused",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {1, 2}, distance=1.0))
          == "atom 2 is in both the group and the reference")

    centred = [("C", -2.0, 0.0, 0.0), ("C", 2.0, 0.0, 0.0), ("He", 0.0, 0.0, 0.0)]
    check("centres on top of each other give no direction",
          message(lambda: move_group(centred, {2}, {0, 1}, distance=1.0))
          == "the group's centre is 0.00 Å from the reference's centre, too close to give "
             "a direction: choose reference atoms off to one side (for a guest in a cavity, "
             "the far rim's atoms)")

    check("an empty group or reference, a zero amount and an out-of-range atom are refused",
          message(lambda: move_group(MOVE_ATOMS, set(), {0, 1}, distance=1.0))
          == "the group is empty"
          and message(lambda: move_group(MOVE_ATOMS, {2}, set(), distance=1.0))
          == "no reference atoms to move away from"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=0.0))
          == "a move of 0 Å changes nothing"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, until_clear=0.0))
          == "--until-clear needs a distance above 0 Å"
          and message(lambda: move_group(MOVE_ATOMS, {2, 6}, {0, 1}, distance=1.0))
          == "atom 6 is out of range: the geometry has 6 atoms (0-5)"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 9}, distance=1.0))
          == "atom 9 is out of range: the geometry has 6 atoms (0-5)")

    check("move_text names the group, the amount and the reference",
          move_text({2, 3, 4}, {0, 1}, move)
          == "move 3 atoms (2:4) +1.00 Å away from 0:1")

    check("a missing or doubled amount is refused before anything else",
          message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}))
          == "give exactly one of distance and until_clear"
          and message(lambda: move_group(MOVE_ATOMS, {2, 3, 4}, {0, 1}, distance=1.0,
                                         until_clear=2.0))
          == "give exactly one of distance and until_clear")


def test_a_draft_is_a_new_job_beside_the_old():
    print("\na draft is a new job directory beside the source, and never in it")
    import tempfile

    from orcamon.core.draft import (Draft, DraftError, default_draft_dir, write_draft,
                                    xyz_text)
    from orcamon.core.edit import set_angle
    from orcamon.core.geometry import read_xyz

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    atoms = set_angle(F, 0, 1, 3, 90.0).atoms
    note = "f · input geometry · set angle 0-1-3 to 90.0° (was 116.6°)"
    source = ("! B97-3c Opt\n* xyz 0 1\n"
              + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F) + "*\n")

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "f").mkdir()
        (root / "f" / "job.inp").write_text(source)
        job = Job(root / "f", "job", root)
        job.refresh(Liveness(None, "mtime"))

        draft = write_draft(job, atoms, root / "f_edit1", note)
        check("write_draft returns the new job's paths and no warnings",
              draft == Draft(root / "f_edit1", root / "f_edit1" / "job.inp",
                             root / "f_edit1" / "job.xyz", []),
              f"{draft}")

        check("the draft input is the source with a note line and an xyzfile line",
              draft.input.read_text()
              == f"# orcamon draft: {note}\n! B97-3c Opt\n* xyzfile 0 1 job.xyz\n",
              repr(draft.input.read_text()))

        xyz = read_xyz(draft.geometry)
        check("the draft XYZ holds the edited geometry under the note",
              draft.geometry.read_text().splitlines()[0] == "5"
              and draft.geometry.read_text().splitlines()[1] == note
              and (xyz[3][0],) + tuple(round(v, 6) for v in xyz[3][1:])
              == ("O", 1.5, 1.118034, 0.0),
              f"{xyz}")

        (root / "s").mkdir()
        (root / "s" / "job.inp").write_text(
            "! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n* xyzfile -1 2 start.xyz\n")
        (root / "s" / "start.xyz").write_text(xyz_text(F, "start"))
        (root / "s" / "guess.gbw").write_bytes(b"x")
        job_s = Job(root / "s", "job", root)
        job_s.refresh(Liveness(None, "mtime"))
        written_s = write_draft(job_s, F, root / "s_edit1", "n")
        check("a * xyzfile source keeps everything but its geometry line, and names the file left behind",
              written_s.input.read_text()
              == "# orcamon draft: n\n! B97-3c OptTS Freq\n%moinp \"guess.gbw\"\n"
                 "* xyzfile -1 2 job.xyz\n"
              and written_s.warnings == ["the input names guess.gbw, which is beside "
                                         "the source input and not in the draft"],
              f"{written_s.input.read_text()!r} {written_s.warnings}")

        before = (root / "f_edit1" / "job.inp").read_text()
        check("an existing draft directory is refused and its input left alone",
              message(lambda: write_draft(job, atoms, root / "f_edit1", note))
              == f"{root / 'f_edit1'} exists: a draft never goes into an existing directory"
              and (root / "f_edit1" / "job.inp").read_text() == before,
              f"{(root / 'f_edit1')}")

        check("a missing parent directory is refused and nothing is created",
              message(lambda: write_draft(job, atoms, root / "nope" / "x", note))
              == f"{root / 'nope'} does not exist: a draft directory is made in an existing one"
              and not (root / "nope").exists(),
              f"{root / 'nope'}")

        (root / "i").mkdir()
        (root / "i" / "job.inp").write_text("! B97-3c\n* int 0 1\nC 0 0 0 0 0 0\n*\n")
        job_i = Job(root / "i", "job", root)
        job_i.refresh(Liveness(None, "mtime"))
        check("an int geometry is refused by name and no directory is made",
              message(lambda: write_draft(job_i, F, root / "i_edit1", note))
              == "the input's geometry is `* int`: a draft replaces only "
                 "`* xyz` and `* xyzfile`"
              and not (root / "i_edit1").exists(),
              f"{root / 'i_edit1'}")

        check("a partial geometry cannot stand in for the whole system",
              message(lambda: write_draft(job, atoms[:2], root / "f_two", note))
              == "the geometry has 2 atoms but the system has 5: "
                 "a draft needs the whole system's geometry"
              and not (root / "f_two").exists(),
              f"{root / 'f_two'}")

        (root / "a" / "ts").mkdir(parents=True)
        first = default_draft_dir(root / "a" / "ts", root)
        (root / "a" / "ts_edit1").mkdir()
        second = default_draft_dir(root / "a" / "ts", root)
        check("the default draft directory is the first free _editN beside the job",
              first == root / "a" / "ts_edit1" and second == root / "a" / "ts_edit2"
              and default_draft_dir(root, root) == root / "edit1",
              f"{first} {second}")

        check("the source directory and its input are untouched",
              sorted(os.listdir(root / "f")) == ["job.inp"]
              and (root / "f" / "job.inp").read_text() == source,
              f"{sorted(os.listdir(root / 'f'))}")


def test_a_draft_takes_new_keywords():
    print("\na draft's keywords replace the source's, with a warning for a block they drop (D7)")
    import tempfile

    from orcamon.core.draft import DraftError, keyword_line, write_draft

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]
    body = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in F)

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    check("keyword_line joins every ! line, cuts a # comment and adds the ! back",
          keyword_line("! B97-3c Opt\n! TightSCF # strict\n%maxcore 100\n")
          == "! B97-3c Opt TightSCF")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "f").mkdir()
        (root / "f" / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + body + "*\n")
        job = Job(root / "f", "job", root)
        job.refresh(Liveness(None, "mtime"))

        written = write_draft(job, F, root / "k1", "n", keywords="! B97-3c OptTS Freq")
        check("the new keywords line takes the source's ! line's place, no warning",
              written.input.read_text()
              == "# orcamon draft: n\n! B97-3c OptTS Freq\n* xyzfile 0 1 job.xyz\n"
              and written.warnings == [],
              f"{written.input.read_text()!r} {written.warnings}")

        written = write_draft(job, F, root / "k2", "n", keywords="B97-3c SP")
        check("a keywords line without a leading ! gets one",
              written.input.read_text().splitlines()[1] == "! B97-3c SP",
              repr(written.input.read_text()))

        (root / "n").mkdir()
        (root / "n" / "job.inp").write_text(
            "! XTB NEB-TS\n%neb\n  NEB_End_XYZFile \"end.xyz\"\nend\n* xyz 0 1\n"
            + body + "*\n")
        (root / "n" / "end.xyz").write_text("5\nend\n" + body)
        job_n = Job(root / "n", "job", root)
        job_n.refresh(Liveness(None, "mtime"))
        named = ["the input names end.xyz, which is beside the source input and not in the draft"]
        with_new = write_draft(job_n, F, root / "k3", "n", keywords="! XTB Opt")
        without = write_draft(job_n, F, root / "k4", "n")
        check("a %neb block whose keywords no longer run NEB is dropped, and so "
              "is the warning about the end file only it named",
              with_new.warnings == ["the source's %neb block was dropped: "
                                    "its keywords run no NEB"]
              and "%neb" not in with_new.input.read_text()
              and without.warnings == named,
              f"{with_new.warnings} {without.warnings}")

        check("empty keywords are refused before the directory is made",
              message(lambda: write_draft(job, F, root / "k5", "n", keywords="  "))
              == "the keywords line is empty"
              and not (root / "k5").exists(),
              f"{root / 'k5'}")


def test_a_replace_refuses_a_partial_geometry():
    print("\na replace refuses a geometry smaller than the system before it writes")
    import tempfile

    from orcamon.core.draft import DraftError, write_replace, xyz_text

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "r").mkdir()
        (root / "r" / "job.inp").write_text("! B97-3c Opt\n* xyzfile 0 1 seed.xyz\n")
        (root / "r" / "seed.xyz").write_text(xyz_text(F, "seed"))
        job = Job(root / "r", "job", root)
        job.refresh(Liveness(None, "mtime"))
        before_inp = job.inp_path.read_text()
        before_xyz = (root / "r" / "seed.xyz").read_text()

        try:
            write_replace(job, F[:2], "n")
            text = None
        except DraftError as error:
            text = str(error)

        check("a replace refuses a geometry with fewer atoms than the system",
              text == "the geometry has 2 atoms but the system has 5: "
                      "a replace needs the whole system's geometry",
              f"{text!r}")
        check("the refusal leaves the input and the geometry unchanged, with no backups",
              job.inp_path.read_text() == before_inp
              and (root / "r" / "seed.xyz").read_text() == before_xyz
              and not (root / "r" / "job.inp.bak").exists()
              and not (root / "r" / "seed.xyz.bak").exists(),
              f"{sorted(p.name for p in (root / 'r').iterdir())}")


def test_a_replace_with_inhess_does_not_warn_about_the_old_hessian():
    print("\na replace with --inhess does not warn about the Hessian it replaced")
    import tempfile

    from orcamon.core.draft import write_replace, xyz_text

    F = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("H", -0.5, 1.0, 0.0),
         ("O", 2.0, 1.0, 0.0), ("H", 2.0, 1.0, 1.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "r").mkdir()
        (root / "r" / "job.inp").write_text(
            '! B97-3c OptTS\n%geom\n  inhess Read\n  InHessName "old.hess"\n'
            'end\n* xyzfile 0 1 seed.xyz\n')
        (root / "r" / "seed.xyz").write_text(xyz_text(F, "seed"))
        (root / "r" / "old.hess").write_text("old\n")
        (root / "h").mkdir()
        (root / "h" / "new.hess").write_text("new\n")
        job = Job(root / "r", "job", root)
        job.refresh(Liveness(None, "mtime"))

        written = write_replace(job, F, "n", inhess=(root / "h" / "new.hess").resolve())

        check("the replaced Hessian is not warned about",
              not any("old.hess" in warning for warning in written.warnings),
              f"{written.warnings}")
        text = (root / "r" / "job.inp").read_text()
        check("the input names the new Hessian and no longer the old one",
              '  InHessName "../h/new.hess"' in text and "old.hess" not in text,
              f"{text!r}")


def test_qm_atoms_are_rewritten():
    print("\nQMAtoms is rewritten in a written input (D5)")
    import tempfile

    from orcamon.core.draft import (DraftError, with_qm_atoms, write_draft,
                                    write_replace)

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    check("a same-line QMAtoms list is rewritten as ranges, spelling and end kept",
          with_qm_atoms("%qmmm\n  QMAtoms {0:2} end\nend\n", {0, 1, 2, 3})
          == "%qmmm\n  QMAtoms {0:3} end\nend\n")

    check("a three-line QMAtoms list keeps its layout",
          with_qm_atoms("%QMMM\nQMATOMS\n\t{61 64 120}\nEND\nEND\n", {61, 64, 120, 121})
          == "%QMMM\nQMATOMS\n\t{61 64 120:121}\nEND\nEND\n")

    check("a commented-out list is skipped for the live one",
          with_qm_atoms("# QMAtoms {9}\n%qmmm QMAtoms {1 2} end end\n", {5})
          == "# QMAtoms {9}\n%qmmm QMAtoms {5} end end\n")

    check("an input without an uncommented QMAtoms list is refused",
          message(lambda: with_qm_atoms("! B97-3c\n* xyz 0 1\n*\n", {0}))
          == "the input has no QMAtoms { } list to change: "
             "take a multilayer job's input with derive --like JOB"
          and message(lambda: with_qm_atoms("# QMAtoms {9}\n", {0}))
          == "the input has no QMAtoms { } list to change: "
             "take a multilayer job's input with derive --like JOB")

    check("an empty QM region is refused",
          message(lambda: with_qm_atoms("%qmmm QMAtoms {1 2} end end\n", frozenset()))
          == "the QM region would be empty")

    body = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "q").mkdir()
        (root / "q" / "job.inp").write_text(
            "%qmmm\n  QMAtoms {0:2} end end\n* xyz 0 1\n" + body + "*\n")
        job = Job(root / "q", "job", root)
        job.refresh(Liveness(False, "process"))

        draft = write_draft(job, SELECT_ATOMS, root / "q_draft", "n", qm_atoms={7, 8, 9})
        check("write_draft rewrites QMAtoms when asked",
              "QMAtoms {7:9}" in draft.input.read_text(),
              repr(draft.input.read_text()))

        write_replace(job, SELECT_ATOMS, "n", qm_atoms={0})
        check("write_replace rewrites the source input's QMAtoms and keeps a .bak",
              "QMAtoms {0}" in job.inp_path.read_text()
              and (root / "q" / "job.inp.bak").is_file()
              and "QMAtoms {0:2}" in (root / "q" / "job.inp.bak").read_text(),
              f"{job.inp_path.read_text()!r} "
              f"{sorted(p.name for p in (root / 'q').iterdir())}")


def test_a_draft_header_keeps_only_provenance():
    print("\na draft's header keeps its Provenance lines, never the source's Note (D5)")
    from orcamon.core.draft import _with_note, _with_provenance, _without_header

    check("leading comments and blank lines go, later comments stay",
          _without_header("# a\n\n  # b\n! B97-3c\n# kept\n* xyz 0 1\n*\n")
          == "! B97-3c\n# kept\n* xyz 0 1\n*\n")
    check("an input with no header is unchanged",
          _without_header("! XTB\n") == "! XTB\n")
    check("a kept header keeps its Provenance lines in order and drops the Note",
          _with_provenance("# the source's note\n# orcamon draft: a\n  # orcamon new: b\n"
                           "! XTB\n")
          == "# orcamon draft: a\n  # orcamon new: b\n! XTB\n"
          and _with_provenance("! XTB\n") == "! XTB\n")
    check("the new job's own Note goes after the Provenance lines, one line each",
          _with_note("# orcamon draft: a\n! XTB\n", "why\nand what for")
          == "# orcamon draft: a\n# why\n# and what for\n! XTB\n"
          and _with_note("! XTB\n", None) == "! XTB\n"
          and _with_note("! XTB\n", "why\n") == "# why\n! XTB\n")


def test_with_scan_writes_the_block():
    print("\na %geom Scan block is written and the optimisation Hessian lines go (D2)")
    from orcamon.core.draft import (DraftError, _scan_number, opt_hessian_lines,
                                    with_scan)
    from orcamon.core.orca_input import OPTIMIZER_RUN_TYPES

    def message(call):
        try:
            call()
        except DraftError as error:
            return str(error)
        return None

    written = with_scan("! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n"
                        "* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2.0, 5)
    check("a Scan goes into the input's %geom; its own lines stay, in order",
          written == "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\n"
                     "  MaxIter 400\nend\n* xyzfile 0 1 job.xyz\n",
          repr(written))
    check("the written input keeps no Calc_Hess", "Calc_Hess" not in written, repr(written))

    angle = with_scan("# x\n%geom\n  Recalc_Hess 50\nend\n* xyz 0 1\n*\n",
                      "A", [0, 1, 2], 104.4703, 62.0, 13)
    check("Recalc_Hess goes and the angle is written without trailing zeros",
          "Recalc_Hess" not in angle and "    A 0 1 2 = 104.4703, 62, 13" in angle,
          repr(angle))

    check("an existing Scan block is replaced, not duplicated",
          with_scan("! x\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n"
                    "* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)
          == "! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n")
    check("the manual's `%geom Scan` opener is replaced too",
          with_scan("! Opt\n%geom Scan\n  B 0 1 = 1.0, 2.0, 3\n  end\nend\n"
                    "* xyz 0 1\n*\n", "B", [0, 1], 0.96, 2, 5)
          == "! Opt\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n* xyz 0 1\n*\n")
    check("an input without a %geom gets one before the geometry line",
          with_scan("! x\n* xyzfile 0 1 job.xyz\n", "B", [0, 1], 0.96, 2, 5)
          == "! x\n%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n"
             "* xyzfile 0 1 job.xyz\n")
    check("a one-line %geom is refused rather than guessed at",
          message(lambda: with_scan("! x\n%geom MaxIter 10 end\n* xyz 0 1\n*\n",
                                    "B", [0, 1], 1, 2, 3))
          == "the input's %geom block is on one line: derive cannot place a Scan in it")
    check("a value's four decimals are kept", _scan_number(3.0473) == "3.0473")
    check("a value's two decimals are kept", _scan_number(1.45) == "1.45")
    check("a whole number drops its decimal point", _scan_number(62.0) == "62")
    check("the removed Hessian lines are reported in file order, comments dropped",
          opt_hessian_lines("%geom\n  Calc_Hess true\n  Recalc_Hess 50\n"
                            "# Calc_Hess false\nend\n")
          == ["Calc_Hess true", "Recalc_Hess 50"])
    check("the optimizer run types are the ones a %geom Scan acts on",
          "tightopt" in OPTIMIZER_RUN_TYPES and "scants" in OPTIMIZER_RUN_TYPES
          and "freq" not in OPTIMIZER_RUN_TYPES)


def test_a_draft_carries_a_scan():
    print("\na draft writes the Scan block it was given (D2)")
    import tempfile

    from orcamon.core.draft import write_draft, xyz_text

    A = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0),
         ("O", 1.2, 0.0, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src" / "job.inp").write_text(
            "! B97-3c Opt\n%geom\n  MaxIter 400\n  Calc_Hess true\nend\n"
            "* xyzfile 0 1 job.xyz\n")
        (root / "src" / "job.xyz").write_text(xyz_text(A, "seed"))
        job = Job(root / "src", "job", root)
        job.refresh(Liveness(None, "mtime"))

        d = write_draft(job, A, root / "scan", "n", keywords="! B97-3c Opt",
                        scan=("B", [0, 1], 0.96, 2.0, 5))
        check("write_draft writes the scan and drops the source's Calc_Hess",
              d.input.read_text()
              == "# orcamon draft: n\n! B97-3c Opt\n%geom\n  Scan\n"
                 "    B 0 1 = 0.96, 2, 5\n  end\n  MaxIter 400\nend\n"
                 "* xyzfile 0 1 job.xyz\n",
              repr(d.input.read_text()))
        check("the draft XYZ is the geometry it was given",
              d.geometry.read_text().startswith("4\n"), repr(d.geometry.read_text()))
        check("the draft is the directory it was asked for",
              d.directory == root / "scan", f"{d.directory}")


def test_the_input_names_every_atom_it_uses():
    print("\nthe atom numbers an input uses are read from every syntax")
    from orcamon.core.orca_input import atom_references, qm_atoms

    text = "! QM/XTB B97-3c OptTS\n# {99} in a comment\n%qmmm\n  QMATOMS\n    {0:2 5}\n  END\n  ActiveAtoms {0:9} end\nend\n%geom\n  TS_Mode {B 4 5} end\n  Constraints\n    { C 0:3 C }\n    { B 1 2 1.5 C }\n    { D 0 1 2 3 180 C }\n  end\n  Scan\n    B 1 2 = 1.0, 2.0, 5\n  end\nend\n* xyzfile 0 1 x.xyz\n"
    check("every brace group and Scan line names its atoms, comments dropped",
          atom_references(text) == [("{0:2 5}", [0, 1, 2, 5]), ("{0:9}", list(range(10))),
                                    ("{B 4 5}", [4, 5]), ("{C 0:3 C}", [0, 1, 2, 3]),
                                    ("{B 1 2 1.5 C}", [1, 2]), ("{D 0 1 2 3 180 C}", [0, 1, 2, 3]),
                                    ("Scan B 1 2", [1, 2])],
          f"{atom_references(text)}")
    check("the QM region is the first QMAtoms brace group, expanded",
          qm_atoms(text) == {0, 1, 2, 5}, f"{qm_atoms(text)}")
    check("a geometry line with no atom list has no references",
          atom_references("* xyz 0 1\n*\n") == [])


def test_the_first_geometry_is_kept():
    print("\nthe first geometry is kept, however long the run")
    import pickle

    state = JobState(path=Path("/nonexistent"))
    for cycle in range(1, 503):
        _cycle(state, cycle)
        _geometry(state, 3, x=float(cycle))
    check("the first geometry printed survives the history dropping it",
          state.start_atoms == [("H", 1.0, 0.0, 0.0), ("H", 2.0, 0.0, 0.0),
                                ("H", 3.0, 0.0, 0.0)]
          and state.points[0].cycle != 1,
          f"{state.start_atoms} {state.points[0].cycle}")

    largest = JobState(path=Path("/nonexistent"))
    _cycle(largest, 1)
    _geometry(largest, 5)
    _geometry(largest, 2)
    check("the largest block of the first cycle is the one kept",
          len(largest.start_atoms) == 5, f"{largest.start_atoms}")

    copied = pickle.loads(pickle.dumps(state))
    check("a pickled copy carries the first geometry too",
          copied.start_atoms == state.start_atoms, f"{copied.start_atoms}")


def test_the_log_is_named_by_the_state():
    print("\na job's log is named by its program and its log_name")
    import tempfile

    from orcamon.core.parser import new_state, update_job

    with tempfile.TemporaryDirectory() as tmp:
        P = Path(tmp)
        check("an ORCA log is <stem>.out",
              JobState(path=P, stem="job").log_path() == P / "job.out")

        run = JobState(path=P, stem="run", program="xtb", log_name="run.log")
        check("another program's log is the file its banner was found in",
              run.log_path() == P / "run.log")

        no_log = JobState(path=P, stem="x", program="xtb")
        check("a program whose log was not found has no log path",
              no_log.log_path() is None)

        (P / "x.out").write_text("not a log\n")
        update_job(no_log)
        check("update_job reads no file for a state with no log",
              no_log.has_out is False and no_log.offset == 0,
              f"{no_log.has_out} {no_log.offset}")

        restarted = JobState(path=P, stem="a", program="xtb", log_name="a.log")
        restarted.cycle = 5
        restarted.reset_for_restart()
        check("a restart keeps the program and the log, drops the cycle",
              restarted.program == "xtb" and restarted.log_name == "a.log"
              and restarted.cycle == 0,
              f"{restarted.program} {restarted.log_name} {restarted.cycle}")

        refused = None
        try:
            new_state(P, "x", "nwchem")
        except ValueError as exc:
            refused = str(exc)
        check("new_state builds an ORCA state and refuses an unknown program",
              type(new_state(P, "job")) is JobState
              and new_state(P, "job").program == "orca"
              and refused == "unknown program 'nwchem'",
              f"{refused}")


def test_a_job_names_the_file_it_is_read_from():
    print("\nthe job list names the file each job is read from (D9)")
    import tempfile

    from orcamon.core.discovery import JobRef, discover

    gone = Liveness(None, "mtime")
    toml = (
        "# orcamon crest job: test\n"
        'input = "job.xyz"\n'
        'runtype = "ancopt"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        inp_only = root / "inp_only"
        inp_only.mkdir()
        (inp_only / "job.inp").write_text(DIMER_QMXTB_INP)
        job = Job.from_ref(JobRef(inp_only, "job", "inp_only"), root)
        job.refresh(gone)
        check("an ORCA job with no log names its input",
              job.shown_file == "job.inp", f"{job.shown_file!r}")

        (inp_only / "job.out").write_text(SYNTHETIC_OUTPUT)
        job.refresh(gone)
        check("once its log exists, the ORCA job names the log",
              job.shown_file == "job.out", f"{job.shown_file!r}")

        crest_job = root / "crest_job"
        crest_job.mkdir()
        (crest_job / "job.xyz").write_text(WATER_XYZ)
        (crest_job / "job.toml").write_text(toml)
        job = Job.from_ref(JobRef(crest_job, "job", "crest_job", "crest"), root)
        job.refresh(gone)
        check("a CREST job with no log names its TOML input",
              job.shown_file == "job.toml", f"{job.shown_file!r}")

        xtb_run = root / "xtb_run"
        xtb_run.mkdir()
        (xtb_run / "slurm-7.out").write_text(XTB_OPT_LOG)
        ref = next(r for r in discover(root) if r.label == "xtb_run")
        job = Job.from_ref(ref, root)
        job.refresh(gone)
        check("an xtb run names the log it was found by",
              job.shown_file == "slurm-7.out", f"{job.shown_file!r}")

        crest_files = root / "crest_files"
        crest_files.mkdir()
        (crest_files / "crest_best.xyz").write_text(WATER_XYZ)
        ref = next(r for r in discover(root) if r.label == "crest_files")
        job = Job.from_ref(ref, root)
        job.refresh(gone)
        check("a log-less CREST run names the file its geometry is drawn from",
              job.shown_file == "crest_best.xyz", f"{job.shown_file!r}")


def test_a_renamed_run_reads_its_job_file():
    print("\na run discovery renamed reads, and keeps reading, the file that commands it")
    import tempfile

    from orcamon.core.discovery import refs_in

    xtb_line = "xtb opt.xyz --opt --chrg 0 --uhf 0\n"
    crest_line = "crest opt.xyz --gfn2\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = root / "pair"
        pair.mkdir()
        (pair / "opt.xyz").write_text(WATER_XYZ)
        (pair / "opt.crest").write_text(crest_line)
        (pair / "opt.xtb").write_text(xtb_line)

        refs = {ref.label: ref for ref in refs_in(pair, root)}
        job = Job.from_ref(refs["pair/opt.xtb"], root)
        check("the renamed xtb run's file is opt.xtb, not its directory",
              job.file == pair / "opt.xtb", f"{job.file}")
        shown = job.input_text()
        check("the renamed xtb run shows its own command line",
              shown is not None and shown.title == "opt.xtb"
              and shown.text == xtb_line and shown.truncated is False
              and shown.error is None, f"{shown}")

        crest = Job.from_ref(refs["pair/opt"], root)
        check("the CREST run beside it still reads opt.crest",
              crest.file == pair / "opt.crest", f"{crest.file}")
        crest_shown = crest.input_text()
        check("the CREST run shows its own command line",
              crest_shown is not None and crest_shown.title == "opt.crest"
              and crest_shown.text == crest_line and crest_shown.truncated is False
              and crest_shown.error is None, f"{crest_shown}")

        job.release()
        check("the carried stem survives the state replacement",
              job.file == pair / "opt.xtb", f"{job.file}")


def test_an_xtb_log_is_read():
    print("\nan xtb log's own markers fill the same state fields")
    import pickle

    from orcamon.core.parser import new_state
    from orcamon.core.xtblog import XtbState

    P = Path("/nonexistent")

    def state_of(text):
        state = XtbState(path=P, stem="xtb")
        state.feed_text(text)
        return state

    opt = state_of(XTB_OPT_LOG)
    check("xtb's setup lines name the run",
          opt.command_line == "/opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water "
                               "--chrg -1 --uhf 1 --json"
          and opt.coordinate_file == "mol.xyz"
          and opt.omp_threads == 4
          and opt.log_charge == -1
          and opt.log_uhf == 1
          and opt.namespace is None,
          f"{opt.command_line} {opt.coordinate_file} {opt.omp_threads} "
          f"{opt.log_charge} {opt.log_uhf} {opt.namespace}")

    check("every optimization cycle is a point with its energy",
          opt.cycle == 3 and opt.max_cycles == 200
          and [p.cycle for p in opt.points] == [1, 2, 3]
          and [p.energy for p in opt.points] == [-5.07, -5.08, -5.085],
          f"{opt.cycle} {opt.max_cycles} {[(p.cycle, p.energy) for p in opt.points]}")

    check("the convergence banner, not xtboptok, says how the opt ended",
          opt.opt_converged is True and opt.opt_maxiter_reached is False
          and opt.result_geometry_file == "xtbopt.xyz",
          f"{opt.opt_converged} {opt.opt_maxiter_reached} {opt.result_geometry_file}")

    check("the frequency block's values are kept and its imaginary mode found",
          opt.frequencies == [-0.0, -0.0, 0.0, 0.0, 0.0, 0.0, -183.34, 210.44, 1600.0]
          and opt.imaginary_freqs == [-183.34]
          and opt.freqs_final is True and opt.freq_cycle is None,
          f"{opt.frequencies} {opt.imaginary_freqs} {opt.freqs_final} {opt.freq_cycle}")

    check("the final energy, the wall time and the end of the run",
          opt.final_energy == -5.085021281017 and opt.wall_time_s == 62.5
          and opt.normal_completion is True and opt.crashed_marker is False,
          f"{opt.final_energy} {opt.wall_time_s} {opt.normal_completion} "
          f"{opt.crashed_marker}")

    by_line = XtbState(path=P, stem="xtb")
    for line in XTB_OPT_LOG.split("\n")[:-1]:
        by_line.feed_line(line)
    check("feed_text leaves the state feeding each line would",
          _state_fields(by_line) == _state_fields(opt),
          f"{[k for k, v in _state_fields(by_line).items() if v != _state_fields(opt)[k]]}")

    failed = state_of(XTB_FAIL_LOG)
    check("a namespaced opt that hit MaxIter says so",
          failed.namespace == "fast" and failed.opt_maxiter_reached is True
          and failed.opt_converged is False
          and failed.result_geometry_file == "fast.xtbopt.xyz"
          and failed.max_cycles == 2,
          f"{failed.namespace} {failed.opt_maxiter_reached} {failed.opt_converged} "
          f"{failed.result_geometry_file} {failed.max_cycles}")

    errored = state_of(XTB_ERROR_LOG)
    check("a fatal error keeps its printed detail lines as crash lines",
          errored.crashed_marker is True and errored.normal_completion is False
          and errored.command_line is None
          and list(errored.crash_lines) == [
              "[ERROR] Program stopped due to fatal error",
              "-2- reading geometry input 'bad.xyz' failed",
              "-1- Error: Cannot map symbol to atomic number",
              "abnormal termination of xtb",
          ],
          f"{errored.crashed_marker} {errored.normal_completion} {errored.command_line} "
          f"{list(errored.crash_lines)}")

    built = new_state(P, "xtb", "xtb", "xtb.out")
    check("new_state builds an XtbState whose log is its log_name",
          isinstance(built, XtbState) and built.program == "xtb"
          and built.log_path() == P / "xtb.out",
          f"{type(built).__name__} {built.program} {built.log_path()}")

    copied = pickle.loads(pickle.dumps(opt))
    check("a pickled xtb state is an XtbState with the same fields",
          isinstance(copied, XtbState) and _state_fields(copied) == _state_fields(opt),
          f"{type(copied).__name__} "
          f"{[k for k, v in _state_fields(copied).items() if v != _state_fields(opt)[k]]}")


def test_a_crest_log_is_read():
    print("\na CREST log's own markers fill the same state fields")
    import pickle

    from orcamon.core.crestlog import CrestState, crest_progress
    from orcamon.core.parser import new_state

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        state.feed_text(text)
        return state

    done = state_of(CREST_DONE_LOG)
    check("CREST's command input and molecular charge are read",
          done.command_line == "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci"
          and done.log_charge == 1,
          f"{done.command_line} {done.log_charge}")

    check("the final energy, the conformer count, the runtime and the end",
          done.final_energy == -12.51234
          and done.final_energy_label == "lowest conformer"
          and done.conformer_count == 3
          and done.wall_time_s == 3723.5
          and done.normal_completion is True
          and done.crashed_marker is False
          and done.result_geometry_file == "crest_best.xyz",
          f"{done.final_energy} {done.final_energy_label} {done.conformer_count} "
          f"{done.wall_time_s} {done.normal_completion} {done.crashed_marker} "
          f"{done.result_geometry_file}")

    check("the last stage and metadynamics iteration are the ones kept",
          done.stage == "final ensemble" and done.iteration == 1
          and done.mtd_total == 6 and done.mtd_done == 2,
          f"{done.stage} {done.iteration} {done.mtd_total} {done.mtd_done}")

    killed = state_of(CREST_KILLED_LOG)
    check("an interrupted iteration says how far it got, with no result",
          killed.normal_completion is False and killed.crashed_marker is False
          and killed.result_geometry_file is None
          and crest_progress(killed) == "MTD iteration 2 · 1/6 MTDs",
          f"{killed.normal_completion} {killed.crashed_marker} "
          f"{killed.result_geometry_file} {crest_progress(killed)}")

    segv = state_of(CREST_SEGV_LOG)
    check("a failure before the interrupt it caused is still a crash",
          segv.crashed_marker is True
          and list(segv.crash_lines) == [
              "Program received signal SIGSEGV: Segmentation fault - invalid memory reference.",
          ]
          and segv.interrupted is True,
          f"{segv.crashed_marker} {list(segv.crash_lines)} {segv.interrupted}")

    stopped = state_of(CREST_INTERRUPTED_LOG)
    check("a failure after an interrupt is a stop, not a crash",
          stopped.crashed_marker is False and stopped.interrupted is True
          and stopped.normal_completion is False,
          f"{stopped.crashed_marker} {stopped.interrupted} {stopped.normal_completion}")

    by_line = CrestState(path=P, stem="crest")
    for line in CREST_DONE_LOG.split("\n")[:-1]:
        by_line.feed_line(line)
    check("feed_text leaves the state feeding each line would",
          _state_fields(by_line) == _state_fields(done),
          f"{[k for k, v in _state_fields(by_line).items() if v != _state_fields(done)[k]]}")

    built = new_state(P, "crest", "crest", "crest.out")
    copied = pickle.loads(pickle.dumps(done))
    check("new_state builds a CrestState and a pickled one keeps its fields",
          isinstance(built, CrestState) and built.program == "crest"
          and built.log_path() == P / "crest.out"
          and isinstance(copied, CrestState)
          and _state_fields(copied) == _state_fields(done),
          f"{type(built).__name__} {built.program} {built.log_path()} "
          f"{type(copied).__name__} "
          f"{[k for k, v in _state_fields(copied).items() if v != _state_fields(done)[k]]}")


def test_only_a_live_crest_search_is_provisional():
    print("\nthe provisional view is offered only for a running CREST search (ADR 0008)")
    import tempfile
    import time

    from orcamon.core.paths import live_path, reaction_path

    live = Liveness(True, "process")
    gone = Liveness(False, "process")

    def job_in(d, text=CREST_RUNNING_LOG, liveness=live):
        d.mkdir(parents=True, exist_ok=True)
        (d / "crest.out").write_text(text)
        (d / "mol.xyz").write_text(WATER_XYZ)
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(liveness)
        return job

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        # The three search runtypes (D7) name themselves on the command line,
        # and a speed flag is still the same search with cheaper settings.
        for i, command in enumerate(("crest mol.xyz --gfnff", "crest mol.xyz -nci",
                                     "crest mol.xyz --entropy", "crest mol.xyz --quick",
                                     "crest mol.xyz -nci --squick",
                                     "crest mol.xyz --mquick")):
            text = CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci", command)
            view = live_path(job_in(base / f"search{i}", text))
            check(f"a running search {command!r} is live, with no conformer yet",
                  view is not None and view.kind == "ensemble" and view.points == [],
                  f"{command!r} {view}")

        # Every command-line run names Conformers first, so a screen must be
        # told from a search by the OTHER label it carries.
        screen = job_in(base / "screen", CREST_RUNNING_LOG.replace(
            "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
            "crest mol.xyz --protonate"))
        check("a running screen is not a search, so not provisional",
              live_path(screen) is None and screen.input.run_types
              == ["Conformers", "Protonate"],
              f"{live_path(screen)} {screen.input}")

        # A command line can ask for another runtype with a flag the parser
        # does not label (D7), so the run's types read `Conformers` alone.
        # Each of these switches the runtype on CREST 3.0.2 (measured).
        for i, flags in enumerate(("--opt", "--opt vtight", "--optimize", "--ancopt",
                                   "--ohess", "--sp", "--numhess", "--hess", "--dynamics",
                                   "--mdopt traj.xyz", "--screen ens.xyz", "--mdsp",
                                   "--ensemblesp", "--thermo mol.xyz", "--msreact")):
            other = job_in(base / f"other{i}", CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
                f"crest mol.xyz {flags}"))
            check(f"a running `crest mol.xyz {flags}` is not a search, so not provisional",
                  live_path(other) is None and other.input.run_types == ["Conformers"],
                  f"{live_path(other)} {other.input.run_types}")

        # A TOML runtype name is not a command-line flag for that: CREST
        # 3.0.2 ignores these and runs the ordinary search (measured), and
        # `--optlev` sets a level on a search.
        for i, flags in enumerate(("--singlepoint", "--scan", "--test", "--none",
                                   "--numgrad", "--mecp", "--metadynamics", "--rigidconf",
                                   "--optimize_ensemble", "--optlev vtight")):
            still = job_in(base / f"still{i}", CREST_RUNNING_LOG.replace(
                "crest mol.xyz --gfn2 --alpb water -T 8 --chrg 1 -nci",
                f"crest mol.xyz {flags}"))
            check(f"a running `crest mol.xyz {flags}` is still a search, and live",
                  live_path(still) is not None, f"{still.input.run_types}")

        # Liveness that cannot tell: a fresh log is still called running, an
        # old one quiet -- and a quiet run is not claimed to be running, or a
        # killed run would be drawn as running for ever.
        unknown = Liveness(None, "mtime")
        fresh = job_in(base / "fresh", liveness=unknown)
        check("with liveness unknown, a fresh log is running and live",
              live_path(fresh) is not None and fresh.status is Status.RUNNING,
              f"{live_path(fresh)} {fresh.status}")
        (base / "quiet").mkdir()
        (base / "quiet" / "crest.out").write_text(CREST_RUNNING_LOG)
        (base / "quiet" / "mol.xyz").write_text(WATER_XYZ)
        (base / "quiet" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        long_ago = time.time() - 30 * 86400
        os.utime(base / "quiet" / "crest.out", (long_ago, long_ago))
        quiet = Job(base / "quiet", "crest", base, label="crest", program="crest",
                    log="crest.out")
        quiet.refresh(unknown)
        check("a quiet run is not shown as running, whatever it left behind",
              live_path(quiet) is None and quiet.status is Status.QUIET,
              f"{live_path(quiet)} {quiet.status}")

        finished = job_in(base / "finished", CREST_DONE_LOG)
        (base / "finished" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        finished.refresh(live)
        check("a finished run is not live: its ensemble is a result",
              live_path(finished) is None and reaction_path(finished) is not None,
              f"{live_path(finished)} {reaction_path(finished)}")

        killed = job_in(base / "killed", CREST_KILLED_LOG, gone)
        check("a killed run is not live, however its log reads",
              live_path(killed) is None and killed.status is Status.STOPPED,
              f"{live_path(killed)} {killed.status}")

        stopped = job_in(base / "stopped", CREST_RUNNING_LOG, gone)
        check("a running log whose process is gone is not live either",
              live_path(stopped) is None and stopped.status is Status.STOPPED,
              f"{live_path(stopped)} {stopped.status}")

        interrupted = job_in(base / "interrupted", CREST_INTERRUPTED_LOG)
        check("an interrupted run is not live even while its process is",
              live_path(interrupted) is None, f"{live_path(interrupted)}")

        # An ancopt run is a CREST run, but not a search: its optimization
        # cycles are its own chart, not a provisional ensemble.
        opt = job_in(base / "opt", CREST_TOML_OPT_LOG.replace(" CREST terminated normally.\n", ""))
        check("a running CREST optimization is not a search, so not provisional",
              live_path(opt) is None and opt.input is not None
              and opt.input.run_types == ["Opt"],
              f"{live_path(opt)} {opt.input}")

        orca = base / "orca"
        orca.mkdir()
        (orca / "job.inp").write_text("! B97-3c SP\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n")
        (orca / "job.out").write_text("SCF SETTINGS\n")
        other = Job(orca, "job", orca.parent, label="orca")
        other.refresh(live)
        check("another program's running job has no provisional CREST view",
              live_path(other) is None and other.status is Status.RUNNING,
              f"{live_path(other)} {other.status}")


def test_a_running_crest_search_grows_its_ensemble_so_far():
    print("\na running CREST search's conformers so far are read at its checkpoints")
    import tempfile

    from orcamon.core.paths import live_path, reaction_path

    live = Liveness(True, "process")
    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "crest"
        d.mkdir()
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(live)

        check("before CREST writes it, the live path is empty and has no result",
              live_path(job).points == [] and reaction_path(job) is None,
              f"{live_path(job)} {reaction_path(job)}")

        file = d / "crest_conformers.xyz"
        file.write_text(CREST_CONFORMERS_XYZ)
        job.refresh(live)
        grown = live_path(job)
        check("CREST's conformers are the points, each with its dE from the lowest",
              grown is not None
              and [p.index for p in grown.points] == [1, 2, 3]
              and [round(p.de_kj_mol, 3) for p in grown.points] == [0.0, 6.144, 19.271]
              and [p.label for p in grown.points]
              == ["conformer 1", "conformer 2", "conformer 3"]
              and all(p.source == "crest_conformers.xyz" and len(p.atoms) == 3
                      for p in grown.points),
              f"{grown}")
        # CREST writes the file sorted by energy, so its last frame is the
        # highest conformer, not the newest: the focus is the lowest so far,
        # as a finished ensemble's is.
        check("the focus is the lowest conformer so far",
              grown.focus == 0 and grown.points[grown.focus].de_kj_mol == 0.0,
              f"{grown.focus}")
        check("and every point says it is provisional",
              all(p.provisional for p in grown.points),
              f"{[p.provisional for p in grown.points]}")
        check("the finished path still refuses the running ensemble",
              reaction_path(job) is None, f"{reaction_path(job)}")

        check("while the file's stamp is unchanged the same view is returned",
              live_path(job) is grown)

        # A new stamp with the same contents is still a rebuild: the file was
        # rewritten, so the view must not be served stale.
        st = file.stat()
        os.utime(file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        job.refresh(live)
        restamped = live_path(job)
        check("a rewritten stamp rebuilds the view, points unchanged",
              restamped is not grown and [p.index for p in restamped.points] == [1, 2, 3],
              f"{restamped is grown} {[p.index for p in restamped.points]}")

        file.write_text(CREST_CONFORMERS_MORE_XYZ)
        job.refresh(live)
        more = live_path(job)
        check("a later checkpoint grows the list, still focused on the lowest",
              more is not restamped and len(more.points) == 4 and more.focus == 0,
              f"{more is restamped} {len(more.points) if more else None} "
              f"{more.focus if more else None}")

        second = CREST_CONFORMERS_XYZ.index("3\n", 1)
        file.write_text(CREST_CONFORMERS_XYZ[: CREST_CONFORMERS_XYZ.index("3\n", second + 1)])
        job.refresh(live)
        cut = live_path(job)
        check("a rewrite with fewer conformers leaves the list as the file is",
              len(cut.points) == 2 and cut.focus == 0, f"{len(cut.points)} {cut.focus}")

    with tempfile.TemporaryDirectory() as tmp:
        # A lower conformer found later is not the file's first frame until
        # CREST sorts it there: the focus follows the energy, not the order.
        d = Path(tmp) / "unsorted"
        d.mkdir()
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        frames = CREST_CONFORMERS_XYZ.split("3\n")[1:]
        (d / "crest_conformers.xyz").write_text("".join("3\n" + f for f in reversed(frames)))
        job = Job(d, "crest", d.parent, label="crest", program="crest", log="crest.out")
        job.refresh(live)
        unsorted = live_path(job)
        check("the focus is the lowest conformer wherever the file holds it",
              unsorted.focus == 2 and unsorted.points[2].de_kj_mol == 0.0,
              f"{unsorted.focus} {[round(p.de_kj_mol, 3) for p in unsorted.points]}")

    with tempfile.TemporaryDirectory() as tmp:
        # The same tree once the run has ended: its ensemble belongs to the
        # result-only path, and a killed tree's belongs to neither.
        done = Path(tmp) / "done"
        done.mkdir()
        (done / "crest.out").write_text(CREST_DONE_LOG)
        (done / "mol.xyz").write_text(WATER_XYZ)
        (done / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        job = Job(done, "crest", done.parent, label="crest", program="crest", log="crest.out")
        job.refresh(gone)
        check("a finished tree gives the live path nothing, only the result path",
              live_path(job) is None and reaction_path(job) is not None,
              f"{live_path(job)} {reaction_path(job)}")
        check("and a result's points are not provisional",
              not any(p.provisional for p in reaction_path(job).points),
              f"{[p.provisional for p in reaction_path(job).points]}")

        killed = Path(tmp) / "killed"
        killed.mkdir()
        (killed / "crest.out").write_text(CREST_KILLED_LOG)
        (killed / "mol.xyz").write_text(WATER_XYZ)
        (killed / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        job = Job(killed, "crest", killed.parent, label="crest", program="crest", log="crest.out")
        job.refresh(gone)
        check("a killed tree gives the live path nothing either",
              live_path(job) is None and reaction_path(job) is None,
              f"{live_path(job)} {reaction_path(job)}")


def test_a_crest_toml_is_read():
    print("\na CREST job's TOML input file gives the identity its log would")
    from orcamon.core import cresttoml

    text = (
        'input = "job.xyz"\n'
        'runtype = "dynamics"\n'
        "threads = 4\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
        'alpb = "water"\n'
        "\n"
        "[dynamics]\n"
        "length_ps = 1.0\n"
        "tstep = 2.0\n"
        "dump = 100.0\n"
        "temp = 298.15\n"
        "shake = 2\n"
    )
    doc = cresttoml.parse(text)
    fields = cresttoml.toml_input(doc) if isinstance(doc, dict) else None
    check("a CREST TOML and its dynamics level give the run's identity",
          isinstance(doc, dict) and fields is not None
          and fields.run_types == ["MD"]
          and fields.keywords == ["GFN-FF", "ALPB(water)"]
          and fields.charge == 0 and fields.mult == 1
          and fields.nprocs == 4 and fields.coords_file == "job.xyz",
          f"{doc!r} {fields!r}")

    check("a TOML with no string input key is not a job",
          cresttoml.parse('[project]\nname = "x"\n') is None)

    check("a TOML with neither a runtype nor a calculation is not a job",
          cresttoml.parse('input = "a.xyz"\nthreads = 2\n') is None)

    check("invalid TOML is not a job", cresttoml.parse("not = [toml") is None)

    check("a document with no runtype runs CREST's default",
          cresttoml.toml_input({"input": "job.xyz"}).run_types == ["Conformers"])


def test_a_crest_input_is_parsed_once():
    print("\na CREST job.toml is parsed once until it changes (D2)")
    import tempfile

    from orcamon.core import cresttoml

    toml = (
        "# t\n"
        'input = "job.xyz"\n'
        'runtype = "ancopt"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "job.toml"
        path.write_text(toml)
        first = cresttoml.read(path)
        again = cresttoml.read(path)
        check("two reads of an unchanged file are the same object",
              first is not None and first is again, f"{first!r} {again!r}")

        path.write_text(toml.replace("threads = 2", "threads = 12"))
        changed = cresttoml.read(path)
        check("a rewritten file is read again",
              isinstance(changed, dict) and changed["threads"] == 12,
              f"{changed!r}")


def test_a_toml_crest_run_is_read():
    print("\na TOML-driven CREST run's echo, cycles and result files are read")
    import tempfile

    from orcamon.core.crestlog import CrestState, crest_input
    from orcamon.core.paths import reaction_path

    P = Path("/nonexistent")
    state = CrestState(path=P, stem="crest")
    state.feed_text(CREST_TOML_OPT_LOG)

    fields = crest_input(state)
    check("the TOML CREST echoed into its log names the run, with no file on disk",
          fields is not None and fields.run_types == ["Opt"]
          and fields.keywords == ["GFN-FF", "ALPB(water)"]
          and fields.nprocs == 4 and fields.coords_file == "job.xyz",
          f"{fields!r}")

    check("the ancopt cycles, the convergence line and the file it wrote",
          state.cycle == 3 and state.max_cycles == 200
          and state.opt_converged is True and state.opt_maxiter_reached is False
          and state.normal_completion is True
          and state.result_geometry_file == "crestopt.xyz"
          and state.final_energy == -13.6632798
          and [p.energy for p in state.points]
          == [-13.6548632, -13.6623109, -13.6632798],
          f"{state.cycle} {state.max_cycles} {state.opt_converged} "
          f"{state.normal_completion} {state.result_geometry_file} "
          f"{state.final_energy} {[p.energy for p in state.points]}")

    entropy = CrestState(path=P, stem="crest")
    entropy.feed_text(
        " |      FINAL MOLECULAR ENTROPY AT T= 298.15 K      |\n"
        "   Sconf   =          0.000000\n"
        " + δSrrho  =          0.000000\n"
        "= S(total)  =          2.485897  (cal mol⁻¹ K⁻¹)\n")
    check("an entropy run's S(total) and the temperature it was measured at",
          entropy.entropy_total == 2.485897
          and entropy.entropy_temperature == 298.15,
          f"{entropy.entropy_total} {entropy.entropy_temperature}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.xyz").write_text(WATER_XYZ)
        (d / "job.toml").write_text(
            'input = "job.xyz"\n'
            'runtype = "protonate"\n'
            "threads = 4\n"
            "\n"
            "[calculation]\n"
            "\n"
            "[[calculation.level]]\n"
            'method = "gfnff"\n'
            "chrg = 0\n"
            "uhf = 0\n")
        (d / "job.out").write_text(
            "       ║    Conformer-Rotamer Ensemble Sampling Tool    ║\n"
            " Command line input:\n"
            " $ crest job.toml\n"
            " CREST terminated normally.\n")
        (d / "protonated.xyz").write_text(
            "4\n"
            "  -8.25  1.0\n"
            "O     0.000000     0.000000     0.000000\n"
            "H     0.957000     0.000000     0.000000\n"
            "H    -0.240000     0.927000     0.000000\n"
            "H     0.000000     0.000000     1.000000\n"
            "4\n"
            "  -8.20  1.0\n"
            "O     0.000000     0.000000     0.100000\n"
            "H     0.957000     0.000000     0.100000\n"
            "H    -0.240000     0.927000     0.100000\n"
            "H     0.000000     0.000000     1.100000\n")
        job = Job(d, "job", d.parent, label="job", program="crest", log="job.out")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)
        check("a finished protonation run is a path of its own structures",
              view is not None and view.kind == "ensemble"
              and [p.label for p in view.points] == ["structure 1", "structure 2"]
              and [round(p.de_kj_mol, 1) for p in view.points] == [0.0, 131.3],
              f"{view and (view.kind, [p.label for p in view.points], [p.de_kj_mol for p in view.points])}")


def test_a_crest_optimization_has_its_frames():
    print("\na CREST ancopt's cycles get the frames of its crestopt.log (D10)")
    import tempfile

    from orcamon.core.discovery import discover

    water_h = WATER_XYZ.splitlines()[3:]
    frames = "".join(
        f"3\n Etot=   -13.6548632\nO  {x}  0.000  0.000\n" + "\n".join(water_h) + "\n"
        for x in (0.1, 0.2, 0.3))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "job.out").write_text(CREST_TOML_OPT_LOG)
        (root / "crestopt.log").write_text(frames)

        ref = next(r for r in discover(root) if r.program == "crest")
        job = Job.from_ref(ref, root)
        job.refresh(Liveness(None, "mtime"))
        points = job.state.points
        check("frame c - 1 is cycle c's geometry, by number",
              [p.cycle for p in points] == [1, 2, 3]
              and all(p.atoms and abs(p.atoms[0][1] - x) < 1e-9
                      for p, x in zip(points, (0.1, 0.2, 0.3))),
              f"{[(p.cycle, p.atoms[0] if p.atoms else None) for p in points]}")


def test_a_crest_job_shows_its_threads():
    print("\na not-run CREST job's summary shows the threads its job.toml asked for")
    import tempfile

    from orcamon.core.discovery import discover

    xyz = WATER_XYZ.splitlines()
    xyz[1] = "src · input geometry, job.xyz"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "job.xyz").write_text("\n".join(xyz) + "\n")
        (root / "job.toml").write_text(
            "# t\n"
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            "threads = 2\n"
            "\n"
            "[calculation]\n"
            "\n"
            "[[calculation.level]]\n"
            'method = "gfnff"\n'
            "chrg = 0\n"
            "uhf = 0\n")

        ref = next(r for r in discover(root) if r.program == "crest")
        job = Job.from_ref(ref, root)
        job.refresh(Liveness(None, "mtime"))
        shown = render_summary_plain(build_report(job))
        check("the job.toml's threads reach the summary's threads row",
              shown == ("status   not run · -\n"
                        "run      CREST · Opt\n"
                        "level    GFN-FF\n"
                        "system   3 atoms · charge 0 · singlet\n"
                        "coords   job.xyz\n"
                        "threads  2"),
              f"{shown!r}")


def test_a_screen_keeps_its_asked_charge():
    print("\na protonation or deprotonation screen keeps the charge it was asked for (D1, D2)")
    from orcamon.core.crestlog import CrestState, crest_input

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        state.feed_text(text)
        return state

    toml = state_of(
        " Command line input:\n"
        " $ /opt/crest/crest job.toml\n"
        "********************************************************************************\n"
        "* INPUT FILE job.toml content (without comments):\n"
        "********************************************************************************\n"
        '* input = "job.xyz"\n'
        '* runtype = "protonate"\n'
        "* threads = 4\n"
        "*\n"
        "* [calculation]\n"
        "*\n"
        "* [[calculation.level]]\n"
        '* method = "gfnff"\n'
        "********************************************************************************\n"
        " :   Molecular charge    : 1\n")
    fields = crest_input(toml)
    check("a TOML protonation with no chrg keeps CREST's default 0, not its products' +1",
          fields is not None and fields.charge == 0 and fields.mult == 1,
          f"{fields and (fields.charge, fields.mult)}")

    deprot = state_of(
        " Command line input:\n"
        " $ crest mol.xyz --deprotonate --gfnff\n"
        " :   Molecular charge    : -1\n")
    fields = crest_input(deprot)
    check("a command-line deprotonation takes its charge from --chrg, else 0",
          fields is not None and fields.charge == 0,
          f"{fields and fields.charge}")

    search = state_of(
        " Command line input:\n"
        " $ crest mol.xyz --gfn2\n"
        " :   Molecular charge    : -1\n")
    fields = crest_input(search)
    check("every other command-line run keeps its log's charge",
          fields is not None and fields.charge == -1,
          f"{fields and fields.charge}")


def test_a_screen_counts_its_structures():
    print("\na finished screen counts its last table's structures (D5)")
    from orcamon.core.crestlog import CrestState
    from orcamon.core.paths import path_summary

    P = Path("/nonexistent")

    def state_of(text):
        state = CrestState(path=P, stem="crest")
        state.feed_text(text)
        return state

    protonate = state_of(
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -8.1111111100\n"
        "         2            1.0000            -8.1011111100\n"
        "> Sorted file was renamed to protonate_3.xyz\n"
        "\n"
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -8.2566672300\n"
        "\n"
        "> Sorted file was renamed to protonated.xyz\n"
        "> All other temporary protonate_*.xyz files are removed by default.\n")
    check("only the last table before the rename is the screen's result",
          protonate.screen_file == "protonated.xyz"
          and protonate.screen_count == 1
          and protonate.final_energy == -8.25666723
          and protonate.final_energy_label == "lowest structure",
          f"{protonate.screen_file} {protonate.screen_count} "
          f"{protonate.final_energy} {protonate.final_energy_label}")

    deprotonate = state_of(
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -1.7531691900\n"
        "         2            1.3000            -1.6194968900\n"
        "> Sorted file was renamed to deprotonated.xyz\n")
    check("a screen's count is its last table's rows",
          deprotonate.screen_file == "deprotonated.xyz"
          and deprotonate.screen_count == 2,
          f"{deprotonate.screen_file} {deprotonate.screen_count}")
    check("the summary names the structures and the file that holds them",
          path_summary(deprotonate) == ("structures 2 in deprotonated.xyz",
                                        "2 structures"),
          f"{path_summary(deprotonate)}")


def test_a_count_of_one_is_singular():
    print("\na count of one reads singular (D1)")
    from orcamon.core.crestlog import CrestState
    from orcamon.core.paths import path_summary

    P = Path("/nonexistent")

    conformer = CrestState(path=P, stem="crest")
    conformer.conformer_count = 1
    check("one conformer is named in the singular, in both strings",
          path_summary(conformer) == ("ensemble   1 conformer", "1 conformer"),
          f"{path_summary(conformer)}")

    screen = CrestState(path=P, stem="crest")
    screen.screen_count = 1
    screen.screen_file = "tautomers.xyz"
    check("one structure is named in the singular, and the file is unchanged",
          path_summary(screen) == ("structures 1 in tautomers.xyz",
                                   "1 structure"),
          f"{path_summary(screen)}")

    screen.screen_count = 2
    check("two structures stay plural",
          path_summary(screen)[1] == "2 structures",
          f"{path_summary(screen)}")


def test_a_command_line_says_what_a_run_is():
    print("\nan xtb or CREST run's command line says what the run is")
    import tempfile

    from orcamon.core.crestlog import CrestState, crest_input
    from orcamon.core.xtblog import XtbState, xtb_input

    P = Path("/nonexistent")

    def xtb_of(text, path=P):
        state = XtbState(path=path, stem="xtb")
        state.feed_text(text)
        return state

    def crest_of(text, path=P):
        state = CrestState(path=path, stem="crest")
        state.feed_text(text)
        return state

    opt = xtb_input(xtb_of(XTB_OPT_LOG))
    check("an xtb setup's flags become its keywords and run types",
          opt.keywords == ["GFN2-xTB", "ALPB(water)"]
          and opt.run_types == ["Opt", "Freq", "VeryTightOpt"]
          and opt.charge == -1 and opt.mult == 2 and opt.nprocs == 4
          and opt.coords_file == "mol.xyz"
          and opt.method == "GFN2-xTB ALPB(water)",
          f"{opt.keywords} {opt.run_types} {opt.charge} {opt.mult} "
          f"{opt.nprocs} {opt.coords_file} {opt.method}")

    failed = xtb_input(xtb_of(XTB_FAIL_LOG))
    check("a GFN-FF opt is not read as the default Hamiltonian",
          failed.keywords == ["GFN-FF"] and failed.run_types == ["Opt"]
          and failed.charge == 0 and failed.mult == 1 and failed.nprocs == 1
          and failed.coords_file == "mol.xyz",
          f"{failed.keywords} {failed.run_types} {failed.charge} {failed.mult} "
          f"{failed.nprocs} {failed.coords_file}")

    state = XtbState(path=P, stem="xtb")
    state.command_line = "xtb coord --gfn 1 --gbsa h2o -c 2 -u 2 -P 6"
    short = xtb_input(state)
    check("the Hamiltonian number, solvent, charge, multiplicity and threads",
          short.keywords == ["GFN1-xTB", "GBSA(h2o)"] and short.run_types == []
          and short.charge == 2 and short.mult == 3
          and short.nprocs == 6 and short.coords_file == "coord",
          f"{short.keywords} {short.run_types} {short.charge} {short.mult} "
          f"{short.nprocs} {short.coords_file}")

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / ".CHRG").write_text("-2\n")
        state = XtbState(path=d, stem="xtb")
        state.command_line = "xtb mol.xyz --sp"
        from_file = xtb_input(state)
        check("a charge the log does not state comes from .CHRG",
              from_file.charge == -2 and from_file.mult == 1,
              f"{from_file.charge} {from_file.mult}")

    done = crest_input(crest_of(CREST_DONE_LOG))
    check("a CREST setup's flags become its keywords and run types",
          done.keywords == ["GFN2-xTB", "ALPB(water)"]
          and done.run_types == ["Conformers", "NCI"]
          and done.charge == 1 and done.mult == 1 and done.nprocs == 8
          and done.coords_file == "mol.xyz",
          f"{done.keywords} {done.run_types} {done.charge} {done.mult} "
          f"{done.nprocs} {done.coords_file}")

    state = CrestState(path=P, stem="crest")
    state.command_line = ("/opt/crest/crest struc.xyz -gfnff -alpb h2o -T 4 "
                          "-uhf 1 -mquick -cinp c.inp")
    quick = crest_input(state)
    check("one-dash CREST flags, a full path to the program, its own threads",
          quick.keywords == ["GFN-FF", "ALPB(h2o)"]
          and quick.run_types == ["Conformers", "MQuick"]
          and quick.charge == 0 and quick.mult == 2
          and quick.nprocs == 4 and quick.coords_file == "struc.xyz",
          f"{quick.keywords} {quick.run_types} {quick.charge} {quick.mult} "
          f"{quick.nprocs} {quick.coords_file}")

    no_command = xtb_input(xtb_of(XTB_ERROR_LOG))
    no_log = crest_input(CrestState(path=P, stem="crest"))
    check("a run with no command line has no identity to read",
          no_command is None and no_log is None,
          f"{no_command} {no_log}")


def test_an_xtb_and_a_crest_report():
    print("\nan xtb or CREST run's report names its program and, for CREST, its ensemble")

    from orcamon.core.crestlog import CrestState, crest_input
    from orcamon.core.xtblog import XtbState, xtb_input

    now = 1_000_000.0
    P = Path("/nonexistent")

    def report_of(program, stem, state, inp, log=None, liveness=Liveness(False, "process")):
        # `Job.refresh`'s derivation, without the disk: a fed state never
        # stat-ed its log, so `has_out` is set by hand (XC10).
        job = Job(P, stem, Path("/"), label="x", program=program, log=log)
        job.state = state
        job.input = inp
        job.liveness = liveness
        job.parsed = True
        job.state.has_out = True
        job.status = compute_status(job.state, job.liveness, now)
        job.flags = attention(job.state, job.input, job.status, now)
        job.wall_time_s = job.state.wall_time_s
        return build_report(job, now=now)

    opt_state = XtbState(path=P, stem="xtb")
    opt_state.feed_text(XTB_OPT_LOG)
    opt = report_of("xtb", "xtb", opt_state, xtb_input(opt_state), log="xtb.out")
    check("an xtb report is an xtb run, with its cycles and its one imaginary mode",
          opt.program == "xtb"
          and opt.run_types == ["Opt", "Freq", "VeryTightOpt"]
          and opt.method == "GFN2-xTB ALPB(water)"
          and opt.charge == -1 and opt.mult == 2 and opt.nprocs == 4
          and opt.cycle == 3 and opt.max_cycles == 200
          and opt.energy_eh == -5.085021281017
          and abs(opt.delta_kj_mol - (-39.3825)) < 1e-3
          and opt.imaginary_freqs == [-183.34]
          and opt.conformers is None,
          f"{opt.program} {opt.run_types} {opt.method} {opt.charge} {opt.mult} "
          f"{opt.nprocs} {opt.cycle} {opt.max_cycles} {opt.energy_eh} "
          f"{opt.delta_kj_mol} {opt.imaginary_freqs} {opt.conformers}")

    check("its summary says xtb in the run row",
          render_summary_plain(opt).split("\n") == [
              "status   finished · 0:01:02",
              "run      xtb · Opt + Freq · VeryTightOpt",
              "level    GFN2-xTB",
              "solvent  ALPB(water)",
              "system   charge -1 · doublet",
              "threads  4",
              "result   converged at cycle 3/200",
              "imag     1 imaginary: -183.3 cm⁻¹",
              "energy   -5.085021 Eh",
              "! 1 imaginary frequency after a minimum search",
          ],
          render_summary_plain(opt))

    check("show's run line speaks for the program too",
          "xtb · Opt Freq VeryTightOpt  GFN2-xTB ALPB(water)"
          in render_plain(opt).split("\n"),
          render_plain(opt))

    done_state = CrestState(path=P, stem="crest")
    done_state.feed_text(CREST_DONE_LOG)
    done = report_of("crest", "crest", done_state, crest_input(done_state), log="crest.out")
    check("a finished CREST report carries the conformer count and the lowest energy",
          done.program == "crest" and done.conformers == 3
          and done.energy_eh == -12.51234
          and done.energy_label == "lowest conformer"
          and done.run_types == ["Conformers", "NCI"]
          and done._path_summary == "ensemble   3 conformers",
          f"{done.program} {done.conformers} {done.energy_eh} {done.energy_label} "
          f"{done.run_types} {done._path_summary!r}")

    check("its summary names CREST and the ensemble",
          render_summary_plain(done).split("\n") == [
              "status   finished · 1:02:03",
              "run      CREST · Conformers + NCI",
              "level    GFN2-xTB",
              "solvent  ALPB(water)",
              "system   charge +1 · singlet",
              "threads  8",
              "path     ensemble   3 conformers",
              "energy   -12.512340 Eh (lowest conformer)",
          ],
          render_summary_plain(done))

    killed_state = CrestState(path=P, stem="crest")
    killed_state.feed_text(CREST_KILLED_LOG)
    killed = report_of("crest", "crest", killed_state, crest_input(killed_state),
                       log="crest.out", liveness=Liveness(True, "process"))
    check("a running CREST report shows the stage it is in",
          killed._path_progress == "MTD iteration 2 · 1/6 MTDs"
          and killed.status == "running",
          f"{killed._path_progress!r} {killed.status}")

    no_log_state = XtbState(path=P, stem="xtb")
    no_log = report_of("xtb", "xtb", no_log_state, None)
    run_row = next(line for line in render_summary_plain(no_log).split("\n")
                   if line.startswith("run"))
    check("a run with no log says so in the run row",
          run_row == "run      xtb · no log found", run_row)


def test_scans_read_less():
    print("\none process-table read per scan, and discovery remembers what it read (D11)")
    import tempfile
    from orcamon.core import discovery, liveness

    calls = []

    def stub():
        calls.append(1)
        return []

    real = liveness._orca_entries
    liveness._orca_entries = stub
    try:
        liveness.ProcessProbe().snapshot()
        check("a process snapshot walks the process table once", len(calls) == 1,
              f"{len(calls)}")
        calls.clear()
        liveness.SlurmProbe()._processes()
        check("a SLURM probe's local fallback walks it once too", len(calls) == 1,
              f"{len(calls)}")
    finally:
        liveness._orca_entries = real

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "job.inp"
        first = b"! B97-3c\n* xyz 0 1\n*\n"
        path.write_bytes(first)
        st = path.stat()
        check("an ORCA input is recognized",
              discovery.looks_like_orca_input(path) is True)
        # Same length as the first write, so the cache key (which holds the
        # size) is the one already remembered.
        path.write_bytes(b"x" * (len(first) - 1) + b"\n")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        check("its answer is remembered for the same path, inode, size and mtime",
              discovery.looks_like_orca_input(path) is True)
        path.write_text("hello\n")
        check("a changed file is read again",
              discovery.looks_like_orca_input(path) is False)

    names = ["crest.out", "xtbopt.log", "run.xtbopt.log", "slurm-12.out",
             "job.property.txt", "notes.md"]
    answers = [discovery._is_candidate_log(name, set()) for name in names]
    check("the suffix tuple gives the candidate rule the same answers",
          answers == [True, False, False, True, False, False], f"{answers}")


def test_a_ring_shape_is_read():
    print("\nring shapes: the six-rings of the bond graph and the chairs among them (D11)")
    from orcamon.core.rings import is_chair, shape_changes, six_rings

    ring = (0, 1, 2, 3, 4, 5)
    check("six_rings reads the one ring in ring order, and the chair is a chair",
          six_rings(RING_CHAIR) == [ring] and is_chair(RING_CHAIR, ring) is True,
          f"{six_rings(RING_CHAIR)} {is_chair(RING_CHAIR, ring)}")
    check("the boat is not a chair", is_chair(RING_BOAT, ring) is False,
          f"{is_chair(RING_BOAT, ring)}")
    check("the chair-to-boat change is named once, and an unchanged ring is not",
          shape_changes(RING_CHAIR, RING_BOAT) == [(ring, True, False)]
          and shape_changes(RING_CHAIR, RING_CHAIR) == [],
          f"{shape_changes(RING_CHAIR, RING_BOAT)} {shape_changes(RING_CHAIR, RING_CHAIR)}")


def test_the_test_scripts_import_their_own_checkout():
    print("\nthe test scripts import the checkout they live in, not the "
          "editable install's (a git worktree stays isolated)")
    # The full run below executes this test again in a copy; the guard stops
    # that inner run from copying itself forever.
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    scripts = ("test_monitor.py", "test_orcamon.py", "test_harness.py")
    checkout = Path(HERE).resolve().parent
    with tempfile.TemporaryDirectory(prefix="orcamon_checkout_") as tmp:
        sandbox = Path(tmp)
        shutil.copytree(checkout / "src", sandbox / "src",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (sandbox / "tests").mkdir()
        for name in scripts:
            shutil.copy2(Path(HERE) / name, sandbox / "tests" / name)
        # Make the copy's orcamon say which checkout it is, so a run that
        # imported the installed checkout instead is visible in its output.
        init = sandbox / "src" / "orcamon" / "__init__.py"
        init.write_text(init.read_text()
                        + '\nprint("ORCAMON_CHECKOUT:", __file__)\n')
        own = f"{sandbox}/src/orcamon/__init__.py"

        # Executing a script's body (its sys.path setup, not its tests) then
        # importing orcamon names the checkout that script chose. This proves
        # the CLI script too, whose full suite would take minutes to run.
        probe = ("import runpy, subprocess, sys\n"
                 "runpy.run_path(sys.argv[1], run_name='probe')\n"
                 "import orcamon\n"
                 "print('PROBE_IMPORTED:', orcamon.__file__)\n"
                 "child = subprocess.run([sys.executable, '-c',\n"
                 "                        'import orcamon; print(orcamon.__file__)'],\n"
                 "                       capture_output=True, text=True)\n"
                 "print('CHILD_IMPORTED:', child.stdout.strip().splitlines()[-1])\n")
        for name in scripts:
            done = subprocess.run(
                [sys.executable, "-c", probe, str(sandbox / "tests" / name)],
                capture_output=True, text=True, cwd=sandbox)
            check(f"{name} puts its own checkout's src before the install",
                  done.returncode == 0
                  and f"PROBE_IMPORTED: {own}" in done.stdout,
                  (done.stdout + done.stderr)[-500:])
            # A child the script starts without setting PYTHONPATH inherits
            # the script's, so the copy is still the code under test (#325).
            check(f"and a child of {name} inherits that checkout",
                  done.returncode == 0 and f"CHILD_IMPORTED: {own}" in done.stdout,
                  (done.stdout + done.stderr)[-500:])

        # The fast script's documented command, run whole from the copy, is
        # green and names the copy's own checkout as the code it ran.
        done = subprocess.run([sys.executable, "tests/test_monitor.py"],
                              capture_output=True, text=True, cwd=sandbox,
                              env={**os.environ, "HERDR_ENV": "0",
                                   _NESTED_SUITE: "1"})
        out = done.stdout
        check("a full run from a copy is green on the copy's code",
              done.returncode == 0
              and out.rstrip().splitlines()[-1] == "0 failure(s)"
              and f"ORCAMON_CHECKOUT: {own}" in out,
              (out[-600:] + done.stderr[-300:]))


def test_named_tests_are_selected():
    print("\nthe runner picks tests by name substring, from one shared helper")
    names = ["test_a_multilayer_energy_is_the_total",
             "test_a_status_reads_in_five_letters",
             "test_the_job_tree_rows",
             "test_the_job_list_sorts"]
    check("no argument selects every listed test in order",
          select_tests(names, []) == (names, []),
          f"{select_tests(names, [])}")
    check("a word selects the tests whose name contains it",
          select_tests(names, ["job"]) == ([names[2], names[3]], []),
          f"{select_tests(names, ['job'])}")
    check("several words select their match, in listed order",
          select_tests(names, ["status", "tree"]) == ([names[1], names[2]], []),
          f"{select_tests(names, ['status', 'tree'])}")
    check("a word matching no test is reported, not ignored",
          select_tests(names, ["no_such_test"]) == ([], ["no_such_test"]),
          f"{select_tests(names, ['no_such_test'])}")
    check("a match and a typo select the match and report the typo",
          select_tests(names, ["tree", "typo"]) == ([names[2]], ["typo"]),
          f"{select_tests(names, ['tree', 'typo'])}")


def test_a_named_test_runs_alone():
    print("\na named test runs by itself")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    code, out = _run_script("test_monitor.py", "test_the_job_tree_rows")
    check("the named test runs and the run is green",
          code == 0
          and "the job list's rows are a pure function" in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])
    check("a test whose name was not given does not run",
          "a multilayer energy is the total" not in out
          and "ring shapes:" not in out,
          out[-400:])


def test_a_name_that_matches_no_test_fails():
    print("\na name that matches no test says so and fails")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    code, out = _run_script("test_monitor.py", "no_such_test_xyz")
    check("the run names the unmatched word and exits non-zero",
          code != 0 and "no test matches" in out and "no_such_test_xyz" in out,
          out[-400:])


def test_the_whole_suite_runs_with_no_arguments():
    print("\nthe documented no-argument command runs the whole suite")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    code, out = _run_script("test_monitor.py")
    check("the first and last registered tests both run, and the run is green",
          code == 0
          and "a multilayer energy is the total" in out
          and "ring shapes: the six-rings" in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])


def test_the_cli_script_selects_by_name_too():
    print("\nthe CLI script shares the same selection")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    code, out = _run_script("test_orcamon.py", "test_squeue_lines_parse")
    check("a named CLI test runs alone and green",
          code == 0
          and "squeue's lines parse" in out
          and "a JOB argument resolves to one job" not in out
          and out.rstrip().splitlines()[-1] == "0 failure(s)",
          out[-400:])
    code, out = _run_script("test_orcamon.py", "no_such_test_xyz")
    check("an unmatched word fails the CLI run too",
          code != 0 and "no test matches" in out and "no_such_test_xyz" in out,
          out[-400:])


def test_registration_failures_name_the_unlisted_and_the_undefined():
    print("\nregistration names a test missing from the list, and a dangling name")
    check("a defined test absent from the list is a failure",
          registration_failures(["test_a", "test_orphan"], ["test_a"])
          == ["unregistered test test_orphan"],
          f"{registration_failures(['test_a', 'test_orphan'], ['test_a'])}")
    check("a listed name with no function is a failure",
          registration_failures(["test_a"], ["test_a", "test_ghost"])
          == ["no test named test_ghost"],
          f"{registration_failures(['test_a'], ['test_a', 'test_ghost'])}")
    check("everything registered is no failure",
          registration_failures(["test_a", "test_b"], ["test_a", "test_b"]) == [],
          f"{registration_failures(['test_a', 'test_b'], ['test_a', 'test_b'])}")


def test_the_run_fails_tests_that_are_not_registered():
    print("\na missing or dangling registration fails the run by name")
    namespace = {"test_kept": lambda: None, "test_orphan": lambda: None,
                 "test_not_a_function": 5}
    failures = []
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = run_tests(["test_kept", "test_ghost", "test_not_a_function"],
                         [], namespace, failures)
    text = out.getvalue()
    check("a defined test not in the list is named as a failure",
          "unregistered test test_orphan" in failures, f"{failures}")
    check("a listed name with no function is named as a failure",
          "no test named test_ghost" in failures, f"{failures}")
    check("a listed name bound to a non-callable is named, not called",
          "no test named test_not_a_function" in failures, f"{failures}")
    check("the run fails and the summary names each",
          code == 1
          and "unregistered test test_orphan" in text
          and "no test named test_ghost" in text
          and "no test named test_not_a_function" in text, text)


def test_the_run_times_each_test():
    print("\n#303: the run prints its slowest tests, and the shares of time in the "
          "skill-eval harness and in tests that start a process")
    import json
    import time

    def test_quick():
        pass

    def test_slow():
        time.sleep(0.3)

    def test_starts_a_process():
        subprocess.run([sys.executable, "-c", "pass"], check=True)

    def test_runs_the_harness():
        # The path is only named, in a process that never reads it: the
        # runner tells a harness test by what it reaches, not by its name.
        subprocess.run([sys.executable, "-c", "pass", "docs/skill-evals/run.py"],
                       check=True)

    names = ["test_quick", "test_slow", "test_starts_a_process", "test_runs_the_harness"]
    namespace = dict(zip(names, (test_quick, test_slow, test_starts_a_process,
                                 test_runs_the_harness)))
    original = subprocess.Popen.__init__
    with tempfile.TemporaryDirectory() as tmp:
        record = os.path.join(tmp, "times.json")
        saved = os.environ.get("ORCAMON_TEST_TIMES")
        os.environ["ORCAMON_TEST_TIMES"] = record
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = run_tests(names, [], namespace, [])
        finally:
            if saved is None:
                os.environ.pop("ORCAMON_TEST_TIMES", None)
            else:
                os.environ["ORCAMON_TEST_TIMES"] = saved
        lines = out.getvalue().rstrip().splitlines()
        check("the run is green and the summary is still the last line",
              code == 0 and lines[-1] == "0 failure(s)", f"{lines[-3:]}")
        table = [line for line in lines if line.strip().endswith(tuple(names))]
        check("the table lists each test, the slowest first",
              len(table) == 4 and table[0].split()[-1] == "test_slow", f"{table}")
        slow = float(table[0].split()[0]) if table else 0.0
        check("the slow test's time is at least its sleep",
              slow >= 0.3, f"{table[:1]}")
        text = "\n".join(lines)
        check("the harness share counts the test that reached docs/skill-evals",
              "skill-eval harness: 1 test" in text, text[-600:])
        check("the process share counts both tests that started one",
              "start a process: 2 tests" in text, text[-600:])
        times = {row["test"]: row for row in json.load(open(record))}
        check("ORCAMON_TEST_TIMES writes every test's time, processes and kind",
              set(times) == set(names)
              and times["test_slow"]["seconds"] >= 0.3
              and times["test_starts_a_process"]["processes"] == 1
              and times["test_quick"]["processes"] == 0
              and times["test_runs_the_harness"]["harness"] is True
              and times["test_starts_a_process"]["harness"] is False,
              f"{times}")
    check("the run leaves subprocess.Popen as it found it",
          subprocess.Popen.__init__ is original)


def _standin_suite(folder, body, names, slow=()):
    """A test script of its own in `folder`, run through the real `run_script`,
    so the runner's tests see what a caller sees. Its tests find the folder in
    STANDIN. `slow` is the script's declared slow list; None declares none, as
    `test_harness.py` does."""
    path = Path(folder) / "suite.py"
    slow_line = "" if slow is None else f"SLOW_TESTS = {list(slow)!r}\n"
    slow_argument = "" if slow is None else ", SLOW_TESTS"
    path.write_text(
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {HERE!r})\n"
        "from test_monitor import run_script\n"
        "FAILURES = []\n"
        "STANDIN = Path(os.environ['STANDIN'])\n"
        "def check(label, ok):\n"
        "    print(('  pass  ' if ok else '  FAIL  ') + label)\n"
        "    if not ok:\n"
        "        FAILURES.append(label)\n"
        "def rendezvous(count, patience):\n"
        "    # Wait for `count` tests to run at once, each in its own process:\n"
        "    # only true parallelism gets past this.\n"
        "    (STANDIN / f'in-{os.getpid()}-{time.monotonic_ns()}').touch()\n"
        "    deadline = time.monotonic() + patience\n"
        "    while time.monotonic() < deadline:\n"
        "        if len(list(STANDIN.glob('in-*'))) >= count:\n"
        "            return True\n"
        "        time.sleep(0.01)\n"
        "    return False\n"
        + body + slow_line +
        f"\nTESTS = {list(names)!r}\n"
        "if __name__ == '__main__':\n"
        f"    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES{slow_argument}))\n")
    return path


def _standin_env(folder, **extra):
    """The environment of a stand-in run started as a person starts one: not
    nested, with no process count set."""
    env = {**os.environ, "STANDIN": str(folder), "TMPDIR": str(folder), **extra}
    if _NESTED_SUITE not in extra:
        env.pop(_NESTED_SUITE, None)
    if _JOBS_VARIABLE not in extra:
        env.pop(_JOBS_VARIABLE, None)
    return env


def _run_standin(path, *arguments, **extra):
    done = subprocess.run([sys.executable, str(path), *arguments],
                          capture_output=True, text=True, timeout=120,
                          env=_standin_env(path.parent, **extra))
    return done.returncode, done.stdout + done.stderr


def _meeting_tests(count, patience):
    """`count` tests that each wait for `count` tests to run at once, and fail
    if they do not within `patience` seconds."""
    names = [f"test_meet_{n}" for n in range(count)]
    body = "".join(f"def {name}():\n    check('{name} met', rendezvous({count}, {patience}))\n"
                   f"    print('pid', os.getpid())\n" for name in names)
    return body, names


def _quiet_check(label, ok, detail=""):
    """`check`, with the detail kept for a failure: these details quote a whole
    stand-in run, whose own FAIL lines would read as this suite's."""
    check(label, ok, "" if ok else detail)


def test_a_script_runs_its_tests_in_parallel_by_default():
    print("\nthe documented command runs its tests at once, with no flag")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    limit = min(8, _cpu_count())
    if limit < 2:
        _quiet_check("one CPU runs one process, so there is nothing to meet", True)
        return
    with tempfile.TemporaryDirectory() as tmp:
        # Twenty tests, the first `limit` of which meet: every worker there is
        # takes one, and the rest find the meeting already held.
        body, names = _meeting_tests(limit, 60)
        extra = [f"test_more_{n}" for n in range(20 - limit)]
        body += "".join(f"def {name}():\n    rendezvous({limit}, 60)\n"
                        f"    print('pid', os.getpid())\n" for name in extra)
        path = _standin_suite(tmp, body, names + extra)
        code, out = _run_standin(path)
        pids = {line for line in out.splitlines() if line.startswith("pid ")}
        _quiet_check("the tests met, so they ran at once, and the run is green",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])
        _quiet_check(f"the default is the smaller of 8 and the CPU count: {limit} workers here",
              len(pids) == limit, f"{sorted(pids)}")


def test_jobs_sets_the_process_count_and_the_flag_wins():
    print("\n--jobs and the environment variable set the process count")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        body, names = _meeting_tests(3, 60)
        path = _standin_suite(folder, body, names)
        code, out = _run_standin(path, "--jobs", "3")
        _quiet_check("--jobs 3 runs three tests at once", code == 0, out[-500:])
        for marker in folder.glob("in-*"):
            marker.unlink()
        code, out = _run_standin(path, **{_JOBS_VARIABLE: "3"})
        _quiet_check("the environment variable runs three tests at once", code == 0, out[-500:])
        for marker in folder.glob("in-*"):
            marker.unlink()

        body, names = _meeting_tests(2, 0.2)
        path = _standin_suite(folder, body, names)
        for label, arguments, extra in (
                ("--jobs 1", ("--jobs", "1"), {}),
                ("--jobs=1", ("--jobs=1",), {}),
                ("--jobs 1 over the variable", ("--jobs", "1"), {_JOBS_VARIABLE: "2"}),
                ("the variable at 1", (), {_JOBS_VARIABLE: "1"}),
                ("a script a test starts", (), {_NESTED_SUITE: "1"})):
            for marker in folder.glob("in-*"):
                marker.unlink()
            code, out = _run_standin(path, *arguments, **extra)
            pids = {line for line in out.splitlines() if line.startswith("pid ")}
            _quiet_check(f"{label} runs in one process, one test after another",
                  code == 1 and len(pids) == 1, out[-500:])


def test_a_bad_process_count_fails_the_run_and_runs_nothing():
    print("\na process count that is not a whole number above zero is named")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, "def test_a():\n    print('a ran')\n", ["test_a"])
        for arguments, extra, named in ((("--jobs", "0"), {}, "--jobs"),
                                        (("--jobs", "many"), {}, "--jobs"),
                                        (("--jobs",), {}, "--jobs"),
                                        ((), {_JOBS_VARIABLE: "many"}, _JOBS_VARIABLE)):
            code, out = _run_standin(path, *arguments, **extra)
            last = out.rstrip().splitlines()[-1]
            _quiet_check(f"{arguments or extra} fails, names its source and runs no test",
                  code == 1 and last.startswith("1 failure(s)") and named in last
                  and "a ran" not in out, out[-300:])


def test_fast_leaves_out_the_declared_slow_tests():
    print("\n--fast runs every test but the declared slow tests, and a name still selects one")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    names = ["test_quick", "test_slow_one", "test_other"]
    body = "".join(f"def {name}():\n    print('ran {name}')\n" for name in names)
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names, slow=["test_slow_one"])
        code, out = _run_standin(path, "--fast")
        _quiet_check("--fast leaves the slow test out and the run is green",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)"
              and "ran test_quick" in out and "ran test_other" in out
              and "ran test_slow_one" not in out, out[-500:])
        code, out = _run_standin(path, "--fast", "test_slow_one")
        _quiet_check("--fast NAME runs the fast tier plus the named slow test",
              code == 0 and all(f"ran {name}" in out for name in names), out[-500:])
        code, out = _run_standin(path, "test_slow_one")
        _quiet_check("a name without --fast still selects only what it matches",
              code == 0 and "ran test_slow_one" in out and "ran test_quick" not in out,
              out[-500:])
        code, out = _run_standin(path, "--fast", "no_such_test")
        _quiet_check("a --fast run still fails a name that matches no test",
              code == 1 and "no test matches 'no_such_test'" in out.rstrip().splitlines()[-1],
              out[-300:])


def test_an_undeclared_test_over_the_process_line_fails_a_full_run():
    print("\na full run fails a test that starts 100 processes unless the slow list declares it")
    if os.environ.get(_NESTED_SUITE) == "1":
        return

    def starts(count):
        return (f"def test_starts_{count}():\n"
                f"    for _ in range({count}):\n"
                "        subprocess.run(['true'])\n"
                f"    check('{count} processes started', True)\n")

    names = ["test_starts_99", "test_starts_100"]
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, starts(99) + starts(100), names)
        code, out = _run_standin(path)
        last = out.rstrip().splitlines()[-1]
        _quiet_check("99 passes and 100 fails the full run, which names the test",
              code == 1 and last.startswith("1 failure(s)")
              and "test_starts_100" in last and "test_starts_99" not in last, out[-500:])
        _quiet_check("both tests ran and their own checks passed",
              "pass  99 processes started" in out
              and "pass  100 processes started" in out, out[-500:])
        code, out = _run_standin(path, "--fast")
        _quiet_check("--fast runs the same test without the process check",
              code == 0 and "100 processes started" in out
              and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])
        code, out = _run_standin(path, "test_starts_100")
        _quiet_check("a named selection runs it without the process check",
              code == 0 and out.rstrip().splitlines()[-1] == "0 failure(s)", out[-500:])


def test_a_slow_name_that_is_not_listed_fails_the_run():
    print("\na slow-list name that is not a listed test fails the run by name")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, "def test_a():\n    print('a ran')\n", ["test_a"],
                              slow=["test_ghost"])
        code, out = _run_standin(path)
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run exits 1 and the summary names the unlisted slow test",
              code == 1 and last.startswith("1 failure(s)") and "test_ghost" in last,
              out[-400:])
        _quiet_check("the listed test still runs", "a ran" in out, out[-400:])


def test_fast_on_a_script_without_a_slow_list_is_refused():
    print("\n--fast on test_harness.py says why and runs nothing")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    code, out = _run_script("test_harness.py", "--fast")
    last = out.rstrip().splitlines()[-1]
    check("the run exits non-zero and the summary names the reason",
          code != 0 and last.startswith("1 failure(s)") and "declares no slow list" in last,
          out[-600:])
    check("it says which script has no fast tier and runs no test",
          "test_harness.py declares no slow list" in out and "slowest" not in out,
          out[-600:])


def test_each_selected_test_runs_once_and_its_output_stays_together():
    print("\nworkers run each test once, keep its output whole and record its time")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    import json

    names = ["test_one", "test_one_more", "test_one_more_again", "test_two", "test_three"]
    body = "".join(f"def {name}():\n    print('begin {name}')\n    time.sleep(0.2)\n"
                   f"    print('end {name}')\n" for name in names[:-1])
    # The last test starts a process, whose output and count the worker keeps.
    body += ("def test_three():\n    print('begin test_three')\n"
             "    subprocess.run([sys.executable, '-c', \"print('child test_three')\"])\n"
             "    print('end test_three')\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names)
        record = Path(tmp) / "times.json"
        code, out = _run_standin(path, "--jobs", "3", ORCAMON_TEST_TIMES=str(record))
        lines = out.splitlines()
        _quiet_check("the run is green and the summary is the last line",
              code == 0 and lines[-1] == "0 failure(s)", out[-500:])
        _quiet_check("each test ran exactly once, though one name is part of another",
              all(lines.count(f"begin {name}") == 1 for name in names), out[-500:])
        _quiet_check("no other test's line falls inside a test's output",
              all(lines.index(f"end {name}") - lines.index(f"begin {name}") == 1
                  for name in names[:-1]), out[-500:])
        _quiet_check("a child's output stays inside its test's",
              lines.index("begin test_three") + 1 == lines.index("child test_three")
              == lines.index("end test_three") - 1, out[-500:])
        rows = {row["test"]: row for row in json.loads(record.read_text())}
        _quiet_check("the time record covers every test, in listed order",
              [row["test"] for row in json.loads(record.read_text())] == names, f"{rows}")
        _quiet_check("the time record counts a worker's process starts",
              rows["test_three"]["processes"] == 1 and rows["test_two"]["processes"] == 0
              and rows["test_two"]["seconds"] >= 0.2, f"{rows}")
        _quiet_check("the slowest-tests table covers all the workers",
              f"slowest {len(names)} of {len(names)} tests" in out, out[-500:])

        code, out = _run_standin(path, "--jobs", "3", "test_one")
        lines = out.splitlines()
        _quiet_check("a pattern selects as it does today, each match once",
              code == 0 and all(lines.count(f"begin {name}") == 1 for name in names[:3])
              and "begin test_two" not in lines, out[-500:])
        code, out = _run_standin(path, "--jobs", "3", "test_one", "no_such_test")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("a pattern matching nothing still fails the run by name",
              code == 1 and "no test matches 'no_such_test'" in last, out[-300:])


def test_a_failure_in_a_worker_fails_the_run_by_name():
    print("\na check that fails in a worker reaches the parent's summary")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    body = ("def test_good():\n    check('fine', True)\n"
            "def test_bad():\n    check('the wrong reading', False)\n"
            "def test_worse():\n    check('another wrong reading', False)\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, ["test_good", "test_bad", "test_worse"])
        code, out = _run_standin(path, "--jobs", "2")
        _quiet_check("the run exits 1 and the last line names both failures, in listed order",
              code == 1 and out.rstrip().splitlines()[-1]
              == "2 failure(s): the wrong reading, another wrong reading", out[-500:])
        _quiet_check("the failing check's own line is printed", "  FAIL  the wrong reading" in out,
              out[-500:])


def test_a_dead_worker_fails_its_test_and_the_others_still_run():
    print("\na crash can never read as a green run, and costs only the test it hit")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    others = [f"test_other_{n}" for n in range(6)]
    body = ("def test_exits():\n    print('about to exit')\n    os._exit(3)\n"
            "def test_raises():\n    raise ValueError('a broken test')\n"
            "def test_quits():\n    raise SystemExit(0)\n"
            + "".join(f"def {name}():\n    print('ran {name}')\n" for name in others))
    names = ["test_exits", "test_raises", "test_quits", *others]
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, names)
        # Three deaths on two workers: each has to be replaced for the rest to run.
        code, out = _run_standin(path, "--jobs", "2")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run exits 1 and names all three tests",
              code == 1 and last.startswith("3 failure(s)")
              and all(f"{name}: its worker died" in last
                      for name in ("test_exits", "test_raises", "test_quits")), out[-700:])
        _quiet_check("the exit code is named", "test_exits: its worker died (exit 3)" in last, last)
        _quiet_check("every other test still ran",
              all(f"ran {name}" in out for name in others), out[-700:])
        _quiet_check("the dead test's own output and traceback are printed",
              "about to exit" in out and "ValueError: a broken test" in out, out[-700:])
        _quiet_check("nothing is left in the temporary folder",
              not list(Path(tmp).glob("orcamon-workers-*")), f"{list(Path(tmp).iterdir())}")


def test_a_worker_that_cannot_start_loses_no_test():
    print("\na selected test that never ran fails the run")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(
            tmp, "if 'ORCAMON_TEST_WORKER_CHANNEL' in os.environ:\n    os._exit(7)\n"
                 "def test_a():\n    print('a ran')\n"
                 "def test_b():\n    print('b ran')\n"
                 "def test_c():\n    print('c ran')\n",
            ["test_a", "test_b", "test_c"])
        code, out = _run_standin(path, "--jobs", "2")
        last = out.rstrip().splitlines()[-1]
        _quiet_check("the run fails and names every test, none silently lost",
              code == 1 and last.startswith("3 failure(s)")
              and all(name in last for name in ("test_a", "test_b", "test_c")), out[-500:])


def _process_is_gone(pid):
    """Whether a process has ended; a zombie has, it only waits to be reaped."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


def test_stopping_the_run_stops_its_workers_and_their_children():
    print("\na run cut by timeout, Ctrl-C or a kill leaves nothing behind")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    import signal
    import time

    body = "".join(
        f"def test_hold_{n}():\n"
        "    child = subprocess.Popen(['sleep', '120'])\n"
        f"    (STANDIN / 'held-{n}').write_text(f'{{os.getpid()}} {{child.pid}}')\n"
        "    time.sleep(120)\n" for n in range(2))
    for number, tidy in ((signal.SIGTERM, True), (signal.SIGINT, True),
                         (signal.SIGHUP, True), (signal.SIGKILL, False)):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = _standin_suite(folder, body, ["test_hold_0", "test_hold_1"])
            run = subprocess.Popen([sys.executable, str(path), "--jobs", "2"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=_standin_env(folder))
            deadline = time.monotonic() + 30
            while (time.monotonic() < deadline
                   and len([p for p in folder.glob("held-*") if p.read_text()]) < 2):
                time.sleep(0.02)
            pids = [int(word) for held in folder.glob("held-*")
                    for word in held.read_text().split()]
            run.send_signal(number)
            run.wait(timeout=30)
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not all(map(_process_is_gone, pids)):
                time.sleep(0.05)
            name = signal.Signals(number).name
            _quiet_check(f"{name} ends both workers and their children",
                  len(pids) == 4 and all(map(_process_is_gone, pids)),
                  f"{[(pid, _process_is_gone(pid)) for pid in pids]}")
            if tidy:
                _quiet_check(f"{name} leaves the workers' folders removed",
                      not list(folder.glob("orcamon-workers-*")),
                      f"{list(folder.iterdir())}")


def test_each_worker_has_its_own_folders():
    print("\nworkers cannot affect each other or read a person's settings")
    if os.environ.get(_NESTED_SUITE) == "1":
        return
    body = "".join(
        f"def test_show_{n}():\n"
        "    rendezvous(2, 60)\n"
        "    for name in ('XDG_CACHE_HOME', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME', 'TMPDIR'):\n"
        "        print(name, os.environ[name], os.path.isdir(os.environ[name]))\n"
        for n in range(2))
    with tempfile.TemporaryDirectory() as tmp:
        path = _standin_suite(tmp, body, ["test_show_0", "test_show_1"])
        person = {f"XDG_{kind}_HOME": f"/nonexistent/person/{kind}"
                  for kind in ("CACHE", "STATE", "CONFIG")}
        code, out = _run_standin(path, "--jobs", "2", **person)
        seen = {}
        for line in out.splitlines():
            words = line.split()
            if len(words) == 3 and words[0] in (*person, "TMPDIR"):
                seen.setdefault(words[0], []).append((words[1], words[2]))
        _quiet_check("the run is green and all four folders are shown for both workers",
              code == 0 and len(seen) == 4 and all(len(v) == 2 for v in seen.values()), out[-500:])
        for name, values in seen.items():
            _quiet_check(f"each worker's {name} is its own, exists, and sits in the run's temporary folder",
                  values[0][0] != values[1][0]
                  and all(flag == "True" and folder.startswith(tmp) for folder, flag in values),
                  f"{values}")


def _top_level_names(path):
    """The names a script defines at its top level: functions, classes and
    assignment targets. A name bound inside a function is not a definition of
    the module, and neither is an import, so neither counts."""
    import ast

    def assigned(target):
        if isinstance(target, ast.Name):
            return {target.id}
        if isinstance(target, (ast.Tuple, ast.List)):
            return {name for element in target.elts for name in assigned(element)}
        return set()

    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names |= assigned(target)
        elif isinstance(node, ast.AnnAssign):
            names |= assigned(node.target)
    return names


def test_the_suites_share_only_the_runner_scaffolding():
    print("\nthe two suites define the same top-level name only for the runner "
          "scaffolding each standalone script must carry")
    from pathlib import Path

    scripts = ("test_monitor.py", "test_orcamon.py")
    scaffolding = {"check", "FAILURES", "TESTS", "HERE", "SLOW_TESTS"}
    # The two suites are separate scripts, never imported into one
    # interpreter, so a cross-file name clash has no runtime observer: their
    # sources are the only seam that can see it.
    shared = set.intersection(*(_top_level_names(Path(HERE) / name)
                                for name in scripts))
    extra = sorted(shared - scaffolding)
    missing = sorted(scaffolding - shared)
    detail = "; ".join(
        f"{what}: {', '.join(found)}"
        for what, found in (("extra shared name(s)", extra),
                            ("scaffolding missing from the intersection", missing))
        if found)
    check("the only names defined in both suites are check, FAILURES, TESTS, HERE "
          "and SLOW_TESTS", shared == scaffolding, detail)
    # The harness suite imports its check and FAILURES from the CLI suite and
    # defines its own TESTS and HERE: past those, it shares no name (#303).
    harness = _top_level_names(Path(HERE) / "test_harness.py")
    extra = {name: sorted((harness & _top_level_names(Path(HERE) / name)) - scaffolding)
             for name in scripts}
    check("the harness suite shares only that scaffolding with either",
          not any(extra.values()), f"{extra}")


def test_an_environment_file_parses_and_refuses_a_bad_line():
    print("\n.orcamon.env parses KEY=VALUE lines and refuses a malformed one by line")
    import tempfile
    from pathlib import Path

    from orcamon.core import envfile

    values = envfile.parse(
        "# a comment\n"
        "\n"
        "XTBEXE=/opt/xtb/bin/xtb\n"
        "  OMP_STACKSIZE=8G  \n"
        "BLANK=\n")
    check("blank lines and # comments are skipped, surrounding space trimmed, "
          "and a value may be empty",
          values == {"XTBEXE": "/opt/xtb/bin/xtb", "OMP_STACKSIZE": "8G", "BLANK": ""},
          f"{values}")

    try:
        envfile.parse("GOOD=1\nnot a line\n")
        error = ""
    except envfile.EnvFileError as exc:
        error = str(exc)
    try:
        envfile.parse("export X=1\n")
        key_error = ""
    except envfile.EnvFileError as exc:
        key_error = str(exc)
    check("a line that is not KEY=VALUE is refused with its number, as is a "
          "key that is no shell name",
          "line 2" in error and "line 1" in key_error,
          f"{error!r} {key_error!r}")

    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "nope.env"
        empty = Path(tmp) / "empty.env"
        empty.write_text("# nothing set\n")
        check("a missing file reads as None, a file with no keys as empty",
              envfile.read(missing) is None and envfile.read(empty) == {},
              f"{envfile.read(missing)} {envfile.read(empty)}")


def test_the_frame_pacer_answers_the_interval_plain_numbers_show():
    print("\nthe text pane's frame pacer answers the interval a frame cost calls for (#167)")
    from orcamon.tui.pacer import FramePacer

    ceiling = 1.0 / 24

    def paced(count, seconds, before=()):
        """A fresh pacer fed `before`, then `count` frames of `seconds`."""
        pacer = FramePacer()
        for frame in before:
            pacer.feed(frame)
        for _ in range(count):
            pacer.feed(seconds)
        return pacer.interval()

    check("before any frame is timed it answers the ceiling",
          abs(FramePacer().interval() - ceiling) < 1e-9,
          f"{FramePacer().interval()}")
    check("eight 5 ms frames still get the ceiling",
          abs(paced(8, 0.005) - ceiling) < 1e-9, f"{paced(8, 0.005)}")
    check("eight 20 ms frames still get the ceiling",
          abs(paced(8, 0.020) - ceiling) < 1e-9, f"{paced(8, 0.020)}")
    check("eight 30 ms frames get twice their build time, 60 ms",
          abs(paced(8, 0.030) - 0.060) < 0.001, f"{paced(8, 0.030)}")
    check("eight 200 ms frames stop at the floor, 100 ms",
          abs(paced(8, 0.200) - 0.100) < 1e-9, f"{paced(8, 0.200)}")
    one_slow = (0.005,) * 10 + (0.200,)
    check("one 200 ms frame among ten 5 ms ones does not drop the rate",
          abs(paced(0, 0, one_slow) - ceiling) < 1e-9, f"{paced(0, 0, one_slow)}")
    recovered = paced(8, 0.005, before=(0.200,) * 8)
    check("eight cheap frames after a sustained slowdown bring the ceiling back",
          abs(recovered - ceiling) < 1e-9, f"{recovered}")


def test_the_frame_pacer_paces_by_the_wire_backlog():
    print("\nthe text pane's pacer slows only for a wire that is really behind, "
          "and comes back at once")
    from orcamon.tui.pacer import FramePacer

    ceiling = 1.0 / 24
    cap = FramePacer.WIRE_MAX_S

    def paced(count, seconds, backlog):
        """A fresh pacer fed `count` frames, each preceded by `backlog`."""
        pacer = FramePacer()
        for _ in range(count):
            pacer.backlog(backlog)
            pacer.feed(seconds)
        return pacer

    one = FramePacer()
    one.backlog(3)
    one.feed(0.005)
    check("(a) one frame with backlog 3 waits longer than eight 5 ms builds alone",
          one.interval() > paced(8, 0.005, 0).interval(), f"{one.interval()}")

    depth = FramePacer()
    highest = 0.0
    for _ in range(20):
        depth.backlog(3)
        depth.feed(0.005)
        highest = max(highest, depth.interval())
    check("(b) twenty backlogged frames reach the 0.25 s cap and never exceed it",
          abs(depth.interval() - cap) < 1e-9 and highest <= cap,
          f"{depth.interval()} {highest}")

    drained = FramePacer()
    for _ in range(20):
        drained.backlog(3)
    frames = 0
    while abs(drained.interval() - ceiling) > 1e-9 and frames < 6:
        drained.backlog(0)
        frames += 1
    check("(c) from the cap, three drained frames bring back 1/24 s",
          frames <= 3 and abs(drained.interval() - ceiling) < 1e-9,
          f"{frames} {drained.interval()}")

    in_flight = FramePacer()
    for _ in range(8):
        in_flight.backlog(1)
        in_flight.feed(0.005)
    check("(d) a queue one frame deep is the frame in flight: eight of them "
          "leave the ceiling alone", abs(in_flight.interval() - ceiling) < 1e-9,
          f"{in_flight.interval()}")

    marginal = FramePacer()
    for _ in range(10):
        marginal.backlog(3)
        marginal.backlog(0)
    check("(e) a wire behind every second frame (ten times) stays at the "
          "ceiling instead of ratcheting up",
          abs(marginal.interval() - ceiling) < 1e-9, f"{marginal.interval()}")

    idle = FramePacer()
    for _ in range(20):
        idle.backlog(3)
    idle.backlog(0, idle=FramePacer.IDLE_S)
    check("(f) the burst after an idle gap starts from the ceiling",
          abs(idle.interval() - ceiling) < 1e-9, f"{idle.interval()}")

    slow = paced(8, 0.200, 0)
    check("(g) eight 200 ms builds with a drained queue still answer 0.100 s",
          abs(slow.interval() - 0.100) < 1e-9, f"{slow.interval()}")


def test_an_orca_job_shows_its_input_file():
    print("\na job's input_text is its ORCA input file and its exact text")
    import tempfile

    text = "! B97-3c SP\n%pal nprocs 4 end\n* xyz 0 1\nO 0.0 0.0 0.0\n*\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "opt"
        d.mkdir()
        (d / "opt.inp").write_text(text)
        job = Job(d, "opt", d.parent)

        shown = job.input_text()
        check("an ORCA job gives opt.inp and the file's exact text",
              shown is not None and shown.title == "opt.inp"
              and shown.text == text and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_toml_job_shows_its_toml():
    print("\na CREST job's input_text is its own TOML input")
    import tempfile

    toml = ('# t\n'
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            'threads = 4\n'
            '\n'
            '[calculation]\n'
            '\n'
            '[[calculation.level]]\n'
            'method = "gfnff"\n'
            'chrg = 0\n'
            'uhf = 0\n'
            'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text(toml)
        job = Job(d, "job", d.parent, program="crest")

        shown = job.input_text()
        check("a CREST TOML job gives job.toml and its exact text",
              shown is not None and shown.title == "job.toml"
              and shown.text == toml and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_command_file_shows_its_line():
    print("\na one-line .crest job's input_text is that line")
    import tempfile

    line = "crest job.xyz --gfn2 --alpb water -T 8\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.crest").write_text(line)
        job = Job(d, "job", d.parent, program="crest")

        shown = job.input_text()
        check("a CREST job with no TOML gives job.crest and its line",
              shown is not None and shown.title == "job.crest"
              and shown.text == line and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_an_xtb_job_shows_its_command_line():
    print("\nan xtb run's input_text is its .xtb command line")
    import tempfile

    line = "xtb mol.xyz --ohess vtight --alpb water\n"
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "mol"
        d.mkdir()
        (d / "mol.xtb").write_text(line)
        job = Job(d, "mol", d.parent, program="xtb")

        shown = job.input_text()
        check("an xtb job gives mol.xtb and its line",
              shown is not None and shown.title == "mol.xtb"
              and shown.text == line and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_run_with_no_job_file_shows_the_echoed_toml():
    print("\na CREST run with no job file falls back to the TOML in its log")
    import tempfile

    echoed = ('input = "job.xyz"\n'
              'runtype = "ancopt"\n'
              'threads = 4\n'
              'constraints = "job.xcontrol"\n'
              '\n'
              '[calculation]\n'
              '\n'
              '[[calculation.level]]\n'
              'method = "gfnff"\n'
              'chrg = 0\n'
              'uhf = 0\n'
              'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the echo is shown, titled as the log's copy",
              shown is not None and shown.title == "crest.out (echoed TOML)"
              and shown.text == echoed and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_crest_job_file_wins_over_the_echo():
    print("\na CREST job's file on disk wins over the TOML its log echoes")
    import tempfile

    disk = ('# the file on disk\n'
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            'threads = 2\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text(disk)
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the disk TOML's text and plain title are shown",
              job.state.toml_text is not None and job.state.toml_text != disk
              and shown is not None and shown.title == "job.toml"
              and shown.text == disk and shown.truncated is False
              and shown.error is None,
              f"{job.state.toml_text!r} {shown}")


def test_a_non_crest_toml_falls_back_to_the_echo():
    print("\na CREST run whose .toml is not a job file falls back to the echo")
    import tempfile

    echoed = ('input = "job.xyz"\n'
              'runtype = "ancopt"\n'
              'threads = 4\n'
              'constraints = "job.xcontrol"\n'
              '\n'
              '[calculation]\n'
              '\n'
              '[[calculation.level]]\n'
              'method = "gfnff"\n'
              'chrg = 0\n'
              'uhf = 0\n'
              'alpb = "water"\n')
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "job"
        d.mkdir()
        (d / "job.toml").write_text("[tool.x]\na = 1\n")
        (d / "crest.out").write_text(CREST_TOML_OPT_LOG)
        job = Job(d, "job", d.parent, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))

        shown = job.input_text()
        check("the .toml is no job file, so the echo is shown",
              shown is not None and shown.title == "crest.out (echoed TOML)"
              and shown.text == echoed and shown.truncated is False
              and shown.error is None,
              f"{shown}")


def test_a_job_with_no_input_shows_nothing():
    print("\ninput_text is None for every job with no input file to show")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        orca = root / "orca"
        orca.mkdir()
        (orca / "opt.out").write_text("SCF SETTINGS\n")
        check("an ORCA job with no .inp beside its .out gives None",
              Job(orca, "opt", root).input_text() is None,
              f"{Job(orca, 'opt', root).input_text()}")

        xtb = root / "xtb"
        xtb.mkdir()
        (xtb / "mol.out").write_text(XTB_OPT_LOG)
        check("an xtb run with a log and no .xtb gives None",
              Job(xtb, "mol", root, program="xtb", log="mol.out").input_text() is None,
              f"{Job(xtb, 'mol', root, program='xtb', log='mol.out').input_text()}")

        crest = root / "crest"
        crest.mkdir()
        (crest / "crest.out").write_text(CREST_DONE_LOG)
        job = Job(crest, "job", root, label="job", program="crest", log="crest.out")
        job.refresh(Liveness(False, "process"))
        check("a CREST run whose log echoed no TOML and with no job file gives None",
              job.state.toml_text is None and job.input_text() is None,
              f"{job.state.toml_text!r} {job.input_text()}")


def test_the_input_text_is_bounded_to_one_mib():
    print("\nan input file is read to at most 1 MiB, with a truncation line")
    import tempfile

    limit = 1024 * 1024
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "big"
        d.mkdir()
        (d / "opt.inp").write_bytes(b"a" * (limit + 10))
        shown = Job(d, "opt", d.parent).input_text()
        check("a file over 1 MiB gives its first 1 MiB and the truncation line",
              shown is not None and shown.text == "a" * limit + "\n… truncated at 1 MiB"
              and shown.truncated is True and shown.error is None,
              f"{(shown and (shown.truncated, len(shown.text), shown.text[-30:]))}")

        whole = Path(tmp) / "whole"
        whole.mkdir()
        (whole / "opt.inp").write_bytes(b"b" * limit)
        shown = Job(whole, "opt", whole.parent).input_text()
        check("a file of exactly 1 MiB is whole",
              shown is not None and shown.text == "b" * limit
              and shown.truncated is False and shown.error is None,
              f"{(shown and (shown.truncated, len(shown.text)))}")


def test_an_unreadable_input_is_an_error_not_a_raise():
    print("\nan input that cannot be read is reported, never raised")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "dir"
        d.mkdir()
        (d / "opt.inp").mkdir()
        shown = Job(d, "opt", d.parent).input_text()
        check("a directory named opt.inp gives an error and no text",
              isinstance(shown, InputText) and shown.text == ""
              and isinstance(shown.error, str) and shown.error
              and shown.truncated is False,
              f"{shown}")

        bad = Path(tmp) / "binary"
        bad.mkdir()
        (bad / "opt.inp").write_bytes(b"\xff\xfe")
        shown = Job(bad, "opt", bad.parent).input_text()
        check("invalid UTF-8 decodes with replacement instead of raising",
              shown is not None and "\ufffd" in shown.text
              and shown.error is None and shown.truncated is False,
              f"{shown}")


# Every test this script runs, in order. The entry point runs only this list,
# so a test left out of it never runs.
def test_the_pair_session_keeps_one_map_from_drawn_atom_to_job():
    print("\nthe pair state is one value: the two jobs' atoms in one list, and a "
          "total map from every drawn atom to its own job and number (#243)")
    from orcamon.core.report import geometry_shown
    from orcamon.tui.editsession import EditSession

    first = _session_job(cycles=1)
    second = _session_job(stem="other", cycles=1)
    first_atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0)]
    second_atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
                    ("H", -0.36, 1.03, 0.0)]

    session = EditSession()
    session.show(first, None)
    session.set_picks((1,))
    session.set_group({0, 1})
    outcome = session.show_pair(first, None, "first", first_atoms,
                                second, "second", second_atoms,
                                first_picks=(1,), second_picks=(2,))

    check("showing a pair reports the change and draws exactly the two jobs' atoms",
          outcome.changed and outcome.shown_changed
          and [atom[0] for atom in session.atoms] == ["O", "H", "C", "H", "H"]
          and session.atoms[:len(first_atoms)] == first_atoms
          and session.atoms[len(first_atoms):] == second_atoms,
          f"{outcome} {session.atoms}")
    pair = session.pair
    check("every drawn atom maps to exactly one (job, number), and the number is "
          "inside that job's atom count",
          pair is not None and len(pair.owners) == len(pair.atoms)
          and all(pair.owners[index] == (("first", index) if index < len(first_atoms)
                                         else ("second", index - len(first_atoms)))
                  for index in range(len(pair.atoms)))
          and [number for _label, number in pair.owners]
          == [0, 1, 0, 1, 2],
          f"{None if pair is None else pair.owners}")
    check("the label map numbers each atom in its own job, not in the drawn list",
          pair is not None
          and pair.label_map() == {0: 0, 1: 1, 2: 0, 3: 1, 4: 2},
          f"{None if pair is None else pair.label_map()}")
    check("the picks are the two requests' own numbers, drawn indices in pick order",
          session.picks == (1, len(first_atoms) + 2), f"{session.picks}")
    check("the old group is gone, the pair draws no QM split, and the first job's "
          "atoms come first",
          session.group == frozenset() and session.qm_region(first) is None
          and session.atoms_for(first, None) is session.pair.atoms,
          f"{session.group} {session.qm_region(first)}")

    # Thread-safety, pinned rather than shown: a drawing worker reads the
    # session from its own thread, so it must never see the new pair beside
    # the old picks or group. A test cannot schedule that interleaving, so it
    # pins the order in `show_pair`: the old state clears before the one
    # `PairState` is assigned, the way `show` orders a new job.
    source = (Path(__file__).resolve().parents[1]
              / "src" / "orcamon" / "tui" / "editsession.py").read_text()
    body = source[source.index("    def show_pair("):source.index("    def clear_pair(")]
    check("show_pair clears the old picks and group before it assigns the pair",
          body.index("self.picks = ()") < body.index("self.pair = PairState(")
          and body.index("self.group = frozenset()") < body.index("self.pair = PairState("),
          "the pair is assigned before the old state is cleared")

    check("the same job and point leave the pair alone",
          session.show(first, None).shown_changed is False
          and session.pair is not None, f"{session.pair}")
    check("another point of the same job leaves the pair",
          session.show(first, first.state.points[0]).shown_changed
          and session.pair is None and session.picks == (),
          f"{session.pair} {session.picks}")

    session.show_pair(first, None, "first", first_atoms, second, "second",
                      second_atoms, first_picks=(0,), second_picks=(1,))
    outcome = session.clear_pair()
    check("leaving the pair keeps the first job drawn as the single job it is",
          outcome.changed and session.pair is None and session.picks == ()
          and session.atoms == geometry_shown(first, None)[0],
          f"{outcome} {session.atoms}")


def test_the_pair_session_refuses_every_write_with_one_notice():
    print("\nthe pair view refuses every edit, group action, QM-region change and "
          "w with the one picks-only outcome (#243)")
    from orcamon.core import edit as geometry_edit
    from orcamon.tui.editsession import EditSession, PendingEdit

    expected = "picks only: the pair view is read-only apart from the picks"
    first = _session_job(atoms=[("C", 0.0, 0.0, 0.0), ("C", 3.0, 0.0, 0.0)],
                         cycles=1)
    second = _session_job(stem="other", cycles=1)
    base = first.state.points[-1].atoms
    picks = (0, 1)
    result = geometry_edit.set_value(base, picks, 2.5)
    edit = PendingEdit(job=first, base=base, picked=picks, target=2.5,
                       result=result, action=geometry_edit.set_text(picks, result),
                       where="latest")

    session = EditSession()
    session.show_pair(first, None, "first", base, second, "second",
                      [("C", 0.0, 0.0, 0.0)], first_picks=(0,), second_picks=())
    session.edits.append(edit)
    session.qm_change = (frozenset(), frozenset({0}))

    calls = [
        ("set_group", lambda: session.set_group({0})),
        ("set_qm_change", lambda: session.set_qm_change((frozenset(), frozenset({0, 1})))),
        ("set_preview", lambda: session.set_preview(None)),
        ("value_prompt", session.value_prompt),
        ("move_prompt", session.move_prompt),
        ("preview_value", lambda: session.preview_value(1.0)),
        ("preview_move", lambda: session.preview_move(1.0)),
        ("step", lambda: session.step(1.0)),
        ("grow", lambda: session.grow([])),
        ("molecule", lambda: session.molecule([])),
        ("shrink", lambda: session.shrink([])),
        ("move_picks", session.move_picks),
        ("cycle_qm", session.cycle_qm),
        ("write_target", session.write_target),
        ("written", session.written),
    ]
    outcomes = [(name, call()) for name, call in calls]
    check("every write returns the same refusal, and changes nothing",
          all(outcome.refusal == expected and not outcome.changed
              and outcome.edits_dropped == 0 and outcome.info is None
              for _name, outcome in outcomes),
          f"{[(name, outcome.refusal) for name, outcome in outcomes if outcome.refusal != expected]}")
    check("and the session still holds exactly the state it was given",
          session.pair is not None and session.picks == (0,)
          and session.group == frozenset() and len(session.edits) == 1
          and session.qm_change == (frozenset(), frozenset({0})),
          f"{session.picks} {session.group} {len(session.edits)} {session.qm_change}")

    check("the picks themselves are not a refusal: set_picks still works",
          session.set_picks((1,)).changed and session.picks == (1,),
          f"{session.picks}")
    check("escape clears the picks first and keeps the pair",
          session.back_out().backed_out == "picks" and session.picks == ()
          and session.pair is not None, f"{session.pair} {session.picks}")
    check("an escape with no picks leaves the pair, keeping the pending edits",
          session.back_out().backed_out == "pair" and session.pair is None
          and len(session.edits) == 1, f"{session.pair} {len(session.edits)}")


# The tests that start 100 or more processes, measured with
# ORCAMON_TEST_TIMES (#325). A full run fails any test over the line that is
# not here.
SLOW_TESTS = []

TESTS = [
    "test_the_frame_pacer_answers_the_interval_plain_numbers_show",
    "test_the_frame_pacer_paces_by_the_wire_backlog",
    "test_a_multilayer_energy_is_the_total",
    "test_the_parser_reads_thermochemistry_per_temperature",
    "test_a_scan_is_keyed_by_step_and_cycle",
    "test_a_scan_step_stays_on_the_profile_between_its_cycles",
    "test_a_missing_geometry_is_labelled_not_borrowed_silently",
    "test_every_imaginary_frequency_is_kept",
    "test_a_numerical_hessian_reports_its_progress",
    "test_an_incomplete_numerical_hessian_is_flagged",
    "test_the_steps_pane_shows_the_latest_cycle",
    "test_the_input_names_charge_and_multiplicity",
    "test_the_basis_is_the_one_orca_reports",
    "test_the_fast_path_reads_what_the_line_path_reads",
    "test_mayer_bond_orders_are_read",
    "test_bond_orders_map_and_classify",
    "test_xtb_bond_orders_follow_the_namespace",
    "test_normal_modes_are_parsed",
    "test_normal_modes_keep_only_imaginary",
    "test_normal_modes_take_the_last_block",
    "test_every_mode_of_a_final_block_is_kept",
    "test_modes_are_found_and_described",
    "test_measurements_follow_the_iupac_convention",
    "test_mode_offsets_fill_the_whole_structure",
    "test_mode_offsets_map_onto_the_qm_subset",
    "test_mode_offsets_refuse_a_mismatched_mode",
    "test_the_sine_phase_displaces_atoms",
    "test_two_geometries_compare_by_rmsd_and_movers",
    "test_the_mode_geometry_falls_back_to_an_alternate",
    "test_the_qm_map_needs_indices_that_fit",
    "test_resolve_mode_names_the_structure_a_mode_is_drawn_on",
    "test_whole_system_point_is_the_logs_or_the_files",
    "test_the_representations_are_cpk_vdw_and_wireframe",
    "test_principal_axes_face_a_plane_on",
    "test_the_camera_tumbles_over_the_pole",
    "test_human_bytes_rounds_into_the_next_unit",
    "test_the_view_is_not_mirrored",
    "test_text_mode_draws_the_right_enantiomer",
    "test_the_selection_is_ringed_and_labelled",
    "test_a_group_is_drawn_tinted",
    "test_a_light_background_redraws_the_molecule",
    "test_the_geometry_pane_has_one_home_for_its_visual_facts",
    "test_text_atoms_are_outline_circles_sized_by_radius",
    "test_text_draws_every_atom_as_braille_however_small",
    "test_text_depth_hides_what_lies_behind",
    "test_text_cells_keep_one_atom",
    "test_the_text_fill_inks_every_dot_inside_a_ring",
    "test_every_fill_dot_sits_on_its_atoms_four_step_ladder",
    "test_a_fill_dots_tone_follows_its_own_normal",
    "test_a_ball_of_four_dots_is_still_shaded",
    "test_a_ball_at_the_panes_edge_is_shaded_too",
    "test_a_fogged_ball_fades_and_is_still_shaded",
    "test_a_stretched_cell_keeps_the_light_upper_left",
    "test_the_text_fill_keeps_the_spheres_surface_depth",
    "test_an_atom_crossing_the_edge_fills_its_on_screen_inside",
    "test_the_text_fill_picking_answers_the_atom_drawn",
    "test_the_text_fill_inks_the_dots_it_covers_wherever_the_atom_sits",
    "test_the_text_fill_respects_the_pick_and_the_group",
    "test_every_cell_takes_the_ladder_tone_nearest_its_ink",
    "test_a_ghost_cell_keeps_its_ghosted_mix",
    "test_a_stick_only_cell_keeps_the_sticks_colour",
    "test_text_fog_mixes_by_depth_third",
    "test_text_draws_the_environment_as_thin_desaturated_bonds",
    "test_the_text_owner_map_picks_the_atom_it_drew",
    "test_bond_orders_draw_the_lines_the_reading_names",
    "test_bond_orders_come_from_the_core",
    "test_a_dot_aspect_keeps_a_rings_shape",
    "test_the_default_dot_aspect_draws_the_stage_four_frame",
    "test_no_atom_leaves_the_pane_at_any_dot_aspect",
    "test_picking_follows_the_dot_aspect",
    "test_a_glyph_outside_the_pane_is_not_written",
    "test_a_label_never_writes_over_a_picks_number",
    "test_vdw_draws_no_bond_sticks_in_text",
    "test_vdw_keeps_the_environment_in_text",
    "test_text_vdw_framing_agrees_with_picking",
    "test_text_see_through_ghosts_the_environment",
    "test_distance_labels_are_the_qm_qm_bond_lengths",
    "test_text_labels_are_the_visible_unpicked_qm_atoms_numbers",
    "test_a_pick_is_ringed_and_labelled_in_text",
    "test_a_pick_ring_leaves_the_owner_map_alone",
    "test_a_pick_ring_owns_the_cells_it_touches",
    "test_the_group_tints_an_environment_atoms_bonds",
    "test_the_group_tints_once_with_see_through",
    "test_the_text_palette_is_one_shared_contrast_rule",
    "test_a_click_picks_the_atom_under_it",
    "test_the_job_tree_rows",
    "test_a_row_names_its_path",
    "test_the_job_list_searches",
    "test_the_job_list_sorts",
    "test_the_job_list_ranks_substring_matches",
    "test_the_flat_list_shows_the_tail_of_a_long_label",
    "test_the_jobs_list_owns_the_list",
    "test_the_jobs_list_owns_the_status_facts",
    "test_the_jobs_list_owns_the_folder_facts",
    "test_the_jobs_list_names_the_job_to_open_on",
    "test_the_edit_session_shows_a_job_and_a_point",
    "test_the_edit_session_owns_the_edit_state",
    "test_the_edit_session_walks_the_group",
    "test_the_edit_session_cycles_the_qm_region",
    "test_the_edit_session_previews_and_steps_an_edit",
    "test_the_edit_session_backs_out_in_order",
    "test_escape_removes_one_edit_at_a_time",
    "test_the_edit_session_says_what_w_would_write",
    "test_one_pending_edit_composites_like_the_single_edit",
    "test_the_edit_session_composes_several_edits",
    "test_setting_the_picks_or_group_discards_no_edits",
    "test_only_the_newest_edit_is_live_with_its_own_picks_and_group",
    "test_the_edit_prompts_measure_the_composite_and_the_geometry_before_the_live_edit",
    "test_write_target_names_every_edit_and_the_session_selection",
    "test_twenty_edits_have_no_cap_and_write_in_order",
    "test_a_status_reads_in_five_letters",
    "test_a_folder_row_counts_its_worst_kind",
    "test_every_marker_reaches_its_parser",
    "test_the_phase_is_read_from_the_last_banner",
    "test_irc_rows_are_parsed",
    "test_the_irc_path_is_built",
    "test_the_irc_is_summarised_and_flagged",
    "test_the_neb_is_parsed_and_built",
    "test_an_neb_ts_keeps_its_path_after_the_ts_optimisation",
    "test_status_names_the_outcome",
    "test_a_gstep_abort_reads_as_failed",
    "test_a_job_that_ends_during_its_refresh_is_not_stopped",
    "test_attention_flags",
    "test_a_finished_freq_job_with_no_result_is_flagged",
    "test_orca_says_why_it_converged",
    "test_plain_and_markup_say_the_same_thing",
    "test_the_summary_rows",
    "test_the_summary_and_show_report_hessian_progress",
    "test_a_scan_summary_names_the_step_not_the_cycle",
    "test_report_keys_are_stable",
    "test_the_last_result_file_orca_names_wins",
    "test_a_job_that_prints_no_geometry_shows_the_one_it_wrote",
    "test_a_subsystem_geometry_is_shown_as_the_whole_system",
    "test_the_summary_counts_the_whole_system",
    "test_an_input_names_its_qm_region",
    "test_the_summary_shows_the_input",
    "test_a_crest_run_says_its_progress_once",
    "test_the_steer_files_name_one_live_tui",
    "test_steering_writes_a_focus_request",
    "test_a_check_result_renders_itself",
    "test_finishing_a_written_draft",
    "test_a_followed_path_point_is_addressed",
    "test_the_edit_bond_rule",
    "test_the_covalent_bond_rule",
    "test_edits_move_one_side_and_report_contacts",
    "test_set_angle_turns_one_arm",
    "test_an_angle_edit_reports_near_misses",
    "test_an_edit_reuses_the_bonds_it_starts_from",
    "test_a_group_moves_rigidly",
    "test_a_draft_is_a_new_job_beside_the_old",
    "test_a_draft_takes_new_keywords",
    "test_a_replace_refuses_a_partial_geometry",
    "test_a_replace_with_inhess_does_not_warn_about_the_old_hessian",
    "test_qm_atoms_are_rewritten",
    "test_a_draft_header_keeps_only_provenance",
    "test_with_scan_writes_the_block",
    "test_a_draft_carries_a_scan",
    "test_the_input_names_every_atom_it_uses",
    "test_the_first_geometry_is_kept",
    "test_the_log_is_named_by_the_state",
    "test_a_job_names_the_file_it_is_read_from",
    "test_a_renamed_run_reads_its_job_file",
    "test_an_xtb_log_is_read",
    "test_a_crest_log_is_read",
    "test_only_a_live_crest_search_is_provisional",
    "test_a_running_crest_search_grows_its_ensemble_so_far",
    "test_a_crest_toml_is_read",
    "test_a_crest_input_is_parsed_once",
    "test_a_toml_crest_run_is_read",
    "test_a_crest_optimization_has_its_frames",
    "test_a_crest_job_shows_its_threads",
    "test_a_screen_keeps_its_asked_charge",
    "test_a_screen_counts_its_structures",
    "test_a_count_of_one_is_singular",
    "test_a_command_line_says_what_a_run_is",
    "test_an_xtb_and_a_crest_report",
    "test_atom_ranges_read_and_write",
    "test_selection_walks_the_bond_graph",
    "test_selection_rings_and_cuts",
    "test_a_macrocycle_bond_is_not_a_ring_cut",
    "test_named_selections_are_kept_per_job",
    "test_scans_read_less",
    "test_a_ring_shape_is_read",
    "test_the_test_scripts_import_their_own_checkout",
    "test_named_tests_are_selected",
    "test_a_named_test_runs_alone",
    "test_a_name_that_matches_no_test_fails",
    "test_the_whole_suite_runs_with_no_arguments",
    "test_the_cli_script_selects_by_name_too",
    "test_registration_failures_name_the_unlisted_and_the_undefined",
    "test_the_run_fails_tests_that_are_not_registered",
    "test_the_run_times_each_test",
    "test_a_script_runs_its_tests_in_parallel_by_default",
    "test_jobs_sets_the_process_count_and_the_flag_wins",
    "test_a_bad_process_count_fails_the_run_and_runs_nothing",
    "test_fast_leaves_out_the_declared_slow_tests",
    "test_an_undeclared_test_over_the_process_line_fails_a_full_run",
    "test_a_slow_name_that_is_not_listed_fails_the_run",
    "test_fast_on_a_script_without_a_slow_list_is_refused",
    "test_each_selected_test_runs_once_and_its_output_stays_together",
    "test_a_failure_in_a_worker_fails_the_run_by_name",
    "test_a_dead_worker_fails_its_test_and_the_others_still_run",
    "test_a_worker_that_cannot_start_loses_no_test",
    "test_stopping_the_run_stops_its_workers_and_their_children",
    "test_each_worker_has_its_own_folders",
    "test_the_suites_share_only_the_runner_scaffolding",
    "test_an_environment_file_parses_and_refuses_a_bad_line",
    "test_an_orca_job_shows_its_input_file",
    "test_a_crest_toml_job_shows_its_toml",
    "test_a_crest_command_file_shows_its_line",
    "test_an_xtb_job_shows_its_command_line",
    "test_a_crest_run_with_no_job_file_shows_the_echoed_toml",
    "test_a_crest_job_file_wins_over_the_echo",
    "test_a_non_crest_toml_falls_back_to_the_echo",
    "test_a_job_with_no_input_shows_nothing",
    "test_the_input_text_is_bounded_to_one_mib",
    "test_an_unreadable_input_is_an_error_not_a_raise",
    "test_the_pair_session_keeps_one_map_from_drawn_atom_to_job",
    "test_the_pair_session_refuses_every_write_with_one_notice",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
