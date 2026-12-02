from __future__ import annotations

import re
from enum import StrEnum
from array import array
from collections import deque
from dataclasses import dataclass, field, fields
from pathlib import Path

TAIL_LINES = 300
HISTORY_LEN = 500
# Bytes read per pass over a job.out. Reading a whole file at once held the
# bytes, the decoded text and a list of every line at the same time: parsing
# this tree's 64 jobs (667 MB) peaked at 334 MB resident. In 4 MB chunks it
# peaks at 121 MB -- most of it the parsed state the app keeps anyway -- and
# is no slower; 16 MB chunks peaked at 183 MB for nothing.
READ_CHUNK_BYTES = 4 * 1024 * 1024

_CYCLE_RE = re.compile(r"GEOMETRY OPTIMIZATION CYCLE\s+(\d+)")
_EIGEN_RE = re.compile(r"Hessian has\s+(\d+)\s+negative eigenvalue")
QM2_ERROR_RE = re.compile(r"error in the QM2 calculation")
# ORCA's GSTEP abort: the optimizer could not impose the constraints at all,
# so the same input ends the same way and a chain does not retry it.
GSTEP_ABORT = "GSTEP: could not impose initial constraints"
CRASH_RE = re.compile(
    r"Aborting|TERMINATING THE RUN|ORCA finished by error termination"
    r"|ORCA finished with error return|DOCKER: All geometry optimizations failed"
    r"|" + re.escape(GSTEP_ABORT)
)
# DOCKER's reason for keeping no pose when its topology check rejected the
# optimisations: a pair that reacts as it docks breaks the guest's topology
# in every one.
_DOCKER_TOPOLOGY_RE = re.compile(r"topology was considered broken")
NORMAL_DONE_RE = re.compile(r"ORCA TERMINATED NORMALLY")
_OPT_DONE_RE = re.compile(r"OPTIMIZATION HAS CONVERGED|OPTIMIZATION RUN DONE")
# ORCA wraps this sentence, and not always at the same word:
#     The optimization did not converge but reached the maximum number of
#     optimization cycles.
# and
#     The optimization did not converge but reached the maximum
#     number of optimization cycles.
# both occur in real outputs, so only the part before the first wrap point is
# matched. The run then goes on -- to the next scan step, or to a requested
# frequency calculation -- and can still end "ORCA TERMINATED NORMALLY".
OPT_MAXITER_RE = re.compile(r"The optimization did not converge but reached the maximum")
# A lost NEB image: the image's xtb optimisation wrote no density, and ORCA's
# next image names the missing file. `job` is the job's own stem and `im4` its
# image number; the image's own `job_im4.xtberr` beside the output says why.
LOST_IMAGE_RE = re.compile(r"ERROR:\s+GBW-File\s+(\S*?)_im(\d+)\.gbw\s+not found")
# Why ORCA called an optimization converged without all five criteria met,
# printed between the cycle's convergence table and the HURRAY banner:
#     The gradient convergence is overachieved with
#     The step convergence is overachieved with
#     Everything but the energy has converged. However, the energy
# All five met prints none of them.
_CONVERGED_REASON_RE = re.compile(
    r"The (gradient|step) convergence is overachieved|Everything but the energy has converged"
)
# An IRC prints one block per direction -- a banner naming it, a header naming
# the monitored internals, one row per iteration -- and three lines naming the
# trajectory files. A real header and row (b973c-xtb/irc_bridge/job.out):
#     Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)  B(O 133,C 128) B(O 129,C 128) B(O 133,H 132)
#         0     -1011.280182    5.201526    0.074732  0.005858      1.66         1.29         0.92
_IRC_DIRECTION_RE = re.compile(r"^\s*\*\s+(FORWARD|BACKWARD) IRC\s+\*\s*$")
_IRC_HEADER_RE = re.compile(r"^Iteration\s+E\(Eh\)\s+dE\(kcal/mol\)\s+max\(\|G\|\)\s+RMS\(G\)(.*)$")
# The first five columns are fixed; everything after them is one value per
# monitored internal, a count that varies from job to job.
_IRC_ROW_RE = re.compile(r"^\s*(\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)((?:\s+-?\d+\.\d+)*)\s*$")
_IRC_MONITOR_RE = re.compile(r"[A-Za-z]+\([^)]*\)")
_IRC_MAXITER_RE = re.compile(r"MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN")
_IRC_TRAJECTORY_RE = re.compile(r"Storing (full|forward|backward) (?:IRC )?trajectory in\s+\.+\s+(\S+)")
# An NEB prints one block per phase -- a header naming the phase, one row per
# iteration -- and names the MEP trajectory it rewrites each iteration. A real
# header and row (b973c-xtb/neb_anion/job.out):
#     Optim.  Iteration  CI   E(CI)-E(0)   max(|Fp|)   RMS(Fp)    dS     max(|FCI|)   RMS(FCI)
#        LBFGS    14      4    0.064973    0.020692   0.001725  24.0491    0.017823    0.002398
_NEB_HEADER_RE = re.compile(r"^Optim\.\s+Iteration\s+(HEI|CI)\s+E\((?:HEI|CI)\)-E\(0\)")
# The first four columns are fixed; a climbing image's rows carry two more
# force columns than the highest image's.
_NEB_ROW_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z-]*)\s+(\d+)\s+(\d+)\s+(-?\d+\.\d+)\s+(\d+\.\d+)"
    r"\s+(\d+\.\d+)\s+(\d+\.\d+)(?:\s+(\d+\.\d+)\s+(\d+\.\d+))?\s*$"
)
_NEB_TRAJECTORY_RE = re.compile(r"Current trajectory will be written to\s+\.+\s+(\S+)")
# A geometry the job writes to a FILE instead of printing it. ORCA's SOLVATOR
# prints no coordinate block at all -- the solvated cluster exists only as
# `job.solvator.xyz` -- and names the file on this line, typo included:
#     Final structured saved to        :             job.solvator.xyz
# An ORCA-DOCKER job writes the pose sets and then the docked complex:
#     All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz
#     All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
#     Docked structures saved to    job.docker.xyz
# The colon may be absent and any run of spaces may stand before the path. The
# LAST such line names the file to read, so the docked complex wins over the
# pose sets. Reading the name ORCA announces, rather than guessing file names,
# keeps the fallback to what the job itself says it produced.
_RESULT_FILE_RE = re.compile(
    r"(?:Final structured?|(?:preoptimized|optimized|Docked) structures?)"
    r"\s+saved to\s*:?\s*(\S+)")
# ORCA-DOCKER's optimized pose set, and the lowest interaction energy it
# found with ORCA's own number for that structure:
#     All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz
#     LOWEST INTERACTION ENERGY: -14.621521 kcal/mol (structure 1)
_DOCKER_POSES_RE = re.compile(r"All optimized structures saved to\s*:?\s*(\S+)")
_DOCKER_LOWEST_RE = re.compile(
    r"LOWEST INTERACTION ENERGY:\s*(-?\d+\.\d+)\s*kcal/mol\s*\(structure\s+(\d+)\)")
# A DOCKER job whose guest file holds more than one structure docks each one
# independently, one section per guest, and ends by naming the guest whose
# complex the docked-complex file holds:
#     Number of structures read from file  3
#     Docking approach                     independent
#     ... one section per guest, each with its own `All optimized structures
#     saved to` line and its own `LOWEST INTERACTION ENERGY` line ...
#     The lowest energy structure was 3, with energy -15.404034.
# The guest a per-guest section belongs to is the number in its pose file's
# name (`job.docker.struc3.all.optimized.xyz`).
_DOCKER_STRUCTURES_RE = re.compile(r"Number of structures read from file\s+(\d+)")
_DOCKER_APPROACH_RE = re.compile(r"Docking approach\s+(\S+)")
_DOCKER_DOCKED_GUEST_RE = re.compile(r"The lowest energy structure was\s+(\d+),")
_DOCKER_GUEST_RE = re.compile(r"struc(\d+)")
# The charge and multiplicity every DOCKER section prints for the guest it
# docks -- read from the guest file's comment line -- which is the total the
# docked complex has:
#     Guest charge and multiplicity .... (-1 , 1)
#     Final charge and multiplicity .... (-1 , 1)
# Each section prints its own pair, so the pairs are kept in the order printed
# and belong to the sections in that same order: `paths.docker_guest_charge`
# reads the pair at the guest's section's position.
_DOCKER_FINAL_CHARGE_RE = re.compile(
    r"Final charge and multiplicity[.\s]*\(\s*(-?\d+)\s*,\s*(\d+)\s*\)")
# TODO: SCF non-convergence. No output in hand shows ORCA's exact wording for
# an SCF that fails to converge (none exists in the tree this was written
# against), and a marker guessed from memory would silently never fire. Add
# it with a real sample and a MARKER_CASES row.
# The label is optional. A multilayer run prints one line per sub-calculation
# as well as the combined total, e.g. for QM/XTB, in this order:
#     FINAL SINGLE POINT ENERGY (L-QM2)     -266.681990679470
#     FINAL SINGLE POINT ENERGY (S-QM2)      -40.834442837800
#     FINAL SINGLE POINT ENERGY      -647.909099472771
#     FINAL SINGLE POINT ENERGY (QM/QM2)     -873.756647314441
# and a pattern that required the bare form took the third -- the high-level
# region ALONE -- as the job's energy. `_SUBSYSTEM_LABEL_RE` names the
# extrapolation's sub-calculations (Large/Small model); of what remains, the
# LAST line printed for a geometry is the combined total.
_FINAL_ENERGY_RE = re.compile(
    r"FINAL SINGLE POINT ENERGY(?:\s+\(([^)]*)\))?\s+(-?\d+\.\d+)"
)
_SUBSYSTEM_LABEL_RE = re.compile(r"^[A-Z]-")
# ORCA's thermochemistry, printed once per temperature under a header:
#      THERMOCHEMISTRY AT 298.15K
#     Zero point energy                ...      0.02310887 Eh      14.50 kcal/mol
#     Total Enthalpy                    ...    -75.93457827 Eh
#     Final entropy term                ...      0.02052854 Eh     12.88 kcal/mol
#     Final Gibbs free energy         ...    -75.95510681 Eh
# The header opens an entry (whose temperature it names); the four value lines
# fill it. `Total [Ee]nthalpy` matches both the ENTHALPY block's capitalised
# line and the GIBBS block's lower-case repeat.
_THERMO_HEADER_RE = re.compile(r"^\s*THERMOCHEMISTRY AT\s+(-?[\d.]+)\s*K\s*$")
_THERMO_ZPE_RE = re.compile(r"^\s*Zero point energy\s+\.\.\.\s+(-?\d+\.\d+)\s+Eh")
_THERMO_ENTHALPY_RE = re.compile(r"^\s*Total [Ee]nthalpy\s+\.\.\.\s+(-?\d+\.\d+)\s+Eh")
_THERMO_ENTROPY_RE = re.compile(r"^\s*Final entropy term\s+\.\.\.\s+(-?\d+\.\d+)\s+Eh")
_THERMO_GIBBS_RE = re.compile(r"^\s*Final Gibbs free energy\s+\.\.\.\s+(-?\d+\.\d+)\s+Eh")
_SCAN_STEP_RE = re.compile(r"RELAXED SURFACE SCAN STEP\s+(\d+)")
_SCAN_TOTAL_RE = re.compile(r"There will be\s+(\d+)\s+constrained geometry optimizations")
_SCAN_PARAMS_RE = re.compile(r"There (?:is|are)\s+(\d+)\s+parameters? to be scanned")
# Inside the step banner: "*   Bond (130, 128)  :   1.40000000   *"
_SCAN_VALUE_RE = re.compile(r"^\s*\*\s+(\S.*?)\s*:\s+(-?\d+\.\d+)\s+\*\s*$")
# What an ORCA run did about ORCA's external xtb, for the report's
# `xtbexe_set`: ORCA's own line when the variable was set for the run, and
# xtb's banner when the run called xtb at all (the line ORCA prints when it
# sets XTBEXE upstream of the call; the banner is xtb's own, printed in the
# output of the xtb that ran).
_XTBEXE_SET_RE = re.compile(r"Environment variable XTBEXE for xtb has been set")
_XTB_CALL_RE = re.compile(r"^\s*\*\s*xtb version ")
# The orbital basis ORCA used -- including the one a composite method
# (r2SCAN-3c, B97-3c, ...) brings with it, which the input never names.
# Auxiliary (RI) bases get sections of their own and are not recorded:
#     ----- Orbital basis set information -----
#     Your calculation utilizes the basis: def2-mTZVPP
_BASIS_SECTION_RE = re.compile(r"^-+\s*(\S+) basis set information\s*-+\s*$")
_BASIS_NAME_RE = re.compile(r"Your calculation utilizes the basis:\s*(\S.*?)\s*$")
_MAXITER_RE = re.compile(r"Max\. no of cycles\s+MaxIter\s+\.+\s+(\d+)")
_RUNTIME_RE = re.compile(
    r"TOTAL RUN TIME:\s*(\d+)\s*days\s*(\d+)\s*hours\s*(\d+)\s*minutes"
    r"\s*(\d+)\s*seconds\s*(\d+)\s*msec"
)
_FREQ_HEADER_RE = re.compile(r"^VIBRATIONAL FREQUENCIES\s*$")
_FREQ_LINE_RE = re.compile(
    r"^\s*\d+:\s+(-?[\d.]+)\s+cm\*\*-1(\s+\*\*\*imaginary mode\*\*\*)?"
)
# A numerical Hessian (NumFreq, or Freq where ORCA falls back to numerical
# differentiation) prints one line per displaced-geometry gradient, out of
# order across its worker processes, under an `ORCA NUMERICAL FREQUENCIES`
# banner. The running count is the only progress a Hessian offers.
_NUMFREQ_HEADER_RE = re.compile(r"^ORCA NUMERICAL FREQUENCIES\s*$")
_DISPLACEMENT_RE = re.compile(
    r"Calculating gradient on displaced geometry\s+(\d+)\s+\(of\s+(\d+)\)"
)
# ORCA prints this when a numerical Hessian was interrupted -- e.g. a job
# killed during its trailing frequencies. `hessian_done == hessian_total` can
# be true of the same output, so this is the only evidence no frequencies came.
_NUMERIC_INCOMPLETE_RE = re.compile(r"Numerical calculation ISN'T COMPLETE")
# The `NORMAL MODES` block ORCA prints after a Hessian's frequencies: an
# all-integer column header (the mode indices, six per block) then one row per
# Cartesian coordinate with that many floats. A column header is all integers
# and a data row starts with an integer then floats with decimal points, so the
# two never collide.
_NORMAL_MODES_HEADER_RE = re.compile(r"^NORMAL MODES\s*$")
_MODE_COLUMNS_RE = re.compile(r"^\s*(\d+(?:\s+\d+)*)\s*$")
_MODE_ROW_RE = re.compile(r"^\s*(\d+)\s+(-?\d+\.\d+(?:\s+-?\d+\.\d+)*)\s*$")
_GEOM_HEADER_RE = re.compile(r"^CARTESIAN COORDINATES \(ANGSTROEM\)\s*$")
_GEOM_ATOM_RE = re.compile(
    r"^\s*([A-Za-z]{1,2})\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$"
)
# ORCA's Mayer bond orders for a geometry, printed for the QM subsystem of a
# multilayer job (the whole system of an ordinary one) as a header line, rows
# of up to three pairs, then a blank line:
#     Mayer bond orders larger than 0.100000
#   B(0-O , 1-H) :   0.9963 B(0-O , 2-H) :   0.9961
# The numbers are ORCA's own numbering of what it printed; the link-atom
# count says whether that numbering includes the link atoms a multilayer job
# put on the QM boundary.
_MAYER_HEADER = "Mayer bond orders larger than"
_MAYER_PAIR_RE = re.compile(
    r"B\(\s*(\d+)-\s*([A-Za-z]+)\s*,\s*(\d+)-\s*([A-Za-z]+)\s*\)\s*:\s*(-?\d+\.\d+)"
)
_LINK_ATOMS_RE = re.compile(r"^Number of link atoms\s*\.\.\.\s*(\d+)")
# The SCF stability analysis, `<S**2>` and the spin population blocks of an
# unrestricted run. An analysis runs from its header to its verdict; its
# eigenvalues are the rows between.
_STABILITY_HEADER = "WAVEFUNCTION STABILITY ANALYSIS"
_STABILITY_EIGENVALUE_RE = re.compile(r"^\s*E\(\s*\d+\)\s*=\s*(-?\d+\.\d+)\s*Eh")
_STABILITY_VERDICT_RE = re.compile(
    r"stability analysis (?:shows|indicates) that the wavefunction is (stable|unstable)")
_FINAL_INTEGRATION_RE = re.compile(r"^Total energy after final integration\s*:\s*(-?\d+\.\d+)")
_TOTAL_SCF_ENERGY_RE = re.compile(r"^Total Energy\s+:\s+(-?\d+\.\d+) Eh")
_S2_RE = re.compile(r"^Expectation value of <S\*\*2>\s*:\s*(-?\d+\.\d+)")
_S2_IDEAL_RE = re.compile(r"^Ideal value S\*\(S\+1\) for S=\S+\s*:\s*(-?\d+\.\d+)")
_SPIN_HEADER_RE = re.compile(r"^(MULLIKEN|LOEWDIN) ATOMIC CHARGES AND SPIN POPULATIONS")
_SPIN_ROW_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z]{1,2})\s*:\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)")
_WAVEFUNCTION_HINT_RE = re.compile(
    r"WAVEFUNCTION STABILITY ANALYSIS|Total energy after final integration"
    r"|Total Energy\s+:|Expectation value of <S\*\*2>|Ideal value S\*\(S\+1\)"
    r"|ATOMIC CHARGES AND SPIN POPULATIONS")
_SCF_ITER_RE = re.compile(r"^\s*(\d+)\s+(-?\d+\.\d{4,})\s+-?\d+\.\d+e[+-]\d+")
# A multilayer (QM/MM, QM/XTB, ONIOM) job prints this ONCE at startup, under
# "Composition of different systems (atoms start counting at 0):" -- the
# high-level ("QM1") layer's 0-based atom indices within the FULL system's
# coordinate list, wrapped across as many indented continuation lines as
# needed. Everything not in this set is the lower-level layer.
_QM1_HEADER_RE = re.compile(r"^QM1 Subsystem\s*\.\.\.\s*(.*)$")
_INDEX_LINE_RE = re.compile(r"^\d+(?:\s+\d+)*$")

# Prefilters. Each is the union of the LITERAL substrings its group's patterns
# require, so a line that fails it cannot match any of them -- they narrow the
# work without deciding anything. Keep them in step with the patterns above:
# adding a marker pattern without adding its literal here would silently stop
# that marker being seen. `parser` has no gate of its own, so
# `chemchi/validate.py` is where that is checked.
_RARE_MARKERS_RE = re.compile(
    r"GEOMETRY OPTIMIZATION CYCLE|Hessian has|error in the QM2 calculation"
    r"|Aborting|TERMINATING THE RUN|ORCA finished by error termination"
    r"|ORCA finished with error return|DOCKER: All geometry optimizations failed"
    r"|GSTEP: could not impose initial constraints"
    r"|topology was considered broken"
    r"|ORCA TERMINATED NORMALLY|OPTIMIZATION HAS CONVERGED|OPTIMIZATION RUN DONE"
    r"|FINAL SINGLE POINT ENERGY|TOTAL RUN TIME|RELAXED SURFACE SCAN STEP"
    r"|constrained geometry optimizations|to be scanned|Max\. no of cycles"
    r"|basis set information|utilizes the basis:"
    r"|did not converge but reached the maximum|saved to|GBW-File"
    r"|convergence is overachieved|Everything but the energy has converged"
    r"|FORWARD IRC|BACKWARD IRC|STOPPING IRC RUN|trajectory in|dE\(kcal/mol\)"
    r"|E\(0\)|Current trajectory will be written|Numerical calculation"
    r"|Number of link atoms|LOWEST INTERACTION ENERGY"
    r"|Number of structures read from file|Docking approach"
    r"|The lowest energy structure was|Final charge and multiplicity"
    r"|THERMOCHEMISTRY AT|Zero point energy|Total Enthalpy|Total enthalpy"
    r"|Final entropy term|Final Gibbs free energy"
    r"|for xtb has been set|\* xtb version"
)
_CONV_HINT_RE = re.compile(r"gradient|step|Energy change")

# The stage a running job is in, read from the LAST of these banners it has
# printed: a long SCF, a DLPNO triples pass or a Hessian writes nothing else
# for minutes, and a job then falls silent between its sparse progress lines.
# Each literal is one ORCA 6.1.1 actually prints (verified against the
# project's own outputs); the label is what `show`/`wait` report.
_PHASE_MARKERS = (
    (re.compile(r"GEOMETRY OPTIMIZATION CYCLE"), "Optimization"),
    (re.compile(r"\b(?:FORWARD|BACKWARD) IRC\b"), "IRC"),
    (re.compile(r"ORCA NUMERICAL FREQUENCIES"), "Hessian"),
    (re.compile(r"Number of Triples that are to be computed"), "DLPNO triples"),
    (re.compile(r"S-O-S-C-F|D-I-I-S|SCF SETTINGS"), "SCF"),
)
_PHASE_HINT_RE = re.compile("|".join(rx.pattern for rx, _ in _PHASE_MARKERS))

_NUM = r"(-?[\d.]+(?:[eE][-+]?\d+)?)"

# Every line that can change parser state OUTSIDE a block, as ONE pattern run
# over a whole chunk at C speed. On an 85 MB output that is 11,745 lines of
# 1,269,463 found in 0.16 s, where handing every line to `_process` took
# 1.55 s -- the regexes were cheap, the Python call per line was not. Inside
# a block (coordinates, frequencies, the QM1 index list, a scan banner) every
# line matters and `feed_text` walks them one by one; see `_in_block`.
#
# Each alternative is a literal some per-line pattern REQUIRES, so a line
# this skips could not have matched anything -- the same contract as the
# prefilters above, one level out, and held the same way: `validate.py`
# drives each marker through `feed_text`, not only `feed_line`.
_LINE_OF_INTEREST_PARTS = (
    _RARE_MARKERS_RE.pattern,
    _PHASE_HINT_RE.pattern,
    "QM1 Subsystem",
    "Mayer bond orders larger than",
    "Energy change|RMS gradient|MAX gradient|RMS step|MAX step",
    "VIBRATIONAL FREQUENCIES",
    "ORCA NUMERICAL FREQUENCIES",
    "Calculating gradient on displaced geometry",
    "NORMAL MODES",
    r"CARTESIAN COORDINATES \(ANGSTROEM\)",
    _WAVEFUNCTION_HINT_RE.pattern,
)
_LINE_OF_INTEREST_RE = re.compile("|".join(_LINE_OF_INTEREST_PARTS))
# SCF iteration rows carry no literal, and are only read before the first
# optimization cycle -- so they join the scan only while `cycle == 0`, and a
# long optimization does not pay for them.
_LINE_OF_INTEREST_SCF_RE = re.compile(
    "|".join((*_LINE_OF_INTEREST_PARTS, _SCF_ITER_RE.pattern)), re.M
)

# label -> (regex, GeometryStep value/tol/conv attribute names)
_CONV_ITEMS = {
    "energy_change": (re.compile(rf"Energy change\s+{_NUM}\s+{_NUM}\s+(YES|NO)"), "energy_change", "energy_tol", "energy_conv"),
    "rms_grad": (re.compile(rf"RMS gradient\s+{_NUM}\s+{_NUM}\s+(YES|NO)"), "rms_grad", "rms_grad_tol", "rms_grad_conv"),
    "max_grad": (re.compile(rf"MAX gradient\s+{_NUM}\s+{_NUM}\s+(YES|NO)"), "max_grad", "max_grad_tol", "max_grad_conv"),
    "rms_step": (re.compile(rf"RMS step\s+{_NUM}\s+{_NUM}\s+(YES|NO)"), "rms_step", "rms_step_tol", "rms_step_conv"),
    "max_step": (re.compile(rf"MAX step\s+{_NUM}\s+{_NUM}\s+(YES|NO)"), "max_step", "max_step_tol", "max_step_conv"),
}


@dataclass
class GeometryStep:
    cycle: int
    scan_step: int | None = None
    energy_change: float | None = None
    energy_tol: float | None = None
    energy_conv: bool | None = None
    rms_grad: float | None = None
    rms_grad_tol: float | None = None
    rms_grad_conv: bool | None = None
    max_grad: float | None = None
    max_grad_tol: float | None = None
    max_grad_conv: bool | None = None
    rms_step: float | None = None
    rms_step_tol: float | None = None
    rms_step_conv: bool | None = None
    max_step: float | None = None
    max_step_tol: float | None = None
    max_step_conv: bool | None = None
    # The optimizer's "Hessian has N negative eigenvalues" for this cycle,
    # printed before its convergence table; None where it printed none.
    neg_eig: int | None = None


@dataclass
class GeometryPoint:
    """One geometry the job computed an energy for: an optimization cycle, a
    scan step's cycle, or a single point's one structure.

    Numbered by `(scan_step, cycle)` because ORCA restarts the cycle counter
    at every scan step -- keyed by cycle alone, a 15-step scan's points ran
    1..9, 1..16, ... and "cycle 3" named fifteen different geometries.

    A point is filled IN PLACE while its cycle prints: its energy, a larger
    coordinate block (a multilayer job's whole system after its QM subset)
    and its bond orders all land on the same object after it first appears.
    A cache keyed on a point therefore also keys on the identity of the
    field it reads, or a pane following a running job keeps a stale answer."""

    scan_step: int | None
    cycle: int
    atoms: list[tuple[str, float, float, float]] = field(default_factory=list)
    energy: float | None = None
    energy_label: str | None = None
    # ORCA's Mayer bond orders, as printed, in the numbering ORCA printed them
    # in (the QM subsystem of a multilayer job): {(i, j): order}, i < j.
    # None when the job printed no such block for this geometry.
    bond_orders: dict[tuple[int, int], float] | None = None

    @property
    def key(self) -> tuple[int | None, int]:
        return (self.scan_step, self.cycle)


@dataclass
class NormalMode:
    """One normal mode of one Hessian: ORCA's mode number, its signed
    frequency in cm**-1 and the 3N printed displacements, coordinate-major
    -- the mass-weighted pattern `orca_pltvib` scales, not a Cartesian one.

    `vector` is a list for `JobState.modes` (the imaginary modes) and an
    `array('d')` for `JobState.normal_modes`, where a 420-mode Hessian's
    vectors are kept compactly."""

    index: int
    cm1: float
    vector: list[float] | array


@dataclass
class IrcRow:
    """One IRC iteration as ORCA printed it: its energy, ORCA's dE from the
    TS in kcal/mol, and the values of the monitored internals."""
    iteration: int
    energy: float
    de_kcal: float
    monitors: list[float]


@dataclass
class NebRow:
    """One NEB iteration: the highest (HEI) or climbing (CI) image, its energy
    above image 0 in Eh, and the perpendicular forces."""
    iteration: int
    phase: str          # "HEI" | "CI"
    image: int
    barrier_eh: float
    max_fp: float
    rms_fp: float


@dataclass
class DockerGuest:
    """One guest structure of an ORCA-DOCKER job that docks several: the
    optimized pose file ORCA wrote for it, and the guest's section's `LOWEST
    INTERACTION ENERGY` line -- that pose's interaction energy in kcal/mol
    and ORCA's number for the pose inside the guest's own file. Both are None
    until the section prints its line (or when it never does)."""
    poses_file: str
    lowest_ie_kcal: float | None = None
    lowest_pose: int | None = None


@dataclass
class Thermochemistry:
    """One temperature's thermochemistry as ORCA prints it, in Eh: the
    temperature (K), the zero-point energy, the total enthalpy, the Gibbs free
    energy, and the entropy term `T*S` -- the PRODUCT ORCA prints (H - G),
    never the entropy `S`, which would be wrong by a factor of T."""
    temperature: float | None = None
    zpe: float | None = None
    enthalpy: float | None = None
    entropy_term: float | None = None
    free_energy: float | None = None


class Program(StrEnum):
    """The program that wrote a job's log."""
    ORCA = "orca"
    XTB = "xtb"
    CREST = "crest"


@dataclass
class ScanFacts:
    """A relaxed surface scan's parsed facts."""
    step: int | None = None
    total: int | None = None
    params: int | None = None
    label: str | None = None
    values: dict[int, float] = field(default_factory=dict)
    points: dict[int, GeometryPoint] = field(default_factory=dict)
    maxiter_steps: list[int] = field(default_factory=list)


@dataclass
class IrcFacts:
    """An IRC's parsed facts, read from the block ORCA prints per direction:
    the direction the last banner named, that block's rows, the monitor names
    its header carried, the directions whose MaxIter banner was printed, and
    "full"/"forward"/"backward" -> the trajectory file named."""
    direction: str | None = None
    rows: dict[str, list[IrcRow]] = field(default_factory=dict)
    monitors: list[str] = field(default_factory=list)
    maxiter: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)


@dataclass
class NebFacts:
    """An NEB's parsed facts: one row per phase printed and the MEP
    trajectory file the current path lives in, plus the image whose GBW file
    ORCA could not find."""
    rows: list[NebRow] = field(default_factory=list)
    file: str | None = None
    lost_image: int | None = None


@dataclass
class DockerFacts:
    """An ORCA-DOCKER job's parsed facts: its optimized pose set, its
    `LOWEST INTERACTION ENERGY` line, and the per-guest sections when the
    guest file held several structures."""
    topology_broken: bool = False
    poses_file: str | None = None
    lowest_ie_kcal: float | None = None
    lowest_structure: int | None = None
    guest_count: int | None = None
    approach: str | None = None
    guests: dict[int, DockerGuest] = field(default_factory=dict)
    docked_guest: int | None = None
    charges: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class ThermochemistryFacts:
    """ORCA's thermochemistry, one entry per temperature the job computed,
    in printed order."""
    entries: list[Thermochemistry] = field(default_factory=list)


@dataclass
class StabilityAnalysis:
    """One SCF stability analysis: its verdict (None until printed), its
    lowest eigenvalue in Eh, and the SCF energy it analysed (None when the
    output printed none the parser reads)."""
    stable: bool | None = None
    lowest_eh: float | None = None
    energy_eh: float | None = None


@dataclass
class WavefunctionFacts:
    """What an unrestricted ORCA output says about its wavefunction: the
    stability analyses in printed order, `<S**2>` with its ideal value, and
    the spin populations of the last Mulliken and Loewdin blocks, keyed
    `mulliken` and `loewdin`, as `(atom, element, spin)` rows."""
    analyses: list[StabilityAnalysis] = field(default_factory=list)
    s2: float | None = None
    s2_ideal: float | None = None
    spin: dict[str, list[tuple[int, str, float]]] = field(default_factory=dict)


@dataclass
class OrcaFacts:
    """The facts ORCA's own output names: the orbital basis, the QM2 errors,
    the external-xtb choice, the multilayer QM region and link atoms, the
    numerical Hessian's progress, and the stage the run is in."""
    basis: str | None = None
    qm2_error_count: int = 0
    xtbexe_set: bool | None = None
    link_atoms: int = 0
    qm_atom_indices: set[int] | None = None
    hessian_done: int | None = None
    hessian_total: int | None = None
    numerical_incomplete: bool = False
    phase: str | None = None


@dataclass
class XtbFacts:
    """The facts an xtb log names: its coordinate file, namespace, thread
    count, multiplicity and whether the run is a relaxed scan."""
    coordinate_file: str | None = None
    namespace: str | None = None
    omp_threads: int | None = None
    log_uhf: int | None = None
    scan: bool = False


@dataclass
class CrestFacts:
    """The facts a CREST log names: its metadynamics stage and iteration,
    the MTDs done of the total announced, the final conformer count, whether
    it was interrupted, a finished screen's result, the echoed TOML and an
    entropy run's S(total)."""
    stage: str | None = None
    iteration: int | None = None
    mtd_total: int | None = None
    mtd_done: int = 0
    conformer_count: int | None = None
    interrupted: bool = False
    screen_file: str | None = None
    screen_count: int | None = None
    toml_text: str | None = None
    entropy_total: float | None = None
    entropy_temperature: float | None = None


@dataclass
class JobState:
    """One job's parsed facts: the record every program's parser fills and
    the report, the status and the TUI read. It holds no parse state; a
    `Parser` owns that and writes here."""

    path: Path
    stem: str = "job"
    # The stem the run's job file is named by, before discovery renamed the
    # run's stem to keep two runs in one directory apart (`opt` for
    # `opt.xtb`, whose run stem is `opt.xtb`); None for a run found from a
    # log, fixed files or a launch script. Identity.
    job_stem: str | None = None
    # Which program wrote the log ("orca", "xtb", "crest"), and -- for a
    # program whose log is not `<stem>.out` -- the log's file name in `path`.
    # Set by `dispatch.new_parser`; identity, so a restart keeps both.
    program: Program = Program.ORCA
    log_name: str | None = None
    # The command line a non-ORCA log echoes, and the charge it ran with.
    command_line: str | None = None
    log_charge: int | None = None
    has_out: bool = False
    offset: int = 0
    # st_ino of the job.out `offset` counts into. A re-run that replaces the
    # file by rename gets a new inode at the same-or-larger size, which the
    # size check alone cannot see -- see `update_job`.
    inode: int | None = None
    # st_mtime of job.out at the last scan -- "how long since it last wrote".
    mtime: float | None = None
    cycle: int = 0
    max_cycles: int | None = None
    # A relaxed surface scan: its step, total and parameter count, a
    # ONE-parameter scan's coordinate name and value at each step, every
    # step's newest energy-bearing point, and the steps that hit MaxIter.
    scan: ScanFacts = field(default_factory=ScanFacts)
    # The facts ORCA's own output names.
    orca: OrcaFacts = field(default_factory=OrcaFacts)
    # The facts xtb's and CREST's own logs name (empty for the other program).
    xtb: XtbFacts = field(default_factory=XtbFacts)
    crest: CrestFacts = field(default_factory=CrestFacts)
    convergence_history: deque[GeometryStep] = field(default_factory=lambda: deque(maxlen=HISTORY_LEN))
    eigen_history: deque[tuple[int, int]] = field(default_factory=lambda: deque(maxlen=HISTORY_LEN))
    crashed_marker: bool = False
    # `stop` ended this job's run: its marker beside the output says so,
    # whatever the liveness probe answers.
    stopped_marker: bool = False
    crash_lines: deque[str] = field(default_factory=lambda: deque(maxlen=10))
    normal_completion: bool = False
    opt_converged: bool = False
    # "did not converge but reached the maximum number of optimization
    # cycles". A scan says it per step and carries on, so the steps it was
    # said for are kept too.
    opt_maxiter_reached: bool = False
    # ORCA's reason when it converged without all five criteria; None when all
    # five were met.
    opt_converged_reason: str | None = None
    # An IRC's parsed rows, monitors, MaxIter directions and files.
    irc: IrcFacts = field(default_factory=IrcFacts)
    # An NEB's phase rows, trajectory file and lost image.
    neb: NebFacts = field(default_factory=NebFacts)
    # A geometry file the job announced it wrote (relative to the job's
    # directory), for jobs that print no coordinates -- see _RESULT_FILE_RE.
    result_geometry_file: str | None = None
    # An ORCA-DOCKER job's pose set, lowest-energy line, topology verdict,
    # per-guest sections and printed charge pairs.
    docker: DockerFacts = field(default_factory=DockerFacts)
    final_energy: float | None = None
    final_energy_label: str | None = None
    # ORCA's thermochemistry: one entry per temperature the job computed, in
    # printed order. Empty when the job computed none (no Freq, or a Hessian
    # without a thermochemistry block).
    thermochemistry: ThermochemistryFacts = field(default_factory=ThermochemistryFacts)
    # The SCF stability analyses, `<S**2>` and the last spin populations.
    wavefunction: WavefunctionFacts = field(default_factory=WavefunctionFacts)
    # Every imaginary frequency (cm**-1, negative) of the LAST frequency block
    # printed, in the order printed; None until a block has been read.
    imaginary_freqs: list[float] | None = None
    # EVERY frequency of that block, in printed order -- the zero
    # translations and rotations included, so a mode's index here is ORCA's.
    frequencies: list[float] | None = None
    # The displacement vectors of the LAST `NORMAL MODES` block printed, one
    # NormalMode per imaginary mode of that Hessian, in printed order; None
    # until a block has been read.
    modes: list[NormalMode] | None = None
    # Every mode with a non-zero frequency of that block, one NormalMode per
    # such mode in printed order, kept ONLY when the block is the job's final
    # Hessian (`freqs_final`); None until a final block has been read. The
    # vectors are `array('d')`: a 420-mode Hessian is 174k numbers, 1.4 MB
    # packed against about 5.6 MB as a list of float objects.
    normal_modes: list[NormalMode] | None = None
    # Whether that block is the job's FINAL answer: read with no optimization
    # under way (a plain Freq job) or after it ended. An OptTS with
    # Calc_Hess/Recalc_Hess prints a full frequency block for every Hessian it
    # computes, at geometries that are not stationary points -- a TS search's
    # cycle-1 Hessian with three imaginary modes says nothing about the TS it
    # will find. `freq_cycle` is the cycle such a block was computed at.
    freqs_final: bool | None = None
    freq_cycle: int | None = None
    wall_time_s: float | None = None
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=TAIL_LINES))
    # Monotonic count of lines ever fed. `tail` is a bounded deque, so it
    # cannot say how much of itself is new; this can, which is what lets the
    # UI append the new lines instead of clearing and rewriting all of them.
    lines_seen: int = 0
    scf_iterations: deque[tuple[int, float]] = field(default_factory=lambda: deque(maxlen=HISTORY_LEN))
    atoms: list[tuple[str, float, float, float]] = field(default_factory=list)
    # The first geometry the output printed -- what ORCA started from, kept
    # however long the run: `points` drops its oldest after HISTORY_LEN, and
    # ORCA overwrites the input's `<basename>.xyz` with the latest geometry.
    start_atoms: list[tuple[str, float, float, float]] = field(default_factory=list)
    # One GeometryPoint per geometry, in the order computed -- lets the UI
    # scrub back through an optimization or scan instead of only ever showing
    # the latest. Bounded, so a long scan keeps its most recent cycles...
    points: deque[GeometryPoint] = field(default_factory=lambda: deque(maxlen=HISTORY_LEN))

    _IDENTITY_FIELDS = frozenset(
        {"path", "stem", "job_stem", "program", "log_name", "has_out", "offset",
         "inode", "mtime"}
    )

    @property
    def n_imaginary(self) -> int | None:
        return None if self.imaginary_freqs is None else len(self.imaginary_freqs)

    def log_path(self) -> Path | None:
        """The file this job's log lives in.

        An ORCA log is `<stem>.out`. Another program's log is whatever file
        its banner was found in, named by `log_name`; None means no log
        was found for the run."""
        if self.program == Program.ORCA:
            return self.path / f"{self.stem}.out"
        if self.log_name is not None:
            return self.path / self.log_name
        return None

    @property
    def file_stem(self) -> str:
        """The stem every lookup of the run's job file uses: the carried
        `job_stem` when discovery renamed the run, else the run's own stem."""
        return self.job_stem or self.stem

    def reset_for_restart(self) -> None:
        """Drop everything derived from the file's CONTENTS, keeping only the
        job's identity and the caller's fresh file bookkeeping.

        A re-run recreates job.out from scratch, and without this every
        content-derived field -- the status above all -- stays frozen at the
        previous run's final values for the rest of the session. Reading the
        replacement values off a fresh instance rather than restating them
        here means a field added to this dataclass is reset automatically
        instead of being silently kept across a restart."""
        fresh = type(self)(path=self.path, stem=self.stem)
        for f in fields(self):
            if f.name not in self._IDENTITY_FIELDS:
                setattr(self, f.name, getattr(fresh, f.name))


@dataclass
class Parser:
    """The parse machine for one job: the record it fills and the in-block
    state that only parsing reads.

    `state` holds the parsed facts. Everything below it is this parser's own
    bookkeeping -- the flags, buffers and pending values a half-read block
    needs -- and none of it is part of the record a reader gets.
    """

    state: JobState
    _pending_step: dict[str, tuple[float, float, bool]] = field(default_factory=dict)
    _in_freq_block: bool = False
    _freq_seen_line: bool = False
    _hessian_seen: set[int] = field(default_factory=set)
    _in_geom_block: bool = False
    _pending_atoms: list[tuple[str, float, float, float]] = field(default_factory=list)
    # The first GeometryPoint, so a later (larger) coordinate block of the
    # same cycle can update `start_atoms` without scanning `points` again.
    _start_point: object = None
    _in_qm1_composition: bool = False
    _in_scan_banner: bool = False
    _in_orbital_basis: bool = False
    _in_mayer_block: bool = False
    _mayer_pending: dict[tuple[int, int], float] = field(default_factory=dict)
    _freq_imaginary: list[float] = field(default_factory=list)
    _freq_all: list[float] = field(default_factory=list)
    _pending_eig: int | None = None
    _pending_converged_reason: str | None = None
    _in_irc_rows: bool = False
    _irc_seen_row: bool = False
    _in_neb_rows: bool = False
    _neb_phase: str | None = None
    _neb_seen_row: bool = False
    _in_modes_block: bool = False
    _modes_columns: list[int] = field(default_factory=list)
    # mode index -> {coordinate index: printed value}, filled column by column
    _modes_values: dict[int, dict[int, float]] = field(default_factory=dict)
    _modes_seen_row: bool = False
    # The imaginary mode indices of the Hessian this block belongs to, fixed
    # when the block opens: rebuilding the set per printed row cost a set
    # comprehension over every frequency of a 420-mode block 28,980 times.
    _modes_imaginary: frozenset[int] = frozenset()
    # Whether this block is the final Hessian's, and so keeps EVERY non-zero
    # mode -- as `array('d')` packed vectors plus the count of coordinates
    # filled in each, so a partly printed block stores nothing.
    _modes_keep_all: bool = False
    _modes_all: dict[int, array] = field(default_factory=dict)
    _modes_filled: dict[int, int] = field(default_factory=dict)

    # The guest whose section is open -- the one the next LOWEST line belongs
    # to -- or None between sections.
    _docker_guest: int | None = None

    # The SCF energy last printed since the last stability analysis began, the
    # analysis whose eigenvalues and verdict are still to come, and the spin
    # population block being read (its kind) or None.
    _scf_energy: float | None = None
    _in_stability: bool = False
    _spin_kind: str | None = None

    def current_point(self) -> GeometryPoint:
        """The point for the geometry being computed now, opened on first use.

        Both a coordinate block and an energy can be the first thing seen for
        a new geometry, so either opens it; everything later for the same
        `(scan_step, cycle)` -- a multilayer job's subsystem coordinate
        blocks, the final re-evaluation after convergence -- lands on it."""
        key = (self.state.scan.step, self.state.cycle)
        if self.state.points and self.state.points[-1].key == key:
            return self.state.points[-1]
        point = GeometryPoint(scan_step=self.state.scan.step, cycle=self.state.cycle)
        self.state.points.append(point)
        return point


    def feed_line(self, line: str) -> None:
        """One line, the reference path. `feed_text` is the fast one and must
        leave the state exactly as feeding its lines here would."""
        self.state.tail.append(line.rstrip("\n"))
        self.state.lines_seen += 1
        self._process(line)

    def feed_text(self, text: str) -> None:
        """A run of COMPLETE lines (`text` ends with a newline).

        The tail and the line count are taken in bulk; then only the lines
        that can change state reach `_process` -- a hit of the pattern, or
        any line while a block is open."""
        if not text:
            return
        if not text.endswith("\n"):
            text += "\n"
        self.state.lines_seen += text.count("\n")
        start = len(text) - 1
        for _ in range(TAIL_LINES):
            start = text.rfind("\n", 0, start)
            if start == -1:
                break
        self.state.tail.extend(text[start + 1 : -1].split("\n"))

        pos, end = 0, len(text)
        while pos < end:
            if not self._in_block():
                pattern = _LINE_OF_INTEREST_SCF_RE if self.state.cycle == 0 else _LINE_OF_INTEREST_RE
                m = pattern.search(text, pos)
                if m is None:
                    return
                pos = text.rfind("\n", 0, m.start()) + 1
            nl = text.find("\n", pos)
            self._process(text[pos:nl])
            pos = nl + 1

    def _in_block(self) -> bool:
        return (
            self._in_geom_block or self._in_freq_block
            or self._in_qm1_composition or self._in_scan_banner
            or self._in_modes_block or self._in_irc_rows
            or self._in_neb_rows or self._in_mayer_block
            or self._in_stability or self._spin_kind is not None
        )

    def _process(self, line: str) -> None:  # noqa: C901, PLR0912
        # Almost nothing in a job.out matches almost any of these patterns:
        # the cycle banner is rare and the crash, QM2-error and eigenvalue
        # markers rarer still, so trying every pattern on every line costs
        # far more than it finds. The two prefilters below decide
        # in one pass each whether the group is worth trying.
        if _RARE_MARKERS_RE.search(line):
            self._feed_marker(line)

        if _PHASE_HINT_RE.search(line):
            self._feed_phase(line)

        # After `_feed_marker`, so the header line opens the block and is then
        # skipped as "no row yet" rather than closing it again.
        if self._in_irc_rows:
            self._feed_irc_row(line)

        if self._in_neb_rows:
            self._feed_neb_row(line)

        if self._in_scan_banner:
            self._feed_scan_banner(line)

        if self._in_qm1_composition or "QM1 Subsystem" in line:
            self._feed_qm1(line.strip())

        if self._in_mayer_block or _MAYER_HEADER in line:
            self._feed_mayer(line)

        if (self._in_stability or self._spin_kind is not None
                or _WAVEFUNCTION_HINT_RE.search(line)):
            self._feed_wavefunction(line)

        if self.state.cycle == 0:
            m = _SCF_ITER_RE.match(line)
            if m:
                self.state.scf_iterations.append((int(m.group(1)), float(m.group(2))))
                self._scf_energy = float(m.group(2))

        if _CONV_HINT_RE.search(line):
            for label, (rx, *_attrs) in _CONV_ITEMS.items():
                m = rx.search(line)
                if m:
                    value, tol, conv = float(m.group(1)), float(m.group(2)), m.group(3) == "YES"
                    self._pending_step[label] = (value, tol, conv)
                    # A table ends with its MAX step row. Cycle 1's has no
                    # Energy change row, so waiting for all five rows filed
                    # each table under the next cycle with the cycle before's
                    # gradients.
                    if (label == "max_step"
                            or len(self._pending_step) == len(_CONV_ITEMS)):
                        self._finish_step()

        self._feed_blocks(line, line.strip())

    def _open_docker_guest(self, poses_file: str) -> None:
        """Open the per-guest section a pose file belongs to, so that the
        section's `LOWEST INTERACTION ENERGY` line lights up that guest. The
        guest number is the one in the file's name; a name without one takes
        the next position, so `--point G` is always ORCA's guest number."""
        m = _DOCKER_GUEST_RE.search(poses_file)
        guest = int(m.group(1)) if m else len(self.state.docker.guests) + 1
        self.state.docker.guests[guest] = DockerGuest(poses_file)
        self._docker_guest = guest

    def _feed_marker(self, line: str) -> None:  # noqa: C901, PLR0912, PLR0915
        """The one-off and per-cycle markers, reached only when the prefilter
        says one of their literals is present."""
        m = _CYCLE_RE.search(line)
        if m:
            self.state.cycle = int(m.group(1))
            self._pending_eig = None
            self._pending_converged_reason = None

        m = _EIGEN_RE.search(line)
        if m:
            self.state.eigen_history.append((self.state.cycle, int(m.group(1))))
            self._pending_eig = int(m.group(1))

        if QM2_ERROR_RE.search(line):
            self.state.orca.qm2_error_count += 1

        if _NUMERIC_INCOMPLETE_RE.search(line):
            self.state.orca.numerical_incomplete = True

        if _XTBEXE_SET_RE.search(line):
            self.state.orca.xtbexe_set = True
        elif _XTB_CALL_RE.search(line) and self.state.orca.xtbexe_set is None:
            # xtb ran and no line set its variable: ORCA's own xtb.
            self.state.orca.xtbexe_set = False

        if CRASH_RE.search(line):
            self.state.crashed_marker = True
            self.state.crash_lines.append(line.strip())
        if _DOCKER_TOPOLOGY_RE.search(line):
            self.state.docker.topology_broken = True

        if NORMAL_DONE_RE.search(line):
            self.state.normal_completion = True

        m = _CONVERGED_REASON_RE.search(line)
        if m:
            if m.group(1) == "gradient":
                self._pending_converged_reason = "gradient overachieved"
            elif m.group(1) == "step":
                self._pending_converged_reason = "step overachieved"
            else:
                self._pending_converged_reason = "energy nearly converged"

        if _OPT_DONE_RE.search(line):
            self.state.opt_converged = True
            self.state.opt_converged_reason = self._pending_converged_reason

        m = _RESULT_FILE_RE.search(line)
        if m:
            self.state.result_geometry_file = m.group(1)

        m = _DOCKER_POSES_RE.search(line)
        if m:
            self.state.docker.poses_file = m.group(1)
            self._open_docker_guest(m.group(1))

        m = _DOCKER_LOWEST_RE.search(line)
        if m:
            self.state.docker.lowest_ie_kcal = float(m.group(1))
            self.state.docker.lowest_structure = int(m.group(2))
            guest = (self.state.docker.guests.get(self._docker_guest)
                     if self._docker_guest is not None else None)
            if guest is not None and guest.lowest_pose is None:
                guest.lowest_ie_kcal = float(m.group(1))
                guest.lowest_pose = int(m.group(2))
            self._docker_guest = None

        m = _DOCKER_STRUCTURES_RE.search(line)
        if m:
            self.state.docker.guest_count = int(m.group(1))

        m = _DOCKER_APPROACH_RE.search(line)
        if m:
            self.state.docker.approach = m.group(1)

        m = _DOCKER_DOCKED_GUEST_RE.search(line)
        if m:
            self.state.docker.docked_guest = int(m.group(1))

        m = _DOCKER_FINAL_CHARGE_RE.search(line)
        if m:
            self.state.docker.charges.append((int(m.group(1)), int(m.group(2))))

        m = _LINK_ATOMS_RE.match(line.strip())
        if m:
            self.state.orca.link_atoms = int(m.group(1))

        if OPT_MAXITER_RE.search(line):
            self.state.opt_maxiter_reached = True
            # The maxiter box ends the optimisation it belongs to. A NEB-TS
            # prints its NEB convergence banner first and then hits the limit
            # in the TS optimisation that follows, so that banner no longer
            # says this job converged.
            self.state.opt_converged = False
            if self.state.scan.step is not None and self.state.scan.step not in self.state.scan.maxiter_steps:
                self.state.scan.maxiter_steps.append(self.state.scan.step)

        m = LOST_IMAGE_RE.search(line)
        if m:
            self.state.neb.lost_image = int(m.group(2))

        m = _FINAL_ENERGY_RE.search(line)
        if m:
            label, energy = m.group(1), float(m.group(2))
            if label is None or not _SUBSYSTEM_LABEL_RE.match(label):
                self.state.final_energy, self.state.final_energy_label = energy, label
                point = self.current_point()
                point.energy, point.energy_label = energy, label
                if point.scan_step is not None:
                    # The profile takes the step's newest point only now that
                    # it has an energy. Promoting the point when its geometry
                    # block opened it (before ORCA prints the energy) made the
                    # step vanish from the chart between cycles, so the scan
                    # appeared to step backwards.
                    self.state.scan.points[point.scan_step] = point

        self._feed_thermochemistry(line)

        m = _SCAN_STEP_RE.search(line)
        if m:
            self.state.scan.step = int(m.group(1))
            self.state.opt_converged = False
            self.state.opt_converged_reason = None
            self._in_scan_banner = True

        m = _SCAN_TOTAL_RE.search(line)
        if m:
            self.state.scan.total = int(m.group(1))

        m = _SCAN_PARAMS_RE.search(line)
        if m:
            self.state.scan.params = int(m.group(1))

        m = _BASIS_SECTION_RE.match(line)
        if m:
            self._in_orbital_basis = m.group(1) == "Orbital"

        m = _BASIS_NAME_RE.search(line)
        if m and self._in_orbital_basis:
            # First report wins: a job that re-prints its basis (a compound
            # job) keeps the one it started with rather than flickering.
            if self.state.orca.basis is None:
                self.state.orca.basis = m.group(1)
            self._in_orbital_basis = False

        m = _MAXITER_RE.search(line)
        if m:
            self.state.max_cycles = int(m.group(1))

        m = _RUNTIME_RE.search(line)
        if m:
            d, h, mi, s, ms = (int(x) for x in m.groups())
            self.state.wall_time_s = d * 86400 + h * 3600 + mi * 60 + s + ms / 1000

        m = _IRC_DIRECTION_RE.match(line)
        if m:
            self.state.irc.direction = m.group(1).lower()

        m = _IRC_HEADER_RE.match(line.strip())
        if m:
            self.state.irc.monitors = _IRC_MONITOR_RE.findall(m.group(1))
            self._in_irc_rows = True
            self._irc_seen_row = False

        if _IRC_MAXITER_RE.search(line):
            self.state.irc.maxiter.append(self.state.irc.direction or "?")

        m = _IRC_TRAJECTORY_RE.search(line)
        if m:
            self.state.irc.files[m.group(1)] = m.group(2)

        m = _NEB_HEADER_RE.match(line.strip())
        if m:
            self._neb_phase = m.group(1)
            self._in_neb_rows = True
            self._neb_seen_row = False

        # The first trajectory an NEB names is its path: an NEB-TS goes on to
        # an OptTS from the climbing image, whose own trajectory line follows.
        m = _NEB_TRAJECTORY_RE.search(line)
        if m and self.state.neb.file is None:
            self.state.neb.file = m.group(1)

    def _feed_thermochemistry(self, line: str) -> None:
        """One thermochemistry line: the `THERMOCHEMISTRY AT <T>K` header opens
        an entry, and each value line fills the entry it belongs to -- the last
        one opened. A value line with no header before it (never seen in a real
        output) opens a temperature-less entry rather than being dropped."""
        m = _THERMO_HEADER_RE.match(line)
        if m:
            self.state.thermochemistry.entries.append(Thermochemistry(temperature=float(m.group(1))))
            return
        for rx, attr in ((_THERMO_ZPE_RE, "zpe"), (_THERMO_ENTHALPY_RE, "enthalpy"),
                         (_THERMO_ENTROPY_RE, "entropy_term"), (_THERMO_GIBBS_RE, "free_energy")):
            m = rx.match(line)
            if m:
                if not self.state.thermochemistry.entries:
                    self.state.thermochemistry.entries.append(Thermochemistry())
                setattr(self.state.thermochemistry.entries[-1], attr, float(m.group(1)))
                return

    def _feed_phase(self, line: str) -> None:
        """The stage a running job is in: the label of the banner on `line`,
        replacing whatever the previous banner set. The LAST banner wins, so a
        job that has moved from an SCF to its optimization reports the
        optimization -- and one banner per line, the first that matches."""
        for rx, label in _PHASE_MARKERS:
            if rx.search(line):
                self.state.orca.phase = label
                return

    def _feed_irc_row(self, line: str) -> None:
        """An open IRC row block: one row per iteration until a line that is
        not one -- a blank line, the MaxIter banner, the next direction's
        banner -- closes it. Preamble before the first row (the header, the
        `Convergence thresholds` line) is stepped over without closing."""
        m = _IRC_ROW_RE.match(line)
        if m:
            self.state.irc.rows.setdefault(self.state.irc.direction or "?", []).append(
                IrcRow(int(m.group(1)), float(m.group(2)), float(m.group(3)),
                       [float(v) for v in m.group(6).split()])
            )
            self._irc_seen_row = True
        elif line.strip().startswith("Convergence thresholds") or not self._irc_seen_row:
            pass
        else:
            self._in_irc_rows = False

    def _feed_neb_row(self, line: str) -> None:
        """An open NEB row block: one row per iteration until a line that is
        not one -- a blank line, the next phase's conversion banner or header
        -- closes it. Preamble before the first row (`Switch-on CI threshold`,
        `Convergence thresholds`) is stepped over without closing."""
        m = _NEB_ROW_RE.match(line)
        if m:
            self.state.neb.rows.append(NebRow(
                int(m.group(2)), self._neb_phase or "", int(m.group(3)),
                float(m.group(4)), float(m.group(5)), float(m.group(6)),
            ))
            self._neb_seen_row = True
        elif not self._neb_seen_row:
            pass
        else:
            self._in_neb_rows = False

    def _feed_scan_banner(self, line: str) -> None:
        """The lines of a scan step's banner after its title: the scanned
        coordinate's value for this step, then the closing row of stars."""
        if set(line.strip()) == {"*"}:
            self._in_scan_banner = False
            return
        m = _SCAN_VALUE_RE.match(line)
        if m and self.state.scan.params == 1 and self.state.scan.step is not None:
            self.state.scan.label = m.group(1)
            self.state.scan.values[self.state.scan.step] = float(m.group(2))

    def _feed_qm1(self, stripped: str) -> None:
        """The QM1 header and its continuation lines. Kept out of the marker
        prefilter because the continuations are bare digits, which carry no
        literal to filter on -- the `_in_qm1_composition` flag is the cheap
        test that admits them."""
        m = _QM1_HEADER_RE.match(stripped)
        if m:
            self.state.orca.qm_atom_indices = {int(tok) for tok in m.group(1).split()}
            self._in_qm1_composition = True
        elif self._in_qm1_composition:
            if _INDEX_LINE_RE.match(stripped):
                indices = self.state.orca.qm_atom_indices
                if indices is not None:  # the header above made it
                    indices.update(int(tok) for tok in stripped.split())
            else:
                self._in_qm1_composition = False

    def _feed_wavefunction(self, line: str) -> None:
        """The stability analysis, `<S**2>` and the spin population blocks.

        An analysis takes the SCF energy printed since the one before: the
        `Total energy after final integration` line, else the last SCF
        iteration row of a job still in its first cycle. The analysis that
        comes last also takes the `TOTAL SCF ENERGY` block's energy when it
        had none, since that block reports the wavefunction it judged stable.
        A spin block keeps only rows with a spin column, and the last block
        of each kind replaces the one before."""
        facts = self.state.wavefunction
        if self._spin_kind is not None:
            if self._feed_spin_row(line):
                return
            self._spin_kind = None
        if _STABILITY_HEADER in line:
            facts.analyses.append(StabilityAnalysis(energy_eh=self._scf_energy))
            self._scf_energy = None
            self._in_stability = True
            return
        if self._in_stability:
            self._feed_stability(line, facts.analyses[-1])
            return
        self._feed_wavefunction_line(line)

    def _feed_wavefunction_line(self, line: str) -> None:
        """A one-line wavefunction fact: an SCF energy, `<S**2>`, its ideal
        value, or a spin block's header."""
        facts = self.state.wavefunction
        if m := _FINAL_INTEGRATION_RE.match(line):
            self._scf_energy = float(m.group(1))
        elif m := _TOTAL_SCF_ENERGY_RE.match(line):
            if facts.analyses and facts.analyses[-1].energy_eh is None:
                facts.analyses[-1].energy_eh = float(m.group(1))
        elif m := _S2_RE.match(line):
            facts.s2 = float(m.group(1))
        elif m := _S2_IDEAL_RE.match(line):
            facts.s2_ideal = float(m.group(1))
        elif m := _SPIN_HEADER_RE.match(line):
            self._spin_kind = m.group(1).lower()
            facts.spin[self._spin_kind] = []

    def _feed_stability(self, line: str, analysis: StabilityAnalysis) -> None:
        """One line inside a stability analysis: an eigenvalue, or the
        verdict that closes it."""
        if m := _STABILITY_EIGENVALUE_RE.match(line):
            value = float(m.group(1))
            lowest = analysis.lowest_eh
            analysis.lowest_eh = value if lowest is None else min(lowest, value)
        elif m := _STABILITY_VERDICT_RE.search(line):
            analysis.stable = m.group(1) == "stable"
            self._in_stability = False

    def _feed_spin_row(self, line: str) -> bool:
        """One row of the open spin block; False when the block has ended:
        a line that is not a row, after the rows began, or that is not the
        block's dashed rule before them."""
        rows = self.state.wavefunction.spin[self._spin_kind or ""]
        m = _SPIN_ROW_RE.match(line)
        if m is None:
            return not rows and not line.strip(" -\n")
        rows.append((int(m.group(1)), m.group(2).capitalize(), float(m.group(4))))
        return True

    def _feed_mayer(self, line: str) -> None:
        """ORCA's Mayer bond order block: the header opens it, every pair on
        the rows after it is kept, and a line without one closes it. The
        orders land on the point they follow, in ORCA's numbering; a
        later block for the same point replaces the earlier one."""
        if _MAYER_HEADER in line:
            self._in_mayer_block = True
            self._mayer_pending = {}
            return
        pairs = _MAYER_PAIR_RE.findall(line)
        if not pairs:
            self._in_mayer_block = False
            if self._mayer_pending:
                self.current_point().bond_orders = self._mayer_pending
            return
        for i, _ei, j, _ej, order in pairs:
            a, b = int(i), int(j)
            self._mayer_pending[(min(a, b), max(a, b))] = float(order)

    def _feed_blocks(self, line: str, stripped: str) -> None:  # noqa: C901, PLR0912, PLR0915
        """The frequency and geometry block state machines. Both need their
        own flag checked on every line, so neither can sit behind a prefilter,
        but they share one strip() rather than computing it twice."""
        if _NUMFREQ_HEADER_RE.match(stripped):
            self._hessian_seen = set()
            self.state.orca.hessian_done, self.state.orca.hessian_total = 0, None
        else:
            m = _DISPLACEMENT_RE.search(line)
            if m:
                self._hessian_seen.add(int(m.group(1)))
                self.state.orca.hessian_done = len(self._hessian_seen)
                self.state.orca.hessian_total = int(m.group(2))
        if _FREQ_HEADER_RE.match(stripped):
            self._in_freq_block = True
            self._freq_imaginary = []
            self._freq_all = []
            self._freq_seen_line = False
            # A later Hessian replaces the earlier one's modes; a job whose
            # second Hessian has no NORMAL MODES must not keep the first's.
            self.state.modes = None
            self.state.normal_modes = None
            self.state.orca.hessian_done = None
            self.state.orca.hessian_total = None
            self._hessian_seen = set()
        elif self._in_freq_block:
            m = _FREQ_LINE_RE.match(line)
            if m:
                self._freq_seen_line = True
                self._freq_all.append(float(m.group(1)))
                if m.group(2):
                    self._freq_imaginary.append(float(m.group(1)))
            elif stripped == "":
                pass
            elif not self._freq_seen_line:
                # preamble between the header and the first numbered mode --
                # the closing "---" divider and the "Scaling factor for
                # frequencies = ..." line both land here. Only real table rows
                # (matched above) or a line seen AFTER at least one real row
                # should end the block.
                pass
            else:
                self._in_freq_block = False
                self.state.imaginary_freqs = self._freq_imaginary
                self.state.frequencies = self._freq_all
                self.state.freqs_final = self.state.cycle == 0 or self.state.opt_converged or self.state.opt_maxiter_reached
                self.state.freq_cycle = None if self.state.freqs_final else self.state.cycle

        if _GEOM_HEADER_RE.match(stripped):
            self._in_geom_block = True
            self._pending_atoms = []
        elif self._in_geom_block:
            m = _GEOM_ATOM_RE.match(line)
            if m:
                el, x, y, z = m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4))
                self._pending_atoms.append((el, x, y, z))
            elif stripped and set(stripped) == {"-"}:
                pass  # the header's dashed underline
            elif stripped == "":
                if self._pending_atoms:
                    # A multilayer job (QM/MM, QM/XTB, ONIOM) prints THREE of
                    # these identically-headed blocks per cycle: the full
                    # system first, then the QM-region-only subset (twice)
                    # while ORCA sets up the embedded calculation -- e.g. 140
                    # atoms, then 14, then 14 again, all under the same
                    # generic "CARTESIAN COORDINATES (ANGSTROEM)" header with
                    # no other marker distinguishing them. Keep the LARGEST
                    # block seen for this cycle: the full system is always a
                    # superset of any QM-region subset, so it is always the
                    # biggest, where the last block printed is the subset.
                    point = self.current_point()
                    if self._start_point is None:
                        self._start_point = point
                    if len(self._pending_atoms) > len(point.atoms):
                        self.state.atoms = self._pending_atoms
                        point.atoms = self._pending_atoms
                        if point is self._start_point:
                            self.state.start_atoms = self._pending_atoms
                self._in_geom_block = False
            else:
                self._in_geom_block = False

        if _NORMAL_MODES_HEADER_RE.match(stripped):
            self._in_modes_block = True
            self._modes_columns = []
            self._modes_values = {}
            self._modes_seen_row = False
            self._modes_imaginary = frozenset(
                i for i, f in enumerate(self.state.frequencies or []) if f < 0)
            self._modes_keep_all = bool(self.state.freqs_final)
            self._modes_all = {}
            self._modes_filled = {}
        elif self._in_modes_block:
            m = _MODE_COLUMNS_RE.match(stripped)
            if m:
                self._modes_columns = [int(tok) for tok in m.group(1).split()]
                self._modes_seen_row = False
            else:
                m = _MODE_ROW_RE.match(line)
                if m:
                    coord = int(m.group(1))
                    values = [float(tok) for tok in m.group(2).split()]
                    freqs = self.state.frequencies or []
                    n3 = len(freqs)
                    for mode_index, value in zip(self._modes_columns, values):
                        if mode_index in self._modes_imaginary:
                            self._modes_values.setdefault(mode_index, {})[coord] = value
                        if (self._modes_keep_all and coord < n3 and mode_index < n3
                                and freqs[mode_index] != 0.0):
                            if mode_index not in self._modes_all:
                                self._modes_all[mode_index] = array("d", bytes(8 * n3))
                                self._modes_filled[mode_index] = 0
                            self._modes_all[mode_index][coord] = value
                            self._modes_filled[mode_index] += 1
                    self._modes_seen_row = True
                elif not self._modes_seen_row:
                    pass                     # the block's own preamble
                else:
                    self._finish_modes()

    def _finish_modes(self) -> None:
        """Close the `NORMAL MODES` block and keep its imaginary modes.

        The imaginary modes go to `modes` as lists; when this block is the
        final Hessian's, EVERY mode with a non-zero frequency goes to
        `normal_modes` as packed arrays. The rows are incomplete until the
        blank line after them closes the block, so nothing partial is stored:
        a mode whose every coordinate has not been printed is dropped rather
        than kept half-read -- from both fields."""
        self._in_modes_block = False
        frequencies = self.state.frequencies or []
        coords = len(frequencies) // 3 if frequencies else 0
        modes = []
        for index in sorted(self._modes_values):
            row = self._modes_values[index]
            if coords and all(c in row for c in range(3 * coords)):
                modes.append(NormalMode(index=index, cm1=frequencies[index],
                                        vector=[row[c] for c in range(3 * coords)]))
        self.state.modes = modes or None
        normal = [
            NormalMode(index=i, cm1=frequencies[i], vector=self._modes_all[i])
            for i in sorted(self._modes_all)
            if coords and self._modes_filled[i] == 3 * coords
        ]
        self.state.normal_modes = normal or None
        self._modes_all = {}
        self._modes_filled = {}
        self._modes_columns = []
        self._modes_values = {}
        self._modes_seen_row = False

    def _finish_step(self) -> None:
        step = GeometryStep(cycle=self.state.cycle, scan_step=self.state.scan.step, neg_eig=self._pending_eig)
        self._pending_eig = None
        for label, (value, tol, conv) in self._pending_step.items():
            _rx, value_attr, tol_attr, conv_attr = _CONV_ITEMS[label]
            setattr(step, value_attr, value)
            setattr(step, tol_attr, tol)
            setattr(step, conv_attr, conv)
        self.state.convergence_history.append(step)
        self._pending_step = {}



    def reset_for_restart(self) -> None:
        """Drop the record's contents and this parser's in-block state,
        keeping the record's identity and the caller's fresh file
        bookkeeping. A re-run recreates job.out from scratch."""
        fresh = type(self)(state=type(self.state)(path=self.state.path,
                                                  stem=self.state.stem))
        for f in fields(self):
            if f.name != "state":
                setattr(self, f.name, getattr(fresh, f.name))
        self.state.reset_for_restart()

def update_job(parser: Parser) -> None:
    state = parser.state
    state.stopped_marker = (state.path / f"{state.stem}.stopped").is_file()
    out_path = state.log_path()
    if out_path is None:
        # A run with no log has nothing to read; `has_out` stays False and no
        # caller ever opens a path.
        state.has_out = False
        return
    try:
        st = out_path.stat()
    except OSError:
        state.has_out = False
        return
    state.has_out = True

    # A re-run recreates job.out from scratch -- the single most common thing
    # this tool watches somebody do. `offset` only ever grew, so the seek
    # landed past EOF and returned nothing forever after: the pane kept
    # showing the PREVIOUS run's cycle, geometry and (worst) its "crashed" or
    # "converged" status for the rest of the session, and never recovered as
    # the new run wrote output. A shrunk file catches a truncate-in-place; the
    # inode catches a rename-and-replace, which can land at a larger size.
    if st.st_size < state.offset or (state.inode is not None and st.st_ino != state.inode):
        parser.reset_for_restart()
        state.offset = 0
    state.inode = st.st_ino
    state.mtime = st.st_mtime

    if st.st_size == state.offset:
        return  # nothing appended -- the common case, so don't even open it

    read_appended(parser, out_path)


def read_appended(parser: Parser, out_path: Path,
                  chunk_bytes: int = READ_CHUNK_BYTES) -> None:
    """Feed everything appended since `state.offset`, in bounded chunks.

    Only complete lines are fed: a chunk is cut at its last newline and the
    remainder carried into the next read, and a line still being written at
    EOF is left for the next tick. Cutting at a newline is also what makes
    decoding a chunk on its own safe -- a UTF-8 multibyte sequence never
    contains the newline byte."""
    with open(out_path, "rb") as f:
        f.seek(parser.state.offset)
        carry = b""
        while True:
            block = f.read(chunk_bytes)
            if not block:
                return
            data = carry + block if carry else block
            last_nl = data.rfind(b"\n")
            if last_nl == -1:
                carry = data
                continue
            parser.feed_text(data[: last_nl + 1].decode("utf-8", errors="replace"))
            parser.state.offset += last_nl + 1
            carry = data[last_nl + 1 :]
