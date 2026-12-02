"""Is a job's ORCA, xtb or CREST process alive? Read from /proc, standard
library only.

The answer is three small files per process on Linux. psutil stays a fallback
for platforms without /proc, and only when it happens to be installed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from . import runner
from .crestlog import SUCCESS_RE
from .discovery import discover
from .parser import NORMAL_DONE_RE, Program
from .runner import input_stem
from .xtblog import NORMAL_END_RE

_PROC = Path("/proc")

# How long a job whose liveness is unknown may go without writing before it is
# called QUIET rather than RUNNING. Deliberately generous: a DLPNO-CCSD(T)
# step or a large numerical Hessian can be silent for a long time and be
# perfectly healthy, and QUIET is a prompt to look, not a verdict -- it is a
# flag, never FAILED or STOPPED.
QUIET_AFTER_S = 1800.0


def is_orca_process(name: str) -> bool:
    """The ORCA driver (`orca`) or one of its modules (`orca_scf_mpi`, ...)."""
    return name == "orca" or name.startswith("orca_")


def program_of(name: str) -> str | None:
    """Which program a process name is (`orca`, `xtb` or `crest`), or None
    when it is none of them. `xtb_helper` is neither."""
    if is_orca_process(name):
        return "orca"
    if name == "xtb" or name == "crest":
        return name
    return None


def cwds_from(entries: list[tuple[str, Path, float, list[str]]]) -> dict[Path, float]:
    """Working directory -> start time (epoch s) of the run there, from
    `(name, cwd, started, args)` entries.

    ORCA is a driver (`orca`) that spawns per-module children (`orca_scf_mpi`,
    `orca_leanscf`, ...), all in the job's directory. The driver's start time
    is the run's; when it cannot be seen (another user's, or already reaped),
    the oldest process in the directory stands in for it. An `xtb` or `crest`
    run has no driver, so its own start time is the run's."""
    by_cwd: dict[Path, list[tuple[str, float]]] = {}
    for name, cwd, started, _args in entries:
        by_cwd.setdefault(cwd, []).append((name, started))

    result: dict[Path, float] = {}
    for cwd, found in by_cwd.items():
        main = [t for name, t in found if name == "orca"]
        result[cwd] = min(main) if main else min(t for _, t in found)
    return result


def running_orca_cwds() -> dict[Path, float]:
    """This machine's job working directories, from its process table."""
    return cwds_from(_orca_entries())


def stems_from(entries: list[tuple[str, Path, float, list[str]]]) -> dict[Path, frozenset[str]]:
    """Working directory -> the job stems an `orca` driver there names, from
    `(name, cwd, started, args)` entries.

    Only the driver's own command line says which of a directory's several
    jobs it runs; a module (`orca_scf_mpi`) does not name one. A directory
    left out of the dict is one where no driver names its input, so its
    liveness stays directory-level."""
    by_cwd: dict[Path, set[str]] = {}
    for name, cwd, _started, args in entries:
        if name != "orca":
            continue
        stem = input_stem(args)
        if stem is not None:
            by_cwd.setdefault(cwd, set()).add(stem)
    return {cwd: frozenset(stems) for cwd, stems in by_cwd.items()}


def programs_from(entries: list[tuple[str, Path, float, list[str]]]) -> dict[Path, frozenset[str]]:
    """Working directory -> the programs (`orca`, `xtb`, `crest`) with a
    process there, from `(name, cwd, started, args)` entries."""
    by_cwd: dict[Path, set[str]] = {}
    for name, cwd, _started, _args in entries:
        program = program_of(name)
        if program is not None:
            by_cwd.setdefault(cwd, set()).add(program)
    return {cwd: frozenset(programs) for cwd, programs in by_cwd.items()}


def _boot_time() -> float:
    with open(_PROC / "stat") as f:
        for line in f:
            if line.startswith("btime "):
                return float(line.split()[1])
    raise OSError("no btime in /proc/stat")


def _orca_entries() -> list[tuple[str, Path, float, list[str]]]:
    return _proc_entries() if _PROC.is_dir() else _psutil_entries()


def _proc_entries() -> list[tuple[str, Path, float, list[str]]]:
    ticks = os.sysconf("SC_CLK_TCK")
    boot = _boot_time()
    found = []
    for entry in os.scandir(_PROC):
        if not entry.name.isdigit():
            continue
        base = f"/proc/{entry.name}"
        try:
            # `comm` is truncated to 15 characters by the kernel, so a module
            # like `orca_scf_mpi` survives but only the prefix is reliable.
            with open(f"{base}/comm") as f:
                name = f.read().strip()
            if program_of(name) is None:
                continue
            cwd = Path(os.readlink(f"{base}/cwd"))
            with open(f"{base}/stat") as f:
                stat = f.read()
            try:
                args = open(f"{base}/cmdline", "rb").read().decode("utf-8", "replace").split("\0")
            except OSError:
                args = []
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        # Field 22 is the start time in clock ticks since boot. The command
        # name (field 2) is parenthesised and may itself hold spaces or ')',
        # so count fields from the LAST ')'.
        rest = stat[stat.rfind(")") + 2 :].split()
        started = boot + int(rest[19]) / ticks
        found.append((name, _resolve(cwd), started, args))
    return found


def _psutil_entries() -> list[tuple[str, Path, float, list[str]]]:
    try:
        import psutil
    except ImportError:
        return []
    found = []
    for proc in psutil.process_iter(["name", "cwd", "create_time", "cmdline"]):
        try:
            name = proc.info["name"] or ""
            cwd = proc.info["cwd"]
            if program_of(name) is None or cwd is None:
                continue
            found.append((name, _resolve(Path(cwd)), proc.info["create_time"],
                          proc.info["cmdline"] or []))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return found


def _resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


@dataclass
class Liveness:
    """What one source can say about whether a job is running.

    `alive` is three-valued on purpose. A process table can say "not here",
    but a login node cannot see a compute node's processes and a file's age
    cannot see anything -- and a source that cannot tell must say None, so
    that the status step never turns "I don't know" into "stopped"."""

    alive: bool | None
    source: str                 # "process" | "slurm" | "mtime"
    since: float | None = None  # process/job start (epoch s), for wall time
    queued: bool = False        # the scheduler has it pending
    sched_id: str | None = None
    note: str | None = None     # why the source could not decide, if it could not
    stems: frozenset | None = None  # the jobs (stems) known to run in this directory; None = cannot tell which
    programs: frozenset | None = None  # the programs running here; None = cannot tell which


class LivenessProbe:
    """One snapshot per refresh, keyed by resolved job directory; `default`
    answers for a directory the snapshot does not mention."""

    name = "?"

    def snapshot(self, job_dirs: list[Path] | None = None) -> dict[Path, Liveness]:
        raise NotImplementedError

    def default(self, job_dir: Path) -> Liveness:
        raise NotImplementedError


class ProcessProbe(LivenessProbe):
    """This machine's process table. A job directory with no `orca*`, `xtb`
    or `crest` process in it is not running -- on this machine, which is the
    only claim made."""

    name = "process"

    def snapshot(self, job_dirs: list | None=None):
        entries = _orca_entries()
        stems = stems_from(entries)
        programs = programs_from(entries)
        return {cwd: Liveness(True, self.name, since=t, stems=stems.get(cwd),
                              programs=programs.get(cwd))
                for cwd, t in cwds_from(entries).items()}

    def default(self, job_dir: Path):
        return Liveness(False, self.name)


class MtimeProbe(LivenessProbe):
    """No process information at all -- a copied tree, a mounted remote
    filesystem. It never says a job is dead; the status step reads the
    output's age instead."""

    name = "mtime"

    def snapshot(self, job_dirs: list | None=None):
        return {}

    def default(self, job_dir: Path):
        return Liveness(None, self.name)


# How long one `squeue` answer is reused within a process. A TUI refresh is
# every few seconds and `wait` polls; the scheduler is not asked more often
# than this whatever they do.
SLURM_CACHE_S = 30.0
SQUEUE_TIMEOUT_S = 10.0
SQUEUE_COMMAND = ("squeue", "--me", "--noheader", "--format=%i|%T|%Z|%S")
_SLURM_ALIVE = frozenset({"RUNNING", "COMPLETING", "CONFIGURING"})


class SlurmProbe(LivenessProbe):
    """SLURM's own queue, for a login node that cannot see the compute
    nodes' processes.

    A SLURM job is matched to a job directory by its working directory:
    exactly, or -- when a batch script `cd`s into a subdirectory -- as the
    ancestor of exactly ONE job directory that has not finished. Several
    candidates under one working directory are left unmatched rather than
    guessed at, and say so (`note`).

    A job directory SLURM does not mention is looked up in this machine's
    process table, since it may be running here outside the scheduler. If
    no process is found either, its liveness is unknown (None) while its
    output is fresher than QUIET_AFTER_S, and False after that."""

    name = "slurm"
    _cache: tuple[float, list] | None = None
    _squeue_failed = False
    _dirs_cache: dict = {}
    _warned = False

    def __init__(self, quiet_after: float | None = None):
        self.quiet_after = QUIET_AFTER_S if quiet_after is None else quiet_after
        self._ambiguous: dict[Path, str] = {}

    def entries(self) -> list[tuple[str, str, Path, float | None]]:
        """(job id, state, working directory, start) per job, cached."""
        now = time.monotonic()
        cache = type(self)._cache
        if cache is not None and now - cache[0] < SLURM_CACHE_S:
            return cache[1]
        try:
            done = subprocess.run(SQUEUE_COMMAND, capture_output=True, text=True,
                                  timeout=SQUEUE_TIMEOUT_S)
            if done.returncode != 0:
                raise OSError(done.stderr.strip() or f"exit {done.returncode}")
            found = parse_squeue(done.stdout)
            type(self)._squeue_failed = False
        except (OSError, subprocess.SubprocessError) as exc:
            if not type(self)._warned:
                print(f"chemchi: squeue failed ({exc}); liveness falls back to output age",
                      file=sys.stderr)
                type(self)._warned = True
            type(self)._squeue_failed = True
            found = []
        type(self)._cache = (now, found)
        return found

    def _processes(self) -> tuple[dict, dict, dict]:
        """The process table's cwds, stems and programs, in one tuple. A
        probe whose processes are elsewhere (a remote root's) overrides this."""
        entries = _orca_entries()
        return cwds_from(entries), stems_from(entries), programs_from(entries)

    def snapshot(self, job_dirs: list | None=None):
        """Every SLURM job matched to a job directory. The candidates under a
        working directory are found by walking IT, not taken from the
        caller's list: `chemchi show` passes one directory, and a match that
        looked unique only because its siblings were not passed would be a
        guess."""
        live: dict[Path, Liveness] = {}
        self._ambiguous = {}
        entries = self.entries()
        wanted = [_resolve(d) for d in job_dirs] if (entries and job_dirs is not None) else None
        for job_id, state, workdir, started in entries:
            result = _slurm_liveness(self.name, job_id, state, started)
            if result is None:
                continue
            if wanted is not None and not _is_ancestor(workdir, wanted):
                continue
            candidates = self._job_dirs_under(workdir)
            if workdir in candidates or not candidates:
                live[workdir] = result
                continue
            under = [d for d in candidates if not _looks_finished(d)]
            if len(under) == 1:
                live[under[0]] = result
            elif len(under) > 1:
                for d in under:
                    self._ambiguous[d] = f"squeue workdir ambiguous: job {job_id}"
        # A machine with SLURM installed can still run ORCA directly -- the
        # login node, or a workstation whose queue is empty. `auto` picks
        # this probe wherever squeue exists, and without this a job started
        # by hand read as stopped once it had been quiet for --quiet-after,
        # with its process alive.
        cwds, stems, programs = self._processes()
        for cwd, started in cwds.items():
            if cwd not in live:
                live[cwd] = Liveness(True, "process", since=started, stems=stems.get(cwd),
                                     programs=programs.get(cwd))
                self._ambiguous.pop(cwd, None)
        return live

    def _job_dirs_under(self, workdir: Path) -> list[Path]:
        """Job directories at or below a SLURM working directory, cached with
        the `squeue` answer they were asked for."""
        cache = type(self)._cache
        stamp = cache[0] if cache else None
        key = (workdir, stamp)
        if key not in type(self)._dirs_cache:
            type(self)._dirs_cache = {
                k: v for k, v in type(self)._dirs_cache.items() if k[1] == stamp}
            type(self)._dirs_cache[key] = (
                sorted({ref.path for ref in discover(workdir)}) if workdir.is_dir() else [])
        return type(self)._dirs_cache[key]

    def default(self, job_dir: Path):
        if type(self)._squeue_failed:
            return Liveness(None, "mtime", note="squeue failed")
        note = self._ambiguous.get(_resolve(job_dir)) if self._ambiguous else None
        age = _output_age(job_dir)
        if note is None and age is not None and age >= self.quiet_after:
            return Liveness(False, self.name)
        return Liveness(None, "mtime" if note else self.name, note=note)


def _slurm_liveness(source: str, job_id: str, state: str,
                    started: float | None) -> Liveness | None:
    if state == "PENDING":
        return Liveness(False, source, queued=True, sched_id=job_id)
    if state in _SLURM_ALIVE:
        return Liveness(True, source, since=started, sched_id=job_id)
    return None


def _is_ancestor(workdir: Path, wanted: list[Path]) -> bool:
    """True when `workdir` is one of `wanted` or an ancestor of one."""
    return any(d == workdir or workdir in d.parents for d in wanted)


def parse_squeue(text: str) -> list[tuple[str, str, Path, float | None]]:
    """`%i|%T|%Z|%S` lines -> entries; lines that do not parse are skipped."""
    found = []
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 4 or not parts[0] or not parts[2].startswith("/"):
            continue
        job_id, state, workdir, start = (p.strip() for p in parts)
        found.append((job_id, state.upper(), _resolve(Path(workdir)), _parse_start(start)))
    return found


def _parse_start(text: str) -> float | None:
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None  # "N/A", "Unknown" for a pending job


def _looks_finished(job_dir: Path) -> bool:
    """Whether every output in the directory ends with one of the three
    programs' termination lines -- cheap enough to ask of a handful of
    candidate directories.

    The termination lines are the parsers' own: a marker is spelled once, in
    the module that reads its program's log."""
    outs = list(job_dir.glob("*.out"))
    if not outs:
        return False
    for out in outs:
        try:
            with open(out, "rb") as f:
                f.seek(max(0, out.stat().st_size - 4096))
                tail = f.read().decode("utf-8", errors="replace")
        except OSError:
            return False
        lines = tail.splitlines()
        if not (any(NORMAL_DONE_RE.search(line) for line in lines)
                or any(SUCCESS_RE.match(line) for line in lines)
                or any(NORMAL_END_RE.match(line) for line in lines)):
            return False
    return True


def _output_age(job_dir: Path) -> float | None:
    newest = None
    try:
        with os.scandir(job_dir) as entries:
            for entry in entries:
                if not entry.name.endswith(".out"):
                    continue
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                if newest is None or mtime > newest:
                    newest = mtime
    except OSError:
        return None
    return None if newest is None else time.time() - newest


class TestFileProbe(LivenessProbe):
    """The test seam's liveness source: a JSON file named by
    `CHEMCHI_TEST_LIVENESS`, holding `alive` directories and their `starts`.
    It is registered only while that variable names a file, so a run without
    it has exactly the modes it had before. The file is read on every
    snapshot, so a test can rewrite it between two reads."""

    name = "test"

    def snapshot(self, job_dirs: list | None=None):
        path = os.environ.get(TEST_LIVENESS_VARIABLE)
        if path is None:
            return {}
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            return {}
        now = time.time()
        starts = data.get("starts") or {}
        found = {}
        for entry in data.get("alive") or []:
            key = _resolve(Path(entry))
            start = starts.get(str(key), starts.get(entry, now - 60))
            found[key] = Liveness(True, self.name, since=start)
        return found

    def default(self, job_dir: Path):
        return Liveness(False, self.name)


TEST_LIVENESS_VARIABLE = "CHEMCHI_TEST_LIVENESS"


def probes() -> dict[str, type[LivenessProbe]]:
    """The probes a command may ask for, with the test probe added while its
    file variable is set. It is a function, not a constant, so a test that
    sets the variable inside a running process sees the mode too."""
    found = dict(PROBES)
    if os.environ.get(TEST_LIVENESS_VARIABLE):
        found["test"] = TestFileProbe
    return found


# The extension point for schedulers: a name on the command line -> a probe.
# PBS/Torque (`qstat -f -F json`, matching on PBS_O_WORKDIR) would be one more
# entry here.
PROBES: dict[str, type[LivenessProbe]] = {
    "process": ProcessProbe,
    "slurm": SlurmProbe,
    "mtime": MtimeProbe,
}

LIVENESS_MODES = ("auto", *PROBES)


def make_probe(mode: str = "auto", quiet_after: float | None = None) -> LivenessProbe:
    """`auto` is SLURM where `squeue` is on PATH, the process table elsewhere."""
    if mode == "auto":
        mode = "slurm" if shutil.which("squeue") else "process"
    available = probes()
    try:
        cls = available[mode]
    except KeyError:
        raise ValueError(f"unknown liveness mode {mode!r}; one of {', '.join(('auto', *available))}") from None
    return cls(quiet_after=quiet_after) if cls is SlurmProbe else cls()


def lookup(snapshot: dict[Path, Liveness], probe: LivenessProbe, job_dir: Path,
           stem: str | None = None, program: str = "orca") -> Liveness:
    if not snapshot:
        return probe.default(job_dir)
    entry = snapshot.get(job_dir)
    if entry is None:
        entry = snapshot.get(_resolve(job_dir))
    if entry is None:
        return probe.default(job_dir)
    # The source saw which program runs here and it is not this one.
    if entry.programs is not None and program not in entry.programs:
        return Liveness(False, entry.source)
    # A driver named the job it runs: this directory's other jobs are not it.
    if program == Program.ORCA and stem is not None and entry.stems is not None and stem not in entry.stems:
        return Liveness(False, entry.source)
    return entry


def resolved(entry: Liveness, job_dir: Path, stem: str,
             program: str = "orca") -> Liveness:
    """A probe entry with the pidfile's word applied where the probe cannot
    tell: a definite probe answer wins, and a probe that says None (not
    queued) leaves the pid `run` recorded as the only evidence.

    This is the one resolution `Job.refresh` and the cheap status both use,
    so the two cannot disagree about which jobs are alive."""
    if entry.alive is None and not entry.queued:
        recorded = recorded_alive(job_dir, stem, program)
        if recorded is not None:
            return Liveness(recorded, "pidfile")
    return entry


def recorded_alive(job_dir: Path, stem: str, program: str = "orca") -> bool | None:
    """What the pidfile `run` wrote says about the job, or None when it cannot
    speak: no file, a file from another machine (its `/proc` is not ours),
    or a file that does not parse. A pid that is gone, or alive with a
    different start time (the number now belongs to another process), is
    dead."""
    import socket
    rec = runner.read_pidfile(job_dir, stem, program)
    if rec is None:
        return None
    pid, host, ticks = rec
    if host != socket.gethostname():
        return None
    if not runner.alive(pid):
        return False
    if ticks != 0 and runner.start_ticks(pid) != ticks:
        return False
    return True
