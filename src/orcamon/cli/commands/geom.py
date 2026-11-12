"""`orcamon geom`: a geometry as XYZ. Everything about this command lives
here: its name, help line and example, its arguments, its handler and its two
declared facts."""
from __future__ import annotations

from ...core import selection
from ...core.report import describe_point
from ._shared import (
    Kind,
    Command, Result, UsageError, job_exit, point_doc, requested_point, geometry_address,
    job_argument, output, read_address,
)

NAME = "geom"
HELP = "a geometry as XYZ: the latest, or a given cycle or scan step"
EXAMPLE = "orcamon geom opt/ts --cycle 12 > ts12.xyz"


def add_arguments(p) -> None:
    job_argument(p)
    geometry_address(p)
    p.add_argument("--region", choices=("all", "qm"), default="all",
                   help="qm: only a multilayer job's high-level (QM1) atoms (default: all)")
    p.add_argument("--atoms", metavar="SPEC",
                   help="only these atoms, by ORCA's 0-based numbers and inclusive ranges "
                        "(e.g. 0:12,15); with --region qm, those of them in the QM region")
    output(p, lines=False)


def handler(args, job) -> Result:
    where, region_asked, atoms_asked = read_address(args), args.region, args.atoms

    state = job.state
    point = requested_point(job, where)

    indices = list(range(len(point.atoms)))
    region = "all"
    if region_asked == "qm" and state.orca.qm_atom_indices:
        indices = [i for i in indices if i in state.orca.qm_atom_indices]
        region = "qm"
    if atoms_asked is not None:
        try:
            keep = selection.parse_ranges(atoms_asked, len(point.atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        indices = [i for i in indices if i in keep]
        if not indices:
            raise UsageError(f"none of the atoms {atoms_asked} is in the QM region")
    atoms = [point.atoms[i] for i in indices]
    energy = ""
    if point.energy is not None:
        label = f" ({point.energy_label})" if point.energy_label else ""
        energy = f" · E = {point.energy:.9f} Eh{label}"
    where = describe_point(point)
    doc = {
        "job": job.label, "region": region,
        "point": point_doc(point),
        "atoms": [[el, x, y, z] for el, x, y, z in atoms],
    }
    if atoms_asked is not None:
        doc["indices"] = indices
    lines = [str(len(atoms)), f"{job.label}{' · ' + where if where else ''}{energy}"
             + (" · QM1 region" if region == "qm" else "")
             + (f" · atoms {selection.format_ranges(indices, ',')}" if atoms_asked is not None else "")]
    lines += [f"{el:<2} {x:15.8f} {y:15.8f} {z:15.8f}" for el, x, y, z in atoms]
    return Result(doc=doc, lines=lines, code=job_exit(job), kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
