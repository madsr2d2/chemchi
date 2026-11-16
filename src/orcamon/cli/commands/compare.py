"""`orcamon compare`: two geometries, the RMSD and the atoms that moved most.
Everything about this command lives here."""
from __future__ import annotations

import argparse

from dataclasses import dataclass
from pathlib import Path

from ...core import geometry
from ...core.job import Job
from ...core.parser import GeometryPoint
from ...core.report import describe_point
from ...core.resolve import ResolveError
from ..constants import EXIT_JOB_BAD, EXIT_OK, EXIT_USAGE, POINT_HELP
from ._shared import (
    BAD, Answer, Command, Common, Result, UsageError, load_job, geometry_address, output,
    read_address, read_common,
)
from ...core.points import Address, point_doc, requested_point

NAME = "compare"
HELP = "compare two geometries: the RMSD and the atoms that moved most"
EXAMPLE = "orcamon compare opt/ts opt/product"

_A_HELP = {"cycle": "optimization cycle of A",
           "step": "scan step of A (its last cycle unless --a-cycle)",
           "point": f"a path point of A: {POINT_HELP}"}
_B_HELP = {"cycle": "optimization cycle of B",
           "step": "scan step of B (its last cycle unless --b-cycle)",
           "point": f"a path point of B: {POINT_HELP}"}


def _side_point(job, side: str, where: Address):
    """One side of `compare`: the geometry its `--SIDE-cycle/-step/-point`
    names, or the latest printed; the whole system on a partial multilayer job
    (the same choice `geom` makes)."""
    try:
        return requested_point(job, where)
    except UsageError as exc:
        raise UsageError(f"{side}: {exc}") from None


@dataclass(frozen=True)
class _Side:
    """One side of `compare`: the label it is reported by, the geometry it
    contributes, and the job when it is one (a structure file has none, so it
    is never failed or stopped and is named by its path alone)."""
    label: str
    point: GeometryPoint | geometry.FileGeometry
    job: Job | None = None


def _address_flag(where: Address, side: str) -> str | None:
    """The first `--SIDE-cycle/-step/-point` the address set, or None."""
    for name in ("cycle", "step", "point"):
        if getattr(where, name) is not None:
            return f"--{side}-{name}"
    return None


def _load_side(opts, arg: str, side: str, where: Address) -> _Side:
    """A side as a Job, resolved exactly as every command resolves one, or --
    when that names no job -- as a structure file read the way `new` reads its
    FILE: as given, absolute or relative to the working directory, never
    through `--root`. The job is tried first, so a job argument resolves as it
    always has, and an argument that is neither keeps that error verbatim."""
    try:
        job = load_job(opts, arg)
    except ResolveError:
        atoms = geometry.read_structure(Path(arg))
        if not atoms:
            raise
        flag = _address_flag(where, side)
        if flag is not None:
            raise UsageError(f"{flag} cannot be used with {arg}: a structure file has "
                             f"no cycle, step or point to select") from None
        return _Side(arg, geometry.FileGeometry(atoms, arg))
    return _Side(job.label, _side_point(job, side, where), job)


def _title(side: _Side) -> str:
    """A side in the text header: a job names the point it contributes, a
    structure file is its path once -- it has no cycle or step to name, and
    repeating the path as a parenthetical would say it twice."""
    if side.job is None:
        return side.label
    return f"{side.label} ({describe_point(side.point) or 'latest'})"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("a", metavar="A", help="the first job or a structure file")
    p.add_argument("b", metavar="B", help="the second job or a structure file")
    geometry_address(p, prefix="a-", help_map=_A_HELP)
    geometry_address(p, prefix="b-", help_map=_B_HELP)
    p.add_argument("--top", type=int, default=8, metavar="K",
                   help="show at most K moved atoms (default: %(default)s)")
    output(p)


@dataclass(frozen=True)
class CompareRequest:
    """`compare`: the two sides, each a job or a structure file with its
    address, and how many atoms to list."""
    opts: Common
    a: str
    b: str
    a_where: Address
    b_where: Address
    top: int


class CompareAnswer(Answer):
    """`compare`'s answer: the RMSD and the atoms that moved most, as a
    document and as lines, or the refusal."""


def _read(args) -> CompareRequest:
    return CompareRequest(opts=read_common(args), a=args.a, b=args.b,
                          a_where=read_address(args, "a"),
                          b_where=read_address(args, "b"), top=args.top)


def _render(answer: CompareAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error)


def compare_geometries(request: CompareRequest) -> CompareAnswer:
    """The RMSD and the atoms that moved most between two geometries (D8).

    Each side is a Job, optionally with its own geometry selection, or a
    structure file (an .xyz, or a V2000 .mol/.sdf's first record) read as
    given; the two must have the same atom count, because no atom mapping is
    attempted -- a mismatch is refused rather than reported as a meaningless
    number, and no alignment is done. The magnitudes are angstroms."""
    opts, top_n = request.opts, request.top
    a = _load_side(opts, request.a, "a", request.a_where)
    b = _load_side(opts, request.b, "b", request.b_where)
    a_point, b_point = a.point, b.point
    if len(a_point.atoms) != len(b_point.atoms):
        return CompareAnswer(code=EXIT_USAGE, error=(
            f"{a.label} has {len(a_point.atoms)} atoms and {b.label} has "
            f"{len(b_point.atoms)} atoms: compare needs the same atoms "
            f"(it does not map them)"))
    moves = geometry.displacements(a_point.atoms, b_point.atoms)
    total = geometry.rmsd(a_point.atoms, b_point.atoms)
    top = moves[:max(0, top_n)]
    # Like `geom` and `measure`: a comparison of a failed or stopped job still
    # prints, but the exit says that job is not at rest. A structure file has
    # no status and is never the reason for exit 1.
    bad = any(side.job is not None and side.job.status.value in BAD for side in (a, b))
    code = EXIT_JOB_BAD if bad else EXIT_OK
    doc = {
        "a": {"label": a.label, "point": point_doc(a_point)},
        "b": {"label": b.label, "point": point_doc(b_point)},
        "rmsd": round(total, 4),
        "max": round(moves[0][2], 4) if moves else 0.0,
        "atoms": [{"atom": i, "element": el, "displacement": round(d, 4)}
                  for i, el, d in top],
    }
    lines = [f"{_title(a)} vs {_title(b)}"]
    if moves:
        i, el, d = moves[0]
        lines.append(f"RMSD {total:.4f} Å · max {d:.4f} Å at atom {i} {el}")
    else:
        lines.append(f"RMSD {total:.4f} Å")
    lines.append(f"{'atom':>5}  {'el':<2}  {'Å':>7}")
    for i, el, d in top:
        lines.append(f"{i:>5}  {el:<2}  {d:>7.4f}")
    return CompareAnswer(document=doc, lines=lines, code=code)


def handler(args: argparse.Namespace) -> Result:
    """The RMSD and the atoms that moved most between two geometries."""
    return _render(compare_geometries(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
