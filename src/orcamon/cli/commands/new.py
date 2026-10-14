"""`orcamon new`: write a new job from a structure file. Everything about
this command lives here."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.geometry import read_molfile, read_xyz
from ..constants import EXIT_USAGE
from ._shared import (
    Command, Common, NEW_DIR_HELP, Result, _draft_exit, _draft_loader, draft_target, no_focus,
    output, read_common,
)

NAME = "new"
HELP = "write a new job from a structure file (.xyz, .mol, .sdf), checked and not run"
EXAMPLE = "orcamon new mol.xyz --charge 0 --mult 1 --draft mol"


def add_arguments(p) -> None:
    p.add_argument("file", metavar="FILE",
                   help="a structure file: an .xyz, or a V2000 .mol/.sdf (its first record)")
    p.add_argument("--charge", type=int, required=True, metavar="C",
                   help="the system's total charge (required: orcamon does not guess it)")
    p.add_argument("--mult", type=int, required=True, metavar="M",
                   help="the multiplicity (required: orcamon does not guess it)")
    draft_target(p, required=True, help_=NEW_DIR_HELP)
    p.add_argument("--keywords", metavar="LINE", default="! XTB Opt",
                   help='the input\'s keywords line (default: "%(default)s")')
    p.add_argument("--stem", metavar="STEM", default="job",
                   help="the files' stem (default: %(default)s)")
    no_focus(p, help_="do not show the new job in the person's TUI")
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `new`'s command line asks for, as plain values."""
    opts: Common
    file: str
    draft: str
    keywords: str
    charge: int
    mult: int
    stem: str
    no_focus: bool
    own_note: str | None


def _read(args) -> _Flags:
    return _Flags(
        opts=read_common(args),
        file=args.file,
        draft=args.draft,
        keywords=args.keywords,
        charge=args.charge,
        mult=args.mult,
        stem=args.stem,
        no_focus=args.no_focus,
        own_note=args.note,
    )


def handler(args) -> Result:
    """Write a NEW checked, not-run job from a structure file (D9): an
    `.xyz`, `.mol` or `.sdf` (V2000, its first record) becomes `<stem>.xyz`
    plus `<stem>.inp` with the keywords line given. Charge and multiplicity
    are required -- orcamon does not guess them -- and the new job is checked
    like `orcamon check` and shown in the person's TUI unless --no-focus.
    `--note TEXT` gives the new job its own Note, one comment line per line of
    TEXT, after its own Provenance line (D5)."""
    flags = _read(args)

    suffix = Path(flags.file).suffix.lower()
    if suffix not in (".xyz", ".mol", ".sdf"):
        return Result(code=EXIT_USAGE, error=f"{flags.file}: orcamon new reads .xyz, .mol and .sdf files")
    source = Path(flags.file)
    atoms = read_xyz(source) if suffix == ".xyz" else read_molfile(source)
    if not atoms:
        return Result(code=EXIT_USAGE, error=f"no atoms in {flags.file}")
    try:
        written = draft.write_new(atoms, Path(flags.draft), str(flags.file),
                                  flags.keywords, flags.charge, flags.mult, flags.stem,
                                  own_note=flags.own_note)
    except draft.DraftError as exc:
        return Result(code=EXIT_USAGE, error=str(exc))
    focus = None if flags.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(flags.opts), focus)
    found = outcome.findings
    doc = {
        "source": str(flags.file),
        "draft": {
            "directory": str(written.directory),
            "input": str(written.input),
            "geometry": str(written.geometry),
            "atoms": len(atoms),
            "check": found.document(),
            "focus_queued": outcome.queued,
        },
    }
    text = [f"wrote job {flags.draft}: {written.input.name}, "
            f"{written.geometry.name} ({len(atoms)} atoms)"]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return Result(doc=doc, lines=text, code=_draft_exit(found), capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
