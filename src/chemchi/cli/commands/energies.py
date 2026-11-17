"""`chemchi energies`: the energy of every geometry, or of every scan step.
Its arguments and handler live here; the rows are `core.reads.read_energies`,
which the chain reads in-process."""
from __future__ import annotations

import argparse

from ...core.job import Job
from ...core.reads import EnergiesRequest, read_energies
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, job_argument, output

NAME = "energies"
HELP = "the energy of every geometry, or of every scan step"
EXAMPLE = "chemchi energies scan"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--last", type=int, metavar="N",
                   help="rows to show (default: 50 for an optimization, every step for a scan)")
    output(p)


def _read(args, job: Job) -> EnergiesRequest:
    return EnergiesRequest(job=job, last=args.last)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The energy of every geometry, or of every scan step."""
    return _render(read_energies(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
