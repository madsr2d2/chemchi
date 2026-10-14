"""`orcamon displace`: displace a geometry along one normal mode. Everything
about this command lives here."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.report import describe_point
from ._shared import (
    Address, Command, Common, Result, UsageError, _draft_exit, _draft_loader, _job_exit,
    _point_doc, _requested_point, _seed_hessian, draft_target, geometry_address, job_argument,
    no_focus, output, read_address, read_common, written_run_types,
)

NAME = "displace"
HELP = "displace a geometry along one of a job's normal modes and write it as XYZ"
EXAMPLE = "orcamon displace opt/ts --mode 6 --direction - --amplitude 0.5 > react.xyz"


def add_arguments(p) -> None:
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
    draft_target(out, help_="write a new job instead: DIR/<stem>.inp and DIR/<stem>.xyz from "
                            "the displaced geometry; check it and show it in the TUI",
                 note_on=p)
    no_focus(p)
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `displace`'s command line asks for, as plain values."""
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


def _read(args) -> _Flags:
    return _Flags(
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


def handler(args, job) -> Result:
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
    flags = _read(args)

    from ...core import vibrations
    from ...core.orca_input import OPTIMIZER_RUN_TYPES

    if not math.isfinite(flags.amplitude) or flags.amplitude <= 0.0:
        raise UsageError(f"--amplitude must be positive, got {flags.amplitude:g}")
    if flags.output is not None and os.path.exists(flags.output):
        raise UsageError(f"{flags.output} exists: orcamon displace never overwrites a file")
    if flags.inhess is not None and flags.draft is None:
        raise UsageError("--inhess needs --draft: it seeds the drafted job's optimisation")
    if flags.own_note is not None and flags.draft is None:
        raise UsageError("--note needs --draft: a new job's input carries it, and "
                         "the XYZ apart from it carries none")

    state = job.state
    if state.frequencies is None:
        raise UsageError("this job has no frequency block (no Freq or NumFreq step)")
    # A mode the job does not have is named before an unreachable geometry is.
    if vibrations.find_mode(state, flags.mode) is None:
        raise UsageError(vibrations.no_such_mode_message(state, flags.mode))
    point = _requested_point(job, flags.where)
    # The one resolver the four mode callers share (D1): the structure the
    # command holds -- which may not be the Hessian's, since a multilayer
    # `.out` prints only its QM block -- the job's alternates, or a refusal,
    # never a mode applied to the wrong atoms.
    resolution = vibrations.resolve_mode(job, flags.mode, point.atoms)
    if isinstance(resolution, vibrations.ModeRefusal):
        raise UsageError(resolution.message)
    mode = resolution.mode
    atoms, qm_atom_indices = resolution.atoms, resolution.qm_atom_indices
    sign = 1.0 if flags.direction == "+" else -1.0
    offs = vibrations.displacement(atoms, qm_atom_indices, mode, flags.amplitude, sign)
    if offs is None:
        raise UsageError(f"mode {flags.mode} moves nothing")
    moved = vibrations.displaced(atoms, offs, 1.0)
    comment = (f"{job.label} · {describe_point(point) or 'latest'} · "
               f"mode {mode.index} ({mode.cm1:.2f} cm-1) · "
               f"direction {flags.direction} · amplitude {flags.amplitude:g} Å")
    if flags.draft is not None:
        if not written_run_types(flags.keywords, job) & OPTIMIZER_RUN_TYPES:
            raise UsageError("a displaced job needs an optimization on the ! line "
                             "(Opt, TightOpt, OptTS, ...): pass --keywords with one")
        inhess = None
        inhess_doc = None
        if flags.inhess is not None:
            inhess, inhess_doc = _seed_hessian(flags.opts, flags.inhess)
        try:
            written = draft.write_draft(job, moved, Path(flags.draft), comment,
                                        keywords=flags.keywords, inhess=inhess,
                                        own_note=flags.own_note)
        except draft.DraftError as exc:
            raise UsageError(str(exc)) from None
        focus = None if flags.no_focus else draft.FocusIntent()
        outcome = draft.finish_draft(written, _draft_loader(flags.opts), focus)
        found = outcome.findings
        doc = {
            "job": job.label,
            "point": _point_doc(point),
            "mode": {"index": mode.index, "cm1": mode.cm1},
            "direction": flags.direction,
            "amplitude": flags.amplitude,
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
        text = [f"wrote draft {flags.draft}: {written.input.name}, "
                f"{written.geometry.name} ({len(moved)} atoms)"]
        text += [f"warning: {w}" for w in written.warnings]
        text += found.lines()
        if outcome.queued:
            text.append(f"queued for the TUI (pid {outcome.tui_pid})")
        return Result(doc=doc, lines=text, code=_draft_exit(found), capped=False)
    if flags.output is not None:
        try:
            with open(flags.output, "w") as f:
                f.write(draft.xyz_text(moved, comment))
        except OSError as exc:
            raise UsageError(f"cannot write {flags.output}: {exc}") from None
    doc = {
        "job": job.label,
        "point": _point_doc(point),
        "mode": {"index": mode.index, "cm1": mode.cm1},
        "direction": flags.direction,
        "amplitude": flags.amplitude,
        "atoms": [[el, x, y, z] for el, x, y, z in moved],
        "written": flags.output,
    }
    if flags.output is not None:
        lines = [f"wrote {flags.output} ({len(moved)} atoms)"]
    else:
        lines = draft.xyz_text(moved, comment).splitlines()
    return Result(doc=doc, lines=lines, code=_job_exit(job), capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True,
                  remote_refused=True)
