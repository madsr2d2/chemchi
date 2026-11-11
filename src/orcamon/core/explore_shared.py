"""The exploration core's shared vocabulary: the constants every
part reads, the errors a step raises, and the small pure helpers both the
planning and the route need.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import bondset
from . import graph as cgr


# A ceiling and every energy `explore` prints and `candidates.json` stores
# are kJ/mol.

# The Energy ceiling's counts the screen prints, in kJ/mol, and its default.
# The screen and `explore.md`'s funnel both read them here.
CEILINGS = (125, 250, 375)

DEFAULT_CEILING = 250


# A step's wait limit: an exploration runs on the person's machine for hours,
# so every `wait` gets one number it can pass to the binary.
STEP_TIMEOUT_S = 6 * 3600


# A conformer search is the one step that can run for a day, so it is waited
# on in chunks of an hour: each `wait` gets this limit, the plan prints one
# progress line per chunk it outlives, and there is no total cap.
# `plan_timeout` is the one place that reads it.
CREST_CHUNK_S = 60 * 60


# The exit status a step's own `orcamon` returns when Ctrl-C interrupted it
# (the CLI's `EXIT_INTERRUPTED`): not a job failure.
INTERRUPTED = 130


# The exit status a step's own `orcamon` returns when it refused the command
# (the CLI's `EXIT_USAGE`), as `run` does for an input with errors: the job
# never started, so no failure and no output.
USAGE = 2


# The exit status a step's own `orcamon` returns when a `wait` reached its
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
    """A route record `--status` cannot read: the file exists but does not
    parse. Only `--status` is strict; a render and the TUI skip it."""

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

PLAN_SCHEMA = 5

SCAN_KEYS = ("kind", "pose", "bonds", "answer", "atoms", "changes", "set")

PROTON_SCAN_KEYS = SCAN_KEYS + ("held", "proton", "held_separation")

NESTED_SCHEMA = 1



# The route's own pid record beside `plan.json`, and the marker a stopped
# run leaves: a job that has not ended reads `running` only while the route
# that owns it is alive.
ROUTE_PID = "route.pid"

ROUTE_STOPPED = "route.stopped"

REQUEST_SCHEMA = 1

REQUEST_KEYS = ("schema", "conformers", "poses", "charged_concerted")



# --------------------------------------------------------------------------
# The route: xtb scans, two OptTS stages, the gate, the merge and one IRC
# --------------------------------------------------------------------------

# The two OptTS stages and the IRC use this many threads per job; at most
# `cores // 2` jobs run at once. A lone core gets one thread and no
# `%pal`.
ROUTE_THREADS = 2

ROUTE_ENERGY = 0.4      # kJ/mol, the merge's energy

ROUTE_FREQUENCY = 5.0   # cm-1, the merge's lowest imaginary mode

SCAN_POINTS = 19


# A held heavy bond is tried at the covalent sum plus these extra lengths,
# and a Nested scan allows at most this many holds per Candidate-pose.
PROTON_HOLDS = (0.3, 0.5, 0.7)

NESTED_HOLDS = 3

# A One-bond scan's frame is the held geometry only when its held bond is
# this close to the hold; past it the pose is used.
HOLD_FRAME_TOLERANCE = 0.2

# xtb reads a `$constrain` distance in Bohr, while a `$scan` value is in A.
BOHR_PER_ANGSTROM = 1.8897

def _scan_target(elements, change: dict) -> float:
    """The length a scanned bond moves to: a formed bond its covalent sum, a
    broken bond 1.6 times it."""
    first, second = change["bond"]
    length = bondset.covalent_sum(elements[first], elements[second])
    return length if change["kind"] == cgr.FORMED else length * bondset.TARGET_BROKEN

ROUTE_LIMITS = (
    "A reaction forming three bonds has no set. R76 and R82 are missed, at "
    "unknown height. R80 and R81 are not found by this route either, and R101 "
    "has a set but is not reached from the partners.",
    "+150 is an xtb height for choosing what to look at, not a chemical "
    "barrier.",
    "A clean result means not found in this search, not ruled out.",
    "Charged pairs have never been run on this route. All measurements are on "
    "neutral singlets.",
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

_FAILURE_MARKERS = ("ORCA finished by error termination",
                    "ORCA TERMINATED ABNORMALLY",
                    "aborting the run", "abnormal termination of xtb")
