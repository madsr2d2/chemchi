"""`chemchi wait`: block until a job meets a condition, then show it.
Everything about this command lives here. Its progress on standard error
while it runs is not a result."""
from __future__ import annotations

import argparse

import re
import signal
import sys
import time
from collections import namedtuple
from dataclasses import dataclass

from ...core import cache, remote
from ...core.job import Job
from ...core.liveness import lookup
from ...core.report import JobReport, build_report, render_plain
from ...core.resolve import resolve
from ...core.status import PROGRAM_NAMES, Status
from ..constants import EXIT_JOB_BAD, EXIT_OK, EXIT_TIMEOUT
from ...core.parser import Program
from ._shared import (
    BAD, Answer, Command, Common, Result, UsageError, liveness_probe, progress_text, job_argument, output, read_common,
)

NAME = "wait"
HELP = "block until a job meets a condition, then show it"
EXAMPLE = "chemchi wait opt/ts --until done"

# The three CREST conditions read the run's own parsed state (crestlog) --
# the MTDs completed in the iteration it is in now, that iteration, and the
# stage it is at -- so an agent waits for a real milestone of a conformer
# search instead of a bare `done`.
_COND_RE = re.compile(
    r"^(done|finished|change|attention|(cycle|step|mtd|iteration)>=(\d+)|stage=(.+))$")
_COND_NAMES = ("done, finished, change, attention, cycle>=N, step>=N, "
               "mtd>=N, iteration>=N or stage=NAME")

# The stage names chemchi prints for a CREST run (crestlog); `MTD iteration N`
# stands for the run's own iteration number.
_CREST_STAGES = ("initial optimization", "MTD iteration N", "ensemble optimization",
                 "final optimization", "final ensemble")
_MTD_ITERATION_RE = re.compile(r"mtditeration(\d+)$")

# What `--until` means, and whether it reads a CREST run's own state.
_Condition = namedtuple("_Condition", "text crest met")


def _norm_stage(text: str) -> str:
    """A stage name compared ignoring case, spaces, `-` and `_`: so
    `stage=final-ensemble` and `stage=Final Ensemble` are one name. An
    iteration's number is compared as a number, so `MTD iteration 02` is
    iteration 2."""
    name = re.sub(r"[\s_-]+", "", text).lower()
    m = _MTD_ITERATION_RE.fullmatch(name)
    return f"mtditeration{int(m.group(1))}" if m else name


def _valid_stage(want: str) -> bool:
    """Whether a normalized name is one of the stages chemchi prints."""
    fixed = {_norm_stage(name) for name in _CREST_STAGES if name != "MTD iteration N"}
    return want in fixed or _MTD_ITERATION_RE.fullmatch(want) is not None


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p, many=True)
    p.add_argument("--until", default=None, metavar="COND",
                   help="done | finished | change | attention | cycle>=N | step>=N | "
                        "mtd>=N | iteration>=N | stage=NAME (required unless --report)")
    p.add_argument("--report", action="store_true",
                   help="poll once and print where each job stands, without blocking")
    p.add_argument("--all", action="store_true", dest="all_jobs", help="wait for every JOB, not the first")
    p.add_argument("--interval", type=float, default=15.0, metavar="S", help="seconds between polls (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=540.0, metavar="S",
                   help="give up after S seconds, exit 4 (default: %(default)s, under a 10-minute tool ceiling)")
    output(p)


def _condition(text: str) -> _Condition:  # noqa: C901
    """COND -> the parsed condition: its predicate over `(state, report, first
    report seen)`, and whether it reads a CREST run's own state (so it is
    refused for another program's job)."""
    m = _COND_RE.match(text.replace(" ", ""))
    if not m:
        raise UsageError(f"bad --until {text!r}: {_COND_NAMES}")
    name = m.group(1)
    done = {Status.FINISHED.value, Status.FAILED.value, Status.STOPPED.value}
    if name == "done":
        return _Condition(text, False, lambda s, r, first: r.status in done)
    if name == "finished":
        return _Condition(text, False, lambda s, r, first: r.status == Status.FINISHED.value)
    if name == "change":
        return _Condition(text, False, lambda s, r, first: (
            r.status != first.status or bool(set(r.flag_codes) - set(first.flag_codes))))
    if name == "attention":
        return _Condition(text, False, lambda s, r, first: bool(r.attention))
    if name.startswith("stage="):
        want = _norm_stage(m.group(4))
        if not _valid_stage(want):
            raise UsageError(f"bad --until {text!r}: a CREST stage is one of "
                             f"{', '.join(_CREST_STAGES)}")
        return _Condition(text, True, lambda s, r, first: _norm_stage(s.crest.stage or "") == want)
    n = int(m.group(3))
    which = m.group(2)
    if which == "cycle":
        return _Condition(text, False, lambda s, r, first: (r.cycle or 0) >= n)
    if which == "step":
        return _Condition(text, False, lambda s, r, first: (r.scan_step or 0) >= n)
    if which == "iteration":
        return _Condition(text, True, lambda s, r, first: (s.crest.iteration or 0) >= n)
    return _Condition(text, True, lambda s, r, first: (s.crest.mtd_done or 0) >= n)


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
            cache.save(job.parser)


def _wait_done(until: str, jobs, reports, hits, use_cache) -> WaitAnswer:
    _save_all(jobs, use_cache)
    code = EXIT_JOB_BAD if any(reports[i].status in BAD for i in hits) else EXIT_OK
    doc = {"until": until, "met": [jobs[i].label for i in hits],
           "jobs": [reports[i].to_dict() for i in hits]}
    lines = [f"{jobs[i].label}: met --until {until} ({reports[i].status})" for i in hits]
    for i in hits:
        lines.append("")
        lines.append(render_plain(reports[i]))
    return WaitAnswer(document=doc, lines=lines, code=code)


def _wait_moved(first: JobReport, last: JobReport) -> str:
    """What moved between the first and the last poll of a wait: the
    progress `ls` shows, and a numerical Hessian's gradient count."""
    parts = []
    before, after = progress_text(first), progress_text(last)
    if before != after:
        parts.append(f"{before} -> {after}")
    if last.hessian_total is not None and (first.hessian_done or 0) != (last.hessian_done or 0):
        parts.append(f"Hessian {first.hessian_done or 0} -> {last.hessian_done or 0}/"
                     f"{last.hessian_total} gradients")
    return "; ".join(parts) or "no new cycle, step or Hessian gradient"


def _wait_timeout(until: str, timeout: float, jobs, reports, use_cache, firsts) -> WaitAnswer:  # noqa: PLR0913
    _save_all(jobs, use_cache)
    doc = {"until": until, "met": [], "timed_out": True,
           "jobs": [r.to_dict() for r in reports]}
    lines = [f"timed out after {timeout:g} s waiting for --until {until}"]
    for first, r in zip(firsts, reports):
        lines.append(f"  {r.status:<9} {progress_text(r):<14} {r.label}"
                     + (f" · phase {r.phase}" if r.phase else ""))
        lines.append(f"    during the wait: {_wait_moved(first, r)}")
    return WaitAnswer(document=doc, lines=lines, code=EXIT_TIMEOUT)


@dataclass(frozen=True)
class WaitRequest:
    """What `wait` was asked for: the jobs, the condition, the poll interval
    and the timeout, and the options the jobs are loaded by."""
    opts: Common
    job: tuple[str, ...]
    until: str | None
    report: bool
    all_jobs: bool
    interval: float
    timeout: float


@dataclass(frozen=True)
class WaitAnswer(Answer):
    """`wait`'s answer: the jobs that met the condition, or the state of every
    job when it timed out or was only reported, as a document and as lines."""


def _render(answer: WaitAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code)


def _read(args) -> WaitRequest:
    return WaitRequest(
        opts=read_common(args),
        job=tuple(args.job),
        until=args.until,
        report=args.report,
        all_jobs=args.all_jobs,
        interval=args.interval,
        timeout=args.timeout,
    )


def _report_result(until: str | None, jobs, reports, hits, use_cache) -> WaitAnswer:
    """`wait --report`: one poll, one line per job in the form of the timeout
    summary, and the clean exit `show` gives -- never 4, whatever `--timeout`
    says. With `--until`, each line says whether that job meets it now."""
    _save_all(jobs, use_cache)
    doc = {"until": until, "met": [jobs[i].label for i in hits],
           "jobs": [r.to_dict() for r in reports]}
    hit = set(hits)
    lines = []
    for i, r in enumerate(reports):
        line = f"  {r.status:<9} {progress_text(r):<14} {r.label}"
        if r.phase:
            line += f" · phase {r.phase}"
        if until is not None:
            line += (f" · meets --until {until}" if i in hit
                     else f" · does not meet --until {until}")
        lines.append(line)
    return WaitAnswer(document=doc, lines=lines,
                      code=EXIT_JOB_BAD if any(r.status in BAD for r in reports) else EXIT_OK)


def wait_for(request: WaitRequest) -> WaitAnswer:  # noqa: C901
    """Block until the jobs meet the condition (or the timeout), or report
    once."""
    if request.until is None and not request.report:
        raise UsageError(f"--until COND is required without --report: {_COND_NAMES}")
    cond = _condition(request.until) if request.until is not None else None
    if request.report and cond is not None and cond.text.replace(" ", "") == "change":
        raise UsageError("--until change compares two polls, and --report makes one: "
                         "run it without --report, or report another condition")
    root = request.opts.root
    refs = [resolve(a, root) for a in request.job]

    probe = liveness_probe(request.opts)
    jobs = [Job.from_ref(ref, root) for ref in refs]
    # A CREST condition reads a CREST run's own state; asked of another
    # program's job it is a usage error, before the first sleep.
    if cond is not None and cond.crest:
        for job in jobs:
            if job.state.program != Program.CREST:
                raise UsageError(
                    f"--until {request.until} needs a CREST run: {job.label} is a "
                    f"{PROGRAM_NAMES[job.state.program]} job")
    use_cache = not request.opts.no_cache
    if use_cache:
        for job in jobs:
            cache.restore(job.parser)
    first: dict[int, JobReport] = {}
    deadline = time.monotonic() + max(0.0, request.timeout)
    mirror = request.opts.mirror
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
                    print(f"chemchi: sync failed ({exc}); retrying", file=sys.stderr)
                    sync_failed = True
        snapshot = probe.snapshot([job.state.path for job in jobs])
        now = time.time()
        reports = []
        for i, job in enumerate(jobs):
            job.refresh(lookup(snapshot, probe, job.state.path, job.state.stem,
                               program=job.state.program), now=now,
                        quiet_after=request.opts.quiet_after)
            r = build_report(job, now=now)
            first.setdefault(i, r)
            reports.append(r)
        if cond is None:
            return reports, []
        return reports, [i for i, r in enumerate(reports) if cond.met(jobs[i].state, r, first[i])]

    if request.report:
        # The alternative to a `sleep` loop: one poll, no sleep, never exit 4.
        reports, hits = poll()
        return _report_result(request.until, jobs, reports, hits, use_cache)

    previous = _on_sigterm_interrupt()
    try:
        while True:
            reports, hits = poll()
            if (request.all_jobs and len(hits) == len(jobs)) or (not request.all_jobs and hits):
                return _wait_done(request.until or "", jobs, reports, hits, use_cache)
            left = deadline - time.monotonic()
            if left <= 0:
                return _wait_timeout(request.until or "", request.timeout, jobs,
                                     reports, use_cache,
                                     [first[i] for i in range(len(jobs))])
            # The last sleep is cut short so the final poll lands on the
            # deadline rather than an interval past it.
            time.sleep(min(max(0.01, request.interval), left))
    finally:
        _restore_sigterm(previous)


def handler(args: argparse.Namespace) -> Result:
    """Block until a job meets a condition, then show it."""
    return _render(wait_for(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
