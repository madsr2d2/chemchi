"""Molecule-drawing facts: which atoms are bonded, what colour an element is,
how big its ball is, how the balls are lit, where the camera points, and what
one view of a molecule is.

This is the drawing vocabulary the geometry renderer (`shared/geometry_text.py`)
and the `snapshot` command share. Pure Python, so the renderer needs no third
party package for any of it: the camera, the colours, the radii, the lighting
terms and the `View` live here, and `screen_positions` is the projection every
click and every drawing goes through.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
import re
from dataclasses import dataclass
from pathlib import Path

# Jmol/CPK colours, so a structure drawn here reads the same as in a real
# viewer. Carbon is mid grey rather than a viewer's near-black: on the fixed
# dark background a shaded sphere needs its own tone to read through, and the
# renderer reads it from here (ADR-0038).
ELEMENT_COLORS = {
    "H": "#FFFFFF", "C": "#909090", "N": "#3050F8", "O": "#FF0D0D",
    "F": "#90E050", "P": "#FF8000", "S": "#FFFF30", "Cl": "#1FF01F",
    "Br": "#A62929", "I": "#940094", "B": "#FFB5B5", "Si": "#F0C8A0",
    "Na": "#AB5CF2", "K": "#8F40D4", "Mg": "#8AFF00", "Ca": "#3DFF00",
    "Fe": "#E06633", "Cu": "#C88033", "Zn": "#7D80B0",
}
DEFAULT_ELEMENT_COLOR = "#c060c0"

# Covalent radii in angstrom, Cordero et al., Dalton Trans. 2008, 2832; Mn,
# Fe and Co are the low-spin values. Two atoms are bonded under D2 when their
# distance is below BOND_TOLERANCE times the sum of their radii (two hydrogens:
# below H_H_BOND), and an element missing from the table takes part in no bond.
COVALENT_RADII: dict[str, float] = {
    "H": 0.31, "He": 0.28, "Li": 1.28, "Be": 0.96, "B": 0.84, "C": 0.76, "N": 0.71,
    "O": 0.66, "F": 0.57, "Ne": 0.58, "Na": 1.66, "Mg": 1.41, "Al": 1.21, "Si": 1.11,
    "P": 1.07, "S": 1.05, "Cl": 1.02, "Ar": 1.06, "K": 2.03, "Ca": 1.76, "Sc": 1.70,
    "Ti": 1.60, "V": 1.53, "Cr": 1.39, "Mn": 1.39, "Fe": 1.32, "Co": 1.26, "Ni": 1.24,
    "Cu": 1.32, "Zn": 1.22, "Ga": 1.22, "Ge": 1.20, "As": 1.19, "Se": 1.20, "Br": 1.20,
    "Kr": 1.16, "Rb": 2.20, "Sr": 1.95, "Y": 1.90, "Zr": 1.75, "Nb": 1.64, "Mo": 1.54,
    "Tc": 1.47, "Ru": 1.46, "Rh": 1.42, "Pd": 1.39, "Ag": 1.45, "Cd": 1.44, "In": 1.42,
    "Sn": 1.39, "Sb": 1.39, "Te": 1.38, "I": 1.39, "Xe": 1.40, "Cs": 2.44, "Ba": 2.15,
    "La": 2.07, "Ce": 2.04, "Pr": 2.03, "Nd": 2.01, "Pm": 1.99, "Sm": 1.98, "Eu": 1.98,
    "Gd": 1.96, "Tb": 1.94, "Dy": 1.92, "Ho": 1.92, "Er": 1.89, "Tm": 1.90, "Yb": 1.87,
    "Lu": 1.87, "Hf": 1.75, "Ta": 1.70, "W": 1.62, "Re": 1.51, "Os": 1.44, "Ir": 1.41,
    "Pt": 1.36, "Au": 1.36, "Hg": 1.32, "Tl": 1.45, "Pb": 1.46, "Bi": 1.48, "Po": 1.40,
    "At": 1.50, "Rn": 1.50,
}
BOND_TOLERANCE = 1.2  # a bond is under this multiple of the radii sum
H_H_BOND = 1.0  # angstrom: two hydrogens are bonded under this distance (ADR 0058)

# Atomic numbers, H (1) to Rn (86) in periodic-table order: `check` sums these
# to count a whole system's electrons against its multiplicity (D6).
ATOMIC_NUMBERS = {
    "H": 1, "He": 2, "Li": 3, "Be": 4, "B": 5, "C": 6, "N": 7, "O": 8, "F": 9, "Ne": 10,
    "Na": 11, "Mg": 12, "Al": 13, "Si": 14, "P": 15, "S": 16, "Cl": 17, "Ar": 18,
    "K": 19, "Ca": 20, "Sc": 21, "Ti": 22, "V": 23, "Cr": 24, "Mn": 25, "Fe": 26,
    "Co": 27, "Ni": 28, "Cu": 29, "Zn": 30, "Ga": 31, "Ge": 32, "As": 33, "Se": 34,
    "Br": 35, "Kr": 36, "Rb": 37, "Sr": 38, "Y": 39, "Zr": 40, "Nb": 41, "Mo": 42,
    "Tc": 43, "Ru": 44, "Rh": 45, "Pd": 46, "Ag": 47, "Cd": 48, "In": 49, "Sn": 50,
    "Sb": 51, "Te": 52, "I": 53, "Xe": 54, "Cs": 55, "Ba": 56, "La": 57, "Ce": 58,
    "Pr": 59, "Nd": 60, "Pm": 61, "Sm": 62, "Eu": 63, "Gd": 64, "Tb": 65, "Dy": 66,
    "Ho": 67, "Er": 68, "Tm": 69, "Yb": 70, "Lu": 71, "Hf": 72, "Ta": 73, "W": 74,
    "Re": 75, "Os": 76, "Ir": 77, "Pt": 78, "Au": 79, "Hg": 80, "Tl": 81, "Pb": 82,
    "Bi": 83, "Po": 84, "At": 85, "Rn": 86,
}

# Standard atomic weights (g/mol), H (1) to Rn (86) in the same order as
# `ATOMIC_NUMBERS`: ORCA prints a normal mode's vector with the mass weighting
# 1/sqrt(m) folded in, so `displace` divides it back out before scaling.
ATOMIC_MASSES = {
    "H": 1.008, "He": 4.0026, "Li": 6.94, "Be": 9.0122, "B": 10.81, "C": 12.011,
    "N": 14.007, "O": 15.999, "F": 18.998, "Ne": 20.180, "Na": 22.990, "Mg": 24.305,
    "Al": 26.982, "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45, "Ar": 39.948,
    "K": 39.098, "Ca": 40.078, "Sc": 44.956, "Ti": 47.867, "V": 50.942, "Cr": 51.996,
    "Mn": 54.938, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38,
    "Ga": 69.723, "Ge": 72.630, "As": 74.922, "Se": 78.971, "Br": 79.904, "Kr": 83.798,
    "Rb": 85.468, "Sr": 87.62, "Y": 88.906, "Zr": 91.224, "Nb": 92.906, "Mo": 95.95,
    "Tc": 98.0, "Ru": 101.07, "Rh": 102.91, "Pd": 106.42, "Ag": 107.87, "Cd": 112.41,
    "In": 114.82, "Sn": 118.71, "Sb": 121.76, "Te": 127.60, "I": 126.90, "Xe": 131.29,
    "Cs": 132.91, "Ba": 137.33, "La": 138.91, "Ce": 140.12, "Pr": 140.91, "Nd": 144.24,
    "Pm": 145.0, "Sm": 150.36, "Eu": 151.96, "Gd": 157.25, "Tb": 158.93, "Dy": 162.50,
    "Ho": 164.93, "Er": 167.26, "Tm": 168.93, "Yb": 173.05, "Lu": 174.97, "Hf": 178.49,
    "Ta": 180.95, "W": 183.84, "Re": 186.21, "Os": 190.23, "Ir": 192.22, "Pt": 195.08,
    "Au": 196.97, "Hg": 200.59, "Tl": 204.38, "Pb": 207.2, "Bi": 208.98, "Po": 209.0,
    "At": 210.0, "Rn": 222.0,
}

# Bondi van der Waals radii (angstrom), the vdW and CPK scale.
VDW_RADII = {
    "H": 1.10, "C": 1.70, "N": 1.55, "O": 1.52, "F": 1.47, "P": 1.80,
    "S": 1.80, "Cl": 1.75, "Br": 1.85, "I": 1.98, "B": 1.92, "Si": 2.10,
    "Na": 2.27, "K": 2.75, "Mg": 1.73, "Ca": 2.31, "Fe": 2.00, "Cu": 1.40,
    "Zn": 1.39,
}
DEFAULT_VDW_RADIUS = 1.70

# The geometry pane's shared visual facts: one assignment each, read by the
# text renderer (`shared/geometry_text.py`) and by `orcamon snapshot`, so the pane
# and a saved structure cannot drift into different colours, radii or fog.
BALL_SCALE = 0.28                     # ball radius = BALL_SCALE * vdW radius
BALL_BOND_RGB = (184, 184, 184)       # CPK bonds: light grey
LABEL_RGB = (255, 255, 255)
SELECTION_RGB = (0, 229, 255)
SELECTION_RING_SCALE = 1.4            # a pick's ring, as a multiple of the ball radius
GROUP_RGB = (230, 60, 230)
GROUP_TINT = 0.55
ENV_DESATURATE = 0.5                  # mix environment colours halfway to grey
FOG = 0.6                             # how far the farthest dot fades to the view's background
HOST_FOG = 0.85                       # how far the farthest host dot fades to the view's background
HOST_FOG_POWER = 2.0                  # the host fade grows as t**2, so the near host stays bright
SEE_THROUGH_ALPHA = 0.3               # the host layer's opacity when see-through ghosts it
DISTANCE_RGB = (255, 224, 102)        # the label `--distances` draws on a QM-QM bond
WIREFRAME_ATOM_RADIUS = 0.12          # the ball an unbonded wireframe atom keeps
MIN_CONTRAST_LUMA = 120               # BT.601 luma an element needs on a light surface
CONTRAST_OVERRIDES = {"H": (112, 112, 112), "C": (56, 56, 56)}  # §D12, the existing ones


def _normalize(vector):
    """`vector` scaled to unit length; the zero vector is returned as it is."""
    length = math.sqrt(sum(component * component for component in vector))
    return tuple(component / length for component in vector) if length else vector


# The one light the pane's balls are lit by, in camera space (screen x to the
# right, y up, z toward the viewer): a key light from the upper left and
# slightly in front, the shading terms the renderer applies per dot, and the
# viewer the specular highlight reflects toward. One home, so a ball cannot be
# lit two ways in the pane and in a snapshot.
LIGHT = _normalize((-0.4, 0.55, 0.73))
AMBIENT = 0.28
DIFFUSE = 0.72
SPECULAR = 0.45
SHININESS = 40.0
VIEWER = (0.0, 0.0, 1.0)
HALF_VECTOR = _normalize(tuple(light + viewer for light, viewer in zip(LIGHT, VIEWER)))

# VMD's names, the terms the person works in: CPK, vdW (spheres at the
# van der Waals radius) and wireframe (ADR-0038).
REPRESENTATIONS = ("cpk", "vdw", "wireframe")
REPRESENTATION_NAMES = {"cpk": "CPK", "vdw": "vdW", "wireframe": "wireframe"}

# D5: a selection holds 1-4 distinct atoms; 2 measure a distance, 3 an angle
# and 4 a dihedral. The number is ORCA's 0-based atom number, the one the
# pane labels, `geom` prints in line order and ORCA's own `%geom` takes.
MAX_PICKED = 4

# D8: a click picks the atom whose projected centre is nearest the clicked
# cell's centre within this many cell widths. The vertical distance counts
# double, because a cell is twice as tall as it is wide.
PICK_RADIUS_CELLS = 1.5


@dataclass
class View:
    """One view description, the geometry renderer's and `orcamon snapshot`'s
    only input besides the atoms.

    Kept as plain fields (no methods) so both describe a view the same way,
    and so a new option is added in one place.
    """

    elev: float = 20.0
    azim: float = -60.0
    zoom: float = 1.0
    pan: tuple[float, float, float] = (0.0, 0.0, 0.0)
    representation: str = "cpk"
    fog: bool = True
    show_labels: bool = True
    show_distances: bool = False
    show_hydrogens: bool = True
    see_through: bool = False
    # ORCA's numbers of the atoms the person picked; ringed and labelled
    # whatever the other options say (D7).
    selected: tuple = ()
    # D13: the person's group, an unordered set of ORCA's 0-based numbers.
    # The renderer draws it tinted; unlike the picks it is never ringed.
    group: frozenset = frozenset()
    # D8: the pane's background as (r, g, b), the theme's `surface`; the
    # renderer paints and fogs toward it and darkens its element greys on a
    # light one.
    background: tuple = (30, 30, 30)
    # The number an atom is labelled with, keyed by its index in the atom
    # list, or None to label each atom with that index as every single job
    # does. The pair view draws two jobs' atoms in one list and numbers each
    # atom in its own job, so its map is what keeps the two numberings apart.
    atom_labels: dict | None = None


def luma(rgb: tuple) -> float:
    """The ITU-R BT.601 luma `0.299 r + 0.587 g + 0.114 b` of an `(r, g, b)`
    colour, the measure the contrast rule and the light-surface test use."""
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def is_light(background: tuple) -> bool:
    """Whether a pane background is a light surface: its BT.601 luma is
    above 128 (the midpoint of the range). The renderer asks this, so a
    theme never changes which palette is in use by accident."""
    return luma(background) > 128.0


def element_color(element: str, background: tuple=(30, 30, 30)) -> tuple[int, int, int]:
    """The colour the pane draws `element` in on `background` (D12), as an
    `(r, g, b)` triple.

    On a dark surface it is the Jmol/CPK colour, unchanged. On a light one H
    and C keep their existing overrides and every other element is mixed
    toward black until its BT.601 luma differs from the surface by at least
    `MIN_CONTRAST_LUMA`, or left alone when it already does. One function so
    the pane and a snapshot can never draw an element in two colours."""
    colour = ELEMENT_COLORS.get(element, DEFAULT_ELEMENT_COLOR)
    rgb = (int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16))
    if not is_light(background):
        return rgb
    if element in CONTRAST_OVERRIDES:
        return CONTRAST_OVERRIDES[element]
    background_luma = luma(background)
    if abs(background_luma - luma(rgb)) >= MIN_CONTRAST_LUMA:
        return rgb
    factor = max(0.0, (background_luma - MIN_CONTRAST_LUMA - 1.0) / max(luma(rgb), 1e-9))
    red, green, blue = (int(round(channel * factor)) for channel in rgb)
    return red, green, blue


def atom_radius(element: str, representation: str, bonded: bool = False):
    """An atom's drawn radius in angstrom (D1), or None when the
    representation draws no ball for it. CPK is `BALL_SCALE` x the vdW
    radius, vdW the full radius, and wireframe no ball for a bonded atom --
    only `WIREFRAME_ATOM_RADIUS` for an unbonded one (D2). The pane projects
    it into dot space, so one rule sizes it."""
    if representation == "wireframe":
        return None if bonded else WIREFRAME_ATOM_RADIUS
    if representation == "vdw":
        return VDW_RADII.get(element, DEFAULT_VDW_RADIUS)
    return BALL_SCALE * VDW_RADII.get(element, DEFAULT_VDW_RADIUS)


def camera_forward(elev_deg: float, azim_deg: float) -> tuple[float, float, float]:
    """The unit vector from the molecule's centre TO the eye, for
    `(elev, azim)` in degrees (matplotlib's `view_init` convention):
    `f = (cos e cos a, cos e sin a, sin e)` for elevation e, azimuth a.
    A larger `p . f` is nearer the viewer."""
    elev, azim = math.radians(elev_deg), math.radians(azim_deg)
    return (math.cos(elev) * math.cos(azim), math.cos(elev) * math.sin(azim), math.sin(elev))


def camera_basis(elev_deg: float, azim_deg: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Screen-space (right, up) unit vectors for matplotlib's
    `view_init(elev_deg, azim_deg)`.

    `right = (-sin a, cos a, 0)` and `up = cross(forward, right)`, so
    `cross(right, up) == forward`: the screen's right-handed normal points AT
    the viewer. This returned `cross(forward, z_hat)`, which is `-right`,
    until 2026-09-30 -- and the text renderer uses it as screen +x, so text
    mode drew the molecule's mirror image. The six-pair check in
    `test_parser.test_the_view_is_not_mirrored` pins the sign.

    `right` is NOT `normalize(cross(z_hat, forward))`, though it equals it
    for |elev| < 90. That cross product is `cos(e) * (-sin a, cos a, 0)`, so
    normalising it flips the sign the moment the elevation passes a pole --
    and the elevation keys run through 360 degrees, so holding one tumbled the
    molecule smoothly to 89 degrees and then snapped it upside down at 91. It
    also vanished AT the pole, where the old fallback `(1, 0, 0)` was a jump
    of its own for every azimuth but -90. The un-normalised direction is
    continuous everywhere, and is already a unit vector perpendicular to
    `forward`. `test_the_camera_tumbles_over_the_pole` holds it.

    Panning applies a step along these at the moment a pan key is pressed,
    then stores the result as a fixed WORLD-space offset (see
    `RotatableGeometryImage._pan_by`) -- exactly like translating a camera
    before turning it, so a later rotation swings the view around the
    panned-to point rather than re-deriving "screen right" from the new angle
    and drifting the pan with it."""
    forward = camera_forward(elev_deg, azim_deg)
    azim = math.radians(azim_deg)
    right = (-math.sin(azim), math.cos(azim), 0.0)
    up = cross(forward, right)
    return right, up


def cross(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    """The cross product `a x b` of two 3-vectors: right-handed, so
    `cross((1, 0, 0), (0, 1, 0))` is `(0, 0, 1)`."""
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def bond_limit(one: str, other: str) -> float:
    """The longest distance the one bond rule (D2) reads as a bond between
    these two elements: `BOND_TOLERANCE * (r_one + r_other)`, except for two
    hydrogens, which are bonded under `H_H_BOND` (ADR 0058). Both elements
    must be in `COVALENT_RADII`."""
    if one == "H" and other == "H":
        return H_H_BOND
    return BOND_TOLERANCE * (COVALENT_RADII[one] + COVALENT_RADII[other])


def _bond_cell(atoms: list) -> float:
    """The grid cell `bonds` bins `atoms` into: the longest limit any pair of
    them can have, so a bonded pair is never more than one cell apart. That is
    twice `BOND_TOLERANCE` times the largest radius present, and at least
    `H_H_BOND` when two hydrogens are present, since a hydrogen-only geometry
    has a radii limit (0.744 Å) below the H-H one. 0.0 when no atom can bond."""
    radii = [COVALENT_RADII[atom[0]] for atom in atoms if atom[0] in COVALENT_RADII]
    if not radii:
        return 0.0
    cell = 2.0 * BOND_TOLERANCE * max(radii)
    if sum(1 for atom in atoms if atom[0] == "H") >= 2:
        cell = max(cell, H_H_BOND)
    return cell


def _cells_around(grid: dict[tuple[int, int, int], list[int]],
                  key: tuple[int, int, int]) -> list[int]:
    """The atoms in the cell `key` and the 26 cells around it."""
    cx, cy, cz = key
    near: list[int] = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                near.extend(grid.get((cx + dx, cy + dy, cz + dz), ()))
    return near


def bonds(atoms: list) -> list[tuple[int, int]]:
    """The one bond rule (D2, ADR 0058): i and j are bonded when they are
    closer than `bond_limit` of their elements, which is `BOND_TOLERANCE *
    (r_i + r_j)` with `r` the element's Cordero covalent radius
    (`COVALENT_RADII`), except that two hydrogens are bonded under `H_H_BOND`
    (1.0 Å) instead of 0.744 Å. An element missing from the table takes part
    in no bond; every cutoff is strict.

    The pane, `snapshot`, selection, edits, `connectivity`, `check` and
    exploration all call this, so what is drawn as bonded is exactly what every
    walk and edit sees. The search bins the atoms into a grid of cells sized by
    the longest bond the geometry can make (`_bond_cell`) and looks in the 27
    neighbouring cells, so it is linear in the atom count for a bounded density
    rather than quadratic (300 atoms is ~2,000 distance checks, not 45,000).
    Returns `(i, j)` pairs with `i < j`, sorted."""
    cell = _bond_cell(atoms)
    if not cell:
        return []
    grid: dict[tuple[int, int, int], list[int]] = {}
    for i, (element, x, y, z) in enumerate(atoms):
        if element not in COVALENT_RADII:
            continue
        grid.setdefault((math.floor(x / cell), math.floor(y / cell), math.floor(z / cell)), []).append(i)
    found = []
    for key, members in grid.items():
        near = _cells_around(grid, key)
        for i in members:
            element_i, xi, yi, zi = atoms[i]
            for j in near:
                if j <= i:
                    continue
                element_j, xj, yj, zj = atoms[j]
                limit = bond_limit(element_i, element_j)
                if (xi - xj) ** 2 + (yi - yj) ** 2 + (zi - zj) ** 2 < limit * limit:
                    found.append((i, j))
    return sorted(found)


def principal_axes(coords: list) -> list[tuple[tuple[float, float, float], float]]:  # noqa: C901
    """(unit axis, variance) for the three principal axes of `coords`
    (unweighted), largest variance first.

    A 3x3 symmetric eigenproblem, solved by cyclic Jacobi rotations: the core
    may not import numpy. The covariance matrix is `A`, the rotations are
    accumulated into `V`, and the eigenvectors are V's COLUMNS. Each sweep
    visits the three off-diagonal pairs in turn and zeroes each with
    `theta = 0.5 * atan2(2 A[p][q], A[q][q] - A[p][p])`, applied as
    `A <- J^T A J` and `V <- V J`. `test_principal_axes_face_a_plane_on`
    checks `A v = lambda v` for the result, which pins the sign convention."""
    n = len(coords)
    if n == 0:
        return []
    mean = [sum(p[i] for p in coords) / n for i in range(3)]
    a = [[0.0, 0.0, 0.0] for _ in range(3)]
    for p in coords:
        d = (p[0] - mean[0], p[1] - mean[1], p[2] - mean[2])
        for i in range(3):
            for j in range(3):
                a[i][j] += d[i] * d[j] / n
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _sweep in range(50):
        if abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2]) < 1e-12:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(a[p][q]) < 1e-12:
                continue
            theta = 0.5 * math.atan2(2 * a[p][q], a[q][q] - a[p][p])
            c, s = math.cos(theta), math.sin(theta)
            for k in range(3):
                if k != p and k != q:
                    akp, akq = a[k][p], a[k][q]
                    a[k][p] = a[p][k] = c * akp - s * akq
                    a[k][q] = a[q][k] = s * akp + c * akq
            app, aqq, apq = a[p][p], a[q][q], a[p][q]
            a[p][p] = c * c * app - 2 * s * c * apq + s * s * aqq
            a[q][q] = s * s * app + 2 * s * c * apq + c * c * aqq
            a[p][q] = a[q][p] = 0.0
            for k in range(3):
                vkp, vkq = v[k][p], v[k][q]
                v[k][p] = c * vkp - s * vkq
                v[k][q] = s * vkp + c * vkq
    axes = [((v[0][i], v[1][i], v[2][i]), a[i][i]) for i in range(3)]
    axes.sort(key=lambda axis: axis[1], reverse=True)
    return axes


def view_along(axis: Sequence[float]) -> tuple[float, float]:
    """(elev, azim) in degrees for an eye on +axis:
    `elev = degrees(asin(z))`, `azim = degrees(atan2(y, x))` -- the inverse
    of `camera_forward`."""
    x, y, z = axis
    return (math.degrees(math.asin(max(-1.0, min(1.0, z)))), math.degrees(math.atan2(y, x)))


def check_in_range(indices: list | tuple | set | frozenset[int],
                   n: int) -> None:
    """Refuse an atom number the geometry does not have, naming the first
    one outside `0 <= i < n`. An empty geometry gets its own message rather
    than the nonsense range `0--1`."""
    if n == 0:
        raise ValueError("there is no geometry to pick atoms from")
    for i in indices:
        if not 0 <= i < n:
            raise ValueError(f"atom {i} is out of range: the geometry has {n} atoms (0-{n - 1})")


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    """The dot product `a . b` of two 3-vectors."""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _angle_degrees(p0, p1, p2) -> float:
    """The angle at `p1`, in degrees. The clamp keeps rounding from pushing
    the cosine outside `acos`'s domain."""
    u = (p0[0] - p1[0], p0[1] - p1[1], p0[2] - p1[2])
    v = (p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2])
    cos = dot(u, v) / (math.sqrt(dot(u, u)) * math.sqrt(dot(v, v)))
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def dihedral_degrees(p0: Sequence[float], p1: Sequence[float], p2: Sequence[float], p3: Sequence[float]) -> float:
    """The IUPAC torsion (D6), in degrees and in (-180, 180]: positive when,
    looking from `p1` to `p2`, the `p0` end must turn clockwise to eclipse
    the `p3` end. `x` and `y` are the standard signed pair, `y` scaled by the
    middle bond's length so a short b2 cannot fake a large torsion."""
    b1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
    b2 = (p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2])
    b3 = (p3[0] - p2[0], p3[1] - p2[1], p3[2] - p2[2])
    x = dot(cross(b1, b2), cross(b2, b3))
    y = math.sqrt(dot(b2, b2)) * dot(b1, cross(b2, b3))
    return math.degrees(math.atan2(y, x))


def measure(atoms: list | tuple,
            indices: list | tuple | set | frozenset[int]) -> tuple[str, float]:
    """The distance (2 atoms, angstrom), angle (3 atoms) or dihedral (4 atoms,
    degrees) between ORCA's 0-based atom numbers -- the numbers the
    pane labels.

    A dihedral is signed by the IUPAC rule (D6); see `dihedral_degrees`.
    A count outside 2-4, an atom the geometry does not have and two names for
    one atom are ValueError, never a quietly wrong number."""
    if not 2 <= len(indices) <= 4:
        raise ValueError(f"measure takes 2 to 4 atoms, got {len(indices)}")
    check_in_range(indices, len(atoms))
    if len(set(indices)) != len(indices):
        raise ValueError("an atom is named twice")
    points = [atoms[i][1:] for i in indices]
    if len(indices) == 2:
        dx = points[0][0] - points[1][0]
        dy = points[0][1] - points[1][1]
        dz = points[0][2] - points[1][2]
        return "distance", math.sqrt(dx * dx + dy * dy + dz * dz)
    if len(indices) == 3:
        return "angle", _angle_degrees(*points)
    return "dihedral", dihedral_degrees(*points)


def measurement_text(kind: str,
                     indices: list | tuple | set | frozenset[int],
                     value: float) -> str:
    """`distance 0-1: 0.960 Å` or `angle 1-0-2: 104.5°`, the one form the
    pane title and `orcamon measure` share (D6)."""
    text = f"{kind} {'-'.join(str(i) for i in indices)}: "
    return text + (f"{value:.3f} Å" if kind == "distance" else f"{value:.1f}°")


def describe_measurement(atoms: list, indices: list) -> str:
    """The one line a title can carry for a selection: one atom is its
    element, 2-4 are measured, and anything the geometry cannot hold is empty
    so the caller shows nothing rather than something wrong."""
    if not indices or any(not 0 <= i < len(atoms) for i in indices):
        return ""
    if len(indices) == 1:
        return f"atom {indices[0]} {atoms[indices[0]][0]}"
    kind, value = measure(atoms, indices)
    return measurement_text(kind, indices, value)


def displacements(a_atoms: list, b_atoms: list) -> list:
    """Per-atom Cartesian displacement between two equal-length geometries,
    largest first and ties by atom number: `(atom, element, angstrom)` for
    each atom, atom the ORCA 0-based number the pane labels.

    No alignment is done: the displacement is the plain distance between the
    two positions. `ValueError` when the counts differ, never a silent atom
    mapping."""
    if len(a_atoms) != len(b_atoms):
        raise ValueError(f"{len(a_atoms)} atoms and {len(b_atoms)} atoms cannot be compared")
    rows = [(i, b[0], math.dist(a[1:4], b[1:4]))
            for i, (a, b) in enumerate(zip(a_atoms, b_atoms))]
    rows.sort(key=lambda row: (-row[2], row[0]))
    return rows


def rmsd(a_atoms: list, b_atoms: list) -> float:
    """Root-mean-square Cartesian displacement (angstrom) between two
    equal-length geometries, with no alignment: the root-mean-square of the
    per-atom displacements `displacements` returns. `ValueError` on a count
    mismatch; 0.0 for two empty geometries."""
    per_atom = displacements(a_atoms, b_atoms)
    if not per_atom:
        return 0.0
    return math.sqrt(sum(d * d for _, _, d in per_atom) / len(per_atom))


def parse_atom_list(text: str, n: int) -> tuple[int, ...]:
    """The atom numbers in `text`, split on spaces and commas; `()` for an
    empty entry, which is how a selection is cleared.

    `n` is the geometry's atom count for the in-range check (None skips it).
    More than MAX_PICKED, a repeated number and anything that is not an
    integer are ValueError with the words the prompt shows."""
    tokens = [token for token in re.split(r"[\s,]+", text.strip()) if token]
    if not tokens:
        return ()
    indices = []
    for token in tokens:
        try:
            indices.append(int(token))
        except ValueError:
            raise ValueError(f"not an atom number: {token!r}") from None
    if len(indices) > MAX_PICKED:
        raise ValueError(f"at most {MAX_PICKED} atoms: 2 measure a distance, 3 an angle, 4 a dihedral")
    if len(set(indices)) != len(indices):
        raise ValueError("an atom is named twice")
    if n is not None:
        check_in_range(indices, n)
    return tuple(indices)


def screen_positions(atoms: list, view: View, frame: tuple[int, int],
                     dot_aspect: float = 1.0) -> list[tuple[float, float, float]]:
    """Every atom's screen `(x, y, depth)` in `frame` dots, in pure Python:
    the one projection the renderer draws with, so a click is picked against
    the picture the pane shows.

    The framing sphere is centred on `mean + pan` with radius the farthest
    atom; vdW adds each atom's own radius to that extent; a larger depth is
    nearer the viewer.

    `dot_aspect` is the pane's dot width / dot height (D13), so `frame` is its
    dot frame and `y` is stretched to keep the picture's true shape when a
    terminal cell is not exactly 2:1. The default 1.0 draws a square dot
    grid, which is also the framing the drawing falls back to."""
    if not atoms:
        return []
    n = len(atoms)
    mean = (sum(a[1] for a in atoms) / n, sum(a[2] for a in atoms) / n,
            sum(a[3] for a in atoms) / n)
    radius = max(math.dist((a[1], a[2], a[3]), mean) for a in atoms)
    if view.representation == "vdw":
        pad = max(math.dist((a[1], a[2], a[3]), mean)
                  + VDW_RADII.get(a[0], DEFAULT_VDW_RADIUS) for a in atoms) - radius
    else:
        pad = 0.5
    center = (mean[0] + view.pan[0], mean[1] + view.pan[1], mean[2] + view.pan[2])
    right, up = camera_basis(view.elev, view.azim)
    forward = camera_forward(view.elev, view.azim)
    span = (radius + pad) / view.zoom
    width, height = frame
    scale = min(width, height / dot_aspect) / (2 * span) if span > 0 else 1.0
    positions = []
    for _el, x, y, z in atoms:
        p = (x - center[0], y - center[1], z - center[2])
        positions.append((width / 2 + dot(p, right) * scale,
                          height / 2 - dot(p, up) * scale * dot_aspect,
                          dot(p, forward)))
    return positions


def pick_atom(atoms: list, view: View, frame: tuple[int, int],  # noqa: PLR0913
              cells: tuple[int, int], click: tuple[int, int],
              dot_aspect: float = 1.0) -> int | None:
    """The atom under a click in a pane, as ORCA's 0-based number (D8), or
    None: no atoms, a size with no cells or dots in it, or nothing within
    PICK_RADIUS_CELLS.

    `click` is the cell the person clicked, `frame` the pane's dot frame
    (`screen_positions`) and `cells` its width and height in cells. Ties on
    distance go to the atom nearest the viewer. A hidden hydrogen cannot be
    clicked: the pane does not draw it.

    `dot_aspect` is the pane's dot width / dot height (D13), the same
    aspect the drawing used. A cell then stands `2 / dot_aspect` times as
    tall as it is wide rather than exactly twice, so the nearest centre is
    measured on the picture the pane actually draws."""
    width, height = frame
    cols, rows = cells
    if not atoms or width <= 0 or height <= 0 or cols <= 0 or rows <= 0:
        return None
    px, py = click[0] + 0.5, click[1] + 0.5
    row_factor = 2.0 / dot_aspect
    best: tuple[tuple[float, float], int] | None = None
    for i, (sx, sy, depth) in enumerate(screen_positions(atoms, view, frame, dot_aspect)):
        if atoms[i][0] == "H" and not view.show_hydrogens:
            continue
        d = math.hypot(sx / width * cols - px, row_factor * (sy / height * rows - py))
        if d <= PICK_RADIUS_CELLS and (best is None or (d, -depth) < best[0]):
            best = ((d, -depth), i)
    return best[1] if best is not None else None


def toggle_selection(selection: tuple, atom: int) -> tuple:
    """The selection after clicking `atom` (D8): a picked atom is dropped;
    otherwise it is added, and a fifth atom drops the oldest."""
    if atom in selection:
        return tuple(a for a in selection if a != atom)
    if len(selection) >= MAX_PICKED:
        return selection[1:] + (atom,)
    return selection + (atom,)


@dataclass
class FileGeometry:
    """A geometry read from a FILE rather than printed in the log, and where
    from. It stands in for a GeometryPoint wherever the pane and `geom` take
    one, with no cycle and no energy, so nothing presents it as a printed
    optimization step: `source` is what the pane title and the XYZ comment
    say it is."""

    atoms: list
    source: str
    scan_step: None = None
    cycle: int = 0
    energy: None = None
    energy_label: None = None
    key: None = None


# The structure-file suffixes a job is written from (`new`) and a geometry is
# read from (`compare`): one rule, so the two commands cannot drift.
STRUCTURE_SUFFIXES = (".xyz", ".mol", ".sdf")


def structure_suffix(path: Path) -> str | None:
    """The structure-file suffix `path` carries, lowercased, or None when it
    is not one of `STRUCTURE_SUFFIXES`."""
    suffix = Path(path).suffix.lower()
    return suffix if suffix in STRUCTURE_SUFFIXES else None


def read_xyz(path: Path | str) -> list | None:
    """The first frame of an XYZ file as (element, x, y, z) tuples, or None
    when the file is missing or is not XYZ. Tolerant of what ORCA writes:
    an element may carry a suffix (`C1`, `H:`), and a trajectory's later
    frames are ignored."""
    try:
        with open(path, errors="replace") as f:
            n = int(f.readline().split()[0])
            f.readline()
            atoms = []
            for _ in range(n):
                parts = f.readline().split()
                element = "".join(ch for ch in parts[0] if ch.isalpha())
                atoms.append((element.capitalize(), float(parts[1]), float(parts[2]), float(parts[3])))
    except (OSError, ValueError, IndexError):
        return None
    return atoms or None


def read_molfile(path: Path) -> list | None:
    """The first record of a V2000 molfile as (element, x, y, z) tuples, or
    None when the file cannot be read or does not parse. The counts line's
    first three columns are the atom count; each atom line's fixed columns
    hold x, y and z and then the element. A V3000 counts line is not read
    (D9): its atoms are not in the V2000 columns this parses."""
    try:
        with open(path, errors="replace") as f:
            f.readline()
            f.readline()
            f.readline()
            counts = f.readline()
            if "V3000" in counts:
                return None
            n = int(counts[0:3])
            atoms = []
            for _ in range(n):
                line = f.readline()
                atoms.append((line[31:34].strip(), float(line[0:10]),
                              float(line[10:20]), float(line[20:30])))
    except (OSError, ValueError, IndexError):
        return None
    return atoms or None


def read_structure(path: Path) -> list | None:
    """The atoms of a structure file, read the way `orcamon new` reads its
    FILE: an `.xyz`'s first frame, or a V2000 `.mol`/`.sdf`'s first record.
    None when the suffix is not a structure file's, or the file is missing,
    unreadable or holds no atoms."""
    suffix = structure_suffix(path)
    if suffix is None:
        return None
    return read_xyz(path) if suffix == ".xyz" else read_molfile(path)


def xyz_atom_count(path: Path) -> int | None:
    """The atom count an XYZ file announces, without reading its atoms: a
    137-atom trajectory's count costs one line. None when the file is missing
    or unreadable, or its first line is not a count of at least one atom."""
    try:
        with open(path, errors="replace") as f:
            n = int(f.readline().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return n if n >= 1 else None


def read_xyz_frames(path: Path | str) -> list[tuple[str, list]]:
    """Every COMPLETE frame of an XYZ trajectory as (comment, atoms), atoms
    as `read_xyz` makes them.

    ORCA rewrites a trajectory file while the job runs, so its last frame is
    regularly half-written: the walk stops at the first frame without every
    atom line after it and drops it. A blank line between frames is skipped;
    a line where an atom count belongs that is not one ends the walk. A
    missing file gives []."""
    try:
        with open(path, errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    frames = []
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        try:
            n = int(lines[i].split()[0])
        except (ValueError, IndexError):
            break
        if n < 0 or i + 2 + n > len(lines):
            break
        try:
            atoms = []
            for j in range(i + 2, i + 2 + n):
                parts = lines[j].split()
                element = "".join(ch for ch in parts[0] if ch.isalpha())
                atoms.append((element.capitalize(), float(parts[1]), float(parts[2]), float(parts[3])))
        except (ValueError, IndexError):
            break
        frames.append((lines[i + 1], atoms))
        i += 2 + n
    return frames
