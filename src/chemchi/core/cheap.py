"""A job's status from the end of its log, without reading the log in full.

A list row needs one fact -- where the job is in its life -- and this reads
the last `TAIL_BYTES` of the log for it, through the program's own parser
state and the same `compute_status` / `no_log_status` rule the full read asks:
one status rule, never a second copy of a termination or crash marker. A
marker before the tail is not seen, a CREST interrupt before the tail leaves
the abnormal-termination line reading failed rather than stopped, and a job
the liveness says is alive gets no cheap status at all. Those limits are the
price of reading a tail instead of the whole log.

What the tail gave is memoised by the log's identity, so an unchanged log
costs one `stat` per call. The status itself is recomputed from the memo, the
liveness and the clock every time, because QUIET depends on the output's age.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .commandjob import job_file
from .discovery import program_files
from .dispatch import new_parser
from .liveness import QUIET_AFTER_S, Liveness, resolved
from .parser import JobState
from .status import TERMINAL, Status, compute_status, no_log_status

# How much of a log's end the cheap status reads. A 4 KB first pass catches
# almost every normal/error termination line without regex-parsing 64 KB.
TAIL_BYTES = 64 * 1024
FAST_TAIL_BYTES = 4 * 1024
CHEAP_CACHE_VERSION = 1


def namespace_of(stem: str, program: str) -> str | None:
    """The xtb namespace a run's fixed-name files are under: a
    discovered run's stem IS its namespace, and the plain `xtb` stem means
    none."""
    return None if stem == program else stem


def newest_program_age(job_dir: Path, stem: str, program: str, now: float,
                       job_stem: str | None = None) -> float | None:
    """How long ago a run with no log last left a file, or None when it left
    none.

    Files no newer than the run's own job file belong to an earlier run: a job
    file written after them has not run. The job file is the one named
    by `job_stem` -- the stem discovery found it under -- while the fixed
    names it compares stay under the run's stem. Shared by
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
        # Persisted terminal answers keyed by log path string:
        # `(stamp, status_value, has_out)`.
        self._disk: dict[str, tuple[tuple, str, bool]] = {}
        self._disk_dirty = False

    def load_cache(self, path: Path) -> None:
        """Load persisted terminal cheap-status entries, ignoring any error."""
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(doc, dict) or doc.get("version") != CHEAP_CACHE_VERSION:
            return
        entries = doc.get("entries")
        if not isinstance(entries, dict):
            return
        valid = {s.value for s in TERMINAL}
        for key, item in entries.items():
            if (isinstance(key, str) and isinstance(item, list) and len(item) == 6
                    and item[4] in valid):
                stamp = (item[0], item[1], item[2], item[3])
                self._disk[key] = (stamp, item[4], bool(item[5]))

    def save_cache(self, path: Path) -> None:
        """Atomically persist terminal cheap-status entries when modified."""
        if not self._disk_dirty or not self._disk:
            return
        payload = {
            "version": CHEAP_CACHE_VERSION,
            "entries": {
                key: [stamp[0], stamp[1], stamp[2], stamp[3], status_val, has_out]
                for key, (stamp, status_val, has_out) in self._disk.items()
            },
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cheap-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, separators=(",", ":"))
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            self._disk_dirty = False
        except OSError:
            pass

    def _disk_hit(self, log_path: Path, program: str, liveness: Liveness,
                  stopped: bool) -> CheapAnswer | None:
        """Return a persisted terminal answer when the log's stat matches."""
        cached = self._disk.get(str(log_path))
        if cached is None:
            return None
        try:
            st = log_path.stat()
        except OSError:
            return None
        stamp = (st.st_ino, st.st_size, st.st_mtime, program)
        if cached[0] != stamp:
            return None
        status = Status(cached[1])
        if status in (Status.FINISHED, Status.FAILED):
            return CheapAnswer(status, cached[2])
        if status is Status.STOPPED and not liveness.queued and (
                liveness.alive is False or stopped):
            return CheapAnswer(status, cached[2])
        return None

    def answer(self, job_dir: Path, stem: str, program: str,  # noqa: PLR0913
               log_name: str | None, liveness: Liveness,
               now: float | None = None, quiet_after: float = QUIET_AFTER_S,
               tail_bytes: int = TAIL_BYTES,
               job_stem: str | None = None) -> CheapAnswer | None:
        """The Job's status from its log's tail, or None when it needs a full
        read (its liveness says it is alive).

        An xtb or CREST run with no log is answered from its files' ages, as
        `Job.refresh` answers it. `job_stem` is the stem its job file is named
        by when discovery renamed the run."""
        now = time.time() if now is None else now
        liveness = resolved(liveness, job_dir, stem, program)
        if liveness.alive:
            return None
        stopped = (job_dir / f"{stem}.stopped").is_file()
        if program in ("xtb", "crest") and log_name is None:
            age = newest_program_age(job_dir, stem, program, now, job_stem)
            status = no_log_status(liveness, age, quiet_after)
            if stopped and not (
                    status in (Status.FINISHED, Status.QUEUED)
                    or (status is Status.RUNNING and liveness.alive)):
                status = Status.STOPPED
            return CheapAnswer(status, False)
        log_path = job_dir / (log_name or f"{stem}.out")
        if tail_bytes == TAIL_BYTES and self._disk:
            hit = self._disk_hit(log_path, program, liveness, stopped)
            if hit is not None:
                return hit
        state = self._tail_state(job_dir, stem, program, log_name, tail_bytes,
                                 job_stem)
        state.stopped_marker = stopped
        status = compute_status(state, liveness, now, quiet_after)
        if status in TERMINAL and state.has_out and tail_bytes == TAIL_BYTES:
            memo = self._tails.get(str(log_path))
            if memo is not None:
                entry = (memo[0], status.value, state.has_out)
                if self._disk.get(str(log_path)) != entry:
                    self._disk[str(log_path)] = entry
                    self._disk_dirty = True
        return CheapAnswer(status, state.has_out)

    def status(self, job_dir: Path, stem: str, program: str,  # noqa: PLR0913
               log_name: str | None, liveness: Liveness,
               now: float | None = None, quiet_after: float = QUIET_AFTER_S,
               tail_bytes: int = TAIL_BYTES,
               job_stem: str | None = None) -> Status | None:
        """`answer`'s status alone: None when the Job needs a full read."""
        answer = self.answer(job_dir, stem, program, log_name, liveness,
                             now=now, quiet_after=quiet_after,
                             tail_bytes=tail_bytes, job_stem=job_stem)
        return None if answer is None else answer.status

    def _read_tail(self, path: Path, size: int, n_bytes: int) -> tuple[bytes, bool]:
        try:
            with open(path, "rb") as f:
                start = max(0, size - n_bytes)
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
            return data, True
        except OSError:
            return b"", False

    def _tail_state(self, job_dir: Path, stem: str, program: str,  # noqa: PLR0913
                    log_name: str | None, tail_bytes: int,
                    job_stem: str | None = None) -> JobState:
        """A fresh program state fed with the last complete lines of the log
        (and only those), or an empty state when there is no log."""
        path = job_dir / (log_name or f"{stem}.out")
        try:
            st = path.stat()
        except OSError:
            state = new_parser(job_dir, stem, program, log_name, job_stem).state
            state.has_out = False
            state.mtime = None
            return state
        stamp = (st.st_ino, st.st_size, st.st_mtime, program)
        memo = self._tails.get(str(path))
        if memo is not None and memo[0] == stamp:
            return memo[1]
        # Fast first pass: check the last 4 KB for a definitive terminal line
        # before paying to regex-parse the full 64 KB tail.
        if st.st_size > FAST_TAIL_BYTES and tail_bytes > FAST_TAIL_BYTES:
            fast_data, ok = self._read_tail(path, st.st_size, FAST_TAIL_BYTES)
            if ok and fast_data:
                fast_parser = new_parser(job_dir, stem, program, log_name, job_stem)
                fast_state = fast_parser.state
                fast_state.has_out = True
                fast_state.inode = st.st_ino
                fast_state.mtime = st.st_mtime
                fast_parser.feed_text(fast_data.decode("utf-8", errors="replace"))
                if (fast_state.normal_completion or fast_state.crashed_marker
                        or fast_state.neb.lost_image is not None):
                    self._tails[str(path)] = (stamp, fast_state)
                    return fast_state
        data, read_ok = self._read_tail(path, st.st_size, tail_bytes)
        parser = new_parser(job_dir, stem, program, log_name, job_stem)
        state = parser.state
        state.has_out = True
        state.inode = st.st_ino
        state.mtime = st.st_mtime
        if data:
            parser.feed_text(data.decode("utf-8", errors="replace"))
        if read_ok:
            self._tails[str(path)] = (stamp, state)
        return state
