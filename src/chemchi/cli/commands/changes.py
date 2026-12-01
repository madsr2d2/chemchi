"""`chemchi changes`: the bonds between two geometries, and whether they are a
Bond-change set's reaction. Everything about this command lives here.

It reads two jobs of one system and reports the bonds between them; with
`--against`, it compares that observed CGR with the set's planned one, so a
symmetry-equivalent atom counts as the same atom. It is the chain's Target-
complex check, its IRC gate and its "another reaction" report, and it writes
nothing.
"""
from __future__ import annotations

import argparse

from ...core import geometry
from ...core.points import Address, requested_point
from ...core.reads import ChangesRequest, read_changes
from ._shared import Kind, Command, Result, UsageError, load_job, output, read_common

NAME = "changes"
HELP = "the bonds between two jobs' geometries, against a planned set"
EXAMPLE = "chemchi changes ts/irc/RC ts/irc/PC --against step.json --candidate 1"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("a", metavar="A",
                   help="the job or structure file the change starts from")
    p.add_argument("b", metavar="B",
                   help="the job or structure file it ends at: the same system as A")
    p.add_argument("--against", metavar="SET",
                   help="a step's step.json, or a set file `pot propose --resolve` "
                        "wrote: whether the change is the reaction it plans")
    p.add_argument("--candidate", type=int, metavar="N",
                   help="with --against step.json: Candidate N (needed when the step "
                        "holds more than one)")
    output(p)


def _atoms(opts, argument: str) -> list:
    """The atoms a JOB argument names: a job's latest geometry, or a structure
    file's own frame."""
    from pathlib import Path

    path = Path(argument)
    if path.is_file() and geometry.structure_suffix(path) is not None:
        atoms = geometry.read_structure(path)
        if not atoms:
            raise UsageError(f"{argument}: no atoms in the structure file")
        return atoms
    job = load_job(opts, argument)
    return requested_point(job, Address()).atoms


def _read(args) -> ChangesRequest:
    opts = read_common(args)
    if args.candidate is not None and args.against is None:
        raise UsageError("--candidate names a Candidate of --against's step")
    return ChangesRequest(a=args.a, b=args.b, against=args.against,
                          candidate=args.candidate,
                          a_atoms=_atoms(opts, args.a),
                          b_atoms=_atoms(opts, args.b))


def _render(answer) -> Result:
    return Result(doc=answer.document, lines=answer.lines,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED)


def handler(args: argparse.Namespace) -> Result:
    """Report the bonds between A's and B's geometries, and with `--against`
    whether they are the reaction the set plans."""
    return _render(read_changes(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
