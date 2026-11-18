"""`chemchi describe`: what one structure is, as text and as one document.

The command reads its flags into a `DescribeRequest` and renders the answer
`core.reads.read_describe` builds, so the same function serves an agent and the
chain. TARGET is a job, part of a job's label, or a `.xyz` file; a structure
file states no charge of its own, so it needs `--charge`.

RDKit is imported only when the structure is read, through `build/`, so the
CLI still starts without loading it.
"""
from __future__ import annotations

import argparse
import glob
from pathlib import Path

from ...core.geometry import FileGeometry, read_structure, read_xyz, structure_suffix
from ...core.job import Job
from ...core.parser import Program
from ...core.points import requested_point
from ...core.reads import DescribeRequest, read_describe
from ..constants import EXIT_OK
from ._shared import (
    Command, Kind, Result, UsageError, geometry_address, load_job, output, read_address,
    read_common,
)

NAME = "describe"
HELP = "what one structure is: constitution, perception and warnings"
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
                        "otherwise; a .xyz file needs this)")
    p.add_argument("--mult", type=int, metavar="M",
                   help="the structure's multiplicity (a job's input multiplicity is "
                        "used otherwise, then one assumed from the electron count)")
    p.add_argument("--smarts", action="append", default=[], metavar="PATTERN",
                   help="also match this SMARTS against the structure; repeat it to "
                        "check several motifs")
    output(p)


def _crest_input(job: Job) -> FileGeometry:
    """The geometry a CREST job was given, which is what it describes when no
    point is named: its input file, not a sorted product."""
    names = []
    if job.input is not None and job.input.coords_file:
        names.append(job.input.coords_file)
    names.append("job.xyz")
    for name in names:
        atoms = read_xyz(job.state.path / name)
        if atoms:
            return FileGeometry(atoms, f"input geometry, {name}")
    raise UsageError(f"{job.label}: no input geometry to describe")


def _target(args) -> tuple[str, list, object | None, bool]:
    """The target's label, atoms, point and whether the point is a product.
    A `.xyz` file has no job; its charge is the flag's."""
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
        return args.job, atoms, None, False
    raise UsageError(f"{args.job}: no atoms in the structure file")


def _job_target(args, job: Job) -> tuple[str, list, Job, object, bool]:
    where = read_address(args)
    if (job.state.program == Program.CREST and where.point is None
            and where.step is None):
        point = _crest_input(job)
        return job.label, point.atoms, job, point, False
    point = requested_point(job, where)
    return job.label, point.atoms, job, point, where.point is not None


def _read(args, job: Job | None) -> DescribeRequest:
    opts = read_common(args)

    def load(ref: str, exclude: tuple[str, ...]) -> Job:
        return load_job(opts, ref, exclude=tuple(glob.escape(name) for name in exclude))

    if job is None:
        target, atoms, point, product = _target(args)
    else:
        target, atoms, job, point, product = _job_target(args, job)
    return DescribeRequest(target=target, atoms=atoms, job=job,
                           where=read_address(args), point=point, product=product,
                           charge=args.charge, mult=args.mult, load=load,
                           smarts=tuple(args.smarts))


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, kind=Kind.CAPPED,
                  code=EXIT_OK)


def handler(args: argparse.Namespace, job: Job | None) -> Result:
    """What one structure is: its formula, fragments, rings, SMILES, InChIKeys,
    stereocentres and objective primitives, the perception route and the
    warnings, at a charge the flag, the job's input or a CREST runtype states."""
    return _render(read_describe(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
