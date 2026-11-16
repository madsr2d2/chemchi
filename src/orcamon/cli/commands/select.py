"""`orcamon select`: a group of atoms found by walking the bonds. Everything
about this command lives here."""
from __future__ import annotations

import argparse
import math
import shlex
from dataclasses import dataclass

from ...core import bondorders, named, selection
from ...core.geometry import bonds, check_in_range
from ...core.job import Job
from ...core.orca_input import qm_atoms
from ...core.report import describe_point
from ...core.status import PROGRAM_NAMES
from ...core.parser import Program
from ._shared import (Answer, Kind, Command, Result, UsageError, geometry_address, job_argument, output, read_address)
from ...core.points import Address, point_doc, requested_point

NAME = "select"
HELP = ("a group of atoms found by walking the bonds: a molecule, one side of a bond, "
        "a ring, or everything near")
EXAMPLE = "orcamon select opt/ts --atoms 42 --molecule"


class _Step(argparse.Action):
    """One selection step: record `(dest, value)` in the order the command
    line gives it, so `select` can apply its steps in that order (D10)."""

    def __call__(self, parser, namespace, values, option_string=None):
        steps = list(getattr(namespace, "steps", None) or [])
        steps.append((self.dest, values))
        setattr(namespace, "steps", steps)


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.set_defaults(steps=[])
    p.add_argument("--atoms", action=_Step, metavar="SPEC",
                   help="add these atoms: ORCA's 0-based numbers and inclusive ranges, e.g. 0:12,15")
    p.add_argument("--name", action=_Step, metavar="NAME", help="add a saved selection")
    p.add_argument("--input", action=_Step, nargs=0, help="add the input's QMAtoms")
    p.add_argument("--subtract", action=_Step, metavar="SPEC", help="remove these atoms")
    p.add_argument("--molecule", action=_Step, nargs=0,
                   help="add every atom bonded to a selected one, through any path")
    p.add_argument("--grow", action=_Step, type=int, metavar="N", help="add the atoms within N bonds")
    p.add_argument("--shrink", action=_Step, type=int, metavar="N",
                   help="remove the outer layer N times")
    p.add_argument("--side", action=_Step, nargs=2, type=int, metavar=("I", "J"),
                   help="add J's side of the bond I-J")
    p.add_argument("--ring", action=_Step, type=int, metavar="ATOM",
                   help="add the smallest ring through ATOM")
    p.add_argument("--ring-system", action=_Step, type=int, metavar="ATOM",
                   help="add ATOM's fused ring system")
    p.add_argument("--within", action=_Step, type=float, metavar="R",
                   help="add every atom within R Å of a selected one")
    p.add_argument("--within-molecules", action=_Step, type=float, metavar="R",
                   help="add every molecule with an atom within R Å of a selected one")
    p.add_argument("--hydrogens", action=_Step, nargs=0,
                   help="add the hydrogens bonded to selected atoms")
    p.add_argument("--clean-cuts", action=_Step, nargs=0,
                   help="grow until every cut bond is a single C-C bond outside a ring of up "
                        "to 8 atoms")
    p.add_argument("--invert", action=_Step, nargs=0, help="select every other atom")
    p.add_argument("--cut", action="append", nargs=2, type=int, dest="cuts", default=[],
                   metavar=("I", "J"), help="never cross the bond I-J (repeatable)")
    geometry_address(p)
    p.add_argument("--save", metavar="NAME", help="save the result under NAME for this job")
    p.add_argument("--list", action="store_true", help="list this job's saved selections")
    p.add_argument("--delete", metavar="NAME", help="delete the saved selection NAME")
    output(p)


def _check_cuts(cuts, atoms, pairs) -> None:
    """Refuse a `--cut I J` that names an atom the geometry does not have or a
    pair the bond rule does not bond, naming the distance so the person can
    see the mistake."""
    for i, j in cuts:
        try:
            check_in_range((i, j), len(atoms))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if (min(i, j), max(i, j)) not in pairs:
            distance = math.dist(atoms[i][1:], atoms[j][1:])
            raise UsageError(f"--cut {i} {j}: atoms {i} and {j} are not bonded: "
                             f"{distance:.2f} Å apart")


def _apply_steps(steps, job, atoms: list, adj: list[list[int]], key: str) -> frozenset[int]:  # noqa: C901, PLR0912, PLR0915
    """The selection `steps` build, applied in command-line order to an
    empty set (D10): an `atoms` step adds a range, `name` a saved selection,
    `input` the input's QMAtoms, and each other step the walk or operation of
    its name. Every `ValueError` a core call raises is a usage error."""
    n = len(atoms)
    sel: frozenset[int] = frozenset()
    for step, value in steps:
        try:
            if step == "atoms":
                sel = sel | selection.parse_ranges(value, n)
            elif step == "name":
                saved = named.load_all(key).get(value)
                if saved is None:
                    raise UsageError(f"no selection named {value} for {job.label}")
                reason = named.stale(saved, atoms)
                if reason is not None:
                    raise UsageError(f"the selection {value} was {reason}")
                check_in_range(saved.atoms, n)
                sel = sel | frozenset(saved.atoms)
            elif step == "input":
                if job.state.program != Program.ORCA:
                    raise UsageError(
                        f"--input reads an ORCA input's QMAtoms; {job.label} is a "
                        f"{PROGRAM_NAMES[job.state.program]} job")
                qm = qm_atoms(job.inp_path.read_text(errors="replace"))
                if qm is None:
                    raise UsageError("the input has no QMAtoms")
                check_in_range(qm, n)
                sel = sel | frozenset(qm)
            elif step == "subtract":
                sel = sel - selection.parse_ranges(value, n)
            elif step == "molecule":
                sel = selection.molecule(adj, sel)
            elif step == "grow":
                if value < 1:
                    raise UsageError("--grow needs N of 1 or more")
                sel = selection.grow(adj, sel, value)
            elif step == "shrink":
                if value < 1:
                    raise UsageError("--shrink needs N of 1 or more")
                sel = selection.shrink(adj, sel, value)
            elif step == "side":
                check_in_range(value, n)
                sel = sel | selection.side(atoms, adj, value[0], value[1])
            elif step == "ring":
                check_in_range((value,), n)
                sel = sel | selection.smallest_ring(adj, value)
            elif step == "ring_system":
                check_in_range((value,), n)
                sel = sel | selection.ring_system(adj, value)
            elif step == "within":
                if value <= 0:
                    raise UsageError("--within needs R greater than 0")
                sel = selection.within(atoms, sel, value)
            elif step == "within_molecules":
                if value <= 0:
                    raise UsageError("--within-molecules needs R greater than 0")
                sel = selection.within_molecules(atoms, adj, sel, value)
            elif step == "hydrogens":
                sel = selection.hydrogens(atoms, adj, sel)
            elif step == "clean_cuts":
                sel = selection.clean_cuts(atoms, adj, sel)
            elif step == "invert":
                sel = selection.invert(n, sel)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    return sel


def _cuts_doc(atoms: list, found: list, bo=None) -> list[dict]:
    """The JSON cut blocks: both atoms and elements, the distance to three
    decimals, D8's reasons why the cut is not clean, and the pair's bond
    order -- `None` when `bo` has none for it (D10, D11)."""
    rows = []
    for c in found:
        value = bondorders.order(bo, c.inside, c.outside)
        rows.append({
            "inside": c.inside,
            "outside": c.outside,
            "inside_element": atoms[c.inside][0],
            "outside_element": atoms[c.outside][0],
            "distance": round(c.distance, 3),
            "clean": c.clean,
            "reasons": list(c.reasons),
            "bond_order": None if value is None else round(value, 4),
        })
    return rows


def _select_list(job, key: str, where: Address) -> SelectAnswer:
    """`select --list`: this job's saved selections by name, with why one
    cannot be used on the geometry this command names. The geometry is read
    only here; a job with none still lists its selections, without
    staleness."""
    saved = named.load_all(key)
    geometry = None
    try:
        geometry = requested_point(job, where).atoms
    except UsageError:
        pass
    rows = [(name, saved[name], named.stale(saved[name], geometry) if geometry is not None else None)
            for name in sorted(saved)]
    doc = {
        "job": job.label,
        "selections": [
            {"name": name, "atoms": list(item.atoms), "count": len(item.atoms),
             "stale": reason, "saved_unix_s": item.saved_unix_s}
            for name, item, reason in rows
        ],
    }
    if not rows:
        lines = [f"no saved selections for {job.label}"]
    else:
        lines = []
        for name, item, reason in rows:
            line = f"{name:<16}{len(item.atoms)} atoms {selection.orca_ranges(item.atoms)}"
            if reason:
                line += f"  STALE: {reason}"
            lines.append(line)
    return SelectAnswer(document=doc, lines=lines)


def _select_delete(job, key: str, name: str) -> SelectAnswer:
    """`select --delete NAME`: remove one saved selection, or exit 2 when the
    job has no selection under that name."""
    if not named.delete(key, name):
        raise UsageError(f"no selection named {name} for {job.label}")
    return SelectAnswer(document={"job": job.label, "deleted": name},
                        lines=[f"deleted {name}"], uncapped=True)


@dataclass(frozen=True)
class SelectRequest:
    """What `select` was asked for: the job, the geometry address, the
    selection steps and cuts, and whether to save, list or delete."""
    job: Job
    where: Address
    steps: tuple
    cuts: tuple
    save: str | None
    list: bool
    delete: str | None


@dataclass(frozen=True)
class SelectAnswer(Answer):
    """`select`'s answer: the group, a listing or a deletion, as a document
    and as lines; a listing or a deletion prints in the shape it is."""
    uncapped: bool = False


def _render(answer: SelectAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED)


def _read(args, job: Job) -> SelectRequest:
    return SelectRequest(
        job=job, where=read_address(args),
        steps=tuple(args.steps),
        cuts=tuple(args.cuts),
        save=args.save,
        list=args.list,
        delete=args.delete,
    )


def select_atoms(request: SelectRequest) -> SelectAnswer:  # noqa: C901, PLR0912, PLR0915
    """A group of atoms, built step by step in command-line order (D10) from
    ORCA's 0-based numbers, saved selections, the input's QMAtoms and walks
    over the bond graph. The bonds the group would cut as a QM or xtb layer
    are checked and named (D8), with the group's formula, electron count and
    parity (D9), and a ready `orcamon focus --group` command. The exit is 0
    whatever the job's status, like `edit`."""
    flags = request
    job = flags.job
    key = named.job_key(job.state.path, job.state.stem)
    if flags.list or flags.delete is not None:
        if flags.steps:
            raise UsageError("--list and --delete take no selection steps")
        if flags.list:
            return _select_list(job, key, flags.where)
        if flags.delete is None:  # the branch above caught `--list`
            raise UsageError("--delete needs a saved selection's name")
        return _select_delete(job, key, flags.delete)
    if not flags.steps:
        raise UsageError("say what to select: --atoms, --name or --input, then the steps that change it")

    point = requested_point(job, flags.where)
    atoms = point.atoms
    pairs = bonds(atoms)
    _check_cuts(flags.cuts, atoms, pairs)
    adj = selection.adjacency(len(atoms), pairs, list(flags.cuts))
    sel = _apply_steps(flags.steps, job, atoms, adj, key)

    found = selection.cuts(atoms, adj, sel)
    bo = bondorders.for_point(job, point)
    caps = len(found)
    electrons = selection.electrons(atoms, sel, caps)
    replaced = False
    if flags.save is not None:
        try:
            replaced = named.save(key, flags.save, sel, atoms)
        except ValueError as exc:
            raise UsageError(str(exc)) from None

    doc = {
        "job": job.label,
        "point": point_doc(point),
        "atoms": sorted(sel),
        "count": len(sel),
        "formula": selection.formula(atoms, sel),
        "orca": selection.orca_ranges(sel),
        "pieces": selection.pieces(adj, sel),
        "cuts": _cuts_doc(atoms, found, bo),
        "electrons": electrons,
        "caps": caps,
        "saved": flags.save,
        "replaced": replaced,
    }

    lines = []
    count = len(sel)
    formula = selection.formula(atoms, sel)
    line = f"{count} atom{'s' if count != 1 else ''}{' ' + formula if formula else ''} · {job.label}"
    where = describe_point(point)
    if where:
        line += f" · {where}"
    lines.append(line)
    lines.append(f"{'atoms':<11}{selection.orca_ranges(sel)}")
    pieces = selection.pieces(adj, sel)
    if pieces > 1:
        lines.append(f"{'pieces':<11}{pieces}, not bonded to each other")
    if not found:
        lines.append(f"{'cuts':<11}none")
    else:
        clean = sum(1 for c in found if c.clean)
        lines.append(f"{'cuts':<11}{len(found)} bond{'s' if len(found) != 1 else ''}, {clean} clean")
        for c in found:
            if c.clean:
                continue
            reasons = ", ".join(selection.REASON_TEXT[r] for r in c.reasons)
            row = (f"{'':<11}{c.inside} {atoms[c.inside][0]}-{c.outside} "
                   f"{atoms[c.outside][0]} {c.distance:.2f} Å: {reasons}")
            value = bondorders.order(bo, c.inside, c.outside)
            if value is not None:
                row += (f", bond order {value:.2f}" if value >= 0.1
                        else ", bond order under 0.1")
            lines.append(row)
    if electrons is None:
        lines.append(f"{'electrons':<11}unknown: an element is not in the periodic table")
    else:
        lines.append(f"{'electrons':<11}{electrons} with {caps} H cap{'s' if caps != 1 else ''}: "
                     f"{'even' if electrons % 2 == 0 else 'odd'} at charge 0")
    if flags.save is not None:
        lines.append(f"{'saved':<11}{flags.save}{' (replaced)' if replaced else ''}")
    if sel:
        geometry_flags = []
        if flags.where.point is not None:
            geometry_flags += ["--point", str(flags.where.point)]
        if flags.where.step is not None:
            geometry_flags += ["--step", str(flags.where.step)]
        if flags.where.cycle is not None:
            geometry_flags += ["--cycle", str(flags.where.cycle)]
        lines.append(f"{'as focus':<11}" + shlex.join(
            ["orcamon", "focus", str(job.file), "--group", selection.cli_ranges(sel), *geometry_flags]))
    return SelectAnswer(document=doc, lines=lines)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """A group of atoms, built step by step in command-line order."""
    return _render(select_atoms(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
