"""The commands not yet moved to a module of their own.

Transitional: this module ends the work empty of commands, and is deleted by
the ticket that writes down how a command is added. Until then it holds the
handlers still in the old shape (returning an exit code) and the old parser
blocks, so `orcamon --help` and every output stay exactly as they were.
"""
from __future__ import annotations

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

from ...core import (cache, commandjob, cresttoml, inputcheck, inventory, remote, runner, selection, steer)
from ...core.geometry import (REPRESENTATIONS, View, measurement_text, parse_atom_list)
from ...core.job import Job
from ...core.liveness import lookup
from ...core.orca_input import (leading_notes)
from ...core.parser import _CRASH_RE, _QM2_ERROR_RE, READ_CHUNK_BYTES
from ...core.report import (JobReport, build_report, describe_point, render_plain)
from ...core.resolve import ResolveError, resolve
from ...core.status import Status
from ...core.units import format_age
from .. import skill
from ..constants import (EXIT_JOB_BAD, EXIT_OK, EXIT_TIMEOUT, EXIT_USAGE, POINT_HELP,
                         TAIL_CAP)
from ._shared import (
    BAD, Formatter, Out, UsageError, _find_point, _job_exit, _load, _orca_only,
    _path_point, _probe, _progress, _refuse_if_running,
    _requested_point, _root, _run_environment, _with_job,
)
from ._shared import emit_json as _emit_json, error as _error
from ._shared import common as _common, job_argument as _job, output as _output

ERRORS_SHOWN = 20
ENERGIES_DEFAULT_LAST = 50

REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop", "derive", "clean",
                            "new", "build", "displace"})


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
                steer.write_focus(view, file)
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
        from ...core import vibrations

        if job.state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        if vibrations.find_mode(job.state, args.mode) is None:
            raise UsageError(f"no mode {args.mode} in this job; {vibrations.available_text(job.state)}")
    pid = view["pid"]
    file = job.file.resolve()
    tui_root = Path(view["root"])
    if not file.is_relative_to(tui_root):
        raise UsageError(f"the TUI (pid {pid}) watches {tui_root}; {file} is outside it")

    request_id = steer.write_focus(view, file, atoms=atoms, point=args.point, step=args.step,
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
        from ...core import vibrations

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
        from ...tui import geometry_render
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
        from ...core import vibrations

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

    from ...core.orca_input import describe_spin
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
    from ...core.orca_input import describe_spin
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



def add_commands(sub) -> None:
    """The parser blocks of the commands not yet moved, in today's order."""
    def add(name, help_, example, func):
        p = sub.add_parser(name, help=help_, description=f"{help_}\n\nexample: {example}",
                           formatter_class=Formatter)
        _common(p, suppress=True)
        p.set_defaults(func=func, example=example)
        return p

    p = add("run", "start ORCA on a job on this machine, after checking it",
            "orcamon run opt/ts", cmd_run)
    _job(p)
    p.add_argument("--orca", metavar="PATH",
                   help="the ORCA binary (default: $ORCAMON_ORCA, else orca on PATH)")
    p.add_argument("--xtb", metavar="PATH",
                   help="the xtb binary (default: $ORCAMON_XTB, else xtb on PATH)")
    p.add_argument("--crest", metavar="PATH",
                   help="the CREST binary (default: $ORCAMON_CREST, else crest on PATH)")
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
                        "<root>/.orcamon.env); the process environment wins on a clash")
    p.add_argument("--no-focus", action="store_true",
                   help="do not show the started job in the person's TUI")
    _output(p, lines=False)

    p = add("stop", "stop a job's ORCA run on this machine: its whole process tree",
            "orcamon stop opt/ts", cmd_stop)
    _job(p)
    p.add_argument("--grace", type=float, default=10.0, metavar="S",
                   help="seconds between SIGTERM and SIGKILL (default: %(default)s)")
    _output(p, lines=False)

    p = add("clean", "delete a job's own scratch files (displaced-gradient, cosmo, gbw, tmp); "
                     "its input, output, Hessian, geometry and final .gbw stay",
            "orcamon clean opt/ts --scratch --dry-run", cmd_clean)
    _job(p)
    p.add_argument("--scratch", action="store_true",
                   help="the job's scratch: <stem>_D*, <stem>*.cosmo, <stem>*.gbw* except <stem>.gbw, "
                        "<stem>*.tmp (required)")
    p.add_argument("--dry-run", action="store_true", help="say what would be removed; remove nothing")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    _output(p, lines=False)

    p = add("connect", "open the ssh connection a remote root uses, typing a password or second factor if asked",
            "orcamon connect cluster", cmd_connect)
    p.add_argument("host", metavar="HOST")
    p.add_argument("--check", action="store_true", help="only say whether the connection is open")

    p = add("view", "what the person's orcamon TUI shows: job, geometry, picked atoms",
            "orcamon view --json", cmd_view)
    _output(p)

    p = add("focus", "show a job in the person's orcamon TUI: a geometry, picked atoms, a mode",
            "orcamon focus opt/ts --atoms 12,15", cmd_focus)
    _job(p)
    p.add_argument("--atoms", metavar="I,J,…",
                   help="atoms to ring and measure: ORCA's 0-based numbers, comma-separated, up to 4")
    p.add_argument("--group", metavar="SPEC",
                   help="a group to highlight: ORCA's 0-based numbers and inclusive ranges, "
                        "e.g. 0:12,15")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--step", type=int, metavar="S", help="scan step (its last cycle unless --cycle)")
    p.add_argument("--cycle", type=int, metavar="C", help="optimization cycle (within --step for a scan)")
    p.add_argument("--mode", type=int, metavar="N", help="animate this normal mode (ORCA's mode number)")
    p.add_argument("--timeout", type=float, default=5.0, metavar="S",
                   help="seconds to wait for the TUI to take it; 0 queues it and returns "
                        "(default: %(default)s)")
    _output(p, lines=False)

    p = add("snapshot", "render a job's geometry to a PNG (needs the images extra)",
            "orcamon snapshot opt/ts -o ts.png", cmd_snapshot)
    _job(p)
    p.add_argument("-o", "--output", required=True, metavar="FILE", help="where to write the PNG")
    p.add_argument("--representation", choices=REPRESENTATIONS, default="cpk",
                   help="how to draw the high-level region (default: %(default)s)")
    p.add_argument("--size", default="900x750", metavar="WxH",
                   help="image size in pixels (default: %(default)s)")
    p.add_argument("--elev", type=float, default=20, metavar="DEG",
                   help="elevation angle (default: %(default)s)")
    p.add_argument("--azim", type=float, default=-60, metavar="DEG",
                   help="azimuth angle (default: %(default)s)")
    p.add_argument("--no-labels", action="store_true", help="omit the atom index labels")
    p.add_argument("--no-fog", action="store_true", help="do not fade distant atoms")
    p.add_argument("--see-through", action="store_true",
                   help="show the QM region through the environment where the environment covers it")
    p.add_argument("--point", type=int, metavar="N", help=POINT_HELP)
    p.add_argument("--mode", type=int, metavar="N",
                   help="animate a normal mode, imaginary or real: ORCA's mode number "
                        "(the one `orcamon freqs` prints)")
    p.add_argument("--phase", type=float, default=90.0, metavar="DEG",
                   help="where in the oscillation to draw, 0-360 degrees (default: %(default)s)")
    p.add_argument("--distances", action="store_true", help="label the QM-QM bond distances")

    p = add("freqs", "imaginary and lowest real vibrational frequencies, or the atoms one mode moves",
            "orcamon freqs opt/ts", cmd_freqs)
    _job(p)
    p.add_argument("--lowest", type=int, default=6, metavar="K", help="real modes to list (default: %(default)s)")
    p.add_argument("--mode", type=int, metavar="N",
                   help="describe one mode, imaginary or real: the atoms it moves most, "
                        "by ORCA's atom number")
    p.add_argument("--top", type=int, default=None, metavar="K",
                   help="atoms to list with --mode (default: 8)")
    _output(p)

    p = add("input", "what the input asks for: run types, method, charge and multiplicity", "orcamon input opt/ts", cmd_input)
    _job(p)
    _output(p)

    p = add("notes", "the input's own leading comments: what its author wrote about the job",
            "orcamon notes opt/ts", cmd_notes)
    _job(p)
    _output(p)

    p = add("errors", "ORCA error and QM2-error lines with context", "orcamon errors opt/ts --context 5", cmd_errors)
    _job(p)
    p.add_argument("--context", type=int, default=3, metavar="N", help="lines around each match (default: %(default)s)")
    _output(p)

    p = add("tail", "the last lines of the output, optionally filtered", "orcamon tail opt/ts --grep 'FINAL SINGLE'", cmd_tail)
    _job(p)
    p.add_argument("-n", type=int, default=40, metavar="N", dest="n",
                   help=f"lines (default: %(default)s, at most {TAIL_CAP})")
    p.add_argument("--grep", metavar="REGEX",
                   help="only lines matching REGEX; the whole output is searched")
    _output(p, lines=False)

    p = add("wait", "block until a job meets a condition, then show it", "orcamon wait opt/ts --until done", cmd_wait)
    _job(p, many=True)
    p.add_argument("--until", required=True, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    _output(p)

    skill.add_parser(add)

