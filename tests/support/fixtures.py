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



# Helpers shared by more than one split test file.
from orcamon.core.parser import JobState
from pathlib import Path
from orcamon.core.status import QUIET_AFTER_S

def _geometry(state, n_atoms, x=0.0):
    feed_state(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
    for i in range(n_atoms):
        state.feed_line(f"  H      {x + i:.6f}    0.000000    0.000000")
    state.feed_line("")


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
        job_cycle(state, n)
        feed_state(state, "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------")
        for el, x, y, z in (SELECT_ATOMS if atoms is None else atoms):
            state.feed_line(f"  {el:<2} {x:16.9f} {y:16.9f} {z:16.9f}")
        state.feed_line("")
        state.feed_line(f"FINAL SINGLE POINT ENERGY     -{100 + n:.6f}")
    if qm is not None:
        state.qm_atom_indices = set(qm)
    job = Job(where, stem, Path("/"), label=stem)
    job.state, job.parsed = state, True
    return job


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
    feed_state(state, text)
    state.has_out, state.mtime = True, now - mtime_age
    return state



# Helpers shared by more than one split test file.
import contextlib
import json
import signal
import subprocess
import tempfile
import textwrap
from support.runner import HERE

_FORBIDDEN = ("textual", "rich", "plotext", "textual_plotext", "matplotlib",
              "numpy", "PIL", "psutil", "rdkit")


_STDLIB_ONLY_PROBE = textwrap.dedent("""
    import importlib, io, sys, contextlib, pkgutil
    FORBIDDEN = %r

    class Refuse:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in FORBIDDEN:
                raise ImportError(f"forbidden import: {name}")
            return None

    sys.meta_path.insert(0, Refuse())
    import orcamon.core, orcamon.cli

    def walk(package):
        # A command module is one module per command inside a package, so every
        # module of every package is imported, not only its subpackages' names.
        for info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f"{package.__name__}.{info.name}")
            if info.ispkg:
                walk(module)

    for pkg in (orcamon.core, orcamon.cli):
        walk(pkg)
    import orcamon.validate
    COMMANDS = %r
    for argv in COMMANDS:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = orcamon.cli.main(argv)
        print(argv[-2] if len(argv) > 1 else argv, "->", code)
    print("OK")
""")


def _stdlib_probe(commands):
    """Import every core and CLI module, and run `commands`, with the TUI's
    dependencies made unimportable. Returns (exit code, output)."""
    # The helper puts THIS checkout first, so a worktree's probe cannot
    # import whatever copy is installed and pass whatever the branch does.
    done = subprocess.run(
        [sys.executable, "-c", _STDLIB_ONLY_PROBE % (_FORBIDDEN, commands)],
        capture_output=True, text=True, cwd=HERE, env=child_environment(),
    )
    return done.returncode, done.stdout + done.stderr


_TERMINAL_FREE_PROBE = textwrap.dedent("""
    import importlib, sys
    FORBIDDEN = %r
    MODULES = %r
    refused = []

    class Refused(ImportError):
        pass

    class Refuse:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in FORBIDDEN:
                # The chain of import statements that reached it, outermost
                # first: the frames that are a module's own, the ones between
                # being the import machinery's. It is recorded here, not where
                # the error surfaces, so the line names the statement to edit
                # even when a probed module reaches the library through
                # another module, and an import a module guards with
                # `except ImportError` is named as well.
                chain, frame = [], sys._getframe(1)
                while frame is not None:
                    module = frame.f_globals.get("__name__")
                    if (not frame.f_code.co_filename.startswith("<")
                            and module != "importlib"):
                        chain.append(f"{module} line {frame.f_lineno}")
                    frame = frame.f_back
                where = " > ".join(reversed(chain)) or "?"
                line = f"{where} -> forbidden import: {name}"
                if line not in refused:
                    refused.append(line)
                raise Refused(f"forbidden import: {name}")
            return None

    sys.meta_path.insert(0, Refuse())
    failed = []
    for module in MODULES:
        try:
            importlib.import_module(module)
        except Refused:
            pass
        except Exception as exc:
            failed.append(f"{module} -> {type(exc).__name__}: {exc}")
    if refused or failed:
        for line in refused + failed:
            print("IMPORT " + line)
        sys.exit(1)
    print("OK")
""")


def _terminal_free_probe(modules):
    """Import every module in `modules` with the TUI's dependencies made
    unimportable. Returns (exit code, output)."""
    # As in `_stdlib_probe`, the helper puts THIS checkout first, so a
    # worktree's probe cannot import whatever copy is installed.
    done = subprocess.run(
        [sys.executable, "-c", _TERMINAL_FREE_PROBE % (_FORBIDDEN, modules)],
        capture_output=True, text=True, cwd=HERE, env=child_environment(),
    )
    return done.returncode, done.stdout + done.stderr


_CYCLE = "         *                GEOMETRY OPTIMIZATION CYCLE  {n:>2}            *"


_TABLE = """          Energy change      -0.0000038757            0.0000050000      {c}
          RMS gradient        {g:.10f}            0.0001000000      {c}
          MAX gradient        0.0025000000            0.0003000000      {c}
          RMS step            0.0020825435            0.0020000000      {c}
          MAX step            0.0192646101            0.0040000000      YES"""


_CONVERGED = "                  ***        THE OPTIMIZATION HAS CONVERGED     ***"


_MAXITER_TEXT = ("       The optimization did not converge but reached the maximum \n"
                 "       number of optimization cycles.")


def _coords(x):
    return ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
            f"  O      {x:.6f}    0.000000    0.000000\n"
            f"  H      {x + 0.96:.6f}    0.000000    0.000000\n"
            f"  H      {x - 0.24:.6f}    0.930000    0.000000\n")


def _freqs(values):
    rows = "\n".join(f"   {i:>3}:   {f:>9.2f} cm**-1" + ("  ***imaginary mode***" if f < 0 else "")
                     for i, f in enumerate(values))
    return ("VIBRATIONAL FREQUENCIES\n-----------------------\n\n"
            "Scaling factor for frequencies =  1.000000000  (already applied!)\n\n"
            f"{rows}\n\n------------\n")


def _normal_modes(vectors):
    """A `NORMAL MODES` block: {mode index: its printed coordinate-major
    values}. ORCA prints six mode columns at a time and repeats every
    coordinate row under each block's own integer header line."""
    indices = sorted(vectors)
    n_coords = len(vectors[indices[0]])
    lines = ["NORMAL MODES", "------------", ""]
    for start in range(0, len(indices), 6):
        columns = indices[start:start + 6]
        lines.append("".join(f"{c:>11}" for c in columns))
        for row in range(n_coords):
            lines.append(f"{row:>7}" + "".join(f"{vectors[c][row]:12.6f}" for c in columns))
    return "\n".join(lines) + "\n\n"


def _opt(cycles, energies, coords_at=None, converged=True, hessian=None):
    out = ["Max. no of cycles        MaxIter  .... 3"]
    for n in range(1, cycles + 1):
        out.append(_CYCLE.format(n=n))
        if coords_at is None or n in coords_at:
            out.append(_coords(n / 10))
        out.append(f"FINAL SINGLE POINT ENERGY     {energies[n - 1]:.9f}")
        if hessian is not None:
            out.append(f"        Hessian has     {hessian} negative eigenvalue")
        last = n == cycles and converged
        out.append(_TABLE.format(g=1e-2 / n, c="YES" if last else "NO"))
    return "\n".join(out) + "\n"


def _scan(steps):
    """A finished one-parameter relaxed scan: (coordinate, energy) per step,
    two cycles each (coordinates printed on both)."""
    out = ["There is 1 parameter to be scanned.",
           f"There will be   {len(steps)} constrained geometry optimizations."]
    for k, (value, energy) in enumerate(steps, start=1):
        out += ["         *************************************************************",
                f"         *               RELAXED SURFACE SCAN STEP   {k}               *",
                f"         *                 Bond (0, 1)  :   {value:.8f}           *",
                "         *************************************************************"]
        for c in (1, 2):
            out += [_CYCLE.format(n=c), _coords(value), f"FINAL SINGLE POINT ENERGY     {energy + (2 - c) * 1e-3:.9f}"]
        out.append(_CONVERGED)
    return "\n".join(out) + "\n" + DONE + "\n"


def _water_job(root, name="water"):
    """The water fixture: two cycles of one three-atom structure, the second
    shifted 0.1 A in x, so `--cycle 1` is a different geometry from the
    latest. Distance 0-1 is 0.960 A, angle 1-0-2 is 104.4702941 degrees."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text(_OPT_FREQ)
    (d / "job.out").write_text(_opt(2, [-80.00, -80.10]) + _CONVERGED + "\n" + DONE + "\n")
    return d


def _water_pair(root):
    """`water` and `water2`, with water's files the newest: the TUI opens on
    the Job with the newest file (#212), and two jobs written a few
    milliseconds apart can land in different filesystem timestamp ticks, so
    without this the opening is water2 about one run in twenty-five and a
    test that edits water edits water2 instead (#251)."""
    import time as _time

    _water_job(root, "water")
    _water_job(root, "water2")
    stamp = _time.time()
    for name, age in (("water", 0), ("water2", 60)):
        for path in (root / name).glob("*"):
            os.utime(path, (stamp - age, stamp - age))


def _select_jobs(root):
    """The `select` fixture: `sel`, the ten-atom cyclopropyl-methanethiol of
    `test_monitor.SELECT_ATOMS` with only an input, and `qm`, the same
    geometry whose input also names `QMAtoms {7:9}`. Nothing is ever written
    into either job directory."""

    geometry = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    sel = root / "sel"
    sel.mkdir(parents=True)
    (sel / "job.inp").write_text("! B97-3c\n* xyz 0 1\n" + geometry + "*\n")
    qm = root / "qm"
    qm.mkdir(parents=True)
    (qm / "job.inp").write_text(
        "! B97-3c\n%qmmm QMAtoms {7:9} end end\n* xyz 0 1\n" + geometry + "*\n")
    return sel, qm


_SP_INPUT = "! B97-3c\n* xyz 0 1\nO 0 0 0\n*\n"


def _barrier_jobs(root, ts=-76.10, rc=-76.12, pc=-76.09):
    """Write three finished single-point jobs with known final energies, for
    `barrier`: `sp_ts`, `sp_rc` and `sp_pc`."""
    for name, energy in (("sp_ts", ts), ("sp_rc", rc), ("sp_pc", pc)):
        d = root / name
        d.mkdir()
        (d / "job.inp").write_text(_SP_INPUT)
        (d / "job.out").write_text(
            f"FINAL SINGLE POINT ENERGY    {energy:.9f}\n" + DONE + "\n")


def _thermo_block(temperature, zpe, enthalpy, entropy_term, free_energy):
    """One ORCA thermochemistry block, in the format a `Freq` job prints."""
    return (
        f" THERMOCHEMISTRY AT {temperature}K\n"
        " --------------------------\n"
        f" Temperature         ...   {temperature} K\n"
        f"Zero point energy                ...      {zpe:.8f} Eh      14.50 kcal/mol\n"
        f" Total Enthalpy                    ...    {enthalpy:.8f} Eh\n"
        f" Final entropy term                ...      {entropy_term:.8f} Eh     12.88 kcal/mol\n"
        f" Final Gibbs free energy         ...    {free_energy:.8f} Eh\n"
        f" G-E(el)                           ...      0.00000000 Eh\n"
    )


def _freq_job(root, name, energy, thermos, freqs=None):
    """A finished Freq job whose thermochemistry blocks are `thermos`, a list
    of `(temperature, zpe, enthalpy, T*S, G)` tuples, one per temperature, and
    whose frequency block is `freqs` (cm-1, negative for imaginary) when given."""
    d = root / name
    d.mkdir()
    (d / "job.inp").write_text("! B97-3c Opt Freq\n* xyz 0 1\nO 0 0 0\n*\n")
    out = f"FINAL SINGLE POINT ENERGY    {energy:.9f}\n"
    out += "".join(_thermo_block(*t) for t in thermos)
    if freqs:
        out += _freqs(list(freqs))
    (d / "job.out").write_text(out + DONE + "\n")
    return d


_OPT_FREQ = "! B97-3c Opt Freq PAL4\n%maxcore 2000\n* xyz 0 1\nO 0 0 0\n*\n"


_OPTTS_FREQ = "! B97-3c OptTS Freq\n* xyzfile -1 2 start.xyz\n"


_SCAN_INPUT = "! B97-3c Opt\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n*\n"


_ERROR_OUT = "\n".join([
    "some setup line",
    "     SCF ITERATIONS",
    "  line before the error 1",
    "  line before the error 2",
    "ORCA finished by error termination in SCF",
    "Calling Command: mpirun ...",
    "[file orca_tools/qcmsg.cpp, line 394]:",
]) + "\n"


_FAKE_ORCA = '''#!/usr/bin/env python3
"""A stand-in for ORCA in orcamon's tests: it calls itself `orca`, starts one
child, and does what words in its input tell it to."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"orca", 0, 0, 0)
text = open(sys.argv[1]).read()
print("fake ORCA running", sys.argv[1], flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
# ORCA's own setup line when it set the variable, and xtb's own banner when
# the run calls xtb -- the two things `show` reads to say what a run did.
if os.environ.get("XTBEXE"):
    print("Environment variable XTBEXE for xtb has been set!", flush=True)
if "XTB" in text:
    print("   * xtb version 6.7.1 (fake)", flush=True)
    print("          program call               : otool_xtb job_XTB.xyz --grad", flush=True)
if "FAKE_DONE" in text:
    print("                             ****ORCA TERMINATED NORMALLY****", flush=True)
    sys.exit(0)
if "FAKE_FAIL" in text:
    print("ORCA finished by error termination in SCF", flush=True)
    sys.exit(1)
if "FAKE_STUBBORN" in text:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''


def _fake_orca(directory):
    """Write the fake above as `directory/orca` (mode 755) with the ten
    `orca_N` files `find_orca` wants beside it; returns the script's path."""
    from pathlib import Path

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    orca = directory / "orca"
    orca.write_text(_FAKE_ORCA)
    orca.chmod(0o755)
    for n in range(10):
        (directory / f"orca_{n}").write_text("")
    return orca


_FAKE_XTB = '''#!/usr/bin/env python3
"""A stand-in for xtb in orcamon's tests: it calls itself `xtb`, prints a
banner and its environment, and does what words in its arguments say."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"xtb", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("   * xtb version 6.7.1 (fake)", flush=True)
    sys.exit(0)
print("""@@BANNER@@""", end="", flush=True)
print(f"          program call               : xtb {' '.join(sys.argv[1:])}", flush=True)
print(f"ENV OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS')}", flush=True)
print(f"ENV OMP_STACKSIZE={os.environ.get('OMP_STACKSIZE')}", flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
if os.environ.get("ORCAMON_FAKE_XTB_FAIL"):
    print("abnormal termination of xtb", flush=True)
    sys.exit(1)
if "FAKE_FAIL" in sys.argv[1:]:
    print("abnormal termination of xtb", flush=True)
    sys.exit(1)
if os.environ.get("ORCAMON_FAKE_XTB_HANG"):
    time.sleep(60)
if "FAKE_STUBBORN" in sys.argv[1:]:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if "--vfukui" in sys.argv[1:]:
    import json
    geometry = next((arg for arg in sys.argv[1:] if arg.endswith(".xyz")), None)
    lines = open(geometry).read().splitlines() if geometry else []
    count = int(lines[0]) if lines else 0
    elements = [line.split()[0] for line in lines[2:2 + count]]
    values = json.loads(os.environ.get("ORCAMON_FAKE_FUKUI", "[]"))
    print("Fukui functions:", flush=True)
    print("     #        f(+)     f(-)     f(0)", flush=True)
    for index, element in enumerate(elements, 1):
        triple = values[index - 1] if index - 1 < len(values) else [0.0, 0.0, 0.0]
        print(f"{index:6d}{element:<2} {triple[0]:8.3f} {triple[1]:8.3f} "
              f"{triple[2]:8.3f}", flush=True)
    print("           -------------------------------------------------", flush=True)
    sys.exit(0)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''


_FAKE_CREST = '''#!/usr/bin/env python3
"""A stand-in for CREST in orcamon's tests: it calls itself `crest`, prints a
banner and its environment, and does what words in its arguments say."""
import ctypes, os, signal, subprocess, sys, time
ctypes.CDLL(None).prctl(15, b"crest", 0, 0, 0)
if sys.argv[1:] == ["--version"]:
    print("       ║    Conformer-Rotamer Ensemble Sampling Tool    ║", flush=True)
    sys.exit(0)
print("""@@BANNER@@""", end="", flush=True)
print(" Command line input:", flush=True)
print(f" $ crest {' '.join(sys.argv[1:])}", flush=True)
print(f"ENV OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS')}", flush=True)
print(f"ENV OMP_STACKSIZE={os.environ.get('OMP_STACKSIZE')}", flush=True)
print(f"ENV XTBEXE={os.environ.get('XTBEXE')}", flush=True)
for arg in sys.argv[1:]:
    if arg.endswith(".toml") and os.path.isfile(arg):
        text = open(arg).read()
        if "FAKE_DONE" in text:
            print(" CREST terminated normally.", flush=True)
            sys.exit(0)
        if "FAKE_QUIET" in text:
            sys.exit(0)
if "FAKE_FAIL" in sys.argv[1:]:
    print(" CREST terminated abnormally.", flush=True)
    sys.exit(1)
if "FAKE_STUBBORN" in sys.argv[1:]:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen(["sleep", "60"])
time.sleep(60)
'''


def _fake_program(directory, program):
    """Write `_FAKE_XTB` or `_FAKE_CREST` as `directory/<program>` (mode 755),
    with `test_monitor`'s own banner inside the script; returns its path."""
    from pathlib import Path

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / program
    if program == "xtb":
        source, banner = _FAKE_XTB, XTB_BANNER
    else:
        # CREST's banner through its version line; the fake writes its own
        # `Command line input:` block after it.
        source = _FAKE_CREST
        banner = "".join(CREST_HEAD.splitlines(keepends=True)[:7])
    script.write_text(source.replace("@@BANNER@@", banner))
    script.chmod(0o755)
    return script


def _tree(base):
    """Write the synthetic tree under `base`; returns {name: directory}."""

    jobs = {
        "opt_done": (_OPT_FREQ, _opt(3, [-76.10, -76.20, -76.25]) + _CONVERGED + "\n"
                     + _freqs([0.0, 0.0, 1600.0, 3700.0, 3800.0]) + DONE + "\n"),
        "opt_maxiter": (_OPT_FREQ, _opt(3, [-76.10, -76.15, -76.18], coords_at={1}, converged=False)
                        + _MAXITER_TEXT + "\n" + DONE + "\n"),
        "ts/final": (_OPTTS_FREQ, _opt(2, [-80.00, -79.99], hessian=1) + _CONVERGED + "\n"
                     + _freqs([0.0, -512.3, 45.0, 120.5]) + DONE + "\n"),
        "scan_done": (_SCAN_INPUT.replace("! B97-3c Opt", "! QM/XTB B97-3c Opt"), SYNTHETIC_OUTPUT),
        "scan_running": (_SCAN_INPUT, SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]),
        "scan_profile": (_SCAN_INPUT, _scan([(1.0, -100.000), (1.5, -99.990), (2.0, -99.995)])),
        "broken": (_OPT_FREQ, _ERROR_OUT),
        "not_yet": (_OPT_FREQ, None),
    }
    dirs = {}
    for name, (inp, out) in jobs.items():
        d = base / name
        d.mkdir(parents=True)
        (d / "job.inp").write_text(inp)
        if out is not None:
            (d / "job.out").write_text(out)
        dirs[name] = d
    spaced = base / "B97-3c_XTB " / "pair"
    spaced.mkdir(parents=True)
    (spaced / "opt.inp").write_text(_OPT_FREQ)
    (spaced / "opt.out").write_text(_opt(2, [-10.0, -10.5]) + _CONVERGED + "\n" + DONE + "\n")
    (spaced / "freq.inp").write_text("! B97-3c Freq\n* xyz 0 1\n*\n")
    # ORCA's own generated inputs are not jobs.
    (dirs["opt_done"] / "job.scfgrad.inp").write_text("! engrad\n")
    (dirs["opt_done"] / "job_D00001.scfgrad.inp").write_text("! engrad\n")
    dirs["spaced"] = spaced
    return dirs


class _AliveProbe:
    """Test liveness: every directory in ALIVE has a running ORCA.

    STARTS maps a directory to the epoch second its run started, or None for
    a live run whose start the probe cannot see. A live directory missing from
    the map keeps the old `now - 60 s` start."""
    name = "test"
    ALIVE: set = set()
    STARTS: dict = {}

    def snapshot(self, job_dirs=None):
        from orcamon.core.liveness import Liveness
        import time as _time
        now = _time.time()
        starts = {}
        for d in self.ALIVE:
            key = d.resolve()
            starts[key] = Liveness(
                True, self.name,
                since=self.STARTS.get(key, self.STARTS.get(d, now - 60)))
        return starts

    def default(self, job_dir):
        from orcamon.core.liveness import Liveness
        return Liveness(False, self.name)


class _Tree:
    """The synthetic tree, the test liveness registered, the cache isolated."""

    def __enter__(self):
        import tempfile
        from pathlib import Path
        from orcamon.core import liveness
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in ("XDG_CACHE_HOME", "ORCAMON_ROOT", "COLUMNS")}
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        os.environ.pop("ORCAMON_ROOT", None)
        os.environ["COLUMNS"] = "120"
        self.root = base / "tree"
        self.dirs = _tree(self.root)
        liveness.PROBES["test"] = _AliveProbe
        _AliveProbe.ALIVE = {self.dirs["scan_running"]}
        _AliveProbe.STARTS = {}
        self.args = ["--root", str(self.root), "--liveness", "test"]
        return self

    def run(self, *argv):
        return run_orcamon([*self.args, *argv])

    def json(self, *argv):
        return run_json([*self.args, *argv])

    def __exit__(self, *exc):
        from orcamon.core import liveness
        liveness.PROBES.pop("test", None)
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


_MULTI_GUEST_EOPT = {1: -10.0100000000, 2: -10.0050000000, 3: -10.1000000000}


_MULTI_GUEST_EINTER = {1: -5.0, 2: -3.0, 3: -15.0}


def _guest_atoms(z):
    return ("C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n"
            f"O 0.0 0.0 {z:.1f}\nO 0.0 0.0 {z + 1.4:.1f}\n")


def _multi_guest_docker_job(root, *, structures=3, approach="independent",
                            guests=(1, 2, 3), complete=(1, 2, 3), docked=3,
                            finished=True):
    """An ORCA-DOCKER job whose guest file holds `structures` structures and
    docks each of `guests` independently, one section each. A guest's best
    pose is ORCA's structure 2, written at the second frame; its second
    oxygen is at z = 10 * G, so a reader that took the first frame or another
    guest's file would show different atoms. `complete` names the guests whose
    section prints a `LOWEST INTERACTION ENERGY` line; `docked` names the
    guest `The lowest energy structure was` reports, and `finished` writes the
    docked-complex file and the run's termination line."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\n"
                                   "C 3.0 0.0 0.0\nC 4.5 0.0 0.0\n")
    (root / "guest.xyz").write_text("".join(
        f"6\n0 1\nguest {g}\n" + _guest_atoms(10 * g) for g in sorted(guests)))
    log = [f"Number of structures read from file  {structures}",
           f"Docking approach                     {approach}"]
    for g in guests:
        best, einter = _MULTI_GUEST_EOPT[g], _MULTI_GUEST_EINTER[g]
        (root / f"job.docker.struc{g}.all.optimized.xyz").write_text(
            "6\n"
            f"1 Eopt={best + 0.005:.10f} (Eh) Einter={einter + 2:.6f} (kcal/mol)\n"
            + _guest_atoms(10 * g + 100)
            + "6\n"
            f"2 Eopt={best:.10f} (Eh) Einter={einter:.6f} (kcal/mol)\n"
            + _guest_atoms(10 * g))
        log += [
            f"All preoptimized structures saved to:      job.docker.struc{g}.all.preoptimized.xyz",
            f"All optimized structures saved to  :      job.docker.struc{g}.all.optimized.xyz",
        ]
        if g in complete:
            log.append(f"LOWEST INTERACTION ENERGY: {einter:.6f} kcal/mol (structure 2)")
    if docked is not None:
        log.append(f"The lowest energy structure was {docked}, "
                   f"with energy {_MULTI_GUEST_EOPT[docked]:.6f}.")
    if finished:
        (root / "job.docker.xyz").write_text("".join(
            f"6\n{_MULTI_GUEST_EOPT[g]:.10f}\n" + _guest_atoms(10 * g)
            for g in sorted(guests, key=lambda g: _MULTI_GUEST_EOPT[g])))
        log.append("Docked structures saved to    job.docker.xyz")
        log.append(DONE)
    (root / "job.out").write_text("\n".join(log) + "\n")
    return root


_CHARGED_GUESTS = {
    1: ("0 1", (0, 1), "O 0.0 0.0 10.0\nO 0.0 0.0 11.4\n"),
    2: ("-1 1", (-1, 1), "O 0.0 0.0 20.0\nN 0.0 0.0 21.4\n"),
    3: ("0 1", (0, 1), "O 0.0 0.0 30.0\nO 0.0 0.0 31.4\n"),
}


_CHARGED_EOPT = {1: -10.0050000000, 2: -10.0100000000, 3: -10.0000000000}


_HOST_ATOMS = ("C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nC 3.0 0.0 0.0\nC 4.5 0.0 0.0\n")


def _charged_docker_job(root):
    """An ORCA-DOCKER job of three guests that docked independently, each with
    its own `Guest`/`Final charge and multiplicity` lines: guest 1 (0 , 1),
    guest 2 (-1 , 1) and guest 3 (0 , 1). Guest 2's complex is the lowest, so
    `The lowest energy structure was 2` and `job.docker.xyz` holds it first."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB ALPB(water)\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("4\nhost\n" + _HOST_ATOMS)
    (root / "guest.xyz").write_text("".join(
        "2\n" + _CHARGED_GUESTS[g][0] + "\n" + _CHARGED_GUESTS[g][2]
        for g in sorted(_CHARGED_GUESTS)))
    log = ["Number of structures read from file  3",
           "Docking approach                     independent"]
    for g in sorted(_CHARGED_GUESTS):
        charge, mult = _CHARGED_GUESTS[g][1]
        best = _CHARGED_EOPT[g]
        log += [
            f"Guest charge and multiplicity .... ({charge} , {mult})",
            f"Final charge and multiplicity .... ({charge} , {mult})",
        ]
        (root / f"job.docker.struc{g}.all.optimized.xyz").write_text(
            "6\n"
            f"1 Eopt={best + 0.005:.10f} (Eh) Einter=-1.000000 (kcal/mol)\n"
            + _HOST_ATOMS + _CHARGED_GUESTS[g][2]
            + "6\n"
            f"2 Eopt={best:.10f} (Eh) Einter=-5.000000 (kcal/mol)\n"
            + _HOST_ATOMS + _CHARGED_GUESTS[g][2])
        log += [
            f"All optimized structures saved to  :      "
            f"job.docker.struc{g}.all.optimized.xyz",
            "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)",
        ]
    log.append(f"The lowest energy structure was 2, with energy {_CHARGED_EOPT[2]:.6f}.")
    (root / "job.docker.xyz").write_text("".join(
        f"6\n{_CHARGED_EOPT[g]:.10f}\n" + _HOST_ATOMS + _CHARGED_GUESTS[g][2]
        for g in sorted(_CHARGED_GUESTS, key=lambda g: _CHARGED_EOPT[g])))
    log.append("Docked structures saved to    job.docker.xyz")
    log.append(DONE)
    (root / "job.out").write_text("\n".join(log) + "\n")
    return root


def _xtb_pool_atoms(z):
    """Six atoms whose last oxygens sit at `z` and `z + 1.4`, so a pose read
    from the wrong guest or structure is visible."""
    return [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0),
            ("C", 3.0, 0.0, 0.0), ("C", 4.5, 0.0, 0.0),
            ("O", 0.0, 0.0, z), ("O", 0.0, 0.0, z + 1.4)]


def _dock_host(root):
    """A finished GFN2 water optimisation: the docking test's host."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB Opt\n* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
    (root / "job.out").write_text(_opt(2, [-10.0, -10.1]) + _CONVERGED + "\n" + DONE + "\n")
    return root


def _dock_guest(root, charge=-1, mult=1):
    """A finished CREST search with three conformers, its charge and
    multiplicity from its own log: the docking test's guest."""

    root.mkdir(parents=True)
    log = (CREST_DONE_LOG.replace("--chrg 1", f"--chrg {charge}")
           .replace("Molecular charge    : 1", f"Molecular charge    : {charge}"))
    (root / "crest.out").write_text(log)
    (root / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
    return root


def _multilayer_mode_job(root, stem, n_freqs, n_atoms, moving):
    """A multilayer job whose log printed only its QM block (3 atoms of the
    8-atom input) and whose Hessian covers the whole model: `n_freqs` modes,
    the one at `moving` carrying a pattern for `n_atoms` atoms."""
    d = root / stem
    d.mkdir(parents=True)
    (d / "job.inp").write_text(
        "! QM/XTB r2SCAN-3c Opt Freq PAL8\n%maxcore 4000\n%qmmm\n"
        "  QMAtoms {5:7} end\n  Charge_Total 0\n  Mult_Total 1\nend\n"
        "* xyzfile 0 1 start.xyz\n")
    (d / "start.xyz").write_text(
        "8\nstart\n" + "".join(f"C {i * 1.5:.1f} 0.0 0.0\n" for i in range(8)))
    freqs = [float(i + 1) for i in range(n_freqs)]
    vectors = {i: [0.0] * (3 * n_atoms) for i in range(n_freqs)}
    vectors[moving] = [0.1] * (3 * n_atoms)
    (d / "job.out").write_text(
        "QM1 Subsystem                    ...  5 6 7\n"
        "CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
        "  O      0.000000    0.000000    0.000000\n"
        "  H      0.960000    0.000000    0.000000\n"
        "  H     -0.240000    0.930000    0.000000\n"
        "\n"
        + _freqs(freqs) + _normal_modes(vectors) + DONE + "\n")
    return d


def _displace_job(root):
    """The `modes_all` fixture: three atoms, one imaginary and five real
    modes, from the shared `MODE_FREQS` / `MODE_VECTORS`. The latest (cycle
    2) geometry is O (0.2,0,0), H (1.16,0,0), H (-0.04,0.93,0)."""

    job_dir = root / "modes_all"
    job_dir.mkdir()
    (job_dir / "job.inp").write_text(_OPT_FREQ)
    (job_dir / "job.out").write_text(
        _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
        + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
    return job_dir


def _atoms_job(root, name, atoms):
    """A finished single-point job with exactly `atoms`."""
    d = root / name
    d.mkdir(parents=True)
    (d / "job.inp").write_text("! r2SCAN-3c\n* xyz 0 1\n"
                               + "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms)
                               + "*\n")
    coords = ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
              + "".join(f"  {el:<2} {x:12.6f} {y:12.6f} {z:12.6f}\n"
                        for el, x, y, z in atoms))
    (d / "job.out").write_text(coords + "\nFINAL SINGLE POINT ENERGY     -1.000000000\n"
                               + DONE + "\n")
    return d


def _click_event(pane, col, row):
    """A Click whose content offset is `(col, row)` in the pane, so a test can
    call the handler without waiting for a frame in between."""
    from textual.events import Click

    gutter = pane.gutter
    x = col + gutter.left
    y = row + gutter.top
    return Click(pane, x, y, 0, 0, 1, False, False, False,
                 screen_x=pane.region.x + x, screen_y=pane.region.y + y)


def _input_job(root, name, text):
    """An ORCA job `name` whose input `name.inp` holds exactly `text`."""
    d = root / name
    d.mkdir(parents=True)
    (d / f"{name}.inp").write_text(text)
    return d


def _drawn_border(value):
    """What a border's read-back markup draws: `border_subtitle` and
    `border_title` return console markup, which Textual parses when it
    paints -- the same read the #234 notice test makes."""
    from textual.content import Content

    return Content.from_markup(str(value or ""))


_FAKE_SSH = '''#!/bin/sh
# A stand-in for ssh in orcamon's tests: it drops ssh's options and the host
# and runs the command on this machine. Host `unreachable` fails the way ssh
# does; host `noisy` prints a login banner on stdout first.
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-O) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
host="$1"; shift
if [ "$host" = "unreachable" ]; then
  echo "ssh: connect to host unreachable port 22: Connection refused" >&2
  exit 255
fi
[ "$host" = "noisy" ] && echo "Welcome to the cluster"
[ $# -eq 0 ] && exit 0
exec /bin/sh -c "$*"
'''


def _fake_ssh(directory):
    """Write the stand-in ssh above as `directory/ssh` (mode 755); returns it."""
    from pathlib import Path

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    ssh = directory / "ssh"
    ssh.write_text(_FAKE_SSH)
    ssh.chmod(0o755)
    return ssh


class _Remote:
    """The synthetic tree behind the stand-in ssh, the cache isolated.

    No real host is reached: `ORCAMON_SSH` is the script above and
    `ORCAMON_REMOTE_PYTHON` is this interpreter, so the remote side is this
    machine under a fake host name."""

    def __enter__(self):
        from pathlib import Path

        from orcamon.core import liveness, remote

        self._tmp = tempfile.TemporaryDirectory(prefix="orcamon_remote_")
        base = Path(self._tmp.name)
        self._env = {k: os.environ.get(k) for k in (
            "XDG_CACHE_HOME", "ORCAMON_ROOT", "COLUMNS",
            "ORCAMON_SSH", "ORCAMON_REMOTE_PYTHON")}
        os.environ["XDG_CACHE_HOME"] = str(base / "cache")
        os.environ.pop("ORCAMON_ROOT", None)
        os.environ["COLUMNS"] = "120"
        os.environ["ORCAMON_SSH"] = str(_fake_ssh(base / "bin"))
        os.environ["ORCAMON_REMOTE_PYTHON"] = sys.executable
        self.root = base / "tree"
        self.dirs = _tree(self.root)
        liveness.PROBES["test"] = _AliveProbe
        _AliveProbe.ALIVE = {self.dirs["scan_running"]}
        _AliveProbe.STARTS = {}
        self.spec = f"fakehost:{self.root}"
        self.mirror = remote.Mirror(remote.parse_spec(self.spec))
        return self

    def __exit__(self, *exc):
        from orcamon.core import liveness

        liveness.PROBES.pop("test", None)
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


@contextlib.contextmanager
def _skill_home(home, state):
    """Point HOME and the state dir at scratch folders and turn the automatic
    skill check on for the block (#136). The suite normally silences it."""
    saved = {key: os.environ.get(key)
             for key in ("HOME", "XDG_STATE_HOME", "ORCAMON_NO_SKILL_CHECK")}
    os.environ["HOME"] = str(home)
    os.environ["XDG_STATE_HOME"] = str(state)
    os.environ.pop("ORCAMON_NO_SKILL_CHECK", None)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _write_installed_skill(directory, *, version=None, edit=None, stamp=True):
    """Write a complete installed copy of the skill into DIRECTORY, as
    `skill install` would, with the stamp set to VERSION (or no stamp at
    all), and one shipped file replaced by EDIT's text."""
    from pathlib import Path

    from orcamon import __version__
    from orcamon.cli import build_parser, skill

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in skill.all_files(build_parser()).items():
        if name == "SKILL.md" and stamp:
            text = skill.stamped(text)
            if version is not None:
                text = text.replace(f"orcamon_version: {__version__}",
                                    f"orcamon_version: {version}")
        if edit is not None and name == edit[0]:
            text = edit[1]
        (directory / name).write_text(text, encoding="utf-8")
    return directory


def _skill_version_line(directory, version):
    from orcamon import __version__
    return (f"orcamon: warning: the skill at {directory} is {version}; "
            f"this orcamon is {__version__}. Run `orcamon skill install`.")


def _runs_tree(root):
    """The ORCA, xtb and CREST jobs XC6's test reads: a finished and a killed
    CREST run (with one scratch directory), a SLURM-named xtb run, an ORCA job
    sharing its directory with an xtb run, a launcher for a run not started,
    and a directory that is no job at all (D2, D5)."""
    from pathlib import Path

    root = Path(root)

    def write(rel, text):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    write("crest_done/crest.out", CREST_DONE_LOG)
    write("crest_done/crest_conformers.xyz", CREST_CONFORMERS_XYZ)
    write("crest_done/crest_best.xyz", WATER_XYZ)
    write("crest_done/MDFILES/xtbopt.xyz", WATER_XYZ)
    write("crest_killed/crest.out", CREST_KILLED_LOG)
    write("crest_killed/crest_conformers.xyz", CREST_CONFORMERS_XYZ)
    write("xtb_slurm/slurm-7.out", XTB_OPT_LOG)
    write("xtb_slurm/xtbopt.xyz", WATER_XYZ)
    write("xtb_slurm/mol.xyz", WATER_XYZ)
    write("mixed/job.inp", "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")
    write("mixed/run.log", XTB_FAIL_LOG)
    write("notrun/run.sh",
          'cd "$(dirname "$0")"\n/opt/crest/crest mol.xyz --gfnff > crest.out 2>&1\n')
    write("notrun/mol.xyz", WATER_XYZ)
    write("nothing/mol.xyz", WATER_XYZ)
    write("orca/job.inp", "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n")


def _smiles_run(root):
    """The `new` arguments both SMILES tests use: this root, no cache, and a
    fresh draft directory per case under `root`."""
    return ["--root", str(root), "--liveness", "mtime", "--no-cache", "new"]


SET_TOP_KEYS = ["schema", "partners", "changes", "source", "resolved"]


def _propose_mapped(root, reaction):
    """`orcamon propose partners/A partners/B --mapped REACTION` in `root`,
    writing `root/set.json`."""
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "propose", "partners/A", "partners/B", "--mapped", reaction,
                     "--out", str(root / "set.json")])


def _set_element(document, atom):
    """The element of a set change's `[label, index]` atom."""
    label, index = atom
    partner = next(item for item in document["partners"] if item["label"] == label)
    return partner["elements"][index]


def _set_changes(document):
    """A set's changes as this test writes them -- `(kind, ((label, element),
    ...))` -- in the file's own order, so the Reacting pair comes first."""
    return [(change["kind"],
             tuple((atom[0], _set_element(document, atom)) for atom in change["atoms"]))
            for change in document["changes"]]


_CH_COMPLEX = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0),
               ("C", 2.80, 0.0, 0.0), ("H", 2.80, 1.10, 0.0), ("H", 2.80, -1.10, 0.0),
               ("O", 4.00, 0.0, 0.0)]


_CH_HYDRATE = [("O", 0.0, 0.0, 0.0), ("H", 3.82, 0.0, 0.0), ("H", -0.24, 0.93, 0.0),
               ("C", 1.43, 0.0, 0.0), ("H", 1.43, 1.10, 0.0), ("H", 1.43, -1.10, 0.0),
               ("O", 2.86, 0.0, 0.0)]


_CH_HYDRATE_OTHER_H = [("O", 0.0, 0.0, 0.0), ("H", -0.24, 0.93, 0.0), ("H", 3.82, 0.0, 0.0),
                       ("C", 1.43, 0.0, 0.0), ("H", 1.43, 1.10, 0.0), ("H", 1.43, -1.10, 0.0),
                       ("O", 2.86, 0.0, 0.0)]


_CH_H_ON_C = [("O", 0.0, 0.0, 0.0), ("H", 1.43, 0.0, 1.10), ("H", -0.24, 0.93, 0.0),
              ("C", 1.43, 0.0, 0.0), ("H", 1.43, 1.10, 0.0), ("H", 1.43, -1.10, 0.0),
              ("O", 2.86, 0.0, 0.0)]


def _change_jobs(root, shapes):
    """`new FILE` drafts of the shapes under `root`, each as an `.xyz` written
    here. Returns None, or the first draft that failed."""
    (root / "shapes").mkdir(parents=True, exist_ok=True)
    for name, atoms in shapes:
        path = root / "shapes" / f"{name}.xyz"
        path.write_text(f"{len(atoms)}\n\n"
                        + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                                  for element, x, y, z in atoms))
        code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", str(path), "--charge", "0",
                                   "--mult", "1", "--draft", str(root / name),
                                   "--no-focus"])
        if code != 0:
            return f"{name}: exit {code} {(out + err).strip()}"
    return None


_CHANGES_SHAPES = [("complex", _CH_COMPLEX), ("hydrate", _CH_HYDRATE),
                   ("other", _CH_HYDRATE_OTHER_H), ("h_on_c", _CH_H_ON_C)]


def _water_formaldehyde_set(root):
    """The Bond-change set of water's O adding to formaldehyde and one H
    moving to the carbonyl O, written by `propose --mapped` on two drafts."""
    (root / "partners").mkdir(parents=True, exist_ok=True)
    for label, smiles in (("A", "O"), ("B", "C=O")):
        code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", "--smiles", smiles, "--draft",
                                   str(root / "partners" / label), "--no-focus"])
        if code != 0:
            return f"partner {label}: exit {code} {(out + err).strip()}"
    reaction = ("[H:1][O:2][H:3].[CH2:4]=[O:5]>>[H:1][O:2][CH2:4][O:5][H:3]")
    code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                               "propose", "partners/A", "partners/B", "--mapped", reaction,
                               "--out", str(root / "set.json")])
    return None if code == 0 else f"propose: exit {code} {(out + err).strip()}"


_RC_EC = [("O", 0.0, 0.0, 0.0), ("H", -0.96, 0.0, 0.0), ("H", 0.60, 0.75, 0.0),
          ("C", 2.80, 0.0, 0.0), ("H", 2.80, 1.10, 0.0), ("H", 2.80, -1.10, 0.0),
          ("O", 4.00, 0.0, 0.0)]


def _rc_geometry(root, name, atoms):
    """One encounter complex as an `.xyz` draft under `root`."""
    (root / "shapes").mkdir(parents=True, exist_ok=True)
    path = root / "shapes" / f"{name}.xyz"
    path.write_text(f"{len(atoms)}\n\n"
                    + "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                              for element, x, y, z in atoms))
    code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                               "new", str(path), "--charge", "0", "--mult", "1",
                               "--draft", str(root / name), "--no-focus"])
    return None if code == 0 else f"{name}: exit {code} {(out + err).strip()}"


def _propose_enumerate(root, *extra, out="candidates.json"):
    """`orcamon propose partners/A partners/B --enumerate` in `root`, writing
    `root/out`."""
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "propose", "partners/A", "partners/B", "--enumerate",
                     "--out", str(root / out), *extra])


def _candidate_shapes(document):
    """Each Candidate's changes as this test writes them: `(kind, (element,
    element))` in the file's own order, the Reacting pair first."""
    return [[(change["kind"],
              tuple(_set_element(document, atom) for atom in change["atoms"]))
             for change in candidate["changes"]]
            for candidate in document["candidates"]]


def _propose_enumerate_one(root, *extra, out="candidates.json"):
    """`orcamon propose partners/A --enumerate` in `root`, writing `root/out`."""
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "propose", "partners/A", "--enumerate",
                     "--out", str(root / out), *extra])


def _one_partner_draft(root, smiles):
    """One partner draft from SMILES, as a one-molecule run writes it."""
    (root / "partners").mkdir(parents=True, exist_ok=True)
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "new", "--smiles", smiles,
                     "--draft", str(root / "partners" / "A"), "--no-focus"])


def _one_atom_shape(document, candidate):
    """One Candidate's changes as `(kind, (element, index), (element, index))`
    in the document's own order."""
    return [(change["kind"],
             tuple((_set_element(document, atom), atom[1]) for atom in change["atoms"]))
            for change in candidate["changes"]]


def _screen_key(product):
    """A product's species key, as the stand-in reads it from the xyz comment."""
    return f"{product['smiles']}|{product['charge']}|{product['unpaired']}"


def _screen_folder(root, products):
    """A Reaction folder with one Candidate per product dict, and the partners
    the screen optimises: water A and methane B."""
    import json

    folder = root / "reaction"
    folder.mkdir(parents=True)
    candidates = []
    for rank, product in enumerate(products, 1):
        candidates.append({"rank": rank, "changes": [],
                           "products": [product], "screen": None})
    document = {
        "schema": 2,
        "partners": [
            {"label": "A", "job": "partners/A", "smiles": "O",
             "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]},
            {"label": "B", "job": "partners/B", "smiles": "C",
             "elements": ["C", "H", "H", "H", "H"],
             "bonds": [[0, 1], [0, 2], [0, 3], [0, 4]]},
        ],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 5},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": None, "open_shell": None, "ceiling": None, "starts": 1,
        "candidates": candidates,
    }
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    return folder


def _screen_results(products, product_energies, partners=(-10.0, -20.0)):
    """The stand-in results: the two partners' energies and each product's
    energy (and a moved geometry when one is given)."""
    results = {"O|0|0": {"energy": partners[0]},
               "C|0|0": {"energy": partners[1]}}
    for product, answer in zip(products, product_energies):
        results[_screen_key(product)] = answer
    return results


def _plan_folder(root, entries, poses=None, ceiling=250.0, reference=True,
                 partner_atoms=None):
    """A screened Reaction folder with a finished xtb pool and, by default,
    a reference: the starting point a `--plan` test reads."""
    import json

    folder, written = _explore_folder(root, entries, None,
                                      partner_atoms=partner_atoms)
    products = [item.get("product") or {"smiles": "CC", "charge": 0,
                                        "unpaired": 0} for item in written]
    # The partners are two methanes at -20 Eh each, so a product at -40 Eh is
    # at 0 kJ/mol and under any ceiling the test sets.
    screen = screen_standin(root, _screen_results(
        products, [{"energy": -40.0} for _ in products]))
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  "none", "--xtb", str(screen), "--cores", "1")
    if code != 0:
        raise AssertionError(f"the plan fixture's --screen exited {code}: "
                             f"{(out + err)[:400]}")
    document = json.loads((folder / "candidates.json").read_text())
    document["ceiling"] = ceiling
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    if reference:
        partners = sum(partner["energy_kj"] for partner in document["partners"])
        (folder / "reference.json").write_text(json.dumps({
            "schema": 1, "energy_eh": partners / 2625.4996, "partners": []}))
    if poses is not None:
        xtb_dock_job(folder / "dock", 1,
                      [(-41.0 + 0.01 * index, atoms)
                       for index, atoms in enumerate(poses)])
    return folder, written


def _crest_plan(root, folder, *extra, crest=None):
    """`explore --plan` over a fixture, with the suite's stand-in xtb and
    ORCA (and a named CREST stand-in when a test watches it)."""
    standins = bench_arm_standins(root)
    xtb = route_xtb(root)
    with _route_env(root, folder, root / "prepared"):
        return _route_plan_run(root, folder, standins, xtb, *extra,
                               *(("--crest", str(crest)) if crest else ()))


def _crest_resume_standin(root):
    """A CREST stand-in that copies the run it replaces into the new output
    and appends its normal termination, so the job reads finished."""
    path = root / "resume-crest"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, shutil, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('Conformer-Rotamer Ensemble Sampling Tool')\n"
        "    print('        Version 3.0.2')\n"
        "    sys.exit(0)\n"
        "open(os.environ['ROUTE_CREST_CALLS'], 'a').write('crest\\n')\n"
        "if os.path.exists('job.out.1'):\n"
        "    shutil.copyfile('job.out.1', 'job.out')\n"
        "with open('job.out', 'a') as handle:\n"
        "    handle.write(' CREST terminated normally.\\n')\n"
        "sys.exit(0)\n")
    path.chmod(0o755)
    return path


def _crest_copies_prepared(root):
    """A CREST stand-in that copies the files prepared for its own working
    directory into it, as a finished search leaves them."""
    path = root / "prepared-crest"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, shutil, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('Conformer-Rotamer Ensemble Sampling Tool')\n"
        "    print('        Version 3.0.2')\n"
        "    sys.exit(0)\n"
        "source = os.path.join(os.environ['CREST_PREPARED'], 'crest',\n"
        "                      os.path.basename(os.getcwd()))\n"
        "for name in os.listdir(source):\n"
        "    shutil.copy2(os.path.join(source, name), name)\n"
        "sys.exit(0)\n")
    path.chmod(0o755)
    return path


def _prepare_crest(root, name, lowest=-12.51, conformers=2, shift=0.0):
    """The finished log and ensemble a refreshed `crest/<name>` leaves."""
    folder = root / "prepared" / "crest" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "job.out").write_text(
        BENCH_CREST_LOG.replace("-12.51000", f"{lowest:.5f}").replace(
            "COUNT", str(conformers)))
    geometry = (root / "reaction" / "partners" / name / "job.xyz").read_text()
    (folder / "crest_conformers.xyz").write_text(
        _ensemble_frames(geometry, conformers, lowest=lowest, shift=shift))
    return folder


def _plan_one_flexible(root, keep=True, solvent=None):
    """A screened Reaction folder whose A is flexible (benzyl alcohol) and
    whose B is a rigid methane, with no CREST search yet. With `keep=False`
    the ceiling keeps no Candidate, so --ts has no scan to run."""
    import json

    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True)
    for smiles, name in (("OCc1ccccc1", "partners/A"), ("C", "partners/B")):
        written = new_smiles_job(folder, smiles, name)
        assert written[0] == 0, (name, written)
    proposed = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                  out="candidates.json")
    assert proposed[0] == 0, proposed
    screen = screen_standin(root, {})
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  solvent or "none", "--xtb", str(screen),
                                  "--cores", "1")
    assert code == 0, (out, err)
    document = json.loads((folder / "candidates.json").read_text())
    document["ceiling"] = 250.0 if keep else -1000.0
    for candidate in document["candidates"]:
        candidate["screen"]["above_ceiling"] = None
        candidate["screen"]["product_energy_kj"] = -40.0
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    return folder


def _with_prepared_crest(root, prepare):
    """`CREST_PREPARED` around a call, restored afterwards."""
    import contextlib
    import os

    @contextlib.contextmanager
    def scope():
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(prepare)
        try:
            yield
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved
    return scope()


def _long_crest(root, seconds, die=False, name="chunked-crest"):
    """A CREST stand-in that outlives the plan's settle window; then either
    copies the prepared finished search into its folder (its log's normal
    termination included) or dies without that line."""
    finish = (("print('CREST aborted', flush=True)\n"
               "sys.exit(1)\n") if die else
              ("source = os.path.join(os.environ['CREST_PREPARED'], 'crest',\n"
               "                      os.path.basename(os.getcwd()))\n"
               "sys.stdout.write(open(os.path.join(source, 'job.out')).read())\n"
               "for item in os.listdir(source):\n"
               "    if item != 'job.out':\n"
               "        shutil.copy2(os.path.join(source, item), item)\n"
               "sys.exit(0)\n"))
    path = root / name
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, shutil, sys, time\n"
        "if '--version' in sys.argv:\n"
        "    print('Conformer-Rotamer Ensemble Sampling Tool')\n"
        "    print('        Version 3.0.2')\n"
        "    sys.exit(0)\n"
        "print('Conformer-Rotamer Ensemble Sampling Tool', flush=True)\n"
        "print('        Version 3.0.2', flush=True)\n"
        "print('sampling', flush=True)\n"
        f"time.sleep({seconds})\n" + finish)
    path.chmod(0o755)
    return path


def _dying_xtb(root, marker):
    """The route's stand-in xtb, except that `dock` dies by SIGSEGV while
    `marker` exists."""
    path = root / "dying-xtb"
    path.write_text(f"#!{sys.executable}\n"
                    "import os, signal, sys\n"
                    "if 'dock' in sys.argv[1:] and os.path.exists("
                    f"{str(marker)!r}):\n"
                    "    print('   * xtb-docking algorithm 6.7.1 (fake, dying)', "
                    "flush=True)\n"
                    "    print('crash', flush=True)\n"
                    "    os.kill(os.getpid(), signal.SIGSEGV)\n"
                    + _ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


@contextlib.contextmanager
def _route_env(root, folder, prepared, modes=None, tree=None, hang=None):
    keys = ("ROUTE_SCAN_PEAKS", "ROUTE_PREPARED", "ROUTE_TREE",
            "ROUTE_XTB_CALLS", "ROUTE_SCAN_HANG", "ROUTE_SCAN_HANG_MARKER",
            "ORCAMON_TEST_TREE", "ORCAMON_TEST_PREPARED",
            "ORCAMON_TEST_CALLS")
    saved = {key: os.environ.get(key) for key in keys}
    peaks = root / "scan-peaks.json"
    peaks.write_text(json.dumps(modes or {}))
    os.environ["ROUTE_SCAN_PEAKS"] = str(peaks)
    os.environ["ROUTE_PREPARED"] = str(prepared)
    os.environ["ROUTE_TREE"] = str(tree or folder)
    os.environ["ROUTE_XTB_CALLS"] = str(root / "route-xtb-calls.log")
    if hang is None:
        os.environ.pop("ROUTE_SCAN_HANG", None)
        os.environ.pop("ROUTE_SCAN_HANG_MARKER", None)
    else:
        os.environ["ROUTE_SCAN_HANG"] = hang
        os.environ["ROUTE_SCAN_HANG_MARKER"] = str(root / "scan-hang.marker")
    os.environ["ORCAMON_TEST_TREE"] = str(folder)
    os.environ["ORCAMON_TEST_PREPARED"] = str(prepared)
    os.environ["ORCAMON_TEST_CALLS"] = str(root / "orca-calls.log")
    try:
        yield root / "route-xtb-calls.log"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _route_folder(root, entries, poses, partner_atoms=None):
    """A planned folder: the screen, the reference, the xtb pool and
    `plan.json`."""
    import json

    folder, _entries = _plan_folder(root, entries, poses=poses,
                                    partner_atoms=partner_atoms)
    xtb = route_xtb(root)
    standins = bench_arm_standins(root)
    prepared = root / "prepared"
    prepared.mkdir(exist_ok=True)
    with _route_env(root, folder, prepared):
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
    if code != 0:
        raise AssertionError(f"the route fixture's --plan exited {code}: {out}{err}")
    return folder, json.loads((folder / "plan.json").read_text()), standins, xtb


def _route_prepare(root, folder, plan, modes, full=None):
    """The ORCA outputs the stand-in copies for each interior-peak scan:
    TS-active, full and an IRC; and the xtb ends the IRC leaves."""
    prepared = root / "prepared"
    prepared.mkdir(exist_ok=True)
    from orcamon.core import explore

    for scan in plan["scans"]:
        name = explore.scan_folder_name(scan)
        if modes.get(name, "last") != "interior":
            continue
        energy, imaginary = (full or {}).get(name, (-75.0, -460.0))
        imaginary_modes = ((imaginary,) if isinstance(imaginary, (int, float))
                           else tuple(imaginary))
        bench_ts(prepared, f"scans/{name}/ts-active", bench_pair_at(1.60),
                  imaginary=(-150.0,), amplitudes=BENCH_TS_MODE)
        (prepared / "scans" / name / "ts-active" / "job.hess").write_text(
            "$hessian\n$end\n")
        bench_ts(prepared, f"scans/{name}/full", bench_pair_at(1.55),
                  imaginary=imaginary_modes, amplitudes=BENCH_TS_MODE,
                  energy=energy)
        (prepared / "scans" / name / "full" / "job.hess").write_text(
            "$hessian\n$end\n")
        bench_irc10(prepared, f"scans/{name}/irc",
                     (2.10, 2.00, 1.90, 1.80, 1.60, 1.40, 1.00), pair=(0, 5))
        for stage in ("ts-active", "full", "irc"):
            path = prepared / "scans" / name / stage / "job.out"
            if path.is_file():
                with path.open("a") as handle:
                    handle.write("TOTAL RUN TIME: 0 days 0 hours 0 minutes "
                                 "0 seconds 0 msec\n")
    return prepared


def _proton_entry():
    """The c9 hydration shape: C0-C5 forms while H1 moves from C0 to C5.
    Two methanes at the bench pair's geometry."""
    atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0),
             (5, "H", 0), (6, "C", 1), (7, "H", 1), (8, "H", 1),
             (9, "H", 1), (10, "H", 1)]
    bonds = [(1, 2, "broken"), (1, 3, "kept"), (1, 4, "kept"),
             (1, 5, "kept"), (6, 7, "kept"), (6, 8, "kept"),
             (6, 9, "kept"), (6, 10, "kept"),
             (1, 6, "formed"), (2, 6, "formed")]
    return bench_entry("c9", atoms, bonds, smiles=("C", "C"),
                        forming=[[1, 6]])


def _heavy_pair_atoms(distance=2.0):
    """A ten-atom pair with two heavy atoms per partner: C0-C5 and O1-O6 are
    the changed heavy bonds."""
    return [("C", 0.0, 0.0, 0.0), ("O", 0.0, 0.0, 1.90),
            ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0),
            ("H", 0.0, 0.0, -1.09),
            ("C", distance, 0.0, 0.0), ("O", distance + 1.90, 0.0, 0.0),
            ("H", distance, 0.0, -1.09), ("H", distance, 1.09, 0.0),
            ("H", distance, -1.09, 0.0)]


def _two_heavy_entry():
    """A Candidate with two changed heavy-atom bonds, the shape the Nested
    fallback is bounded for."""
    atoms = [(1, "C", 0), (2, "O", 0), (3, "H", 0), (4, "H", 0),
             (5, "H", 0), (6, "C", 1), (7, "O", 1), (8, "H", 1),
             (9, "H", 1), (10, "H", 1)]
    bonds = [(1, 3, "kept"), (1, 4, "kept"), (1, 5, "kept"),
             (6, 8, "kept"), (6, 9, "kept"), (6, 10, "kept"),
             (1, 6, "formed"), (2, 7, "formed")]
    return bench_entry("c1", atoms, bonds, smiles=("C", "C"),
                        forming=[[1, 6]])


def _first_pass_irc_ends():
    """A first-pass saddle of another reaction: C0-C5 forms and O1-O7 does
    not, so the Candidate's own two-heavy set is not what it found."""
    return _heavy_pair_atoms(3.00), _heavy_pair_atoms(1.52)


def _write_heavy_profile(folder, plan, bond, mode):
    """A One-bond scan's profile in the route stand-in's mode: a 19-point
    interior peak or a falling end."""
    from orcamon.core import explore

    scan = next(scan for scan in plan["scans"]
                if scan["kind"] == "one-bond"
                and sorted(scan["bonds"][0]) == sorted(bond))
    job = folder / "scans" / explore.scan_folder_name(scan) / "scan"
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.out").write_text("normal termination of xtb\n")
    atoms = _heavy_pair_atoms(2.0)
    energies = []
    for index in range(19):
        if mode == "interior":
            energies.append(-20.0 - 0.001 * abs(index - 9))
        else:
            energies.append(-20.0 - 0.001 * index)
    (job / "xtbscan.log").write_text("".join(
        bench_frame(atoms, f"energy: {energy:.10f}")
        for energy in energies))


def _same_heavy_bonds_entry(entry_id, remove, added):
    """`_two_heavy_entry`'s two changed heavy bonds with `remove` replaced by
    `added`: a different set with the same changed heavy-atom bonds."""
    base = _two_heavy_entry()
    atoms = [(atom["map"], atom["element"], atom["partner"])
             for atom in base["atoms"]]
    triples = [(bond["atoms"][0], bond["atoms"][1], bond["state"])
               for bond in base["bonds"]
               if sorted(bond["atoms"]) != sorted(remove)]
    triples.extend(added)
    return bench_entry(entry_id, atoms, triples, smiles=("C", "C"),
                        forming=[[1, 6]])


def _finish_scan(tree, scan):
    """A scan's finished output without a profile: the scan ran and ended."""
    from orcamon.core import explore

    job = tree / "scans" / explore.scan_folder_name(scan) / "scan"
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.out").write_text("normal termination of xtb\n")


def _one_molecule_irc_ends(atoms):
    """The test's reactant and product geometries for a ring opening: the
    product turns carbon 0 and its hydrogens about carbon 2 by 90 degrees,
    which breaks the C0-C1 bond and keeps C0-C2 and C1-C2."""
    import math

    from orcamon.core.edit import bonded_pairs

    pairs = bonded_pairs(atoms)
    hydrogens = sorted({j for i, j in pairs
                        if i == 0 and atoms[j][0] == "H"}
                       | {i for i, j in pairs if j == 0 and atoms[i][0] == "H"})
    centre = atoms[2]
    angle = math.radians(90.0)

    def turn(atom):
        element, x, y, z = atom
        dx, dy = x - centre[1], y - centre[2]
        return (element, centre[1] + dx * math.cos(angle) - dy * math.sin(angle),
                centre[2] + dx * math.sin(angle) + dy * math.cos(angle), z)

    product = list(atoms)
    for index in [0, *hydrogens]:
        product[index] = turn(product[index])
    middle = [tuple([one[0]] + [(one[axis] + two[axis]) / 2
                               for axis in (1, 2, 3)])
              for one, two in zip(atoms, product)]
    return atoms, product, middle


def _one_molecule_route_prepared(root, folder, plan):
    """The ORCA and xtb outputs one one-molecule scan needs: both OptTS
    stages, the gate's mode, an IRC and both minimised ends."""
    from orcamon.core import explore
    from orcamon.core.geometry import read_xyz

    scan = plan["scans"][0]
    name = explore.scan_folder_name(scan)
    reactant = read_xyz(folder / "partners" / "A" / "job.xyz")
    rc, pc, middle = _one_molecule_irc_ends(reactant)
    amplitudes = {6: [0.9, 0.9, 0.9, 0.9, 0.9, 0.9]
                  + [0.1] * (3 * len(rc) - 6)}
    prepared = root / "prepared"
    prepared.mkdir(exist_ok=True)
    bench_ts(prepared, f"scans/{name}/ts-active", middle,
              imaginary=(-150.0,), amplitudes=amplitudes)
    (prepared / "scans" / name / "ts-active" / "job.hess").write_text(
        "$hessian\n$end\n")
    bench_ts(prepared, f"scans/{name}/full", middle, imaginary=(-460.0,),
              amplitudes=amplitudes, energy=-75.0)
    (prepared / "scans" / name / "full" / "job.hess").write_text(
        "$hessian\n$end\n")
    irc = prepared / "scans" / name / "irc"
    irc.mkdir(parents=True, exist_ok=True)
    (irc / "job.out").write_text(BENCH_IRC_OUT)
    (irc / "job_IRC_F_trj.xyz").write_text(
        bench_frame(middle, "IRC forward")
        + bench_frame(pc, "IRC forward"))
    (irc / "job_IRC_B_trj.xyz").write_text(
        bench_frame(middle, "IRC backward")
        + bench_frame(rc, "IRC backward"))
    (irc / "start.xyz").write_text(bench_frame(middle, "the TS geometry"))
    return prepared, name


def _one_molecule_ts(root, folder, prepared, name, *extra):
    standins = bench_arm_standins(root)
    with _route_env(root, folder, prepared,
                    {name: "interior"}):
        return explore_route(root, folder, "--ts",
                        "--orca", str(standins["orca"]),
                        "--xtb", str(route_xtb(root)),
                        "--cores", "1", *extra)


def _one_molecule_flexible_folder(root, smiles="OCCC"):
    """A screened one-molecule Reaction folder whose molecule is flexible:
    propanol's rotatable bond makes `sites` call it flexible, and its broken
    bond Candidate is the one the test's IRC ends break."""
    return one_molecule_rigid_folder(root, smiles=smiles)


def _finished_one_crest(folder, conformers=3):
    """A finished `crest/A` search whose own inputs match the folder's
    flexible molecule, with `conformers` frames to read as the pool."""
    source = (folder / "partners" / "A" / "job.xyz").read_text()
    job = _crest_job(folder, "crest/A", conformers=conformers)
    (job / "crest_best.xyz").write_text(source)
    (job / "crest_conformers.xyz").write_text(
        _ensemble_frames(source, conformers))
    return job


def _finished_supplied_search(root, folder, conformers=4, lowest=-12.51,
                              runtype="nci-mtd", constraints=True,
                              molecule=None):
    """A finished search outside the Reaction folder, of the folder's
    molecule: its own `job.toml`, `job.xyz`, `job.out` and its conformers. Its
    recipe is the plan's own unless `runtype` or `constraints` say otherwise,
    which is what a person's older run carries (#397)."""
    from pathlib import Path

    source = Path(root) / "old" / "2_crest_rc"
    source.mkdir(parents=True, exist_ok=True)
    base = Path(molecule) if molecule is not None else (
        Path(folder) / "partners" / "A")
    geometry = (base / "job.xyz").read_text()
    (source / "job.xyz").write_text(geometry)
    lines = ["# orcamon crest flags: --quick", 'input = "job.xyz"',
             f'runtype = "{runtype}"']
    if constraints:
        lines.append('constraints = "job.xcontrol"')
    lines += ["threads = 1", "", "[calculation]", "",
              "[[calculation.level]]", 'method = "gfn2"', "chrg = 0",
              "uhf = 0", "", "[[calculation.level]]", 'method = "gfnff"',
              "chrg = 0", "uhf = 0"]
    (source / "job.toml").write_text("\n".join(lines) + "\n")
    if constraints:
        (source / "job.xcontrol").write_text("$constrain\n$end\n")
    (source / "job.out").write_text(
        BENCH_CREST_LOG.replace("-12.51000", f"{lowest:.5f}"))
    (source / "crest_conformers.xyz").write_text(
        _ensemble_frames(geometry, conformers, lowest=lowest))
    return source


def _one_molecule_proposed_folder(root, name, smiles):
    """A one-molecule Reaction folder with a Candidates file and no screen:
    the point the screen is tested from. When a free enumeration refuses every
    bond break as charge-separated (#404), the given-product seam supplies the
    first closed-shell one, since these tests need a Candidate to screen."""
    import json

    from orcamon.build import enumeration

    folder = root / name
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
                         "--atoms", "a0", "a1", "a2",
                         "--out", str(folder / "candidates.json")])
    if proposed[0] != 0:
        raise AssertionError(f"the fixture's propose exited {proposed[0]}: "
                             f"{(proposed[1] + proposed[2])[:300]}")
    document = json.loads((folder / "candidates.json").read_text())
    # A free run may leave only an open-shell radical break, which --plan
    # skips; these tests need a closed-shell Candidate to screen and scan.
    needs = (not document["candidates"]
             or all(any(product["unpaired"] for product in candidate["products"])
                    for candidate in document["candidates"]))
    if needs:
        labels, _side_of, before, _number = enumeration._side(document["partners"])
        for pair in sorted(before):
            after = sorted(before - {pair})
            chosen = enumeration.enumerate_sets(
                document["partners"], region=tuple(("A", atom) for atom in pair),
                max_form=0, max_break=1, max_changes=1,
                product=(labels, after))
            if chosen and all(product["unpaired"] == 0
                              for candidate in chosen
                              for product in candidate["products"]):
                document["candidates"] = chosen
                (folder / "candidates.json").write_text(
                    json.dumps(document, indent=1) + "\n")
                break
    return folder


def _route_table_folder(root, entry=None):
    """A folder and Candidates document for the route report's own tests,
    with the partners and one Candidate's set already written."""
    folder, _entries = _explore_folder(
        root, [{"rank": 1, "entry": entry or _explore_entry(False)}], None)
    return folder, json.loads((folder / "candidates.json").read_text())


def _route_end(tree, scan, side, atoms, energy=-20.0):
    from orcamon.core import explore

    path = tree / "scans" / scan / "irc" / f"end{side}.xyz"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(explore.scan_xyz(atoms, f"energy: {energy:.10f}"))
    return path


def _route_saddle(tree, scan, rc, pc, energy=-75.0, imaginary=-460.0,
                  verified=True):
    from orcamon.core import chain, explore

    _route_end(tree, scan, "F", rc)
    _route_end(tree, scan, "B", pc)
    for side, atoms in (("F", rc), ("B", pc)):
        (tree / "scans" / scan / "irc" / f"min{side}.xtbopt.xyz").write_text(
            explore.scan_xyz(atoms, "energy: -20.0 gnorm: 0.001"))
    reaction = explore.reaction_between(
        [atom[0] for atom in rc], chain.bond_pairs(rc), chain.bond_pairs(pc))
    record = {
        "scan": scan, "kind": "one-bond", "answer": 1,
        "job": f"scans/{scan}/full", "energy_eh": energy,
        "imaginary": imaginary, "imaginary_modes": [imaginary],
        "height_kj": 40.0, "verified": verified, "no_irc": False,
        "reaction": None if reaction is None else {
            "formed": reaction["changes"]["formed"],
            "broken": reaction["changes"]["broken"]},
        "ends": {"rc": f"scans/{scan}/irc/minF.xtbopt",
                 "pc": f"scans/{scan}/irc/minB.xtbopt"},
        "rc_energy_eh": -20.0, "pc_energy_eh": -20.0, "barrier_kj": 30.0,
    }
    path = tree / "scans" / scan / "saddle.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n")
    return record


def _route_plan(scans=3, poses=2):
    return {"schema": 5, "solvent": None, "ceiling": 250.0, "starts": 2,
            "nested_bound": 0,
            "poses": [{"point": index + 1} for index in range(poses)],
            "scans": [{"kind": "one-bond", "pose": 1, "bonds": [[0, 5]],
                       "answer": 1, "atoms": [0, 5], "changes": [],
                       "set": []}
                      for _ in range(scans)],
            "charged_skipped": [], "charged_concerted": False}


def _plan_pose(distance=2.0):
    return bench_pair_at(distance)


def _one_molecule_image_document():
    """A one-molecule Candidates document whose c2 is a symmetry image of c1:
    both changes carry the classes [2, 9]. c3's classes [2, 3] match no
    earlier Candidate."""
    def candidate(rank, atoms, classes):
        return {"rank": rank,
                "changes": [{"kind": "formed", "atoms": atoms,
                             "classes": classes}],
                "products": [{"smiles": "C", "charge": 0, "unpaired": 0}],
                "screen": None}

    return {
        "schema": 2,
        "partners": [{"label": "A", "job": "partners/A", "smiles": None,
                      "elements": ["C"] * 10, "bonds": []}],
        "bounds": {"max_form": 1, "max_break": 0, "max_changes": 1},
        "region": [["A", 2], ["A", 4], ["A", 9]],
        "source": {"kind": "enumerated"},
        "solvent": None, "open_shell": None, "ceiling": None, "starts": 3,
        "candidates": [candidate(1, [["A", 2], ["A", 9]], [2, 9]),
                       candidate(2, [["A", 4], ["A", 9]], [2, 9]),
                       candidate(3, [["A", 2], ["A", 3]], [2, 3])],
    }


def _route_ts(root, folder, standins, xtb, *extra):
    return explore_route(root, folder, "--ts",
                    "--orca", str(standins["orca"]),
                    "--xtb", str(xtb),
                    "--crest", str(standins["crest"]),
                    "--cores", "1", *extra)


def _route_plan_run(root, folder, standins, xtb, *extra):
    return explore_route(root, folder, "--plan",
                    "--orca", str(standins["orca"]),
                    "--xtb", str(xtb),
                    "--crest", str(standins["crest"]),
                    "--cores", "1", *extra)


def _fake_conformer_plan(counts, conformers=10):
    """A Plan whose drafts have `counts` conformers each and whose finished
    CREST jobs hold that many frames, with no tree behind it."""
    from orcamon.core import chain

    class Draft:
        rigid = False

        def __init__(self, count):
            self.count = count

    class View:
        tree = tempfile.gettempdir()

        def finished(self, job):
            return True

        def scan(self, job):
            return [{} for _ in range(counts[job.rsplit("/", 1)[1]])]

    return chain.Plan({"solvent": None}, {}, {"A": Draft(counts["A"]),
                                              "B": Draft(counts["B"])},
                      View(), 1, conformers=conformers)


def _procs_under(folder):
    """Every process whose working directory is under `folder`: ours by
    construction, since `folder` is a fresh temporary tree."""
    from pathlib import Path

    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cwd = os.readlink(entry / "cwd")
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode()
        except OSError:
            continue
        if cwd.startswith(str(folder)):
            found.append((int(entry.name), cwd, cmd))
    return found


def _kill_under(folder):
    for pid, _cwd, _cmd in _procs_under(folder):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _plan_slow_xtb(root, marker):
    """The route's stand-in xtb, except that `dock` sleeps while `marker`
    exists. It renames its process to `xtb`, as the ORCA stand-in does, so
    `orcamon stop` finds it."""
    path = root / "slow-xtb"
    path.write_text(f"#!{sys.executable}\n"
                    "import ctypes, os, sys, time\n"
                    "ctypes.CDLL(None).prctl(15, b'xtb', 0, 0, 0)\n"
                    "if 'dock' in sys.argv[1:] and os.path.exists("
                    f"{str(marker)!r}):\n"
                    "    print('   * xtb-docking algorithm 6.7.1 (fake, slow)', "
                    "flush=True)\n"
                    f"    open({str(root / 'docking')!r}, 'a').write('x')\n"
                    "    time.sleep(120)\n"
                    "    sys.exit(0)\n"
                    + _ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def _finish_a_scan(folder, name):
    scan = folder / "scans" / name / "scan"
    scan.mkdir(parents=True, exist_ok=True)
    (scan / "job.out").write_text("normal termination of xtb\n")


def _xyz_frames(text):
    lines = text.splitlines()
    out, index = [], 0
    while index < len(lines):
        count = int(lines[index])
        out.append([line.split() for line in lines[index + 2:index + 2 + count]])
        index += count + 2
    return out


def _distinct_ensemble(path, count=4):
    """A CREST ensemble whose conformers differ, by shifting x."""

    base = _xyz_frames(CREST_CONFORMERS_XYZ)[0]
    text = ""
    for number in range(count):
        text += f"{len(base)}\n  {-10.0 + number * 0.01:.8f}\n"
        for row in base:
            text += f"{row[0]} {float(row[1]) + number:.8f} {row[2]} {row[3]}\n"
    (path / "crest_conformers.xyz").write_text(text)


def _same_x(one, other):
    return all(abs(float(a[1]) - float(b[1])) < 1e-6 for a, b in zip(one, other))


def _plan_two_flexible(root, a=20, b=3):
    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True)
    for smiles, name in (("OCc1ccccc1", "partners/A"), ("OCCC", "partners/B")):
        written = new_smiles_job(folder, smiles, name)
        assert written[0] == 0, written
    proposed = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                  out="candidates.json")
    assert proposed[0] == 0, proposed
    screen = screen_standin(root, {})
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  "none", "--xtb", str(screen), "--cores", "1")
    assert code == 0, (out, err)
    document = json.loads((folder / "candidates.json").read_text())
    document["ceiling"] = 250.0
    for candidate in document["candidates"]:
        candidate["screen"]["above_ceiling"] = None
        candidate["screen"]["product_energy_kj"] = -40.0
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    for name, count in (("A", a), ("B", b)):
        job = _crest_job(folder, f"crest/{name}", conformers=count)
        source = (folder / "partners" / name / "job.xyz").read_text()
        (job / "crest_best.xyz").write_text(source)
        (job / "crest_conformers.xyz").write_text(
            _ensemble_frames(source, count))
    return folder


def _ensemble_frames(source, count, lowest=-12.51, step=0.001, shift=0.0):
    """`count` frames of `source`'s geometry, each comment its energy, and
    optionally shifted along x by `number * shift`."""
    lines = source.splitlines()
    size = int(lines[0])
    rows = lines[2:2 + size]
    text = ""
    for number in range(count):
        text += f"{size}\n{lowest + number * step:.8f}\n"
        for row in rows:
            parts = row.split()
            text += (f"{parts[0]} {float(parts[1]) + number * shift:.8f} "
                     f"{parts[2]} {parts[3]}\n")
    return text


def _plan_job_names(folder):
    return sorted((path.name for path in (folder / "dock").iterdir()
                   if path.is_dir()), key=lambda name: (name[0], int(name[1:])))


def _slow_plan(root, folder, standins, slow, *extra):
    return subprocess.Popen(
        [sys.executable, "-c", "import sys; from orcamon.cli import main; "
         "sys.exit(main(sys.argv[1:]))",
         "--root", str(root), "--liveness", "mtime", "--no-cache",
         "explore", str(folder), "--plan",
         "--orca", str(standins["orca"]), "--xtb", str(slow),
         "--crest", str(standins["crest"]), "--cores", "1", *extra],
        start_new_session=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, env=child_environment())


def _prepare_two_dock_jobs(root, folder):
    """A pool of g1 and g2 jobs written, none run."""
    for name in ("g1", "g2"):
        job = folder / "dock" / name
        job.mkdir(parents=True)
        (job / "job.xtb").write_text(
            "xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        for filename in ("host.xyz", "guest.xyz"):
            (job / filename).write_text("2\n0 1\nH 0 0 0\nH 0 0 0.74\n")


def _status_cost_folder(root, candidates=27, scans=300):
    """A planned folder with `candidates` sets on disk and a 45-job pool,
    for the status cost tests (#380, finding 4)."""
    from orcamon.core import explore

    folder, plan, _standins, _xtb = _route_folder(
        root, [{"rank": 1, "entry": _explore_entry(False),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[bench_pair_at(2.0)])
    document = json.loads((folder / "candidates.json").read_text())
    base = document["candidates"][0]
    set_text = (folder / "c1" / "set.json").read_text()
    document["candidates"] = [
        {**json.loads(json.dumps(base)), "rank": number + 1}
        for number in range(candidates)]
    for number in range(candidates):
        (folder / f"c{number + 1}").mkdir(exist_ok=True)
        (folder / f"c{number + 1}" / "set.json").write_text(set_text)
    for number in range(44):
        xtb_dock_job(folder / "dock", number + 2,
                      [(-41.0 - 0.01 * number,
                        bench_pair_at(2.0 + 0.01 * number))])
    (folder / "candidates.json").write_text(json.dumps(document))
    scans = [{**plan["scans"][0], "pose": 1 + number % 45,
              "bonds": [[number, number + 1]], "answer": 1}
             for number in range(scans)]
    explore.write_plan(folder, {**plan, "scans": scans})
    return folder, document


def _one_candidate(root):
    return _route_folder(
        root, [{"rank": 1, "entry": _explore_entry(False),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[bench_pair_at(2.0)])


def _one_molecule_geometry_folder(root, smiles="CC=O"):
    """A one-molecule Reaction folder whose partner came from a structure
    file, so its lineage has no `new: smiles`, with its Candidates from the
    molecule's own enumeration."""
    source = root / "source"
    made = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "new", "--smiles", smiles, "--draft", str(source),
                     "--no-focus"])
    if made[0] != 0:
        raise AssertionError(f"the fixture's new --smiles exited {made[0]}: "
                             f"{(made[1] + made[2])[:300]}")
    geometry = root / "molecule.xyz"
    geometry.write_text((source / "job.xyz").read_text())
    (root / "partners").mkdir(parents=True, exist_ok=True)
    written = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                        "new", str(geometry), "--charge", "0", "--mult", "1",
                        "--draft", str(root / "partners" / "A"), "--no-focus"])
    if written[0] != 0:
        raise AssertionError(f"the fixture's new FILE exited {written[0]}: "
                             f"{(written[1] + written[2])[:300]}")
    proposed = _propose_enumerate_one(root, "--atoms", "a0", "a1", "a2")
    if proposed[0] != 0:
        raise AssertionError(f"the fixture's propose exited {proposed[0]}: "
                             f"{(proposed[1] + proposed[2])[:300]}")
    return root


def _explore_entry(second=True, entry_id="S2"):
    """The synthetic pair the push tests play: two methanes whose carbons'
    distance closes as the Reacting pair forms, and -- with `second` -- whose
    A-side H1 and H2 come together as the set's second formed bond."""
    atoms = [(1, "C", 0), (2, "H", 0), (3, "H", 0), (4, "H", 0),
             (5, "H", 0), (6, "C", 1), (7, "H", 1), (8, "H", 1),
             (9, "H", 1), (10, "H", 1)]
    bonds = [(1, 2, "kept"), (1, 3, "kept"), (1, 4, "kept"),
             (1, 5, "kept"), (6, 7, "kept"), (6, 8, "kept"),
             (6, 9, "kept"), (6, 10, "kept"), (1, 6, "formed")]
    if second:
        bonds.append((2, 3, "formed"))
    return bench_entry(entry_id, atoms,
                        bonds if not second else bonds,
                        smiles=("C", "C"), forming=[[1, 6]])


def _explore_target(second=True, broken=False):
    """The Target complex's geometry: the carbons at a bond's length, and --
    when the set forms H1-H2 too -- those two hydrogens together. With
    `broken`, H2 also leaves C0: two hydrogens bond and one C-H bond breaks."""
    atoms = list(bench_pair_atoms(1.40))
    if second:
        atoms[1], atoms[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
    if broken:
        atoms[1], atoms[2] = ("H", 0.0, 0.9, 0.0), ("H", 0.0, 1.7, 0.0)
    return atoms


def _explore_docker(root, atoms):
    """The docking job's prepared output: one guest at `atoms`."""
    from pathlib import Path

    job = Path(root)
    job.mkdir(parents=True, exist_ok=True)
    frame = bench_frame(atoms, "2 Eopt=-10.0100000000 (Eh) "
                                "Einter=-5.000000 (kcal/mol)")
    (job / "job.docker.xyz").write_text(bench_frame(atoms, "-10.0100000000"))
    (job / "job.docker.struc1.all.optimized.xyz").write_text(frame)
    (job / "job.docker.struc1.all.preoptimized.xyz").write_text(frame)
    (job / "job.out").write_text(
        "Number of structures read from file  1\n"
        "Docking approach                     independent\n"
        "All preoptimized structures saved to:      "
        "job.docker.struc1.all.preoptimized.xyz\n"
        "All optimized structures saved to  :      "
        "job.docker.struc1.all.optimized.xyz\n"
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 2)\n"
        "The lowest energy structure was 1, with energy -10.010000.\n"
        "Docked structures saved to    job.docker.xyz\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")
    return job


def _explore_prepare(root, ranks, entries, pushes=None, starts=None, poses=None):
    """The stand-in ORCA's outputs, one folder per job: the Start pool's
    docking and each Candidate's chain through the Target complex for the
    ECs in `starts` (default: the first). `pushes` gives each Candidate's
    push-step energies; `poses` gives the pool's pose geometries."""
    from pathlib import Path

    prepared = Path(root) / "prepared"
    if poses is None:
        _explore_docker(prepared / "dock", bench_pair_atoms(2.00))
    else:
        pool_docker_job(prepared / "dock", poses)
    for position, rank in enumerate(ranks):
        for number in (starts or {}).get(rank) or [1]:
            base = f"c{rank}/ec-{number}"
            atoms = bench_pair_atoms(2.00)
            bench_opt(prepared, f"{base}/opt", atoms)
            for step in range(1, 6):
                bench_opt(prepared, f"{base}/align/s{step}", atoms)
            bench_opt(prepared, f"{base}/aligned-constrained", atoms)
            bench_opt(prepared, f"{base}/aligned", atoms)
            energies = (pushes or {}).get(rank) or [0.001 * step for step in range(1, 7)]
            for step in range(1, 7):
                bench_opt(prepared, f"{base}/push/s{step}", atoms,
                           energy=-75.0 + energies[step - 1])
            target = (entries[position].get("target")
                      or _explore_target(entries[position].get("second", True)))
            bench_opt(prepared, f"{base}/target", target)
    return prepared


def _explore_folder(root, entries, products, source=None, partner_atoms=None):
    """A Reaction folder: the partners' jobs, each Candidate's partner set,
    and candidates.json with the screen not yet run. Each entry is a dict:
    `entry` (a `bench_entry`), `product`, and `second` for its target.
    `source` is the document's: the enumeration by default, a mapped
    reaction or a product when the line gave one. `partner_atoms` is the two
    partners' geometries when a test's atoms are not the bench pair's."""
    import json
    from pathlib import Path

    folder = Path(root) / "reaction"
    folder.mkdir(parents=True, exist_ok=True)
    halves = bench_pair_atoms(2.00)
    if partner_atoms is None:
        partner_atoms = (halves[:5], halves[5:])
    for name, atoms in zip(("A", "B"), partner_atoms):
        job = bench_job(folder, f"partners/{name}", "! XTB Opt", atoms)
        (job / "job.out").write_text(bench_out(atoms))
        (job / "job.xyz").write_text(bench_xyz(atoms))
    entries = [{**item, "entry": item.get("entry") or _explore_entry(
        item.get("second", True), f"c{item['rank']}")} for item in entries]
    candidates = []
    for item in entries:
        bench_write_set(folder, f"c{item['rank']}", item["entry"], resolved=False)
        document = json.loads((folder / f"c{item['rank']}" / "set.json").read_text())
        product = item.get("product") or {"smiles": "CC", "charge": 0,
                                          "unpaired": 0}
        candidates.append({"rank": item["rank"], "changes": document["changes"],
                           "products": [product], "screen": None})
    first = json.loads((folder / "c1" / "set.json").read_text())
    document = {
        "schema": 2, "partners": first["partners"],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 5},
        "region": None,
        "source": source or {"kind": "enumerated"},
        "solvent": None, "open_shell": None, "ceiling": None, "starts": 2,
        "candidates": candidates,
    }
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    return folder, entries


@contextlib.contextmanager
def _explore_chain_env(base, folder, prepared):
    """The stand-in ORCA's tree and prepared outputs, and its call log, set
    for one command; every variable touched is restored."""
    import os

    keys = ("ORCAMON_TEST_TREE", "ORCAMON_TEST_PREPARED",
            "ORCAMON_TEST_CALLS")
    saved = {key: os.environ.get(key) for key in keys}
    os.environ["ORCAMON_TEST_TREE"] = str(folder)
    os.environ["ORCAMON_TEST_PREPARED"] = str(prepared)
    os.environ["ORCAMON_TEST_CALLS"] = str(base / "calls.log")
    try:
        yield base / "calls.log"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _explore_binaries(base, standins):
    return ("--orca", str(standins["orca"]), "--xtb", str(standins["xtb"]),
            "--crest", str(standins["crest"]))


_FIXTURE_HOME = None


def _fixture_home():
    """The directory the suite's workers share for built fixtures, or a
    private one when the script runs outside the suite's own temporary
    folder (a single test driven from another process)."""
    global _FIXTURE_HOME
    if _FIXTURE_HOME is None:
        home = os.environ.get("ORCAMON_SUITE_TMPDIR")
        if home and os.path.isdir(home):
            _FIXTURE_HOME = os.path.join(home, "fixtures")
        else:
            _FIXTURE_HOME = tempfile.mkdtemp(prefix="orcamon-fixtures-")
        os.makedirs(_FIXTURE_HOME, exist_ok=True)
    return _FIXTURE_HOME


def _fixture_name(path):
    import hashlib

    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]


def _built_once(name, build, root):
    """`root` with the fixture `name`'s `reaction` and `prepared` trees. A
    test that finds the tree already built by another test copies it; a test
    that finds none builds it here, for itself, and leaves its tree for the
    later tests that only read it. Nobody waits on another's build: a worker
    that waited could not take the next test, so a copy is only taken when it
    is ready."""
    import shutil
    from pathlib import Path

    home = _fixture_home()
    final = os.path.join(home, _fixture_name(name))
    root = Path(root)
    if os.path.isdir(final):
        shutil.copytree(os.path.join(final, "reaction"), root / "reaction")
        shutil.copytree(os.path.join(final, "prepared"), root / "prepared")
    else:
        build(root)
        _publish_once(name, root)
    return root / "reaction", root / "prepared", bench_arm_standins(root)


def _publish_once(name, root):
    """Make `root`'s `reaction` and `prepared` trees the shared fixture
    `name`, unless another process is publishing it or has already built it.
    A test that runs the chain for its own assertions leaves its tree for the
    tests that only read it. The lock is tried and not waited on, so no test
    idles behind another's publish."""
    import fcntl
    import shutil
    from pathlib import Path

    home = _fixture_home()
    final = os.path.join(home, _fixture_name(name))
    try:
        with open(final + ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.path.isdir(final):
                return
            building = final + f".{os.getpid()}.publishing"
            shutil.rmtree(building, ignore_errors=True)
            os.makedirs(building)
            try:
                shutil.copytree(Path(root) / "reaction",
                                Path(building) / "reaction")
                shutil.copytree(Path(root) / "prepared",
                                Path(building) / "prepared")
            except BaseException:
                shutil.rmtree(building, ignore_errors=True)
                raise
            os.replace(building, final)
    except BlockingIOError:
        pass


def _fixture_pushed(root, name, items, source=None):
    """`_explore_ts_folder`'s screen and push chain, run once and shared: the
    tree a test only continues from."""
    def build(where):
        _explore_ts_folder(where, items, source)

    return _built_once(name, build, root)


def _fixture_searched_with_opt(root, name, items, opt_atoms,
                               extra=("--ts",)):
    """`_fixture_searched`, for a tree whose EC optimisation is at
    `opt_atoms[rank]`."""
    def build(where):
        folder, prepared, standins = _explore_ts_folder_with_opt(
            where, items, opt_atoms)
        with _explore_chain_env(where, folder, prepared):
            code, out, err = explore_route(where, folder, *extra,
                                      *_explore_binaries(where, standins),
                                      "--cores", "1")
        if code != 0:
            raise AssertionError(
                f"fixture {name}: --ts exited {code}: {(out + err)[:400]}")

    return _built_once(name, build, root)


def _top_items():
    """Three Candidates with different push peaks: every one is searched now
    that --top is gone."""
    return [
        {"rank": 1, "second": True, "target": _explore_target(True),
         "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.99}},
        {"rank": 2, "second": False, "target": _explore_target(False),
         "push": [0.0, 0.004, 0.003, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.98}},
        {"rank": 3, "second": True, "broken": True,
         "target": _explore_target(True, True),
         "push": [0.0, 0.002, 0.0015, 0.001, 0.0005, 0.0002],
         "ts": {"ts_energy": -74.97}},
    ]


def _push_a_folder(root, entries, folder, standins, starts=None, poses=None):
    """Screen and push a Reaction folder through the stand-in, after writing
    the pool and push outputs `_explore_prepare` needs."""
    prepared = _explore_prepare(root, [item["rank"] for item in entries],
                                entries, starts=starts, poses=poses)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -10.0}, "CC|0|0": {"energy": -30.0}})
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  "none", "--xtb", str(screen), "--cores", "1")
    with _explore_chain_env(root, folder, prepared):
        code, out, err = explore_route(root, folder, "--push",
                                  *_explore_binaries(root, standins),
                                  "--cores", "1")
    return prepared, code, out + err


def _starts_folder(root, starts):
    """A Reaction folder whose one Candidate has a Start pool of `len(starts)`
    poses, all pushed: each start's push profile, Target complex, Aligned EC
    and (when `ts`) its TS outputs. The push-chosen order is the test's."""

    entries = [{"rank": 1, "entry": _explore_entry(True, "S2"),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0},
                "second": True}]
    folder, written = _explore_folder(root, entries, None)
    poses = [(bench_pair_at(2.0 + 0.01 * number), -75.0 + 0.001 * number)
             for number in range(1, len(starts) + 1)]
    prepared = _explore_prepare(root, [1], written,
                                starts={1: list(range(1, len(starts) + 1))},
                                poses=poses)
    for number, start in enumerate(starts, 1):
        atoms = start.get("opt") or bench_pair_at(2.0)
        bench_opt(prepared, f"c1/ec-{number}/opt", atoms)
        aligned = start.get("aligned") or bench_pair_at(2.0)
        bench_opt(prepared, f"c1/ec-{number}/aligned", aligned,
                   energy=start.get("aligned_energy", -75.0))
        for step, energy in enumerate(start["push"], 1):
            bench_opt(prepared, f"c1/ec-{number}/push/s{step}", atoms,
                       energy=-75.0 + energy)
        bench_opt(prepared, f"c1/ec-{number}/target",
                   start.get("target") or _explore_target(True))
        if start.get("ts", True):
            _explore_ts_outputs(prepared, 1, ec=f"ec-{number}",
                                ts_energy=start.get("ts_energy", -74.99))
            if start.get("barrierless"):
                # The path's highest image is its last: no barrier to the
                # product (#351).
                bench_neb_below_its_ts(
                    prepared, f"c1/ec-{number}/ts",
                    (start.get("ts_energy", -74.99) - 0.02,
                     start.get("ts_energy", -74.99) - 0.01,
                     start.get("ts_energy", -74.99) + 0.01))
        elif start.get("gate_failed"):
            bench_ts(prepared, f"c1/ec-{number}/push/ts", atoms,
                      imaginary=(-20.0,))
    standins = bench_arm_standins(root)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -10.0}, "CC|0|0": {"energy": -30.0}})
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  "none", "--xtb", str(screen), "--cores", "1")
    with _explore_chain_env(root, folder, prepared):
        code, out, err = explore_route(root, folder, "--push",
                                  *_explore_binaries(root, standins),
                                  "--cores", "1")
    if code != 0:
        raise AssertionError(f"the starts fixture's --push exited {code}: "
                             f"{(out + err)[:400]}")
    return folder, prepared, standins


def _tops(value):
    """A push profile of six steps whose highest is the given value."""
    return [value] + [value * fraction for fraction in
                      (0.8, 0.6, 0.4, 0.2, 0.1)]


def _four_change_target():
    """The Target complex of ethane + H2: the carbons at a bond's length, and
    each partner's H1 together as H2 (the test's own hand-worked product)."""
    atoms = list(bench_pair_atoms(1.40))
    atoms[1], atoms[6] = ("H", 0.0, 2.00, 0.0), ("H", 0.0, 2.90, 0.0)
    return atoms


def _given_reaction_three_starts(root, propose):
    """A Reaction folder made by `propose` (a mapped reaction or a product),
    screened, pushed and prepared with three shortlisted starts. Returns
    `(document, prepared, standins)`; the folder is `root` itself."""
    import json

    failed = partner_drafts(root, [("A", "C"), ("B", "C")])
    if failed:
        raise AssertionError(failed)
    code, out, err = propose(root)
    if code != 0:
        raise AssertionError(f"propose exited {code}: {(out + err)[:400]}")
    document = json.loads((root / "candidates.json").read_text())
    screen = screen_standin(root, {
        "C|0|0": {"energy": -10.0},
        "[H]C([H])([H])C([H])([H])[H]|0|0": {"energy": -19.5},
        "[H][H]|0|0": {"energy": -1.0}})
    with screen_env(root):
        code, out, err = explore_route(root, root, "--screen", "--solvent", "none",
                                  "--xtb", str(screen), "--cores", "1")
    if code != 0:
        raise AssertionError(f"screen exited {code}: {(out + err)[:400]}")
    poses = [(bench_pair_at(2.0 + 0.01 * number), -75.0 + 0.001 * number)
             for number in (1, 2, 3)]
    prepared = _explore_prepare(root, [1],
                                [{"second": True,
                                  "target": _four_change_target()}],
                                starts={1: [1, 2, 3]}, poses=poses)
    # Three distinct Aligned ECs, so the duplicate rule keeps all three
    # starts, and a passing TS under each so the tier searches rather than
    # retrying a failed stand-in.
    for number, distance in ((1, 2.00), (2, 2.40), (3, 2.80)):
        bench_opt(prepared, f"c1/ec-{number}/aligned", bench_pair_at(distance))
        _explore_ts_outputs(prepared, 1, ec=f"ec-{number}")
    standins = bench_arm_standins(root)
    with _explore_chain_env(root, root, prepared):
        code, out, err = explore_route(root, root, "--push",
                                  *_explore_binaries(root, standins),
                                  "--cores", "1")
    if code != 0:
        raise AssertionError(f"push exited {code}: {(out + err)[:400]}")
    return document, prepared, standins


BENCH_MAPPED_ETHANE_354 = (
    "[H:2][C:1]([H:3])([H:4])[H:5].[H:7][C:6]([H:8])([H:9])[H:10]>>"
    "[H:4][C:1]([H:3])([H:5])[C:6]([H:8])([H:9])[H:10].[H:2][H:7]")


def _given_reaction_route(root, propose):
    """A mapped reaction or a given product, screened, with a three-pose xtb
    pool and a `plan.json` written by `--plan`."""
    import json

    failed = partner_drafts(root, [("A", "C"), ("B", "C")])
    if failed:
        raise AssertionError(failed)
    code, out, err = propose(root)
    if code != 0:
        raise AssertionError(f"propose exited {code}: {(out + err)[:400]}")
    document = json.loads((root / "candidates.json").read_text())
    screen = screen_standin(root, {
        "C|0|0": {"energy": -10.0},
        "[H]C([H])([H])C([H])([H])[H]|0|0": {"energy": -19.5},
        "[H][H]|0|0": {"energy": -1.0}})
    with screen_env(root):
        code, out, err = explore_route(root, root, "--screen", "--solvent", "none",
                                  "--xtb", str(screen), "--cores", "1")
    if code != 0:
        raise AssertionError(f"screen exited {code}: {(out + err)[:400]}")
    document = json.loads((root / "candidates.json").read_text())
    partners = sum(partner["energy_kj"] for partner in document["partners"])
    (root / "reference.json").write_text(json.dumps({
        "schema": 1, "energy_eh": partners / 2625.4996, "partners": []}))
    xtb_dock_job(root / "dock", 1,
                  [(-75.0 + 0.001 * number, bench_pair_at(2.0 + 0.01 * number))
                   for number in (1, 2, 3)])
    standins = bench_arm_standins(root)
    xtb = route_xtb(root)
    prepared = root / "prepared"
    prepared.mkdir(exist_ok=True)
    with _route_env(root, root, prepared):
        code, out, err = explore_route(root, root, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
    if code != 0:
        raise AssertionError(f"plan exited {code}: {(out + err)[:500]}")
    return document, standins, xtb


def _reacted_pool_folder(root):
    """A Reaction folder whose Start pool holds a reacted pose matching
    Candidate 1's product, two poses of one other reaction, and one unreacted
    pose. Candidate 2's product is above the ceiling."""

    def moved(atoms, index, where=(8.0, 8.0, 8.0)):
        atoms = list(atoms)
        atoms[index] = (atoms[index][0], *where)
        return atoms

    first = bench_pair_atoms(1.40)
    other_one = moved(first, 1)
    other_two = moved(bench_pair_atoms(1.50), 1)
    # Energies descend, so the pose numbers are the list's order: 1 is the
    # reacted target, 4 the unreacted pose.
    poses = [(_explore_target(True), -75.004),
             (other_one, -75.003),
             (other_two, -75.002),
             (bench_pair_at(2.0), -75.001)]
    entries = [
        {"rank": 1, "entry": _explore_entry(True, "S2"),
         "product": {"smiles": "CC", "charge": 0, "unpaired": 0},
         "second": True},
        {"rank": 2, "entry": _explore_entry(False, "S3"),
         "product": {"smiles": "CCO", "charge": 0, "unpaired": 0},
         "second": False},
    ]
    folder, written = _explore_folder(root, entries, None)
    prepared = _explore_prepare(root, [1], written, starts={1: [4]}, poses=poses)
    standins = bench_arm_standins(root)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -10.0}, "CC|0|0": {"energy": -30.0},
        "CCO|0|0": {"energy": -30.0 + 300 / 2625.4996}})
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                  "none", "--xtb", str(screen), "--cores", "1")
    if code != 0:
        raise AssertionError(f"the reacted fixture's --screen exited {code}: "
                             f"{(out + err)[:400]}")
    with _explore_chain_env(root, folder, prepared):
        code, out, err = explore_route(root, folder, "--push", "--ceiling", "250",
                                  *_explore_binaries(root, standins),
                                  "--cores", "1")
    if code != 0:
        raise AssertionError(f"the reacted fixture's --push exited {code}: "
                             f"{(out + err)[:400]}")
    return folder, prepared, standins


def _kj_above(partners_eh, value_kj):
    """A product's energy that many kJ/mol above the partners, in Hartree."""
    return partners_eh + value_kj / 2625.4996


def _explore_ts_outputs(prepared, rank, second=True, ts_energy=-74.99,
                        imaginary=-150.0, barriered=True, product=None,
                        ec="ec-1", rc=None):
    """The stand-in outputs of one Candidate's TS tier: the NEB-TS, its IRC,
    and the two endpoints, as `bench_arm_prepare` writes them. `product`
    gives the PC's geometry and `rc` the RC's when the set needs its own."""
    from pathlib import Path

    base = Path(prepared) / f"c{rank}" / ec
    atoms = bench_pair_atoms(1.52)
    modes = (tuple(imaginary) if isinstance(imaginary, (tuple, list))
             else (imaginary,))
    amplitudes = {index: BENCH_TS_MODE[6]
                  for index in range(6, 6 + len(modes))}
    bench_ts(prepared, f"c{rank}/{ec}/ts",
              atoms, imaginary=modes, amplitudes=amplitudes,
              energy=ts_energy)
    # A real NEB-TS's path peaks near its TS and ends far below it, so a reading
    # that takes a job's last row is wrong here too (#344).
    bench_neb_below_its_ts(prepared, f"c{rank}/{ec}/ts",
                            (ts_energy - 0.03, ts_energy, ts_energy - 0.05))
    (base / "ts" / "job.hess").write_text(
        "$hessian\n  3\n  0.1 0.0 0.0\n  0.0 0.1 0.0\n  0.0 0.0 0.1\n$end\n")
    bench_irc10(prepared, f"c{rank}/{ec}/ts/irc",
                 (2.10, 2.00, 1.90, 1.80, 1.60, 1.40, 1.20, 1.00), pair=(0, 5))
    bench_opt(prepared, f"c{rank}/{ec}/ts/RC",
               rc or bench_pair_atoms(2.10))
    pc = list(product or bench_pair_atoms(1.52))
    if second and product is None:
        pc[1], pc[2] = ("H", 0.0, 0.45, 0.0), ("H", 0.0, -0.45, 0.0)
    bench_opt(prepared, f"c{rank}/{ec}/ts/PC", pc)


def _explore_ts_folder(root, items, source=None):
    """A Reaction folder ready for `--ts`: the screen run, the push run, and
    each item's TS outputs. `items` carries `second`, `broken`, `target`,
    `push`, and optional `ts` (ts_energy, imaginary) per Candidate."""
    entries = []
    for item in items:
        entry = _explore_entry(item.get("second", True), f"c{item['rank']}")
        if item.get("broken"):
            entry["bonds"].append({"atoms": [1, 3], "state": "broken"})
        entries.append({**item, "entry": entry})
    folder, prepared_entries = _explore_folder(root, entries, None, source=source)
    prepared = root / "prepared"
    _explore_docker(prepared / "dock", bench_pair_atoms(2.00))
    for item in prepared_entries:
        base = f"c{item['rank']}/ec-1"
        atoms = bench_pair_atoms(2.00)
        bench_opt(prepared, f"{base}/opt", atoms)
        for step in range(1, 6):
            bench_opt(prepared, f"{base}/align/s{step}", atoms)
        bench_opt(prepared, f"{base}/aligned-constrained", atoms)
        bench_opt(prepared, f"{base}/aligned", atoms,
                   energy=item.get("aligned_energy", -75.0))
        for step in range(1, 7):
            bench_opt(prepared, f"{base}/push/s{step}", atoms,
                       energy=-75.0 + item["push"][step - 1])
        bench_opt(prepared, f"{base}/target", item["target"])
    standins = bench_arm_standins(root)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -15.0}, "CC|0|0": {"energy": -30.0},
        "CCO|0|0": {"energy": -29.84}})
    with screen_env(root):
        explore_route(root, folder, "--screen", "--solvent", "none",
                 "--xtb", str(screen), "--cores", "1")
    with _explore_chain_env(root, folder, prepared):
        explore_route(root, folder, "--push", *_explore_binaries(root, standins),
                 "--cores", "1")
    for item in prepared_entries:
        if item.get("ts"):
            _explore_ts_outputs(prepared, item["rank"],
                                item.get("second", True), **item["ts"])
            modes = item["ts"].get("imaginary", -150.0)
            first = modes[0] if isinstance(modes, (tuple, list)) else modes
            if float(first) < 0:
                # A NEB-TS that fails the gate is followed by the push
                # fallback. Without this output the stand-in would exit with
                # no output, and the chain would name the fallback crashed
                # (#321) rather than failing its gate.
                bench_ts(prepared, f"c{item['rank']}/ec-1/push/ts",
                          bench_pair_atoms(1.52), imaginary=(-20.0,))
    return folder, prepared, standins


def _explore_ts_folder_with_opt(root, items, opt_atoms):
    """`_explore_ts_folder`, with each rank's EC optimisation at
    `opt_atoms[rank]` when given, so a Candidate can already hold its
    product before the set is resolved."""
    entries = []
    for item in items:
        entry = _explore_entry(item.get("second", True), f"c{item['rank']}")
        entries.append({**item, "entry": entry})
    folder, prepared_entries = _explore_folder(root, entries, None)
    prepared = root / "prepared"
    _explore_docker(prepared / "dock", bench_pair_atoms(2.00))
    for item in prepared_entries:
        base = f"c{item['rank']}/ec-1"
        atoms = bench_pair_atoms(2.00)
        bench_opt(prepared, f"{base}/opt", opt_atoms.get(item["rank"], atoms))
        for step in range(1, 6):
            bench_opt(prepared, f"{base}/align/s{step}", atoms)
        bench_opt(prepared, f"{base}/aligned-constrained", atoms)
        bench_opt(prepared, f"{base}/aligned", atoms)
        for step in range(1, 7):
            bench_opt(prepared, f"{base}/push/s{step}", atoms,
                       energy=-75.0 + item["push"][step - 1])
        bench_opt(prepared, f"{base}/target", item["target"])
    standins = bench_arm_standins(root)
    screen = screen_standin(root, {
        "C|0|0": {"energy": -15.0}, "CC|0|0": {"energy": -30.0}})
    with screen_env(root):
        explore_route(root, folder, "--screen", "--solvent", "none",
                 "--xtb", str(screen), "--cores", "1")
    with _explore_chain_env(root, folder, prepared):
        explore_route(root, folder, "--push", *_explore_binaries(root, standins),
                 "--cores", "1")
    for item in prepared_entries:
        if item.get("ts"):
            _explore_ts_outputs(prepared, item["rank"],
                                item.get("second", True), **item["ts"])
    return folder, prepared, standins


def _explore_three_ec_folder(root, numbers=(1, 2, 3), peaks=None):
    """A Reaction folder whose Candidate has three encounter complexes: a
    methane host and a flexible S8 guest (whose reactions are not the point),
    their finished push chains written directly, and the NEB-TS and fallback
    outputs the stand-in ORCA copies. Returns (folder, prepared, entry).
    `numbers` narrows the ECs and the docking's guests, so a test can play a
    Candidate with fewer."""
    import json
    from orcamon.core import chain
    from orcamon.core.geometry import read_xyz

    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True, exist_ok=True)
    for name, smiles in (("A", "C"), ("B", "S1SSSSSSS1")):
        code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", "--smiles", smiles,
                                   "--no-focus", "--draft",
                                   str(folder / "partners" / name)])
        if code != 0:
            raise AssertionError(f"new {name}: exit {code} {(out + err)[:300]}")
    atoms_a = read_xyz(folder / "partners" / "A" / "job.xyz")
    atoms_b = read_xyz(folder / "partners" / "B" / "job.xyz")
    offset = len(atoms_a)
    entry_atoms = [(number + 1, element, 0)
                   for number, (element, *_rest) in enumerate(atoms_a)]
    entry_atoms += [(offset + number + 1, element, 1)
                    for number, (element, *_rest) in enumerate(atoms_b)]
    entry_bonds = [(one + 1, other + 1, "kept")
                   for one, other in chain.bond_pairs(atoms_a)]
    entry_bonds += [(offset + one + 1, offset + other + 1, "kept")
                    for one, other in chain.bond_pairs(atoms_b)]
    host = next(number for number, atom in enumerate(atoms_a)
                if atom[0] == "C")
    guest = next(number for number, atom in enumerate(atoms_b)
                 if atom[0] == "S")
    entry_bonds.append((host + 1, offset + guest + 1, "formed"))
    entry = bench_entry("S", entry_atoms, entry_bonds,
                         smiles=("C", "S1SSSSSSS1"),
                         forming=[[host + 1, offset + guest + 1]])
    bench_write_set(folder, "c1", entry, resolved=False)
    first = json.loads((folder / "c1" / "set.json").read_text())
    document = {
        "schema": 2, "partners": first["partners"],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 5},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": None, "open_shell": False, "ceiling": 60,
        "starts": max(1, len(numbers)),
        "candidates": [{
            "rank": 1, "changes": first["changes"],
            "products": [{"smiles": "S1SSSSSSS1", "charge": 0, "unpaired": 0}],
            "screen": {"stable": True, "product_energy_kj": -10.0,
                       "above_ceiling": False, "open_shell": False}}],
    }
    for partner in document["partners"]:
        partner["energy_kj"] = 0.0
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))

    def ec_atoms(distance):
        """The pair's atoms with the guest's forming S at `distance` from the
        host's C, the rest of the ring pointing away from the host so the
        geometry holds only the planned C-S bond."""
        import math

        def dot(one, other):
            return sum(a * b for a, b in zip(one, other))

        def cross(one, other):
            return (one[1] * other[2] - one[2] * other[1],
                    one[2] * other[0] - one[0] * other[2],
                    one[0] * other[1] - one[1] * other[0])

        centre = tuple(atoms_a[host][index + 1] for index in range(3))
        pivot = tuple(atoms_b[guest][index + 1] for index in range(3))
        # Away from the host's +x hydrogen: at the C-S bond's length every
        # host H is then more than a bond away from the forming sulfur.
        hydrogen = max((atom for atom in atoms_a if atom[0] == "H"),
                       key=lambda atom: atom[1])
        away = tuple(-(hydrogen[index + 1] - centre[index])
                     for index in range(3))
        length = math.sqrt(dot(away, away))
        away = tuple(value / length for value in away)
        centroid = tuple(sum(atom[index + 1] for atom in atoms_b) / len(atoms_b)
                         - pivot[index] for index in range(3))
        axis = cross(centroid, away)
        length = math.sqrt(dot(centroid, centroid))
        sine = math.sqrt(dot(axis, axis)) / length
        cosine = dot(centroid, away) / length
        if sine < 1e-9:
            def rotate(vector):
                return vector if cosine > 0 else tuple(-value for value in vector)
        else:
            unit_axis = tuple(value / math.sqrt(dot(axis, axis))
                              for value in axis)

            def rotate(vector):
                turned = cross(unit_axis, vector)
                along = dot(unit_axis, vector)
                return tuple(cosine * vector[index] + sine * turned[index]
                             + (1 - cosine) * along * unit_axis[index]
                             for index in range(3))

        relative = [rotate(tuple(atom[index + 1] - pivot[index]
                                 for index in range(3)))
                    for atom in atoms_b]
        start = tuple(centre[index] + distance * away[index] for index in range(3))
        return list(atoms_a) + [
            (atom[0], *(start[index] + relative[number][index] for index in range(3)))
            for number, atom in enumerate(atoms_b)]

    # A finished Start pool: one pose per EC the test plays, all of the
    # Candidate's own complex, closest and lowest first, so the shortlist is
    # exactly the ECs it names (#350).
    poses = [(ec_atoms(2.6 + 0.05 * number), -75.0 + 0.001 * number)
             for number in numbers]
    pool_docker_job(folder / "dock", poses)
    prepared = root / "prepared"
    for number in numbers:
        bench_write_set(folder, f"c1/ec-{number}", entry)
        # Different Aligned ECs, so the starts are not one minimum: the
        # duplicate rule compares their contacts (#351).
        near, far = ec_atoms(2.6 + 0.3 * (number - 1)), ec_atoms(1.8)
        bench_opt(folder, f"c1/ec-{number}/opt", near)
        for step in range(1, 6):
            bench_opt(folder, f"c1/ec-{number}/align/s{step}", near)
        bench_opt(folder, f"c1/ec-{number}/aligned-constrained", near)
        bench_opt(folder, f"c1/ec-{number}/aligned", near)
        peak = (peaks[number - 1] / 627.509 if peaks is not None
                else 0.012 - 0.002 * number)
        for step, energy in enumerate((0.0, peak, peak * 0.8, peak * 0.6,
                                       peak * 0.4, peak * 0.2), 1):
            bench_opt(folder, f"c1/ec-{number}/push/s{step}", near,
                       energy=-75.0 + energy)
        bench_opt(folder, f"c1/ec-{number}/target", far)
        # A TS that failed the gate, so the chain goes to the fallback; the
        # fallback fails it too, and the EC ends there.
        bench_ts(prepared, f"c1/ec-{number}/ts", ec_atoms(1.9),
                  imaginary=(-20.0,))
        bench_ts(prepared, f"c1/ec-{number}/push/ts", ec_atoms(1.9),
                  imaginary=(-20.0,))
    return folder, prepared, entry


@contextlib.contextmanager
def _explore_failure_env(fail=None, fail_if=None, kind="maxiter"):
    """The stand-in ORCA's failure switches, for one command; every variable
    touched is restored."""
    import os

    keys = ("ORCAMON_TEST_FAIL", "ORCAMON_TEST_FAIL_IF",
            "ORCAMON_TEST_FAIL_KIND")
    saved = {key: os.environ.get(key) for key in keys}
    for key, value in (("ORCAMON_TEST_FAIL", fail),
                       ("ORCAMON_TEST_FAIL_IF", fail_if),
                       ("ORCAMON_TEST_FAIL_KIND", kind)):
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _crest_toml(name, charge=0, mult=1, solvent=None, quick=True):
    """The `job.toml` `chain.crest_line` derives for partner `name`: both
    levels, the dynamics level marked active, and the quick-mode flag."""
    lines = [
        f"# orcamon crest job: partners/{name} · input geometry, job.xyz",
    ]
    if quick:
        lines.append("# orcamon crest flags: --quick")
    lines += [
        'input = "job.xyz"',
        'runtype = "imtd-gc"',
        "threads = 1",
        "",
        "[calculation]",
        "",
        "[[calculation.level]]",
        'method = "gfn2"',
        f"chrg = {charge}",
        f"uhf = {mult - 1}",
    ]
    if solvent:
        lines.append(f'alpb = "{solvent}"')
    lines += [
        "",
        "[[calculation.level]]",
        'method = "gfnff"',
        f"chrg = {charge}",
        f"uhf = {mult - 1}",
    ]
    if solvent:
        lines.append(f'alpb = "{solvent}"')
    lines += ["", "[dynamics]", "active = [2]"]
    return "\n".join(lines) + "\n"


def _crest_job(folder, name="crest/B", lowest=-12.51, finished=True,
               charge=0, mult=1, conformers=7):
    """A stand-in CREST job whose own inputs are what `chain.crest_line`
    derives for `name`: its partner's geometry, both levels, the quick flag,
    and a log whose last `E lowest` is `lowest` and whose conformer count is
    `conformers`. An unfinished one lacks the termination line, as a run
    still sampling does."""
    from pathlib import Path

    job = Path(folder) / name
    job.mkdir(parents=True, exist_ok=True)
    partner = name.rsplit("/", 1)[-1]
    (job / "job.toml").write_text(_crest_toml(partner, charge=charge, mult=mult))
    geometry = (Path(folder) / "partners" / partner / "job.xyz").read_text()
    (job / "job.xyz").write_text(geometry)
    text = BENCH_CREST_LOG.replace("-12.51000", f"{lowest:.5f}")
    text = text.replace("COUNT", str(conformers))
    if not finished:
        text = text.replace("CREST terminated normally.", "")
    (job / "job.out").write_text(text)
    return job


def _one_ts_row(folder, job="c1/ec-1/ts"):
    text = (folder / "explore.md").read_text() if (folder / "explore.md").is_file() else ""
    for line in text.splitlines():
        if line.startswith(f"| {job} "):
            return line
    return ""


def _graph_pair(distance, moves=None):
    atoms = list(bench_pair_atoms(distance))
    for index, position in (moves or {}).items():
        atoms[index] = (atoms[index][0], *position)
    return atoms


def _graph_geometries():
    return {
        "r": bench_pair_atoms(2.10),
        "p1": _graph_pair(1.52, {1: (0.0, 0.45, 0.0), 2: (0.0, -0.45, 0.0)}),
        "p2": _graph_pair(1.52),
        "p3": _graph_pair(1.52, {6: (1.52, 0.0, 4.0)}),
        "x": _graph_pair(2.60, {1: (0.0, 0.0, 4.0)}),
        "y": _graph_pair(1.52, {1: (0.0, 0.0, 4.0), 2: (0.0, 0.0, -4.0)}),
        # Ethane and H2: a species whose molecules RDKit can assign.
        "p4": [("C", 0.0, 0.0, 0.0), ("H", 0.0, 1.09, 0.0),
               ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09),
               ("H", 0.0, 0.0, 3.0), ("C", 1.52, 0.0, 0.0),
               ("H", 1.52, 1.09, 0.0), ("H", 1.52, -1.09, 0.0),
               ("H", 1.52, 0.0, 1.09), ("H", 0.0, 0.0, 3.74)],
    }


def _graph_item(rank, ts_energy, product=None, rc=None):
    return {"rank": rank, "target": _explore_target(True),
            "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005],
            "ts": {"ts_energy": ts_energy, "product": product, "rc": rc}}


def _connect_items(geometries):
    """One first step, a later one, a later step of that later one, a step
    between two unrelated species, and a TS whose two ends are one species."""
    return [
        _graph_item(1, -75.00, product=geometries["p1"]),
        _graph_item(2, -74.50, product=geometries["p2"], rc=geometries["p1"]),
        _graph_item(3, -74.98, product=geometries["p3"], rc=geometries["p2"]),
        _graph_item(4, -74.90, product=geometries["y"], rc=geometries["x"]),
        _graph_item(5, -74.97, product=geometries["p1"], rc=geometries["p1"]),
    ]


def _routes_items(geometries):
    """A product reached through P4 and directly: the lower maximum wins."""
    return [
        _graph_item(1, -75.00, product=geometries["p4"]),
        _graph_item(2, -74.50, product=geometries["p2"], rc=geometries["p4"]),
        _graph_item(3, -74.10, product=geometries["p2"]),
    ]


def _reverse_items(geometries):
    """One step found in both directions."""
    return [
        _graph_item(1, -75.00, product=geometries["p1"]),
        _graph_item(2, -74.40, product=geometries["r"], rc=geometries["p1"]),
    ]


def _fixture_graph(root, name, items, partner=-50.0):
    """A shared tree whose real `--ts` ran with a reference the test's xtb
    stand-in made: two partners at `partner` Eh each."""
    def build(where):
        folder, prepared, standins = _explore_ts_folder(where, items)
        xtb = screen_standin(where, {"C|0|0": {"energy": partner}})
        with screen_env(where):
            with _explore_chain_env(where, folder, prepared):
                code, out, err = explore_route(
                    where, folder, "--ts",
                    "--orca", str(standins["orca"]), "--xtb", str(xtb),
                    "--crest", str(standins["crest"]), "--cores", "1")
        if code != 0:
            raise AssertionError(f"fixture {name}: --ts exited {code}: "
                                 f"{(out + err)[:400]}")

    return _built_once(name, build, root)


def _graph_height(ts_energy, partner=-50.0):
    """The test's own formula: E(TS) - the two partners, in kJ/mol. The
    stand-in prints its last single point 0.002 Eh below the energy given."""
    return (ts_energy + 0.002 - 2 * partner) * 2625.4996394799


def _graph_complex(energy=-75.0, partner=-50.0):
    return (energy + 0.002 - 2 * partner) * 2625.4996394799


def _graph_headings(folder):
    text = (folder / "explore.md").read_text() if (folder / "explore.md").is_file() else ""
    return [line for line in text.splitlines() if line.startswith("### ")]


def _graph_steps(folder):
    text = (folder / "explore.md").read_text() if (folder / "explore.md").is_file() else ""
    return [line for line in text.splitlines() if line.startswith("**Step ")]


def _graph_summary(root, items, partner=-50.0, adjust=None):
    """A real `--ts` run on a graph tree, with the test's two xtb partners at
    `partner` Eh each. `adjust(folder, prepared)` edits the tree before the
    run. Returns (folder, prepared, standins, xtb)."""
    from pathlib import Path

    folder, prepared, standins = _explore_ts_folder(Path(root), items)
    if adjust is not None:
        adjust(folder, prepared)
    xtb = screen_standin(Path(root), {"C|0|0": {"energy": partner}})
    with screen_env(Path(root)):
        with _explore_chain_env(Path(root), folder, prepared):
            code, out, err = explore_route(
                Path(root), folder, "--ts",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
    if code != 0:
        raise AssertionError(f"graph fixture: --ts exited {code}: "
                             f"{(out + err)[:500]}")
    return folder, prepared, standins, xtb


def _graph_fixture(root, name, items, partner=-50.0, adjust=None):
    """`_graph_summary`'s tree, built once per suite and copied thereafter:
    the tree the read-only render tests share."""
    def build(where):
        _graph_summary(where, items, partner=partner, adjust=adjust)

    return _built_once(name, build, root)


def bench_neb_below_its_ts(prepared, job, images):
    """Give a prepared TS job an NEB-TS output whose MEP trajectory's last
    image has `images[-1]` Eh, as a real NEB-TS prints before the TS
    optimisation that follows it (#342). The job's final single point stays
    the TS's."""
    from pathlib import Path

    job = Path(prepared) / job
    atoms = bench_pair_atoms(2.10)
    body = "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                   for element, x, y, z in atoms)
    (job / "job_MEP_trj.xyz").write_text("".join(
        f"{len(atoms)}\nE {energy:.6f} image {index}\n{body}"
        for index, energy in enumerate(images)))
    output = (job / "job.out").read_text()
    if "job_MEP_trj.xyz" in output:
        return
    (job / "job.out").write_text(
        "Optim.  Iteration  CI   E(CI)-E(0)   max(|Fp|)   RMS(Fp)    dS"
        "     max(|FCI|)   RMS(FCI)\n"
        "  LBFGS    14      4    0.064973    0.020692   0.001725  24.0491"
        "    0.017823    0.002398\n"
        "Current trajectory will be written to      .... job_MEP_trj.xyz\n"
        + output)


def _step_numbers(line):
    """A step line's height and IRC-local, in kJ/mol, as it prints them."""
    import re

    found = re.search(r"height ([+-]?[\d.]+) kJ/mol . IRC-local ([+-]?[\d.]+)",
                      line)
    return (float(found.group(1)), float(found.group(2))) if found else (None, None)


def _hyd_bonds(bonds, count):
    degree = [0] * count
    for one, other in bonds:
        degree[one] += 1
        degree[other] += 1
    labels = ["C"] * count
    every = list(bonds)
    for carbon in range(count):
        for _ in range(4 - degree[carbon]):
            labels.append("H")
            every.append((carbon, len(labels) - 1))
    return labels, every


def _review_hanging_standin(standins, job):
    """Make the stand-in ORCA hang in `job`: it writes `running` to the
    output, records its pid, and sleeps until the test kills it."""
    text = standins["orca"].read_text()
    marker = 'tree = os.environ.get("ORCAMON_TEST_TREE")\n'
    text = text.replace(marker, marker + (
        f'if os.path.relpath(os.getcwd(), tree) == "{job}":\n'
        '    open("job.out", "a").write("running\\n")\n'
        '    with open(os.environ["REVIEW_PIDS"], "a") as handle:\n'
        '        handle.write(str(os.getpid()) + "\\n")\n'
        '    time.sleep(int(os.environ.get("REVIEW_HANG", "90")))\n'
        '    sys.exit(0)\n'), 1)
    standins["orca"].write_text(text)


def _kill_standin_pids(path):
    """Kill every stand-in ORCA the hanging test recorded, so none outlives
    the test that started it."""
    import signal
    from pathlib import Path

    if not Path(path).is_file():
        return
    for pid in Path(path).read_text().split():
        try:
            os.kill(int(pid), signal.SIGKILL)
        except OSError:
            pass


def _review_push_folder(root, ranks=(1,)):
    """A Reaction folder the push-failure tests play: one screened Candidate
    per rank, with the stand-in's push outputs prepared. Returns (folder,
    prepared, standins)."""
    entries = [{"rank": rank, "entry": _explore_entry(True, "S2"),
                "product": {"smiles": "C" * (rank + 1), "charge": 0,
                            "unpaired": 0},
                "second": True} for rank in ranks]
    folder, prepared_entries = _explore_folder(root, entries, None)
    prepared = _explore_prepare(root, list(ranks), prepared_entries)
    standins = bench_arm_standins(root)
    energies = {"C|0|0": {"energy": -10.0}}
    for rank in ranks:
        energies["C" * (rank + 1) + "|0|0"] = {"energy": -29.0 - rank}
    screen = screen_standin(root, energies)
    with screen_env(root):
        explore_route(root, folder, "--screen", "--solvent", "none",
                 "--xtb", str(screen), "--cores", "1")
    return folder, prepared, standins


def _explore_table_rows(folder, rank="c1"):
    """The table's lines that name one Candidate."""
    text = (folder / "explore.md").read_text() if (folder / "explore.md").is_file() else ""
    return [line for line in text.splitlines()
            if f"{rank} " in line or f"| {rank}" in line]


_CRASHED_NEB_ROW = ("- c1 ended without a TS: job failed: c1/ec-1/ts "
                    "(NEB image 4: Self consistent charge iterator did not converge)")


def _died_without_a_flag_standin(standins):
    """The stand-in ORCA, with the NEB-TS dying after a pause with partial
    output and no termination line: its status is stopped."""
    text = standins["orca"].read_text().replace(
        'tree = os.environ.get("ORCAMON_TEST_TREE")\n',
        'tree = os.environ.get("ORCAMON_TEST_TREE")\n'
        'if os.path.relpath(os.getcwd(), tree) == "c1/ec-1/ts":\n'
        '    time.sleep(5)\n'
        '    open("job.out", "w").write("partial output\\n")\n'
        '    sys.exit(0)\n', 1)
    standins["orca"].write_text(text)


def _two_candidate_items():
    return [
        {"rank": 1, "second": True, "target": _explore_target(True),
         "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.99}},
        {"rank": 2, "second": True, "target": _explore_target(True),
         "push": [0.0, 0.007, 0.004, 0.002, 0.001, 0.0005],
         "ts": {"ts_energy": -74.98}},
    ]


def _age_job(job):
    """Make every file of a job a day old, so its output reads as left behind."""
    import os
    import time

    old = time.time() - 86400
    for path in job.iterdir():
        os.utime(path, (old, old))


def _status_row_default_liveness(root, folder, rank="c1"):
    """`--status`'s line for one Candidate, with the nested orcamon's own
    liveness: an aged output with no process behind it reads stopped."""
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-c", "import sys; from orcamon.cli import main; "
         "sys.exit(main(sys.argv[1:]))", "--root", str(root), "--no-cache",
         "explore", str(folder), "--status"],
        capture_output=True, text=True, env=child_environment())
    return next((line for line in done.stdout.splitlines()
                 if line.startswith(rank + " ")), done.stdout[-200:])


@contextlib.contextmanager
def _standin_running_in(standins, job):
    """A stand-in ORCA really running in `job`, for as long as the block lasts.
    A fresh output alone reads running only where a scheduler's probe cannot
    tell; the process table says stopped."""
    import subprocess
    import time

    pidfile = standins["orca"].parent / "running.pid"
    process = subprocess.Popen(
        [str(standins["orca"]), "job.inp"], cwd=job,
        env={**os.environ, "ORCAMON_TEST_SLEEP": "1",
             "ORCAMON_TEST_PIDFILE": str(pidfile)})
    try:
        # It writes the file after it has renamed itself.
        deadline = time.monotonic() + 30
        while not (pidfile.is_file() and pidfile.read_text().strip()):
            if time.monotonic() > deadline:
                raise TimeoutError("the stand-in ORCA did not start")
            time.sleep(0.01)
        yield
    finally:
        process.kill()
        process.wait()
        pidfile.unlink(missing_ok=True)


def _pool_document():
    return {"schema": 2,
            "partners": [
                {"label": "A", "job": "A", "smiles": "",
                 "elements": ["C", "C"], "bonds": [[0, 1]]},
                {"label": "B", "job": "B", "smiles": "",
                 "elements": ["O", "H"], "bonds": []}],
            "changes": [
                {"atoms": [["A", 0], ["B", 0]], "classes": [0, 0],
                 "kind": "formed"},
                {"atoms": [["B", 0], ["B", 1]], "classes": [0, 0],
                 "kind": "formed"}],
            "source": {"kind": "given"}, "resolved": None}


def _pool_atoms(cross, inside):
    """Partner A's two carbons at x = 0 and -1.54, partner B's O at (cross, 0,
    0) and H at (cross, 0, inside): A0 is the nearer carbon, so the mapping
    keeps it, and both formed distances are the test's own values."""
    return [("C", 0.0, 0.0, 0.0), ("C", -1.54, 0.0, 0.0),
            ("O", cross, 0.0, 0.0), ("H", cross, 0.0, inside)]


def _molecule_pool_document(change):
    """One molecule's set on a three-carbon chain: C0-C1-C2."""
    return {"schema": 2,
            "partners": [{"label": "A", "job": "A", "smiles": "",
                          "elements": ["C", "C", "C"],
                          "bonds": [[0, 1], [1, 2]]}],
            "changes": [{"atoms": [["A", change[0]], ["A", change[1]]],
                         "classes": [0, 0], "kind": change[2]}],
            "source": {"kind": "given"}, "resolved": None}


def _molecule_pool_atoms(angle_degrees):
    """The chain C0-C1-C2 with both bonds 1.54 A and the bend the test names."""
    import math

    radians = math.radians(angle_degrees)
    return [("C", 0.0, 0.0, 0.0), ("C", 1.54, 0.0, 0.0),
            ("C", 1.54 + 1.54 * math.cos(radians),
             1.54 * math.sin(radians), 0.0)]


_DERIVE_XYZ = ("3\n\n"
               "O 0.000000 0.000000 0.000000\n"
               "H 0.960000 0.000000 0.000000\n"
               "H -0.240000 0.930000 0.000000\n")


_DERIVE_INPUT = ("# orcamon new: smiles O\n"
                 "%geom\n  MaxIter 400\nend\n"
                 "! XTB Opt\n"
                 "* xyzfile 0 1 job.xyz\n")


_HYDRIDE_EC = [("H", -1.09, 0.0, 0.0), ("C", 0.0, 0.0, 0.0), ("H", 0.0, 1.09, 0.0),
               ("H", 0.0, -1.09, 0.0), ("O", 1.43, 0.0, 0.0),
               ("H", 3.5, 1.1, 0.0), ("C", 3.5, 0.0, 0.0), ("O", 4.7, 0.0, 0.0),
               ("H", 3.5, -1.1, 0.0)]


_HYDRIDE_REACTION = ("[H:1][C:2]([H:6])([H:7])[O-:3].[H:8][C:4]([H:9])=[O:5]"
                     ">>[H:6][C:2]([H:7])=[O:3].[H:1][C:4]([H:8])([H:9])[O-:5]")


_RADIUS_H, _RADIUS_C = 0.31, 0.76


_RADIUS_H, _RADIUS_C = 0.31, 0.76


def _derive_job(root, name, inp=_DERIVE_INPUT, xyz=_DERIVE_XYZ):
    """A draft `new` could have written: its input and its `job.xyz`."""
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "job.inp").write_text(inp)
    (directory / "job.xyz").write_text(xyz)
    return directory


def _derive(root, *argv):
    return run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "derive", *argv])


def _geom_lines(path):
    """A draft's `%geom` block, stripped: its `%geom` line through its own
    `end`, so a `!` or `*` line after the block is not part of it."""
    lines = path.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith("%geom"))
    stop = next(i for i in range(start + 1, len(lines))
                if lines[i].lstrip().startswith(("!", "*")))
    return [line.strip() for line in lines[start:stop] if line.strip()]


def _hydride_set(root):
    """The hydride transfer's set and its copy on an encounter complex.
    Returns None or the first failure."""
    (root / "partners").mkdir(parents=True, exist_ok=True)
    (root / "shapes").mkdir(parents=True, exist_ok=True)
    for label, smiles in (("A", "[H][C]([H])([H])[O-]"), ("B", "[H][CH]=O")):
        code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", "--smiles", smiles, "--draft",
                                   str(root / "partners" / label), "--no-focus"])
        if code != 0:
            return f"partner {label}: exit {code} {(out + err).strip()}"
    code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                               "propose", "partners/A", "partners/B", "--mapped",
                               _HYDRIDE_REACTION, "--out", str(root / "set.json")])
    if code != 0:
        return f"propose: exit {code} {(out + err).strip()}"
    atoms = "".join(f"{element} {x:.6f} {y:.6f} {z:.6f}\n"
                    for element, x, y, z in _HYDRIDE_EC)
    (root / "shapes" / "ec.xyz").write_text(f"{len(_HYDRIDE_EC)}\n\n{atoms}")
    code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                               "new", str(root / "shapes" / "ec.xyz"), "--charge", "-1",
                               "--mult", "1", "--draft", str(root / "ec"), "--no-focus"])
    if code != 0:
        return f"ec: exit {code} {(out + err).strip()}"
    code, out, err = run_orcamon(["--root", str(root), "--liveness", "mtime", "--no-cache",
                               "propose", "--resolve", "ec", "--set", str(root / "set.json"),
                               "--out", str(root / "ec.json")])
    return None if code == 0 else f"resolve: exit {code} {(out + err).strip()}"


def _push_lengths(root):
    """The hydride EC's two set bonds: (formed pair, its length, broken pair,
    its length), all read from the EC's own geometry and the set's resolved
    numbering."""
    import math

    lines = (root / "ec" / "job.xyz").read_text().splitlines()
    count = int(lines[0])
    atoms = [(line.split()[0], *map(float, line.split()[1:4]))
             for line in lines[2:2 + count]]
    document = __import__("json").loads((root / "ec.json").read_text())
    formed, broken = document["resolved"]["changes"]
    return (formed, math.dist(atoms[formed[0]][1:], atoms[formed[1]][1:]),
            broken, math.dist(atoms[broken[0]][1:], atoms[broken[1]][1:]))


def _push_lines(formed, start, broken, target, step, count):
    """The `%geom` block a push step writes: each set bond at
    `start + (target - start) * step / count`, to 3 decimals."""
    formed_value = start[0] + (target[0] - start[0]) * step / count
    broken_value = start[1] + (target[1] - start[1]) * step / count
    return ["%geom", "Constraints",
            f"{{ B {formed[0]} {formed[1]} {formed_value:.3f} C }}",
            f"{{ B {broken[0]} {broken[1]} {broken_value:.3f} C }}",
            "end", "end"]


def _set_numbered_changes(document):
    """A set's changes as this test writes them: `(kind, ((label, atom), ...))`
    in the file's own order."""
    return [(change["kind"],
             tuple((atom[0], atom[1]) for atom in change["atoms"]))
            for change in document["changes"]]


async def _wait_for_jobs(app, pilot, seconds=8):
    """Let the first scan finish (only the opened Job may stay unparsed while
    its read is held)."""
    import time as _time
    deadline = _time.monotonic() + seconds
    while _time.monotonic() < deadline and not (
            app.jobs and all(job.parsed or job.status_known for job in app.jobs)):
        await pilot.pause(0.05)


async def _select(app, pilot, label, seconds=5):
    import time as _time
    app._select_label(label)
    deadline = _time.monotonic() + seconds
    while _time.monotonic() < deadline and (app.selected_job() is None
                                            or app.selected_job().label != label):
        await pilot.pause(0.05)


async def _wait_parsed(app, pilot, label, seconds=5):
    """Wait for the opened Job's full read, which is what its summary and
    geometry fill from (#204, #207)."""
    import time as _time
    deadline = _time.monotonic() + seconds
    while _time.monotonic() < deadline:
        job = next((one for one in app.jobs if one.label == label), None)
        if job is not None and job.parsed:
            return
        await pilot.pause(0.05)


async def _settle(app, pilot, seconds=10):
    """Wait for the first scan to give every Job a status and every row its
    fact. The worker sets the status; the fact lands later, when the main thread
    applies the batch, so a slow machine can read between the two."""
    import time as _time
    deadline = _time.monotonic() + seconds
    while _time.monotonic() < deadline and not (
            app.jobs and all(job.status_known
                             and app.jobs_list.status_fact(job.label) is not None
                             for job in app.jobs)):
        await pilot.pause(0.05)


async def _until(cond, seconds, pilot):
    import time as _time
    deadline = _time.monotonic() + seconds
    while not cond() and _time.monotonic() < deadline:
        await pilot.pause(0.05)
    return cond()


def _has_a_log(job) -> bool:
    path = job.out_path
    return path is not None and path.is_file()


def _summary_text(app):
    """The summary as the person reads it: render the Static's content."""
    import io
    from rich.console import Console

    buf = io.StringIO()
    Console(width=90, file=buf).print(app.query_one("#summary").content)
    return buf.getvalue()


def _age_tree(root, seconds_ago):
    """Set every file under `root` to `seconds_ago` seconds before now."""
    import time as _time
    from pathlib import Path

    stamp = _time.time() - seconds_ago
    for path in Path(root).rglob("*"):
        if path.is_file():
            os.utime(path, (stamp, stamp))


def _stamp(path, seconds_ago):
    """Set one file's modification time `seconds_ago` seconds before now."""
    import time as _time

    stamp = _time.time() - seconds_ago
    os.utime(path, (stamp, stamp))


@contextlib.contextmanager
def _held_first_pass():
    """Hold the first full pass open at its first read, so a test can inspect
    the opening the rows appeared with. Yields (reached, release): `reached`
    is set when the pass is held, and `release` lets it finish."""
    import threading

    from orcamon.tui import app as app_module

    reached = threading.Event()
    release = threading.Event()
    real = app_module.build_report

    def held(job):
        # Hold the scan worker at its first read; the panes also build a
        # report on the main thread, and that one must not block the UI.
        if (threading.current_thread() is not threading.main_thread()
                and not reached.is_set()):
            reached.set()
            release.wait(60)
        return real(job)

    app_module.build_report = held
    try:
        yield reached, release
    finally:
        release.set()
        app_module.build_report = real


def _open_folders(app) -> set:
    return set(app.jobs_list.open_folders)


def _cursor_row_key(app) -> str:
    from orcamon.tui.app import JobTree

    table = app.query_one("#job_table", JobTree)
    return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value


def _follows_pass_tree(t):
    """The follows-the-pass fixture (#217): scan_running live with the
    default start, every file an hour old and only ts/final's log 10 s old."""
    _AliveProbe.ALIVE = {t.dirs["scan_running"]}
    _AliveProbe.STARTS = {}
    _age_tree(t.root, 3600)
    _stamp(t.dirs["ts/final"] / "job.out", 10)


async def _first_pass_over(app, pilot, seconds=10):
    """Wait for the first full pass to give every Job a status."""
    return await _until(
        lambda: bool(app.jobs) and all(job.status_known for job in app.jobs),
        seconds, pilot)


def _count_passes(app):
    """A list that grows on each completed scan pass, so a test can wait for
    one tick without `wait_for_complete`, which raises when Textual cancels
    an exclusive worker a later tick superseded."""
    passes: list = []
    real_publish = app._publish_scan

    def publish(*args, **kwargs):
        result = real_publish(*args, **kwargs)
        passes.append((args, kwargs))
        return result

    app._publish_scan = publish
    return passes


@contextlib.contextmanager
def _fake_xtb_on_path(binary_dir, values=None, fail=False, hang=False):
    """The stand-in xtb first on PATH, with the Fukui values or failure the
    test sets. `values` is the atom-order `[f_plus, f_minus, f_zero]` list the
    stand-in prints; every environment variable touched is restored."""
    import json

    fake = _fake_program(binary_dir, "xtb")
    keys = ("PATH", "ORCAMON_XTB", "ORCAMON_FAKE_FUKUI",
            "ORCAMON_FAKE_XTB_FAIL", "ORCAMON_FAKE_XTB_HANG")
    saved = {key: os.environ.get(key) for key in keys}
    os.environ["PATH"] = os.pathsep.join([str(fake.parent), saved["PATH"] or ""])
    os.environ.pop("ORCAMON_XTB", None)
    if values is None:
        os.environ.pop("ORCAMON_FAKE_FUKUI", None)
    else:
        os.environ["ORCAMON_FAKE_FUKUI"] = json.dumps(values)
    if fail:
        os.environ["ORCAMON_FAKE_XTB_FAIL"] = "1"
    else:
        os.environ.pop("ORCAMON_FAKE_XTB_FAIL", None)
    if hang:
        os.environ["ORCAMON_FAKE_XTB_HANG"] = "1"
    else:
        os.environ.pop("ORCAMON_FAKE_XTB_HANG", None)
    try:
        yield fake
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


BENCH_HYDROGEN = (["H", "H"], [(0, 1)])


BENCH_BUTANE = (["C", "C", "C", "C"] + ["H"] * 10,
                 [(0, 1), (0, 4), (0, 5), (0, 6), (1, 2), (1, 7), (1, 8),
                  (2, 3), (2, 9), (2, 10), (3, 11), (3, 12), (3, 13)])


def bench_ec_job(tree, pair=(0, 5), distance=1.52):
    """The docking result: its input carries the EC atoms the plan reads, and
    its output makes the job finished."""

    atoms = bench_pair_atoms(distance)
    job = bench_job(tree, "ec", "! XTB", atoms)
    (job / "job.inp").write_text(f"# EC atoms: {pair[0]} {pair[1]}\n"
                                 + (job / "job.inp").read_text())
    (job / "job.out").write_text(bench_out(atoms))
    return job


def bench_irc10(root, name, distances, pair=(0, 5)):
    """A finished IRC over the ten-atom pair system: the pair's distance at
    the trajectory's ends is the test's (atom `pair[1]` moves)."""
    from pathlib import Path

    job = Path(root) / name
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.inp").write_text(
        "# orcamon draft: ec-1/ts \u00b7 cycle 2\n! XTB IRC\n"
        "%irc MaxIter 20\n  Direction both\nend\n* xyzfile 0 1 start.xyz\n")
    (job / "job.out").write_text(BENCH_IRC_OUT)
    frames = []
    for distance in distances:
        atoms = bench_pair_atoms(2.00)
        atoms[pair[1]] = ("C", distance, 0.0, 0.0)
        frames.append(atoms)
    (job / "start.xyz").write_text(bench_frame(frames[3], "the TS geometry"))
    (job / "job_IRC_Full_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC frame") for atoms in frames))
    (job / "job_IRC_F_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC forward") for atoms in frames[3:]))
    (job / "job_IRC_B_trj.xyz").write_text("".join(
        bench_frame(atoms, "IRC backward") for atoms in frames[:3]))
    return job


def _end_item(rank=1):
    return {"rank": rank, "second": True, "target": _explore_target(True),
            "push": [0.0, 0.006, 0.004, 0.002, 0.001, 0.0005], "ts": {"ts_energy": -74.99}}


class _EndHang:
    """The stand-in hangs in `job`; the wait times out after 5 s."""
    def __init__(self, root, standins, job):
        _review_hanging_standin(standins, job)
        self.pids = root / "pids"
    def __enter__(self):
        from orcamon.core import explore
        os.environ["REVIEW_PIDS"] = str(self.pids)
        os.environ["REVIEW_HANG"] = "45"
        self.saved = explore.STEP_TIMEOUT_S
        explore.STEP_TIMEOUT_S = 5
    def __exit__(self, *_):
        from orcamon.core import explore
        explore.STEP_TIMEOUT_S = self.saved
        _kill_standin_pids(self.pids)
        os.environ.pop("REVIEW_PIDS", None); os.environ.pop("REVIEW_HANG", None)


def _end_killed(folder, name, keywords):
    job = bench_job(folder, name, keywords, bench_pair_atoms(2.00))
    (job / "job.out").write_text("partial output\n")
    _age_job(job)
    return job


def _end_edge(job):
    atoms = bench_pair_atoms(1.52)
    body = "".join(f"{e} {x:.6f} {y:.6f} {z:.6f}\n" for e, x, y, z in atoms)
    (job / "job_MEP_trj.xyz").write_text("".join(
        f"{len(atoms)}\nE {-75.00 - 0.01 * i:.2f} frame\n{body}" for i in range(3)))


_READ_HELPER_ATOMS = [
    ("C", 0.0, 0.0, 0.0),
    ("H", 1.09, 0.0, 0.0),
    ("H", -0.36, 1.03, 0.0),
    ("H", -0.36, -0.51, 0.89),
    ("H", -0.36, -0.51, -0.89),
]


def _age_into_the_future(tree):
    """Give every output a future mtime, so `show`'s `last_output_age_s` is
    0.0 in every run and two reads that are otherwise one line apart compare
    equal. The age is the command's own clock reading, not the helper's."""
    import os
    import time

    for path in tree.rglob("job.out"):
        stamp = time.time() + 3600
        os.utime(path, (stamp, stamp))


def _read_helper_tree(root):
    """A tree with a job for every read command: geometry, frequency and
    normal-mode blocks, a scan, three finished endpoints and a set file."""
    import json
    from pathlib import Path

    tree = Path(root) / "read-tree"
    tree.mkdir()
    values = [0.0] * 6 + [-150.0, 30.0, 40.0, 50.0, 60.0, 70.0,
                          80.0, 90.0, 100.0]
    modes = {6: [0.01 * (index + 1)
                 for index in range(3 * len(_READ_HELPER_ATOMS))]}
    bench_opt(tree, "opt", _READ_HELPER_ATOMS, values=values, modes=modes)
    bench_opt(tree, "target", [(element, x + 0.15, y, z)
                                for element, x, y, z in _READ_HELPER_ATOMS],
               energy=-74.9)
    bench_scan(tree, "scan", [-75.0, -74.99, -74.98],
                atoms=_READ_HELPER_ATOMS, steps=3)
    for name, energy in (("ts", -74.95), ("rc", -75.0), ("pc", -75.05)):
        bench_opt(tree, name, _READ_HELPER_ATOMS, energy=energy)
    document = {
        "schema": 2,
        "partners": [{
            "label": "A", "job": "opt", "smiles": "C",
            "elements": [atom[0] for atom in _READ_HELPER_ATOMS],
            "bonds": [[0, 1], [0, 2], [0, 3], [0, 4]],
        }],
        "changes": [{"atoms": [["A", 1], ["A", 2]],
                     "classes": ["formed"], "kind": "formed"}],
        "source": {"kind": "given", "value": "chain"},
        "resolved": None,
    }
    (tree / "set.json").write_text(json.dumps(document))
    _age_into_the_future(tree)
    return tree


def _read_helper_report(label, helper, real):
    return (f"{label}: exit {helper.returncode} vs {real.returncode}\n"
            f"helper out {helper.stdout[-200:]!r}\n"
            f"real   out {real.stdout[-200:]!r}\n"
            f"helper err {helper.stderr[-200:]!r}\n"
            f"real   err {real.stderr[-200:]!r}")


def _read_helper_pair(reader, bin_dir, env, tree, *argv):
    """One read through the helper and the same read through a real process."""
    import subprocess

    helper = reader.command(*argv)
    real = subprocess.run([str(bin_dir / "orcamon"), *argv], cwd=tree, env=env,
                          capture_output=True, text=True)
    return helper, real


def _same_reply(helper, real):
    return ((helper.returncode, helper.stdout, helper.stderr)
            == (real.returncode, real.stdout, real.stderr))
