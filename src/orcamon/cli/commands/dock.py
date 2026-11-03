"""`orcamon dock`: write an ORCA-DOCKER job from two jobs. Everything about
this command lives here: its name, help line and example, its arguments, its
handler and its two declared facts."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...core import draft
from ...core.paths import PathPoint
from ...core.report import describe_point
from ._shared import (
    Address, Command, Result, UsageError, _draft_exit, _draft_loader, _load, _point_doc,
    _requested_point, draft_target, no_focus, output, read_common,
)

NAME = "dock"
HELP = ("write an ORCA-DOCKER job from a host and a guest, with an optional bond bias "
        "toward their picked atoms")
EXAMPLE = ("orcamon dock host guest --host-atom 0 --guest-atom 1 "
           "--guest-points 1,2,3 --draft ec")


def add_arguments(p) -> None:
    p.add_argument("host", metavar="HOST",
                   help="the host job: its latest geometry (for a CREST job, its lowest "
                        "conformer), or --host-point")
    p.add_argument("guest", metavar="GUEST",
                   help="the guest job: --guest-points' geometries (for a CREST job, "
                        "conformer numbers), or its latest geometry")
    p.add_argument("--host-atom", type=int, metavar="I",
                   help="the picked host atom, 0-based in HOST's own numbering; give it "
                        "with --guest-atom, or neither for a docking with no bias")
    p.add_argument("--guest-atom", type=int, metavar="J",
                   help="the picked guest atom, 0-based in GUEST's own numbering; give it "
                        "with --host-atom, or neither for a docking with no bias")
    p.add_argument("--host-point", type=int, metavar="N",
                   help="the host geometry to take: a path point as --point takes it")
    p.add_argument("--guest-points", metavar="N,...",
                   help="the guest geometries to dock: path points as --point takes them, "
                        "comma-separated (default: GUEST's latest geometry)")
    p.add_argument("--method", choices=("gfn2", "gfnff"), default="gfn2",
                   help="the docking method: gfn2 writes `! XTB`, gfnff `! GFN-FF` "
                        "(default: %(default)s)")
    p.add_argument("--solvent", metavar="NAME",
                   help="ALPB implicit solvent, e.g. water; a plain name, since ALPB is "
                        "DOCKER's only solvation model")
    p.add_argument("--no-topology-check", action="store_true",
                   help="keep a pose whose bonds changed while DOCKER optimised it "
                        "(TOPOCHECK FALSE), for a pair that reacts as it docks: by "
                        "default DOCKER discards such a pose")
    draft_target(p, required=True, help_="the new job directory; it must not exist")
    no_focus(p, help_="do not show the new job in the person's TUI")
    output(p, lines=False)


@dataclass(frozen=True)
class _Flags:
    """What `dock`'s command line asks for, as plain values."""
    host: str
    guest: str
    host_atom: int | None
    guest_atom: int | None
    host_point: int | None
    guest_points: str | None
    method: str
    solvent: str | None
    topology_check: bool
    draft: str
    no_focus: bool
    own_note: str | None


def _read(args) -> _Flags:
    return _Flags(host=args.host, guest=args.guest, host_atom=args.host_atom,
                  guest_atom=args.guest_atom, host_point=args.host_point,
                  guest_points=args.guest_points, method=args.method,
                  solvent=args.solvent, topology_check=not args.no_topology_check,
                  draft=args.draft, no_focus=args.no_focus,
                  own_note=args.note)


def _charge_of(job) -> tuple:
    """The job's whole-system charge and multiplicity: a multilayer input's
    `total` layer, the input's own otherwise, and `(None, None)` when the job
    has no input or its input does not say."""
    if job.input is None:
        return None, None
    if job.input.multilayer:
        return job.input.layers.get("total", (None, None))
    return job.input.charge, job.input.mult


def _points(text: str) -> list:
    """The numbers `--guest-points 1,2,3` names, in order. An empty list is
    refused rather than read as GUEST's latest geometry: the flag was given."""
    parts = [piece.strip() for piece in text.replace(" ", ",").split(",") if piece.strip()]
    if not parts:
        raise UsageError("--guest-points: name at least one point, e.g. 1,2,3")
    try:
        return [int(piece) for piece in parts]
    except ValueError:
        raise UsageError(f"--guest-points {text}: the points are whole numbers") from None


def _host_point(flags: _Flags, host):
    """HOST's geometry: --host-point, else a CREST job's lowest conformer, else
    its latest geometry."""
    if flags.host_point is not None:
        try:
            return _requested_point(host, Address(point=flags.host_point))
        except UsageError as exc:
            raise UsageError(f"--host-point {flags.host_point}: {exc}") from None
    if host.state.program == "crest":
        try:
            return _requested_point(host, Address(point=1))
        except UsageError as exc:
            raise UsageError(f"{host.label}: its lowest conformer cannot be taken: {exc}") from None
    return _requested_point(host)


def _guest_frames(flags: _Flags, guest):
    """The guest geometries to dock and the point numbers they came from:
    --guest-points, else GUEST's latest geometry."""
    if flags.guest_points is None:
        point = _requested_point(guest)
        numbers = [point.index] if isinstance(point, PathPoint) else []
        return numbers, [point.atoms]
    numbers = _points(flags.guest_points)
    frames = []
    for n in numbers:
        try:
            frames.append(_requested_point(guest, Address(point=n)).atoms)
        except UsageError as exc:
            raise UsageError(f"--guest-points {flags.guest_points}: {exc}") from None
    return numbers, frames


def handler(args) -> Result:
    """Write an ORCA-DOCKER job from HOST and GUEST (D20): the host's geometry
    as `host.xyz`, one `guest.xyz` record per chosen guest point with the
    guest's charge and multiplicity on its comment line, a `%DOCKER` block
    naming the guest file and, with both atoms, a guest-first
    `BIAS {B GUEST_ATOM HOST_ATOM}` (and `TOPOCHECK FALSE` with
    --no-topology-check), and the method line `! XTB` (gfn2) or `! GFN-FF`
    (gfnff), with `ALPB(NAME)` when --solvent is given. With neither atom the
    block has no `BIAS`, and DOCKER docks unbiased. It never starts the job.
    With a bias it prints the EC atom numbers of the picked pair -- the host
    atom, and the guest atom as the host's atom count plus the guest pick --
    and writes them into the draft's Note, so the mapping survives in
    `orcamon notes`. Every refusal comes before a directory exists."""
    opts, flags = read_common(args), _read(args)
    if (flags.host_atom is None) != (flags.guest_atom is None):
        raise UsageError("--host-atom and --guest-atom: give both, for a docking biased "
                         "toward the pair, or neither for one with no bias")
    if flags.solvent is not None:
        if not flags.solvent.strip():
            raise UsageError("--solvent: name a solvent, e.g. water")
        if "(" in flags.solvent or ")" in flags.solvent:
            raise UsageError(
                f"--solvent {flags.solvent}: a plain solvent name, without a model: "
                "ALPB is DOCKER's only solvation model")
    host, guest = _load(opts, flags.host), _load(opts, flags.guest)
    host_charge, host_mult = _charge_of(host)
    if host_charge is None or host_mult is None:
        raise UsageError(f"{host.label}: its charge and multiplicity are not known, so "
                         "the host's * line cannot be written")
    guest_charge, guest_mult = _charge_of(guest)
    if guest_charge is None or guest_mult is None:
        raise UsageError(f"{guest.label}: its charge and multiplicity are not known, so "
                         "the guest's comment lines cannot be written")

    host_point = _host_point(flags, host)
    guest_points, frames = _guest_frames(flags, guest)
    host_atoms = host_point.atoms
    n_host = len(host_atoms)
    if flags.host_atom is not None and not 0 <= flags.host_atom < n_host:
        raise UsageError(f"--host-atom {flags.host_atom} is out of range: {host.label}'s "
                         f"geometry has {n_host} atoms (0-{n_host - 1})")
    n_guest = len(frames[0]) if frames else 0
    if flags.guest_atom is not None and not 0 <= flags.guest_atom < n_guest:
        raise UsageError(f"--guest-atom {flags.guest_atom} is out of range: {guest.label}'s "
                         f"geometry has {n_guest} atoms (0-{n_guest - 1})")

    keywords = "! " + ("XTB" if flags.method == "gfn2" else "GFN-FF")
    if flags.solvent is not None:
        keywords += f" ALPB({flags.solvent.strip()})"
    biased = flags.host_atom is not None
    ec_atoms = [flags.host_atom, n_host + flags.guest_atom] if biased else []
    host_where = describe_point(host_point) or "latest"
    guest_where = (f"structure {guest_points[0]}" if len(guest_points) == 1
                   else "structures " + ", ".join(str(n) for n in guest_points)
                   if guest_points else "latest")
    bias_text = (f" under a bond bias toward host atom {flags.host_atom} and guest atom "
                 f"{flags.guest_atom}" if biased else ", with no bond bias")
    note = (f"the docking job: {guest.label} · {guest_where} docked onto "
            f"{host.label} · {host_where}{bias_text}")
    provenance = (f"{host.label} · {host_where} · {guest.label} · {guest_where}")
    try:
        written = draft.write_dock(
            host_atoms, f"{host.label} · {host_where}", frames,
            f"{guest_charge} {guest_mult}", keywords, host_charge, host_mult,
            flags.host_atom, flags.guest_atom, ec_atoms, provenance, note,
            Path(flags.draft), own_note=flags.own_note,
            topology_check=flags.topology_check)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if flags.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, _draft_loader(opts), focus)
    found = outcome.findings
    doc = {
        "host": {"job": host.label, "point": _point_doc(host_point), "atoms": n_host,
                 "charge": host_charge, "mult": host_mult},
        "guest": {"job": guest.label, "points": guest_points, "atoms": n_guest,
                  "charge": guest_charge, "mult": guest_mult},
        "bias": ({"host_atom": flags.host_atom, "guest_atom": flags.guest_atom}
                 if biased else None),
        "topology_check": flags.topology_check,
        "ec_atoms": ec_atoms,
        "draft": {
            "directory": str(written.directory),
            "input": str(written.input),
            "guest_file": str(written.guest_file),
            "warnings": list(written.warnings),
            "check": found.document(),
            "focus_queued": outcome.queued,
        },
    }
    text = [f"wrote DOCKER job {flags.draft}: {written.input.name}, "
            f"{written.geometry.name} ({n_host} atoms), {written.guest_file.name} "
            f"({len(frames)} structure{'s' if len(frames) != 1 else ''})"]
    if biased:
        text += [f"bias       guest atom {flags.guest_atom} to host atom {flags.host_atom}",
                 f"EC atoms   {ec_atoms[0]} {ec_atoms[1]} "
                 f"(host atom {flags.host_atom}, guest atom {flags.guest_atom} at "
                 f"{n_host} + {flags.guest_atom})"]
    else:
        text.append("bias       none: DOCKER docks without a bias")
    if not flags.topology_check:
        text.append("topology   not checked: a pose whose bonds changed is kept")
    text += [f"warning: {w}" for w in written.warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return Result(doc=doc, lines=text, code=_draft_exit(found), capped=False)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, remote_refused=True)
