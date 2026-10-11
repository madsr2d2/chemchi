"""`orcamon snapshot`: render a job's geometry to a PNG. Everything about this
command lives here. The renderer is the `images` extra, imported inside the
handler so the module needs only the standard library."""
from __future__ import annotations

import math
import re
import sys

from ...core.geometry import REPRESENTATIONS, View
from ...core.report import describe_point
from ..constants import EXIT_USAGE
from ._shared import (
    Command, Result, UsageError, _find_point, _job_exit, _path_point,
    geometry_address, job_argument,
)

NAME = "snapshot"
HELP = "render a job's geometry to a PNG (needs the images extra)"
EXAMPLE = "orcamon snapshot opt/ts -o ts.png"

# The renderer holds about 40 bytes of buffer per pixel, so an unchecked
# `--size 100000x100000` asked for some 400 GB and died in a MemoryError
# traceback instead of a usage error. 4096 a side is ~670 MB at worst.
SNAPSHOT_MAX_SIDE = 4096


def add_arguments(p) -> None:
    job_argument(p)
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
    geometry_address(p, order=("point",))
    p.add_argument("--mode", type=int, metavar="N",
                   help="animate a normal mode, imaginary or real: ORCA's mode number "
                        "(the one `orcamon freqs` prints)")
    p.add_argument("--phase", type=float, default=90.0, metavar="DEG",
                   help="where in the oscillation to draw, 0-360 degrees (default: %(default)s)")
    p.add_argument("--distances", action="store_true", help="label the QM-QM bond distances")


def handler(args, job) -> Result:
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
        return Result(code=EXIT_USAGE)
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
    return Result(lines=[f"{args.output}: {size[0]}x{size[1]}, {len(atoms)} atoms, "
                         f"{source}{mode_text}"], code=_job_exit(job), capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
