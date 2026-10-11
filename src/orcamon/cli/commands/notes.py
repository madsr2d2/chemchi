"""`orcamon notes`: the input's own leading comments. Everything about this
command lives here."""
from __future__ import annotations

from ...core.orca_input import leading_notes
from ._shared import Command, Result, UsageError, _job_exit, _orca_only, job_argument, output

NAME = "notes"
HELP = "the input's own leading comments: what its author wrote about the job"
EXAMPLE = "orcamon notes opt/ts"


def add_arguments(p) -> None:
    job_argument(p)
    output(p)


def handler(args, job) -> Result:
    """The input's own leading comment block (D3): what its author wrote
    about the job (mechanism, atom roles, seed lineage) before its first
    keyword."""
    _orca_only(job, "notes")
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise UsageError(f"no readable input: {job.inp_path}") from None
    notes = leading_notes(text)
    doc = {"job": job.label, "input": job.inp_path.name, "notes": notes}
    lines = [(notes if notes else f"{job.inp_path.name}: no leading notes")]
    return Result(doc=doc, lines=lines, code=_job_exit(job))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
