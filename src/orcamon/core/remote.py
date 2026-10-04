"""Remote roots: a local mirror of the files orcamon reads on another machine.

D1: the person's machine keeps a local MIRROR and runs the unchanged parser,
TUI and commands on it. Parsing on the remote and sending JSON would not do:
the TUI draws plots, geometry, modes and paths from the full parsed job,
which no JSON document carries.

D3: what is mirrored: in every directory under the remote root (hidden
directories are not entered) that holds at least one `<stem>.inp` which is
not ORCA's own generated input, each such `.inp`, its `.out` when it exists,
and every `.xyz` of at most 64 MiB. Always the WHOLE root: `--exclude`
filters the mirror locally, never what is mirrored, so two callers with
different `--exclude` cannot delete each other's files.

D4: a `.out` is sent from the mirrored length onwards while its inode is
unchanged and it has not shrunk, and from 0 otherwise; any other file is sent
whole when its (inode, size, mtime_ns) changed. Bytes travel zlib-compressed
at level 1, and one ssh call sends at most `SYNC_CALL_BYTES` of file bytes;
the client repeats calls until the mirror is complete.

D5: ssh is the person's own `ssh` (`$ORCAMON_SSH` overrides the program) with
a shared control connection that outlives a call for `CONTROL_PERSIST`. A
call no person is watching adds BatchMode and a connect timeout, so it fails
instead of waiting at a prompt; `orcamon connect HOST` opens that connection
in the foreground, where a password or a second factor can be typed.

D6: a mirror lives at `mirror_root(spec)` with a `.orcamon-remote.json`
marker at its root. A path inside a mirror is a handle: any command given one
works on that mirror as on `--root HOST:PATH`, so the paths `orcamon view`
prints for a remote TUI work in every command.

D7: freshness: a one-shot command syncs first unless the mirror was synced
completely less than `FRESH_S` ago; `wait` syncs on every poll and the TUI
every 15 s (`REMOTE_SYNC_S`). Syncs of one mirror never overlap: each holds
an exclusive `fcntl.flock` on `<mirror>/LOCK` for the whole sync.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import cache, remote_helper, steer
from .liveness import (Liveness, LivenessProbe, SlurmProbe, cwds_from, make_probe,
                       programs_from, stems_from)

# The marker at a mirror's root holding the last sync's state (D6).
MARKER = ".orcamon-remote.json"
# The file one sync holds an exclusive flock on, so mirrors do not sync twice
# at once (D7).
LOCK = ".orcamon-remote.lock"
# The most file bytes one ssh call sends; the client repeats until complete (D4).
SYNC_CALL_BYTES = 64 * 1024 * 1024
# A one-shot command reuses a mirror synced this recently (D7).
FRESH_S = 10.0
# How long ssh keeps the shared control connection after its last use (D5).
CONTROL_PERSIST = "30m"
# A call no person is watching gives up connecting this soon (D5).
SSH_CONNECT_TIMEOUT_S = 15
# One helper run must answer within this, or the sync fails (D4).
SYNC_TIMEOUT_S = 600.0
# Mtimes are moved by the measured skew; do not rewrite a file for less (D8).
MTIME_TOLERANCE_NS = 1_000_000_000
# The marker document's version; a reader that does not know it must not guess.
MARKER_SCHEMA = 1

# `HOST:PATH`: a host without `/`, `:` or whitespace, a colon, then any path.
_SPEC_RE = re.compile(r"^([^/:\s]+):(.*)$")
# Characters a mirror directory name may keep; anything else becomes `_` (D6).
_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")


class RemoteError(Exception):
    """A remote root could not be reached or read (D10). The message says
    what to do about it, not only what went wrong."""


@dataclass(frozen=True)
class RemoteSpec:
    """A remote root as the person typed it: `HOST:PATH` (D6)."""

    host: str
    path: str

    def __str__(self) -> str:
        return f"{self.host}:{self.path}"


def parse_spec(text: str) -> RemoteSpec | None:
    """`text` as a remote root, or None when it is not one.

    Anything without `HOST:` is local, as is a `HOST:PATH` that names a file
    or directory that exists on THIS machine -- a local directory whose name
    happens to hold a colon must stay local (D15)."""
    if not isinstance(text, str):
        return None
    match = _SPEC_RE.match(text)
    if match is None:
        return None
    if Path(text).expanduser().exists():
        return None
    return RemoteSpec(match[1], match[2])


def control_dir() -> Path:
    """`<state_dir>/ssh`: where ssh keeps the sockets of shared connections
    (D5). Mode 700: the socket stands for a live authenticated connection."""
    path = steer.state_dir() / "ssh"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def ssh_command(host: str, remote_command: str | None = None, batch: bool = True,
                extra: tuple[str, ...] = ()) -> list[str]:
    """The argv that reaches `host` the way D5 wants.

    The shared connection is what lets `orcamon connect` ask for a password
    or a second factor once; `batch` adds the options that make an unattended
    call fail instead of waiting at that prompt."""
    command = shlex.split(os.environ.get("ORCAMON_SSH") or "ssh")
    command += [
        "-o", "ControlMaster=auto",
        "-o", f"ControlPath={control_dir()}/%C",
        "-o", f"ControlPersist={CONTROL_PERSIST}",
        "-o", "ServerAliveInterval=30",
    ]
    if batch:
        command += ["-o", "BatchMode=yes",
                    "-o", f"ConnectTimeout={SSH_CONNECT_TIMEOUT_S}"]
    command += list(extra)
    command.append(host)
    if remote_command is not None:
        command.append(remote_command)
    return command


def connected(host: str) -> bool:
    """Whether an authenticated connection to `host` is already shared (D5).
    Any failure -- no process, a prompt, a timeout -- is False, never an
    exception: the caller decides what to tell the person."""
    try:
        done = subprocess.run(ssh_command(host, extra=("-O", "check")),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=SSH_CONNECT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def connect(host: str, interactive: bool) -> int:
    """Open the shared connection to `host` (D5): 0 when it is open, ssh's
    exit status otherwise. `interactive` keeps ssh attached to the caller's
    terminal, so a person can answer a password or a second factor; programmatic
    callers pass False and fail instead of hanging on a prompt."""
    if connected(host):
        return 0
    done = subprocess.run(ssh_command(host, "true", batch=not interactive))
    return done.returncode


def clock_skew(sent: float, received: float, remote_time: float) -> float:
    """The remote clock minus this one, from one round trip (D8): the local
    midpoint of the request and its answer, minus the remote's own time."""
    return (sent + received) / 2 - remote_time


def _mirror_name(path: str) -> str:
    name = path.rstrip("/").rsplit("/", 1)[-1]
    return name or "home"


def mirror_root(spec: RemoteSpec) -> Path:
    """Where the mirror for `spec` lives (D6): `<cache>/remote/<host>/<name>-
    <sha8>`, the host and the remote path's last component with unsafe
    characters replaced, `home` for an empty path, and the first 8 hex digits
    of the SHA-1 of the path AS GIVEN, so two spellings stay two mirrors."""
    digest = hashlib.sha1(spec.path.encode()).hexdigest()[:8]
    host = _SAFE_RE.sub("_", spec.host)
    name = _SAFE_RE.sub("_", _mirror_name(spec.path))
    return cache.cache_dir() / "remote" / host / f"{name}-{digest}"


@dataclass
class SyncResult:
    """What one `Mirror.sync` did. `complete` is whether the mirror now holds
    everything the remote listed, `changed` whether anything arrived or left,
    and `skipped` whether freshness let it return without a call (D7)."""

    calls: int
    raw_bytes: int
    wire_bytes: int
    complete: bool
    changed: bool
    skipped: bool


def _read_exact(stream, count: int) -> bytes:
    """Exactly `count` bytes from `stream`, or fewer when it ends first."""
    parts = []
    while count > 0:
        block = stream.read(count)
        if not block:
            break
        parts.append(block)
        count -= len(block)
    return b"".join(parts)


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def _close(proc: subprocess.Popen) -> None:
    """Release a helper run's pipes, whether or not it ended."""
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass


def _discard(proc: subprocess.Popen) -> None:
    """Give up on a helper run that has already answered wrongly: stop it and
    release its pipes, so no remote or local process is left writing into a
    pipe nobody reads."""
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass
    _close(proc)


class RemoteProbe(SlurmProbe):
    """Liveness from the remote machine (D8).

    This machine's process table and scheduler know nothing about the jobs
    there; the last sync brought back the remote's own `squeue` answer and
    `/proc` view. `auto` uses SLURM when the remote had `squeue` at the last
    sync and its process table otherwise, and every remote time is moved onto
    this clock by the measured skew."""

    def __init__(self, mirror: Mirror, mode: str = "auto",
                 quiet_after: float | None = None):
        super().__init__(quiet_after)
        self.mirror = mirror
        self.use_slurm = mode == "slurm" or (
            mode == "auto"
            and bool(((mirror.state() or {}).get("squeue") or {}).get("present")))
        self.name = "slurm" if self.use_slurm else "process"

    def _state(self) -> dict:
        """The last sync's marker; an empty document before the first sync."""
        return self.mirror.state() or {}

    def entries(self) -> list[tuple[str, str, Path, float | None]]:
        """The remote's `squeue` entries whose working directory is in the
        mirror, with their start times moved by the clock skew. The paths are
        resolved because `lookup` resolves the directory it is asked about."""
        state = self._state()
        skew = state.get("skew_s", 0.0)
        found = []
        for job_id, job_state, workdir, start in (state.get("squeue") or {}).get("entries", []):
            local = self.mirror.local_path(workdir)
            if local is None:
                continue
            found.append((job_id, job_state, local.resolve(),
                          start + skew if start is not None else None))
        return found

    def _processes(self) -> tuple[dict, dict, dict]:
        """The remote's `/proc` view, mapped into the mirror and moved by the
        clock skew, as `cwds_from`/`stems_from`/`programs_from` entries."""
        state = self._state()
        skew = state.get("skew_s", 0.0)
        entries = []
        for name, workdir, start, args in state.get("processes", []):
            local = self.mirror.local_path(workdir)
            if local is None:
                continue
            entries.append((name, local.resolve(), start + skew, args))
        return cwds_from(entries), stems_from(entries), programs_from(entries)

    def _job_dirs_under(self, workdir: Path) -> list[Path]:
        """Job directories at or below a working directory in the MIRROR.
        Uncached: the mirror changes under the probe and the local squeue
        cache the base class keys on does not exist here."""
        if not workdir.is_dir():
            return []
        from .discovery import discover

        return sorted({ref.path for ref in discover(workdir)})

    def snapshot(self, job_dirs=None):
        """The remote's queue or its process table, mapped into the mirror."""
        if self.use_slurm:
            return super().snapshot(job_dirs)
        cwds, stems, programs = self._processes()
        return {cwd: Liveness(True, "process", since=t, stems=stems.get(cwd),
                              programs=programs.get(cwd))
                for cwd, t in cwds.items()}

    def default(self, job_dir):
        if self.use_slurm:
            return super().default(job_dir)
        return Liveness(False, "process")


class Mirror:
    """The local copy of one remote root (D1), brought up to date by `sync`."""

    def __init__(self, spec: RemoteSpec):
        self.spec = spec
        self.root = mirror_root(spec)

    def state(self) -> dict | None:
        """The marker's JSON, or None when it is missing, unreadable or not
        a document this module wrote. No marker simply means no known state:
        the next sync starts from nothing."""
        return steer.read_json(self.root / MARKER)

    @property
    def remote_root(self) -> str | None:
        """The remote path the last sync saw, resolved on the remote, or None
        before the first sync."""
        state = self.state()
        if state is None:
            return None
        root = state.get("remote_root")
        return root if isinstance(root, str) else None

    def local_path(self, remote: str) -> Path | None:
        """Where `remote` is in the mirror, or None when it is not under the
        remote root (D6). The root itself maps to the mirror root."""
        root = self.remote_root
        if root is None:
            return None
        if remote == root:
            return self.root
        prefix = root if root.endswith("/") else root + "/"
        if not remote.startswith(prefix):
            return None
        return self.root / remote[len(prefix):]

    @classmethod
    def containing(cls, path: str | os.PathLike) -> Mirror | None:
        """The mirror a local path belongs to, or None (D6).

        `path` is resolved, so a mirror path handed to any command -- an
        `orcamon view` root, a job directory, a file -- finds its mirror by
        walking up. Only a marker whose host and path produce exactly this
        directory counts: a copied or stale marker elsewhere is not a mirror."""
        base = (cache.cache_dir() / "remote").resolve()
        current = Path(path).expanduser().resolve()
        while True:
            try:
                current.relative_to(base)
            except ValueError:
                return None
            marker = steer.read_json(current / MARKER)
            if marker is not None:
                host, remote_path = marker.get("host"), marker.get("path")
                if isinstance(host, str) and isinstance(remote_path, str):
                    mirror = cls(RemoteSpec(host, remote_path))
                    if mirror.root.resolve() == current:
                        return mirror
                return None
            if current == base:
                return None
            current = current.parent

    def probe(self, mode: str = "auto", quiet_after: float | None = None) -> LivenessProbe:
        """The liveness probe for this mirror (D8): `auto`, `process` and
        `slurm` answer from the remote's last sync; any other mode -- `mtime`,
        the tests' own probes -- is the usual local probe, over the mirrored
        files."""
        if mode in ("auto", "process", "slurm"):
            return RemoteProbe(self, mode, quiet_after)
        return make_probe(mode, quiet_after)

    def _apply(self, meta: dict, data: bytes, header: dict) -> None:
        """Write one received chunk into the mirror (D4).

        A whole file lands through a temporary beside it and `os.replace`, so
        a reader sees the old file or the new one, never half. An append
        whose target is not exactly at the chunk's offset is thrown away and
        the call marked incomplete: the next call sends the file whole rather
        than patching a file that is not what the state said it was."""
        target = self.root / meta["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if meta["replace"]:
            tmp = target.with_name(f".{target.name}.orcamon-tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            return
        try:
            size = target.stat().st_size
        except OSError:
            size = None
        if size != meta["offset"]:
            if size is not None:
                target.unlink()
            header["complete"] = False
            return
        with open(target, "ab") as f:
            f.write(data)

    def _call(self, known: dict, budget: int, batch: bool) -> tuple[dict, int, int, float]:
        """One helper run (D4): send the request, apply every chunk as it
        arrives, and return `(header, raw, wire, skew)` -- the file bytes and
        the compressed bytes this call moved, and the remote's clock offset.

        Raises `RemoteError` for a host that cannot be reached, a remote
        without the Python orcamon needs, an answer that is not its protocol,
        and the helper's own error answer."""
        host = self.spec.host
        python = os.environ.get("ORCAMON_REMOTE_PYTHON") or "python3"
        remote = f"{shlex.quote(python)} -c {shlex.quote(remote_helper.BOOT)}"
        command = ssh_command(host, remote, batch)
        request = {"protocol": remote_helper.PROTOCOL, "root": self.spec.path,
                   "known": known, "budget": budget}
        source = Path(remote_helper.__file__).read_bytes()
        stdin = f"{len(source)}\n".encode() + source + json.dumps(request).encode()
        sent = time.time()
        proc = subprocess.Popen(command, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            proc.stdin.write(stdin)
        except OSError:
            pass  # the remote command may already be gone; its status tells
        try:
            proc.stdin.close()
        except OSError:
            pass
        first = proc.stdout.readline()
        received = time.time()

        if not first:
            try:
                code = proc.wait(timeout=SYNC_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                _discard(proc)
                raise RemoteError(
                    f"{host}: the remote command did not answer within "
                    f"{SYNC_TIMEOUT_S:.0f} s")
            stderr_text = _text(proc.stderr.read())
            _close(proc)
            lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
            tail = lines[-1] if lines else ""
            if code == 255:
                message = f"cannot reach {host} over ssh: {tail}"
                if batch:
                    message += (f" -- if it asks for a password or a second "
                                f"factor, run `orcamon connect {host}` in a "
                                f"terminal first")
                raise RemoteError(message)
            if code == 127 or "not found" in stderr_text:
                raise RemoteError(
                    f"{host} has no {python}: orcamon needs Python 3.6 or "
                    f"newer there (set ORCAMON_REMOTE_PYTHON to one)")
            raise RemoteError(
                f"{host}: the remote command exited with status {code}: {tail}")

        line = _text(first)
        try:
            header = json.loads(line)
        except ValueError:
            header = None
        if not isinstance(header, dict) or "protocol" not in header:
            _discard(proc)
            raise RemoteError(
                f"{host} answered something orcamon cannot read: {line[:120]!r} "
                f"(does a shell startup file print to stdout?)")
        if "error" in header:
            _discard(proc)
            raise RemoteError(f"{host}: {header['error']}")

        raw = wire = 0
        for _ in range(int(header.get("chunks", 0))):
            line = _text(proc.stdout.readline())
            if not line:
                _discard(proc)
                raise RemoteError(f"{host}: the answer ended before its chunks did")
            try:
                meta = json.loads(line)
            except ValueError:
                _discard(proc)
                raise RemoteError(
                    f"{host} answered something orcamon cannot read: {line[:120]!r} "
                    f"(does a shell startup file print to stdout?)")
            blob = _read_exact(proc.stdout, int(meta["zlen"]))
            if len(blob) != int(meta["zlen"]):
                _discard(proc)
                raise RemoteError(f"{host}: the answer ended before its chunks did")
            wire += len(blob)
            data = zlib.decompress(blob)
            raw += len(data)
            self._apply(meta, data, header)
        try:
            proc.wait(timeout=SYNC_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _discard(proc)
            raise RemoteError(
                f"{host}: the remote command did not finish within "
                f"{SYNC_TIMEOUT_S:.0f} s")
        _close(proc)
        return header, raw, wire, clock_skew(sent, received, header["time"])

    def _known(self, state: dict | None) -> dict:
        """The previous state's files restricted to what is really in the
        mirror at the recorded size (D4): a file someone changed or removed
        locally must not be treated as the prefix of a remote append."""
        known = {}
        for rel, entry in (state or {}).get("files", {}).items():
            try:
                if (self.root / rel).stat().st_size == entry[1]:
                    known[rel] = entry
            except (OSError, IndexError, TypeError):
                continue
        return known

    def _remove_gone(self, previous: dict, current: dict) -> bool:
        """Unlink files that were mirrored before and are gone from the
        remote now, and remove the directories that leaves empty (D3). A
        directory that still holds anything, or the mirror root itself, stays."""
        removed = False
        for rel in previous:
            if rel in current:
                continue
            path = self.root / rel
            try:
                path.unlink()
                removed = True
            except OSError:
                pass
            parent = path.parent
            while parent != self.root and parent.is_dir():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        return removed

    def _set_mtimes(self, files: dict, skew: float) -> None:
        """Give each mirrored file the remote's mtime, moved by the measured
        clock offset (D8), within `MTIME_TOLERANCE_NS` (D4). `mtime` liveness
        and the parser's incremental read both depend on these ages."""
        shift = int(skew * 1e9)
        for rel, entry in files.items():
            path = self.root / rel
            try:
                current = path.stat().st_mtime_ns
            except OSError:
                continue
            want = entry[2] + shift
            if abs(current - want) > MTIME_TOLERANCE_NS:
                os.utime(path, ns=(want, want))

    def _marker(self, header: dict, skew: float) -> dict:
        """The marker document for a call's answer (D6): the remote inode and
        mtime with the LOCAL size, so the next sync knows whether the file
        really holds that prefix."""
        files = {}
        for rel, entry in header["files"].items():
            try:
                size = (self.root / rel).stat().st_size
            except OSError:
                continue
            files[rel] = [entry[0], size, entry[2]]
        return {
            "schema": MARKER_SCHEMA,
            "host": self.spec.host,
            "path": self.spec.path,
            "remote_root": header["root"],
            "synced_unix_s": time.time(),
            "skew_s": skew,
            "squeue": header["squeue"],
            "processes": header["processes"],
            "complete": header["complete"],
            "files": files,
        }

    def sync(self, budget: int = SYNC_CALL_BYTES, batch: bool = True,
             max_age: float = 0.0, progress=None) -> SyncResult:
        """Bring the mirror up to date, one helper run at a time (D4, D7).

        The exclusive flock makes a poll and a TUI refresh wait for each
        other rather than interleave their chunks. `max_age` skips the whole
        thing when a complete sync is younger than it. `progress(done, total)`
        is called after every call with the file bytes received so far and
        the bytes this sync still expects to move."""
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / LOCK, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.state()
            if (max_age > 0 and state is not None and state.get("complete")
                    and time.time() - state.get("synced_unix_s", 0.0) < max_age):
                return SyncResult(0, 0, 0, True, False, True)
            calls = raw = wire = 0
            changed = False
            header = None
            skew = 0.0
            while True:
                raw_before = raw
                header, call_raw, call_wire, skew = self._call(
                    self._known(state), budget, batch)
                calls += 1
                raw += call_raw
                wire += call_wire
                if call_raw:
                    changed = True
                if self._remove_gone((state or {}).get("files", {}), header["files"]):
                    changed = True
                self._set_mtimes(header["files"], skew)
                state = self._marker(header, skew)
                steer.write_json(self.root / MARKER, state)
                if progress is not None:
                    progress(raw, raw_before + header["pending"])
                if header["complete"]:
                    return SyncResult(calls, raw, wire, True, changed, False)
