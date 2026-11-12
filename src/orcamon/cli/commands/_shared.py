"""What every command module shares: the result and its emitter, the job
loader, the argument groups and the small helpers more than one command uses.

A command module declares its name, help line and example, the function that
adds its arguments, its handler and two facts -- whether it takes a JOB and
whether it is refused on a remote root. Its handler reads its flags into plain
values, does the work and returns a `Result`; the shared emitter prints it.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

from ...core import cache, envfile, remote
from ...core.discovery import JobRef
from ...core.job import Job
from ...core.liveness import LivenessProbe, lookup, make_probe
from ...core.report import describe_point
from ...core.resolve import ResolveError, resolve
from ...core.status import PROGRAM_NAMES, Status, may_still_run
from ...core.parser import Program
from ..constants import (
    DEFAULT_MAX_LINES, EXIT_JOB_BAD, EXIT_OK, EXIT_USAGE, POINT_HELP, SCHEMA,
)

BAD = frozenset({Status.FAILED.value, Status.STOPPED.value})

Formatter = argparse.RawDescriptionHelpFormatter


class UsageError(Exception):
    """Exit 2 with this message on stderr."""


class Kind(Enum):
    """How a result prints. A command picks one, so an answer's shape is a
    named choice rather than a combination of flags two commands can make
    differently."""
    # The document under `--json`, else its lines cut to `--max-lines`.
    CAPPED = "capped"
    # The document under `--json`, else every line.
    UNCAPPED = "uncapped"
    # Text written verbatim, for an answer that is not a list of lines
    # (`skill`'s skill text, `snapshot`'s structure).
    TEXT = "text"
    # The lines in both modes, for a refusal that has no document and must
    # still be read under `--json` (`run`'s input errors).
    LINES_IN_JSON = "lines in json"
    # The error alone, with no `orcamon:` prefix: a missing extra (`tui`,
    # `snapshot`) and `skill --file` with an unknown name.
    UNPREFIXED_ERROR = "unprefixed error"
    # The document and the lines as usual, but the error only in text mode:
    # `focus` refuses a request in its document under `--json`.
    QUIET_ERROR = "quiet error"


@dataclass
class Result:
    """What a handler returns: how it prints (`kind`), the JSON document (or
    None), the text lines or verbatim text (or None), the exit code and an
    optional error message printed after the body."""
    kind: Kind = Kind.CAPPED
    doc: dict | None = None
    lines: list[str] | None = None
    text: str | None = None
    code: int = EXIT_OK
    error: str | None = None


@dataclass(frozen=True)
class Command:
    """One command module's declaration. The parser builder walks a list of
    these; the shared runner calls the handler and emits its result."""
    name: str
    help: str
    example: str
    add_arguments: Callable[[argparse.ArgumentParser], None]
    handler: Callable
    takes_job: bool = False
    remote_refused: bool = False


# --- the emitter ------------------------------------------------------------


class Out:
    """Collects text lines; the emitter prints at most `max_lines` of them and
    when it has to cut, the last line says how many were dropped and how to see
    them."""

    def __init__(self, max_lines: int | None):
        self.max_lines = max_lines
        self.lines: list[str] = []

    def __call__(self, text: str = "") -> None:
        self.lines.extend(text.split("\n"))

    def flush(self) -> None:
        lines = self.lines
        if self.max_lines is not None and len(lines) > self.max_lines:
            dropped = len(lines) - (self.max_lines - 1)
            lines = lines[: self.max_lines - 1] + [
                f"... {dropped} more lines (raise --max-lines, or use --json)"
            ]
        if lines:
            sys.stdout.write("\n".join(lines) + "\n")
        self.lines = []


def emit_json(doc: dict) -> None:
    sys.stdout.write(json.dumps({"schema": SCHEMA, **doc}, indent=None, separators=(",", ":")) + "\n")


def error(message: str) -> int:
    print(f"orcamon: {message}", file=sys.stderr)
    return EXIT_USAGE


def emit(args, result: Result) -> int:
    """Print a handler's result as its kind says: the document under `--json`
    or its kind's text; then the error unless its kind keeps it out of the
    document's mode. Returns the code."""
    json_mode = getattr(args, "json", False)
    kind = result.kind
    doc = result.doc if json_mode else None
    if kind is Kind.TEXT:
        sys.stdout.write(result.text or "")
    elif doc is not None:
        emit_json(doc)
    elif result.lines is not None and (not json_mode or kind is Kind.LINES_IN_JSON):
        cap = getattr(args, "max_lines", None) if kind is Kind.CAPPED else None
        out = Out(cap)
        for line in result.lines:
            out(line)
        out.flush()
    if result.error is not None and not (
            json_mode and doc is not None and kind is Kind.QUIET_ERROR):
        prefix = "" if kind is Kind.UNPREFIXED_ERROR else "orcamon: "
        print(f"{prefix}{result.error}", file=sys.stderr)
    return result.code


def runner_for(cmd: Command) -> Callable:
    """The function the parser stores as `args.func`: load the JOB a command
    declares (exit 2 when it resolves to none or several), call the handler,
    turn a usage error into exit 2, and emit the result."""
    def run(args) -> int:
        try:
            if cmd.takes_job:
                job = load_job(read_common(args), args.job)
                result = cmd.handler(args, job)
            else:
                result = cmd.handler(args)
        except (ResolveError, UsageError) as exc:
            return error(str(exc))
        return emit(args, result)

    run.remote_refused = cmd.remote_refused
    run.takes_job = cmd.takes_job
    run.__name__ = f"run_{cmd.name}"
    run.__doc__ = cmd.handler.__doc__
    return run


def add_command(sub, cmd: Command) -> argparse.ArgumentParser:
    """One subcommand parser, built from its module's declaration. Its own
    copy of the shared options defaults to SUPPRESS."""
    p = sub.add_parser(cmd.name, help=cmd.help,
                       description=f"{cmd.help}\n\nexample: {cmd.example}",
                       formatter_class=Formatter)
    common(p, suppress=True)
    cmd.add_arguments(p)
    p.set_defaults(func=runner_for(cmd), example=cmd.example)
    return p


# --- the shared argument groups ---------------------------------------------


def common(parser: argparse.ArgumentParser, suppress: bool) -> None:
    """Options every command accepts, before or after its name. The copy on
    each subcommand defaults to SUPPRESS, so an option given before the
    command is not overwritten by the subcommand's default."""
    from ...core import liveness
    from ...core.status import QUIET_AFTER_S

    d = (lambda v: argparse.SUPPRESS) if suppress else (lambda v: v)
    parser.add_argument("--root", default=d(os.environ.get("ORCAMON_ROOT", ".")), metavar="DIR",
                        help="where jobs are looked for (default: $ORCAMON_ROOT or .)")
    parser.add_argument("--liveness", choices=("auto", *liveness.probes()), default=d("auto"),
                        help="how a job is known to be running (default: auto)")
    parser.add_argument("--quiet-after", type=float, default=d(QUIET_AFTER_S), metavar="S",
                        help=f"seconds without output before a job of unknown liveness "
                             f"is called quiet (default: {QUIET_AFTER_S:g})")
    parser.add_argument("--no-cache", action="store_true", default=d(False),
                        help="parse every output from scratch; neither read nor write the state cache")


def output(parser: argparse.ArgumentParser, lines: bool = True) -> None:
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    if lines:
        parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES, metavar="N",
                            help="cap on text output lines (default: %(default)s)")


def job_argument(parser: argparse.ArgumentParser, many: bool = False) -> None:
    parser.add_argument("job", nargs="+" if many else None, metavar="JOB",
                        help="a job directory, a .inp/.out file, or (part of) a job's label")


# The geometry address: `--cycle`, `--step` and `--point`. A command that takes
# them says which and in what order; a command whose help wording differs
# passes it, so every `--help` stays byte-identical.
_GEOMETRY_ARGUMENTS = {
    "cycle": ("C", "optimization cycle (within --step for a scan)"),
    "step": ("S", "scan step (its last cycle unless --cycle)"),
    "point": ("N", POINT_HELP),
}


def geometry_address(parser: argparse.ArgumentParser, order=("cycle", "step", "point"),
                     prefix: str = "", help_map: dict | None = None) -> None:
    """`--cycle`, `--step` and `--point`, in `order`. `prefix` makes the A and
    B form `compare` uses (`a-`, `b-`); `help_map` overrides a help line whose
    wording differs there. `focus` lists `--point` first on purpose: a point
    is its primary address, so that difference is deliberate."""
    for key in order:
        metavar, help_ = _GEOMETRY_ARGUMENTS[key]
        if help_map is not None and key in help_map:
            help_ = help_map[key]
        parser.add_argument(f"--{prefix}{key}", type=int, metavar=metavar, help=help_)


# The draft target and the replace pair. Each option is declared once here;
# a command adds it to the parser or to the mutually-exclusive group its
# arguments hold today. Only `dock` passes its own `--draft` help, because
# with `--add` its folder may already exist; `run` names the started job
# rather than a new one.
# No file names: `derive --crest` writes `job.toml`, `job.xyz` and maybe
# `job.xcontrol` into the same kind of new directory, and one sentence has to
# be true for every mode of every command that takes `--draft`.
DRAFT_HELP = "write a new job into DIR, which must not exist"
NOTE_HELP = ("the draft's own Note: one comment line per line of TEXT (at most two "
             "lines), written after its Provenance lines and before its keywords; the "
             "source's Note is not copied")
NO_FOCUS_HELP = "do not show the {noun} job in the person's TUI"
REPLACE_HELP = "replace the source job's {noun} in place (needs --yes)"
YES_HELP = "with --replace: confirm the overwrite"


def draft_target(container, *, required: bool = False, help_: str | None = None,
                 note_on=None) -> None:
    """`--draft` on `container` (a parser or one of its mutually exclusive
    groups), and `--note` on `note_on` -- the parser that owns the group,
    because a note is not another way to write the job, so it must not join a
    group that is exactly-one-of. `container` takes the note when it is the
    parser itself and no `note_on` is given (`new`)."""
    container.add_argument("--draft", metavar="DIR", required=required,
                           help=DRAFT_HELP if help_ is None else help_)
    (container if note_on is None else note_on).add_argument(
        "--note", metavar="TEXT", help=NOTE_HELP)


def no_focus(container, *, noun: str = "new") -> None:
    container.add_argument("--no-focus", action="store_true",
                           help=NO_FOCUS_HELP.format(noun=noun))


def replace_target(container, *, noun: str = "geometry") -> None:
    container.add_argument("--replace", action="store_true",
                           help=REPLACE_HELP.format(noun=noun))


def confirm(container, *, help_: str | None = None) -> None:
    container.add_argument("--yes", action="store_true",
                           help=YES_HELP if help_ is None else help_)


# --- the shared wrapper and helpers -----------------------------------------


@dataclass(frozen=True)
class Common:
    """The options every command takes, read once from the parsed command
    line: where jobs are looked for, how a running job is known, and the
    mirror of a remote root when the command was pointed at one. A handler
    reads it in its first step and the work below loads jobs through it."""
    root: Path
    liveness: str
    quiet_after: float
    no_cache: bool
    mirror: remote.Mirror | None = None


def read_common(args) -> Common:
    return Common(Path(args.root).expanduser(), args.liveness, args.quiet_after,
                  args.no_cache, getattr(args, "mirror", None))


def liveness_probe(opts: Common) -> LivenessProbe:
    if opts.mirror is not None:
        return opts.mirror.probe(opts.liveness, opts.quiet_after)
    return make_probe(opts.liveness, quiet_after=opts.quiet_after)


def root_environment(opts: Common) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run` (ADR-0009): the nearest `.orcamon.env` at or above the root
    (ADR-0025), merged UNDER the process environment so the process still
    wins on a clash. Returns `(the file looked for, the mapping)`. A
    malformed file is a `UsageError`, as it is for `run`; a missing one is
    not an error."""
    path = envfile.find(opts.root) or opts.root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError as exc:
        raise UsageError(str(exc)) from None
    return path, {**(values or {}), **os.environ}


def external_xtb(opts: Common, job: Job) -> dict | None:
    """The environment ORCA would give a job's external xtb (D11): `{"value",
    "source"}` -- the process environment's `XTBEXE`, or the root's
    `.orcamon.env` one (`source` its path), or `{"value": None, "source":
    None}` when neither sets it. None when the job has no ORCA input or does
    not call xtb, so the line is shown only where it means something."""
    from ...core.orca_input import uses_external_xtb

    inp = job.input
    if job.state.program != Program.ORCA or inp is None or not uses_external_xtb(inp):
        return None
    process = os.environ.get("XTBEXE")
    if process:
        return {"value": process, "source": "process"}
    path = envfile.find(opts.root) or opts.root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError:
        # `run` refuses a malformed file; `show`/`check` must still answer,
        # so the line falls back to naming no file value.
        values = None
    if values is not None and "XTBEXE" in values:
        return {"value": values["XTBEXE"], "source": str(path)}
    return {"value": None, "source": None}


def external_xtb_text(info: dict, run: bool | None = None) -> str:
    """The one informational line `check` and `show` print for an external
    xtb job. `run` is what the job's own output says its run did -- True (the
    output carries ORCA's line for `XTBEXE`) or False (it shows xtb's banner
    with no such line) -- and the line is then that fact about the past.
    `run` None means the output cannot say: the line then names the effective
    `XTBEXE`, the binary a run started now would call, its env-file source
    when it has one, or `unset`. Information, never an attention flag."""
    if run is True:
        return "external xtb  this run had XTBEXE set"
    if run is False:
        return "external xtb  this run used ORCA's own xtb"
    if info["value"] is None:
        return "external xtb  XTBEXE unset"
    origin = (f" (from {info['source']})"
              if info["source"] and info["source"] != "process" else "")
    return f"external xtb  XTBEXE={info['value']}{origin}"


def _first_job(args):
    """The first JOB argument of a command, a string or the head of a list."""
    job = getattr(args, "job", None)
    if isinstance(job, list):
        job = job[0] if job else None
    if not isinstance(job, str):
        job = getattr(args, "host", None)
    return job if isinstance(job, str) else None


def _mirror_job_args(args, mirror: remote.Mirror) -> None:
    """Every JOB argument under the remote root as its mirror path (D6), so
    the remote path a person typed and the mirror path `orcamon view` prints
    both work."""
    remote_root = mirror.remote_root
    if remote_root is None:
        return
    prefix = remote_root if remote_root.endswith("/") else remote_root + "/"

    def local(arg: str) -> str:
        if arg == remote_root or arg.startswith(prefix):
            found = mirror.local_path(arg)
            if found is not None:
                return str(found)
        return arg

    job = getattr(args, "job", None)
    if isinstance(job, list):
        args.job = [local(arg) for arg in job]
    elif isinstance(job, str):
        args.job = local(job)


def attach_remote(args) -> int | None:
    """Point a command at the mirror of a remote root, or refuse (D6, D7, D9).

    `--root HOST:PATH` and a JOB argument inside a mirror both name a remote
    root; anything else takes today's local path unchanged (D15). A read
    command syncs first unless the mirror is fresh, then its JOB arguments are
    rewritten to mirror paths, so the rest of the command does not know."""
    command = getattr(args, "command", None)
    if command is None or command in ("view", "skill", "connect"):
        return None
    spec = remote.parse_spec(getattr(args, "tui_root", None) or args.root)
    if spec is not None:
        mirror = remote.Mirror(spec)
    else:
        first = _first_job(args)
        mirror = remote.Mirror.containing(first) if first is not None else None
    if mirror is None:
        return None
    # A command declares for itself whether it is refused on a remote root.
    if getattr(getattr(args, "func", None), "remote_refused", False):
        return error(f"`orcamon {command}` works only on a local root for now: "
                     f"{mirror.spec} is a mirror of another machine")
    args.mirror = mirror
    args.root = str(mirror.root)
    if getattr(args, "tui_root", None):
        args.tui_root = str(mirror.root)
    if command == "tui":
        return None  # the TUI opens the connection itself, where a prompt can be answered

    def progress(done: int, total: int) -> None:
        if total >= 16_000_000:
            print(f"orcamon: mirroring {mirror.spec}: {done / 1e6:.0f} of {total / 1e6:.0f} MB",
                  file=sys.stderr)

    try:
        mirror.sync(max_age=remote.FRESH_S, progress=progress)
    except remote.RemoteError as exc:
        return error(str(exc))
    _mirror_job_args(args, mirror)
    return None


def load_ref(ref: JobRef, probe: LivenessProbe, snapshot, opts: Common, now=None) -> Job:
    job = Job.from_ref(ref, opts.root)
    use_cache = not opts.no_cache
    restored = use_cache and cache.restore(job.parser)
    offset = job.state.offset
    job.refresh(lookup(snapshot, probe, ref.path, ref.stem, program=job.state.program),
                now=now, quiet_after=opts.quiet_after)
    # Saved only when this call read something: an unchanged finished job
    # costs one stat and one small entry read, and writes nothing.
    if use_cache and (not restored or job.state.offset != offset):
        cache.save(job.parser)
    return job


def load_job(opts: Common, arg: str, exclude=()) -> Job:
    ref = resolve(arg, opts.root, exclude=exclude)
    probe = liveness_probe(opts)
    return load_ref(ref, probe, probe.snapshot([ref.path]), opts)


def draft_loader(opts: Common):
    """The loader the command tier hands the core draft operation, so
    `--no-cache` and the liveness options are honoured when a written draft
    is loaded (D5)."""
    return lambda path: load_job(opts, str(path))


def draft_exit(findings) -> int:
    """The one rule for a written draft or a replaced seed: a check error
    exits 1 and the files are kept (D5)."""
    return EXIT_JOB_BAD if findings.errors else EXIT_OK


def seed_hessian(opts: Common, ref: str) -> tuple[Path, str]:
    """The finished `<stem>.hess` a `--inhess` JOB names (D17), and its path as
    text: what `derive` and `displace` write into a draft's `%geom` block. A
    job with no `<stem>.hess`, or no such job, is a `UsageError`."""
    try:
        hjob = load_job(opts, ref)
    except ResolveError as exc:
        raise UsageError(str(exc)) from None
    hess = hjob.state.path / f"{hjob.state.stem}.hess"
    if not hess.is_file():
        raise UsageError(f"{hjob.label} has no {hess.name}: "
                         "--inhess reads a finished Hessian")
    return hess.resolve(), str(hess)


def job_exit(job: Job) -> int:
    return EXIT_JOB_BAD if job.status.value in BAD else EXIT_OK


def orca_only(job: Job, command: str) -> None:
    """Refuse a command that reads or writes an ORCA input or ORCA's own
    error markers on another program's run (D11): there is no `<stem>.inp`
    to check or run, and no ORCA error line to scan. The message names the
    run's program and, for `input` and `errors`, where to look instead."""
    if job.state.program == Program.ORCA:
        return
    message = (f"{command} works on ORCA jobs; {job.label} is a "
               f"{PROGRAM_NAMES[job.state.program]} job")
    command_line = getattr(job.state, "command_line", None)
    if command == "input" and command_line is not None:
        message += f" (its command: {command_line})"
    if command == "errors":
        message += "; show lists its crash lines"
    raise UsageError(message)


def refuse_if_running(job: Job, what: str) -> None:
    """Refuse a write or a delete when the job may still be running; the rule
    is `status.may_still_run` (D18)."""
    if may_still_run(job):
        raise UsageError(
            f"{job.label} is {job.status.value}: {what} only a job that is not running; "
            f"orcamon stop it first if the person asks (a quiet job's liveness is unknown: "
            f"--liveness process reads this machine's processes)")


def rerun_hint(job: Job) -> str:
    """The command that keeps a replaced job's old output as `.out.N`: the
    label is shell-quoted, a label may hold spaces. `edit` and `derive` both
    print it, in the text line and as the JSON `next` value, so an agent can
    run what it reads."""
    return f"orcamon run {shlex.quote(job.label)} --rerun"


# --- helpers more than one command uses -------------------------------------


def progress_text(r) -> str:
    # An IRC's progress is its two directions, in points, and lives in the
    # parsed rows rather than in the job's cycle.
    if r._path_progress is not None:
        return r._path_progress
    if r.scan_step is not None:
        total = f"/{r.scan_total}" if r.scan_total else ""
        return f"step {r.scan_step}{total}·{r.cycle or 0}"
    if r.cycle:
        return f"cyc {r.cycle}" + (f"/{r.max_cycles}" if r.max_cycles else "")
    return "-"


def _find_point(state, step: int | None, cycle: int | None):
    """The point asked for, and the name it was asked by. Raises UsageError
    when the point was never reached or has fallen out of the history."""
    if step is None and cycle is None:
        for p in reversed(state.points):
            if p.atoms:
                return p, "latest"
        return None, "latest"
    if step is not None and cycle is None:
        p = state.scan.points.get(step)
        if p is None:
            raise UsageError(f"scan step {step}: not reached (steps {_range(sorted(state.scan.points))})")
        return p, f"scan step {step}"
    key = (step, cycle)
    for p in state.points:
        if p.key == key:
            return p, describe_point(p)
    name = f"scan step {step} · cycle {cycle}" if step is not None else f"cycle {cycle}"
    kept = [p.cycle for p in state.points if p.scan_step == step]
    raise UsageError(f"{name}: not in the kept history (cycles {_range(kept)})")


def _range(values) -> str:
    return f"{values[0]}-{values[-1]}" if values else "none"


def path_point(job: Job, n: int):
    """The path point the signed IRC point, NEB image, ensemble conformer or
    DOCKER structure `n` names. Refused with the path's range when there is no
    path or no such point, and by label when its geometry has not been written
    yet."""
    from ...core import paths

    view = paths.reaction_path(job)
    if view is None:
        raise UsageError("--point needs an IRC, an NEB or a finished CREST ensemble, or an "
                         "ORCA-DOCKER pose set; this job has none")
    point = next((p for p in view.points if p.index == n), None)
    if point is None:
        first, last = view.points[0], view.points[-1]
        raise UsageError(f"point {n} is not on the path (points {first.index} to {last.index})")
    if not point.atoms:
        raise UsageError(f"{point.label}: geometry not written yet")
    return point


@dataclass(frozen=True)
class Address:
    """The geometry a command's `--cycle`, `--step` and `--point` name, read
    once from the parsed command line. All unset is the latest geometry."""
    cycle: int | None = None
    step: int | None = None
    point: int | None = None


def read_address(args, side: str | None = None) -> Address:
    """A command's geometry address; `side` picks one of `compare`'s two. A
    member the command does not take reads as unset."""
    prefix = f"{side}_" if side else ""
    return Address(*(getattr(args, prefix + name, None) for name in ("cycle", "step", "point")))


def requested_point(job: Job, where: Address = Address(), whole_system: bool = True):
    """The point `geom`'s and `measure`'s flags name: `--point`, the
    `--step`/`--cycle` pair, or the latest the log printed -- falling back to
    the geometry file the job wrote or its input, never to another cycle's
    coordinates. On a multilayer job whose log printed only a subsystem the
    point is the whole-system geometry unless `whole_system=False`. Raises
    UsageError when there is none."""
    state = job.state
    if where.point is not None:
        if where.cycle is not None or where.step is not None:
            raise UsageError("--point cannot be combined with --cycle or --step")
        point = path_point(job, where.point)
        asked = describe_point(point)
    else:
        point, asked = _find_point(state, where.step, where.cycle)
        if whole_system and job.file_geometry is not None and job.geometry_is_partial():
            # The log printed only a QM subsystem: every point is the whole
            # system orcamon has, numbered as ORCA numbers it, and named by its
            # source -- the same geometry the TUI draws (D1-D3). A log that
            # printed nothing is not partial: an addressed cycle stays refused.
            point = job.file_geometry
        if point is None and job.file_geometry is not None:
            # Nothing printed, but the job wrote a geometry file (SOLVATOR) or
            # has an input geometry. It is named as such, never as a cycle.
            point = job.file_geometry
        if point is None:
            raise UsageError("no coordinates printed yet, and no geometry file to read")
    if not point.atoms:
        history = list(state.points)
        i = next((k for k, p in enumerate(history) if p is point), len(history))
        earlier = next((p for p in reversed(history[:i]) if p.atoms), None)
        hint = f"; nearest earlier with coordinates: {describe_point(earlier)}" if earlier else ""
        raise UsageError(f"{describe_point(point) or asked}: coordinates not printed{hint}")
    return point


def point_doc(point) -> dict:
    """The JSON `point` block every command that reports a geometry shares."""
    return {"scan_step": point.scan_step, "cycle": point.cycle,
            "energy_eh": point.energy, "energy_label": point.energy_label,
            "source": getattr(point, "source", "output")}


def no_tui() -> str:
    """The refusal `view` and `focus` share when no TUI is live on this host
    (D4)."""
    from ...core import steer

    return (f"no orcamon TUI is running for this user on {steer.host_name()}; "
            "ask the person to start `orcamon tui`")


def written_run_types(keywords: str | None, template) -> set:
    """The run types of the `!` line a draft will carry: `--keywords` when
    given, the source input's own otherwise. Shared by `derive`'s relaxed-scan
    check and `displace --draft`'s optimizer check."""
    from ...core.orca_input import parse_input

    if keywords is not None:
        line = keywords.strip()
        run_types = parse_input(line if line.startswith("!") else f"! {line}").run_types
    else:
        run_types = template.input.run_types if template.input is not None else []
    return {r.lower() for r in run_types}
