"""`chemchi run`: start ORCA, xtb or CREST on a job on this machine.
Everything about this command lives here.

Its handler is three steps in order: `_read` reads and validates the flags
into a `RunRequest`, `start_run` answers it -- `_work` makes every check and
starts the process (or only plans it for `--dry-run`), and `_answer` builds the
document and the lines -- and `_render` builds the `Result`. What the command prints before it refuses, and the refusal itself, come
out as they did."""
from __future__ import annotations

import argparse

import os
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...core import cache, commandjob, envfile, inputcheck, runner, steer
from ...core.chain import XTB_DOCK_BUILD
from ...core.job import Job
from ...core.resolve import ResolveError
from ...core.status import Status
from ..constants import EXIT_JOB_BAD, EXIT_USAGE
from ...core.parser import Program
from ._shared import (
    Answer, Kind,
    Command, Common, Result, UsageError, load_job, job_argument, no_focus, output, read_common,
)

NAME = "run"
HELP = "start ORCA on a job on this machine, after checking it"
EXAMPLE = "chemchi run opt/ts"


def _run_environment(opts: Common, env_file: str | None) -> tuple[Path, list[str] | None, dict]:
    """The environment `run` starts a job with: the `--env-file`,
    or the nearest `.chemchi.env` at or above the root, merged
    UNDER the process environment, so a one-off `XTBEXE=… chemchi run` wins
    on a clash. Returns `(the file looked for, its keys in order, the child's
    environment)`; the keys are None when the file does not exist, so the
    caller can say none was used. A malformed file is a `UsageError`; a file
    that does not exist is not an error."""
    source = (Path(env_file).expanduser() if env_file
              else (envfile.find(opts.root)
                    or opts.root / envfile.ENV_FILE_NAME))
    try:
        values = envfile.read(source)
    except envfile.EnvFileError as exc:
        raise UsageError(str(exc)) from None
    if values is None:
        return source, None, dict(os.environ)
    return source, list(values), {**values, **os.environ}


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $CHEMCHI_ORCA, or the env file, "
                        "else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $CHEMCHI_XTB, or the env file, "
                        "else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $CHEMCHI_CREST, or the env file, "
                        "else crest on PATH)")
    p.add_argument("--rerun", action="store_true",
                   help="run a job that has an output: the old one is kept as <stem>.out.N")
    p.add_argument("--local", action="store_true",
                   help="run here even where SLURM says this is not one of its nodes")
    p.add_argument("--dry-run", action="store_true",
                   help="check everything and say what would run; start nothing")
    p.add_argument("--settle", type=float, default=3.0, metavar="S",
                   help="seconds to watch for ORCA exiting at once (default: %(default)s)")
    p.add_argument("--env-file", metavar="FILE",
                   help="a KEY=VALUE environment file the job inherits (default: "
                        "<root>/.chemchi.env); the process environment wins on a clash")
    no_focus(p, noun="started")
    output(p, lines=False)


@dataclass
class RunRequest:
    program: str
    stem: str
    tokens: list[str] | None
    label: str
    path: Path
    file: Path
    binary: Path
    env_source: Path
    env_keys: list | None
    env: dict
    out: Path | None
    free: int | None
    previous: str | None
    warnings: list
    dry_run: bool
    settle: float
    no_focus: bool
    loader: Callable[[str], Job]
    refusal: str | None = None
    error_lines: list | None = None


@dataclass(frozen=True)
class RunAnswer(Answer):
    """`run`'s answer: the started or planned run as a document and as lines,
    or the check errors of a refused run, which print in both modes."""
    refused: bool = False


@dataclass
class _Started:
    dry_run: bool = False
    pid: int | None = None
    exited: int | None = None
    tail: list | None = None
    finished: bool = False
    focus_pid: int | None = None


def _first_free_output(out_path, stem: str) -> int:
    """The first free `<stem>.out.N`: the keepsake name a rerun leaves
    the old output under is itself never overwritten."""
    n = 1
    while out_path.with_name(f"{stem}.out.{n}").exists():
        n += 1
    return n


def _archive_output(out: Path, stem: str, start: int) -> str:
    """Atomically move `out` to the first free `<stem>.out.N` using hard-link
    creation so concurrent `--rerun` calls cannot clobber a keepsake or start
    a duplicate run."""
    n = start
    while True:
        candidate = out.with_name(f"{stem}.out.{n}")
        try:
            os.link(out, candidate)
        except FileExistsError:
            n += 1
            continue
        except FileNotFoundError:
            raise UsageError(
                f"{out.name} vanished while archiving: another run may have started"
            ) from None
        except OSError:
            os.replace(out, candidate)
            return str(candidate)
        out.unlink()
        return str(candidate)


def _read(args, job) -> RunRequest:  # noqa: C901, PLR0912, PLR0915
    """Step one: read and validate the flags into plain values, and refuse a
    run that must not start before anything is written."""
    program = job.state.program
    stem = job.state.stem
    tokens = None
    if program != Program.ORCA:
        # The job file is the command `run` starts; without one there is
        # nothing to run.
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, job.state.file_stem, program), program)
        if tokens is None:
            if program == Program.CREST:
                raise UsageError(f"{job.label} has no {stem}.toml job file: "
                                 f"write one with chemchi derive --crest RUNTYPE")
            raise UsageError(f"{job.label} has no {stem}.xtb job file: chemchi writes "
                             f"no xtb jobs; chemchi derive --crest ancopt writes a "
                             f"CREST optimization")
    opts = read_common(args)
    env_source, env_keys, env = _run_environment(opts, args.env_file)
    if not args.local:
        login = runner.slurm_login_node()
        if login is not None:
            raise UsageError(login)
    try:
        if program == Program.ORCA:
            binary = runner.find_orca(args.orca, env=env, env_file=env_source)
        else:
            binary = runner.find_program(program, getattr(args, program),
                                         env=env, env_file=env_source)
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    if program == Program.ORCA:
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.driver_pids(job.state.path, stem))
    else:
        if tokens is None:  # the check above refused a run with no job file
            raise UsageError(f"{job.label} has no job file to run")
        # An xtb or CREST run has no driver: its own process on the job's
        # coordinate file is the run.
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.program_pids(job.state.path, program,
                                          commandjob.match_tokens(tokens)))
    if running:
        raise UsageError(f"{job.label} is already running: chemchi stop it first, "
                         "if the person asks")
    if program == Program.ORCA:
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    else:
        result = commandjob.check_command_job(job)
    loader = lambda path: load_job(opts, str(path))
    error_lines = [f"error: {finding.message}" for finding in result.errors]
    if result.errors:
        n = len(result.errors)
        return RunRequest(program=program, stem=stem, tokens=tokens, label=job.label,
                      path=job.state.path, file=(job.inp_path if program == Program.ORCA else job.file), binary=binary,
                      env_source=env_source, env_keys=env_keys, env=env, out=None, free=None,
                      previous=None, warnings=[], dry_run=bool(args.dry_run),
                      settle=args.settle, no_focus=args.no_focus, loader=loader,
                      error_lines=error_lines,
                      refusal=f"the input has {n} error{'s' if n != 1 else ''}: "
                              f"fix them before running (chemchi check {job.label})")
    warnings = [f for f in result.warnings if f.code != "output_exists"]
    if program == Program.ORCA:
        nprocs = job.input.nprocs or 1
        if nprocs > 1 and shutil.which("mpirun") is None:
            raise UsageError(f"nprocs {nprocs} needs mpirun on PATH: "
                             "ORCA runs its parallel modules through it")

    # ORCA's output is its log path; an xtb or CREST run always writes
    # `<stem>.out`, whether or not discovery has found a log for it yet.
    out = job.out_path if program == Program.ORCA else job.state.path / f"{stem}.out"
    free = previous = None
    if out.exists():
        free = _first_free_output(out, stem)
        if not args.rerun:
            raise UsageError(f"{stem}.out exists: --rerun moves it to "
                             f"{stem}.out.{free} and runs again")
        previous = str(out.with_name(f"{stem}.out.{free}"))
    return RunRequest(program=program, stem=stem, tokens=tokens, label=job.label,
                  path=job.state.path, file=(job.inp_path if program == Program.ORCA else job.file), binary=binary,
                  env_source=env_source, env_keys=env_keys, env=env, out=out, free=free,
                  previous=previous, warnings=warnings, dry_run=bool(args.dry_run),
                  settle=args.settle, no_focus=args.no_focus, loader=loader)


def _output_to_use(req: RunRequest) -> Path:
    """The output a run that starts writes; a refused request carries none."""
    if req.out is None:
        raise UsageError("no output to write")
    return req.out


def _work(req: RunRequest) -> _Started:  # noqa: C901
    """Step two: plan the run (`--dry-run`) or start the process."""
    if req.dry_run:
        return _Started(dry_run=True, tail=[])
    out = _output_to_use(req)
    runner.clear_stopped_marker(req.path, req.stem)
    # A new run may get the old output's inode back after a folder is made
    # again: an entry from the previous run would then count its offset into
    # this one and skip the new output.
    try:
        cache.entry_path(out).unlink()
    except (OSError, TypeError):
        pass
    if req.previous is not None:
        req.previous = _archive_output(out, req.stem, req.free or 1)
    if req.program == Program.ORCA:
        pid, code, tail = runner.start_orca(req.binary, req.path, req.stem,
                                            req.settle, env=req.env)
    else:
        pid, code, tail = runner.start_program(req.binary, req.path, req.stem,
                                               req.tokens or [], req.settle,
                                               env=req.env)
    if code is not None:
        if code == 0:
            # A program that finished well inside the watch window left a job
            # that reads FINISHED: that is a success, not an early exit.
            # A reload that cannot resolve the job falls through to today's
            # refusal; a different job (a directory holding two) is not this
            # run's result either.
            try:
                done = req.loader(str(out))
            except (UsageError, ResolveError):
                done = None
            if (done is not None and done.label == req.label
                    and done.status is Status.FINISHED):
                return _Started(exited=code, tail=tail, finished=True)
        return _Started(exited=code, tail=tail)
    runner.write_pidfile(req.path, req.stem, pid, req.program)
    focus_pid = None
    if not req.no_focus:
        view = steer.current_view()
        if view is not None:
            file = req.file.resolve()
            if file.is_relative_to(view["root"]):
                steer.write_focus(view, file)
                focus_pid = view["pid"]
    return _Started(pid=pid, tail=tail, focus_pid=focus_pid)


def _answer(req: RunRequest, outcome: _Started) -> RunAnswer:
    """Build the document and the text lines from plain values."""
    name = "ORCA" if req.program == Program.ORCA else req.program
    doc = {
        "job": req.label, "dry_run": bool(req.dry_run),
        "orca": str(req.binary) if req.program == Program.ORCA else None,
        "program": req.program, "binary": str(req.binary),
        "output": str(req.out) if req.out is not None else None,
        "previous_output": req.previous,
        "env_file": str(req.env_source) if req.env_keys is not None else None,
        "env_keys": req.env_keys or [],
        "pid": outcome.pid, "exited": outcome.exited, "tail": outcome.tail or [],
        "warnings": [{"code": f.code, "message": f.message} for f in req.warnings],
        "focus_queued": outcome.focus_pid is not None,
    }
    tokens = req.tokens or []
    lines = [f"warning: {f.message}" for f in req.warnings]
    if outcome.dry_run:
        if req.env_keys is not None:
            keys = ", ".join(req.env_keys) if req.env_keys else "no keys"
            lines.append(f"env file: {req.env_source} (keys: {keys})")
        else:
            lines.append(f"env file: none (looked for {req.env_source})")
        if req.previous is not None:
            lines.append(f"would move {req.stem}.out to {req.stem}.out.{req.free}")
        if req.program == Program.ORCA:
            lines.append(f"would start: {req.binary} {req.stem}.inp in {req.path}")
        else:
            lines.append(f"would start: {req.binary} {shlex.join(tokens[1:])} "
                         f"in {req.path}")
        return RunAnswer(document=doc, lines=lines)
    lines += outcome.tail or []
    if outcome.finished:
        lines.append(f"{name} finished within {req.settle:g} s: "
                     f"chemchi show {req.label} has the result")
        return RunAnswer(document=doc, lines=lines)
    if outcome.exited is not None:
        message = (f"{name} exited with status {outcome.exited} within "
                   f"{req.settle:g} s; the output's last lines are above")
        if (req.program == Program.XTB and outcome.exited < 0
                and tokens[1:2] == ["dock"]):
            # No version is parsed: a docking killed by a signal is the build
            # without the fix, and the message names the requirement.
            message = (f"{name}'s docking was killed by signal "
                       f"{-outcome.exited}: it needs {XTB_DOCK_BUILD}")
        return RunAnswer(document=doc, lines=lines, code=EXIT_JOB_BAD, error=message)
    if req.program == Program.ORCA:
        lines.append(f"started {req.label}: pid {outcome.pid}, {req.binary} "
                     f"{req.stem}.inp, output {req.out}")
    else:
        lines.append(f"started {req.label}: pid {outcome.pid}, "
                     f"{req.binary} {shlex.join(tokens[1:])}, output {req.out}")
    if outcome.focus_pid is not None:
        lines.append(f"queued for the TUI (pid {outcome.focus_pid})")
    return RunAnswer(document=doc, lines=lines)


def start_run(req: RunRequest) -> RunAnswer:
    """Start the run the request asks for, or plan it for `--dry-run`, and
    answer with what happened. A refused run answers with its check errors
    and the refusal."""
    if req.refusal is not None:
        # The check errors go to standard output whatever `--json` says; the
        # refusal goes to standard error. No document is written.
        return RunAnswer(lines=req.error_lines, error=req.refusal, code=EXIT_USAGE,
                         refused=True)
    return _answer(req, _work(req))


def _render(answer: RunAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error,
                  kind=Kind.LINES_IN_JSON if answer.refused else Kind.UNCAPPED)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Start ORCA, xtb or CREST on this machine. Every refusal
    comes before anything is written, so the job's directory is untouched
    unless the run actually starts: a login node, no binary, a job already
    running, an input with errors, `nprocs` above 1 with no `mpirun`, or an
    output that is already there. An xtb or CREST job is started from the
    command its job file holds. `--rerun` keeps the old output as
    `<stem>.out.N`; `--dry-run` makes every check and starts nothing. The
    process is detached from this shell, and a program that dies within
    `--settle` seconds is reported with its output's tail: exit 1, or exit 0
    when it exited 0 and the job then reads `finished`."""
    return _render(start_run(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
