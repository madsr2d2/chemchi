"""`chemchi describe`: what one structure is, as text and as one document.

The command reads its flags into a `DescribeRequest` and renders the answer
`core.reads.read_describe` builds, so the same function serves an agent and the
chain. TARGET is a job, part of a job's label, or a `.xyz` file; a structure
file states no charge of its own, so it takes the charge of the run that wrote
it beside its input (`job_trj.xyz`, xtb's `minB.xtbopt.xyz`), else needs
`--charge`.

RDKit is imported only when the structure is read, through `build/`, so the
CLI still starts without loading it.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
from pathlib import Path

from ...core.geometry import read_structure, structure_suffix
from ...core.job import Job
from ...core.parser import Program
from ...core.points import requested_point
from ...core.resolve import ResolveError
from ...core.reads import (
    DescribeRequest,
    crest_ensemble,
    crest_input_geometry,
    read_describe,
)
from ..constants import EXIT_OK
from ._shared import (
    Command, Kind, Result, UsageError, geometry_address, load_job, output, read_address,
    read_common,
)

NAME = "describe"
HELP = "what one structure is: constitution, perception, sites and warnings"
EXAMPLE = "chemchi describe partners/benzyl-alcohol"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("job", metavar="TARGET",
                   help="a job directory, a .inp/.out file, (part of) a job's label, "
                        "or an .xyz file")
    address = p.add_mutually_exclusive_group()
    geometry_address(address, order=("point", "step"),
                     help_map={"step": "scan step (its last cycle)"})
    p.add_argument("--charge", type=int, metavar="N",
                   help="the structure's total charge (a job's input charge is used "
                        "otherwise, and for a .xyz file the run's beside it that wrote "
                        "it; any other .xyz file needs this)")
    p.add_argument("--mult", type=int, metavar="M",
                   help="the structure's multiplicity (a job's input multiplicity is "
                        "used otherwise, then one assumed from the electron count)")
    p.add_argument("--smarts", action="append", default=[], metavar="PATTERN",
                   help="also match this SMARTS against the structure; repeat it to "
                        "check several motifs")
    p.add_argument("--qm", action="store_true",
                   help="run GFN2-xTB --vfukui on the structure (cached) and report its "
                        "top Fukui electrophilic and nucleophilic atoms and weakest "
                        "Wiberg bonds; without it only cached descriptors are shown")
    p.add_argument("--solvent", metavar="NAME",
                   help="the ALPB solvent the --qm descriptors are for (gas phase "
                        "otherwise)")
    p.add_argument("--ref", metavar="REF",
                   help="a second structure to compare with: a job, a job file, "
                        "(part of) a label, or an .xyz file")
    ref = p.add_mutually_exclusive_group()
    geometry_address(ref, order=("point", "step"), prefix="ref-",
                     help_map={"step": "reference scan step (its last cycle)"})
    p.add_argument("--ref-charge", type=int, metavar="N",
                   help="the reference's total charge (its own input is used otherwise)")
    p.add_argument("--ref-mult", type=int, metavar="M",
                   help="the reference's multiplicity (its own input is used otherwise)")
    output(p)


def _target(args) -> tuple[str, list, object | None, bool, list | None, str | None]:
    """The target's label, atoms, point, product flag and -- for a CREST
    ensemble -- its frames and file. A `.xyz` file has no job; its charge is
    the flag's."""
    if not isinstance(args.job, str):
        raise UsageError("describe takes one TARGET")
    path = Path(args.job).expanduser()
    if structure_suffix(path) is not None:
        if getattr(args, "point", None) is not None or getattr(args, "step", None) is not None:
            raise UsageError(f"{args.job}: --point and --step need a job, "
                             "not a structure file")
        atoms = read_structure(path)
        if not atoms:
            raise UsageError(f"{args.job}: no atoms in the structure file")
        if structure_suffix(path) != ".xyz":
            raise UsageError(f"{args.job}: describe reads a .xyz structure file")
        return args.job, atoms, None, False, None, None
    raise UsageError(f"{args.job}: no atoms in the structure file")


# The ensembles a CREST protomer run writes, whose charge is the input's
# moved by one.
_PROTOMER_FILES = ("protonated.xyz", "deprotonated.xyz")


def _writer(opts, target: str) -> Job | None:
    """The run that wrote the structure file `target` beside its input: the
    job whose stem begins the file's name (`job_trj.xyz` -> `job.inp`,
    `minB.xtbopt.xyz` -> `minB.out`), else the one job its folder holds, else
    None."""
    path = Path(target).expanduser()
    folder = path.parent
    stem = re.split(r"[._]", path.name, maxsplit=1)[0]
    candidates = [file for file in (folder / f"{stem}.inp", folder / f"{stem}.out")
                  if file.is_file()]
    for candidate in [*candidates, folder]:
        try:
            return load_job(opts, str(candidate))
        except (ResolveError, UsageError):
            continue
    return None


def _job_target(args, job: Job) -> tuple[str, list, Job, object, bool,
                                           list | None, str | None]:
    """The target's label, atoms, job, point, product flag, and for a CREST
    job given without --point its ensemble frames and file. An ensemble with
    frames is a product point for the charge rule and for the map; a CREST
    job whose ensemble file is not there describes its input geometry."""
    where = read_address(args)
    if (job.state.program == Program.CREST and where.point is None
            and where.step is None):
        found = crest_ensemble(job)
        if found is not None:
            frames, name = found
            if frames:
                return job.label, frames[0][1], job, None, True, frames, name
            point = crest_input_geometry(job)
            return job.label, point.atoms, job, point, False, None, name
    point = requested_point(job, where)
    return job.label, point.atoms, job, point, where.point is not None, None, None


def _ref_target(args, opts):
    """The reference's label, atoms, job, point and product flag, read like
    the target: a structure file has no job and needs --ref-charge."""
    ref = args.ref
    if ref is None:
        return None, [], None, None, False
    path = Path(ref).expanduser()
    if structure_suffix(path) is not None:
        if getattr(args, "ref_point", None) is not None or getattr(args, "ref_step", None) is not None:
            raise UsageError(f"{ref}: --ref-point and --ref-step need a job, "
                             "not a structure file")
        atoms = read_structure(path)
        if not atoms or structure_suffix(path) != ".xyz":
            raise UsageError(f"{ref}: describe reads a .xyz reference file")
        return ref, atoms, None, None, False
    ref_job = load_job(opts, ref)
    where = read_address(args, "ref")
    if (ref_job.state.program == Program.CREST and where.point is None
            and where.step is None):
        point = crest_input_geometry(ref_job)
        return ref_job.label, point.atoms, ref_job, point, False
    point = requested_point(ref_job, where)
    return ref_job.label, point.atoms, ref_job, point, where.point is not None


def _read(args, job: Job | None) -> DescribeRequest:
    opts = read_common(args)

    def load(ref: str, exclude: tuple[str, ...]) -> Job:
        return load_job(opts, ref, exclude=tuple(glob.escape(name) for name in exclude))

    writer = None
    if job is None:
        target, atoms, point, product, frames, ensemble_file = _target(args)
        if args.charge is None:
            writer = _writer(opts, target)
            product = writer is not None and Path(target).name in _PROTOMER_FILES
    else:
        target, atoms, job, point, product, frames, ensemble_file = _job_target(args, job)
    if frames is not None and args.qm:
        raise UsageError(f"{args.job}: --qm describes one geometry: pass --point N "
                         "for an ensemble member")
    ref, ref_atoms, ref_job, ref_point, ref_product = _ref_target(args, opts)
    return DescribeRequest(target=target, atoms=atoms, job=job,
                           where=read_address(args), point=point, product=product,
                           charge=args.charge, mult=args.mult, load=load,
                           smarts=tuple(args.smarts), root=opts.root,
                           qm=args.qm, solvent=args.solvent,
                           environment=dict(os.environ),
                           ensemble=frames, ensemble_file=ensemble_file,
                           ref=ref, ref_atoms=ref_atoms,
                           ref_job=ref_job, ref_where=read_address(args, "ref"),
                           ref_point=ref_point, ref_product=ref_product,
                           ref_charge=args.ref_charge, ref_mult=args.ref_mult,
                           writer=writer)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, kind=Kind.CAPPED,
                  code=EXIT_OK)


def handler(args: argparse.Namespace, job: Job | None) -> Result:
    """What one structure is: its formula, fragments, rings, SMILES, InChIKeys,
    stereocentres, objective primitives and reaction sites, the perception
    route and the warnings, at a charge the flag, the job's input or a CREST
    runtype states. No chemistry engine runs unless --qm asks for xtb."""
    request = _read(args, job)
    return _render(read_describe(request))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  takes_structure=True, remote_refused=True)
