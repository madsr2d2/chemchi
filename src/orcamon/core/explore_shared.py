"""The exploration core's shared vocabulary: the constants every
part reads, the errors a step raises, and the small pure helpers both the
planning and the route need.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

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


# --------------------------------------------------------------------------
# The identity a derived record carries, and the kept set a reader filters by
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class SetIdentity:
    """A per-Candidate record's identity: the Candidate's own Bond-change
    set, as the canonical signature the plan's Candidates answer to."""
    signature: tuple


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

    def __init__(self, signatures=(), ranks=(), known_signatures=(),
                 known_ranks=(), scans=None):
        self.signatures = frozenset(signatures)
        self.ranks = frozenset(ranks)
        self.known_signatures = frozenset(known_signatures)
        self.known_ranks = frozenset(known_ranks)
        # None when the caller built the set without a plan: a shared
        # record's identity then falls back to the rank it names. Otherwise
        # a callable that works one out on demand.
        self.scans = scans

    def holds(self, identity) -> bool:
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

    def holds_rank(self, rank) -> bool:
        """Whether the plan keeps the Candidate `rank` names; a rank the
        document no longer lists is unattributable and stays."""
        if rank in self.ranks:
            return True
        return rank not in self.known_ranks

    def scan_identity(self, name: str, answer) -> ScanIdentity:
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


def set_signature(changes) -> str:
    """A Bond-change set's canonical signature: its changes as sorted JSON,
    so two records of one set compare equal whatever order the file lists
    them in. A Nested scan's folder name carries the same string, so one
    signature names both a set and the folder that answers to it."""
    return json.dumps(
        sorted(changes or [], key=lambda change: json.dumps(change,
                                                            sort_keys=True)),
        sort_keys=True, separators=(",", ":"))


def _scan_spec(scan) -> tuple:
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan.get("bonds") or []))
    held = round(float(scan.get("held_separation") or 0.0), 6)
    return (scan.get("kind"), scan.get("pose"), bonds, held,
            tuple(sorted(scan.get("scanned") or ())))


def _scan_resolver(tree, document, plan, kept_candidates, *,  # noqa: C901, PLR0913
                   sets=None, poses=None):
    """A function from a scan's folder to its identity: the scan's spec and
    the first Candidate in rank order that planned it. The answer is read
    from the plan that now stands, never from the sibling `answer.json`.
    `sets` and `poses` are a render's one read of them, so a caller that
    already has them passes them and reads nothing twice. Identities are
    worked out on the first record that asks for one, not for every scan."""
    from .explore_records import read_set
    from .explore_planning import _scan_shared_with, scan_folder_name, source_poses

    scans = getattr(plan, "scans", None) or []
    rows = {scan_folder_name(scan): scan for scan in scans}
    kept_ranks = {candidate["rank"] for candidate in kept_candidates}
    ordered = sorted((candidate for candidate
                      in getattr(document, "candidates", []) or []
                      if candidate["rank"] in kept_ranks),
                     key=lambda candidate: candidate["rank"])
    tree = Path(tree)
    memo: dict = {}
    cache: dict = {}

    def resolve(name: str, answer) -> ScanIdentity:
        if name in memo:
            return memo[name]
        scan = rows.get(name)
        if scan is None:
            found = ScanIdentity(answer=answer, name=name)
        else:
            nonlocal sets, poses
            if sets is None:
                sets = {}
                for candidate in getattr(document, "candidates", []) or []:
                    try:
                        setdoc = read_set(
                            tree / f"c{candidate['rank']}" / "set.json")
                    except (OSError, bondset.SetFileError):
                        continue
                    if setdoc.changes == candidate.get("changes"):
                        setdoc = next(
                            (other for other in sets.values()
                             if other.changes == setdoc.changes), setdoc)
                        sets[candidate["rank"]] = setdoc
            if poses is None:
                source = ((getattr(plan, "pool", None) or {}).get("source")) \
                    or "dock"
                poses = {pose.index: pose
                         for pose in source_poses(tree, source)}
            first = scan.get("answer")
            for candidate in ordered:
                if _scan_shared_with(tree, scan, candidate, sets=sets,
                                     poses=poses, cache=cache):
                    first = candidate["rank"]
                    break
            kind, pose, bonds, held, scanned = _scan_spec(scan)
            found = ScanIdentity(answer=first, name=name, pose=pose,
                                 bonds=bonds, held=held, scanned=scanned)
        memo[name] = found
        return found

    return resolve


def kept_sets(document, ceiling, allow_open_shell, reference=None, *,  # noqa: PLR0913
              plan=None, tree=None, sets=None, poses=None,
              by_screen: bool = False) -> Kept:
    """The kept set of the plan that now stands, for a derived record's
    reader: the signatures and ranks of the Candidates `chosen` keeps, and
    the scans the plan lists. `by_screen` says the document's one Candidate
    is kept by the screen alone (a mapped document), so `chosen` decides
    even with no ceiling."""
    from .explore_planning import chosen

    if ceiling is None and not by_screen:
        # No ceiling has dropped anything: the folder's own document is the
        # plan that stands, and every Candidate in it is kept.
        kept = list(getattr(document, "candidates", []) or [])
    else:
        kept = chosen(document, ceiling, allow_open_shell, reference)
    known = list(getattr(document, "candidates", []) or [])
    scans = (_scan_resolver(tree, document, plan, kept, sets=sets,
                            poses=poses)
             if plan is not None and tree is not None else None)
    return Kept({set_signature(candidate.get("changes")) for candidate in kept},
                {candidate["rank"] for candidate in kept},
                {set_signature(candidate.get("changes")) for candidate in known},
                {candidate["rank"] for candidate in known},
                scans=scans)


def every_kept(document, plan=None, tree=None, *, sets=None, poses=None) -> Kept:
    """The kept set that holds every Candidate the document names, and every
    scan the standing plan lists. The callers whose output the base branch
    showed unfiltered -- the route status, the funnel, the route table and
    `explore.md`, the route's merge and the saddles the route returns --
    pass this, so their output does not change; a reader that shows only the
    Candidates a new ceiling keeps uses `kept_sets` instead."""
    return kept_sets(document, None, True, plan=plan, tree=tree,
                     sets=sets, poses=poses)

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

# A held scan whose nearest frame is no longer the pose's species starts from
# the pose instead, and marks its folder with this file so `--status` reports
# the fallback without rerunning the tier.
HELD_FALLBACK_MARKER = "held-fallback"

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
