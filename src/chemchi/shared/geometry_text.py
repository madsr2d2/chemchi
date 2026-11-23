"""The molecule as text: depth-ordered filled atoms and braille bonds.

This is the geometry pane: ordinary cell updates -- about 12-27 KB of
256-colour a frame, measured at 30 to 600 atoms -- so it rotates as fast as
the link carries text, in tmux, screen, mosh, a plain xterm, or an ssh
session through anything that strips escapes.

Same camera as `core.geometry` describes (`camera_basis`), the same bond
rule, the same radii, colours, contrast rule, fog amounts, light and shading
terms (`core.geometry`) and the same framing sphere, so the pane and a
`snapshot` of the same view show the same bonds, the same way up, in the
same place and lit the same. Orthographic, framed on the circumscribed
sphere, so no rotation pushes an atom out of the pane.

Each cell is a 2x4 grid of braille dots. A dot carries a depth and a colour,
and a nearer dot replaces a farther one, so an atom's filled disc and ring
hide what lies behind them; with see-through on, the environment layer is a
second buffer composited under the QM one, ghosted toward whatever lies
behind it. Every atom is a filled ball -- a one-dot ring around an inked
disc, shaded in three diffuse steps with a specular highlight, each dot from
its own surface normal so the ball reads as a lit surface -- however small it
is drawn: an atom under a dot across is that one dot, never a glyph, so the
pane draws no character that is not a label. The dot buffer is `render_dots`'
`Frame`: `render` only turns it into cells, and the pane's click reads the
same buffer's owner map.

A cell is one character and so one colour, which eight dots cannot always
agree on. `_resolve_cells` settles it: the atom that owns most of a cell's
inked dots keeps the cell and the other atoms' dots in it are left out, so
a nearer atom never repaints the circle of the atom behind it in its own
colour. The cell's colour is the mean of the ink it keeps, snapped to its
owner's ladder of three diffuse steps and a specular highlight with 2x2
cell-space Bayer dithering across transition bands, so a rim blends its ring
and its fill; a cell inked only by bond sticks, or holding a see-through
ghost's dot, keeps its unsnapped mean. The price is that the loser's ring has
a gap where the two shared a cell. Keeping single-owner foreground-only cells
is required by the 25,600-byte full-repaint wire budget (ADR 0047): colouring
contested overlap cells with a 256-colour loser background (`48;5;N`) was
measured on the 133-atom 100x40 pane at 28,053 bytes in CPK and 30,311 bytes
in vdW, compared with 25,389 bytes in CPK and 23,799 bytes in vdW for
single-owner foreground-only cells.

Pure Python plus Rich: no numpy. The bond search bins atoms into a grid of
cells sized by the longest bond the geometry's elements can make, so it is
linear in the atom count rather than quadratic -- 300 atoms is ~2,000
distance checks, not 45,000.
"""
from __future__ import annotations

import functools
import math

from rich._palettes import EIGHT_BIT_PALETTE
from rich.color import Color, ColorType
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from ..core.bondorders import DASHED, SOLID, lines as order_lines, order as order_value
# The lighting terms and every colour are the shared drawing facts
# (`core.geometry`): a fill dot's four tones are built from this ambient and
# diffuse, its step from this light and half-vector, and a distance
# label is the shared distance colour.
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
_STYLES: dict[tuple[str, str], Style] = {}
_STYLE_BY_RGB: dict[tuple, Style] = {}


def _style(colour, background) -> Style:
    """The Rich style for one pane colour over `background`.

    A colour is written as the nearest entry of the terminal's 256-colour
    palette, so a run costs `38;5;N` rather than a truecolour triplet. The
    exception is a colour whose nearest entry is the background's own: that
    colour would vanish into the pane, so it keeps its truecolour. Every dot,
    label and pick ring style goes through here, which is why this is the
    module's only `Style` construction site."""
    rgb_key = (colour, background)
    style = _STYLE_BY_RGB.get(rgb_key)
    if style is not None:
        return style
    background_key = _hex(background)
    key = (_hex(colour), background_key)
    style = _STYLES.get(key)
    if style is None:
        rgb = tuple(max(0, min(255, int(round(c)))) for c in colour)
        index = EIGHT_BIT_PALETTE.match(rgb)
        if index == EIGHT_BIT_PALETTE.match(
                tuple(max(0, min(255, int(round(c)))) for c in background)):
            colour_value = key[0]
        else:
            colour_value = Color(name=f"color({index})", type=ColorType.EIGHT_BIT,
                                 number=index, triplet=EIGHT_BIT_PALETTE[index])
        style = _STYLES[key] = Style(color=colour_value)
    if len(_STYLE_BY_RGB) >= 4096:
        _STYLE_BY_RGB.clear()
    _STYLE_BY_RGB[rgb_key] = style
    return style


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def _desaturate(rgb) -> tuple[float, float, float]:
    grey = sum(rgb) / 3.0
    return tuple(c * (1.0 - ENV_DESATURATE) + grey * ENV_DESATURATE for c in rgb)


def _mix(rgb, other, amount):
    if amount <= 0.0:
        return rgb
    return tuple(c * (1.0 - amount) + b * amount for c, b in zip(rgb, other))


# One packed ink tally per inked dot so the fill loop records it with a single
# store, and a cell's tally is the sum of its dots'. The per-dot colours
# are 8-bit sRGB and a cell holds at most eight dots, so each channel's sum
# fits in twelve bits; above the colour sums live two 4-bit counts -- the dots
# that are not bond sticks, and the dots drawn by an atom other than their
# owner -- which decide the two unsnapped cases without scanning the cell again.
_PACK_BITS = 12
_PACK_MASK = (1 << _PACK_BITS) - 1
_NONSTICK_AT = 3 * _PACK_BITS
_FOREIGN_AT = _NONSTICK_AT + 4
_NONSTICK_BIT = 1 << _NONSTICK_AT
_FOREIGN_BIT = 1 << _FOREIGN_AT
_FLAG_MASK = 0xF


def _pack(colour) -> int:
    """A colour's 8-bit channels packed into one integer, for the ink sums."""
    return (int(round(colour[0]))
            | (int(round(colour[1])) << _PACK_BITS)
            | (int(round(colour[2])) << (2 * _PACK_BITS)))


# The four tones a filled atom is drawn in are built from the shared lighting
# terms in `core.geometry`: the light, ambient, diffuse, specular and
# shininess every ball in the picture is shaded with.
#
# A fill dot's surface normal is the disc's own: `(dx / R, -(dy/aspect) / R,
# factor)`, the factor `_disc` returns. The dot takes the nearest of the three
# diffuse steps to `max(0, n . LIGHT)`, or the specular step when the shared
# specular term, `SPECULAR * max(0, n . HALF_VECTOR) ** SHININESS`, reaches
# two thirds of SPECULAR. The
# vertical offset is divided by the dot aspect so a stretched cell keeps the
# light in the upper left.
#
# The ladder is a per-atom tuple: `c * AMBIENT`, `c * (AMBIENT + DIFFUSE/2)`,
# `c` (the light's full strength is AMBIENT + DIFFUSE) and `mix(c, white,
# 0.55)`. Quantising to four tones instead of shading each dot continuously is
# what keeps a full repaint inside the pane's byte budget.
#
# The `_disc` cache carries the step, so no `pow` or dot product runs per dot
# per frame.
_DIFFUSE_STEPS = (AMBIENT, AMBIENT + DIFFUSE / 2.0, AMBIENT + DIFFUSE)
_SPECULAR_AT = SPECULAR * 2.0 / 3.0
_LIGHT_XY = math.hypot(LIGHT[0], LIGHT[1])
_BAYER_2X2 = ((-0.375, 0.125), (0.375, -0.125))
_DITHER_BAND = 0.5


def _snap_ladder(mean, ladder, col: int, row: int):
    """Snap `mean` to `ladder` using deterministic 2x2 cell-space Bayer
    dithering across transition zones between adjacent ladder tones."""
    best_i, best_gap = 0, None
    second_i, second_gap = 0, None
    for idx, tone in enumerate(ladder):
        gap = ((mean[0] - tone[0]) ** 2 + (mean[1] - tone[1]) ** 2
               + (mean[2] - tone[2]) ** 2)
        if best_gap is None or gap < best_gap:
            second_i, second_gap = best_i, best_gap
            best_i, best_gap = idx, gap
        elif second_gap is None or gap < second_gap:
            second_i, second_gap = idx, gap
    lo_i, hi_i = (best_i, second_i) if best_i < second_i else (second_i, best_i)
    lo, hi = ladder[lo_i], ladder[hi_i]
    dx, dy, dz = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    seg2 = dx * dx + dy * dy + dz * dz
    if seg2 <= 1e-9:
        return ladder[best_i]
    t = ((mean[0] - lo[0]) * dx + (mean[1] - lo[1]) * dy
         + (mean[2] - lo[2]) * dz) / seg2
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    biased = t + _BAYER_2X2[row & 1][col & 1] * _DITHER_BAND
    return hi if biased >= 0.5 else lo


def _ladder(rgb):
    """The four tones a filled atom of colour `rgb` is drawn in."""
    return (tuple(c * _DIFFUSE_STEPS[0] for c in rgb),
            tuple(c * _DIFFUSE_STEPS[1] for c in rgb),
            rgb,
            _mix(rgb, (255.0, 255.0, 255.0), 0.55))


def _step(nx: float, ny: float, nz: float) -> int:
    """The ladder step of a dot whose unit surface normal is `(nx, ny, nz)`:
    the nearest diffuse step to its diffuse term, or the specular step when
    the shared specular term, `SPECULAR * (n . HALF_VECTOR) ** SHININESS`,
    reaches two thirds of SPECULAR."""
    specular = nx * HALF_VECTOR[0] + ny * HALF_VECTOR[1] + nz * HALF_VECTOR[2]
    if specular > 0.0 and SPECULAR * specular ** SHININESS >= _SPECULAR_AT:
        return 3
    diffuse = nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]
    if diffuse <= _DIFFUSE_STEPS[0]:
        return 0
    if diffuse >= _DIFFUSE_STEPS[2]:
        return 2
    return min(range(3), key=lambda step: abs(_DIFFUSE_STEPS[step] - diffuse))


def _tint_group(dots: "_Dots", group, dots_w: int) -> None:
    """Mix every dot a group atom owns `GROUP_TINT` toward `GROUP_RGB`, once.

    It runs after the see-through composite and before the picks: the tint is
    one affine mix of the colour that was actually drawn, not a tint per layer
    before they were composited."""
    if dots.min_row is None or dots.max_row is None:
        return
    start = dots.min_row * 4 * dots_w
    end = (dots.max_row + 1) * 4 * dots_w
    for k in range(start, end):
        owner = dots.owner[k]
        if owner in group:
            colour = dots.colour[k]
            if colour is not None:
                tinted = _mix(colour, GROUP_RGB, GROUP_TINT)
                dots.colour[k] = tinted
                dots.under[k] = tinted


@functools.lru_cache(maxsize=512)
def _disc(tenths: int, aspect: float = 1.0):
    """The dots of a filled disc of radius `tenths / 10` dots, one row at a
    time: `(dy, ((dx, surface factor, tone step), ...), ((dx, ring step), ...))`.
    The first tuple of a row is the inside, inked at the sphere's surface depth
    and in one of the atom's four tones; the second the one-dot ring, shaded by
    projected 2D light alignment onto steps 0..2 for filled spheres (`radius >= 1.0`)
    and step 2 for sub-1-dot specks. Cached per tenth of a dot and per dot aspect,
    because a rocking frame redraws the same radii every time and the trigonometry
    -- and the tone step, which needs a `pow` -- is what vdW's big discs would
    otherwise repeat dot by dot.

    `aspect` is the dot width / dot height, so the circle stays round
    on screen: `R` dots across and `R * aspect` dots down, with the inside's
    distance measured in dot widths. The tone step is the dot's own surface
    normal, `(dx / R, -(dy/aspect) / R, factor)`, which division by the
    aspect keeps lit from the upper left however the cell stretches. A radius
    under one dot has no inside at all -- every dot it can reach is ring -- so
    the smallest disc is a single dot at the atom's centre."""
    radius = tenths / 10.0
    reach = int(math.ceil(radius))
    reach_rows = int(math.ceil(radius * aspect))
    rows = []
    for dy in range(-reach_rows, reach_rows + 1):
        logical = dy / aspect
        inside = []
        ring = []
        for dx in range(-reach, reach + 1):
            d = math.hypot(dx, logical)
            if d > radius:
                continue
            if d >= radius - 1.0:
                if radius < 1.0 or not _LIGHT_XY:
                    ring_step = 2
                else:
                    rim_dot = ((dx / radius) * LIGHT[0]
                               + (-logical / radius) * LIGHT[1]) / _LIGHT_XY
                    ring_step = 2 if rim_dot >= 0.0 else (1 if rim_dot >= -0.5 else 0)
                ring.append((dx, ring_step))
            else:
                factor = math.sqrt(1.0 - (d / radius) ** 2)
                inside.append((dx, factor,
                               _step(dx / radius, -logical / radius, factor)))
        if inside or ring:
            rows.append((dy, tuple(inside), tuple(ring)))
    return radius, reach, tuple(rows)


# What drew a dot: an atom's ring, the fill inside it, or a bond stick.
# A fill dot rides along with its atom's ring and stick but does not vote
# in the one-owner count.
_RING, _FILL, _STICK = 1, 2, 3


def _tally(colour, kind: int, owner, drawn_by) -> int:
    """One inked dot's packed ink tally: its colour's channels, the non-stick
    count when `kind` says the dot is not a bond stick, and the foreign count
    when `drawn_by` is not the dot's `owner` (the see-through ghost's stick in
    front of a QM atom). The cell rule reads both counts out of the sum."""
    packed = _pack(colour)
    if kind != _STICK:
        packed |= _NONSTICK_BIT
    if drawn_by != owner:
        packed |= _FOREIGN_BIT
    return packed


class _Dots:
    """One layer's braille dots: the nearest depth at each dot and, where
    there is ink, its braille bit, colour, owner and what drew it.

    `cells` is None for an off-screen layer. A live layer (`cells` set) also
    keeps the per-cell arrays up to date on every plot: the braille bits, the
    nearest ink's depth, a colour that `_resolve_cells` replaces with the mean
    of the ink, and the cell's packed ink tally, added as a dot is
    inked and taken back when it is cleared or overwritten, so the mean is a
    division at read time and not a pass over the frame. Each inked dot keeps
    its own tally too, which is what leaves the sum with it. The see-through
    path builds the cells and their sums once after compositing instead. The
    number of inked dots is the braille bits' count, since each dot has its
    own bit. `drawn_by` is the atom whose ink a dot is: under see-through the
    composite gives the QM atom behind ownership of an environment stick's
    dot, but the stick still belongs to the environment atom, and the cell
    rule must see that."""

    __slots__ = ("depth", "ink", "colour", "owner", "ink_depth", "under", "cells",
                 "kind", "drawn_by", "tally", "min_row", "max_row")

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
        # Each inked dot's packed tally, so an overwritten or cleared dot
        # leaves its cell's ink sum without the colour being packed again.
        self.tally = [0] * size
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
        self.tally[d0:d1] = [0] * d_count
        if self.cells is not None:
            c0 = r0 * width
            c1 = (r1 + 1) * width
            c_count = c1 - c0
            bits, ink_depth, cell_colour, ink_sums = self.cells
            bits[c0:c1] = [0] * c_count
            ink_depth[c0:c1] = [-math.inf] * c_count
            cell_colour[c0:c1] = [None] * c_count
            ink_sums[c0:c1] = [0] * c_count
        self.min_row = self.max_row = None

    def plot(self, dots_w: int, dots_h: int, dx: int, dy: int, depth: float,  # noqa: PLR0913
             colour, owner, ink: bool = True, under=None, owns: bool = True,
             kind: int = 0, drawn_by=None, tally=None) -> None:
        """Ink or clear the dot at `(dx, dy)`, nearer ink winning.

        `tally` is the dot's packed tally when the caller already has it (a
        stick's cached pack, an atom's tone); otherwise `_tally` builds it."""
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
            if tally is None:
                tally = _tally(colour, kind, owner, actual)
            if self.cells is not None:
                bits, ink_depth, cell_colour, ink_sums = self.cells
                width = dots_w // 2
                cell = (dy >> 2) * width + (dx >> 1)
                bits[cell] |= bit
                # `tally` replaces this dot's own tally, which is 0 when the
                # dot held no ink, so the sum stays the ink the cell holds.
                ink_sums[cell] += tally - self.tally[k]
                if depth >= ink_depth[cell]:
                    ink_depth[cell], cell_colour[cell] = depth, colour
            self.ink[k] = bit
            self.ink_depth[k] = depth
            self.colour[k] = colour
            self.under[k] = colour
            self.kind[k] = kind
            self.drawn_by[k] = actual
            self.tally[k] = tally
            return
        previous = self.ink_depth[k]
        self.ink[k] = 0
        self.ink_depth[k] = -math.inf
        self.colour[k] = None
        self.under[k] = under
        self.kind[k] = 0
        self.drawn_by[k] = None
        if self.cells is not None and previous != -math.inf:
            bits, ink_depth, cell_colour, ink_sums = self.cells
            width = dots_w // 2
            cell = (dy >> 2) * width + (dx >> 1)
            bits[cell] &= ~bit
            ink_sums[cell] -= self.tally[k]
            if previous >= ink_depth[cell]:
                _refresh_cell(self, dots_w, width, cell, dy >> 2, dx >> 1)
        self.tally[k] = 0



def _resolve_cells(dots: _Dots, dots_w: int, width: int,  # noqa: C901, PLR0912, PLR0915
                   ladders=None) -> None:
    """One owner per cell, and the cell's colour from the mean of its ink.

    A braille cell is one character, so it carries one colour, and a cell
    that holds two atoms' dots has to give one of them up. The atom with the
    most dots in the cell keeps it -- a tie goes to the nearer one -- so the
    loser loses those dots instead of its colour, and a cell never paints one
    atom's dots in another atom's colour. That owner rule and its tie-break
    are unchanged, so picking, the owner map and the loser's gap are unchanged
    too.

    The colour is the mean of the kept dots' 8-bit sRGB colours, snapped to
    the nearest ladder tone. `ladders[owner]` is that owner's ladder,
    built once per atom per frame; a cell whose owner has no ladder -- an
    environment atom, which draws only sticks -- keeps its mean. Two cases
    keep the unsnapped mean: a cell whose ink is only bond sticks (a bond has
    no surface to shade), and a cell holding a dot drawn by an atom other
    than its owner (the see-through ghost, whose mix must survive). A ring
    cell lands on a ring-like tone from the mean alone, with no special case.

    Each cell keeps its packed ink tally as its dots are plotted, cleared and
    overwritten, so the mean is a division here rather than a pass over the
    frame; a loser's tally leaves the cell with its dot. A cell whose dots all
    belong to one atom is settled by the scan for a second owner alone, so
    only the contested cells pay for the vote.

    The losers keep their owner -- the owner map still says whose dot it is
    -- but lose their depth: nothing is drawn there any more, so they no
    longer occlude and the picker no longer names them.
    """
    if dots.min_row is None or dots.max_row is None:
        return
    bits, ink_depth, cell_colour, ink_sums = dots.cells
    dots_ink = dots.ink
    dots_owner = dots.owner
    dots_kind = dots.kind
    dots_ink_depth = dots.ink_depth
    dots_depth = dots.depth
    dots_colour = dots.colour
    dots_drawn_by = dots.drawn_by
    dots_tally = dots.tally
    for row in range(dots.min_row, dots.max_row + 1):
        row_base = row * width
        y0_base = row * 4 * dots_w
        for col in range(width):
            cell = row_base + col
            cell_bits = bits[cell]
            if not cell_bits:
                continue
            base0 = y0_base + col * 2
            # One pass for the common cell, whose eight dots all belong to one
            # atom: that atom owns it and the cell's sum is already the sum of
            # the dots' tallies. Only a contested cell pays for the vote.
            winner = None
            contested = False
            for dy in range(4):
                k = base0 + dy * dots_w
                if dots_ink[k]:
                    owner = dots_owner[k]
                    if winner is None:
                        winner = owner
                    elif owner != winner:
                        contested = True
                        break
                k1 = k + 1
                if dots_ink[k1]:
                    owner = dots_owner[k1]
                    if winner is None:
                        winner = owner
                    elif owner != winner:
                        contested = True
                        break
            if winner is None:
                continue
            if contested:
                inked = []
                counts = {}
                nearest = {}
                for dy in range(4):
                    base = base0 + dy * dots_w
                    for dx in (0, 1):
                        k = base + dx
                        if not dots_ink[k]:
                            continue
                        owner = dots_owner[k]
                        inked.append(k)
                        # The fill rides along with its atom's ring and stick
                        # dots but does not vote: the one-owner rule still
                        # counts the same dots it counted before the fill
                        # existed, so a filled atom cannot win a cell from a
                        # nearer bond just by having more interior ink.
                        counts[owner] = counts.get(owner, 0) + (
                            0 if dots_kind[k] == _FILL else 1)
                        depth = dots_ink_depth[k]
                        if depth > nearest.get(owner, -math.inf):
                            nearest[owner] = depth
                if not inked:
                    continue
                winner = max(counts, key=lambda owner: (counts[owner], nearest[owner]))
                keep_bits = 0
                keep_depth = -math.inf
                for k in inked:
                    if dots_owner[k] == winner:
                        keep_bits |= dots_ink[k]
                        if dots_ink_depth[k] > keep_depth:
                            keep_depth = dots_ink_depth[k]
                    else:
                        # The dot takes its tally out of the cell's sum.
                        ink_sums[cell] -= dots_tally[k]
                        dots_ink[k] = 0
                        dots_colour[k] = None
                        dots_ink_depth[k] = -math.inf
                        dots_depth[k] = -math.inf
                        dots_kind[k] = 0
                        dots_drawn_by[k] = None
                        dots_tally[k] = 0
                cell_bits = keep_bits
                bits[cell] = keep_bits
                ink_depth[cell] = keep_depth
            dots_kept = cell_bits.bit_count()
            if not dots_kept:
                cell_colour[cell] = None
                continue
            ink_sum = ink_sums[cell]
            mean = (int(round((ink_sum & _PACK_MASK) / dots_kept)),
                    int(round(((ink_sum >> _PACK_BITS) & _PACK_MASK) / dots_kept)),
                    int(round(((ink_sum >> (2 * _PACK_BITS)) & _PACK_MASK)
                              / dots_kept)))
            ladder = (None if ladders is None or winner is None
                      else ladders[winner])
            nonstick = (ink_sum >> _NONSTICK_AT) & _FLAG_MASK
            foreign = (ink_sum >> _FOREIGN_AT) & _FLAG_MASK
            if ladder is None or not nonstick or foreign:
                cell_colour[cell] = mean
            else:
                cell_colour[cell] = _snap_ladder(mean, ladder, col, row)



def _resolve_picks(dots: _Dots, dots_w: int, width: int, cells, ring_dots) -> None:
    """A pick's ring owns every cell it touches: the cell keeps the ring's
    own dots and no others, in SELECTION_RGB.

    The ring is drawn last and at infinite depth, so it already wins its
    cells; but a cell also holds whatever the ring crosses -- an atom's
    ring, a bond, a filled ball -- and those dots were then painted in the
    pick's cyan, which turned the ring into a wash over the picture. Here
    they are left out, as `_resolve_cells` leaves out the atom that loses a
    cell, so the cyan draws a clean ring.

    The dots left out keep their owner, so the pane's click still answers
    the atom under the ring, and lose their depth, so they neither occlude
    nor win the pick.
    """
    bits, ink_depth, cell_colour, ink_sums = dots.cells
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
                    # The dot takes its tally out of the cell's sum, as a
                    # loser does in `_resolve_cells`.
                    ink_sums[cell] -= dots.tally[k]
                    dots.ink[k] = 0
                    dots.colour[k] = None
                    dots.ink_depth[k] = -math.inf
                    dots.depth[k] = -math.inf
                    dots.kind[k] = 0
                    dots.drawn_by[k] = None
                    dots.tally[k] = 0
        bits[cell] = keep
        ink_depth[cell] = math.inf if keep else -math.inf
        cell_colour[cell] = SELECTION_RGB if keep else None


def _refresh_cell(dots: _Dots, dots_w: int, width: int, cell: int, row: int, col: int) -> None:  # noqa: PLR0913
    """Recompute a cell's nearest ink after one of its dots changed, so a
    cell does not keep the depth or colour of a dot it no longer draws. The
    colour set here is provisional: `_resolve_cells` settles the mean of the
    ink."""
    bits, ink_depth, cell_colour = dots.cells[:3]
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
    """Populate `dots.cells` in place over the active dot rows, storing each
    dot's packed tally on the dot. The colour is provisional: `_resolve_cells`
    settles the mean and the owner from the sum."""
    cells = dots.cells
    if cells is None or dots.min_row is None or dots.max_row is None:
        return
    r0, r1 = dots.min_row, dots.max_row
    bits, ink_depth, colour, ink_sums = cells
    c0, c1 = r0 * width, (r1 + 1) * width
    c_count = c1 - c0
    bits[c0:c1] = [0] * c_count
    ink_depth[c0:c1] = [-math.inf] * c_count
    colour[c0:c1] = [None] * c_count
    ink_sums[c0:c1] = [0] * c_count
    for dy in range(r0 * 4, (r1 + 1) * 4):
        base = dy * dots_w
        cell_row = (dy >> 2) * width
        for dx in range(dots_w):
            k = base + dx
            bit = dots.ink[k]
            if not bit:
                continue
            cell = cell_row + (dx >> 1)
            tally = _tally(dots.colour[k], dots.kind[k], dots.owner[k],
                           dots.drawn_by[k])
            dots.tally[k] = tally
            bits[cell] |= bit
            ink_sums[cell] += tally
            if dots.ink_depth[k] >= ink_depth[cell]:
                ink_depth[cell], colour[cell] = dots.ink_depth[k], dots.colour[k]



class FrameRenderable:
    """A frame's cells as a Rich renderable that is not a `Text`.

    Textual turns a `Text` returned from `render` into its own `Content`,
    whose colours are RGB, and its ANSI filter then writes any colour without
    a truecolour triplet as `38;2;r;g;b` again -- a 256-colour style would
    come out truecolour. Yielding the segments from `__rich_console__` keeps
    the Rich colour, so an eight-bit style stays `38;5;N` on the wire."""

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
    """One render's dot buffer and the cells it composes to.

    `depth`, `ink`, `colour` and `owner` are per braille dot, row-major,
    `dots_w` dots across and `dots_h` down. `ink` is the dot's braille bit
    (0 for a dot left out of its cell);
    `owner` is the atom that drew the dot -- its ring, its inside, or its
    half of a bond -- or None. `cell_bits`, `cell_depth` and `cell_colour`
    are per cell: the braille bits, the nearest inked dot's depth, and the
    mean of the cell's ink snapped to its owner's ladder, which
    `_resolve_cells` settles; `cell_ink` is the cell's packed ink tally, kept
    as its dots are plotted, cleared and overwritten."""

    __slots__ = ("width", "height", "dots_w", "dots_h", "scale", "projected",
                 "dots", "cell_bits", "cell_depth", "cell_colour", "cell_ink",
                 "glyphs", "background", "active_rows", "_qm_dots", "_env_dots")

    def __init__(self, width, height, dots_w, dots_h, scale, projected):  # noqa: PLR0913
        self.width, self.height = width, height
        self.dots_w, self.dots_h = dots_w, dots_h
        self.scale = scale
        self.projected = projected
        # The colour the picture is fogged toward, which decides the one
        # colour a 256-colour escape may not merge into.
        self.background = (0, 0, 0)
        size = width * height
        cells = ([0] * size, [-math.inf] * size, [None] * size, [0] * size)
        self.dots = _Dots(dots_w * dots_h, cells)
        (self.cell_bits, self.cell_depth, self.cell_colour,
         self.cell_ink) = cells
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

    def reset(self, scale: float, projected, background) -> None:
        """Clear previously touched buffers in place for the next frame."""
        self.scale = scale
        self.projected = projected
        self.background = background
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

    # The dot arrays, under the names the tests and the picker use.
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
        """`(braille bits, cell colour, nearest ink depth)`: the colour is the
        mean of the cell's inked dots snapped to its owner's ladder, and the
        depth is the nearest inked dot's."""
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
        style_get = _STYLE_BY_RGB.get
        glyphs = self.glyphs
        if not glyphs:
            for cell in range(row_base, end):
                bits = cell_bits[cell]
                if bits:
                    colour = cell_colour[cell]
                    style = style_get((colour, background))
                    if style is None:
                        style = _style(colour, background)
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
                style = style_get((colour, background))
                if style is None:
                    style = _style(colour, background)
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
        """The cells as a renderable that keeps their 256-colour styles.
        `rows` is `cells()` when the caller already has it."""
        return FrameRenderable(self.cells() if rows is None else rows)


def atom_at(frame: Frame | None, cell: tuple[int, int],  # noqa: C901
            cells: tuple[int, int]) -> int | None:
    """The atom a click at `cell` picks from the dot owner map, or None.

    The front of the cell's four CENTRE dots decides first -- the two middle
    rows of the 2x4 braille grid -- so the atom actually drawn under the
    click wins where two rings overlap. A dot that `_resolve_cells` left out
    of its cell has no depth, so it is never the front one. When that dot
    belongs to no atom, the cell's eight dots vote: the most frequent atom
    first, ties to the lower index. A cell outside the pane, or one whose dots
    belong to no atom, is None and the caller falls back to
    `core.geometry.pick_atom`."""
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
    in front, it is mixed toward the QM dot behind it -- its ring's colour, or
    the atom's own colour for a hidden inside -- or the background when no QM
    dot is behind; and the QM atom behind owns the dot, so a QM atom under a
    host stick can still be picked and labelled."""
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
                # The dot is the environment atom's stick even when the QM atom
                # behind owns it, which is what keeps the ghost visible.
                out.kind[k] = env.kind[k]
                out.drawn_by[k] = env.drawn_by[k]
            else:
                out.depth[k] = qm_depth
                out.owner[k] = qm.owner[k]
                out.ink[k] = qm.ink[k]
                out.colour[k] = qm.colour[k]
                out.ink_depth[k] = qm.ink_depth[k]
                out.under[k] = qm.under[k]
                out.kind[k] = qm.kind[k]
                out.drawn_by[k] = qm.drawn_by[k]
        if row_inked:
            out.touch_row(dy >> 2)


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
) -> Frame | None:
    """The braille dot buffer `render` turns into cells, or None when there
    is nothing to draw.

    `dot_aspect` is the dot width / dot height: the terminal's cell is
    not exactly 2:1, so screen y is stretched by it and the framing leaves
    room for the taller picture. Its default, 1.0, is the 2x4 braille cell
    drawn as if the dots were square."""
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
        # vdW is padded by each atom's own radius, so its spheres never clip.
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
        frame.reset(scale, projected, background)
    else:
        frame = Frame(width, height, dots_w, dots_h, scale, projected)
        frame.background = background

    # Fog circles the framing sphere: an atom's fade changes when its depth
    # changes, never when the view turns.
    mid_depth = -(view.pan[0] * forward[0] + view.pan[1] * forward[1]
                  + view.pan[2] * forward[2])
    near, far = mid_depth + (radius + pad), mid_depth - (radius + pad)

    def fogged(rgb, depth, qm: bool):
        if not view.fog:
            return rgb
        t = (near - depth) / (near - far) if near - far > 1e-9 else 0.0
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        step = 1.0 / 6.0 if t < 1.0 / 3.0 else (0.5 if t < 2.0 / 3.0 else 5.0 / 6.0)
        amount = FOG * step if qm else HOST_FOG * step ** HOST_FOG_POWER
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
    # Each filled atom's four tones, built once for the whole frame: the dots
    # are drawn from it and the cells are snapped to it.
    ladders: list = [None] * n

    # Draw atoms front-to-back before bonds so occluded spheres and buried
    # stick dots fail the depth check immediately without cell refreshes.
    for i in sorted(range(n), key=lambda k: -projected[k][2]):
        if not visible[i] or not is_qm[i]:
            # The environment is thin desaturated bonds and
            # nothing else -- no ring, no dot, and no inside to occlude with.
            continue
        element = atoms[i][0]
        atom_depth = projected[i][2]
        r = atom_radius(element, representation, has_bond[i])
        if r is None:
            continue
        R = r * scale
        rgb = fogged(element_rgb(element), atom_depth, True)
        # A one-dot ring at the atom's centre depth, and an inside
        # filled at the sphere's surface depth in the atom's four tones.
        # The ladder is built once per atom, and kept for the cell
        # snap; `_disc` already carries each dot's step, so the loop
        # makes no dot product and no `pow`.
        ladder = _ladder(rgb)
        ladders[i] = ladder
        # Each tone's tally, built once per atom: a fill or ring dot is not a
        # stick and is drawn by its own atom, so its tally is its colour pack
        # plus the non-stick flag (`tone_tally[ring_step]` for each ring dot).
        tone_tally = tuple(_tally(tone, _FILL, i, i) for tone in ladder)
        _radius, reach, rows = _disc(int(round(R * 10.0)), dot_aspect)
        reach_y = int(math.ceil(_radius * dot_aspect))
        cxi, cyi = int(round(projected[i][0])), int(round(projected[i][1]))
        live = qm_dots.cells is not None
        if live and reach <= cxi < dots_w - reach and reach_y <= cyi < dots_h - reach_y:
            depth_buf, owner_buf = qm_dots.depth, qm_dots.owner
            ink_buf, ink_depth = qm_dots.ink, qm_dots.ink_depth
            colour_buf = qm_dots.colour
            kind_buf = qm_dots.kind
            drawn_by_buf = qm_dots.drawn_by
            tally_buf = qm_dots.tally
            cell_bits, cell_depth = frame.cell_bits, frame.cell_depth
            cell_ink = frame.cell_ink
            for dy, inside, ring in rows:
                yy = cyi + dy
                base = yy * dots_w + cxi
                cell_row_idx = yy >> 2
                cell_row = cell_row_idx * width
                row_y = yy & 3
                row_bits = (_BRAILLE_BITS[row_y], _BRAILLE_BITS[4 | row_y])
                row_inked = False
                for dx, factor, tone_step in inside:
                    # Inlined: vdW's discs are mostly inside dots, and this is
                    # the loop the byte-and-time budget is measured on.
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
                            cell_ink[cell] -= tally_buf[k]
                            ink_buf[k] = 0
                            ink_depth[k] = -math.inf
                            colour_buf[k] = None
                            # The dot is cleared before the cell is
                            # refreshed, or the cell keeps the colour of a
                            # dot it no longer draws.
                            if previous >= cell_depth[cell]:
                                _refresh_cell(frame.dots, dots_w, width, cell,
                                              cell_row_idx, xx >> 1)
                        tone = ladder[tone_step]
                        tally = tone_tally[tone_step]
                        # The bit of the dot's place on screen, not of its
                        # offset from the atom's centre.
                        bit = row_bits[xx & 1]
                        ink_buf[k] = bit
                        ink_depth[k] = z
                        colour_buf[k] = tone
                        qm_dots.under[k] = tone
                        kind_buf[k] = _FILL
                        tally_buf[k] = tally
                        cell_bits[cell] |= bit
                        cell_ink[cell] += tally
                        if z >= cell_depth[cell]:
                            cell_depth[cell] = z
                            frame.cell_colour[cell] = tone
                if row_inked:
                    qm_dots.touch_row(cell_row_idx)
                for dx, ring_step in ring:
                    qm_dots.plot(dots_w, dots_h, cxi + dx, yy, atom_depth,
                                 ladder[ring_step], i, kind=_RING,
                                 tally=tone_tally[ring_step])
        else:
            for dy, inside, ring in rows:
                yy = cyi + dy
                if not 0 <= yy < dots_h:
                    continue
                for dx, factor, tone_step in inside:
                    qm_dots.plot(dots_w, dots_h, cxi + dx, yy, atom_depth + r * factor,
                                 ladder[tone_step], i, under=rgb, kind=_FILL,
                                 tally=tone_tally[tone_step])
                for dx, ring_step in ring:
                    qm_dots.plot(dots_w, dots_h, cxi + dx, yy, atom_depth,
                                 ladder[ring_step], i, kind=_RING,
                                 tally=tone_tally[ring_step])

    if representation != "vdw":
        for i, j in pairs:
            if not (visible[i] and visible[j]):
                continue
            qm_bond = is_qm[i] and is_qm[j]
            if qm_bond and representation == "cpk":
                colours = (BALL_BOND_RGB, BALL_BOND_RGB)
            elif qm_bond:
                colours = (element_rgb(atoms[i][0]), element_rgb(atoms[j][0]))
            else:
                colours = (_desaturate(element_rgb(atoms[i][0])),
                           _desaturate(element_rgb(atoms[j][0])))
            target = qm_dots if qm_bond else env_dots
            drawing = order_lines(order_value(bond_orders, i, j))
            _bond(target, dots_w, dots_h, int(projected[i][0]), int(projected[i][1]),
                  int(projected[j][0]), int(projected[j][1]), projected[i][2],
                  projected[j][2], colours[0], colours[1], i, j, qm_bond, fogged,
                  drawing)
    else:
        # vdW draws no QM bond sticks; the environment layer's thin
        # desaturated sticks are still drawn under host fog.
        for i, j in pairs:
            if not (visible[i] and visible[j]) or (is_qm[i] and is_qm[j]):
                continue
            colours = (_desaturate(element_rgb(atoms[i][0])),
                       _desaturate(element_rgb(atoms[j][0])))
            drawing = order_lines(order_value(bond_orders, i, j))
            _bond(env_dots, dots_w, dots_h, int(projected[i][0]), int(projected[i][1]),
                  int(projected[j][0]), int(projected[j][1]), projected[i][2],
                  projected[j][2], colours[0], colours[1], i, j, False, fogged,
                  drawing)

    if see_through:
        _compose(dots_w, frame.dots, qm_dots, env_dots, background)
    if group:
        # One tint per group-owned dot, after the see-through composite
        # and before the picks, which draw over the frame untinted.
        _tint_group(frame.dots, group, dots_w)
    if see_through or group:
        _build_cells(frame.dots, dots_w, width)
    # The snap reads the tinted ladder for a group atom, exactly as
    # `_tint_group` tints the dots it owns.
    if group:
        cell_ladders = [None] * n
        for i, ladder in enumerate(ladders):
            if ladder is not None:
                cell_ladders[i] = (tuple(_mix(tone, GROUP_RGB, GROUP_TINT)
                                         for tone in ladder) if i in group else ladder)
    else:
        cell_ladders = ladders

    # One owner per cell, and its colour from the mean of its ink snapped to
    # the owner's ladder, before the labels and the picks: a cell is one
    # character and carries one colour, so where two atoms' dots share it the
    # loser loses those dots rather than having them repainted in the winner's
    # colour.
    _resolve_cells(frame.dots, dots_w, width, cell_ladders)
    if frame.dots.min_row is not None and frame.dots.max_row is not None:
        frame.active_rows = (frame.dots.min_row, frame.dots.max_row)

    # The atoms with a dot of their own left on screen after `_resolve_cells`:
    # an atom with none is hidden behind a nearer one. Only labels and
    # distances ask this, so skip the dot scan when both are off.
    if (view.show_labels or view.show_distances) and frame.active_rows is not None:
        r0, r1 = frame.active_rows
        start, end = r0 * 4 * dots_w, (r1 + 1) * 4 * dots_w
        dot_owner = frame.dots.owner
        dot_ink = frame.dots.ink
        drawn = {dot_owner[k] for k in range(start, end)
                 if dot_ink[k] and dot_owner[k] is not None}
    else:
        drawn = set()

    # The number an atom shows: its own job's number from the view's map, or
    # the index in this atom list when there is no map, which is what every
    # single job uses.
    def atom_label(index: int) -> str:
        labels = view.atom_labels
        return str(index if labels is None else labels.get(index, index))

    # `l` writes each visible, unpicked QM atom's NUMBER in LABEL_RGB,
    # centred on the atom. An atom with no drawn dot of its own left is
    # hidden behind a nearer one and gets none (the same occlusion rule the
    # owner map answers); in wireframe a bonded atom is visible through its
    # bond halves, and an atom under a dot across keeps the one dot it is.
    if view.show_labels:
        for i in range(n):
            if not visible[i] or not is_qm[i] or i in picked:
                continue
            if i not in drawn:
                continue
            row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
            if 0 <= row < height:
                _put_glyph(frame, width, height, row, col, atom_label(i),
                           _style(LABEL_RGB, background), math.inf)

    # `--distances`: every visible QM-QM bond's 3-D length in DISTANCE_RGB,
    # two decimals, centred on the projected midpoint: the number straddles
    # the midpoint cell, as the pixel renderer's `anchor="mm"` did. Both ends
    # must pass the layer and hydrogen tests and at least one must have a dot
    # of its own on screen -- a pair hidden behind a nearer atom is not
    # labelled. Drawn after the labels and before the picks, so the number
    # wins an atom label's cell but a pick's number still wins its own.
    if view.show_distances:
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
                       _style(DISTANCE_RGB, background), math.inf)

    # A pick is a SELECTION_RGB ring at SELECTION_RING_SCALE x the CPK
    # ball radius, never under 2.5 dots, and its number in LABEL_RGB -- with
    # no occlusion, layer or `show_hydrogens` test. Drawn last, at infinite
    # depth, so it wins a cell shared with a group dot, and `_resolve_picks`
    # then leaves every other dot in those cells out, so the cyan draws a
    # clean ring instead of painting what it crosses. Its dots keep the
    # owner map: `owns=False` paints the ring over the frame without taking a
    # dot, so the map still names the atom drawn under it. After the labels
    # and the distances, so no neighbour's number writes over a pick's.
    pick_cells: set[int] = set()
    pick_dots: set[int] = set()
    for i in range(n):
        if i not in picked:
            continue
        element = atoms[i][0]
        r = max(PICK_RING_MIN_DOTS,
                SELECTION_RING_SCALE * BALL_SCALE
                * VDW_RADII.get(element, DEFAULT_VDW_RADIUS) * scale)
        _radius, reach, rows = _disc(int(round(r * 10.0)), dot_aspect)
        cxi, cyi = int(round(projected[i][0])), int(round(projected[i][1]))
        for dy, _inside, ring in rows:
            for dx, _step in ring:
                x, y = cxi + dx, cyi + dy
                frame.dots.plot(dots_w, dots_h, x, y, math.inf,
                                SELECTION_RGB, i, owns=False)
                if 0 <= x < dots_w and 0 <= y < dots_h:
                    pick_dots.add(y * dots_w + x)
                    pick_cells.add((y >> 2) * width + (x >> 1))
        row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
        _put_glyph(frame, width, height, row, col, atom_label(i),
                   _style(LABEL_RGB, background), math.inf)
    if pick_cells:
        _resolve_picks(frame.dots, dots_w, width, pick_cells, pick_dots)
        if frame.dots.min_row is not None and frame.dots.max_row is not None:
            frame._touch_row(frame.dots.min_row)
            frame._touch_row(frame.dots.max_row)

    return frame


def _put_glyph(frame: Frame, width: int, height: int, row: int, col: int, chars: str,  # noqa: PLR0913
               style: Style, depth: float) -> None:
    """Write `chars` into the row from `col`, each character in its own cell.

    A character whose column is outside the pane is not written, and one that
    runs past the right edge is clipped, so a label never wraps into the next
    row's cells -- the rule master's cell-by-cell writer had."""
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
) -> Text:
    """`atoms` drawn into `width` x `height` cells. `bond_list` may be passed
    in when the caller caches it -- the bonds of a geometry do not change as
    it is rotated; `bond_orders` is the `bondorders.BondOrders` of the shown
    point, or None. `dot_aspect` is `render_dots`' dot width / dot height."""
    frame = render_dots(atoms, width, height, view, qm_atom_indices, bond_list,
                        bond_orders, dot_aspect)
    if frame is None:
        width, height = max(0, width), max(0, height)
        return Text("\n".join(" " * width for _ in range(height)))
    return frame.to_text()


def _bond(layer: _Dots, dots_w: int, dots_h: int, x0: int, y0: int, x1: int, y1: int,  # noqa: PLR0913
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int, qm: bool,
          fogged, drawing=(SOLID,)) -> None:
    """One line per line the order's drawing names: the axis, then each
    extra line 2.5 dots perpendicular to it, alternating sides, so a double
    is two lines and a triple three. A dashed line plots every other dot.

    Each line is Bresenham over all octants, carrying the depth interpolated
    between the two atoms; each half keeps its own atom's colour and owns its
    dots, so a click on the bond can say which atom it belongs to."""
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
              rgb_a, rgb_b, owner_a, owner_b, qm, fogged, kind == DASHED)


def _line(layer: _Dots, dots_w: int, dots_h: int, x0: int, y0: int, x1: int, y1: int,  # noqa: PLR0913
          z0: float, z1: float, rgb_a, rgb_b, owner_a: int, owner_b: int, qm: bool,
          fogged, dashed: bool) -> None:
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    steps = max(abs(x1 - x0), abs(y1 - y0))
    err = dx + dy
    i = 0
    seen = {}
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
            # A stick is not a fill and is drawn by its own owner, so its tally
            # is its colour pack alone; the fog gives a line few colours, so
            # the pack is cached across it.
            tally = seen.get(colour)
            if tally is None:
                tally = seen[colour] = _tally(colour, _STICK, owner, owner)
            layer.plot(dots_w, dots_h, x0, y0, depth, colour, owner,
                       kind=_STICK, tally=tally)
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
