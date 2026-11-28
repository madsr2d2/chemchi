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
    AtomValues, Kind, Command, Result, UsageError, geometry_address, job_argument, output, read_address,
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
    p.add_argument("--atoms", dest="atoms_spec", action=AtomValues, append=True, nargs="+",
                   default=[],
                   metavar="SPEC",
                   help="the same as --group, comma- or space-separated as geom and select "
                        "take them; several comma-separated specs measure several at once "
                        "(--atoms 1,9 9,20 1,9,20), bare numbers are one measurement "
                        "(--atoms 1 9 20)")
    geometry_address(p)
    output(p, lines=False)


def _atoms_specs(values: list[str]) -> list[str]:
    """One `--atoms`'s values as measurement specs: each value is a spec when
    any holds a comma, and bare numbers together are one spec. A bare number
    beside comma specs could be either, so it is refused; a quoted value
    with spaces in it is a spec of its own."""
    if len(values) == 1 or not any("," in value for value in values):
        return [" ".join(values)]
    bare = [value for value in values if not re.search(r"[,\s]", value)]
    if bare:
        raise UsageError(f"--atoms {' '.join(values)}: {bare[0]!r} is ambiguous beside "
                         "comma-separated specs: write every measurement with commas")
    return list(values)


def _read(args, job: Job) -> MeasureRequest:
    atoms = args.atoms
    group_specs = args.group + [spec for values in args.atoms_spec
                                for spec in _atoms_specs(values)]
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
    by ORCA's 0-based atom numbers; with --group, several at once."""
    return _render(read_measure(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
