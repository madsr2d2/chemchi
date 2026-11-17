"""`chemchi edit`: write a changed copy of a geometry. Everything about this
command lives here.

Its handler is three steps in order: `_read` turns the flags into an
`EditRequest`, `edit_geometry` answers it -- `_apply` does the edit, `_finish`
writes the chosen destination (a file, a draft or a replaced seed) -- and
`_render` builds the `Result`."""
from __future__ import annotations

import argparse

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...core import draft, edit, selection
from ...core.geometry import check_in_range
from ...core.geometry import FileGeometry
from ...core.job import Job
from ...core.parser import GeometryPoint
from ...core.report import describe_point
from ..constants import EXIT_USAGE
from ._shared import (Answer, Kind, Command, Result, UsageError, draft_exit, draft_loader, orca_only, refuse_if_running, rerun_hint, confirm, draft_target, geometry_address, job_argument, no_focus, output, read_address, read_common, replace_target)
from ...core.points import point_doc, requested_point

NAME = "edit"
HELP = ("write a changed copy of a geometry: rotate a bond, set a distance, an angle "
        "or a dihedral, or move a group")
EXAMPLE = "chemchi edit opt/ts --rotate-bond 12 15 60 -o rotated.xyz"

def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--rotate-bond", nargs=3, metavar=("I", "J", "DEG"),
                      help="turn the bond I-J: every dihedral across it grows by DEG degrees")
    what.add_argument("--set-dihedral", nargs=5, metavar=("A", "B", "C", "D", "DEG"),
                      help="turn the bond B-C until the dihedral A-B-C-D is DEG degrees")
    what.add_argument("--set-angle", nargs=4, metavar=("A", "B", "C", "DEG"),
                      help="turn one arm of the angle A-B-C about the vertex B until the angle is DEG degrees")
    what.add_argument("--set-distance", nargs=3, metavar=("I", "J", "ANGSTROM"),
                      help="move one side along I-J until they are ANGSTROM apart")
    what.add_argument("--move-group", metavar="SPEC",
                      help="move these atoms as one rigid body: ORCA's 0-based numbers and "
                           "inclusive ranges, e.g. 12:30")
    p.add_argument("--away-from", metavar="SPEC",
                   help="with --move-group: the atoms whose centre the group moves away from "
                        "(a group, or one atom)")
    p.add_argument("--by", type=float, metavar="ANGSTROM",
                   help="with --move-group: how far to move; negative moves toward")
    p.add_argument("--until-clear", type=float, metavar="ANGSTROM",
                   help="with --move-group: move until no atom of the group is closer than "
                        "this to the rest")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    # `--replace` before `--draft`: the group has to stay contiguous in the
    # parser's action list for argparse to render it as one exclusive group,
    # and `--note` -- which `draft_target` adds to the parser, not the group --
    # follows both.
    replace_target(out)
    draft_target(out, note_on=p)
    no_focus(p)
    confirm(p)
    p.add_argument("--move", type=int, metavar="ATOM",
                   help="move the side of this atom: one of the edited bond's, "
                        "or an angle's outer atom (default: the smaller side)")
    p.add_argument("--allow-new-bonds", action="store_true",
                   help="write the file even when the edit makes a new bond")
    geometry_address(p)
    output(p, lines=False)


@dataclass
class EditRequest:
    """`edit`: the job, the geometry and the edit asked for, and where the
    result goes."""
    job: Job
    loader: Callable[[str], Job]
    point: GeometryPoint | FileGeometry
    n: int
    kind: str
    edit_atoms: list
    value: float | None
    group: list
    reference: list
    move: int | None
    by: float | None
    until_clear: float | None
    allow_new_bonds: bool
    draft: str | None
    replace: bool
    no_focus: bool
    yes: bool
    output: str | None
    own_note: str | None


@dataclass(frozen=True)
class EditAnswer(Answer):
    """`edit`'s answer: the edit's document and lines, and the exit code; the
    refusal of a new bond prints capped, the written results whole."""
    error: str | None = None
    uncapped: bool = True


@dataclass
class _Edited:
    result: edit.EditResult | edit.GroupMove
    lines: list
    doc: dict
    action: str


def _read(args, job) -> EditRequest:  # noqa: C901, PLR0912, PLR0915
    """Step one: read and validate the flags into plain values."""
    if args.draft is not None or args.replace:
        orca_only(job, "edit")
    if args.note is not None and args.draft is None:
        raise UsageError("--note needs --draft: a new job's input carries it "
                         "(a replaced seed keeps its own Note)")
    if args.draft is not None and os.path.exists(args.draft):
        raise UsageError(f"{args.draft} exists: a draft never goes into an existing directory")
    if args.output is not None and os.path.exists(args.output):
        raise UsageError(f"{args.output} exists: chemchi edit never overwrites a file")
    point = requested_point(job, read_address(args))
    n = len(point.atoms)

    def number(text, cast):
        try:
            return cast(text)
        except ValueError:
            raise UsageError(f"not a number: {text!r}") from None

    if args.move_group is None and (
            args.away_from is not None or args.by is not None or args.until_clear is not None):
        raise UsageError("--away-from, --by and --until-clear go with --move-group")

    group: list = []
    reference: list = []
    value: float | None = None
    if args.move_group is not None:
        if args.away_from is None:
            raise UsageError("--move-group needs --away-from")
        if args.by is not None and args.until_clear is not None:
            raise UsageError("--by and --until-clear cannot be combined: give one")
        if (args.by is None) == (args.until_clear is None):
            raise UsageError("--move-group needs --by or --until-clear")
        if args.move is not None:
            raise UsageError("--move does not apply to --move-group")
        try:
            group = sorted(selection.parse_ranges(args.move_group, n))
            reference = sorted(selection.parse_ranges(args.away_from, n))
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        kind, edit_atoms = "move-group", group
    elif args.rotate_bond is not None:
        i, j = number(args.rotate_bond[0], int), number(args.rotate_bond[1], int)
        value = number(args.rotate_bond[2], float)
        kind, edit_atoms = "rotate-bond", [i, j]
    elif args.set_dihedral is not None:
        a, b, c, d = (number(text, int) for text in args.set_dihedral[:4])
        value = number(args.set_dihedral[4], float)
        kind, edit_atoms = "set-dihedral", [a, b, c, d]
    elif args.set_angle is not None:
        a, b, c = (number(text, int) for text in args.set_angle[:3])
        value = number(args.set_angle[3], float)
        kind, edit_atoms = "set-angle", [a, b, c]
    else:
        i, j = number(args.set_distance[0], int), number(args.set_distance[1], int)
        value = number(args.set_distance[2], float)
        kind, edit_atoms = "set-distance", [i, j]

    try:
        check_in_range(edit_atoms, n)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    return EditRequest(job=job, loader=draft_loader(read_common(args)), point=point, n=n, kind=kind, edit_atoms=edit_atoms, value=value,
                        group=group, reference=reference, move=args.move, by=args.by,
                        until_clear=args.until_clear, allow_new_bonds=args.allow_new_bonds,
                        draft=args.draft, replace=args.replace, no_focus=args.no_focus,
                        yes=args.yes, output=args.output, own_note=args.note)


def _edit_result(req: EditRequest, kind: str) -> edit.EditResult | edit.GroupMove:
    """The edit itself: one setter with its value, or the group move. A value
    the flags did not give is a setter's usage error."""
    if kind == "move-group":
        value = 0.0  # no setter value: the move's distance is `req.by`
    elif req.value is None:  # `_read` gives every setter a value
        raise UsageError("no value to set")
    else:
        value = req.value
    atoms = req.point.atoms
    try:
        if kind == "rotate-bond":
            return edit.rotate_bond(atoms, req.edit_atoms[0], req.edit_atoms[1],
                                    value, move=req.move)
        if kind == "set-dihedral":
            return edit.set_dihedral(atoms, req.edit_atoms[0], req.edit_atoms[1],
                                     req.edit_atoms[2], req.edit_atoms[3], value,
                                     move=req.move)
        if kind == "set-angle":
            return edit.set_angle(atoms, req.edit_atoms[0], req.edit_atoms[1],
                                  req.edit_atoms[2], value, move=req.move)
        if kind == "move-group":
            return edit.move_group(atoms, req.group, req.reference,
                                   distance=req.by, until_clear=req.until_clear)
        return edit.set_distance(atoms, req.edit_atoms[0], req.edit_atoms[1],
                                 value, move=req.move)
    except ValueError as exc:  # edit.EditError is one: the edit cannot be made
        raise UsageError(str(exc)) from None


def _apply(req: EditRequest) -> _Edited:  # noqa: PLR0912
    """Step two: make the edit and build its document and its text lines."""
    job, point, n, kind = req.job, req.point, req.n, req.kind
    result = _edit_result(req, kind)

    # The QM/environment split is only meaningful when the printed geometry
    # holds both layers; a QM-only block or no layering at all has no split.
    qm = job.state.orca.qm_atom_indices
    if not (qm and 0 < len(qm) < n):
        qm = None
    moved_qm: int | None
    moved_environment: int | None
    if qm is not None:
        moved_qm = sum(1 for atom in result.moved if atom in qm)
        moved_environment = len(result.moved) - moved_qm
        split = f" ({moved_qm} QM, {moved_environment} environment)"
    else:
        moved_qm = moved_environment = None
        split = ""

    if kind == "rotate-bond":
        action = f"rotate bond {req.edit_atoms[0]}-{req.edit_atoms[1]} by {req.value:+.1f}°"
    elif isinstance(result, edit.GroupMove):
        action = edit.move_text(req.group, req.reference, result)
    else:
        action = edit.set_text(req.edit_atoms, result)

    def contact(a, b, distance):
        return f"{a} {point.atoms[a][0]}-{b} {point.atoms[b][0]} {distance:.3f} Å"

    closest_line = ("closest new contact: "
                    + (contact(result.closest[1], result.closest[2], result.closest[0])
                       if result.closest else "none"))
    if isinstance(result, edit.GroupMove):
        ux, uy, uz = result.direction
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms{split}, "
            f"along ({ux:.3f}, {uy:.3f}, {uz:.3f})",
            closest_line,
        ]
    else:
        if result.fixed_side is None:  # an angle whose fixed arm is in a ring
            other = f"the {result.fixed} side is in a ring and cannot move"
        else:
            other = f"--move {result.fixed} moves the other {result.fixed_side}"
        lines = [
            action,
            f"moved {len(result.moved)} of {n} atoms, the {result.mover} side{split}; {other}",
            closest_line,
        ]
    lines += [f"new bond: {contact(a, b, distance)}" for a, b, distance in result.new_bonds]
    if isinstance(result, edit.GroupMove) and result.passed:
        lines.append(f"on the way it passes closer than {req.until_clear:.2f} Å to: "
                     + ", ".join(f"{b} {point.atoms[b][0]}" for b in result.passed))

    edit_doc: dict
    if isinstance(result, edit.GroupMove):
        edit_doc = {
            "kind": kind,
            "atoms": sorted(req.group),
            "value": round(result.distance, 4),
            "away_from": sorted(req.reference),
            "until_clear": req.until_clear or None,
            "direction": [round(component, 4) for component in result.direction],
            "passed": result.passed,
        }
    else:
        edit_doc = {"kind": kind, "atoms": req.edit_atoms, "value": req.value}

    doc = {
        "job": job.label,
        "point": point_doc(point),
        "edit": edit_doc,
        "before": None if result.before is None else round(result.before, 4),
        "after": None if result.after is None else round(result.after, 4),
        "moved": result.moved,
        "moved_qm": moved_qm or None,
        "moved_environment": moved_environment or None,
        "fixed_side": result.fixed_side,
        "closest": None if result.closest is None else {
            "atoms": [result.closest[1], result.closest[2]],
            "elements": [point.atoms[result.closest[1]][0], point.atoms[result.closest[2]][0]],
            "distance": round(result.closest[0], 4),
        },
        "new_bonds": [{"atoms": [a, b], "elements": [point.atoms[a][0], point.atoms[b][0]],
                       "distance": round(distance, 4)} for a, b, distance in result.new_bonds],
        "written": None,
        "draft": None,
    }
    return _Edited(result=result, lines=lines, doc=doc, action=action)


def _finish(req: EditRequest, outcome: _Edited) -> EditAnswer:  # noqa: C901
    """Step three: write the destination the flags chose and build the answer."""
    job, loader = req.job, req.loader
    result, doc, lines = outcome.result, outcome.doc, outcome.lines
    n, point, kind, action = req.n, req.point, req.kind, outcome.action
    new = len(result.new_bonds)
    if new and not req.allow_new_bonds:
        return EditAnswer(document=doc, lines=lines, code=EXIT_USAGE, uncapped=False,
                          error=f"refused: the edit makes {new} new bond{'s' if new != 1 else ''}; "
                                "nothing written (--allow-new-bonds writes it anyway)")

    comment = f"{job.label} · {describe_point(point) or 'latest'} · {action}"
    if req.replace:
        if not req.yes:
            raise UsageError("--replace overwrites the seed; pass --yes only after "
                             "the person agreed")
        refuse_if_running(job, "--replace rewrites")
        try:
            written = draft.write_replace(job, result.atoms, comment)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        # A replaced seed queues nothing today, and that stays (D5).
        finish = draft.finish_draft(written, loader, None)
        found = finish.findings
        out_path = job.out_path
        has_out = out_path is not None and out_path.exists()
        doc["replace"] = {
            "input": str(written.input),
            "geometry": None if written.geometry is None else str(written.geometry),
            "backups": [str(b) for b in written.backups],
            "warnings": written.warnings,
            "check": found.document(),
            "next": rerun_hint(job) if has_out else None,
        }
        text = [f"replaced {job.inp_path.name} "
                f"(backup {written.backups[0].name}); {n} atoms"]
        text += [f"warning: {w}" for w in written.warnings]
        text += found.lines()
        if has_out and out_path is not None:
            text.append(
                f"the old {out_path.name} still describes the previous run: "
                f"{rerun_hint(job)} keeps it as {job.state.stem}.out.N "
                f"and starts this one")
        return EditAnswer(document=doc, lines=text, code=draft_exit(found))
    if req.draft is not None:
        try:
            made = draft.write_draft(job, result.atoms, Path(req.draft), comment,
                                     own_note=req.own_note)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        focus = None
        if not req.no_focus:
            focus = (draft.FocusIntent(group=tuple(sorted(req.group))) if kind == "move-group"
                     else draft.FocusIntent(atoms=tuple(req.edit_atoms)))
        finish = draft.finish_draft(made, loader, focus)
        found = finish.findings
        doc["written"] = str(made.geometry)
        doc["draft"] = {
            "directory": str(made.directory),
            "input": str(made.input),
            "warnings": made.warnings,
            "check": found.document(),
            "focus_queued": finish.queued,
        }
        text = [*lines,
                f"wrote draft {req.draft}: {made.input.name}, "
                f"{made.geometry.name} ({n} atoms)"]
        text += [f"warning: {w}" for w in made.warnings]
        text += found.lines()
        if finish.queued:
            text.append(f"queued for the TUI (pid {finish.tui_pid})")
        return EditAnswer(document=doc, lines=text, code=draft_exit(found))

    if req.output is None:  # the flag group requires one destination
        raise UsageError("no destination to write")
    try:
        with open(req.output, "w") as f:
            f.write(draft.xyz_text(result.atoms, comment))
    except OSError as exc:
        raise UsageError(f"cannot write {req.output}: {exc}") from None
    doc["written"] = req.output
    return EditAnswer(document=doc, lines=[*lines, f"wrote {req.output} ({n} atoms)"])


def edit_geometry(request: EditRequest) -> EditAnswer:
    """Make the edit and write the destination the flags chose."""
    return _finish(request, _apply(request))


def _render(answer: EditAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error,
                  kind=Kind.UNCAPPED if answer.uncapped else Kind.CAPPED)


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Write a checked copy of a job's geometry with one side of a bond turned
    or slid, and never in place unless `--replace` asks (D1, D5, D15): the
    source geometry is chosen as `geom` chooses it, the output is a NEW file,
    and an edit that is impossible or that would make a new bond is refused
    rather than written. With `--draft DIR` the new input and geometry go into
    a NEW job directory instead, checked like `chemchi check` and shown in the
    person's TUI; a check error exits 1 but keeps the files (D5). With
    `--replace` (D15) the source job's own seed is overwritten instead, after
    `--yes`, keeping the old input and geometry as `.bak`. The exit code is 0
    whatever the job's status: the file, not the job, is the result."""
    return _render(edit_geometry(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
