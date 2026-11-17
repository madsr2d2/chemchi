"""`chemchi connectivity`: the bonds a run formed and broke. Its arguments and
handler live here; the bond comparison is `core.reads.read_connectivity`, which
the chain reads in-process. It prints every line -- a complete bond list is the
answer -- so it does not take `--max-lines`."""
from __future__ import annotations

import argparse

from ...core.job import Job
from ...core.reads import ConnectivityRequest, read_connectivity
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, geometry_address, job_argument, output, read_address

NAME = "connectivity"
HELP = "the bonds a run formed and broke"
EXAMPLE = "chemchi connectivity opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--list", action="store_true",
                   help="also list every bond of the geometry compared, with its distance")
    geometry_address(p)
    output(p, lines=False)


def _read(args, job: Job) -> ConnectivityRequest:
    return ConnectivityRequest(job=job, where=read_address(args), list=args.list)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The bonds a run formed and broke (D3), from the first geometry the
    output printed to the geometry asked for."""
    return _render(read_connectivity(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
