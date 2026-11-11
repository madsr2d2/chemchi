"""Fixtures shared by more than one test file.

The synthetic ORCA, xtb and CREST outputs, the trees built from them, the
stand-in programs and the helpers that run `orcamon` and read its output.
Nothing here is a test, and no test file is a library: a fixture two test
files need lives here.
"""
import os
import sys

from orcamon.core.job import Job
from pathlib import Path
from orcamon.core.status import attention
from orcamon.core.status import compute_status
import contextlib
import math
from orcamon.core.orca_input import parse_input
import random

from support.runner import child_environment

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


CREST_RUNNING_LOG = CREST_HEAD + '''
 ------------------------------
 Meta-Dynamics Iteration 2
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        1 min,  1.000 sec
  ::::::::::::: starting MTD    2 :::::::::::::
*MTD   2 completed successfully ...        1 min,  2.000 sec
'''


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


BRIDGE = "[*:1]C(=O)OCC(=O)COC(=O)[*:2]"


RING_CHAIR = [("C", 1.452, 0.0, 0.25), ("C", 0.726, 1.2575, -0.25), ("C", -0.726, 1.2575, 0.25),
              ("C", -1.452, 0.0, -0.25), ("C", -0.726, -1.2575, 0.25), ("C", 0.726, -1.2575, -0.25)]


RING_BOAT = [("C", 1.452, 0.0, 0.0), ("C", 0.726, 1.2575, 0.45), ("C", -0.726, 1.2575, 0.0),
             ("C", -1.452, 0.0, 0.0), ("C", -0.726, -1.2575, 0.45), ("C", 0.726, -1.2575, 0.0)]


def xtbopt_frame(atoms, energy):
    return (f"{len(atoms)}\n energy: {energy:.7f} gnorm: 0.020000000000 xtb: 6.7.1 (edcfbbe)\n"
            + "".join(f"{el} {x:14.8f} {y:14.8f} {z:14.8f}\n" for el, x, y, z in atoms))


XTBOPT_RINGS = (xtbopt_frame(RING_CHAIR, -5.07) + xtbopt_frame(RING_CHAIR, -5.08)
                + xtbopt_frame(RING_BOAT, -5.085))


SELECT_ATOMS = [
    ("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("C", 0.75, 1.3, 0.0),
    ("C", -1.5, 0.0, 0.0), ("S", -1.5, -1.82, 0.0), ("H", -1.5, -3.16, 0.0),
    ("H", -2.5, 0.5, 0.0), ("O", 5.0, 0.0, 0.0), ("H", 5.96, 0.0, 0.0),
    ("H", 4.76, 0.93, 0.0),
]


MOVE_ATOMS = [
    ("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0), ("O", 4.0, 0.0, 0.0),
    ("H", 4.6, 0.75, 0.0), ("H", 4.6, -0.75, 0.0), ("He", 7.5, 0.0, 0.0),
]


def feed_state(state, text):
    for line in text.strip("\n").split("\n"):
        state.feed_line(line)


def job_cycle(state, n):
    state.feed_line(f"         *                GEOMETRY OPTIMIZATION CYCLE  {n:>2}            *")


def report_job(state, inp_text, liveness, now=None):
    """A Job around a fed state and an input text, with status and flags
    derived exactly as `Job.refresh` derives them -- without the disk."""
    state.has_out = True
    job = Job(state.path, state.stem, Path("/"), label="x")
    job.state, job.liveness, job.parsed = state, liveness, True
    job.input = parse_input(inp_text) if inp_text is not None else None
    job.status = compute_status(state, liveness, now)
    job.flags = attention(state, job.input, job.status, now)
    return job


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


def state_fields(state):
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


MODE_FREQS = [0.0, 0.0, 0.0, -150.0, 100.0, 50.0, 300.0, 200.0, 400.0]


MODE_VECTORS = {
    0: [0.0] * 9, 1: [0.0] * 9, 2: [0.0] * 9,
    3: [0.1, 0.0, 0.0, 0.0, -0.2, 0.0, 0.0, 0.0, 0.3],
    4: [0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0],
    5: [0.0, 0.0, 0.4, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0],
    6: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.2, 0.0],
    7: [0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    8: [0.0, 0.1, 0.0, 0.0, 0.1, 0.0, 0.0, 0.1, 0.0],
}


def tone_ramp(base):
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


IRC_OUT = """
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


def irc_tree(d: Path):
    """§ Facts' synthetic IRC tree: the finished output and four trajectories
    whose frame order is read off the O atom's z."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.inp").write_text("! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n")
    (d / "job.out").write_text(IRC_OUT.strip("\n") + "\n")
    (d / "start.xyz").write_text(_irc_frame(2.0))
    (d / "job_IRC_Full_trj.xyz").write_text("".join(_irc_frame(z) for z in range(6)))
    (d / "job_IRC_F_trj.xyz").write_text("".join(_irc_frame(z) for z in (3, 4, 5)))
    (d / "job_IRC_B_trj.xyz").write_text("".join(_irc_frame(z) for z in (1, 0)))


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


def neb_tree(d: Path):
    """§ Facts' synthetic NEB tree: a running NEB-CI whose current MEP
    trajectory holds four images, the O atom's z identifying each."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.inp").write_text(
        '! B97-3c NEB-CI\n%neb NEB_End_XYZFile "product.xyz" end\n* xyzfile 0 1 start.xyz\n')
    (d / "job.out").write_text(_NEB_OUT.strip("\n") + "\n")
    (d / "start.xyz").write_text(_neb_frame(0.0, _NEB_ENERGIES[0]))
    (d / "job_MEP_trj.xyz").write_text(
        "".join(_neb_frame(z, e) for z, e in enumerate(_NEB_ENERGIES)))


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


def multilayer_job(root):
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


DONE = "                             ****ORCA TERMINATED NORMALLY****"


MACHINE_CPUS = 16


MACHINE_MEMORY_MB = 32_768


@contextlib.contextmanager
def declared_machine(cpus=MACHINE_CPUS, memory_mb=MACHINE_MEMORY_MB):
    """Patch `check`'s machine probes to the tests' declared machine (#197)."""
    from orcamon.core import inputcheck

    real = (inputcheck._machine_cpus, inputcheck._machine_memory_mb)
    inputcheck._machine_cpus = lambda: cpus
    inputcheck._machine_memory_mb = lambda: memory_mb
    try:
        yield
    finally:
        inputcheck._machine_cpus, inputcheck._machine_memory_mb = real


def run_orcamon(argv, cpus=MACHINE_CPUS, memory_mb=MACHINE_MEMORY_MB):
    """`orcamon ARGV` in-process: (exit code, stdout, stderr)."""
    import io
    from orcamon import cli
    out, err = io.StringIO(), io.StringIO()
    with declared_machine(cpus, memory_mb), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def run_json(argv, cpus=MACHINE_CPUS, memory_mb=MACHINE_MEMORY_MB):
    import json
    code, out, err = run_orcamon([*argv, "--json"], cpus, memory_mb)
    try:
        return code, json.loads(out), err
    except ValueError:
        return code, None, out + err


def docker_job(root):
    """An ORCA-DOCKER job whose log prints no coordinates: the docked complex
    exists only in `job.docker.xyz`, the last file its saved-to lines name.
    Its optimized pose file `job.docker.struc1.all.optimized.xyz` holds three
    poses in energy order, numbered 2, 3 and 1 in their comments."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\n"
                                   "C 3.0 0.0 0.0\nC 4.5 0.0 0.0\n")
    (root / "guest.xyz").write_text("2\nguest\nO 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
    (root / "job.docker.xyz").write_text(
        "6\n-10.0100000000\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 5.0\nO 0.0 0.0 6.4\n")
    (root / "job.docker.struc1.all.optimized.xyz").write_text(
        "6\n2 Eopt=-10.0100000000 (Eh) Einter=-5.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 5.0\nO 0.0 0.0 6.4\n"
        "6\n3 Eopt=-10.0050000000 (Eh) Einter=-3.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 7.0\nO 0.0 0.0 8.4\n"
        "6\n1 Eopt=-10.0000000000 (Eh) Einter=-1.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
        "O 0.0 0.0 9.0\nO 0.0 0.0 10.4\n")
    (root / "job.out").write_text(
        "All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n"
        "Docked structures saved to    job.docker.xyz\n"
        + DONE + "\n")
    return root


def one_guest_docker_job(root):
    """The one-guest reading, with the lines ORCA 6.1.1 prints for one guest
    structure too: a count of 1, an independent approach and a lowest
    structure line. Its poses are `docker_job`'s."""
    docker_job(root)
    (root / "job.out").write_text(
        "Number of structures read from file  1\n"
        "Docking approach                     independent\n"
        "All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n"
        "The lowest energy structure was 1, with energy -10.010000.\n"
        "Docked structures saved to    job.docker.xyz\n"
        + DONE + "\n")
    return root


def xtb_dock_job(root, guest, frames, side="g"):
    """One finished `xtb dock` job under `<root>/<side><guest>`: each frame
    is `(energy_eh, atoms)`."""
    from pathlib import Path

    job = Path(root) / f"{side}{guest}"
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.xtb").write_text(
        "xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 1\n")
    (job / "job.out").write_text("normal termination of xtb\n")
    (job / "final_structures.xyz").write_text("".join(
        f"{len(atoms)}\n{energy:.10f}\n"
        + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                  for element, x, y, z in atoms)
        for energy, atoms in frames))
    return job


def partner_drafts(root, partners):
    """Two partner drafts from SMILES, as the skill writes them:
    `new --smiles` into `root/partners/A` and `root/partners/B`. Returns None
    or a description of the first draft that failed."""
    (root / "partners").mkdir(parents=True, exist_ok=True)
    for label, smiles in partners:
        code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", "--smiles", smiles,
                                   "--draft", str(root / "partners" / label),
                                   "--no-focus"])
        if code != 0:
            return f"{label} ({smiles}): exit {code} {(out + err).strip()}"
    return None


_SCREEN_XTB = r'''import json, os, shutil, sys
if "--version" in sys.argv:
    print("   * xtb version 6.7.1 (fake, screen)")
    sys.exit(0)
calls = os.environ.get("FAKE_XTB_CALLS")
if calls:
    with open(calls, "a") as handle:
        handle.write(" ".join(sys.argv[1:]) + "\n")
geometry = next(arg for arg in sys.argv[1:] if arg.endswith(".xyz"))
lines = open(geometry).read().splitlines()
key = lines[1].strip()
results = json.load(open(os.environ["FAKE_XTB_RESULTS"]))
answer = results.get(key, {"energy": -40.0})
print(f"          :: TOTAL ENERGY               {answer['energy']} Eh", flush=True)
if answer.get("converged", True):
    print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
move = answer.get("move")
if move:
    count = int(lines[0])
    atoms = [line.split() for line in lines[2:2 + count]]
    atoms[-1][1] = str(float(atoms[-1][1]) + move)
    open("xtbopt.xyz", "w").write(f"{count}\n\n" + "\n".join(" ".join(row) for row in atoms) + "\n")
else:
    shutil.copyfile(geometry, "xtbopt.xyz")
'''


def screen_standin(root, results):
    """The stand-in binary and its results file: a reaction folder per case
    gets its own output."""
    import json

    script = root / "xtb"
    script.write_text(f"#!{sys.executable}\n" + _SCREEN_XTB)
    script.chmod(0o755)
    (root / "results.json").write_text(json.dumps(results))
    return script


@contextlib.contextmanager
def screen_env(root):
    """The stand-in's results and call log, set for one command."""
    saved = {key: os.environ.get(key)
             for key in ("FAKE_XTB_RESULTS", "FAKE_XTB_CALLS")}
    os.environ["FAKE_XTB_RESULTS"] = str(root / "results.json")
    os.environ["FAKE_XTB_CALLS"] = str(root / "calls.log")
    try:
        yield root / "calls.log"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def explore_route(root, folder, *extra):
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "explore", str(folder), *extra])


_ROUTE_SCAN_XTB = r'''import json, os, shutil, sys, time
args = sys.argv[1:]
log = os.environ.get("ROUTE_XTB_CALLS")
if log:
    with open(log, "a") as handle:
        handle.write(" ".join(args) + " @ " + os.getcwd() + "\n")
if "--version" in args:
    print("   * xtb version 6.7.0 (fake, route)")
    sys.exit(0)
here = os.path.basename(os.path.dirname(os.getcwd()))
if os.environ.get("ROUTE_SCAN_HANG") == here:
    marker = os.environ.get("ROUTE_SCAN_HANG_MARKER")
    if marker:
        open(marker, "w").write(here + "\n")
    time.sleep(3600)
    sys.exit(0)
if "dock" in args:
    print("   * xtb-docking algorithm 6.7.1 (fake, route)", flush=True)
    host = open("host.xyz").read().splitlines()
    guest = open("guest.xyz").read().splitlines()
    atoms = host[2:2 + int(host[0])] + guest[2:2 + int(guest[0])]
    open("final_structures.xyz", "w").write(
        f"{len(atoms)}\n-41.0000000000\n" + "\n".join(atoms) + "\n")
    print("normal termination of xtb", flush=True)
    sys.exit(0)
if "--input" in args:
    here = os.path.basename(os.path.dirname(os.getcwd()))
    modes = {}
    if os.environ.get("ROUTE_SCAN_PEAKS"):
        modes = json.load(open(os.environ["ROUTE_SCAN_PEAKS"]))
    mode = modes.get(here, "last")
    lines = open("pose.xyz").read().splitlines()
    count = int(lines[0])
    atoms = lines[2:2 + count]
    points = 10 if mode == "short" else 19
    energies = []
    for index in range(points):
        if mode == "interior":
            energies.append(-20.0 - 0.001 * abs(index - (points // 2)))
        elif mode == "first":
            energies.append(-20.0 - 0.001 * index)
        else:
            energies.append(-20.0 - 0.001 * (points - 1 - index))
    frames = "".join(f"{count}\nenergy: {energy:.10f}\n" + "\n".join(atoms) + "\n"
                     for energy in energies)
    open("xtbscan.log", "w").write(frames)
    print("          :: TOTAL ENERGY  -20.0000000000 Eh", flush=True)
    print("normal termination of xtb", flush=True)
    sys.exit(0)
if "--opt" in args:
    geometry = args[0]
    namespace = "xtbopt"
    if "--namespace" in args:
        namespace = args[args.index("--namespace") + 1]
    prepared = os.environ.get("ROUTE_PREPARED")
    tree = os.environ.get("ROUTE_TREE")
    relative = os.path.relpath(os.getcwd(), tree) if tree else ""
    source = os.path.join(prepared, relative, f"{namespace}.xtbopt.xyz") if prepared else ""
    if source and os.path.isfile(source):
        shutil.copyfile(source, f"{namespace}.xtbopt.xyz")
    else:
        lines = open(geometry).read().splitlines()
        count = int(lines[0])
        atoms = lines[2:2 + count]
        open(f"{namespace}.xtbopt.xyz", "w").write(
            f"{count}\nenergy: -20.0000000000 gnorm: 0.001\n"
            + "\n".join(atoms) + "\n")
    print("          :: TOTAL ENERGY  -20.0000000000 Eh", flush=True)
    print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
    print("normal termination of xtb", flush=True)
    sys.exit(0)
print("normal termination of xtb", flush=True)
sys.exit(0)
'''


def route_xtb(root):
    path = root / "route-scan-xtb"
    path.write_text(f"#!{sys.executable}\n" + _ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def one_molecule_rigid_folder(root, smiles="C1CC1"):
    """A screened one-molecule Reaction folder whose molecule is rigid: its
    own ring-opening Candidate, with the screen's stand-in energies.

    The Candidate comes from the enumeration's given-product seam: a saturated
    ring's opening is a separated charge pair that the #404 rule refuses, and
    these route tests need the ring-opening bond their IRC ends break."""
    import json

    from orcamon.build import enumeration

    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True)
    made = run_orcamon(["--root", str(folder), "--liveness", "mtime", "--no-cache",
                     "new", "--smiles", smiles,
                     "--draft", str(folder / "partners" / "A"), "--no-focus"])
    if made[0] != 0:
        raise AssertionError(f"the fixture's new exited {made[0]}: "
                             f"{(made[1] + made[2])[:300]}")
    proposed = run_orcamon(["--root", str(folder), "--liveness", "mtime",
                         "--no-cache", "propose", "partners/A", "--enumerate",
                         "--max-form", "0", "--max-break", "1",
                         "--atoms", "a0", "a1",
                         "--out", str(folder / "candidates.json")])
    if proposed[0] != 0:
        raise AssertionError(f"the fixture's propose exited {proposed[0]}: "
                             f"{(proposed[1] + proposed[2])[:300]}")
    document = json.loads((folder / "candidates.json").read_text())
    labels, _side_of, before, _number = enumeration._side(document["partners"])
    after = sorted(before - {(0, 1)})
    chosen = enumeration.enumerate_sets(
        document["partners"], region=(("A", 0), ("A", 1)),
        max_form=0, max_break=1, max_changes=1,
        product=(labels, after))
    if not chosen:
        raise AssertionError(f"the fixture found no ring-opening Candidate for "
                             f"{smiles}")
    document["candidates"] = chosen
    (folder / "candidates.json").write_text(json.dumps(document, indent=1) + "\n")
    screen = screen_standin(root, {})
    with screen_env(root):
        screened = explore_route(root, folder, "--screen", "--solvent", "none",
                            "--xtb", str(screen), "--cores", "1")
    if screened[0] != 0:
        raise AssertionError(f"the fixture's screen exited {screened[0]}: "
                             f"{(screened[1] + screened[2])[:300]}")
    return folder


def one_molecule_plan(root, folder, *extra, xtb=None):
    return explore_route(root, folder, "--plan",
                    "--xtb", str(xtb or route_xtb(root)),
                    "--cores", "1", *extra)


def pool_docker_job(root, poses):
    """A finished one-guest DOCKER job whose pose file holds `poses`: each a
    13-atom complex, its frame comment ORCA's structure number and Eopt. The
    pose numbers are the energies' order, so `poses` is read as 1..N."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "job.inp").write_text(
        "! XTB\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\n"
                                   "C 3.0 0.0 0.0\nC 4.5 0.0 0.0\n")
    (root / "guest.xyz").write_text("6\n0 1\nguest\n")
    frames = []
    for number, (atoms, energy) in enumerate(poses, 1):
        frames.append(f"{len(atoms)}\n{number} Eopt={energy:.10f} (Eh) "
                      f"Einter=-5.000000 (kcal/mol)\n"
                      + "".join(f"{atom[0]} {atom[1]:.8f} {atom[2]:.8f} "
                                f"{atom[3]:.8f}\n" for atom in atoms))
    (root / "job.docker.struc1.all.optimized.xyz").write_text("".join(frames))
    first_atoms, first_energy = poses[0]
    (root / "job.docker.xyz").write_text(
        f"{len(first_atoms)}\n{first_energy:.10f}\n"
        + "".join(f"{atom[0]} {atom[1]:.8f} {atom[2]:.8f} {atom[3]:.8f}\n"
                  for atom in first_atoms))
    (root / "job.out").write_text(
        "Number of structures read from file  1\n"
        "Docking approach                     independent\n"
        "All preoptimized structures saved to:      "
        "job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      "
        "job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 1)\n"
        f"The lowest energy structure was 1, with energy {first_energy:.6f}.\n"
        "Docked structures saved to    job.docker.xyz\n"
        + DONE + "\n")
    return root


def propose_product(root, product, *extra, out="set.json"):
    """`orcamon propose partners/A partners/B --product PRODUCT` in `root`.
    `extra` adds flags; the set goes to `root/out`."""
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "propose", "partners/A", "partners/B", "--product", product,
                     *extra, "--out", str(root / out)])


def sites_cli(root):
    """The common arguments of a `sites` test: this root, no cache."""
    return ["--root", str(root), "--liveness", "mtime", "--no-cache"]


def new_smiles_job(root, smiles, name, *extra):
    """`orcamon new --smiles` in `root`, with a draft named `name`."""
    return run_orcamon([*sites_cli(root), "new", "--smiles", smiles,
                     "--draft", str(root / name), "--no-focus", *extra])


def bench_xyz(atoms):
    lines = [str(len(atoms)), ""]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return "\n".join(lines) + "\n"


def bench_job(root, name, keywords, atoms, charge=0, mult=1):
    job = root / name
    job.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms)
    (job / "job.inp").write_text(f"{keywords}\n* xyz {charge} {mult}\n{rows}\n*\n")
    return job


def bench_cycle(number, atoms):
    rows = "\n".join(f"  {el:<2}  {x:12.6f}  {y:12.6f}  {z:12.6f}"
                     for el, x, y, z in atoms)
    return ("         *                GEOMETRY OPTIMIZATION CYCLE  "
            f"{number:>2}            *\nCARTESIAN COORDINATES (ANGSTROEM)\n"
            "---------------------------------\n" + rows + "\n")


def bench_freqs(values):
    lines = ["VIBRATIONAL FREQUENCIES", "-----------------------", "",
             "Scaling factor for frequencies =  1.000000000  (already applied!)", ""]
    for index, value in enumerate(values):
        marker = "  ***imaginary mode***" if value < 0 else ""
        lines.append(f"{index:6d}:  {value:9.2f} cm**-1{marker}")
    lines += ["", "------------"]
    return "\n".join(lines) + "\n"


def bench_modes(amplitudes):
    """The NORMAL MODES block: `amplitudes` maps a mode index to its per-
    coordinate displacements, in ORCA's own row layout."""
    head = ("NORMAL MODES\n------------\n\n"
            "                   " + " ".join(str(index) for index in sorted(amplitudes))
            + "\n")
    length = max(len(values) for values in amplitudes.values())
    rows = []
    for coord in range(length):
        values = " ".join(f"{amplitudes[index][coord]:12.6f}"
                          for index in sorted(amplitudes))
        rows.append(f"{coord:7d}  {values}")
    return head + "\n".join(rows) + "\n\n"


def bench_out(atoms, energy=-75.0, cycles=2, values=None, modes=None,
               terminated=True):
    out = []
    for cycle in range(1, cycles + 1):
        out.append(bench_cycle(cycle, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {energy + cycle * 1e-3:.9f}")
    out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    if values is not None:
        out.append(bench_freqs(values))
    if modes is not None:
        out.append(bench_modes(modes))
    if terminated:
        out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def bench_opt(root, name, atoms, energy=-75.0, values=None, modes=None):
    job = bench_job(root, name, "! XTB Opt Freq", atoms)
    if values is None:
        values = [0.0] * 6 + [30.0 + index for index in range(3 * len(atoms) - 6)]
    (job / "job.out").write_text(bench_out(atoms, energy=energy, values=values,
                                            modes=modes))
    return job


def bench_ts(root, name, atoms, imaginary=(-150.0,), amplitudes=None, block=True,
              energy=-75.0):
    job = bench_job(root, name, "! XTB OptTS Freq", atoms)
    values = [0.0] * 6 + list(imaginary)
    values += [30.0 + index for index in range(3 * len(atoms) - len(values))]
    (job / "job.out").write_text(bench_out(atoms, energy=energy,
                                            values=values if block else None,
                                            modes=amplitudes))
    return job


def bench_scan(root, ec, energies, pair=(0, 4), atoms=None, steps=16):
    atoms = atoms or [("C", 0.0, 0.0, 0.0)]
    keywords = ("! XTB Opt\n%geom\n  Scan\n    B " + str(pair[0]) + " " + str(pair[1])
                + " = 2.50, 1.09, " + str(steps) + "\n  end\nend")
    job = bench_job(root, f"{ec}/scan/coarse", keywords, atoms)
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {steps} constrained geometry optimizations."]
    for step, energy in enumerate(energies, 1):
        value = 2.50 - (step - 1) * 0.09
        out += ["         *************************************************************",
                f"         *               RELAXED SURFACE SCAN STEP   {step}               *",
                f"         *                 Bond ({pair[0]}, {pair[1]})  :   {value:.8f}           *",
                "         *************************************************************"]
        out.append(bench_cycle(1, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {energy:.9f}")
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    (job / "job.out").write_text("\n".join(out) + "\n")
    return job


def bench_entry(entry_id, atoms, bonds, smiles=("[C]", "[O]"), forming=(),
                 scope="in", reason=None, charge=0, multiplicity=1):
    """An entry whose atoms are (map, element, partner) triples and whose
    bonds are (map_i, map_j, state) triples."""
    return {
        "id": entry_id,
        "scope": scope,
        "reason": reason,
        "smiles": list(smiles),
        "pair_key": ".".join(sorted(smiles)),
        "charge": charge,
        "multiplicity": multiplicity,
        "atoms": [{"map": number, "element": element, "partner": partner}
                  for number, element, partner in atoms],
        "bonds": [{"atoms": [one, other], "state": state}
                  for one, other, state in bonds],
        "forming_bonds": [list(pair) for pair in forming],
    }


def bench_set(root, entries):
    import json
    path = root / "set.json"
    path.write_text(json.dumps({"notice": "MIT License", "source": {
        "commit": "c1ba9cdd124f1fc4bbef4fee8cdd410e5703cfdc", "citations": []},
        "entries": entries}))
    return path


def bench_write_set(tree, ec, entry, resolved=None):
    """The set `propose --resolve` would write for one EC: an entry's changes
    in partner numbering, with `resolved` their EC numbering (default: the
    entry's atom order, so map N is EC atom N-1)."""
    import json
    from pathlib import Path

    partners = []
    position = {}
    for label, index in (("A", 0), ("B", 1)):
        atoms = [atom for atom in sorted(entry["atoms"], key=lambda a: a["map"])
                 if atom["partner"] == index]
        for place, atom in enumerate(atoms):
            position[atom["map"]] = (label, place)
        partners.append({
            "label": label, "job": f"partners/{label}",
            "smiles": entry["smiles"][index],
            "elements": [atom["element"] for atom in atoms],
            "bonds": [[position[bond["atoms"][0]][1], position[bond["atoms"][1]][1]]
                      for bond in entry["bonds"]
                      if bond["state"] in ("kept", "broken")
                      and all(atom in position and position[atom][0] == label
                              for atom in bond["atoms"])]})
    change_bonds = [bond for bond in entry["bonds"]
                    if bond["state"] in ("formed", "broken")]
    changes = [{"atoms": [list(position[bond["atoms"][0]]),
                          list(position[bond["atoms"][1]])],
                "classes": [0, 0], "kind": bond["state"]}
               for bond in change_bonds]
    if resolved is None:
        resolved = [[bond["atoms"][0] - 1, bond["atoms"][1] - 1]
                    for bond in change_bonds]
    if entry.get("forming_bonds"):
        reacting = next((index for index, bond in enumerate(change_bonds)
                         if sorted(bond["atoms"])
                         == sorted(entry["forming_bonds"][0])), 0)
        changes = [changes[reacting]] + changes[:reacting] + changes[reacting + 1:]
        if resolved is not False:
            resolved = [resolved[reacting]] + resolved[:reacting] + resolved[reacting + 1:]
    document = {
        "schema": 2,
        "partners": partners,
        "changes": changes,
        "source": {"kind": "mapped", "value": "a mapped reaction"},
        "resolved": None if resolved is False else {
            "job": f"{ec}/opt", "changes": [list(pair) for pair in resolved]},
    }
    job = Path(tree) / ec
    job.mkdir(parents=True, exist_ok=True)
    (job / "set.json").write_text(json.dumps(document, indent=1) + "\n")
    return job / "set.json"


BENCH_RC = [("C", 0.0, 0.0, 0.0), ("O", 1.30, 0.0, 0.0), ("H", -0.90, 0.60, 0.0),
             ("H", 2.26, 0.0, 0.0), ("H", -2.50, 0.0, 0.0)]


BENCH_PC = [("C", 0.0, 0.0, 0.0), ("O", 1.30, 0.0, 0.0), ("H", -0.90, 0.60, 0.0),
             ("H", 2.26, 0.0, 0.0), ("H", 0.0, -1.09, 0.0)]


BENCH_ATOMS = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 0), (5, "H", 1)]


BENCH_BONDS = [(1, 2, "kept"), (1, 3, "kept"), (2, 4, "kept"), (1, 5, "formed")]


BENCH_CREST_TOML = '''# orcamon crest job: partners/B \u00b7 input geometry, job.xyz
input = "job.xyz"
runtype = "imtd-gc"
threads = 8

[calculation]

[[calculation.level]]
method = "gfn2"
chrg = 0
uhf = 0
'''


BENCH_CREST_LOG = '''       \u2554\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557
       \u2551    Conformer-Rotamer Ensemble Sampling Tool    \u2551
       \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u255d
        Version 3.0.2

 Command line input:
 $ crest job.toml --mquick

 ------------------------------
 Meta-Dynamics Iteration 1
 ------------------------------
  ::::::::::::: starting MTD    1 :::::::::::::
*MTD   1 completed successfully ...        0 min, 41.000 sec

 --------------------------
 Final Ensemble Information
 --------------------------
E lowest                              :   -12.51000
 number of unique conformers for further calc            COUNT
 list of relative energies saved as "crest.energies"

 -----------------
 Wall Time Summary
 -----------------
 CREST runtime (total)               0 d,  0 h, 28 min,  7.000 sec

 CREST terminated normally.
'''


BENCH_PAIR_TEN = [("C", 0.0, 0.0, 0.0), ("H", 0.0, 1.09, 0.0),
                   ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09),
                   ("H", 0.0, 0.0, -1.09), ("C", 1.52, 0.0, 0.0),
                   ("H", 1.52, 0.0, -1.09), ("H", 1.52, 0.0, 1.09),
                   ("H", 1.52, 1.09, 0.0), ("H", 1.52, -1.09, 0.0)]


BENCH_METHANE = (["C", "H", "H", "H", "H"], [(0, 1), (0, 2), (0, 3), (0, 4)])


BENCH_TS_MODE = {6: [0.90, 0.10, 0.10, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20,
                      0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.80, 0.10, 0.10,
                      0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20, 0.20,
                      0.20, 0.20, 0.20]}


def bench_frame(atoms, comment):
    """One XYZ record with a comment: the energy a CREST frame carries."""
    lines = [str(len(atoms)), comment]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return "\n".join(lines) + "\n"


BENCH_IRC_OUT = """Max. no of cycles        MaxIter    .... 20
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
    3     -100.004900   -3.100000    0.000400  0.000300      0.99         0.94

         *************************************************************
         *                          BACKWARD IRC                     *
         *************************************************************

Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 0,H 1) B(O 0,H 2)
Convergence thresholds                0.002000  0.000500
    0     -100.000797   -0.500000    0.010000  0.001000      0.95         0.97
    1     -100.002390   -1.500000    0.008000  0.000800      0.94         0.98
    2     -100.003700   -2.400000    0.000500  0.000400      0.94         0.98

                             ****ORCA TERMINATED NORMALLY****
"""


def bench_scan_job(root, name, energies, pair=(0, 5), atoms=None, steps=None):
    """A finished relaxed scan at `name`, each step's printed coordinate
    2.50 - 0.09 (step - 1): the values the real scan prints."""

    steps = steps or len(energies)
    atoms = atoms or bench_pair_atoms(2.00)
    keywords = ("! XTB Opt\n%geom\n  Scan\n    B " + str(pair[0]) + " "
                + str(pair[1]) + " = 2.50, 1.09, " + str(steps) + "\n  end\nend")
    job = bench_job(root, name, keywords, atoms)
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {steps} constrained geometry optimizations."]
    for step, energy in enumerate(energies, 1):
        value = 2.50 - (step - 1) * 0.09
        out += ["         *********************************************************"
                "****",
                f"         *               RELAXED SURFACE SCAN STEP   {step}"
                "               *",
                f"         *                 Bond ({pair[0]}, {pair[1]})  :   "
                f"{value:.8f}           *",
                "         *********************************************************"
                "****"]
        out.append(bench_cycle(1, atoms))
        out.append(f"FINAL SINGLE POINT ENERGY     {energy:.9f}")
        out.append("                  ***        THE OPTIMIZATION HAS CONVERGED     ***")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    (job / "job.out").write_text("\n".join(out) + "\n")
    return job


@contextlib.contextmanager
def bench_orcamon_on_path(repo, tree):
    """A PATH whose `orcamon` is this branch's CLI and whose ORCA, xtb and
    CREST are stand-ins that start nothing, so a printed line can be run as
    printed (and the wrong line the test adds is refused by argparse)."""
    import os
    import sys
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "orcamon"
        shim.write_text(f"#!{sys.executable}\nimport sys\n"
                        "from orcamon.cli import main\n"
                        "raise SystemExit(main(sys.argv[1:]))\n")
        shim.chmod(0o755)
        orca = bin_dir / "orca"
        orca.write_text("#!/bin/sh\nexit 0\n")
        orca.chmod(0o755)
        for n in range(10):
            (bin_dir / f"orca_{n}").write_text("")
        for name in ("xtb", "crest"):
            script = bin_dir / name
            script.write_text("#!/bin/sh\n"
                              'if [ "$1" = "--version" ]; then\n'
                              f'  echo "{name} version 1.0 (fake)"\n'
                              "  exit 0\nfi\nexit 0\n")
            script.chmod(0o755)
        env = child_environment(checkout=repo)
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        for key in ("XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME",
                    "XDG_DATA_HOME"):
            env[key] = str(Path(tmp) / key.lower())
        env.pop("ORCAMON_ROOT", None)
        yield env


def bench_pair_entry(entry_id, first, second, forming, smiles):
    """An entry from two partners written as (elements, bonds): the maps run
    1..n over the first partner then the second, and `forming` is in maps."""
    atoms, bonds, offset = [], [], 0
    for partner, (elements, edges) in enumerate((first, second)):
        for index, element in enumerate(elements):
            atoms.append((offset + index + 1, element, partner))
        for one, other in edges:
            bonds.append((offset + one + 1, offset + other + 1, "kept"))
        offset += len(elements)
    for one, other in forming:
        bonds.append((one, other, "formed"))
    return bench_entry(entry_id, atoms, bonds, smiles=smiles, forming=forming)


def bench_pair_atoms(distance=1.52):
    atoms = list(BENCH_PAIR_TEN)
    atoms[5] = ("C", distance, 0.0, 0.0)
    return atoms


def bench_pair_at(distance=1.52):
    """The pair with the WHOLE second molecule moved to `distance` from the
    first's carbon, so each partner keeps its own bonds."""
    shift = distance - 1.52
    return [(element, x + shift, y, z) if index >= 5 else (element, x, y, z)
            for index, (element, x, y, z) in enumerate(BENCH_PAIR_TEN)]


def bench_pool_dock(tree, atoms=None, energy=-75.0):
    """A finished one-pose Start pool at `tree/dock`, its pose the pair's."""
    from pathlib import Path

    pool_docker_job(Path(tree) / "dock",
                     [(atoms or bench_pair_atoms(2.00), energy)])


def bench_candidates_document(tree, entry, rank=1, starts=3, source=None):
    """A Reaction folder's candidates.json and Candidate `rank`'s partner set,
    with the mapped reaction's changes and a filled screen, so an exploration
    tier reads it instead of running `propose` and `--screen`."""
    import json
    from pathlib import Path

    tree = Path(tree)
    document = json.loads(bench_write_set(tree, f"c{rank}", entry,
                                           resolved=False).read_text())
    for partner in document["partners"]:
        partner["energy_kj"] = 0.0
    payload = {
        "schema": 2,
        "partners": document["partners"],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 5},
        "region": None,
        "source": source or {"kind": "mapped", "value": "a mapped reaction"},
        "solvent": None,
        "open_shell": False,
        "ceiling": None,
        "starts": starts,
        "candidates": [{
            "rank": rank,
            "changes": document["changes"],
            "products": [{"smiles": "CC", "charge": 0, "unpaired": 0}],
            "screen": {"stable": True, "product_energy_kj": -100.0,
                       "above_ceiling": None, "open_shell": False},
        }],
    }
    (tree / "candidates.json").write_text(json.dumps(payload, indent=1) + "\n")
    return payload


def bench_chain_ready(tree, entry, aligned=2.00, target=None,
                       ec="c1/ec-1", starts=3):
    """A pool-based tree ready for an EC's Target stage, read as the
    benchmark's `--tree` mode reads a Reaction folder: the one unbiased
    docking, the Candidate's partner set and candidates.json, the optimised
    EC, its resolved set, and the Aligned EC's constrained and free jobs.
    `target` adds the Target complex's two jobs at that pair distance."""
    from pathlib import Path

    tree = Path(tree)
    bench_pool_dock(tree)
    for name, atoms in (("A", bench_pair_atoms(2.00)[:5]),
                        ("B", bench_pair_atoms(2.00)[5:])):
        bench_opt(tree, f"partners/{name}", atoms)
        (tree / "partners" / name / "job.xyz").write_text(bench_xyz(atoms))
    bench_candidates_document(tree, entry, starts=starts)
    bench_opt(tree, f"{ec}/opt", bench_pair_atoms(2.00))
    bench_write_set(tree, ec, entry)
    bench_opt(tree, f"{ec}/aligned-constrained", bench_pair_atoms(2.00))
    bench_opt(tree, f"{ec}/aligned", bench_pair_atoms(aligned))
    if target is not None:
        bench_opt(tree, f"{ec}/target-constrained", bench_pair_atoms(aligned))
        bench_opt(tree, f"{ec}/target", bench_pair_atoms(target))
    return tree


def bench_option(line, flag):
    import shlex

    argv = shlex.split(line)
    return argv[argv.index(flag) + 1] if flag in argv else None


BENCH_ARM_STANDIN = '''#!/usr/bin/env python3
"""The procedure arm's stand-in ORCA: it renames itself, answers --version,
records its own path and XTBEXE, and either sleeps, fails one job, or copies
the outputs the test prepared for the job it is in."""
import ctypes, os, shutil, sys, time
ctypes.CDLL(None).prctl(15, b"orca", 0, 0, 0)
if "--version" in sys.argv[1:]:
    print("Program Version 6.1.1 (fake)", flush=True)
    sys.exit(0)
log = os.environ.get("ORCAMON_TEST_CALLS")
if log:
    with open(log, "a") as handle:
        handle.write(f"{sys.argv[0]}|{os.getcwd()}|{os.environ.get('XTBEXE')}\\n")
if os.environ.get("ORCAMON_TEST_PIDFILE"):
    with open(os.environ["ORCAMON_TEST_PIDFILE"], "w") as handle:
        handle.write(str(os.getpid()))
if os.environ.get("ORCAMON_TEST_SLEEP"):
    marker = os.environ.get("ORCAMON_TEST_SLEEP_MARKER")
    if marker:
        with open(marker, "w") as handle:
            handle.write("sleeping\\n")
    time.sleep(3600)
    sys.exit(0)
tree = os.environ.get("ORCAMON_TEST_TREE")
prepared = os.environ.get("ORCAMON_TEST_PREPARED")
relative = os.path.relpath(os.getcwd(), tree) if tree else ""
def fail_output():
    kind = os.environ.get("ORCAMON_TEST_FAIL_KIND")
    if kind == "maxiter":
        return ("       The optimization did not converge but reached the maximum number of\\n"
                "       optimization cycles.\\n\\n"
                "ERROR !!!\\n"
                "The optimization did not converge but reached the maximum number of optimization cycles.\\n")
    if kind == "lost_image":
        with open("job_im4.xtberr", "w") as handle:
            handle.write("Self consistent charge iterator did not converge\\n")
        return ("ERROR: GBW-File job_im4.gbw not found\\n"
                "[file orca_main/run.cpp, line 1557]: ORCA finished with error return - aborting the run\\n")
    if kind == "gstep":
        return "GSTEP: could not impose initial constraints\\n"
    return "ORCA finished by error termination in SCF\\n"
if relative in (os.environ.get("ORCAMON_TEST_LATE_FAIL") or "").split(","):
    time.sleep(5)
    with open("job.out", "w") as handle:
        handle.write(fail_output())
    sys.exit(1)
if os.environ.get("ORCAMON_TEST_FAIL") == relative:
    with open("job.out", "w") as handle:
        handle.write(fail_output())
    sys.exit(1)
if (os.environ.get("ORCAMON_TEST_TOPOLOGY") == relative and os.path.isfile("job.inp")
        and "TOPOCHECK FALSE" not in open("job.inp").read()):
    # DOCKER's topology check rejected every pose, as for a pair that reacts.
    with open("job.out", "w") as handle:
        handle.write("    1      topology broken                      0.01\\n"
                     "DOCKER: All geometry optimizations failed,\\n"
                     "        It seems like the topology was considered broken\\n"
                     "ORCA finished with error return - aborting the run\\n")
    sys.exit(1)
fail_if = os.environ.get("ORCAMON_TEST_FAIL_IF")
if fail_if and os.path.isfile("job.inp") and fail_if in open("job.inp").read():
    with open("job.out", "w") as handle:
        handle.write(fail_output())
    sys.exit(1)
source = os.path.join(prepared, relative) if prepared else ""
if source and os.path.isdir(source):
    for name in os.listdir(source):
        path = os.path.join(source, name)
        if name in ("job.inp", "job.xyz") or not os.path.isfile(path):
            continue
        shutil.copy2(path, name)
sys.exit(0)
'''


BENCH_ROUTE_XTB = '''#!/usr/bin/env python3
"""The route's stand-in xtb: it answers --version, writes an xtb docking's
one pose, serves a 19-point $scan, and writes an --opt result."""
import json, os, shutil, sys
args = sys.argv[1:]
if "--version" in args:
    print("   * xtb version 6.7.1 (fake)")
    sys.exit(0)
if "dock" in args:
    print("   * xtb-docking algorithm 6.7.1 (fake)")
    host = open("host.xyz").read().splitlines()
    guest = open("guest.xyz").read().splitlines()
    atoms = host[2:2 + int(host[0])] + guest[2:2 + int(guest[0])]
    open("final_structures.xyz", "w").write(
        f"{len(atoms)}\\n-41.0000000000\\n" + "\\n".join(atoms) + "\\n")
    print("normal termination of xtb", flush=True)
    sys.exit(0)
if "--input" in args:
    here = os.path.basename(os.path.dirname(os.getcwd()))
    modes = {}
    if os.environ.get("BENCH_SCAN_PEAKS"):
        modes = json.load(open(os.environ["BENCH_SCAN_PEAKS"]))
    mode = modes.get(here, "last")
    lines = open("pose.xyz").read().splitlines()
    count = int(lines[0])
    atoms = lines[2:2 + count]
    points = 19
    energies = []
    for index in range(points):
        if mode == "interior":
            energies.append(-20.0 - 0.001 * abs(index - (points // 2)))
        elif mode == "first":
            energies.append(-20.0 - 0.001 * index)
        else:
            energies.append(-20.0 - 0.001 * (points - 1 - index))
    open("xtbscan.log", "w").write("".join(
        f"{count}\\nenergy: {energy:.10f}\\n" + "\\n".join(atoms) + "\\n"
        for energy in energies))
    print("normal termination of xtb", flush=True)
    sys.exit(0)
if "--opt" in args:
    geometry = args[0]
    namespace = "xtbopt"
    if "--namespace" in args:
        namespace = args[args.index("--namespace") + 1]
    lines = open(geometry).read().splitlines()
    count = int(lines[0])
    atoms = lines[2:2 + count]
    open(f"{namespace}.xtbopt.xyz", "w").write(
        f"{count}\\nenergy: -20.0000000000 gnorm: 0.001\\n"
        + "\\n".join(atoms) + "\\n")
    print("normal termination of xtb", flush=True)
    sys.exit(0)
print("normal termination of xtb", flush=True)
sys.exit(0)
'''


def bench_arm_standins(base):
    """The stand-in ORCA, xtb and CREST the arm is given, and a PATH ORCA
    that records any call to itself. Returns the paths."""
    from pathlib import Path

    bin_dir = Path(base) / "arm-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    orca = bin_dir / "orca"
    orca.write_text(BENCH_ARM_STANDIN)
    orca.chmod(0o755)
    for number in range(10):
        (bin_dir / f"orca_{number}").write_text("")
    xtb = bin_dir / "xtb"
    xtb.write_text(BENCH_ROUTE_XTB)
    xtb.chmod(0o755)
    crest = bin_dir / "crest"
    crest.write_text("#!/bin/sh\n"
                     'if [ "$1" = "--version" ]; then\n'
                     "  echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                     "  echo '        Version 3.0.2, Tue, 16 June 10:18:10, 06/16/2026'\n"
                     "  exit 0\nfi\nexit 0\n")
    crest.chmod(0o755)
    path_dir = Path(base) / "path-bin"
    path_dir.mkdir(parents=True, exist_ok=True)
    path_orca = path_dir / "orca"
    path_orca.write_text("#!/bin/sh\n"
                         'echo "path-orca $@" >> "$ORCAMON_TEST_PATH_CALLS"\n'
                         "exit 0\n")
    path_orca.chmod(0o755)
    for number in range(10):
        (path_dir / f"orca_{number}").write_text("")
    return {"orca": orca, "xtb": xtb, "crest": crest, "path_orca": path_orca}


def bench_arm_entry():
    """The synthetic pair the run tests play: two methanes, whose carbons'
    distance closes as the Reacting pair forms, and whose A-side H1 and H2
    come together as the set's second formed bond."""
    atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0),
             (5, "H", 0), (6, "C", 1), (7, "H", 1), (8, "H", 1),
             (9, "H", 1), (10, "H", 1)]
    bonds = [(1, 2, "kept"), (1, 3, "kept"), (1, 4, "kept"),
             (1, 5, "kept"), (6, 7, "kept"), (6, 8, "kept"),
             (6, 9, "kept"), (6, 10, "kept"),
             (1, 6, "formed"), (2, 3, "formed")]
    return bench_entry("S2", atoms, bonds, smiles=("C", "C"),
                        forming=[[1, 6]])


def bench_arm_prepare(root, entry_id="S2", entry=None):
    """The route's prepared outputs for an exploration tree: the partner jobs,
    a filled candidates.json, a finished xtb pool, a reference, and the ORCA
    and xtb outputs one interior scan needs for both OptTS stages, the gate,
    its IRC and both minimised ends."""
    import json

    from pathlib import Path

    from orcamon.core import bondset, explore

    tree = Path(root) / "scratch" / "orcamon-scenarios" / "benchmark" / "runs" / "run-1"
    tree.mkdir(parents=True, exist_ok=True)
    entry = entry or bench_arm_entry()
    document = bench_candidates_document(tree, entry)
    halves = bench_pair_atoms(2.00)
    for name, atoms in (("A", halves[:5]), ("B", halves[5:])):
        bench_opt(tree, f"partners/{name}", atoms)
        (tree / "partners" / name / "job.xyz").write_text(bench_xyz(atoms))
    (tree / "reference.json").write_text(json.dumps({
        "schema": 1, "energy_eh": -150.0, "partners": []}))
    xtb_dock_job(tree / "dock", 1, [(-41.0, bench_pair_atoms(2.00))])
    setdoc = bondset.read(tree / "c1" / "set.json")
    poses = explore.dock_pool(tree / "dock")
    scans, _skipped = explore.plan_scans(document, {1: setdoc}, poses, 3, False)
    modes = {explore.scan_folder_name(scan): "last" for scan in scans}
    chosen = next((scan for scan in scans
                   if scan["kind"] == "one-bond"
                   and sorted(scan["bonds"][0]) == [0, 5]), scans[0])
    name = explore.scan_folder_name(chosen)
    modes[name] = "interior"
    prepared = Path(root) / "prepared"
    prepared.mkdir(parents=True, exist_ok=True)
    bench_ts(prepared, f"scans/{name}/ts-active", bench_pair_at(1.60),
              imaginary=(-150.0,), amplitudes=BENCH_TS_MODE)
    (prepared / "scans" / name / "ts-active" / "job.hess").write_text(
        "$hessian\n$end\n")
    bench_ts(prepared, f"scans/{name}/full", bench_pair_at(1.55),
              imaginary=(-460.0,), amplitudes=BENCH_TS_MODE, energy=-75.0)
    (prepared / "scans" / name / "full" / "job.hess").write_text(
        "$hessian\n$end\n")
    rc = bench_pair_atoms(2.00)
    pc = list(bench_pair_atoms(1.40))
    pc[1], pc[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.5, 0.0)
    middle = bench_pair_at(1.70)
    irc = prepared / "scans" / name / "irc"
    irc.mkdir(parents=True, exist_ok=True)
    (irc / "job.out").write_text(BENCH_IRC_OUT)
    # The route reads F as RC and B as PC.
    (irc / "job_IRC_F_trj.xyz").write_text(
        bench_frame(pc, "IRC forward") + bench_frame(middle, "IRC forward")
        + bench_frame(rc, "IRC forward"))
    (irc / "job_IRC_B_trj.xyz").write_text(
        bench_frame(rc, "IRC backward") + bench_frame(middle, "IRC backward")
        + bench_frame(pc, "IRC backward"))
    (Path(root) / "scan-peaks.json").write_text(json.dumps(modes))
    return prepared


BENCH_AGENT_DRIVER = '''#!/usr/bin/env python3
"""The agent arm's stand-in driver: it records its arguments, counts its
turns, dumps its environment when asked, and prints Claude Code's event
stream with a question on the turns the mode names."""
import json, os, shutil, sys

args = sys.argv[1:]
calls = os.environ.get("ORCAMON_TEST_DRIVER_CALLS")
if calls:
    with open(calls, "a") as handle:
        handle.write(json.dumps(args) + "\\n")
statefile = os.environ.get("ORCAMON_TEST_DRIVER_STATE")
turn = 0
if statefile and os.path.exists(statefile):
    turn = int(open(statefile).read().strip() or "0")
turn += 1
if statefile:
    with open(statefile, "w") as handle:
        handle.write(str(turn))
dump = os.environ.get("ORCAMON_TEST_DRIVER_ENV")
if dump:
    with open(dump, "w") as handle:
        for key in sorted(os.environ):
            handle.write(f"{key}={os.environ[key]}\\n")

copy_from = os.environ.get("ORCAMON_TEST_DRIVER_COPY")
if copy_from and turn == 1:
    for name in os.listdir(copy_from):
        source = os.path.join(copy_from, name)
        target = os.path.join(os.getcwd(), name)
        if os.path.isdir(source):
            shutil.copytree(source, target, dirs_exist_ok=True)

mode = os.environ.get("ORCAMON_TEST_DRIVER_MODE", "ask-once")
if mode == "ask-once":
    text = ("Shall I use the recommended pair (option A is recommended)?"
            if turn == 1 else "I explored the reaction and left the tree.")
elif mode == "always-ask":
    text = f"Shall I continue with the next step (question {turn})?"
else:
    text = "I explored the reaction and left the tree."
print(json.dumps({"type": "system", "subtype": "init", "session_id": "ses-1"}))
print(json.dumps({"type": "assistant",
                  "message": {"content": [{"type": "text", "text": text}]}}))
print(json.dumps({"type": "result", "subtype": "success", "result": text,
                  "session_id": "ses-1"}))
'''


BENCH_METHANOL = (["C", "H", "H", "H", "O", "H"],
                   [(0, 1), (0, 2), (0, 3), (0, 4), (4, 5)])


class ReadHelperArm:
    """The arm `core.chain` needs: a folder with an `orcamon`, and the
    environment a read runs in."""

    def __init__(self, bin_dir, environment):
        from pathlib import Path
        self.bin = Path(bin_dir)
        self.environment = dict(environment)

    def check_env(self, tree):
        return dict(self.environment, PWD=str(tree))
