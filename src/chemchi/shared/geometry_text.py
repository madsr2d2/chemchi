"""The molecule as text: depth-ordered shaded spheres and braille bonds.

This is the geometry pane: ordinary cell updates -- braille dots in step-8
truecolour on truecolour terminals (and fixed 16-255 colours on 256-colour
terminals, never theme-dependent ANSI 0-15) -- so it rotates as fast as the
link carries text, in tmux, screen, mosh, a plain xterm, or an ssh session
through anything that strips escapes.

Same camera as `core.geometry` describes (`camera_basis`), the same bond
rule, the same radii, colours, contrast rule, light and shading
terms (`core.geometry`) and the same framing sphere, so the pane and a
`snapshot` of the same view show the same bonds, the same way up, in the
same place and lit the same. Orthographic, framed on the circumscribed
sphere, so no rotation pushes an atom out of the pane.

Each cell is a 2x4 grid of braille dots. A dot carries a depth, diffuse
colour and specular weight, and a nearer dot replaces a farther
one, so an atom's filled sphere hides what lies behind it; with see-through
on, the environment layer is a second buffer composited under the QM one,
ghosted toward whatever lies behind it. Every atom is a filled ball --
shaded continuously with Blinn-Phong diffuse and specular lighting, subtle
Fresnel silhouette rim darkening, and depth-edge ambient
occlusion where a nearer atom overlaps a farther one -- however small it is
drawn: an atom under a dot across is that one dot, never a glyph, so the
pane draws no character that is not a label. In CPK, QM-QM bonds of every
order (single, double, triple, aromatic and dashed) render as watertight
shaded half-coloured cylinders when wide enough on screen, and crisp
Bresenham lines otherwise (including wireframe and environment sticks). The
dot buffer is `render_dots`' `Frame`: `render` only turns it into cells, and
the pane's click reads the same buffer's owner map.

A cell is one character and so one colour, which eight dots cannot always
agree on. `_resolve_cells` settles it: all inked dots in the cell stay lit so
overlapping spheres never carve black holes out of atoms behind them, and the
atom that owns the most inked dots in the cell (nearest depth breaking ties)
supplies the cell's colour. The cell's colour blends the winning owner's dots'
diffuse mean with a peak-weighted specular highlight so tight highlights stay
crisp on small CPK spheres; in truecolour mode channels quantise to step-8
(32,768 tones; step-16 during active motion) so adjacent cells share colour
runs on the wire, and in 256-colour mode a hue-preserving multiplicative 2x2
Bayer dither snaps into fixed indices 16-255. Keeping single-colour
foreground-only cells avoids expensive two-colour background escape churn on
contested overlap cells.

NumPy backs the 2D dot and cell buffers (already present via RDKit) so sphere
blitting, depth-edge ambient occlusion, see-through compositing and cell
resolution run as vectorised array operations instead of per-dot Python loops.
"""
from __future__ import annotations

import functools
import math

import numpy as np
from rich.color import Color, ColorType
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from ..core.bondorders import DASHED, SOLID, lines as order_lines, order as order_value
# The lighting terms and every colour are the shared drawing facts
# (`core.geometry`): sphere shading reads LIGHT, AMBIENT, DIFFUSE, SPECULAR,
# SHININESS and HALF_VECTOR from there, and labels/picks use the shared
# constants directly.
from ..core.geometry import (
    AMBIENT, BALL_BOND_RGB, BALL_SCALE, DEFAULT_VDW_RADIUS, DIFFUSE, DISTANCE_RGB,
    ENV_DESATURATE,
    GROUP_RGB, GROUP_TINT, HALF_VECTOR, LABEL_RGB,
    LIGHT, REPRESENTATIONS, SEE_THROUGH_ALPHA, SELECTION_RGB, SELECTION_RING_SCALE,
    SHININESS, SPECULAR, VDW_RADII, View, atom_radius, bonds, camera_basis,
    camera_forward, dot, element_color,
)

PICK_RING_MIN_DOTS = 2.5  # a pick's ring never shrinks below this

# Braille: each cell is a 2x4 dot grid, indexed by ((dx & 1) << 2) | (dy & 3).
_BRAILLE_BITS = (0x01, 0x02, 0x04, 0x40, 0x08, 0x10, 0x20, 0x80)
_BRAILLE_TILE = np.array(
    [[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]], dtype=np.uint8,
)
_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)
_BAYER_2X2 = np.array([[-0.375, 0.125], [0.375, -0.125]], dtype=np.float64)
_STYLES: dict[tuple[str, str, bool], Style] = {}
_STYLE_BY_RGB: dict[tuple, Style] = {}
_STYLE_WITH_BG: dict[tuple, Style] = {}

# Shading parameters tuned for crisp braille readability across CPK and vdW.
_HEMI_FILL = 0.08
_RIM_THRESHOLD = 0.35
_RIM_MIN = 0.72
_SPEC_BOOST = 1.25
_SPEC_CAP = 0.72
_SPEC_SHININESS_SCALE = 0.55
_BOND_MIX = 0.22
_BOND_RADIUS_ANG = 0.11
_BOND_WEAK_RADIUS_ANG = 0.085
_BOND_DOUBLE_RADIUS_ANG = 0.068
_BOND_TRIPLE_RADIUS_ANG = 0.055
_BOND_DOUBLE_SEP_ANG = 0.115
_BOND_TRIPLE_SEP_ANG = 0.165
_BOND_MIN_CYL_DOTS = 0.75
_BOND_MIN_MULTI_DOTS = 0.58
_BOND_MULTI_GAP_HALF = 0.85
_BOND_DASH_PERIOD_ANG = 0.28
_BOND_DASH_MIN_DOTS = 3.2
_BOND_DASH_DUTY = 0.5
_AO_STRENGTH = 0.42
_AO_THRESH_FRAC = 0.06
_AO_FULL_FRAC = 0.25

# What drew a dot: an atom's ring, the fill inside it, or a bond stick.
_RING, _FILL, _STICK = 1, 2, 3


def _nearest_cube_level(value: int) -> int:
    if value < 48:
        return 0
    if value < 115:
        return 1
    if value < 155:
        return 2
    if value < 195:
        return 3
    if value < 235:
        return 4
    return 5


def _quant240(rgb: tuple[int, int, int]) -> tuple[int, tuple[int, int, int]]:
    """Nearest entry in fixed 256-colour indices 16..255 (6x6x6 cube + 24-step
    greyscale). Standard ANSI indices 0..15 are excluded because terminal
    themes remap them to arbitrary colours."""
    r, g, b = rgb
    ri = _nearest_cube_level(r)
    gi = _nearest_cube_level(g)
    bi = _nearest_cube_level(b)
    cr, cg, cb = _CUBE_LEVELS[ri], _CUBE_LEVELS[gi], _CUBE_LEVELS[bi]
    cube_d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
    cube_idx = 16 + 36 * ri + 6 * gi + bi

    avg = (r + g + b) / 3.0
    gk = max(0, min(23, int(round((avg - 8.0) / 10.0))))
    gv = 8 + 10 * gk
    grey_d = (r - gv) ** 2 + (g - gv) ** 2 + (b - gv) ** 2
    grey_idx = 232 + gk

    if grey_d < cube_d:
        return grey_idx, (gv, gv, gv)
    return cube_idx, (cr, cg, cb)


def _clamp_rgb(colour) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(round(colour[0])))),
        max(0, min(255, int(round(colour[1])))),
        max(0, min(255, int(round(colour[2])))),
    )


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % _clamp_rgb(rgb)


def _style(colour, background, truecolour: bool = True) -> Style:
    """The Rich style for one pane colour over `background`.

    In truecolour mode (the default), every colour stays exact RGB (`38;2;R;G;B`)
    so shaded spheres have no 6x6x6 cube hue-shifts or theme-ANSI jumps. In
    256-colour mode (`truecolour=False`), colours quantise strictly into fixed
    indices 16..255, keeping truecolour only when the nearest fixed index
    equals the background's own so dark shades never vanish into the pane."""
    rgb_key = (colour, background, truecolour)
    style = _STYLE_BY_RGB.get(rgb_key)
    if style is not None:
        return style
    background_key = _hex(background)
    key = (_hex(colour), background_key, truecolour)
    style = _STYLES.get(key)
    if style is None:
        rgb = _clamp_rgb(colour)
        if truecolour:
            colour_value: Color | str = Color.from_rgb(rgb[0], rgb[1], rgb[2])
        else:
            index, qrgb = _quant240(rgb)
            bg_index, _ = _quant240(_clamp_rgb(background))
            if index == bg_index:
                colour_value = key[0]
            else:
                colour_value = Color(
                    name=f"color({index})", type=ColorType.EIGHT_BIT,
                    number=index, triplet=Color.from_rgb(*qrgb).triplet,
                )
        style = _STYLES[key] = Style(color=colour_value)
    if len(_STYLE_BY_RGB) >= 8192:
        _STYLE_BY_RGB.clear()
    _STYLE_BY_RGB[rgb_key] = style
    return style


def _style_on_bg(colour, background, truecolour: bool, base: Style) -> Style:
    """Cached Rich `Style` with `base` (pane background) already combined."""
    key = (colour, background, truecolour, base)
    style = _STYLE_WITH_BG.get(key)
    if style is not None:
        return style
    fg = _STYLE_BY_RGB.get((colour, background, truecolour))
    if fg is None:
        fg = _style(colour, background, truecolour)
    style = base + fg
    if len(_STYLE_WITH_BG) >= 8192:
        _STYLE_WITH_BG.clear()
    _STYLE_WITH_BG[key] = style
    return style


def _desaturate(rgb) -> tuple[float, float, float]:
    grey = sum(rgb) / 3.0
    return tuple(c * (1.0 - ENV_DESATURATE) + grey * ENV_DESATURATE for c in rgb)


def _mix(rgb, other, amount: float):
    if amount <= 0.0:
        return rgb
    if amount >= 1.0:
        return other
    u = 1.0 - amount
    return (rgb[0] * u + other[0] * amount,
            rgb[1] * u + other[1] * amount,
            rgb[2] * u + other[2] * amount)


def _shade_factors(nx, ny, nz):
    """`(diffuse_scale, specular_weight)` for unit surface normal(s) `(nx, ny, nz)`."""
    ndotl = np.maximum(0.0, nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2])
    hemi = np.where(ny < 0.0, _HEMI_FILL * (-ny), 0.0)
    diff = AMBIENT + DIFFUSE * ndotl + hemi
    rim = _RIM_MIN + (1.0 - _RIM_MIN) * (nz / _RIM_THRESHOLD)
    diff = np.where(nz < _RIM_THRESHOLD, diff * rim, diff)
    ndoth = nx * HALF_VECTOR[0] + ny * HALF_VECTOR[1] + nz * HALF_VECTOR[2]
    spec = np.where(
        ndoth > 0.0,
        np.minimum(
            _SPEC_CAP,
            SPECULAR * _SPEC_BOOST * np.power(
                np.maximum(ndoth, 0.0), SHININESS * _SPEC_SHININESS_SCALE),
        ),
        0.0,
    )
    if np.ndim(nx) == 0:
        return float(diff), float(spec)
    return diff, spec


@functools.lru_cache(maxsize=512)
def _disc_patch(tenths: int, aspect: float = 1.0):
    """Precomputed 2D arrays for a filled sphere of radius `tenths / 10` dots:
    `(reach_x, reach_y, mask, factor, diff_scale, spec_w, kind, ring_offsets)`.

    Caching per tenth of a dot and dot aspect keeps trig, sqrt and pow out of
    the per-frame rasterisation loop. A radius under one dot draws a single
    ring speck at the atom's centre with `diff_scale = 1.0` and no specular."""
    radius = tenths / 10.0
    if radius < 1.0:
        return (
            0, 0,
            np.array([[True]], dtype=bool),
            np.array([[0.0]], dtype=np.float64),
            np.array([[1.0]], dtype=np.float64),
            np.array([[0.0]], dtype=np.float64),
            np.array([[_RING]], dtype=np.uint8),
            ((0, 0),),
        )
    rx = int(math.ceil(radius))
    ry = int(math.ceil(radius * aspect))
    inv_r = 1.0 / radius
    dx = np.arange(-rx, rx + 1, dtype=np.float64)[None, :]
    dy = np.arange(-ry, ry + 1, dtype=np.float64)[:, None]
    logical = dy / aspect
    d = np.hypot(dx, logical)
    mask = d <= radius
    is_ring = mask & (d >= radius - 1.0)
    is_fill = mask & ~is_ring
    nx = np.broadcast_to(dx * inv_r, d.shape)
    ny = np.broadcast_to(-logical * inv_r, d.shape)
    nz = np.sqrt(np.maximum(0.0, 1.0 - (d * inv_r) ** 2))
    diff_scale, spec_w = _shade_factors(nx, ny, nz)
    spec_w = np.where(is_fill, spec_w, 0.0)
    factor = np.where(is_fill, nz, 0.0)
    kind = np.where(is_fill, _FILL, np.where(is_ring, _RING, 0)).astype(np.uint8)
    ring_ys, ring_xs = np.nonzero(is_ring)
    ring_offsets = tuple(
        (int(x) - rx, int(y) - ry) for y, x in zip(ring_ys.tolist(), ring_xs.tolist())
    )
    return rx, ry, mask, factor, diff_scale, spec_w, kind, ring_offsets


class _FlatView:
    """Flat 1D view over a NumPy scalar buffer with Python-list equality."""

    __slots__ = ("_flat", "_none_neg", "_cast")

    def __init__(self, flat: np.ndarray, none_neg: bool = False):
        self._flat = flat
        self._none_neg = none_neg
        self._cast = float if flat.dtype.kind == "f" else int

    def __len__(self) -> int:
        return int(self._flat.size)

    def __getitem__(self, index: int):
        v = self._cast(self._flat[index])
        return None if (self._none_neg and v < 0) else v

    def __setitem__(self, index: int, value) -> None:
        self._flat[index] = -1 if value is None else value

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _FlatView):
            return bool(np.array_equal(self._flat, other._flat))
        if isinstance(other, list):
            if len(other) != self._flat.size:
                return False
            if self._none_neg:
                return [None if v < 0 else v for v in self._flat.tolist()] == other
            return self._flat.tolist() == other
        return NotImplemented


class _ColourView:
    """Flat 1D read view of `_Dots.colour_2d` returning `(r, g, b)` or `None`."""

    __slots__ = ("_ink", "_rgb")

    def __init__(self, ink: np.ndarray, rgb: np.ndarray):
        self._ink = ink
        self._rgb = rgb

    def __len__(self) -> int:
        return int(self._ink.size)

    def __getitem__(self, index: int) -> tuple[float, float, float] | None:
        if not self._ink[index]:
            return None
        row = self._rgb[index]
        return (float(row[0]), float(row[1]), float(row[2]))


class _Dots:
    """One layer's 2D braille dot buffers: nearest depth, braille bit, diffuse
    colour, specular weight, owner, kind and drawer."""

    __slots__ = ("dots_h", "dots_w", "depth_2d", "ink_2d", "ink_depth_2d",
                 "colour_2d", "owner_2d", "drawn_by_2d", "kind_2d", "spec_2d",
                 "depth", "ink_depth", "kind", "spec", "drawn_by",
                 "min_row", "max_row")

    def __init__(self, dots_h: int, dots_w: int):
        self.dots_h = dots_h
        self.dots_w = dots_w
        self.depth_2d = np.full((dots_h, dots_w), -np.inf, dtype=np.float64)
        self.ink_2d = np.zeros((dots_h, dots_w), dtype=np.uint8)
        self.ink_depth_2d = np.full((dots_h, dots_w), -np.inf, dtype=np.float64)
        self.colour_2d = np.zeros((dots_h, dots_w, 3), dtype=np.float64)
        self.owner_2d = np.full((dots_h, dots_w), -1, dtype=np.int32)
        self.drawn_by_2d = np.full((dots_h, dots_w), -1, dtype=np.int32)
        self.kind_2d = np.zeros((dots_h, dots_w), dtype=np.uint8)
        self.spec_2d = np.zeros((dots_h, dots_w), dtype=np.float64)
        self.depth = self.depth_2d.ravel()
        self.ink_depth = self.ink_depth_2d.ravel()
        self.kind = self.kind_2d.ravel()
        self.spec = self.spec_2d.ravel()
        self.drawn_by = _FlatView(self.drawn_by_2d.ravel(), none_neg=True)
        self.min_row: int | None = None
        self.max_row: int | None = None

    def touch_rows(self, r0: int, r1: int) -> None:
        """Expand the dirty cell-row span to include `[r0, r1]`."""
        if self.min_row is None or self.max_row is None:
            self.min_row, self.max_row = r0, r1
        else:
            if r0 < self.min_row:
                self.min_row = r0
            if r1 > self.max_row:
                self.max_row = r1

    def clear(self) -> None:
        """Reset only the cell rows touched on the previous draw."""
        if self.min_row is None or self.max_row is None:
            return
        y0, y1 = self.min_row * 4, (self.max_row + 1) * 4
        self.depth_2d[y0:y1].fill(-np.inf)
        self.ink_2d[y0:y1].fill(0)
        self.ink_depth_2d[y0:y1].fill(-np.inf)
        self.owner_2d[y0:y1].fill(-1)
        self.drawn_by_2d[y0:y1].fill(-1)
        self.kind_2d[y0:y1].fill(0)
        self.spec_2d[y0:y1].fill(0.0)
        self.min_row = self.max_row = None

    def plot(self, dots_w: int, dots_h: int, dx: int, dy: int, depth: float,  # noqa: PLR0913
             colour, owner: int, owns: bool = True, kind: int = 0,
             drawn_by: int | None = None, spec: float = 0.0) -> None:
        """Ink the dot at `(dx, dy)` when `depth` beats the current front dot."""
        if not (0 <= dx < dots_w and 0 <= dy < dots_h):
            return
        if depth <= self.depth_2d[dy, dx]:
            return
        row = dy >> 2
        self.touch_rows(row, row)
        if owns:
            self.depth_2d[dy, dx] = depth
            self.owner_2d[dy, dx] = owner
        self.ink_2d[dy, dx] = _BRAILLE_BITS[((dx & 1) << 2) | (dy & 3)]
        self.ink_depth_2d[dy, dx] = depth
        self.colour_2d[dy, dx] = colour
        self.kind_2d[dy, dx] = kind
        self.drawn_by_2d[dy, dx] = owner if drawn_by is None else drawn_by
        self.spec_2d[dy, dx] = spec


def _tint_group(dots: _Dots, group) -> None:
    """Mix every dot a group atom owns `GROUP_TINT` toward `GROUP_RGB`, once."""
    if dots.min_row is None or dots.max_row is None:
        return
    y0, y1 = dots.min_row * 4, (dots.max_row + 1) * 4
    group_arr = np.fromiter(group, dtype=np.int32, count=len(group))
    hit = np.isin(dots.owner_2d[y0:y1], group_arr) & (dots.ink_2d[y0:y1] != 0)
    if not hit.any():
        return
    col = dots.colour_2d[y0:y1]
    u = 1.0 - GROUP_TINT
    tint = np.array(GROUP_RGB, dtype=np.float64) * GROUP_TINT
    col[hit] = col[hit] * u + tint


def _apply_depth_ao(dots: _Dots, span_depth: float) -> None:
    """Darken inked dots directly adjacent to a significantly nearer atom
    (depth-edge ambient occlusion) so overlapping spheres separate cleanly."""
    if span_depth <= 1e-9 or dots.min_row is None or dots.max_row is None:
        return
    ys = max(1, dots.min_row * 4)
    ye = min(dots.dots_h - 1, (dots.max_row + 1) * 4)
    if ys >= ye or dots.dots_w < 3:
        return
    thresh = span_depth * _AO_THRESH_FRAC
    inv_full = _AO_STRENGTH / (span_depth * _AO_FULL_FRAC)
    depth = dots.depth_2d
    owner = dots.owner_2d
    d = depth[ys:ye, 1:-1]
    o = owner[ys:ye, 1:-1]
    valid = (dots.ink_2d[ys:ye, 1:-1] != 0) & (o >= 0)
    max_gap = np.full(d.shape, thresh, dtype=np.float64)
    with np.errstate(invalid="ignore"):
        for ny_s, nx_s in ((slice(ys, ye), slice(0, -2)),
                           (slice(ys, ye), slice(2, None)),
                           (slice(ys - 1, ye - 1), slice(1, -1)),
                           (slice(ys + 1, ye + 1), slice(1, -1))):
            diff = owner[ny_s, nx_s] != o
            gap = depth[ny_s, nx_s] - d
            max_gap = np.where(diff & (gap > max_gap), gap, max_gap)
    hit = valid & (max_gap > thresh)
    if hit.any():
        u = 1.0 - np.minimum(_AO_STRENGTH, max_gap[hit] * inv_full)
        dots.colour_2d[ys:ye, 1:-1][hit] *= u[:, None]


def _contested_winner(owner_c: np.ndarray, depth_c: np.ndarray,
                      inked_c: np.ndarray) -> np.ndarray:
    """Return the winning owner for each contested cell `(K, 8)` by dot count,
    with nearest ink depth breaking ties."""
    matches = (owner_c[:, :, None] == owner_c[:, None, :]) & inked_c[:, None, :]
    counts = np.where(inked_c, matches.sum(axis=2), 0)
    nearest = np.where(matches, depth_c[:, None, :], -np.inf).max(axis=2)
    max_count = counts.max(axis=1, keepdims=True)
    cand = inked_c & (counts == max_count)
    best_depth = np.where(cand, nearest, -np.inf).max(axis=1, keepdims=True)
    win_slot = np.argmax(cand & (nearest == best_depth), axis=1)
    return owner_c[np.arange(owner_c.shape[0]), win_slot]


def _cell_final_colour(sr, sg, sb, sum_spec, max_spec, cnt,  # noqa: PLR0913
                       truecolour: bool, col, row,
                       is_stick_only, is_foreign, quant_step: int = 8):
    """Combine diffuse sum and peak-weighted specular into final RGB (scalar or
    vectorised), applying step-N quantisation in truecolour or 2x2 Bayer
    dithering in 256-colour mode."""
    scalar = np.ndim(sr) == 0
    rgb = np.stack((np.atleast_1d(sr), np.atleast_1d(sg), np.atleast_1d(sb)),
                   axis=-1).astype(np.float64)
    inv_cnt = 1.0 / np.atleast_1d(cnt)
    rgb *= inv_cnt[:, None]
    ms = np.atleast_1d(max_spec)
    ss = np.atleast_1d(sum_spec)
    foreign = np.atleast_1d(is_foreign).astype(bool)
    stick = np.atleast_1d(is_stick_only).astype(bool)
    has_spec = (ms > 0.01) & ~foreign
    if has_spec.any():
        eff = 0.72 * ms[has_spec] + 0.28 * (ss[has_spec] * inv_cnt[has_spec])
        rgb[has_spec] = rgb[has_spec] * (1.0 - eff)[:, None] + (255.0 * eff)[:, None]
    if truecolour:
        step = float(quant_step)
        q = np.clip(np.rint(rgb / step) * quant_step, 0, 255).astype(np.int32)
    else:
        dither = ~(foreign | stick)
        if dither.any():
            r_arr = np.atleast_1d(row)[dither]
            c_arr = np.atleast_1d(col)[dither]
            rgb[dither] *= (1.0 + _BAYER_2X2[r_arr & 1, c_arr & 1] * 0.14)[:, None]
        q = np.clip(np.rint(rgb), 0, 255).astype(np.int32)
    if scalar:
        return (int(q[0, 0]), int(q[0, 1]), int(q[0, 2]))
    return q


def _cells_8(arr: np.ndarray, y0: int, y1: int, n_rows: int, w: int) -> np.ndarray:
    """Reshape an active dot slice `(n_rows*4, w*2, ...)` into `(n_rows, w, 8, ...)`."""
    tail = arr.shape[2:]
    return arr[y0:y1].reshape(n_rows, 4, w, 2, *tail).transpose(
        0, 2, 1, 3, *range(4, 4 + len(tail))).reshape(n_rows, w, 8, *tail)


def _resolve_cells(frame: "Frame", truecolour: bool = True,
                   quant_step: int = 8) -> None:
    """Resolve every active cell's braille bits, nearest depth and majority-owner
    colour in one vectorised pass."""
    dots = frame.dots
    if dots.min_row is None or dots.max_row is None:
        return
    r0, r1 = dots.min_row, dots.max_row
    n_rows, w = r1 - r0 + 1, frame.width
    y0, y1 = r0 * 4, (r1 + 1) * 4

    ink_8 = _cells_8(dots.ink_2d, y0, y1, n_rows, w)
    depth_8 = _cells_8(dots.ink_depth_2d, y0, y1, n_rows, w)
    owner_8 = _cells_8(dots.owner_2d, y0, y1, n_rows, w)
    drawn_8 = _cells_8(dots.drawn_by_2d, y0, y1, n_rows, w)
    kind_8 = _cells_8(dots.kind_2d, y0, y1, n_rows, w)
    spec_8 = _cells_8(dots.spec_2d, y0, y1, n_rows, w)
    col_8 = _cells_8(dots.colour_2d, y0, y1, n_rows, w)

    bits_2d = np.bitwise_or.reduce(ink_8, axis=-1)
    c0, c1 = r0 * w, (r1 + 1) * w
    frame.cell_bits[c0:c1] = bits_2d.ravel().tolist()
    frame.cell_depth[c0:c1] = depth_8.max(axis=-1).ravel().tolist()

    nz_r, nz_c = np.nonzero(bits_2d)
    if nz_r.size == 0:
        return
    inked = ink_8[nz_r, nz_c] != 0
    own = owner_8[nz_r, nz_c]
    winner = np.where(inked, own, -1).max(axis=1)
    contested = winner != np.where(inked, own, 1 << 30).min(axis=1)
    if contested.any():
        winner[contested] = _contested_winner(
            own[contested], depth_8[nz_r[contested], nz_c[contested]], inked[contested],
        )

    win_mask = inked & (own == winner[:, None])
    cnt = win_mask.sum(axis=1)
    valid = cnt > 0
    if not valid.any():
        return
    nz_r, nz_c, win_mask, cnt, winner = (
        nz_r[valid], nz_c[valid], win_mask[valid], cnt[valid], winner[valid],
    )
    sum_rgb = (col_8[nz_r, nz_c] * win_mask[:, :, None]).sum(axis=1)
    sp = np.where(win_mask, spec_8[nz_r, nz_c], 0.0)
    is_stick_only = ~(win_mask & (kind_8[nz_r, nz_c] != _STICK)).any(axis=1)
    is_foreign = (win_mask & (drawn_8[nz_r, nz_c] != winner[:, None])).any(axis=1)
    q = _cell_final_colour(
        sum_rgb[:, 0], sum_rgb[:, 1], sum_rgb[:, 2],
        sp.sum(axis=1), sp.max(axis=1), cnt,
        truecolour, nz_c, nz_r + r0, is_stick_only, is_foreign, quant_step,
    )
    cell_colour = frame.cell_colour
    for cell_idx, rgb in zip(((nz_r + r0) * w + nz_c).tolist(), q.tolist()):
        cell_colour[cell_idx] = (rgb[0], rgb[1], rgb[2])


def _resolve_picks(frame: "Frame", cells: set[int], ring_dots: set[int]) -> None:
    """A pick's ring owns every cell it touches: the cell keeps the ring's
    own dots and no others, in SELECTION_RGB."""
    dots = frame.dots
    w = frame.width
    dots_w = frame.dots_w
    for cell in cells:
        col, row = cell % w, cell // w
        x0, y0 = col * 2, row * 4
        keep = 0
        for dy in range(4):
            yy = y0 + dy
            for dx in range(2):
                xx = x0 + dx
                bit = int(dots.ink_2d[yy, xx])
                if not bit:
                    continue
                if yy * dots_w + xx in ring_dots:
                    keep |= bit
                else:
                    dots.ink_2d[yy, xx] = 0
                    dots.ink_depth_2d[yy, xx] = -np.inf
                    dots.depth_2d[yy, xx] = -np.inf
                    dots.kind_2d[yy, xx] = 0
                    dots.drawn_by_2d[yy, xx] = -1
                    dots.spec_2d[yy, xx] = 0.0
        frame.cell_bits[cell] = keep
        frame.cell_depth[cell] = math.inf if keep else -math.inf
        frame.cell_colour[cell] = SELECTION_RGB if keep else None


class FrameRenderable:
    """A frame's cells as a Rich renderable that is not a `Text`.

    Yielding the segments from `__rich_console__` preserves the exact Rich
    `Color` (truecolour or eight-bit) without Textual converting `Text` into
    an intermediate `Content`."""

    def __init__(self, rows):
        self.rows = rows

    def __rich_console__(self, console, options) -> "object":
        for index, cells in enumerate(self.rows):
            run_chars: list[str] = []
            run_style: Style | None = None
            for ch, style in cells:
                if style is not run_style and run_chars:
                    yield Segment("".join(run_chars), run_style)
                    run_chars = []
                run_style = style
                run_chars.append(ch)
            if run_chars:
                yield Segment("".join(run_chars), run_style)
            if index != len(self.rows) - 1:
                yield Segment.line()


class Frame:
    """One render's dot buffer and the cells it composes to."""

    __slots__ = ("width", "height", "dots_w", "dots_h", "scale", "projected",
                 "dots", "cell_bits", "cell_depth", "cell_colour", "bit_grid",
                 "glyphs", "background", "truecolour", "active_rows",
                 "_qm_dots", "_env_dots", "_depth_view", "_ink_view",
                 "_colour_view", "_owner_view")

    def __init__(self, width, height, dots_w, dots_h, scale, projected,  # noqa: PLR0913
                 truecolour: bool = True):
        self.width, self.height = width, height
        self.dots_w, self.dots_h = dots_w, dots_h
        self.scale = scale
        self.projected = projected
        self.background = (0, 0, 0)
        self.truecolour = truecolour
        size = width * height
        self.dots = _Dots(dots_h, dots_w)
        self.cell_bits: list[int] = [0] * size
        self.cell_depth: list[float] = [-math.inf] * size
        self.cell_colour: list = [None] * size
        self.bit_grid = np.tile(_BRAILLE_TILE, (height, width))
        self.glyphs: dict[int, tuple[str, Style, float]] = {}
        self.active_rows: tuple[int, int] | None = None
        self._qm_dots: _Dots | None = None
        self._env_dots: _Dots | None = None
        self._depth_view = _FlatView(self.dots.depth)
        self._ink_view = _FlatView(self.dots.ink_2d.ravel())
        self._colour_view = _ColourView(self.dots.ink_2d.ravel(),
                                        self.dots.colour_2d.reshape(-1, 3))
        self._owner_view = _FlatView(self.dots.owner_2d.ravel(), none_neg=True)

    def _touch_row(self, row: int) -> None:
        if self.active_rows is None:
            self.active_rows = (row, row)
        else:
            r0, r1 = self.active_rows
            if row < r0:
                self.active_rows = (row, r1)
            elif row > r1:
                self.active_rows = (r0, row)

    def reset(self, scale: float, projected, background,
              truecolour: bool = True) -> None:
        """Clear previously touched buffers in place for the next frame."""
        self.scale = scale
        self.projected = projected
        self.background = background
        self.truecolour = truecolour
        if self.dots.min_row is not None and self.dots.max_row is not None:
            r0, r1 = self.dots.min_row, self.dots.max_row
            c0, c1 = r0 * self.width, (r1 + 1) * self.width
            count = c1 - c0
            self.cell_bits[c0:c1] = [0] * count
            self.cell_depth[c0:c1] = [-math.inf] * count
            self.cell_colour[c0:c1] = [None] * count
        self.dots.clear()
        self.glyphs.clear()
        self.active_rows = None

    def _see_through_layers(self) -> tuple[_Dots, _Dots]:
        """Lazily retain and recycle the two off-screen see-through layers."""
        if self._qm_dots is None:
            self._qm_dots = _Dots(self.dots_h, self.dots_w)
        else:
            self._qm_dots.clear()
        if self._env_dots is None:
            self._env_dots = _Dots(self.dots_h, self.dots_w)
        else:
            self._env_dots.clear()
        return self._qm_dots, self._env_dots

    @property
    def depth(self):
        return self._depth_view

    @property
    def ink(self):
        return self._ink_view

    @property
    def colour(self):
        return self._colour_view

    @property
    def owner(self):
        return self._owner_view

    def dot_at(self, dx: int, dy: int):
        """`(depth, ink bit, colour, owner)` at a dot, or the background."""
        if not (0 <= dx < self.dots_w and 0 <= dy < self.dots_h):
            return (-math.inf, 0, None, None)
        bit = int(self.dots.ink_2d[dy, dx])
        own = int(self.dots.owner_2d[dy, dx])
        col = None
        if bit:
            c = self.dots.colour_2d[dy, dx]
            col = (float(c[0]), float(c[1]), float(c[2]))
        return (float(self.dots.depth_2d[dy, dx]), bit, col,
                None if own < 0 else own)

    def cell(self, col: int, row: int):
        """`(braille bits, cell colour, nearest ink depth)` at `(col, row)`."""
        if not (0 <= col < self.width and 0 <= row < self.height):
            return (0, None, -math.inf)
        c = row * self.width + col
        return (self.cell_bits[c], self.cell_colour[c], self.cell_depth[c])

    def _row_cells(self, row: int) -> list[tuple[str, Style | None]]:
        line: list[tuple[str, Style | None]] = []
        append = line.append
        row_base = row * self.width
        end = row_base + self.width
        cell_bits = self.cell_bits
        cell_colour = self.cell_colour
        background = self.background
        tc = self.truecolour
        style_get = _STYLE_BY_RGB.get
        glyphs = self.glyphs
        if not glyphs:
            for cell in range(row_base, end):
                bits = cell_bits[cell]
                if bits:
                    colour = cell_colour[cell]
                    style = style_get((colour, background, tc))
                    if style is None:
                        style = _style(colour, background, tc)
                    append((chr(0x2800 + bits), style))
                else:
                    append((" ", None))
            return line
        cell_depth = self.cell_depth
        glyph_get = glyphs.get
        for cell in range(row_base, end):
            bits = cell_bits[cell]
            glyph = glyph_get(cell)
            if glyph is not None and (not bits or glyph[2] >= cell_depth[cell]):
                append((glyph[0], glyph[1]))
            elif bits:
                colour = cell_colour[cell]
                style = style_get((colour, background, tc))
                if style is None:
                    style = _style(colour, background, tc)
                append((chr(0x2800 + bits), style))
            else:
                append((" ", None))
        return line

    def cells(self) -> list[list[tuple[str, Style | None]]]:
        """Each cell's `(character, style)`, row by row."""
        blank = [(" ", None)] * self.width
        if self.active_rows is None:
            return [blank[:] for _ in range(self.height)]
        r0, r1 = self.active_rows
        rows = []
        for row in range(self.height):
            if r0 <= row <= r1:
                rows.append(self._row_cells(row))
            else:
                rows.append(blank[:])
        return rows

    def to_text(self) -> Text:
        text = Text(no_wrap=True, overflow="crop")
        blank = " " * self.width
        if self.active_rows is None:
            for row in range(self.height):
                text.append(blank)
                if row != self.height - 1:
                    text.append("\n")
            return text
        r0, r1 = self.active_rows
        for row in range(self.height):
            if not (r0 <= row <= r1):
                text.append(blank)
            else:
                run_chars: list[str] = []
                run_style: Style | None = None
                for ch, style in self._row_cells(row):
                    if style is not run_style and run_chars:
                        text.append("".join(run_chars), run_style)
                        run_chars = []
                    run_style = style
                    run_chars.append(ch)
                if run_chars:
                    text.append("".join(run_chars), run_style)
            if row != self.height - 1:
                text.append("\n")
        return text

    def row_segments(self, row: int, base: Style) -> list[Segment]:
        """Run-length encoded Rich `Segment`s for `row` with `base` baked in."""
        row_base = row * self.width
        cell_bits = self.cell_bits
        cell_colour = self.cell_colour
        cell_depth = self.cell_depth
        background = self.background
        tc = self.truecolour
        bg_get = _STYLE_WITH_BG.get
        glyph_get = self.glyphs.get if self.glyphs else None
        segs: list[Segment] = []
        run_chars: list[str] = []
        run_style: Style = base
        for cell in range(row_base, row_base + self.width):
            bits = cell_bits[cell]
            glyph = glyph_get(cell) if glyph_get is not None else None
            if glyph is not None and (not bits or glyph[2] >= cell_depth[cell]):
                ch, style = glyph[0], base + glyph[1]
            elif bits:
                colour = cell_colour[cell]
                style = bg_get((colour, background, tc, base)) or _style_on_bg(colour, background, tc, base)
                ch = chr(0x2800 + bits)
            else:
                ch, style = " ", base
            if style is not run_style and run_chars:
                segs.append(Segment("".join(run_chars), run_style))
                run_chars = []
            run_style = style
            run_chars.append(ch)
        if run_chars:
            segs.append(Segment("".join(run_chars), run_style))
        return segs

    def renderable(self, rows=None) -> FrameRenderable:
        """The cells as a renderable that preserves exact Rich styles."""
        return FrameRenderable(self.cells() if rows is None else rows)


def atom_at(frame: Frame | None, cell: tuple[int, int],
            cells: tuple[int, int]) -> int | None:
    """The atom a click at `cell` picks from the dot owner map, or None."""
    if frame is None:
        return None
    cols, rows = cells
    width, height = cell
    if not (0 <= width < cols and 0 <= height < rows):
        return None
    x0, y0 = width * 2, height * 4
    own_sub = frame.dots.owner_2d[y0:min(y0 + 4, frame.dots_h),
                                  x0:min(x0 + 2, frame.dots_w)]
    dep_sub = frame.dots.depth_2d[y0:min(y0 + 4, frame.dots_h),
                                  x0:min(x0 + 2, frame.dots_w)]
    centre = own_sub[1:3]
    c_mask = centre >= 0
    if c_mask.any():
        c_depths = np.where(c_mask, dep_sub[1:3], -np.inf)
        return int(centre.ravel()[int(np.argmax(c_depths))])
    valid = own_sub[own_sub >= 0]
    if valid.size == 0:
        return None
    uniq, counts = np.unique(valid, return_counts=True)
    return int(uniq[int(np.argmax(counts))])


def _compose(out: _Dots, qm: _Dots, env: _Dots, background) -> None:
    """The see-through composite, dot by dot: where an environment dot is
    in front, it is mixed toward the QM dot behind it or the background; and
    the QM atom behind owns the dot so a QM atom under a host stick can still
    be picked and labelled."""
    if qm.min_row is None and env.min_row is None:
        return
    r0 = min(r for r in (qm.min_row, env.min_row) if r is not None)
    r1 = max(r for r in (qm.max_row, env.max_row) if r is not None)
    y0, y1 = r0 * 4, (r1 + 1) * 4

    qd = qm.depth_2d[y0:y1]
    ed = env.depth_2d[y0:y1]
    any_hit = (qd != -np.inf) | (ed != -np.inf)
    if not any_hit.any():
        return
    env_front = ed > qd
    qm_present = qd != -np.inf
    bg = np.array(background, dtype=np.float64)
    behind = np.where((qm.ink_2d[y0:y1] != 0)[:, :, None], qm.colour_2d[y0:y1], bg)
    env_col = env.colour_2d[y0:y1] * SEE_THROUGH_ALPHA + behind * (1.0 - SEE_THROUGH_ALPHA)

    out.depth_2d[y0:y1] = np.where(env_front, ed, qd)
    out.owner_2d[y0:y1] = np.where(
        env_front, np.where(qm_present, qm.owner_2d[y0:y1], env.owner_2d[y0:y1]),
        qm.owner_2d[y0:y1],
    )
    out.ink_2d[y0:y1] = np.where(env_front, env.ink_2d[y0:y1], qm.ink_2d[y0:y1])
    out.colour_2d[y0:y1] = np.where(env_front[:, :, None], env_col, qm.colour_2d[y0:y1])
    out.ink_depth_2d[y0:y1] = np.where(
        env_front, np.where(env.ink_2d[y0:y1] != 0, ed, -np.inf),
        qm.ink_depth_2d[y0:y1],
    )
    out.kind_2d[y0:y1] = np.where(env_front, env.kind_2d[y0:y1], qm.kind_2d[y0:y1])
    out.drawn_by_2d[y0:y1] = np.where(env_front, env.drawn_by_2d[y0:y1], qm.drawn_by_2d[y0:y1])
    out.spec_2d[y0:y1] = np.where(env_front, 0.0, qm.spec_2d[y0:y1])
    out.touch_rows(r0, r1)


def _blit_sphere(layer: _Dots, bit_grid: np.ndarray, cxi: int, cyi: int,  # noqa: PLR0913
                 atom_depth: float, r: float, atom_idx: int,
                 base_rgb: tuple[float, float, float], patch) -> None:
    """Blit one precomputed sphere patch into `layer` with automatic clipping."""
    rx, ry, mask, factor, d_diff, d_spec, d_kind, _ring = patch
    x0, y0 = cxi - rx, cyi - ry
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(layer.dots_w, cxi + rx + 1), min(layer.dots_h, cyi + ry + 1)
    if cx0 >= cx1 or cy0 >= cy1:
        return
    px0, py0 = cx0 - x0, cy0 - y0
    px1, py1 = cx1 - x0, cy1 - y0
    d_slice = layer.depth_2d[cy0:cy1, cx0:cx1]
    z_patch = atom_depth + r * factor[py0:py1, px0:px1]
    hit = mask[py0:py1, px0:px1] & (z_patch > d_slice)
    if not hit.any():
        return
    z_hit = z_patch[hit]
    d_slice[hit] = z_hit
    layer.ink_depth_2d[cy0:cy1, cx0:cx1][hit] = z_hit
    layer.owner_2d[cy0:cy1, cx0:cx1][hit] = atom_idx
    layer.drawn_by_2d[cy0:cy1, cx0:cx1][hit] = atom_idx
    layer.ink_2d[cy0:cy1, cx0:cx1][hit] = bit_grid[cy0:cy1, cx0:cx1][hit]
    layer.kind_2d[cy0:cy1, cx0:cx1][hit] = d_kind[py0:py1, px0:px1][hit]
    layer.spec_2d[cy0:cy1, cx0:cx1][hit] = d_spec[py0:py1, px0:px1][hit]
    ds = d_diff[py0:py1, px0:px1][hit]
    col = layer.colour_2d[cy0:cy1, cx0:cx1]
    col[hit, 0] = np.minimum(255.0, base_rgb[0] * ds)
    col[hit, 1] = np.minimum(255.0, base_rgb[1] * ds)
    col[hit, 2] = np.minimum(255.0, base_rgb[2] * ds)
    layer.touch_rows(cy0 >> 2, (cy1 - 1) >> 2)


def _bond_cylinder(layer: _Dots, bit_grid: np.ndarray,  # noqa: PLR0913, PLR0915
                   x0f: float, y0f: float, x1f: float, y1f: float,
                   z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int,
                   bond_r_ang: float, br: float, dot_aspect: float,
                   scale: float, dashed: bool = False) -> None:
    """Watertight inverse-mapped shaded cylindrical bond in dot space."""
    inv_aspect = 1.0 / dot_aspect
    dx = x1f - x0f
    dy_log = (y1f - y0f) * inv_aspect
    seg_len2 = dx * dx + dy_log * dy_log
    if seg_len2 <= 1e-6:
        return
    seg_len = math.sqrt(seg_len2)
    inv_len = 1.0 / seg_len
    ux, uy = dx * inv_len, dy_log * inv_len
    perpx, perpy = -uy, ux
    pad_x = int(math.ceil(br)) + 1
    pad_y = int(math.ceil(br * dot_aspect)) + 1
    bx0 = max(0, int(math.floor(min(x0f, x1f))) - pad_x)
    bx1 = min(layer.dots_w - 1, int(math.ceil(max(x0f, x1f))) + pad_x)
    by0 = max(0, int(math.floor(min(y0f, y1f))) - pad_y)
    by1 = min(layer.dots_h - 1, int(math.ceil(max(y0f, y1f))) + pad_y)
    if bx0 > bx1 or by0 > by1:
        return

    xs = np.arange(bx0, bx1 + 1, dtype=np.float64)[None, :]
    ys = np.arange(by0, by1 + 1, dtype=np.float64)[:, None]
    rx = xs - x0f
    ry_log = (ys - y0f) * inv_aspect
    proj = rx * ux + ry_log * uy
    perp = rx * perpx + ry_log * perpy
    in_cyl = (proj >= 0.0) & (proj <= seg_len) & (np.abs(perp) <= br)
    if dashed:
        dash_period = max(_BOND_DASH_MIN_DOTS, _BOND_DASH_PERIOD_ANG * scale)
        half_dash = 0.5 * dash_period * _BOND_DASH_DUTY
        phase = ((proj - 0.5 * seg_len + 0.5 * dash_period) % dash_period) - 0.5 * dash_period
        in_cyl &= np.abs(phase) <= half_dash
    if not in_cyl.any():
        return

    frac = np.where(in_cyl, perp / br, 0.0)
    nz = np.sqrt(np.maximum(0.0, 1.0 - frac * frac))
    z = z0 + (z1 - z0) * (proj * inv_len) + bond_r_ang * nz
    d_slice = layer.depth_2d[by0:by1 + 1, bx0:bx1 + 1]
    hit = in_cyl & (z > d_slice)
    if not hit.any():
        return

    f_hit = frac[hit]
    nz_hit = nz[hit]
    diff_s, spec_w = _shade_factors(perpx * f_hit, -perpy * f_hit, nz_hit)
    x_int = np.broadcast_to(np.arange(bx0, bx1 + 1, dtype=np.int32)[None, :], hit.shape)[hit]
    y_int = np.broadcast_to(np.arange(by0, by1 + 1, dtype=np.int32)[:, None], hit.shape)[hit]
    proj_cell = (((x_int & ~1) + 0.5) - x0f) * ux + (((y_int & ~3) + 1.5 - y0f) * inv_aspect) * uy
    first_half = proj_cell <= 0.5 * seg_len
    owners = np.where(first_half, owner_a, owner_b).astype(np.int32)
    ra = np.array(rgb_a, dtype=np.float64)
    rb = np.array(rgb_b, dtype=np.float64)
    base = np.where(first_half[:, None], ra, rb)
    rgb = np.minimum(255.0, base * diff_s[:, None])

    z_hit = z[hit]
    d_slice[hit] = z_hit
    layer.ink_depth_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = z_hit
    layer.owner_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = owners
    layer.drawn_by_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = owners
    layer.ink_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = bit_grid[by0:by1 + 1, bx0:bx1 + 1][hit]
    layer.colour_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = rgb
    layer.kind_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = _STICK
    layer.spec_2d[by0:by1 + 1, bx0:bx1 + 1][hit] = spec_w * 0.35
    layer.touch_rows(by0 >> 2, by1 >> 2)


def _bond_cylinders(layer: _Dots, bit_grid: np.ndarray,  # noqa: PLR0913
                    x0f: float, y0f: float, x1f: float, y1f: float,
                    z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int,
                    scale: float, dot_aspect: float, drawing) -> None:
    """Draw one or more parallel shaded cylinders for a CPK QM-QM bond."""
    count = len(drawing)
    if count == 1:
        r_ang = _BOND_WEAK_RADIUS_ANG if drawing[0] == DASHED else _BOND_RADIUS_ANG
        br = max(_BOND_MIN_MULTI_DOTS, r_ang * scale)
        _bond_cylinder(
            layer, bit_grid,
            x0f, y0f, x1f, y1f, z0, z1, rgb_a, rgb_b, owner_a, owner_b,
            r_ang, br, dot_aspect, scale, drawing[0] == DASHED,
        )
        return
    dx = x1f - x0f
    dy_log = (y1f - y0f) / dot_aspect
    seg_len = math.hypot(dx, dy_log)
    if seg_len <= 1e-6:
        return
    perpx, perpy = -dy_log / seg_len, dx / seg_len
    if count == 2:
        r_ang = _BOND_DOUBLE_RADIUS_ANG
        br = max(_BOND_MIN_MULTI_DOTS, r_ang * scale)
        sep = max(_BOND_DOUBLE_SEP_ANG * scale, br + _BOND_MULTI_GAP_HALF)
        offsets: tuple[float, ...] = (-sep, sep)
    else:
        r_ang = _BOND_TRIPLE_RADIUS_ANG
        br = max(_BOND_MIN_MULTI_DOTS, r_ang * scale)
        sep = max(_BOND_TRIPLE_SEP_ANG * scale, 2.0 * br + 1.0)
        offsets = (-sep, 0.0, sep)
    for kind, off in zip(drawing, offsets):
        ox = perpx * off
        oy = perpy * off * dot_aspect
        _bond_cylinder(
            layer, bit_grid,
            x0f + ox, y0f + oy, x1f + ox, y1f + oy, z0, z1,
            rgb_a, rgb_b, owner_a, owner_b,
            r_ang, br, dot_aspect, scale, kind == DASHED,
        )


def _draw_picks(frame: Frame, atoms: list, view: View,  # noqa: PLR0913
                picked: frozenset[int], dot_aspect: float,
                truecolour: bool) -> None:
    """Draw selection rings and labels over `picked` atoms."""
    width, height = frame.width, frame.height
    dots_w, dots_h = frame.dots_w, frame.dots_h
    projected = frame.projected
    labels = view.atom_labels
    label_style = _style(LABEL_RGB, view.background, truecolour)
    pick_cells: set[int] = set()
    pick_dots: set[int] = set()
    for i in sorted(picked):
        r = max(PICK_RING_MIN_DOTS,
                SELECTION_RING_SCALE * BALL_SCALE
                * VDW_RADII.get(atoms[i][0], DEFAULT_VDW_RADIUS) * frame.scale)
        ring_offsets = _disc_patch(int(round(r * 10.0)), dot_aspect)[7]
        cxi, cyi = int(round(projected[i][0])), int(round(projected[i][1]))
        for dx, dy in ring_offsets:
            x, y = cxi + dx, cyi + dy
            frame.dots.plot(dots_w, dots_h, x, y, math.inf,
                            SELECTION_RGB, i, owns=False)
            if 0 <= x < dots_w and 0 <= y < dots_h:
                pick_dots.add(y * dots_w + x)
                pick_cells.add((y >> 2) * width + (x >> 1))
        text = str(i if labels is None else labels.get(i, i))
        _put_glyph(frame, width, height, int(projected[i][1]) // 4,
                   int(projected[i][0]) // 2, text, label_style, math.inf)
    if pick_cells:
        _resolve_picks(frame, pick_cells, pick_dots)
        if frame.dots.min_row is not None and frame.dots.max_row is not None:
            frame._touch_row(frame.dots.min_row)
            frame._touch_row(frame.dots.max_row)


def _draw_overlays(frame: Frame, atoms: list, view: View,  # noqa: C901, PLR0913
                   visible: list[bool], is_qm: list[bool],
                   pairs: list[tuple[int, int]], picked: frozenset[int],
                   dot_aspect: float, truecolour: bool) -> None:
    """Draw atom labels, bond-distance labels and selection pick rings."""
    width, height = frame.width, frame.height
    projected = frame.projected
    labels = view.atom_labels
    if (view.show_labels or view.show_distances) and frame.active_rows is not None:
        r0, r1 = frame.active_rows
        y0, y1 = r0 * 4, (r1 + 1) * 4
        inked_owners = frame.dots.owner_2d[y0:y1][frame.dots.ink_2d[y0:y1] != 0]
        drawn = {int(v) for v in np.unique(inked_owners) if v >= 0}
    else:
        drawn = set()

    if view.show_labels:
        label_style = _style(LABEL_RGB, view.background, truecolour)
        for i in range(len(atoms)):
            if not visible[i] or not is_qm[i] or i in picked or i not in drawn:
                continue
            row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
            if 0 <= row < height:
                text = str(i if labels is None else labels.get(i, i))
                _put_glyph(frame, width, height, row, col, text,
                           label_style, math.inf)

    if view.show_distances:
        dist_style = _style(DISTANCE_RGB, view.background, truecolour)
        coords = [(x, y, z) for _el, x, y, z in atoms]
        for i, j in pairs:
            if not (visible[i] and visible[j] and is_qm[i] and is_qm[j]):
                continue
            if i not in drawn and j not in drawn:
                continue
            label = f"{math.dist(coords[i], coords[j]):.2f}"
            row = int((projected[i][1] + projected[j][1]) / 2) // 4
            col = int((projected[i][0] + projected[j][0]) / 2) // 2
            _put_glyph(frame, width, height, row, col - (len(label) - 1) // 2, label,
                       dist_style, math.inf)

    if picked:
        _draw_picks(frame, atoms, view, picked, dot_aspect, truecolour)


def render_dots(  # noqa: C901, PLR0912, PLR0913, PLR0915
    atoms: list,
    width: int,
    height: int,
    view: View | None = None,
    qm_atom_indices: set | None = None,
    bond_list: list[tuple[int, int]] | None = None,
    bond_orders=None,
    dot_aspect: float = 1.0,
    reuse: Frame | None = None,
    truecolour: bool = True,
    fast: bool = False,
) -> Frame | None:
    """The braille dot buffer `render` turns into cells, or None when there
    is nothing to draw. `fast=True` skips depth-edge AO and quantises
    truecolour to step-16 for lower CPU and ANSI byte cost during motion."""
    view = view or View()
    if not atoms or width <= 0 or height <= 0:
        return None
    if not dot_aspect > 0:
        dot_aspect = 1.0
    n = len(atoms)
    multilayer = qm_atom_indices is not None and 0 < len(qm_atom_indices) < n
    is_qm = [(i in qm_atom_indices) if multilayer else True for i in range(n)]
    visible = [view.show_hydrogens or el != "H" for el, *_ in atoms]
    background = view.background
    group = frozenset(i for i in view.group if 0 <= i < n)
    picked = frozenset(i for i in view.selected if 0 <= i < n)

    def element_rgb(element: str):
        return element_color(element, background)

    representation = view.representation
    if representation not in REPRESENTATIONS:
        representation = "cpk"

    right, up = camera_basis(view.elev, view.azim)
    forward = camera_forward(view.elev, view.azim)
    cx = sum(a[1] for a in atoms) / n + view.pan[0]
    cy = sum(a[2] for a in atoms) / n + view.pan[1]
    cz = sum(a[3] for a in atoms) / n + view.pan[2]
    meanc = (cx - view.pan[0], cy - view.pan[1], cz - view.pan[2])
    radius = max(math.dist((a[1], a[2], a[3]), meanc) for a in atoms)
    if representation == "vdw":
        pad = max(math.dist((a[1], a[2], a[3]), meanc)
                  + VDW_RADII.get(a[0], DEFAULT_VDW_RADIUS) for a in atoms) - radius
    else:
        pad = 0.5
    span = (radius + pad) / view.zoom

    dots_w, dots_h = 2 * width, 4 * height
    scale = (min(dots_w, dots_h / dot_aspect) - 1) / (2 * span) if span > 1e-9 else 1.0
    ox, oy = dots_w / 2, dots_h / 2

    projected = []
    for _el, x, y, z in atoms:
        rel = (x - cx, y - cy, z - cz)
        sx = dot(rel, right)
        sy = dot(rel, up)
        depth = dot(rel, forward)
        projected.append((ox + sx * scale, oy - sy * scale * dot_aspect, depth))

    if (reuse is not None and reuse.width == width and reuse.height == height
            and reuse.dots_w == dots_w and reuse.dots_h == dots_h):
        frame = reuse
        frame.reset(scale, projected, background, truecolour=truecolour)
    else:
        frame = Frame(width, height, dots_w, dots_h, scale, projected,
                      truecolour=truecolour)
        frame.background = background

    span_depth = 2.0 * (radius + pad)
    see_through = bool(view.see_through and multilayer)
    if see_through:
        qm_dots, env_dots = frame._see_through_layers()
    else:
        qm_dots = env_dots = frame.dots

    pairs = bond_list if bond_list is not None else bonds(atoms)
    has_bond = [False] * n
    for i, j in pairs:
        if visible[i] and visible[j]:
            has_bond[i] = True
            has_bond[j] = True

    # Draw atoms front-to-back before bonds so occluded spheres and buried
    # stick dots fail the depth check immediately.
    for i in sorted(range(n), key=lambda k: -projected[k][2]):
        if not visible[i] or not is_qm[i]:
            continue
        element = atoms[i][0]
        r = atom_radius(element, representation, has_bond[i])
        if r is None:
            continue
        patch = _disc_patch(int(round(r * scale * 10.0)), dot_aspect)
        _blit_sphere(
            qm_dots, frame.bit_grid,
            int(round(projected[i][0])), int(round(projected[i][1])),
            projected[i][2], r, i, element_rgb(element), patch,
        )

    if representation != "vdw":
        use_cyl = _BOND_RADIUS_ANG * scale >= _BOND_MIN_CYL_DOTS
        for i, j in pairs:
            if not (visible[i] and visible[j]):
                continue
            qm_bond = is_qm[i] and is_qm[j]
            drawing = order_lines(order_value(bond_orders, i, j))
            if qm_bond and representation == "cpk":
                colours = (_mix(element_rgb(atoms[i][0]), BALL_BOND_RGB, _BOND_MIX),
                           _mix(element_rgb(atoms[j][0]), BALL_BOND_RGB, _BOND_MIX))
                if use_cyl:
                    _bond_cylinders(
                        qm_dots, frame.bit_grid,
                        projected[i][0], projected[i][1],
                        projected[j][0], projected[j][1],
                        projected[i][2], projected[j][2],
                        colours[0], colours[1], i, j,
                        scale, dot_aspect, drawing,
                    )
                    continue
            elif qm_bond:
                colours = (element_rgb(atoms[i][0]), element_rgb(atoms[j][0]))
            else:
                colours = (_desaturate(element_rgb(atoms[i][0])),
                           _desaturate(element_rgb(atoms[j][0])))
            target = qm_dots if qm_bond else env_dots
            _bond(target, dots_w, dots_h, int(projected[i][0]), int(projected[i][1]),
                  int(projected[j][0]), int(projected[j][1]), projected[i][2],
                  projected[j][2], colours[0], colours[1], i, j, drawing)
    else:
        for i, j in pairs:
            if not (visible[i] and visible[j]) or (is_qm[i] and is_qm[j]):
                continue
            colours = (_desaturate(element_rgb(atoms[i][0])),
                       _desaturate(element_rgb(atoms[j][0])))
            drawing = order_lines(order_value(bond_orders, i, j))
            _bond(env_dots, dots_w, dots_h, int(projected[i][0]), int(projected[i][1]),
                  int(projected[j][0]), int(projected[j][1]), projected[i][2],
                  projected[j][2], colours[0], colours[1], i, j, drawing)

    if see_through:
        _compose(frame.dots, qm_dots, env_dots, background)
    elif not fast:
        _apply_depth_ao(frame.dots, span_depth)
    if group:
        _tint_group(frame.dots, group)

    _resolve_cells(frame, truecolour=truecolour, quant_step=32 if fast else 8)
    if frame.dots.min_row is not None and frame.dots.max_row is not None:
        frame.active_rows = (frame.dots.min_row, frame.dots.max_row)

    _draw_overlays(frame, atoms, view, visible, is_qm, pairs, picked,
                   dot_aspect, truecolour)
    return frame


def _put_glyph(frame: Frame, width: int, height: int, row: int, col: int, chars: str,  # noqa: PLR0913
               style: Style, depth: float) -> None:
    """Write `chars` into the row from `col`, each character in its own cell."""
    if not 0 <= row < height:
        return
    placed = False
    for offset, ch in enumerate(chars):
        if not 0 <= col + offset < width:
            continue
        placed = True
        cell = row * width + col + offset
        if cell not in frame.glyphs or depth >= frame.glyphs[cell][2]:
            frame.glyphs[cell] = (ch, style, depth)
    if placed:
        frame._touch_row(row)


def render(  # noqa: PLR0913
    atoms: list,
    width: int,
    height: int,
    view: View | None = None,
    qm_atom_indices: set | None = None,
    bond_list: list[tuple[int, int]] | None = None,
    bond_orders=None,
    dot_aspect: float = 1.0,
    truecolour: bool = True,
) -> Text:
    """`atoms` drawn into `width` x `height` cells."""
    frame = render_dots(atoms, width, height, view, qm_atom_indices, bond_list,
                        bond_orders, dot_aspect, truecolour=truecolour)
    if frame is None:
        width, height = max(0, width), max(0, height)
        return Text("\n".join(" " * width for _ in range(height)))
    return frame.to_text()


def _bond(layer: _Dots, dots_w: int, dots_h: int, x0: int, y0: int, x1: int, y1: int,  # noqa: PLR0913
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int,
          drawing=(SOLID,)) -> None:
    """One Bresenham line per line the order's drawing names."""
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy) or 1.0
    perp = (-dy / length, dx / length)
    offsets = [0.0]
    for n in range(1, len(drawing)):
        sign = 1 if n % 2 == 1 else -1
        offsets.append(sign * 2.5 * ((n + 1) // 2))
    for kind, offset in zip(drawing, offsets):
        ox, oy = int(round(perp[0] * offset)), int(round(perp[1] * offset))
        _line(layer, dots_w, dots_h, x0 + ox, y0 + oy, x1 + ox, y1 + oy, z0, z1,
              rgb_a, rgb_b, owner_a, owner_b, kind == DASHED)


def _line(layer: _Dots, dots_w: int, dots_h: int, x0: int, y0: int, x1: int, y1: int,  # noqa: PLR0913
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int,
          dashed: bool) -> None:
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    steps = max(abs(x1 - x0), abs(y1 - y0))
    err = dx + dy
    i = 0
    while True:
        if not dashed or i % 2 == 0:
            t = i / steps if steps else 0.0
            depth = z0 + (z1 - z0) * t
            if t <= 0.5:
                colour = rgb_a
                owner = owner_a
            else:
                colour = rgb_b
                owner = owner_b
            layer.plot(dots_w, dots_h, x0, y0, depth, colour, owner,
                       kind=_STICK)
        if x0 == x1 and y0 == y1:
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        i += 1
