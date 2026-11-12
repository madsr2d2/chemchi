"""`orcamon connectivity`: the bonds a run formed and broke. Everything about
this command lives here. It prints every line -- a complete bond list is the
answer -- so it does not take `--max-lines`."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ...core import bondorders, edit, rings, selection
from ...core.geometry import bonds
from ...core.report import describe_point
from ._shared import (
    Kind,
    Address, Command, Result, UsageError, job_exit, path_point, requested_point,
    geometry_address, job_argument, output, read_address,
)

NAME = "connectivity"
HELP = "the bonds a run formed and broke"
EXAMPLE = "orcamon connectivity opt/ts"


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--list", action="store_true",
                   help="also list every bond of the geometry compared, with its distance")
    geometry_address(p)
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `connectivity`'s command line asks for, as plain values."""
    where: Address
    list: bool


def _read(args) -> _Flags:
    return _Flags(
        where=read_address(args),
        list=args.list,
    )


def handler(args, job) -> Result:  # noqa: C901, PLR0912, PLR0915
    """The bonds a run formed and broke (D3), from the first geometry the
    output printed -- what ORCA started from, not the input file it
    overwrites (D7) -- to the geometry asked for. On an IRC or NEB,
    `--point N` compares the TS (image 0) with point N instead."""
    flags = _read(args)

    if flags.where.point is not None:
        first_point = path_point(job, 0)
        last_point = requested_point(job, flags.where, whole_system=False)
        before_atoms, after_atoms = first_point.atoms, last_point.atoms
        first_name, last_name = first_point.label, last_point.label
        first_error = first_name
    else:
        if not job.state.start_atoms:
            raise UsageError("this output has printed no geometry yet: nothing to compare")
        before_atoms = job.state.start_atoms
        last_point = requested_point(job, flags.where, whole_system=False)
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
    if bo is None and flags.where.point is None:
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
    if flags.list:
        doc["current"] = [
            {"atoms": [i, j], "elements": [after_atoms[i][0], after_atoms[j][0]],
             "distance": round(math.dist(after_atoms[i][1:], after_atoms[j][1:]), 3)}
            for i, j in edit.bonded_pairs(after_atoms)]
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
    if flags.list:
        lines.append(f"current bonds ({n}):")
        lines += [f"bond  {i} {after_atoms[i][0]}-{j} {after_atoms[j][0]}  "
                  f"{math.dist(after_atoms[i][1:], after_atoms[j][1:]):.3f} Å"
                  for i, j in edit.bonded_pairs(after_atoms)]
    lines.append("bonds: under 1.2 × the sum of the two covalent radii (Cordero 2008), "
                 "1.0 Å between hydrogens")
    return Result(doc=doc, lines=lines, code=job_exit(job), kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
