"""`orcamon files`: a job directory's files by kind. Everything about this
command lives here: its name, help line and example, its arguments, its
handler and its two declared facts. It is refused on a remote root, because
the mirror holds only inputs, outputs and `.xyz` files."""
from __future__ import annotations

import argparse

from dataclasses import dataclass

from ...core import inventory
from ...core.job import Job
from ._shared import Answer, Command, Result, job_exit, job_argument, output

NAME = "files"
HELP = "a job directory's files grouped by kind: counts and bytes"
EXAMPLE = "orcamon files opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    output(p)


@dataclass(frozen=True)
class FilesRequest:
    """`files`: the job whose directory is grouped."""
    job: Job


class FilesAnswer(Answer):
    """`files`'s answer: the groups' counts and bytes, as a document and as
    lines."""


def _read(args, job: Job) -> FilesRequest:
    return FilesRequest(job=job)


def _render(answer: FilesAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code)


def list_files(request: FilesRequest) -> FilesAnswer:
    """The job's directory by family: counts and bytes, never a line per
    file. A numerical Hessian's thousands of `_D` gradients cost one line."""
    job = request.job
    directory = job.state.path
    inv = inventory.group_files(directory)
    doc = {
        "job": job.label,
        "dir": str(directory),
        "total_files": inv.total_files,
        "total_bytes": inv.total_bytes,
        "groups": [{"name": g.name, "files": g.files, "bytes": g.bytes} for g in inv.groups],
    }
    lines = [f"{g.name:<10} {g.files:>7} file(s)  {inventory.human_bytes(g.bytes):>10}"
             for g in inv.groups]
    lines.append(f"{'total':<10} {inv.total_files:>7} file(s)  "
                 f"{inventory.human_bytes(inv.total_bytes):>10}")
    for label, path in (("input", job.inp_path), ("log", job.out_path)):
        if path is not None and path.is_file():
            lines.append(f"{label:<10} {path.name}  "
                         f"{inventory.human_bytes(path.stat().st_size):>10}")
    return FilesAnswer(document=doc, lines=lines, code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The job's directory by family: counts and bytes."""
    return _render(list_files(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
