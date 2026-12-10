"""The exploration's route: the inputs a scan, a TS and an IRC job need,
the route runner, and `run_ts`, the TS tier that plans first when it must,
runs the route and rewrites `species.json` when it ends.
"""
from __future__ import annotations

import heapq
import json
import math
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import chain, orca_input
from .geometry import bonds, read_xyz, read_xyz_frames
from .units import EH_TO_KJ_PER_MOL

from . import pot_records as exrecords
from . import pot_shared as shared
from .pot_shared import (CoreBudget, PotStepError, INTERRUPTED, TIMEOUT,
                             USAGE, child_env, comment_energy,
                             end_matches_reference_energy, scan_xyz,
                             stage_resources)
from . import pot_aligned as explaligned
from . import pot_grid
from .pot_folder import ReactionFolder, write_on_stop
from .pot_plan import route_arm, route_binaries, run_plan
from .pot_pools import pool_poses
from .pot_quality import irc_descended, irc_directions, short_irc_directions
from .candidates import Candidates, as_candidates
from .pot_records import (ATTEMPT_PARTS, DROP, Answer, Pass, Plan, Reference,
                              as_plan, attempt_indices, grid_folder,
                              grid_identity, grid_matches, grid_saddle,
                              has_standard_attempt, read_grid, read_reference,
                              read_saddles, reference_stamp, remeasure_grids,
                              route_grid_entries, same_saddle, scan_ended,
                              update_grid, write_answer, write_pass,
                              write_saddle)
from .pot_runtime import (Arm, PotStepRequest, clear_route_stopped, cores,
                              folder_lock, normal_termination, pair_charge_mult,
                              signal_handlers, stop_jobs, write_route_stopped)
from .pot_species import (graph_mapping, lone_h, reactant_species,
                              reaction_between, record_reaction, same_species,
                              species_of)


def _route_scan_paths(tree: Path | str, grid: dict) -> Path:
    return grid_folder(tree, grid.get("folder") or grid["name"])


def guess_key(guess: dict) -> dict:
    """The guess point an attempt is matched by: the point and whether the
    grid's own scan or its long-donor rescan found it."""
    base = guess.get("base")
    return {"scan": (LONG_DONOR if base is not None
                     and Path(base).name == LONG_DONOR else "grid"),
            "point": list(guess["point"])}


# The route's IRC stops after IRC_MAX_ITER steps each way: its verdict is
# the xtb minimisation of its ends, and over 678 route IRCs the frame after
# 10 steps minimised to the same verdict as the 50-step run in 97.8%, the
# rest being paths that ran on into further chemistry.
IRC_MAX_ITER = 10

# An IRC that barely leaves the TS (`pot_quality.short_irc_directions`) runs
# once more with these: ORCA's default gradient thresholds stop it on flat
# GFN2-xTB surfaces, and a larger initial displacement clears flat ridges in
# fewer steps. When only one direction was short, only that direction reruns;
# the retry stops early once its requested directions descend past
# IRC_RETRY_STOP_KJ. The first run steps aside as IRC_SHORT, and its presence
# spends the one retry.
IRC_RETRY_MAX_ITER = 100
IRC_RETRY_TOL_MAXG = "1e-4"
IRC_RETRY_TOL_RMSG = "3e-5"
IRC_DE_INIT_DISPL = "0.1"
IRC_RETRY_DE_INIT_DISPL = "2.0"
IRC_RETRY_STOP_KJ = 20.0
IRC_RETRY_POLL_S = 2
IRC_SHORT = "irc-short"
IRC_DISPL_ANGSTROM = 0.20

# Full OptTS runs directly from the grid's guess (ADR 0074): up to
# FULL_MAX_ITER cycles recomputing its exact Hessian every FULL_RECALC_HESS
# cycles. An unconverged full OptTS retries once from its own lowest-gradient
# geometry for RETRY_MAX_ITER cycles with RETRY_RECALC_HESS; the first run
# steps aside as UNCONVERGED. At most MAX_FAILED_ATTEMPTS failed OptTS/gate
# attempts run per scan phase (IRC step-asides do not spend that budget),
# hydrogen grids reserve room for long-donor by capping primary guesses at
# MAX_PRIMARY_ATTEMPTS, and no grid runs more than MAX_FULL_ATTEMPTS total
# full OptTS attempts.
FULL_MAX_ITER = 160
FULL_RECALC_HESS = 40
RETRY_MAX_ITER = 100
RETRY_RECALC_HESS = 40
FULL_COLLAPSE_KJ = 15.0
RETRY_MIN_HEIGHT_KJ = 5.0
MAX_FAILED_ATTEMPTS = 2
MAX_PRIMARY_ATTEMPTS = 2
MAX_FULL_ATTEMPTS = 3
MAX_STAGE_GUESS_KJ = 600.0
DIAG_SCREEN_CAP = 250
UNCONVERGED = "full-unconverged"

# Pre-OptTS guess deduplication: skip launching ORCA OptTS when a guess
# matches an already-tried guess or converged TS in the same step within
# these energy and permutation-invariant all-atom distance tolerances.
GUESS_DEDUP_ENERGY_KJ = 5.0
GUESS_DEDUP_MAX_DIST_A = 0.10
GUESS_DEDUP_RMSD_A = 0.04


@dataclass(frozen=True)
class _GuessFingerprint:
    """Permutation-invariant all-atom interatomic-distance fingerprint and
    energy (Eh) of a TS guess or converged saddle geometry."""
    energy_eh: float
    elements: tuple[str, ...]
    distances: dict[tuple[str, str], tuple[float, ...]]


def _guess_fingerprint(atoms: list | None,
                       energy_eh: float | None) -> _GuessFingerprint | None:
    """All-atom sorted element-pair distance fingerprint and energy, or None
    when geometry or energy is missing."""
    if (not atoms or len(atoms) < 2 or energy_eh is None
            or not math.isfinite(energy_eh)):
        return None
    buckets: dict[tuple[str, str], list[float]] = {}
    count = len(atoms)
    for i in range(count):
        ei, xi, yi, zi = atoms[i][0], atoms[i][1], atoms[i][2], atoms[i][3]
        for j in range(i + 1, count):
            ej, xj, yj, zj = atoms[j][0], atoms[j][1], atoms[j][2], atoms[j][3]
            key = (ei, ej) if ei <= ej else (ej, ei)
            dx, dy, dz = xi - xj, yi - yj, zi - zj
            buckets.setdefault(key, []).append(
                math.sqrt(dx * dx + dy * dy + dz * dz))
    return _GuessFingerprint(
        energy_eh=float(energy_eh),
        elements=tuple(sorted(atom[0] for atom in atoms)),
        distances={key: tuple(sorted(vals)) for key, vals in buckets.items()},
    )


def _same_guess(one: _GuessFingerprint, other: _GuessFingerprint) -> bool:
    """Whether two guesses or saddles match within energy and all-atom
    interatomic-distance tolerances."""
    if (abs(one.energy_eh - other.energy_eh) * EH_TO_KJ_PER_MOL
            > GUESS_DEDUP_ENERGY_KJ):
        return False
    if one.elements != other.elements:
        return False
    sq_sum = 0.0
    total = 0
    for key, dists_a in one.distances.items():
        dists_b = other.distances.get(key)
        if dists_b is None or len(dists_a) != len(dists_b):
            return False
        for da, db in zip(dists_a, dists_b):
            diff = abs(da - db)
            if diff > GUESS_DEDUP_MAX_DIST_A:
                return False
            sq_sum += diff * diff
        total += len(dists_a)
    return total > 0 and math.sqrt(sq_sum / total) <= GUESS_DEDUP_RMSD_A

# A hydrogen grid that ends with no Found saddle is scanned once
# more here, its donor-H end at the start's H...acceptor distance (ADR 0069).
LONG_DONOR = "long-donor"

# What a verified saddle is to the route (`_RouteRun._saddle_reading`), and the
# note that says why one that is no find did not end its grid.
FIND = "find"
NO_CHANGE = "no change"
ION_PAIR = "ion pair"
UNCHANGED_WHY = "shows no change"
ION_PAIR_WHY = "has an ion-pair end in a run with no solvent"


def axis_scan_input(axis: dict, points: int,
                     held: list | None = None) -> str:
    """One axis' xtb `$scan`: the scanned coordinates are the first
    `$constrain` lines, numbered from 1, and each runs from the axis' own
    begin to its end in `points`. A hydrogen axis scans two, the formed bond
    and its donor bond, as one `mode=concerted` scan. Each held pair follows,
    fixed at its value in A, or `auto` when the row starts from the pose."""
    lines = ["$constrain", "  force constant=1.0"]
    for first, second in pot_grid.axis_pairs(axis):
        lines.append(f"  distance: {first + 1}, {second + 1}, auto")
    for pair in held or []:
        first, second = pair["atoms"]
        if pair.get("value") is None:
            lines.append(f"  distance: {first + 1}, {second + 1}, auto")
        else:
            lines.append(f"  distance: {first + 1}, {second + 1}, "
                         f"{pair['value']:.6f}")
    lines.append("$scan")
    if axis.get("donor"):
        lines.append("  mode=concerted")
    ends = [(pot_grid.axis_value(axis, 0),
             pot_grid.axis_value(axis, points - 1))]
    if axis.get("donor"):
        ends.append((pot_grid.donor_value(axis, 0),
                     pot_grid.donor_value(axis, points - 1)))
    for number, (begin, end) in enumerate(ends, 1):
        lines.append(f"  {number}: {begin:.6f}, {end:.6f}, {points}")
    lines.append("$end")
    return "\n".join(lines) + "\n"


def diagonal_scan_input(outer: dict, inner: dict, points: int) -> str:
    """Concerted 1D xtb `$scan` driving both axes (and any hydrogen donor
    pairs) simultaneously from `(0, 0)` to `(max_i, max_j)` in `points`."""
    lines = ["$constrain", "  force constant=1.0"]
    ends: list[tuple[float, float]] = []
    for axis in (outer, inner):
        for first, second in pot_grid.axis_pairs(axis):
            lines.append(f"  distance: {first + 1}, {second + 1}, auto")
        ends.append((axis["begin"], axis["end"]))
        if axis.get("donor"):
            ends.append((axis["donor"]["begin"], axis["donor"]["end"]))
    lines.append("$scan")
    lines.append("  mode=concerted")
    for number, (begin, end) in enumerate(ends, 1):
        lines.append(f"  {number}: {begin:.6f}, {end:.6f}, {points}")
    lines.append("$end")
    return "\n".join(lines) + "\n"

def _held_pairs(axis: dict, frame: list | None) -> list:
    """The pairs of `axis` a scan along the other axis holds: at their
    distance in `frame`, or `auto` (the scan's own start) with no frame."""
    return [{"atoms": pair,
             "value": None if frame is None
             else math.dist(frame[pair[0]][1:], frame[pair[1]][1:])}
            for pair in pot_grid.axis_pairs(axis)]

def _scan_command(xtb: Path, solvent: str | None, charge: int, mult: int) -> list:
    """The command a grid's axis runs: xtb on the pose with its own input."""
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

def _scan_barrier_kj(profile_energy: float | None,
                    reference: Reference | None) -> float | None:
    """A guess frame's barrier against the step's reference, in kJ/mol, or None
    when the scan has no peak or no reference measures it."""
    if profile_energy is None or reference is None or reference.energy_eh is None:
        return None
    return (profile_energy - reference.energy_eh) * EH_TO_KJ_PER_MOL

def _route_keywords(run_type: str, solvent: str | None) -> str:
    return "! XTB" + (f" ALPB({solvent})" if solvent else "") + f" {run_type}"

def _preserved_threads(path: Path) -> int | None:
    """The thread count an existing ORCA `job.inp` names (`%pal nprocs N` or
    `PALn`), or 1 when it names none. Returns None when the file is absent."""
    if not path.is_file():
        return None
    parsed = orca_input.read_input(path)
    return max(1, parsed.nprocs) if parsed is not None and parsed.nprocs else 1


def _failed_attempts(folder: Path, since: int = 1) -> int:
    """Moved attempts at or after `since` that failed OptTS or the gate
    (holding no `irc/` folder): IRC step-asides (`NO_CHANGE`, `ION_PAIR`)
    do not count against the failed-attempt cap."""
    count = 0
    for index in attempt_indices(folder):
        if index >= since and not (folder / f"attempt-{index}" / "irc").is_dir():
            count += 1
    return count


def _attempts_tried(record: dict) -> list:
    """Every guess key already tried on a grid: moved attempts plus any
    attempt currently standing in the standard folders."""
    tried = [attempt.get("guess") for attempt in record.get("attempts") or []
             if isinstance(attempt, dict)]
    standing = record.get("attempt")
    if isinstance(standing, dict):
        tried.append(standing.get("guess"))
    return tried


def _ts_input(solvent: str | None, charge: int, mult: int, guess: str,  # noqa: PLR0913
             threads: int, max_iter: int = FULL_MAX_ITER,
             recalc: int | None = FULL_RECALC_HESS) -> str:
    """The pinned full OptTS input: `%pal` only for a job above one thread,
    `OptTS Freq`, `Calc_Hess true`, `MaxIter`, and optional `Recalc_Hess`."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("OptTS Freq", solvent))
    lines.append("%geom")
    lines.append("  Calc_Hess true")
    lines.append(f"  MaxIter {max_iter}")
    if recalc:
        lines.append(f"  Recalc_Hess {recalc}")
    lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {guess}")
    return "\n".join(lines) + "\n"

def _retry_direction(short: list[str]) -> str:
    """The ORCA `%irc Direction` value for the short directions of an IRC."""
    if short == ["forward"]:
        return "Forward"
    if short == ["backward"]:
        return "Backward"
    return "Both"


def _irc_input(solvent: str | None, charge: int, mult: int, hess: str,  # noqa: PLR0913
               geometry: str, threads: int, tight: bool = False,
               direction: str = "Both") -> str:
    """The pinned IRC input: IRC_MAX_ITER steps both ways, the full OptTS's
    Hessian and IRC_DE_INIT_DISPL initial displacement. `tight` is the short
    IRC's retry: IRC_RETRY_MAX_ITER cycles, IRC_RETRY_TOL_* gradient
    thresholds, IRC_RETRY_DE_INIT_DISPL initial displacement, and `direction`
    (`Forward`, `Backward`, or `Both`)."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("IRC", solvent))
    lines.append("%irc")
    if tight:
        lines.append(f"  MaxIter {IRC_RETRY_MAX_ITER}")
        lines.append(f"  TolMaxG {IRC_RETRY_TOL_MAXG}")
        lines.append(f"  TolRMSG {IRC_RETRY_TOL_RMSG}")
    else:
        lines.append(f"  MaxIter {IRC_MAX_ITER}")
    lines.append(f"  Direction {direction}")
    lines.append("  InitHess Read")
    lines.append(f'  Hess_Filename "{hess}"')
    displ = IRC_RETRY_DE_INIT_DISPL if tight else IRC_DE_INIT_DISPL
    lines.append(f"  DE_Init_Displ {displ}")
    lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {geometry}")
    return "\n".join(lines) + "\n"

def _end_command(xtb: Path, side: str, solvent: str | None, charge: int,
                mult: int) -> list:
    """One IRC end's xtb minimisation, read back from `min<side>.xtbopt.xyz`."""
    command = [str(xtb), f"end{side}.xyz", "--opt", "tight", "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1),
                      "--cycles", "500", "--namespace", f"min{side}"]

def _read_end(path: Path | str) -> dict | None:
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

def lowest_gradient_geometry(out: Path) -> list:
    """The geometry of the optimisation cycle with the lowest RMS gradient in
    an ORCA output, as (element, x, y, z) rows, read by the one ORCA parser;
    [] when no cycle has both a gradient and coordinates."""
    from .parser import JobState, Parser

    try:
        text = Path(out).read_text(errors="replace")
    except OSError:
        return []
    parser = Parser(state=JobState(path=Path(out).parent, stem=Path(out).stem))
    parser.feed_text(text if text.endswith("\n") else text + "\n")
    gradients = {step.cycle: step.rms_grad
                 for step in parser.state.convergence_history
                 if step.rms_grad is not None}
    geometries = {point.cycle: point.atoms for point in parser.state.points
                  if point.atoms}
    cycles = [cycle for cycle in gradients if cycle in geometries]
    if not cycles:
        return []
    return list(geometries[min(cycles, key=lambda cycle: gradients[cycle])])


def _job_converged(view, job: str) -> bool:
    """Whether an ORCA optimisation converged, from `show --json`'s own
    `opt_converged`. A TS-active stage that ran out of cycles is no guess: its
    last geometry can be the product, and the full stage would start there."""
    try:
        shown = view.reader.show(job) or {}
    except Exception:  # an unreadable job is no convergence
        return False
    return bool((shown.get("job") or {}).get("opt_converged"))

@dataclass(frozen=True)
class _Begin:
    """The geometry a grid scans from and the label its first frame carries."""
    atoms: tuple
    label: str


# Adaptive early stopping over priority-ordered Driver sets: run at least
# `EARLY_STOP_FLOOR_FRAC` (and `EARLY_STOP_MIN_FLOOR`) Driver sets, then stop
# once `EARLY_STOP_PATIENCE_FRAC` (and `EARLY_STOP_MIN_PATIENCE`) consecutive
# sets find no new verified first-step basin under the ceiling.
EARLY_STOP_FLOOR_FRAC = 0.20
EARLY_STOP_MIN_FLOOR = 10
EARLY_STOP_PATIENCE_FRAC = 0.20
EARLY_STOP_MIN_PATIENCE = 20

_PRIO_IRC = 0
_PRIO_OPTTS = 1
_PRIO_EXTRA_SCAN = 2
_PRIO_START0_SCAN = 3
_PRIO_OPTTS_RETRY = 4
_PRIO_LONG_DONOR = 5


@dataclass(frozen=True)
class RouteInputs:
    """Everything one route run needs, as one value: the arm and the tree,
    the environment, the standing document and plan, the binaries and the
    core count, and whether the run stops at the merge or disables adaptive
    early stopping, conditional extra starts and the 1D grid pre-screen."""
    arm: Arm
    tree: Path | str
    env: dict
    document: Candidates | dict
    plan: Plan
    binaries: dict
    cores: int
    no_irc: bool = False
    no_early_stop: bool = False
    irc: str = "kick"


class _ContinuousQueue:
    """Barrier-free priority scheduler for one route run: finishes first-pass
    IRC, first-attempt OptTS and extra-start work ahead of new start-0 scans,
    defers unconverged OptTS retries, extra guesses and long-donor rescans
    behind unseen Driver sets, and tracks verified first-step basins across
    the completed prefix."""

    def __init__(self, route: _RouteRun, groups: list[list[dict]]):
        self.route = route
        self.groups = groups
        self.total = len(groups)
        self.use_early_stop = route._use_early_stop(groups)
        self.min_sets = max(EARLY_STOP_MIN_FLOOR,
                            math.ceil(EARLY_STOP_FLOOR_FRAC * self.total))
        self.patience = max(EARLY_STOP_MIN_PATIENCE,
                            math.ceil(EARLY_STOP_PATIENCE_FRAC * self.total))
        self.reactants = reactant_species(route.document)
        self.gate_extra = route._gate_extra_starts()
        self.heap: list[tuple[int, int, int, int, tuple[str, object]]] = []
        self.seq = 0
        self.next_start0 = 0
        self.cutoff_triggered = False
        self.group_pending = [0] * self.total
        self.group_done = [False] * self.total
        self.completed_prefix = 0
        self.dry_streak = 0
        self.seen_basins: list = []
        self.waiting_on_irc: dict[str, list[tuple[int, int, str]]] = {}
        self.irc_active: set[str] = set()
        self.in_flight: dict[Future, tuple[str, int, int, object]] = {}

    def run(self, pool: ThreadPoolExecutor) -> None:
        self._fill(pool)
        while self.in_flight:
            done, _ = wait(self.in_flight, return_when=FIRST_COMPLETED)
            for fut in done:
                kind, g_idx, grid_idx, arg = self.in_flight.pop(fut)
                result = fut.result()
                self._on_complete(kind, g_idx, grid_idx, arg, result)
            self._fill(pool)

    def _push(self, prio: int, g_idx: int, grid_idx: int,
              kind: str, arg: object) -> None:
        heapq.heappush(self.heap, (prio, g_idx, grid_idx, self.seq,
                                   (kind, arg)))
        self.seq += 1

    def _dispatch_next_start0(self) -> bool:
        if (self.cutoff_triggered or self.next_start0 >= self.total
                or self.route.stop.is_set()):
            return False
        g_idx = self.next_start0
        self.next_start0 += 1
        group = self.groups[g_idx]
        if not group:
            self._finish_group(g_idx)
            return True
        if not self.gate_extra or len(group) == 1:
            self.group_pending[g_idx] = len(group)
            for grid_idx, entry in enumerate(group):
                self._push(_PRIO_START0_SCAN, g_idx, grid_idx, "scan", entry)
        else:
            self.group_pending[g_idx] = 1
            self._push(_PRIO_START0_SCAN, g_idx, 0, "scan", group[0])
        return True

    def _fill(self, pool: ThreadPoolExecutor) -> None:
        while (len(self.in_flight) < self.route.worker_count
               and not self.route.stop.is_set()):
            while not self.heap or self.heap[0][0] > _PRIO_START0_SCAN:
                if not self._dispatch_next_start0():
                    break
            if not self.heap:
                break
            _prio, g_idx, grid_idx, _seq, (kind, arg) = heapq.heappop(self.heap)
            fut = self._submit(kind, arg, pool)
            self.in_flight[fut] = (kind, g_idx, grid_idx, arg)

    def _stage_threads(self) -> int:
        active_orca = sum(1 for kind, *_ in self.in_flight.values()
                          if kind in ("optts", "optts_retry", "irc"))
        queued_orca = sum(1 for prio, *_ in self.heap
                          if prio in (_PRIO_OPTTS, _PRIO_OPTTS_RETRY,
                                      _PRIO_IRC))
        active_scans = sum(1 for kind, *_ in self.in_flight.values()
                           if kind == "scan")
        more_start0 = (0 if self.cutoff_triggered
                       or self.next_start0 >= self.total else 1)
        jobs = active_orca + queued_orca + active_scans + more_start0 + 1
        _, threads = stage_resources(jobs, self.route.cores)
        return threads

    def _submit(self, kind: str, arg: object,
                pool: ThreadPoolExecutor) -> Future:
        if kind == "scan":
            return pool.submit(self.route.run_grid, arg)  # type: ignore[arg-type]
        if kind in ("optts", "optts_retry"):
            name = str(arg)
            threads = self._stage_threads()
            folder = _route_scan_paths(self.route.tree, self.route._entry(name))
            self.route._check_preserved_budget([folder / "full" / "job.inp"])
            return pool.submit(
                self.route.run_stages, name, threads, self.route.budget,
                single_step=True, allow_retry=(kind == "optts_retry"))
        if kind == "irc":
            rec = arg
            assert isinstance(rec, Pass)
            threads = self._stage_threads()
            if rec.scan is not None:
                folder = _route_scan_paths(self.route.tree,
                                           self.route._entry(rec.scan))
                self.route._check_preserved_budget([folder / "irc" / "job.inp"])
            return pool.submit(self.route.run_irc, rec, threads,
                               self.route.budget)
        if kind == "barrierless":
            threads = self._stage_threads()
            return pool.submit(self.route.run_barrierless, str(arg), threads,
                               self.route.budget)
        return pool.submit(self.route._long_donor_scan, str(arg))

    def _on_complete(self, kind: str, g_idx: int, grid_idx: int,
                     arg: object, result: object) -> None:
        if kind == "scan":
            self._on_scan_done(g_idx, grid_idx, arg)  # type: ignore[arg-type]
        elif kind in ("optts", "optts_retry"):
            self._on_optts_done(g_idx, grid_idx, str(arg), bool(result))
        elif kind == "irc":
            self._on_irc_done(g_idx, grid_idx, arg)  # type: ignore[arg-type]
        elif kind == "barrierless":
            self._finish_grid(g_idx, grid_idx)
        else:
            self._on_long_donor_done(g_idx, grid_idx, str(arg), bool(result))

    def _on_scan_done(self, g_idx: int, grid_idx: int, entry: dict) -> None:
        name = entry["folder"]
        self.route.ran_scans.add(name)
        data = self.route.grid_data.get(name)
        if data and data["guesses"]:
            self.route.guesses[name] = data["guesses"]
        if self.route.stop.is_set():
            self._finish_grid(g_idx, grid_idx)
            return
        guesses = self.route.guesses.get(name) or []
        if self.route._stageable(name, guesses):
            if self.route._restore_held_pass(name):
                self._after_pass(g_idx, grid_idx, name)
            elif self.route._optts_is_retry(name):
                self._push(_PRIO_OPTTS_RETRY, g_idx, grid_idx, "optts_retry",
                           name)
            else:
                self._push(_PRIO_OPTTS, g_idx, grid_idx, "optts", name)
        elif self.route._wants_barrierless(name):
            self._push(_PRIO_IRC, g_idx, grid_idx, "barrierless", name)
        elif self.route._wants_long_donor(name):
            self._push(_PRIO_LONG_DONOR, g_idx, grid_idx, "long_donor", name)
        else:
            self._finish_grid(g_idx, grid_idx)

    def _on_optts_done(self, g_idx: int, grid_idx: int, name: str,
                       deferred: bool = False) -> None:
        if self.route.stop.is_set():
            self._finish_grid(g_idx, grid_idx)
            return
        if deferred:
            self._push(_PRIO_OPTTS_RETRY, g_idx, grid_idx, "optts_retry", name)
        elif self.route._has_pass(name):
            self._after_pass(g_idx, grid_idx, name)
        elif self.route._wants_long_donor(name):
            self._push(_PRIO_LONG_DONOR, g_idx, grid_idx, "long_donor", name)
        elif self.route._wants_barrierless(name):
            self._push(_PRIO_IRC, g_idx, grid_idx, "barrierless", name)
        else:
            self._finish_grid(g_idx, grid_idx)

    def _after_pass(self, g_idx: int, grid_idx: int, name: str) -> None:
        self.route._fold_passes()
        kept_rec = next((r for r in self.route.kept if r.scan == name), None)
        if kept_rec is not None:
            key = (name, kept_rec.attempt)
            if (key not in self.route.irc_attempted
                    and not self.route._already_verified(
                        self.route._entry(name))):
                self.irc_active.add(name)
                self._push(_PRIO_IRC, g_idx, grid_idx, "irc", kept_rec)
                return
            self._resolve_post_irc(g_idx, grid_idx, name)
            return
        target = self.route.merged_into.get(name, name)
        if target in self.irc_active:
            self.waiting_on_irc.setdefault(target, []).append(
                (g_idx, grid_idx, name))
        else:
            self._resolve_post_irc(g_idx, grid_idx, name)

    def _on_irc_done(self, g_idx: int, grid_idx: int, rec: Pass) -> None:
        name = rec.scan or ""
        self.irc_active.discard(name)
        waiters = self.waiting_on_irc.pop(name, [])
        if self.route.stop.is_set():
            self._finish_grid(g_idx, grid_idx)
            for wg, wgrid, _wname in waiters:
                self._finish_grid(wg, wgrid)
            return
        self._resolve_post_irc(g_idx, grid_idx, name)
        for wg, wgrid, wname in waiters:
            self._resolve_post_irc(wg, wgrid, wname)

    def _resolve_post_irc(self, g_idx: int, grid_idx: int, name: str) -> None:
        target = self.route.merged_into.get(name, name)
        reading = self.route._saddle_reading(target)
        if reading in (NO_CHANGE, ION_PAIR) and self.route._has_next_guess(name):
            self.route._retry_unchanged_grid(name, reading)
            self._push(_PRIO_OPTTS_RETRY, g_idx, grid_idx, "optts_retry", name)
        elif reading != FIND and self.route._wants_long_donor(name):
            self._push(_PRIO_LONG_DONOR, g_idx, grid_idx, "long_donor", name)
        else:
            self._finish_grid(g_idx, grid_idx)

    def _on_long_donor_done(self, g_idx: int, grid_idx: int, name: str,
                            ready: bool) -> None:
        self.route.long_donor_done.add(name)
        if ready and not self.route.stop.is_set():
            self.route._step_aside_scanned(name)
            self._push(_PRIO_OPTTS_RETRY, g_idx, grid_idx, "optts_retry", name)
        else:
            self._finish_grid(g_idx, grid_idx)

    def _finish_grid(self, g_idx: int, grid_idx: int) -> None:
        self.group_pending[g_idx] -= 1
        if (self.gate_extra and grid_idx == 0
                and len(self.groups[g_idx]) > 1
                and not self.route.stop.is_set()):
            first = self.groups[g_idx][0]
            for extra_idx, extra in enumerate(self.groups[g_idx][1:], start=1):
                self.route.total_extra_starts += 1
                if self.route._extra_start_should_run(first, extra):
                    self.group_pending[g_idx] += 1
                    self._push(_PRIO_EXTRA_SCAN, g_idx, extra_idx, "scan",
                               extra)
                else:
                    self.route.skipped_extra_starts += 1
        if self.group_pending[g_idx] == 0:
            self._finish_group(g_idx)

    def _finish_group(self, g_idx: int) -> None:
        self.group_done[g_idx] = True
        while (self.completed_prefix < self.total
               and self.group_done[self.completed_prefix]):
            group = self.groups[self.completed_prefix]
            new_hits = self.route._new_low_basins(
                group, self.seen_basins, self.reactants)
            self.dry_streak = 0 if new_hits > 0 else self.dry_streak + 1
            self.completed_prefix += 1
            if (self.use_early_stop and not self.cutoff_triggered
                    and self.seen_basins
                    and self.completed_prefix >= self.min_sets
                    and self.dry_streak >= self.patience
                    and self.completed_prefix < self.total):
                self.cutoff_triggered = True
                self.route.early_stopped = {
                    "ran": self.completed_prefix, "total": self.total,
                    "basins": len(self.seen_basins), "dry": self.dry_streak}
                self.route.notes.append(
                    f"early stop: ran {self.completed_prefix} of {self.total} "
                    f"Driver sets ({len(self.seen_basins)} low first-step "
                    f"basins; {self.dry_streak} consecutive sets without a "
                    "new one) — rerun with --no-early-stop to finish the rest")


class _RouteRun:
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
            raise PotStepError("pot ts: the plan could not be written")
        self.plan = plan
        self.binaries = inputs.binaries
        self.cores = inputs.cores
        self.no_irc = inputs.no_irc
        self.no_early_stop = inputs.no_early_stop
        self.irc = inputs.irc
        self.worker_count = max(1, self.cores)
        self.scan_workers = self.worker_count
        self.scan_threads = 1
        self.scan_env = child_env(self.env, 1)
        self.budget = CoreBudget(self.cores)
        # One writer at a time for timings.jsonl, passes, and the two child sets.
        self.timings_lock = threading.Lock()
        self.passes_lock = threading.Lock()
        self.seen_guesses_lock = threading.Lock()
        self.seen_guesses: list[tuple[str, _GuessFingerprint]] = []
        self.active: set = set()
        self.active_lock = threading.Lock()
        self.started_jobs: set = set()
        self.started_lock = threading.Lock()
        # The stop event: set by the interrupt handler, and never cleared.
        self.stop = threading.Event()
        # One slot per worker for every xtb scan, outer or row, so grids run
        # beside each other and a grid's rows share the same workers.
        self.scan_slots = threading.Semaphore(self.scan_workers)
        # The one pool every grid's rows share, set by `_map_grids`.
        self.row_pool: ThreadPoolExecutor | None = None
        # What this run recorded, filled in as the phases run.
        self.starts: dict = {}
        self.entries: list = []
        self.charge = 0
        self.mult = 1
        self.grid_data: dict = {}
        self.guesses: dict = {}
        self.barrierless_endpoints: dict[str, tuple[list, float | None]] = {}
        self.passes: list = []
        self.kept: list = []
        self.reference: Reference | None = None
        self.notes: list = []
        self.merged_into: dict = {}
        self.ran_scans: set = set()
        self.long_donor_done: set = set()
        self.irc_attempted: set[tuple[str, int]] = set()
        self.early_stopped: dict | None = None
        self.skipped_extra_starts: int = 0
        self.total_extra_starts: int = 0

    # -- the phases -------------------------------------------------------
    def run(self) -> dict:
        with signal_handlers(self.interrupt), \
                folder_lock(self.tree, "route"):
            clear_route_stopped(self.tree)
            try:
                self._prepare()
                groups = self._driver_groups()
                if self.no_irc:
                    self._run_group_grids(groups)
                    self._run_stage_phase(sorted(self.guesses))
                    self._fold_passes()
                    self._record_unverified()
                    self._note_skipped_starts()
                    return self.result()
                self._run_groups(groups)
                self._note_skipped_starts()
                return self.result()
            finally:
                self._finish()

    def _driver_groups(self, entries: list[dict] | None = None) -> list[list[dict]]:
        """Planned grids grouped by answering Candidate rank in plan order."""
        groups: dict[int, list[dict]] = {}
        order: list[int] = []
        for entry in (self.entries if entries is None else entries):
            rank = entry["answer"]
            if rank not in groups:
                groups[rank] = []
                order.append(rank)
            groups[rank].append(entry)
        return [groups[rank] for rank in order]

    def _gate_extra_starts(self) -> bool:
        """Whether extra starts (start 1+) wait on start 0's outcome: on
        whenever a ceiling is set and `--no-early-stop` was not requested."""
        return not self.no_early_stop and self.plan.ceiling is not None

    def _start_verified_below_ceiling(self, name: str) -> bool:
        """Whether `name` (or the saddle it merged into) already holds a
        verified first-class saddle below the plan ceiling."""
        target = self.merged_into.get(name)
        if target is None:
            folder = _route_scan_paths(self.tree, self._entry(name))
            held_pass = (read_grid(folder) or {}).get("pass")
            if isinstance(held_pass, dict) and held_pass.get("merged_into"):
                target = str(held_pass["merged_into"])
            else:
                target = name
        if grid_saddle(self.tree, target) is None:
            return False
        reactants = reactant_species(self.document)
        return self._low_first_step_graph(target, reactants) is not None

    def _extra_start_should_run(self, first: dict, extra: dict) -> bool:
        """Whether an extra start (start 1+) of a Candidate runs after start 0.
        Skips when start 0 already produced a verified first-class saddle below
        the ceiling; otherwise runs when start 0 found a guess under the cutoff,
        when start 0 failed (fallback), or when the extra start already ran."""
        extra_folder = _route_scan_paths(self.tree, extra)
        if (scan_ended(read_grid(extra_folder))
                or (extra_folder / "scan.inp").is_file()):
            return True
        if self._start_verified_below_ceiling(first["folder"]):
            return False
        data = self.grid_data.get(first["folder"])
        if data is None or data.get("failed"):
            return True
        return data.get("guess") is not None and not data.get("above_ceiling")

    def _select_extra_starts(self, groups: list[list[dict]]) -> list[dict]:
        extras: list[dict] = []
        for group in groups:
            if len(group) <= 1:
                continue
            first = group[0]
            for extra in group[1:]:
                self.total_extra_starts += 1
                if self._extra_start_should_run(first, extra):
                    extras.append(extra)
                else:
                    self.skipped_extra_starts += 1
        return extras

    def _run_group_grids(self, groups: list[list[dict]]) -> list[dict]:
        """Run the planned grids for `groups`, gating starts 1+ on start 0
        when conditional starts are active. Returns the entries that ran."""
        if not self._gate_extra_starts() or all(len(g) <= 1 for g in groups):
            entries = [entry for group in groups for entry in group]
            self._run_grids(entries)
            return entries
        firsts = [group[0] for group in groups if group]
        self._run_grids(firsts)
        if self.stop.is_set():
            return firsts
        extras = self._select_extra_starts(groups)
        if extras:
            self._run_grids(extras)
        return [*firsts, *extras]

    def _use_early_stop(self, groups: list[list[dict]]) -> bool:
        return (not self.no_early_stop and not self.no_irc
                and self.plan.ceiling is not None
                and len(groups) > EARLY_STOP_MIN_PATIENCE)

    def _new_low_basins(self, group: list[dict], seen_basins: list,
                        reactants) -> int:
        found = 0
        for entry in group:
            name = entry["folder"]
            target = self.merged_into.get(name, name)
            graph = self._low_first_step_graph(target, reactants)
            if graph is None:
                continue
            if any(graph_mapping(graph, old) is not None
                   for old in seen_basins):
                continue
            seen_basins.append(graph)
            found += 1
        return found

    def _has_pass(self, name: str) -> bool:
        with self.passes_lock:
            return any(record.scan == name for record in self.passes)

    def _restore_held_pass(self, name: str) -> bool:
        folder = _route_scan_paths(self.tree, self._entry(name))
        held = (read_grid(folder) or {}).get("pass")
        if not isinstance(held, dict):
            return False
        try:
            record = Pass(
                scan=held.get("scan") or name,
                kind=held.get("kind") or "grid",
                answer=held.get("answer") or self._entry(name)["answer"],
                energy_eh=held["energy_eh"],
                imaginary=held["imaginary"],
                imaginary_modes=(held.get("imaginary_modes")
                                 or [held["imaginary"]]),
                pairs=[tuple(p) for p in held.get("pairs") or []],
                start=held.get("start") or "guess",
                attempt=int(held.get("attempt") or 1),
            )
        except (ValueError, KeyError, TypeError):
            return False
        with self.passes_lock:
            self.passes.append(record)
        self._remember_ts_file(name, folder / "full" / "ts.xyz",
                               record.energy_eh)
        return True

    def _retry_unchanged_grid(self, name: str, reading: str) -> None:
        with self.passes_lock:
            for record in self.passes:
                if record.scan == name:
                    self._move_attempt(_route_scan_paths(
                        self.tree, self._entry(name)), record.attempt)
                    why = (UNCHANGED_WHY if reading == NO_CHANGE
                           else ION_PAIR_WHY)
                    self.notes.append(
                        f"{name}: the saddle of attempt {record.attempt} "
                        f"{why}, so the grid tries its next guess")
            self.passes = [record for record in self.passes
                           if record.scan != name]

    def _run_groups(self, groups: list[list[dict]]) -> None:
        """Run scans, OptTS, IRC, unchanged retries and long-donor for
        `groups` via a barrier-free priority queue."""
        if not groups:
            return
        entries = [entry for group in groups for entry in group]
        self._configure_scan_pool(entries)
        with ThreadPoolExecutor(max_workers=self.worker_count) as rows, \
                ThreadPoolExecutor(max_workers=self.worker_count) as pool:
            self.row_pool = rows
            try:
                if self._use_early_stop(groups):
                    groups = self._order_by_diagonal(groups, pool)
                _ContinuousQueue(self, groups).run(pool)
            finally:
                self.row_pool = None

    def _prepare_grid_folder(self, entry: dict) -> Path:
        """Reset a mismatched grid folder, ensure it exists, and write its
        identity/answer metadata."""
        folder = _route_scan_paths(self.tree, entry)
        if folder.is_dir() and not grid_matches(read_grid(folder), entry):
            # A record built from other axes is another grid's work: its
            # scans and jobs are no answer to this grid, which reruns.
            shutil.rmtree(folder)
            self.notes.append(f"{entry['folder']}: the grid's axes changed "
                              "since it ran, so it runs again")
        folder.mkdir(parents=True, exist_ok=True)
        self._write_grid_answer(entry, folder)
        return folder

    def _diag_screen_peak(self, entry: dict) -> float:
        """Peak energy from a grid's 1D concerted diagonal (or its saved
        guesses when already scanned), used to order Stage 2 by barrier."""
        folder = self._prepare_grid_folder(entry)
        if self.stop.is_set():
            return float("inf")
        record = read_grid(folder) or {}
        if scan_ended(record):
            guesses = record.get("guesses") or []
            return min(
                (float(g["energy"]) for g in guesses
                 if isinstance(g, dict) and g.get("energy") is not None),
                default=float("inf"))
        pose = self.starts.get(entry["start"])
        axes = entry["axes"]
        if pose is None or not axes:
            return float("inf")
        if len(axes) == 1:
            profile, fail = self._run_axis(
                folder, axes[0], pose.atoms, axes[0]["points"], [],
                "1D scan")
        else:
            diag_points = max(axes[0]["points"], axes[1]["points"])
            profile, fail = self._run_diagonal(
                folder / "prescreen-diag", (axes[0], axes[1]), pose.atoms,
                diag_points)
        if self.stop.is_set() or fail is not None or not profile:
            return float("inf")
        return max(float(energy) for energy, _atoms in profile)

    def _order_by_diagonal(self, groups: list[list[dict]],
                           pool: ThreadPoolExecutor) -> list[list[dict]]:
        """Order up to DIAG_SCREEN_CAP Driver sets by 1D diagonal peak."""
        head = groups[:DIAG_SCREEN_CAP]
        if not any(group and len(group[0]["axes"]) == 2 for group in head):
            return groups
        futures = {
            pool.submit(self._diag_screen_peak, group[0]): idx
            for idx, group in enumerate(head) if group
        }
        peaks = {idx: float("inf") for idx in range(len(head))}
        for fut, idx in futures.items():
            try:
                peaks[idx] = fut.result()
            except Exception:
                peaks[idx] = float("inf")
        if self.stop.is_set():
            return groups
        ordered = sorted(range(len(head)), key=lambda idx: (peaks[idx], idx))
        return [head[idx] for idx in ordered] + groups[DIAG_SCREEN_CAP:]

    def _note_skipped_starts(self) -> None:
        if self.skipped_extra_starts > 0 and not self.stop.is_set():
            self.notes.append(
                f"conditional starts: skipped {self.skipped_extra_starts} of "
                f"{self.total_extra_starts} extra-start grids (first start "
                "verified below ceiling, had no peak, or lay above the "
                "ceiling) — rerun with --no-early-stop to run them")

    def _low_first_step_graph(self, name: str, reactants):
        """Return the reaction graph when `name` holds a verified first-step
        saddle with partner-side barrier below the ceiling, else None."""
        if self._saddle_reading(name) != FIND:
            return None
        record = grid_saddle(self.tree, name)
        if record is None:
            return None
        reaction, rc, pc = record_reaction(self.tree, record)
        if reaction is None:
            return None
        ref_e = self.reference.energy_eh if self.reference is not None else None
        rc_first = (rc is not None and same_species(rc["species"], reactants)
                    and end_matches_reference_energy(record.get("rc_energy_eh"), ref_e))
        pc_first = (pc is not None and same_species(pc["species"], reactants)
                    and end_matches_reference_energy(record.get("pc_energy_eh"), ref_e))
        if not (rc_first or pc_first):
            return None
        barrier = record.get("barrier_kj")
        if (pc_first and not rc_first and record.get("energy_eh") is not None
                and record.get("pc_energy_eh") is not None):
            barrier = ((record["energy_eh"] - record["pc_energy_eh"])
                       * EH_TO_KJ_PER_MOL)
        ceiling = self.plan.ceiling
        if barrier is None or ceiling is None or barrier >= ceiling:
            return None
        return reaction["graph"]

    def _prepare(self) -> None:
        self.starts = self._read_starts()
        self.entries = route_grid_entries(self.tree)
        self.reference = read_reference(self.tree)
        # A grid measured from another reference is measured from this one
        # before any grid writes: nothing it holds runs again for a new zero.
        remeasure_grids(self.tree, self.reference)
        self.charge, self.mult = pair_charge_mult(self.arm, self.tree,
                                                  self.document)
        if not self.no_early_stop:
            self._seed_seen_saddles()

    def _remember_ts(self, name: str, atoms: list | None,
                     energy_eh: float | None) -> None:
        if getattr(self, "no_early_stop", False):
            return
        lock = getattr(self, "seen_guesses_lock", None)
        if lock is None:
            return
        fp = _guess_fingerprint(atoms, energy_eh)
        if fp is None:
            return
        with lock:
            self.seen_guesses.append((name, fp))

    def _remember_ts_file(self, name: str, path: Path,
                          energy_eh: float | None) -> None:
        if energy_eh is None or not path.is_file():
            return
        try:
            atoms = read_xyz(path)
        except (OSError, ValueError):
            return
        self._remember_ts(name, atoms, energy_eh)

    def _seed_seen_saddles(self) -> None:
        for saddle in read_saddles(self.tree):
            if saddle.job:
                self._remember_ts_file(
                    saddle.scan, self.tree / saddle.job / "ts.xyz",
                    saddle.energy_eh)

    def _claim_guess(self, name: str, guess: dict,
                     skip_check: bool = False) -> str | None:
        """Record `guess`'s fingerprint under `seen_guesses_lock`. When
        `skip_check` is False and an already-tried guess or converged TS
        matches it, return that source's scan name without adding a copy."""
        lock = getattr(self, "seen_guesses_lock", None)
        if lock is None:
            return None
        fp = _guess_fingerprint(guess.get("atoms"), guess.get("energy"))
        if fp is None:
            return None
        with lock:
            if not skip_check:
                for source, seen in self.seen_guesses:
                    if _same_guess(fp, seen):
                        return source
            self.seen_guesses.append((name, fp))
        return None

    def _read_starts(self) -> dict:
        """Every start the plan names, by name, with the geometry its grid
        scans from: a one-molecule pool member read from its pool, an Aligned
        EC read from its folder."""
        found: dict = {}
        if self.plan.poses:
            for pose in pool_poses(self.tree, "A"):
                found[pot_grid.pose_start(pose.index)] = _Begin(
                    pose.atoms, pose.label)
        for entry in self.plan.aligned or []:
            atoms = explaligned.read_start_atoms(self.tree, entry["name"])
            if atoms is not None:
                found[entry["name"]] = _Begin(atoms, entry["name"])
        return found

    def _configure_scan_pool(self, entries: list) -> int:
        """Set scan concurrency and xtb child env for `entries` under
        `self.cores` (ADR 0074). Returns worker count (0 when empty)."""
        jobs = 0
        for entry in entries:
            axes = entry.get("axes") or []
            if not axes:
                continue
            jobs += 1 if len(axes) <= 1 else max(1, axes[0].get("points") or 1)
        workers, threads = stage_resources(jobs, self.cores)
        if workers <= 0:
            return 0
        self.scan_workers = workers
        self.scan_threads = threads
        self.scan_slots = threading.Semaphore(workers)
        self.scan_env = child_env(self.env, threads)
        return workers

    def _check_preserved_budget(self, inputs: list[Path]) -> None:
        """Refuse before launching a stage unit if any preserved ORCA input
        asks for more threads than `--cores`."""
        for path in inputs:
            nprocs = _preserved_threads(path)
            if nprocs is not None and nprocs > self.cores:
                raise PotStepError(
                    f"pot ts: {path} requests {nprocs} threads, "
                    f"exceeding --cores {self.cores}; rerun with --cores "
                    f"{nprocs} or in a fresh folder")

    def _run_grids(self, entries: list | None = None) -> None:
        # Grids run over the stage's workers, and so do one grid's rows: the
        # scan slots hold the xtb runs of both to the worker count.
        batch = self.entries if entries is None else entries
        if not batch:
            return
        for entry in batch:
            self.ran_scans.add(entry["folder"])
        workers_n = self._configure_scan_pool(batch)
        if workers_n > 0:
            self._map_grids(self.run_grid, batch, workers_n)
        for entry in batch:
            name = entry["folder"]
            data = self.grid_data.get(name)
            if data and data["guesses"]:
                self.guesses[name] = data["guesses"]

    def _require_row_pool(self) -> ThreadPoolExecutor:
        if self.row_pool is None:
            raise RuntimeError("grid rows ran outside _map_grids")
        return self.row_pool

    def _map_grids(self, scan: Callable, items: list, workers: int) -> list:
        """`scan` over `items` on `workers` threads, with every grid's rows
        on one shared pool of the same size: a pool per grid would hold
        workers squared threads. The grids' pool closes first, so no row is
        submitted to a closed pool."""
        with ThreadPoolExecutor(max_workers=workers) as rows, \
                ThreadPoolExecutor(max_workers=workers) as grids:
            self.row_pool = rows
            try:
                return list(grids.map(scan, items))
            finally:
                self.row_pool = None

    def _run_stage_phase(self, names: list | None = None) -> None:
        batch = sorted(self.guesses) if names is None else names
        if not batch:
            return
        pending = []
        for name in batch:
            guesses = self.guesses.get(name) or []
            if not self._stageable(name, guesses):
                continue
            folder = _route_scan_paths(self.tree, self._entry(name))
            held = (read_grid(folder) or {}).get("pass")
            if isinstance(held, dict):
                try:
                    self.passes.append(Pass(
                        scan=held.get("scan") or name,
                        kind=held.get("kind") or "grid",
                        answer=held.get("answer") or self._entry(name)["answer"],
                        energy_eh=held["energy_eh"],
                        imaginary=held["imaginary"],
                        imaginary_modes=held.get("imaginary_modes") or [held["imaginary"]],
                        pairs=[tuple(p) for p in held.get("pairs") or []],
                        start=held.get("start") or "guess",
                        attempt=int(held.get("attempt") or 1),
                    ))
                    continue
                except (ValueError, KeyError, TypeError):
                    pass
            pending.append(name)
        if not pending:
            return
        self._check_preserved_budget([
            _route_scan_paths(self.tree, self._entry(name)) / "full" / "job.inp"
            for name in pending])
        workers_n, stage_threads = stage_resources(len(pending), self.cores)
        budget = CoreBudget(self.cores)
        with ThreadPoolExecutor(max_workers=workers_n) as workers:
            list(workers.map(
                lambda nm: self.run_stages(nm, stage_threads, budget), pending))

    def _long_donor_axes(self, grid: dict) -> list | None:
        """The grid's axes with each donor end at the start's H...acceptor
        distance, or None when no donor end differs from it."""
        axes, changed = [], False
        for axis in grid.get("axes") or []:
            donor = axis.get("donor")
            if donor and not math.isclose(donor["end"], axis["begin"],
                                          abs_tol=1e-6):
                axis = {**axis, "donor": {**donor, "end": axis["begin"]}}
                changed = True
            axes.append(axis)
        return axes if changed else None

    def _wants_long_donor(self, name: str) -> bool:
        if name in self.long_donor_done:
            return False
        grid = self._entry(name)
        if self._long_donor_axes(grid) is None:
            return False
        grid_dir = _route_scan_paths(self.tree, grid)
        if len(_attempts_tried(read_grid(grid_dir) or {})) >= MAX_FULL_ATTEMPTS:
            return False
        if self._saddle_reading(self.merged_into.get(name, name)) == FIND:
            return False
        if (grid_dir / LONG_DONOR).is_dir():
            return True  # a rescan an earlier run started resumes
        # Only a grid whose own first guess started an OptTS rescans.
        guesses = self.guesses.get(name) or []
        return (bool(guesses) and guesses[0].get("barrier") is not None
                and not self._guess_screened(guesses[0]))

    def _long_donor_scan(self, name: str) -> bool:
        """Scan the long-donor grid, or read the one an earlier run left, and
        replace any prior long-donor guesses after the grid's own. True when
        one can run."""
        grid = self._entry(name)
        pose = self.starts.get(grid["start"])
        axes = self._long_donor_axes(grid)
        if pose is None or axes is None:
            return False
        folder = _route_scan_paths(self.tree, grid) / LONG_DONOR
        if not folder.is_dir():
            self.notes.append(
                f"{name}: no Found saddle, so the grid scans again in "
                f"{LONG_DONOR}/ with each donor end at the start's "
                "H...acceptor distance")
        folder.mkdir(parents=True, exist_ok=True)
        scanned = self._scan_grid(grid, folder, axes, pose)
        if scanned is None:
            return False
        recorded, _document = scanned
        own = [guess for guess in self.guesses.get(name, [])
               if guess.get("base") != folder]
        self.guesses[name] = [*own, *recorded]
        tried = _attempts_tried(read_grid(folder.parent) or {})
        return len(tried) < MAX_FULL_ATTEMPTS and any(
            not guess.get("above_ceiling") and guess_key(guess) not in tried
            for guess in recorded)

    def _step_aside_scanned(self, name: str) -> None:
        """Move the grid's own last attempt aside, so the long-donor guesses
        run as its next attempts; a long-donor attempt already standing
        stays."""
        folder = _route_scan_paths(self.tree, self._entry(name))
        if not has_standard_attempt(folder):
            return
        standing = (read_grid(folder) or {}).get("attempt") or {}
        if (standing.get("guess") or {}).get("scan") != LONG_DONOR:
            self._move_attempt(folder, self._current_attempt(folder))
            with self.passes_lock:
                self.passes = [record for record in self.passes
                               if record.scan != name]

    def _saddle_reading(self, name: str) -> str | None:
        """What a grid's verified saddle is: `NO_CHANGE` when its IRC ends
        are one bond graph, `ION_PAIR` when a gas-phase run's end holds
        oppositely charged fragments (ADR 0070), else `FIND`. None when the
        grid has no verified saddle with a reaction."""
        held = grid_saddle(self.tree, name)
        if held is None:
            return None
        reaction = held.get("reaction")
        if not held.get("verified") or not isinstance(reaction, dict):
            return None
        if not reaction.get("formed") and not reaction.get("broken"):
            return NO_CHANGE
        if not self.plan.solvent and self._ion_pair_end(held.get("ends") or {}):
            return ION_PAIR
        return FIND

    def _ion_pair_end(self, ends: dict) -> bool:
        from ..build import charges

        for side in ("rc", "pc"):
            try:
                atoms = read_xyz(self.tree / f"{ends[side]}.xyz")
            except (KeyError, OSError, ValueError):
                continue
            if atoms and charges.charge_class(atoms, self.charge) == charges.ION_PAIR:
                return True
        return False

    # -- one grid and one guess -------------------------------------------
    def _run_scan_folder(self, folder: Path, atoms: list, label: str,
                         scan_input: str) -> tuple[list, str | None]:
        """Run one xtb `$scan` in `folder` from `atoms`, or read the frames a
        finished one left. Returns `(energy, atoms)` frames and why the scan
        is unusable, or None: xtb ended in error, or wrote no frame."""
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "pose.xyz").is_file():
            (folder / "pose.xyz").write_text(scan_xyz(atoms, label))
        if not (folder / "scan.inp").is_file():
            (folder / "scan.inp").write_text(scan_input)
        command = _scan_command(self.binaries["xtb"],
                               self.plan.solvent or None,
                               self.charge, self.mult)
        (folder / "job.xtb").write_text(" ".join(command) + "\n")
        finished = ((folder / "job.out").is_file()
                    and normal_termination(folder / "job.out"))
        if not finished:
            with self.scan_slots, self.budget.reserve(self.scan_threads):
                if self.stop.is_set():
                    return [], "stopped"
                start = time.time()
                try:
                    text = self.run_child(command, folder, env=self.scan_env)
                    (folder / "job.out").write_text(text)
                except OSError as exc:
                    (folder / "job.out").write_text(str(exc) + "\n")
                self.timing("scan", str(folder.relative_to(self.tree)), start,
                            time.time())
        profile = read_scan_profile(folder / "xtbscan.log")
        if not normal_termination(folder / "job.out"):
            return profile, "xtb did not end normally"
        if not profile:
            return profile, "the scan wrote no frames"
        return profile, None

    def _run_axis(self, folder: Path, axis: dict, atoms: list, points: int,  # noqa: PLR0913
                  held: list | None, label: str) -> tuple[list, str | None]:
        """Run one axis' 1D `$scan` from `atoms`, or read the frames a
        finished one left."""
        return self._run_scan_folder(
            folder, atoms, label, axis_scan_input(axis, points, held))

    def _run_diagonal(self, folder: Path, axes: tuple[dict, dict],
                      atoms: list, points: int) -> tuple[list, str | None]:
        """Run a concerted 1D `$scan` along the diagonal of `axes`."""
        outer, inner = axes
        return self._run_scan_folder(
            folder, atoms, "prescreen diag",
            diagonal_scan_input(outer, inner, points))

    def _energies(self, profile: list, points: int) -> list:
        values = [energy for energy, _atoms in profile[:points]]
        return values + [None] * (points - len(values))

    def _geometries(self, profile: list, points: int) -> list:
        frames = [atoms for _energy, atoms in profile[:points]]
        return frames + [None] * (points - len(frames))

    def _write_grid_answer(self, grid: dict, folder: Path) -> None:
        held = read_grid(folder) or {}
        if "answer" in held and "axes" in held:
            return
        update_grid(folder, name=grid["folder"], **grid_identity(grid))
        if "answer" in held:
            return
        recorded = next((candidate for candidate in self.document.candidates
                         if candidate["rank"] == grid["answer"]), None)
        write_answer(folder, Answer(
            answer=grid["answer"], atoms=grid["atoms"],
            changes=grid["changes"],
            set=(grid.get("set") if grid.get("set") is not None
                 else (None if recorded is None
                       else recorded.get("changes")))))

    def run_grid(self, entry: dict) -> None:
        grid = entry
        name = entry["folder"]
        folder = self._prepare_grid_folder(grid)
        if self.stop.is_set():
            return
        pose = self.starts.get(grid["start"])
        if pose is None:
            self.notes.append(f"{name}: no start {grid['start']} in the plan")
            return
        axes = grid["axes"]
        if not axes:
            return
        scanned = self._scan_grid(grid, folder, axes, pose)
        if scanned is None:
            return
        recorded, document = scanned
        first = recorded[0] if recorded else None
        self.grid_data[name] = {
            "computed": document["computed"],
            "not_computed": document["not_computed"],
            "e_stop": document["e_stop"], "guesses": recorded,
            "guess": None if first is None else first["point"],
            "path": [] if first is None else first["path"],
            "above_ceiling": bool(document["above_ceiling"]),
            "failed": bool(document.get("failed")),
        }

    def _scan_grid(self, grid: dict, folder: Path, axes: list, pose):
        """Scan one grid's axes from `pose` in `folder`, find its guesses and
        write them to its grid record (a long-donor rescan's under
        `long_donor`). Returns the guesses and that record, or None
        when the route was stopped."""
        elements = [atom[0] for atom in pose.atoms]
        cutoff = (None if self.plan.ceiling is None
                  else self.plan.ceiling + pot_grid.GUESS_MARGIN)
        e_stop = (None if cutoff is None or self.reference is None
                  else cutoff + pot_grid.E_STOP_MARGIN)

        def above(energy):
            barrier = _scan_barrier_kj(energy, self.reference)
            return (e_stop is not None and barrier is not None
                    and barrier > e_stop)

        outer, inner = axes[0], (axes[1] if len(axes) > 1 else None)
        held_inner = (None if inner is None else _held_pairs(inner, None))
        outer_profile, failure = self._run_axis(
            folder, outer, pose.atoms, outer["points"], held_inner,
            pose.label)
        outer_energies = self._energies(outer_profile, outer["points"])
        extra_meta: dict = {}
        if inner is not None and failure is None:
            ctx = {"folder": folder, "pose": pose, "outer": outer,
                   "outer_profile": outer_profile,
                   "outer_energies": outer_energies, "above": above}
            result = (self._scan_coarse_to_fine(ctx, axes, cutoff)
                      if pot_grid.should_use_coarse(axes)
                      else self._scan_uniform_2d(ctx, axes, cutoff))
            if result is None:
                return None
            recorded, rows, computed, not_computed, failure, extra_meta = result
        else:
            if inner is None:
                matrix = [outer_energies]
                geometries = [self._geometries(outer_profile, outer["points"])]
                rows = [{"index": 0, "outer": None, "energies": outer_energies}]
            else:
                # An outer scan with no usable frame gives the rows nothing to
                # start from, so none runs.
                matrix = [[None] * inner["points"]
                          for _ in range(outer["points"])]
                geometries = [[None] * inner["points"]
                              for _ in range(outer["points"])]
                rows = [{"index": index, "outer": outer_energies[index],
                         "energies": matrix[index]}
                        for index in range(outer["points"])]
            if self.stop.is_set():
                # A stopped grid writes no record, so it reads as not ended and
                # the next `pot ts` resumes it rather than reading an interrupted
                # scan as a failure.
                return None
            computed, not_computed = self._count_points(matrix)
            product = (set() if failure is not None else
                       set(pot_grid.product_region(axes, geometries, elements)))
            if failure is None and folder.name != LONG_DONOR:
                self._record_barrierless_endpoint(
                    grid["folder"], matrix, geometries, product)
            recorded = self._record_guesses(
                pot_grid.guesses(
                    matrix, product, above=self._over_ceiling_fn(cutoff)),
                geometries, cutoff, folder)
        first = recorded[0] if recorded else None
        document = {
            "e_stop": e_stop, "rows": rows,
            "computed": computed, "not_computed": not_computed,
            "guess": None if first is None else list(first["point"]),
            "guess_energy": None if first is None else first["energy"],
            "above_ceiling": bool(first is not None and first["above_ceiling"]),
            "guesses": [{"point": list(guess["point"]),
                         "energy": guess["energy"],
                         "barrier": guess["barrier"],
                         "above_ceiling": guess["above_ceiling"]}
                        for guess in recorded],
            "failed": failure is not None,
            "failure": failure,
            **extra_meta,
        }
        if folder.name == LONG_DONOR:
            update_grid(folder.parent, long_donor={
                "axes": [pot_grid.axis_record(axis) for axis in axes],
                **document})
        else:
            extra_drop = ({} if "stopped_early" in document
                          else {"stopped_early": DROP})
            update_grid(folder, **document, **extra_drop,
                        reference=reference_stamp(self.reference))
        return recorded, document

    def _over_ceiling_fn(self, cutoff: float | None):
        if cutoff is None or self.reference is None:
            return None

        def check(energy: float) -> bool:
            barrier = _scan_barrier_kj(energy, self.reference)
            return bool(barrier is not None and barrier > cutoff)

        return check

    def _record_guesses(self, found: list, geometries: list,
                        cutoff: float | None, folder: Path) -> list:
        recorded = []
        for guess in found:
            row, column = guess["point"]
            barrier = _scan_barrier_kj(guess["energy"], self.reference)
            recorded.append({
                "point": guess["point"], "path": guess["path"],
                "energy": guess["energy"], "atoms": geometries[row][column],
                "barrier": barrier,
                "above_ceiling": bool(cutoff is not None and barrier is not None
                                      and barrier > cutoff),
                "base": folder,
            })
        return recorded

    def _prescreen_cutoff(self) -> float | None:
        if (self.no_early_stop or self.plan.ceiling is None
                or self.reference is None):
            return None
        return self.plan.ceiling + pot_grid.PRESCREEN_MARGIN_KJ

    def _prescreen_row(self, ctx: dict, index: int, inner: dict,
                       prefix: str) -> tuple[list, list, str | None] | None:
        outer_profile = ctx["outer_profile"]
        frame = (outer_profile[index][1]
                 if index < len(outer_profile) else ctx["pose"].atoms)
        held = _held_pairs(ctx["outer"], frame)
        profile, row_failure = self._run_axis(
            ctx["folder"] / f"{prefix}-{index}", inner, frame,
            inner["points"], held, f"{prefix} {index}")
        if self.stop.is_set():
            return None
        return (self._energies(profile, inner["points"]),
                self._geometries(profile, inner["points"]), row_failure)

    def _prescreen_leg_passes(self, ctx: dict, row_res: tuple,
                              axes: tuple[dict, dict],
                              over: Callable[[float], bool]) -> bool | None:
        """Finish boundary leg 2 `(0, j) -> (i, max_j)` from row 0's result.
        Returns True if the leg stays within threshold (or failed), False if
        it exceeds the threshold, or None when stopped."""
        outer_axis, inner_axis = axes
        energies, geoms, row_failure = row_res
        if row_failure is not None:
            return True
        if pot_grid.prescreen_exceeds([energies], over):
            return False
        end_frame = geoms[-1] if geoms else None
        if end_frame is None:
            return True
        col_profile, col_fail = self._run_axis(
            ctx["folder"] / "prescreen-col", outer_axis, end_frame,
            outer_axis["points"], _held_pairs(inner_axis, end_frame),
            "prescreen col")
        if self.stop.is_set():
            return None
        col_energies = self._energies(col_profile, outer_axis["points"])
        return (col_fail is not None
                or not pot_grid.prescreen_exceeds([col_energies], over))

    def _prescreen_diag_passes(self, ctx: dict, axes: tuple[dict, dict],
                               over: Callable[[float], bool]) -> bool | None:
        """Run the concerted diagonal `(i, j(i))` and report whether it stays
        within threshold (or failed), or None when stopped."""
        outer_axis, inner_axis = axes
        diag_points = max(outer_axis["points"], inner_axis["points"])
        diag_profile, diag_fail = self._run_diagonal(
            ctx["folder"] / "prescreen-diag", axes, ctx["pose"].atoms,
            diag_points)
        if self.stop.is_set():
            return None
        diag_energies = self._energies(diag_profile, diag_points)
        return (diag_fail is not None
                or not pot_grid.prescreen_exceeds([diag_energies], over))

    def _cached_diag_pass(self, ctx: dict, axes: tuple[dict, dict],
                          over: Callable[[float], bool]) -> bool | None:
        if not (ctx["folder"] / "prescreen-diag" / "job.out").is_file():
            return False
        return self._prescreen_diag_passes(ctx, axes, over)

    def _prescreen_2d(self, ctx: dict, row_indices: list[int],
                      axes: tuple[dict, dict], prefix: str):
        """Evaluate the two boundary legs and concerted diagonal before filling
        interior 2D rows. Short-circuits as soon as any 1D path stays at or
        below `ceiling + PRESCREEN_MARGIN_KJ`, returning computed boundary rows
        for reuse in the 2D matrix."""
        outer_axis, inner_axis = axes
        over = self._over_ceiling_fn(self._prescreen_cutoff())
        if over is None or not pot_grid.should_prescreen([outer_axis, inner_axis]):
            return False, {}
        cached = self._cached_diag_pass(ctx, axes, over)
        if cached is None:
            return None
        if cached:
            return False, {}
        precomputed: dict[int, tuple[list, list, str | None]] = {}
        leg1 = self._prescreen_first_leg(
            ctx, row_indices, inner_axis, prefix, over, precomputed)
        if leg1 is None or leg1:
            return None if leg1 is None else (False, precomputed)
        first_idx = row_indices[0]
        first_res = self._prescreen_row(ctx, first_idx, inner_axis, prefix)
        if first_res is None:
            return None
        precomputed[first_idx] = first_res
        leg2 = self._prescreen_leg_passes(ctx, first_res, axes, over)
        if leg2 is None:
            return None
        if leg2:
            return False, precomputed
        diag = self._prescreen_diag_passes(ctx, axes, over)
        if diag is None:
            return None
        return (not diag), precomputed

    def _prescreen_first_leg(self, ctx: dict, row_indices: list[int],  # noqa: PLR0913
                             inner_axis: dict, prefix: str,
                             over: Callable[[float], bool],
                             precomputed: dict) -> bool | None:
        outer_leg = [ctx["outer_energies"][r] for r in row_indices]
        if pot_grid.prescreen_exceeds([outer_leg], over):
            return False
        last_idx = row_indices[-1]
        if last_idx >= len(ctx["outer_profile"]):
            return True
        last_res = self._prescreen_row(ctx, last_idx, inner_axis, prefix)
        if last_res is None:
            return None
        precomputed[last_idx] = last_res
        return (last_res[2] is not None
                or not pot_grid.prescreen_exceeds([last_res[0]], over))

    def _prescreen_matrix(self, row_indices: list[int], points: int,
                          precomputed: dict) -> list:
        return [precomputed[r][0] if r in precomputed else [None] * points
                for r in row_indices]

    def _scan_uniform_2d(self, ctx: dict, axes: list, cutoff: float | None):
        """Uniform 0.15 A 2D grid scan with optional 1D boundary/diagonal
        pre-screen and row-wise E_stop pruning."""
        outer, inner = axes[0], axes[1]
        row_indices = list(range(outer["points"]))
        pre = self._prescreen_2d(ctx, row_indices, (outer, inner), "row")
        if pre is None:
            return None
        rejected, precomputed = pre
        if rejected:
            matrix = self._prescreen_matrix(
                row_indices, inner["points"], precomputed)
            computed, not_computed = self._count_points(matrix)
            rows = [{"index": index, "outer": ctx["outer_energies"][index],
                     "energies": matrix[index]} for index in row_indices]
            return ([], rows, computed, not_computed, None,
                    {"above_ceiling": True, "stopped_early": True})
        matrix, geometries, failure = self._run_selected_rows(
            ctx, row_indices, inner, "row", precomputed=precomputed)
        if self.stop.is_set():
            return None
        rows = [{"index": index, "outer": ctx["outer_energies"][index],
                 "energies": matrix[index]} for index in row_indices]
        computed, not_computed = self._count_points(matrix)
        elements = [atom[0] for atom in ctx["pose"].atoms]
        product = (set() if failure is not None else
                   set(pot_grid.product_region(axes, geometries, elements)))
        if failure is None and ctx["folder"].name != LONG_DONOR:
            self._record_barrierless_endpoint(
                ctx["folder"].name, matrix, geometries, product)
        recorded = self._record_guesses(
            pot_grid.guesses(
                matrix, product, above=self._over_ceiling_fn(cutoff)),
            geometries, cutoff, ctx["folder"])
        return recorded, rows, computed, not_computed, failure, {}

    def _scan_coarse_to_fine(self, ctx: dict, axes: list,
                             cutoff: float | None):
        """Two-pass 2D grid scan: Pass 1 runs a coarse 0.30 A mesh with
        1D pre-screen and E_stop pruning; Pass 2 refines at 0.15 A only in
        the ±1 coarse-cell band around viable coarse peaks."""
        outer, inner = axes[0], axes[1]
        folder = ctx["folder"]
        elements = [atom[0] for atom in ctx["pose"].atoms]
        over = self._over_ceiling_fn(cutoff)

        c_rows = pot_grid.coarse_indices(outer["points"])
        c_cols = pot_grid.coarse_indices(inner["points"])
        c_outer = pot_grid.coarse_axis(outer)
        c_inner = pot_grid.coarse_axis(inner)
        full_total = outer["points"] * inner["points"]
        pre = self._prescreen_2d(ctx, c_rows, (c_outer, c_inner), "coarse-row")
        if pre is None:
            return None
        rejected, precomputed = pre
        if rejected:
            c_matrix = self._prescreen_matrix(
                c_rows, c_inner["points"], precomputed)
            c_comp, _ = self._count_points(c_matrix)
            rows = [{"index": r, "outer": ctx["outer_energies"][r],
                     "energies": c_matrix[pos]}
                    for pos, r in enumerate(c_rows)]
            return ([], rows, c_comp, max(0, full_total - c_comp), None,
                    {"coarse_to_fine": True, "coarse_rows": c_rows,
                     "refined_rows": [], "above_ceiling": True,
                     "stopped_early": True})
        c_matrix, c_geoms, c_failure = self._run_selected_rows(
            ctx, c_rows, c_inner, "coarse-row", precomputed=precomputed)
        if self.stop.is_set():
            return None
        coarse_axes = [c_outer, c_inner]
        c_product = (set() if c_failure is not None else
                     set(pot_grid.product_region(coarse_axes, c_geoms, elements)))
        if c_failure is None and folder.name != LONG_DONOR:
            self._record_barrierless_endpoint(
                folder.name, c_matrix, c_geoms, c_product)
        c_found = pot_grid.guesses(c_matrix, c_product, above=over)
        viable = [g for g in c_found if not g["above_ceiling"]]
        c_comp, _ = self._count_points(c_matrix)

        if not viable:
            recorded = _on_fine_grid(
                self._record_guesses(c_found, c_geoms, cutoff, folder),
                c_rows, c_cols)
            rows = [{"index": r, "outer": ctx["outer_energies"][r],
                     "energies": c_matrix[pos]}
                    for pos, r in enumerate(c_rows)]
            return (recorded, rows, c_comp, max(0, full_total - c_comp),
                    c_failure, {"coarse_to_fine": True, "coarse_rows": c_rows,
                                "refined_rows": []})

        fine_rows = pot_grid.refinement_rows(
            c_rows, [g["point"][0] for g in viable], outer["points"])
        f_matrix, f_geoms, f_failure = self._run_selected_rows(
            ctx, fine_rows, inner, "row")
        if self.stop.is_set():
            return None
        full_matrix = [[None] * inner["points"] for _ in range(outer["points"])]
        full_geoms = [[None] * inner["points"] for _ in range(outer["points"])]
        for pos, r in enumerate(fine_rows):
            full_matrix[r] = f_matrix[pos]
            full_geoms[r] = f_geoms[pos]
        full_prod = (set() if f_failure is not None else
                     set(pot_grid.product_region(axes, full_geoms, elements)))
        row_pos = {r: pos for pos, r in enumerate(fine_rows)}
        sub_prod = {(row_pos[r], c) for r, c in full_prod if r in row_pos}
        refined = pot_grid.refined_guesses(
            f_matrix, sub_prod, (fine_rows, outer["points"]), above=over)
        recorded = (self._record_guesses(refined, full_geoms, cutoff, folder)
                    if refined
                    else _on_fine_grid(self._record_guesses(
                        viable, c_geoms, cutoff, folder), c_rows, c_cols))
        f_comp, _ = self._count_points(f_matrix)
        computed = c_comp + f_comp
        rows = [{"index": r, "outer": ctx["outer_energies"][r],
                 "energies": full_matrix[r]} for r in range(outer["points"])]
        return (recorded, rows, computed, max(0, full_total - computed),
                c_failure or f_failure,
                {"coarse_to_fine": True, "coarse_rows": c_rows,
                 "refined_rows": fine_rows})

    def _seed_rows(self, row_indices: list[int], points: int, prefix: str,
                   precomputed: dict | None) -> tuple[list, list, str | None]:
        count = len(row_indices)
        matrix = [[None] * points for _ in range(count)]
        geometries = [[None] * points for _ in range(count)]
        failure = None
        for pos, index in enumerate(row_indices):
            if precomputed and index in precomputed:
                matrix[pos], geometries[pos], row_failure = precomputed[index]
                if row_failure is not None and failure is None:
                    failure = f"{prefix} {index}: {row_failure}"
        return matrix, geometries, failure

    @staticmethod
    def _row_trips(energies: list, above: Callable[[float], bool]) -> bool:
        return bool(energies) and all(
            energy is not None and above(energy) for energy in energies)

    def _run_selected_rows(self, ctx: dict, row_indices: list[int],
                           inner: dict, prefix: str,
                           *, precomputed: dict | None = None
                           ) -> tuple[list, list, str | None]:
        """Run `row_indices` in outer-axis order across `self.scan_workers`,
        reusing any `precomputed` rows and stopping early once a finished row
        lies wholly above `E_stop`."""
        points = inner["points"]
        count = len(row_indices)
        cached = precomputed or {}
        matrix, geometries, failure = self._seed_rows(
            row_indices, points, prefix, cached)
        stopped = False
        above = ctx["above"]
        outer_energies = ctx["outer_energies"]
        outer_profile = ctx["outer_profile"]
        folder = ctx["folder"]

        pool = self._require_row_pool()
        pending: dict = {}
        next_pos = 0

        def submit() -> None:
            nonlocal next_pos, stopped
            while (not stopped and not self.stop.is_set()
                   and len(pending) < self.scan_workers
                   and next_pos < count):
                pos, index = next_pos, row_indices[next_pos]
                if index in cached:
                    next_pos += 1
                    if self._row_trips(matrix[pos], above):
                        stopped, next_pos = True, count
                        return
                    continue
                if above(outer_energies[index]):
                    stopped, next_pos = True, count
                    return
                frame = (outer_profile[index][1]
                         if index < len(outer_profile) else ctx["pose"].atoms)
                held = _held_pairs(ctx["outer"], frame)
                future = pool.submit(
                    self._run_axis, folder / f"{prefix}-{index}", inner,
                    frame, points, held, f"{prefix} {index}")
                pending[future] = (pos, index)
                next_pos += 1

        submit()
        while pending:
            done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
            for future in done:
                pos, index = pending.pop(future)
                profile, row_failure = future.result()
                if row_failure is not None and failure is None:
                    failure = f"{prefix} {index}: {row_failure}"
                matrix[pos] = self._energies(profile, points)
                geometries[pos] = self._geometries(profile, points)
                if self._row_trips(matrix[pos], above):
                    stopped, next_pos = True, count
            submit()
        return matrix, geometries, failure

    def _count_points(self, matrix: list) -> tuple[int, int]:
        computed = sum(1 for row in matrix for energy in row
                       if energy is not None)
        not_computed = sum(1 for row in matrix for energy in row
                           if energy is None)
        return computed, not_computed

    def _optts_is_retry(self, name: str) -> bool:
        """Whether this grid's next OptTS is a retry or extra guess rather
        than its first-attempt OptTS."""
        folder = _route_scan_paths(self.tree, self._entry(name))
        if (folder / UNCONVERGED).is_dir() or attempt_indices(folder):
            return True
        record = read_grid(folder) or {}
        standing = record.get("attempt")
        if isinstance(standing, dict) and int(standing.get("attempt") or 0) >= 2:
            return True
        return bool(record.get("attempts"))

    def run_stages(self, name: str, stage_threads: int = 1,
                   budget: CoreBudget | None = None, *,
                   single_step: bool = False,
                   allow_retry: bool = True) -> bool:
        """Run OptTS attempts for `name`. With `single_step`, run at most one
        OptTS job (deferring unconverged retries when `allow_retry` is false
        and yielding before subsequent guesses) and return whether deferred
        OptTS work remains."""
        if self.stop.is_set():
            return False
        grid = self._entry(name)
        folder = _route_scan_paths(self.tree, grid)
        guesses = self.guesses.get(name) or []
        if not self._stageable(name, guesses):
            return False
        queue = self._attempt_queue(name, folder, guesses)
        active_budget = budget or self.budget
        since = self._first_long_donor_attempt(folder, queue)
        for index, (attempt, guess) in enumerate(queue):
            more = index < len(queue) - 1
            since_i = since if guess_key(guess)["scan"] == LONG_DONOR else 1
            outcome = self._run_attempt(
                grid, folder, attempt, guess, more, stage_threads,
                active_budget, since_i,
                defer_retry=single_step and not allow_retry)
            if outcome == "done":
                return False
            if outcome == "retry" or (single_step and outcome == "next"):
                return True
        return False

    def _own_guesses_exhausted(self, name: str, folder: Path, record: dict,
                               has_long_donor: bool) -> bool:
        """Whether the grid's own scan guesses have spent their share of the
        attempt budget: after MAX_FAILED_ATTEMPTS failed OptTS attempts once
        long-donor is present, or after MAX_PRIMARY_ATTEMPTS own attempts on
        grids eligible for long-donor so room stays within MAX_FULL_ATTEMPTS."""
        own_tried = sum(
            1 for key in _attempts_tried(record)
            if isinstance(key, dict) and key.get("scan") != LONG_DONOR)
        if has_long_donor:
            return (_failed_attempts(folder, 1) >= MAX_FAILED_ATTEMPTS
                    or own_tried >= MAX_PRIMARY_ATTEMPTS)
        return (self._long_donor_axes(self._entry(name)) is not None
                and own_tried >= MAX_PRIMARY_ATTEMPTS)

    def _attempt_queue(self, name: str, folder: Path,
                       guesses: list) -> list[tuple[int, dict]]:
        """The attempts left to run, each `(number, guess)`: the attempt that
        stands in the grid's folders first, matched to its guess by point (or
        stepped aside when no runnable guess is that point), then every
        distinct runnable guess no attempt has tried, numbered up to
        MAX_FULL_ATTEMPTS. An attempt is its guess point, never its place in
        the list, so a guess list that changed since keeps every attempt it ran."""
        runnable = [guess for guess in guesses
                    if not self._guess_screened(guess)]
        record = read_grid(folder) or {}
        tried = [attempt.get("guess") for attempt in record.get("attempts") or []
                 if isinstance(attempt, dict)]
        standing = record.get("attempt")
        queue: list[tuple[int, dict]] = []
        number = len(tried) + 1
        if isinstance(standing, dict):
            number = int(standing.get("attempt") or number)
            held = next((guess for guess in runnable
                         if guess_key(guess) == standing.get("guess")), None)
            if held is not None and number <= MAX_FULL_ATTEMPTS:
                queue.append((number, held))
            elif held is None and has_standard_attempt(folder):
                # Its guess is no longer one to run: the attempt steps aside
                # so the next guess does not start in its folders.
                self._move_attempt(folder, number)
            tried.append(standing.get("guess"))
            number += 1
        has_long_donor = any(guess_key(guess)["scan"] == LONG_DONOR
                             for guess in runnable)
        cap_own = (has_long_donor
                   or self._long_donor_axes(self._entry(name)) is not None)
        own_failed_out = (has_long_donor
                          and _failed_attempts(folder, 1) >= MAX_FAILED_ATTEMPTS)
        own_count = sum(
            1 for key in tried
            if isinstance(key, dict) and key.get("scan") != LONG_DONOR)
        for guess in runnable:
            if number > MAX_FULL_ATTEMPTS:
                break
            key = guess_key(guess)
            if key["scan"] != LONG_DONOR and cap_own and (
                    own_failed_out or own_count >= MAX_PRIMARY_ATTEMPTS):
                continue
            if key not in tried:
                queue.append((number, guess))
                tried.append(key)
                if key["scan"] != LONG_DONOR:
                    own_count += 1
                number += 1
        return queue

    def _first_long_donor_attempt(self, folder: Path, queue: list) -> int:
        """The first attempt number a long-donor guess took or takes, from
        which the long-donor guesses count their own failed attempts."""
        record = read_grid(folder) or {}
        numbers = [int(attempt.get("attempt") or 0)
                   for attempt in record.get("attempts") or []
                   if isinstance(attempt, dict)
                   and (attempt.get("guess") or {}).get("scan") == LONG_DONOR]
        standing = record.get("attempt")
        if isinstance(standing, dict) and (
                standing.get("guess") or {}).get("scan") == LONG_DONOR:
            numbers.append(int(standing.get("attempt") or 0))
        numbers += [number for number, guess in queue
                    if guess_key(guess)["scan"] == LONG_DONOR]
        return min(numbers, default=1)

    def _has_next_guess(self, name: str) -> bool:
        """Whether a grid has a distinct runnable guess no attempt has tried
        yet within MAX_FULL_ATTEMPTS."""
        folder = _route_scan_paths(self.tree, self._entry(name))
        record = read_grid(folder) or {}
        tried = _attempts_tried(record)
        if len(tried) >= MAX_FULL_ATTEMPTS:
            return False
        runnable = [guess for guess in self.guesses.get(name) or []
                    if not guess.get("above_ceiling")]
        has_long_donor = any(guess_key(guess)["scan"] == LONG_DONOR
                             for guess in runnable)
        own_exhausted = self._own_guesses_exhausted(
            name, folder, record, has_long_donor)
        return any(guess_key(guess) not in tried
                   for guess in runnable
                   if not (own_exhausted
                           and guess_key(guess)["scan"] != LONG_DONOR))

    def _guess_screened(self, guess: dict) -> bool:
        """True when a guess is above the ceiling or the OptTS screening cap."""
        if guess.get("above_ceiling"):
            return True
        barrier = guess.get("barrier")
        ceiling = getattr(getattr(self, "plan", None), "ceiling", None)
        return (not getattr(self, "no_early_stop", False)
                and ceiling is not None
                and barrier is not None and barrier > MAX_STAGE_GUESS_KJ)

    def _stageable(self, name: str, guesses: list) -> bool:
        """Whether this grid's first guess can start OptTS, with the note
        that says why when it cannot."""
        if not guesses:
            return False
        barrier = guesses[0].get("barrier")
        if barrier is None:
            # No reference means no barrier: the guess cannot be judged
            # against a missing zero, so it starts nothing.
            self.notes.append(f"{name}: the guess's barrier is unknown without "
                              "a reference; no OptTS")
            return False
        if guesses[0].get("above_ceiling"):
            self.notes.append(f"{name}: the guess's barrier {barrier:.1f} "
                              f"kJ/mol is above the ceiling {self.plan.ceiling:g} "
                              f"plus the guess margin {pot_grid.GUESS_MARGIN:g}; "
                              "no OptTS")
            return False
        if (not self.no_early_stop and self.plan.ceiling is not None
                and barrier > MAX_STAGE_GUESS_KJ):
            self.notes.append(f"{name}: the guess's barrier {barrier:.1f} "
                              f"kJ/mol is above the screening cap "
                              f"{MAX_STAGE_GUESS_KJ:g}; no OptTS")
            return False
        return True

    def _run_attempt(self, grid: dict, folder: Path, attempt: int,  # noqa: PLR0913
                     guess: dict, more: bool, stage_threads: int,
                     budget: CoreBudget, since: int,
                     defer_retry: bool = False) -> str:
        """Run one full OptTS attempt directly from `guess`. Returns `'done'`
        when the grid stops (a pass, a stop, the failed-attempt cap, or no
        further guess), `'retry'` when an unconverged OptTS defers its
        lowest-gradient retry, `'duplicate'` when a duplicate guess was
        skipped without running OptTS, and `'next'` when the attempt failed
        and stepped aside for the next guess."""
        name = grid["folder"]
        if self.stop.is_set():
            return "done"
        resuming = ((folder / "full" / "job.inp").is_file()
                    or (folder / UNCONVERGED).is_dir())
        if not getattr(self, "no_early_stop", False):
            matched = self._claim_guess(name, guess, skip_check=resuming)
            if matched is not None:
                note = f"{name}: guess skipped as duplicate of {matched}"
                if note not in self.notes:
                    self.notes.append(note)
                return "duplicate" if more else "done"
        (folder / "full").mkdir(parents=True, exist_ok=True)
        update_grid(folder, attempt={"attempt": attempt,
                                     "guess": guess_key(guess)})
        if defer_retry:
            passed, stopped = self._full_stage(
                name, grid, folder, guess["atoms"], attempt, stage_threads,
                budget, defer_retry=True)
        else:
            passed, stopped = self._full_stage(
                name, grid, folder, guess["atoms"], attempt, stage_threads,
                budget)
        if stopped or self.stop.is_set():
            return "done"
        if passed == "retry":
            return "retry"
        if passed is None:
            return self._after_failed_attempt(name, folder, attempt, more,
                                              since)
        record = self._pass_record(name, grid, passed, "guess", attempt)
        write_pass(folder, record)
        with self.passes_lock:
            self.passes.append(record)
        return "done"

    def _after_failed_attempt(self, name: str, folder: Path, attempt: int,
                              more: bool, since: int) -> str:
        if not more:
            return "done"
        failed = _failed_attempts(folder, since) + 1
        if failed >= MAX_FAILED_ATTEMPTS:
            self.notes.append(
                f"{name}: {MAX_FAILED_ATTEMPTS} failed OptTS attempts; "
                "skipping remaining guesses")
            return "done"
        self._move_attempt(folder, attempt)
        return "next"

    def _current_attempt(self, folder: Path) -> int:
        """The attempt whose folders the standard places hold, from the grid
        record, else one past the latest attempt that stepped aside."""
        record = read_grid(folder) or {}
        standing = record.get("attempt")
        if isinstance(standing, dict) and int(standing.get("attempt") or 0) > 0:
            return int(standing["attempt"])
        moved = attempt_indices(folder)
        return (moved[-1] if moved else 0) + 1

    def _move_attempt(self, folder: Path, attempt: int) -> None:
        """Move a failed attempt's folders under `attempt-<n>/`, and its
        guess point, pass and saddle into the record's `attempts`."""
        target = folder / f"attempt-{attempt}"
        target.mkdir(parents=True, exist_ok=True)
        for part in ATTEMPT_PARTS:
            source = folder / part
            if source.exists():
                shutil.move(str(source), str(target / part))
        record = read_grid(folder) or {}
        standing = record.get("attempt")
        moved = {"attempt": attempt,
                 "guess": (standing.get("guess")
                           if isinstance(standing, dict) else None),
                 "folder": target.name,
                 "pass": record.get("pass"), "saddle": record.get("saddle")}
        attempts = [item for item in record.get("attempts") or []
                    if isinstance(item, dict) and item.get("attempt") != attempt]
        update_grid(folder, attempts=[*attempts, moved], attempt=DROP,
                    saddle=DROP, **{"pass": DROP})

    def _entry(self, name: str) -> dict:
        return next(entry for entry in self.entries if entry["folder"] == name)

    def _read_passed(self, view, name: str, grid: dict, full: Path):
        """Check the gate on a finished `full/` job and read its saddle
        values, or None when it fails."""
        rel = str(full.relative_to(self.tree))
        pairs = [tuple(change["bond"]) for change in grid["changes"]]
        if not chain.gate(view, rel, pairs):
            return None
        geometry = view.reader.geom(rel) or {}
        full_atoms = [tuple(atom) for atom in geometry.get("atoms") or []]
        if full_atoms:
            (full / "ts.xyz").write_text(
                scan_xyz(full_atoms, "the full OptTS geometry"))
        energy = view.final_energy(rel)
        imaginary = view.imaginary(rel) or []
        stiff = chain.stiff_modes(imaginary)
        if energy is None or not stiff:
            self.notes.append(f"{name}: the full OptTS has no energy or no stiff mode")
            return None
        self._remember_ts(name, full_atoms, energy)
        return energy, stiff, imaginary, pairs

    def _full_stage(self, name: str, grid: dict, folder: Path, guess: list,  # noqa: PLR0913
                    attempt: int, stage_threads: int, budget: CoreBudget,
                    defer_retry: bool = False):
        """Run the full OptTS directly from `guess` and check the gate.
        Returns `(passed, stopped)`, or `('retry', False)` when `defer_retry`
        is set and an unconverged run should defer its lowest-gradient retry."""
        solvent = self.plan.solvent or None
        full = folder / "full"
        full.mkdir(parents=True, exist_ok=True)
        if not (folder / UNCONVERGED).is_dir():
            # Once the retry stands in `full/`, its own restart geometry stays.
            (full / "guess.xyz").write_text(scan_xyz(guess, "the grid's guess"))
        job_inp = full / "job.inp"
        if not job_inp.is_file():
            job_inp.write_text(_ts_input(
                solvent, self.charge, self.mult, "guess.xyz", stage_threads,
                FULL_MAX_ITER, FULL_RECALC_HESS))
        job_threads = _preserved_threads(job_inp) or stage_threads
        stop_check = self._optts_collapse_check(
            full / "job.out", getattr(self.reference, "energy_eh", None))
        failure = self._run_full(name, full, job_threads, budget, stop_check)
        if not failure and stop_check is not None and stop_check():
            self.notes.append(
                f"{name}: full OptTS collapsed below reference energy")
            return None, False
        view = chain.View(chain.Reader(self.arm, self.tree))
        if not failure and not self.stop.is_set():
            restart = self._unconverged_restart(folder, view)
            if restart:
                if defer_retry:
                    return "retry", False
                failure = self._retry_unconverged(
                    name, folder, restart, stage_threads, budget)
                view = chain.View(chain.Reader(self.arm, self.tree))
        if failure:
            if failure != "stopped":
                self.notes.append(f"{name} full: {failure}")
            return None, failure == "stopped" or self.stop.is_set()
        if self.stop.is_set():
            return None, True
        return self._read_passed(view, name, grid, full), False

    @staticmethod
    def _optts_collapse_check(
        out: Path, ref_eh: float | None
    ) -> Callable[[], bool] | None:
        if ref_eh is None:
            return None
        floor_eh = ref_eh - FULL_COLLAPSE_KJ / EH_TO_KJ_PER_MOL

        def collapsed() -> bool:
            return _optts_collapsed(out, floor_eh)

        return collapsed

    def _run_full(self, name: str, full: Path, job_threads: int,
                  budget: CoreBudget,
                  should_stop: Callable[[], bool] | None = None) -> str | None:
        """Run one full OptTS job under `budget` and time it; its failure,
        or None."""
        # ORCA parallelises across MPI ranks (`%pal nprocs`), so each rank
        # runs single-threaded to avoid rank-by-thread oversubscription.
        job_env = child_env(self.env, 1)
        with budget.reserve(job_threads):
            start = time.time()
            failure, started = _run_orca_job(
                self.arm, self.tree, job_env, full.relative_to(self.tree),
                on_start=self.remember, should_stop=should_stop)
            if started:
                self.timing("full", name, start, time.time(),
                            _job_span(self.arm, self.tree,
                                      full.relative_to(self.tree)))
        return failure

    def _unconverged_restart(self, folder: Path, view) -> list:
        """The lowest-gradient geometry to restart an unconverged full OptTS
        from, or [] when no unconverged retry should run."""
        full = folder / "full"
        if (folder / UNCONVERGED).is_dir() or _job_converged(
                view, str(full.relative_to(self.tree))):
            return []
        ref_eh = getattr(self.reference, "energy_eh", None)
        last_eh = (_last_orca_energy(full / "job.out")
                   if ref_eh is not None else None)
        if (ref_eh is not None and last_eh is not None
                and (last_eh - ref_eh) * EH_TO_KJ_PER_MOL
                < RETRY_MIN_HEIGHT_KJ):
            return []
        return lowest_gradient_geometry(full / "job.out")

    def _retry_unconverged(self, name: str, folder: Path, restart: list,
                           stage_threads: int,
                           budget: CoreBudget) -> str | None:
        """Run an unconverged full OptTS once more from `restart`, capped at
        RETRY_MAX_ITER cycles with RETRY_RECALC_HESS (ADR 0074). The first
        run steps aside as `full-unconverged/`, so the retry stands in `full/`
        for every reader, and its presence spends the one retry."""
        full = folder / "full"
        shutil.move(str(full), str(folder / UNCONVERGED))
        full.mkdir(parents=True)
        (full / "guess.xyz").write_text(scan_xyz(
            restart, "the unconverged full OptTS's lowest-gradient geometry"))
        (full / "job.inp").write_text(_ts_input(
            self.plan.solvent or None, self.charge, self.mult, "guess.xyz",
            stage_threads, RETRY_MAX_ITER, RETRY_RECALC_HESS))
        self.notes.append(f"{name}: the full OptTS did not converge, so it "
                          "runs once more from its lowest-gradient geometry")
        return self._run_full(name, full, stage_threads, budget)

    def _pass_record(self, name: str, grid: dict, passed,
                     start: str = "guess", attempt: int = 1) -> Pass:
        energy, stiff, imaginary, pairs = passed
        return Pass(scan=name, kind="grid", answer=grid["answer"],
                    energy_eh=energy, imaginary=stiff[0]["cm1"],
                    imaginary_modes=[mode["cm1"] for mode in imaginary],
                    pairs=pairs, start=start, attempt=attempt)

    # -- the merge and the ends -------------------------------------------
    def _fold_passes(self) -> None:
        existing = read_saddles(self.tree)
        kept = []
        merged_into = {}
        with self.passes_lock:
            passes = list(self.passes)
        for candidate in sorted(passes, key=lambda item: (item.energy_eh,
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
        self._clear_merges(kept)
        self.merged_into = merged_into
        self.kept = kept
        self.reference = self.reference or read_reference(self.tree)

    def _record_merges(self, merged_into: dict) -> None:
        # Record the saddle each folded pass was absorbed by, so a render
        # names it under that one saddle even when it is within the rule's
        # thresholds of another.
        for name, into in merged_into.items():
            if into is None:
                continue
            folder = _route_scan_paths(self.tree, self._entry(name))
            record = (read_grid(folder) or {}).get("pass")
            if not isinstance(record, dict):
                continue
            write_pass(folder, {**record, "merged_into": into})

    def _clear_merges(self, kept: list) -> None:
        # A pass kept now whose saddle stepped aside since an earlier merge
        # no longer names it.
        for record in kept:
            folder = _route_scan_paths(self.tree, self._entry(record.scan))
            held = (read_grid(folder) or {}).get("pass")
            if isinstance(held, dict) and "merged_into" in held:
                write_pass(folder, record)

    def _record_unverified(self) -> None:
        for pass_record in self.kept:
            scan = self._entry(pass_record.scan)
            held = grid_saddle(self.tree, pass_record.scan) or {}
            if held.get("verified"):
                # `--no-irc` after a verified run keeps the saddle.
                continue
            record = {
                "scan": pass_record.scan, "kind": "grid",
                "answer": scan["answer"],
                "job": f"grids/{pass_record.scan}/full",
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
            write_saddle(self.tree, scan, record, self.reference)

    def _already_verified(self, scan: dict) -> bool:
        held = grid_saddle(self.tree, scan.get("folder") or scan["name"]) or {}
        return bool(held.get("verified"))

    def _write_irc_input(self, irc: Path, solvent, threads: int,
                         tight: bool = False, direction: str = "Both") -> None:
        irc.mkdir(parents=True, exist_ok=True)
        if not (irc / "job.inp").is_file():
            (irc / "job.inp").write_text(_irc_input(
                solvent, self.charge, self.mult, "../full/job.hess",
                "../full/ts.xyz", threads, tight=tight, direction=direction))

    def run_irc(self, pass_record: Pass, stage_threads: int = 1,
                budget: CoreBudget | None = None) -> None:
        if self.stop.is_set():
            return
        name = pass_record.scan
        if name is None:  # a pass record names the scan whose gate it is
            return
        key = (name, pass_record.attempt)
        if key in self.irc_attempted:
            return
        scan = self._entry(name)
        if self._already_verified(scan):
            self.irc_attempted.add(key)
            return
        try:
            self._execute_irc(name, scan, pass_record, stage_threads, budget)
        finally:
            if not self.stop.is_set():
                self.irc_attempted.add(key)

    def _execute_irc(self, name: str, scan: dict, pass_record: Pass,
                     stage_threads: int, budget: CoreBudget | None) -> None:
        folder = _route_scan_paths(self.tree, scan)
        solvent = self.plan.solvent or None
        irc = folder / "irc"
        prev = folder / IRC_SHORT
        retried = prev.is_dir()
        hess = folder / "full" / "job.hess"
        geometry = folder / "full" / "ts.xyz"
        if not geometry.is_file():
            self.notes.append(f"{name}: no full OptTS geometry for the IRC")
            return
        active_budget = budget or self.budget
        if self.irc != "orca" and self._try_displaced_irc(
                name, scan, pass_record, folder, solvent,
                stage_threads, active_budget):
            return
        if self.irc == "orca" and not retried and not (irc / "job.out").is_file():
            _clear_displaced_ends(irc)
        direction = (_retry_direction(short_irc_directions(
            prev / "job.out", pass_record.energy_eh))
            if retried and not (irc / "job.inp").is_file() else "Both")
        self._write_irc_input(irc, solvent, stage_threads,
                              tight=retried, direction=direction)
        failure = self._run_irc_job(pass_record, irc, stage_threads,
                                    active_budget)
        if not failure and not self.stop.is_set():
            failure = self._retry_short_irc(name, folder, pass_record,
                                              stage_threads, active_budget)
        if failure:
            self.notes.append(f"{name} irc: {failure}")
            return
        if self.stop.is_set():
            return
        if not hess.is_file():
            # A prepared or real full OptTS may write the Hessian under the
            # job's own name; the IRC reads what is there.
            self.notes.append(f"{name} irc: the full OptTS wrote no job.hess")
        ends = self._irc_ends(name, irc, solvent, stage_threads, active_budget)
        if ends is None:
            return
        reaction = reaction_between(ends["F"]["elements"],
                                    ends["F"]["bonds"], ends["B"]["bonds"])
        record = self._irc_record(scan, pass_record, ends, reaction)
        write_saddle(self.tree, scan, record, self.reference)

    def _irc_early_stop(self, irc: Path,
                        ts_energy: float | None) -> Callable[[], bool]:
        directions = irc_directions(irc / "job.inp")
        sides = tuple("F" if d == "forward" else "B" for d in directions)

        def reached() -> bool:
            return (irc_descended(irc / "job.out", ts_energy, directions,
                                  IRC_RETRY_STOP_KJ)
                    and all(_irc_end(irc, side) is not None for side in sides))

        return reached

    def _run_irc_job(self, pass_record: Pass, irc: Path, stage_threads: int,
                     budget: CoreBudget) -> str | None:
        """Run (or resume, or retry after a failure) the IRC in `irc` under
        `budget` and time it; its failure, or None. Tight retries (where
        IRC_SHORT stands beside `irc`) poll for early stop."""
        name = pass_record.scan or irc.parent.name
        job_threads = _preserved_threads(irc / "job.inp") or stage_threads
        job_env = child_env(self.env, 1)
        stop_check = (self._irc_early_stop(irc, pass_record.energy_eh)
                      if (irc.parent / IRC_SHORT).is_dir() else None)
        with budget.reserve(job_threads):
            start = time.time()
            failure, started = _run_orca_job(
                self.arm, self.tree, job_env, irc.relative_to(self.tree),
                retry=(irc / "job.out").is_file(), on_start=self.remember,
                should_stop=stop_check)
            if started:
                self.timing("irc", name, start, time.time(),
                            _job_span(self.arm, self.tree,
                                      irc.relative_to(self.tree)))
        return failure

    def _retry_short_irc(self, name: str, folder: Path, pass_record: Pass,
                           stage_threads: int,
                           budget: CoreBudget) -> str | None:
        """Run a finished IRC that is short once more with tight thresholds:
        the first run steps aside as IRC_SHORT, so the retry stands in `irc/`
        for every reader, and its presence spends the one retry. When only one
        direction was short, only that direction reruns. The retry's failure,
        or None, also when no retry was due."""
        irc = folder / "irc"
        if (folder / IRC_SHORT).is_dir():
            return None
        short = short_irc_directions(irc / "job.out", pass_record.energy_eh)
        if not short:
            return None
        direction = _retry_direction(short)
        shutil.move(str(irc), str(folder / IRC_SHORT))
        self._write_irc_input(irc, self.plan.solvent or None, stage_threads,
                              tight=True, direction=direction)
        if direction == "Both":
            self.notes.append(f"{name}: the IRC barely left the TS, so it runs "
                              "once more with tight thresholds")
        else:
            self.notes.append(
                f"{name}: the IRC barely left the TS ({direction.lower()}), "
                "so it runs that direction once more with tight thresholds")
        return self._run_irc_job(pass_record, irc, stage_threads, budget)

    def _minimise_end(self, name: str, irc: Path, side: str, atoms: list,  # noqa: PLR0913
                      solvent: str | None, threads: int,
                      budget: CoreBudget) -> dict | None:
        """Minimise one displaced or IRC endpoint in `irc` with xtb and read
        it back; None when stopped or minimisation fails."""
        irc.mkdir(parents=True, exist_ok=True)
        (irc / f"end{side}.xyz").write_text(scan_xyz(atoms, f"IRC {side} end"))
        product = irc / f"min{side}.xtbopt.xyz"
        if not product.is_file():
            end_env = child_env(self.env, threads)
            command = _end_command(self.binaries["xtb"], side, solvent,
                                   self.charge, self.mult)
            with budget.reserve(threads):
                start = time.time()
                try:
                    text = self.run_child(command, irc, env=end_env)
                    (irc / f"min{side}.out").write_text(text)
                except OSError as exc:
                    (irc / f"min{side}.out").write_text(str(exc) + "\n")
                self.timing("end", name, start, time.time())
        return _read_end(product)

    def _try_displaced_irc(self, name: str, scan: dict, pass_record: Pass,  # noqa: PLR0913
                           folder: Path, solvent: str | None, threads: int,
                           budget: CoreBudget) -> bool:
        """Displace the TS along its imaginary normal mode from `job.hess` and
        minimise both sides with xtb. Returns True when a reaction is verified
        or the run was stopped; False to fall back to ORCA IRC."""
        irc = folder / "irc"
        if (folder / IRC_SHORT).is_dir() or (irc / "job.out").is_file():
            return False
        displaced = _displaced_geometries(folder)
        if displaced is None:
            return False
        ends: dict[str, dict] = {}
        for side in ("F", "B"):
            if self.stop.is_set():
                return True
            end = self._minimise_end(name, irc, side, displaced[side],
                                     solvent, threads, budget)
            if end is None:
                break
            ends[side] = end
        if self.stop.is_set():
            return True
        if len(ends) == 2:
            reaction = reaction_between(ends["F"]["elements"],
                                        ends["F"]["bonds"], ends["B"]["bonds"])
            if reaction is not None and (
                    reaction["changes"]["formed"]
                    or reaction["changes"]["broken"]):
                record = self._irc_record(scan, pass_record, ends, reaction)
                write_saddle(self.tree, scan, record, self.reference)
                return True
        _clear_displaced_ends(irc)
        return False

    def _irc_ends(self, name: str, irc: Path, solvent, threads: int,
                  budget: CoreBudget):
        ends = {}
        requested = set(irc_directions(irc / "job.inp"))
        prev = irc.parent / IRC_SHORT
        for side, direction in (("F", "forward"), ("B", "backward")):
            if self.stop.is_set():
                return None
            source = (irc if direction in requested or not prev.is_dir()
                      else prev)
            atoms = _irc_end(source, side)
            if atoms is None:
                self.notes.append(f"{name} irc: no {side} end")
                return None
            ends[side] = self._minimise_end(
                name, irc, side, atoms, solvent, threads, budget)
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
        modes = len(pass_record.imaginary_modes)
        if reaction is not None and modes > 1:
            # A second imaginary mode, however soft, leaves the OptTS short of
            # a first-order saddle, so its IRC ends prove no reaction.
            self.notes.append(f"{name}: the full OptTS has {modes} imaginary "
                              "modes, so its saddle is not verified")
        return {
            "scan": name, "kind": "grid", "answer": scan["answer"],
            "job": f"grids/{name}/full", "energy_eh": pass_record.energy_eh,
            "imaginary": pass_record.imaginary,
            "imaginary_modes": pass_record.imaginary_modes,
            "height_kj": height,
            "verified": reaction is not None and modes <= 1,
            "no_irc": False,
            "reaction": None if reaction is None else {
                "formed": reaction["changes"]["formed"],
                "broken": reaction["changes"]["broken"]},
            "ends": {"rc": f"grids/{name}/irc/minF.xtbopt",
                     "pc": f"grids/{name}/irc/minB.xtbopt"},
            "rc_energy_eh": ends["F"]["energy_eh"],
            "pc_energy_eh": ends["B"]["energy_eh"],
            "barrier_kj": (None if ends["F"]["energy_eh"] is None else
                           (pass_record.energy_eh - ends["F"]["energy_eh"])
                           * EH_TO_KJ_PER_MOL),
        }

    def _record_barrierless_endpoint(self, name: str, matrix: list,
                                     geometries: list, product: set) -> None:
        ref_e = self.reference.energy_eh if self.reference is not None else None
        point = pot_grid.barrierless_endpoint(matrix, product, ref_e)
        if point is None:
            return
        atoms = geometries[point[0]][point[1]]
        if not atoms:
            return
        start_e = matrix[0][0] if matrix and matrix[0] else None
        self.barrierless_endpoints[name] = (atoms, start_e)

    def _wants_barrierless(self, name: str) -> bool:
        """Whether `name` reached its product region without rising above
        `BARRIERLESS_TOLERANCE_KJ` and holds no verified saddle yet."""
        if self.no_irc or name not in self.barrierless_endpoints:
            return False
        return not self._already_verified(self._entry(name))

    def _valid_barrierless_end(self, rc_elements: list, rc_bonds: list,
                               rc_species, pc: dict) -> dict | None:
        """Return the reaction dict when a minimised barrierless endpoint is a
        distinct new species within `BARRIERLESS_TOLERANCE_KJ` of the reference
        and free of lone-H or gas-phase ion-pair artifacts, else None."""
        pc_species = species_of(pc["elements"], pc["bonds"])
        if (pc_species is None or lone_h(pc_species)
                or same_species(rc_species, pc_species)):
            return None
        reaction = reaction_between(rc_elements, rc_bonds, pc["bonds"])
        if reaction is None or (not reaction["changes"]["formed"]
                                and not reaction["changes"]["broken"]):
            return None
        ref_e = self.reference.energy_eh if self.reference is not None else None
        if (ref_e is not None and pc.get("energy_eh") is not None
                and (pc["energy_eh"] - ref_e) * EH_TO_KJ_PER_MOL
                > pot_grid.BARRIERLESS_TOLERANCE_KJ):
            return None
        if not self.plan.solvent:
            from ..build import charges

            if charges.charge_class(pc["atoms"], self.charge) == charges.ION_PAIR:
                return None
        return reaction

    def _barrierless_record(self, scan: dict, rc_e: float | None,
                            pc_e: float | None, reaction: dict) -> dict:
        name = scan["folder"]
        ref_e = self.reference.energy_eh if self.reference is not None else None
        if rc_e is not None and pc_e is not None:
            energy_eh: float | None = max(rc_e, pc_e)
            barrier_kj: float | None = max(
                0.0, (pc_e - rc_e) * EH_TO_KJ_PER_MOL)
        else:
            energy_eh = pc_e if pc_e is not None else rc_e
            barrier_kj = 0.0
        if ref_e is not None and pc_e is not None:
            height_kj: float | None = max(
                0.0, (pc_e - ref_e) * EH_TO_KJ_PER_MOL)
        else:
            height_kj = barrier_kj
        return {
            "scan": name, "kind": "barrierless", "answer": scan["answer"],
            "job": None, "energy_eh": energy_eh,
            "imaginary": None, "imaginary_modes": [],
            "height_kj": height_kj,
            "verified": True, "no_irc": False,
            "reaction": {
                "formed": reaction["changes"]["formed"],
                "broken": reaction["changes"]["broken"]},
            "ends": {"rc": f"grids/{name}/irc/minF.xtbopt",
                     "pc": f"grids/{name}/irc/minB.xtbopt"},
            "rc_energy_eh": rc_e,
            "pc_energy_eh": pc_e,
            "barrier_kj": barrier_kj,
        }

    def run_barrierless(self, name: str, stage_threads: int = 1,
                        budget: CoreBudget | None = None) -> None:
        """Minimise a monotonic downhill scan endpoint via `xtb --opt tight`
        and record a barrierless reaction edge when it forms a distinct new
        species within `BARRIERLESS_TOLERANCE_KJ` of the reference."""
        if self.stop.is_set():
            return
        scan = self._entry(name)
        if self._already_verified(scan):
            return
        endpoint = self.barrierless_endpoints.get(name)
        pose = self.starts.get(scan["start"])
        if endpoint is None or pose is None:
            return
        endpoint_atoms, start_energy = endpoint
        rc_atoms = list(pose.atoms)
        rc_elements = [atom[0] for atom in rc_atoms]
        rc_bonds = bonds(rc_atoms)
        rc_species = species_of(rc_elements, rc_bonds)
        if rc_species is None or not same_species(
                rc_species, reactant_species(self.document)):
            return
        irc = _route_scan_paths(self.tree, scan) / "irc"
        pc = self._minimise_end(name, irc, "B", endpoint_atoms,
                                self.plan.solvent or None, stage_threads,
                                budget or self.budget)
        if self.stop.is_set() or pc is None:
            self._clear_barrierless_irc(irc)
            return
        reaction = self._valid_barrierless_end(
            rc_elements, rc_bonds, rc_species, pc)
        if reaction is None:
            self._clear_barrierless_irc(irc)
            return
        ref_e = self.reference.energy_eh if self.reference is not None else None
        rc_e = ref_e if ref_e is not None else start_energy
        comment = f"energy: {rc_e:.10f}" if rc_e is not None else pose.label
        (irc / "minF.xtbopt.xyz").write_text(scan_xyz(rc_atoms, comment))
        record = self._barrierless_record(scan, rc_e, pc["energy_eh"], reaction)
        write_saddle(self.tree, scan, record, self.reference)

    @staticmethod
    def _clear_barrierless_irc(irc: Path) -> None:
        if (irc / "job.inp").is_file() or (irc / "job.out").is_file():
            _clear_displaced_ends(irc)
        else:
            shutil.rmtree(irc, ignore_errors=True)

    # -- the children, the clock and the notes ----------------------------
    def remember(self, job: str) -> None:
        with self.started_lock:
            self.started_jobs.add(job)

    def run_child(self, command: list, cwd: Path | str,
                  env: dict | None = None) -> str:
        """One xtb step, with its process registered so a SIGTERM that stops
        the run ends it at once instead of waiting for it."""
        # Checked, started and registered as one step, so a stop never
        # misses a child that started just after it looked.
        with self.active_lock:
            if self.stop.is_set():
                raise OSError("stopped")
            process = subprocess.Popen(
                command, cwd=cwd, env=self.scan_env if env is None else env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.active.add(process)
        if self.stop.is_set():
            # The stop landed while this child started: the handler's
            # snapshot may not hold it.
            process.terminate()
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
        self._end_active()
        raise KeyboardInterrupt

    def _end_active(self) -> None:
        """Terminate every xtb child in flight. No lock: the handler runs on
        the main thread, which may already hold `active_lock`, and a set's
        `list()` copy is one step under the GIL."""
        for process in list(self.active):
            try:
                process.terminate()
            except OSError:
                pass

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
        out: dict = {"saddles": read_saddles(self.tree),
                     "guesses": len(self.guesses),
                     "scans": len(self.ran_scans), "notes": self.notes}
        if self.early_stopped is not None:
            out["early_stopped"] = self.early_stopped
        return out

    def _finish(self) -> None:
        if self.stop.is_set():
            # A child the stop raced with is stopped before the command can
            # leave it behind, and every ORCA job this run started is
            # stopped by its folder. The marker is what a later
            # `pot status` reads in place of the route's pid.
            write_route_stopped(self.tree)
            chain.stop_children()
            self._end_active()
            with self.started_lock:
                jobs = sorted(self.started_jobs)
            stop_jobs(self.arm, self.tree, self.env, jobs)


def _on_fine_grid(recorded: list[dict], c_rows: list[int],
                  c_cols: list[int]) -> list[dict]:
    """Map coarse-grid `(cr, cc)` guess coordinates and paths onto fine-grid
    indices `(c_rows[cr], c_cols[cc])`."""
    return [
        {**guess,
         "point": (c_rows[guess["point"][0]], c_cols[guess["point"][1]]),
         "path": [(c_rows[r], c_cols[c]) for r, c in guess["path"]]}
        for guess in recorded
    ]


def run_route(inputs: RouteInputs) -> dict:
    """Run the route's jobs for a folder that holds the step's plan: every
    planned scan, each guess's two OptTS stages, the gate, the merge and one
    IRC per distinct saddle, with both ends minimised. With `no_irc`, the
    route stops at the merge and records unverified saddles. Returns the
    saddles and the notes; a refused or failed job ends only its own guess."""
    return _RouteRun(inputs).run()


def _irc_end(folder: Path, side: str):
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

def _wait_orca_job(arm: Arm, tree: Path, env: dict, job: str,
                   should_stop: Callable[[], bool] | None) -> str | None:
    """Wait for a running route job, stopping it early and returning None if
    `should_stop` becomes True between polling chunks."""
    if should_stop is None:
        wait = chain.execute(
            arm, tree, env,
            chain.Wait(job, str(shared.STEP_TIMEOUT_S), interval=1))
        if wait is None or wait.returncode < 0 or wait.returncode == INTERRUPTED:
            return "stopped"
    else:
        deadline = time.monotonic() + shared.STEP_TIMEOUT_S
        wait = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            chunk = max(1, min(IRC_RETRY_POLL_S, int(math.ceil(remaining))))
            wait = chain.execute(
                arm, tree, env, chain.Wait(job, str(chunk), interval=1))
            if wait is None or wait.returncode < 0 or wait.returncode == INTERRUPTED:
                return "stopped"
            if wait.returncode != TIMEOUT:
                break
            if should_stop():
                chain.execute(arm, tree, env, chain.Stop(job))
                return None
    status = chain.View(chain.Reader(arm, tree)).status(str(job))
    if status == "finished":
        return None
    text = (wait.stdout + wait.stderr).strip()[-300:] if wait is not None else ""
    return f"failed: {text or status}"


def _run_orca_job(arm: Arm, tree: Path | str, env: dict, job: str | Path,  # noqa: C901, PLR0913
                  retry: bool = False,
                  on_start: Callable[[str], None] | None = None,
                  should_stop: Callable[[], bool] | None = None
                  ) -> tuple[str | None, bool]:
    """Start and wait for one route job through the arm's own `chemchi`.
    `(None, started)` when it finished, `(note, started)` when it was refused,
    failed or stopped. `started` is False when this call started nothing, so
    a resumed `pot ts` writes no timing row for a job it did not start. `retry`
    starts a job whose output ended badly again, keeping the old output: the
    route retries a failed IRC on the next `pot ts`."""
    job, tree = str(job), Path(tree)
    view = chain.View(chain.Reader(arm, tree))
    end = chain.job_end(view, job)
    if end.kind == "finished":
        return None, False
    if end.kind == "killed" and should_stop is not None and should_stop():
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
    return _wait_orca_job(arm, tree, env, job, should_stop), True


# --------------------------------------------------------------------------
# The TS tier
# --------------------------------------------------------------------------
def _route_needs_crest(plan: Plan | None) -> bool:
    """Whether a conformer search could still run under `plan`: a partner
    whose pool is its own CREST search and whose finished search the plan
    does not record. The plan's own pool sources decide, as the planning tier
    decided which searches exist; a folder with no plan runs the planning
    tier first."""
    if plan is None:
        return True
    pool = plan.pool or {}
    return any(isinstance(entry, dict) and entry.get("source") == "crest"
               and name not in (plan.crest or {})
               for name, entry in pool.items())


def _route_tier(options: PotStepRequest, document: Candidates | dict,
                plan: Plan) -> tuple:
    """The route's TS tier: every planned scan, each guess's two OptTS
    stages, the gate, the merge and one IRC per distinct saddle.
    A SIGTERM during the tier still writes `species.json` from what
    finished, then the command exits through the interrupt."""
    folder = Path(options.folder)
    binaries = route_binaries(options, crest=_route_needs_crest(plan))
    core_count = cores(options)
    notes: list = []
    interrupted = False
    arm = route_arm(options, binaries)
    env = arm.check_env(folder)
    try:
        result = run_route(RouteInputs(
            arm=arm, tree=folder, env=env, document=document,
            plan=plan, binaries=binaries, cores=core_count,
            no_irc=options.no_irc,
            no_early_stop=options.no_early_stop,
            irc=options.irc or "kick"))
        notes = result["notes"]
    except KeyboardInterrupt:
        interrupted = True
        notes = ["interrupted: the run was stopped"]
    if interrupted:
        # The summary is written; the interrupt still ends the command the
        # way it began, so a caller sees 130 and resumes next time.
        write_on_stop(lambda: ReactionFolder.open(folder, document)
                      .write_species())
        raise KeyboardInterrupt
    saddles = ReactionFolder.open(folder, document).write_species()
    saddles = [saddle.as_dict() for saddle in saddles]
    guesses = result["guesses"]
    scans = result["scans"]
    verified = sum(1 for saddle in saddles if saddle.get("verified"))
    lines = [f"ts: {len(saddles)} saddles \u00b7 {guesses} TS guesses "
             f"\u00b7 {scans} grids",
             f"verified: {verified} \u00b7 read the step with `chemchi pot status "
             f"{folder}`"]
    lines += [f"note: {note}" for note in notes]
    extra: dict = {"scans": scans, "guesses": guesses,
                   "saddles": saddles, "verified": verified, "notes": notes}
    if result.get("early_stopped") is not None:
        extra["early_stopped"] = result["early_stopped"]
    return lines, extra


_ENERGY_LINE_RE = re.compile(r"FINAL SINGLE POINT ENERGY\s+([-\d.]+)")


def _last_orca_energy(out: Path) -> float | None:
    """The last SCF energy in an ORCA output, or None."""
    try:
        text = out.read_text(errors="replace")
    except OSError:
        return None
    matches = _ENERGY_LINE_RE.findall(text)
    return float(matches[-1]) if matches else None


def _optts_collapsed(out: Path, floor_eh: float) -> bool:
    """Whether an OptTS started at or above `floor_eh` and dropped below it."""
    try:
        text = out.read_text(errors="replace")
    except OSError:
        return False
    matches = _ENERGY_LINE_RE.findall(text)
    if len(matches) < 2:
        return False
    return float(matches[0]) >= floor_eh > float(matches[-1])


def _clear_displaced_ends(irc: Path) -> None:
    """Remove displaced-mode endpoints so a fallback ORCA IRC minimises its own."""
    for side in ("F", "B"):
        for fname in (f"end{side}.xyz", f"min{side}.xtbopt.xyz"):
            (irc / fname).unlink(missing_ok=True)


def _displaced_geometries(folder: Path) -> dict[str, list] | None:
    """Forward and backward geometries displaced along the imaginary mode."""
    ts_atoms = read_xyz(folder / "full" / "ts.xyz")
    mode = _imaginary_mode(folder / "full" / "job.hess")
    if not ts_atoms or not mode or len(mode) != len(ts_atoms):
        return None
    max_disp = max(math.sqrt(dx * dx + dy * dy + dz * dz) for dx, dy, dz in mode)
    if max_disp <= 0:
        return None
    scale = IRC_DISPL_ANGSTROM / max_disp
    return {
        "F": [(el, x + scale * dx, y + scale * dy, z + scale * dz)
              for (el, x, y, z), (dx, dy, dz) in zip(ts_atoms, mode)],
        "B": [(el, x - scale * dx, y - scale * dy, z - scale * dz)
              for (el, x, y, z), (dx, dy, dz) in zip(ts_atoms, mode)],
    }


def _most_negative_mode_index(lines: list[str]) -> int | None:
    """Index of the most negative vibrational frequency in ORCA `job.hess`."""
    for idx, line in enumerate(lines):
        if line.strip() != "$vibrational_frequencies":
            continue
        count = int(lines[idx + 1].strip())
        freqs = [(int(parts[0]), float(parts[1]))
                 for parts in (lines[idx + 2 + k].split() for k in range(count))]
        if not freqs:
            return None
        mode_idx, min_freq = min(freqs, key=lambda pair: pair[1])
        return mode_idx if min_freq < 0 else None
    return None


def _read_normal_mode(lines: list[str],
                      mode_idx: int) -> list[tuple[float, float, float]] | None:
    """Cartesian eigenvector for `mode_idx` from `$normal_modes`."""
    for idx, line in enumerate(lines):
        if line.strip() != "$normal_modes":
            continue
        pos = idx + 1
        while pos < len(lines):
            stripped = lines[pos].strip()
            if stripped and not stripped.startswith("#"):
                break
            pos += 1
        nrows, _ = map(int, lines[pos].split())
        vec = [0.0] * nrows
        pos += 1
        while pos < len(lines):
            stripped = lines[pos].strip()
            if stripped.startswith("$"):
                break
            if not stripped or stripped.startswith("#"):
                pos += 1
                continue
            headers = [int(x) for x in stripped.split()]
            pos += 1
            if mode_idx in headers:
                col = headers.index(mode_idx)
                for row in range(nrows):
                    parts = lines[pos + row].split()
                    vec[int(parts[0])] = float(parts[1 + col])
            pos += nrows
        return [(vec[3 * a], vec[3 * a + 1], vec[3 * a + 2])
                for a in range(nrows // 3)]
    return None


def _imaginary_mode(hess: Path) -> list[tuple[float, float, float]] | None:
    """The eigenvector of the most negative frequency in ORCA's `job.hess`."""
    try:
        lines = hess.read_text(errors="replace").splitlines()
        mode_idx = _most_negative_mode_index(lines)
        if mode_idx is None:
            return None
        return _read_normal_mode(lines, mode_idx)
    except (OSError, IndexError, ValueError):
        return None


def _needs_plan(options: PotStepRequest, plan: Plan | None) -> bool:
    """Whether `pot ts` plans before it searches: the step holds no plan
    (none yet, or a re-propose of another Candidate set dropped it), or a
    flag that changes the plan was given."""
    return (plan is None
            or options.solvent is not None
            or options.starts is not None
            or options.ceiling is not None
            or bool(options.pool)
            or options.every_candidate
            or options.refresh_crest is not None
            or options.crest_floor is not None
            or options.crest_ok is not None)


def run_ts(options: PotStepRequest, document: Candidates | dict, path: Path) -> tuple:
    """The route's TS tier. It plans first when the folder holds no current
    plan or a flag changes the plan, and shows the planning tier's lines with
    the route's; a plan that stops (a conformer search that waits for consent
    refuses inside the planning tier) ends the call there."""
    folder = Path(options.folder)
    plan = exrecords.read_plan(folder)
    plan_lines: list = []
    plan_extra: dict = {}
    if _needs_plan(options, plan):
        plan_lines, plan_extra = run_plan(options, document, path)
        if plan_extra.get("stopped"):
            return plan_lines, plan_extra
        plan = exrecords.read_plan(folder)
    if plan is None:
        raise PotStepError("pot ts: the plan could not be written")
    lines, extra = _route_tier(options, document, plan)
    # A pot ts that plans carries the plan's notes and grids in its JSON.
    extra["notes"] = [*plan_extra.get("notes", []), *extra.get("notes", [])]
    for key in ("consent", "grids", "worst_case_points"):
        if key in plan_extra:
            extra[key] = plan_extra[key]
    return [*plan_lines, *lines], extra
