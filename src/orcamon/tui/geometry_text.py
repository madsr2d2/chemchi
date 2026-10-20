"""The molecule as text: depth-ordered outline atoms and braille bonds.

For every terminal the pixel paths cannot reach -- tmux, screen, mosh, a
plain xterm, an ssh session through anything that strips escapes -- this is
the geometry pane. It is ordinary cell updates, a few KB a frame, so it
rotates as fast as the link carries text.

Same camera as the pixel renderer (`core.geometry.camera_basis`, the one
matplotlib's `view_init` uses), the same bond rule, the same radii, colours
and fog amounts (`core.geometry`) and the same framing sphere, so switching
mode does not change what is bonded, which way is up or how the molecule sits
in the pane. Orthographic, framed on the circumscribed sphere like the pixel
frame, so no rotation pushes an atom out of the pane.

Each cell is a 2x4 grid of braille dots. A dot carries a depth and a colour,
and a nearer dot replaces a farther one, so an atom's ring and its (invisible)
inside hide what lies behind them exactly as the pixel z-buffer does. Atoms
above the level-of-detail threshold are one-dot outline circles; below it
they stay a single `●`, which keeps a large system's density as it was. The
dot buffer is `render_dots`' `Frame`: `render` only turns it into cells, and
the pane's click reads the same buffer's owner map (D14).

Pure Python plus Rich: no numpy. The bond search bins atoms into a grid of
cells sized by the longest bond the geometry's elements can make, so it is
linear in the atom count rather than quadratic -- 300 atoms is ~2,000
distance checks, not 45,000.
"""
from __future__ import annotations

import functools
import math

from rich.style import Style
from rich.text import Text

from ..core.geometry import (
    BALL_BOND_RGB, DEFAULT_ELEMENT_COLOR, DEFAULT_VDW_RADIUS, ELEMENT_COLORS,
    ENV_DESATURATE, FOG, HOST_FOG, HOST_FOG_POWER, REPRESENTATIONS, VDW_RADII,
    View, atom_radius, bonds, camera_basis, camera_forward,
)

# A light pane surface needs its own H and C: white H and mid grey C vanish
# into it. Kept until the shared contrast rule replaces it (D12).
TEXT_ELEMENT_COLORS_LIGHT = {**ELEMENT_COLORS, "H": "#707070", "C": "#383838"}
QM_BOND_STYLE_LIGHT = "#333333"
ENV_BOND_STYLE_LIGHT = "#9a9a9a"
# D7: a picked atom is drawn as its number in reverse video, whatever
# `show_hydrogens` or the layers say -- the person must be able to find a
# hidden hydrogen among 137 symbols.
SELECTED_STYLE = Style(reverse=True, bold=True)
# D13: a group atom's glyph is drawn black on magenta, and the group is
# never ringed. Magenta, not the old amber, so it no longer reads as the
# yellow of "stalled" or a flagged finish. The picked-atom pass runs last, so
# a cell shared with a pick keeps its reverse video.
GROUP_STYLE = Style(color="black", bgcolor="#e63ce6", bold=True)
SHOW_HYDROGENS_UP_TO = 60  # atoms; above this, hydrogens start hidden
ATOM_DOT = "●"  # an atom below the level-of-detail threshold
LOD_DOTS = 1.6  # below this radius, in dots, an atom is one `●` (D2)

# Braille: each cell is a 2x4 dot grid, dot (x, y) -> bit.
_BRAILLE_BIT = {
    (0, 0): 0x01, (0, 1): 0x02, (0, 2): 0x04, (1, 0): 0x08,
    (1, 1): 0x10, (1, 2): 0x20, (0, 3): 0x40, (1, 3): 0x80,
}
_STYLES: dict[str, Style] = {}


def _style(colour) -> Style:
    key = _hex(colour)
    style = _STYLES.get(key)
    if style is None:
        style = _STYLES[key] = Style(color=key)
    return style


def _rgb(color) -> tuple[int, int, int]:
    """`#rrggbb` or an `(r, g, b)` tuple as a triple."""
    if isinstance(color, tuple):
        return color
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def _desaturate(rgb) -> tuple[float, float, float]:
    grey = sum(rgb) / 3.0
    return tuple(c * (1.0 - ENV_DESATURATE) + grey * ENV_DESATURATE for c in rgb)


def _mix(rgb, background, amount):
    if amount <= 0.0:
        return rgb
    return tuple(c * (1.0 - amount) + b * amount for c, b in zip(rgb, background))


@functools.lru_cache(maxsize=512)
def _disc(tenths: int):
    """The dots of an outline circle of radius `tenths / 10` dots, one row at
    a time: `(dy, ((dx, surface factor), ...), (dx, ...))`. The first tuple of
    a row is the inside -- no ink, the sphere's surface depth -- and the
    second the one-dot ring (D1, D3). Cached per tenth of a dot, because a
    rocking frame redraws the same radii every time and the trigonometry is
    what vdW's big discs would otherwise repeat dot by dot."""
    radius = tenths / 10.0
    reach = int(math.ceil(radius))
    rows = []
    for dy in range(-reach, reach + 1):
        inside = []
        ring = []
        for dx in range(-reach, reach + 1):
            d = math.hypot(dx, dy)
            if d > radius:
                continue
            if d >= radius - 1.0:
                ring.append(dx)
            else:
                inside.append((dx, math.sqrt(1.0 - (d / radius) ** 2)))
        if inside or ring:
            rows.append((dy, tuple(inside), tuple(ring)))
    return radius, int(reach), tuple(rows)


def _is_light(rgb) -> bool:
    """Whether a pane background `(r, g, b)` is light, by the ITU-R BT.601
    luma `0.299 r + 0.587 g + 0.114 b > 128` (D8). Text mode then picks the
    dark H, C and bond greys, or the light glyphs vanish into the surface."""
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b > 128


class Frame:
    """One render's dot buffer and the cells it composes to.

    `depth`, `ink`, `colour` and `owner` are per braille dot, row-major,
    `dots_w` dots across and `dots_h` down. `ink` is the dot's braille bit
    (0 for an atom's invisible inside); `owner` is the atom that drew the dot
    -- its ring, its inside, or its half of a bond -- or None. `cell_bits`,
    `cell_depth` and `cell_colour` are per cell: the braille bits, and the
    nearest inked dot's depth and colour (D4)."""

    __slots__ = ("width", "height", "dots_w", "dots_h", "scale", "projected",
                 "depth", "ink", "colour", "owner",
                 "cell_bits", "cell_depth", "cell_colour", "glyphs", "_ink_depth")

    def __init__(self, width, height, dots_w, dots_h, scale, projected):
        self.width, self.height = width, height
        self.dots_w, self.dots_h = dots_w, dots_h
        self.scale = scale
        self.projected = projected
        size = dots_w * dots_h
        self.depth = [-math.inf] * size
        self.ink = [0] * size
        self.colour: list = [None] * size
        self.owner: list = [None] * size
        cells = width * height
        self.cell_bits = [0] * cells
        self.cell_depth = [-math.inf] * cells
        self.cell_colour: list = [None] * cells
        self.glyphs: dict[int, tuple[str, Style, float]] = {}
        self._ink_depth = [-math.inf] * size

    def dot(self, dx: int, dy: int):
        """`(depth, ink bit, colour, owner)` at a dot, or the background."""
        if not (0 <= dx < self.dots_w and 0 <= dy < self.dots_h):
            return (-math.inf, 0, None, None)
        k = dy * self.dots_w + dx
        return (self.depth[k], self.ink[k], self.colour[k], self.owner[k])

    def cell(self, col: int, row: int):
        """`(braille bits, nearest inked colour, nearest ink depth)`."""
        if not (0 <= col < self.width and 0 <= row < self.height):
            return (0, None, -math.inf)
        c = row * self.width + col
        return (self.cell_bits[c], self.cell_colour[c], self.cell_depth[c])

    def refresh_cell(self, cell: int, row: int, col: int) -> None:
        best, colour = -math.inf, None
        base = row * 4 * self.dots_w + col * 2
        for ddy in range(4):
            i = base + ddy * self.dots_w
            for ddx in range(2):
                k = i + ddx
                if self._ink_depth[k] > best:
                    best, colour = self._ink_depth[k], self.colour[k]
        self.cell_depth[cell], self.cell_colour[cell] = best, colour

    def to_text(self) -> Text:
        text = Text(no_wrap=True, overflow="crop")
        for row in range(self.height):
            run_chars: list[str] = []
            run_style: Style | None = None
            for col in range(self.width):
                cell = row * self.width + col
                glyph = self.glyphs.get(cell)
                if glyph is not None and (not self.cell_bits[cell]
                                          or glyph[2] >= self.cell_depth[cell]):
                    ch, style = glyph[0], glyph[1]
                elif self.cell_bits[cell]:
                    ch, style = chr(0x2800 + self.cell_bits[cell]), _style(self.cell_colour[cell])
                else:
                    ch, style = " ", None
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


def atom_at(frame: Frame | None, cell: tuple[int, int],
            cells: tuple[int, int]) -> int | None:
    """The atom a click at `cell` picks from the dot owner map (D14), or None.

    The front of the cell's four CENTRE dots decides first -- the two middle
    rows of the 2x4 braille grid -- so the atom actually drawn under the
    click wins where two rings overlap. When that dot belongs to no atom, the
    cell's eight dots vote: the most frequent atom first, ties to the lower
    index, as `raster.atom_at` votes over a cell's pixel block. A cell outside
    the pane, or one whose dots belong to no atom, is None and the caller
    falls back to `core.geometry.pick_atom`."""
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


def render_dots(
    atoms: list,
    width: int,
    height: int,
    view: View | None = None,
    qm_atom_indices: set | None = None,
    bond_list: list[tuple[int, int]] | None = None,
) -> Frame | None:
    """The braille dot buffer `render` turns into cells, or None when there
    is nothing to draw."""
    view = view or View()
    if not atoms or width <= 0 or height <= 0:
        return None
    n = len(atoms)
    multilayer = qm_atom_indices is not None and 0 < len(qm_atom_indices) < n
    is_qm = [(i in qm_atom_indices) if multilayer else True for i in range(n)]
    visible = [view.show_hydrogens or el != "H" for el, *_ in atoms]
    background = view.background
    light = _is_light(background)
    palette = TEXT_ELEMENT_COLORS_LIGHT if light else ELEMENT_COLORS

    def element_rgb(element: str):
        return _rgb(palette.get(element, DEFAULT_ELEMENT_COLOR))

    def base_rgb(element: str):
        return _rgb(ELEMENT_COLORS.get(element, DEFAULT_ELEMENT_COLOR))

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
        # The pixel pane's framing: vdW pads by each atom's own radius.
        pad = max(math.dist((a[1], a[2], a[3]), meanc)
                  + VDW_RADII.get(a[0], DEFAULT_VDW_RADIUS) for a in atoms) - radius
    else:
        pad = 0.5
    span = (radius + pad) / view.zoom

    dots_w, dots_h = 2 * width, 4 * height
    scale = (min(dots_w, dots_h) - 1) / (2 * span) if span > 1e-9 else 1.0
    ox, oy = dots_w / 2, dots_h / 2

    projected = []
    for _el, x, y, z in atoms:
        px, py, pz = x - cx, y - cy, z - cz
        sx = px * right[0] + py * right[1] + pz * right[2]
        sy = px * up[0] + py * up[1] + pz * up[2]
        depth = px * forward[0] + py * forward[1] + pz * forward[2]
        projected.append((ox + sx * scale, oy - sy * scale, depth))

    frame = Frame(width, height, dots_w, dots_h, scale, projected)
    depth_buf = frame.depth
    owner_buf = frame.owner
    colour_buf = frame.colour
    ink_buf = frame.ink
    ink_depth = frame._ink_depth
    cell_bits = frame.cell_bits
    cell_depth = frame.cell_depth
    cell_colour = frame.cell_colour

    # Fog circles the framing sphere (`raster._fog_depths`): an atom's fade
    # changes when its depth changes, never when the view turns (D5).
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

    def plot(dx: int, dy: int, depth: float, colour, owner, ink: bool = True) -> None:
        if not (0 <= dx < dots_w and 0 <= dy < dots_h):
            return
        k = dy * dots_w + dx
        if depth <= depth_buf[k]:
            return
        depth_buf[k] = depth
        owner_buf[k] = owner
        bit = _BRAILLE_BIT[(dx & 1, dy & 3)]
        cell = (dy >> 2) * width + (dx >> 1)
        if ink:
            ink_buf[k] = bit
            ink_depth[k] = depth
            colour_buf[k] = colour
            cell_bits[cell] |= bit
            if depth >= cell_depth[cell]:
                cell_depth[cell], cell_colour[cell] = depth, colour
            return
        previous = ink_depth[k]
        ink_buf[k] = 0
        ink_depth[k] = -math.inf
        colour_buf[k] = None
        if previous != -math.inf:
            cell_bits[cell] &= ~bit
            if previous >= cell_depth[cell]:
                frame.refresh_cell(cell, dy >> 2, dx >> 1)

    pairs = bond_list if bond_list is not None else bonds(atoms)
    has_bond = [False] * n
    for i, j in pairs:
        if visible[i] and visible[j]:
            has_bond[i] = True
            has_bond[j] = True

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
                colours = (_desaturate(base_rgb(atoms[i][0])),
                           _desaturate(base_rgb(atoms[j][0])))
            _bond(int(projected[i][0]), int(projected[i][1]), int(projected[j][0]),
                  int(projected[j][1]), projected[i][2], projected[j][2],
                  colours[0], colours[1], i, j, qm_bond, fogged, plot)

    # Glyph cells: a below-threshold atom's `●`, a label, a group atom or a
    # pick. A glyph loses its cell to ink that is nearer than the atom it
    # names, so a bond in front of an atom still draws over it.
    glyphs = frame.glyphs

    def put_glyph(cell: int, chars: str, style: Style, depth: float) -> None:
        if 0 <= cell < width * height and (cell not in glyphs or depth >= glyphs[cell][2]):
            glyphs[cell] = (chars, style, depth)

    for i in sorted(range(n), key=lambda k: projected[k][2]):
        if not visible[i] or not is_qm[i]:
            # D6, gates item 7: the environment is thin desaturated bonds and
            # nothing else -- no ring, no dot, and no inside to occlude with.
            continue
        element = atoms[i][0]
        atom_depth = projected[i][2]
        r = atom_radius(element, representation, has_bond[i])
        sx, sy = projected[i][0], projected[i][1]
        row, col = int(sy) // 4, int(sx) // 2
        label = element[:2] if view.show_labels else ""
        if r is None:
            if label and 0 <= row < height:
                put_glyph(row * width + col, label,
                          _style(fogged(element_rgb(element), atom_depth, True)),
                          atom_depth)
            continue
        R = r * scale
        rgb = fogged(element_rgb(element), atom_depth, True)
        if R < LOD_DOTS:
            chars = label or ATOM_DOT
            if 0 <= row < height:
                put_glyph(row * width + col, chars, _style(rgb), atom_depth)
            continue
        # D1/D3: a one-dot ring at the atom's centre depth, and an inside
        # that keeps the sphere's surface depth and draws no ink.
        _radius, reach, rows = _disc(int(round(R * 10.0)))
        cxi, cyi = int(round(sx)), int(round(sy))
        if reach <= cxi < dots_w - reach and reach <= cyi < dots_h - reach:
            for dy, inside, ring in rows:
                base = (cyi + dy) * dots_w + cxi
                for dx, factor in inside:
                    # Inlined: vdW's discs are mostly inside dots, and this
                    # is the loop the byte-and-time budget is measured on.
                    k = base + dx
                    z = atom_depth + r * factor
                    if z > depth_buf[k]:
                        depth_buf[k] = z
                        owner_buf[k] = i
                        if ink_depth[k] != -math.inf:
                            bits = ink_buf[k]
                            cell = ((cyi + dy) >> 2) * width + ((cxi + dx) >> 1)
                            cell_bits[cell] &= ~bits
                            if ink_depth[k] >= cell_depth[cell]:
                                frame.refresh_cell(cell, (cyi + dy) >> 2, (cxi + dx) >> 1)
                            ink_buf[k] = 0
                            ink_depth[k] = -math.inf
                            colour_buf[k] = None
                for dx in ring:
                    plot(cxi + dx, cyi + dy, atom_depth, rgb, i)
        else:
            for dy, inside, ring in rows:
                yy = cyi + dy
                if not 0 <= yy < dots_h:
                    continue
                for dx, factor in inside:
                    xx = cxi + dx
                    if 0 <= xx < dots_w:
                        plot(xx, yy, atom_depth + r * factor, None, i, ink=False)
                for dx in ring:
                    if 0 <= cxi + dx < dots_w:
                        plot(cxi + dx, yy, atom_depth, rgb, i)
        if label and 0 <= row < height:
            put_glyph(row * width + col, label, _style(rgb), atom_depth)

    # D13: the group is drawn over the new atoms; a pick still wins a shared
    # cell. Each keeps today's text look until ticket 3.
    for i in sorted(view.group):
        if not (0 <= i < n) or not visible[i]:
            continue
        chars = atoms[i][0][:2] if view.show_labels else ATOM_DOT
        row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
        if 0 <= row < height:
            put_glyph(row * width + col, chars, GROUP_STYLE, math.inf)
    for i in view.selected:
        if not 0 <= i < n:
            continue
        row, col = int(projected[i][1]) // 4, int(projected[i][0]) // 2
        if 0 <= row < height:
            put_glyph(row * width + col, str(i), SELECTED_STYLE, math.inf)
    return frame


def render(
    atoms: list,
    width: int,
    height: int,
    view: View | None = None,
    qm_atom_indices: set | None = None,
    bond_list: list[tuple[int, int]] | None = None,
) -> Text:
    """`atoms` drawn into `width` x `height` cells. `bond_list` may be passed
    in when the caller caches it -- the bonds of a geometry do not change as
    it is rotated."""
    frame = render_dots(atoms, width, height, view, qm_atom_indices, bond_list)
    if frame is None:
        width, height = max(0, width), max(0, height)
        return Text("\n".join(" " * width for _ in range(height)))
    return frame.to_text()


def _bond(x0: int, y0: int, x1: int, y1: int, z0: float, z1: float,
          rgb_a, rgb_b, owner_a: int, owner_b: int, qm: bool, fogged, plot) -> None:
    """Bresenham, all octants, carrying the depth interpolated between the two
    atoms. Each half keeps its own atom's colour and owns its dots, so a click
    on the bond can say which atom it belongs to (D14)."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    steps = max(abs(x1 - x0), abs(y1 - y0))
    err = dx + dy
    i = 0
    while True:
        t = i / steps if steps else 0.0
        depth = z0 + (z1 - z0) * t
        if t <= 0.5:
            plot(x0, y0, depth, fogged(rgb_a, depth, qm), owner_a)
        else:
            plot(x0, y0, depth, fogged(rgb_b, depth, qm), owner_b)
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
