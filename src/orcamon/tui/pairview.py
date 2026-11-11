"""The pair view's layout, apart from the terminal.

`layout` places the two partners of a pair view: the first job at the origin,
the second along +x, each molecule turned rigidly about its own centroid so
its first pick faces the other, and the second shifted along x until the
nearest inter-molecule contact is `PAIR_GAP` angstrom. The rotation and the
shift are for display only: the input atom lists are not changed, and no
job's geometry is touched.

It imports no terminal or graphics library and no core module: the layout is
plain arithmetic on `(element, x, y, z)` tuples, so it is exercised with no
terminal and never reads a file.
"""
from __future__ import annotations

import math

# How far apart the two molecules' nearest atoms are drawn (angstrom): far
# enough that neither is drawn over the other, close enough to read as one
# proposed contact.
PAIR_GAP = 4.0


def _centroid(atoms) -> tuple[float, float, float]:
    """The unweighted centroid of `atoms`, whose coordinates are members 1-3
    of each `(element, x, y, z)` tuple."""
    count = len(atoms)
    return tuple(sum(atom[axis] for atom in atoms) / count for axis in (1, 2, 3))


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(vector) -> tuple[float, float, float] | None:
    length = math.sqrt(_dot(vector, vector))
    if length <= 1e-12:
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _rotation(direction, target):
    """A 3x3 rotation matrix taking `direction` onto `target`, as rows.

    The minimal rotation is used. A direction already on the target turns
    nothing; an exactly opposed direction turns pi about an axis
    perpendicular to it (z first, else y), which is one of the equally short
    answers and is chosen the same way every time.
    """
    u = _unit(direction)
    v = _unit(target)
    if u is None or v is None:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    cosine = max(-1.0, min(1.0, _dot(u, v)))
    if cosine >= 1.0 - 1e-12:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    if cosine <= -1.0 + 1e-12:
        axis = _unit(_cross(u, (0.0, 0.0, 1.0))) or _unit(_cross(u, (0.0, 1.0, 0.0)))
        angle = math.pi
    else:
        axis = _unit(_cross(u, v))
        angle = math.acos(cosine)
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    k = 1.0 - c
    return (
        (c + x * x * k, x * y * k - z * s, x * z * k + y * s),
        (y * x * k + z * s, c + y * y * k, y * z * k - x * s),
        (z * x * k - y * s, z * y * k + x * s, c + z * z * k),
    )


def _turn(atoms, pick, target):
    """`atoms` turned rigidly about their centroid so the atom at `pick`
    lies on the `target` axis from the centroid. A pick at the centroid, or
    an empty list, turns nothing."""
    if not atoms or pick is None:
        return list(atoms)
    centre = _centroid(atoms)
    chosen = atoms[pick]
    direction = (chosen[1] - centre[0], chosen[2] - centre[1],
                 chosen[3] - centre[2])
    if _unit(direction) is None:
        return list(atoms)
    matrix = _rotation(direction, target)
    turned = []
    for element, x, y, z in atoms:
        rel = (x - centre[0], y - centre[1], z - centre[2])
        turned.append((
            element,
            centre[0] + _dot(matrix[0], rel),
            centre[1] + _dot(matrix[1], rel),
            centre[2] + _dot(matrix[2], rel),
        ))
    return turned


def _nearest(first, second) -> float:
    """The smallest distance between any atom of `first` and any atom of
    `second`, or infinity when either is empty."""
    if not first or not second:
        return math.inf
    return min(math.dist(a[1:], b[1:]) for a in first for b in second)


def _shift_for_gap(first, second, gap: float) -> float:  # noqa: C901, PLR0912
    """The x shift that puts the molecules' nearest atoms `gap` apart.

    The second molecule moves along x by the returned amount. The search
    starts at no shift: if the molecules are too close it grows the shift
    until they are far enough apart, and if they are already too far it
    moves the second molecule back toward the first (the shift is negative);
    either way it bisects to the crossing. When no shift reaches the gap,
    which needs the two molecules to be more than `gap` apart in y and z
    alone, nothing is moved.
    """
    if not first or not second:
        return 0.0

    def distance(shift: float) -> float:
        return min(
            math.sqrt((a[1] - (b[1] + shift)) ** 2
                      + (a[2] - b[2]) ** 2 + (a[3] - b[3]) ** 2)
            for a in first for b in second)

    start = distance(0.0)
    if abs(start - gap) < 1e-12:
        return 0.0
    if start < gap:
        low, high = 0.0, 1.0
        for _ in range(60):
            if distance(high) >= gap:
                break
            high *= 2.0
        else:
            return 0.0
    else:
        low, high = -1.0, 0.0
        for _ in range(60):
            if distance(low) <= gap:
                break
            low *= 2.0
        else:
            return 0.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if distance(middle) < gap:
            low = middle
        else:
            high = middle
        if high - low < 1e-12:
            break
    return (low + high) / 2.0


def _shift_on_axis(first, second, gap: float) -> float:  # noqa: C901, PLR0912
    """The non-negative x shift, applied to `second`, that puts the nearest
    inter-molecule pair `gap` apart. `second`'s centroid starts at the
    first's, so the shift is also how far it moves onto the first's +x
    side."""
    if not first or not second:
        return 0.0

    def distance(shift: float) -> float:
        return min(math.dist(a[1:], (b[1] + shift, b[2], b[3]))
                   for a in first for b in second)

    if distance(0.0) <= gap:
        low, high = 0.0, 1.0
        for _ in range(60):
            if distance(high) >= gap:
                break
            high *= 2.0
        else:
            return 0.0
        for _ in range(200):
            middle = (low + high) / 2.0
            if distance(middle) < gap:
                low = middle
            else:
                high = middle
            if high - low < 1e-12:
                break
        return (low + high) / 2.0
    # The centroids together leave the molecules more than `gap` apart (a
    # large molecule about a hollow centre, say): search forward for the
    # first shift that brings the atoms `gap` apart or closer.
    low, high = 0.0, 0.5
    for _ in range(400):
        if distance(high) <= gap:
            break
        low, high = high, high + 0.5
    else:
        # No move along +x ever brings them `gap` apart (a small molecule on
        # the axis of a ring whose opening faces x): draw `second` wholly
        # beyond `first` on +x, `gap` past its last atom, never inside it.
        return max(a[1] for a in first) - min(b[1] for b in second) + gap
    for _ in range(200):
        middle = (low + high) / 2.0
        if distance(middle) > gap:
            low = middle
        else:
            high = middle
        if high - low < 1e-12:
            break
    return (low + high) / 2.0


def _place_on_axis(first, second, gap: float):
    """`second` placed on the +x axis through `first`'s centroid: the two
    centroids share y and z, the nearest inter-molecule pair is `gap` apart,
    and `second` is moved along +x, never backwards."""
    centre = _centroid(first)
    other = _centroid(second)
    placed = [(element, x - other[0] + centre[0], y - other[1] + centre[1],
               z - other[2] + centre[2])
              for element, x, y, z in second]
    shift = _shift_on_axis(first, placed, gap)
    return [(element, x + shift, y, z) for element, x, y, z in placed]


def layout(first_atoms, first_pick=None, second_atoms=(), second_pick=None,
           gap: float = PAIR_GAP):
    """The two molecules as the pair view draws them: `(first, second)`, each
    a new list of `(element, x, y, z)` tuples.

    The first is left where it is apart from its turn; the second is turned
    and then placed on the +x axis through the first's centroid -- the two
    centroids share y and z, the second's on the first's +x side -- until the
    nearest atoms of the two are `gap` apart. So the molecules sit side by
    side whatever frame their coordinates came in. That placement is skipped
    only when neither molecule has a pick and a move along x alone already
    leaves them `gap` apart on the +x side; then only that move is made, and
    the second's y and z are untouched.

    `first_pick` and `second_pick` are the index of each molecule's first
    pick -- the order the person gave them, not the lowest number -- or None
    when that molecule has no pick, which turns it not at all. A pick at its
    molecule's centroid is not turned either. The inputs are never changed.
    """
    first = _turn(list(first_atoms), first_pick, (1.0, 0.0, 0.0))
    second = _turn(list(second_atoms), second_pick, (-1.0, 0.0, 0.0))
    if not first or not second:
        return first, second
    if first_pick is None and second_pick is None:
        shift = _shift_for_gap(first, second, gap)
        shifted = [(element, x + shift, y, z) for element, x, y, z in second]
        centre, other = _centroid(first), _centroid(shifted)
        if abs(_nearest(first, shifted) - gap) < 1e-6 \
                and other[0] > centre[0]:
            return first, shifted
    return first, _place_on_axis(first, second, gap)
