"""The geometry a command's `--cycle`, `--step` and `--point` name.

A read takes the address as part of its request, so the core resolves it
without reading the command line: `requested_point` is the point, `path_point`
one numbered point of an IRC, an NEB or a pose set, and `point_doc` the JSON
block every command that reports a geometry shares. A point that was never
reached, or has fallen out of the kept history, is a `UsageError`.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .geometry import FileGeometry
from .parser import GeometryPoint

if TYPE_CHECKING:
    from .job import Job
    from .parser import JobState

from dataclasses import dataclass

from . import paths
from .errors import UsageError
from .report import describe_point


@dataclass(frozen=True)
class Address:
    """The geometry a command's `--cycle`, `--step` and `--point` name. All
    unset is the latest geometry."""
    cycle: int | None = None
    step: int | None = None
    point: int | None = None


def find_point(state: JobState, step: int | None,
               cycle: int | None) -> tuple[GeometryPoint | None, str]:
    """The point asked for, and the name it was asked by. Raises UsageError
    when the point was never reached or has fallen out of the history."""
    if step is None and cycle is None:
        for p in reversed(state.points):
            if p.atoms:
                return p, "latest"
        return None, "latest"
    if step is not None and cycle is None:
        found = state.scan.points.get(step)
        if found is None:
            raise UsageError(f"scan step {step}: not reached (steps {_range(sorted(state.scan.points))})")
        return found, f"scan step {step}"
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
        point, asked = find_point(state, where.step, where.cycle)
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


def point_doc(point: GeometryPoint | FileGeometry) -> dict:
    """The JSON `point` block every command that reports a geometry shares."""
    return {"scan_step": point.scan_step, "cycle": point.cycle,
            "energy_eh": point.energy, "energy_label": point.energy_label,
            "source": getattr(point, "source", "output")}
