"""One function per `orcamon` subcommand. Standard library only.

Every command reads jobs the same way (`_load`): resolve the argument, take
ONE liveness snapshot, read the output (resuming from the state cache when
its entry is still valid), and build the `JobReport` the TUI would show. What each prints is
a rendering of that report or of the parsed state behind it -- never a
second computation of the same number.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import shutil
import signal
import sys
import time
from collections import deque
from pathlib import Path

from .. import __version__  # noqa: F401 -- `orcamon --version` reads it here
from ..core import barrier, bondorders, cache, commandjob, cresttoml, draft, edit, envfile, geometry, inputcheck, inventory, named, paths, remote, rings, runner, selection, steer
from ..core.discovery import JobRef, discover
from ..core.geometry import (
    View, _check_in_range, bonds, measure, measurement_text, parse_atom_list, read_molfile, read_xyz,
)
from ..core.job import Job
from ..core.liveness import LivenessProbe, lookup, make_probe
from ..core.orca_input import OPTIMIZER_RUN_TYPES, leading_notes, parse_input, qm_atoms, uses_external_xtb
from ..core.parser import _CRASH_RE, _QM2_ERROR_RE, HISTORY_LEN, READ_CHUNK_BYTES
from ..core.report import (
    JobReport, build_report, describe_point, render_plain, render_steps_plain, scan_profile,
    steps_rows,
)
from ..core.resolve import ResolveError, resolve
from ..core.status import PROGRAM_NAMES, TERMINAL, Status, may_still_run
from ..core.units import EH_TO_KJ_PER_MOL, format_age

SCHEMA = 1
EXIT_OK, EXIT_JOB_BAD, EXIT_USAGE, EXIT_TIMEOUT = 0, 1, 2, 4
BAD = frozenset({Status.FAILED.value, Status.STOPPED.value})

TAIL_CAP = 400
ERRORS_SHOWN = 20
ENERGIES_DEFAULT_LAST = 50

# Commands that only mean something on the machine that holds the jobs (D9):
# `check` measures THIS machine's CPUs and memory, and the others write or
# signal a job there. The mirror holds only inputs, outputs and `.xyz` files,
# so a command that writes a job or reads its other files cannot answer from it.
REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean", "files",
                            "new", "build", "displace"})


class UsageError(Exception):
    """Exit 2 with this message on stderr."""


# --- plumbing ---------------------------------------------------------------


class Out:
    """Collects text lines and prints at most `max_lines` of them; when it
    has to cut, the last line says how many were dropped and how to see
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


def _emit_json(doc: dict) -> None:
    sys.stdout.write(json.dumps({"schema": SCHEMA, **doc}, indent=None, separators=(",", ":")) + "\n")


def _error(message: str) -> int:
    print(f"orcamon: {message}", file=sys.stderr)
    return EXIT_USAGE


def _probe(args) -> LivenessProbe:
    mirror = getattr(args, "mirror", None)
    if mirror is not None:
        return mirror.probe(args.liveness, args.quiet_after)
    return make_probe(args.liveness, quiet_after=args.quiet_after)


def _root(args) -> Path:
    return Path(args.root).expanduser()


def _run_environment(args) -> tuple[Path, list[str] | None, dict]:
    """The environment `run` starts a job with (ADR-0005): the `--env-file`,
    or `<root>/.orcamon.env`, merged UNDER the process environment, so a
    one-off `XTBEXE=… orcamon run` wins on a clash. Returns `(the file looked
    for, its keys in order, the child's environment)`; the keys are None when
    the file does not exist, so the caller can say none was used. A malformed
    file is a `UsageError`; a file that does not exist is not an error."""
    source = (Path(args.env_file).expanduser() if args.env_file
              else _root(args) / envfile.ENV_FILE_NAME)
    try:
        values = envfile.read(source)
    except envfile.EnvFileError as exc:
        raise UsageError(str(exc)) from None
    if values is None:
        return source, None, dict(os.environ)
    return source, list(values), {**values, **os.environ}


def _external_xtb(args, job: Job) -> dict | None:
    """The environment ORCA would give a job's external xtb (D11): `{"value",
    "source"}` -- the process environment's `XTBEXE`, or the root's
    `.orcamon.env` one (`source` its path), or `{"value": None, "source":
    None}` when neither sets it. None when the job has no ORCA input or does
    not call xtb, so the line is shown only where it means something."""
    inp = job.input
    if job.state.program != "orca" or inp is None or not uses_external_xtb(inp):
        return None
    process = os.environ.get("XTBEXE")
    if process:
        return {"value": process, "source": "process"}
    path = _root(args) / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError:
        # `run` refuses a malformed file; `show`/`check` must still answer,
        # so the line falls back to naming no file value.
        values = None
    if values is not None and "XTBEXE" in values:
        return {"value": values["XTBEXE"], "source": str(path)}
    return {"value": None, "source": None}


def _external_xtb_text(info: dict) -> str:
    """The one informational line `check` and `show` print for an external
    xtb job: the effective `XTBEXE`, its env-file source when it has one, or
    `unset`. Information, never an attention flag."""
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
    return job if isinstance(job, str) else None


def _mirror_job_args(args, mirror: remote.Mirror) -> None:
    """Every JOB argument under the remote root as its mirror path (D6), so
    the remote path a person typed and the mirror path `orcamon view` prints
    both work."""
    root = mirror.remote_root
    if root is None:
        return
    prefix = root if root.endswith("/") else root + "/"

    def local(arg: str) -> str:
        if arg == root or arg.startswith(prefix):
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
    if command in REMOTE_REFUSED:
        return _error(f"`orcamon {command}` works only on a local root for now: "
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
        return _error(str(exc))
    _mirror_job_args(args, mirror)
    return None


def _load_ref(ref: JobRef, root: Path, probe: LivenessProbe, snapshot, args, now=None) -> Job:
    job = Job.from_ref(ref, root)
    use_cache = not args.no_cache
    restored = use_cache and cache.restore(job.state)
    offset = job.state.offset
    job.refresh(lookup(snapshot, probe, ref.path, ref.stem, program=job.state.program),
                now=now, quiet_after=args.quiet_after)
    # Saved only when this call read something: an unchanged finished job
    # costs one stat and one small unpickle, and writes nothing.
    if use_cache and (not restored or job.state.offset != offset):
        cache.save(job.state)
    return job


def _load(args, arg: str) -> Job:
    root = _root(args)
    ref = resolve(arg, root)
    probe = _probe(args)
    return _load_ref(ref, root, probe, probe.snapshot([ref.path]), args)


def _seed_hessian(args, ref: str) -> tuple[Path, str]:
    """The finished `<stem>.hess` a `--inhess` JOB names (D17), and its path as
    text: what `derive` and `displace` write into a draft's `%geom` block. A
    job with no `<stem>.hess`, or no such job, is a `UsageError`."""
    try:
        hjob = _load(args, ref)
    except ResolveError as exc:
        raise UsageError(str(exc)) from None
    hess = hjob.state.path / f"{hjob.state.stem}.hess"
    if not hess.is_file():
        raise UsageError(f"{hjob.label} has no {hess.name}: "
                         "--inhess reads a finished Hessian")
    return hess.resolve(), str(hess)


def _job_exit(job: Job) -> int:
    return EXIT_JOB_BAD if job.status.value in BAD else EXIT_OK


def _orca_only(job: Job, command: str) -> None:
    """Refuse a command that reads or writes an ORCA input or ORCA's own
    error markers on another program's run (D11): there is no `<stem>.inp`
    to check or run, and no ORCA error line to scan. The message names the
    run's program and, for `input` and `errors`, where to look instead."""
    if job.state.program == "orca":
        return
    message = (f"{command} works on ORCA jobs; {job.label} is a "
               f"{PROGRAM_NAMES[job.state.program]} job")
    command_line = getattr(job.state, "command_line", None)
    if command == "input" and command_line is not None:
        message += f" (its command: {command_line})"
    if command == "errors":
        message += "; show lists its crash lines"
    raise UsageError(message)


def _refuse_if_running(job: Job, what: str) -> None:
    """Refuse a write or a delete when the job may still be running; the rule
    is `status.may_still_run` (D18)."""
    if may_still_run(job):
        raise UsageError(
            f"{job.label} is {job.status.value}: {what} only a job that is not running; "
            f"orcamon stop it first if the person asks (a quiet job's liveness is unknown: "
            f"--liveness process reads this machine's processes)")


def _rerun_hint(job: Job) -> str:
    """The command that keeps a replaced job's old output as `.out.N`: the
    label is shell-quoted, a label may hold spaces. `edit` and `derive` both
    print it, in the text line and as the JSON `next` value, so an agent can
    run what it reads."""
    return f"orcamon run {shlex.quote(job.label)} --rerun"


def _with_job(func):
    """Resolve the JOB argument (exit 2 on no match or several) and hand the
    loaded job to `func`."""
    def run(args):
        try:
            job = _load(args, args.job)
        except ResolveError as exc:
            return _error(str(exc))
        try:
            return func(args, job)
        except UsageError as exc:
            return _error(str(exc))
    run.__name__ = func.__name__
    run.__doc__ = func.__doc__
    return run


def parse_duration(text: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", text)
    if not m:
        raise UsageError(f"bad duration {text!r}: use a number with s, m, h or d (e.g. 30m)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


# --- tui --------------------------------------------------------------------

TUI_MISSING = "the TUI needs the tui extra: uv tool install 'orcamon[tui]'"


def add_tui_options(p) -> None:
    """The TUI's own options. Declared here so the parser (and so the
    generated reference) lists them without importing Textual."""
    p.add_argument("--graphics", choices=("auto", "herdr", "kitty", "text"), default="auto",
                   help="geometry pane: herdr/kitty pixels or text; auto asks the terminal "
                        "and picks text inside tmux or screen (default: auto)")
    p.add_argument("--notify", choices=("off", "bell", "osc", "all"), default="all",
                   help="how finished/failed/stopped/stalled jobs and new flags are announced: "
                        "terminal bell, OSC 9/777 desktop notification, or both. Inside tmux "
                        "the OSC needs `set -g allow-passthrough on` (default: all)")
    p.add_argument("--on-event", metavar="CMD",
                   help="run CMD through the shell per event, with ORCAMON_EVENT, ORCAMON_JOB, "
                        "ORCAMON_STATUS and ORCAMON_MESSAGE set (e.g. to push to a phone)")


def cmd_tui(args) -> int:
    # Bare `orcamon` is the TUI, and an agent or a script that types it has
    # no terminal: Textual would hang or fail there. Say what to use instead.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _error("the TUI needs a terminal; from a script or an agent use "
                      "`orcamon ls`, `orcamon show JOB` or `orcamon --help`")
    mirror = getattr(args, "mirror", None)
    if mirror is not None:
        # D5: open the shared connection HERE, before Textual owns the
        # terminal, so ssh can ask the person for a password or a second
        # factor; the first sync then runs behind the opening screen.
        code = remote.connect(mirror.spec.host, interactive=True)
        if code != 0:
            return _error(f"could not connect to {mirror.spec.host} (ssh exit {code})")
    try:
        from ..tui.app import run
    except ImportError as exc:
        if exc.name and exc.name.split(".")[0] in {"textual", "textual_plotext", "plotext", "rich"}:
            print(TUI_MISSING, file=sys.stderr)
            return EXIT_USAGE
        raise
    root = mirror.root if mirror is not None else Path(
        args.tui_root if args.tui_root else args.root).expanduser()
    run(root, args)
    return EXIT_OK


# --- ls ---------------------------------------------------------------------


def _progress(r: JobReport) -> str:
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


def _energy_cell(r: JobReport) -> str:
    if r.energy_eh is None:
        return "-"
    return f"{r.energy_eh:.6f}" + (f" {r.energy_label}" if r.energy_label else "")


_STATUS_ORDER = {s.value: i for i, s in enumerate(
    (Status.FAILED, Status.STOPPED, Status.STALLED, Status.QUIET, Status.RUNNING,
     Status.QUEUED, Status.FINISHED, Status.NOT_RUN))}


def _status_filter(text: str | None) -> set[str] | None:
    if not text:
        return None
    wanted = set()
    names = {s.value.rstrip("?"): s.value for s in Status}
    for part in text.split(","):
        part = part.strip().rstrip("?")
        if part not in names:
            raise UsageError(f"unknown status {part!r}; one of {', '.join(names)}")
        wanted.add(names[part])
    return wanted


def cmd_ls(args) -> int:
    """One line per job: status, progress, energy, imaginary count, output
    age, label, and its attention flags after a `!`."""
    try:
        statuses = _status_filter(args.status)
        since = parse_duration(args.since) if args.since else None
    except UsageError as exc:
        return _error(str(exc))
    root = _root(args)
    if not root.is_dir():
        return _error(f"no such directory: {root}")
    probe = _probe(args)
    refs = discover(root, args.exclude)
    snapshot = probe.snapshot([ref.path for ref in refs])
    now = time.time()
    method = args.method.casefold() if args.method else None
    reports = []
    for ref in refs:
        job = _load_ref(ref, root, probe, snapshot, args, now=now)
        r = build_report(job, now=now)
        if statuses is not None and r.status not in statuses:
            continue
        if args.attention and not r.attention:
            continue
        if since is not None and (r.last_output_age_s is None or r.last_output_age_s > since):
            continue
        if method is not None and method not in r.method.casefold():
            continue
        reports.append(r)

    if args.sort == "age":
        reports.sort(key=lambda r: (r.last_output_age_s is None, r.last_output_age_s or 0))
    elif args.sort == "status":
        reports.sort(key=lambda r: (_STATUS_ORDER[r.status], r.label))

    code = EXIT_JOB_BAD if any(r.status in BAD for r in reports) else EXIT_OK
    if args.levels:
        return _ls_levels(args, root, reports, code)
    if args.json:
        jobs = []
        for r in reports:
            d = r.to_dict()
            del d["crash_lines"], d["criteria"]
            jobs.append(d)
        _emit_json({"root": str(root.resolve()), "jobs": jobs})
        return code

    out = Out(args.max_lines)
    if not reports:
        out("no jobs" + (" match" if (statuses or args.attention or since or method) else f" under {root}"))
        out.flush()
        return code
    # IMAG counts a job's FINAL frequencies only; an intermediate Hessian's
    # modes are explained by `show`, not tallied as the result.
    rows = [(r.status, _progress(r), _energy_cell(r),
             "-" if r.imaginary_freqs is None or r.freq_cycle is not None else str(len(r.imaginary_freqs)),
             "-" if r.last_output_age_s is None else format_age(r.last_output_age_s),
             r) for r in reports]
    widths = [max(len(h), *(len(row[i]) for row in rows))
              for i, h in enumerate(("STATUS", "PROGRESS", "ENERGY/Eh", "IMAG", "LAST"))]
    head = "  ".join(h.ljust(w) for h, w in zip(("STATUS", "PROGRESS", "ENERGY/Eh", "IMAG", "LAST"), widths))
    out(f"{head}  JOB")
    for *cells, r in rows:
        # The label is printed whole: it is the handle the other commands take.
        line = "  ".join(c.ljust(w) for c, w in zip(cells, widths)) + "  " + r.label
        if r.attention:
            line += "  ! " + " ".join(r.flag_codes)
        out(line)
    out.flush()
    return code


def _levels(reports) -> list[dict]:
    """One row per method: its job count, its newest output's age and that
    job's label. Methods that differ only in case or spacing are one row."""
    groups: dict[str, list[JobReport]] = {}
    for r in reports:
        groups.setdefault(" ".join(r.method.casefold().split()), []).append(r)
    levels = []
    for group in groups.values():
        dated = [r for r in group if r.last_output_age_s is not None]
        newest = min(dated, key=lambda r: r.last_output_age_s) if dated else group[0]
        levels.append({"method": newest.method, "jobs": len(group),
                       "newest_age_s": newest.last_output_age_s, "newest_job": newest.label})
    # Most recent method first; a method with no output at all comes last.
    levels.sort(key=lambda d: (d["newest_age_s"] is None, d["newest_age_s"] or 0, -d["jobs"]))
    return levels


def _ls_levels(args, root: Path, reports, code: int) -> int:
    """`ls --levels`: the rows `_levels` builds, as text or as JSON."""
    levels = _levels(reports)
    if args.json:
        _emit_json({"root": str(root.resolve()), "levels": levels})
        return code
    out = Out(args.max_lines)
    if not levels:
        out("no jobs match" if (args.status or args.attention or args.since or args.method)
            else f"no jobs under {root}")
        out.flush()
        return code
    rows = [(str(level["jobs"]),
             "-" if level["newest_age_s"] is None else format_age(level["newest_age_s"]),
             level["method"] or "-", level["newest_job"]) for level in levels]
    widths = [max(len(h), *(len(row[i]) for row in rows))
              for i, h in enumerate(("JOBS", "NEWEST", "METHOD"))]
    head = "  ".join(h.ljust(w) for h, w in zip(("JOBS", "NEWEST", "METHOD"), widths))
    out(f"{head}  NEWEST JOB")
    for *cells, label in rows:
        out("  ".join(c.ljust(w) for c, w in zip(cells, widths)) + "  " + label)
    out.flush()
    return code


# --- show -------------------------------------------------------------------


@_with_job
def cmd_show(args, job: Job) -> int:
    report = build_report(job)
    xtb = _external_xtb(args, job)
    if args.json:
        doc = {"job": report.to_dict()}
        if xtb is not None:
            doc["external_xtb"] = xtb
        _emit_json(doc)
    else:
        out = Out(args.max_lines)
        out(render_plain(report))
        if xtb is not None:
            out(_external_xtb_text(xtb))
        out.flush()
    return _job_exit(job)


# --- files ------------------------------------------------------------------


@_with_job
def cmd_files(args, job: Job) -> int:
    """The job's directory by family: counts and bytes, never a line per
    file. A numerical Hessian's thousands of `_D` gradients cost one line."""
    directory = job.state.path
    inv = inventory.group_files(directory)
    if args.json:
        _emit_json({
            "job": job.label,
            "dir": str(directory),
            "total_files": inv.total_files,
            "total_bytes": inv.total_bytes,
            "groups": [{"name": g.name, "files": g.files, "bytes": g.bytes} for g in inv.groups],
        })
        return _job_exit(job)
    out = Out(args.max_lines)
    for g in inv.groups:
        out(f"{g.name:<10} {g.files:>7} file(s)  {inventory.human_bytes(g.bytes):>10}")
    out(f"{'total':<10} {inv.total_files:>7} file(s)  {inventory.human_bytes(inv.total_bytes):>10}")
    for label, path in (("input", job.inp_path), ("log", job.out_path)):
        if path is not None and path.is_file():
            out(f"{label:<10} {path.name}  {inventory.human_bytes(path.stat().st_size):>10}")
    out.flush()
    return _job_exit(job)


# --- conv -------------------------------------------------------------------


@_with_job
def cmd_conv(args, job: Job) -> int:
    rows = steps_rows(job.state, max(1, args.last))
    if args.json:
        _emit_json({"job": job.label, "cycles": rows})
    else:
        out = Out(args.max_lines)
        if not rows and job.state.program != "orca":
            out(f"{PROGRAM_NAMES[job.state.program]} prints no ORCA convergence "
                f"criteria: orcamon energies {job.label} gives the energy of every cycle")
        else:
            out(render_steps_plain(rows))
            if rows:
                out("(* = criterion met)")
        out.flush()
    return _job_exit(job)


# --- energies ---------------------------------------------------------------


def _energies_path(args, job: Job, state, view, label: str | None) -> int:
    """The energies of an IRC or NEB path, a finished CREST ensemble or an
    ORCA-DOCKER pose set: one row per point, with ORCA's own dE from the TS
    (IRC) or from image 0 (NEB) and, for an IRC, the monitored internals the
    header names. A CREST ensemble's dE is from its lowest conformer -- a
    screen's from its lowest structure -- and a DOCKER pose set's from its
    lowest pose, with ORCA's interaction energy in the `Einter_kcal_mol`
    monitor. A DOCKER pose set's label line is not printed either: `label`
    names the run's final energy, which only one row is."""
    rows = view.points[-args.last:] if args.last else view.points
    if args.json:
        _emit_json({"job": job.label, "mode": view.kind, "truncated": False,
                    "rows": [{"point": p.index, "label": p.label, "energy_eh": p.energy,
                              "dE_kj_mol": p.de_kj_mol, "monitors": p.monitors}
                             for p in rows]})
        return _job_exit(job)
    out = Out(args.max_lines)
    monitors = (state.irc_monitors if view.kind == "irc"
                else ["Einter_kcal_mol"] if view.kind == "docker" else [])
    head = f"{'point':>6}  {'label':<20}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}"
    out(head + "".join(f"  {name:>16}" for name in monitors))
    for p in rows:
        energy = f"{p.energy:>18.9f}" if p.energy is not None else f"{'-':>18}"
        line = f"{p.index:>6}  {p.label:<20}  {energy}  {p.de_kj_mol:>+12.2f}"
        for name in monitors:
            value = p.monitors.get(name)
            line += f"  {value:>16.2f}" if value is not None else f"  {'-':>16}"
        out(line)
    footer = {"irc": "dE from the TS", "neb": "dE from image 0",
              "ensemble": "dE from the lowest conformer",
              "docker": "dE from the lowest pose; Einter is ORCA's interaction "
                        "energy in kcal/mol"}[view.kind]
    if (view.kind == "ensemble" and view.points
            and view.points[0].label.startswith("structure")):
        # A screen's rows are structures, not conformers (D5).
        footer = "dE from the lowest structure"
    out(footer)
    if view.kind == "docker" and view.docked is not None:
        out(f"{view.docked_file} is structure {view.docked}")
    if label and view.kind not in ("ensemble", "docker"):
        out(f"energies are the {label} total")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_energies(args, job: Job) -> int:
    state = job.state
    label = state.final_energy_label
    view = paths.reaction_path(job)
    if view is not None:
        return _energies_path(args, job, state, view, label)

    rows: list[dict] = []
    truncated = False
    if state.scan_points:
        mode = "scan"
        profile = scan_profile(state)
        if profile:
            first = profile[0].energy
            lowest = min(p.energy for p in profile)
            top = max(profile, key=lambda p: p.energy)
            for p in profile:
                rows.append({
                    "step": p.scan_step,
                    "coordinate": state.scan_values.get(p.scan_step) if state.scan_params == 1 else None,
                    "energy_eh": p.energy,
                    "label": p.energy_label,
                    "dE_first_kj_mol": (p.energy - first) * EH_TO_KJ_PER_MOL,
                    "dE_lowest_kj_mol": (p.energy - lowest) * EH_TO_KJ_PER_MOL,
                    "max": p is top and len(profile) > 1,
                })
        if args.last:
            rows = rows[-args.last:]
    else:
        mode = "opt"
        points = [p for p in state.points if p.energy is not None]
        truncated = len(state.points) >= HISTORY_LEN
        if points:
            first = points[0].energy
            for p in points:
                rows.append({
                    "cycle": p.cycle,
                    "energy_eh": p.energy,
                    "label": p.energy_label,
                    "dE_kj_mol": (p.energy - first) * EH_TO_KJ_PER_MOL,
                })
        rows = rows[-(args.last or ENERGIES_DEFAULT_LAST):]

    if args.json:
        _emit_json({"job": job.label, "mode": mode, "truncated": truncated, "rows": rows})
        return _job_exit(job)

    out = Out(args.max_lines)
    if not rows:
        out("no energies yet")
    elif mode == "scan":
        coord = state.scan_label if state.scan_params == 1 and state.scan_label else None
        head = f"{'step':>5}  " + (f"{coord[:18]:>18}  " if coord else "") + \
            f"{'energy/Eh':>18}  {'dE step1':>10}  {'dE lowest':>10}"
        out(head + "   (kJ/mol)")
        for row in rows:
            c = f"{row['coordinate']:>18.4f}  " if coord else ""
            mark = "  <- max" if row["max"] else ""
            out(f"{row['step']:>5}  {c}{row['energy_eh']:>18.9f}  {row['dE_first_kj_mol']:>+10.2f}"
                f"  {row['dE_lowest_kj_mol']:>+10.2f}{mark}")
        if len(rows) >= 3:
            a, b = max(zip(rows, rows[1:]),
                       key=lambda pair: abs(pair[1]["energy_eh"] - pair[0]["energy_eh"]))
            change = (b["energy_eh"] - a["energy_eh"]) * EH_TO_KJ_PER_MOL
            out(f"largest change between neighbouring steps: {a['step']} -> {b['step']}, "
                f"{change:+.2f} kJ/mol")
    else:
        if truncated:
            out(f"earliest points not kept (the last {HISTORY_LEN} geometries are); "
                "dE is from the first point shown")
        out(f"{'cycle':>6}  {'energy/Eh':>18}  {'dE (kJ/mol)':>12}")
        for row in rows:
            out(f"{row['cycle']:>6}  {row['energy_eh']:>18.9f}  {row['dE_kj_mol']:>+12.2f}")
    if rows and label:
        out(f"energies are the {label} total")
    out.flush()
    return _job_exit(job)


# --- barrier ----------------------------------------------------------------


_ROLES = ("ts", "rc", "pc")
_THERMO_TOL_K = 0.01


def _barrier_refusal(job: Job, *, thermochemistry: bool = False) -> str | None:
    """Why `barrier` cannot read a job, or None: it must have terminated
    normally and carry a final energy -- and, when it is a geometry-tier job,
    at least one thermochemistry block."""
    if not job.state.normal_completion:
        return f"{job.label} did not terminate normally ({job.status.value})"
    if job.state.final_energy is None:
        return f"{job.label} has no final energy"
    if thermochemistry and not job.state.thermochemistry:
        return f"{job.label} has no thermochemistry (was it run with Freq?)"
    return None


def _temperatures(job: Job) -> list:
    return [t.temperature for t in job.state.thermochemistry if t.temperature is not None]


def _thermo_entry(job: Job, temperature: float):
    for entry in job.state.thermochemistry:
        if entry.temperature is not None and abs(entry.temperature - temperature) <= _THERMO_TOL_K:
            return entry
    return None


def _choose_temperature(requested, freq: dict) -> float:
    """The temperature a free-energy barrier is reported at: `requested` when
    given, else the single temperature all three frequency jobs share. Raises a
    `UsageError` when a job lacks the requested temperature or the jobs share
    none -- or several."""
    if requested is not None:
        for role, job in freq.items():
            if _thermo_entry(job, requested) is None:
                have = ", ".join(f"{t:g}" for t in _temperatures(job)) or "none"
                raise UsageError(f"{role} {job.label} has no thermochemistry at "
                                 f"{requested:g} K (it computed {have})")
        return requested
    # Distinct temperatures per job: a job can print one temperature's
    # thermochemistry twice (a compound or restarted run), which is not
    # "several temperatures" and must not force a choice.
    temps = {role: sorted(set(_temperatures(job))) for role, job in freq.items()}
    listing = "; ".join(f"{role} {job.label} computed "
                        + (", ".join(f"{t:g}" for t in temps[role]) or "none")
                        for role, job in freq.items())
    common = None
    for values in temps.values():
        common = set(values) if common is None else common & set(values)
    common = common or set()
    if not common:
        raise UsageError(f"the frequency jobs share no temperature ({listing})")
    # A job that genuinely computed several, even where they share one, is the
    # person's to choose: orcamon does not guess which is their answer.
    if len(common) > 1 or any(len(values) > 1 for values in temps.values()):
        raise UsageError("the frequency jobs computed several temperatures "
                         f"({listing}): pass --temperature")
    return next(iter(common))


def _delta(entries: dict, attr: str, role: str) -> float:
    """The transition state's `attr` minus `role`'s, in Eh."""
    return getattr(entries["ts"], attr) - getattr(entries[role], attr)


def _free_energy(args, freq_refs: dict, e_sp: dict):
    """The free-energy half of a barrier: `(geometry, free_block, temperature)`
    when the three frequency jobs are given, `(None, None, None)` when none is.
    Raises a `UsageError` when the jobs cannot be used or do not agree."""
    given = [role for role in _ROLES if freq_refs[role] is not None]
    if not given:
        return None, None, None
    if len(given) != len(_ROLES):
        raise UsageError("give all three of --ts-freq, --rc-freq and --pc-freq for the "
                         "free-energy barrier, or none of them")
    try:
        freq = {role: _load(args, freq_refs[role]) for role in _ROLES}
    except ResolveError as exc:
        raise UsageError(str(exc)) from None
    for role, job in freq.items():
        reason = _barrier_refusal(job, thermochemistry=True)
        if reason is not None:
            raise UsageError(f"{role} freq: {reason}")
    temperature = _choose_temperature(args.temperature, freq)
    entries = {}
    for role in _ROLES:
        entry = _thermo_entry(freq[role], temperature)
        if None in (entry.zpe, entry.enthalpy, entry.entropy_term, entry.free_energy):
            raise UsageError(f"{role} {freq[role].label} has an incomplete "
                             f"thermochemistry block at {temperature:g} K")
        entries[role] = entry
    geometry = {role: {"label": freq[role].label, "energy_eh": freq[role].state.final_energy,
                       "zpe_eh": entries[role].zpe, "enthalpy_eh": entries[role].enthalpy,
                       "entropy_term_eh": entries[role].entropy_term,
                       "free_energy_eh": entries[role].free_energy}
                for role in _ROLES}
    imaginary = freq["ts"].state.imaginary_freqs
    if not imaginary:
        raise UsageError(f"ts freq {freq['ts'].label} has no imaginary frequency "
                         "(a transition state has exactly one)")
    if len(imaginary) != 1:
        raise UsageError(f"ts freq {freq['ts'].label} has {len(imaginary)} imaginary "
                         f"frequencies ({', '.join(f'{f:g}' for f in imaginary)} cm-1): "
                         "a transition state has exactly one")
    nu = imaginary[0]
    kappa = barrier.wigner_kappa(nu, temperature)
    composite = {role: barrier.composite_free_energy_eh(
                    entries[role].free_energy, freq[role].state.final_energy, e_sp[role])
                 for role in _ROLES}
    std = barrier.standard_state_kj_mol(temperature)
    forward_g = (composite["ts"] - composite["rc"]) * EH_TO_KJ_PER_MOL + std
    reverse_g = (composite["ts"] - composite["pc"]) * EH_TO_KJ_PER_MOL + std
    # dH and T*dS are the geometry tier's own: the level change the composite
    # free energy adds is electronic, with no thermal part. The TST rates use
    # the displayed G (composite + the standard-state term), so the number the
    # person reads is the barrier behind the rate; the Wigner-corrected rate is
    # the classical one times kappa.
    forward_rate = barrier.tst_rate_s(forward_g, temperature)
    reverse_rate = barrier.tst_rate_s(reverse_g, temperature)
    free_block = {
        "standard_state_kj_mol": std,
        "forward_g_kj_mol": forward_g,
        "reverse_g_kj_mol": reverse_g,
        "forward_h_kj_mol": _delta(entries, "enthalpy", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_h_kj_mol": _delta(entries, "enthalpy", "pc") * EH_TO_KJ_PER_MOL,
        "forward_t_s_kj_mol": _delta(entries, "entropy_term", "rc") * EH_TO_KJ_PER_MOL,
        "reverse_t_s_kj_mol": _delta(entries, "entropy_term", "pc") * EH_TO_KJ_PER_MOL,
        "imaginary_frequency_cm1": nu,
        "wigner_kappa": kappa,
        "forward_rate_s": forward_rate,
        "reverse_rate_s": reverse_rate,
        "forward_rate_wigner_s": kappa * forward_rate,
        "reverse_rate_wigner_s": kappa * reverse_rate,
    }
    return geometry, free_block, temperature


def cmd_barrier(args) -> int:
    """The reaction's barrier between a transition state and its two endpoint
    complexes, from finished jobs: the electronic barrier forward as
    `E(TS)-E(RC)` and reverse as `E(TS)-E(PC)` from the three single-point
    jobs, and -- when the three geometry-tier frequency jobs are given -- the
    free-energy barrier with `dH` and `T*dS` shown separately, the fixed
    1 atm->1 M term, the Wigner tunnelling coefficient from the transition
    state's imaginary frequency, and both TST rate constants (uncorrected and
    Wigner-corrected). A job that did not terminate normally, has no final
    energy (or, for a frequency job, no thermochemistry), or is a transition
    state without exactly one imaginary frequency, is refused with the reason
    rather than quoted; nothing is computed from a partial output."""
    try:
        jobs = {role: _load(args, getattr(args, role)) for role in _ROLES}
    except (UsageError, ResolveError) as exc:
        return _error(str(exc))
    for role, job in jobs.items():
        reason = _barrier_refusal(job)
        if reason is not None:
            return _error(f"{role}: {reason}")
    e_sp = {role: job.state.final_energy for role, job in jobs.items()}
    forward_eh = e_sp["ts"] - e_sp["rc"]
    reverse_eh = e_sp["ts"] - e_sp["pc"]

    freq_refs = {role: getattr(args, f"{role}_freq") for role in _ROLES}
    try:
        geometry, free_block, temperature = _free_energy(args, freq_refs, e_sp)
    except UsageError as exc:
        return _error(str(exc))

    if args.json:
        doc = {
            "single_points": {role: {"label": job.label, "energy_eh": e_sp[role]}
                              for role, job in jobs.items()},
            "barrier": {
                "forward_eh": forward_eh,
                "forward_kj_mol": forward_eh * EH_TO_KJ_PER_MOL,
                "reverse_eh": reverse_eh,
                "reverse_kj_mol": reverse_eh * EH_TO_KJ_PER_MOL,
            },
        }
        if geometry is not None:
            doc["geometry"] = geometry
            doc["barrier"]["temperature_k"] = temperature
            doc["barrier"].update(free_block)
        _emit_json(doc)
        return EXIT_OK

    out = Out(args.max_lines)
    out(f"forward  E(TS)-E(RC)  {forward_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol")
    out(f"reverse  E(TS)-E(PC)  {reverse_eh * EH_TO_KJ_PER_MOL:+.2f} kJ/mol")
    if geometry is not None:
        out(f"forward  G(TS)-G(RC)  {free_block['forward_g_kj_mol']:+.2f} kJ/mol")
        out(f"reverse  G(TS)-G(PC)  {free_block['reverse_g_kj_mol']:+.2f} kJ/mol")
        out(f"forward  H(TS)-H(RC)  {free_block['forward_h_kj_mol']:+.2f} kJ/mol"
            f"   T*dS {free_block['forward_t_s_kj_mol']:+.2f} kJ/mol")
        out(f"reverse  H(TS)-H(PC)  {free_block['reverse_h_kj_mol']:+.2f} kJ/mol"
            f"   T*dS {free_block['reverse_t_s_kj_mol']:+.2f} kJ/mol")
        out(f"at {temperature:g} K; standard state 1 atm -> 1 M"
            f"  {free_block['standard_state_kj_mol']:+.2f} kJ/mol")
        out(f"ts imaginary frequency  {free_block['imaginary_frequency_cm1']:.2f} cm-1"
            f";  Wigner kappa {free_block['wigner_kappa']:.4f}")
        out(f"forward  k(TST)  {free_block['forward_rate_s']:.3e} /s"
            f"   k(Wigner)  {free_block['forward_rate_wigner_s']:.3e} /s")
        out(f"reverse  k(TST)  {free_block['reverse_rate_s']:.3e} /s"
            f"   k(Wigner)  {free_block['reverse_rate_wigner_s']:.3e} /s")
    for role in _ROLES:
        out(f"{role}  {e_sp[role]:.6f} Eh  {jobs[role].label}")
    out.flush()
    return EXIT_OK


# --- geom -------------------------------------------------------------------


def _find_point(state, step: int | None, cycle: int | None):
    """The point asked for, and the name it was asked by. Raises UsageError
    when the point was never reached or has fallen out of the history."""
    if step is None and cycle is None:
        for p in reversed(state.points):
            if p.atoms:
                return p, "latest"
        return None, "latest"
    if step is not None and cycle is None:
        p = state.scan_points.get(step)
        if p is None:
            raise UsageError(f"scan step {step}: not reached (steps {_range(sorted(state.scan_points))})")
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


def _path_point(job: Job, n: int):
    """The path point the signed IRC point, NEB image, ensemble conformer or
    DOCKER structure `n` names. Refused with the path's range when there is no
    path or no such point, and by label when its geometry has not been written
    yet."""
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


@_with_job
def cmd_geom(args, job: Job) -> int:
    state = job.state
    point = _requested_point(args, job)

    indices = list(range(len(point.atoms)))
    region = "all"
    if args.region == "qm" and state.qm_atom_indices:
        indices = [i for i in indices if i in state.qm_atom_indices]
        region = "qm"
    if args.atoms is not None:
        try:
            keep = selection.parse_ranges(args.atoms, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        indices = [i for i in indices if i in keep]
        if not indices:
            raise UsageError(f"none of the atoms {args.atoms} is in the QM region")
    atoms = [point.atoms[i] for i in indices]
    energy = ""
    if point.energy is not None:
        label = f" ({point.energy_label})" if point.energy_label else ""
        energy = f" · E = {point.energy:.9f} Eh{label}"
    where = describe_point(point)
    if args.json:
        doc = {
            "job": job.label, "region": region,
            "point": _point_doc(point),
            "atoms": [[el, x, y, z] for el, x, y, z in atoms],
        }
        if args.atoms is not None:
            doc["indices"] = indices
        _emit_json(doc)
        return _job_exit(job)
    lines = [str(len(atoms)), f"{job.label}{' · ' + where if where else ''}{energy}"
             + (" · QM1 region" if region == "qm" else "")
             + (f" · atoms {selection.format_ranges(indices, ',')}" if args.atoms is not None else "")]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


def _requested_point(args, job: Job, whole_system: bool = True):
    """The point `geom`'s and `measure`'s flags name: `--point`, the
    `--step`/`--cycle` pair, or the latest the log printed -- falling back to
    the geometry file the job wrote or its input, never to another cycle's
    coordinates. On a multilayer job whose log printed only a subsystem the
    point is the whole-system geometry unless `whole_system=False`. Raises
    UsageError when there is none."""
    state = job.state
    if args.point is not None:
        if args.cycle is not None or args.step is not None:
            raise UsageError("--point cannot be combined with --cycle or --step")
        point = _path_point(job, args.point)
        asked = describe_point(point)
    else:
        point, asked = _find_point(state, args.step, args.cycle)
        if whole_system and job.file_geometry is not None and job.geometry_is_partial():
            # The log printed only a QM subsystem: every point is the whole
            # system orcamon has, numbered as ORCA numbers it, and named by its
            # source -- the same geometry the TUI draws (D1-D3).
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


def _point_doc(point) -> dict:
    """The JSON `point` block every command that reports a geometry shares."""
    return {"scan_step": point.scan_step, "cycle": point.cycle,
            "energy_eh": point.energy, "energy_label": point.energy_label,
            "source": getattr(point, "source", "output")}


# --- compare ----------------------------------------------------------------


def _side_point(args, job: Job, side: str):
    """One side of `compare`: the geometry its `--SIDE-cycle/-step/-point`
    names, or the latest printed; the whole system on a partial multilayer job
    (the same choice `geom` makes)."""
    flags = argparse.Namespace(point=getattr(args, f"{side}_point"),
                               step=getattr(args, f"{side}_step"),
                               cycle=getattr(args, f"{side}_cycle"))
    try:
        return _requested_point(flags, job)
    except UsageError as exc:
        raise UsageError(f"{side}: {exc}") from None


def cmd_compare(args) -> int:
    """The RMSD and the atoms that moved most between two geometries (D8).

    Each side is a Job, optionally with its own geometry selection; the two
    must have the same atom count, because no atom mapping is attempted -- a
    mismatch is refused rather than reported as a meaningless number, and no
    alignment is done. The magnitudes are angstroms."""
    try:
        a, b = _load(args, args.a), _load(args, args.b)
        a_point, b_point = _side_point(args, a, "a"), _side_point(args, b, "b")
    except (UsageError, ResolveError) as exc:
        return _error(str(exc))
    if len(a_point.atoms) != len(b_point.atoms):
        return _error(f"{a.label} has {len(a_point.atoms)} atoms and {b.label} has "
                      f"{len(b_point.atoms)} atoms: compare needs the same atoms "
                      f"(it does not map them)")
    moves = geometry.displacements(a_point.atoms, b_point.atoms)
    total = geometry.rmsd(a_point.atoms, b_point.atoms)
    top = moves[:max(0, args.top)]
    # Like `geom` and `measure`: a comparison of a failed or stopped job still
    # prints, but the exit says that job is not at rest.
    if args.json:
        _emit_json({
            "a": {"label": a.label, "point": _point_doc(a_point)},
            "b": {"label": b.label, "point": _point_doc(b_point)},
            "rmsd": round(total, 4),
            "max": round(moves[0][2], 4) if moves else 0.0,
            "atoms": [{"atom": i, "element": el, "displacement": round(d, 4)}
                      for i, el, d in top],
        })
        return EXIT_JOB_BAD if a.status.value in BAD or b.status.value in BAD else EXIT_OK
    out = Out(args.max_lines)
    out(f"{a.label} ({describe_point(a_point) or 'latest'}) "
        f"vs {b.label} ({describe_point(b_point) or 'latest'})")
    if moves:
        i, el, d = moves[0]
        out(f"RMSD {total:.4f} Å · max {d:.4f} Å at atom {i} {el}")
    else:
        out(f"RMSD {total:.4f} Å")
    out(f"{'atom':>5}  {'el':<2}  {'Å':>7}")
    for i, el, d in top:
        out(f"{i:>5}  {el:<2}  {d:>7.4f}")
    out.flush()
    return EXIT_JOB_BAD if a.status.value in BAD or b.status.value in BAD else EXIT_OK


# --- measure ----------------------------------------------------------------


@_with_job
def cmd_measure(args, job: Job) -> int:
    """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
    by ORCA's 0-based atom numbers; with --group, several at once (D6)."""
    if args.group:
        if args.atoms:
            raise UsageError("give the atoms either as arguments or with --group, not both")
        groups = []
        for spec in args.group:
            try:
                groups.append([int(t) for t in re.split(r"[,\s]+", spec.strip()) if t])
            except ValueError:
                raise UsageError(f"--group {spec!r}: atoms are whole numbers") from None
    else:
        groups = [args.atoms]
    point = _requested_point(args, job)
    results = []
    for idx in groups:
        try:
            kind, value = measure(point.atoms, idx)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        results.append((idx, kind, value, [point.atoms[i][0] for i in idx]))
    if args.json:
        docs = [{"atoms": [{"atom": i, "element": e} for i, e in zip(idx, elements)],
                 "kind": kind, "value": round(value, 4),
                 "unit": "angstrom" if kind == "distance" else "degree"}
                for idx, kind, value, elements in results]
        if len(docs) == 1:
            _emit_json({"job": job.label, "point": _point_doc(point), **docs[0]})
        else:
            _emit_json({"job": job.label, "point": _point_doc(point), "measurements": docs})
        return _job_exit(job)
    where = describe_point(point)
    for idx, kind, value, elements in results:
        line = f"{measurement_text(kind, idx, value)} ({'-'.join(elements)}) · {job.label}"
        if where:
            line += f" · {where}"
        print(line)
    return _job_exit(job)


# --- select -----------------------------------------------------------------


def _check_cuts(args, atoms, pairs) -> None:
    """Refuse a `--cut I J` that names an atom the geometry does not have or a
    pair the bond rule does not bond, naming the distance so the person can
    see the mistake."""
    for i, j in args.cuts:
        try:
            _check_in_range((i, j), len(atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if (min(i, j), max(i, j)) not in pairs:
            distance = math.dist(atoms[i][1:], atoms[j][1:])
            raise UsageError(f"--cut {i} {j}: atoms {i} and {j} are not bonded: "
                             f"{distance:.2f} Å apart")


def _apply_steps(args, job: Job, atoms: list, adj: list[list[int]], key: str) -> frozenset[int]:
    """The selection `args.steps` build, applied in command-line order to an
    empty set (D10): an `atoms` step adds a range, `name` a saved selection,
    `input` the input's QMAtoms, and each other step the walk or operation of
    its name. Every `ValueError` a core call raises is a usage error."""
    n = len(atoms)
    sel = frozenset()
    for step, value in args.steps:
        try:
            if step == "atoms":
                sel = sel | selection.parse_ranges(value, n)
            elif step == "name":
                saved = named.load_all(key).get(value)
                if saved is None:
                    raise UsageError(f"no selection named {value} for {job.label}")
                reason = named.stale(saved, atoms)
                if reason is not None:
                    raise UsageError(f"the selection {value} was {reason}")
                _check_in_range(saved.atoms, n)
                sel = sel | frozenset(saved.atoms)
            elif step == "input":
                if job.state.program != "orca":
                    raise UsageError(
                        f"--input reads an ORCA input's QMAtoms; {job.label} is a "
                        f"{PROGRAM_NAMES[job.state.program]} job")
                qm = qm_atoms(job.inp_path.read_text(errors="replace"))
                if qm is None:
                    raise UsageError("the input has no QMAtoms")
                _check_in_range(qm, n)
                sel = sel | frozenset(qm)
            elif step == "subtract":
                sel = sel - selection.parse_ranges(value, n)
            elif step == "molecule":
                sel = selection.molecule(adj, sel)
            elif step == "grow":
                if value < 1:
                    raise UsageError("--grow needs N of 1 or more")
                sel = selection.grow(adj, sel, value)
            elif step == "shrink":
                if value < 1:
                    raise UsageError("--shrink needs N of 1 or more")
                sel = selection.shrink(adj, sel, value)
            elif step == "side":
                _check_in_range(value, n)
                sel = sel | selection.side(atoms, adj, value[0], value[1])
            elif step == "ring":
                _check_in_range((value,), n)
                sel = sel | selection.smallest_ring(adj, value)
            elif step == "ring_system":
                _check_in_range((value,), n)
                sel = sel | selection.ring_system(adj, value)
            elif step == "within":
                if value <= 0:
                    raise UsageError("--within needs R greater than 0")
                sel = selection.within(atoms, sel, value)
            elif step == "within_molecules":
                if value <= 0:
                    raise UsageError("--within-molecules needs R greater than 0")
                sel = selection.within_molecules(atoms, adj, sel, value)
            elif step == "hydrogens":
                sel = selection.hydrogens(atoms, adj, sel)
            elif step == "clean_cuts":
                sel = selection.clean_cuts(atoms, adj, sel)
            elif step == "invert":
                sel = selection.invert(n, sel)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    return sel


def _cuts_doc(atoms: list, found: list, bo=None) -> list[dict]:
    """The JSON cut blocks: both atoms and elements, the distance to three
    decimals, D8's reasons why the cut is not clean, and the pair's bond
    order -- `None` when `bo` has none for it (D10, D11)."""
    rows = []
    for c in found:
        value = bondorders.order(bo, c.inside, c.outside)
        rows.append({
            "inside": c.inside,
            "outside": c.outside,
            "inside_element": atoms[c.inside][0],
            "outside_element": atoms[c.outside][0],
            "distance": round(c.distance, 3),
            "clean": c.clean,
            "reasons": list(c.reasons),
            "bond_order": None if value is None else round(value, 4),
        })
    return rows


def _select_list(args, job: Job, key: str) -> int:
    """`select --list`: this job's saved selections by name, with why one
    cannot be used on the geometry this command names. The geometry is read
    only here; a job with none still lists its selections, without
    staleness."""
    saved = named.load_all(key)
    geometry = None
    try:
        geometry = _requested_point(args, job).atoms
    except UsageError:
        pass
    rows = [(name, saved[name], named.stale(saved[name], geometry) if geometry is not None else None)
            for name in sorted(saved)]
    if args.json:
        _emit_json({
            "job": job.label,
            "selections": [
                {"name": name, "atoms": list(item.atoms), "count": len(item.atoms),
                 "stale": reason, "saved_unix_s": item.saved_unix_s}
                for name, item, reason in rows
            ],
        })
        return EXIT_OK
    out = Out(args.max_lines)
    if not rows:
        out(f"no saved selections for {job.label}")
    for name, item, reason in rows:
        line = f"{name:<16}{len(item.atoms)} atoms {selection.orca_ranges(item.atoms)}"
        if reason:
            line += f"  STALE: {reason}"
        out(line)
    out.flush()
    return EXIT_OK


def _select_delete(args, job: Job, key: str) -> int:
    """`select --delete NAME`: remove one saved selection, or exit 2 when the
    job has no selection under that name."""
    if not named.delete(key, args.delete):
        raise UsageError(f"no selection named {args.delete} for {job.label}")
    if args.json:
        _emit_json({"job": job.label, "deleted": args.delete})
        return EXIT_OK
    print(f"deleted {args.delete}")
    return EXIT_OK


@_with_job
def cmd_select(args, job: Job) -> int:
    """A group of atoms, built step by step in command-line order (D10) from
    ORCA's 0-based numbers, saved selections, the input's QMAtoms and walks
    over the bond graph. The bonds the group would cut as a QM or xtb layer
    are checked and named (D8), with the group's formula, electron count and
    parity (D9), and a ready `orcamon focus --group` command. The exit is 0
    whatever the job's status, like `edit`."""
    key = named.job_key(job.state.path, job.state.stem)
    if args.list or args.delete is not None:
        if args.steps:
            raise UsageError("--list and --delete take no selection steps")
        if args.list:
            return _select_list(args, job, key)
        return _select_delete(args, job, key)
    if not args.steps:
        raise UsageError("say what to select: --atoms, --name or --input, then the steps that change it")

    point = _requested_point(args, job)
    atoms = point.atoms
    pairs = bonds(atoms)
    _check_cuts(args, atoms, pairs)
    adj = selection.adjacency(len(atoms), pairs, args.cuts)
    sel = _apply_steps(args, job, atoms, adj, key)

    found = selection.cuts(atoms, adj, sel)
    bo = bondorders.for_point(job, point)
    caps = len(found)
    electrons = selection.electrons(atoms, sel, caps)
    replaced = False
    if args.save is not None:
        try:
            replaced = named.save(key, args.save, sel, atoms)
        except ValueError as exc:
            raise UsageError(str(exc)) from None

    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "atoms": sorted(sel),
            "count": len(sel),
            "formula": selection.formula(atoms, sel),
            "orca": selection.orca_ranges(sel),
            "pieces": selection.pieces(adj, sel),
            "cuts": _cuts_doc(atoms, found, bo),
            "electrons": electrons,
            "caps": caps,
            "saved": args.save,
            "replaced": replaced,
        })
        return EXIT_OK

    out = Out(args.max_lines)
    count = len(sel)
    formula = selection.formula(atoms, sel)
    line = f"{count} atom{'s' if count != 1 else ''}{' ' + formula if formula else ''} · {job.label}"
    where = describe_point(point)
    if where:
        line += f" · {where}"
    out(line)
    out(f"{'atoms':<11}{selection.orca_ranges(sel)}")
    pieces = selection.pieces(adj, sel)
    if pieces > 1:
        out(f"{'pieces':<11}{pieces}, not bonded to each other")
    if not found:
        out(f"{'cuts':<11}none")
    else:
        clean = sum(1 for c in found if c.clean)
        out(f"{'cuts':<11}{len(found)} bond{'s' if len(found) != 1 else ''}, {clean} clean")
        for c in found:
            if c.clean:
                continue
            reasons = ", ".join(selection.REASON_TEXT[r] for r in c.reasons)
            row = (f"{'':<11}{c.inside} {atoms[c.inside][0]}-{c.outside} "
                   f"{atoms[c.outside][0]} {c.distance:.2f} Å: {reasons}")
            value = bondorders.order(bo, c.inside, c.outside)
            if value is not None:
                row += (f", bond order {value:.2f}" if value >= 0.1
                        else ", bond order under 0.1")
            out(row)
    if electrons is None:
        out(f"{'electrons':<11}unknown: an element is not in the periodic table")
    else:
        out(f"{'electrons':<11}{electrons} with {caps} H cap{'s' if caps != 1 else ''}: "
            f"{'even' if electrons % 2 == 0 else 'odd'} at charge 0")
    if args.save is not None:
        out(f"{'saved':<11}{args.save}{' (replaced)' if replaced else ''}")
    if sel:
        geometry_flags = []
        if args.point is not None:
            geometry_flags += ["--point", str(args.point)]
        if args.step is not None:
            geometry_flags += ["--step", str(args.step)]
        if args.cycle is not None:
            geometry_flags += ["--cycle", str(args.cycle)]
        out(f"{'as focus':<11}" + shlex.join(
            ["orcamon", "focus", str(job.file), "--group", selection.cli_ranges(sel), *geometry_flags]))
    out.flush()
    return EXIT_OK


# --- edit -------------------------------------------------------------------


@_with_job
def cmd_edit(args, job: Job) -> int:
    """Write a checked copy of a job's geometry with one side of a bond turned
    or slid, and never in place unless `--replace` asks (D1, D5, D15): the
    source geometry is chosen as `geom` chooses it, the output is a NEW file,
    and an edit that is impossible or that would make a new bond is refused
    rather than written. With `--draft DIR` the new input and geometry go into
    a NEW job directory instead, checked like `orcamon check` and shown in the
    person's TUI; a check error exits 1 but keeps the files (D5). With
    `--replace` (D15) the source job's own seed is overwritten instead, after
    `--yes`, keeping the old input and geometry as `.bak`. The exit code is 0
    whatever the job's status: the file, not the job, is the result."""
    if args.draft is not None or args.replace:
        _orca_only(job, "edit")
    if args.draft is not None and os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: orcamon edit never overwrites a file")
    point = _requested_point(args, job)
    n = len(point.atoms)

    def number(text, cast):
        try:
            return cast(text)
        except ValueError:
            raise UsageError(f"not a number: {text!r}") from None

    if args.move_group is None and (
            args.away_from is not None or args.by is not None or args.until_clear is not None):
        raise UsageError("--away-from, --by and --until-clear go with --move-group")

    if args.move_group is not None:
        if args.away_from is None:
            raise UsageError("--move-group needs --away-from")
        if args.by is not None and args.until_clear is not None:
            raise UsageError("--by and --until-clear cannot be combined: give one")
        if (args.by is None) == (args.until_clear is None):
            raise UsageError("--move-group needs --by or --until-clear")
        if args.move is not None:
            raise UsageError("--move does not apply to --move-group")
        try:
            group = sorted(selection.parse_ranges(args.move_group, n))
            reference = sorted(selection.parse_ranges(args.away_from, n))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        kind, edit_atoms = "move-group", group
    elif args.rotate_bond is not None:
        i, j = number(args.rotate_bond[0], int), number(args.rotate_bond[1], int)
        value = number(args.rotate_bond[2], float)
        kind, edit_atoms = "rotate-bond", [i, j]
    elif args.set_dihedral is not None:
        a, b, c, d = (number(text, int) for text in args.set_dihedral[:4])
        value = number(args.set_dihedral[4], float)
        kind, edit_atoms = "set-dihedral", [a, b, c, d]
    elif args.set_angle is not None:
        a, b, c = (number(text, int) for text in args.set_angle[:3])
        value = number(args.set_angle[3], float)
        kind, edit_atoms = "set-angle", [a, b, c]
    else:
        i, j = number(args.set_distance[0], int), number(args.set_distance[1], int)
        value = number(args.set_distance[2], float)
        kind, edit_atoms = "set-distance", [i, j]

    try:
        _check_in_range(edit_atoms, n)
        if kind == "rotate-bond":
            result = edit.rotate_bond(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "set-dihedral":
            result = edit.set_dihedral(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "set-angle":
            result = edit.set_angle(point.atoms, *edit_atoms, value, move=args.move)
        elif kind == "move-group":
            result = edit.move_group(point.atoms, group, reference,
                                     distance=args.by, until_clear=args.until_clear)
        else:
            result = edit.set_distance(point.atoms, *edit_atoms, value, move=args.move)
    except ValueError as exc:  # edit.EditError is one: the edit cannot be made
        raise UsageError(str(exc)) from None

    # The QM/environment split is only meaningful when the printed geometry
    # holds both layers; a QM-only block or no layering at all has no split.
    qm = job.state.qm_atom_indices
    if not (qm and 0 < len(qm) < n):
        qm = None
    if qm is not None:
        moved_qm = sum(1 for atom in result.moved if atom in qm)
        moved_environment = len(result.moved) - moved_qm
        split = f" ({moved_qm} QM, {moved_environment} environment)"
    else:
        moved_qm = moved_environment = None
        split = ""

    if kind == "rotate-bond":
        action = f"rotate bond {edit_atoms[0]}-{edit_atoms[1]} by {value:+.1f}°"
    elif kind == "move-group":
        action = edit.move_text(group, reference, result)
    else:
        action = edit.set_text(edit_atoms, result)

    def contact(a, b, distance):
        return f"{a} {point.atoms[a][0]}-{b} {point.atoms[b][0]} {distance:.3f} Å"

    closest_line = ("closest new contact: "
                    + (contact(result.closest[1], result.closest[2], result.closest[0])
                       if result.closest else "none"))
    if kind == "move-group":
        ux, uy, uz = result.direction
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms{split}, "
            f"along ({ux:.3f}, {uy:.3f}, {uz:.3f})",
            closest_line,
        ]
    else:
        if result.fixed_side is None:  # an angle whose fixed arm is in a ring
            other = f"the {result.fixed} side is in a ring and cannot move"
        else:
            other = f"--move {result.fixed} moves the other {result.fixed_side}"
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms, the {result.mover} side{split}; {other}",
            closest_line,
        ]
    lines += [f"new bond: {contact(a, b, distance)}" for a, b, distance in result.new_bonds]
    if kind == "move-group" and result.passed:
        lines.append(f"on the way it passes closer than {args.until_clear:.2f} Å to: "
                     + ", ".join(f"{b} {point.atoms[b][0]}" for b in result.passed))

    if kind == "move-group":
        edit_doc = {
            "kind": kind,
            "atoms": sorted(group),
            "value": round(result.distance, 4),
            "away_from": sorted(reference),
            "until_clear": args.until_clear or None,
            "direction": [round(component, 4) for component in result.direction],
            "passed": result.passed,
        }
    else:
        edit_doc = {"kind": kind, "atoms": edit_atoms, "value": value}

    doc = {
        "job": job.label,
        "point": _point_doc(point),
        "edit": edit_doc,
        "before": None if result.before is None else round(result.before, 4),
        "after": None if result.after is None else round(result.after, 4),
        "moved": result.moved,
        "moved_qm": moved_qm or None,
        "moved_environment": moved_environment or None,
        "fixed_side": result.fixed_side,
        "closest": None if result.closest is None else {
            "atoms": [result.closest[1], result.closest[2]],
            "elements": [point.atoms[result.closest[1]][0], point.atoms[result.closest[2]][0]],
            "distance": round(result.closest[0], 4),
        },
        "new_bonds": [{"atoms": [a, b], "elements": [point.atoms[a][0], point.atoms[b][0]],
                       "distance": round(distance, 4)} for a, b, distance in result.new_bonds],
        "written": None,
        "draft": None,
    }

    new = len(result.new_bonds)
    if new and not args.allow_new_bonds:
        if args.json:
            _emit_json(doc)
        else:
            sys.stdout.write("\n".join(lines) + "\n")
        return _error(f"refused: the edit makes {new} new bond{'s' if new != 1 else ''}; "
                      "nothing written (--allow-new-bonds writes it anyway)")

    comment = f"{job.label} · {describe_point(point) or 'latest'} · {action}"
    if args.replace:
        if not args.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        _refuse_if_running(job, "--replace rewrites")
        try:
            written = draft.write_replace(job, result.atoms, comment)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        replaced_job = _load(args, str(written.input))
        found = inputcheck.check_input(replaced_job)
        doc["replace"] = {
            "input": str(written.input),
            "geometry": None if written.geometry is None else str(written.geometry),
            "backups": [str(b) for b in written.backups],
            "warnings": written.warnings,
            "check": {
                "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
            },
            "next": _rerun_hint(job) if job.out_path.exists() else None,
        }
        if args.json:
            _emit_json(doc)
        else:
            text = [f"replaced {job.inp_path.name} "
                    f"(backup {written.backups[0].name}); {n} atoms"]
            text += [f"warning: {w}" for w in written.warnings]
            text += _check_lines(found)
            if job.out_path.exists():
                text.append(
                    f"the old {job.out_path.name} still describes the previous run: "
                    f"{_rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                    f"and starts this one")
            sys.stdout.write("\n".join(text) + "\n")
        return EXIT_JOB_BAD if found.errors else EXIT_OK
    if args.draft is not None:
        try:
            written = draft.write_draft(job, result.atoms, Path(args.draft), comment)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        draft_job = _load(args, str(written.input))
        found = inputcheck.check_input(draft_job)
        queued = False
        if not args.no_focus:
            view = steer.current_view()
            if view is not None:
                file = written.input.resolve()
                if file.is_relative_to(Path(view["root"])):
                    if kind == "move-group":
                        _queue_focus(view, file, group=sorted(group))
                    else:
                        _queue_focus(view, file, atoms=edit_atoms)
                    queued = True
        doc["written"] = str(written.geometry)
        doc["draft"] = {
            "directory": str(written.directory),
            "input": str(written.input),
            "warnings": written.warnings,
            "check": {
                "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
            },
            "focus_queued": queued,
        }
        if args.json:
            _emit_json(doc)
        else:
            text = [*lines,
                    f"wrote draft {args.draft}: {written.input.name}, "
                    f"{written.geometry.name} ({n} atoms)"]
            text += [f"warning: {w}" for w in written.warnings]
            text += _check_lines(found)
            if queued:
                text.append(f"queued for the TUI (pid {view['pid']})")
            sys.stdout.write("\n".join(text) + "\n")
        return EXIT_JOB_BAD if found.errors else EXIT_OK

    try:
        with open(args.output, "w") as f:
            f.write(draft.xyz_text(result.atoms, comment))
    except OSError as exc:
        raise UsageError(f"cannot write {args.output}: {exc}") from None
    if args.json:
        doc["written"] = args.output
        _emit_json(doc)
    else:
        sys.stdout.write("\n".join([*lines, f"wrote {args.output} ({n} atoms)"]) + "\n")
    return EXIT_OK


# --- derive -----------------------------------------------------------------


def _derive_command_job(args, job: Job) -> int:
    """`derive --crest RUNTYPE` (D7-D10): write a new CREST job from one of
    the source's geometries. The job is CREST's own input file: `job.toml`,
    `job.xyz` with the source's geometry, and, with `--hold`, the
    `$constrain` file the person's atoms make. The charge, multiplicity,
    method and solvent come from the person's flags, or from the source for
    the first two. Every refusal comes before anything is written."""
    rt = args.crest
    if args.replace or args.keywords is not None or args.inhess is not None \
            or args.qm_atoms is not None or args.add_qm is not None \
            or args.remove_qm is not None or args.like is not None \
            or args.irc or args.irc_steps is not None or args.irc_step_size is not None \
            or args.single_point:
        raise UsageError("--crest writes a new CREST job: --replace, --keywords, "
                         "--inhess, --like and the QM options are for ORCA inputs, "
                         "and so are --irc and --single-point")
    if args.scan_distance is not None or args.scan_angle is not None \
            or args.scan_dihedral is not None or args.scan_from is not None:
        raise UsageError("--crest writes a new CREST job: --scan-distance, --scan-angle, "
                         "--scan-dihedral and --scan-from are for ORCA inputs")
    if args.method is None:
        raise UsageError("--crest needs --method: gfn2, gfn1, gfn0, gfnff or orca, "
                         "as the person chooses")
    if (args.md_length is not None or args.md_temp is not None) and rt != "dynamics":
        raise UsageError("--md-length and --md-temp work with --crest dynamics")
    if rt == "dynamics" and args.md_length is None:
        raise UsageError("--crest dynamics needs --md-length PS")
    if args.md_length is not None and args.md_length <= 0:
        raise UsageError("--md-length must be positive")
    if args.threads is not None and args.threads < 1:
        raise UsageError("--threads must be at least 1")
    if args.hold is not None and rt in ("protonate", "deprotonate", "tautomerize"):
        raise UsageError(f"--hold cannot be used with --crest {rt}: it changes the atoms")
    orca_flags = (args.orca_cmd, args.orca_input)
    if args.method != "orca" and any(flag is not None for flag in orca_flags):
        raise UsageError("--orca-cmd and --orca-input work with --method orca")
    orca_cmd = orca_template = None
    if args.method == "orca":
        if args.orca_input is None:
            raise UsageError("--method orca needs --orca-input: the ORCA ! line")
        if args.solvent is not None:
            raise UsageError("--method orca takes no --solvent: put solvation on the "
                             "--orca-input line, e.g. CPCM(water)")
        if not args.orca_input.strip().startswith("!"):
            raise UsageError('--orca-input must be an ORCA ! line, e.g. "! r2scan-3c"')
        if "\n" in args.orca_input or "\r" in args.orca_input:
            raise UsageError("--orca-input must be one line: CREST passes only a "
                             "template's first line to ORCA")
        try:
            orca_cmd = str(runner.find_orca(args.orca_cmd))
        except runner.RunError as exc:
            raise UsageError(str(exc).replace("--orca PATH", "--orca-cmd PATH")) from None
        orca_template = cresttoml.orca_template_text(args.orca_input)
    point = _requested_point(args, job)
    charge = args.charge if args.charge is not None else (
        job.input.charge if job.input is not None else None)
    mult = args.mult if args.mult is not None else (
        job.input.mult if job.input is not None else None)
    if charge is None or mult is None:
        raise UsageError("the source's charge and multiplicity are not known: "
                         "give --charge and --mult")
    if args.method == "orca" and mult != 1:
        raise UsageError(
            "--method orca needs a closed-shell job, multiplicity 1 (this one is "
            f"{mult}): CREST 3.0.2 gives ORCA the uhf value as the multiplicity")
    hold = None
    if args.hold is not None:
        try:
            hold = selection.parse_ranges(args.hold, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    force = 0.5 if args.hold_force is None else args.hold_force
    threads = args.threads or os.cpu_count() or 1
    md_temp = args.md_temp if args.md_temp is not None else 298.15
    note = f"{job.label} · {describe_point(point) or 'latest'}"
    try:
        written = cresttoml.write_crest_job(
            point.atoms, Path(args.draft), rt, args.method, note, charge, mult,
            threads, solvent=args.solvent, hold=hold, force=force,
            md_length_ps=args.md_length, md_temp_k=md_temp,
            orca_cmd=orca_cmd, orca_template=orca_template)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    draft_job = _load(args, str(written.input))
    found = commandjob.check_command_job(draft_job)
    queued = False
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = draft_job.file.resolve()
            if file.is_relative_to(Path(view["root"])):
                _queue_focus(view, file)
                queued = True
    command_tokens = commandjob.read_job_file(written.input, "crest") or []
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "draft": {
                "directory": str(written.directory),
                "program": "crest",
                "command": command_tokens,
                "hold": None if hold is None else {"atoms": sorted(hold), "force": force},
                "check": {
                    "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                    "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
                },
                "focus_queued": queued,
            },
        })
    else:
        text = [f"wrote CREST job {args.draft}: job.toml, job.xyz "
                f"({len(point.atoms)} atoms) · {rt} · {args.method}"]
        if hold is not None:
            text.append(f"holding atoms {selection.orca_ranges(hold)} ({len(hold)} atoms) "
                        f"with force constant {force:g}: job.xcontrol")
        text += _check_lines(found)
        if queued:
            text.append(f"queued for the TUI (pid {view['pid']})")
        sys.stdout.write("\n".join(text) + "\n")
    return EXIT_JOB_BAD if found.errors else EXIT_OK


def _total_charge(job: Job) -> tuple:
    """The job's whole-system total charge and multiplicity (D3): the
    `Charge_Total`/`Mult_Total` of a multilayer input's `total` layer, the
    `*` line's otherwise, and `(None, None)` when there is no input."""
    if job.input is None:
        return None, None
    if job.input.multilayer:
        return job.input.layers.get("total", (None, None))
    return job.input.charge, job.input.mult


def _same_system(template: Job, job: Job, atoms) -> None:
    """Refuse a `--like` template that is not the same system as the source
    (D3): the template's size, element order and total charge and
    multiplicity must match the source geometry's."""
    head = f"--like {template.label}"
    n = template.system_atoms()
    if n is None:
        raise UsageError(f"{head}: its system's size is not known")
    if n != len(atoms):
        raise UsageError(f"{head}: its system has {n} atoms and the geometry {len(atoms)}: "
                         "--like takes the input of a job of the same system")
    try:
        own = _requested_point(argparse.Namespace(point=None, step=None, cycle=None),
                               template).atoms
    except UsageError:
        own = None
    if own is not None and len(own) == len(atoms):
        for i, (there, here) in enumerate(zip(own, atoms)):
            if there[0] != here[0]:
                raise UsageError(f"{head}: atom {i} is {there[0]} there and {here[0]} here: "
                                 "--like takes the input of a job of the same system")
    tc, tm = _total_charge(template)
    sc, sm = _total_charge(job)
    if None not in (tc, tm, sc, sm) and (tc, tm) != (sc, sm):
        raise UsageError(f"{head}: its total charge and multiplicity are {tc} {tm} "
                         f"and the source's {sc} {sm}")


# The three scan flags `derive` writes: (dest, ORCA's letter, atoms it takes).
SCAN_KINDS = (("scan_distance", "B", 2), ("scan_angle", "A", 3), ("scan_dihedral", "D", 4))


def _scan_spec(args, point):
    """The scan `derive` writes (D1) as {"kind", "letter", "atoms", "start",
    "end", "steps"}, or None. The start is --scan-from, else the coordinate's
    value in the chosen geometry (measured). Every refusal is before anything
    is written."""
    found = next((k for k in SCAN_KINDS if getattr(args, k[0]) is not None), None)
    if found is None:
        if args.scan_from is not None:
            raise UsageError("--scan-from works with --scan-distance, --scan-angle or "
                             "--scan-dihedral")
        return None
    dest, letter, natoms = found
    flag = "--" + dest.replace("_", "-")
    values = list(getattr(args, dest))
    try:
        atoms = [int(v) for v in values[:natoms]]
        end, steps = float(values[natoms]), int(values[natoms + 1])
    except ValueError:
        raise UsageError(f"{flag}: the atoms and N are whole numbers, END a number") from None
    n = len(point.atoms)
    for a in atoms:
        if not 0 <= a < n:
            raise UsageError(f"atom {a} is out of range: the geometry has {n} atoms (0-{n - 1})")
    if len(set(atoms)) != len(atoms):
        raise UsageError(f"{flag}: an atom is named twice")
    if steps < 2:
        raise UsageError("a scan needs N of at least 2: N counts the points, both ends included")
    start = float(args.scan_from) if args.scan_from is not None else measure(point.atoms, atoms)[1]
    kind = {2: "distance", 3: "angle", 4: "dihedral"}[natoms]
    return {"kind": kind, "letter": letter, "atoms": atoms, "start": start,
            "end": end, "steps": steps}


def _written_run_types(args, template) -> set:
    """The run types of the `!` line a draft will carry: `--keywords` when
    given, the source input's own otherwise. Shared by the relaxed-scan and
    `displace --draft` optimizer checks."""
    if args.keywords is not None:
        line = args.keywords.strip()
        run_types = parse_input(line if line.startswith("!") else f"! {line}").run_types
    else:
        run_types = template.input.run_types if template.input is not None else []
    return {r.lower() for r in run_types}


def _scan_needs_an_optimizer(args, template) -> None:
    """Refuse a scan whose written `!` line runs no optimizer (D2): ORCA reads
    `%geom Scan` only in an optimization, so a scan derived from a frequency
    job without --keywords would not scan."""
    if not _written_run_types(args, template) & OPTIMIZER_RUN_TYPES:
        raise UsageError("a relaxed scan needs an optimization on the ! line (Opt, TightOpt, "
                         "OptTS, ...): pass --keywords with one")


@_with_job
def cmd_derive(args, job: Job) -> int:
    """Write a NEW job from one of the job's geometries (D6): the source
    input's text with its `!` lines optionally replaced by --keywords and its
    geometry replaced by the requested point's. It is checked like
    `orcamon check` and shown in the person's TUI; a check error exits 1 but
    keeps the files. Every refusal (an existing directory, a `%coords`
    source, an unreadable input) leaves nothing behind.

    With `--replace` (D15) the source job's own seed is overwritten instead:
    it needs an explicit `--yes`, refuses a job that may still be running,
    keeps the old input and geometry as `.bak` (the first `.bak` is never
    replaced) and names the `--rerun` the old output needs.

    `--inhess HJOB` (D17) starts the written job from HJOB's finished Hessian:
    its `inhess Read`/`InHessName` lines go into the input's `%geom` block and
    its `Calc_Hess` line goes, both for a draft and for a replace. HJOB must
    have a `<stem>.hess`; nothing is written without it.

    `--qm-atoms`, `--add-qm` and `--remove-qm` (D5) rewrite the atoms of the
    input's existing `QMAtoms { }` list; an input without one is refused. A
    changed list warns that the `*` line's charge and multiplicity are the QM
    region's and must be checked again.

    `--like JOB` (D2, D3) takes the new job's input from JOB, a job of the
    same system -- e.g. a multilayer job's `%qmmm` block for a single-layer
    job's geometry: its `!` lines (unless `--keywords`), its blocks and its
    `*` line's charge and multiplicity, with the source's geometry. JOB's
    leading comments are not copied, and a JOB of another system (size,
    element order, total charge or multiplicity) is refused before a
    directory exists. It works with `--draft` only.

    With `--crest RUNTYPE` (D7-D10) the new job is CREST's own input file
    instead: `job.toml` and `job.xyz`, with the person's method, solvent and
    runtype, and, with `--hold`, a `$constrain` file holding the chosen
    atoms' shape."""
    if args.crest is not None:
        return _derive_command_job(args, job)
    crest_only = (args.method is not None or args.solvent is not None
                  or args.threads is not None or args.charge is not None
                  or args.mult is not None or args.md_length is not None
                  or args.md_temp is not None or args.orca_cmd is not None
                  or args.orca_input is not None)
    if args.hold is not None or args.hold_force is not None:
        raise UsageError("--hold works with --crest")
    if crest_only:
        raise UsageError("--method, --solvent, --threads, --charge, --mult, "
                         "--md-length, --md-temp and the --orca options work with --crest")
    if (args.irc_steps is not None or args.irc_step_size is not None) and not args.irc:
        raise UsageError("--irc-steps and --irc-step-size work with --irc")
    _orca_only(job, "derive")
    inhess = None
    inhess_doc = None
    if args.inhess:
        inhess, inhess_doc = _seed_hessian(args, args.inhess)
    point = _requested_point(args, job)
    template = job
    if args.like is not None:
        if args.replace:
            raise UsageError("--like writes a new job: use it with --draft, not --replace")
        try:
            template = _load(args, args.like)
        except ResolveError as exc:
            raise UsageError(str(exc)) from None
        _orca_only(template, "derive --like")
        _same_system(template, job, point.atoms)
    scan = _scan_spec(args, point)
    if args.single_point:
        if args.replace:
            raise UsageError("--single-point writes a new draft: use it with --draft, "
                             "not --replace")
        if args.irc:
            raise UsageError("--single-point and --irc do not combine")
        if inhess is not None:
            raise UsageError("--single-point and --inhess do not combine")
        if scan is not None:
            raise UsageError("--single-point and a --scan-* do not combine")
    removed: list[str] = []
    if scan is not None:
        if inhess is not None:
            raise UsageError("--inhess and a --scan-* do not combine: a relaxed scan is "
                             "driven by the model Hessian")
        _scan_needs_an_optimizer(args, template)
        removed = draft.opt_hessian_lines(template.inp_path.read_text(errors="replace"))
        scan["removed"] = removed
    scan_tuple = None if scan is None else (scan["letter"], scan["atoms"], scan["start"],
                                            scan["end"], scan["steps"])
    scan_lines = [] if scan is None else [
        f"scan       {scan['kind']} {scan['atoms']} = {scan['start']:.4f} -> {scan['end']:g}, "
        f"{scan['steps']} steps"]
    if removed:
        scan_lines.append(f"removed    {', '.join(removed)}: a relaxed scan is driven by "
                          "the model Hessian")
    irc = None
    irc_doc = None
    irc_lines: list[str] = []
    if args.irc:
        if args.replace:
            raise UsageError("--irc writes a new draft: use it with --draft, not --replace")
        if inhess is not None:
            raise UsageError("--irc and --inhess both set a starting Hessian: use one")
        if scan is not None:
            raise UsageError("--irc and a --scan-* do not combine")
        if "irc" not in _written_run_types(args, template):
            raise UsageError("an IRC job needs IRC on the ! line: pass --keywords with IRC")
        hess = job.state.path / f"{job.state.stem}.hess"
        if not hess.is_file():
            raise UsageError(f"{job.label} has no {hess.name}: an IRC reads a finished Hessian")
        steps = 1 if args.irc_steps is None else args.irc_steps
        step_size = 0.1 if args.irc_step_size is None else args.irc_step_size
        if steps < 1:
            raise UsageError(f"--irc-steps must be at least 1, got {steps}")
        if not math.isfinite(step_size) or step_size <= 0:
            raise UsageError(f"--irc-step-size must be positive, got {step_size:g}")
        irc = (hess, steps, step_size)
        irc_doc = {"steps": steps, "step_size": step_size, "hessian": hess.name}
        irc_lines = [f"IRC        {steps} step(s) each direction, reads {hess.name}, "
                     f"initial displacement {step_size:g}"]
    after = None
    qm_doc = None
    qm_lines: list[str] = []
    if args.qm_atoms is not None or args.add_qm is not None or args.remove_qm is not None:
        before = qm_atoms(template.inp_path.read_text(errors="replace"))
        if before is None:
            raise UsageError("the input has no QMAtoms { } list to change: "
                             "take a multilayer job's input with derive --like JOB")
        spec = next(value for value in (args.qm_atoms, args.add_qm, args.remove_qm)
                    if value is not None)
        try:
            chosen = selection.parse_ranges(spec, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if args.qm_atoms is not None:
            after = chosen
        elif args.add_qm is not None:
            after = before | chosen
        else:
            after = before - chosen
        qm_doc = {"before": sorted(before), "after": sorted(after)}
        qm_lines = [f"QMAtoms {len(before)} -> {len(after)} atoms: "
                    f"{selection.orca_ranges(after)}"]
        if after != before:
            charge = "?" if template.input is None or template.input.charge is None \
                else template.input.charge
            mult = "?" if template.input is None or template.input.mult is None \
                else template.input.mult
            qm_lines.append(f"warning: the * line's charge {charge} and multiplicity {mult} "
                            "are the QM region's; QMAtoms changed, so check them")
    if args.replace:
        if not args.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        _refuse_if_running(job, "--replace rewrites")
        note = f"{job.label} · {describe_point(point) or 'latest'}"
        try:
            written = draft.write_replace(job, point.atoms, note, keywords=args.keywords,
                                          inhess=inhess, qm_atoms=after, scan=scan_tuple)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        replaced_job = _load(args, str(written.input))
        found = inputcheck.check_input(replaced_job)
        has_out = job.out_path.exists()
        if args.json:
            _emit_json({
                "job": job.label,
                "point": _point_doc(point),
                "scan": scan,
                "replace": {
                    "input": str(written.input),
                    "geometry": None if written.geometry is None else str(written.geometry),
                    "backups": [str(b) for b in written.backups],
                    "warnings": written.warnings,
                    "inhess": inhess_doc,
                    "qm_atoms": qm_doc,
                    "check": {
                        "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                        "warnings": [{"code": f.code, "message": f.message}
                                     for f in found.warnings],
                    },
                    "next": _rerun_hint(job) if has_out else None,
                },
            })
        else:
            text = [f"replaced {job.inp_path.name} "
                    f"(backup {written.backups[0].name}); {len(point.atoms)} atoms"]
            text += qm_lines
            text += scan_lines
            text += [f"warning: {w}" for w in written.warnings]
            text += _check_lines(found)
            if has_out:
                text.append(
                    f"the old {job.out_path.name} still describes the previous run: "
                    f"{_rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                    f"and starts this one")
            sys.stdout.write("\n".join(text) + "\n")
        return EXIT_JOB_BAD if found.errors else EXIT_OK
    if os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    note = f"{job.label} · {describe_point(point) or 'latest'}"
    if template is not job:
        note += f" · input of {template.label}"
    try:
        written = draft.write_draft(template, point.atoms, Path(args.draft), note,
                                    keywords=args.keywords, inhess=inhess, qm_atoms=after,
                                    keep_header=template is job, scan=scan_tuple, irc=irc,
                                    single_point=args.single_point)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    draft_job = _load(args, str(written.input))
    found = inputcheck.check_input(draft_job)
    queued = False
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = written.input.resolve()
            if file.is_relative_to(Path(view["root"])):
                _queue_focus(view, file)
                queued = True
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "scan": scan,
            "draft": {
                "directory": str(written.directory),
                "input": str(written.input),
                "warnings": written.warnings,
                "inhess": inhess_doc,
                "qm_atoms": qm_doc,
                **({"irc": irc_doc} if irc_doc is not None else {}),
                **({"single_point": True} if args.single_point else {}),
                "check": {
                    "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                    "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
                },
                "focus_queued": queued,
            },
        })
    else:
        text = [f"wrote draft {args.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(point.atoms)} atoms)"]
        if template is not job:
            text.append(f"input of {template.label}, geometry of {job.label} · "
                        f"{describe_point(point) or 'latest'}")
        text += qm_lines
        text += scan_lines
        text += irc_lines
        if args.single_point:
            text.append("single point: the %geom, %irc and %neb blocks were dropped")
        text += [f"warning: {w}" for w in written.warnings]
        text += _check_lines(found)
        if queued:
            text.append(f"queued for the TUI (pid {view['pid']})")
        sys.stdout.write("\n".join(text) + "\n")
    return EXIT_JOB_BAD if found.errors else EXIT_OK


# --- new --------------------------------------------------------------------


def cmd_new(args) -> int:
    """Write a NEW checked, not-run job from a structure file (D9): an
    `.xyz`, `.mol` or `.sdf` (V2000, its first record) becomes `<stem>.xyz`
    plus `<stem>.inp` with the keywords line given. Charge and multiplicity
    are required -- orcamon does not guess them -- and the new job is checked
    like `orcamon check` and shown in the person's TUI unless --no-focus."""
    suffix = Path(args.file).suffix.lower()
    if suffix not in (".xyz", ".mol", ".sdf"):
        return _error(f"{args.file}: orcamon new reads .xyz, .mol and .sdf files")
    source = Path(args.file)
    atoms = read_xyz(source) if suffix == ".xyz" else read_molfile(source)
    if not atoms:
        return _error(f"no atoms in {args.file}")
    try:
        written = draft.write_new(atoms, Path(args.draft), str(args.file),
                                  args.keywords, args.charge, args.mult, args.stem)
    except draft.DraftError as exc:
        return _error(str(exc))
    draft_job = _load(args, str(written.input))
    found = inputcheck.check_input(draft_job)
    queued = False
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = written.input.resolve()
            if file.is_relative_to(Path(view["root"])):
                _queue_focus(view, file)
                queued = True
    if args.json:
        _emit_json({
            "source": str(args.file),
            "draft": {
                "directory": str(written.directory),
                "input": str(written.input),
                "geometry": str(written.geometry),
                "atoms": len(atoms),
                "check": {
                    "errors": [{"code": f.code, "message": f.message} for f in found.errors],
                    "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
                },
                "focus_queued": queued,
            },
        })
    else:
        text = [f"wrote job {args.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(atoms)} atoms)"]
        text += _check_lines(found)
        if queued:
            text.append(f"queued for the TUI (pid {view['pid']})")
        sys.stdout.write("\n".join(text) + "\n")
    return EXIT_JOB_BAD if found.errors else EXIT_OK


# --- build ------------------------------------------------------------------


@_with_job
def cmd_build(args, job: Job) -> int:
    """Replace picked atoms and what lies beyond them with a fragment (D4):
    one pick substitutes, two bridge, and the product is written as a checked
    draft job shown in the person's TUI, or as an XYZ with `-o` (D7). Bond
    orders are read from the job's geometry at the job's charge, so an
    unknown charge is refused (D6), as is a multilayer source, whose QMAtoms
    are set afterwards (D8). RDKit is an optional extra (D3): the build
    package is imported here and its absence is a usage error."""
    if args.draft is not None:
        _orca_only(job, "build --draft")
    if job.input is not None and job.input.multilayer:
        raise UsageError("build works on a single-layer job; set QMAtoms afterwards "
                         "with orcamon derive --qm-atoms")
    try:
        from ..build import core
    except ImportError:
        raise UsageError("orcamon build needs RDKit: pip install 'orcamon[build]'") from None
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: build never writes over a file")
    if args.draft is not None and os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    point = _requested_point(args, job)
    if job.input is None or job.input.charge is None:
        raise UsageError("the job's charge is not known: build reads bond orders at the job's charge")
    try:
        built = core.build(point.atoms, job.input.charge, list(args.at), args.fragment)
    except core.BuildError as exc:
        raise UsageError(str(exc)) from None

    n, kept = len(built.atoms), built.kept
    elements = [atom[0] for atom in built.atoms]
    note = (f"{job.label} · {describe_point(point) or 'latest'} · build {args.fragment} "
            f"at {' '.join(map(str, args.at))}")
    lines = [
        "replaced " + ", ".join(
            f"atom {picked}" + (f" (and {removed - 1} beyond it)" if removed > 1 else "")
            for picked, removed in zip(args.at, built.removed)) + f" with {args.fragment}",
        f"formula {built.formula[0]} -> {built.formula[1]}, "
        f"charge {built.charge[0]} -> {built.charge[1]}",
        "new bonds " + ", ".join(f"{a}-{b} {elements[a]}-{elements[b]} {distance:.2f} Å"
                                 for a, b, distance in built.new_bonds),
    ]
    if built.fit is not None:
        lines.append(f"fit onto the sites {built.fit:.2f} Å")
    distance, first, second = built.contact
    lines.append(f"closest new contact {distance:.2f} Å "
                 f"({elements[first]}{first}-{elements[second]}{second})")
    if distance < 1.5:
        lines.append("warning: a new atom is closer than 1.5 Å to another")
    lines.append(f"kept atoms 0-{kept - 1} keep their order; new atoms {kept}-{n - 1}")

    doc = {
        "job": job.label,
        "point": _point_doc(point),
        "build": {
            "picks": list(args.at),
            "fragment": args.fragment,
            "atoms": n,
            "kept": kept,
            "new": [kept, n - 1],
            "removed": list(built.removed),
            "formula": [built.formula[0], built.formula[1]],
            "charge": [built.charge[0], built.charge[1]],
            "new_bonds": [{"atoms": [a, b], "distance": round(d, 3)}
                          for a, b, d in built.new_bonds],
            "fit": None if built.fit is None else round(built.fit, 3),
            "contact": {"atoms": [first, second], "distance": round(distance, 3)},
            "output": None,
            "check": None,
            "focus_queued": False,
        },
    }

    if args.output is not None:
        try:
            with open(args.output, "w") as f:
                f.write(draft.xyz_text(built.atoms, note))
        except OSError as exc:
            raise UsageError(f"cannot write {args.output}: {exc}") from None
        doc["build"]["output"] = str(args.output)
        head = f"wrote {args.output} ({n} atoms: {kept} kept, {n - kept} new)"
        if args.json:
            _emit_json(doc)
        else:
            sys.stdout.write("\n".join([head, *lines]) + "\n")
        return EXIT_OK

    try:
        written = draft.write_draft(job, built.atoms, Path(args.draft), note,
                                    whole_system=False, charge=built.charge[1])
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    draft_job = _load(args, str(written.input))
    found = inputcheck.check_input(draft_job)
    queued = False
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = written.input.resolve()
            if file.is_relative_to(Path(view["root"])):
                _queue_focus(view, file)
                queued = True
    doc["build"]["output"] = str(written.directory)
    doc["build"]["check"] = {
        "errors": [{"code": f.code, "message": f.message} for f in found.errors],
        "warnings": [{"code": f.code, "message": f.message} for f in found.warnings],
    }
    doc["build"]["focus_queued"] = queued
    text = [f"wrote draft {args.draft}: {written.input.name}, {written.geometry.name} "
            f"({n} atoms: {kept} kept, {n - kept} new)", *lines]
    text += [f"warning: {warning}" for warning in written.warnings]
    text += _check_lines(found)
    if queued:
        text.append(f"queued for the TUI (pid {view['pid']})")
    if args.json:
        _emit_json(doc)
    else:
        sys.stdout.write("\n".join(text) + "\n")
    return EXIT_JOB_BAD if found.errors else EXIT_OK


# --- check ------------------------------------------------------------------


def _check_lines(result) -> list[str]:
    """`check`'s text: one line per finding and the summary. Shared with
    `edit --draft`, which checks the new input the same way (D5)."""
    lines = [f"error: {finding.message}" for finding in result.errors]
    lines += [f"warning: {finding.message}" for finding in result.warnings]
    if result.atoms is not None and result.electrons is not None:
        detail = (f"{result.atoms} atoms, {result.electrons} electrons, "
                  f"charge {result.charge}, multiplicity {result.mult}")
    else:
        detail = "atoms not read"
    parts = []
    if result.seed_hessian_displacements is not None:
        parts.append(f"seed about {result.seed_hessian_displacements}")
    if result.final_hessian_displacements is not None:
        parts.append(f"final about {result.final_hessian_displacements}")
    if parts:
        detail += " · numerical Hessian " + ", ".join(parts) + " displaced gradients"
    lines.append(f"{len(result.errors)} error(s), {len(result.warnings)} warning(s) · {detail}")
    return lines


@_with_job
def cmd_check(args, job: Job) -> int:
    """What in the input would fail or mislead before it runs (D6): the
    geometry the atom checks need, the whole system's electron count against
    its multiplicity, every atom number the input names, this machine's CPUs
    and memory, and an output a re-run would overwrite. An xtb or CREST job
    is checked from its job file instead (D1): the same geometry and electron
    checks, plus the constraint file and the geometry format the command
    names. Exit 1 on an error; a warning is not one, because the program
    would still start."""
    path = commandjob.job_file(job.state.path, job.state.stem, job.state.program)
    if job.state.program in ("xtb", "crest") and path.is_file():
        result = commandjob.check_command_job(job)
    else:
        _orca_only(job, "check")
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    xtb = _external_xtb(args, job)
    if args.json:
        doc = {
            "job": job.label, "atoms": result.atoms, "electrons": result.electrons,
            "charge": result.charge, "mult": result.mult,
            "seed_hessian_displacements": result.seed_hessian_displacements,
            "final_hessian_displacements": result.final_hessian_displacements,
            "errors": [{"code": f.code, "message": f.message} for f in result.errors],
            "warnings": [{"code": f.code, "message": f.message} for f in result.warnings],
        }
        if xtb is not None:
            doc["external_xtb"] = xtb
        _emit_json(doc)
        return EXIT_JOB_BAD if result.errors else EXIT_OK
    for line in _check_lines(result):
        print(line)
    if xtb is not None:
        print(_external_xtb_text(xtb))
    return EXIT_JOB_BAD if result.errors else EXIT_OK


# --- connectivity -----------------------------------------------------------


@_with_job
def cmd_connectivity(args, job: Job) -> int:
    """The bonds a run formed and broke (D3), from the first geometry the
    output printed -- what ORCA started from, not the input file it
    overwrites (D7) -- to the geometry asked for. On an IRC or NEB,
    `--point N` compares the TS (image 0) with point N instead."""
    if args.point is not None:
        first_point = _path_point(job, 0)
        last_point = _requested_point(args, job, whole_system=False)
        before_atoms, after_atoms = first_point.atoms, last_point.atoms
        first_name, last_name = first_point.label, last_point.label
        first_error = first_name
    else:
        if not job.state.start_atoms:
            raise UsageError("this output has printed no geometry yet: nothing to compare")
        before_atoms = job.state.start_atoms
        last_point = _requested_point(args, job, whole_system=False)
        after_atoms = last_point.atoms
        first_name = "first printed geometry"
        last_name = describe_point(last_point) or "latest"
        first_error = "the first printed geometry"
    if len(before_atoms) != len(after_atoms):
        raise UsageError(
            f"{first_error} has {len(before_atoms)} atoms and {last_name} has {len(after_atoms)}: "
            "ORCA printed different parts of the system, so they cannot be compared")
    formed, broken, n = edit.bond_changes(before_atoms, after_atoms)
    # The bond orders belong to a geometry, not to the comparison: the point
    # asked for when it has a block, else -- only without --point -- the first
    # printed geometry, which is where ORCA often prints its one Mayer block.
    bo_point = last_point
    bo = bondorders.for_point(job, last_point)
    if bo is None and args.point is None:
        start = next((p for p in job.state.points if p.atoms is job.state.start_atoms), None)
        if start is not None:
            bo = bondorders.for_point(job, start)
            if bo is not None:
                bo_point = start
    where = None
    found = []
    if bo is not None:
        where = describe_point(bo_point) or "latest"
        found = bondorders.disagreements(bo_point.atoms, bonds(bo_point.atoms), bo)
    # D11: every six-ring both geometries still hold whose chair reading moved.
    shape = rings.shape_changes(before_atoms, after_atoms)

    def chair(is_a_chair: bool) -> str:
        return "chair" if is_a_chair else "not a chair"

    if args.json:
        def changes(items):
            return [{"atoms": [a, b], "elements": [before_atoms[a][0], before_atoms[b][0]],
                     "before": round(d0, 3), "after": round(d1, 3)}
                    for a, b, d0, d1 in items]

        def orders(items):
            return [{"atoms": [i, j], "elements": [bo_point.atoms[i][0], bo_point.atoms[j][0]],
                     "distance": round(d, 3), "order": round(o, 4)}
                    for i, j, d, o, kind in items]

        doc = {"job": job.label, "from": first_name, "to": last_name, "bonds": n,
               "formed": changes(formed), "broken": changes(broken),
               "bond_orders": None if bo is None else {
                   "source": bo.source, "point": where,
                   "weak": orders([row for row in found if row[4] == "weak"]),
                   "partial": orders([row for row in found if row[4] == "partial"]),
               },
               "rings": [{"atoms": list(ring), "before": chair(was), "after": chair(now)}
                         for ring, was, now in shape]}
        if args.list:
            doc["current"] = [
                {"atoms": [i, j], "elements": [after_atoms[i][0], after_atoms[j][0]],
                 "distance": round(math.dist(after_atoms[i][1:], after_atoms[j][1:]), 3)}
                for i, j in edit.bonded_pairs(after_atoms)]
        _emit_json(doc)
        return _job_exit(job)
    lines = []
    if formed or broken:
        lines.append(f"{first_name} -> {last_name}: "
                     f"{len(formed)} bond{'s' if len(formed) != 1 else ''} formed, "
                     f"{len(broken)} broken")
    else:
        lines.append(f"{first_name} -> {last_name}: no bond formed or broken ({n} bonds)")
    for label, items in (("formed", formed), ("broken", broken)):
        for a, b, d0, d1 in items:
            lines.append(f"{label}  {a} {before_atoms[a][0]}-{b} {before_atoms[b][0]}  "
                         f"{d0:.2f} -> {d1:.2f} Å")
    if bo is not None:
        if not found:
            lines.append(f"bond orders ({bo.source}, {where}): the distance rule agrees")
        else:
            count = len(found)
            lines.append(f"bond orders ({bo.source}, {where}): {count} "
                         f"pair{'s' if count != 1 else ''} the distance rule reads otherwise")
            for i, j, d, o, kind in found:
                side = ("bonded by distance, bond order " if kind == "weak"
                        else "not bonded by distance, bond order ")
                value = f"{o:.2f}" if o >= 0.1 else "under 0.1"
                lines.append(f"{kind:<9}{i} {bo_point.atoms[i][0]}-{j} "
                             f"{bo_point.atoms[j][0]} {d:.2f} Å: {side}{value}")
    for ring, was, now in shape:
        lines.append(f"ring {'-'.join(map(str, ring))} "
                     f"({selection.formula(before_atoms, ring)}): {chair(was)} -> {chair(now)}")
    if args.list:
        lines.append(f"current bonds ({n}):")
        lines += [f"bond  {i} {after_atoms[i][0]}-{j} {after_atoms[j][0]}  "
                  f"{math.dist(after_atoms[i][1:], after_atoms[j][1:]):.3f} Å"
                  for i, j in edit.bonded_pairs(after_atoms)]
    lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                 "1.0 Å between hydrogens")
    sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- run --------------------------------------------------------------------


def _first_free_output(out_path: Path, stem: str) -> int:
    """The first free `<stem>.out.N` (D3): the keepsake name a rerun leaves
    the old output under is itself never overwritten."""
    n = 1
    while out_path.with_name(f"{stem}.out.{n}").exists():
        n += 1
    return n


@_with_job
def cmd_run(args, job: Job) -> int:
    """Start ORCA, xtb or CREST on this machine (D3, D4, D6). Every refusal
    comes before anything is written, so the job's directory is untouched
    unless the run actually starts: a login node, no binary, a job already
    running, an input with errors, `nprocs` above 1 with no `mpirun`, or an
    output that is already there. An xtb or CREST job is started from the
    command its job file holds (D1). `--rerun` keeps the old output as
    `<stem>.out.N`; `--dry-run` makes every check and starts nothing. The
    process is detached from this shell, and a program that dies within
    `--settle` seconds is reported with its output's tail: exit 1, or exit 0
    when it exited 0 and the job then reads `finished` (D3)."""
    program = job.state.program
    stem = job.state.stem
    tokens = None
    if program != "orca":
        # The job file is the command `run` starts; without one there is
        # nothing to run (D1, D6).
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, stem, program), program)
        if tokens is None:
            if program == "crest":
                raise UsageError(f"{job.label} has no {stem}.toml job file: "
                                 f"write one with orcamon derive --crest RUNTYPE")
            raise UsageError(f"{job.label} has no {stem}.xtb job file: orcamon writes "
                             f"no xtb jobs; orcamon derive --crest ancopt writes a "
                             f"CREST optimization")
    env_source, env_keys, env = _run_environment(args)
    if not args.local:
        login = runner.slurm_login_node()
        if login is not None:
            raise UsageError(login)
    try:
        if program == "orca":
            binary = runner.find_orca(args.orca)
        else:
            binary = runner.find_program(program, getattr(args, program))
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    if program == "orca":
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.driver_pids(job.state.path, stem))
    else:
        # An xtb or CREST run has no driver: its own process on the job's
        # coordinate file is the run (D6).
        running = ((job.liveness is not None and (job.liveness.alive is True
                                                  or job.liveness.queued))
                   or runner.program_pids(job.state.path, program, tokens[1]))
    if running:
        raise UsageError(f"{job.label} is already running: orcamon stop it first, "
                         "if the person asks")
    if program == "orca":
        if job.input is None:
            raise UsageError(f"no readable input: {job.inp_path}")
        result = inputcheck.check_input(job)
    else:
        result = commandjob.check_command_job(job)
    for finding in result.errors:
        print(f"error: {finding.message}")
    if result.errors:
        n = len(result.errors)
        raise UsageError(f"the input has {n} error{'s' if n != 1 else ''}: "
                         f"fix them before running (orcamon check {job.label})")
    warnings = [f for f in result.warnings if f.code != "output_exists"]
    if program == "orca":
        nprocs = job.input.nprocs or 1
        if nprocs > 1 and shutil.which("mpirun") is None:
            raise UsageError(f"nprocs {nprocs} needs mpirun on PATH: "
                             "ORCA runs its parallel modules through it")

    # ORCA's output is its log path; an xtb or CREST run always writes
    # `<stem>.out`, whether or not discovery has found a log for it yet (D1).
    out = job.out_path if program == "orca" else job.state.path / f"{stem}.out"
    free = previous = None
    if out.exists():
        free = _first_free_output(out, stem)
        if not args.rerun:
            raise UsageError(f"{stem}.out exists: --rerun moves it to "
                             f"{stem}.out.{free} and runs again")
        previous = str(out.with_name(f"{stem}.out.{free}"))

    doc = {
        "job": job.label, "dry_run": bool(args.dry_run),
        "orca": str(binary) if program == "orca" else None,
        "program": program, "binary": str(binary),
        "output": str(out), "previous_output": previous,
        "env_file": str(env_source) if env_keys is not None else None,
        "env_keys": env_keys or [],
        "pid": None, "exited": None, "tail": [],
        "warnings": [{"code": f.code, "message": f.message} for f in warnings],
        "focus_queued": False,
    }
    if not args.json:
        for finding in warnings:
            print(f"warning: {finding.message}")

    if args.dry_run:
        if args.json:
            _emit_json(doc)
        else:
            if env_keys is not None:
                keys = ", ".join(env_keys) if env_keys else "no keys"
                print(f"env file: {env_source} (keys: {keys})")
            else:
                print(f"env file: none (looked for {env_source})")
            if previous is not None:
                print(f"would move {stem}.out to {stem}.out.{free}")
            if program == "orca":
                print(f"would start: {binary} {stem}.inp in {job.state.path}")
            else:
                print(f"would start: {binary} {shlex.join(tokens[1:])} "
                      f"in {job.state.path}")
        return EXIT_OK

    if previous is not None:
        os.replace(out, previous)

    if program == "orca":
        pid, code, tail = runner.start_orca(binary, job.state.path, stem,
                                            args.settle, env=env)
    else:
        pid, code, tail = runner.start_program(binary, job.state.path, stem,
                                               tokens, args.settle, env=env)
    doc["tail"] = tail
    if code is not None:
        doc["exited"] = code
        name = "ORCA" if program == "orca" else program
        if code == 0:
            # A program that finished well inside the watch window left a job
            # that reads FINISHED: that is a success, not an early exit (D3).
            # A reload that cannot resolve the job falls through to today's
            # refusal; a different job (a directory holding two) is not this
            # run's result either.
            try:
                done = _load(args, str(out))
            except (UsageError, ResolveError):
                done = None
            if (done is not None and done.label == job.label
                    and done.status is Status.FINISHED):
                if args.json:
                    _emit_json(doc)
                else:
                    for line in tail:
                        print(line)
                    print(f"{name} finished within {args.settle:g} s: "
                          f"orcamon show {job.label} has the result")
                return EXIT_OK
        if args.json:
            _emit_json(doc)
        else:
            for line in tail:
                print(line)
        print(f"orcamon: {name} exited with status {code} within {args.settle:g} s; "
              "the output's last lines are above", file=sys.stderr)
        return EXIT_JOB_BAD

    doc["pid"] = pid
    runner.write_pidfile(job.state.path, stem, pid, program)
    if not args.json:
        if program == "orca":
            print(f"started {job.label}: pid {pid}, {binary} {stem}.inp, output {out}")
        else:
            print(f"started {job.label}: pid {pid}, "
                  f"{binary} {shlex.join(tokens[1:])}, output {out}")
    if not args.no_focus:
        view = steer.current_view()
        if view is not None:
            file = (job.inp_path if program == "orca" else job.file).resolve()
            if file.is_relative_to(Path(view["root"])):
                _queue_focus(view, file)
                doc["focus_queued"] = True
                if not args.json:
                    print(f"queued for the TUI (pid {view['pid']})")
    if args.json:
        _emit_json(doc)
    return EXIT_OK


# --- stop -------------------------------------------------------------------


@_with_job
def cmd_stop(args, job: Job) -> int:
    """End a job's ORCA, xtb or CREST run on this machine (D6, D7): the
    `orca` driver running that job's input, or the `xtb`/`crest` processes
    on the coordinate file its command names, and their whole process trees,
    and nothing else -- SIGTERM to all of them, then SIGKILL to whatever
    outlives `--grace` seconds. A job SLURM runs is refused with the
    `scancel` command to use instead: its processes are not on this node for
    `stop` to find."""
    program = job.state.program
    stem = job.state.stem
    if job.liveness is not None and job.liveness.source == "slurm" and job.liveness.sched_id:
        raise UsageError(f"{job.label} runs under SLURM as job {job.liveness.sched_id}: "
                         f"stop it with scancel {job.liveness.sched_id}")
    if program == "orca":
        roots = runner.driver_pids(job.state.path, stem)
        if not roots:
            raise UsageError(f"{job.label} is not running: no ORCA in {job.state.path} "
                             f"names {stem}.inp")
    else:
        # An xtb or CREST job file names the coordinate file directly; a run
        # found from its log alone says it in the log, and one whose first
        # output is not written yet keeps the fixed name `run` writes (D6).
        tokens = commandjob.read_job_file(
            commandjob.job_file(job.state.path, stem, program), program)
        coordinate = tokens[1] if tokens is not None else (
            getattr(job.state, "coordinate_file", None) or "job.xyz")
        roots = runner.program_pids(job.state.path, program, coordinate)
        if not roots:
            raise UsageError(f"{job.label} is not running: no {program} in "
                             f"{job.state.path} runs {coordinate}")
    try:
        terminated, killed = runner.stop_tree(roots, args.grace)
    except runner.RunError as exc:
        raise UsageError(str(exc)) from None
    if args.json:
        _emit_json({"job": job.label, "terminated": terminated, "killed": killed})
        return EXIT_OK
    n = len(terminated)
    print(f"stopped {job.label}: SIGTERM to {n} process{'es' if n != 1 else ''} "
          f"({', '.join(map(str, terminated))})")
    if killed:
        m = len(killed)
        print(f"SIGKILL to {m} that outlived {args.grace:g} s "
              f"({', '.join(map(str, killed))})")
    return EXIT_OK


# --- clean ------------------------------------------------------------------


@_with_job
def cmd_clean(args, job: Job) -> int:
    """Delete the job's own scratch files (D9): the displaced-gradient,
    cosmo, gbw and tmp files directly in its directory, never `<stem>.gbw`,
    the final wavefunction a restart reads, and never its input, output,
    Hessian, geometry or another job's files. `--dry-run` names what would go
    and removes nothing; without `--yes` nothing is removed at all. A job
    that may still be running is refused even for `--dry-run`, so the answer
    is the same either way."""
    _orca_only(job, "clean")
    if not args.scratch:
        raise UsageError("clean removes only --scratch files; pass --scratch")
    _refuse_if_running(job, "clean touches")
    files = inventory.scratch_files(job.state.path, job.state.stem)
    total = sum(path.stat().st_size for path in files)
    n = len(files)
    doc = {"job": job.label, "removed": n, "bytes": total,
           "dry_run": bool(args.dry_run), "files": [path.name for path in files]}
    if args.dry_run:
        if args.json:
            _emit_json(doc)
        else:
            print(f"would remove {n} file(s), {inventory.human_bytes(total)}")
        return EXIT_OK
    if not args.yes:
        return _error("refusing to delete without --yes (use --dry-run to see what it would remove)")
    for path in files:
        path.unlink()
    if args.json:
        _emit_json(doc)
    else:
        print(f"removed {n} file(s), {inventory.human_bytes(total)}")
    return EXIT_OK


# --- connect ----------------------------------------------------------------


def cmd_connect(args) -> int:
    """Open the shared ssh connection a remote root uses (D5), so a password
    or a second factor is typed once in a terminal and later calls reuse it.
    `--check` only says whether it is already open, and never opens one."""
    host = args.host
    if args.check:
        if remote.connected(host):
            print(f"connected to {host}")
            return EXIT_OK
        return _error(f"no open connection to {host}: run `orcamon connect {host}` in a terminal")
    code = remote.connect(host, interactive=sys.stdin.isatty())
    if code == 0:
        print(f"connected to {host}: orcamon reuses this connection for "
              f"{remote.CONTROL_PERSIST} after its last use")
        return EXIT_OK
    return _error(f"could not connect to {host} (ssh exit {code})")


# --- view -------------------------------------------------------------------


def _no_tui() -> str:
    """The refusal `view` (and, later, `focus`) use when no TUI is live on
    this host (D4)."""
    return (f"no orcamon TUI is running for this user on {steer.host_name()}; "
            "ask the person to start `orcamon tui`")


def cmd_view(args) -> int:
    """What the person's orcamon TUI shows: the job, the geometry and the
    number of atoms in it, the atoms they picked with their elements and the
    measurement between them, and the ready `orcamon measure` and `orcamon
    geom` commands for exactly that geometry."""
    doc = steer.current_view()
    if doc is None:
        return _error(_no_tui())
    age = max(0.0, time.time() - doc.get("updated_unix_s", time.time()))
    if args.json:
        _emit_json({**doc, "age_s": round(age, 1)})
        return EXIT_OK
    out = Out(args.max_lines)
    where = doc["root"]
    mirror = remote.Mirror.containing(doc["root"])
    if mirror is not None:
        where = f"{mirror.spec} (mirrored at {doc['root']})"
    out(f"TUI pid {doc['pid']} on {doc['host']}, watching {where}, "
        f"last change {format_age(age)} ago")
    job = doc.get("job")
    if job is None:
        out("job        none")
        out.flush()
        return EXIT_OK
    out(f"{'job':<11}{job['label']}")
    out(f"{'file':<11}{job['file']}")
    geometry = doc.get("geometry") or {}
    shown = geometry.get("shown", "latest")
    following = geometry.get("following")
    out(f"{'geometry':<11}{shown} "
        f"({'following the job' if following else 'scrubbed'})")
    if doc.get("atoms_shown"):
        out(f"{'atoms':<11}{doc['atoms_shown']} in this geometry")
    mode = doc.get("mode")
    if mode is not None:
        out(f"{'mode':<11}{mode['index']} ({mode['cm1']:.1f} cm-1)")
    picks = doc.get("selection") or []
    measurement = doc.get("measurement")
    if measurement is not None:
        picked = measurement_text(measurement["kind"], picks, measurement["value"])
    elif picks:
        picked = " ".join(str(i) for i in picks)
    else:
        picked = "none"
    out(f"{'selection':<11}{picked}")
    if doc.get("selection_atoms"):
        out(f"{'elements':<11}"
            + "-".join(a.get("element") or "?" for a in doc["selection_atoms"]))
    # GS6: the person's group and the ready `orcamon select` command for it
    # (D11, D12). An older document has neither key and prints as before.
    group = doc.get("group")
    if group:
        out(f"{'group':<11}{len(group)} atom{'s' if len(group) != 1 else ''} "
            f"{selection.orca_ranges(group)}")
    # DE5: the pick's problem, a draft the TUI is previewing, and the edit
    # command for it. An older document has none of the keys and prints
    # exactly as before.
    if doc.get("selection_note"):
        out(f"{'note':<11}{doc['selection_note']}")
    draft = doc.get("draft")
    if draft is not None:
        out(f"{'draft':<11}{draft['action']}, in the TUI, not written")
    # PF6/D8: the pending QM-region change `G` made and the ready `orcamon
    # derive` command that writes it. An older document has neither key and
    # prints exactly as before.
    qm_change = doc.get("qm_change")
    if qm_change:
        before, after = qm_change.get("before") or [], qm_change.get("after") or []
        out(f"{'QM region':<11}{len(before)} -> {len(after)} atoms "
            f"{selection.orca_ranges(after)}, in the TUI, not written")
    if doc.get("as_edit"):
        out(f"{'as edit':<11}{doc['as_edit']}")
    if doc.get("as_build"):
        out(f"{'as build':<11}{doc['as_build']}")
    if doc.get("as_derive"):
        out(f"{'as derive':<11}{doc['as_derive']}")
    if doc.get("as_select"):
        out(f"{'as select':<11}{doc['as_select']}")
    if doc.get("as_measure"):
        out(f"{'as measure':<11}{doc['as_measure']}")
    # A provisional geometry (ADR 0008) has no command: the document's `as_*`
    # values are all None for it, and the geometry line already says why.
    if doc.get("as_xyz"):
        out(f"{'as XYZ':<11}{doc['as_xyz']}")
    out.flush()
    return EXIT_OK


# --- focus ------------------------------------------------------------------


FOCUS_POLL_S = 0.1


def _queue_focus(view, file, atoms=(), point=None, step=None, cycle=None, mode=None,
                 group=None) -> str:
    """Write one focus request for `view`'s TUI and return its id. The caller
    has already checked that `file` is inside the TUI's own root."""
    request_id = f"{time.time_ns()}-{os.getpid()}"
    steer.write_json(steer.focus_path(view["pid"]), {
        "schema": steer.STEER_SCHEMA, "id": request_id, "file": str(file),
        "point": point, "step": step, "cycle": cycle,
        "mode": mode, "atoms": list(atoms), "group": group,
        "requested_unix_s": time.time(),
    })
    return request_id


@_with_job
def cmd_focus(args, job: Job) -> int:
    """Put a job in front of the person: their TUI jumps to it with the named
    atoms ringed and measured and a mode animated, and waits up to --timeout
    for it to take the request (D1, D9). The geometry, the atoms and the mode
    are checked against the job first, so a bad request never reaches the
    person's screen."""
    view = steer.current_view()
    if view is None:
        raise UsageError(_no_tui())
    asked = [name for name in ("point", "step", "cycle") if getattr(args, name) is not None]
    if len(asked) > 1:
        raise UsageError("focus takes one of --point, --step or --cycle")
    point = _requested_point(args, job)
    try:
        atoms = parse_atom_list(args.atoms or "", len(point.atoms))
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    try:
        group = (sorted(selection.parse_ranges(args.group, len(point.atoms)))
                 if args.group is not None else None)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    if args.mode is not None:
        from ..core import vibrations

        if job.state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        if vibrations.find_mode(job.state, args.mode) is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(job.state)}")
    pid = view["pid"]
    file = job.file.resolve()
    tui_root = Path(view["root"])
    if not file.is_relative_to(tui_root):
        raise UsageError(f"the TUI (pid {pid}) watches {tui_root}; {file} is outside it")

    request_id = _queue_focus(view, file, atoms=atoms, point=args.point, step=args.step,
                              cycle=args.cycle, mode=args.mode, group=group)
    document = {"tui_pid": pid, "request": request_id, "taken": False, "ok": None, "message": None}
    if args.timeout <= 0:
        if args.json:
            _emit_json(document)
        else:
            print(f"queued for the TUI (pid {pid}); `orcamon view` shows what it took")
        return EXIT_OK

    deadline = time.monotonic() + args.timeout
    taken = None
    while True:
        doc = steer.read_json(steer.view_path(pid))
        focus = doc.get("focus") if doc is not None else None
        if isinstance(focus, dict) and focus.get("id") == request_id:
            taken = focus
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(FOCUS_POLL_S)
    if taken is None:
        if args.json:
            _emit_json(document)
            return EXIT_TIMEOUT
        print(f"orcamon: the TUI (pid {pid}) has not taken the request within "
              f"{args.timeout:g} s; it stays queued", file=sys.stderr)
        return EXIT_TIMEOUT
    document.update(taken=True, ok=bool(taken.get("ok")), message=taken.get("message"))
    if args.json:
        _emit_json(document)
        return EXIT_OK if document["ok"] else EXIT_USAGE
    if document["ok"]:
        print(f"{document['message']} in the TUI (pid {pid})")
        return EXIT_OK
    return _error(f"the TUI (pid {pid}) could not show it: {document['message']}")


# --- snapshot ---------------------------------------------------------------

# The renderer holds about 40 bytes of buffer per pixel, so an unchecked
# `--size 100000x100000` asked for some 400 GB and died in a MemoryError
# traceback instead of a usage error. 4096 a side is ~670 MB at worst.
SNAPSHOT_MAX_SIDE = 4096


@_with_job
def cmd_snapshot(args, job: Job) -> int:
    """Render a job's latest geometry (or the geometry file it wrote) to a
    PNG, using the same renderer the TUI's pixel panes use. With --mode, the
    geometry is displaced along one mode's own pattern instead."""
    state = job.state
    if args.point is not None:
        if args.mode is not None:
            raise UsageError("--point cannot be combined with --mode")
        point = _path_point(job, args.point)
    else:
        point, _asked = _find_point(state, None, None)
        if job.file_geometry is not None and (point is None or job.geometry_is_partial()):
            point = job.file_geometry
        if point is None or not point.atoms:
            raise UsageError("no geometry to draw")
    match = re.fullmatch(r"(\d+)x(\d+)", args.size)
    if not match:
        raise UsageError(f"bad --size {args.size!r}: use WxH (e.g. 900x750)")
    size = (int(match.group(1)), int(match.group(2)))
    if not all(1 <= side <= SNAPSHOT_MAX_SIDE for side in size):
        raise UsageError(f"bad --size {args.size!r}: each side must be 1 to {SNAPSHOT_MAX_SIDE} pixels")
    atoms = point.atoms
    qm_atom_indices = job.qm_region()
    if args.mode is not None:
        from ..core import vibrations

        if state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        mode = vibrations.find_mode(state, args.mode)
        if mode is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(state)}")
        # The pane's geometry may not be the Hessian's -- a multilayer `.out`
        # prints only its QM block -- so the mode is drawn on the structure
        # that holds it, or refused rather than moved against the wrong atoms.
        candidates = [point.atoms] + vibrations.alternate_geometries(job)
        chosen = vibrations.mode_geometry(candidates, state.qm_atom_indices, mode)
        if chosen is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms, qm_atom_indices = chosen
        offs = vibrations.offsets(atoms, qm_atom_indices, mode)
        if offs is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms = vibrations.displaced(atoms, offs, math.sin(math.radians(args.phase)))
    # The renderer is the `images` extra, and the CLI must run without it, so
    # the import is here and not at module level.
    try:
        from ..tui import geometry_render
    except ImportError:
        print("snapshot needs the images extra: pip install 'orcamon[images]'", file=sys.stderr)
        return EXIT_USAGE
    view = View(elev=args.elev, azim=args.azim, representation=args.representation,
                fog=not args.no_fog, see_through=args.see_through,
                show_distances=args.distances, show_labels=not args.no_labels)
    image = geometry_render.render(
        atoms, view, qm_atom_indices=qm_atom_indices, size_px=size,
    )
    try:
        with open(args.output, "wb") as f:
            f.write(geometry_render.frame_png(image))
    except OSError as exc:
        raise UsageError(f"cannot write {args.output}: {exc}")
    source = describe_point(point) or "latest geometry"
    mode_text = f", mode {args.mode} at {args.phase:g} deg" if args.mode is not None else ""
    print(f"{args.output}: {size[0]}x{size[1]}, {len(atoms)} atoms, {source}{mode_text}")
    return _job_exit(job)


# --- freqs ------------------------------------------------------------------


@_with_job
def cmd_freqs(args, job: Job) -> int:
    freqs = job.state.frequencies
    if args.mode is not None:
        from ..core import vibrations

        if freqs is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        mode = vibrations.find_mode(job.state, args.mode)
        if mode is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(job.state)}")
        top = 8 if args.top is None else args.top
        # The same geometry choice as `snapshot --mode`: the pane's structure
        # may not be the Hessian's (a multilayer `.out` prints only its QM
        # block), so the mode is described on the one that holds it, or
        # refused rather than ranked against the wrong atoms.
        point, _asked = _find_point(job.state, None, None)
        if point is None and job.file_geometry is not None:
            point = job.file_geometry
        candidates = ([point.atoms] if point is not None else []) + vibrations.alternate_geometries(job)
        chosen = vibrations.mode_geometry(candidates, job.state.qm_atom_indices, mode)
        if chosen is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms, qm_atom_indices = chosen
        rows = vibrations.participation(atoms, qm_atom_indices, mode, top)
        if rows is None:
            raise UsageError(f"no geometry in this job holds mode {args.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        if args.json:
            _emit_json({"job": job.label, "mode": {
                "index": mode.index, "cm1": mode.cm1,
                "atoms": [{"atom": atom, "element": element, "relative": round(relative, 4)}
                          for atom, element, relative in rows],
            }})
            return _job_exit(job)
        out = Out(args.max_lines)
        out(f"mode {mode.index}  {mode.cm1:.2f} cm-1 "
            f"({'imaginary' if mode.cm1 < 0 else 'real'}), drawn on {len(atoms)} atoms")
        out(f"{'atom':>6}  {'el':<2}  {'relative':>8}")
        for atom, element, relative in rows:
            out(f"{atom:>6}  {element:<2}  {relative:>8.2f}")
        out("relative: each atom's displacement in this mode over the largest one's")
        out.flush()
        return _job_exit(job)
    if args.top is not None:
        raise UsageError("--top needs --mode")
    if freqs is None:
        if args.json:
            _emit_json({"job": job.label, "n_modes": None, "imaginary": None, "lowest_real": None})
        else:
            print("no frequency block yet")
        return _job_exit(job)
    imaginary = [(i, f) for i, f in enumerate(freqs) if f < 0]
    real = sorted(((i, f) for i, f in enumerate(freqs) if f > 0), key=lambda m: m[1])[: max(0, args.lowest)]
    if args.json:
        _emit_json({
            "job": job.label, "n_modes": len(freqs),
            "imaginary": [{"mode": i, "cm1": f} for i, f in imaginary],
            "lowest_real": [{"mode": i, "cm1": f} for i, f in real],
        })
        return _job_exit(job)
    out = Out(args.max_lines)
    zero = sum(1 for f in freqs if f == 0)
    out(f"{len(freqs)} modes ({zero} zero, {len(imaginary)} imaginary)")
    if imaginary:
        out("imaginary:")
        for i, f in imaginary:
            out(f"  mode {i:>4}  {f:>10.2f} cm-1")
    else:
        out("imaginary: none")
    if real:
        out(f"lowest {len(real)} real:")
        for i, f in real:
            out(f"  mode {i:>4}  {f:>10.2f} cm-1")
    out.flush()
    return _job_exit(job)


# --- displace ---------------------------------------------------------------


@_with_job
def cmd_displace(args, job: Job) -> int:
    """Write the geometry moved along one normal mode of the job's final
    Hessian to stdout as XYZ. The printed vector is un-weighted (`D/sqrt(m)`),
    scaled so the largest-moving atom travels `--amplitude`, and signed by
    `--direction`; a mode that fits no structure is refused.

    With `--draft DIR` a new checked job is written instead: `DIR/<stem>.inp`
    (the source's input, its geometry line pointing at the displaced
    `DIR/<stem>.xyz`) and the displaced `DIR/<stem>.xyz`, ready for
    `orcamon run`. `--keywords` replaces the `!` lines; the written line must
    run an optimizer, so a draft that only recomputes a frequency is refused
    before anything is written. `--inhess HJOB` seeds the draft's optimisation
    from HJOB's finished `<stem>.hess`: its `inhess Read`/`InHessName` lines go
    into the input's `%geom` block and its own `Calc_Hess`/`inhess` lines go;
    HJOB must have a `<stem>.hess`, and nothing is written without it. The
    draft is checked like `orcamon check` and shown in the person's TUI unless
    `--no-focus`; a check error exits 1 but keeps the files."""
    if not math.isfinite(args.amplitude) or args.amplitude <= 0.0:
        raise UsageError(f"--amplitude must be positive, got {args.amplitude:g}")
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: orcamon displace never overwrites a file")
    if args.inhess is not None and args.draft is None:
        raise UsageError("--inhess needs --draft: it seeds the drafted job's optimisation")
    from ..core import vibrations

    state = job.state
    if state.frequencies is None:
        raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
    mode = vibrations.find_mode(state, args.mode)
    if mode is None:
        raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(state)}")
    point = _requested_point(args, job)
    # The pane's geometry may not be the Hessian's -- a multilayer `.out`
    # prints only its QM block -- so the mode is displaced on the structure
    # that holds it, or refused rather than applied to the wrong atoms.
    candidates = [point.atoms] + vibrations.alternate_geometries(job)
    chosen = vibrations.mode_geometry(candidates, state.qm_atom_indices, mode)
    if chosen is None:
        raise UsageError(f"no geometry in this job holds mode {args.mode} "
                         f"({len(mode.vector) // 3} atoms)")
    atoms, qm_atom_indices = chosen
    sign = 1.0 if args.direction == "+" else -1.0
    offs = vibrations.displacement(atoms, qm_atom_indices, mode, args.amplitude, sign)
    if offs is None:
        raise UsageError(f"mode {args.mode} moves nothing")
    moved = vibrations.displaced(atoms, offs, 1.0)
    comment = (f"{job.label} · {describe_point(point) or 'latest'} · "
               f"mode {mode.index} ({mode.cm1:.2f} cm-1) · "
               f"direction {args.direction} · amplitude {args.amplitude:g} Å")
    if args.draft is not None:
        if not _written_run_types(args, job) & OPTIMIZER_RUN_TYPES:
            raise UsageError("a displaced job needs an optimization on the ! line "
                             "(Opt, TightOpt, OptTS, ...): pass --keywords with one")
        inhess = None
        inhess_doc = None
        if args.inhess is not None:
            inhess, inhess_doc = _seed_hessian(args, args.inhess)
        try:
            written = draft.write_draft(job, moved, Path(args.draft), comment,
                                        keywords=args.keywords, inhess=inhess)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        draft_job = _load(args, str(written.input))
        found = inputcheck.check_input(draft_job)
        queued = False
        if not args.no_focus:
            view = steer.current_view()
            if view is not None:
                file = written.input.resolve()
                if file.is_relative_to(Path(view["root"])):
                    _queue_focus(view, file)
                    queued = True
        if args.json:
            _emit_json({
                "job": job.label,
                "point": _point_doc(point),
                "mode": {"index": mode.index, "cm1": mode.cm1},
                "direction": args.direction,
                "amplitude": args.amplitude,
                "atoms": [[el, x, y, z] for el, x, y, z in moved],
                "written": str(written.geometry),
                "draft": {
                    "directory": str(written.directory),
                    "input": str(written.input),
                    "warnings": written.warnings,
                    "inhess": inhess_doc,
                    "check": {
                        "errors": [{"code": f.code, "message": f.message}
                                   for f in found.errors],
                        "warnings": [{"code": f.code, "message": f.message}
                                     for f in found.warnings],
                    },
                    "focus_queued": queued,
                },
            })
        else:
            text = [f"wrote draft {args.draft}: {written.input.name}, "
                    f"{written.geometry.name} ({len(moved)} atoms)"]
            text += [f"warning: {w}" for w in written.warnings]
            text += _check_lines(found)
            if queued:
                text.append(f"queued for the TUI (pid {view['pid']})")
            sys.stdout.write("\n".join(text) + "\n")
        return EXIT_JOB_BAD if found.errors else EXIT_OK
    if args.output is not None:
        try:
            with open(args.output, "w") as f:
                f.write(draft.xyz_text(moved, comment))
        except OSError as exc:
            raise UsageError(f"cannot write {args.output}: {exc}") from None
    if args.json:
        _emit_json({
            "job": job.label,
            "point": _point_doc(point),
            "mode": {"index": mode.index, "cm1": mode.cm1},
            "direction": args.direction,
            "amplitude": args.amplitude,
            "atoms": [[el, x, y, z] for el, x, y, z in moved],
            "written": args.output,
        })
    elif args.output is not None:
        sys.stdout.write(f"wrote {args.output} ({len(moved)} atoms)\n")
    else:
        sys.stdout.write(draft.xyz_text(moved, comment))
    return _job_exit(job)


# --- input ------------------------------------------------------------------

def _crest_input(args, job: Job, doc: dict, source: str, name: str | None = None) -> int:
    """`input` for a CREST TOML job (D11).

    The runtype, the `[[calculation.level]]` methods and solvent, the spin,
    the threads and the coordinate file come from CREST's own file, or from
    the copy CREST echoed into its log when the run has one (D11). `source`
    says which of the two this is, and `name` the file's own name."""
    rt = cresttoml.runtype(doc)
    label = cresttoml.RUNTYPE_LABELS.get(rt, rt)
    tables = cresttoml.levels(doc)
    methods = [str(level["method"]) for level in tables if level.get("method") is not None]
    inp = cresttoml.toml_input(doc)
    solvent = next((f"{key} {level[key]}" for level in tables
                    for key in ("alpb", "gbsa") if key in level), None)
    ensemble = doc.get("input_ensemble", doc.get("ensemble_input"))
    constraints = doc.get("constraints")
    freeze = doc.get("freeze")
    threads = doc.get("threads")
    threads = threads if isinstance(threads, int) else None
    dynamics = doc.get("dynamics")
    dynamics = dynamics if isinstance(dynamics, dict) else {}

    if args.json:
        _emit_json({"job": job.label, "crest": {
            "runtype": rt, "label": label, "methods": methods,
            "charge": inp.charge, "uhf": inp.mult - 1, "solvent": solvent,
            "threads": threads, "input": doc["input"],
            "input_ensemble": ensemble, "constraints": constraints,
            "freeze": freeze, "source": source,
        }})
        return _job_exit(job)

    from ..core.orca_input import describe_spin
    out = Out(args.max_lines)
    origin = name if name is not None else "the run's log"
    out(f"{job.label}  ({origin})")
    out(f"runtype    {rt}  ({label})")
    out(f"method     {' · '.join(inp.keywords)}")
    level = cresttoml.orca_level(doc)
    if level is not None:
        cmd = level.get("orca_cmd")
        if isinstance(cmd, str) and cmd:
            out(f"orca cmd   {cmd}")
        else:
            out("orca cmd   orca, from PATH (no orca_cmd)")
        line = cresttoml.orca_line(job.state.path, level)
        out(f"orca line  {line}" if line is not None else "orca line  not read")
        template = level.get("orca_template")
        if isinstance(template, str):
            out(f"template   {template}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}")
    if threads is not None:
        out(f"threads    {threads}")
    out(f"input      {doc['input']}")
    if ensemble is not None:
        out(f"ensemble   {ensemble}")
    if constraints is not None:
        out(f"held       {constraints}")
    if freeze is not None:
        out(f"frozen     {freeze}")
    if "length_ps" in dynamics and "temp" in dynamics:
        out(f"dynamics   {dynamics['length_ps']} ps at {dynamics['temp']} K")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_input(args, job: Job) -> int:
    if job.state.program == "crest":
        doc = (cresttoml.parse(job.state.toml_text)
               if job.state.toml_text is not None else None)
        if doc is not None:
            return _crest_input(args, job, doc, "log")
        path = commandjob.job_file(job.state.path, job.state.stem, job.state.program)
        if path.suffix == ".toml":
            doc = cresttoml.read(path)
            if doc is not None:
                return _crest_input(args, job, doc, "file", path.name)
    _orca_only(job, "input")
    inp = job.input
    if inp is None:
        raise UsageError(f"no readable input: {job.inp_path}")
    layers = {name: {"charge": c, "mult": m} for name, (c, m) in inp.layers.items()}
    doc = {
        "run_types": inp.run_types, "method": inp.method, "keywords": inp.keywords,
        "charge": inp.charge, "mult": inp.mult, "multilayer": inp.multilayer, "layers": layers,
        "nprocs": inp.nprocs, "maxcore_mb": inp.maxcore_mb,
        "coords": inp.coords_kind, "coords_file": inp.coords_file,
        "solvation": inp.solvation,
        "regions": {name: atoms for name, atoms in inp.region_groups},
        "constraints": inp.constraints,
        "hessian": inp.initial_hessian,
        "basis_reported": job.state.basis,
    }
    if args.json:
        _emit_json({"job": job.label, "input": doc})
        return _job_exit(job)
    from ..core.orca_input import describe_spin
    out = Out(args.max_lines)
    out(f"{job.label}  ({job.inp_path.name})")
    out(f"run types  {' '.join(inp.run_types) or 'SP (none named)'}")
    out(f"method     {inp.method or '-'}")
    out(f"spin       {describe_spin(inp.charge, inp.mult)}" + ("   (the QM region)" if inp.multilayer else ""))
    if inp.multilayer:
        for name, (c, m) in inp.layers.items():
            out(f"  {name:<8} {describe_spin(c, m)}")
        if "total" not in inp.layers:
            out("  total    not set")
    if inp.solvation:
        model, solvent = inp.solvation["model"], inp.solvation["solvent"]
        out(f"solvation  {model}({solvent})" if solvent else f"solvation  {model}")
    if inp.region_groups:
        out("regions    " + " · ".join(
            f"{name} {len(atoms)}" for name, atoms in inp.region_groups))
    if inp.constraints:
        for atoms in inp.constraints:
            out(f"frozen     {len(atoms)} atom{'' if len(atoms) == 1 else 's'}: "
                f"{','.join(str(a) for a in atoms)}")
    if inp.initial_hessian:
        hess = inp.initial_hessian
        if hess["kind"] == "inhess":
            line = f"hessian    inhess {hess['mode']}"
            if hess["file"]:
                line += f' "{hess["file"]}"'
            out(line)
        else:
            out(f"hessian    Calc_Hess {'true' if hess['value'] else 'false'}")
    coords = inp.coords_kind or "-"
    if inp.coords_file:
        coords += f" {inp.coords_file}"
    out(f"coords     {coords}")
    if inp.nprocs or inp.maxcore_mb:
        out(f"resources  {inp.nprocs or '?'} procs, {inp.maxcore_mb or '?'} MB/core")
    if job.state.basis:
        out(f"basis      {job.state.basis}   (as ORCA reported it)")
    out.flush()
    return _job_exit(job)


@_with_job
def cmd_notes(args, job: Job) -> int:
    """The input's own leading comment block (D3): what its author wrote
    about the job (mechanism, atom roles, seed lineage) before its first
    keyword."""
    _orca_only(job, "notes")
    try:
        text = job.inp_path.read_text(errors="replace")
    except OSError:
        raise UsageError(f"no readable input: {job.inp_path}") from None
    notes = leading_notes(text)
    if args.json:
        _emit_json({"job": job.label, "input": job.inp_path.name, "notes": notes})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(notes if notes else f"{job.inp_path.name}: no leading notes")
    out.flush()
    return _job_exit(job)


# --- errors -----------------------------------------------------------------


_ERRORS_RE = re.compile(f"{_CRASH_RE.pattern}|{_QM2_ERROR_RE.pattern}")


def scan_errors(path: Path, context: int, keep: int = ERRORS_SHOWN) -> tuple[list[dict], int, int]:
    """Every crash-marker and QM2-error line in the file, read in bounded
    chunks with a ring buffer for the lines before each match. Returns the
    first `keep` crash matches followed by QM2 matches up to `keep` in all,
    the crash count and the QM2-error count. Memory stays bounded on an
    85 MB output: one chunk, `context` lines behind, the kept matches."""
    before: deque = deque(maxlen=max(0, context))
    crashes: list[dict] = []
    qm2: list[dict] = []
    open_after: list[dict] = []
    n_crash = n_qm2 = 0
    line_no = 0

    def take(line: str) -> None:
        nonlocal n_crash, n_qm2
        for m in open_after:
            m["after"].append(line)
        open_after[:] = [m for m in open_after if len(m["after"]) < context]
        if _ERRORS_RE.search(line):
            kind = "crash" if _CRASH_RE.search(line) else "qm2"
            match = {"line": line_no, "kind": kind, "text": line, "before": list(before), "after": []}
            if kind == "crash":
                n_crash += 1
                target = crashes
            else:
                n_qm2 += 1
                target = qm2
            if len(target) < keep:
                target.append(match)
                if context:
                    open_after.append(match)
        before.append(line)

    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            lines = text.split("\n")[:-1]
            if not open_after and not _ERRORS_RE.search(text):
                # Nothing here: only the ring buffer needs the chunk's end.
                line_no += len(lines)
                before.extend(lines[-context:] if context else [])
                continue
            for line in lines:
                line_no += 1
                take(line)
        if carry:
            line_no += 1
            take(carry.decode("utf-8", errors="replace"))
    shown = crashes + qm2[: max(0, keep - len(crashes))]
    return shown, n_crash, n_qm2


@_with_job
def cmd_errors(args, job: Job) -> int:
    _orca_only(job, "errors")
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    matches, n_crash, n_qm2 = scan_errors(job.out_path, max(0, args.context))
    if args.json:
        _emit_json({"job": job.label, "crash_count": n_crash, "qm2_error_count": n_qm2, "matches": matches})
        return _job_exit(job)
    out = Out(args.max_lines)
    out(f"{n_crash} error line{'s' if n_crash != 1 else ''}, {n_qm2} QM2 error{'s' if n_qm2 != 1 else ''}"
        f" in {job.out_path.name}")
    for m in matches:
        out(f"--- line {m['line']} ({m['kind']})")
        for line in m["before"]:
            out(f"  {line}")
        out(f"> {m['text']}")
        for line in m["after"]:
            out(f"  {line}")
    hidden = n_crash + n_qm2 - len(matches)
    if hidden > 0:
        out(f"({hidden} further matches not shown)")
    out.flush()
    return _job_exit(job)


# --- tail -------------------------------------------------------------------


def last_lines(path: Path, n: int, block: int = 65536) -> list[str]:
    """The last `n` complete-or-not lines of a file, read backwards in blocks
    so an 85 MB output costs a few reads."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= n:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            data = f.read(step) + data
    lines = data.decode("utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:] if n else []


def grep_lines(path: Path, rx: "re.Pattern[str]", keep: int) -> list[str]:
    """Every line of `path` matching `rx`, streamed in bounded chunks, the
    last `keep` of them. Bounded memory: one chunk plus the kept lines."""
    kept: deque = deque(maxlen=keep)
    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            for line in text.split("\n")[:-1]:
                if rx.search(line):
                    kept.append(line)
        if carry:
            line = carry.decode("utf-8", errors="replace")
            if rx.search(line):
                kept.append(line)
    return list(kept)


@_with_job
def cmd_tail(args, job: Job) -> int:
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    n = max(0, min(args.n, TAIL_CAP))
    if args.grep:
        try:
            rx = re.compile(args.grep)
        except re.error as exc:
            raise UsageError(f"bad --grep pattern: {exc}") from None
        lines = grep_lines(job.out_path, rx, n) if n else []
    else:
        lines = last_lines(job.out_path, n)
    if args.json:
        _emit_json({"job": job.label, "lines": lines})
    elif lines:
        sys.stdout.write("\n".join(lines) + "\n")
    return _job_exit(job)


# --- wait -------------------------------------------------------------------


_COND_RE = re.compile(r"^(done|finished|change|attention|(cycle|step)>=(\d+))$")


def _condition(text: str):
    """COND -> a predicate over (job, report, first report seen)."""
    m = _COND_RE.match(text.replace(" ", ""))
    if not m:
        raise UsageError(f"bad --until {text!r}: done, finished, change, attention, cycle>=N or step>=N")
    name = m.group(1)
    done = {Status.FINISHED.value, Status.FAILED.value, Status.STOPPED.value}
    if name == "done":
        return lambda r, first: r.status in done
    if name == "finished":
        return lambda r, first: r.status == Status.FINISHED.value
    if name == "change":
        return lambda r, first: (r.status != first.status
                                 or bool(set(r.flag_codes) - set(first.flag_codes)))
    if name == "attention":
        return lambda r, first: bool(r.attention)
    n = int(m.group(3))
    if m.group(2) == "cycle":
        return lambda r, first: (r.cycle or 0) >= n
    return lambda r, first: (r.scan_step or 0) >= n


def cmd_wait(args) -> int:
    try:
        met = _condition(args.until)
    except UsageError as exc:
        return _error(str(exc))
    root = _root(args)
    try:
        refs = [resolve(a, root) for a in args.job]
    except ResolveError as exc:
        return _error(str(exc))

    probe = _probe(args)
    jobs = [Job.from_ref(ref, root) for ref in refs]
    use_cache = not args.no_cache
    if use_cache:
        for job in jobs:
            cache.restore(job.state)
    first: dict[int, JobReport] = {}
    deadline = time.monotonic() + max(0.0, args.timeout)
    mirror = getattr(args, "mirror", None)
    sync_failed = False

    def poll() -> tuple[list[JobReport], list[int]]:
        # One liveness snapshot per poll; each Job is kept across polls, so a
        # poll reads only the bytes appended since the last. A remote root is
        # synced on every poll, so a wait sees the append it is waiting for.
        nonlocal sync_failed
        if mirror is not None:
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                if not sync_failed:
                    print(f"orcamon: sync failed ({exc}); retrying", file=sys.stderr)
                    sync_failed = True
        snapshot = probe.snapshot([job.state.path for job in jobs])
        now = time.time()
        reports = []
        for i, job in enumerate(jobs):
            job.refresh(lookup(snapshot, probe, job.state.path, job.state.stem,
                               program=job.state.program), now=now,
                        quiet_after=args.quiet_after)
            r = build_report(job, now=now)
            first.setdefault(i, r)
            reports.append(r)
        return reports, [i for i, r in enumerate(reports) if met(r, first[i])]

    previous = _on_sigterm_interrupt()
    try:
        while True:
            reports, hits = poll()
            if (args.all_jobs and len(hits) == len(jobs)) or (not args.all_jobs and hits):
                return _wait_done(args, jobs, reports, hits, use_cache)
            left = deadline - time.monotonic()
            if left <= 0:
                return _wait_timeout(args, jobs, reports, use_cache,
                                     [first[i] for i in range(len(jobs))])
            # The last sleep is cut short so the final poll lands on the
            # deadline rather than an interval past it.
            time.sleep(min(max(0.01, args.interval), left))
    finally:
        _restore_sigterm(previous)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _on_sigterm_interrupt():
    """SIGTERM (a tool's own timeout, `timeout(1)`) ends a wait the way
    Ctrl-C does -- exit 130, no traceback. Only the main thread may set a
    handler; elsewhere (a test's thread) this is a no-op."""
    try:
        return signal.signal(signal.SIGTERM, _raise_interrupt)
    except ValueError:
        return None


def _restore_sigterm(previous) -> None:
    if previous is not None:
        try:
            signal.signal(signal.SIGTERM, previous)
        except ValueError:
            pass


def _save_all(jobs, use_cache) -> None:
    if use_cache:
        for job in jobs:
            cache.save(job.state)


def _wait_done(args, jobs, reports, hits, use_cache) -> int:
    _save_all(jobs, use_cache)
    code = EXIT_JOB_BAD if any(reports[i].status in BAD for i in hits) else EXIT_OK
    if args.json:
        _emit_json({"until": args.until, "met": [jobs[i].label for i in hits],
                    "jobs": [reports[i].to_dict() for i in hits]})
        return code
    out = Out(args.max_lines)
    for i in hits:
        out(f"{jobs[i].label}: met --until {args.until} ({reports[i].status})")
    for i in hits:
        out("")
        out(render_plain(reports[i]))
    out.flush()
    return code


def _wait_moved(first: JobReport, last: JobReport) -> str:
    """What moved between the first and the last poll of a wait: the
    progress `ls` shows, and a numerical Hessian's gradient count."""
    parts = []
    before, after = _progress(first), _progress(last)
    if before != after:
        parts.append(f"{before} -> {after}")
    if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
        parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                     f"{last.hessian_total} gradients")
    return "; ".join(parts) or "no new cycle, step or Hessian gradient"


def _wait_timeout(args, jobs, reports, use_cache, firsts) -> int:
    _save_all(jobs, use_cache)
    if args.json:
        _emit_json({"until": args.until, "met": [], "timed_out": True,
                    "jobs": [r.to_dict() for r in reports]})
        return EXIT_TIMEOUT
    out = Out(args.max_lines)
    out(f"timed out after {args.timeout:g} s waiting for --until {args.until}")
    for first, r in zip(firsts, reports):
        out(f"  {r.status:<9} {_progress(r):<14} {r.label}"
            + (f" · phase {r.phase}" if r.phase else ""))
        out(f"    during the wait: {_wait_moved(first, r)}")
    out.flush()
    return EXIT_TIMEOUT

