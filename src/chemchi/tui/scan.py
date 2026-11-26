"""The scan's decisions, with no terminal in them.

`MonitorApp._scan` runs on a worker thread and applies its results on the
main thread; which job gets a full read and in what order, which gets the
cheap status, which is released, when the cache is written, what a discovery
adds and removes, and what a pass cost are decided here, from plain values.
The application owns the thread, `call_from_thread` and the widgets, and asks
this module for every decision. Nothing here imports Textual.
"""
from __future__ import annotations

import time
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from ..core.commandjob import job_file
from ..core.discovery import Listing, discover
from ..core.job import Job
from ..core.parser import Program
from ..core.status import TERMINAL, Status

# How often a scan in progress pushes what it has so far to the table, so the
# rows fill while the first scan reads every job.out end to end. An idle scan
# finishes well inside this and still writes once.
PROGRESS_APPLY_S = 0.25

# How often the scan thread writes changed jobs to the state cache. It also
# writes on exit; this bounds what a killed TUI loses.
CACHE_SAVE_S = 60.0

SKIP = "skip"
CHEAP = "cheap"
FULL = "full"


def job_on_disk(job: Job) -> bool:
    """The cheap test that a job has been deleted.

    Checked every tick; a miss drops the row at once, so it
    leaves the pane within a tick. The directory catches a whole job removed,
    for every program. ORCA's input is checked too, because discovery keys an
    ORCA job on its `<stem>.inp` exactly, so an absent input means the job has
    been removed -- caught even while its directory survives. An xtb or CREST
    run is keyed on a set of possible files (job file, log, fixed files, a
    launcher), so no single absent file implies removal; only the directory is
    authoritative there, and a deleted run whose directory survives is caught
    when its parent directory is re-listed."""
    try:
        if not job.state.path.is_dir():
            return False
        if job.state.program == Program.ORCA:
            return job.inp_path.is_file()
        return True
    except OSError:
        return False


def newest_file_time(job: Job) -> float | None:
    """The latest modification time across a Job's input and its log, or None
    when it has neither.

    The input is the `.inp` for ORCA and the job file for an xtb or CREST run
    when one exists; the log is the file the Job's state names. A missing file
    is skipped, so a Job with no log still counts its fresh input (story 4)."""
    paths = []
    if job.state.program == Program.ORCA:
        paths.append(job.inp_path)
    else:
        paths.append(job_file(job.state.path, job.state.file_stem, job.state.program))
    out_path = job.out_path
    if out_path is not None:
        paths.append(out_path)
    times = []
    for path in paths:
        try:
            times.append(path.stat().st_mtime)
        except OSError:
            continue
    return max(times) if times else None


def opening_facts(jobs: list[Job]) -> list[tuple[str, str | None, float | None, float | None]]:
    """The facts `JobsList.opening` ranks, in the list's order: each Job's
    status value (None until a scan knows it), its liveness start time (None
    when the source cannot give one) and its newest-file time (None with no
    input or log to stat). The list stays terminal- and filesystem-free: the
    stat happens here."""
    facts = []
    for job in jobs:
        liveness = job.liveness
        facts.append((
            job.label,
            job.status.value if job.status_known else None,
            None if liveness is None else liveness.since,
            newest_file_time(job),
        ))
    return facts


def gone_from_disk(jobs: list[Job]) -> set[str]:
    """The Labels of the jobs whose directory or input is no longer there, by
    the per-job stat."""
    return {job.label for job in jobs if not job_on_disk(job)}


def full_discovery(root: Path, exclude) -> tuple[Listing, list, float]:
    """Walk the whole tree once, timing it, and return the listing the later
    ticks re-list from with the refs the walk found. The walk's states are
    handed to `Listing` so the tree is not walked a second time."""
    states: dict = {}
    started = time.monotonic()
    refs = discover(root, exclude, states)
    return Listing(root, exclude, states), refs, time.monotonic() - started


def discovery_kind(have_listing: bool, force: bool) -> str:
    """How this pass learns the tree's jobs: `"full"` for the one walk at
    start (no listing yet) or when a walk is forced (`r`, a sync that moved
    something, a focus's rescan), else `"relist"` of the directories that
    changed."""
    return "full" if (not have_listing or force) else "relist"


def new_and_gone(jobs: list[Job], refs: list, root: Path) -> tuple[list[Job], set[str]]:
    """Find jobs that appeared since the last listing and those whose
    directory or input is no longer there. `refs` is the
    listing's current jobs -- the full walk at start or on `r`, else the
    re-listing of the directories that changed. Returns the new Jobs and the
    removed Labels as plain data; the main thread applies them to the list,
    which is mutated only there. A known job whose log was found since it was
    built is pointed at that log."""
    known = {job.label for job in jobs}
    current = {ref.label for ref in refs}
    by_label = {job.label: job for job in jobs}
    for ref in refs:
        job = by_label.get(ref.label)
        if job is not None and ref.log != job.state.log_name:
            # A run's log may have appeared since the job was built; read
            # the file discovered now, not the one it had.
            job.set_log(ref.log)
    new = [Job.from_ref(ref, root) for ref in refs if ref.label not in known]
    return new, known - current


def read_order(jobs: list[Job], selected: Job | None,
               held: Collection[str] = ()) -> list[Job]:
    """The order a pass reads in: the selected job and any pending-focus
    targets first, so the job being looked at or awaited is ready before the
    rest, then the others by how much each has left to read -- the tree's
    outputs run from 1 KB to 85 MB, so most rows fill almost at once and the
    few big ones last."""
    return sorted(jobs, key=lambda j: (j is not selected and j.label not in held,
                                       j.pending_bytes()))


@dataclass(frozen=True)
class Choice:
    """What a pass does with one job: `kind` is `SKIP`, `CHEAP` or `FULL`.
    `answer` is the cheap rule's answer for a `CHEAP` choice, and for a
    `FULL` one when the cheap rule was asked and sent the job to a full read.
    `release_first` says the job holds a full state a `CHEAP` choice drops
    before it takes the cheap status."""

    kind: str
    answer: object = None
    release_first: bool = False


def choose(job: Job, liveness, *, full: bool, selected: Job | None,  # noqa: PLR0913
           beside_label: str | None, cheap_status, now: float,
           quiet_after: float, held: Collection[str] = ()) -> Choice:
    """Decide how a pass reads one job.

    A finished, failed or stopped job only changes if it is re-run, so
    between full passes it is not read -- unless its process is back or its
    log moved, which is a re-run. The selected job, the pair view's second
    job, any pending-focus target held open, a job with a live or queued
    process, and one the last full read left running or queued (read once more
    after its process goes, so it reaches its final status and raises its job
    event) are read in full. Any other gets the cheap status, and the full
    read when the cheap rule cannot answer or answers `RUNNING` under unknown
    liveness (the full read has the phase, convergence and summary a running
    job shows)."""
    if (not full and job.parsed and job.status in TERMINAL
            and not (liveness.alive or liveness.queued)
            and not job.log_moved()):
        return Choice(SKIP)
    was_live = job.parsed and job.status in (Status.RUNNING, Status.QUEUED)
    if (job is selected or job.label == beside_label or job.label in held
            or bool(liveness.alive) or liveness.queued or was_live):
        return Choice(FULL)
    answer = cheap_status.answer(
        job.state.path, job.state.stem, job.state.program,
        job.state.log_name, liveness, now=now, quiet_after=quiet_after,
        job_stem=job.state.job_stem)
    if answer is None or (answer.status is Status.RUNNING
                          and liveness.alive is None):
        return Choice(FULL, answer)
    return Choice(CHEAP, answer, release_first=job.parsed)


def to_release(jobs: list[Job], live: dict, selected_label: str | None,
               beside_label: str | None,
               held: Collection[str] = ()) -> list[Job]:
    """The jobs a pass drops the full state of once it has read: parsed ones
    the person has moved away from, whose process is gone and whose last
    status is not running or queued. The selection can move while a pass
    runs, so the caller passes the live label, the pair view's second job
    counts as opened, and pending-focus targets stay held until resolved."""
    out = []
    for job in jobs:
        liveness = live[job.label]
        if (not job.parsed or job.label == selected_label
                or job.label == beside_label or job.label in held):
            continue
        if (liveness.alive or liveness.queued
                or job.status in (Status.RUNNING, Status.QUEUED)):
            continue
        out.append(job)
    return out


def progress_due(last_apply: float, now: float) -> bool:
    """Whether the pass has gone `PROGRESS_APPLY_S` since it last pushed its
    batches to the table."""
    return now - last_apply >= PROGRESS_APPLY_S


def cache_save_due(use_cache: bool, last_save: float, now: float) -> bool:
    """Whether the periodic cache write is due."""
    return use_cache and now - last_save >= CACHE_SAVE_S


def first_save_due(use_cache: bool, done: bool, jobs: list[Job]) -> bool:
    """The first scan that gave every Job its status is the expensive
    one; its cache write is not left to the timer, so a pane closing in the
    first minute loses nothing."""
    return (use_cache and not done and bool(jobs)
            and all(job.status_known for job in jobs))


def opening_retired(after_first_sync: bool, remote_root: bool, full: bool,
                    has_jobs: bool) -> bool:
    """Whether a pass's end retires the startup opening rule for the rest of
    the session. A local root retires it at the end of the first full pass
    that held a Job. A remote root retires it at the end of the first pass
    that starts after the first sync has ended, whether that sync succeeded or
    failed: a pass over a still-empty, partly synced or stale mirror must not
    end it, or a Job the sync brings later would never win."""
    return after_first_sync if remote_root else full and has_jobs


def pass_cost(pass_s: float, discover_s: float | None,
              read: list[tuple[str, float]], now_wall: float) -> dict:
    """What one pass cost: its wall time, the discovery's, and every job it
    read with its parse time, slowest first. A job the pass skipped is
    absent."""
    return {
        "updated_unix_s": now_wall,
        "pass_s": pass_s,
        "discover_s": discover_s,
        "jobs": [{"job": label, "parse_s": seconds}
                 for label, seconds in sorted(read, key=lambda item: item[1],
                                              reverse=True)],
    }


def scan_document(cost: dict, full: bool, last_full: dict | None, pid: int,
                  root: Path) -> dict:
    """The scan-cost document a pass publishes. `last_full` is the last full
    pass's cost, repeated in every document since only a full pass has a walk
    and the finished jobs and the next pass follows seconds later; for a full
    pass it is the pass's own `cost`."""
    return {
        "schema": 1,
        "pid": pid,
        "root": str(root),
        "updated_unix_s": cost["updated_unix_s"],
        "pass_s": cost["pass_s"],
        "full": full,
        "discover_s": cost["discover_s"],
        "jobs": cost["jobs"],
        "last_full": cost if full else last_full,
    }
