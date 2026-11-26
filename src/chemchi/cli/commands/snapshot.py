"""`chemchi snapshot`: render a job's geometry as text. Everything about this
command lives here. The renderer is the `tui` extra, imported inside the
handler so the module needs only the standard library."""
from __future__ import annotations

import argparse

import io
import math
import os
import re
import sys
from dataclasses import dataclass

from ...core import vibrations
from ...core.job import Job
from ...core.geometry import REPRESENTATIONS, View
from ...core.report import describe_point
from ..constants import EXIT_USAGE
from ._shared import (Answer, Kind, Command, Result, UsageError, job_exit, geometry_address, job_argument)
from ...core.points import path_point

NAME = "snapshot"
HELP = "render a job's geometry as text (needs the tui extra)"
EXAMPLE = "chemchi snapshot opt/ts -o view.txt"

# The cap is about the dot count, not the cells: `render_dots` builds 2*cols
# by 4*rows dots in nine Python lists, so an unchecked `--size
# 100000x100000` dies out of memory instead of saying the size is a usage
# error. 256 a side is 512x1024 dots (~524k, some 50 MB), far beyond any pane
# and still safe; 4096 a side would be ~134M dots and gigabytes.
SNAPSHOT_MAX_SIDE = 256


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("-o", "--output", metavar="FILE",
                   help="write plain text to FILE instead of standard output")
    p.add_argument("--representation", choices=REPRESENTATIONS, default="cpk",
                   help="how to draw the high-level region (default: %(default)s)")
    p.add_argument("--size", default="100x40", metavar="COLSxROWS",
                   help="structure size in cells (default: %(default)s)")
    p.add_argument("--elev", type=float, default=20, metavar="DEG",
                   help="elevation angle (default: %(default)s)")
    p.add_argument("--azim", type=float, default=-60, metavar="DEG",
                   help="azimuth angle (default: %(default)s)")
    p.add_argument("--no-labels", action="store_true", help="omit the atom index labels")
    p.add_argument("--no-fog", action="store_true", help="do not fade distant atoms")
    p.add_argument("--see-through", action="store_true",
                   help="show the QM region through the environment where the environment covers it")
    geometry_address(p, order=("point",))
    p.add_argument("--mode", type=int, metavar="N",
                   help="animate a normal mode, imaginary or real: ORCA's mode number "
                        "(the one `chemchi freqs` prints)")
    p.add_argument("--phase", type=float, default=90.0, metavar="DEG",
                   help="where in the oscillation to draw, 0-360 degrees (default: %(default)s)")
    p.add_argument("--distances", action="store_true", help="label the QM-QM bond distances")


@dataclass(frozen=True)
class SnapshotRequest:
    """What `snapshot` was asked for: the job, the geometry and the mode, the
    drawing's size and look, where it goes and whether standard output is a
    terminal."""
    job: Job
    colour: bool
    point: int | None
    mode: int | None
    phase: float
    size: str
    output: str | None
    representation: str
    elev: float
    azim: float
    no_labels: bool
    no_fog: bool
    see_through: bool
    distances: bool


@dataclass(frozen=True)
class SnapshotAnswer(Answer):
    """`snapshot`'s answer: the drawing as verbatim text, or the summary line
    of a written file, or the refusal for a missing extra."""
    text: str | None = None


def _render(answer: SnapshotAnswer) -> Result:
    if answer.text is not None:
        return Result(kind=Kind.TEXT, text=answer.text, code=answer.code)
    if answer.error is not None:
        return Result(kind=Kind.UNPREFIXED_ERROR, code=answer.code, error=answer.error)
    return Result(lines=answer.lines, code=answer.code, kind=Kind.UNCAPPED)


def _read(args, job: Job) -> SnapshotRequest:
    return SnapshotRequest(
        job=job,
        colour=sys.stdout.isatty(),
        point=args.point,
        mode=args.mode,
        phase=args.phase,
        size=args.size,
        output=args.output,
        representation=args.representation,
        elev=args.elev,
        azim=args.azim,
        no_labels=args.no_labels,
        no_fog=args.no_fog,
        see_through=args.see_through,
        distances=args.distances,
    )


def _tty_truecolour() -> bool:
    """Whether the terminal advertises 24-bit colour via COLORTERM."""
    return os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")


def _coloured(text, cols: int, truecolour: bool) -> str:
    """`text` as the terminal receives it: truecolour or 256-colour SGR and
    no wrapping. The handler appends the one closing newline to either form."""
    from rich.console import Console

    stream = io.StringIO()
    Console(file=stream, color_system="truecolor" if truecolour else "256",
            force_terminal=True, width=cols,
            highlight=False).print(text, end="", soft_wrap=True)
    return stream.getvalue()


def draw_snapshot(request: SnapshotRequest) -> SnapshotAnswer:  # noqa: C901, PLR0912
    """Render a job's latest geometry (or the geometry file it wrote) as text,
    with the same renderer the TUI's geometry pane draws with. With `-o`, the
    structure goes to that file in plain text and a one-line summary to
    standard output; without it, the structure itself is standard output,
    coloured only when that stream is a terminal. With --mode, the geometry is
    displaced along one mode's own pattern instead."""
    job = request.job
    state = job.state
    if request.point is not None:
        if request.mode is not None:
            raise UsageError("--point cannot be combined with --mode")
        point = path_point(job, request.point)
    else:
        # The whole-system geometry: the log's latest point, or the file the
        # input names when the log printed only a subsystem or nothing.
        point = vibrations.whole_system_point(job)
        if point is None or not point.atoms:
            raise UsageError("no geometry to draw")
    match = re.fullmatch(r"(\d+)x(\d+)", request.size)
    if not match:
        raise UsageError(f"bad --size {request.size!r}: use COLSxROWS (e.g. 100x40)")
    size = (int(match.group(1)), int(match.group(2)))
    if not all(1 <= side <= SNAPSHOT_MAX_SIDE for side in size):
        raise UsageError(f"bad --size {request.size!r}: each side must be 1 to {SNAPSHOT_MAX_SIDE} cells")
    atoms = point.atoms
    qm_atom_indices = job.qm_region()
    if request.mode is not None:
        if state.frequencies is None:
            raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
        # The one resolver the four mode callers share: the structure the
        # command holds -- which may not be the Hessian's, since a multilayer
        # `.out` prints only its QM block -- the job's alternates, or a
        # refusal, never a mode moved against the wrong atoms.
        resolution = vibrations.resolve_mode(job, request.mode, point.atoms)
        if isinstance(resolution, vibrations.ModeRefusal):
            raise UsageError(resolution.message)
        mode = resolution.mode
        atoms, qm_atom_indices = resolution.atoms, resolution.qm_atom_indices
        offs = vibrations.offsets(atoms, qm_atom_indices, mode)
        if offs is None:
            raise UsageError(f"no geometry in this job holds mode {request.mode} "
                             f"({len(mode.vector) // 3} atoms)")
        atoms = vibrations.displaced(atoms, offs, math.sin(math.radians(request.phase)))
    # The renderer is the `tui` extra, and the CLI must run without it, so
    # the import is here and not at module level.
    try:
        from ...shared import geometry_text
    except ImportError:
        return SnapshotAnswer(code=EXIT_USAGE,
                              error="snapshot needs the tui extra: pip install 'chemchi[tui]'")
    view = View(elev=request.elev, azim=request.azim, representation=request.representation,
                fog=not request.no_fog, see_through=request.see_through,
                show_distances=request.distances, show_labels=not request.no_labels)
    truecolour = _tty_truecolour() if request.colour else False
    rendered = geometry_text.render(atoms, size[0], size[1], view,
                                    qm_atom_indices=qm_atom_indices,
                                    truecolour=truecolour)
    code = job_exit(job)
    if request.output is None:
        structure = rendered.plain + "\n"
        if request.colour:
            structure = _coloured(rendered, size[0], truecolour) + "\n"
        return SnapshotAnswer(text=structure, code=code)
    try:
        with open(request.output, "w", encoding="utf-8") as f:
            f.write(rendered.plain + "\n")
    except OSError as exc:
        raise UsageError(f"cannot write {request.output}: {exc}")
    source = describe_point(point) or "latest geometry"
    mode_text = f", mode {request.mode} at {request.phase:g} deg" if request.mode is not None else ""
    return SnapshotAnswer(lines=[f"{request.output}: {size[0]}x{size[1]}, {len(atoms)} atoms, "
                                 f"{source}{mode_text}"], code=code)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Render a job's latest geometry as text, with the renderer the TUI's
    geometry pane draws with."""
    return _render(draw_snapshot(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
