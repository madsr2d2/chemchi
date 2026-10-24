"""`orcamon new`: write a new job from a structure file or a SMILES. Everything
about this command lives here."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...build import BuildError
from ...core import draft
from ...core.geometry import read_structure, structure_suffix
from ..constants import EXIT_USAGE
from ._shared import (
    Command, Common, NEW_DIR_HELP, Result, _draft_exit, _draft_loader, draft_target, no_focus,
    output, read_common,
)

NAME = "new"
HELP = ("write a new job from a structure file or a SMILES, checked and not run")
EXAMPLE = "orcamon new mol.xyz --charge 0 --mult 1 --draft mol"

# The usage error argparse wrote while --charge and --mult were required of
# every source. With a SMILES they are read from it, so the handler makes the
# same refusal for the source that still needs them.
def _missing_charge_or_mult(flags: _Flags) -> str | None:
    """The wording argparse used, naming only the flags FILE still needs."""
    missing = [name for name, value in (("--charge", flags.charge), ("--mult", flags.mult))
               if value is None]
    if not missing:
        return None
    return "the following arguments are required: " + ", ".join(missing)


def add_arguments(p) -> None:
    p.add_argument("file", nargs="?", metavar="FILE",
                   help="a structure file: an .xyz, or a V2000 .mol/.sdf (its first record)")
    p.add_argument("--smiles", metavar="SMILES",
                   help="build the job from this SMILES instead of FILE: the charge and "
                        "multiplicity are read from it (needs the build extra)")
    p.add_argument("--charge", type=int, metavar="C",
                   help="the system's total charge (required with FILE, which orcamon does "
                        "not guess; read from the SMILES with --smiles)")
    p.add_argument("--mult", type=int, metavar="M",
                   help="the multiplicity (required with FILE; read from the SMILES with "
                        "--smiles)")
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
    file: str | None
    smiles: str | None
    draft: str
    keywords: str
    charge: int | None
    mult: int | None
    stem: str
    no_focus: bool
    own_note: str | None


def _read(args) -> _Flags:
    return _Flags(
        opts=read_common(args),
        file=args.file,
        smiles=args.smiles,
        draft=args.draft,
        keywords=args.keywords,
        charge=args.charge,
        mult=args.mult,
        stem=args.stem,
        no_focus=args.no_focus,
        own_note=args.note,
    )


def _write(flags: _Flags, atoms, source: str, charge: int, mult: int):
    """Write and check the job both routes make: `<stem>.xyz` and `<stem>.inp`
    with the keywords line, the charge and the multiplicity given, `source`
    on the Provenance line (what the SMILES route adds to it is its own), and
    the draft shown in the person's TUI unless --no-focus. Returns the result
    and what was written, or the refusal and None."""
    try:
        written = draft.write_new(atoms, Path(flags.draft), source,
                                  flags.keywords, charge, mult, flags.stem,
                                  own_note=flags.own_note)
    except draft.DraftError as exc:
        return Result(code=EXIT_USAGE, error=str(exc)), None
    focus = None if flags.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(flags.opts), focus)
    found = outcome.findings
    doc = {
        "source": source,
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
    return Result(doc=doc, lines=text, code=_draft_exit(found), capped=False), written


def _from_smiles(flags: _Flags) -> Result:
    """The SMILES route: RDKit lives in `build/`, imported only here and only
    when `--smiles` is given, so the CLI stays standard-library-only at module
    level. Its absence is a usage error naming the extra. The charge, the
    multiplicity and the geometry come from the SMILES; what it cannot state
    is refused before a directory exists."""
    try:
        from ...build import smiles as source
    except ImportError:
        return Result(code=EXIT_USAGE,
                      error="orcamon new --smiles needs RDKit: pip install 'orcamon[build]'")
    try:
        made = source.prepare(flags.smiles, flags.charge, flags.mult)
    except BuildError as exc:
        return Result(code=EXIT_USAGE, error=str(exc))
    result, written = _write(flags, made.atoms, made.provenance(), made.charge, made.mult)
    if written is None:
        return result
    result.doc["source"] = "smiles"
    result.doc["molecule"] = made.document()
    lines = [result.lines[0],
             f"molecule {made.formula}, charge {made.charge}, multiplicity {made.mult}, "
             f"{made.force_field}"]
    lines += [f"warning: {warning}" for warning in made.warnings]
    if made.tautomer is not None:
        lines.append(f"tautomer RDKit's canonical tautomer is {made.tautomer}")
    result.lines = lines + result.lines[1:]
    return result


def handler(args) -> Result:
    """Write a NEW checked, not-run job (D9) from a structure file -- an
    `.xyz`, `.mol` or `.sdf` (V2000, its first record) -- or from a SMILES.
    `<stem>.xyz` plus `<stem>.inp` carry the keywords line given. With FILE,
    the charge and the multiplicity are required -- orcamon does not guess
    them -- and with `--smiles` they are read from the SMILES: a `--charge`
    that disagrees is refused, a `--mult` that disagrees is used with a
    warning. The new job is checked like `orcamon check` and shown in the
    person's TUI unless --no-focus. `--note TEXT` gives the new job its own
    Note, one comment line per line of TEXT, after its own Provenance line
    (D5)."""
    flags = _read(args)

    if flags.file is not None and flags.smiles is not None:
        return Result(code=EXIT_USAGE, error="FILE and --smiles are mutually exclusive")
    if flags.smiles is not None:
        return _from_smiles(flags)
    if flags.file is None:
        return Result(code=EXIT_USAGE, error="one of FILE or --smiles is required")
    missing = _missing_charge_or_mult(flags)
    if missing is not None:
        return Result(code=EXIT_USAGE, error=missing)

    source = Path(flags.file)
    if structure_suffix(source) is None:
        return Result(code=EXIT_USAGE, error=f"{flags.file}: orcamon new reads .xyz, .mol and .sdf files")
    atoms = read_structure(source)
    if not atoms:
        return Result(code=EXIT_USAGE, error=f"no atoms in {flags.file}")
    result, _written = _write(flags, atoms, str(flags.file), flags.charge, flags.mult)
    return result


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler,
                  remote_refused=True)
