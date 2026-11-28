"""`chemchi focus`: show a job in the person's chemchi TUI. Everything about
this command lives here. The no-running-TUI message is the shared one."""
from __future__ import annotations

import argparse

import time
from dataclasses import dataclass
from pathlib import Path

from ...core import selection, steer
from ...core.job import Job
from ...core.geometry import MAX_PICKED, parse_atom_list
from ..constants import EXIT_TIMEOUT, EXIT_USAGE
from ._shared import (Answer, AtomValues, Common, Kind, Command, Result, UsageError, load_job, geometry_address, job_argument, no_tui, output, read_address, read_common)
from ...core.points import Address, requested_point

NAME = "focus"
HELP = "show a job in the person's chemchi TUI: a geometry, picked atoms, a mode"
EXAMPLE = "chemchi focus opt/ts --atoms 12,15 --beside opt/rc --beside-atoms 3"

FOCUS_POLL_S = 0.1


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--atoms", action=AtomValues, nargs="+", metavar="ATOM",
                   help="atoms to ring and measure: ORCA's 0-based numbers, comma- or "
                        "space-separated, up to 4")
    p.add_argument("--group", metavar="SPEC",
                   help="a group to highlight: ORCA's 0-based numbers and inclusive ranges, "
                        "e.g. 0:12,15")
    geometry_address(p, order=("point", "step", "cycle"))
    p.add_argument("--mode", type=int, metavar="N", help="animate this normal mode (ORCA's mode number)")
    p.add_argument("--beside", metavar="JOB",
                   help="show a second job in the same pane, side by side: the pair view")
    p.add_argument("--beside-atoms", action=AtomValues, nargs="+", metavar="ATOM",
                   help="the second job's own atoms to ring and measure: its own "
                        "0-based numbers, comma- or space-separated")
    p.add_argument("--timeout", type=float, default=5.0, metavar="S",
                   help="seconds to wait for the TUI to take it; 0 queues it and returns "
                        "(default: %(default)s)")
    output(p, lines=False)


@dataclass(frozen=True)
class FocusRequest:
    """What `focus` was asked for: the job and the options a second job is
    loaded by, the geometry address, what to show and how long to wait."""
    job: Job
    opts: Common
    where: Address
    atoms: str | None
    group: str | None
    mode: int | None
    beside: str | None
    beside_atoms: str | None
    timeout: float


@dataclass(frozen=True)
class FocusAnswer(Answer):
    """`focus`'s answer: what the TUI took, or why it did not."""


def _render(answer: FocusAnswer) -> Result:
    if answer.error is not None:
        return Result(kind=Kind.QUIET_ERROR, doc=answer.document, code=answer.code,
                      error=answer.error)
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def _read(args, job: Job) -> FocusRequest:
    return FocusRequest(
        job=job,
        opts=read_common(args),
        where=read_address(args),
        atoms=None if args.atoms is None else " ".join(args.atoms),
        group=args.group,
        mode=args.mode,
        beside=args.beside,
        beside_atoms=None if args.beside_atoms is None else " ".join(args.beside_atoms),
        timeout=args.timeout,
    )


def focus_job(request: FocusRequest) -> FocusAnswer:  # noqa: C901, PLR0912, PLR0915
    """Put a job in front of the person: their TUI jumps to it with the named
    atoms ringed and measured and a mode animated, and waits up to --timeout
    for it to take the request. The geometry, the atoms and the mode
    are checked against the job first, so a bad request never reaches the
    person's screen.

    With `--beside`, the second job and its own atoms are checked the same
    way and the one pane shows both; the request waits for the TUI to
    echo the pair back, because a TUI from before the pair view would
    silently show only the first job. `--mode` and `--group` cannot be
    combined with it, and neither job may be named twice."""
    job = request.job

    # The pair view's flag combinations are refused before the TUI is even
    # looked for: they are wrong with or without one running.
    if request.beside_atoms is not None and request.beside is None:
        raise UsageError("--beside-atoms needs --beside")
    if request.beside is not None and request.group is not None:
        raise UsageError("--group cannot be combined with --beside: "
                         "the pair view draws one job's picks")
    if request.beside is not None and request.mode is not None:
        raise UsageError("--mode cannot be combined with --beside: "
                         "the pair view animates no mode")

    view = steer.current_view()
    if view is None:
        raise UsageError(no_tui())
    asked = [name for name in ("point", "step", "cycle") if getattr(request.where, name) is not None]
    if len(asked) > 1:
        raise UsageError("focus takes one of --point, --step or --cycle")
    point = requested_point(job, request.where)
    try:
        atoms = parse_atom_list(request.atoms or "", len(point.atoms))
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    try:
        group = (sorted(selection.parse_ranges(request.group, len(point.atoms)))
                 if request.group is not None else None)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    if request.mode is not None:
        from ...core import vibrations

        if job.state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        if vibrations.find_mode(job.state, request.mode) is None:
            raise UsageError(f"no mode {request.mode} in this job; {vibrations.available_text(job.state)}")
    pid = view["pid"]
    file = job.file.resolve()
    tui_root = Path(view["root"])
    if not file.is_relative_to(tui_root):
        raise UsageError(f"the TUI (pid {pid}) watches {tui_root}; {file} is outside it")

    beside = None
    if request.beside is not None:
        other = load_job(request.opts, request.beside)
        other_file = other.file.resolve()
        if other_file == file:
            raise UsageError(f"--beside names {job.label} itself: the pair view needs two jobs")
        other_point = requested_point(other, Address())
        try:
            beside_atoms = parse_atom_list(request.beside_atoms or "",
                                           len(other_point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if len(atoms) + len(beside_atoms) > MAX_PICKED:
            raise UsageError(
                f"at most {MAX_PICKED} picked atoms in the pair view: "
                f"{len(atoms)} on {job.label} and {len(beside_atoms)} on {other.label}")
        if not other_file.is_relative_to(tui_root):
            raise UsageError(f"the TUI (pid {pid}) watches {tui_root}; {other_file} is outside it")
        beside = {"file": str(other_file), "atoms": list(beside_atoms)}

    request_id = steer.write_focus(view, file, atoms=atoms, point=request.where.point, step=request.where.step,
                                   cycle=request.where.cycle, mode=request.mode, group=group,
                                   beside=beside)
    document = {"tui_pid": pid, "request": request_id, "taken": False, "ok": None, "message": None}
    if request.timeout <= 0:
        return FocusAnswer(document=document,
                           lines=[f"queued for the TUI (pid {pid}); `chemchi view` shows what it took"])

    deadline = time.monotonic() + request.timeout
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
        return FocusAnswer(document=document, code=EXIT_TIMEOUT,
                           error=f"the TUI (pid {pid}) has not taken the request within "
                                 f"{request.timeout:g} s; it stays queued")
    document.update(taken=True, ok=bool(taken.get("ok")), message=taken.get("message"))
    if beside is not None and not taken.get("beside"):
        # A TUI from before the pair view ignores the request's `beside` and
        # answers for the first job alone; saying so is better than showing
        # one partner as though it were the pair.
        return FocusAnswer(document=document, code=EXIT_USAGE,
                           error="this TUI cannot show a pair; restart it")
    if document["ok"]:
        return FocusAnswer(document=document,
                           lines=[f"{document['message']} in the TUI (pid {pid})"])
    return FocusAnswer(document=document, code=EXIT_USAGE,
                       error=f"the TUI (pid {pid}) could not show it: {document['message']}")


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Put a job in front of the person: their TUI jumps to it."""
    return _render(focus_job(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
