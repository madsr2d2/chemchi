"""`chemchi input`: what the input asks for. Its arguments and handler live
here; the ORCA and CREST readings are `core.reads.read_input`, which the chain
reads in-process."""
from __future__ import annotations

import argparse

from ...core.job import Job
from ...core.reads import InputRequest, read_input
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, job_argument, output

NAME = "input"
HELP = "what the input asks for: run types, method, charge and multiplicity"
EXAMPLE = "chemchi input opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    output(p)


def _read(args, job: Job) -> InputRequest:
    return InputRequest(job=job)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """What a job's input asks for: run types, method, charge and
    multiplicity, or a CREST job's own TOML fields."""
    return _render(read_input(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
