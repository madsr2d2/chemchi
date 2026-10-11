"""`orcamon wait`: block until a job meets a condition, then show it.
Everything about this command lives here. Its progress on standard error
while it runs is not a result."""
from __future__ import annotations

import re
import signal
import sys
import time
from dataclasses import dataclass

from ...core import cache, remote
from ...core.job import Job
from ...core.liveness import lookup
from ...core.report import JobReport, build_report, render_plain
from ...core.resolve import resolve
from ...core.status import Status
from ..constants import EXIT_JOB_BAD, EXIT_OK, EXIT_TIMEOUT
from ._shared import (
    BAD, Command, Common, Result, UsageError, _probe, _progress, job_argument, output, read_common,
)

NAME = "wait"
HELP = "block until a job meets a condition, then show it"
EXAMPLE = "orcamon wait opt/ts --until done"

_COND_RE = re.compile(r"^(done|finished|change|attention|(cycle|step)>=(\d+))$")


def add_arguments(p) -> None:
    job_argument(p, many=True)
    p.add_argument("--until", required=True, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    output(p)


def _condition(text: str):
    """COND -> a predicate over (job, report, first report seen)."""
    m = _COND_RE.match(text.replace(" ", ""))
    if not m:
        raise UsageError(f"bad --until {text!r}: done, finished, change, attention, cycle>=N or step>=N")
    name = m.group(1)
    done = {Status.FINISHED.value, Status.FAILED.value, Status.STOPPED.value}
    if name == "done":
        return lambda r, first: r.status in done
    if name == "finished":
        return lambda r, first: r.status == Status.FINISHED.value
    if name == "change":
        return lambda r, first: (r.status != first.status
                                 or bool(set(r.flag_codes) - set(first.flag_codes)))
    if name == "attention":
        return lambda r, first: bool(r.attention)
    n = int(m.group(3))
    if m.group(2) == "cycle":
        return lambda r, first: (r.cycle or 0) >= n
    return lambda r, first: (r.scan_step or 0) >= n


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def _on_sigterm_interrupt():
    """SIGTERM (a tool's own timeout, `timeout(1)`) ends a wait the way
    Ctrl-C does -- exit 130, no traceback. Only the main thread may set a
    handler; elsewhere (a test's thread) this is a no-op."""
    try:
        return signal.signal(signal.SIGTERM, _raise_interrupt)
    except ValueError:
        return None


def _restore_sigterm(previous) -> None:
    if previous is not None:
        try:
            signal.signal(signal.SIGTERM, previous)
        except ValueError:
            pass


def _save_all(jobs, use_cache) -> None:
    if use_cache:
        for job in jobs:
            cache.save(job.state)


def _wait_done(until: str, jobs, reports, hits, use_cache) -> Result:
    _save_all(jobs, use_cache)
    code = EXIT_JOB_BAD if any(reports[i].status in BAD for i in hits) else EXIT_OK
    doc = {"until": until, "met": [jobs[i].label for i in hits],
           "jobs": [reports[i].to_dict() for i in hits]}
    lines = [f"{jobs[i].label}: met --until {until} ({reports[i].status})" for i in hits]
    for i in hits:
        lines.append("")
        lines.append(render_plain(reports[i]))
    return Result(doc=doc, lines=lines, code=code)


def _wait_moved(first: JobReport, last: JobReport) -> str:
    """What moved between the first and the last poll of a wait: the
    progress `ls` shows, and a numerical Hessian's gradient count."""
    parts = []
    before, after = _progress(first), _progress(last)
    if before != after:
        parts.append(f"{before} -> {after}")
    if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
        parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                     f"{last.hessian_total} gradients")
    return "; ".join(parts) or "no new cycle, step or Hessian gradient"


def _wait_timeout(until: str, timeout: float, jobs, reports, use_cache, firsts) -> Result:
    _save_all(jobs, use_cache)
    doc = {"until": until, "met": [], "timed_out": True,
           "jobs": [r.to_dict() for r in reports]}
    lines = [f"timed out after {timeout:g} s waiting for --until {until}"]
    for first, r in zip(firsts, reports):
        lines.append(f"  {r.status:<9} {_progress(r):<14} {r.label}"
                     + (f" · phase {r.phase}" if r.phase else ""))
        lines.append(f"    during the wait: {_wait_moved(first, r)}")
    return Result(doc=doc, lines=lines, code=EXIT_TIMEOUT)


@dataclass(frozen=True)
class _Flags:
    """What `wait`'s command line asks for, as plain values."""
    opts: Common
    job: tuple[str, ...]
    until: str
    all_jobs: bool
    interval: float
    timeout: float


def _read(args) -> _Flags:
    return _Flags(
        opts=read_common(args),
        job=tuple(args.job),
        until=args.until,
        all_jobs=args.all_jobs,
        interval=args.interval,
        timeout=args.timeout,
    )


def handler(args) -> Result:
    flags = _read(args)

    met = _condition(flags.until)
    root = flags.opts.root
    refs = [resolve(a, root) for a in flags.job]

    probe = _probe(flags.opts)
    jobs = [Job.from_ref(ref, root) for ref in refs]
    use_cache = not flags.opts.no_cache
    if use_cache:
        for job in jobs:
            cache.restore(job.state)
    first: dict[int, JobReport] = {}
    deadline = time.monotonic() + max(0.0, flags.timeout)
    mirror = flags.opts.mirror
    sync_failed = False

    def poll() -> tuple[list[JobReport], list[int]]:
        # One liveness snapshot per poll; each Job is kept across polls, so a
        # poll reads only the bytes appended since the last. A remote root is
        # synced on every poll, so a wait sees the append it is waiting for.
        nonlocal sync_failed
        if mirror is not None:
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                if not sync_failed:
                    print(f"orcamon: sync failed ({exc}); retrying", file=sys.stderr)
                    sync_failed = True
        snapshot = probe.snapshot([job.state.path for job in jobs])
        now = time.time()
        reports = []
        for i, job in enumerate(jobs):
            job.refresh(lookup(snapshot, probe, job.state.path, job.state.stem,
                               program=job.state.program), now=now,
                        quiet_after=flags.opts.quiet_after)
            r = build_report(job, now=now)
            first.setdefault(i, r)
            reports.append(r)
        return reports, [i for i, r in enumerate(reports) if met(r, first[i])]

    previous = _on_sigterm_interrupt()
    try:
        while True:
            reports, hits = poll()
            if (flags.all_jobs and len(hits) == len(jobs)) or (not flags.all_jobs and hits):
                return _wait_done(flags.until, jobs, reports, hits, use_cache)
            left = deadline - time.monotonic()
            if left <= 0:
                return _wait_timeout(flags.until, flags.timeout, jobs, reports, use_cache,
                                     [first[i] for i in range(len(jobs))])
            # The last sleep is cut short so the final poll lands on the
            # deadline rather than an interval past it.
            time.sleep(min(max(0.01, flags.interval), left))
    finally:
        _restore_sigterm(previous)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
