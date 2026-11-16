"""`orcamon clean`: delete a job's own scratch files. Everything about this
command lives here. It is refused on a remote root: it deletes on this
machine."""
from __future__ import annotations

import argparse

from dataclasses import dataclass

from ...core import inventory
from ...core.job import Job
from ..constants import EXIT_USAGE
from ._shared import (
    Answer, Kind,
    Command, Result, UsageError, orca_only, refuse_if_running, confirm, job_argument, output,
)

NAME = "clean"
HELP = ("delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); "
        "its input, output, Hessian, geometry and final .gbw stay")
EXAMPLE = "orcamon clean opt/ts --scratch --dry-run"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--scratch", action="store_true",
                   help="the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except <stem>.gbw, "
                        "<stem>*.tmp (required)")
    p.add_argument("--dry-run", action="store_true", help="say what would be removed; remove nothing")
    confirm(p, help_="confirm the deletion")
    output(p, lines=False)


@dataclass(frozen=True)
class CleanRequest:
    """`clean`: the job and the three flags that decide what is removed."""
    job: Job
    scratch: bool
    dry_run: bool
    yes: bool


class CleanAnswer(Answer):
    """`clean`'s answer: the files removed or that would be, as a document
    and as lines, or the refusal to delete without `--yes`."""


def _read(args, job: Job) -> CleanRequest:
    return CleanRequest(job=job, scratch=args.scratch, dry_run=args.dry_run,
                        yes=args.yes)


def _render(answer: CleanAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error, kind=Kind.UNCAPPED)


def clean_scratch(request: CleanRequest) -> CleanAnswer:
    """Delete the job's own scratch files (D9): the displaced-gradient,
    cosmo, gbw and tmp files directly in its directory, never `<stem>.gbw`,
    the final wavefunction a restart reads, and never its input, output,
    Hessian, geometry or another job's files. `--dry-run` names what would go
    and removes nothing; without `--yes` nothing is removed at all. A job
    that may still be running is refused even for `--dry-run`, so the answer
    is the same either way."""
    job, scratch, dry_run, yes = request.job, request.scratch, request.dry_run, request.yes
    orca_only(job, "clean")
    if not scratch:
        raise UsageError("clean removes only --scratch files; pass --scratch")
    refuse_if_running(job, "clean touches")
    files = inventory.scratch_files(job.state.path, job.state.stem)
    total = sum(path.stat().st_size for path in files)
    n = len(files)
    doc = {"job": job.label, "removed": n, "bytes": total,
           "dry_run": bool(dry_run), "files": [path.name for path in files]}
    if dry_run:
        lines = [f"would remove {n} file(s), {inventory.human_bytes(total)}"]
        return CleanAnswer(document=doc, lines=lines)
    if not yes:
        return CleanAnswer(code=EXIT_USAGE,
                           error="refusing to delete without --yes "
                                 "(use --dry-run to see what it would remove)")
    for path in files:
        path.unlink()
    lines = [f"removed {n} file(s), {inventory.human_bytes(total)}"]
    return CleanAnswer(document=doc, lines=lines)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Delete the job's own scratch files."""
    return _render(clean_scratch(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
