"""`orcamon ls`: list every job under the root. Everything about this command
lives here: its name, help line and example, its arguments, its handler and
its two declared facts."""
from __future__ import annotations

import argparse

import re
import time
from dataclasses import dataclass
from pathlib import Path

from ...core.discovery import discover
from ...core.report import JobReport, build_report
from ...core.status import Status
from ...core.units import format_age
from ..constants import EXIT_JOB_BAD, EXIT_OK, EXIT_USAGE
from ._shared import (
    BAD, Answer, Command, Common, Result, UsageError, load_ref, liveness_probe, progress_text,
    read_common,
)

NAME = "ls"
HELP = "list every job under the root with its status and flags"
EXAMPLE = "orcamon ls --attention"


def _parse_duration(text: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", text)
    if not m:
        raise UsageError(f"bad duration {text!r}: use a number with s, m, h or d (e.g. 30m)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def add_arguments(p: argparse.ArgumentParser) -> None:
    from ._shared import output

    p.add_argument("--status", metavar="S[,S]", help="only jobs with these statuses")
    p.add_argument("--attention", action="store_true", help="only jobs with attention flags")
    p.add_argument("--since", metavar="DUR", help="only jobs whose output changed within DUR (30m, 2h, 1d)")
    p.add_argument("--sort", choices=("path", "age", "status"), default="path", help="row order (default: path)")
    p.add_argument("--method", metavar="TEXT", help="only jobs whose method contains TEXT, case ignored (e.g. QM/XTB)")
    p.add_argument("--levels", action="store_true", help="one line per method instead of per job, newest first: its job count and newest job (--sort does not apply)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip jobs and directories matching GLOB (repeatable)")
    output(p)


def _energy_cell(r: JobReport) -> str:
    if r.energy_eh is None:
        return "-"
    return f"{r.energy_eh:.6f}" + (f" {r.energy_label}" if r.energy_label else "")


_STATUS_ORDER = {s.value: i for i, s in enumerate(
    (Status.FAILED, Status.STOPPED, Status.QUIET, Status.RUNNING,
     Status.QUEUED, Status.FINISHED, Status.NOT_RUN))}


def _status_filter(text: str | None) -> set[str] | None:
    if not text:
        return None
    wanted = set()
    names = {s.value.rstrip("?"): s.value for s in Status}
    for part in text.split(","):
        part = part.strip().rstrip("?")
        if part not in names:
            raise UsageError(f"unknown status {part!r}; one of {', '.join(names)}")
        wanted.add(names[part])
    return wanted


@dataclass(frozen=True)
class LsRequest:
    """`ls`: where to look and the filters and the order the list takes."""
    opts: Common
    statuses: set | None
    since: float | None
    method: str | None
    attention: bool
    exclude: list
    sort: str
    levels: bool
    filtered: bool


class LsAnswer(Answer):
    """`ls`'s answer: the jobs or, with `--levels`, the methods, as a
    document and as lines."""


def _read(args) -> LsRequest:
    return LsRequest(
        opts=read_common(args), statuses=_status_filter(args.status),
        since=_parse_duration(args.since) if args.since else None,
        method=args.method.casefold() if args.method else None,
        attention=args.attention, exclude=args.exclude, sort=args.sort,
        levels=args.levels,
        filtered=bool(args.status or args.attention or args.since or args.method))


def _render(answer: LsAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  error=answer.error)


def _levels(reports) -> list[dict]:
    """One row per method: its job count, its newest output's age and that
    job's label. Methods that differ only in case or spacing are one row."""
    groups: dict[str, list[JobReport]] = {}
    for r in reports:
        groups.setdefault(" ".join(r.method.casefold().split()), []).append(r)
    levels: list[dict] = []
    for group in groups.values():
        dated = [r for r in group if r.last_output_age_s is not None]
        newest = (min(dated, key=lambda r: r.last_output_age_s or 0.0)
                  if dated else group[0])
        levels.append({"method": newest.method, "jobs": len(group),
                       "newest_age_s": newest.last_output_age_s, "newest_job": newest.label})
    # Most recent method first; a method with no output at all comes last.
    levels.sort(key=lambda d: (d["newest_age_s"] is None, d["newest_age_s"] or 0, -d["jobs"]))
    return levels


def _ls_levels(root: Path, reports, code: int, filtered: bool) -> LsAnswer:
    """`ls --levels`: the rows `_levels` builds, as text and as JSON.
    `filtered` says a filter was asked for, so an empty answer names it."""
    levels = _levels(reports)
    doc = {"root": str(root.resolve()), "levels": levels}
    if not levels:
        lines = ["no jobs match" if filtered else f"no jobs under {root}"]
        return LsAnswer(document=doc, lines=lines, code=code)
    rows = [(str(level["jobs"]),
             "-" if level["newest_age_s"] is None else format_age(level["newest_age_s"]),
             level["method"] or "-", level["newest_job"]) for level in levels]
    widths = [max(len(h), *(len(row[i]) for row in rows))
              for i, h in enumerate(("JOBS", "NEWEST", "METHOD"))]
    head = "  ".join(h.ljust(w) for h, w in zip(("JOBS", "NEWEST", "METHOD"), widths))
    lines = [f"{head}  NEWEST JOB"]
    for *cells, label in rows:
        lines.append("  ".join(c.ljust(w) for c, w in zip(cells, widths)) + "  " + label)
    return LsAnswer(document=doc, lines=lines, code=code)


def list_jobs(request: LsRequest) -> LsAnswer:  # noqa: C901, PLR0912
    """One line per job: status, progress, energy, imaginary count, output
    age, label, and its attention flags after a `!`."""
    opts, statuses, since, method = request.opts, request.statuses, request.since, request.method
    attention, exclude, sort, levels = request.attention, request.exclude, request.sort, request.levels
    root = opts.root
    if not root.is_dir():
        return LsAnswer(code=EXIT_USAGE, error=f"no such directory: {root}")
    probe = liveness_probe(opts)
    refs = discover(root, exclude)
    snapshot = probe.snapshot([ref.path for ref in refs])
    now = time.time()
    reports = []
    for ref in refs:
        job = load_ref(ref, probe, snapshot, opts, now=now)
        r = build_report(job, now=now)
        if statuses is not None and r.status not in statuses:
            continue
        if attention and not r.attention:
            continue
        if since is not None and (r.last_output_age_s is None or r.last_output_age_s > since):
            continue
        if method is not None and method not in r.method.casefold():
            continue
        reports.append(r)

    if sort == "age":
        reports.sort(key=lambda r: (r.last_output_age_s is None, r.last_output_age_s or 0))
    elif sort == "status":
        reports.sort(key=lambda r: (_STATUS_ORDER[r.status], r.label))

    code = EXIT_JOB_BAD if any(r.status in BAD for r in reports) else EXIT_OK
    if levels:
        return _ls_levels(root, reports, code, request.filtered)
    jobs = []
    for r in reports:
        d = r.to_dict()
        del d["crash_lines"], d["criteria"]
        jobs.append(d)
    doc = {"root": str(root.resolve()), "jobs": jobs}
    if not reports:
        lines = ["no jobs" + (" match" if (statuses or attention or since or method)
                              else f" under {root}")]
        return LsAnswer(document=doc, lines=lines, code=code)
    # IMAG counts a job's FINAL frequencies only; an intermediate Hessian's
    # modes are explained by `show`, not tallied as the result.
    rows: list[tuple] = [(r.status, progress_text(r), _energy_cell(r),
             "-" if r.imaginary_freqs is None or r.freq_cycle is not None else str(len(r.imaginary_freqs)),
             "-" if r.last_output_age_s is None else format_age(r.last_output_age_s),
             r) for r in reports]
    widths = [max(len(h), *(len(row[i]) for row in rows))
              for i, h in enumerate(("STATUS", "PROGRESS", "ENERGY/Eh", "IMAG", "LAST"))]
    head = "  ".join(h.ljust(w) for h, w in zip(("STATUS", "PROGRESS", "ENERGY/Eh", "IMAG", "LAST"), widths))
    lines = [f"{head}  JOB"]
    for *cells, r in rows:
        # The label is printed whole: it is the handle the other commands take.
        line = "  ".join(c.ljust(w) for c, w in zip(cells, widths)) + "  " + r.label
        if r.attention:
            line += "  ! " + " ".join(r.flag_codes)
        lines.append(line)
    return LsAnswer(document=doc, lines=lines, code=code)


def handler(args: argparse.Namespace) -> Result:
    """One line per job under the root."""
    return _render(list_jobs(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
