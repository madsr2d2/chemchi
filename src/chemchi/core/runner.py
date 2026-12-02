"""Start and stop ORCA, xtb and CREST: find the binary, tell a login node, end a tree.

Each has one way of being done here: the binary rule, the login-node
refusal, the signals and the processes a stop selects.
"""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from . import logtext
from .parser import Program

# The real ORCA ships ~90 `orca_*` modules beside the driver. Ten is the bar
# that admits a minimal installation while refusing another program called
# `orca`: the GNOME screen reader has no such neighbours.
MIN_ORCA_MODULES = 10

# `sinfo` can hang behind a busy scheduler; a login-node check must not hold
# every `run` up for longer than this.
SINFO_TIMEOUT_S = 10.0

# What `run` leaves beside the output: `<pid> <host> <start ticks>`. It is the
# last word on liveness when the probe cannot tell, and it is ignored on
# a machine that did not start the process.
PIDFILE_SUFFIX = ".orca.pid"
STOPPED_SUFFIX = ".stopped"

# What each program's `--version` must say for the binary to be itself:
# xtb and CREST have no `orca_*` neighbours to recognize them by, and a
# wrong program started on a job wastes the person's time.
VERSION_MARKERS = {"xtb": "xtb version",
                   "crest": "Conformer-Rotamer Ensemble Sampling Tool"}

# A `--version` that hangs must not hang `run` with it.
VERSION_TIMEOUT_S = 10.0

# The tokens that name an xtb or CREST run's thread count.
THREAD_FLAGS = {"xtb": ("-P", "--parallel"), "crest": ("-T",)}


class RunError(Exception):
    """A job cannot be run or stopped as asked. The message says what to do."""


def resolution_help(program: str, flag: str, env_file: Path | None) -> str:
    """The tail of a not-found message: how to name the binary, and the
    per-root file that can name it once and for all."""
    how = f"pass {flag} PATH or set CHEMCHI_{program.upper()}"
    if env_file is not None:
        how += f" in {env_file}"
    return how


def find_orca(explicit: str | None = None, env: Mapping[str, str] | None = None,
              env_file: Path | None = None) -> Path:
    """The ORCA binary: `explicit`, else `$CHEMCHI_ORCA`, else `orca` on
    PATH.

    `env` is the environment `CHEMCHI_ORCA` is looked up in -- the process
    environment unless a caller passes the per-root `.chemchi.env` merged
    UNDER it, so the process still wins. `env_file` is that file's
    path, named in a not-found message so the caller knows where the value can
    be recorded once."""
    env = os.environ if env is None else env
    candidate = explicit or env.get("CHEMCHI_ORCA") or shutil.which("orca")
    if not candidate:
        raise RunError(f"ORCA not found: {resolution_help('orca', '--orca', env_file)}")
    path = Path(os.path.realpath(candidate))
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RunError(f"{path} is not an executable file")
    try:
        modules = [entry for entry in path.parent.iterdir()
                   if entry.name.startswith("orca_")]
    except OSError:
        modules = []  # a directory we cannot read has no modules we can see
    if len(modules) < MIN_ORCA_MODULES:
        raise RunError(f"{path} is not ORCA: no orca_* programs beside it "
                       f"({resolution_help('orca', '--orca', env_file)})")
    return path


def find_program(program: str, explicit: str | None = None,
                 env: Mapping[str, str] | None = None,
                 env_file: Path | None = None) -> Path:
    """The xtb or CREST binary: `explicit`, else `$CHEMCHI_XTB` /
    `$CHEMCHI_CREST`, else `xtb` / `crest` on PATH. `env` and `env_file` are
    `find_orca`'s, so the per-root environment file can name the binary too.

    Unlike ORCA, neither program has module files to recognize it by, so the
    program must say its own name in `--version`; anything else is refused
    before a job is started on it. The check runs in a throwaway directory,
    so a program that writes a file while asked its version cannot litter the
    job's."""
    env = os.environ if env is None else env
    candidate = (explicit or env.get(f"CHEMCHI_{program.upper()}")
                 or shutil.which(program))
    if not candidate:
        raise RunError(f"{program} not found: "
                       f"{resolution_help(program, f'--{program}', env_file)}")
    path = Path(os.path.realpath(candidate))
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RunError(f"{path} is not an executable file")
    try:
        with tempfile.TemporaryDirectory() as scratch:
            done = subprocess.run([str(path), "--version"], cwd=scratch,
                                  stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True,
                                  timeout=VERSION_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        done = None  # could not start, or answered too slowly to be trusted
    if done is None or VERSION_MARKERS[program] not in done.stdout + done.stderr:
        raise RunError(f"{path} is not {program}: its --version does not say so "
                       f"({resolution_help(program, f'--{program}', env_file)})")
    return path


def command_threads(program: str, tokens: list[str]) -> int | None:
    """The thread count an xtb or CREST command line names, or None when
    it names none. Only the flag-then-value form counts; a value that is not
    an integer is not a thread count this runner can use. The flags are the
    program's own spelling: `-P`/`--parallel` for xtb, `-T` for CREST."""
    return logtext.int_value_after(tokens, *THREAD_FLAGS[program])


def slurm_login_node() -> str | None:
    """Why this machine is a SLURM login node, or None when it is not one
    -- or when `sinfo` cannot say, which refuses nothing."""
    if not (shutil.which("squeue") and shutil.which("sinfo")):
        return None
    try:
        done = subprocess.run(["sinfo", "-h", "-N", "-o", "%N"],
                              capture_output=True, text=True,
                              timeout=SINFO_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    nodes = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    host = socket.gethostname()
    short = host.split(".")[0]
    if host in nodes or short in nodes:
        return None
    listed = ", ".join(sorted(nodes)[:5]) + (", ..." if len(nodes) > 5 else "")
    return (f"this machine ({short}) is not one of SLURM's nodes ({listed}): "
            "ORCA started here would run on the login node. Submit it to the queue "
            "instead (chemchi cannot yet), or pass --local if this machine is meant "
            "to run it")


def _state(pid: int) -> str | None:
    """The single-letter state in `/proc/<pid>/stat` (`R`, `S`, `Z`, ...) or
    None when it cannot be read. The command name in field 2 is parenthesised
    and may hold spaces and `)`, so the state is the first field after the
    LAST `)`."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    end = stat.rfind(")")
    if end < 0:
        return None
    rest = stat[end + 1:].split()
    return rest[0] if rest else None


def input_stem(args: list[str]) -> str | None:
    """The job an `orca` driver was started on: its first argument that is
    an input file, as a stem (`/a/b/job.inp` -> `job`); None when none is."""
    for arg in args[1:]:
        if arg and not arg.startswith("-") and arg.endswith(".inp"):
            return Path(arg).name[:-4]
    return None


def alive(pid: int) -> bool:
    """Whether `pid` is a running process. A zombie (`Z`) is not alive: it has
    already exited, and only its parent's `wait` is owed."""
    state = _state(pid)
    return state is not None and state != "Z"


def start_ticks(pid: int) -> int | None:
    """Field 22 of `/proc/<pid>/stat`: when the process started, in clock
    ticks since boot, or None when it cannot be read or parsed. The file name
    can hold spaces and `)`, so count fields from the LAST `)`, as `_state`
    does. A platform without /proc answers None, which skips the pid-reuse
    check."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    end = stat.rfind(")")
    if end < 0:
        return None
    rest = stat[end + 1:].split()
    try:
        return int(rest[19])
    except (IndexError, ValueError):
        return None


def pidfile_path(job_dir: Path, stem: str, program: str = "orca") -> Path:
    """Where `run` records the process it started. ORCA keeps
    `<stem>.orca.pid`; xtb and CREST get `<stem>.<program>.pid`, so one
    directory can hold a job of each without them overwriting each other."""
    suffix = PIDFILE_SUFFIX if program == Program.ORCA else f".{program}.pid"
    return Path(job_dir) / f"{stem}{suffix}"


def write_pidfile(job_dir: Path, stem: str, pid: int, program: str = "orca") -> Path:
    """Record the process `run` started at the job's pid file, so a refresh
    whose probe cannot tell can still say whether the job is dead.
    Ticks 0 means this machine cannot read them: the file then only says the
    pid was seen, and the pid-reuse check is skipped."""
    path = pidfile_path(job_dir, stem, program)
    path.write_text(f"{pid} {socket.gethostname()} {start_ticks(pid) or 0}\n")
    return path


def read_pidfile(job_dir: Path, stem: str,
                 program: str = "orca") -> tuple[int, str, int] | None:
    """`(pid, host, ticks)` from the job's pid file, or None when the file is
    absent, unreadable or malformed. A half-written file is read as absent,
    never as a dead process."""
    try:
        text = pidfile_path(job_dir, stem, program).read_text()
    except OSError:
        return None
    parts = text.split()
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]), parts[1], int(parts[2])
    except ValueError:
        return None


def stopped_marker_path(job_dir: Path, stem: str) -> Path:
    """Where `stop` records that it ended the job's run, so `show` reads the
    job as stopped whatever liveness mode asks."""
    return Path(job_dir) / f"{stem}{STOPPED_SUFFIX}"


def write_stopped_marker(job_dir: Path, stem: str) -> Path:
    path = stopped_marker_path(job_dir, stem)
    path.write_text("stopped\n")
    return path


def clear_stopped_marker(job_dir: Path, stem: str) -> None:
    try:
        stopped_marker_path(job_dir, stem).unlink()
    except OSError:
        pass


def driver_pids(job_dir: Path, stem: str) -> list[int]:
    """The pids of the `orca` drivers running `stem.inp` in `job_dir`.

    A module process (`orca_scf_mpi`) names no input, and one directory can
    hold several jobs, so the driver's own command line decides. Another
    user's process files are unreadable and skipped -- those are not ours to
    signal."""
    wanted = Path(job_dir).resolve()
    found = []
    try:
        entries = [entry for entry in os.scandir("/proc") if entry.name.isdigit()]
    except OSError:
        return []
    for entry in entries:
        pid = int(entry.name)
        base = f"/proc/{pid}"
        try:
            with open(f"{base}/comm") as f:
                name = f.read().strip()
            if name != "orca":
                continue
            cwd = Path(os.readlink(f"{base}/cwd")).resolve()
            if cwd != wanted:
                continue
            with open(f"{base}/cmdline", "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue  # gone or not ours since the scan began
        if input_stem(args) == stem and alive(pid):
            found.append(pid)
    return sorted(found)


def program_pids(job_dir: Path, program: str, coordinate: str | tuple[str, ...]) -> list[int]:
    """The pids of the `program` processes running `coordinate` in
    `job_dir`.

    xtb and CREST have no driver: the coordinate file (or all distinguishing
    tokens, e.g. `("dock", host, guest)` for `xtb dock`) on the process's own
    command line decides, together with `/proc`'s name for it and its working
    directory. Any argument is looked at, as `driver_pids` looks at any
    argument for the input stem: a shebang script's interpreter inserts its
    own path before the command's arguments. Another user's process files are
    unreadable and skipped, as in `driver_pids`."""
    needed = (coordinate,) if isinstance(coordinate, str) else tuple(coordinate)
    if not needed:
        return []
    wanted = Path(job_dir).resolve()
    found = []
    try:
        entries = [entry for entry in os.scandir("/proc") if entry.name.isdigit()]
    except OSError:
        return []
    for entry in entries:
        pid = int(entry.name)
        base = f"/proc/{pid}"
        try:
            with open(f"{base}/comm") as f:
                name = f.read().strip()
            if name != program:
                continue
            cwd = Path(os.readlink(f"{base}/cwd")).resolve()
            if cwd != wanted:
                continue
            with open(f"{base}/cmdline", "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue  # gone or not ours since the scan began
        if all(tok in args[1:] for tok in needed) and alive(pid):
            found.append(pid)
    return sorted(found)


def descendants(pid: int) -> list[int]:
    """Every process below `pid` in the parent chain, `pid` itself excluded.

    Built from every `/proc/<n>/stat` in one pass: asking each live process
    for its children would race the tree changing under the walk."""
    children: dict[int, list[int]] = {}
    try:
        entries = [entry for entry in os.scandir("/proc") if entry.name.isdigit()]
    except OSError:
        return []
    for entry in entries:
        try:
            stat = Path(f"/proc/{entry.name}/stat").read_text()
        except OSError:
            continue  # exited between the scan and the read
        end = stat.rfind(")")
        rest = stat[end + 1:].split() if end >= 0 else []
        if len(rest) < 2:
            continue  # the second field after ')' is the parent pid
        children.setdefault(int(rest[1]), []).append(int(entry.name))
    found: list[int] = []
    seen: set[int] = set()
    stack = [pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in seen:
                seen.add(child)
                found.append(child)
                stack.append(child)
    return sorted(found)


def start_orca(orca: Path, job_dir: Path, stem: str,
               settle: float, env: dict | None = None) -> tuple[int, int | None, list[str]]:
    """Start ORCA on `<stem>.inp` in `job_dir`, detached, and watch it for
    `settle` seconds. Returns `(pid, returncode, tail)`: the code is None and
    the tail empty while it is still running. `env` is the child's environment
    (the merged `.chemchi.env`); None inherits this process's.

    ORCA parallelises across MPI ranks (`%pal nprocs`), so each rank is pinned
    to one OpenMP/BLAS thread to avoid rank-by-thread oversubscription, and
    OpenMPI binding defaults to `none` so workers inherit the caller's CPU
    affinity mask (such as `taskset`) instead of resetting it."""
    job_dir = Path(job_dir)
    out_path = job_dir / f"{stem}.out"
    child_env = os.environ.copy() if env is None else dict(env)
    child_env["OMP_NUM_THREADS"] = "1"
    child_env["MKL_NUM_THREADS"] = "1"
    child_env["OPENBLAS_NUM_THREADS"] = "1"
    if not child_env.get("OMPI_MCA_hwloc_base_binding_policy"):
        child_env["OMPI_MCA_hwloc_base_binding_policy"] = "none"
    # Mode "x": a second run must never overwrite the first one's output.
    with open(out_path, "x") as out:
        proc = subprocess.Popen(
            [str(orca), f"{stem}.inp"],
            cwd=job_dir,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=child_env,
        )
    deadline = time.monotonic() + settle
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if proc.poll() is None:
        return proc.pid, None, []
    lines = out_path.read_text(errors="replace").splitlines()
    return proc.pid, proc.returncode, lines[-10:]


def _raise_stack_limit() -> None:
    """Give the child the largest stack the machine allows. xtb asks for
    RLIMIT_STACK's soft limit raised to its hard limit on large molecules; a
    platform that refuses leaves the inherited limit alone, and the program
    still runs."""
    try:
        import resource
        _soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
        resource.setrlimit(resource.RLIMIT_STACK, (hard, hard))
    except (ImportError, OSError, ValueError):
        pass


def start_program(binary: Path, job_dir: Path, stem: str, tokens: list[str],  # noqa: PLR0913
                  settle: float,
                  env: dict | None = None) -> tuple[int, int | None, list[str]]:
    """Start an xtb or CREST job, detached, and watch it for `settle`
    seconds; returns `(pid, returncode, tail)` as `start_orca` does.

    The command is the job file's tokens with its own first element -- the
    program's name -- replaced by the resolved binary, run without a shell.
    `env` is the child's base environment (the merged `.chemchi.env`),
    the parent's when None; on top of it the threads the command
    names are set and `OMP_STACKSIZE=4G` when neither names one. The child's
    stack limit is raised in `preexec_fn`. Mode `"x"` output, as for ORCA:
    never overwrite."""
    job_dir = Path(job_dir)
    out_path = job_dir / f"{stem}.out"
    env = os.environ.copy() if env is None else dict(env)
    threads = command_threads(tokens[0], tokens)
    if threads is not None:
        env["OMP_NUM_THREADS"] = str(threads)
    if "OMP_STACKSIZE" not in env:
        env["OMP_STACKSIZE"] = "4G"
    with open(out_path, "x") as out:
        proc = subprocess.Popen(
            [str(binary), *tokens[1:]],
            cwd=job_dir,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=env,
            preexec_fn=_raise_stack_limit,
        )
    deadline = time.monotonic() + settle
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if proc.poll() is None:
        return proc.pid, None, []
    lines = out_path.read_text(errors="replace").splitlines()
    return proc.pid, proc.returncode, lines[-10:]


def _same_process(pid: int, expected_ticks: int | None) -> bool:
    """True when `pid` is still alive and has not been recycled by the OS."""
    if not alive(pid):
        return False
    return expected_ticks is None or start_ticks(pid) == expected_ticks


def stop_tree(roots: list[int], grace: float) -> tuple[list[int], list[int]]:
    """SIGTERM the roots and their descendants, then SIGKILL whatever is
    still alive after `grace` seconds. Returns `(pids, killed)`; only the
    pids passed in -- found by `driver_pids` -- are ever signalled."""
    pids: set[int] = set()
    for root in roots:
        if alive(root):
            pids.add(root)
        pids.update(descendants(root))
    ordered = sorted(pids)
    ticks = {pid: start_ticks(pid) for pid in ordered}
    for pid in ordered:
        _signal(pid, signal.SIGTERM)
    _wait_gone(ordered, grace)
    killed = [pid for pid in ordered if _same_process(pid, ticks[pid])]
    for pid in killed:
        _signal(pid, signal.SIGKILL)
    _wait_gone(killed, 2.0)
    return ordered, killed


def _signal(pid: int, sig: int) -> None:
    """One signal, with the two ways it can fail named: a pid that is already
    gone is fine, a pid that is not ours is not."""
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass
    except PermissionError:
        raise RunError(f"cannot signal pid {pid}: not yours") from None


def _wait_gone(pids: list[int], seconds: float) -> None:
    """Poll `alive` every 0.1 s until none of `pids` is, or `seconds` pass.
    `os.waitpid` is what turns our own dead child from a zombie into a gone
    pid; for a pid that is not ours it raises and there is nothing to do."""
    deadline = time.monotonic() + seconds
    while True:
        for pid in pids:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
        if not any(alive(pid) for pid in pids):
            return
        if time.monotonic() >= deadline:
            return
        time.sleep(0.1)
