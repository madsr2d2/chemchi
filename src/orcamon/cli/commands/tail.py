"""`orcamon tail`: the last lines of the output, optionally filtered.
Everything about this command lives here."""
from __future__ import annotations

import argparse

import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from ...core.job import Job
from ...core.parser import READ_CHUNK_BYTES
from ..constants import TAIL_CAP
from ._shared import Answer, Command, Result, UsageError, job_exit, job_argument, output, Kind

NAME = "tail"
HELP = "the last lines of the output, optionally filtered"
EXAMPLE = "orcamon tail opt/ts --grep 'FINAL SINGLE'"


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("-n", type=int, default=40, metavar="N", dest="n",
                   help=f"lines (default: %(default)s, at most {TAIL_CAP})")
    p.add_argument("--grep", metavar="REGEX",
                   help="only lines matching REGEX; the whole output is searched")
    output(p, lines=False)


def last_lines(path: Path, n: int, block: int = 65536) -> list[str]:
    """The last `n` complete-or-not lines of a file, read backwards in blocks
    so an 85 MB output costs a few reads."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= n:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            data = f.read(step) + data
    lines = data.decode("utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:] if n else []


def grep_lines(path: Path, rx: "re.Pattern[str]", keep: int) -> list[str]:
    """Every line of `path` matching `rx`, streamed in bounded chunks, the
    last `keep` of them. Bounded memory: one chunk plus the kept lines."""
    kept: deque = deque(maxlen=keep)
    with open(path, "rb") as f:
        carry = b""
        while True:
            block = f.read(READ_CHUNK_BYTES)
            if not block:
                break
            data = carry + block
            cut = data.rfind(b"\n")
            if cut == -1:
                carry = data
                continue
            text = data[: cut + 1].decode("utf-8", errors="replace")
            carry = data[cut + 1 :]
            for line in text.split("\n")[:-1]:
                if rx.search(line):
                    kept.append(line)
        if carry:
            line = carry.decode("utf-8", errors="replace")
            if rx.search(line):
                kept.append(line)
    return list(kept)


@dataclass(frozen=True)
class TailRequest:
    """`tail`: the job, the line count and the pattern lines must match."""
    job: Job
    count: int
    pattern: str | None


class TailAnswer(Answer):
    """`tail`'s answer: the lines, as a document and as text."""


def _read(args, job: Job) -> TailRequest:
    return TailRequest(job=job, count=args.n, pattern=args.grep)


def _render(answer: TailAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code,
                  kind=Kind.UNCAPPED)


def tail_lines(request: TailRequest) -> TailAnswer:
    """The last lines of the job's output, or the last lines matching the
    pattern."""
    job, count, pattern = request.job, request.count, request.pattern
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    n = max(0, min(count, TAIL_CAP))
    if pattern:
        try:
            rx = re.compile(pattern)
        except re.error as exc:
            raise UsageError(f"bad --grep pattern: {exc}") from None
        lines = grep_lines(job.out_path, rx, n) if n else []
    else:
        lines = last_lines(job.out_path, n)
    return TailAnswer(document={"job": job.label, "lines": lines}, lines=lines,
                      code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    return _render(tail_lines(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
