"""A job's status from the end of its log, without reading the log in full.

The TUI's list used to read every output end to end to answer "where is this
job in its life". On a real tree that is minutes of one core after a parser
change and a busy interpreter every few seconds, for rows whose only fact is
the status. The cheap status reads the last `TAIL_BYTES` of the log instead,
feeds them to the program's own parser state, and asks the same
`compute_status` / `no_log_status` rule the full read asks -- one status rule,
never a second copy of a termination or crash marker.

Where it may differ from a full read, by decision (#204):

- a crash marker that appears only before the tail is not seen, so a log that
  crashed and later printed a normal termination reads finished here and
  failed from a full read;
- a CREST ``received SIGTERM`` line only before the tail is not seen, so the
  abnormal-termination line after it reads failed here and stopped from a
  full read (the full read knows the interrupt stopped the run, not crashed
  it);
- a job the liveness says is alive gets no cheap status at all: its Phase,
  convergence and summary need the full read.

What the tail gave is memoised by the log's identity, so an unchanged log
costs one `stat` per call. The status itself is recomputed from the memo, the
liveness and the clock every time, because QUIET depends on the output's age.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from .commandjob import job_file
from .discovery import program_files
from .liveness import Liveness, resolved
from .parser import JobState, new_state
from .status import QUIET_AFTER_S, Status, compute_status, no_log_status

# How much of a log's end the cheap status reads. On the reference tree the
# last 64 KB of every output cost 0.005 s together.
TAIL_BYTES = 64 * 1024


def namespace_of(stem: str, program: str) -> str | None:
    """The xtb namespace a run's fixed-name files are under (D2, D4): a
    discovered run's stem IS its namespace, and the plain `xtb` stem means
    none."""
    return None if stem == program else stem


def newest_program_age(job_dir: Path, stem: str, program: str, now: float,
                       job_stem: str | None = None) -> float | None:
    """How long ago a run with no log last left a file, or None when it left
    none (D8).

    Files no newer than the run's own job file belong to an earlier run: a job
    file written after them has not run (D4). The job file is the one named
    by `job_stem` -- the stem discovery found it under -- while the fixed
    names it compares stay under the run's stem (#233). Shared by
    `Job.refresh` and the cheap status so a run with no log reads the same
    either way."""
    job_mtime = None
    try:
        job_mtime = job_file(job_dir, job_stem or stem, program).stat().st_mtime
    except OSError:
        pass
    newest = None
    for path in program_files(job_dir, program, namespace_of(stem, program)):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if job_mtime is not None and mtime <= job_mtime:
            continue
        if newest is None or mtime > newest:
            newest = mtime
    return None if newest is None else now - newest


@dataclass(frozen=True)
class CheapAnswer:
    """What the cheap rule answered: the status and whether the Job has a log
    (which a row's file name reads even when the job is not read in full)."""
    status: Status
    has_out: bool


class CheapStatus:
    """One TUI's memo of what each log's tail gave.

    The entry is keyed by the log's path and its `(inode, size, mtime,
    program)`, so replacing, truncating or appending to the log is a fresh
    answer while an unchanged log is not read again. One entry per log keeps
    the memo bounded by the tree's jobs."""

    def __init__(self) -> None:
        self._tails: dict[str, tuple[tuple, JobState]] = {}

    def answer(self, job_dir: Path, stem: str, program: str,
               log_name: str | None, liveness: Liveness,
               now: float | None = None, quiet_after: float = QUIET_AFTER_S,
               tail_bytes: int = TAIL_BYTES,
               job_stem: str | None = None) -> CheapAnswer | None:
        """The Job's status from its log's tail, or None when it needs a full
        read (its liveness says it is alive).

        An xtb or CREST run with no log is answered from its files' ages, as
        `Job.refresh` answers it. `job_stem` is the stem its job file is named
        by when discovery renamed the run (#233)."""
        now = time.time() if now is None else now
        liveness = resolved(liveness, job_dir, stem, program)
        if liveness.alive:
            return None
        if program in ("xtb", "crest") and log_name is None:
            age = newest_program_age(job_dir, stem, program, now, job_stem)
            return CheapAnswer(no_log_status(liveness, age, quiet_after), False)
        state = self._tail_state(job_dir, stem, program, log_name, tail_bytes,
                                 job_stem)
        return CheapAnswer(
            compute_status(state, liveness, now, quiet_after), state.has_out)

    def status(self, job_dir: Path, stem: str, program: str,
               log_name: str | None, liveness: Liveness,
               now: float | None = None, quiet_after: float = QUIET_AFTER_S,
               tail_bytes: int = TAIL_BYTES,
               job_stem: str | None = None) -> Status | None:
        """`answer`'s status alone: None when the Job needs a full read."""
        answer = self.answer(job_dir, stem, program, log_name, liveness,
                             now=now, quiet_after=quiet_after,
                             tail_bytes=tail_bytes, job_stem=job_stem)
        return None if answer is None else answer.status

    def _tail_state(self, job_dir: Path, stem: str, program: str,
                    log_name: str | None, tail_bytes: int,
                    job_stem: str | None = None) -> JobState:
        """A fresh program state fed with the last complete lines of the log
        (and only those), or an empty state when there is no log."""
        path = job_dir / (log_name or f"{stem}.out")
        try:
            st = path.stat()
        except OSError:
            state = new_state(job_dir, stem, program, log_name, job_stem)
            state.has_out = False
            state.mtime = None
            return state
        stamp = (st.st_ino, st.st_size, st.st_mtime, program)
        memo = self._tails.get(str(path))
        if memo is not None and memo[0] == stamp:
            return memo[1]
        data = b""
        try:
            with open(path, "rb") as f:
                start = max(0, st.st_size - tail_bytes)
                f.seek(start)
                data = f.read()
            if start > 0:
                # The first byte may sit inside a line (and inside a
                # multi-byte character); the first complete line starts
                # after the next newline.
                newline = data.find(b"\n")
                data = b"" if newline == -1 else data[newline + 1:]
            end = data.rfind(b"\n")
            data = b"" if end == -1 else data[:end + 1]
        except OSError:
            data = b""
        state = new_state(job_dir, stem, program, log_name, job_stem)
        state.has_out = True
        state.inode = st.st_ino
        state.mtime = st.st_mtime
        if data:
            state.feed_text(data.decode("utf-8", errors="replace"))
        self._tails[str(path)] = (stamp, state)
        return state
