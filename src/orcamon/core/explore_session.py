"""The exploration's session: what a tier runs with, and the files and
binaries it resolves before it starts.

The options a tier runs with are plain values the command line filled in.
This module turns them into the environment the binaries are found in, the
binaries themselves, the folder's Candidates document and the one job the
product screen reads.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import cache, candidates, consent, envfile, liveness, resolve, runner
from .explore_shared import ExploreError
from .explore_records import read_candidates, write_candidates
from .geometry import FileGeometry
from .job import Job
from .parser import GeometryPoint
from .report import describe_point


@dataclass(frozen=True)
class ExploreRequest:
    """What `explore`'s command line asks for, as plain values."""
    root: Path
    liveness: str
    quiet_after: float
    no_cache: bool
    folder: str
    screen: bool
    status: bool
    all_rows: bool
    plan: bool
    push: bool
    ts: bool
    charged_concerted: bool
    no_irc: bool
    solvent: str | None
    open_shell: bool
    ceiling: float | None
    starts: int | None
    poses: int | None
    conformers: int | None
    pool: list | None
    crest_ok: list | None
    crest_floor: int | None
    refresh_crest: list | None
    orca: str | None
    xtb: str | None
    crest: str | None
    cores: int | None


def environment(options: ExploreRequest) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run` (ADR-0009): the nearest `.orcamon.env` at or above the root
    (ADR-0025), merged UNDER the process environment so the process still
    wins on a clash. Returns `(the file looked for, the mapping)`. A
    malformed file is an error, as it is for `run`; a missing one is not."""
    path = envfile.find(options.root) or options.root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError as exc:
        raise ExploreError(str(exc)) from None
    return path, {**(values or {}), **os.environ}


def read_document(options: ExploreRequest) -> candidates.Candidates:
    """The folder's Candidates document, or an error naming the file."""
    path = Path(options.folder) / "candidates.json"
    try:
        return read_candidates(path)
    except candidates.CandidatesFileError as exc:
        raise ExploreError(str(exc)) from None


def cores(options: ExploreRequest) -> int:
    """The physical cores an exploration divides between its single-core
    xtb processes: `--cores` when given, else the machine's."""
    if options.cores is not None:
        if options.cores < 1:
            raise ExploreError("--cores takes at least 1")
        return options.cores
    from .chain import physical_cores

    return physical_cores()


def solvent(options: ExploreRequest, document: candidates.Candidates) -> str | None:
    """The run's ALPB solvent, None for gas phase. The first screen must name
    it; a later screen reads it from the document and refuses a different
    one."""
    def named(value: str | None):
        if value is None:
            return None
        name = value.strip()
        return None if name.lower() in ("none", "gas", "gas-phase",
                                        "gasphase") else name

    screened = document.solvent is not None or document.open_shell is not None
    if not screened:
        if options.solvent is None:
            raise ExploreError("explore --screen needs the solvent: --solvent NAME "
                               "(ALPB) or --solvent none (gas phase)")
        return named(options.solvent)
    if options.solvent is not None and named(options.solvent) != document.solvent:
        raise ExploreError(f"explore --screen: this folder's solvent is "
                           f"{document.solvent or 'none'}: later tiers read it "
                           "from candidates.json")
    return document.solvent


def xtb_binary(options: ExploreRequest):
    """The xtb binary a screen runs, by flag or by the person's own
    variables."""
    env_path, env = environment(options)
    try:
        return runner.find_program("xtb", explicit=options.xtb, env=env,
                                   env_file=env_path)
    except (runner.RunError, OSError) as exc:
        raise ExploreError(f"xtb is not available ({exc})") from None


def load_job(options: ExploreRequest, path: Path) -> Job:
    """The job at `path`, read as `show` reads one: its cache entry restored,
    the output gained since parsed, and the entry saved again when this read
    changed it."""
    ref = resolve.resolve(str(path), options.root)
    probe = liveness.make_probe(options.liveness, quiet_after=options.quiet_after)
    snapshot = probe.snapshot([ref.path])
    job = Job.from_ref(ref, options.root)
    use_cache = not options.no_cache
    restored = use_cache and cache.restore(job.parser)
    offset = job.state.offset
    job.refresh(liveness.lookup(snapshot, probe, ref.path, ref.stem,
                                program=job.state.program),
                now=None, quiet_after=options.quiet_after)
    if use_cache and (not restored or job.state.offset != offset):
        cache.save(job.parser)
    return job


def latest_atoms(job: Job) -> list:
    """The job's latest printed geometry as atoms, or the geometry file it
    wrote when the log printed none (a partial multilayer output is the whole
    system the file holds). This is the point `requested_point` names with no
    `--point`, `--step` or `--cycle`."""
    point: GeometryPoint | FileGeometry | None = next(
        (p for p in reversed(job.state.points) if p.atoms), None)
    if job.file_geometry is not None and job.geometry_is_partial():
        point = job.file_geometry
    if point is None and job.file_geometry is not None:
        point = job.file_geometry
    if point is None:
        raise ExploreError("no coordinates printed yet, and no geometry file to read")
    if not point.atoms:
        history = list(job.state.points)
        i = next((k for k, p in enumerate(history) if p is point), len(history))
        earlier = next((p for p in reversed(history[:i]) if p.atoms), None)
        hint = f"; nearest earlier with coordinates: {describe_point(earlier)}" if earlier else ""
        raise ExploreError(f"{describe_point(point) or 'latest'}: coordinates not printed{hint}")
    return list(point.atoms)


def record_starts(options: ExploreRequest, document: candidates.Candidates,
                  path: Path) -> None:
    """Store `--starts N` in candidates.json before a tier reads it."""
    if options.starts is None:
        return
    if options.starts < 1:
        raise ExploreError("--starts takes at least 1")
    document.starts = options.starts
    consent.note(document, "starts", consent.SUPPLIED)
    write_candidates(path, document)
