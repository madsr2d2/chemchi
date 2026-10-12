"""`orcamon compare`: two geometries, the RMSD and the atoms that moved most.
Everything about this command lives here."""
from __future__ import annotations

from ...core import geometry
from ...core.report import describe_point
from ..constants import EXIT_JOB_BAD, EXIT_OK, EXIT_USAGE, POINT_HELP
from ._shared import (
    Address, BAD, Command, Result, UsageError, _load, _point_doc, _requested_point,
    geometry_address, output, read_address, read_common,
)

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
        return _requested_point(job, where)
    except UsageError as exc:
        raise UsageError(f"{side}: {exc}") from None


def add_arguments(p) -> None:
    p.add_argument("a", metavar="A", help="the first job")
    p.add_argument("b", metavar="B", help="the second job")
    geometry_address(p, prefix="a-", help_map=_A_HELP)
    geometry_address(p, prefix="b-", help_map=_B_HELP)
    p.add_argument("--top", type=int, default=8, metavar="K",
                   help="show at most K moved atoms (default: %(default)s)")
    output(p)


def handler(args) -> Result:
    """The RMSD and the atoms that moved most between two geometries (D8).

    Each side is a Job, optionally with its own geometry selection; the two
    must have the same atom count, because no atom mapping is attempted -- a
    mismatch is refused rather than reported as a meaningless number, and no
    alignment is done. The magnitudes are angstroms."""
    opts, top_n = read_common(args), args.top
    a_arg, b_arg, a_where, b_where = args.a, args.b, read_address(args, "a"), read_address(args, "b")

    a, b = _load(opts, a_arg), _load(opts, b_arg)
    a_point, b_point = _side_point(a, "a", a_where), _side_point(b, "b", b_where)
    if len(a_point.atoms) != len(b_point.atoms):
        return Result(code=EXIT_USAGE, error=(
            f"{a.label} has {len(a_point.atoms)} atoms and {b.label} has "
            f"{len(b_point.atoms)} atoms: compare needs the same atoms "
            f"(it does not map them)"))
    moves = geometry.displacements(a_point.atoms, b_point.atoms)
    total = geometry.rmsd(a_point.atoms, b_point.atoms)
    top = moves[:max(0, top_n)]
    # Like `geom` and `measure`: a comparison of a failed or stopped job still
    # prints, but the exit says that job is not at rest.
    code = EXIT_JOB_BAD if a.status.value in BAD or b.status.value in BAD else EXIT_OK
    doc = {
        "a": {"label": a.label, "point": _point_doc(a_point)},
        "b": {"label": b.label, "point": _point_doc(b_point)},
        "rmsd": round(total, 4),
        "max": round(moves[0][2], 4) if moves else 0.0,
        "atoms": [{"atom": i, "element": el, "displacement": round(d, 4)}
                  for i, el, d in top],
    }
    lines = [f"{a.label} ({describe_point(a_point) or 'latest'}) "
             f"vs {b.label} ({describe_point(b_point) or 'latest'})"]
    if moves:
        i, el, d = moves[0]
        lines.append(f"RMSD {total:.4f} Å · max {d:.4f} Å at atom {i} {el}")
    else:
        lines.append(f"RMSD {total:.4f} Å")
    lines.append(f"{'atom':>5}  {'el':<2}  {'Å':>7}")
    for i, el, d in top:
        lines.append(f"{i:>5}  {el:<2}  {d:>7.4f}")
    return Result(doc=doc, lines=lines, code=code)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
