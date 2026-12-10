"""A Candidate's Coordinate grid: its drivers, the axes a start is driven
along, the product region and the bottleneck path that gives its TS guess.

The grid is pure arithmetic over a Candidate's changed bonds and the start it
is mapped onto: no xtb runs here, and no geometry is changed. A plan's grids
are planned here too: one per Candidate and start, and what a re-plan keeps.
"""
from __future__ import annotations

import hashlib
import heapq
import math
from typing import Callable

from . import bondset, pool
from . import graph as cgr
from .candidates import Candidates, as_candidates
from .pot_shared import set_signature
from .geometry import bond_limit
from .units import EH_TO_KJ_PER_MOL

# The measured step of the dioxirane O-insertion test: 0.15 A is the coarsest
# grid that still reached the saddle in a few OptTS cycles.
GRID_STEP = 0.15

# A 2D grid runs two-pass coarse-to-fine only when both axes exceed this
# point count; 1D grids and small 2D grids (<= 7x7) run uniform GRID_STEP
# directly so viable grids never spend more points than a uniform mesh.
COARSE_MIN_POINTS = 7

# How far past the covalent sum the approach axis ends. The bond rule's
# 1.2 x radii limit is inside this for most heavy pairs, so a driver counts as
# formed at its axis end whatever its elements are.
APPROACH_EXTRA = 0.3

# Double-approach grids (two heavy formed bonds) stop closer to the covalent
# sum so the scan crosses the concerted TS ridge instead of leaving guesses on
# the reactant slope.
DOUBLE_APPROACH_EXTRA = 0.1

# A guess starts OptTS up to the ceiling plus this margin. A relaxed grid's
# guess lies above the saddle OptTS reaches from it: on the H2O2 model system
# by 32, 36 and 51 kJ/mol (guesses 152, 172 and 213 against saddles 120, 136
# and 162), so a guess at the ceiling itself would hide saddles under it.
GUESS_MARGIN = 100.0

# A grid stops once a whole row lies above the guess cutoff (the ceiling plus
# GUESS_MARGIN) plus this margin. The test's grid estimate was 93 kJ/mol
# against a 94 kJ/mol saddle.
E_STOP_MARGIN = 50.0

# A 2D grid pre-screen checks three 1D paths (both boundary legs and the
# concerted diagonal) before filling interior rows. If the lowest peak across
# all three exceeds the ceiling plus this margin, the grid stops early.
PRESCREEN_MARGIN_KJ = 150.0

# A returned geometry counts as sitting on a driver's axis end when it is this
# close: a relaxed scan point can miss the value it was held at by a few
# hundredths of an Angstrom. The measured O-insertion run reached 1.744 A at
# an axis end of 1.72 A, and that point is the end of the approach.
GEOMETRY_TOLERANCE = 0.05

# The model-system gate run lost two of four reachable reactions to one failed
# attempt each: c39's TS-active failed and its full stage found another
# reaction, and c167's saddle failed the gate. Each grid therefore tries this
# many guesses, in turn, until a saddle passes.
GUESSES_PER_GRID = 3

# Maximum energy rise (kJ/mol) above both the step reference and the grid's
# starting point along a path to the product region for a scan with no saddle
# to qualify as barrierless.
BARRIERLESS_TOLERANCE_KJ = 5.0


def _is_hydrogen(element: str) -> bool:
    return element == "H"


def _distance(atoms, bond) -> float:
    first, second = bond
    return math.dist(atoms[first][1:], atoms[second][1:])


def _target(bond, kind: str, elements: list, hydrogen: bool,
            extra: float = APPROACH_EXTRA) -> float:
    """The length a driver moves to: a heavy formed bond ends past its
    covalent sum, a transferred H at its covalent sum, a broken bond at
    1.6 x its sum."""
    length = bondset.covalent_sum(elements[bond[0]], elements[bond[1]])
    if kind == cgr.BROKEN:
        return length * bondset.TARGET_BROKEN
    return length if hydrogen else length + extra


def _donor_end(pair, elements: list, h_acceptor: float) -> float:
    """Where a Transferred hydrogen's donor-H distance ends: at its broken
    target, and never past the start's H...acceptor distance (ADR 0067).
    Running it to the start's H...acceptor distance held donor-H plus
    H...acceptor fixed, which kept donor and acceptor apart; a proton
    transfer passes them close. An H-H donor (H2 adding across a centre) is
    driven by both of its hydrogens and stretches far at the saddle, so it
    keeps the start's H...acceptor distance."""
    if all(_is_hydrogen(elements[atom]) for atom in pair):
        return h_acceptor
    return min(h_acceptor, _target(pair, cgr.BROKEN, elements, False))


def _hydrogen_bonds(changes: list, atoms: list, kind: str) -> dict[int, int]:
    """Each hydrogen a set forms or breaks a bond from, mapped to its partner."""
    found = {}
    for change in changes:
        if change["kind"] != kind:
            continue
        first, second = change["bond"]
        for h, other in ((first, second), (second, first)):
            if _is_hydrogen(atoms[h][0]):
                found[h] = other
    return found


def _apply_double_approach_target(kept: list, elements: list) -> None:
    """Shorten both targets when a grid drives two heavy formed bonds."""
    if (len(kept) == 2 and all(driver["kind"] == cgr.FORMED
                               and not driver["hydrogen"]
                               for driver in kept)):
        for driver in kept:
            driver["target"] = round(
                _target(driver["bond"], driver["kind"], elements, False,
                        extra=DOUBLE_APPROACH_EXTRA), 9)
            driver["change"] = round(
                abs(driver["begin"] - driver["target"]), 9)


def classify(changes: list, atoms: list) -> dict:
    """A Candidate's Drivers and Consequences, from its changes and elements.

    A Transferred hydrogen is in both a broken and a formed bond; its formed
    bond is a Driver, and its donor bond is the Driver's `donor`: the axis
    lengthens it while the formed bond shortens, so it is not a Consequence.
    Every formed heavy-heavy bond is a Driver. Every other
    change is a Consequence. With no formed bond at all, the broken
    heavy-atom bonds with the largest change are the Drivers. With more than
    two Drivers, the heavy-atom ones are kept first, then those with the
    largest start-to-target change, and the rest become Consequences: a bond
    to a hydrogen relaxes along the grid, a heavy one would not."""
    elements = [atom[0] for atom in atoms]
    formed = _hydrogen_bonds(changes, atoms, cgr.FORMED)
    broken = _hydrogen_bonds(changes, atoms, cgr.BROKEN)
    transferred = sorted(set(formed) & set(broken))
    drivers: list[dict] = []
    used: set[tuple] = set()
    for h in transferred:
        bond = sorted([h, formed[h]])
        if tuple(bond) in used:
            # Two transferred hydrogens forming H-H name one bond.
            continue
        drivers.append({"bond": bond, "kind": cgr.FORMED, "hydrogen": True,
                        "donor": sorted([h, broken[h]])})
        used.add(tuple(bond))
    for change in changes:
        if change["kind"] != cgr.FORMED:
            continue
        bond = sorted(change["bond"])
        if tuple(bond) in used or any(_is_hydrogen(elements[atom])
                                      for atom in bond):
            continue
        drivers.append({"bond": bond, "kind": cgr.FORMED,
                        "hydrogen": False})
        used.add(tuple(bond))
    if not drivers:
        heavy = [change for change in changes
                 if change["kind"] == cgr.BROKEN
                 and not any(_is_hydrogen(elements[atom])
                             for atom in change["bond"])]
        ranked = sorted(heavy, key=lambda change: (
            abs(_distance(atoms, change["bond"])
                - _target(change["bond"], cgr.BROKEN, elements, False)),
            tuple(change["bond"])), reverse=True)
        for change in ranked[:2]:
            bond = sorted(change["bond"])
            drivers.append({"bond": bond, "kind": cgr.BROKEN,
                            "hydrogen": False})
            used.add(tuple(bond))
    for driver in drivers:
        driver["begin"] = round(_distance(atoms, driver["bond"]), 9)
        driver["target"] = round(_target(driver["bond"], driver["kind"],
                                         elements, driver["hydrogen"]), 9)
        driver["change"] = round(abs(driver["begin"] - driver["target"]), 9)
        if driver["hydrogen"]:
            pair = driver["donor"]
            driver["donor"] = {
                "atoms": pair, "begin": round(_distance(atoms, pair), 9),
                "end": round(_donor_end(pair, elements, driver["begin"]), 9)}
    drivers.sort(key=lambda driver: (driver["hydrogen"], -driver["change"],
                                     tuple(driver["bond"])))
    kept = drivers[:2]
    _apply_double_approach_target(kept, elements)
    kept.sort(key=lambda driver: (
        driver["hydrogen"],
        -driver["change"],
        tuple(driver["bond"])))
    driver_bonds: set[tuple] = {tuple(driver["bond"]) for driver in kept}
    driver_bonds.update(tuple(driver["donor"]["atoms"]) for driver in kept
                        if driver["hydrogen"])
    consequences = [change for change in changes
                    if tuple(sorted(change["bond"])) not in driver_bonds]
    return {"drivers": kept, "consequences": consequences}


def _points(begin: float, end: float) -> int:
    return max(1, int(round(abs(end - begin) / GRID_STEP)) + 1)


def _spaced(begin: float, end: float, points: int, index: int) -> float:
    if points == 1:
        return begin
    return begin + (end - begin) * index / (points - 1)


def axis_value(axis: dict, index: int) -> float:
    """One axis point: evenly spaced from the start to its end, so the last
    point is exactly the end. A one-point axis is the start distance."""
    return _spaced(axis["begin"], axis["end"], axis["points"], index)


def donor_value(axis: dict, index: int) -> float:
    """A hydrogen axis' donor-H distance at one point: it runs over the same
    points as the formed bond, from its start to the start's H-acceptor
    distance."""
    donor = axis["donor"]
    return _spaced(donor["begin"], donor["end"], axis["points"], index)


def axis_pairs(axis: dict) -> list:
    """The atom pairs an axis drives, the formed bond first: a hydrogen
    axis drives its donor bond with it."""
    pairs = [list(axis["atoms"])]
    if axis.get("donor"):
        pairs.append(list(axis["donor"]["atoms"]))
    return pairs


def axis_record(axis: dict) -> dict:
    """The axis as the step's plan and `grid.json` record it."""
    record = {key: axis[key] for key in
              ("atoms", "kind", "begin", "end", "points")}
    if axis.get("donor"):
        record["donor"] = {key: axis["donor"][key]
                           for key in ("atoms", "begin", "end")}
    return record


def axes_for(drivers: list) -> list:
    """The axes a grid drives, in the order its rows run: the heavy driver
    first when a Transferred hydrogen has one, else the larger change."""
    if not drivers:
        return []
    prepared = []
    for position, driver in enumerate(drivers):
        axis = {
            "atoms": list(driver["bond"]),
            "kind": "hydrogen" if driver["hydrogen"]
            else ("broken" if driver["kind"] == cgr.BROKEN else "approach"),
            "begin": driver["begin"],
            "end": driver["target"],
            "points": _points(driver["begin"], driver["target"]),
            "driver": position,
        }
        if driver["hydrogen"]:
            axis["donor"] = {key: driver["donor"][key]
                             for key in ("atoms", "begin", "end")}
        prepared.append(axis)
    return prepared


def _satisfied_value(axis: dict, value: float, elements: list,
                     tolerance: float) -> bool:
    if axis["kind"] == "broken":
        return value >= axis["end"] - tolerance
    if abs(value - axis["end"]) <= tolerance:
        return True
    first, second = axis["atoms"]
    return value <= bond_limit(elements[first], elements[second])


def satisfied_on(axis: dict, atoms: list, elements: list) -> bool:
    """Whether a driver is formed on the geometry xtb returned for a point:
    its measured distance is at the axis end or, for a formed bond, within
    the bond rule's limit. A broken driver is satisfied at its end."""
    first, second = axis["atoms"]
    return _satisfied_value(axis, _distance(atoms, (first, second)), elements,
                            GEOMETRY_TOLERANCE)


def _reached_end(axis: dict, atoms: list) -> bool:
    """Whether the geometry at an axis' last point came within one step of
    the axis end. xtb's constraint is soft, and a strained forming bond held
    at its end comes back short of it: the model-system gate run left C-O at
    about 1.79 A when held at 1.72 A, and a 0.05 A test emptied a third of its
    grids' product regions. One step still tells the end from the point
    before it, and refuses a scan that never got near its target."""
    value = _distance(atoms, tuple(axis["atoms"]))
    if axis["kind"] == "broken":
        return value >= axis["end"] - GRID_STEP
    return value <= axis["end"] + GRID_STEP


def product_region(axes: list, geometries: list, elements: list) -> list:
    """The grid points whose every driver is formed on the geometry xtb
    returned for that point: an axis is not satisfied by the value the plan
    asked for when the run came back somewhere else. At an axis' last point
    the geometry needs only to have come within one step of the end.
    `geometries[row][column]` is that point's frame, or None when it was not
    computed; rows follow the first axis and columns the second, or the only
    axis of a 1D grid."""
    if not axes or not geometries:
        return []
    found = []
    for row, frames in enumerate(geometries):
        for column, atoms in enumerate(frames):
            if atoms is None:
                continue
            indices = (row, column) if len(axes) > 1 else (column,)
            if all(satisfied_on(axis, atoms, elements)
                   or (index == axis["points"] - 1
                       and _reached_end(axis, atoms))
                   for axis, index in zip(axes, indices)):
                found.append((row, column))
    return found


def should_use_coarse(axes: list) -> bool:
    """Whether a grid qualifies for two-pass coarse-to-fine scanning: a 2D
    grid whose axes are both longer than `COARSE_MIN_POINTS`."""
    return len(axes) == 2 and all(axis["points"] > COARSE_MIN_POINTS for axis in axes)


def should_prescreen(axes: list) -> bool:
    """Whether a 2D grid has interior rows that a 1D boundary and diagonal
    pre-screen can skip before filling the full matrix."""
    return len(axes) == 2 and all(axis["points"] >= 3 for axis in axes)


def prescreen_exceeds(paths: list[list[float | None]],
                      above: Callable[[float], bool]) -> bool:
    """Whether every pre-screen 1D path has at least one computed point above
    the pre-screen threshold, meaning the lowest peak across all paths exceeds
    it. A path with no computed point or with every point within the threshold
    lets the grid proceed."""
    if not paths:
        return False
    return all(any(energy is not None and above(energy) for energy in path)
               for path in paths)


def coarse_indices(points: int) -> list[int]:
    """The 0-based fine-grid indices sampled in Pass 1 (every second point,
    always including the axis end)."""
    if points <= 2:
        return list(range(points))
    indices = list(range(0, points, 2))
    if indices[-1] != points - 1:
        indices.append(points - 1)
    return indices


def coarse_axis(axis: dict) -> dict:
    """A copy of `axis` with its point count reduced to the Pass 1 coarse mesh."""
    return {**axis, "points": len(coarse_indices(axis["points"]))}


def refinement_rows(coarse_rows: list[int], peak_coarse_rows: list[int],
                    total_rows: int) -> list[int]:
    """The fine outer-row indices in the ±1 coarse-cell (±0.30 A) band around
    each viable coarse peak."""
    needed: set[int] = set()
    last_c = len(coarse_rows) - 1
    for cr in peak_coarse_rows:
        if cr < 0 or cr > last_c:
            continue
        lo = coarse_rows[max(0, cr - 1)]
        hi = coarse_rows[min(last_c, cr + 1)]
        for row in range(max(0, lo), min(total_rows - 1, hi) + 1):
            needed.add(row)
    return sorted(needed)


def _neighbours(point: tuple, rows: int, columns: int):
    row, column = point
    for other in ((row - 1, column), (row + 1, column),
                  (row, column - 1), (row, column + 1)):
        if 0 <= other[0] < rows and 0 <= other[1] < columns:
            yield other


def _trace_path(parent: dict[tuple[int, int], tuple[int, int] | None],
                end: tuple[int, int]) -> list[tuple[int, int]]:
    path: list[tuple[int, int]] = []
    cur: tuple[int, int] | None = end
    while cur is not None:
        path.append(cur)
        cur = parent[cur]
    return list(reversed(path))


def bottleneck_between(energies: list, starts: set[tuple[int, int]],
                       targets: set[tuple[int, int]]) -> list | None:
    """The lowest-maximum path from any point in `starts` to any point in
    `targets` over the grid's 4-neighbour graph, or None when unreachable.
    None entries in `energies` count as infinite energy."""
    rows = len(energies)
    columns = len(energies[0]) if rows else 0
    if not rows or not columns or not starts or not targets:
        return None
    valid_starts = sorted(starts & _points_set(rows, columns))
    if not valid_starts:
        return None

    def energy(point: tuple[int, int]) -> float:
        value = energies[point[0]][point[1]]
        return math.inf if value is None else value

    best = [[math.inf] * columns for _ in range(rows)]
    parent: dict[tuple[int, int], tuple[int, int] | None] = {}
    queue: list[tuple[float, tuple[int, int]]] = []
    for start in valid_starts:
        val = energy(start)
        best[start[0]][start[1]] = val
        parent[start] = None
        heapq.heappush(queue, (val, start))
    while queue:
        found, point = heapq.heappop(queue)
        if found > best[point[0]][point[1]]:
            continue
        if point in targets:
            return _trace_path(parent, point)
        for other in _neighbours(point, rows, columns):
            candidate = max(found, energy(other))
            if candidate < best[other[0]][other[1]]:
                best[other[0]][other[1]] = candidate
                parent[other] = point
                heapq.heappush(queue, (candidate, other))
    return None


def _points_set(rows: int, columns: int) -> set:
    return {(row, column) for row in range(rows) for column in range(columns)}


def _blocked(energies: list, blocked: set) -> list:
    """The grid with each blocked point read as not computed."""
    return [[None if (row, column) in blocked else energy
             for column, energy in enumerate(values)]
            for row, values in enumerate(energies)]


def _extract_guesses(
        energies: list,
        endpoints: tuple[set[tuple[int, int]], set[tuple[int, int]]],
        row_indices: list[int] | None,
        above: Callable[[float], bool] | None,
        limit: int) -> list:
    """Iterative bottleneck-path TS guess extraction with 4-neighbour blocking."""
    starts, targets = endpoints
    rows = len(energies)
    columns = len(energies[0]) if rows else 0
    if not rows or not columns or not starts or not targets:
        return []
    found: list[dict] = []
    blocked: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for _attempt in range(limit):
        path = bottleneck_between(_blocked(energies, blocked), starts, targets)
        if path is None:
            break
        top = max(path, key=lambda pt: (
            math.inf if energies[pt[0]][pt[1]] is None
            else energies[pt[0]][pt[1]], path.index(pt)))
        mapped = top if row_indices is None else (row_indices[top[0]], top[1])
        if mapped == (0, 0) or mapped in seen:
            break
        seen.add(mapped)
        energy = energies[top[0]][top[1]]
        is_above = bool(above is not None and above(energy))
        found.append({
            "point": mapped,
            "path": (path if row_indices is None
                     else [(row_indices[r], c) for r, c in path]),
            "energy": energy,
            "above_ceiling": is_above,
        })
        if is_above:
            break
        blocked.add(top)
        blocked.update(_neighbours(top, rows, columns))
    return found


def guesses(energies: list, product: set, *,
            above: Callable[[float], bool] | None = None,
            limit: int = GUESSES_PER_GRID) -> list:
    """A grid's TS guesses, in the order its attempts try them.

    The first is the bottleneck path's highest point. Each later guess is the
    highest point of the path recomputed with every earlier guess and its
    4-neighbours blocked, so it crosses the ridge elsewhere. The list ends
    when no path is left, when the highest point is the start, or when a point
    repeats an earlier guess. `above` judges one guess's energy: a guess above
    it ends the list, since a blocked path's maximum is never lower."""
    return _extract_guesses(energies, ({(0, 0)}, product), None, above, limit)


def _barrierless_ceiling(
    start_e: float | None,
    reference_energy: float | None,
    tolerance_kj: float,
) -> float | None:
    if start_e is None or not math.isfinite(start_e):
        return None
    tol_eh = tolerance_kj / EH_TO_KJ_PER_MOL
    ceiling = start_e + tol_eh
    if reference_energy is not None and math.isfinite(reference_energy):
        ceiling = min(ceiling, reference_energy + tol_eh)
    return ceiling if start_e <= ceiling else None


def barrierless_endpoint(
    energies: list,
    product: set,
    reference_energy: float | None = None,
    tolerance_kj: float = BARRIERLESS_TOLERANCE_KJ,
) -> tuple[int, int] | None:
    """Lowest-energy non-start point in `product` reachable from `(0, 0)`
    along a 4-neighbour path whose every point stays at or below
    `min(energies[0][0], reference_energy) + tolerance_kj`, or None."""
    rows = len(energies)
    columns = len(energies[0]) if rows else 0
    if not rows or not columns or not product:
        return None
    ceiling = _barrierless_ceiling(energies[0][0], reference_energy,
                                   tolerance_kj)
    valid_targets = (product & _points_set(rows, columns)) - {(0, 0)}
    if ceiling is None or not valid_targets:
        return None
    visited: set[tuple[int, int]] = {(0, 0)}
    stack: list[tuple[int, int]] = [(0, 0)]
    best_pt: tuple[int, int] | None = None
    best_e = math.inf
    while stack:
        point = stack.pop()
        energy = energies[point[0]][point[1]]
        if point in valid_targets and energy < best_e:
            best_e = energy
            best_pt = point
        for other in _neighbours(point, rows, columns):
            other_e = energies[other[0]][other[1]]
            if (other not in visited and other_e is not None
                    and math.isfinite(other_e) and other_e <= ceiling):
                visited.add(other)
                stack.append(other)
    return best_pt


def _contiguous_runs(row_indices: list[int]) -> list[tuple[int, int]]:
    """Index spans `(start, end)` splitting sorted `row_indices` into
    contiguous fine-grid bands so paths never jump across uncomputed gaps."""
    if not row_indices:
        return []
    runs: list[tuple[int, int]] = []
    start = 0
    for idx in range(1, len(row_indices)):
        if row_indices[idx] != row_indices[idx - 1] + 1:
            runs.append((start, idx))
            start = idx
    runs.append((start, len(row_indices)))
    return runs


def _band_guesses(sub_matrix: list, sub_product: set,
                  band: tuple[list[int], int], *,
                  above: Callable[[float], bool] | None,
                  limit: int) -> list:
    """Extract fine-grid TS guesses from one contiguous refinement band."""
    row_indices, total_rows = band
    rows = len(sub_matrix)
    columns = len(sub_matrix[0]) if rows else 0
    if not rows or not columns:
        return []
    starts = ({(0, 0)} if row_indices[0] == 0
              else {(0, col) for col in range(columns)
                    if sub_matrix[0][col] is not None})
    targets = (set(sub_product) if sub_product
               else ({(rows - 1, col) for col in range(columns)
                      if sub_matrix[rows - 1][col] is not None}
                     if row_indices[-1] < total_rows - 1 else set()))
    return _extract_guesses(sub_matrix, (starts, targets), row_indices,
                            above, limit)


def refined_guesses(sub_matrix: list, sub_product: set,
                    band: tuple[list[int], int], *,
                    above: Callable[[float], bool] | None = None,
                    limit: int = GUESSES_PER_GRID) -> list:
    """Extract fine-grid TS guesses from Pass 2 ridge-refinement band(s)
    (`sub_matrix` corresponding to `band = (row_indices, total_rows)`),
    mapping each guess point and path back to full-grid `(row, column)`.
    Disjoint row bands are solved independently so paths never jump across
    uncomputed gaps."""
    row_indices, total_rows = band
    if not sub_matrix or not row_indices:
        return []
    runs = _contiguous_runs(row_indices)
    if len(runs) == 1:
        return _band_guesses(sub_matrix, sub_product, band,
                             above=above, limit=limit)
    combined: list[dict] = []
    for start, end in runs:
        run_matrix = sub_matrix[start:end]
        run_rows = row_indices[start:end]
        run_product = {(r - start, c) for r, c in sub_product
                       if start <= r < end}
        combined.extend(_band_guesses(
            run_matrix, run_product, (run_rows, total_rows),
            above=above, limit=limit))
    combined.sort(key=lambda g: (
        g["above_ceiling"],
        math.inf if g["energy"] is None else g["energy"]))
    return combined[:limit]


def grid_name(start: str, signature: str, drivers: list) -> str:
    """A grid's folder: its start's name, then a digest of the Candidate's set
    signature and the ordered drivers with their targets. A start belongs to
    one Candidate, so the name carries it; a one-molecule pool member can
    start two Candidates' grids, and the signature keeps them apart."""
    spec = (start, signature,
            tuple((tuple(driver["bond"]), driver["kind"],
                   round(driver["target"], 6)) for driver in drivers))
    digest = hashlib.sha1(repr(spec).encode("utf-8")).hexdigest()[:8]
    return f"{start}-g-{digest}"


# --------------------------------------------------------------------------
# A plan's Coordinate grids
# --------------------------------------------------------------------------
def _grid_key(grid: dict) -> tuple:
    # The name carries the Candidate's set signature: two Candidates with the
    # same start and Drivers own two grids.
    return (grid["start"], grid.get("name"),
            tuple((tuple(axis["atoms"]), round(float(axis["end"]), 6))
                  for axis in grid["axes"]),
            tuple(tuple(pair) for pair in grid["drivers"]))


def _grid_row(start: str, candidate: dict, pairs: list, kinds: list,
              geometry: tuple) -> dict | None:
    """One Candidate's grid from one start: the set's changes as atom pairs in
    the start's own numbering, classified into Drivers and Consequences. None
    when the set has no Driver."""
    changes = [{"bond": list(pair), "kind": kind}
               for pair, kind in zip(pairs, kinds, strict=True)]
    classes = classify(changes, list(geometry))
    drivers = classes["drivers"]
    if not drivers:
        return None
    return {
        "name": grid_name(start, set_signature(candidate["changes"]), drivers),
        "start": start,
        "answer": candidate["rank"],
        "drivers": [list(driver["bond"]) for driver in drivers],
        "axes": axes_for(drivers),
        "atoms": sorted({atom for pair in pairs for atom in pair}),
        "changes": changes,
        "consequences": [
            {"bond": list(change["bond"]), "kind": change["kind"]}
            for change in classes["consequences"]],
        "set": candidate["changes"],
    }


def plan_grids(document: Candidates | dict, sets: dict, poses: list,
               starts: int) -> tuple[list, list]:
    """A one-molecule plan's Coordinate grids, and the (rank, start) pairs
    whose coordinate is degenerate in both axes.

    Every kept Candidate's shortlisted pool members are its starts, a start
    named `p<member>`. The changed bonds are classified into Drivers and
    Consequences, and a grid is one Candidate's, from one start and its
    ordered Driver list: two Candidates that share a member each have their
    own grid. The `atoms` and `changes` are the Candidate's whole resolved
    set, so the TS-active OptTS and the gate read one Candidate's set."""
    document = as_candidates(document)
    sets = {rank: bondset.as_set(setdoc) for rank, setdoc in sets.items()}
    grids, no_grid = [], []
    for candidate in document.candidates:
        rank = candidate["rank"]
        setdoc = sets.get(rank)
        if setdoc is None:
            continue
        for member in pool.shortlist(setdoc, poses, starts):
            found = pool.resolve(setdoc, member.atoms)
            if found is None:
                continue
            pairs = [tuple(sorted(pair)) for pair in found.changes]
            start = pose_start(member.index)
            grid = _grid_row(start, candidate, pairs,
                             [change["kind"] for change in setdoc.changes],
                             member.atoms)
            if grid is None:
                continue
            if all(axis["points"] == 1 for axis in grid["axes"]):
                no_grid.append((rank, start))
                continue
            grids.append(grid)
    return grids, no_grid


def pose_start(index: int) -> str:
    """The name a one-molecule pool member's grid refers to it by."""
    return f"p{index}"


def plan_start_grids(document: Candidates | dict,
                     built: list) -> tuple[list, list]:
    """A two-partner plan's Coordinate grids, one for each Aligned EC, and
    the (rank, start) pairs whose coordinate is degenerate in both axes. A
    start belongs to one Candidate, so its grid is that Candidate's and is
    shared with no other."""
    document = as_candidates(document)
    by_rank = {candidate["rank"]: candidate for candidate in document.candidates}
    grids, no_grid = [], []
    for start in built:
        candidate = by_rank[start.answer]
        grid = _grid_row(start.name, candidate, start.pairs,
                         [change["kind"] for change in candidate["changes"]],
                         start.atoms)
        if grid is None:
            continue
        if all(axis["points"] == 1 for axis in grid["axes"]):
            no_grid.append((start.answer, start.name))
            continue
        grids.append(grid)
    return grids, no_grid


def worst_case_points(grids: list) -> int:
    """Every grid computed in full: the product of each grid's axis points."""
    return sum(
        math.prod(axis["points"] for axis in grid["axes"])
        for grid in grids)


def replanned_grids(old: list, new: list) -> tuple[list, int]:
    """The re-planned grids: `old`'s that the new plan still wants, kept as
    they are, then the `new` ones it does not hold; and how many of `new` are
    new. A planned grid the new plan does not want leaves it, finished or
    not. What a dropped grid already found stays in its own grid record."""
    wanted = {_grid_key(grid) for grid in new}
    held = {_grid_key(grid) for grid in old}
    kept = [grid for grid in old if _grid_key(grid) in wanted]
    fresh = [grid for grid in new if _grid_key(grid) not in held]
    return [*kept, *fresh], len(fresh)
