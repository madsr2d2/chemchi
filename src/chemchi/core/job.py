"""One ORCA job as the monitor tracks it: its parsed output, its parsed
input, how it stands and what about it needs attention. No Textual here --
the TUI and the CLI hold the same objects."""
from __future__ import annotations

import copy
import shlex
import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import cast

from .cheap import newest_program_age
from .commandjob import job_file, read_job_file
from .crestlog import crest_input
from .discovery import JobRef, refs_in, relative_label
from .dispatch import new_parser
from .geometry import FileGeometry, read_xyz, xyz_atom_count
from .liveness import QUIET_AFTER_S, Liveness, resolved
from .orca_input import JobInput, input_qm_atoms, read_input
from .parser import JobState, Parser, update_job, Program
from .paths import frames, supplied_pool_charge
from .status import (
    PROGRAM_NAMES, Flag, Status, attention, compute_status, no_log_status,
)
from .crestlog import CrestState
from .xtblog import XtbState, attach_scan, xtb_input

# The most of an input file the pop-up reads, and the line a cut file ends
# with. A file of exactly this size is whole.
INPUT_TEXT_LIMIT = 1024 * 1024
INPUT_TRUNCATED_LINE = "\n… truncated at 1 MiB"


@dataclass(frozen=True)
class InputText:
    """What an input pop-up shows: the title, the text and how it was got.

    `error` is a short reason (the `OSError`'s `strerror`) when the file
    exists but cannot be read; `text` is then empty and `truncated` false.
    `truncated` says the text was cut at `INPUT_TEXT_LIMIT` bytes and ends
    with `INPUT_TRUNCATED_LINE`."""

    title: str
    text: str
    truncated: bool = False
    error: str | None = None


# The fields of a parsed record that are never copied into a snapshot: a
# geometry's atoms are replaced by the parser, never changed in place, and a
# pending edit recognises the geometry it was made on by the identity of that
# list, so a snapshot shares them.
SHARED_FIELDS = frozenset({"atoms", "start_atoms"})


# A container this short is compared by what it holds when a record is asked
# whether it changed; a longer one by its identity and length.
_MARKED_WHOLE = 64


def _is_record(value) -> bool:
    return is_dataclass(value) and not isinstance(value, type)


def _mark(value, shared: bool = False):
    """What tells that a value a parser fills in place has changed since it
    was last copied: a record's fields, a short container's elements, a long
    one's identity and length, and a shared field's identity."""
    if shared:
        return id(value)
    if _is_record(value):
        return (id(value), *(_mark(getattr(value, item.name), item.name in SHARED_FIELDS)
                             for item in fields(value)))
    items: Iterable
    if isinstance(value, dict):
        items = value.values()
    elif isinstance(value, (deque, list, set)):
        items = value
    else:
        return value
    first = next(iter(items), None)
    if _is_record(first) or len(value) <= _MARKED_WHOLE:
        return (id(value), len(value), *(_mark(item) for item in items))
    return (id(value), len(value))


class _Clones:
    """The copies of the records a Job's containers hold, kept from one
    publish to the next. A parser fills such a record in place
    while its cycle prints, so a snapshot holds a copy of it; a record that
    has not changed since the last publish keeps the copy it had, so a pane
    that follows a point by identity sees a new one only when it changed. One
    record is one copy within a publish, wherever the state names it."""

    def __init__(self, previous: _Clones | None = None):
        self._previous = previous._kept if previous is not None else {}
        self._kept: dict[int, tuple] = {}

    def of(self, record):
        key = id(record)
        kept = self._kept.get(key)
        if kept is not None:
            return kept[2]
        mark = _mark(record)
        earlier = self._previous.get(key)
        if earlier is not None and earlier[0] is record and earlier[1] == mark:
            clone = earlier[2]
        else:
            clone = _frozen_record(record, self)
        self._kept[key] = (record, mark, clone)
        return clone


def _copied(value, clones: _Clones):
    """A copy of a container a parser changes in place, so a reader iterating
    the copy cannot be broken by the parser's next append, holding a copy of
    each record in it."""
    if isinstance(value, (deque, list, set)):
        if _is_record(next(iter(value), None)):
            members = [clones.of(item) if _is_record(item) else item for item in value]
            if isinstance(value, deque):
                return deque(members, maxlen=value.maxlen)
            return type(value)(members)
        return copy.copy(value)
    if isinstance(value, dict):
        return {key: clones.of(item) if _is_record(item) else _copied(item, clones)
                for key, item in value.items()}
    if _is_record(value):
        return _frozen_record(value, clones)
    return value


def _frozen_record(record, clones: _Clones):
    """A copy of a parsed record whose containers are copies, recursively
    through the records it holds."""
    clone = copy.copy(record)
    for item in fields(record):
        if item.name not in SHARED_FIELDS:
            object.__setattr__(clone, item.name, _copied(getattr(record, item.name), clones))
    return clone


class _Detached:
    """The parser slot of a snapshot: the copied record and nothing to parse
    with."""

    def __init__(self, state: JobState):
        self.state = state


class Job:
    def __init__(self, job_dir: Path, stem: str, root: Path, label: str | None = None,  # noqa: PLR0913
                 program: str = "orca", log: str | None = None,
                 job_stem: str | None = None):
        self.parser: Parser = new_parser(job_dir, stem, program, log, job_stem)
        self.label = label if label is not None else relative_label(root, job_dir)
        self.status: Status = Status.NOT_RUN
        self.flags: list[Flag] = []
        self.liveness: Liveness | None = None
        self.wall_time_s: float | None = None
        self.input: JobInput | None = None
        # The QM region the input names, kept as the same object while
        # the input is unchanged so the pane can compare by identity.
        self.input_qm: set | None = None
        self._input_mtime: tuple | None = None
        # ((path, mtime_ns, size), count) of the input's *xyzfile, so a
        # re-scan does not reopen an unchanged file.
        self._xyz_count: tuple | None = None
        # The geometry to show when the log prints none (`file_geometry`),
        # and the file stamp it was read at.
        self.file_geometry: FileGeometry | None = None
        self._file_stamp: tuple | None = None
        # `paths.reaction_path`'s cache -- (signature, PathView) -- and
        # `paths.live_path`'s, keyed on the ensemble file's stamp.
        self.path_view: tuple | None = None
        self.live_view: tuple | None = None
        # False until a full read of job.out has finished: until then the
        # state is not a full state. A Job that has only the cheap status is
        # not parsed; `status_known` says it has a status fact all the same.
        self.parsed = False
        # True once a scan has given this Job a status -- from a full read or
        # from the cheap rule. The row, the delete refusal and a focus
        # all need nothing more.
        self.status_known = False
        # Held by the scan thread while it mutates `state`. The UI never takes
        # it: it renders `snapshot`, because iterating a deque
        # another thread is appending to raises.
        self.lock = threading.Lock()
        # What the panes render: a copy of this Job as its last full read left
        # it, published by `publish` under `lock` and replaced as a whole, so a
        # reader holding it sees one read's state. None until a full read has
        # been published, and again after the full state goes.
        self.snapshot: Job | None = None
        self._clones: _Clones | None = None

    def publish(self) -> None:
        """Publish a snapshot of this Job as it stands, under its lock. The
        scan calls it after a full read; the reference swap is what a reader
        on another thread sees."""
        with self.lock:
            snapshot = object.__new__(JobSnapshot)
            snapshot.__dict__.update(self.__dict__)
            del snapshot.__dict__["path_view"], snapshot.__dict__["live_view"]
            snapshot.origin = self
            clones = _Clones(self._clones)
            # A snapshot's parser only carries the copied record: nothing
            # parses with it, so it is not a `Parser`.
            snapshot.parser = cast(Parser, _Detached(_frozen_record(self.state, clones)))
            self._clones = snapshot._clones = clones
            snapshot.flags = list(self.flags)
            snapshot.lock = threading.Lock()
            snapshot.snapshot = None
            self.snapshot = snapshot

    @classmethod
    def from_ref(cls, ref: JobRef, root: Path) -> Job:
        """The Job a discovered ref names, carrying its program, log and the
        stem its job file is named by."""
        return cls(ref.path, ref.stem, root, label=ref.label,
                   program=ref.program, log=ref.log, job_stem=ref.job_stem)

    @property
    def state(self) -> JobState:
        """The parsed record this job's parser fills."""
        return self.parser.state

    @state.setter
    def state(self, record: JobState) -> None:
        """Replace the record, as a caller that read one elsewhere does."""
        self.parser.state = record

    def charge_and_mult(self) -> tuple:
        """The job's whole-system total charge and multiplicity: a multilayer
        input's `total` layer, the input's own otherwise, and `(None, None)`
        when the job has no input or its input does not say. A supplied pool
        has no job input; its provenance carries the molecule's own, which the
        plan wrote from the partner's draft."""
        if self.input is None:
            return supplied_pool_charge(self.state.path)
        if self.input.multilayer:
            return self.input.layers.get("total", (None, None))
        return self.input.charge, self.input.mult

    def set_log(self, log: str | None) -> None:
        """Point the job at the log a re-listing found for it.

        A run's log may only be found after the job was built (it was launched
        since), so the state is reset to its own fresh contents --
        what was parsed belonged to another file."""
        if log == self.state.log_name:
            return
        self.state.log_name = log
        self.parser.reset_for_restart()
        self.state.offset = 0
        self.state.inode = None
        self.state.has_out = False
        self.parsed = False
        self.snapshot = None
        self._clones = None

    @property
    def out_path(self) -> Path | None:
        return self.state.log_path()

    @property
    def inp_path(self) -> Path:
        return self.state.path / f"{self.state.stem}.inp"

    @property
    def file(self) -> Path:
        """The file that stands for this job on a command line: its input for
        ORCA, the job file that commands an xtb or CREST run with no log yet,
        and the log (or, with none yet, its directory) for a run.

        The job file is found by the stem it is named by, not the run's stem
        discovery may have renamed."""
        if self.state.program == Program.ORCA:
            return self.inp_path
        if self.out_path is None:
            path = job_file(self.state.path, self.state.file_stem, self.state.program)
            if path.is_file():
                return path
        return self.out_path if self.out_path is not None else self.state.path

    @property
    def shown_file(self) -> str:
        """The file the job list names for this job: its log once there
        is one, else its input or job file, else the file a log-less run is
        drawn from, else `-`."""
        if self.state.program == Program.ORCA:
            if self.state.has_out:
                path = self.state.log_path()
                if path is not None:
                    return path.name
            return self.inp_path.name
        if self.state.log_name is not None:
            return self.state.log_name
        path = job_file(self.state.path, self.state.file_stem, self.state.program)
        if path.is_file():
            return path.name
        if self.file_geometry is not None and " " not in self.file_geometry.source:
            return self.file_geometry.source
        return "-"

    def input_text(self) -> InputText | None:
        """The job's input file as a pop-up shows it, or None when the job has
        no input to show.

        ORCA's input is `<stem>.inp`; an xtb or CREST run's is the job file
        `job_file` picks by the stem the file is named by (`<file stem>.xtb`,
        or a CREST `<file stem>.toml` when it reads as one and `<file
        stem>.crest` otherwise). Only a CREST run with no job file on
        disk falls back to the TOML CREST echoed into its log, titled
        `<log name> (echoed TOML)`; a file on disk always wins.

        At most `INPUT_TEXT_LIMIT` bytes are read; a longer file's text ends
        with `INPUT_TRUNCATED_LINE` and `truncated` is true. Bytes decode as
        UTF-8 with replacement, so a binary file never raises. A file that
        exists but cannot be read gives its reason in `error`, never an
        exception."""
        if self.state.program == Program.ORCA:
            path = self.inp_path
        elif self.state.program == Program.XTB:
            path = job_file(self.state.path, self.state.file_stem, "xtb")
        else:
            path = job_file(self.state.path, self.state.file_stem, "crest")
            if not path.is_file():
                echo = self.state.crest.toml_text
                log_name = self.state.log_name
                if not echo or log_name is None:
                    return None
                return InputText(f"{log_name} (echoed TOML)", echo)
        title = path.name
        try:
            size = path.stat().st_size
            with path.open("rb") as f:
                data = f.read(INPUT_TEXT_LIMIT)
        except FileNotFoundError:
            return None
        except OSError as exc:
            return InputText(title, "", error=exc.strerror or str(exc))
        truncated = size > INPUT_TEXT_LIMIT
        text = data.decode("utf-8", errors="replace")
        if truncated:
            text += INPUT_TRUNCATED_LINE
        return InputText(title, text, truncated)

    def _discover_log(self) -> None:
        """Re-check the job's folder for an xtb or CREST log that appeared
        after the Job was constructed (for example when `wait` started right
        after `run` launched the process)."""
        for ref in refs_in(self.state.path, self.state.path):
            if ref.program != self.state.program or ref.log is None:
                continue
            if (ref.stem == self.state.stem
                    or (self.state.job_stem is not None
                        and ref.job_stem == self.state.job_stem)
                    or (self.state.program == Program.CREST
                        and self.state.job_stem is None)):
                self.set_log(ref.log)
                return

    def refresh(  # noqa: C901, PLR0912
        self, liveness: Liveness, now: float | None = None, quiet_after: float = QUIET_AFTER_S,
    ) -> None:
        """Read what the output gained since last time and re-derive the
        status and flags. `liveness` is this job's entry from the refresh's
        one probe snapshot (`liveness.lookup`)."""
        now = time.time() if now is None else now
        with self.lock:
            # A probe that cannot tell leaves the pid `run` recorded as the
            # only evidence: a definite probe answer wins. It is settled
            # before the output is read, so a process found gone has already
            # written its last line: read first, a program that ends between
            # the two would read STOPPED.
            liveness = resolved(liveness, self.state.path, self.state.stem,
                                self.state.program)
            if self.state.program != Program.ORCA and self.state.log_name is None:
                self._discover_log()
            self._read_input()
            update_job(self.parser)
            # An xtb optimisation's per-cycle geometries live in its
            # `xtbopt.log`, a CREST `ancopt`'s in its `crestopt.log`; neither
            # is in the log itself.
            if self.state.program == Program.XTB and self.state.log_name is not None:
                namespace = self.state.xtb.namespace
                name = f"{namespace}.xtbopt.log" if namespace else "xtbopt.log"
                self._attach_xtb_frames(name)
                if self.state.xtb.scan:
                    # The xtb parser built an `XtbState` for this job.
                    attach_scan(cast(XtbState, self.state))
            elif self.state.program == Program.CREST and self.state.points:
                self._attach_xtb_frames("crestopt.log")
            # An xtb or CREST run with no command line in its log has never
            # run: its identity is the job file that would start it.
            if self.state.program in ("xtb", "crest"):
                command_state = self.state
                if self.state.command_line is None:
                    tokens = read_job_file(
                        job_file(self.state.path, self.state.file_stem,
                                 self.state.program),
                        self.state.program)
                    if tokens is not None:
                        command_state = new_parser(self.state.path, self.state.stem,
                                                   self.state.program,
                                                   job_stem=self.state.job_stem).state
                        command_state.command_line = shlex.join(tokens)
                if self.state.program == Program.XTB:
                    self.input = xtb_input(cast(XtbState, command_state))
                else:
                    self.input = crest_input(cast(CrestState, command_state))
            self.liveness = liveness
            no_log = self.state.program != Program.ORCA and self.state.log_name is None
            if no_log:
                self.status = no_log_status(liveness, self._newest_program_age(now), quiet_after)
                # The marker counts only when no live or queued process is
                # found: a job the person restarted some other way is running
                # again.
                # File age alone isn't a live process, so under `mtime` the
                # marker still wins over a fresh file.
                if self.state.stopped_marker and not (
                        self.status in (Status.FINISHED, Status.QUEUED)
                        or (self.status is Status.RUNNING and liveness.alive)):
                    self.status = Status.STOPPED
            else:
                self.status = compute_status(self.state, liveness, now, quiet_after)
            if self.state.wall_time_s is not None:
                self.wall_time_s = self.state.wall_time_s
            elif liveness.alive and liveness.since is not None:
                self.wall_time_s = now - liveness.since
            else:
                self.wall_time_s = None
            self.flags = attention(self.state, self.input, self.status, now)
            if no_log and self.status is not Status.NOT_RUN:
                self.flags.append(Flag("no_log",
                    "no log found: status from processes and file ages, not from "
                    f"{PROGRAM_NAMES[self.state.program]}'s termination line"))
            self._update_file_geometry()
            self.parsed = True
            self.status_known = True

    def set_cheap(self, status: Status, liveness: Liveness,
                  has_out: bool = False) -> None:
        """Take the cheap status: a row's fact, and what the delete
        refusal reads, without a full read.

        `has_out` is the cheap rule's answer to whether a log is there, which
        a row's Shown file reads. The Job keeps no full state, so `parsed`
        stays False and there are no attention flags: those need the output,
        and only the opened Job and a running one are read for them."""
        self.liveness = liveness
        self.status = status
        self.flags = []
        self.wall_time_s = None
        self.state.has_out = has_out
        self.parsed = False
        self.snapshot = None
        self._clones = None
        self.status_known = True

    def release(self) -> None:
        """Drop the full state of a Job that is neither opened nor running,
        keeping its identity and its status.

        The caller writes the cache entry first, so the next full read resumes
        from it rather than parsing the output from zero. The state object is
        replaced, not emptied, so nothing derived from the old contents can
        outlive it."""
        has_out = self.state.has_out
        self.parser = new_parser(self.state.path, self.state.stem,
                                 self.state.program, self.state.log_name,
                                 self.state.job_stem)
        # Whether a log is there is the row's fact (its Shown file), not
        # part of the full state: keeping it keeps the row as it was.
        self.state.has_out = has_out
        self.input = None
        self._input_mtime = None
        self.input_qm = None
        self._xyz_count = None
        self.file_geometry = None
        self._file_stamp = None
        self.path_view = None
        self.live_view = None
        self.flags = []
        self.wall_time_s = None
        self.parsed = False
        self.snapshot = None
        self._clones = None

    def _attach_xtb_frames(self, name: str) -> None:
        """Give an xtb optimisation's cycles the frames of its own
        `xtbopt.log`, or a CREST `ancopt`'s the frames of its `crestopt.log`.

        Frame c - 1 is cycle c, by number, so a later refresh or a state
        restored from the cache gives each cycle its own frame, never
        the next unclaimed one. Measured on xtb 6.7.1: frame 0 is the input
        geometry, carrying cycle 1's energy, and xtb's file is named for the
        namespace the run used (`fast.xtbopt.log`), or `xtbopt.log` without
        one. No file, no change."""
        geo_frames = frames(self.state.path / name)
        if not geo_frames:
            return
        for point in self.state.points:
            if point.cycle >= 1 and not point.atoms and point.cycle - 1 < len(geo_frames):
                point.atoms = geo_frames[point.cycle - 1][1]
        if not self.state.start_atoms:
            self.state.start_atoms = geo_frames[0][1]

    def _namespace(self) -> str | None:
        """The xtb namespace a run's fixed-name files are under.

        A discovered run's stem IS its namespace, and the plain `xtb` stem
        means none."""
        return None if self.state.stem == self.state.program else self.state.stem

    def _newest_program_age(self, now: float) -> float | None:
        """How long ago a run with no log last left a file, or None when it
        left none.

        Files no newer than the job's own job file belong to an earlier run: a
        job file written after them has not run."""
        return newest_program_age(self.state.path, self.state.stem,
                                  self.state.program, now,
                                  job_stem=self.state.job_stem)

    def _update_file_geometry(self) -> None:  # noqa: C901
        """A geometry for a job whose log prints no coordinates.

        ORCA's SOLVATOR, for one, only writes its cluster to a file. In
        order: the file the log announced it wrote, then the input's own
        geometry (its `*xyzfile`, or an inline `* xyz` block); a run with no
        log, which announced nothing, falls back to the fixed names its
        program writes. Read when nothing was printed OR the printed
        block is only a subsystem (`geometry_is_partial`) -- a printed
        whole-system geometry always wins -- and re-read only when the file
        changes. `source` says which it is."""
        if (self.state.atoms or any(p.atoms for p in self.state.points)) \
                and not self.geometry_is_partial():
            self.file_geometry, self._file_stamp = None, None
            return
        candidates = []
        if self.state.result_geometry_file:
            candidates.append((self.state.result_geometry_file, self.state.result_geometry_file))
        if self.input is not None and self.input.coords_file:
            candidates.append((self.input.coords_file, f"input geometry, {self.input.coords_file}"))
        if self.state.log_name is None:
            # A run with no log never announced a file; the fixed names it
            # writes are all that is there to draw.
            namespace = self._namespace()
            if self.state.program == Program.XTB:
                name = f"{namespace}.xtbopt.xyz" if namespace else "xtbopt.xyz"
                candidates.append((name, name))
            elif self.state.program == Program.CREST:
                candidates.append(("crest_best.xyz", "crest_best.xyz"))
                candidates.append(("crest_input_copy.xyz", "crest_input_copy.xyz"))
        for name, source in candidates:
            path = self.state.path / name
            try:
                st = path.stat()
            except OSError:
                continue
            stamp = (str(path), st.st_mtime, st.st_size)
            if stamp == self._file_stamp and self.file_geometry is not None:
                return
            atoms = read_xyz(path)
            if atoms:
                self.file_geometry, self._file_stamp = FileGeometry(atoms, source), stamp
                return
        if self.input is not None and self.input.coords_atoms:
            # Kept as the same object until the input changes: the pane
            # decides whether to redraw by identity.
            inline_stamp: tuple = ("inline", self._input_mtime)
            if inline_stamp != self._file_stamp or self.file_geometry is None:
                self.file_geometry = FileGeometry(list(self.input.coords_atoms), "input geometry")
                self._file_stamp = inline_stamp
            return
        self.file_geometry, self._file_stamp = None, None

    def _input_xyz_count(self) -> int | None:
        """The count the input's `*xyzfile` announces, cached by the file's
        stamp; None with no such file or one that names no atoms."""
        if self.input is None or not self.input.coords_file:
            return None
        path = self.state.path / self.input.coords_file
        try:
            st = path.stat()
        except OSError:
            return None
        stamp = (str(path), st.st_mtime_ns, st.st_size)
        if self._xyz_count is not None and self._xyz_count[0] == stamp:
            return self._xyz_count[1]
        count = xyz_atom_count(path)
        self._xyz_count = (stamp, count)
        return count

    def system_atoms(self) -> int | None:
        """The size of the WHOLE system, not only the block the log printed.

        ORCA's log may print only the QM block of a multilayer job, and a job
        that prints nothing at all still has an input. Every count the job
        offers -- the atoms the log printed, the highest QM atom index + 1,
        the current file geometry, the input's inline atoms and the count its
        `*xyzfile` announces -- is a lower bound on the system's size, so the
        largest is the best answer, and None when there is nothing to count.
        The input file's count is cached by its stamp; only its first line is
        ever read."""
        counts = [len(self.state.atoms)]
        if self.state.orca.qm_atom_indices:
            counts.append(max(self.state.orca.qm_atom_indices) + 1)
        if self.file_geometry is not None:
            counts.append(len(self.file_geometry.atoms))
        if self.input is not None:
            counts.append(len(self.input.coords_atoms))
            count = self._input_xyz_count()
            if count is not None:
                counts.append(count)
        largest = max(counts)
        return largest or None

    def declared_atoms(self) -> int | None:
        """The system's size as the input itself states it: its inline atoms
        or the count its `*xyzfile` announces. None when the input names no
        atoms, or its xyz file cannot be read."""
        if self.input is None:
            return None
        counts = [len(self.input.coords_atoms)]
        count = self._input_xyz_count()
        if count is not None:
            counts.append(count)
        return max(counts) or None

    def _whole_system_size(self) -> int | None:
        """The whole system's size from the input and the QM region alone --
        never the log's printed coordinate block, which may be a subsystem.
        None when neither says."""
        counts = []
        qm = self.qm_region()
        if qm:
            counts.append(max(qm) + 1)
        declared = self.declared_atoms()
        if declared is not None:
            counts.append(declared)
        return max(counts) if counts else None

    def geometry_is_partial(self) -> bool:
        """True when the geometry the log printed is only a SUBSYSTEM of the
        whole system: a multilayer job (one naming a QM region) whose largest
        printed coordinate block is smaller than the whole system the input
        and the QM region describe."""
        if not self.qm_region():
            return False
        printed = len(self.state.atoms)
        if not printed:
            return False
        whole = self._whole_system_size()
        return whole is not None and printed < whole

    def qm_region(self) -> set | None:
        """The QM region to draw: the output's QM atoms once it has printed
        them, else the QMAtoms the input names."""
        return self.state.orca.qm_atom_indices if self.state.orca.qm_atom_indices else self.input_qm

    def log_moved(self) -> bool:
        """Whether the log changed since it was last read: it grew, shrank
        or was replaced -- what a re-run does to a finished Job's log. False
        when there is no log."""
        out_path = self.out_path
        if out_path is None:
            return False
        try:
            st = out_path.stat()
        except OSError:
            return False
        # The mtime and inode the last read recorded, not the offset: a log
        # that ends inside a line keeps its offset short of its size for good.
        return (st.st_mtime != self.state.mtime or st.st_size < self.state.offset
                or (self.state.inode is not None and st.st_ino != self.state.inode))

    def pending_bytes(self) -> int:
        """How much of this job's log it has still to read -- the order key
        for a scan. 0 when there is no log yet."""
        out_path = self.out_path
        if out_path is None:
            return 0
        try:
            return max(0, out_path.stat().st_size - self.state.offset)
        except OSError:
            return 0

    def _read_input(self) -> None:
        """Re-read the input whenever it changes -- it is edited between
        re-runs far more often than the output is replaced."""
        if self.state.program != Program.ORCA:
            # Another program has no `.inp`; its identity comes from the
            # command line its log carries.
            return
        path = self.inp_path
        try:
            # mtime AND size: two writes inside the filesystem's timestamp
            # granularity share an mtime, and the second edit went unseen.
            st = path.stat()
            mtime = (st.st_mtime_ns, st.st_size)
        except OSError:
            self.input, self._input_mtime = None, None
            self.input_qm = input_qm_atoms(self.input)
            return
        if mtime != self._input_mtime:
            self.input, self._input_mtime = read_input(path), mtime
            self.input_qm = input_qm_atoms(self.input)


class JobSnapshot(Job):
    """A Job as one full read left it, for a reader on another thread. Its
    parsed record's containers are copies, so nothing the scan
    thread appends later reaches it; its elements, a geometry's atoms and the
    scalars are shared with the Job. It is read, never refreshed.

    The path views the pane caches (`paths.reaction_path`, `paths.live_path`)
    stay on the Job it was taken from: a snapshot per read would otherwise
    rebuild the same path from its files each time and hand the pane a new
    view to redraw."""

    origin: Job

    @property
    def path_view(self) -> tuple | None:
        return self.origin.path_view

    @path_view.setter
    def path_view(self, value: tuple | None) -> None:
        self.origin.path_view = value

    @property
    def live_view(self) -> tuple | None:
        return self.origin.live_view

    @live_view.setter
    def live_view(self, value: tuple | None) -> None:
        self.origin.live_view = value
