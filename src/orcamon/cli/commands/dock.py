"""`orcamon dock`: write docking jobs from two jobs. The default form writes
one `xtb dock` job per guest conformer under the draft's `g<N>` folders; with
`--orca-docker` it writes today's ORCA-DOCKER job. Everything about this
command lives here: its name, help line and example, its arguments, its
handler and its two declared facts."""
from __future__ import annotations

import shlex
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
HELP = ("write an xtb docking job per docked conformer, or an ORCA-DOCKER job with "
        "--orca-docker (the xtb form needs xtb 6.7.0 or a build containing PR #1089)")
EXAMPLE = "orcamon dock host guest --guest-points 1,2,3 --draft dock"


# The xtb build the docking command needs, from the ticket that measured it:
# no version is parsed, and a run killed by a signal names this.
XTB_DOCK_BUILD = "xtb 6.7.0 or a build containing PR #1089"


def add_arguments(p) -> None:
    p.add_argument("host", metavar="HOST",
                   help="the host job: its latest geometry (for a CREST job, its lowest "
                        "conformer), or --host-point")
    p.add_argument("guest", metavar="GUEST",
                   help="the guest job: --guest-points' geometries (for a CREST job, "
                        "conformer numbers), or its latest geometry")
    p.add_argument("--host-atom", type=int, metavar="I",
                   help="with --orca-docker: the picked host atom, 0-based in HOST's own "
                        "numbering; give it with --guest-atom")
    p.add_argument("--guest-atom", type=int, metavar="J",
                   help="with --orca-docker: the picked guest atom, 0-based in GUEST's own "
                        "numbering; give it with --host-atom")
    p.add_argument("--host-point", type=int, metavar="N",
                   help="the host geometry to take: a path point as --point takes it")
    p.add_argument("--host-points", metavar="N,...",
                   help="the host conformers to dock against the guest's lowest: "
                        "comma-separated path points")
    p.add_argument("--guest-points", metavar="N,...",
                   help="the guest geometries to dock: path points as --point takes them, "
                        "comma-separated (default: GUEST's latest geometry)")
    p.add_argument("--add", action="store_true",
                   help="add the jobs a docking folder does not hold yet, keeping "
                        "the ones it does")
    p.add_argument("--method", choices=("gfn2", "gfnff"), default=None,
                   help="with --orca-docker: the docking method, gfn2 writing `! XTB` "
                        "and gfnff `! GFN-FF` (default: gfn2)")
    p.add_argument("--poses", type=int, default=15, metavar="N",
                   help="the default xtb job's --nfinal: poses to keep per guest "
                        "conformer (default: %(default)s)")
    p.add_argument("--orca-docker", action="store_true",
                   help="write today's ORCA-DOCKER job instead of an xtb one; only this "
                        "form takes --host-atom, --guest-atom, --method and "
                        "--no-topology-check")
    p.add_argument("--solvent", metavar="NAME",
                   help="ALPB implicit solvent, e.g. water; a plain name")
    p.add_argument("--no-topology-check", action="store_true",
                   help="keep a pose whose bonds changed while DOCKER optimised it "
                        "(TOPOCHECK FALSE), for a pair that reacts as it docks: by "
                        "default DOCKER discards such a pose")
    draft_target(p, required=True,
                 help_="the folder to write: one g<N> job per guest geometry, or with "
                       "--orca-docker the job directory; it must not exist")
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
    host_points: str | None
    guest_points: str | None
    add: bool
    method: str | None
    poses: int
    orca_docker: bool
    solvent: str | None
    topology_check: bool
    draft: str
    no_focus: bool
    own_note: str | None


def _read(args) -> _Flags:
    return _Flags(host=args.host, guest=args.guest, host_atom=args.host_atom,
                  guest_atom=args.guest_atom, host_point=args.host_point,
                  host_points=args.host_points, guest_points=args.guest_points,
                  add=args.add, method=args.method,
                  poses=args.poses, orca_docker=args.orca_docker,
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


def _lowest(flags: _Flags, job, label: str):
    """A partner's lowest conformer: the point the run means when no explicit
    point list names it -- a CREST job's conformer 1, else its latest
    geometry. `--host-point` still picks the host's own geometry."""
    if label == "host" and flags.host_point is not None:
        try:
            return _requested_point(job, Address(point=flags.host_point))
        except UsageError as exc:
            raise UsageError(f"--host-point {flags.host_point}: {exc}") from None
    if job.state.program == "crest":
        try:
            return _requested_point(job, Address(point=1))
        except UsageError as exc:
            raise UsageError(f"{job.label}: its lowest conformer cannot be taken: {exc}") from None
    return _requested_point(job)


def _host_point(flags: _Flags, host):
    """HOST's geometry: --host-point, else a CREST job's lowest conformer, else
    its latest geometry."""
    return _lowest(flags, host, "host")


def _guest_frames(flags: _Flags, guest):
    """The guest geometries to dock and the point numbers they came from:
    --guest-points, else GUEST's lowest geometry."""
    if flags.guest_points is None:
        point = _lowest(flags, guest, "guest")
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


def _write_xtb(flags: _Flags, host_frames, host_numbers, host_comment: str,
               guest_frames, guest_numbers, host_charge: int, host_mult: int,
               guest_charge: int, guest_mult: int,
               host_lowest, guest_lowest) -> Result:
    """Write one `xtb dock` job per docked conformer, as a command job so a
    person can also run or watch it. The guest's conformers go under
    `<draft>/g<N>/`, each against the host's lowest; the host's conformers
    above the lowest go under `<draft>/h<N>/` (only with --host-points), each
    against the guest's lowest, so the two-lowest pair runs once (#377,
    finding 1). Every job carries
    `--gfn2`, `--nfinal` from `--poses`, the complex's charge and
    multiplicity and `--alpb` when a solvent is given, and holds no
    `$directed` and no `%DOCKER` block (#358). `--add` writes only the jobs
    the folder does not hold yet; without it the folder must not exist."""
    base = Path(flags.draft)
    if base.exists():
        if not flags.add:
            raise UsageError(f"{base} exists: a draft never goes into an existing "
                             "directory")
        if not base.is_dir():
            raise UsageError(f"{base} is not a directory: a docking folder holds "
                             "g<N> and h<N> jobs")
    elif not base.parent.is_dir():
        raise UsageError(f"{base.parent} does not exist: a draft directory is made "
                         "in an existing one")
    else:
        base.mkdir()
    charge, mult = host_charge + guest_charge, max(1, host_mult + guest_mult - 1)

    def labels(numbers, frames) -> list:
        if (len(numbers) == len(frames) and all(n > 0 for n in numbers)
                and len(set(numbers)) == len(numbers)):
            return list(numbers)
        return list(range(1, len(frames) + 1))

    def write(job_dir: Path, host_atoms, guest_atoms, label: str) -> bool:
        if (job_dir / "job.xtb").is_file():
            return False
        job_dir.mkdir(exist_ok=True)
        (job_dir / "host.xyz").write_text(
            draft.xyz_text(host_atoms, host_comment))
        (job_dir / "guest.xyz").write_text(
            draft.xyz_text(guest_atoms, f"{guest_charge} {guest_mult}"))
        command = ["xtb", "dock", "host.xyz", "guest.xyz", "--gfn2",
                   "--nfinal", str(flags.poses), "--chrg", str(charge),
                   "--uhf", str(mult - 1)]
        if flags.solvent is not None:
            command += ["--alpb", flags.solvent.strip()]
        header = f"# orcamon dock: {label}\n# needs {XTB_DOCK_BUILD}\n"
        (job_dir / "job.xtb").write_text(header + shlex.join(command) + "\n")
        return True

    lowest_host = host_lowest
    guest_labels = labels(guest_numbers, guest_frames)
    jobs = []
    for number, atoms in zip(guest_labels, guest_frames):
        job_dir = base / f"g{number}"
        if write(job_dir, lowest_host, atoms,
                 f"guest {number} docked onto the host"):
            jobs.append(job_dir)
    host_labels = labels(host_numbers, host_frames)
    # --host-point names the host geometry itself, not an ensemble: it writes
    # only the guest jobs, as on the base (#380, finding 10). --host-points is
    # the request for host conformers.
    if flags.host_points is not None:
        for number, atoms in zip(host_labels, host_frames):
            if number == 1:
                # The lowest host conformer is already in every guest job, so
                # the two-lowest pair runs once (#377).
                continue
            job_dir = base / f"h{number}"
            if write(job_dir, atoms, guest_lowest,
                     f"host {number} docked onto the guest"):
                jobs.append(job_dir)
    return Result(doc={
        "host": {"job": flags.host, "atoms": len(host_frames[0]),
                 "points": host_labels, "charge": host_charge, "mult": host_mult},
        "guest": {"job": flags.guest, "points": guest_labels,
                  "charge": guest_charge, "mult": guest_mult},
        "poses": flags.poses, "charge": charge, "mult": mult,
        "draft": {"directory": str(base), "jobs": [str(job) for job in jobs]},
        "build": XTB_DOCK_BUILD,
    }, lines=[f"wrote xtb docking job {job}: job.xtb, host.xyz, guest.xyz "
              f"(needs {XTB_DOCK_BUILD})" for job in jobs],
        code=0, capped=False)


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
    if not flags.orca_docker:
        refused = [name for name, given in (
            ("--host-atom", flags.host_atom is not None),
            ("--guest-atom", flags.guest_atom is not None),
            ("--method", flags.method is not None),
            ("--no-topology-check", not flags.topology_check)) if given]
        if refused:
            raise UsageError(f"{', '.join(refused)}: an xtb docking docks unbiased: "
                             "give --orca-docker for a DOCKER job")
        if flags.poses < 1:
            raise UsageError("--poses takes at least 1")
        if flags.host_point is not None and flags.host_points is not None:
            raise UsageError("--host-point and --host-points: give one, or neither")
    if flags.orca_docker and (flags.host_atom is None) != (flags.guest_atom is None):
        raise UsageError("--host-atom and --guest-atom: give both, for a docking biased "
                         "toward the pair, or neither for one with no bias")
    if flags.orca_docker and (flags.add or flags.host_points is not None):
        raise UsageError("--add and --host-points: the xtb docking's flags; "
                         "--orca-docker writes one DOCKER job")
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

    guest_points, frames = _guest_frames(flags, guest)
    if not flags.orca_docker:
        guest_lowest = _lowest(flags, guest, "guest").atoms
        host_lowest = _host_point(flags, host).atoms
        if flags.host_points is not None:
            host_numbers = _points(flags.host_points)
            host_frames, places = [], []
            for number in host_numbers:
                point = _requested_point(host, Address(point=number))
                host_frames.append(point.atoms)
                places.append(describe_point(point) or str(number))
            host_where = ", ".join(places)
        else:
            host_point = _host_point(flags, host)
            host_frames = [host_point.atoms]
            host_numbers = [getattr(host_point, "index", 1)]
            host_where = describe_point(host_point) or "latest"
        return _write_xtb(flags, host_frames, host_numbers,
                          f"{host.label} · {host_where}",
                          frames, guest_points, host_charge, host_mult,
                          guest_charge, guest_mult, host_lowest, guest_lowest)
    host_point = _host_point(flags, host)
    host_atoms = host_point.atoms
    host_where = describe_point(host_point) or "latest"
    n_host = len(host_atoms)
    if flags.host_atom is not None and not 0 <= flags.host_atom < n_host:
        raise UsageError(f"--host-atom {flags.host_atom} is out of range: {host.label}'s "
                         f"geometry has {n_host} atoms (0-{n_host - 1})")
    n_guest = len(frames[0]) if frames else 0
    if flags.guest_atom is not None and not 0 <= flags.guest_atom < n_guest:
        raise UsageError(f"--guest-atom {flags.guest_atom} is out of range: {guest.label}'s "
                         f"geometry has {n_guest} atoms (0-{n_guest - 1})")

    keywords = "! " + ("XTB" if (flags.method or "gfn2") == "gfn2" else "GFN-FF")
    if flags.solvent is not None:
        keywords += f" ALPB({flags.solvent.strip()})"
    biased = flags.host_atom is not None
    ec_atoms = [flags.host_atom, n_host + flags.guest_atom] if biased else []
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
