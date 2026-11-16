"""`orcamon errors`: ORCA error and QM2-error lines with context. Everything
about this command lives here."""
from __future__ import annotations

import argparse

import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from ...core.job import Job
from ...core.parser import (
    CRASH_RE, LOST_IMAGE_RE, OPT_MAXITER_RE, QM2_ERROR_RE, READ_CHUNK_BYTES,
)
from ._shared import Answer, Command, Result, UsageError, job_exit, orca_only, job_argument, output

NAME = "errors"
HELP = "ORCA error and QM2-error lines with context"
EXAMPLE = "orcamon errors opt/ts --context 5"

ERRORS_SHOWN = 20

ERRORS_RE = re.compile(f"{CRASH_RE.pattern}|{QM2_ERROR_RE.pattern}"
                       f"|{OPT_MAXITER_RE.pattern}|{LOST_IMAGE_RE.pattern}")


def add_arguments(p: argparse.ArgumentParser) -> None:
    job_argument(p)
    p.add_argument("--context", type=int, default=3, metavar="N", help="lines around each match (default: %(default)s)")
    output(p)


def scan_errors(path: Path, context: int, keep: int = ERRORS_SHOWN) -> tuple[list[dict], int, int]:  # noqa: C901, PLR0915
    """Every crash-marker and QM2-error line in the file, read in bounded
    chunks with a ring buffer for the lines before each match. Returns the
    first `keep` crash matches followed by QM2 matches up to `keep` in all,
    the crash count and the QM2-error count. Memory stays bounded on an
    85 MB output: one chunk, `context` lines behind, the kept matches."""
    before: deque = deque(maxlen=max(0, context))
    crashes: list[dict] = []
    qm2: list[dict] = []
    open_after: list[dict] = []
    n_crash = n_qm2 = 0
    line_no = 0

    def take(line: str) -> None:
        nonlocal n_crash, n_qm2
        for m in open_after:
            m["after"].append(line)
        open_after[:] = [m for m in open_after if len(m["after"]) < context]
        if ERRORS_RE.search(line):
            kind = "qm2" if QM2_ERROR_RE.search(line) else "crash"
            match = {"line": line_no, "kind": kind, "text": line, "before": list(before), "after": []}
            lost = LOST_IMAGE_RE.search(line)
            if lost is not None:
                # The image's own xtb error, beside the output: why its GBW
                # file was never written.
                image = path.parent / f"{lost.group(1)}_im{lost.group(2)}.xtberr"
                try:
                    text = image.read_text().strip()
                except OSError:
                    text = ""
                if text:
                    match["xtb_error"] = {"file": image.name, "text": text}
            if kind == "crash":
                n_crash += 1
                target = crashes
            else:
                n_qm2 += 1
                target = qm2
            if len(target) < keep:
                target.append(match)
                if context:
                    open_after.append(match)
        before.append(line)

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
            lines = text.split("\n")[:-1]
            if not open_after and not ERRORS_RE.search(text):
                # Nothing here: only the ring buffer needs the chunk's end.
                line_no += len(lines)
                before.extend(lines[-context:] if context else [])
                continue
            for line in lines:
                line_no += 1
                take(line)
        if carry:
            line_no += 1
            take(carry.decode("utf-8", errors="replace"))
    shown = crashes + qm2[: max(0, keep - len(crashes))]
    return shown, n_crash, n_qm2


@dataclass(frozen=True)
class ErrorsRequest:
    """`errors`: the job and the lines of context around each match."""
    job: Job
    context: int


class ErrorsAnswer(Answer):
    """`errors`'s answer: the matches and their counts, as a document and as
    lines."""


def _read(args, job: Job) -> ErrorsRequest:
    return ErrorsRequest(job=job, context=args.context)


def _render(answer: ErrorsAnswer) -> Result:
    return Result(doc=answer.document, lines=answer.lines, code=answer.code)


def find_errors(request: ErrorsRequest) -> ErrorsAnswer:
    """The job's error lines with their context."""
    job, context = request.job, request.context
    orca_only(job, "errors")
    if job.out_path is None:
        raise UsageError(f"no log found for {job.label}")
    if not job.out_path.exists():
        raise UsageError(f"no output yet: {job.out_path}")
    matches, n_crash, n_qm2 = scan_errors(job.out_path, max(0, context))
    doc = {"job": job.label, "crash_count": n_crash, "qm2_error_count": n_qm2, "matches": matches}
    lines = [f"{n_crash} error line{'s' if n_crash != 1 else ''}, "
             f"{n_qm2} QM2 error{'s' if n_qm2 != 1 else ''} in {job.out_path.name}"]
    for m in matches:
        lines.append(f"--- line {m['line']} ({m['kind']})")
        for line in m["before"]:
            lines.append(f"  {line}")
        lines.append(f"> {m['text']}")
        if m.get("xtb_error"):
            lines.append(f"> {m['xtb_error']['file']}: {m['xtb_error']['text']}")
        for line in m["after"]:
            lines.append(f"  {line}")
    hidden = n_crash + n_qm2 - len(matches)
    if hidden > 0:
        lines.append(f"({hidden} further matches not shown)")
    return ErrorsAnswer(document=doc, lines=lines, code=job_exit(job))


def handler(args: argparse.Namespace, job: Job) -> Result:
    return _render(find_errors(_read(args, job)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler, takes_job=True)
