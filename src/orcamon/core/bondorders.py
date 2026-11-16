"""Bond orders as ORCA and xtb printed them, and what they say about the
distance rule.

ORCA prints Mayer bond orders for some geometries -- often only the first
optimization cycle -- and for a multilayer job it numbers the block over the
QM subsystem: the QM atoms in ascending order first, then the link atoms
(D8). A `GeometryPoint` keeps the block exactly as printed; `for_point` maps
it onto the geometry being shown. A point that holds the whole system maps
local `k < len(qm)` to `sorted(qm)[k]` and drops pairs touching a link atom,
and only the QM atoms are covered; a point that holds the subsystem keeps the
printed numbers and covers every atom.

An xtb run's Wiberg orders come from its `<namespace>.wbo` file, or `wbo` when
its command line named no namespace -- the namespace xtb was given with
`--namespace`, never the job's stem -- and belong only to the run's optimized
geometry, the file geometry the log named (D9). CREST's `wbo` is not read.

Where the distance rule (`geometry.bonds`) and the orders disagree (D10): a
pair bonded by distance with an order under `WEAK_BELOW` is **weak**, and a
pair the distance rule does not bond with an order of at least `PARTIAL_FROM`
is **partial** -- often a forming or breaking bond. A pair the block omits
counts as order 0.0 when both atoms are covered, because ORCA prints only
orders above 0.1.
"""
from __future__ import annotations


import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .geometry import FileGeometry
from .parser import GeometryPoint, Program

if TYPE_CHECKING:
    from .job import Job

# D10: below this a distance-rule bond is weak, at least this an omitted
# distance-rule bond is partial.
WEAK_BELOW = 0.5
PARTIAL_FROM = 0.2


SOLID = "solid"
DASHED = "dashed"


def lines(value: float) -> tuple[str, ...]:
    """How an order is drawn (D15), as the lines the pane needs: one solid
    line for a pair the block does not cover (`None`); a dashed line under
    `WEAK_BELOW` -- which includes a covered pair the block omits, order
    0.0; one solid line up to 1.4; one solid and one dashed for an aromatic
    order; two solid lines up to 2.5; three from 2.5 up. The renderer places
    the extra lines 2.5 dots apart; this module decides which lines an order
    means, not how they are placed."""
    if value is None:
        return (SOLID,)
    if value < WEAK_BELOW:
        return (DASHED,)
    if value < 1.4:
        return (SOLID,)
    if value < 1.6:
        return (SOLID, DASHED)
    if value < 2.5:
        return (SOLID, SOLID)
    return (SOLID, SOLID, SOLID)


@dataclass(frozen=True)
class BondOrders:
    """One geometry's bond orders, mapped into the geometry's own numbering.

    `source` is the rule that printed them ("Mayer" for ORCA, "Wiberg" for
    xtb), `orders` is `{(i, j): order}` with `i < j`, and `covered` is the set
    of atoms the block speaks for: every atom of the point, or only the QM
    atoms when the printed block is numbered over a multilayer job's
    subsystem (D8). A pair the block omits is order 0.0 between covered atoms
    (D10)."""

    source: str
    orders: dict
    covered: frozenset


def read_wbo(path: Path, n: int) -> dict | None:
    """xtb's Wiberg orders from its `wbo` file (D9).

    The file is lines of three tokens `i j order`, 1-based; the result is
    `{(min(i, j) - 1, max(i, j) - 1): order}`. None when the file is missing
    or unreadable, a line does not parse, or an index is outside `1..n` --
    the file belongs to another geometry."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    orders = {}
    for line in text.splitlines():
        tokens = line.split()
        if len(tokens) != 3:
            return None
        try:
            i, j, value = int(tokens[0]), int(tokens[1]), float(tokens[2])
        except ValueError:
            return None
        if not (1 <= i <= n and 1 <= j <= n):
            return None
        orders[(min(i, j) - 1, max(i, j) - 1)] = value
    return orders


def for_point(job: Job, point: GeometryPoint | FileGeometry) -> BondOrders | None:
    """The bond orders that belong to `point`, in the point's own numbering,
    or None when the point has none (D8, D9).

    ORCA: `point.bond_orders` is the printed block. When the state names no
    QM layer, or the point holds exactly the subsystem the block was numbered
    over (`len(point.atoms) == len(qm) + link_atoms`), the numbers are the
    point's own; otherwise the point holds the whole system, local `k`
    becomes `sorted(qm)[k]`, pairs touching a link atom are dropped, and only
    the QM atoms are covered. Pairs with an index outside the point are
    dropped in either case.

    xtb: only for the run's own result geometry -- `point` is
    `job.file_geometry` and the state's `result_geometry_file` names its
    source -- read from `<namespace>.wbo`, or `wbo` when the run has no
    namespace. The namespace is the one xtb's own command line gave
    (`XtbState.xtb.namespace`), not the job's stem (D9)."""
    raw = getattr(point, "bond_orders", None)
    if raw is not None:
        qm = job.state.orca.qm_atom_indices
        n = len(point.atoms)
        if qm is None or n == len(qm) + job.state.orca.link_atoms:
            orders = dict(raw)
            covered = frozenset(range(n))
        else:
            local = sorted(qm)
            orders = {
                (min(local[a], local[b]), max(local[a], local[b])): value
                for (a, b), value in raw.items()
                if a < len(local) and b < len(local)
            }
            covered = frozenset(qm)
        orders = {pair: value for pair, value in orders.items()
                  if pair[0] < n and pair[1] < n}
        return BondOrders("Mayer", orders, covered)
    fallback = job.file_geometry
    if (job.state.program == Program.XTB and fallback is not None
            and point is fallback
            and job.state.result_geometry_file == fallback.source):
        namespace = getattr(job.state.xtb, "namespace", None)
        wbo = read_wbo(job.state.path / (f"{namespace}.wbo" if namespace else "wbo"),
                       len(point.atoms))
        if wbo is None:
            return None
        return BondOrders("Wiberg", wbo, frozenset(range(len(point.atoms))))
    return None


def order(bo: BondOrders | None, i: int, j: int) -> float | None:
    """`bo`'s order for the pair `i`, `j`, or None when either atom is not
    covered. A covered pair the block omits is 0.0 (D10)."""
    if bo is None or i not in bo.covered or j not in bo.covered:
        return None
    return bo.orders.get((min(i, j), max(i, j)), 0.0)


def disagreements(atoms: list, pairs: list, bo: BondOrders) -> list[tuple]:
    """The pairs the distance rule and `bo` read differently, as
    `(i, j, distance, order, kind)`, sorted by `(i, j)` (D10).

    `kind` is "weak" for a distance-rule bond (`pairs`) with both atoms
    covered and an order under `WEAK_BELOW`, and "partial" for an order of at
    least `PARTIAL_FROM` on a pair `pairs` does not bond. A pair the block
    omits is 0.0, so a distance-rule bond with no printed order is weak."""
    found: dict[tuple[int, int], tuple[str, float]] = {}
    for i, j in pairs:
        value = order(bo, i, j)
        if value is not None and value < WEAK_BELOW:
            found[(i, j)] = ("weak", value)
    bonded = set(pairs)
    for (i, j), value in bo.orders.items():
        if (i, j) not in bonded and value >= PARTIAL_FROM:
            found[(i, j)] = ("partial", value)
    return [(i, j, math.dist(atoms[i][1:], atoms[j][1:]), value, kind)
            for (i, j), (kind, value) in sorted(found.items())]
