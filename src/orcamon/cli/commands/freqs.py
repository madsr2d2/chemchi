"""`orcamon freqs`: the vibrational frequencies, or the atoms one mode moves.
Its arguments and handler live here; the frequencies are
`core.reads.read_freqs`, which the chain reads in-process."""
from __future__ import annotations

import argparse

from ...core.job import Job
from ...core.reads import FreqsRequest, read_freqs
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, job_argument, output

NAME = "freqs"
HELP = "imaginary and lowest real vibrational frequencies, or the atoms one mode moves"
EXAMPLE = "orcamon freqs opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--lowest", type=int, default=6, metavar="K", help="real modes to list (default: %(default)s)")
    p.add_argument("--mode", type=int, metavar="N",
                   help="describe one mode, imaginary or real: the atoms it moves most, "
                        "by ORCA's atom number")
    p.add_argument("--top", type=int, default=None, metavar="K",
                   help="atoms to list with --mode (default: 8)")
    output(p)


def _read(args, job: Job) -> FreqsRequest:
    return FreqsRequest(job=job, lowest=args.lowest, mode=args.mode, top=args.top)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The imaginary and lowest real frequencies, or the atoms one mode
    moves."""
    return _render(read_freqs(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
