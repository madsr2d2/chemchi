"""`chemchi stop`: stop a job's run on this machine. Everything about this
command lives here. It is refused on a remote root: its processes are not on
the mirror."""
from __future__ import annotations

import argparse

from dataclasses import dataclass

from ...core import commandjob, runner
from ...core.job import Job
from ._shared import Answer, Command, Result, UsageError, job_argument, output, Kind
from ...core.parser import Program

NAME = "stop"
HELP = "stop a job's ORCA run on this machine: its whole process tree"
EXAMPLE = "chemchi stop opt/ts"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--grace", type=float, default=10.0, metavar="S",
                   help="seconds between SIGTERM and SIGKILL (default: %(default)s)")
    output(p, lines=False)


@dataclass(frozen=True)
class StopRequest:
    """`stop`: the job and the seconds between SIGTERM and SIGKILL."""
    job: Job
    grace: float


class StopAnswer(Answer):
    """`stop`'s answer: the processes terminated and killed, as a document
    and as lines."""


def _read(args, job: Job) -> StopRequest:
    return StopRequest(job=job, grace=args.grace)


def _render(answer: StopAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def stop_job(request: StopRequest) -> StopAnswer:
    """End a job's ORCA, xtb or CREST run on this machine: the
    `orca` driver running that job's input, or the `xtb`/`crest` processes
    on the coordinate file its command names, and their whole process trees,
    and nothing else -- SIGTERM to all of them, then SIGKILL to whatever
    outlives `--grace` seconds. A job SLURM runs is refused with the
    `scancel` command to use instead: its processes are not on this node for
    `stop` to find."""
    job, grace = request.job, request.grace
    program = job.state.program
    stem = job.state.stem
    if job.liveness is not None and job.liveness.source == "slurm" and job.liveness.sched_id:
        raise UsageError(f"{job.label} runs under SLURM as job {job.liveness.sched_id}: "
                         f"stop it with scancel {job.liveness.sched_id}")
    if program == Program.ORCA:
        roots = runner.driver_pids(job.state.path, stem)
        if not roots:
            raise UsageError(f"{job.label} is not running: no ORCA in {job.state.path} "
                             f"names {stem}.inp")
    else:
        # An xtb or CREST job file names the coordinate file directly; a run
        # found from its log alone says it in the log, and one whose first
        # output is not written yet keeps the fixed name `run` writes.
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, job.state.file_stem, program), program)
        if tokens is not None:
            needed = commandjob.match_tokens(tokens)
            label_coord = " ".join(needed)
        else:
            label_coord = getattr(job.state, "coordinate_file", None) or "job.xyz"
            needed = (label_coord,)
        roots = runner.program_pids(job.state.path, program, needed)
        if not roots:
            raise UsageError(f"{job.label} is not running: no {program} in "
                             f"{job.state.path} runs {label_coord}")
    try:
        terminated, killed = runner.stop_tree(roots, grace)
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    runner.write_stopped_marker(job.state.path, stem)
    doc = {"job": job.label, "terminated": terminated, "killed": killed}
    n = len(terminated)
    lines = [f"stopped {job.label}: SIGTERM to {n} process{'es' if n != 1 else ''} "
             f"({', '.join(map(str, terminated))})"]
    if killed:
        m = len(killed)
        lines.append(f"SIGKILL to {m} that outlived {grace:g} s "
                     f"({', '.join(map(str, killed))})")
    return StopAnswer(document=doc, lines=lines)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """End a job's run on this machine: its processes and their trees."""
    return _render(stop_job(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
