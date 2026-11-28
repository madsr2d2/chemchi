"""The exploration core's shared vocabulary: the constants every
part reads, the errors a step raises, and the small pure helpers both the
planning and the route need.
"""
from __future__ import annotations

import contextlib
import json
import threading
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator



from .units import EH_TO_KJ_PER_MOL

# A ceiling and every energy a pot step prints and `candidates.json` stores
# are kJ/mol.

# Maximum energy deviation (kJ/mol) between a verified saddle's reactant-matching
# IRC end and the separated partners' reference energy (`reference.json`) for the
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
    is unavailable so folders without `reference.json` keep their graph check."""
    if end_energy_eh is None or ref_energy_eh is None:
        return True
    delta_kj = (end_energy_eh - ref_energy_eh) * EH_TO_KJ_PER_MOL
    return abs(delta_kj) <= FIRST_STEP_RC_TOLERANCE_KJ

# The Energy ceiling's default, in kJ/mol, measured as a TS guess's barrier
# against `reference.json`. The grid test on the dioxirane insertion measured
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

class ExploreError(Exception):
    """An exploration step cannot run: a missing file, a partner it cannot
    read, or a job that failed."""

class StatusRecordError(ExploreError):
    """A route record `pot status` cannot read: the file exists but does not
    parse. Only `pot status` is strict; a render and the TUI skip it."""

@dataclass(frozen=True)
class Failure:
    """A chain line that ended its job badly: the job it names and why. `job`
    is empty for a writer the chain could not run (a refused set), which no
    per-EC failure file records. `kind` is `failed` (the job's output shows an
    ORCA error) or `killed` (it ended with no ORCA error, as when stopped from
    outside: nothing is recorded and the next call runs it again). The reason
    is one line, so a table row
    holds it."""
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

PLAN_SCHEMA = 8


# --------------------------------------------------------------------------
# The identity a derived record carries, and the kept set a reader filters by
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class SetIdentity:
    """A per-Candidate record's identity: the Candidate's own Bond-change
    set, as the canonical signature the plan's Candidates answer to."""
    signature: str


@dataclass(frozen=True)
class ScanIdentity:
    """A grid's identity: its folder name, its start and the Candidate the
    standing plan says it belongs to."""
    answer: int
    name: str = ""
    start: str = ""


class Kept:
    """The kept set of the plan that now stands: the set signatures and the
    ranks of the Candidates it keeps, and the scans it holds. A derived
    record belongs to it when its own set signature is one of them, or --
    for a record that names only a rank -- when that rank is kept. A grid's
    record is held while its folder exists; one the plan no longer lists is
    unattributable and stays, answering to the rank its own record names."""

    def __init__(self, signatures: Iterable = (), ranks: Iterable = (),
                 known_signatures: Iterable = (), known_ranks: Iterable = (),
                 scans: Callable[[str, int], ScanIdentity] | None = None
                 ) -> None:
        self.signatures = frozenset(signatures)
        self.ranks = frozenset(ranks)
        self.known_signatures = frozenset(known_signatures)
        self.known_ranks = frozenset(known_ranks)
        # None when the caller built the set without a plan: a grid
        # record's identity then falls back to the rank it names. Otherwise
        # a callable that works one out on demand.
        self.scans = scans

    def holds(self, identity: object) -> bool:
        if isinstance(identity, ScanIdentity) and self.scans is not None:
            # A grid record is shown while its folder exists; which Candidate
            # it answers to is `answer_ranks`' question.
            return True
        if isinstance(identity, SetIdentity) and identity.signature is not None:
            if identity.signature in self.signatures:
                return True
            # A set the document no longer names belongs to no Candidate the
            # plan can drop: the record is shown, and answers to none.
            return identity.signature not in self.known_signatures
        answer = getattr(identity, "answer", None)
        if answer in self.ranks:
            return True
        return answer not in self.known_ranks

    def holds_rank(self, rank: int) -> bool:
        """Whether the plan keeps the Candidate `rank` names; a rank the
        document no longer lists is unattributable and stays."""
        if rank in self.ranks:
            return True
        return rank not in self.known_ranks

    def scan_identity(self, name: str, answer: int) -> ScanIdentity:
        """The identity of the grid in folder `name`: its standing plan row's
        start and Candidate, else the rank the record itself names."""
        if self.scans is not None:
            return self.scans(name, answer)
        return ScanIdentity(answer=answer, name=name)

    def __bool__(self) -> bool:
        return bool(self.signatures or self.ranks)

    def __repr__(self) -> str:
        return (f"Kept({len(self.signatures)} signatures, "
                f"{len(self.ranks)} ranks)")


def set_signature(changes: list) -> str:
    """A Bond-change set's canonical signature: its changes as sorted JSON,
    so two records of one set compare equal whatever order the file lists
    them in. A Nested folder name carries the same string, so one
    signature names both a set and the folder that answers to it."""
    return json.dumps(
        sorted(changes or [], key=lambda change: json.dumps(change,
                                                            sort_keys=True)),
        sort_keys=True, separators=(",", ":"))









def scan_folder_name(scan: dict) -> str:
    """A grid's folder: a grid names itself."""
    return scan["name"]


# The route's own pid record beside `plan.json`, and the marker a stopped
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
    OMP/MKL thread counts and stack size, and injects `KMP_BLOCKTIME` only
    when `threads > 1` and `KMP_BLOCKTIME` is absent from `base_env`."""
    env = dict(base_env)
    env["OMP_NUM_THREADS"] = str(threads)
    env["MKL_NUM_THREADS"] = str(threads)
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

ROUTE_LIMITS = (
    "A reaction forming three bonds has no set. R76 and R82 are missed, at "
    "unknown height. R80 and R81 are not found by this route either, and R101 "
    "has a set but is not reached from the partners.",
    "+150 is an xtb height for choosing what to look at, not a chemical "
    "barrier.",
    "A clean result means not found in this search, not ruled out.",
    "Charged Candidates are planned like neutral ones; the published "
    "measurements are on neutral singlets.",
    "The conformer search takes hours on a large partner, and the "
    "10-conformer default is chosen for cost, not proven.",
    "A reused ensemble is only what that search found: its conformer count "
    "and energy window are the search's, not a promise about the whole "
    "conformational space.",
)



# --------------------------------------------------------------------------
# The reference every TS is measured against: the separated partners
# --------------------------------------------------------------------------
REFERENCE_SCHEMA = 1

REFERENCE_LEVEL = "GFN2-xTB"



# The chain the xtb-scan route replaced wrote its jobs under `c<rank>/ec-<G>/`,
# or `ec-<G>/` for a plan that carried no Candidate rank. The scan route writes
# `scans/` and never these, so a folder holding one was made by the removed
# route and its jobs say nothing the scan route can resume, unless the folder
# also holds a `plan.json`: then the folder is this route's, the old jobs are
# ignored as every route reader ignores them, and the status read reports a
# plan it cannot read.
REMOVED_CHAIN_JOBS = tuple(
    f"{prefix}ec-*/{stage}/job.inp"
    for prefix in ("c*/", "")
    for stage in ("opt", "align/s*", "aligned", "aligned-constrained",
                  "push/s*", "push/ts", "target", "ts"))

FAILURE_MARKERS = ("ORCA finished by error termination",
                    "ORCA TERMINATED ABNORMALLY",
                    "aborting the run", "abnormal termination of xtb")
