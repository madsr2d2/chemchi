"""`orcamon show`: one job's summary. Everything about this command lives
here: its name, help line and example, its arguments, its handler and its two
declared facts."""
from __future__ import annotations

from ...core.report import build_report, render_plain
from ._shared import (
    Command, Result, _external_xtb, _external_xtb_text, _job_exit, job_argument, output,
    read_common,
)

NAME = "show"
HELP = "one job's summary: identity, status, criteria, energy, flags"
EXAMPLE = "orcamon show opt/ts"


def add_arguments(p) -> None:
    job_argument(p)
    output(p)


def handler(args, job) -> Result:
    opts = read_common(args)

    report = build_report(job)
    xtb = _external_xtb(opts, job)
    doc = {"job": report.to_dict()}
    if xtb is not None:
        doc["external_xtb"] = xtb
    lines = [render_plain(report)]
    if xtb is not None:
        lines.append(_external_xtb_text(xtb, report.xtbexe_set))
    return Result(doc=doc, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
