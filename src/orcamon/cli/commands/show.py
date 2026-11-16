"""`orcamon show`: one job's summary. Its name, help line and example, its
arguments, its handler and its two declared facts live here; the summary itself
is `core.reads.read_show`, which the chain reads in-process."""
from __future__ import annotations

import argparse

import os

from ...core.job import Job
from ...core.reads import ShowRequest, read_show
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import Kind, Command, Result, job_argument, output, read_common

NAME = "show"
HELP = "one job's summary: identity, status, criteria, energy, flags"
EXAMPLE = "orcamon show opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    output(p)


def _read(args, job: Job) -> ShowRequest:
    opts = read_common(args)
    return ShowRequest(root=opts.root, environment=dict(os.environ), job=job)


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """One job's summary: the report, and the external xtb line when the job
    calls one."""
    return _render(read_show(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
