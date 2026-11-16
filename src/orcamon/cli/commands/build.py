"""`orcamon build`: replace picked atoms with a fragment. Everything about
this command lives here."""
from __future__ import annotations

import argparse

import os
from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.job import Job
from ...core.report import describe_point
from ._shared import (Answer, Kind, Command, Common, Result, UsageError, draft_exit, draft_loader, orca_only, draft_target, geometry_address, job_argument, no_focus, output, read_address, read_common)
from ...core.points import Address, point_doc, requested_point

NAME = "build"
HELP = "replace picked atoms (and what lies beyond them) with a fragment: a substituent or a bridge"
EXAMPLE = "orcamon build opt/ts --at 12 30 --fragment '[*:1]CC[*:2]' --draft opt/ts_bridged"


def add_arguments(p: argparse.ArgumentParser) -> None:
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
class BuildRequest:
    """What `build` was asked for: the job, the geometry address, the picks and
    the fragment, and where the product goes."""
    job: Job
    opts: Common
    where: Address
    at: tuple[int, ...]
    fragment: str
    output: str | None
    draft: str | None
    no_focus: bool
    own_note: str | None


@dataclass(frozen=True)
class BuildAnswer(Answer):
    """`build`'s answer: the product's document and lines."""


def _render(answer: BuildAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def _read(args, job: Job) -> BuildRequest:
    return BuildRequest(
        job=job,
        opts=read_common(args),
        where=read_address(args),
        at=tuple(args.at),
        fragment=args.fragment,
        output=args.output,
        draft=args.draft,
        no_focus=args.no_focus,
        own_note=args.note,
    )


def build_fragment(request: BuildRequest) -> BuildAnswer:  # noqa: C901, PLR0912, PLR0915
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
    job = request.job
    if request.draft is not None:
        orca_only(job, "build --draft")
    if job.input is not None and job.input.multilayer:
        raise UsageError("build works on a single-layer job; set QMAtoms afterwards "
                         "with orcamon derive --qm-atoms")
    from ...build import core
    if request.own_note is not None and request.draft is None:
        raise UsageError("--note needs --draft: a new job's input carries it, "
                         "and -o writes a bare XYZ file")
    if request.output is not None and os.path.exists(request.output):
        raise UsageError(f"{request.output} exists: build never writes over a file")
    if request.draft is not None and os.path.exists(request.draft):
        raise UsageError(f"{request.draft} exists: a draft never goes into an existing directory")
    point = requested_point(job, request.where)
    if job.input is None or job.input.charge is None:
        raise UsageError("the job's charge is not known: build reads bond orders at the job's charge")
    try:
        built = core.build(point.atoms, job.input.charge, list(request.at), request.fragment)
    except core.BuildError as exc:
        raise UsageError(str(exc)) from None

    n, kept = len(built.atoms), built.kept
    elements = [atom[0] for atom in built.atoms]
    note = (f"{job.label} · {describe_point(point) or 'latest'} · build {request.fragment} "
            f"at {' '.join(map(str, request.at))}")
    lines = [
        "replaced " + ", ".join(
            f"atom {picked}" + (f" (and {removed - 1} beyond it)" if removed > 1 else "")
            for picked, removed in zip(request.at, built.removed)) + f" with {request.fragment}",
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

    doc: dict = {
        "job": job.label,
        "point": point_doc(point),
        "build": {
            "picks": list(request.at),
            "fragment": request.fragment,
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

    if request.output is not None:
        try:
            with open(request.output, "w") as f:
                f.write(draft.xyz_text(built.atoms, note))
        except OSError as exc:
            raise UsageError(f"cannot write {request.output}: {exc}") from None
        doc["build"]["output"] = str(request.output)
        head = f"wrote {request.output} ({n} atoms: {kept} kept, {n - kept} new)"
        return BuildAnswer(document=doc, lines=[head, *lines])

    if request.draft is None:  # the flag group requires one destination
        raise UsageError("no destination to write")
    try:
        written = draft.write_draft(job, built.atoms, Path(request.draft), note,
                                    whole_system=False, charge=built.charge[1],
                                    own_note=request.own_note)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if request.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, draft_loader(request.opts), focus)
    found = outcome.findings
    doc["build"]["output"] = str(written.directory)
    doc["build"]["check"] = found.document()
    doc["build"]["focus_queued"] = outcome.queued
    text = [f"wrote draft {request.draft}: {written.input.name}, {written.geometry.name} "
            f"({n} atoms: {kept} kept, {n - kept} new)", *lines]
    text += [f"warning: {warning}" for warning in written.warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return BuildAnswer(document=doc, lines=text, code=draft_exit(found))


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Replace picked atoms and what lies beyond them with a fragment."""
    return _render(build_fragment(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
