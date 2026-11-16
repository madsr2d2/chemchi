"""`orcamon check`: what in a job's input would fail or mislead before it
runs. Everything about this command lives here. It prints every line -- a cap
would hide the errors it exists to show -- so it does not take `--max-lines`."""
from __future__ import annotations

import argparse

from dataclasses import dataclass

from ...core import commandjob, inputcheck
from ...core.job import Job
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import (
    Answer, Common, Kind,
    Command, Result, UsageError, external_xtb, external_xtb_text, orca_only, job_argument,
    output, read_common,
)

NAME = "check"
HELP = "what in a job's input would fail or mislead before it runs"
EXAMPLE = "orcamon check opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    output(p, lines=False)


@dataclass(frozen=True)
class CheckRequest:
    """`check`: the job and the options its external xtb is looked up by."""
    opts: Common
    job: Job


class CheckAnswer(Answer):
    """`check`'s answer: the findings, as a document and as lines."""


def _read(args, job: Job) -> CheckRequest:
    return CheckRequest(opts=read_common(args), job=job)


def _render(answer: CheckAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def check_job(request: CheckRequest) -> CheckAnswer:
    """What in the input would fail or mislead before it runs (D6): the
    geometry the atom checks need, the whole system's electron count against
    its multiplicity, every atom number the input names, a `PALn` ORCA has no
    keyword for, this machine's physical cores and memory, and an output a
    re-run would overwrite. An xtb or CREST job
    is checked from its job file instead (D1): the same geometry and electron
    checks, plus the constraint file and the geometry format the command
    names. Exit 1 on an error; a warning is not one, because the program
    would still start."""
    opts, job = request.opts, request.job
    path = commandjob.job_file(job.state.path, job.state.file_stem, job.state.program)
    if job.state.program in ("xtb", "crest") and path.is_file():
        result = commandjob.check_command_job(job)
    else:
        orca_only(job, "check")
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    xtb = external_xtb(opts, job)
    doc = {
        "job": job.label, "atoms": result.atoms, "electrons": result.electrons,
        "charge": result.charge, "mult": result.mult,
        "seed_hessian_displacements": result.seed_hessian_displacements,
        "final_hessian_displacements": result.final_hessian_displacements,
        **result.document(),
    }
    if xtb is not None:
        doc["external_xtb"] = xtb
    lines = list(result.lines())
    if xtb is not None:
        lines.append(external_xtb_text(xtb))
    return CheckAnswer(document=doc, lines=lines,
                       code=EXIT_JOB_BAD if result.errors else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """What in the input would fail or mislead before it runs; exit 1 on an
    error."""
    return _render(check_job(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
