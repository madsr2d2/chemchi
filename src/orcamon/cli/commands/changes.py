"""`orcamon changes`: the bonds between two geometries, and whether they are a
Bond-change set's reaction. Everything about this command lives here.

It reads two jobs of one system and reports the bonds between them; with
`--against`, it compares that observed CGR with the set's planned one, so a
symmetry-equivalent atom counts as the same atom. It is the chain's Target-
complex check, its IRC gate and its "another reaction" report, and it writes
nothing.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...core import bondset, explore_records, graph
from ._shared import (
    Kind,
    Address, Command, Result, UsageError, load_job, requested_point, output, read_common,
)

NAME = "changes"
HELP = "the bonds between two jobs' geometries, against a planned set"
EXAMPLE = "orcamon changes ts/irc/RC ts/irc/PC --against set.json"


def add_arguments(p) -> None:
    p.add_argument("a", metavar="A",
                   help="the job or structure file the change starts from")
    p.add_argument("b", metavar="B",
                   help="the job or structure file it ends at: the same system as A")
    p.add_argument("--against", metavar="SET",
                   help="a set file `propose` wrote (a partner set or an EC's copy): "
                        "whether the change is the reaction it plans")
    output(p)


@dataclass(frozen=True)
class _Flags:
    """What `changes`' command line asks for, as plain values."""
    a: str
    b: str
    against: str | None


def _read(args) -> _Flags:
    return _Flags(a=args.a, b=args.b, against=args.against)


def _atoms(opts, argument: str) -> list:
    """The atoms a JOB argument names: a job's latest geometry, or a structure
    file's own frame."""
    from pathlib import Path

    from ...core.geometry import read_structure, structure_suffix

    path = Path(argument)
    if path.is_file() and structure_suffix(path) is not None:
        atoms = read_structure(path)
        if not atoms:
            raise UsageError(f"{argument}: no atoms in the structure file")
        return atoms
    job = load_job(opts, argument)
    return requested_point(job, Address()).atoms


def _one_system(a_atoms: list, b_atoms: list) -> None:
    """Refuse two geometries that are not one system, naming the first
    difference: a bond change is only defined between the same atoms."""
    if len(a_atoms) != len(b_atoms):
        raise UsageError(f"A has {len(a_atoms)} atoms and B has {len(b_atoms)} atoms: "
                         "the two must be one system")
    for index, (first, second) in enumerate(zip(a_atoms, b_atoms)):
        if first[0] != second[0]:
            raise UsageError(f"atom {index} is {first[0]} in A and {second[0]} in B: "
                             "the two must be one system")


def _bond_pairs(atoms: list) -> set:
    from ...core.edit import bonded_pairs

    return {tuple(pair) for pair in bonded_pairs(atoms)}


def _listed(atoms: list, pairs) -> str:
    """`C3–O14, H7–O2` for one list of bonds, or `none`."""
    if not pairs:
        return "none"
    return ", ".join(f"{atoms[i][0]}{i}–{atoms[j][0]}{j}" for i, j in pairs)


def handler(args) -> Result:
    """Report the bonds between A's and B's geometries, and with `--against`
    whether they are the reaction the set plans."""
    flags = _read(args)
    opts = read_common(args)
    a_atoms = _atoms(opts, flags.a)
    b_atoms = _atoms(opts, flags.b)
    _one_system(a_atoms, b_atoms)
    before, after = _bond_pairs(a_atoms), _bond_pairs(b_atoms)
    formed = sorted(after - before)
    broken = sorted(before - after)

    against = None
    if flags.against is not None:
        try:
            document = explore_records.read_set(flags.against)
        except bondset.SetFileError as exc:
            raise UsageError(str(exc)) from None
        observed = graph.cgr([atom[0] for atom in a_atoms], before, after)
        match = graph.mapping(bondset.planned_graph(document), observed) is not None
        against = {"set": flags.against, "match": match}

    doc = {"a": flags.a, "b": flags.b,
           "formed": [list(pair) for pair in formed],
           "broken": [list(pair) for pair in broken],
           "against": against}
    lines = [f"formed  {_listed(a_atoms, formed)}",
             f"broken  {_listed(a_atoms, broken)}"]
    if against is not None:
        lines.append("match: the planned reaction" if against["match"]
                     else "mismatch: another reaction")
    return Result(doc=doc, lines=lines, kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
