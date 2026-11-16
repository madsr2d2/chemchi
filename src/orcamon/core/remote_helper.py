"""The script that runs on the REMOTE machine: one request on stdin, one
answer on stdout, then exit.

Nothing is installed there and nothing keeps running (D2): each sync sends
this source over ssh and starts it with `<python> -c '<BOOT>'`. Its stdin is
the source's length in bytes, a newline, the source itself, and then the
request as JSON; `BOOT` reads that length, hands the source to `exec`, where
`__name__` is already `"__main__"`, and `main()` reads the rest of stdin.
The remote machine needs Python 3.6 or newer and only its standard library.
orcamon never imports this module on the remote machine; it imports it
locally for `BOOT`, for the tests, and so the mirroring rules live in one
place.
"""
from pathlib import Path
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zlib
from typing import Union

# Answers this client version knows how to read.
PROTOCOL = 1
# The `-c` line sent over ssh; stdin carries the source and then the request.
BOOT = 'import sys;n=int(sys.stdin.buffer.readline());exec(compile(sys.stdin.buffer.read(n),"orcamon-helper","exec"))'
# Inputs ORCA writes for itself, which are not jobs of their own (D3).
GENERATED_INP_RE = re.compile(r"(?:_D\d+)?\.scfgrad\.inp$")
# Side files over this are not mirrored: trajectories grow without bound (D3).
MAX_SIDE_FILE_BYTES = 64 * 1024 * 1024
# Level 1 moves ORCA output far faster than level 6; CPU on the remote matters (D4).
ZLIB_LEVEL = 1
# A hung scheduler queue must not hold the whole sync up (D8).
SQUEUE_TIMEOUT_S = 10


def is_orca_process(name: str):
    """The ORCA driver (`orca`) or one of its modules (`orca_scf_mpi`, ...);
    never `orcamon`, which would otherwise count itself (D8)."""
    return name == "orca" or name.startswith("orca_")


def listing(root: Union[Path, str]):
    """The files the mirror keeps under `root`: {relative path: [inode, size,
    mtime_ns]}.

    A directory with no job input contributes nothing, and hidden
    directories are not entered. Where a job's input is, the mirror keeps
    each stem's `.inp`, its `.out` when it exists, and every `.xyz` within
    the side-file limit. A file that cannot be stat'ed is left out: it is
    gone or unreadable either way."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        names = sorted(filenames)
        stems = sorted(name[:-4] for name in names
                       if name.endswith(".inp") and not GENERATED_INP_RE.search(name))
        if not stems:
            continue
        present = set(names)
        for stem in stems:
            for suffix in (".inp", ".out"):
                if suffix == ".out" and stem + suffix not in present:
                    continue
                path = os.path.join(dirpath, stem + suffix)
                entry = _stat_entry(path)
                if entry is not None:
                    files[_rel(root, path)] = entry
        for name in names:
            if not name.endswith(".xyz"):
                continue
            path = os.path.join(dirpath, name)
            entry = _stat_entry(path)
            if entry is not None and entry[1] <= MAX_SIDE_FILE_BYTES:
                files[_rel(root, path)] = entry
    return files


def _stat_entry(path):
    """[inode, size, mtime_ns] for `path`, or None when it cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def _rel(root, path):
    """`path` under `root` with the forward slashes the client knows."""
    return os.path.relpath(path, root).replace(os.sep, "/")


def squeue_report():
    """SLURM's queue as the remote sees it, or `present: False` when there is
    no `squeue` on its PATH (the client then uses the process table)."""
    if shutil.which("squeue") is None:
        return {"present": False, "ok": False, "error": None, "entries": []}
    command = ["squeue", "--noheader", "--user", getpass.getuser(),
               "--format=%i|%T|%Z|%S"]
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,
                              universal_newlines=True,
                              timeout=SQUEUE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"present": True, "ok": False, "error": str(exc), "entries": []}
    if done.returncode != 0:
        lines = [line.strip() for line in done.stderr.splitlines() if line.strip()]
        error = lines[-1] if lines else "exit %d" % done.returncode
        return {"present": True, "ok": False, "error": error, "entries": []}
    entries = []
    for line in done.stdout.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 4 or not parts[0] or not parts[2].startswith("/"):
            continue
        start = None
        try:
            start = time.mktime(time.strptime(parts[3], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            pass  # "N/A" for a pending job
        entries.append([parts[0], parts[1].upper(), os.path.realpath(parts[2]), start])
    return {"present": True, "ok": True, "error": None, "entries": entries}


def orca_processes():
    """This machine's `orca`/`orca_*` processes as [name, cwd, start, args].

    Read from /proc, which a Linux remote has; a machine without it answers
    nothing rather than guessing."""
    if not os.path.isdir("/proc"):
        return []
    ticks = os.sysconf("SC_CLK_TCK")
    boot = _boot_time()
    found = []
    for pid in sorted(os.listdir("/proc")):
        if not pid.isdigit():
            continue
        base = os.path.join("/proc", pid)
        try:
            with open(os.path.join(base, "comm")) as f:
                name = f.read().strip()
            if not is_orca_process(name):
                continue
            cwd = os.path.realpath(os.readlink(os.path.join(base, "cwd")))
            with open(os.path.join(base, "stat")) as f:
                text = f.read()
            with open(os.path.join(base, "cmdline"), "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue  # gone, or not ours to read
        # Field 22 is the start time in clock ticks since boot. The command
        # name (field 2) is parenthesised and may itself hold spaces or ')',
        # so count the fields from the LAST ')'.
        rest = text[text.rfind(")") + 2:].split()
        found.append([name, cwd, boot + int(rest[19]) / ticks, args])
    return found


def _boot_time():
    """The kernel's boot time (epoch s) from /proc/stat."""
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("btime "):
                return float(line.split()[1])
    raise OSError("no btime in /proc/stat")


def plan_chunks(files: dict, known: dict, budget: float):
    """What one call sends: `(chunks, pending, complete)`.

    A `.out` is the one file that grows, so its known entry is [inode,
    mirrored size, ...]: while the inode still matches and it has not shrunk,
    only the bytes past the mirrored size are sent. Any other file goes whole
    when its inode, size or mtime changed. `pending` is what all of that
    would take; `chunks` carries at most `budget` bytes -- an `.out` is cut
    there, other files go whole -- and `complete` says whether nothing was
    left out for the next call."""
    planned = []
    pending = 0
    for rel in sorted(files):
        ino, size, mtime = files[rel]
        k = known.get(rel)
        if rel.endswith(".out"):
            if k and k[0] == ino and k[1] <= size:
                if size > k[1]:
                    planned.append((rel, k[1], size, False))
                    pending += size - k[1]
            else:
                planned.append((rel, 0, size, True))
                pending += size
        elif k != [ino, size, mtime]:
            planned.append((rel, 0, size, True))
            pending += size
    chunks = []
    spent = 0
    complete = True
    for rel, start, end, replace in planned:
        if spent >= budget:
            complete = False
            break
        if rel.endswith(".out"):
            allowed = budget - spent
            if end - start > allowed:
                end = start + allowed
                complete = False
        chunks.append((rel, start, end, replace))
        spent += end - start
    return chunks, pending, complete


def main():
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    root = os.path.realpath(os.path.expanduser(request["root"]))
    if not os.path.isdir(root):
        sys.stdout.buffer.write(_line({"protocol": PROTOCOL,
                                       "error": "no such directory: " + root}))
        return
    files = listing(root)
    chunks, pending, complete = plan_chunks(
        files, request.get("known", {}), request.get("budget", 64 * 1024 * 1024))
    header = {
        "protocol": PROTOCOL,
        "root": root,
        "time": time.time(),
        "files": files,
        "pending": pending,
        "chunks": len(chunks),
        "complete": complete,
        "squeue": squeue_report(),
        "processes": orca_processes(),
    }
    out = sys.stdout.buffer
    out.write(_line(header))
    for rel, start, end, replace in chunks:
        try:
            with open(os.path.join(root, rel), "rb") as f:
                f.seek(start)
                data = f.read(end - start)
        except OSError:
            data = b""
        z = zlib.compress(data, ZLIB_LEVEL)
        out.write(_line({"path": rel, "offset": start, "replace": replace,
                         "rawlen": len(data), "zlen": len(z)}))
        out.write(z)
    out.flush()


def _line(doc):
    """One JSON line, as bytes, for `sys.stdout.buffer`."""
    return (json.dumps(doc) + "\n").encode("utf-8")


if __name__ == "__main__":
    main()
