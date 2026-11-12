"""`orcamon build`: replace picked atoms with a fragment. Everything about
this command lives here."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.report import describe_point
from ..constants import EXIT_OK
from ._shared import (Kind, Command, Common, Result, UsageError, draft_exit, draft_loader, orca_only, draft_target, geometry_address, job_argument, no_focus, output, read_address, read_common)
from ...core.points import Address, point_doc, requested_point

NAME = "build"
HELP = "replace picked atoms (and what lies beyond them) with a fragment: a substituent or a bridge"
EXAMPLE = "orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged"


def add_arguments(p) -> None:
    job_argument(p)
    p.add_argument("--at", nargs="+", type=int, required=True, metavar="ATOM",
                   help="one or two atoms to replace, ORCA's 0-based numbers")
    p.add_argument("--fragment", required=True, metavar="SMILES",
                   help="the fragment, with [*:1] (and [*:2]) where it bonds")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("-o", "--output", metavar="FILE",
                     help="the XYZ file to write; an existing file is refused")
    draft_target(out, note_on=p)
    no_focus(p)
    geometry_address(p)
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `build`'s command line asks for, as plain values."""
    opts: Common
    where: Address
    at: tuple[int, ...]
    fragment: str
    output: str | None
    draft: str | None
    no_focus: bool
    own_note: str | None


def _read(args) -> _Flags:
    return _Flags(
        opts=read_common(args),
        where=read_address(args),
        at=tuple(args.at),
        fragment=args.fragment,
        output=args.output,
        draft=args.draft,
        no_focus=args.no_focus,
        own_note=args.note,
    )


def handler(args, job) -> Result:  # noqa: C901, PLR0912, PLR0915
    """Replace picked atoms and what lies beyond them with a fragment (D4):
    one pick substitutes, two bridge, and the product is written as a checked
    draft job shown in the person's TUI, or as an XYZ with `-o` (D7). Bond
    orders are read from the job's geometry at the job's charge, so an
    unknown charge is refused (D6), as is a multilayer source, whose QMAtoms
    are set afterwards (D8). `--note TEXT` gives the draft its own Note,
    written one comment line per line of TEXT after its Provenance lines
    (D5); it is refused with `-o`, which writes no input. RDKit is an optional
    extra (D3): the build package is imported here and its absence is a usage
    error."""
    flags = _read(args)

    if flags.draft is not None:
        orca_only(job, "build --draft")
    if job.input is not None and job.input.multilayer:
        raise UsageError("build works on a single-layer job; set QMAtoms afterwards "
                         "with orcamon derive --qm-atoms")
    try:
        from ...build import core
    except ImportError:
        raise UsageError("orcamon build needs RDKit: pip install 'orcamon[build]'") from None
    if flags.own_note is not None and flags.draft is None:
        raise UsageError("--note needs --draft: a new job's input carries it, "
                         "and -o writes a bare XYZ file")
    if flags.output is not None and os.path.exists(flags.output):
        raise UsageError(f"{flags.output} exists: build never writes over a file")
    if flags.draft is not None and os.path.exists(flags.draft):
        raise UsageError(f"{flags.draft} exists: a draft never goes into an existing directory")
    point = requested_point(job, flags.where)
    if job.input is None or job.input.charge is None:
        raise UsageError("the job's charge is not known: build reads bond orders at the job's charge")
    try:
        built = core.build(point.atoms, job.input.charge, list(flags.at), flags.fragment)
    except core.BuildError as exc:
        raise UsageError(str(exc)) from None

    n, kept = len(built.atoms), built.kept
    elements = [atom[0] for atom in built.atoms]
    note = (f"{job.label} · {describe_point(point) or 'latest'} · build {flags.fragment} "
            f"at {' '.join(map(str, flags.at))}")
    lines = [
        "replaced " + ", ".join(
            f"atom {picked}" + (f" (and {removed - 1} beyond it)" if removed > 1 else "")
            for picked, removed in zip(flags.at, built.removed)) + f" with {flags.fragment}",
        f"formula {built.formula[0]} -> {built.formula[1]}, "
        f"charge {built.charge[0]} -> {built.charge[1]}",
        "new bonds " + ", ".join(f"{a}-{b} {elements[a]}-{elements[b]} {distance:.2f} Å"
                                 for a, b, distance in built.new_bonds),
    ]
    if built.fit is not None:
        lines.append(f"fit onto the sites {built.fit:.2f} Å")
    distance, first, second = built.contact
    lines.append(f"closest new contact {distance:.2f} Å "
                 f"({elements[first]}{first}-{elements[second]}{second})")
    if distance < 1.5:
        lines.append("warning: a new atom is closer than 1.5 Å to another")
    lines.append(f"kept atoms 0-{kept - 1} keep their order; new atoms {kept}-{n - 1}")

    doc = {
        "job": job.label,
        "point": point_doc(point),
        "build": {
            "picks": list(flags.at),
            "fragment": flags.fragment,
            "atoms": n,
            "kept": kept,
            "kept_atoms": list(built.kept_atoms),
            "new": [kept, n - 1],
            "removed": list(built.removed),
            "formula": [built.formula[0], built.formula[1]],
            "charge": [built.charge[0], built.charge[1]],
            "new_bonds": [{"atoms": [a, b], "distance": round(d, 3)}
                          for a, b, d in built.new_bonds],
            "fit": None if built.fit is None else round(built.fit, 3),
            "contact": {"atoms": [first, second], "distance": round(distance, 3)},
            "output": None,
            "check": None,
            "focus_queued": False,
        },
    }

    if flags.output is not None:
        try:
            with open(flags.output, "w") as f:
                f.write(draft.xyz_text(built.atoms, note))
        except OSError as exc:
            raise UsageError(f"cannot write {flags.output}: {exc}") from None
        doc["build"]["output"] = str(flags.output)
        head = f"wrote {flags.output} ({n} atoms: {kept} kept, {n - kept} new)"
        return Result(doc=doc, lines=[head, *lines], code=EXIT_OK, kind=Kind.UNCAPPED)

    try:
        written = draft.write_draft(job, built.atoms, Path(flags.draft), note,
                                    whole_system=False, charge=built.charge[1],
                                    own_note=flags.own_note)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if flags.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, draft_loader(flags.opts), focus)
    found = outcome.findings
    doc["build"]["output"] = str(written.directory)
    doc["build"]["check"] = found.document()
    doc["build"]["focus_queued"] = outcome.queued
    text = [f"wrote draft {flags.draft}: {written.input.name}, {written.geometry.name} "
            f"({n} atoms: {kept} kept, {n - kept} new)", *lines]
    text += [f"warning: {warning}" for warning in written.warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return Result(doc=doc, lines=text, code=draft_exit(found), kind=Kind.UNCAPPED)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
