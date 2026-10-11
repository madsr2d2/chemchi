"""`orcamon focus`: show a job in the person's orcamon TUI. Everything about
this command lives here. The no-running-TUI message is the shared one."""
from __future__ import annotations

import time
from pathlib import Path

from ...core import selection, steer
from ...core.geometry import parse_atom_list
from ..constants import EXIT_OK, EXIT_TIMEOUT, EXIT_USAGE
from ._shared import (
    Command, Result, UsageError, _requested_point, geometry_address, job_argument,
    no_tui, output,
)

NAME = "focus"
HELP = "show a job in the person's orcamon TUI: a geometry, picked atoms, a mode"
EXAMPLE = "orcamon focus opt/ts --atoms 12,15"

FOCUS_POLL_S = 0.1


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--atoms", metavar="I,J,…",
                   help="atoms to ring and measure: ORCA's 0-based numbers, comma-separated, up to 4")
    p.add_argument("--group", metavar="SPEC",
                   help="a group to highlight: ORCA's 0-based numbers and inclusive ranges, "
                        "e.g. 0:12,15")
    geometry_address(p, order=("point", "step", "cycle"))
    p.add_argument("--mode", type=int, metavar="N", help="animate this normal mode (ORCA's mode number)")
    p.add_argument("--timeout", type=float, default=5.0, metavar="S",
                   help="seconds to wait for the TUI to take it; 0 queues it and returns "
                        "(default: %(default)s)")
    output(p, lines=False)


def handler(args, job) -> Result:
    """Put a job in front of the person: their TUI jumps to it with the named
    atoms ringed and measured and a mode animated, and waits up to --timeout
    for it to take the request (D1, D9). The geometry, the atoms and the mode
    are checked against the job first, so a bad request never reaches the
    person's screen."""
    view = steer.current_view()
    if view is None:
        raise UsageError(no_tui())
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
        return Result(doc=document,
                      lines=[f"queued for the TUI (pid {pid}); `orcamon view` shows what it took"],
                      code=EXIT_OK, capped=False)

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
        return Result(doc=document, code=EXIT_TIMEOUT, capped=False, error_in_json=False,
                      error=f"the TUI (pid {pid}) has not taken the request within "
                            f"{args.timeout:g} s; it stays queued")
    document.update(taken=True, ok=bool(taken.get("ok")), message=taken.get("message"))
    if document["ok"]:
        return Result(doc=document, lines=[f"{document['message']} in the TUI (pid {pid})"],
                      code=EXIT_OK, capped=False)
    return Result(doc=document, code=EXIT_USAGE, capped=False, error_in_json=False,
                  error=f"the TUI (pid {pid}) could not show it: {document['message']}")


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
