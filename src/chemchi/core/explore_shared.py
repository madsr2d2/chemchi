"""The exploration core's shared vocabulary: the constants every
part reads, the errors a step raises, and the small pure helpers both the
planning and the route need.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Callable, Iterable

from . import bondset
from . import graph as cgr


# A ceiling and every energy `explore` prints and `candidates.json` stores
# are kJ/mol.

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

PLAN_SCHEMA = 6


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
    """A shared scan's identity: the scan's folder name and spec, and the
    first Candidate in rank order the standing plan says planned it."""
    answer: int
    name: str = ""
    pose: int = 0
    bonds: tuple = ()
    held: tuple = ()
    scanned: tuple = ()


class Kept:
    """The kept set of the plan that now stands: the set signatures and the
    ranks of the Candidates it keeps, and the scans it holds. A derived
    record belongs to it when its own set signature is one of them, or --
    for a record that names only a rank -- when that rank is kept. A shared
    scan's record belongs to the plan that still holds its scan; a scan the
    plan no longer lists is unattributable and stays, answering to none."""

    def __init__(self, signatures: Iterable = (), ranks: Iterable = (),
                 known_signatures: Iterable = (), known_ranks: Iterable = (),
                 scans: Callable[[str, int], ScanIdentity] | None = None
                 ) -> None:
        self.signatures = frozenset(signatures)
        self.ranks = frozenset(ranks)
        self.known_signatures = frozenset(known_signatures)
        self.known_ranks = frozenset(known_ranks)
        # None when the caller built the set without a plan: a shared
        # record's identity then falls back to the rank it names. Otherwise
        # a callable that works one out on demand.
        self.scans = scans

    def holds(self, identity: object) -> bool:
        if isinstance(identity, ScanIdentity) and self.scans is not None:
            # The plan holds every scan it lists; one it no longer lists is
            # unattributable and stays. A lower ceiling can drop the
            # Candidate a scan first answered to without dropping the scan.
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
        """The identity of the shared scan in folder `name`: its standing
        plan row's spec and the first Candidate in rank order that planned
        it, else the rank the record itself names."""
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
    them in. A Nested scan's folder name carries the same string, so one
    signature names both a set and the folder that answers to it."""
    return json.dumps(
        sorted(changes or [], key=lambda change: json.dumps(change,
                                                            sort_keys=True)),
        sort_keys=True, separators=(",", ":"))









def scan_folder_name(scan: dict) -> str:
    """A scan's folder, named by its pose and atoms, never by a rank: a
    one-bond scan `p<pose>-<i>-<j>` (0-based, lower first), a concerted one
    `p<pose>-all-<first 8 hex of the sha1 of the sorted bond list>`, a
    proton-transfer one `p<pose>-proton-<digest>` and a nested one
    `p<pose>-nested-<digest>`, the digest over the full spec."""
    if scan["kind"] == "one-bond":
        first, second = sorted(scan["bonds"][0])
        return f"p{scan['pose']}-{first}-{second}"
    if scan["kind"] in ("proton-transfer", "nested"):
        scanned = scan.get("proton") if scan["kind"] == "proton-transfer" \
            else scan.get("scanned")
        spec: tuple = (scan["pose"], tuple(sorted(scan["held"])),
                tuple(sorted(scanned or ())),
                round(float(scan.get("held_separation") or 0.0), 6))
        if scan["kind"] == "nested":
            spec += (set_signature(scan.get("set") or []),)
        digest = hashlib.sha1(repr(spec).encode("utf-8")).hexdigest()[:8]
        word = "proton" if scan["kind"] == "proton-transfer" else "nested"
        return f"p{scan['pose']}-{word}-{digest}"
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    digest = hashlib.sha1(repr(bonds).encode("utf-8")).hexdigest()[:8]
    return f"p{scan['pose']}-all-{digest}"


SCAN_KEYS = ("kind", "pose", "bonds", "answer", "atoms", "changes", "set")

PROTON_SCAN_KEYS = SCAN_KEYS + ("held", "proton", "held_separation")

NESTED_SCHEMA = 1



# The route's own pid record beside `plan.json`, and the marker a stopped
# run leaves: a job that has not ended reads `running` only while the route
# that owns it is alive.
ROUTE_PID = "route.pid"

ROUTE_STOPPED = "route.stopped"

REQUEST_SCHEMA = 2

REQUEST_KEYS = ("schema", "conformers", "poses", "charged_concerted", "partners")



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

# A held scan whose nearest frame is no longer the pose's species starts from
# the pose instead, and marks its folder with this file so `--status` reports
# the fallback without rerunning the tier.
HELD_FALLBACK_MARKER = "held-fallback"

# xtb reads a `$constrain` distance in Bohr, while a `$scan` value is in A.
BOHR_PER_ANGSTROM = 1.8897

def scan_target(elements: list, change: dict) -> float:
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

FAILURE_MARKERS = ("ORCA finished by error termination",
                    "ORCA TERMINATED ABNORMALLY",
                    "aborting the run", "abnormal termination of xtb")
