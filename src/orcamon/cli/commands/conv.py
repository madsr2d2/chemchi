"""`orcamon conv`: the geometry convergence table. Everything about this
command lives here: its name, help line and example, its arguments, its
handler and its two declared facts."""
from __future__ import annotations

from ...core.report import render_steps_plain, steps_rows
from ...core.status import PROGRAM_NAMES
from ._shared import Command, Result, _job_exit, job_argument, output
from ...core.parser import Program

NAME = "conv"
HELP = "the geometry convergence table, one row per cycle"
EXAMPLE = "orcamon conv opt/ts --last 20"


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--last", type=int, default=10, metavar="N", help="cycles to show (default: %(default)s)")
    output(p)


def handler(args, job) -> Result:
    last = args.last

    rows = steps_rows(job.state, max(1, last))
    doc = {"job": job.label, "cycles": rows}
    if not rows and job.state.program != Program.ORCA:
        lines = [f"{PROGRAM_NAMES[job.state.program]} prints no ORCA convergence "
                 f"criteria: orcamon energies {job.label} gives the energy of every cycle"]
    else:
        lines = [render_steps_plain(rows)]
        if rows:
            lines.append("(* = criterion met)")
    return Result(doc=doc, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
