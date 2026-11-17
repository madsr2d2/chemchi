"""`orcamon dock`: write docking jobs from two jobs. The default form writes
one `xtb dock` job per guest conformer under the draft's `g<N>` folders; with
`--orca-docker` it writes today's ORCA-DOCKER job. Everything about this
command lives here: its name, help line and example, its arguments, its
handler and its two declared facts."""
from __future__ import annotations

import argparse

import shlex
from dataclasses import dataclass
from pathlib import Path

from ...core import draft, pool
from ...core.chain import XTB_DOCK_BUILD
from ...core.paths import PathPoint
from ...core.report import describe_point
from ...core.parser import Program
from ._shared import (Answer, Common, Kind, Command, Result, UsageError, draft_exit, draft_loader, load_job, draft_target, no_focus, output, read_common)
from ...core.points import Address, point_doc, requested_point

NAME = "dock"
HELP = ("write an xtb docking job per docked conformer, or an ORCA-DOCKER job with "
        f"--orca-docker (the xtb form needs {XTB_DOCK_BUILD})")
EXAMPLE = "orcamon dock host guest --guest-points 1,2,3 --draft dock"

# `--labels A B` names the two jobs, in the order they are given, as the two
# partners of a pair docking; no other pair of labels is read (ADR 0060).
LABELS = ("A", "B")


def add_arguments(p: argparse.ArgumentParser) -> None:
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
    p.add_argument("--labels", nargs=2, metavar=("A", "B"),
                   help="xtb only: name the two jobs partners A and B, in the order given "
                        "(only `A B`): the jobs are a<N>-b<M> with the conformer numbers "
                        "of each, the fixed side at conformer 1, and --host-points and "
                        "--guest-points are A's and B's conformers")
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
                 help_="the folder to write: one g<N> job per guest geometry, one "
                       "a<N>-b<M> job per pair with --labels, or with "
                       "--orca-docker the job directory; it must not exist")
    no_focus(p)
    output(p, lines=False)


@dataclass(frozen=True)
class DockRequest:
    """What `dock` was asked for: the options its two jobs are loaded by, the
    two jobs and the points taken, the bias and the folder to write."""
    opts: Common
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
    labels: tuple | None = None


@dataclass(frozen=True)
class DockAnswer(Answer):
    """`dock`'s answer: the written docking as a document and as lines."""


def _render(answer: DockAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def _read(args) -> DockRequest:
    return DockRequest(opts=read_common(args), host=args.host, guest=args.guest, host_atom=args.host_atom,
                  guest_atom=args.guest_atom, host_point=args.host_point,
                  host_points=args.host_points, guest_points=args.guest_points,
                  add=args.add, method=args.method,
                  poses=args.poses, orca_docker=args.orca_docker,
                  solvent=args.solvent, topology_check=not args.no_topology_check,
                  draft=args.draft, no_focus=args.no_focus,
                  own_note=args.note,
                  labels=tuple(args.labels) if args.labels else None)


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


def _lowest(request: DockRequest, job, label: str):
    """A partner's lowest conformer: the point the run means when no explicit
    point list names it -- a CREST job's conformer 1, else its latest
    geometry. `--host-point` still picks the host's own geometry."""
    if label == "host" and request.host_point is not None:
        try:
            return requested_point(job, Address(point=request.host_point))
        except UsageError as exc:
            raise UsageError(f"--host-point {request.host_point}: {exc}") from None
    if job.state.program == Program.CREST:
        try:
            return requested_point(job, Address(point=1))
        except UsageError as exc:
            raise UsageError(f"{job.label}: its lowest conformer cannot be taken: {exc}") from None
    return requested_point(job)


def _host_point(request: DockRequest, host):
    """HOST's geometry: --host-point, else a CREST job's lowest conformer, else
    its latest geometry."""
    return _lowest(request, host, "host")


def _guest_frames(request: DockRequest, guest):
    """The guest geometries to dock and the point numbers they came from:
    --guest-points, else GUEST's lowest geometry."""
    if request.guest_points is None:
        point = _lowest(request, guest, "guest")
        numbers = [point.index] if isinstance(point, PathPoint) else []
        return numbers, [point.atoms]
    numbers = _points(request.guest_points)
    frames = []
    for n in numbers:
        try:
            frames.append(requested_point(guest, Address(point=n)).atoms)
        except UsageError as exc:
            raise UsageError(f"--guest-points {request.guest_points}: {exc}") from None
    return numbers, frames


def _write_xtb(request: DockRequest, host_frames, host_numbers, host_comment: str,  # noqa: C901, PLR0913
               guest_frames, guest_numbers, host_charge: int, host_mult: int,
               guest_charge: int, guest_mult: int,
               host_lowest, guest_lowest) -> DockAnswer:
    """Write one `xtb dock` job per docked conformer, as a command job so a
    person can also run or watch it. The guest's conformers go under
    `<draft>/g<N>/`, each against the host's lowest; the host's conformers
    above the lowest go under `<draft>/h<N>/` (only with --host-points), each
    against the guest's lowest, so the two-lowest pair runs once. Every job carries
    `--gfn2`, `--nfinal` from `--poses`, the complex's charge and
    multiplicity and `--alpb` when a solvent is given, and holds no
    `$directed` and no `%DOCKER` block. `--add` writes only the jobs
    the folder does not hold yet; without it the folder must not exist."""
    base = Path(request.draft)
    if base.exists():
        if not request.add:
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
                   "--nfinal", str(request.poses), "--chrg", str(charge),
                   "--uhf", str(mult - 1)]
        if request.solvent is not None:
            command += ["--alpb", request.solvent.strip()]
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
    # only the guest jobs, as on the base. --host-points is
    # the request for host conformers.
    if request.host_points is not None:
        for number, atoms in zip(host_labels, host_frames):
            if number == 1:
                # The lowest host conformer is already in every guest job, so
                # the two-lowest pair runs once.
                continue
            job_dir = base / f"h{number}"
            if write(job_dir, atoms, guest_lowest,
                     f"host {number} docked onto the guest"):
                jobs.append(job_dir)
    return DockAnswer(document={
        "host": {"job": request.host, "atoms": len(host_frames[0]),
                 "points": host_labels, "charge": host_charge, "mult": host_mult},
        "guest": {"job": request.guest, "points": guest_labels,
                  "charge": guest_charge, "mult": guest_mult},
        "poses": request.poses, "charge": charge, "mult": mult,
        "draft": {"directory": str(base), "jobs": [str(job) for job in jobs]},
        "build": XTB_DOCK_BUILD,
    }, lines=[f"wrote xtb docking job {job}: job.xtb, host.xyz, guest.xyz "
              f"(needs {XTB_DOCK_BUILD})" for job in jobs])


def _check_labels(request: DockRequest) -> None:
    """Refuse a `--labels` the pair docking does not take, before anything is
    read or written: only `A B`, only with the xtb form, and no `--host-point`
    but conformer 1, since each pair's fixed side is its partner's conformer 1."""
    if request.labels != LABELS:
        raise UsageError(f"--labels {' '.join(request.labels or ())}: the labels are "
                         "`A B`, in that order: the first job is partner A, the "
                         "second partner B")
    if request.orca_docker:
        raise UsageError("--labels: the xtb docking's flag; --orca-docker writes one "
                         "DOCKER job and names no pair")
    if request.host_point not in (None, 1):
        raise UsageError(f"--host-point {request.host_point}: with --labels the fixed "
                         "side of every pair is its partner's conformer 1")


def _pair_points(text: str | None, flag: str) -> list:
    """A labelled docking's upstream conformer numbers: whole numbers from 1,
    each named once. A number is never renumbered, so a repeat or a zero is
    refused."""
    if text is None:
        return []
    parts = [piece.strip() for piece in text.replace(" ", ",").split(",") if piece.strip()]
    try:
        numbers = [int(piece) for piece in parts]
    except ValueError:
        raise UsageError(f"{flag} {text}: the points are whole numbers") from None
    if not numbers:
        raise UsageError(f"{flag}: name at least one point, e.g. 1,2,3")
    if any(number < 1 for number in numbers) or len(set(numbers)) != len(numbers):
        raise UsageError(f"{flag} {text}: the points are conformer numbers from 1, "
                         "each named once")
    return numbers


def _pair_atoms(request: DockRequest, job, number: int, label: str, flag: str):
    """The atoms of one partner's upstream conformer `number`: its lowest for
    conformer 1, else the point of that number."""
    if number == 1:
        return _lowest(request, job, label).atoms
    try:
        return requested_point(job, Address(point=number)).atoms
    except UsageError as exc:
        raise UsageError(f"{flag}: {exc}") from None


@dataclass(frozen=True)
class _PairJob:
    """One pair docking job as it would be written: its folder name, its two
    partner files, and the `job.xtb` text."""
    name: str
    files: dict
    command: str


def _pair_job(request: DockRequest, a: int, b: int, atoms: dict, comments: tuple,  # noqa: PLR0913
              charge: int, mult: int) -> _PairJob:
    """The `a<N>-b<M>` job: the fixed side is conformer 1 of its partner, A for
    `(1, 1)`, and comes first among the operands; the other partner is placed
    onto it."""
    fixed, placed = ("b", "a") if b == 1 and a != 1 else ("a", "b")
    command = ["xtb", "dock", f"{fixed}.xyz", f"{placed}.xyz", "--gfn2",
               "--nfinal", str(request.poses), "--chrg", str(charge),
               "--uhf", str(mult - 1)]
    if request.solvent is not None:
        command += ["--alpb", request.solvent.strip()]
    number = {"a": a, "b": b}
    label = (f"{placed.upper()}{number[placed]} onto "
             f"{fixed.upper()}{number[fixed]}")
    header = f"# orcamon dock: {label}\n# needs {XTB_DOCK_BUILD}\n"
    files = {"a.xyz": draft.xyz_text(atoms["a", a], comments[0]),
             "b.xyz": draft.xyz_text(atoms["b", b], comments[1])}
    return _PairJob(pool.pair_name(a, b), files, header + shlex.join(command) + "\n")


def _check_pair_folder(request: DockRequest, base: Path, jobs: list) -> None:
    """Every refusal of a labelled docking, before a folder or a job exists:
    the folder's own rules, and an existing job whose partner files are not
    the ones this command would write."""
    if base.exists():
        if not request.add:
            raise UsageError(f"{base} exists: a draft never goes into an existing "
                             "directory")
        if not base.is_dir():
            raise UsageError(f"{base} is not a directory: a docking folder holds "
                             "a<N>-b<M> jobs")
    elif not base.parent.is_dir():
        raise UsageError(f"{base.parent} does not exist: a draft directory is made "
                         "in an existing one")
    for job in jobs:
        held = base / job.name
        if not (held / "job.xtb").is_file():
            continue
        for filename, text in job.files.items():
            try:
                same = (held / filename).read_text() == text
            except OSError:
                same = False
            if not same:
                raise UsageError(
                    f"{held}: it holds a docking of other partners ({filename} is "
                    "not the one this command would write): rerun the plan in a "
                    "fresh folder")


def _write_labelled(request: DockRequest, first, second, charges: tuple) -> DockAnswer:
    """Write one `xtb dock` job per pair of partner A's and partner B's
    upstream conformers, as a command job: the union of `(a, 1)` for each of
    `--host-points` and `(1, b)` for each of `--guest-points`, and `(1, 1)`
    once. Each job is `a<N>-b<M>/` with `a.xyz`, `b.xyz` and `job.xtb`; an
    existing job is reused only when its partner files are byte-identical to
    what would be written. Every refusal comes before a folder exists."""
    (a_charge, a_mult), (b_charge, b_mult) = charges
    a_points = _pair_points(request.host_points, "--host-points")
    b_points = _pair_points(request.guest_points, "--guest-points")
    pairs = [(1, 1), *((a, 1) for a in a_points if a != 1),
             *((1, b) for b in b_points if b != 1)]
    atoms = {("a", a): _pair_atoms(request, first, a, "host", "--host-points")
             for a in sorted({a for a, _b in pairs})}
    atoms |= {("b", b): _pair_atoms(request, second, b, "guest", "--guest-points")
              for b in sorted({b for _a, b in pairs})}
    charge, mult = a_charge + b_charge, max(1, a_mult + b_mult - 1)
    comments = (f"{a_charge} {a_mult}", f"{b_charge} {b_mult}")
    jobs = [_pair_job(request, a, b, atoms, comments, charge, mult)
            for a, b in pairs]
    base = Path(request.draft)
    _check_pair_folder(request, base, jobs)
    if not base.exists():
        base.mkdir()
    written = []
    for job in jobs:
        job_dir = base / job.name
        if (job_dir / "job.xtb").is_file():
            continue
        job_dir.mkdir(exist_ok=True)
        for filename, text in job.files.items():
            (job_dir / filename).write_text(text)
        (job_dir / "job.xtb").write_text(job.command)
        written.append(job_dir)
    return DockAnswer(document={
        "labels": {"A": {"job": request.host, "points": sorted({1, *a_points}),
                         "atoms": len(atoms["a", 1]), "charge": a_charge,
                         "mult": a_mult},
                   "B": {"job": request.guest, "points": sorted({1, *b_points}),
                         "atoms": len(atoms["b", 1]), "charge": b_charge,
                         "mult": b_mult}},
        "pairs": [job.name for job in jobs],
        "poses": request.poses, "charge": charge, "mult": mult,
        "draft": {"directory": str(base), "jobs": [str(job) for job in written]},
        "build": XTB_DOCK_BUILD,
    }, lines=[f"wrote xtb docking job {job}: job.xtb, a.xyz, b.xyz "
              f"(needs {XTB_DOCK_BUILD})" for job in written])


def dock_pair(request: DockRequest) -> DockAnswer:  # noqa: C901, PLR0912, PLR0915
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
    opts = request.opts
    if request.labels is not None:
        _check_labels(request)
    if not request.orca_docker:
        refused = [name for name, given in (
            ("--host-atom", request.host_atom is not None),
            ("--guest-atom", request.guest_atom is not None),
            ("--method", request.method is not None),
            ("--no-topology-check", not request.topology_check)) if given]
        if refused:
            raise UsageError(f"{', '.join(refused)}: an xtb docking docks unbiased: "
                             "give --orca-docker for a DOCKER job")
        if request.poses < 1:
            raise UsageError("--poses takes at least 1")
        if request.host_point is not None and request.host_points is not None:
            raise UsageError("--host-point and --host-points: give one, or neither")
    if request.orca_docker and (request.host_atom is None) != (request.guest_atom is None):
        raise UsageError("--host-atom and --guest-atom: give both, for a docking biased "
                         "toward the pair, or neither for one with no bias")
    if request.orca_docker and (request.add or request.host_points is not None):
        raise UsageError("--add and --host-points: the xtb docking's flags; "
                         "--orca-docker writes one DOCKER job")
    if request.solvent is not None:
        if not request.solvent.strip():
            raise UsageError("--solvent: name a solvent, e.g. water")
        if "(" in request.solvent or ")" in request.solvent:
            raise UsageError(
                f"--solvent {request.solvent}: a plain solvent name, without a model: "
                "ALPB is DOCKER's only solvation model")
    host, guest = load_job(opts, request.host), load_job(opts, request.guest)
    host_charge, host_mult = host.charge_and_mult()
    if host_charge is None or host_mult is None:
        raise UsageError(f"{host.label}: its charge and multiplicity are not known, so "
                         "the host's * line cannot be written")
    guest_charge, guest_mult = guest.charge_and_mult()
    if guest_charge is None or guest_mult is None:
        raise UsageError(f"{guest.label}: its charge and multiplicity are not known, so "
                         "the guest's comment lines cannot be written")

    if request.labels is not None:
        return _write_labelled(request, host, guest,
                               ((host_charge, host_mult), (guest_charge, guest_mult)))
    guest_points, frames = _guest_frames(request, guest)
    if not request.orca_docker:
        guest_lowest = _lowest(request, guest, "guest").atoms
        host_lowest = _host_point(request, host).atoms
        if request.host_points is not None:
            host_numbers = _points(request.host_points)
            host_frames, places = [], []
            for number in host_numbers:
                point = requested_point(host, Address(point=number))
                host_frames.append(point.atoms)
                places.append(describe_point(point) or str(number))
            host_where = ", ".join(places)
        else:
            host_point = _host_point(request, host)
            host_frames = [host_point.atoms]
            host_numbers = [getattr(host_point, "index", 1)]
            host_where = describe_point(host_point) or "latest"
        return _write_xtb(request, host_frames, host_numbers,
                          f"{host.label} · {host_where}",
                          frames, guest_points, host_charge, host_mult,
                          guest_charge, guest_mult, host_lowest, guest_lowest)
    host_point = _host_point(request, host)
    host_atoms = host_point.atoms
    host_where = describe_point(host_point) or "latest"
    n_host = len(host_atoms)
    if request.host_atom is not None and not 0 <= request.host_atom < n_host:
        raise UsageError(f"--host-atom {request.host_atom} is out of range: {host.label}'s "
                         f"geometry has {n_host} atoms (0-{n_host - 1})")
    n_guest = len(frames[0]) if frames else 0
    if request.guest_atom is not None and not 0 <= request.guest_atom < n_guest:
        raise UsageError(f"--guest-atom {request.guest_atom} is out of range: {guest.label}'s "
                         f"geometry has {n_guest} atoms (0-{n_guest - 1})")

    keywords = "! " + ("XTB" if (request.method or "gfn2") == "gfn2" else "GFN-FF")
    if request.solvent is not None:
        keywords += f" ALPB({request.solvent.strip()})"
    biased = request.host_atom is not None
    ec_atoms = ([request.host_atom or 0, n_host + (request.guest_atom or 0)]
                if biased else [])
    guest_where = (f"structure {guest_points[0]}" if len(guest_points) == 1
                   else "structures " + ", ".join(str(n) for n in guest_points)
                   if guest_points else "latest")
    bias_text = (f" under a bond bias toward host atom {request.host_atom} and guest atom "
                 f"{request.guest_atom}" if biased else ", with no bond bias")
    note = (f"the docking job: {guest.label} · {guest_where} docked onto "
            f"{host.label} · {host_where}{bias_text}")
    provenance = (f"{host.label} · {host_where} · {guest.label} · {guest_where}")
    try:
        written = draft.write_dock(
            host_atoms, f"{host.label} · {host_where}", frames,
            f"{guest_charge} {guest_mult}", keywords, host_charge, host_mult,
            request.host_atom, request.guest_atom, ec_atoms, provenance, note,
            Path(request.draft), own_note=request.own_note,
            topology_check=request.topology_check)
    except draft.DraftError as exc:
        raise UsageError(str(exc)) from None
    focus = None if request.no_focus else draft.FocusIntent()
    outcome = draft.finish_draft(written, draft_loader(opts), focus)
    found = outcome.findings
    doc = {
        "host": {"job": host.label, "point": point_doc(host_point), "atoms": n_host,
                 "charge": host_charge, "mult": host_mult},
        "guest": {"job": guest.label, "points": guest_points, "atoms": n_guest,
                  "charge": guest_charge, "mult": guest_mult},
        "bias": ({"host_atom": request.host_atom, "guest_atom": request.guest_atom}
                 if biased else None),
        "topology_check": request.topology_check,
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
    text = [f"wrote DOCKER job {request.draft}: {written.input.name}, "
            f"{written.geometry.name} ({n_host} atoms), {written.guest_file.name} "
            f"({len(frames)} structure{'s' if len(frames) != 1 else ''})"]
    if biased:
        text += [f"bias       guest atom {request.guest_atom} to host atom {request.host_atom}",
                 f"EC atoms   {ec_atoms[0]} {ec_atoms[1]} "
                 f"(host atom {request.host_atom}, guest atom {request.guest_atom} at "
                 f"{n_host} + {request.guest_atom})"]
    else:
        text.append("bias       none: DOCKER docks without a bias")
    if not request.topology_check:
        text.append("topology   not checked: a pose whose bonds changed is kept")
    text += [f"warning: {w}" for w in written.warnings]
    text += found.lines()
    if outcome.queued:
        text.append(f"queued for the TUI (pid {outcome.tui_pid})")
    return DockAnswer(document=doc, lines=text, code=draft_exit(found))


def handler(args: argparse.Namespace) -> Result:
    """Write a docking job from HOST and GUEST: an ORCA DOCKER job or, without
    `--orca-docker`, one `xtb dock` job per conformer."""
    return _render(dock_pair(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, remote_refused=True)
