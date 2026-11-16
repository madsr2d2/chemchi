"""`orcamon displace`: displace a geometry along one normal mode. Everything
about this command lives here."""
from __future__ import annotations

import argparse

import math
import os
from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.job import Job
from ...core.report import describe_point
from ._shared import (Answer, Kind, Command, Common, Result, UsageError, draft_exit, draft_loader, job_exit, seed_hessian, draft_target, geometry_address, job_argument, no_focus, output, read_address, read_common, written_run_types)
from ...core.points import Address, point_doc, requested_point

NAME = "displace"
HELP = "displace a geometry along one of a job's normal modes and write it as XYZ"
EXAMPLE = "orcamon displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--mode", type=int, required=True, metavar="N",
                   help="the normal mode to displace along, imaginary or real: ORCA's mode "
                        "number (the one `orcamon freqs` prints)")
    p.add_argument("--direction", choices=("+", "-"), default="+",
                   help="which way along the mode to move (default: %(default)s)")
    p.add_argument("--amplitude", type=float, default=0.5, metavar="ANGSTROM",
                   help="how far the largest-moving atom travels (default: %(default)s)")
    geometry_address(p)
    p.add_argument("--keywords", metavar="LINE",
                   help="replace the draft's ! lines with this one (e.g. \"! B97-3c Opt\"); "
                        "omit to keep the source's. The written line must run an optimizer")
    p.add_argument("--inhess", metavar="JOB",
                   help="with --draft: seed the draft's optimisation from JOB's <stem>.hess "
                        "(inhess Read); replaces the input's Calc_Hess and inhess lines")
    out = p.add_mutually_exclusive_group()
    out.add_argument("-o", "--output", metavar="FILE",
                     help="write the displaced XYZ to FILE instead of stdout; "
                          "an existing file is refused")
    draft_target(out, note_on=p)
    no_focus(p)
    output(p, lines=False)


@dataclass(frozen=True)
class DisplaceRequest:
    """What `displace` was asked for: the job, the geometry address, the mode
    with its direction and amplitude, and where the result goes."""
    job: Job
    opts: Common
    where: Address
    mode: int
    direction: str
    amplitude: float
    keywords: str | None
    inhess: str | None
    output: str | None
    draft: str | None
    no_focus: bool
    own_note: str | None


@dataclass(frozen=True)
class DisplaceAnswer(Answer):
    """`displace`'s answer: the displaced geometry's document and lines."""


def _render(answer: DisplaceAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def _read(args, job: Job) -> DisplaceRequest:
    return DisplaceRequest(
        job=job,
        opts=read_common(args),
        where=read_address(args),
        mode=args.mode,
        direction=args.direction,
        amplitude=args.amplitude,
        keywords=args.keywords,
        inhess=args.inhess,
        output=args.output,
        draft=args.draft,
        no_focus=args.no_focus,
        own_note=args.note,
    )


def displace_along_mode(request: DisplaceRequest) -> DisplaceAnswer:  # noqa: C901, PLR0912, PLR0915
    """Write the geometry moved along one normal mode of the job's final
    Hessian to stdout as XYZ. The printed vector is un-weighted (`D/sqrt(m)`),
    scaled so the largest-moving atom travels `--amplitude`, and signed by
    `--direction`; a mode that fits no structure is refused.

    With `--draft DIR` a new checked job is written instead: `DIR/<stem>.inp`
    (the source's input, its geometry line pointing at the displaced
    `DIR/<stem>.xyz`) and the displaced `DIR/<stem>.xyz`, ready for
    `orcamon run`. `--keywords` replaces the `!` lines; the written line must
    run an optimizer, so a draft that only recomputes a frequency is refused
    before anything is written. `--inhess HJOB` seeds the draft's optimisation
    from HJOB's finished `<stem>.hess`: its `inhess Read`/`InHessName` lines go
    into the input's `%geom` block and its own `Calc_Hess`/`inhess` lines go;
    HJOB must have a `<stem>.hess`, and nothing is written without it.
    `--note TEXT` gives the draft its own Note, one comment line per line of
    TEXT, after its Provenance lines (D5); it is refused without `--draft`,
    which is what carries it. The draft is checked like `orcamon check` and
    shown in the person's TUI unless `--no-focus`; a check error exits 1 but
    keeps the files."""
    job = request.job
    from ...core import vibrations
    from ...core.orca_input import OPTIMIZER_RUN_TYPES

    if not math.isfinite(request.amplitude) or request.amplitude <= 0.0:
        raise UsageError(f"--amplitude must be positive, got {request.amplitude:g}")
    if request.output is not None and os.path.exists(request.output):
        raise UsageError(f"{request.output} exists: orcamon displace never overwrites a file")
    if request.inhess is not None and request.draft is None:
        raise UsageError("--inhess needs --draft: it seeds the drafted job's optimisation")
    if request.own_note is not None and request.draft is None:
        raise UsageError("--note needs --draft: a new job's input carries it, and "
                         "the XYZ apart from it carries none")

    state = job.state
    if state.frequencies is None:
        raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
    # A mode the job does not have is named before an unreachable geometry is.
    if vibrations.find_mode(state, request.mode) is None:
        raise UsageError(vibrations.no_such_mode_message(state, request.mode))
    point = requested_point(job, request.where)
    # The one resolver the four mode callers share (D1): the structure the
    # command holds -- which may not be the Hessian's, since a multilayer
    # `.out` prints only its QM block -- the job's alternates, or a refusal,
    # never a mode applied to the wrong atoms.
    resolution = vibrations.resolve_mode(job, request.mode, point.atoms)
    if isinstance(resolution, vibrations.ModeRefusal):
        raise UsageError(resolution.message)
    mode = resolution.mode
    atoms, qm_atom_indices = resolution.atoms, resolution.qm_atom_indices
    sign = 1.0 if request.direction == "+" else -1.0
    offs = vibrations.displacement(atoms, qm_atom_indices, mode, request.amplitude, sign)
    if offs is None:
        raise UsageError(f"mode {request.mode} moves nothing")
    moved = vibrations.displaced(atoms, offs, 1.0)
    comment = (f"{job.label} · {describe_point(point) or 'latest'} · "
               f"mode {mode.index} ({mode.cm1:.2f} cm-1) · "
               f"direction {request.direction} · amplitude {request.amplitude:g} Å")
    if request.draft is not None:
        if not written_run_types(request.keywords, job) & OPTIMIZER_RUN_TYPES:
            raise UsageError("a displaced job needs an optimization on the ! line "
                             "(Opt, TightOpt, OptTS, ...): pass --keywords with one")
        inhess = None
        inhess_doc = None
        if request.inhess is not None:
            inhess, inhess_doc = seed_hessian(request.opts, request.inhess)
        try:
            written = draft.write_draft(job, moved, Path(request.draft), comment,
                                        keywords=request.keywords, inhess=inhess,
                                        own_note=request.own_note)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        focus = None if request.no_focus else draft.FocusIntent()
        outcome = draft.finish_draft(written, draft_loader(request.opts), focus)
        found = outcome.findings
        doc = {
            "job": job.label,
            "point": point_doc(point),
            "mode": {"index": mode.index, "cm1": mode.cm1},
            "direction": request.direction,
            "amplitude": request.amplitude,
            "atoms": [[el, x, y, z] for el, x, y, z in moved],
            "written": str(written.geometry),
            "draft": {
                "directory": str(written.directory),
                "input": str(written.input),
                "warnings": written.warnings,
                "inhess": inhess_doc,
                "check": found.document(),
                "focus_queued": outcome.queued,
            },
        }
        text = [f"wrote draft {request.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(moved)} atoms)"]
        text += [f"warning: {w}" for w in written.warnings]
        text += found.lines()
        if outcome.queued:
            text.append(f"queued for the TUI (pid {outcome.tui_pid})")
        return DisplaceAnswer(document=doc, lines=text, code=draft_exit(found))
    if request.output is not None:
        try:
            with open(request.output, "w") as f:
                f.write(draft.xyz_text(moved, comment))
        except OSError as exc:
            raise UsageError(f"cannot write {request.output}: {exc}") from None
    doc = {
        "job": job.label,
        "point": point_doc(point),
        "mode": {"index": mode.index, "cm1": mode.cm1},
        "direction": request.direction,
        "amplitude": request.amplitude,
        "atoms": [[el, x, y, z] for el, x, y, z in moved],
        "written": request.output,
    }
    if request.output is not None:
        lines = [f"wrote {request.output} ({len(moved)} atoms)"]
    else:
        lines = draft.xyz_text(moved, comment).splitlines()
    return DisplaceAnswer(document=doc, lines=lines, code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    """Write the geometry moved along one normal mode of the job's final
    Hessian."""
    return _render(displace_along_mode(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
