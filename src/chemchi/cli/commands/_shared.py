"""What every command module shares: the result and its emitter, the job
loader, the argument groups and the small helpers more than one command uses.

A command module declares its name, help line and example, the function that
adds its arguments, its handler and three facts -- whether it takes a JOB,
whether that JOB may be a structure file, and whether it is refused on a
remote root. A handler reads its flags into plain
values, does the work and returns a `Result`; the shared emitter prints it. A
command the chain reads in-process instead reads its flags into a
`core.reads` request and wraps that module's answer in a `Result`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Protocol, cast

from ...core import envfile, jobload, remote
from ...core.discovery import JobRef
from ...core.errors import UsageError
from ...core.job import Job
from ...core.liveness import LivenessProbe, make_probe
from ...core.inputcheck import InputCheck
from ...core.points import Address
from ...core.report import JobReport
from ...core.report import external_xtb_text as _external_xtb_text
from ...core.report import external_xtb as _external_xtb
from ...core.resolve import ResolveError
from ...core.status import BAD, PROGRAM_NAMES, may_still_run
from ...core.parser import Program
from ..constants import (
    DEFAULT_MAX_LINES, EXIT_JOB_BAD, EXIT_OK, EXIT_USAGE, POINT_HELP, SCHEMA,
)

Formatter = argparse.RawDescriptionHelpFormatter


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
    # The error alone, with no `chemchi:` prefix: a missing extra (`tui`,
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
class Answer:
    """What a command's work returns before it is rendered: the JSON document
    and the text lines, the two renderings of one answer, the exit code and a
    refusal's message. A command whose answer holds more subclasses it."""
    document: dict | None = None
    lines: list | None = None
    code: int = EXIT_OK
    error: str | None = None


@dataclass(frozen=True)
class Command:
    """One command module's declaration. The parser builder walks a list of
    these; the shared runner calls the handler and emits its result.

    `takes_structure` is a command's own statement that its JOB may be a
    structure file, which reaches the handler with no job; every other
    command's JOB is resolved as a job."""
    name: str
    help: str
    example: str
    add_arguments: Callable[[argparse.ArgumentParser], None]
    handler: Callable
    takes_job: bool = False
    takes_structure: bool = False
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
    print(f"chemchi: {message}", file=sys.stderr)
    return EXIT_USAGE


def emit(args: argparse.Namespace, result: Result) -> int:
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
        prefix = "" if kind is Kind.UNPREFIXED_ERROR else "chemchi: "
        print(f"{prefix}{result.error}", file=sys.stderr)
    return result.code


class _CommandRunner(Protocol):
    """The runner the parser stores as `args.func`, with the two facts a
    remote root reads off it."""
    remote_refused: bool
    takes_job: bool
    __name__: str
    __doc__: str | None

    def __call__(self, args) -> int: ...


def runner_for(cmd: Command) -> Callable:
    """The function the parser stores as `args.func`: load the JOB a command
    declares (exit 2 when it resolves to none or several), call the handler,
    turn a usage error into exit 2, and emit the result."""
    def run(args) -> int:
        try:
            if cmd.takes_job:
                # A command that declares `takes_structure` reads a structure
                # file itself, so a `.xyz` target loads no job and no root
                # discovery runs; every other command's JOB must resolve to a
                # job and is refused otherwise.
                structure = False
                if cmd.takes_structure:
                    from ...core.geometry import structure_suffix

                    target = args.job
                    structure = (isinstance(target, str)
                                 and structure_suffix(Path(target)) is not None)
                job = None if structure else load_job(read_common(args), args.job)
                result = cmd.handler(args, job)
            else:
                result = cmd.handler(args)
        except (ResolveError, UsageError) as exc:
            return error(str(exc))
        return emit(args, result)

    runner = cast(_CommandRunner, run)
    runner.remote_refused = cmd.remote_refused
    runner.takes_job = cmd.takes_job
    runner.__name__ = f"run_{cmd.name}"
    runner.__doc__ = cmd.handler.__doc__
    return run


def subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """Subcommand name -> its parser, in registration order."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def add_command(sub: argparse._SubParsersAction, cmd: Command) -> argparse.ArgumentParser:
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
    from ...core.liveness import QUIET_AFTER_S

    d = (lambda v: argparse.SUPPRESS) if suppress else (lambda v: v)
    parser.add_argument("--root", default=d(os.environ.get("CHEMCHI_ROOT", ".")), metavar="DIR",
                        help="where jobs are looked for (default: $CHEMCHI_ROOT or .)")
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


# One value of a multi-value `--atoms`: atom numbers and ranges, comma- or
# space-separated.
_ATOM_VALUE_RE = re.compile(r"[\d,:\s]+")


class AtomValues(argparse.Action):
    """`--atoms ATOM [ATOM ...]`: several values per use, each made of atom
    numbers. A flag that takes several values takes every word after it, so
    a JOB written after it would be read as atoms and argparse would say only
    that JOB is missing; a value that is not atom numbers is refused here
    instead, naming the order that works. `append=True` keeps one list per
    use, for a flag that may be repeated."""

    def __init__(self, *args: Any, append: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.append = append

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace,
                 values: object, option_string: str | None = None) -> None:
        words = list(values) if isinstance(values, list) else [str(values)]
        for word in words:
            if not _ATOM_VALUE_RE.fullmatch(word):
                raise argparse.ArgumentError(
                    self, f"{word!r} is not an atom number: put JOB before {option_string}")
        if self.append:
            setattr(namespace, self.dest, [*(getattr(namespace, self.dest, None) or []), words])
        else:
            setattr(namespace, self.dest, words)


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


def geometry_address(parser: argparse.ArgumentParser
                     | argparse._MutuallyExclusiveGroup,
                     order: tuple = ("cycle", "step", "point"),
                     prefix: str = "",
                     help_map: dict | None = None) -> None:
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


def draft_target(container: argparse.ArgumentParser | argparse._MutuallyExclusiveGroup,
                 *, required: bool = False, help_: str | None = None,
                 note_on: argparse.ArgumentParser
                 | argparse._MutuallyExclusiveGroup | None = None) -> None:
    """`--draft` on `container` (a parser or one of its mutually exclusive
    groups), and `--note` on `note_on` -- the parser that owns the group,
    because a note is not another way to write the job, so it must not join a
    group that is exactly-one-of. `container` takes the note when it is the
    parser itself and no `note_on` is given (`new`)."""
    container.add_argument("--draft", metavar="DIR", required=required,
                           help=DRAFT_HELP if help_ is None else help_)
    (container if note_on is None else note_on).add_argument(
        "--note", metavar="TEXT", help=NOTE_HELP)


def no_focus(container: argparse.ArgumentParser
             | argparse._MutuallyExclusiveGroup, *, noun: str = "new") -> None:
    container.add_argument("--no-focus", action="store_true",
                           help=NO_FOCUS_HELP.format(noun=noun))


def replace_target(container: argparse.ArgumentParser
                   | argparse._MutuallyExclusiveGroup, *,
                   noun: str = "geometry") -> None:
    container.add_argument("--replace", action="store_true",
                           help=REPLACE_HELP.format(noun=noun))


def confirm(container: argparse.ArgumentParser
            | argparse._MutuallyExclusiveGroup, *,
            help_: str | None = None) -> None:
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


def read_common(args: argparse.Namespace) -> Common:
    return Common(Path(args.root).expanduser(), args.liveness, args.quiet_after,
                  args.no_cache, getattr(args, "mirror", None))


def liveness_probe(opts: Common) -> LivenessProbe:
    if opts.mirror is not None:
        return opts.mirror.probe(opts.liveness, opts.quiet_after)
    return make_probe(opts.liveness, quiet_after=opts.quiet_after)


def root_environment(opts: Common) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run`, from the process's environment: the nearest
    `.chemchi.env` at or above the root, merged UNDER it so the
    process still wins on a clash. Returns `(the file looked for, the
    mapping)`, and a malformed file is a `UsageError`."""
    return envfile.root_environment(opts.root, dict(os.environ))


def external_xtb(opts: Common, job: Job) -> dict | None:
    """The environment ORCA would give a job's external xtb, read from
    the process's environment: `{"value", "source"}`, or None when the job has
    no ORCA input or does not call xtb."""
    return _external_xtb(opts.root, dict(os.environ), job)


def external_xtb_text(info: dict, run: bool | None = None) -> str:
    """The one informational line `check` and `show` print for an external
    xtb job."""
    return _external_xtb_text(info, run)


def _first_job(args):
    """The first JOB argument of a command, a string or the head of a list."""
    job = getattr(args, "job", None)
    if isinstance(job, list):
        job = job[0] if job else None
    if not isinstance(job, str):
        job = getattr(args, "host", None)
    return job if isinstance(job, str) else None


def _mirror_job_args(args, mirror: remote.Mirror) -> None:
    """Every JOB argument under the remote root as its mirror path, so
    the remote path a person typed and the mirror path `chemchi view` prints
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


def attach_remote(args: argparse.Namespace) -> int | None:
    """Point a command at the mirror of a remote root, or refuse.

    `--root HOST:PATH` and a JOB argument inside a mirror both name a remote
    root; anything else takes today's local path unchanged. A read
    command syncs first unless the mirror is fresh, then its JOB arguments are
    rewritten to mirror paths, so the rest of the command does not know."""
    command = getattr(args, "command", None)
    if command is None or command in ("view", "skill", "connect"):
        return None
    spec = remote.parse_spec(getattr(args, "tui_root", None) or args.root)
    mirror: remote.Mirror | None
    if spec is not None:
        mirror = remote.Mirror(spec)
    else:
        first = _first_job(args)
        mirror = remote.Mirror.containing(first) if first is not None else None
    if mirror is None:
        return None
    # A command declares for itself whether it is refused on a remote root.
    if getattr(getattr(args, "func", None), "remote_refused", False):
        return error(f"`chemchi {command}` works only on a local root for now: "
                     f"{mirror.spec} is a mirror of another machine")
    args.mirror = mirror
    args.root = str(mirror.root)
    if getattr(args, "tui_root", None):
        args.tui_root = str(mirror.root)
    if command == "tui":
        return None  # the TUI opens the connection itself, where a prompt can be answered

    def progress(done: int, total: int) -> None:
        if total >= 16_000_000:
            print(f"chemchi: mirroring {mirror.spec}: {done / 1e6:.0f} of {total / 1e6:.0f} MB",
                  file=sys.stderr)

    try:
        mirror.sync(max_age=remote.FRESH_S, progress=progress)
    except remote.RemoteError as exc:
        return error(str(exc))
    _mirror_job_args(args, mirror)
    return None


def _loading(opts: Common) -> jobload.Loading:
    return jobload.Loading(opts.root, opts.quiet_after, opts.no_cache)


def load_ref(ref: JobRef, probe: LivenessProbe, snapshot: dict, opts: Common,
             now: float | None = None) -> Job:
    return jobload.load_ref(ref, probe, snapshot, _loading(opts), now=now)


def load_job(opts: Common, arg: str, exclude: tuple=()) -> Job:
    return jobload.load_job(arg, _loading(opts), liveness_probe(opts), exclude=exclude)


def draft_loader(opts: Common):
    """The loader the command tier hands the core draft operation, so
    `--no-cache` and the liveness options are honoured when a written draft
    is loaded."""
    return lambda path: load_job(opts, str(path))


def draft_exit(findings: InputCheck) -> int:
    """The one rule for a written draft or a replaced seed: a check error
    exits 1 and the files are kept."""
    return EXIT_JOB_BAD if findings.errors else EXIT_OK


def seed_hessian(opts: Common, ref: str) -> tuple[Path, str]:
    """The finished `<stem>.hess` a `--inhess` JOB names, and its path as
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
    error markers on another program's run: there is no `<stem>.inp`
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
    is `status.may_still_run`."""
    if may_still_run(job):
        raise UsageError(
            f"{job.label} is {job.status.value}: {what} only a job that is not running; "
            f"chemchi stop it first if the person asks (a quiet job's liveness is unknown: "
            f"--liveness process reads this machine's processes)")


def rerun_hint(job: Job) -> str:
    """The command that keeps a replaced job's old output as `.out.N`: the
    label is shell-quoted, a label may hold spaces. `edit` and `derive` both
    print it, in the text line and as the JSON `next` value, so an agent can
    run what it reads."""
    return f"chemchi run {shlex.quote(job.label)} --rerun"


# --- helpers more than one command uses -------------------------------------


def progress_text(r: JobReport) -> str:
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


def read_address(args: argparse.Namespace, side: str | None = None) -> Address:
    """A command's geometry address; `side` picks one of `compare`'s two. A
    member the command does not take reads as unset."""
    prefix = f"{side}_" if side else ""
    return Address(*(getattr(args, prefix + name, None) for name in ("cycle", "step", "point")))


def no_tui() -> str:
    """The refusal `view` and `focus` share when no TUI is live on this host."""
    from ...core import steer

    return (f"no chemchi TUI is running for this user on {steer.host_name()}; "
            "ask the person to start `chemchi tui`")


def written_run_types(keywords: str | None, template: Job) -> set:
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
