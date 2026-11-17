"""`chemchi measure`: the distance, angle or dihedral between atoms of a
geometry. Its arguments and handler live here; the measurement is
`core.reads.read_measure`, which the chain reads in-process."""
from __future__ import annotations

import argparse

import re

from ...core.job import Job
from ...core.reads import MeasureRequest, read_measure
from ..constants import EXIT_JOB_BAD, EXIT_OK
from ._shared import (
    Kind, Command, Result, UsageError, geometry_address, job_argument, output, read_address,
)

NAME = "measure"
HELP = "the distance, angle or dihedral between 2 to 4 atoms of a geometry"
EXAMPLE = "chemchi measure opt/ts 12 15"


def add_arguments(p: argparse.ArgumentParser) -> None:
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


def _read(args, job: Job) -> MeasureRequest:
    atoms, group_specs = args.atoms, args.group + args.atoms_spec
    if group_specs:
        if atoms:
            raise UsageError("give the atoms either as arguments or with --atoms/--group, "
                             "not both")
        groups = []
        for spec in group_specs:
            try:
                groups.append(tuple(int(t) for t in re.split(r"[,\s]+", spec.strip()) if t))
            except ValueError:
                raise UsageError(f"--group {spec!r}: atoms are whole numbers") from None
    else:
        groups = [tuple(atoms)]
    return MeasureRequest(job=job, where=read_address(args), groups=tuple(groups))


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED,
                  code=EXIT_JOB_BAD if answer.bad else EXIT_OK)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """The distance, angle or dihedral between 2 to 4 atoms of a geometry,
    by ORCA's 0-based atom numbers; with --group, several at once (D6)."""
    return _render(read_measure(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
