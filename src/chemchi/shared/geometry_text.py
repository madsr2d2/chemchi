"""The molecule as text: depth-ordered shaded spheres and braille bonds.

This is the geometry pane: ordinary cell updates -- braille dots in step-8
truecolour on truecolour terminals (and fixed 16-255 colours on 256-colour
terminals, never theme-dependent ANSI 0-15) -- so it rotates as fast as the
link carries text, in tmux, screen, mosh, a plain xterm, or an ssh session
through anything that strips escapes.

Same camera as `core.geometry` describes (`camera_basis`), the same bond
rule, the same radii, colours, contrast rule, fog amounts, light and shading
terms (`core.geometry`) and the same framing sphere, so the pane and a
`snapshot` of the same view show the same bonds, the same way up, in the
same place and lit the same. Orthographic, framed on the circumscribed
sphere, so no rotation pushes an atom out of the pane.

Each cell is a 2x4 grid of braille dots. A dot carries a depth, diffuse
colour, specular weight and fog amount, and a nearer dot replaces a farther
one, so an atom's filled sphere hides what lies behind it; with see-through
on, the environment layer is a second buffer composited under the QM one,
ghosted toward whatever lies behind it. Every atom is a filled ball --
shaded continuously with Blinn-Phong diffuse and specular lighting, subtle
Fresnel silhouette rim darkening, smooth depth fog, and depth-edge ambient
occlusion where a nearer atom overlaps a farther one -- however small it is
drawn: an atom under a dot across is that one dot, never a glyph, so the
pane draws no character that is not a label. In CPK, single QM-QM bonds
render as watertight shaded half-coloured cylinders when wide enough on
screen, and crisp Bresenham lines otherwise (including double, triple,
aromatic and dashed bond orders). The dot buffer is `render_dots`' `Frame`:
`render` only turns it into cells, and the pane's click reads the same
buffer's owner map.

A cell is one character and so one colour, which eight dots cannot always
agree on. `_resolve_cells` settles it: all inked dots in the cell stay lit so
overlapping spheres never carve black holes out of atoms behind them, and the
atom that owns the most inked dots in the cell (nearest depth breaking ties)
supplies the cell's colour. The cell's colour blends the winning owner's dots'
diffuse mean with a peak-weighted specular highlight so tight highlights stay
crisp on small CPK spheres; in truecolour mode channels quantise to step-8
(32,768 tones) so adjacent cells share colour runs on the wire, and in
256-colour mode a hue-preserving multiplicative 2x2 Bayer dither snaps into
fixed indices 16-255. Keeping single-colour foreground-only cells avoids
expensive two-colour background escape churn on contested overlap cells.

Pure Python plus Rich: no numpy. The bond search bins atoms into a grid of
cells sized by the longest bond the geometry's elements can make, so it is
linear in the atom count rather than quadratic -- 300 atoms is ~2,000
distance checks, not 45,000.
"""
from __future__ import annotations

import functools
import math

from rich.color import Color, ColorType
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from ..core.bondorders import DASHED, SOLID, lines as order_lines, order as order_value
# The lighting terms and every colour are the shared drawing facts
# (`core.geometry`): sphere shading reads LIGHT, AMBIENT, DIFFUSE, SPECULAR,
# SHININESS and HALF_VECTOR from there, and labels/picks/fog use the shared
# constants directly.
from ..core.geometry import (
    AMBIENT, BALL_BOND_RGB, BALL_SCALE, DEFAULT_VDW_RADIUS, DIFFUSE, DISTANCE_RGB,
    ENV_DESATURATE,
    FOG, GROUP_RGB, GROUP_TINT, HALF_VECTOR, HOST_FOG, HOST_FOG_POWER, LABEL_RGB,
    LIGHT, REPRESENTATIONS, SEE_THROUGH_ALPHA, SELECTION_RGB, SELECTION_RING_SCALE,
    SHININESS, SPECULAR, VDW_RADII, View, atom_radius, bonds, camera_basis,
    camera_forward, dot, element_color,
)

PICK_RING_MIN_DOTS = 2.5  # a pick's ring never shrinks below this

# Braille: each cell is a 2x4 dot grid, indexed by ((dx & 1) << 2) | (dy & 3).
_BRAILLE_BITS = (0x01, 0x02, 0x04, 0x40, 0x08, 0x10, 0x20, 0x80)
_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)
_BAYER_2X2 = ((-0.375, 0.125), (0.375, -0.125))
_STYLES: dict[tuple[str, str, bool], Style] = {}
_STYLE_BY_RGB: dict[tuple, Style] = {}

# Shading parameters tuned for crisp braille readability across CPK and vdW.
_HEMI_FILL = 0.08
_RIM_THRESHOLD = 0.35
_RIM_MIN = 0.72
_SPEC_BOOST = 1.25
_SPEC_CAP = 0.72
_SPEC_SHININESS_SCALE = 0.55
_FOG_POWER = 1.15
_BOND_MIX = 0.22
_BOND_RADIUS_ANG = 0.11
_BOND_MIN_CYL_DOTS = 0.75
_AO_STRENGTH = 0.42
_AO_THRESH_FRAC = 0.06
_AO_FULL_FRAC = 0.25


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


def _shade_factors(nx: float, ny: float, nz: float) -> tuple[float, float]:
    """`(diffuse_scale, specular_weight)` for a unit surface normal `(nx, ny, nz)`."""
    ndotl = nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]
    if ndotl < 0.0:
        ndotl = 0.0
    hemi = _HEMI_FILL * (-ny) if ny < 0.0 else 0.0
    diff_scale = AMBIENT + DIFFUSE * ndotl + hemi
    if nz < _RIM_THRESHOLD:
        diff_scale *= _RIM_MIN + (1.0 - _RIM_MIN) * (nz / _RIM_THRESHOLD)
    ndoth = nx * HALF_VECTOR[0] + ny * HALF_VECTOR[1] + nz * HALF_VECTOR[2]
    if ndoth > 0.0:
        spec_w = min(_SPEC_CAP,
                     SPECULAR * _SPEC_BOOST * (ndoth ** (SHININESS * _SPEC_SHININESS_SCALE)))
    else:
        spec_w = 0.0
    return diff_scale, spec_w


def _tint_group(dots: "_Dots", group, dots_w: int) -> None:
    """Mix every dot a group atom owns `GROUP_TINT` toward `GROUP_RGB`, once.

    It runs after the see-through composite and before the picks: the tint is
    one affine mix of the colour that was actually drawn, not a tint per layer
    before they were composited."""
    if dots.min_row is None or dots.max_row is None:
        return
    start = dots.min_row * 4 * dots_w
    end = (dots.max_row + 1) * 4 * dots_w
    owner_buf = dots.owner
    colour_buf = dots.colour
    under_buf = dots.under
    for k in range(start, end):
        if owner_buf[k] in group:
            colour = colour_buf[k]
            if colour is not None:
                tinted = _mix(colour, GROUP_RGB, GROUP_TINT)
                colour_buf[k] = tinted
                under_buf[k] = tinted


@functools.lru_cache(maxsize=512)
def _disc(tenths: int, aspect: float = 1.0):
    """Precomputed dot offsets and lighting terms for a filled sphere of radius
    `tenths / 10` dots, one row at a time:
    `(dy, ((dx, factor, diff_scale, spec_w), ...), ((dx, diff_scale, spec_w), ...))`.

    Caching `factor`, `diff_scale` and `spec_w` per tenth of a dot and dot
    aspect keeps `math.sqrt` and `pow` completely out of the per-frame inner
    rasterisation loop. A radius under one dot draws a single speck at the
    atom's centre with `diff_scale = 1.0` and no specular highlight."""
    radius = tenths / 10.0
    if radius < 1.0:
        return radius, 0, ((0, (), ((0, 1.0, 0.0),)),)
    reach = int(math.ceil(radius))
    reach_rows = int(math.ceil(radius * aspect))
    inv_r = 1.0 / radius
    rows = []
    for dy in range(-reach_rows, reach_rows + 1):
        logical = dy / aspect
        ny = -logical * inv_r
        inside = []
        ring = []
        for dx in range(-reach, reach + 1):
            d = math.hypot(dx, logical)
            if d > radius:
                continue
            nx = dx * inv_r
            nz = math.sqrt(max(0.0, 1.0 - (d * inv_r) ** 2))
            diff_scale, spec_w = _shade_factors(nx, ny, nz)
            if d >= radius - 1.0:
                ring.append((dx, diff_scale, 0.0))
            else:
                inside.append((dx, nz, diff_scale, spec_w))
        if inside or ring:
            rows.append((dy, tuple(inside), tuple(ring)))
    return radius, reach, tuple(rows)


# What drew a dot: an atom's ring, the fill inside it, or a bond stick.
# A fill dot rides along with its atom's ring and stick but does not vote
# in the one-owner count.
_RING, _FILL, _STICK = 1, 2, 3


class _Dots:
    """One layer's braille dots: nearest depth, braille bit, fogged diffuse
    colour, specular weight, fog amount, owner, kind and drawer."""

    __slots__ = ("depth", "ink", "colour", "owner", "ink_depth", "under", "cells",
                 "kind", "drawn_by", "spec", "fog", "min_row", "max_row")

    def __init__(self, size: int, cells=None):
        self.depth = [-math.inf] * size
        self.ink = [0] * size
        self.colour: list = [None] * size
        self.owner: list = [None] * size
        self.ink_depth = [-math.inf] * size
        self.under: list = [None] * size
        self.cells = cells
        self.kind = [0] * size
        self.drawn_by: list = [None] * size
        self.spec = [0.0] * size
        self.fog = [0.0] * size
        self.min_row: int | None = None
        self.max_row: int | None = None

    def touch_row(self, row: int) -> None:
        """Expand the dirty cell-row span to include `row`."""
        if self.min_row is None or self.max_row is None:
            self.min_row = self.max_row = row
        elif row < self.min_row:
            self.min_row = row
        elif row > self.max_row:
            self.max_row = row

    def clear(self, dots_w: int, width: int) -> None:
        """Reset only the cell rows touched on the previous draw."""
        if self.min_row is None or self.max_row is None:
            return
        r0, r1 = self.min_row, self.max_row
        d0 = r0 * 4 * dots_w
        d1 = (r1 + 1) * 4 * dots_w
        d_count = d1 - d0
        self.depth[d0:d1] = [-math.inf] * d_count
        self.ink[d0:d1] = [0] * d_count
        self.colour[d0:d1] = [None] * d_count
        self.owner[d0:d1] = [None] * d_count
        self.ink_depth[d0:d1] = [-math.inf] * d_count
        self.under[d0:d1] = [None] * d_count
        self.kind[d0:d1] = [0] * d_count
        self.drawn_by[d0:d1] = [None] * d_count
        self.spec[d0:d1] = [0.0] * d_count
        self.fog[d0:d1] = [0.0] * d_count
        if self.cells is not None:
            c0 = r0 * width
            c1 = (r1 + 1) * width
            c_count = c1 - c0
            bits, ink_depth, cell_colour = self.cells
            bits[c0:c1] = [0] * c_count
            ink_depth[c0:c1] = [-math.inf] * c_count
            cell_colour[c0:c1] = [None] * c_count
        self.min_row = self.max_row = None

    def plot(self, dots_w: int, dots_h: int, dx: int, dy: int, depth: float,  # noqa: PLR0913
             colour, owner, ink: bool = True, under=None, owns: bool = True,
             kind: int = 0, drawn_by=None, spec: float = 0.0,
             fog: float = 0.0) -> None:
        """Ink or clear the dot at `(dx, dy)`, nearer ink winning."""
        if not (0 <= dx < dots_w and 0 <= dy < dots_h):
            return
        k = dy * dots_w + dx
        if depth <= self.depth[k]:
            return
        self.touch_row(dy >> 2)
        if owns:
            self.depth[k] = depth
            self.owner[k] = owner
        bit = _BRAILLE_BITS[((dx & 1) << 2) | (dy & 3)]
        if ink:
            actual = owner if drawn_by is None else drawn_by
            if self.cells is not None:
                bits, ink_depth, cell_colour = self.cells
                width = dots_w // 2
                cell = (dy >> 2) * width + (dx >> 1)
                bits[cell] |= bit
                if depth >= ink_depth[cell]:
                    ink_depth[cell], cell_colour[cell] = depth, colour
            self.ink[k] = bit
            self.ink_depth[k] = depth
            self.colour[k] = colour
            self.under[k] = colour
            self.kind[k] = kind
            self.drawn_by[k] = actual
            self.spec[k] = spec
            self.fog[k] = fog
            return
        previous = self.ink_depth[k]
        self.ink[k] = 0
        self.ink_depth[k] = -math.inf
        self.colour[k] = None
        self.under[k] = under
        self.kind[k] = 0
        self.drawn_by[k] = None
        self.spec[k] = 0.0
        self.fog[k] = 0.0
        if self.cells is not None and previous != -math.inf:
            bits, ink_depth, _cell_colour = self.cells
            width = dots_w // 2
            cell = (dy >> 2) * width + (dx >> 1)
            bits[cell] &= ~bit
            if previous >= ink_depth[cell]:
                _refresh_cell(self, dots_w, width, cell, dy >> 2, dx >> 1)


def _apply_depth_ao(dots: _Dots, dots_w: int, dots_h: int, span_depth: float) -> None:
    """Darken inked dots directly adjacent to a significantly nearer atom
    (depth-edge ambient occlusion) so overlapping spheres separate cleanly."""
    if span_depth <= 1e-9 or dots.min_row is None or dots.max_row is None:
        return
    thresh = span_depth * _AO_THRESH_FRAC
    inv_full = _AO_STRENGTH / (span_depth * _AO_FULL_FRAC)
    depth_buf = dots.depth
    owner_buf = dots.owner
    colour_buf = dots.colour
    under_buf = dots.under
    y_start = max(1, dots.min_row * 4)
    y_end = min(dots_h - 1, (dots.max_row + 1) * 4)
    w_lim = dots_w - 1
    offsets = (-1, 1, -dots_w, dots_w)
    for y in range(y_start, y_end):
        row = y * dots_w
        for x in range(1, w_lim):
            k = row + x
            c = colour_buf[k]
            if c is None:
                continue
            o = owner_buf[k]
            if o is None:
                continue
            d = depth_buf[k]
            max_gap = thresh
            for off in offsets:
                nk = k + off
                if owner_buf[nk] != o:
                    gap = depth_buf[nk] - d
                    if gap > max_gap:
                        max_gap = gap
            if max_gap > thresh:
                fade = min(_AO_STRENGTH, max_gap * inv_full)
                u = 1.0 - fade
                darkened = (c[0] * u, c[1] * u, c[2] * u)
                colour_buf[k] = darkened
                under_buf[k] = darkened


def _cell_final_colour(sr: float, sg: float, sb: float, sf: float,  # noqa: PLR0913
                       sum_spec: float, max_spec: float, cnt: int,
                       background, truecolour: bool, col: int, row: int,
                       is_stick_only: bool, is_foreign: bool) -> tuple[int, int, int]:
    """Combine a cell's diffuse mean and peak-weighted specular into its final
    output RGB, applying step-8 quantisation in truecolour mode or hue-safe
    multiplicative 2x2 Bayer dithering in 256-colour mode."""
    inv_cnt = 1.0 / cnt
    mr = sr * inv_cnt
    mg = sg * inv_cnt
    mb = sb * inv_cnt
    if max_spec > 0.01 and not is_foreign:
        eff_spec = 0.72 * max_spec + 0.28 * (sum_spec * inv_cnt)
        mf = sf * inv_cnt
        u_f = 1.0 - mf
        wr = 255.0 * u_f + background[0] * mf
        wg = 255.0 * u_f + background[1] * mf
        wb = 255.0 * u_f + background[2] * mf
        u_s = 1.0 - eff_spec
        mr = mr * u_s + wr * eff_spec
        mg = mg * u_s + wg * eff_spec
        mb = mb * u_s + wb * eff_spec
    if is_foreign or is_stick_only:
        if truecolour:
            return (
                max(0, min(255, int(round(mr / 8.0)) * 8)),
                max(0, min(255, int(round(mg / 8.0)) * 8)),
                max(0, min(255, int(round(mb / 8.0)) * 8)),
            )
        return _clamp_rgb((mr, mg, mb))
    if truecolour:
        return (
            max(0, min(255, int(round(mr / 8.0)) * 8)),
            max(0, min(255, int(round(mg / 8.0)) * 8)),
            max(0, min(255, int(round(mb / 8.0)) * 8)),
        )
    scale_b = 1.0 + _BAYER_2X2[row & 1][col & 1] * 0.14
    return _clamp_rgb((mr * scale_b, mg * scale_b, mb * scale_b))


def _resolve_cells(dots: _Dots, dots_w: int, width: int,  # noqa: C901, PLR0912, PLR0915
                   background, truecolour: bool = True) -> None:
    """Resolve each inked cell's colour from its majority owner's dots (diffuse
    mean plus peak-weighted specular highlight).

    A braille cell is one character and carries one colour, so where two atoms'
    dots share a cell, every inked dot stays lit (preventing black cutouts along
    sphere overlaps) while the atom owning the most dots in the cell (nearest
    depth breaking ties) supplies the cell's colour."""
    if dots.min_row is None or dots.max_row is None:
        return
    bits, _ink_depth, cell_colour = dots.cells
    dots_ink = dots.ink
    dots_owner = dots.owner
    dots_kind = dots.kind
    dots_ink_depth = dots.ink_depth
    dots_colour = dots.colour
    dots_drawn_by = dots.drawn_by
    dots_spec = dots.spec
    dots_fog = dots.fog
    for row in range(dots.min_row, dots.max_row + 1):
        row_base = row * width
        y0_base = row * 4 * dots_w
        for col in range(width):
            cell = row_base + col
            if not bits[cell]:
                continue
            base0 = y0_base + col * 2
            winner = None
            contested = False
            sr = sg = sb = sf = sum_spec = max_spec = 0.0
            cnt = 0
            nonstick = False
            foreign = False
            for dy in range(4):
                k = base0 + dy * dots_w
                if dots_ink[k]:
                    owner = dots_owner[k]
                    if winner is None:
                        winner = owner
                    elif owner != winner:
                        contested = True
                        break
                    c = dots_colour[k]
                    sr += c[0]
                    sg += c[1]
                    sb += c[2]
                    sf += dots_fog[k]
                    sp = dots_spec[k]
                    sum_spec += sp
                    if sp > max_spec:
                        max_spec = sp
                    if dots_kind[k] != _STICK:
                        nonstick = True
                    if dots_drawn_by[k] != owner:
                        foreign = True
                    cnt += 1
                k1 = k + 1
                if dots_ink[k1]:
                    owner = dots_owner[k1]
                    if winner is None:
                        winner = owner
                    elif owner != winner:
                        contested = True
                        break
                    c = dots_colour[k1]
                    sr += c[0]
                    sg += c[1]
                    sb += c[2]
                    sf += dots_fog[k1]
                    sp = dots_spec[k1]
                    sum_spec += sp
                    if sp > max_spec:
                        max_spec = sp
                    if dots_kind[k1] != _STICK:
                        nonstick = True
                    if dots_drawn_by[k1] != owner:
                        foreign = True
                    cnt += 1
            if winner is None:
                continue
            if contested:
                inked = []
                counts: dict = {}
                nearest: dict = {}
                for dy in range(4):
                    base = base0 + dy * dots_w
                    for dx in (0, 1):
                        k = base + dx
                        if not dots_ink[k]:
                            continue
                        owner = dots_owner[k]
                        inked.append(k)
                        counts[owner] = counts.get(owner, 0) + 1
                        depth = dots_ink_depth[k]
                        if depth > nearest.get(owner, -math.inf):
                            nearest[owner] = depth
                if not inked:
                    continue
                winner = max(counts, key=lambda o: (counts[o], nearest[o]))
                sr = sg = sb = sf = sum_spec = max_spec = 0.0
                cnt = 0
                nonstick = False
                foreign = False
                for k in inked:
                    if dots_owner[k] == winner:
                        c = dots_colour[k]
                        sr += c[0]
                        sg += c[1]
                        sb += c[2]
                        sf += dots_fog[k]
                        sp = dots_spec[k]
                        sum_spec += sp
                        if sp > max_spec:
                            max_spec = sp
                        if dots_kind[k] != _STICK:
                            nonstick = True
                        if dots_drawn_by[k] != winner:
                            foreign = True
                        cnt += 1
            if not cnt:
                cell_colour[cell] = None
                continue
            cell_colour[cell] = _cell_final_colour(
                sr, sg, sb, sf, sum_spec, max_spec, cnt,
                background, truecolour, col, row, not nonstick, foreign)


def _resolve_picks(dots: _Dots, dots_w: int, width: int, cells, ring_dots) -> None:
    """A pick's ring owns every cell it touches: the cell keeps the ring's
    own dots and no others, in SELECTION_RGB."""
    bits, ink_depth, cell_colour = dots.cells
    for cell in cells:
        col, row = cell % width, cell // width
        x0, y0 = col * 2, row * 4
        keep = 0
        for dy in range(4):
            base = (y0 + dy) * dots_w + x0
            for dx in range(2):
                k = base + dx
                if not dots.ink[k]:
                    continue
                if k in ring_dots:
                    keep |= dots.ink[k]
                else:
                    dots.ink[k] = 0
                    dots.colour[k] = None
                    dots.ink_depth[k] = -math.inf
                    dots.depth[k] = -math.inf
                    dots.kind[k] = 0
                    dots.drawn_by[k] = None
                    dots.spec[k] = 0.0
                    dots.fog[k] = 0.0
        bits[cell] = keep
        ink_depth[cell] = math.inf if keep else -math.inf
        cell_colour[cell] = SELECTION_RGB if keep else None


def _refresh_cell(dots: _Dots, dots_w: int, width: int, cell: int, row: int, col: int) -> None:  # noqa: PLR0913
    """Recompute a cell's nearest ink after one of its dots changed, so a
    cell does not keep the depth or colour of a dot it no longer draws."""
    _bits, ink_depth, cell_colour = dots.cells
    best, colour = -math.inf, None
    base = row * 4 * dots_w + col * 2
    for ddy in range(4):
        i = base + ddy * dots_w
        for ddx in range(2):
            k = i + ddx
            if dots.ink_depth[k] > best:
                best, colour = dots.ink_depth[k], dots.colour[k]
    ink_depth[cell], cell_colour[cell] = best, colour


def _build_cells(dots: _Dots, dots_w: int, width: int) -> None:
    """Populate `dots.cells` in place over the active dot rows."""
    cells = dots.cells
    if cells is None or dots.min_row is None or dots.max_row is None:
        return
    r0, r1 = dots.min_row, dots.max_row
    bits, ink_depth, colour = cells
    c0, c1 = r0 * width, (r1 + 1) * width
    c_count = c1 - c0
    bits[c0:c1] = [0] * c_count
    ink_depth[c0:c1] = [-math.inf] * c_count
    colour[c0:c1] = [None] * c_count
    dots_ink = dots.ink
    dots_ink_depth = dots.ink_depth
    dots_colour = dots.colour
    for dy in range(r0 * 4, (r1 + 1) * 4):
        base = dy * dots_w
        cell_row = (dy >> 2) * width
        for dx in range(dots_w):
            k = base + dx
            bit = dots_ink[k]
            if not bit:
                continue
            cell = cell_row + (dx >> 1)
            bits[cell] |= bit
            if dots_ink_depth[k] >= ink_depth[cell]:
                ink_depth[cell], colour[cell] = dots_ink_depth[k], dots_colour[k]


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
                 "dots", "cell_bits", "cell_depth", "cell_colour",
                 "glyphs", "background", "truecolour", "active_rows",
                 "_qm_dots", "_env_dots")

    def __init__(self, width, height, dots_w, dots_h, scale, projected,  # noqa: PLR0913
                 truecolour: bool = True):
        self.width, self.height = width, height
        self.dots_w, self.dots_h = dots_w, dots_h
        self.scale = scale
        self.projected = projected
        self.background = (0, 0, 0)
        self.truecolour = truecolour
        size = width * height
        cells = ([0] * size, [-math.inf] * size, [None] * size)
        self.dots = _Dots(dots_w * dots_h, cells)
        self.cell_bits, self.cell_depth, self.cell_colour = cells
        self.glyphs: dict[int, tuple[str, Style, float]] = {}
        self.active_rows: tuple[int, int] | None = None
        self._qm_dots: _Dots | None = None
        self._env_dots: _Dots | None = None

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
        self.dots.clear(self.dots_w, self.width)
        self.glyphs.clear()
        self.active_rows = None

    def _see_through_layers(self) -> tuple[_Dots, _Dots]:
        """Lazily retain and recycle the two off-screen see-through layers."""
        size = self.dots_w * self.dots_h
        if self._qm_dots is None:
            self._qm_dots = _Dots(size)
        else:
            self._qm_dots.clear(self.dots_w, self.width)
        if self._env_dots is None:
            self._env_dots = _Dots(size)
        else:
            self._env_dots.clear(self.dots_w, self.width)
        return self._qm_dots, self._env_dots

    @property
    def depth(self):
        return self.dots.depth

    @property
    def ink(self):
        return self.dots.ink

    @property
    def colour(self):
        return self.dots.colour

    @property
    def owner(self):
        return self.dots.owner

    def dot_at(self, dx: int, dy: int):
        """`(depth, ink bit, colour, owner)` at a dot, or the background."""
        if not (0 <= dx < self.dots_w and 0 <= dy < self.dots_h):
            return (-math.inf, 0, None, None)
        k = dy * self.dots_w + dx
        return (self.depth[k], self.ink[k], self.colour[k], self.owner[k])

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
        """Each cell's `(character, style)`, row by row: exactly what
        `to_text` draws, so the pane can diff a new frame against the last
        one it painted."""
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

    def renderable(self, rows=None) -> FrameRenderable:
        """The cells as a renderable that preserves exact Rich styles."""
        return FrameRenderable(self.cells() if rows is None else rows)


def atom_at(frame: Frame | None, cell: tuple[int, int],  # noqa: C901
            cells: tuple[int, int]) -> int | None:
    """The atom a click at `cell` picks from the dot owner map, or None."""
    if frame is None:
        return None
    cols, rows = cells
    width, height = cell
    if not (0 <= width < cols and 0 <= height < rows):
        return None
    x0, y0 = width * 2, height * 4
    centre = [(x0, y0 + 1), (x0 + 1, y0 + 1), (x0, y0 + 2), (x0 + 1, y0 + 2)]
    front, front_depth = None, -math.inf
    for dx, dy in centre:
        if dy < frame.dots_h and dx < frame.dots_w:
            k = dy * frame.dots_w + dx
            if frame.owner[k] is not None and frame.depth[k] > front_depth:
                front, front_depth = frame.owner[k], frame.depth[k]
    if front is not None:
        return front
    votes: dict[int, int] = {}
    for dy in range(y0, min(y0 + 4, frame.dots_h)):
        for dx in range(x0, min(x0 + 2, frame.dots_w)):
            owner = frame.owner[dy * frame.dots_w + dx]
            if owner is not None:
                votes[owner] = votes.get(owner, 0) + 1
    if not votes:
        return None
    return min(votes, key=lambda i: (-votes[i], i))


def _compose(dots_w: int, out: _Dots, qm: _Dots, env: _Dots,
             background) -> None:
    """The see-through composite, dot by dot: where an environment dot is
    in front, it is mixed toward the QM dot behind it or the background; and
    the QM atom behind owns the dot so a QM atom under a host stick can still
    be picked and labelled."""
    if qm.min_row is None and env.min_row is None:
        return
    r0 = min(r for r in (qm.min_row, env.min_row) if r is not None)
    r1 = max(r for r in (qm.max_row, env.max_row) if r is not None)
    for dy in range(r0 * 4, (r1 + 1) * 4):
        base = dy * dots_w
        row_inked = False
        for dx in range(dots_w):
            k = base + dx
            qm_depth, env_depth = qm.depth[k], env.depth[k]
            if qm_depth == -math.inf and env_depth == -math.inf:
                continue
            row_inked = True
            if env_depth > qm_depth:
                colour = env.colour[k]
                if colour is not None:
                    behind = qm.colour[k] or qm.under[k] or background
                    colour = _mix(colour, behind, 1.0 - SEE_THROUGH_ALPHA)
                out.depth[k] = env_depth
                out.owner[k] = qm.owner[k] if qm_depth != -math.inf else env.owner[k]
                out.ink[k] = env.ink[k]
                out.colour[k] = colour
                out.ink_depth[k] = env_depth if env.ink[k] else -math.inf
                out.under[k] = colour
                out.kind[k] = env.kind[k]
                out.drawn_by[k] = env.drawn_by[k]
                out.spec[k] = 0.0
                out.fog[k] = env.fog[k]
            else:
                out.depth[k] = qm_depth
                out.owner[k] = qm.owner[k]
                out.ink[k] = qm.ink[k]
                out.colour[k] = qm.colour[k]
                out.ink_depth[k] = qm.ink_depth[k]
                out.under[k] = qm.under[k]
                out.kind[k] = qm.kind[k]
                out.drawn_by[k] = qm.drawn_by[k]
                out.spec[k] = qm.spec[k]
                out.fog[k] = qm.fog[k]
        if row_inked:
            out.touch_row(dy >> 2)


def _bond_cylinder(layer: _Dots, dots_w: int, dots_h: int, width: int,  # noqa: C901, PLR0912, PLR0913, PLR0915
                   x0f: float, y0f: float, x1f: float, y1f: float,
                   z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int,
                   bond_r_ang: float, scale: float, dot_aspect: float,
                   fog_amt_fn, background) -> None:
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
    br = bond_r_ang * scale
    inv_br = 1.0 / br
    pad_x = int(math.ceil(br)) + 1
    pad_y = int(math.ceil(br * dot_aspect)) + 1
    bx0 = max(0, int(math.floor(min(x0f, x1f))) - pad_x)
    bx1 = min(dots_w - 1, int(math.ceil(max(x0f, x1f))) + pad_x)
    by0 = max(0, int(math.floor(min(y0f, y1f))) - pad_y)
    by1 = min(dots_h - 1, int(math.ceil(max(y0f, y1f))) + pad_y)

    depth_buf = layer.depth
    owner_buf = layer.owner
    ink_buf = layer.ink
    ink_depth_buf = layer.ink_depth
    colour_buf = layer.colour
    under_buf = layer.under
    kind_buf = layer.kind
    drawn_by_buf = layer.drawn_by
    spec_buf = layer.spec
    fog_buf = layer.fog
    live = layer.cells is not None
    if live:
        cell_bits, cell_depth, cell_colour = layer.cells
    bg0, bg1, bg2 = background
    ra0, ra1, ra2 = rgb_a
    rb0, rb1, rb2 = rgb_b
    dz = z1 - z0
    half_len = 0.5 * seg_len
    for yy in range(by0, by1 + 1):
        ry_log = (yy - y0f) * inv_aspect
        ry_cell_log = ((yy & ~3) + 1.5 - y0f) * inv_aspect
        row_k = yy * dots_w
        cell_row_idx = yy >> 2
        cell_row = cell_row_idx * width
        row_y = yy & 3
        row_bits = (_BRAILLE_BITS[row_y], _BRAILLE_BITS[4 | row_y])
        row_inked = False
        for xx in range(bx0, bx1 + 1):
            rx = xx - x0f
            proj = rx * ux + ry_log * uy
            if proj < 0.0 or proj > seg_len:
                continue
            perp = rx * perpx + ry_log * perpy
            if abs(perp) > br:
                continue
            frac = perp * inv_br
            nz = math.sqrt(max(0.0, 1.0 - frac * frac))
            t = proj * inv_len
            z = z0 + dz * t + bond_r_ang * nz
            k = row_k + xx
            if z <= depth_buf[k]:
                continue
            row_inked = True
            diff_scale, spec_w = _shade_factors(perpx * frac, -perpy * frac, nz)
            proj_cell = ((xx & ~1) + 0.5 - x0f) * ux + ry_cell_log * uy
            if proj_cell <= half_len:
                r0, g0, b0, owner = ra0, ra1, ra2, owner_a
            else:
                r0, g0, b0, owner = rb0, rb1, rb2, owner_b
            dr = r0 * diff_scale
            dg = g0 * diff_scale
            db = b0 * diff_scale
            if dr > 255.0:
                dr = 255.0
            if dg > 255.0:
                dg = 255.0
            if db > 255.0:
                db = 255.0
            fa = fog_amt_fn(z, True)
            if fa > 0.0:
                u = 1.0 - fa
                col = (dr * u + bg0 * fa, dg * u + bg1 * fa, db * u + bg2 * fa)
            else:
                col = (dr, dg, db)
            depth_buf[k] = z
            owner_buf[k] = owner
            drawn_by_buf[k] = owner
            bit = row_bits[xx & 1]
            ink_buf[k] = bit
            ink_depth_buf[k] = z
            colour_buf[k] = col
            under_buf[k] = col
            kind_buf[k] = _STICK
            spec_buf[k] = spec_w * 0.35
            fog_buf[k] = fa
            if live:
                cell = cell_row + (xx >> 1)
                cell_bits[cell] |= bit
                if z >= cell_depth[cell]:
                    cell_depth[cell] = z
                    cell_colour[cell] = col
        if row_inked:
            layer.touch_row(cell_row_idx)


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
) -> Frame | None:
    """The braille dot buffer `render` turns into cells, or None when there
    is nothing to draw."""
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
    bg0, bg1, bg2 = background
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

    mid_depth = -(view.pan[0] * forward[0] + view.pan[1] * forward[1]
                  + view.pan[2] * forward[2])
    near, far = mid_depth + (radius + pad), mid_depth - (radius + pad)
    span_depth = near - far

    def fog_amount(depth: float, qm: bool) -> float:
        if not view.fog or span_depth <= 1e-9:
            return 0.0
        t = (near - depth) / span_depth
        if t <= 0.0:
            return 0.0
        if t >= 1.0:
            t = 1.0
        return FOG * (t ** _FOG_POWER) if qm else HOST_FOG * (t ** HOST_FOG_POWER)

    def fogged(rgb, depth: float, qm: bool):
        amount = fog_amount(depth, qm)
        return _mix(rgb, background, amount)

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
    # stick dots fail the depth check immediately without cell refreshes.
    live = qm_dots.cells is not None
    for i in sorted(range(n), key=lambda k: -projected[k][2]):
        if not visible[i] or not is_qm[i]:
            continue
        element = atoms[i][0]
        atom_depth = projected[i][2]
        r = atom_radius(element, representation, has_bond[i])
        if r is None:
            continue
        R = r * scale
        base_r, base_g, base_b = element_rgb(element)
        atom_fog = fog_amount(atom_depth, True)
        u_fog = 1.0 - atom_fog
        f_bg0, f_bg1, f_bg2 = bg0 * atom_fog, bg1 * atom_fog, bg2 * atom_fog
        _radius, reach, rows = _disc(int(round(R * 10.0)), dot_aspect)
        reach_y = int(math.ceil(_radius * dot_aspect))
        cxi, cyi = int(round(projected[i][0])), int(round(projected[i][1]))
        if live and reach <= cxi < dots_w - reach and reach_y <= cyi < dots_h - reach_y:
            depth_buf, owner_buf = qm_dots.depth, qm_dots.owner
            ink_buf, ink_depth = qm_dots.ink, qm_dots.ink_depth
            colour_buf, under_buf = qm_dots.colour, qm_dots.under
            kind_buf, drawn_by_buf = qm_dots.kind, qm_dots.drawn_by
            spec_buf, fog_buf = qm_dots.spec, qm_dots.fog
            cell_bits, cell_depth, cell_colour = (
                frame.cell_bits, frame.cell_depth, frame.cell_colour)
            for dy, inside, ring in rows:
                yy = cyi + dy
                base = yy * dots_w + cxi
                cell_row_idx = yy >> 2
                cell_row = cell_row_idx * width
                row_y = yy & 3
                row_bits = (_BRAILLE_BITS[row_y], _BRAILLE_BITS[4 | row_y])
                row_inked = False
                for dx, factor, diff_scale, spec_w in inside:
                    k = base + dx
                    z = atom_depth + r * factor
                    if z > depth_buf[k]:
                        row_inked = True
                        depth_buf[k] = z
                        owner_buf[k] = i
                        drawn_by_buf[k] = i
                        xx = cxi + dx
                        cell = cell_row + (xx >> 1)
                        if ink_depth[k] != -math.inf:
                            cell_bits[cell] &= ~ink_buf[k]
                            previous = ink_depth[k]
                            ink_buf[k] = 0
                            ink_depth[k] = -math.inf
                            colour_buf[k] = None
                            if previous >= cell_depth[cell]:
                                _refresh_cell(frame.dots, dots_w, width, cell,
                                              cell_row_idx, xx >> 1)
                        dr = base_r * diff_scale
                        dg = base_g * diff_scale
                        db = base_b * diff_scale
                        if dr > 255.0:
                            dr = 255.0
                        if dg > 255.0:
                            dg = 255.0
                        if db > 255.0:
                            db = 255.0
                        col = (dr * u_fog + f_bg0, dg * u_fog + f_bg1, db * u_fog + f_bg2)
                        bit = row_bits[xx & 1]
                        ink_buf[k] = bit
                        ink_depth[k] = z
                        colour_buf[k] = col
                        under_buf[k] = col
                        kind_buf[k] = _FILL
                        spec_buf[k] = spec_w
                        fog_buf[k] = atom_fog
                        cell_bits[cell] |= bit
                        if z >= cell_depth[cell]:
                            cell_depth[cell] = z
                            cell_colour[cell] = col
                for dx, diff_scale, spec_w in ring:
                    k = base + dx
                    if atom_depth > depth_buf[k]:
                        row_inked = True
                        depth_buf[k] = atom_depth
                        owner_buf[k] = i
                        drawn_by_buf[k] = i
                        xx = cxi + dx
                        cell = cell_row + (xx >> 1)
                        dr = base_r * diff_scale
                        dg = base_g * diff_scale
                        db = base_b * diff_scale
                        if dr > 255.0:
                            dr = 255.0
                        if dg > 255.0:
                            dg = 255.0
                        if db > 255.0:
                            db = 255.0
                        col = (dr * u_fog + f_bg0, dg * u_fog + f_bg1, db * u_fog + f_bg2)
                        bit = row_bits[xx & 1]
                        ink_buf[k] = bit
                        ink_depth[k] = atom_depth
                        colour_buf[k] = col
                        under_buf[k] = col
                        kind_buf[k] = _RING
                        spec_buf[k] = spec_w
                        fog_buf[k] = atom_fog
                        cell_bits[cell] |= bit
                        if atom_depth >= cell_depth[cell]:
                            cell_depth[cell] = atom_depth
                            cell_colour[cell] = col
                if row_inked:
                    qm_dots.touch_row(cell_row_idx)
        else:
            for dy, inside, ring in rows:
                yy = cyi + dy
                if not 0 <= yy < dots_h:
                    continue
                for dx, factor, diff_scale, spec_w in inside:
                    dr = min(255.0, base_r * diff_scale)
                    dg = min(255.0, base_g * diff_scale)
                    db = min(255.0, base_b * diff_scale)
                    col = (dr * u_fog + f_bg0, dg * u_fog + f_bg1, db * u_fog + f_bg2)
                    qm_dots.plot(dots_w, dots_h, cxi + dx, yy, atom_depth + r * factor,
                                 col, i, kind=_FILL, spec=spec_w, fog=atom_fog)
                for dx, diff_scale, spec_w in ring:
                    dr = min(255.0, base_r * diff_scale)
                    dg = min(255.0, base_g * diff_scale)
                    db = min(255.0, base_b * diff_scale)
                    col = (dr * u_fog + f_bg0, dg * u_fog + f_bg1, db * u_fog + f_bg2)
                    qm_dots.plot(dots_w, dots_h, cxi + dx, yy, atom_depth,
                                 col, i, kind=_RING, spec=spec_w, fog=atom_fog)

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
                if use_cyl and drawing == (SOLID,):
                    _bond_cylinder(
                        qm_dots, dots_w, dots_h, width,
                        projected[i][0], projected[i][1],
                        projected[j][0], projected[j][1],
                        projected[i][2], projected[j][2],
                        colours[0], colours[1], i, j,
                        _BOND_RADIUS_ANG, scale, dot_aspect,
                        fog_amount, background,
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
                  projected[j][2], colours[0], colours[1], i, j, qm_bond, fogged,
                  fog_amount, drawing)
    else:
        for i, j in pairs:
            if not (visible[i] and visible[j]) or (is_qm[i] and is_qm[j]):
                continue
            colours = (_desaturate(element_rgb(atoms[i][0])),
                       _desaturate(element_rgb(atoms[j][0])))
            drawing = order_lines(order_value(bond_orders, i, j))
            _bond(env_dots, dots_w, dots_h, int(projected[i][0]), int(projected[i][1]),
                  int(projected[j][0]), int(projected[j][1]), projected[i][2],
                  projected[j][2], colours[0], colours[1], i, j, False, fogged,
                  fog_amount, drawing)

    if see_through:
        _compose(dots_w, frame.dots, qm_dots, env_dots, background)
    else:
        _apply_depth_ao(frame.dots, dots_w, dots_h, span_depth)
    if group:
        _tint_group(frame.dots, group, dots_w)
    if see_through:
        _build_cells(frame.dots, dots_w, width)

    _resolve_cells(frame.dots, dots_w, width, background, truecolour=truecolour)
    if frame.dots.min_row is not None and frame.dots.max_row is not None:
        frame.active_rows = (frame.dots.min_row, frame.dots.max_row)

    if (view.show_labels or view.show_distances) and frame.active_rows is not None:
        r0, r1 = frame.active_rows
        start, end = r0 * 4 * dots_w, (r1 + 1) * 4 * dots_w
        dot_owner = frame.dots.owner
        dot_ink = frame.dots.ink
        drawn = {dot_owner[k] for k in range(start, end)
                 if dot_ink[k] and dot_owner[k] is not None}
    else:
        drawn = set()

    def atom_label(index: int) -> str:
        labels = view.atom_labels
        return str(index if labels is None else labels.get(index, index))

    if view.show_labels:
        label_style = _style(LABEL_RGB, background, truecolour)
        for i in range(n):
            if not visible[i] or not is_qm[i] or i in picked or i not in drawn:
                continue
            row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
            if 0 <= row < height:
                _put_glyph(frame, width, height, row, col, atom_label(i),
                           label_style, math.inf)

    if view.show_distances:
        dist_style = _style(DISTANCE_RGB, background, truecolour)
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

    pick_cells: set[int] = set()
    pick_dots: set[int] = set()
    if picked:
        label_style = _style(LABEL_RGB, background, truecolour)
        for i in range(n):
            if i not in picked:
                continue
            element = atoms[i][0]
            r = max(PICK_RING_MIN_DOTS,
                    SELECTION_RING_SCALE * BALL_SCALE
                    * VDW_RADII.get(element, DEFAULT_VDW_RADIUS) * scale)
            _radius, _reach, rows = _disc(int(round(r * 10.0)), dot_aspect)
            cxi, cyi = int(round(projected[i][0])), int(round(projected[i][1]))
            for dy, _inside, ring in rows:
                for dx, _ds, _sw in ring:
                    x, y = cxi + dx, cyi + dy
                    frame.dots.plot(dots_w, dots_h, x, y, math.inf,
                                    SELECTION_RGB, i, owns=False)
                    if 0 <= x < dots_w and 0 <= y < dots_h:
                        pick_dots.add(y * dots_w + x)
                        pick_cells.add((y >> 2) * width + (x >> 1))
            row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
            _put_glyph(frame, width, height, row, col, atom_label(i),
                       label_style, math.inf)
    if pick_cells:
        _resolve_picks(frame.dots, dots_w, width, pick_cells, pick_dots)
        if frame.dots.min_row is not None and frame.dots.max_row is not None:
            frame._touch_row(frame.dots.min_row)
            frame._touch_row(frame.dots.max_row)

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
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int, qm: bool,
          fogged, fog_amt_fn, drawing=(SOLID,)) -> None:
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
              rgb_a, rgb_b, owner_a, owner_b, qm, fogged, fog_amt_fn, kind == DASHED)


def _line(layer: _Dots, dots_w: int, dots_h: int, x0: int, y0: int, x1: int, y1: int,  # noqa: PLR0913
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int, qm: bool,
          fogged, fog_amt_fn, dashed: bool) -> None:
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
                colour = fogged(rgb_a, depth, qm)
                owner = owner_a
            else:
                colour = fogged(rgb_b, depth, qm)
                owner = owner_b
            layer.plot(dots_w, dots_h, x0, y0, depth, colour, owner,
                       kind=_STICK, fog=fog_amt_fn(depth, qm))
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
