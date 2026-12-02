"""`chemchi derive`: write a new job from one of a job's geometries.
Everything about this command lives here.

Its handler is three steps in order: `_read_*` turns the flags into a plain
request, `_work_*` writes the job (the CREST branch has its own pair), and the
result is built from those plain values."""
from __future__ import annotations

import argparse

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...core import bondset, cresttoml, draft, paths, pot_records, runner, selection
from ...core import commandjob
from ...core.describe import CREST_PROTOMERS, crest_runtype
from ...core.draft import Resources, exponent_text
from ...core.geometry import FileGeometry, measure, read_xyz, read_xyz_frames
from ...core.job import Job
from ...core.parser import GeometryPoint
from ...core.report import describe_point
from ...core.resolve import ResolveError
from ...core.status import PROGRAM_NAMES
from ...core.parser import Program
from ._shared import (Kind, Command, Common, Result, UsageError, draft_exit, draft_loader, load_job, orca_only, refuse_if_running, rerun_hint, root_environment, seed_hessian, confirm, draft_target, geometry_address, job_argument, no_focus, output, read_address, read_common, replace_target, written_run_types)
from ...core.points import Address, point_doc, requested_point

NAME = "derive"
HELP = "write a new job from one of a job's geometries, optionally with new keywords"
EXAMPLE = "chemchi derive opt/ts --keywords '! B97-3c Opt' --draft opt/ts_step2"
# The MD temperature a CREST job writes when none is given; crest.md states it.
MD_TEMP_DEFAULT = 298.15


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    out = p.add_mutually_exclusive_group(required=True)
    # `--replace` before `--draft`: the group has to stay contiguous in the
    # parser's action list for argparse to render it as one exclusive group,
    # and `--note` -- which `draft_target` adds to the parser, not the group,
    # because a note is not another way to write the job -- follows both.
    replace_target(out, noun="seed")
    draft_target(out, note_on=p)
    confirm(p)
    p.add_argument("--crest", choices=cresttoml.RUNTYPES_WRITTEN,
                   help="write a CREST input file (job.toml) instead of an ORCA job: "
                        "the CREST runtype")
    p.add_argument("--hold", metavar="SPEC",
                   help="with --crest: hold these atoms' shape with a $constrain block "
                        "(ORCA 0-based ranges)")
    p.add_argument("--hold-force", type=float, metavar="K",
                   help="the $constrain force constant, Eh/bohr² "
                        f"(default: {draft.HOLD_FORCE_DEFAULT})")
    p.add_argument("--method", choices=("gfn2", "gfn1", "gfn0", "gfnff", "orca"),
                   help="with --crest: the GFN method, or orca for a level that calls ORCA, "
                        "as the person chooses (required)")
    p.add_argument("--solvent", metavar="NAME",
                   help="with --crest: ALPB implicit solvent, e.g. water; omit for none")
    p.add_argument("--threads", type=int, metavar="N",
                   help="with --crest: CREST's threads (default: this machine's CPUs)")
    p.add_argument("--charge", type=int, metavar="C",
                   help="with --crest: override the source's charge")
    p.add_argument("--mult", type=int, metavar="M",
                   help="with --crest: override the source's multiplicity")
    p.add_argument("--md-length", type=float, metavar="PS",
                   help="with --crest dynamics: the simulation length in ps (required)")
    p.add_argument("--md-temp", type=float, metavar="K",
                   help="with --crest dynamics: the temperature in K "
                        f"(default: {MD_TEMP_DEFAULT})")
    p.add_argument("--md-method", choices=("gfn2", "gfn1", "gfn0", "gfnff"),
                   help="with --crest imtd-gc, nci-mtd or entropy: the GFN method the "
                        "dynamics runs at, as a second level; the ensemble optimisation "
                        "stays at --method")
    p.add_argument("--quick-mode", choices=("quick", "squick", "mquick"),
                   help="with --crest imtd-gc: a bounded search, passed to CREST as "
                        "--quick, --squick or --mquick and recorded in job.toml")
    p.add_argument("--orca-cmd", metavar="PATH",
                   help="with --method orca: the ORCA binary "
                        "(default: $CHEMCHI_ORCA, or the env file, else orca on PATH)")
    p.add_argument("--orca-input", metavar="LINE",
                   help="with --method orca: the ORCA ! line, written to "
                        "job.orcatemplate; put PALn and CPCM(...) on it")
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the source's ! lines with this one (e.g. \"! B97-3c Freq\"); "
                        "omit to keep the source's")
    p.add_argument("--cores", type=int, metavar="N",
                   help="run on N processes: replaces the input's PALn keyword and "
                        "%%pal block with %%pal nprocs N end")
    p.add_argument("--maxcore", type=int, metavar="MB",
                   help="memory per process in MB: replaces the input's %%maxcore")
    p.add_argument("--stability", action="store_true",
                   help="run ORCA's SCF stability analysis, restarting UHF/UKS when it "
                        "finds an instability (STABPerform and STABRestartUHFifUnstable "
                        "in %%scf)")
    p.add_argument("--like", metavar="JOB",
                   help="take the new job's input from JOB, a job of the same system "
                        "(e.g. a multilayer one), and its geometry from the source")
    p.add_argument("--inhess", metavar="JOB",
                   help="read JOB's <stem>.hess as the initial Hessian (inhess Read); "
                        "replaces the input's Calc_Hess and inhess lines")
    scan = p.add_mutually_exclusive_group()
    scan.add_argument("--scan-distance", nargs=4, metavar=("I", "J", "END", "N"),
                      help="write a relaxed scan of the distance I-J from the geometry's value "
                           "(or --scan-from) to END angstrom, N points with both ends; removes "
                           "Calc_Hess and Recalc_Hess")
    scan.add_argument("--scan-angle", nargs=5, metavar=("A", "B", "C", "END", "N"),
                      help="the same for the angle A-B-C, END in degrees")
    scan.add_argument("--scan-dihedral", nargs=6, metavar=("A", "B", "C", "D", "END", "N"),
                      help="the same for the dihedral A-B-C-D, END in degrees")
    p.add_argument("--scan-from", type=float, metavar="VALUE",
                   help="with a --scan-*: the start value (default: the value in the chosen "
                        "geometry)")
    p.add_argument("--neb-ts", metavar="PRODUCT",
                   help="write an NEB-TS job from the source to PRODUCT, a job of the same "
                        "system: PRODUCT's latest geometry is written beside the draft as "
                        "product.xyz and the input gets a %%neb block naming it")
    p.add_argument("--neb-images", type=int, metavar="N",
                   help="with --neb-ts: the path's image count, written as NImages")
    p.add_argument("--neb-ts-guess", metavar="FILE",
                   help="with --neb-ts: an .xyz of the same system as the TS guess; its "
                        "first record is copied beside the draft as tsguess.xyz and named "
                        "on the %%neb block's TS line")
    _add_irc_arguments(p)
    p.add_argument("--single-point", action="store_true",
                   help="write a single point: drop the source's %%geom, %%irc and %%neb "
                        "blocks, keeping the multilayer layer and the charge/multiplicity")
    p.add_argument("--constrain", nargs=3, action="append",
                   metavar=("I", "J", "VALUE"),
                   help="constrain the distance I-J to VALUE angstrom, written as a "
                        "%%geom Constraints line; repeatable")
    p.add_argument("--from-set", metavar="SET",
                   help="constrain from a Bond-change set: a step's step.json (its "
                        "Candidate resolved onto this geometry) or an encounter complex's "
                        "resolved set file. --stage aligned holds each forming bond "
                        "between the partners at its covalent sum + 1.2 A, --stage target "
                        "each formed bond at its sum and each broken bond at 1.6 x it")
    p.add_argument("--candidate", type=int, metavar="N",
                   help="with --from-set step.json: Candidate N (needed when the step "
                        "holds more than one)")
    p.add_argument("--stage", choices=("aligned", "target"),
                   help="with --from-set: which stage of the chain to constrain for")
    p.add_argument("--push", metavar="K/N",
                   help="with --stage: write step K of N toward the stage, every "
                        "bond it holds at start + (target - start) x K/N")
    p.add_argument("--push-hold", nargs=2, action="append", metavar=("I", "J"),
                   help="with --push: also hold the pair I-J, outside the set, at its "
                        "length in the geometry the step starts from; repeatable")
    p.add_argument("--push-start", metavar="JOB",
                   help="with --push: the job whose geometry each start is measured "
                        "in (the optimised EC toward the Aligned EC, S toward the Target)")
    qm = p.add_mutually_exclusive_group()
    qm.add_argument("--qm-atoms", metavar="SPEC",
                    help="set the input's QMAtoms to these atoms")
    qm.add_argument("--add-qm", metavar="SPEC",
                    help="add these atoms to QMAtoms")
    qm.add_argument("--remove-qm", metavar="SPEC",
                    help="remove these atoms from QMAtoms (in QM/XTB: put them in the "
                         "xtb layer)")
    no_focus(p)
    geometry_address(p)
    output(p, lines=False)


def _add_irc_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--irc", action="store_true",
                   help="write an %%irc block: an IRC that runs --irc-steps steps each "
                        "direction from the source's Hessian")
    p.add_argument("--irc-steps", type=int, metavar="N",
                   help="with --irc: the steps each direction (default: 1)")
    p.add_argument("--irc-step-size", type=float, metavar="X",
                   help="with --irc: the initial displacement, ORCA's DE_Init_Displ "
                        "(default: 0.1)")
    p.add_argument("--irc-tol-maxg", type=float, metavar="X",
                   help="with --irc: the largest gradient component that counts as "
                        "converged, ORCA's TolMaxG (default: ORCA's)")
    p.add_argument("--irc-tol-rmsg", type=float, metavar="X",
                   help="with --irc: the RMS gradient that counts as converged, "
                        "ORCA's TolRMSG (default: ORCA's)")


@dataclass
class DeriveOrcaRequest:
    """`derive`'s ORCA draft: the point, the template and everything the
    written input and its checks need."""
    job: Job
    loader: Callable[[str], Job]
    point: GeometryPoint | FileGeometry
    template: Job
    inhess: Path | None
    inhess_doc: str | None
    keywords: str | None
    single_point: bool
    irc: tuple | None
    irc_doc: dict | None
    irc_lines: list
    scan: dict | None
    scan_tuple: tuple | None
    scan_lines: list
    neb: tuple | None
    neb_doc: dict | None
    neb_lines: list
    neb_warnings: list
    constraints: list | None
    constraint_lines: list
    after: frozenset[int] | set | None
    qm_doc: dict | None
    qm_lines: list
    docker: tuple | None
    draft: str | None
    replace: bool
    no_focus: bool
    yes: bool
    source_text: str | None
    own_note: str | None
    whole_system: bool = True
    resources: Resources | None = None


@dataclass
class DeriveCrestRequest:
    """`derive --crest`: the point and the CREST run's own settings."""
    job: Job
    loader: Callable[[str], Job]
    point: GeometryPoint | FileGeometry
    rt: str
    method: str
    solvent: str | None
    charge: int
    mult: int
    hold: frozenset | None
    force: float
    threads: int
    md_length: float | None
    md_temp: float
    orca_cmd: str | None
    orca_template: str | None
    md_method: str | None
    quick_mode: str | None
    draft: str
    no_focus: bool


@dataclass
class DeriveAnswer:
    """`derive`'s answer: the draft's document, its text lines and the check
    findings the exit code comes from."""
    doc: dict
    lines: list
    findings: object


# The three scan flags `derive` writes: (dest, ORCA's letter, atoms it takes).
SCAN_KINDS = (("scan_distance", "B", 2), ("scan_angle", "A", 3), ("scan_dihedral", "D", 4))


def _crest_protomer_delta(job: Job, point: GeometryPoint | FileGeometry) -> int:
    """Charge shift (`+1` for protonate, `-1` for deprotonate, else `0`) when
    `point` comes from a CREST protomer job's output ensemble."""
    rt = crest_runtype(job)
    if rt not in CREST_PROTOMERS:
        return 0
    source = getattr(point, "source", None)
    if source in ("protonated.xyz", "deprotonated.xyz"):
        return CREST_PROTOMERS[rt]
    return 0


def _scan_spec(args, point):
    """The scan `derive` writes as {"kind", "letter", "atoms", "start",
    "end", "steps"}, or None. The start is --scan-from, else the coordinate's
    value in the chosen geometry (measured). Every refusal is before anything
    is written."""
    found = next((k for k in SCAN_KINDS if getattr(args, k[0]) is not None), None)
    if found is None:
        if args.scan_from is not None:
            raise UsageError("--scan-from works with --scan-distance, --scan-angle or "
                             "--scan-dihedral")
        return None
    dest, letter, natoms = found
    flag = "--" + dest.replace("_", "-")
    values = list(getattr(args, dest))
    try:
        atoms = [int(v) for v in values[:natoms]]
        end, steps = float(values[natoms]), int(values[natoms + 1])
    except ValueError:
        raise UsageError(f"{flag}: the atoms and N are whole numbers, END a number") from None
    n = len(point.atoms)
    for a in atoms:
        if not 0 <= a < n:
            raise UsageError(f"atom {a} is out of range: the geometry has {n} atoms (0-{n - 1})")
    if len(set(atoms)) != len(atoms):
        raise UsageError(f"{flag}: an atom is named twice")
    if steps < 2:
        raise UsageError("a scan needs N of at least 2: N counts the points, both ends included")
    start = float(args.scan_from) if args.scan_from is not None else measure(point.atoms, atoms)[1]
    kind = {2: "distance", 3: "angle", 4: "dihedral"}[natoms]
    return {"kind": kind, "letter": letter, "atoms": atoms, "start": start,
            "end": end, "steps": steps}


def _scan_needs_an_optimizer(keywords: str | None, template) -> None:
    """Refuse a scan whose written `!` line runs no optimizer: ORCA reads
    `%geom Scan` only in an optimization, so a scan derived from a frequency
    job without --keywords would not scan."""
    from ...core.orca_input import OPTIMIZER_RUN_TYPES

    if not written_run_types(keywords, template) & OPTIMIZER_RUN_TYPES:
        raise UsageError("a relaxed scan needs an optimization on the ! line (Opt, TightOpt, "
                         "OptTS, ...): pass --keywords with one")


# The guest file an ORCA input's `%DOCKER` block names: `GUEST "guest.xyz"`,
# quoted or bare.
_DOCKER_GUEST_FILE_RE = re.compile(r'(?:^|[ \t])GUEST[ \t]+(?:"([^"\n]+)"|(\S+))',
                                   re.IGNORECASE | re.MULTILINE)
# A guest structure's comment line: its charge and multiplicity are its first
# two integers (`-1 1`), which is what ORCA reads. A line that does not begin
# with two is ORCA's default, 0.
_GUEST_COMMENT_CM_RE = re.compile(r"^\s*(-?\d+)\s+(-?\d+)(?:\s|$)")


def _guest_file_charge(job, text: str, guest: int) -> int:
    """The charge the guest file's comment line carries for structure `guest`
    (1 is the first): the first of its two leading integers, or 0 when the
    line does not begin with two, the structure is not in the file, or the
    file cannot be read -- ORCA's own default."""
    m = _DOCKER_GUEST_FILE_RE.search(text)
    if m is None:
        return 0
    frames = read_xyz_frames(job.state.path / (m.group(1) or m.group(2)))
    if not 1 <= guest <= len(frames):
        return 0
    cm = _GUEST_COMMENT_CM_RE.match(frames[guest - 1][0])
    return 0 if cm is None else int(cm.group(1))


def _docker_complex_qm(job, point) -> tuple | None:
    """The docked complex's `(charge, mult, assumed)` for a geometry `derive`
    takes from the job's DOCKER result -- a pose, a guest's point or the docked
    complex -- or None when the geometry is not the result's, the input has no
    `%DOCKER` block, or the source's own charge is not known.

    The charge and multiplicity are the `Final charge and multiplicity` line
    ORCA printed for the guest the point came from. An output without one
    leaves the charge as the host's plus the guest file's comment-line charge
    for that structure, with the host's multiplicity, and `assumed` says the
    multiplicity was assumed."""
    state = job.state
    if state.program != Program.ORCA or job.input is None:
        return None
    guest = paths.docker_guest_of(job, point)
    if guest is None:
        return None
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        return None
    if re.search(r"^[ \t]*%DOCKER\b", text, re.IGNORECASE | re.MULTILINE) is None:
        return None
    pair = paths.docker_guest_charge(state, guest)
    if pair is not None:
        return pair[0], pair[1], False
    charge, mult = job.charge_and_mult()
    if charge is None or mult is None:
        return None
    return charge + _guest_file_charge(job, text, guest), mult, True


def _neb_ends_match(reactant, atoms, end_job, end_atoms) -> None:
    """Refuse an NEB end that is not the reactant's own system (the same
    rule `--like` applies): a different atom count, or an element at an index
    the reactant has another element at. The message names the first such
    atom, so a scrambled path is caught before ORCA is given it."""
    head = f"--neb-ts {end_job.label}"
    if len(end_atoms) != len(atoms):
        raise UsageError(f"{head}: its geometry has {len(end_atoms)} atoms and the "
                         f"reactant {reactant.label} has {len(atoms)}: an NEB-TS runs "
                         "between two geometries of the same system")
    for i, (there, here) in enumerate(zip(end_atoms, atoms)):
        if there[0] != here[0]:
            raise UsageError(f"{head}: atom {i} is {there[0]} there and {here[0]} in the "
                             "reactant: an NEB-TS needs the end's atoms in the "
                             "reactant's order")


def _end_is_relaxed(member) -> bool:
    """Whether an NEB end's job holds an optimised geometry: an ORCA or
    xtb job whose optimisation converged, or a CREST run that finished, whose
    conformers CREST optimised. Anything else -- a single point, a scan step,
    an optimisation that hit MaxIter, a killed run -- is what ORCA's own
    pre-optimisation of the ends is for."""
    if member.state.program == Program.CREST:
        return member.state.normal_completion
    return member.state.opt_converged


def _neb_guess(path: str, job, atoms) -> list:
    """The `--neb-ts-guess FILE` request: the first record of an `.xyz` file,
    which must be the reactant's own system in its atom order, since the
    product is already checked against the reactant. Every refusal is before
    anything is written; a mismatch names the counts, or the first atom that
    differs."""
    file = Path(path).expanduser()
    if file.suffix.lower() != ".xyz":
        raise UsageError(f"--neb-ts-guess {path}: the TS guess must be an .xyz file")
    guess = read_xyz(file)
    if guess is None:
        raise UsageError(f"--neb-ts-guess {path}: the file does not exist or is not "
                         "an XYZ file")
    if len(guess) != len(atoms):
        raise UsageError(f"--neb-ts-guess {path}: the guess has {len(guess)} atoms and "
                         f"the reactant {job.label} has {len(atoms)}: an NEB-TS runs "
                         "between geometries of the same system")
    for i, (there, here) in enumerate(zip(guess, atoms)):
        if there[0] != here[0]:
            raise UsageError(f"--neb-ts-guess {path}: atom {i} is {there[0]} there and "
                             f"{here[0]} in the reactant: an NEB-TS needs the guess's "
                             "atoms in the reactant's order")
    return guess


def _neb_end(job, point, end_job, written_keywords, stem: str,  # noqa: PLR0913
             images: int | None = None, guess_atoms=None) -> tuple:
    """The `--neb-ts PRODUCT` request: the end geometry to write beside
    the draft, its file name and comment, and the document, the text line and
    the warnings it earns. `product.xyz` is the name the written `%neb` block
    gives, so the draft's `stem` -- the input it is written from, the
    reactant's or a `--like` template's -- must not be `product`. The ends
    are warned about, not refused, when their job is not a converged
    optimisation: ORCA's own pre-optimisation of them is the person's choice
    to add. `images` writes the path's `NImages`, and `guess_atoms` is
    written beside the draft as `tsguess.xyz`, which the block's `TS` line
    names; None leaves each out."""
    if not draft.asks_for(written_keywords, "NEB"):
        raise UsageError("an NEB-TS job needs NEB on the ! line: "
                         "pass --keywords with one")
    end_point = requested_point(end_job)
    _neb_ends_match(job, point.atoms, end_job, end_point.atoms)
    end_name = "product.xyz"
    if f"{stem}.xyz" == end_name:
        raise UsageError(f"--neb-ts: the draft's own geometry, {stem}.xyz, would be "
                         f"{end_name} too: rename the input it is written from")
    doc = {"end_file": end_name, "job": end_job.label}
    lines = [f"NEB-TS     ends at {end_name}, the latest geometry of {end_job.label}"]
    asked = []
    if images is not None:
        asked.append(f"{images} images")
    if guess_atoms is not None:
        asked.append(f"TS guess {draft.TS_GUESS_NAME}")
    if asked:
        lines.append("NEB-TS     " + ", ".join(asked))
    warnings = [f"the NEB's {which} {member.label} is not a converged optimisation: "
                "an NEB-TS runs between two relaxed minima"
                for which, member in (("reactant", job), ("product", end_job))
                if not _end_is_relaxed(member)]
    return ((end_point.atoms, end_name,
             f"{end_job.label} · {describe_point(end_point) or 'latest'} · the NEB end",
             images, guess_atoms),
            doc, lines, warnings)


def _same_system(template, job, atoms, source_qm=None) -> None:
    """Refuse a `--like` template that is not the same system as the source:
    the template's size, element order and total charge and
    multiplicity must match the source geometry's. `source_qm` is the
    geometry's own charge and multiplicity where that differs from the
    source input's -- a docked complex's."""
    head = f"--like {template.label}"
    n = template.system_atoms()
    if n is None:
        raise UsageError(f"{head}: its system's size is not known")
    if n != len(atoms):
        raise UsageError(f"{head}: its system has {n} atoms and the geometry {len(atoms)}: "
                         "--like takes the input of a job of the same system")
    try:
        own = requested_point(template).atoms
    except UsageError:
        own = None
    if own is not None and len(own) == len(atoms):
        for i, (there, here) in enumerate(zip(own, atoms)):
            if there[0] != here[0]:
                raise UsageError(f"{head}: atom {i} is {there[0]} there and {here[0]} here: "
                                 "--like takes the input of a job of the same system")
    tc, tm = template.charge_and_mult()
    sc, sm = job.charge_and_mult() if source_qm is None else source_qm
    if None not in (tc, tm, sc, sm) and (tc, tm) != (sc, sm):
        raise UsageError(f"{head}: its total charge and multiplicity are {tc} {tm} "
                         f"and the source's {sc} {sm}")


def _constrained_atom(number: str, geometry: int) -> int:
    """One `--constrain` atom number, refused when it is not one."""
    try:
        value = int(number)
    except ValueError:
        raise UsageError(f"--constrain: {number!r} is not an atom number: "
                         "give 0-based atoms") from None
    if not 0 <= value < geometry:
        raise UsageError(f"--constrain: atom {value} is outside the geometry: "
                         f"it has {geometry} atoms")
    return value


def _push_fraction(text: str) -> tuple:
    """`--push K/N` as two integers: K the step, N the count. Each refusal is
    its own, so a wrong line names what is wrong."""
    parts = text.split("/")
    if len(parts) != 2:
        raise UsageError(f"--push takes K/N, two integers: got {text!r}")
    try:
        step, count = int(parts[0]), int(parts[1])
    except ValueError:
        raise UsageError(f"--push takes K/N, two integers: got {text!r}") from None
    if count < 1:
        raise UsageError(f"--push: N counts the steps and must be at least 1: got {text!r}")
    if not 1 <= step <= count:
        raise UsageError(f"--push: K must be in 1..{count}: got {text!r}")
    return step, count


def _check_push_flags(args) -> tuple | None:
    """The `(K, N)` `--push` asks for, or None when it asks for no step. Every
    refusal comes before any job is read or written."""
    if args.push is None:
        if args.push_start is not None:
            raise UsageError("--push-start works with --push: it names the push's start")
        if args.push_hold is not None:
            raise UsageError("--push-hold works with --push: it holds a pair at its "
                             "length in the push's start")
        return None
    if args.push_start is None:
        raise UsageError("--push needs --push-start: the job whose geometry the "
                         "push starts from")
    if args.from_set is None or args.stage is None:
        raise UsageError("--push needs --from-set and --stage: a push step walks "
                         "the resolved set's bonds toward their stage's targets")
    for given, name in ((args.scan_distance is not None or args.scan_angle is not None
                         or args.scan_dihedral is not None or args.scan_from is not None,
                         "a --scan-*"),
                        (args.irc, "--irc"),
                        (args.neb_ts is not None, "--neb-ts"),
                        (args.single_point, "--single-point"),
                        (args.constrain is not None, "--constrain")):
        if given:
            raise UsageError("a push step is its own job: --push does not combine "
                             f"with {name}")
    return _push_fraction(args.push)


def _push_start(opts: Common, elements: list, argument: str):
    """The start job's geometry, refused unless its element list is the
    resolved set's EC, `elements`, in the EC's own order: the push measures
    its starts there. The partners' order is not the EC's when a docking
    lists B first."""
    try:
        job = load_job(opts, argument)
    except ResolveError as exc:
        raise UsageError(f"--push-start {argument}: {exc}") from None
    point = requested_point(job, Address())
    there = [atom[0] for atom in point.atoms]
    if len(there) != len(elements):
        raise UsageError(f"--push-start {argument} has {len(there)} atoms: the set's "
                         f"encounter complex has {len(elements)}")
    for index, (one, other) in enumerate(zip(there, elements)):
        if one != other:
            raise UsageError(f"--push-start {argument}, whose atom {index} is {one}: "
                             f"the set's encounter complex has {other} there")
    return point


def _push_constraints(args, opts: Common, atoms: list, document: bondset.BondSet,  # noqa: PLR0913
                      target: list, step: int, count: int) -> list:
    """The push step's rows: each bond the stage holds at
    `start + (target - start) x K/N`, its start measured in `--push-start`.
    A broken bond that starts past its target is held at its start: the push
    never shortens a bond the set breaks. The aligned stage holds only the
    formed bonds between the partners, so a row is told broken by its pair."""
    elements = [atom[0] for atom in atoms]
    start = _push_start(opts, elements, args.push_start)
    resolved = document.resolved
    if resolved is None:  # `_constraints_from_flags` refused an unresolved set
        raise UsageError("the set is not resolved")
    broken = {tuple(pair) for change, pair in zip(document.changes,
                                                  resolved["changes"])
              if change["kind"] == "broken"}
    rows = []
    for i, j, length in target:
        measured = measure(start.atoms, (i, j))[1]
        if (i, j) in broken:
            length = max(length, measured)
        rows.append((i, j, measured + (length - measured) * step / count))
    for i, j in _held_pairs(args, elements, {tuple(sorted((i, j))) for i, j, _ in target}):
        rows.append((i, j, measure(atoms, (i, j))[1]))
    return rows


def _held_pairs(args, elements: list, planned: set) -> list:
    """`--push-hold`'s pairs as `(i, j)` with i < j: each two atoms of the EC,
    neither a pair the stage already holds. A push step that formed or broke
    a bond outside the set is redone from the step before with that pair held
    where that step has it: the last geometry in which the pair was not yet
    changed, so the hold blocks the bond without pulling against the set."""
    pairs = []
    for first, second in args.push_hold or []:
        try:
            i, j = sorted((int(first), int(second)))
        except ValueError:
            raise UsageError(f"--push-hold takes two atom numbers: got {first} {second}") from None
        if i == j or i < 0 or j >= len(elements):
            raise UsageError(f"--push-hold {first} {second}: two different atoms of the "
                             f"{len(elements)} the EC has, numbered from 0")
        if (i, j) in planned:
            raise UsageError(f"--push-hold {first} {second} is a bond of the set: the push "
                             "already holds it")
        pairs.append((i, j))
    return pairs


def _constraints_from_flags(args, opts: Common, atoms: list) -> list | None:  # noqa: C901, PLR0912
    """The `%geom` Constraints group the flags ask for, as `(i, j, value)`
    triples, or None. Every refusal comes before a directory is made."""
    push = _check_push_flags(args)
    if args.stage is not None and args.from_set is None:
        raise UsageError("--stage works with --from-set")
    if args.candidate is not None and args.from_set is None:
        raise UsageError("--candidate names a Candidate of --from-set's step")
    if args.constrain is None and args.from_set is None:
        return None
    if args.constrain is not None and args.from_set is not None:
        raise UsageError("--constrain and --from-set both write the Constraints group: "
                         "use one")
    if args.replace:
        raise UsageError("--constrain and --from-set write a new draft: use --draft, "
                         "not --replace")
    for given, name in ((args.scan_distance is not None or args.scan_angle is not None
                         or args.scan_dihedral is not None or args.scan_from is not None,
                         "a --scan-*"),
                        (args.irc, "--irc"),
                        (args.neb_ts is not None, "--neb-ts"),
                        (args.single_point, "--single-point")):
        if given:
            raise UsageError("a constrained optimisation is its own job: --constrain and "
                             f"--from-set do not combine with {name}")
    if args.constrain is not None:
        rows = []
        for first, second, value in args.constrain:
            i = _constrained_atom(first, len(atoms))
            j = _constrained_atom(second, len(atoms))
            if i == j:
                raise UsageError(f"--constrain: I and J are both atom {i}: "
                                 "a distance needs two atoms")
            try:
                goal = float(value)
            except ValueError:
                goal = None
            if goal is None or not math.isfinite(goal) or goal <= 0:
                raise UsageError(f"--constrain: the value must be a positive number of "
                                 f"angstrom, got {value!r}")
            rows.append((i, j, goal))
        return rows
    if args.stage is None:
        raise UsageError("--from-set needs --stage: aligned or target")
    try:
        document = pot_records.read_named_set(args.from_set, args.candidate)
    except bondset.SetFileError as exc:
        raise UsageError(str(exc)) from None
    if _names_a_step(args.from_set):
        document = _resolved_here(args, document, atoms)
    elif document.resolved is None:
        raise UsageError(f"{args.from_set} is a partner set: resolve it with "
                         "`pot propose --resolve` first")
    else:
        _resolved_is_the_source(opts, document, atoms)
    elements = [atom[0] for atom in atoms]
    target = bondset.constraints(document, args.stage, elements)
    if push is None:
        return target
    return _push_constraints(args, opts, atoms, document, target, *push)


def _names_a_step(argument: str) -> bool:
    """Whether a `--from-set` argument names a step: its folder or its
    document, whose Candidates are on the partners' own atoms."""
    path = Path(argument)
    return path.is_dir() or pot_records.is_step_document(path)


def _resolved_here(args, document: bondset.BondSet, atoms: list) -> bondset.BondSet:
    """A step's Candidate resolved onto the geometry `derive` writes, by the
    symmetry choice `pot propose --resolve` makes: that geometry is the
    encounter complex."""
    from ...core import pool
    from ...core.geometry import bonds

    found = pool.resolve(document, atoms, bonds(atoms))
    if found is None:
        raise UsageError(f"{args.job}: this geometry is not the partners' encounter "
                         f"complex, so {args.from_set}'s Candidate cannot be resolved "
                         "onto it")
    copy = document.as_dict()
    copy["resolved"] = {"job": args.job,
                        "changes": [list(pair) for pair in found.changes]}
    return bondset.as_set(copy)


def _resolved_is_the_source(opts: Common, document: bondset.BondSet, atoms: list) -> None:
    """Refuse a resolved set whose encounter complex is not the geometry
    `derive` is writing: the two must be the same atoms in the same order."""
    resolved = document.resolved
    if resolved is None:  # `_constraints_from_flags` refused an unresolved set
        raise UsageError("the set is not resolved")
    argument = resolved["job"]
    try:
        job = load_job(opts, argument)
    except ResolveError as exc:
        raise UsageError(f"the set is resolved to {argument}: {exc}") from None
    there = requested_point(job, Address()).atoms
    if len(there) != len(atoms):
        raise UsageError(f"the set is resolved to {argument}, which has {len(there)} "
                         f"atoms: this geometry has {len(atoms)}")
    for index, (one, other) in enumerate(zip(there, atoms)):
        if one[0] != other[0]:
            raise UsageError(f"the set is resolved to {argument}, whose atom {index} is "
                             f"{one[0]}: atom {index} here is {other[0]}")


def _read_orca(args, opts: Common, job, loader) -> DeriveOrcaRequest:  # noqa: C901, PLR0912, PLR0915
    """Step one for an ORCA job: read and validate the flags into plain values.
    A CREST or xtb source has no ORCA input, so it gives the geometry and the
    charge and multiplicity only and the `!` line must come from `--keywords`
    or an ORCA template's `--like`."""
    crest_only = (args.method is not None or args.solvent is not None
                  or args.threads is not None or args.charge is not None
                  or args.mult is not None or args.md_length is not None
                  or args.md_temp is not None or args.orca_cmd is not None
                  or args.orca_input is not None)
    if args.hold is not None or args.hold_force is not None:
        raise UsageError("--hold works with --crest")
    if args.md_method is not None:
        raise UsageError("--md-method works with --crest imtd-gc, nci-mtd or entropy")
    if args.quick_mode is not None:
        raise UsageError("--quick-mode works with --crest imtd-gc")
    if crest_only:
        raise UsageError("--method, --solvent, --threads, --charge, --mult, "
                         "--md-length, --md-temp and the --orca options work with --crest")
    if not args.irc and any(value is not None for value in (
            args.irc_steps, args.irc_step_size, args.irc_tol_maxg, args.irc_tol_rmsg)):
        raise UsageError("--irc-steps, --irc-step-size, --irc-tol-maxg and "
                         "--irc-tol-rmsg work with --irc")
    if args.note is not None and args.replace:
        raise UsageError("--note goes with --draft: a replaced seed keeps its own Note")
    if job.state.program != Program.ORCA:
        # A CREST or xtb job has no ORCA input to copy: all it can give is its
        # geometry and its charge and multiplicity, so the written input's `!`
        # line comes from --keywords, or from an ORCA template via --like.
        if args.replace:
            raise UsageError("--replace rewrites the source's own ORCA input, and "
                             f"{job.label} is a {PROGRAM_NAMES[job.state.program]} job")
        if args.keywords is None and args.like is None:
            raise UsageError(
                f"{job.label} is a {PROGRAM_NAMES[job.state.program]} job: deriving an "
                "ORCA job from it needs --keywords for the ! line, or --like an ORCA "
                "job of the same system")
    inhess = None
    inhess_doc = None
    if args.inhess:
        inhess, inhess_doc = seed_hessian(opts, args.inhess)
    point = requested_point(job, read_address(args))
    constraints = _constraints_from_flags(args, opts, point.atoms)
    constraint_lines = [] if constraints is None else [
        f"constraints {len(constraints)}: "
        + ", ".join(f"{i}-{j} {value:.3f} A" for i, j, value in constraints)]
    docker = _docker_complex_qm(job, point)
    template = job
    if args.like is not None:
        if args.replace:
            raise UsageError("--like writes a new job: use it with --draft, not --replace")
        try:
            template = load_job(opts, args.like)
        except ResolveError as exc:
            raise UsageError(str(exc)) from None
        orca_only(template, "derive --like")
        _same_system(template, job, point.atoms,
                     None if docker is None else docker[:2])
    source_text = None
    protomer_delta = _crest_protomer_delta(job, point)
    if template is job and job.state.program != Program.ORCA:
        charge = job.input.charge if job.input is not None else None
        mult = job.input.mult if job.input is not None else None
        if charge is None or mult is None:
            raise UsageError("the source's charge and multiplicity are not known: "
                             "use --like an ORCA job whose * xyz line carries them")
        charge += protomer_delta
        line = (args.keywords or "").strip().lstrip("!").strip()
        source_text = (f"! {line}\n"
                       f"* xyzfile {charge} {mult} {job.state.stem}.xyz\n")

    def base_input_text() -> str:
        """The text the draft is built from: the source's own input, or the
        minimal one written for a CREST/xtb source -- its ! line and the `*`
        line whose geometry `write_draft` replaces."""
        if source_text is not None:
            return source_text
        return template.inp_path.read_text(errors="replace")

    neb = None
    neb_doc = None
    neb_lines: list[str] = []
    neb_warnings: list[str] = []
    if args.neb_ts is not None:
        # An NEB-TS is its own kind of path job, and needs the whole
        # input to itself. Every refusal comes before a directory exists.
        if args.replace:
            raise UsageError("--neb-ts writes a new job: use it with --draft, not --replace")
        if args.single_point:
            raise UsageError("--neb-ts and --single-point do not combine")
        if args.irc:
            raise UsageError("--neb-ts and --irc both write a path job: use one")
        if (args.scan_distance is not None or args.scan_angle is not None
                or args.scan_dihedral is not None or args.scan_from is not None):
            raise UsageError("--neb-ts and a --scan-* do not combine")
        written_keywords = (args.keywords if args.keywords is not None
                            else draft.keyword_line(base_input_text()))
        try:
            end_job = load_job(opts, args.neb_ts)
        except ResolveError as exc:
            raise UsageError(str(exc)) from None
        if args.neb_images is not None and args.neb_images < 1:
            raise UsageError(f"--neb-images must be 1 or more, got {args.neb_images}")
        guess_atoms = None
        if args.neb_ts_guess is not None:
            guess_atoms = _neb_guess(args.neb_ts_guess, job, point.atoms)
            if template.inp_path.stem + ".xyz" == draft.TS_GUESS_NAME:
                raise UsageError(
                    f"--neb-ts-guess: the draft's own geometry, "
                    f"{template.inp_path.stem}.xyz, would be {draft.TS_GUESS_NAME} too: "
                    "rename the input it is written from")
        neb, neb_doc, neb_lines, neb_warnings = _neb_end(
            job, point, end_job, written_keywords, template.inp_path.stem,
            images=args.neb_images, guess_atoms=guess_atoms)
    scan = _scan_spec(args, point)
    if args.single_point:
        if args.replace:
            raise UsageError("--single-point writes a new draft: use it with --draft, "
                             "not --replace")
        if args.irc:
            raise UsageError("--single-point and --irc do not combine")
        if inhess is not None:
            raise UsageError("--single-point and --inhess do not combine")
        if scan is not None:
            raise UsageError("--single-point and a --scan-* do not combine")
    removed: list[str] = []
    if scan is not None:
        if inhess is not None:
            raise UsageError("--inhess and a --scan-* do not combine: a relaxed scan is "
                             "driven by the model Hessian")
        _scan_needs_an_optimizer(args.keywords, template)
        removed = draft.opt_hessian_lines(base_input_text())
        scan["removed"] = removed
    scan_tuple = None if scan is None else (scan["letter"], scan["atoms"], scan["start"],
                                            scan["end"], scan["steps"])
    scan_lines = [] if scan is None else [
        f"scan       {scan['kind']} {scan['atoms']} = {scan['start']:.4f} -> {scan['end']:g}, "
        f"{scan['steps']} steps"]
    if removed:
        scan_lines.append(f"removed    {', '.join(removed)}: a relaxed scan is driven by "
                          "the model Hessian")
    irc = None
    irc_doc = None
    irc_lines: list[str] = []
    if args.irc:
        if args.replace:
            raise UsageError("--irc writes a new draft: use it with --draft, not --replace")
        if inhess is not None:
            raise UsageError("--irc and --inhess both set a starting Hessian: use one")
        if scan is not None:
            raise UsageError("--irc and a --scan-* do not combine")
        if "irc" not in written_run_types(args.keywords, template):
            raise UsageError("an IRC job needs IRC on the ! line: pass --keywords with IRC")
        hess = job.state.path / f"{job.state.stem}.hess"
        if not hess.is_file():
            raise UsageError(f"{job.label} has no {hess.name}: an IRC reads a finished Hessian")
        steps = 1 if args.irc_steps is None else args.irc_steps
        step_size = 0.1 if args.irc_step_size is None else args.irc_step_size
        if steps < 1:
            raise UsageError(f"--irc-steps must be at least 1, got {steps}")
        if not math.isfinite(step_size) or step_size <= 0:
            raise UsageError(f"--irc-step-size must be positive, got {step_size:g}")
        tolerances = _irc_tolerances(args)
        irc = (hess, steps, step_size, tolerances)
        irc_doc = {"steps": steps, "step_size": step_size, "hessian": hess.name,
                   "tol_maxg": args.irc_tol_maxg, "tol_rmsg": args.irc_tol_rmsg}
        irc_lines = [f"IRC        {steps} step(s) each direction, reads {hess.name}, "
                     f"initial displacement {step_size:g}"
                     + "".join(f", {key} {exponent_text(value)}"
                               for key, value in tolerances.items())]
    after: frozenset[int] | set | None = None
    qm_doc = None
    qm_lines: list[str] = []
    if args.qm_atoms is not None or args.add_qm is not None or args.remove_qm is not None:
        from ...core.orca_input import qm_atoms

        before = qm_atoms(base_input_text())
        if before is None:
            raise UsageError("the input has no QMAtoms { } list to change: "
                             "take a multilayer job's input with derive --like JOB")
        spec = next(value for value in (args.qm_atoms, args.add_qm, args.remove_qm)
                    if value is not None)
        try:
            chosen = selection.parse_ranges(spec, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if args.qm_atoms is not None:
            after = chosen
        elif args.add_qm is not None:
            after = before | chosen
        else:
            after = before - chosen
        qm_doc = {"before": sorted(before), "after": sorted(after)}
        qm_lines = [f"QMAtoms {len(before)} -> {len(after)} atoms: "
                    f"{selection.orca_ranges(after)}"]
        if after != before:
            charge = "?" if template.input is None or template.input.charge is None \
                else template.input.charge
            mult = "?" if template.input is None or template.input.mult is None \
                else template.input.mult
            qm_lines.append(f"warning: the * line's charge {charge} and multiplicity {mult} "
                            "are the QM region's; QMAtoms changed, so check them")
    return DeriveOrcaRequest(job=job, loader=loader, point=point, template=template, inhess=inhess, inhess_doc=inhess_doc,
                        keywords=args.keywords, single_point=args.single_point, irc=irc,
                        irc_doc=irc_doc, irc_lines=irc_lines, scan=scan, scan_tuple=scan_tuple,
                        scan_lines=scan_lines, neb=neb, neb_doc=neb_doc, neb_lines=neb_lines,
                        neb_warnings=neb_warnings, constraints=constraints,
                        constraint_lines=constraint_lines,
                        after=after, qm_doc=qm_doc, qm_lines=qm_lines,
                        docker=docker, draft=args.draft, replace=args.replace,
                        no_focus=args.no_focus, yes=args.yes, source_text=source_text,
                        own_note=args.note, whole_system=protomer_delta >= 0,
                        resources=_resources(args))


def _resources(args) -> Resources | None:
    """The cores, memory and stability check the flags ask for, or None when
    they ask for none; a count below 1 is refused."""
    for value, flag in ((args.cores, "--cores"), (args.maxcore, "--maxcore")):
        if value is not None and value < 1:
            raise UsageError(f"{flag} takes 1 or more, got {value}")
    if args.cores is None and args.maxcore is None and not args.stability:
        return None
    return Resources(args.cores, args.maxcore, args.stability)


def _work_orca(req: DeriveOrcaRequest) -> DeriveAnswer:  # noqa: C901, PLR0915
    """Step two for an ORCA job: write the draft or replace the seed."""
    job, loader = req.job, req.loader
    point = req.point
    template = req.template
    if req.replace:
        if not req.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        refuse_if_running(job, "--replace rewrites")
        note = f"{job.label} · {describe_point(point) or 'latest'}"
        try:
            written = draft.write_replace(job, point.atoms, note, keywords=req.keywords,
                                          inhess=req.inhess, qm_atoms=req.after, scan=req.scan_tuple,
                                          resources=req.resources)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        # A replaced seed queues nothing today, and that stays.
        outcome = draft.finish_draft(written, loader, None)
        found = outcome.findings
        out_path = job.out_path
        has_out = out_path is not None and out_path.exists()
        doc = {
            "job": job.label,
            "point": point_doc(point),
            "scan": req.scan,
            "replace": {
                "input": str(written.input),
                "geometry": None if written.geometry is None else str(written.geometry),
                "backups": [str(b) for b in written.backups],
                "warnings": written.warnings,
                "inhess": req.inhess_doc,
                "qm_atoms": req.qm_doc,
                **({"resources": req.resources.document()} if req.resources is not None else {}),
                "check": found.document(),
                "next": rerun_hint(job) if has_out else None,
            },
        }
        text = [f"replaced {job.inp_path.name} "
                f"(backup {written.backups[0].name}); {len(point.atoms)} atoms"]
        text += req.qm_lines
        text += [] if req.resources is None else req.resources.lines()
        text += req.scan_lines
        text += req.constraint_lines
        text += [f"warning: {w}" for w in written.warnings]
        text += found.lines()
        if has_out and out_path is not None:
            text.append(
                f"the old {out_path.name} still describes the previous run: "
                f"{rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                f"and starts this one")
        return DeriveAnswer(doc, text, found)
    if req.draft is None:
        raise UsageError("--draft names the folder to write")  # the flag group requires one
    if os.path.exists(req.draft):
        raise UsageError(f"{req.draft} exists: a draft never goes into an existing directory")
    note = f"{job.label} · {describe_point(point) or 'latest'}"
    if template is not job:
        note += f" · input of {template.label}"
    try:
        made = draft.write_draft(
            template, point.atoms, Path(req.draft), note,
            keywords=req.keywords, inhess=req.inhess, qm_atoms=req.after,
            keep_header=template is job, scan=req.scan_tuple, irc=req.irc,
            single_point=req.single_point, neb=req.neb, constraints=req.constraints,
            charge=None if req.docker is None else req.docker[0],
            mult=None if req.docker is None else req.docker[1], docker=req.docker,
            source_text=req.source_text, own_note=req.own_note,
            whole_system=req.whole_system, resources=req.resources)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if req.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(made, loader, focus)
    found = outcome.findings
    # The ends' warnings join the draft's own: both describe the job written.
    warnings = list(made.warnings) + list(req.neb_warnings)
    doc = {
        "job": job.label,
        "point": point_doc(point),
        "scan": req.scan,
        "draft": {
            "directory": str(made.directory),
            "input": str(made.input),
            "warnings": warnings,
            "inhess": req.inhess_doc,
            "qm_atoms": req.qm_doc,
            **({"resources": req.resources.document()} if req.resources is not None else {}),
            **({"irc": req.irc_doc} if req.irc_doc is not None else {}),
            **({"neb": req.neb_doc} if req.neb_doc is not None else {}),
            **({"single_point": True} if req.single_point else {}),
            "check": found.document(),
            "focus_queued": outcome.queued,
        },
    }
    text = [f"wrote draft {req.draft}: {made.input.name}, "
            f"{made.geometry.name} ({len(point.atoms)} atoms)"]
    if template is not job:
        text.append(f"input of {template.label}, geometry of {job.label} · "
                    f"{describe_point(point) or 'latest'}")
    text += req.qm_lines
    text += [] if req.resources is None else req.resources.lines()
    text += req.scan_lines
    text += req.constraint_lines
    text += req.irc_lines
    text += req.neb_lines
    if req.single_point:
        text.append("single point: the %geom, %irc and %neb blocks were dropped")
    text += [f"warning: {w}" for w in warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return DeriveAnswer(doc, text, found)


def _irc_tolerances(args) -> dict[str, float]:
    """The `%irc` convergence thresholds `--irc-tol-*` give, by ORCA key."""
    tolerances = {}
    for key, flag, value in (("TolMaxG", "--irc-tol-maxg", args.irc_tol_maxg),
                             ("TolRMSG", "--irc-tol-rmsg", args.irc_tol_rmsg)):
        if value is None:
            continue
        if not math.isfinite(value) or value <= 0:
            raise UsageError(f"{flag} must be positive, got {value:g}")
        tolerances[key] = value
    return tolerances


def _read_crest(args, opts, job, loader) -> DeriveCrestRequest:  # noqa: C901, PLR0912, PLR0915
    """Step one for `--crest RUNTYPE`: read and validate the flags."""
    rt = args.crest
    if args.replace or args.keywords is not None or args.inhess is not None \
            or args.qm_atoms is not None or args.add_qm is not None \
            or args.remove_qm is not None or args.like is not None \
            or args.irc or args.irc_steps is not None or args.irc_step_size is not None \
            or args.irc_tol_maxg is not None or args.irc_tol_rmsg is not None \
            or args.single_point or args.note is not None or args.neb_ts is not None \
            or args.cores is not None or args.maxcore is not None or args.stability:
        raise UsageError("--crest writes a new CREST job: --replace, --keywords, "
                         "--inhess, --like and the QM options are for ORCA inputs, "
                         "and so are --irc, --neb-ts, --single-point, --note, "
                         "--cores, --maxcore and --stability (CREST takes --threads)")
    if args.scan_distance is not None or args.scan_angle is not None \
            or args.scan_dihedral is not None or args.scan_from is not None:
        raise UsageError("--crest writes a new CREST job: --scan-distance, --scan-angle, "
                         "--scan-dihedral and --scan-from are for ORCA inputs")
    if args.constrain is not None or args.from_set is not None or args.stage is not None:
        raise UsageError("--crest writes a new CREST job: --constrain, --from-set and "
                         "--stage are for ORCA inputs")
    if args.push is not None or args.push_start is not None:
        raise UsageError("--crest writes a new CREST job: --push and --push-start are "
                         "for ORCA inputs")
    if args.method is None:
        raise UsageError("--crest needs --method: gfn2, gfn1, gfn0, gfnff or orca, "
                         "as the person chooses")
    if args.md_method is not None:
        if rt == "dynamics":
            raise UsageError("--md-method sets the dynamics level: --crest dynamics "
                             "already writes one, so set its level with --method")
        if rt not in ("imtd-gc", "nci-mtd", "entropy"):
            raise UsageError("--md-method works with --crest imtd-gc, nci-mtd or "
                             "entropy: the runtypes with dynamics and an ensemble "
                             "optimisation")
        if args.method == "orca":
            raise UsageError("--md-method takes a GFN dynamics level; --method orca "
                             "gives an ORCA optimisation level, which is not supported")
        if args.md_method == args.method:
            raise UsageError("--md-method must differ from --method: the dynamics "
                             "level and the optimisation level are two levels")
    if args.quick_mode is not None and rt != "imtd-gc":
        raise UsageError("--quick-mode works with --crest imtd-gc")
    if (args.md_length is not None or args.md_temp is not None) and rt != "dynamics":
        raise UsageError("--md-length and --md-temp work with --crest dynamics")
    if rt == "dynamics" and args.md_length is None:
        raise UsageError("--crest dynamics needs --md-length PS")
    if args.md_length is not None and args.md_length <= 0:
        raise UsageError("--md-length must be positive")
    if args.threads is not None and args.threads < 1:
        raise UsageError("--threads must be at least 1")
    if args.hold is not None and rt in ("protonate", "deprotonate", "tautomerize"):
        raise UsageError(f"--hold cannot be used with --crest {rt}: it changes the atoms")
    orca_flags = (args.orca_cmd, args.orca_input)
    if args.method != "orca" and any(flag is not None for flag in orca_flags):
        raise UsageError("--orca-cmd and --orca-input work with --method orca")
    orca_cmd = orca_template = None
    if args.method == "orca":
        if args.orca_input is None:
            raise UsageError("--method orca needs --orca-input: the ORCA ! line")
        if args.solvent is not None:
            raise UsageError("--method orca takes no --solvent: put solvation on the "
                             "--orca-input line, e.g. CPCM(water)")
        if not args.orca_input.strip().startswith("!"):
            raise UsageError('--orca-input must be an ORCA ! line, e.g. "! r2scan-3c"')
        if "\n" in args.orca_input or "\r" in args.orca_input:
            raise UsageError("--orca-input must be one line: CREST passes only a "
                             "template's first line to ORCA")
        env_file, detection_env = root_environment(opts)
        try:
            orca_cmd = str(runner.find_orca(args.orca_cmd, env=detection_env,
                                            env_file=env_file))
        except runner.RunError as exc:
            raise UsageError(str(exc).replace("--orca PATH", "--orca-cmd PATH")) from None
        orca_template = draft.orca_template_text(args.orca_input)
    point = requested_point(job, read_address(args))
    docker = _docker_complex_qm(job, point)
    # CREST simulates every atom, so a multilayer source gives its whole
    # system's Charge_Total/Mult_Total, never the `*` line's QM-region charge.
    source_charge, source_mult = docker[:2] if docker is not None else job.charge_and_mult()
    if docker is None and source_charge is not None:
        source_charge += _crest_protomer_delta(job, point)
    charge = args.charge if args.charge is not None else source_charge
    mult = args.mult if args.mult is not None else source_mult
    if charge is None or mult is None:
        raise UsageError("the source's charge and multiplicity are not known: "
                         "give --charge and --mult")
    if args.method == "orca" and mult != 1:
        raise UsageError(
            "--method orca needs a closed-shell job, multiplicity 1 (this one is "
            f"{mult}): CREST 3.0.2 gives ORCA the uhf value as the multiplicity")
    hold = None
    if args.hold is not None:
        try:
            hold = selection.parse_ranges(args.hold, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    force = draft.HOLD_FORCE_DEFAULT if args.hold_force is None else args.hold_force
    threads = args.threads or os.cpu_count() or 1
    md_temp = args.md_temp if args.md_temp is not None else MD_TEMP_DEFAULT
    return DeriveCrestRequest(job=job, loader=loader, point=point, rt=rt, method=args.method, solvent=args.solvent,
                         charge=charge, mult=mult, hold=hold, force=force, threads=threads,
                         md_length=args.md_length, md_temp=md_temp, orca_cmd=orca_cmd,
                         orca_template=orca_template, md_method=args.md_method,
                         quick_mode=args.quick_mode, draft=args.draft,
                         no_focus=args.no_focus)


def _work_crest(req: DeriveCrestRequest) -> DeriveAnswer:
    """Step two for `--crest`: write the CREST input file."""
    job, loader = req.job, req.loader
    note = f"{job.label} · {describe_point(req.point) or 'latest'}"
    try:
        written = draft.write_crest_job(
            req.point.atoms, Path(req.draft), req.rt, req.method, note, req.charge, req.mult,
            req.threads, solvent=req.solvent, hold=req.hold, force=req.force,
            md_length_ps=req.md_length, md_temp_k=req.md_temp,
            orca_cmd=req.orca_cmd, orca_template=req.orca_template,
            md_method=req.md_method, quick_mode=req.quick_mode)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if req.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, loader, focus)
    found = outcome.findings
    command_tokens = commandjob.read_job_file(written.input, "crest") or []
    doc = {
        "job": job.label,
        "point": point_doc(req.point),
        "draft": {
            "directory": str(written.directory),
            "program": "crest",
            "command": command_tokens,
            "hold": None if req.hold is None else {"atoms": sorted(req.hold), "force": req.force},
            "check": found.document(),
            "focus_queued": outcome.queued,
        },
    }
    text = [f"wrote CREST job {req.draft}: job.toml, job.xyz "
            f"({len(req.point.atoms)} atoms) · {req.rt} · {req.method}"]
    if req.hold is not None:
        text.append(f"holding atoms {selection.orca_ranges(req.hold)} ({len(req.hold)} atoms) "
                    f"with force constant {req.force:g}: job.xcontrol")
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return DeriveAnswer(doc, text, found)


def _read(args, job):
    """The flags into the request: the ORCA draft or, with --crest, the
    CREST one."""
    opts = read_common(args)
    if (args.neb_images is not None or args.neb_ts_guess is not None) \
            and args.neb_ts is None:
        raise UsageError("--neb-images and --neb-ts-guess work with --neb-ts")
    loader = draft_loader(opts)
    if args.crest is not None:
        return _read_crest(args, opts, job, loader)
    return _read_orca(args, opts, job, loader)


def derive_draft(request: DeriveCrestRequest | DeriveOrcaRequest):
    """The draft a request asks for, as its answer."""
    if isinstance(request, DeriveCrestRequest):
        return _work_crest(request)
    return _work_orca(request)


def _render(answer) -> Result:
    return Result(doc=answer.doc, lines=answer.lines,
                  code=draft_exit(answer.findings), kind=Kind.UNCAPPED)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Write a NEW job from one of the job's geometries: the source
    input's text with its `!` lines optionally replaced by --keywords and its
    geometry replaced by the requested point's. It is checked like
    `chemchi check` and shown in the person's TUI; a check error exits 1 but
    keeps the files. Every refusal (an existing directory, a `%coords` source,
    an unreadable input) leaves nothing behind.

    With `--replace` the source job's own seed is overwritten instead:
    it needs an explicit `--yes`, refuses a job that may still be running,
    keeps the old input and geometry as `.bak` (the first `.bak` is never
    replaced) and names the `--rerun` the old output needs.

    `--inhess HJOB` starts the written job from HJOB's finished Hessian:
    its `inhess Read`/`InHessName` lines go into the input's `%geom` block and
    its `Calc_Hess` line goes, both for a draft and for a replace. HJOB must
    have a `<stem>.hess`; nothing is written without it.

    `--qm-atoms`, `--add-qm` and `--remove-qm` rewrite the atoms of the
    input's existing `QMAtoms { }` list; an input without one is refused. A
    changed list warns that the `*` line's charge and multiplicity are the QM
    region's and must be checked again.

    `--like JOB` takes the new job's input from JOB, a job of the
    same system -- e.g. a multilayer job's `%qmmm` block for a single-layer
    job's geometry: its `!` lines (unless `--keywords`), its blocks and its
    `*` line's charge and multiplicity, with the source's geometry. JOB's
    leading comments are not copied, and a JOB of another system (size, element
    order, total charge or multiplicity) is refused before a
    directory exists. It works with `--draft` only.

    `--neb-ts PRODUCT` writes an NEB-TS job: the source's addressed
    geometry is the input's, PRODUCT's latest geometry is written beside it
    as `product.xyz`, and the input gets a `%neb` block whose
    `NEB_End_XYZFile` names that file, replacing any `%neb` block the source
    had. PRODUCT must be a job of the same system with its atoms in the same
    order -- the first atom that differs is named -- and the written `!` line
    must run a NEB type (`NEB`, `NEB-TS`, `ZOOM-NEB-TS`, ...), or nothing is
    written. An end whose job is not a converged optimisation is warned
    about, not refused: ORCA's own pre-optimisation of the ends is the
    person's choice to add.

    With `--crest RUNTYPE` the new job is CREST's own input file
    instead: `job.toml` and `job.xyz`, with the person's method, solvent and
    runtype, and, with `--hold`, a `$constrain` file holding the chosen
    atoms' shape.

    `--neb-images N` and `--neb-ts-guess FILE` add to that `%neb` block: the
    image count and a TS guess, whose first record is copied beside the draft
    as `tsguess.xyz`. Either flag without `--neb-ts` is refused."""
    return _render(derive_draft(_read(args, job)))

COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
