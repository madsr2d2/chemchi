"""`orcamon geom`: a geometry as XYZ. Its name, help line and example, its
arguments, its handler and its two declared facts live here; the geometry is
`core.reads.read_geom`, which the chain reads in-process."""
from __future__ import annotations

import argparse

from ...core.job import Job
from ...core.reads import GeomRequest, read_geom
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, geometry_address, job_argument, output, read_address

NAME = "geom"
HELP = "a geometry as XYZ: the latest, or a given cycle or scan step"
EXAMPLE = "orcamon geom opt/ts --cycle 12 > ts12.xyz"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    geometry_address(p)
    p.add_argument("--region", choices=("all", "qm"), default="all",
                   help="qm: only a multilayer job's high-level (QM1) atoms (default: all)")
    p.add_argument("--atoms", metavar="SPEC",
                   help="only these atoms, by ORCA's 0-based numbers and inclusive ranges "
                        "(e.g. 0:12,15); with --region qm, those of them in the QM region")
    output(p, lines=False)


def _read(args, job: Job) -> GeomRequest:
    return GeomRequest(job=job, where=read_address(args),
                       region=args.region, atoms=args.atoms)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """A geometry as XYZ: the whole system or a multilayer job's QM region,
    optionally only some atoms."""
    return _render(read_geom(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
