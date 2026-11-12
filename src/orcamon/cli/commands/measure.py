"""`orcamon measure`: the distance, angle or dihedral between atoms of a
geometry. Everything about this command lives here."""
from __future__ import annotations

import re

from ...core.geometry import measure, measurement_text
from ...core.report import describe_point
from ._shared import (
    Kind,
    Command, Result, UsageError, job_exit, point_doc, requested_point, geometry_address,
    job_argument, output, read_address,
)

NAME = "measure"
HELP = "the distance, angle or dihedral between 2 to 4 atoms of a geometry"
EXAMPLE = "orcamon measure opt/ts 12 15"


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("atoms", nargs="*", type=int, metavar="ATOM",
                   help="ORCA's atom numbers, 0-based as the TUI labels them: 2 give a distance, "
                        "3 an angle, 4 a dihedral")
    p.add_argument("--group", action="append", default=[], metavar="SPEC",
                   help="one measurement of 2 to 4 comma-separated atoms instead of ATOM; "
                        "repeat it to measure several at once")
    p.add_argument("--atoms", dest="atoms_spec", action="append", default=[], metavar="SPEC",
                   help="the same as --group: the atoms as one comma- or space-separated "
                        "list, as geom and select take them; repeat it to measure several")
    geometry_address(p)
    output(p, lines=False)


def handler(args, job) -> Result:
    """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
    by ORCA's 0-based atom numbers; with --group, several at once (D6)."""
    where, atoms, group_specs = read_address(args), args.atoms, args.group + args.atoms_spec

    if group_specs:
        if atoms:
            raise UsageError("give the atoms either as arguments or with --atoms/--group, "
                             "not both")
        groups = []
        for spec in group_specs:
            try:
                groups.append([int(t) for t in re.split(r"[,\s]+", spec.strip()) if t])
            except ValueError:
                raise UsageError(f"--group {spec!r}: atoms are whole numbers") from None
    else:
        groups = [atoms]
    point = requested_point(job, where)
    results = []
    for idx in groups:
        try:
            kind, value = measure(point.atoms, idx)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        results.append((idx, kind, value, [point.atoms[i][0] for i in idx]))
    docs = [{"atoms": [{"atom": i, "element": e} for i, e in zip(idx, elements)],
             "kind": kind, "value": round(value, 4),
             "unit": "angstrom" if kind == "distance" else "degree"}
            for idx, kind, value, elements in results]
    if len(docs) == 1:
        doc = {"job": job.label, "point": point_doc(point), **docs[0]}
    else:
        doc = {"job": job.label, "point": point_doc(point), "measurements": docs}
    where = describe_point(point)
    lines = []
    for idx, kind, value, elements in results:
        line = f"{measurement_text(kind, idx, value)} ({'-'.join(elements)}) · {job.label}"
        if where:
            line += f" · {where}"
        lines.append(line)
    return Result(doc=doc, lines=lines, code=job_exit(job), kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
