"""The exploration's route: the inputs a scan, a TS and an IRC job
need, the route runner and one tier's steps.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import os
import re
import signal
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import bondset, candidates, chain, liveness, pool, runner
from .geometry import bonds, read_xyz, read_xyz_frames
from .units import EH_TO_KJ_PER_MOL

from . import explore_shared as shared
from .explore_shared import BOHR_PER_ANGSTROM, ExploreError, Failure, HELD_FALLBACK_MARKER, HOLD_FRAME_TOLERANCE, INTERRUPTED, PROTON_HOLDS, ROUTE_PID, ROUTE_STOPPED, ROUTE_THREADS, Refused, SCAN_POINTS, Stopped, TIMEOUT, TimedOut, USAGE, scan_target, scan_folder_name
from .explore_kept import scan_shared_with, chosen, every_kept
from .explore_planning import heavy_changes, set_heavy_changes, partner_jobs
from .explore_pools import source_poses
from .candidates import Candidates, as_candidates
from .explore_records import (Answer, Pass, Plan, Reference, same_saddle, as_plan,
                              as_saddle,
                              read_answers,
                              read_passes, read_reference, read_saddles, read_set,
                              route_scan_entries, saddle_members, saddle_path,
                              write_answer, write_nested, write_pass, write_saddle)
from .explore_species import record_reaction, candidate_graph, graph_mapping, reaction_between

def route_pid_path(tree: Path | str) -> Path:
    return Path(tree) / ROUTE_PID

def route_stopped_path(tree: Path | str) -> Path:
    return Path(tree) / ROUTE_STOPPED

def write_route_pid(tree: Path | str, kind: str = "route") -> None:
    """Record this process as the owner of the folder's jobs, before it
    starts any of them. `kind` is `route` for the TS tier and
    `plan` for the plan tier: both hold the folder against a second writing
    tier, but only a route runs scans and guesses, so only its
    record speaks for them in a status read."""
    pid = os.getpid()
    route_pid_path(tree).write_text(
        f"{pid} {socket.gethostname()} {runner.start_ticks(pid) or 0} {kind}\n")

def clear_route_pid(tree: Path | str) -> None:
    """Remove the route record, only when it is this process's: a second
    `--ts` on the folder must not erase the first's."""
    try:
        fields = route_pid_path(tree).read_text().split()
    except OSError:
        return
    if fields and fields[0] != str(os.getpid()):
        return
    try:
        route_pid_path(tree).unlink()
    except OSError:
        pass

def clear_route_stopped(tree: Path | str) -> None:
    try:
        route_stopped_path(tree).unlink()
    except OSError:
        pass

def write_route_stopped(tree: Path | str) -> None:
    route_stopped_path(tree).write_text("stopped\n")

def folder_owner(tree: Path | str) -> str | None:
    """The kind of writing tier holding the folder: `plan` or `route` while
    its record names a live process, else None. A refusal names the tier it
    found, so a second tier is told what is running."""
    if route_owner(tree, plans=True) != "running":
        return None
    try:
        fields = route_pid_path(tree).read_text().split()
    except OSError:
        return None
    return fields[3] if len(fields) > 3 else "route"

def route_owner(tree: Path | str, plans: bool = False) -> str | None:  # noqa: C901
    """The route that owns the folder's jobs: `running` while the pid it
    wrote is alive, `stopped` when it left its stop marker, `failed` when it
    wrote a pid and that process is gone without a stop, and None when no
    route record exists. Reads a live process and no output.

    A live plan's record isn't a route: unless `plans`, it reads as though
    the record were absent, so a stopped route's jobs still read `stopped`
    while a later plan docks."""
    tree = Path(tree)
    try:
        fields = route_pid_path(tree).read_text().split()
    except OSError:
        fields = []
    if fields:
        try:
            pid = int(fields[0])
        except ValueError:
            pid = None
        if pid is not None:
            host = fields[1] if len(fields) > 1 else None
            ticks = 0
            if len(fields) > 2:
                try:
                    ticks = int(fields[2])
                except ValueError:
                    ticks = 0
            same_host = host is None or host == socket.gethostname()
            if same_host and runner.alive(pid) \
                    and (not ticks or runner.start_ticks(pid) == ticks):
                if plans or (fields[3] if len(fields) > 3 else "route") != "plan":
                    return "running"
                return "stopped" if route_stopped_path(tree).is_file() else None
        if route_stopped_path(tree).is_file():
            return "stopped"
        return "failed"
    if route_stopped_path(tree).is_file():
        return "stopped"
    return None

def route_scan_paths(tree: Path | str, scan: dict) -> Path:
    return Path(tree) / "scans" / scan_folder_name(scan)

def scan_xyz(atoms: list, comment: str) -> str:
    return (f"{len(atoms)}\n{comment}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))

def scan_input(scan: dict, atoms: list, held_value: float | None = None,
               held_auto: bool = False) -> str:
    """The measured xtb `$scan` input: `$constrain` holds each scanned
    coordinate, and `$scan` moves each bond from its start to its target in
    19 points. A Concerted scan moves every bond together. A held bond is a
    `mode=concerted` line with start = end; its `$constrain` value is `auto`
    on a One-bond frame and the held separation in Bohr on the pose."""
    elements = [atom[0] for atom in atoms]
    changes = {tuple(sorted(change["bond"])): change
               for change in scan["changes"]}
    lines = ["$constrain", "  force constant=1.0"]
    if scan["kind"] in ("proton-transfer", "nested"):
        held = sorted(scan["held"])
        if held_auto:
            lines.append(f"  distance: {held[0] + 1}, {held[1] + 1}, auto")
        else:
            stored = (scan["held_separation"] if held_value is None
                      else held_value)
            lines.append(f"  distance: {held[0] + 1}, {held[1] + 1}, "
                         f"{stored * BOHR_PER_ANGSTROM:.6f}")
        scanned = (scan["proton"] if scan["kind"] == "proton-transfer"
                   else scan["scanned"])
        first, second = sorted(scanned)
        lines.append(f"  distance: {first + 1}, {second + 1}, auto")
        held_start = scan["held_separation"] if held_value is None else held_value
        lines.append("$scan")
        lines.append("  mode=concerted")
        lines.append(f"  1: {held_start:.6f}, {held_start:.6f}, "
                     f"{SCAN_POINTS}")
        begin = math.dist(atoms[first][1:], atoms[second][1:])
        if scan["kind"] == "proton-transfer":
            target = bondset.covalent_sum(atoms[first][0], atoms[second][0])
        else:
            target = scan_target(elements, changes[tuple(sorted((first, second)))])
        lines.append(f"  2: {begin:.6f}, {target:.6f}, {SCAN_POINTS}")
        lines.append("$end")
        return "\n".join(lines) + "\n"
    for bond in scan["bonds"]:
        first, second = sorted(bond)
        lines.append(f"  distance: {first + 1}, {second + 1}, auto")
    lines.append("$scan")
    if scan["kind"] == "concerted":
        lines.append("  mode=concerted")
    for number, bond in enumerate(scan["bonds"], 1):
        first, second = sorted(bond)
        begin = math.dist(atoms[first][1:], atoms[second][1:])
        target = scan_target(elements, changes[tuple(sorted(bond))])
        lines.append(f"  {number}: {begin:.6f}, {target:.6f}, {SCAN_POINTS}")
    lines.append("$end")
    return "\n".join(lines) + "\n"

def scan_command(xtb: Path, solvent: str | None, charge: int, mult: int) -> list:
    """The command a scan runs: xtb on the pose with the scan's own input."""
    command = [str(xtb), "pose.xyz", "--opt", "--input", "scan.inp", "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1)]

def read_scan_profile(path: Path | str) -> list:
    """A scan's frames as `(energy, atoms)`, from `xtbscan.log`'s comments
    (`energy: E`). Frames without an energy are left out."""
    found = []
    for comment, atoms in read_xyz_frames(Path(path)):
        match = re.search(r"energy:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
                          comment)
        if match and atoms:
            found.append((float(match.group(1)), atoms))
    return found

def scan_peak(profile: list):
    """A scan's TS guess and its frame energy: the highest frame when the log
    holds exactly 19 frames and that frame is neither the first nor the last,
    as `(atoms, energy)`; else None."""
    if len(profile) != SCAN_POINTS:
        return None
    top = max(range(len(profile)), key=lambda index: profile[index][0])
    if top in (0, len(profile) - 1):
        return None
    return profile[top][1], profile[top][0]

def scan_guess(profile: list):
    """A scan's TS guess atoms, or None when the scan has no peak."""
    peak = scan_peak(profile)
    return None if peak is None else peak[0]

def scan_barrier_kj(profile: list, reference: Reference | None) -> float | None:
    """A scan guess's barrier against `reference.json`, in kJ/mol, or None
    when the scan has no peak or no reference measures it."""
    peak = scan_peak(profile)
    if peak is None or reference is None or reference.energy_eh is None:
        return None
    return (peak[1] - reference.energy_eh) * EH_TO_KJ_PER_MOL

def _route_keywords(run_type: str, solvent: str | None) -> str:
    return "! XTB" + (f" ALPB({solvent})" if solvent else "") + f" {run_type}"

def ts_input(atoms: list, active: set | None, solvent: str | None,  # noqa: PLR0913
             charge: int, mult: int, guess: str, threads: int) -> str:
    """The pinned OptTS input: `%pal` for a job above one thread, `OptTS
    Freq` and `Calc_Hess true`; for TS-active, the answering Candidate's
    atoms, 0-based, with the Hessian taken over those atoms alone and
    `MaxIter 100`. The full stage passes no `active`, so it takes the exact
    Hessian of every atom and `MaxIter 300`; that is the stage the gate reads.
    The first stage is a guess, so a search still running at 100
    cycles is a failed one, and the route falls back to the scan's top frame."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("OptTS Freq", solvent))
    lines.append("%geom")
    lines.append("  Calc_Hess true")
    if active is not None:
        lines.append("  TS_Active_Atoms { "
                     + " ".join(str(atom) for atom in active) + " } end")
    lines.append(f"  MaxIter {100 if active is not None else 300}")
    lines.append("end")
    if active is not None:
        # The first stage's curvature is the set's own: the host's soft modes
        # never enter it, and the Hessian costs a fraction of a full one.  Its
        # surface is modified, so it is a guess and not a saddle -- the full
        # stage is the exact one.
        lines.append("%freq")
        lines.append("  Hybrid_Hess { "
                     + " ".join(str(atom) for atom in active) + " } end")
        lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {guess}")
    return "\n".join(lines) + "\n"

def irc_input(solvent: str | None, charge: int, mult: int, hess: str,  # noqa: PLR0913
              geometry: str, threads: int) -> str:
    """The pinned IRC input: 50 cycles both ways, the full OptTS's Hessian
    and a 0.1 initial displacement."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("IRC", solvent))
    lines.append("%irc")
    lines.append("  MaxIter 50")
    lines.append("  Direction Both")
    lines.append("  InitHess Read")
    lines.append(f'  Hess_Filename "{hess}"')
    lines.append("  DE_Init_Displ 0.1")
    lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {geometry}")
    return "\n".join(lines) + "\n"

def end_command(xtb: Path, side: str, solvent: str | None, charge: int,
                mult: int) -> list:
    """One IRC end's xtb minimisation, read back from `min<side>.xtbopt.xyz`."""
    command = [str(xtb), f"end{side}.xyz", "--opt", "tight", "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1),
                      "--cycles", "500", "--namespace", f"min{side}"]

def comment_energy(comment: str) -> float | None:
    match = re.search(r"energy:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
                      comment)
    if match is not None:
        return float(match.group(1))
    match = re.search(r"[-+]?\d+\.\d+", comment)
    return float(match.group(0)) if match else None

def read_end(path: Path | str) -> dict | None:
    """A minimised IRC end: its energy, elements and bond graph, read from
    the geometry xtb wrote. None when the file cannot be read or has no
    energy in its comment."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    lines = text.splitlines()
    if len(lines) < 2:
        return None
    energy = comment_energy(lines[1])
    try:
        atoms = read_xyz(path)
    except (OSError, ValueError):
        return None
    if energy is None or not atoms:
        return None
    return {"energy_eh": energy, "atoms": atoms,
            "elements": [atom[0] for atom in atoms],
            "bonds": bonds(atoms)}

def _job_converged(view, job: str) -> bool:
    """Whether an ORCA optimisation converged, from `show --json`'s own
    `opt_converged`. A TS-active stage that ran out of cycles is no guess: its
    last geometry can be the product, and the full stage would start there."""
    try:
        shown = view.reader.show(job) or {}
    except Exception:  # an unreadable job is no convergence
        return False
    return bool((shown.get("job") or {}).get("opt_converged"))

def _one_bond_entry(entries: list, pose: int, bond) -> dict | None:
    """The planned one-bond scan of `pose` and `bond`, whichever Candidate
    planned it."""
    wanted = tuple(sorted(bond))
    for entry in entries:
        if entry.get("kind") != "one-bond" or entry.get("pose") != pose:
            continue
        if tuple(sorted(entry["bonds"][0])) == wanted:
            return entry
    return None

def _one_bond_profile(tree, entries: list, pose: int, bond) -> list:
    """The frames of a pose and bond's One-bond scan, or an empty list when
    that scan has no profile yet."""
    entry = _one_bond_entry(entries, pose, bond)
    if entry is None:
        return []
    return read_scan_profile(route_scan_paths(tree, entry) / "scan"
                             / "xtbscan.log")

def _nearest_frame(profile: list, first: int, second: int, separation: float):
    """The frame nearest a held separation, as `(atoms, separation)`, or None
    when no frame is within `HOLD_FRAME_TOLERANCE`."""
    best = None
    for _energy, atoms in profile:
        if len(atoms) <= max(first, second):
            continue
        found = math.dist(atoms[first][1:], atoms[second][1:])
        gap = abs(found - separation)
        if best is None or gap < best[0]:
            best = (gap, atoms, found)
    if best is None or best[0] > HOLD_FRAME_TOLERANCE:
        return None
    return best[1], best[2]

def _bonds_without(atoms, held) -> set:
    """A geometry's bonds with the held bond left out, so a held bond at any
    separation neither passes nor fails the species comparison."""
    pair = tuple(sorted(held))
    return {tuple(bond) for bond in bonds(atoms)
            if tuple(sorted(bond)) != pair}

def _proton_donor(scan: dict, pose) -> tuple | None:
    """The transferring H and its donor: the scan's proton whose element is H
    and the broken bond of its set that still holds it."""
    pair = sorted(scan.get("proton") or [])
    if len(pair) != 2:
        return None
    hydrogen = next((atom for atom in pair
                     if pose.atoms[atom][0] == "H"), None)
    if hydrogen is None:
        return None
    for change in scan.get("changes") or []:
        first, second = change["bond"]
        if change.get("kind") != "broken":
            continue
        if first == hydrogen or second == hydrogen:
            donor = second if first == hydrogen else first
            return hydrogen, donor
    return None

def _frame_is_pose_species(atoms, pose, scan: dict, held) -> bool:
    """Whether a held frame still shows the pose's species: its bond graph
    differs from the pose's only by the held bond, and a Proton-transfer
    frame still holds the transferring H on its donor."""
    if _bonds_without(atoms, held) != _bonds_without(pose.atoms, held):
        return False
    if scan["kind"] != "proton-transfer":
        return True
    donor = _proton_donor(scan, pose)
    if donor is None:
        return True
    hydrogen, other = donor
    return tuple(sorted((hydrogen, other))) in {
        tuple(sorted(bond)) for bond in bonds(atoms)}

def _pose_file_is(pose, job: Path) -> bool:
    """Whether a scan's written start geometry is the pool pose: the marker
    a fallback leaves speaks only for that geometry."""
    try:
        atoms = read_xyz(job / "pose.xyz")
    except (OSError, ValueError):
        return False
    if atoms is None:
        return False
    if len(atoms) != len(pose.atoms):
        return False
    return all(first[0] == second[0]
               and math.dist(first[1:], second[1:]) < 1e-6
               for first, second in zip(atoms, pose.atoms))

def _held_geometry(tree, entries: list, scan: dict, pose):
    """A held scan's starting geometry: the nearest frame of the held bond's
    One-bond scan when that frame is still the pose's species, else the pose.
    Returns `(atoms, held separation, auto, refused)`, where `refused` says a
    near frame existed and was not the pose's species: the run reports that
    fallback, while no near frame at all is a silent pose start."""
    held = sorted(scan["held"])
    profile = _one_bond_profile(tree, entries, scan["pose"], held)
    near = _nearest_frame(profile, held[0], held[1],
                          float(scan["held_separation"]))
    if near is not None and _frame_is_pose_species(near[0], pose, scan, held):
        return near[0], near[1], True, False
    return pose.atoms, float(scan["held_separation"]), False, near is not None

def _reaction_hits(document: candidates.Candidates | dict, candidate: dict, reaction) -> bool:
    """Whether a reaction is the Candidate's own set or its reverse."""
    document = as_candidates(document)
    if reaction is None:
        return False
    graph = candidate_graph(document, candidate)
    if graph_mapping(graph, reaction["graph"]) is not None:
        return True
    reverse = reaction.get("reverse")
    return (reverse is not None
            and graph_mapping(graph, reverse) is not None)

def _candidate_has_hit(tree, document: candidates.Candidates | dict, candidate: dict, saddles: list,  # noqa: PLR0913
                       members: dict, entries: list, sets: dict,
                       poses: dict) -> bool:
    """The existing hit for one Candidate: a verified saddle of its own set
    whose guess is that saddle through the merge, including a scan shared
    with another Candidate."""
    document = as_candidates(document)
    rank = candidate["rank"]
    for record in saddles:
        record = as_saddle(record)
        if record is None or not record.verified:
            continue
        name = record.scan
        reaction = record_reaction(tree, record)[0]
        if reaction is None:
            continue
        if rank not in (members.get(name) or set()):
            entry = next((item for item in entries
                          if scan_folder_name(item) == name), None)
            if entry is None or not scan_shared_with(
                    tree, entry, candidate, sets=sets, poses=poses):
                continue
        if _reaction_hits(document, candidate, reaction):
            return True
    return False

def _nested_rank(tree, entries: list, pose, change: dict) -> tuple:
    """The Nested fallback's order for one changed heavy bond: no interior
    peak first, then the highest end above its own start, then the largest
    pose-to-target change."""
    profile = _one_bond_profile(tree, entries, pose.index, change["bond"])
    rise = (profile[-1][0] - profile[0][0]) if profile else 0.0
    first, second = change["bond"]
    begin = math.dist(pose.atoms[first][1:], pose.atoms[second][1:])
    target = scan_target([atom[0] for atom in pose.atoms], change)
    return (1.0 if scan_guess(profile) is None else 0.0, rise,
            abs(begin - target))

def nested_attempts(tree: Path | str, document: candidates.Candidates | dict,  # noqa: PLR0913
                    plan: Plan | dict, entries: list,
                    saddles: list, members: dict, sets: dict,
                    poses: dict) -> list:
    """The Nested scans this run may start: one held bond, one scanned bond
    and the rest relaxed, for each Candidate with at least two changed
    heavy-atom bonds and no hit after the first pass. At most the plan's
    `nested_bound` attempts are returned."""
    document = as_candidates(document)
    plan = as_plan(plan)
    attempts = []
    for candidate in document.candidates:
        setdoc = sets.get(candidate["rank"])
        if setdoc is None or len(set_heavy_changes(setdoc)) < 2:
            continue
        if _candidate_has_hit(tree, document, candidate, saddles, members,
                              entries, sets, poses):
            continue
        if not candidates.charge_free(document, candidate, tree) \
                and not plan.charged_concerted:
            continue
        for pose in pool.shortlist(setdoc, list(poses.values()),
                                   plan.starts or 1):
            found = pool.resolve(setdoc, pose.atoms)
            if found is None:
                continue
            pairs = [tuple(sorted(pair)) for pair in found.changes]
            changes = [{"bond": list(pair), "kind": change["kind"]}
                       for pair, change in zip(pairs, setdoc.changes)]
            heavy = heavy_changes(changes, pose.atoms)
            if len(heavy) < 2:
                continue
            ranked = sorted(heavy, key=lambda change: _nested_rank(
                tree, entries, pose, change), reverse=True)
            held, scanned = ranked[0], ranked[1]
            held_bond = sorted(held["bond"])
            profile = _one_bond_profile(tree, entries, pose.index, held_bond)
            peak = scan_guess(profile)
            if peak is not None:
                separations = [round(math.dist(peak[held_bond[0]][1:],
                                               peak[held_bond[1]][1:]), 6)]
            else:
                covalent = bondset.covalent_sum(pose.atoms[held_bond[0]][0],
                                                pose.atoms[held_bond[1]][0])
                separations = [round(covalent + extra, 6)
                               for extra in PROTON_HOLDS]
            atoms = sorted({atom for change in changes
                            for atom in change["bond"]})
            for separation in separations:
                attempts.append({
                    "kind": "nested", "pose": pose.index,
                    "bonds": sorted([held_bond, sorted(scanned["bond"])]),
                    "held": held_bond, "scanned": sorted(scanned["bond"]),
                    "held_separation": separation, "answer": candidate["rank"],
                    "atoms": atoms, "changes": changes,
                    "set": candidate["changes"]})
    return attempts[:max(0, int(plan.nested_bound or 0))]

@dataclass(frozen=True)
class RouteInputs:
    """Everything one route run needs, as one value: the arm and the tree,
    the environment, the standing document and plan, the binaries and the
    core count, and whether the run stops at the merge."""
    arm: Arm
    tree: Path | str
    env: dict
    document: Candidates | dict
    plan: Plan
    binaries: dict
    cores: int
    progress: object = None
    no_irc: bool = False


@contextlib.contextmanager
def signal_handlers(handler: signal.Handlers | Callable[..., object] | None):
    """Install `handler` for SIGTERM and SIGINT for the block, restoring
    whatever was there before on every exit path."""
    previous = previous_int = None
    try:
        previous = signal.signal(signal.SIGTERM, handler)
    except (ValueError, AttributeError):
        pass
    try:
        previous_int = signal.signal(signal.SIGINT, handler)
    except (ValueError, AttributeError):
        pass
    try:
        yield
    finally:
        for number, saved in ((signal.SIGTERM, previous),
                              (signal.SIGINT, previous_int)):
            if saved is None:
                continue
            try:
                signal.signal(number, saved)
            except (ValueError, AttributeError):
                pass


class RouteRun:
    """One route's run: the locks, the stop event, the children it started,
    the timings and the notes are state on this object, and each step of the
    route is a method that reads it.

    A stop during the run still ends every child it started: the interrupt
    handler sets `stop`, ends the xtb children in `active` and the run's own
    `chemchi` children, and the exit path stops every ORCA job in
    `started_jobs` by its folder."""

    def __init__(self, inputs: RouteInputs):
        self.arm = inputs.arm
        self.tree = Path(inputs.tree)
        self.env = inputs.env
        self.document = as_candidates(inputs.document)
        plan = as_plan(inputs.plan)
        if plan is None:  # a route reads a plan its caller replanned first
            raise ExploreError("explore --ts: the plan could not be written")
        self.plan = plan
        self.binaries = inputs.binaries
        self.cores = inputs.cores
        self.progress = inputs.progress
        self.no_irc = inputs.no_irc
        self.worker_count = max(1, self.cores // 2)
        self.threads = ROUTE_THREADS if self.cores >= 2 else 1
        self.run_env = dict(self.env)
        self.run_env["OMP_NUM_THREADS"] = str(self.threads)
        self.run_env["MKL_NUM_THREADS"] = str(self.threads)
        self.run_env["OMP_STACKSIZE"] = "1G"
        # One writer at a time for timings.jsonl and for the two child sets.
        self.timings_lock = threading.Lock()
        self.active: set = set()
        self.active_lock = threading.Lock()
        self.started_jobs: set = set()
        self.started_lock = threading.Lock()
        # The stop event: set by the interrupt handler, and never cleared.
        self.stop = threading.Event()
        # What this run recorded, filled in as the phases run.
        self.poses: dict = {}
        self.entries: list = []
        self.charge = 0
        self.mult = 1
        self.scans: dict = {}
        self.barriers: dict = {}
        self.guesses: dict = {}
        self.passes: list = []
        self.kept: list = []
        self.reference: Reference | None = None
        self.notes: list = []

    def kept_set(self):
        """Every Candidate the document names and every scan the plan lists:
        the route merges against and returns what the base branch showed, so
        its readers are not filtered by the ceiling (see `every_kept`)."""
        return every_kept(self.document, self.plan, self.tree)

    # -- the phases -------------------------------------------------------
    def run(self) -> dict:
        with signal_handlers(self.interrupt):
            clear_route_stopped(self.tree)
            write_route_pid(self.tree)
            try:
                self._prepare()
                self._run_scans()
                self._run_stage_phase()
                self._fold_passes()
                if self.no_irc:
                    self._record_unverified()
                    return self.result()
                self._run_irc_phase()
                self._nested_phase()
                return self.result()
            finally:
                self._finish()

    def _prepare(self) -> None:
        source = ((self.plan.pool or {}).get("source")) or "dock"
        self.poses = {pose.index: pose for pose in source_poses(self.tree, source)}
        self.entries = route_scan_entries(self.tree)
        self.reference = read_reference(self.tree)
        self.charge, self.mult = pair_charge_mult(self.arm, self.tree,
                                                  self.document)

    def _run_scans(self) -> None:
        # One-bond and Concerted scans run first: a Proton-transfer or Nested
        # scan reads the held bond's One-bond frames.
        first = [entry for entry in self.entries
                 if entry.get("kind") not in ("proton-transfer", "nested")]
        later = [entry for entry in self.entries
                 if entry.get("kind") in ("proton-transfer", "nested")]
        for group in (first, later):
            with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
                list(workers.map(self.run_scan, group))
        self.guesses = {name: guess for name, guess in self.scans.items()
                        if guess is not None}

    def _run_stage_phase(self) -> None:
        with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
            list(workers.map(self.run_stages, sorted(self.guesses)))

    def _run_irc_phase(self) -> None:
        with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
            list(workers.map(self.run_irc, self.kept))

    def _nested_phase(self) -> None:
        # The Nested fallback: one second phase, after the first pass's IRCs,
        # for a concerted Candidate with no hit of its own. One held bond,
        # one scanned bond and the rest relaxed, never a grid, and never
        # under --no-irc (which returned above).
        if self.stop.is_set() or (self.plan.nested_bound or 0) <= 0:
            return
        # Only a Candidate the plan kept may spend the bound: a folder
        # replanned to a lower ceiling leaves the dropped Candidate's
        # `set.json` behind, and its work is work the plan never showed.
        kept_ranks = {candidate["rank"] for candidate in chosen(
            self.document, None, True, read_reference(self.tree))}
        sets = self._nested_sets(kept_ranks)
        kept = self.kept_set()
        saddles = read_saddles(self.tree, kept)
        members = saddle_members(self.document, saddles,
                                 read_answers(self.tree, kept),
                                 read_passes(self.tree, kept))
        attempts = nested_attempts(self.tree, self.document, self.plan,
                                   self.entries, saddles, members, sets,
                                   self.poses)
        for attempt in attempts:
            attempt["folder"] = scan_folder_name(attempt)
        if not attempts:
            return
        write_nested(self.tree, attempts)
        self.entries.extend(attempts)
        with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
            list(workers.map(self.run_scan, attempts))
        self.guesses.update({name: guess for name, guess in self.scans.items()
                             if guess is not None and name not in self.guesses})
        fresh = {name: self.guesses[name] for name in
                 (attempt["folder"] for attempt in attempts)
                 if self.guesses.get(name) is not None}
        before = len(self.passes)
        with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
            list(workers.map(self.run_stages, sorted(fresh)))
        accepted = self._accept_nested(self.passes[before:])
        with ThreadPoolExecutor(max_workers=self.worker_count) as workers:
            list(workers.map(self.run_irc, accepted))

    def _nested_sets(self, kept_ranks: set) -> dict:
        sets = {}
        for candidate in self.document.candidates:
            if candidate["rank"] not in kept_ranks:
                continue
            try:
                setdoc = read_set(
                    self.tree / f"c{candidate['rank']}" / "set.json")
            except (OSError, bondset.SetFileError):
                continue
            if setdoc.changes == candidate.get("changes"):
                sets[candidate["rank"]] = setdoc
        return sets

    def _accept_nested(self, nested_passes: list) -> list:
        existing = read_saddles(self.tree, self.kept_set())
        accepted: list = []
        for pass_record in sorted(
                nested_passes,
                key=lambda item: (item.energy_eh, item.scan)):
            same = [record for record in [*existing, *accepted]
                    if same_saddle(pass_record, record)]
            if same:
                if any(record.scan == pass_record.scan
                       for record in same):
                    accepted.append(pass_record)
                continue
            accepted.append(pass_record)
        return accepted

    # -- one scan and one guess -------------------------------------------
    def _held_start(self, scan: dict, pose, job: Path):
        """A scan's starting geometry, its held value and whether the held
        constraint is `auto`, with a refused held frame recorded in the run's
        notes and the scan's folder.

        The marker speaks only for a start geometry the folder now holds as
        the pose: a finished scan a route left on the reacted frame is not
        claimed as a fallback it never made, while an unfinished one has its
        start and input cleared so it runs from the pose."""
        marker = job.parent / HELD_FALLBACK_MARKER
        if scan["kind"] not in ("proton-transfer", "nested"):
            marker.unlink(missing_ok=True)
            return pose.atoms, None, False
        geometry, held_value, held_auto, refused = _held_geometry(
            self.tree, self.entries, scan, pose)
        finished = ((job / "job.out").is_file()
                    and normal_termination(job / "job.out"))
        if (refused and not finished and (job / "pose.xyz").is_file()
                and not _pose_file_is(pose, job)):
            for name in ("pose.xyz", "scan.inp", "job.out", "xtbscan.log"):
                (job / name).unlink(missing_ok=True)
        landing = not (job / "pose.xyz").is_file()
        claimed = refused and (landing or _pose_file_is(pose, job))
        if claimed:
            note = (f"{scan['folder']}: the held frame is not the pose's "
                    "species; starts from the pose")
            marker.write_text(note + "\n")
            if note not in self.notes:
                self.notes.append(note)
        else:
            marker.unlink(missing_ok=True)
        return geometry, held_value, held_auto

    def run_scan(self, entry: dict) -> None:
        scan = entry
        folder = route_scan_paths(self.tree, scan)
        job = folder / "scan"
        job.mkdir(parents=True, exist_ok=True)
        answer = folder / "answer.json"
        if not answer.is_file():
            recorded = next((candidate for candidate in self.document.candidates
                             if candidate["rank"] == scan["answer"]), None)
            write_answer(folder, Answer(
                answer=scan["answer"], atoms=scan["atoms"],
                changes=scan["changes"],
                set=(scan.get("set") if scan.get("set") is not None
                     else (None if recorded is None
                           else recorded.get("changes")))))
        if self.stop.is_set():
            return
        pose = self.poses.get(scan["pose"])
        if pose is None:
            self.notes.append(f"{entry['folder']}: no pose {scan['pose']} in the pool")
            return
        geometry, held_value, held_auto = self._held_start(scan, pose, job)
        if not (job / "pose.xyz").is_file():
            (job / "pose.xyz").write_text(scan_xyz(geometry, pose.label))
        if not (job / "scan.inp").is_file():
            (job / "scan.inp").write_text(scan_input(
                scan, geometry, held_value, held_auto))
        command = scan_command(self.binaries["xtb"],
                               self.plan.solvent or None,
                               self.charge, self.mult)
        (job / "job.xtb").write_text(" ".join(command) + "\n")
        finished = ((job / "job.out").is_file()
                    and normal_termination(job / "job.out"))
        if not finished:
            start = time.time()
            try:
                text = self.run_child(command, job)
                (job / "job.out").write_text(text)
            except OSError as exc:
                (job / "job.out").write_text(str(exc) + "\n")
            self.timing("scan", entry["folder"], start, time.time())
        profile = read_scan_profile(job / "xtbscan.log")
        self.scans[entry["folder"]] = scan_guess(profile)
        self.barriers[entry["folder"]] = scan_barrier_kj(
            profile, self.reference)

    def run_stages(self, name: str) -> None:
        if self.stop.is_set():
            return
        barrier = self.barriers.get(name)
        if barrier is None:
            # No reference means no barrier: the guess cannot be judged
            # against a missing zero, so it starts nothing.
            self.notes.append(f"{name}: the guess's barrier is unknown without "
                              "reference.json; no OptTS")
            return
        ceiling = self.plan.ceiling
        if ceiling is not None and barrier > ceiling:
            self.notes.append(f"{name}: the guess's barrier {barrier:.1f} "
                              f"kJ/mol is above the ceiling {ceiling:g}; "
                              "no OptTS")
            return
        scan = self._entry(name)
        folder = route_scan_paths(self.tree, scan)
        prior = self._active_stage(name, scan, folder)
        if prior is None:
            return
        passed = self._full_stage(name, scan, folder, prior)
        if passed is None:
            return
        record = self._pass_record(name, scan, passed)
        write_pass(folder, record)
        self.passes.append(record)

    def _entry(self, name: str) -> dict:
        return next(entry for entry in self.entries if entry["folder"] == name)

    def _active_stage(self, name: str, scan: dict, folder: Path):
        solvent = self.plan.solvent or None
        guess = self.guesses[name]
        active = folder / "ts-active"
        active.mkdir(parents=True, exist_ok=True)
        (active / "guess.xyz").write_text(scan_xyz(guess, "the scan's top frame"))
        if not (active / "job.inp").is_file():
            (active / "job.inp").write_text(ts_input(
                scan["atoms"], scan["atoms"], solvent, self.charge, self.mult,
                "guess.xyz", self.threads))
        start = time.time()
        failure, started = _run_orca_job(
            self.arm, self.tree, self.run_env, active.relative_to(self.tree),
            on_start=self.remember)
        if started:
            self.timing("ts-active", name, start, time.time(),
                        _job_span(self.arm, self.tree,
                                  active.relative_to(self.tree)))
        if failure == "stopped" or self.stop.is_set():
            return None
        if failure:
            self.notes.append(f"{name} ts-active: {failure}")
        view = chain.View(chain.Reader(self.arm, self.tree))
        converged = failure is None and _job_converged(
            view, str(active.relative_to(self.tree)))
        if failure is None and not converged:
            self.notes.append(
                f"{name}: the TS-active stage did not converge, so the "
                "full stage starts from the scan's top frame")
        try:
            final = (view.reader.geom(str(active.relative_to(self.tree)))
                     or {} if converged else {})
        except Exception:  # a job without a geometry is no geometry
            final = {}
        return view, converged, final, guess

    def _full_stage(self, name: str, scan: dict, folder: Path, prior):
        view, converged, final, guess = prior
        solvent = self.plan.solvent or None
        full = folder / "full"
        full.mkdir(parents=True, exist_ok=True)
        atoms = final.get("atoms") or []
        (full / "guess.xyz").write_text(
            scan_xyz(atoms, "the TS-active final geometry") if atoms
            else scan_xyz(guess, "the scan's top frame"))
        if not (full / "job.inp").is_file():
            (full / "job.inp").write_text(ts_input(
                scan["atoms"], None, solvent, self.charge, self.mult,
                "guess.xyz", self.threads))
        start = time.time()
        failure, started = _run_orca_job(
            self.arm, self.tree, self.run_env, full.relative_to(self.tree),
            on_start=self.remember)
        if started:
            self.timing("full", name, start, time.time(),
                        _job_span(self.arm, self.tree,
                                  full.relative_to(self.tree)))
        if failure:
            if failure != "stopped":
                self.notes.append(f"{name} full: {failure}")
            return None
        if self.stop.is_set():
            return None
        pairs = [tuple(change["bond"]) for change in scan["changes"]]
        if not chain.gate(view, str(full.relative_to(self.tree)), pairs):
            return None
        geometry = view.reader.geom(str(full.relative_to(self.tree))) or {}
        full_atoms = [tuple(atom) for atom in geometry.get("atoms") or []]
        if full_atoms:
            (full / "ts.xyz").write_text(
                scan_xyz(full_atoms, "the full OptTS geometry"))
        energy = view.final_energy(str(full.relative_to(self.tree)))
        imaginary = view.imaginary(str(full.relative_to(self.tree))) or []
        stiff = chain.stiff_modes(imaginary)
        if energy is None or not stiff:
            self.notes.append(f"{name}: the full OptTS has no energy or no stiff mode")
            return None
        return energy, stiff, imaginary, pairs

    def _pass_record(self, name: str, scan: dict, passed) -> Pass:
        energy, stiff, imaginary, pairs = passed
        return Pass(scan=name, kind=scan["kind"], answer=scan["answer"],
                    energy_eh=energy, imaginary=stiff[0]["cm1"],
                    imaginary_modes=[mode["cm1"] for mode in imaginary],
                    pairs=pairs)

    # -- the merge and the ends -------------------------------------------
    def _fold_passes(self) -> None:
        existing = read_saddles(self.tree, self.kept_set())
        kept = []
        merged_into = {}
        for candidate in sorted(self.passes, key=lambda item: (item.energy_eh,
                                                              item.scan)):
            same = [record for record in existing
                    if same_saddle(candidate, record)]
            if same:
                # A saddle an earlier run recorded stays that one, even when
                # this pass is slightly lower. The scan that
                # recorded it keeps its pass so a missing IRC can still run.
                if any(record.scan == candidate.scan
                       for record in same):
                    kept.append(candidate)
                else:
                    merged_into[candidate.scan] = same[0].scan
                continue
            absorbed = next((known for known in kept
                             if same_saddle(candidate, known)), None)
            if absorbed is not None:
                merged_into[candidate.scan] = absorbed.scan
                continue
            kept.append(candidate)
        self._record_merges(merged_into)
        self.kept = kept
        self.reference = self.reference or read_reference(self.tree)

    def _record_merges(self, merged_into: dict) -> None:
        # Record the saddle each folded pass was absorbed by, so a render
        # names it under that one saddle even when it is within the rule's
        # thresholds of another.
        for name, into in merged_into.items():
            if into is None:
                continue
            scan = self._entry(name)
            path = route_scan_paths(self.tree, scan) / "pass.json"
            try:
                record = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            record["merged_into"] = into
            write_pass(path.parent, record)

    def _record_unverified(self) -> None:
        for pass_record in self.kept:
            scan = self._entry(pass_record.scan)
            path = saddle_path(self.tree, scan)
            if path.is_file():
                try:
                    held = json.loads(path.read_text())
                except (OSError, ValueError):
                    held = {}
                if held.get("verified"):
                    # `--no-irc` after a verified run keeps the saddle.
                    continue
            record = {
                "scan": pass_record.scan, "kind": scan["kind"],
                "answer": scan["answer"],
                "job": f"scans/{pass_record.scan}/full",
                "energy_eh": pass_record.energy_eh,
                "imaginary": pass_record.imaginary,
                "imaginary_modes": pass_record.imaginary_modes,
                "height_kj": (None if self.reference is None else
                              (pass_record.energy_eh - self.reference.energy_eh)
                              * EH_TO_KJ_PER_MOL),
                "verified": False, "no_irc": True, "reaction": None,
                "ends": None, "rc_energy_eh": None, "pc_energy_eh": None,
                "barrier_kj": None,
            }
            write_saddle(self.tree, scan, record)

    def _already_verified(self, scan: dict) -> bool:
        path = saddle_path(self.tree, scan)
        if not path.is_file():
            return False
        try:
            held = json.loads(path.read_text())
        except (OSError, ValueError):
            return False
        return bool(held.get("verified"))

    def _write_irc_input(self, irc: Path, solvent) -> None:
        irc.mkdir(parents=True, exist_ok=True)
        if not (irc / "job.inp").is_file():
            (irc / "job.inp").write_text(irc_input(
                solvent, self.charge, self.mult, "../full/job.hess",
                "../full/ts.xyz", self.threads))

    def run_irc(self, pass_record: Pass) -> None:
        if self.stop.is_set():
            return
        name = pass_record.scan
        if name is None:  # a pass record names the scan whose gate it is
            return
        scan = self._entry(name)
        if self._already_verified(scan):
            return
        folder = route_scan_paths(self.tree, scan)
        solvent = self.plan.solvent or None
        irc = folder / "irc"
        self._write_irc_input(irc, solvent)
        hess = folder / "full" / "job.hess"
        geometry = folder / "full" / "ts.xyz"
        if not geometry.is_file():
            self.notes.append(f"{name}: no full OptTS geometry for the IRC")
            return
        start = time.time()
        failure, started = _run_orca_job(
            self.arm, self.tree, self.run_env, irc.relative_to(self.tree),
            retry=(irc / "job.out").is_file(), on_start=self.remember)
        if started:
            self.timing("irc", name, start, time.time(),
                        _job_span(self.arm, self.tree,
                                  irc.relative_to(self.tree)))
        if failure:
            self.notes.append(f"{name} irc: {failure}")
            return
        if self.stop.is_set():
            return
        if not hess.is_file():
            # A prepared or real full OptTS may write the Hessian under the
            # job's own name; the IRC reads what is there.
            self.notes.append(f"{name} irc: the full OptTS wrote no job.hess")
        ends = self._irc_ends(name, irc, solvent)
        if ends is None:
            return
        reaction = reaction_between(ends["F"]["elements"],
                                    ends["F"]["bonds"], ends["B"]["bonds"])
        record = self._irc_record(scan, pass_record, ends, reaction)
        write_saddle(self.tree, scan, record)

    def _irc_ends(self, name: str, irc: Path, solvent):
        ends = {}
        for side in ("F", "B"):
            atoms = irc_end(irc, side)
            if atoms is None:
                self.notes.append(f"{name} irc: no {side} end")
                return None
            (irc / f"end{side}.xyz").write_text(scan_xyz(atoms, f"IRC {side} end"))
            product = irc / f"min{side}.xtbopt.xyz"
            if not product.is_file():
                command = end_command(self.binaries["xtb"], side, solvent,
                                      self.charge, self.mult)
                start = time.time()
                try:
                    text = self.run_child(command, irc)
                    (irc / f"min{side}.out").write_text(text)
                except OSError as exc:
                    (irc / f"min{side}.out").write_text(str(exc) + "\n")
                self.timing("end", name, start, time.time())
            ends[side] = read_end(product)
            if ends[side] is None:
                self.notes.append(f"{name} irc: the {side} end was not minimised")
                return None
        return ends

    def _irc_record(self, scan: dict, pass_record: Pass, ends: dict,
                    reaction) -> dict:
        name = pass_record.scan
        reference = self.reference
        height = None
        if (reference is not None and pass_record.energy_eh is not None
                and reference.energy_eh is not None):
            height = ((pass_record.energy_eh - reference.energy_eh)
                      * EH_TO_KJ_PER_MOL)
        return {
            "scan": name, "kind": scan["kind"], "answer": scan["answer"],
            "job": f"scans/{name}/full", "energy_eh": pass_record.energy_eh,
            "imaginary": pass_record.imaginary,
            "imaginary_modes": pass_record.imaginary_modes,
            "height_kj": height,
            "verified": reaction is not None,
            "no_irc": False,
            "reaction": None if reaction is None else {
                "formed": reaction["changes"]["formed"],
                "broken": reaction["changes"]["broken"]},
            "ends": {"rc": f"scans/{name}/irc/minF.xtbopt",
                     "pc": f"scans/{name}/irc/minB.xtbopt"},
            "rc_energy_eh": ends["F"]["energy_eh"],
            "pc_energy_eh": ends["B"]["energy_eh"],
            "barrier_kj": (None if ends["F"]["energy_eh"] is None else
                           (pass_record.energy_eh - ends["F"]["energy_eh"])
                           * EH_TO_KJ_PER_MOL),
        }

    # -- the children, the clock and the notes ----------------------------
    def remember(self, job: str) -> None:
        with self.started_lock:
            self.started_jobs.add(job)

    def run_child(self, command: list, cwd: Path | str) -> str:
        """One xtb step, with its process registered so a SIGTERM that stops
        the run ends it at once instead of waiting for it."""
        process = subprocess.Popen(
            command, cwd=cwd, env=self.run_env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with self.active_lock:
            self.active.add(process)
        try:
            out, _ = process.communicate()
            return out
        finally:
            with self.active_lock:
                self.active.discard(process)

    def interrupt(self, signum: object, frame: object) -> None:
        self.stop.set()
        # This run's own `chemchi` children only, never a process by name:
        # a bystander called `orca` is not ours to signal.
        chain.stop_children()
        with self.active_lock:
            for process in list(self.active):
                try:
                    process.terminate()
                except OSError:
                    pass
        raise KeyboardInterrupt

    def timing(self, kind: str, scan: str, start: float, end: float,
               job_span: tuple[float, float] | None = None) -> None:
        row = {"kind": kind, "scan": scan, "start": start, "end": end}
        if job_span is not None:
            row["job_start"], row["job_end"] = job_span
        with self.timings_lock:
            path = self.tree / "timings.jsonl"
            with path.open("a") as handle:
                handle.write(json.dumps(row) + "\n")

    def result(self) -> dict:
        return {"saddles": read_saddles(self.tree, self.kept_set()),
                "guesses": len(self.guesses),
                "scans": len(self.entries), "notes": self.notes}

    def _finish(self) -> None:
        if self.stop.is_set():
            # A child the stop raced with is stopped before the command can
            # leave it behind, and every ORCA job this run started is
            # stopped by its folder. The marker is what a later
            # `--status` reads in place of the route's pid.
            write_route_stopped(self.tree)
            chain.stop_children()
            with self.started_lock:
                jobs = sorted(self.started_jobs)
            stop_jobs(self.arm, self.tree, self.run_env, jobs)
        clear_route_pid(self.tree)


def run_route(inputs: RouteInputs) -> dict:
    """Run the route's jobs for a folder that holds `plan.json`: every
    planned scan, each guess's two OptTS stages, the gate, the merge and one
    IRC per distinct saddle, with both ends minimised. With `no_irc`, the
    route stops at the merge and records unverified saddles. Returns the
    saddles and the notes; a refused or failed job ends only its own guess."""
    return RouteRun(inputs).run()


def pair_charge_mult(arm: Arm, tree: Path | str,
                     document: candidates.Candidates | dict) -> tuple:
    """The system's charge and multiplicity, from each partner job's own
    input: two partners' combined as the docking combines them, one
    molecule's own."""
    document = as_candidates(document)
    reader = chain.Reader(arm, tree)
    if len(document.partners) == 1:
        found = reader.input(partner_jobs(document)["A"]) or {}
        data = found.get("input") or {}
        return int(data.get("charge") or 0), max(1, int(data.get("mult") or 1))
    charge, mult = 0, 1
    for name, job in sorted(partner_jobs(document).items()):
        found = reader.input(job) or {}
        data = found.get("input") or {}
        charge += int(data.get("charge") or 0)
        mult += int(data.get("mult") or 1) - 1
    return charge, max(1, mult)

def normal_termination(path: Path | str) -> bool:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())

def irc_end(folder: Path, side: str):
    """An IRC's end geometry: `job_IRC_<side>.xyz`, else the last complete
    frame of `job_IRC_<side>_trj.xyz`."""
    single = Path(folder) / f"job_IRC_{side}.xyz"
    if single.is_file():
        try:
            atoms = read_xyz(single)
        except (OSError, ValueError):
            atoms = []
        if atoms:
            return atoms
    frames = read_xyz_frames(Path(folder) / f"job_IRC_{side}_trj.xyz")
    return frames[-1][1] if frames else None

def _job_span(arm: Arm, tree: Path | str,
              job: str | Path) -> tuple[float, float] | None:
    """The job's own start and end as epoch seconds, from its `show`
    record's wall time and last output age, or None when it has neither."""
    document = chain.Reader(arm, tree).show(str(job)) or {}
    info = document.get("job") or {}
    wall, age = info.get("wall_time_s"), info.get("last_output_age_s")
    if not isinstance(wall, (int, float)) or not isinstance(age, (int, float)):
        return None
    end = time.time() - age
    return end - wall, end

def _run_orca_job(arm: Arm, tree: Path | str, env: dict, job: str | Path,  # noqa: C901, PLR0913
                  retry: bool = False,
                  on_start: Callable[[str], None] | None = None
                  ) -> tuple[str | None, bool]:
    """Start and wait for one route job through the arm's own `chemchi`.
    `(None, started)` when it finished, `(note, started)` when it was refused,
    failed or stopped. `started` is False when this call started nothing, so
    a resumed `--ts` writes no timing row for a job it did not start. `retry`
    starts a job whose output ended badly again, keeping the old output: the
    route retries a failed IRC on the next `--ts`."""
    job, tree = str(job), Path(tree)
    view = chain.View(chain.Reader(arm, tree))
    end = chain.job_end(view, job)
    if end.kind == "finished":
        return None, False
    # A job that stopped without an answer is resumed; one that failed is
    # this guess's answer and starts again only when the caller asks (an
    # IRC retry). A job still running is stopped first: this tier owns it.
    restart = retry or end.kind in ("killed", "running", "never run",
                                    "absent")
    if end.kind == "running":
        chain.execute(arm, tree, env, chain.Stop(job))
    if end.kind == "failed" and not retry:
        return f"failed: {end.status or 'ended'}", False
    if (tree / job / "job.out").is_file() and not restart:
        return f"failed: {end.status or 'ended'}", False
    # A short settle: the route starts many small jobs, and a program
    # that died at once is still seen through run's own exit.
    step = chain.Run(job, settle=1,
                     rerun=restart and (tree / job / "job.out").is_file())
    if on_start is not None:
        on_start(str(job))
    done = chain.execute(arm, tree, env, step)
    if done is None:
        return "stopped", False
    if done.returncode < 0 or done.returncode == INTERRUPTED:
        return "stopped", True
    if done.returncode != 0:
        text = (done.stdout + done.stderr).strip()[-300:]
        if done.returncode == USAGE:
            return f"refused: {text or 'refused'}", False
        return f"failed: {text or 'failed'}", True
    wait = chain.execute(
        arm, tree, env,
        chain.Wait(job, str(shared.STEP_TIMEOUT_S), interval=1))
    if wait is None:
        return "stopped", True
    if wait.returncode < 0 or wait.returncode == INTERRUPTED:
        return "stopped", True
    status = view.status(str(job))
    if status == "finished":
        return None, True
    text = (wait.stdout + wait.stderr).strip()[-300:]
    return f"failed: {text or status}", True



# --------------------------------------------------------------------------
# Running the chain's lines
# --------------------------------------------------------------------------
class Arm:
    """What `core.chain` needs of a caller: the environment a step runs with,
    and, for a caller that runs another installed tree's code (a benchmark
    arm), the folder its `chemchi` is in. Without one a step starts as
    `python -m chemchi` under this interpreter (`chain.process_command`)."""

    def __init__(self, bin_dir: Path | str | None, environment: dict):
        self.bin = None if bin_dir is None else Path(bin_dir)
        self.environment = dict(environment)

    def check_env(self, tree: Path | str) -> dict[str, str]:
        env = dict(self.environment)
        env["PWD"] = str(tree)
        env.pop("CHEMCHI_ROOT", None)
        return env

    def root_env(self, tree: Path | str, driver: str) -> dict:
        return self.check_env(tree)

def step_environment() -> dict:
    """The environment an `chemchi` step runs with: this process's, with this
    checkout's source first on `PYTHONPATH`, so `python -m chemchi` imports
    the code that runs the exploration."""
    env = dict(os.environ)
    source = str(Path(__file__).resolve().parents[2])
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
    return env

def stop_jobs(arm: Arm, tree: Path | str, env: dict, jobs: list | set,
              grace: float = 1) -> None:
    """Stop the jobs this run started, by their folder and only those,
    through what `chemchi stop` does. `chain.stop_children`
    has already stopped the run's own `chemchi` children, so this starts the
    stop command directly rather than through that (stopped) child table."""
    for job in sorted({str(item) for item in jobs if item}):
        try:
            subprocess.run([*chain.process_command(arm),
                            *chain.Stop(job, grace).words()],
                           cwd=tree, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        except OSError:
            continue

@contextlib.contextmanager
def interrupt_signals():
    """A SIGTERM or Ctrl-C during a planning tier stops the run's children
    and ends the command through `KeyboardInterrupt`, so the caller can write
    the table from what finished and exit 130."""
    def interrupt(signum, frame):
        chain.stop_children()
        raise KeyboardInterrupt

    with signal_handlers(interrupt):
        yield

def preexisting_jobs(tree: Path | str) -> set:
    """Every job folder the tree already holds, so a draft a cut run left is
    run again rather than written again."""
    found = set()
    for pattern in ("job.inp", "job.toml", "job.xtb"):
        for path in Path(tree).rglob(pattern):
            found.add(str(path.parent.relative_to(tree)))
    return found

def _refuse(tree, step, done) -> str:
    """`propose` refused a set: write its message beside the set it could not
    write, where the table's miss stage reads it."""
    path = Path(tree) / step.out
    text = "" if done is None else (done.stdout + done.stderr).strip()[-300:]
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / "set.refused").write_text(text + "\n")
    return text

def _reason(view, job: str, fallback: str = "") -> str:
    """Why a failed job failed, from its own diagnostics (`chain.job_end`):
    its iteration limit, else the failed flag's message (a lost NEB image names
    its xtb error there), else `fallback`, else "failed". The reason is
    always short: never `wait`'s printout."""
    return chain.job_end(view, job).reason or fallback or "failed"

def _ended(view, job: str, fallback: str = "") -> Failure | None:
    """The `Failure` a job that ended badly makes, or None when it did not:
    `failed` for an ORCA error, `killed` for a job stopped from outside."""
    end = chain.job_end(view, job)
    if end.kind == "failed":
        return Failure(job, end.reason or fallback or "failed")
    if end.kind == "killed":
        return Failure(job, f"stopped: {end.reason}" if end.reason
                       else "stopped", kind="killed")
    return None

def drive(arm: Arm, tree: Path | str, env: dict, view: chain.View,  # noqa: C901, PLR0912, PLR0913, PLR0915
          steps: list, preexisting: set,
          progress: Callable[[str], None] | None = None,
          on_start: Callable[[str], None] | None = None,
          chunked: set | None = None,
          on_chunk: Callable[[str], None] | None = None) -> Failure | None:
    """Run a chain's steps, resuming what the tree holds. Returns the
    step whose job ended badly as a `Failure`, or None when every step ran. A
    cut wait and a wait that timed out with its job still running raise
    `Stopped` (the whole command stops); a `run` or `derive` the program
    refused raises `Refused` (that EC ends): neither records a failure.
    `progress`, when given, is told each job as it starts;
    `on_start`, when given, is told each job this call starts, and never one
    that was already running. A job in `chunked` waits in
    chunks: a `wait` that times out while the job lives is run again, with
    `on_chunk` told once per chunk it outlived, and a job that has gone ends
    the loop."""
    running_at_start = ({path.resolve()
                         for path, entry in liveness.ProcessProbe()
                         .snapshot().items() if entry.alive}
                        if on_start is not None else set())
    for step in steps:
        line = step.line()
        if isinstance(step, (chain.Mkdir, chain.Move)):
            try:
                chain.execute(arm, tree, env, step)
            except OSError as exc:
                return Failure(line, str(exc))
            continue
        verb = step.words()[0]
        job = getattr(step, "job", "")
        derived = isinstance(step, chain.DeriveCrest)
        if verb == "run" and progress is not None:
            progress(f"job: {job}")
        if derived:
            draft = step.draft
            (Path(tree) / Path(draft).parent).mkdir(parents=True, exist_ok=True)
            if draft in preexisting and not view.finished(draft):
                # The interrupted run wrote this draft; the run step after it
                # starts it again.
                continue
        if verb == "run" and job in preexisting and not view.finished(job) \
                and not step.rerun:
            # The tree's unfinished job is started again, as a rerun of a
            # stopped or killed arm does.
            step = dataclasses.replace(step, rerun=True)
        if verb == "run" and on_start is not None:
            # Record only a job this run starts: one already running is the
            # tree's, and the run line refuses it.
            if (Path(tree) / job).resolve() not in running_at_start:
                on_start(job)
        if verb == "propose":
            done = chain.execute(arm, tree, env, step)
            if done is not None and done.returncode != 0:
                return Failure("", _refuse(tree, step, done))
            continue
        draft = step.draft if derived else ""
        done = chain.execute(arm, tree, env, step)
        if verb == "wait" and job in (chunked or ()):
            chunks = 0
            while done is not None and done.returncode == TIMEOUT \
                    and chain.job_end(view, job).kind == "running":
                # The search outlived this chunk and is still alive: one
                # progress line, then the same wait again. No total cap.
                chunks += 1
                if on_chunk is not None:
                    on_chunk(f"{job}: still running · chunk {chunks} · "
                             "waiting again")
                done = chain.execute(arm, tree, env, step)
        if done is None:
            raise Stopped(f"{job or line}: the run was stopped")
        if done.returncode < 0 or done.returncode == INTERRUPTED:
            raise Stopped(f"{job or line}: the run was interrupted")
        if done.returncode != 0:
            text = (done.stdout + done.stderr).strip()[-300:]
            if derived:
                # `derive` refused the draft (a folder in its way, a blocked
                # path): this EC ends with the note.
                raise Refused(f"{draft or job or line}: {text or 'refused'}")
            if verb == "run":
                # `run` refused the command, so the job never started: no
                # output, no failure. The next call starts it once the input
                # is fixed. A run that started and whose program died
                # at once exits EXIT_JOB_BAD instead, and is a failure like
                # any other.
                if done.returncode == USAGE:
                    raise Refused(f"{job or line}: {text or 'refused'}")
                if job and normal_termination(Path(tree) / job / "job.out"):
                    # `run` can report an exit inside its settle window for a
                    # program that actually finished: its own termination line
                    # is the finish.
                    continue
                return _ended(view, job, text) or Failure(job, text or "failed",
                                                          kind="killed")
            if verb == "wait":
                ended = _ended(view, job)
                if ended is None:
                    shown = chain.job_end(view, job).status or "unknown"
                    raise TimedOut(
                        f"{job}: the wait stopped before it finished"
                        f" ({text or shown})")
                return ended
            return Failure(job or line, _reason(view, job, text)
                           if job else text or "failed")
        if verb == "wait":
            ended = _ended(view, job)
            if ended is not None:
                return ended
    return None



# --------------------------------------------------------------------------
# One tier's steps
# --------------------------------------------------------------------------
def write_set(arm: Arm, tree: Path | str, env: dict, view: chain.View,  # noqa: PLR0913
              document: candidates.Candidates | dict,
              candidate: dict) -> Failure | None:
    """Write Candidate N's partner set into its own folder, once.

    A wider region renumbers the Candidates, so a rank's set may now be a
    different one: a set whose changes are not this Candidate's is written
    again."""
    document = as_candidates(document)
    path = Path(tree) / f"c{candidate['rank']}" / "set.json"
    if path.is_file():
        try:
            held = read_set(path)
        except (OSError, bondset.SetFileError):
            held = None
        if held is not None and held.changes == candidate.get("changes"):
            return None
    path.parent.mkdir(parents=True, exist_ok=True)
    return drive(arm, tree, env, view, [chain.Pick(candidate["rank"])],
                 preexisting_jobs(tree))
