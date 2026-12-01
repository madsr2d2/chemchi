"""An IRC, NEB or CREST ensemble path: its points in path order, built once.

A reaction path here is the sequence of geometries ORCA computed along an
IRC or an NEB, each with the energy it printed for it -- the transition state
between the two IRC directions, or image 0 of an NEB. The energies come from
the iteration ROWS in the log and the geometries from the trajectory files
the log names. A finished CREST run's
ensemble is a path of the same shape: the frames of
`crest_conformers.xyz`, each with the energy in its comment. `reaction_path`
is the one RESULT builder, cached on the job, so the CLI and the TUI cannot
be shown different lists. `live_path` is its provisional sibling for a
running CREST search: the TUI alone calls it, and the CLI keeps
reading only results.
"""
from __future__ import annotations


import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from . import cresttoml
from .crestlog import asks_for_another_runtype, crest_progress
from .geometry import read_xyz, read_xyz_frames
from .pool import (PAIR_JOB, POOL_SCHEMA, DockingPool, pair_label, read_pool,
                   write_pool)
from .pot_records import read_pool_folder
from .status import Status
from .units import EH_TO_KJ_PER_MOL, KCAL_TO_KJ
from .jobface import JobLike
from .parser import Program

if TYPE_CHECKING:
    from .geometry import FileGeometry
    from .parser import GeometryPoint, JobState


class _JobPath(JobLike, Protocol):
    """A job as the path builder reads it: `JobLike` plus the status its
    `live_path` writes."""

    status: Status


@dataclass(eq=False)
class PathPoint:
    """One point of an IRC or NEB path. Stands in for a GeometryPoint in the
    pane and in `geom`, with no cycle: `label` is what it is called."""

    kind: str                 # "irc" | "neb"
    index: int                # IRC: signed (backward < 0, TS 0, forward > 0); NEB: the image
    label: str
    energy: float | None
    de_kj_mol: float          # IRC: from the TS; NEB: from image 0
    atoms: list
    monitors: dict = field(default_factory=dict)
    energy_label: str | None = None
    source: str = ""          # the file the atoms came from, "" when none
    # An ORCA-DOCKER pose knows which guest structure it came from: ORCA's
    # own guest number, or None for a pose file whose output named no guest.
    guest: int | None = None
    scan_step: None = None
    cycle: int = 0
    key: None = None
    # A conformer of a CREST search that is still running: drawn,
    # never a result, so no command can address it.
    provisional: bool = False


@dataclass
class PathView:
    kind: str
    points: list              # PathPoint, in path order
    focus: int                # index into `points` the chart rings while following
    # An ORCA-DOCKER pose set only: the point index of the pose the
    # docked-complex file holds, its label, and that file's name; None when
    # no pose matched it.
    docked: int | None = None
    docked_file: str | None = None
    docked_label: str | None = None


# Trajectory file name -> its frames, keyed on (path, mtime_ns, size). The
# TUI asks for the same trajectory on every repaint, so re-reading 100 frames
# of 137 atoms per paint is what this avoids. At most 8 entries, oldest first.
_FRAME_CACHE: dict[tuple, list] = {}
_FRAME_CACHE_MAX = 8


def frames(path: Path) -> list:
    """`read_xyz_frames` memoised on the file's stamp. A missing file gives
    [] and is cached as such, so a trajectory that is not written yet is not
    stat-ed twice for nothing."""
    try:
        st = path.stat()
        key: tuple = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(path), None, None)
    if key not in _FRAME_CACHE:
        _FRAME_CACHE[key] = read_xyz_frames(path)
        if len(_FRAME_CACHE) > _FRAME_CACHE_MAX:
            del _FRAME_CACHE[next(iter(_FRAME_CACHE))]
    return _FRAME_CACHE[key]


# The name the path builders below were written with; `frames` is the public
# one, for the job's xtb `xtbopt.log`.
_frames = frames


def _stamp(path: Path) -> tuple | None:
    """What a file's contents can be identified by, or None when it is gone."""
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


# The file an `xtb dock` run leaves its poses in, and xtb's own termination
# line: without it the docking has not finished, and it holds no pose.
XTB_DOCK_FILE = "final_structures.xyz"
XTB_DOCK_DONE = "normal termination of xtb"


def _xtb_dock_done(job_dir: Path) -> bool:
    try:
        text = (job_dir / "job.out").read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip().lower() == XTB_DOCK_DONE
               for line in text.splitlines())


_SIDE_JOB = re.compile(r"([gh])(\d+)")


def _pose_numbers(pool) -> dict:
    """The pose numbers a docking folder's pool record has pinned, as
    `(a, b, structure) -> point`."""
    numbers = {}
    for row in pool.poses:
        try:
            a, b = int(row["a"]), int(row["b"])
            structure = int(row["structure"])
            point = int(row["point"])
        except (KeyError, TypeError, ValueError):
            continue
        if point > 0:
            numbers[(a, b, structure)] = point
    return numbers


def _pose_rows(numbers: dict) -> list:
    return [{"point": point, "a": a, "b": b, "structure": structure}
            for (a, b, structure), point in sorted(
                numbers.items(), key=lambda item: item[1])]


def _dock_jobs(directory) -> list:
    """The finished docking jobs under `directory`: a single job folder, the
    `a<N>-b<M>` pair jobs of an exploration's docking, or the `g<N>` guest and
    `h<N>` host jobs of an unlabelled standalone docking."""
    directory = Path(directory)
    jobs = []
    if (directory / XTB_DOCK_FILE).is_file():
        jobs.append(directory)
    if not directory.is_dir():
        return jobs
    jobs += [path for path in sorted(directory.iterdir())
             if path.is_dir()
             and (PAIR_JOB.fullmatch(path.name) or _SIDE_JOB.fullmatch(path.name))
             and (path / XTB_DOCK_FILE).is_file()]
    return jobs


def _job_who(job_dir: Path) -> tuple:
    """Whose conformers a docking job holds: `("pair", a, b)` for an
    `a<N>-b<M>` job, `("guest", N)` or `("host", N)` for a `g<N>` or `h<N>`
    one; a single job's own folder is guest 1."""
    pair = PAIR_JOB.fullmatch(job_dir.name)
    if pair is not None:
        return ("pair", int(pair.group(1)), int(pair.group(2)))
    found = _SIDE_JOB.fullmatch(job_dir.name)
    if found is None:
        return ("guest", 1)
    return ("guest" if found.group(1) == "g" else "host", int(found.group(2)))


def xtb_dock_poses(directory: Path) -> list:
    """Every finished `xtb dock` job's final structures under `directory`, as
    `(who, structure, energy_eh, atoms, source)` sorted by ascending energy,
    job and structure; `who` is `_job_who`'s answer.

    An exploration's folder holds one `a<N>-b<M>` job per docked pair and an
    unlabelled standalone docking one `g<N>` job per guest conformer and one
    `h<N>` job per host conformer above the lowest; a single job's own folder
    holds its `final_structures.xyz` directly. A job with no normal
    termination line has not finished, and a failed one wrote none, so
    neither gives a pose."""
    poses = []
    for job_dir in _dock_jobs(directory):
        if not _xtb_dock_done(job_dir):
            continue
        who = _job_who(job_dir)
        for position, (comment, atoms) in enumerate(
                _frames(job_dir / XTB_DOCK_FILE), 1):
            energy = re.search(r"-?\d+\.\d+", comment)
            if not atoms or energy is None:
                continue
            poses.append((who, position, float(energy.group(0)),
                          tuple(atoms), XTB_DOCK_FILE))
    poses.sort(key=lambda pose: (pose[2], pose[0], pose[1]))
    return poses


def pinned_dock_poses(directory: Path, pin: bool = False) -> list:
    """The pool's poses with their pinned numbers, as `(point, who, structure,
    energy_eh, atoms, source)`, lowest point first. With `pin`, an
    exploration's pair pose is recorded in `pool.json` as `(a, b, structure)`
    the first time the docking is read, so a pair that finishes later takes
    the next numbers and a rerun never changes the pose an existing start
    refers to. A read never writes: without `pin`, a pose the file does not
    hold takes the next number in this answer only, and an unlabelled
    standalone docking's `g<N>` and `h<N>` poses are never pinned."""
    found = xtb_dock_poses(directory)
    pool = read_pool(directory)
    pinned = _pose_numbers(pool)
    next_number = max(pinned.values(), default=0) + 1
    changed = False
    rows = []
    for who, structure, energy, atoms, source in found:
        key = (who[1], who[2], structure) if who[0] == "pair" else None
        point = pinned.get(key) if key is not None else None
        if point is None:
            point = next_number
            next_number += 1
            if key is not None:
                pinned[key] = point
                changed = True
        rows.append((point, who, structure, energy, atoms, source))
    if changed and pin:
        write_pool(directory, DockingPool(schema=POOL_SCHEMA,
                                          poses=_pose_rows(pinned)))
    rows.sort(key=lambda row: row[0])
    return rows


def pool_folder(directory: Path) -> bool:
    """Whether a folder is a step's pool read as one path: a supplied search
    or an ETKDG ensemble, its frames in `conformers.xyz` beside the step's
    record of it. A pool that is the step's own CREST search is read as that
    search."""
    directory = Path(directory)
    record = read_pool_folder(directory)
    return ((directory / "conformers.xyz").is_file() and record is not None
            and record.source != "crest")


def pool_charge(directory: Path) -> tuple:
    """The charge and multiplicity a pool's record carries, which the plan
    wrote from the partner's own draft; `(None, None)` for a folder that is
    not such a pool or records neither."""
    if not pool_folder(directory):
        return None, None
    record = read_pool_folder(directory)
    if record is None:
        return None, None
    charge, mult = record.charge, record.mult
    return (charge if isinstance(charge, int) else None,
            mult if isinstance(mult, int) else None)


def _pool_path(job) -> PathView | None:
    """A pool's conformers as a path: one point per frame of
    `conformers.xyz`, numbered from 1 in the order the file lists them, each
    energy the first float in its comment and its dE from the lowest. A pool
    is a result, not a run: no termination line is asked for, and the step's
    record of it says where it came from."""
    directory = job.state.path
    if not pool_folder(directory):
        return None
    record = read_pool_folder(directory)
    source = record.source if record is not None else "pool"
    frames = read_xyz_frames(directory / "conformers.xyz")
    points = []
    for number, (comment, atoms) in enumerate(frames, 1):
        try:
            energy = float(str(comment).split()[0])
        except (ValueError, IndexError):
            continue
        points.append((number, energy, atoms))
    if not points:
        return None
    lowest = min(energy for _number, energy, _atoms in points)
    return PathView("ensemble", [PathPoint(
        kind="ensemble", index=number, label=f"{source} conformer {number}",
        energy=energy,
        de_kj_mol=(energy - lowest) * EH_TO_KJ_PER_MOL, atoms=atoms,
        source="conformers.xyz",
    ) for number, energy, atoms in points], 0)


def _pose_label(who: tuple, structure: int) -> str:
    if who[0] == "pair":
        return pair_label(who[1], who[2], structure)
    return f"{who[0]} {who[1]} · structure {structure}"


def _xtb_dock_path(job) -> PathView | None:
    """An `xtb dock` job's final structures as a path: one point per pose at
    its pinned number, each labelled `A<N> · B<M>, structure S` for an
    exploration's pair job and `<side> N · structure S` for an unlabelled
    one, and carrying its energy from the comment's first field. `geom
    --point` and `energies` therefore read the same numbers a pot step pins,
    and write no pool file."""
    poses = pinned_dock_poses(job.state.path)
    if not poses:
        return None
    lowest = min(pose[3] for pose in poses)
    points = [PathPoint(
        kind="docker", index=point,
        label=_pose_label(who, structure),
        energy=energy, de_kj_mol=(energy - lowest) * EH_TO_KJ_PER_MOL,
        atoms=atoms, source=source,
        guest=who[1] if who[0] != "pair" else None,
    ) for point, who, structure, energy, atoms, source in poses]
    return PathView("docker", points, 0)


def reaction_path(job: _JobPath) -> PathView | None:
    """The job's IRC, NEB or finished CREST ensemble path, or None when it
    has none.

    Built once and cached on `job.path_view`, keyed by the signature of what
    the path is made from: the row counts, whether the job ended, and the
    stamp of every file an atom can come from. While that signature is
    unchanged the SAME view -- and the same PathPoint objects -- is returned,
    so a pane that decides to redraw by identity cannot redraw the same path
    twice and a rebuild cannot answer differently."""
    state = job.state
    found = _pool_path(job)
    if found is not None:
        return found
    if state.program == Program.CREST:
        # A CREST run's result is its conformer ensemble, and only its own
        # termination line makes that ensemble a result.
        return _ensemble_path(job)
    if state.program == Program.XTB:
        view = _xtb_dock_path(job)
        if view is not None:
            return view
    if state.docker.poses_file:
        view = _docker_pose_path(job)
        if view is not None:
            return view
    backward = state.irc.rows.get("backward", [])
    forward = state.irc.rows.get("forward", [])
    if not backward and not forward:
        return _neb_reaction_path(job)
    names = (
        state.irc.files.get("full"),
        state.irc.files.get("forward"),
        state.irc.files.get("backward"),
        job.input.coords_file if job.input is not None else None,
    )
    stamps = tuple(_stamp(state.path / name) if name else None for name in names)
    signature = (len(forward), len(backward), state.normal_completion,
                 state.crashed_marker, *stamps)
    cached = getattr(job, "path_view", None)
    if cached is not None and cached[0] == signature:
        return cached[1]
    points = _irc_points(job, backward, forward)
    view = PathView("irc", points, _irc_focus(state, backward, len(points)))
    job.path_view = (signature, view)
    return view


# CREST's conformer searches: the runtypes whose progress and ensemble the
# live view follows -- the iMTD-GC search, the NCI search and the entropy
# search. The parser always names Conformers first, so the runtypes must
# be a SUBSET of these: a screen (`--protonate`), an optimization or a
# dynamics run adds another label and is not a search. A speed flag
# (`--quick`, `--squick`, `--mquick`) adds a label too, but it is the same
# search with cheaper settings, so its labels are allowed beside a search's.
_SEARCH_RUN_TYPES = frozenset({"Conformers", "NCI", "Entropy"})
_SEARCH_SPEEDS = frozenset({"Quick", "SQuick", "MQuick"})

# The statuses a provisional view may be shown for: a run the status itself
# calls running. A finished, failed or stopped run is not live, and neither is
# a queued one, whose output is an earlier run's. A quiet run is
# not either: quiet is what a run becomes when nothing can tell whether it
# still runs, so a killed one stays quiet for ever, and the pane would go on
# saying "running" beside a status that does not.
_LIVE_STATUSES = frozenset({Status.RUNNING})


def _crest_search_is_live(job) -> bool:
    """Whether the job may be a CREST conformer search still running: the
    condition under which the TUI may draw it provisionally.

    A killed run leaves its log's last stage behind and looks just like a
    running one to the parser; liveness is what tells them apart, so a
    stopped run is not live even when its log reads like one. A run that
    received a signal (`interrupted`), crashed, or terminated normally is
    not live whatever its process says."""
    state = job.state
    if state.program != Program.CREST or state.normal_completion \
            or state.crashed_marker or state.crest.interrupted:
        return False
    if job.status not in _LIVE_STATUSES:
        return False
    if job.input is None or asks_for_another_runtype(state):
        return False
    run_types = set(job.input.run_types)
    return bool(run_types & _SEARCH_RUN_TYPES) \
        and run_types <= _SEARCH_RUN_TYPES | _SEARCH_SPEEDS


def live_path(job: _JobPath) -> PathView | None:
    """The conformers a running CREST search has found so far, or None.

    The provisional view: the same path shape a finished ensemble
    is, for a live search only -- None for a finished job, a killed run, a
    job that is not CREST and a CREST run that is not a search. Read from the
    conformer ensemble file at CREST's checkpoints, and rebuilt only when
    that file's stamp changes, as the frame reader is: CREST rewrites
    the file while it runs, so the points grow with it. A file that is there
    belongs to this run: a search removes an earlier run's as it starts
    (measured on CREST 3.0.2). Before CREST has written one, an empty
    `PathView` says "live, nothing yet", so the TUI can show the search's
    progress instead of a blank chart. Only the TUI calls this;
    `reaction_path` stays the result-only builder every agent-facing command
    shares."""
    if not _crest_search_is_live(job):
        return None
    label = _ensemble_label(job)
    name = (cresttoml.ENSEMBLE_FILES.get(label) if label is not None else None)
    name = name or "crest_conformers.xyz"
    file = job.state.path / name
    stamp = _stamp(file)
    cached = getattr(job, "live_view", None)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    points = _ensemble_points(name, file, label, provisional=True)
    # The focus is the LOWEST conformer so far, as a finished ensemble's is.
    # CREST writes the file sorted by energy, so its last frame is the highest
    # conformer and not the newest: the file does not say which was found last.
    focus = min(range(len(points)), key=lambda k: points[k].energy) if points else 0
    view = PathView("ensemble", points, focus)
    job.live_view = (stamp, view)
    return view


def _irc_focus(state, backward: list, n_points: int) -> int:
    """The TS once the job has ended -- normal termination or an error
    line -- otherwise the newest point. ORCA runs forward first, so a
    backward row means the backward end; a job that has read only forward
    rows is following its forward end."""
    if state.normal_completion or state.crashed_marker:
        return len(backward)
    return 0 if backward else n_points - 1


def _irc_point(state, row, index: int, label: str, atoms: list, source: str) -> PathPoint:  # noqa: PLR0913
    return PathPoint(
        kind="irc", index=index, label=label, energy=row.energy,
        de_kj_mol=row.de_kcal * KCAL_TO_KJ, atoms=atoms,
        monitors=dict(zip(state.irc.monitors, row.monitors)),
        energy_label=state.final_energy_label, source=source,
    )


def _irc_points(job, backward: list, forward: list) -> list:  # noqa: C901
    """The IRC's points in path order: the backward rows reversed, the TS,
    then the forward rows, each with ORCA's own dE and monitors and
    its geometry. The geometries come from the full trajectory when it
    holds every point; otherwise each side's point comes from the backward
    or forward trajectory, and the TS from the input geometry when its atom
    count matches. A point whose frame is not written yet has no atoms and
    is never borrowed from another point."""
    state = job.state
    full_name = state.irc.files.get("full")
    full_frames = _frames(state.path / full_name) if full_name else []

    if len(full_frames) == len(backward) + 1 + len(forward):
        # The full trajectory, when it holds every point, is in path order.
        def frame(j):
            return full_frames[j][1], full_name
    else:
        fwd_name = state.irc.files.get("forward")
        bwd_name = state.irc.files.get("backward")
        fwd_frames = _frames(state.path / fwd_name) if fwd_name else []
        bwd_frames = _frames(state.path / bwd_name) if bwd_name else []
        first = fwd_frames[0] if fwd_frames else (bwd_frames[0] if bwd_frames else None)
        coords = job.input.coords_file if job.input is not None else None
        ts_atoms, ts_source = [], ""
        if coords and first is not None:
            ts = read_xyz(state.path / coords)
            # The input geometry counts only when it has the trajectories'
            # atoms: a geometry of another size is another structure.
            if ts is not None and len(ts) == len(first[1]):
                ts_atoms, ts_source = ts, coords

        def frame(j):
            """The (atoms, source) of the point at path position j."""
            if j < len(backward):
                k, frames, name = len(backward) - 1 - j, bwd_frames, bwd_name
            elif j == len(backward):
                return ts_atoms, ts_source
            else:
                k, frames, name = j - len(backward) - 1, fwd_frames, fwd_name
            if k < len(frames):
                return frames[k][1], name
            return [], ""

    points = []
    for k in reversed(range(len(backward))):
        atoms, source = frame(len(backward) - 1 - k)
        points.append(_irc_point(state, backward[k], -(k + 1), f"IRC backward {k}", atoms, source))
    ts_energy = next((p.energy for p in state.points if p.energy is not None), None)
    atoms, source = frame(len(backward))
    points.append(PathPoint("irc", 0, "IRC TS", ts_energy, 0.0, atoms,
                            {}, state.final_energy_label, source))
    for k, row in enumerate(forward):
        atoms, source = frame(len(backward) + 1 + k)
        points.append(_irc_point(state, row, k + 1, f"IRC forward {k}", atoms, source))
    return points


def _neb_reaction_path(job) -> PathView | None:
    """The CURRENT NEB path: ORCA rewrites `job_MEP_trj.xyz` every iteration,
    so this is what it held when it was last stamped. None while the file has
    not been written yet, or when it has no complete frame."""
    state = job.state
    if not state.neb.file:
        return None
    trj = state.path / state.neb.file
    frames = _frames(trj)
    if not frames:
        return None
    signature = (len(state.neb.rows), _stamp(trj))
    cached = getattr(job, "path_view", None)
    if cached is not None and cached[0] == signature:
        return cached[1]
    view = _neb_view(state, frames, state.neb.file)
    if view is None:
        return None
    job.path_view = (signature, view)
    return view


def _neb_view(state, frames: list, name: str) -> PathView | None:
    """The NEB's points, one per frame of the MEP trajectory: each image's
    energy is the float after `E` in its comment, and the dE is measured from
    image 0. A frame whose comment carries no energy ends the path --
    ORCA writes the file while it runs, so the read never runs past what is
    there -- and image 0 without one leaves nothing to measure from."""
    energies = []
    for comment, _atoms in frames:
        m = re.search(r"\bE\s+(-?\d+\.\d+)", comment)
        if m is None:
            break
        energies.append(float(m.group(1)))
    if not energies:
        return None
    first = energies[0]
    latest = state.neb.rows[-1] if state.neb.rows else None
    points = []
    for i, (_comment, atoms) in enumerate(frames[: len(energies)]):
        label = f"NEB image {i}"
        if latest is not None and i == latest.image:
            label += f" ({latest.phase})"
        points.append(PathPoint(
            kind="neb", index=i, label=label, energy=energies[i],
            de_kj_mol=(energies[i] - first) * EH_TO_KJ_PER_MOL, atoms=atoms,
            energy_label=state.final_energy_label, source=name,
        ))
    focus = latest.image if latest is not None and latest.image < len(points) else 0
    return PathView("neb", points, focus)


def _ensemble_path(job) -> PathView | None:
    """A finished CREST run's ensemble as a path: one point per frame of
    the file its runtype writes -- `crest_conformers.xyz` for an ensemble run,
    `protonated.xyz`, `deprotonated.xyz` or `tautomers.xyz` for a screen
    -- numbered from 1 in file order, each energy the first float in its
    comment and its dE from the lowest conformer. The run must have ended
    normally -- CREST leaves the file from an earlier stage behind when
    it is killed -- and a frame whose comment carries no energy ends the
    path."""
    state = job.state
    if not state.normal_completion:
        return None
    label = _ensemble_label(job)
    name = ensemble_name(job)
    file = state.path / name
    if not _frames(file):
        return None
    signature = (state.normal_completion, _stamp(file))
    cached = getattr(job, "path_view", None)
    if cached is not None and cached[0] == signature:
        return cached[1]
    points = _ensemble_points(name, file, label)
    if not points:
        return None
    view = PathView("ensemble", points, 0)
    job.path_view = (signature, view)
    return view


def ensemble_name(job: JobLike) -> str:
    """The fixed-name file a CREST run's structures land in, whether or not it
    is there yet: the runtype's file, else a conformer run's."""
    label = _ensemble_label(job)
    name = (cresttoml.ENSEMBLE_FILES.get(label) if label is not None else None)
    return name or "crest_conformers.xyz"


def _ensemble_label(job) -> str | None:
    """The runtype whose fixed-name file the job's structures land in,
    or None when the input does not name one. A command-line run's labels
    start from `Conformers` and add the screen's, so the LAST one names the
    file that run writes."""
    if job.input is None:
        return None
    return next((run for run in reversed(job.input.run_types)
                 if run in cresttoml.ENSEMBLE_FILES), None)


def _ensemble_points(name: str, file: Path, label: str | None,
                     provisional: bool = False) -> list:
    """One point per frame of an ensemble file, in file order: `name` is the
    file the atoms came from, each point's energy the first float in its
    frame's comment and its dE from the lowest. A frame whose comment carries
    no energy ends the list, and a file with no such frame gives none -- the
    shape a finished ensemble and a running one share."""
    frames = _frames(file)
    energies = []
    for comment, _atoms in frames:
        m = re.search(r"-?\d+\.\d+", comment)
        if m is None:
            break
        energies.append(float(m.group(0)))
    if not energies:
        return []
    lowest = min(energies)
    # A screen's structures are their own file's frames; a conformer run's are
    # its conformers.
    kind = "structure" if label in ("Protonate", "Deprotonate", "Tautomerize") else "conformer"
    return [PathPoint(
        kind="ensemble", index=k + 1, label=f"{kind} {k + 1}",
        energy=energies[k],
        de_kj_mol=(energies[k] - lowest) * EH_TO_KJ_PER_MOL, atoms=atoms,
        source=name, provisional=provisional,
    ) for k, (_comment, atoms) in enumerate(frames[: len(energies)])]


# One ORCA-DOCKER pose frame's comment, with ORCA's own structure number and
# its two energies -- the number is not the frame's position in the file,
# which ORCA writes lowest energy first:
#     4 Eopt=-256.3816024831 (Eh) Einter=-11.991592 (kcal/mol)
_DOCKER_POSE_RE = re.compile(r"^\s*(\d+)\s+Eopt=(-?\d+\.\d+)\s*\(Eh\)\s+Einter=(-?\d+\.\d+)")


def _docker_per_guest(state) -> bool:
    """Whether a DOCKER job docked several guest structures, each
    independently: the shape whose summary names one docked guest. Every
    DOCKER job's poses are read pose by pose, whether it docked one guest or
    several."""
    return (state.docker.guest_count is not None
            and state.docker.guest_count > 1
            and (state.docker.approach or "").lower() == "independent")


def _last_docker_guest(state) -> int | None:
    """ORCA's number for the guest whose pose file is the LAST section's, or
    None when no section named a file."""
    return next((g for g, guest in sorted(state.docker.guests.items())
                 if guest.poses_file == state.docker.poses_file), None)


def docker_guest_of(job: _JobPath,
                    point: GeometryPoint | FileGeometry) -> int | None:
    """The guest structure the DOCKER job's geometry `point` came from, or
    None when the point is not one of the DOCKER result's geometries.

    A pose carries ORCA's guest number in `guest`; a pose from an output that
    named no guest belongs to the last section's. The docked complex -- the
    file the result's `Docked structures saved to` line names, never a pose
    set -- is the guest `The lowest energy structure was G` names, or the last
    section's guest when the output printed no such line. `derive` reads the
    complex's charge from this guest's section or its structure in the guest
    file."""
    state = job.state
    if not state.docker.poses_file:
        return None
    if getattr(point, "kind", None) == "docker":
        guest = getattr(point, "guest", None)
        return guest if guest is not None else _last_docker_guest(state)
    docked = state.result_geometry_file
    if docked is None or getattr(point, "source", None) != docked:
        return None
    if docked in {guest.poses_file for guest in state.docker.guests.values()}:
        return None
    if state.docker.docked_guest is not None:
        return state.docker.docked_guest
    return _last_docker_guest(state)


def docker_guest_charge(state: JobState, guest: int) -> tuple | None:
    """The `Final charge and multiplicity` pair the DOCKER section of `guest`
    printed, or None when the output printed none for it: each section prints
    one pair, so the pairs belong to the sections -- and the guests that
    opened them -- in the order both were printed."""
    order = list(state.docker.guests)
    if guest not in order:
        return None
    k = order.index(guest)
    return state.docker.charges[k] if k < len(state.docker.charges) else None


def _docker_sources(state) -> list[tuple]:
    """Every `(guest, pose file)` a DOCKER job wrote, guest first: each
    section's own file, or the last file the output named when no section
    did. A file named twice is read once.

    A cumulative docking is the exception: each section docked another guest
    onto the last complex, so its pose files hold complexes of growing size.
    Only the last section holds the whole complex, and mixing the sections
    would list different complex sizes as one energy order."""
    sources = [(g, guest.poses_file) for g, guest in sorted(state.docker.guests.items())
               if guest.poses_file]
    if not sources and state.docker.poses_file:
        sources = [(None, state.docker.poses_file)]
    if (len(sources) > 1 and state.docker.poses_file
            and (state.docker.approach or "").lower() == "cumulative"):
        return [(_last_docker_guest(state), state.docker.poses_file)]
    seen, unique = set(), []
    for guest, name in sources:
        if name in seen:
            continue
        seen.add(name)
        unique.append((guest, name))
    return unique


def _docker_pose_path(job) -> PathView | None:  # noqa: C901
    """An ORCA-DOCKER job's optimized poses as a path, on every DOCKER
    job: one point per pose frame of every pose file the output named, however
    many guests it docked. Poses are numbered from 1 upward by ascending Eopt
    -- ORCA's structure numbers repeat across guests, so they are not the
    numbering -- and each keeps ORCA's own structure number in its label:
    `structure N` for a one-guest job, `guest G · structure N` when the job
    docked several. Each carries its dE from the lowest Eopt, ORCA's
    interaction energy in kcal/mol as a monitor, and the guest it came
    from. The docked complex's pose is the focus and carries its point index
    in `docked` and its label in `docked_label`; focus 0 and `docked`
    None when no pose matched it."""
    state = job.state
    sources = _docker_sources(state)
    if not sources:
        return None
    docked_name = state.result_geometry_file
    if docked_name in {name for _g, name in sources}:
        docked_name = None
    signature = (tuple(sources), state.docker.docked_guest,
                 _stamp(state.path / docked_name) if docked_name else None,
                 tuple(_stamp(state.path / name) for _g, name in sources))
    cached = getattr(job, "path_view", None)
    if cached is not None and cached[0] == signature:
        return cached[1]
    poses = []
    for guest, name in sources:
        seen: set[int] = set()
        for comment, atoms in _frames(state.path / name):
            m = _DOCKER_POSE_RE.match(comment)
            if m is None:
                break
            n = int(m.group(1))
            if n in seen:
                break
            seen.add(n)
            poses.append((guest, n, float(m.group(2)), float(m.group(3)), atoms, name))
    if not poses:
        return None
    # ORCA writes each file lowest energy first; the pool's numbers are the
    # energies' own order across every file. A tie keeps guest then structure
    # order, so the numbering is stable.
    poses.sort(key=lambda p: (p[2], p[0] if p[0] is not None else 0, p[1]))
    lowest = poses[0][2]
    several = len({guest for guest, _n, _e, _i, _a, _f in poses if guest is not None}) > 1
    points = [PathPoint(
        kind="docker", index=k + 1,
        label=(f"guest {guest} · structure {n}" if several and guest is not None
               else f"structure {n}"),
        energy=eopt, de_kj_mol=(eopt - lowest) * EH_TO_KJ_PER_MOL, atoms=atoms,
        monitors={"Einter_kcal_mol": einter}, source=name, guest=guest,
    ) for k, (guest, n, eopt, einter, atoms, name) in enumerate(poses)]
    focus, docked, docked_label = 0, None, None
    docked_frames = _frames(state.path / docked_name) if docked_name else []
    if docked_frames:
        m = re.search(r"-?\d+\.\d+", docked_frames[0][0])
        if m is not None:
            energy = float(m.group(0))
            for k, point in enumerate(points):
                if (point.energy is not None
                        and abs(point.energy - energy) < 1e-8
                        and len(point.atoms) == len(docked_frames[0][1])):
                    focus, docked, docked_label = k, point.index, point.label
                    break
    view = PathView("docker", points, focus, docked,
                    docked_name if docked is not None else None, docked_label)
    job.path_view = (signature, view)
    return view


def path_summary(state: JobState) -> tuple[str, str] | None:  # noqa: C901
    """The one-line `show`/`ls` description of an IRC, NEB or finished CREST
    ensemble and its progress fraction, read from the parsed state alone --
    `ls` calls it for every job, so it may not touch a file. None when the
    job has no path rows."""
    if state.program == Program.CREST:
        # A CREST run's result is its ensemble: the conformer count once the
        # run has one, otherwise the stage it is in. A finished
        # screen counts its structures instead. An entropy run's S(total)
        # joins the count it was computed from.
        if state.crest.conformer_count is not None:
            entropy = ""
            if state.crest.entropy_total is not None:
                entropy = (f" · S(total) {state.crest.entropy_total:.2f} cal/(mol K) "
                           f"at {state.crest.entropy_temperature:g} K")
            word = "conformer" if state.crest.conformer_count == 1 else "conformers"
            return (f"ensemble   {state.crest.conformer_count} {word}{entropy}",
                    f"{state.crest.conformer_count} {word}{entropy}")
        if state.crest.screen_count is not None:
            # A finished screen found structures, not an ensemble.
            n = state.crest.screen_count
            word = "structure" if n == 1 else "structures"
            return (f"structures {n} in {state.crest.screen_file}", f"{n} {word}")
        progress = crest_progress(state)
        if progress is not None:
            return (f"CREST      {progress}", progress)
        return None
    if _docker_per_guest(state) and state.docker.guests:
        # One point per guest: name the docked guest, the number `--point`
        # takes, never the last section's pose number.
        guest_name = state.docker.docked_guest
        docked = (state.docker.guests.get(guest_name)
                  if guest_name is not None else None)
        if docked is not None and docked.lowest_ie_kcal is not None:
            return (f"DOCKER     guest {guest_name} docked · interaction energy "
                    f"{docked.lowest_ie_kcal:.2f} kcal/mol",
                    f"docked guest {guest_name}")
        done = sum(1 for guest in state.docker.guests.values() if guest.lowest_pose is not None)
        guest_count = state.docker.guest_count
        return (f"DOCKER     {done} of {guest_count} guests docked",
                f"{done}/{guest_count} guests")
    if state.docker.lowest_structure is not None:
        lowest_structure: int | None = state.docker.lowest_structure
        return (f"DOCKER     lowest interaction energy {state.docker.lowest_ie_kcal:.2f} "
                f"kcal/mol (structure {lowest_structure})",
                f"best pose {lowest_structure}")
    backward = state.irc.rows.get("backward", [])
    forward = state.irc.rows.get("forward", [])
    if not backward and not forward:
        if not state.neb.rows:
            return None
        r = state.neb.rows[-1]
        return (f"NEB        iteration {r.iteration} · "
                f"{'climbing' if r.phase == 'CI' else 'highest'} image {r.image} · "
                f"E({r.phase})-E(0) {r.barrier_eh * EH_TO_KJ_PER_MOL:+.1f} kJ/mol",
                f"neb {r.iteration} {r.phase}{r.image}")
    parts = []
    for direction, rows in (("backward", backward), ("forward", forward)):
        if not rows:
            continue
        maxiter = " (MaxIter)" if direction in state.irc.maxiter else ""
        plural = "s" if len(rows) != 1 else ""
        parts.append(f"{direction} {len(rows)} point{plural}{maxiter}, "
                     f"end {rows[-1].de_kcal * KCAL_TO_KJ:+.1f} kJ/mol")
    return ("IRC        " + " · ".join(parts) + " (from the TS)",
            f"irc B{len(backward)}/F{len(forward)}")
