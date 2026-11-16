"""Loading a job for a read: the one place a resolved job gets its cache
restored, its liveness applied and its cache written back.

The command tier loads the JOB a command names through these functions, and
the chain's in-process reads load the jobs of their tree through them too, so a
job is read the same way whoever asks.
"""
from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass

from . import cache
from .discovery import JobRef
from .job import Job
from .liveness import LivenessProbe, lookup
from .resolve import resolve


@dataclass(frozen=True)
class Loading:
    """What a job is loaded under: the root its label is relative to, how long
    a silent job of unknown liveness is still quiet, and whether the state
    cache is left alone."""
    root: Path
    quiet_after: float
    no_cache: bool


def load_ref(ref: JobRef, probe: LivenessProbe, snapshot: dict,
             loading: Loading, now: float | None = None) -> Job:
    """The job `ref` names, refreshed with the probe's snapshot. The state
    cache is read unless `no_cache`, and written only when this call read
    something: an unchanged finished job costs one stat and one small entry
    read, and writes nothing."""
    job = Job.from_ref(ref, loading.root)
    use_cache = not loading.no_cache
    restored = use_cache and cache.restore(job.parser)
    offset = job.state.offset
    job.refresh(lookup(snapshot, probe, ref.path, ref.stem, program=job.state.program),
                now=now, quiet_after=loading.quiet_after)
    if use_cache and (not restored or job.state.offset != offset):
        cache.save(job.parser)
    return job


def load_job(arg: str, loading: Loading, probe: LivenessProbe, exclude: tuple=(),
             cwd: Path | None = None) -> Job:
    """The one job `arg` names under the root, loaded through `probe`. A
    relative path is tried from `cwd` when the caller reads in another folder
    than the process's."""
    ref = resolve(arg, loading.root, exclude=exclude, cwd=cwd)
    return load_ref(ref, probe, probe.snapshot([ref.path]), loading)
