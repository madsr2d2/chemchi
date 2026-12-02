"""The exploration core's shared vocabulary: the constants every
part reads, the errors a step raises, and the small pure helpers both the
planning and the route need.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator



from .units import EH_TO_KJ_PER_MOL

# A ceiling and every energy a pot step prints and `step.json` stores
# are kJ/mol.

# Maximum energy deviation (kJ/mol) between a verified saddle's reactant-matching
# IRC end and the separated partners' reference energy (the step's reference) for the
# saddle to count as a `first step`. Across 33 real GFN2-xTB explorations (1,500+
# verified reactant-matching IRC ends, both 1- and 2-partner, gas and ALPB water),
# physical encounter complexes lie within [-27, +17] kJ/mol of the separated
# partners; 80 kJ/mol leaves ample margin for strong ion-dipole complexes and
# high-energy conformers while excluding non-physical IRC ends hundreds of kJ/mol
# below the separated partners.
FIRST_STEP_RC_TOLERANCE_KJ = 80.0


def end_matches_reference_energy(end_energy_eh: float | None,
                                 ref_energy_eh: float | None) -> bool:
    """Whether an IRC end's energy lies within `FIRST_STEP_RC_TOLERANCE_KJ` of
    the separated partners' reference energy. Returns True when either energy
    is unavailable so folders without a reference keep their graph check."""
    if end_energy_eh is None or ref_energy_eh is None:
        return True
    delta_kj = (end_energy_eh - ref_energy_eh) * EH_TO_KJ_PER_MOL
    return abs(delta_kj) <= FIRST_STEP_RC_TOLERANCE_KJ

# The Energy ceiling's default, in kJ/mol, measured as a TS guess's barrier
# against the step's reference. The grid test on the dioxirane insertion measured
# a 74 kJ/mol barrier against the separated partners, so 150 keeps the
# measured reactions and drops the rest.
DEFAULT_CEILING = 150


# A step's wait limit: an exploration runs on the person's machine for hours,
# so every `wait` gets one number it can pass to the binary.
STEP_TIMEOUT_S = 6 * 3600


# A conformer search is the one step that can run for a day, so it is waited
# on in chunks of an hour: each `wait` gets this limit, the plan prints one
# progress line per chunk it outlives, and there is no total cap.
# `plan_timeout` is the one place that reads it.
CREST_CHUNK_S = 60 * 60


# The exit status a step's own `chemchi` returns when Ctrl-C interrupted it
# (the CLI's `EXIT_INTERRUPTED`): not a job failure.
INTERRUPTED = 130


# The exit status a step's own `chemchi` returns when it refused the command
# (the CLI's `EXIT_USAGE`), as `run` does for an input with errors: the job
# never started, so no failure and no output.
USAGE = 2


# The exit status a step's own `chemchi` returns when a `wait` reached its
# `--timeout` with the job still running (the CLI's `EXIT_TIMEOUT`). The plan
# repeats that wait for a chunked conformer search.
TIMEOUT = 4

def plan_timeout(name: str) -> str:
    """A step's wait limit as the plan writes it into a `--timeout`: a
    conformer search gets one chunk, every other step `STEP_TIMEOUT_S`."""
    return str(CREST_CHUNK_S if name == "CREST_TIMEOUT" else STEP_TIMEOUT_S)

class PotStepError(Exception):
    """A Pot step cannot run: a missing file, a partner it cannot read, or a
    job that failed. `pot_manifest.PotError` is the pot's own manifest
    failing, not one step's."""

class StatusRecordError(PotStepError):
    """A route record `pot status` cannot read: the file exists but does not
    parse. Only `pot status` is strict; a render and the TUI skip it."""

@dataclass(frozen=True)
class Failure:
    """A chain line that ended its job badly: the job it names and why.
    `kind` is `failed` (the job's output shows an ORCA error) or `killed` (it
    ended with no ORCA error, as when stopped from outside: nothing is
    recorded and the next call runs it again). The reason is one line, so a
    table row holds it."""
    job: str
    reason: str
    kind: str = "failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "reason",
                           " ".join(str(self.reason).split()))

    def __str__(self) -> str:
        return f"{self.job}: {self.reason}" if self.job else self.reason

class Stopped(Exception):
    """A step that stops the whole command without a job failure: an
    interrupted run, a `wait` that timed out with its job still running.
    Nothing is recorded as a failure."""

class Refused(Stopped):
    """A `run` refused for its input, or a `derive` refused for its draft: it
    ends only its own EC's chain, with a printed note, and records no failure.
    The next call tries the job again. A caller with no EC to end it
    in -- the set writer, the docking -- lets it stop the command."""

class TimedOut(Exception):
    """A `wait` that timed out with its job still running. Unlike a stop, an
    unfinished docking is an error and writes no plan."""

# A step's one document: its partners, Candidates, consent, pools, plan,
# reference, parent and, once pruned, what the prune kept, each a section.
# Its schema versions every section.
STEP_FILE = "step.json"

STEP_SCHEMA = 1

# A grid's one record, `grids/<name>/grid.json`: the start, Drivers and axes it
# was built from, the reference its heights were measured from, its scan's
# outcome, its attempts by guess point, its gate pass and its saddle.
GRIDS = "grids"
GRID_FILE = "grid.json"
GRID_SCHEMA = 2

# Each partner's conformer pool -- supplied, a CREST search or a rigid
# molecule's ETKDG ensemble -- lives in `pools/<label>/`.
POOLS = "pools"


def pool_job(label: str) -> str:
    """A partner's pool folder relative to its step: `pools/<label>`."""
    return f"{POOLS}/{label}"


# The remedy every refusal of a folder or pot an older chemchi wrote ends with.
FRESH_FOLDER = "rerun in a fresh folder"


def set_signature(changes: list) -> str:
    """A Bond-change set's canonical signature: its changes as sorted JSON,
    so two records of one set compare equal whatever order the file lists
    them in."""
    return json.dumps(
        sorted(changes or [], key=lambda change: json.dumps(change,
                                                            sort_keys=True)),
        sort_keys=True, separators=(",", ":"))









def scan_folder_name(scan: dict) -> str:
    """A grid's folder: a grid names itself."""
    return scan["name"]


# The route's own pid record beside the step's plan, and the marker a stopped
# run leaves: a job that has not ended reads `running` only while the route
# that owns it is alive.
ROUTE_PID = "route.pid"

ROUTE_STOPPED = "route.stopped"



# --------------------------------------------------------------------------
# The route: xtb scans, full OptTS, the gate, the merge and one IRC
# --------------------------------------------------------------------------

# Per-stage resource allocation (ADR 0074): one thread per job whenever the
# stage fills the core budget, and spare cores split up to MAX_STAGE_THREADS
# per job with KMP_BLOCKTIME_DEFAULT when multi-threaded and unset.
MAX_STAGE_THREADS = 8
KMP_BLOCKTIME_DEFAULT = "100000"


def stage_resources(jobs: int, cores: int) -> tuple[int, int]:
    """`(workers, threads)` for a stage with `jobs` runnable items under
    `cores`: `(0, 1)` when empty, else `workers = min(jobs, cores)` and
    `threads = max(1, min(MAX_STAGE_THREADS, cores // workers))`."""
    if jobs <= 0:
        return 0, 1
    budget = max(1, cores)
    workers = min(jobs, budget)
    threads = max(1, min(MAX_STAGE_THREADS, budget // workers))
    return workers, threads


def child_env(base_env: dict[str, str], threads: int) -> dict[str, str]:
    """Fresh child environment for a job running on `threads` threads: sets
    OMP/MKL/OpenBLAS thread counts and stack size, and injects `KMP_BLOCKTIME`
    only when `threads > 1` and `KMP_BLOCKTIME` is absent from `base_env`."""
    env = dict(base_env)
    env["OMP_NUM_THREADS"] = str(threads)
    env["MKL_NUM_THREADS"] = str(threads)
    env["OPENBLAS_NUM_THREADS"] = str(threads)
    env["OMP_STACKSIZE"] = "1G"
    if threads > 1 and "KMP_BLOCKTIME" not in base_env:
        env["KMP_BLOCKTIME"] = KMP_BLOCKTIME_DEFAULT
    return env


class CoreBudget:
    """Thread-safe core-count reservation keeping simultaneous children within
    the `--cores` budget, including mixed-count resumed inputs."""

    def __init__(self, cores: int) -> None:
        self.cores = max(1, cores)
        self._used = 0
        self._cond = threading.Condition()

    @contextlib.contextmanager
    def reserve(self, need: int) -> Iterator[None]:
        want = max(1, need)
        with self._cond:
            while self._used + want > self.cores:
                self._cond.wait()
            self._used += want
        try:
            yield
        finally:
            with self._cond:
                self._used -= want
                self._cond.notify_all()

ROUTE_ENERGY = 0.4      # kJ/mol, the merge's energy

ROUTE_FREQUENCY = 5.0   # cm-1, the merge's lowest imaginary mode




# --------------------------------------------------------------------------
# The reference every TS is measured against: the separated partners
# --------------------------------------------------------------------------
REFERENCE_LEVEL = "GFN2-xTB"



FAILURE_MARKERS = ("ORCA finished by error termination",
                    "ORCA TERMINATED ABNORMALLY",
                    "aborting the run", "abnormal termination of xtb")


def scan_xyz(atoms: list, comment: str) -> str:
    """One XYZ frame of `atoms`, with `comment` on its second line."""
    return (f"{len(atoms)}\n{comment}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))


def comment_energy(comment: str) -> float | None:
    """The energy an XYZ comment line carries: an `energy:` field when it
    has one, else its first decimal number, else None."""
    match = re.search(r"energy:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
                      comment)
    if match is not None:
        return float(match.group(1))
    match = re.search(r"[-+]?\d+\.\d+", comment)
    return float(match.group(0)) if match else None


def atomic_write_text(path: Path | str, text: str) -> bool:
    """Atomically write `text` to `path` via a unique temporary file in the
    same directory and `os.replace`. Returns True when an existing file was
    replaced."""
    target = Path(path)
    replaced = target.exists()
    fd, tmp_name = tempfile.mkstemp(
        dir=target.parent, prefix=f"{target.name}.", suffix=".tmp")
    os.close(fd)
    temporary = Path(tmp_name)
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return replaced


@contextlib.contextmanager
def dir_lock(directory: Path | str, *, blocking: bool = True,
             create: bool = False) -> Iterator[None]:
    """Hold an advisory exclusive `flock` on `directory`'s own file descriptor
    so no lockfile is left behind in the folder."""
    path = Path(directory)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDONLY)
    try:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, flags)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
