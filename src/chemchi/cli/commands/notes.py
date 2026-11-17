"""`chemchi notes`: the input's own Note and its Provenance lines.
Everything about this command lives here."""
from __future__ import annotations

import argparse

from dataclasses import dataclass
from pathlib import Path

from ...core.job import Job
from ...core.orca_input import leading_notes
from ._shared import Answer, Command, Result, UsageError, job_exit, job_argument, output
from ...core.parser import Program

NAME = "notes"
HELP = ("the input's own Note and Provenance lines: what its author wrote about the "
        "job, and the drafts it came from")
EXAMPLE = "chemchi notes opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    output(p)


@dataclass(frozen=True)
class NotesRequest:
    """`notes`: the job whose input's leading block is read."""
    job: Job


class NotesAnswer(Answer):
    """`notes`'s answer: the leading block, as a document and as text."""


def _read(args, job: Job) -> NotesRequest:
    return NotesRequest(job=job)


def _render(answer: NotesAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code)


def read_notes(request: NotesRequest) -> NotesAnswer:
    """The job's own leading comment block: its Note -- what its author wrote
    about the job (mechanism, atom roles) -- and its Provenance lines, the
    drafts or new jobs it came from, before its first keyword or setting. A
    draft carries its ancestors' Provenance lines but never their Note.

    Every program's input carries one -- an ORCA `.inp`, a CREST `job.toml`, an
    xtb `job.xtb` -- so this is not ORCA-only: which file is read is the one
    the job list shows for the run."""
    job = request.job
    path = job.inp_path if job.state.program == Program.ORCA else job.file
    if path is None:
        raise UsageError(f"no readable input: {job.label}")
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        raise UsageError(f"no readable input: {path}") from None
    notes = leading_notes(text)
    doc = {"job": job.label, "input": Path(path).name, "notes": notes}
    lines = [(notes if notes else f"{Path(path).name}: no leading notes")]
    return NotesAnswer(document=doc, lines=lines, code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The input's own Note and Provenance lines."""
    return _render(read_notes(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
