"""`chemchi conv`: the geometry convergence table. Everything about this
command lives here: its name, help line and example, its arguments, its
handler and its two declared facts."""
from __future__ import annotations

import argparse

from dataclasses import dataclass

from ...core.job import Job
from ...core.report import render_steps_plain, steps_rows
from ...core.status import PROGRAM_NAMES
from ._shared import Answer, Command, Result, job_exit, job_argument, output
from ...core.parser import Program

NAME = "conv"
HELP = "the geometry convergence table, one row per cycle"
EXAMPLE = "chemchi conv opt/ts --last 20"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--last", type=int, default=10, metavar="N", help="cycles to show (default: %(default)s)")
    output(p)


@dataclass(frozen=True)
class ConvRequest:
    """`conv`: the job and how many cycles to show."""
    job: Job
    last: int


class ConvAnswer(Answer):
    """`conv`'s answer: the cycles' convergence rows, as a document and as a
    table."""


def _read(args, job: Job) -> ConvRequest:
    return ConvRequest(job=job, last=args.last)


def _render(answer: ConvAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code)


def convergence(request: ConvRequest) -> ConvAnswer:
    """The last cycles' convergence rows and their table."""
    job = request.job
    rows = steps_rows(job.state, max(1, request.last))
    doc = {"job": job.label, "cycles": rows}
    if not rows and job.state.program != Program.ORCA:
        lines = [f"{PROGRAM_NAMES[job.state.program]} prints no ORCA convergence "
                 f"criteria: chemchi energies {job.label} gives the energy of every cycle"]
    else:
        lines = [render_steps_plain(rows)]
        if rows:
            lines.append("(* = criterion met)")
    return ConvAnswer(document=doc, lines=lines, code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    return _render(convergence(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
