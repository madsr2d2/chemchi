"""The terminal-free geometry and text-pane contract: representations,
the camera, the atom fills and tones, picking and labels, the job list rows,
the edit session, and the frame pacer."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    HERE,
    check,
    run_script,
)
from support.fixtures import (
    IRC_OUT,
    MOVE_ATOMS,
    SELECT_ATOMS,
    _MAXITER,
    _NEB_ENERGIES,
    _NEB_OUT,
    _OLD,
    _TERMINATED,
    _fed,
    _fill_dots,
    _freq_block,
    _irc_frame,
    _neb_frame,
    _session_job,
    feed_state,
    geometry_fixture,
    irc_tree,
    neb_tree,
    report_job,
    run_chemchi,
    feed_text,
    in_block,
)
import math
from chemchi.core.parser import IrcRow
from chemchi.core.job import Job
from chemchi.core.parser import JobState
from chemchi.core.liveness import Liveness
from chemchi.core.parser import NebRow
from pathlib import Path
from chemchi.core.status import Status
from chemchi.core.report import build_report
from chemchi.core.status import compute_status
from chemchi.core.report import geometry_shown
from chemchi.core.report import render_plain
from chemchi import validate

def geometry_qm_region(atoms):
    """The multilayer variant of `geometry_fixture`: its first two fifths as
    the QM region, so the rest is the environment layer."""
    return frozenset(range(len(atoms) * 2 // 5))


def _drawing_matches_screen_positions(frame, atoms, view):
    """Whether the dot buffer draws every atom where `screen_positions` puts
    it, up to the one uniform inset the drawing applies to keep rings inside
    the pane. The depth is exact."""
    from chemchi.core.geometry import screen_positions

    cx, cy = frame.dots_w / 2, frame.dots_h / 2
    pixels = screen_positions(atoms, view, (frame.dots_w, frame.dots_h))
    j = max(range(len(pixels)), key=lambda i: abs(pixels[i][0] - cx))
    if abs(pixels[j][0] - cx) < 1e-9:
        return False
    k = (frame.projected[j][0] - cx) / (pixels[j][0] - cx)
    return k > 0 and all(
        abs((f[0] - cx) - k * (p[0] - cx)) <= 1e-9
        and abs((f[1] - cy) - k * (p[1] - cy)) <= 1e-9
        and abs(f[2] - p[2]) <= 1e-9
        for f, p in zip(frame.projected, pixels))


def _bresenham(x0, y0, x1, y1):
    """The dots the renderers' line walks, in order."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    dots = []
    while True:
        dots.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return dots
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def test_text_draws_the_environment_as_thin_desaturated_bonds():
    print("\nthe environment is thin desaturated bonds and nothing else")
    from chemchi.core.geometry import View, element_color
    from chemchi.shared import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0),                      # environment, unbonded
             ("C", -2.5, 0.0, 0.9), ("C", -2.5, 0.0, -0.9),  # a QM bond behind it
             ("O", 0.0, 4.0, 1.4), ("O", 0.0, 4.0, 2.8),     # an environment bond
             ("O", 0.0, -4.0, 0.0)]                          # environment, alone
    qm = {1, 2}
    view = View(elev=0, azim=0, show_labels=False)
    frame = geometry_text.render_dots(atoms, 30, 15, view, qm)

    zero_screen = (int(frame.projected[0][0]), int(frame.projected[0][1]))
    lone_screen = (int(frame.projected[5][0]), int(frame.projected[5][1]))
    lone_cell = (lone_screen[1] // 4) * 30 + lone_screen[0] // 2
    check("an unbonded environment atom draws nothing, not even a dot",
          not any(frame.owner[k] in (0, 5) for k in range(len(frame.owner)))
          and lone_cell not in frame.glyphs)

    env_bond = {frame.colour[k] for k in range(len(frame.owner))
                if frame.owner[k] in (3, 4) and frame.ink[k]}
    expected = geometry_text._desaturate(element_color("O", view.background))
    check("an environment bond is the desaturated element colour",
          len(env_bond) == 1
          and max(abs(g - w) for g, w in zip(next(iter(env_bond)), expected)) <= 1,
          f"{env_bond} vs {expected}")

    depth, ink, _colour, owner = frame.dot_at(*zero_screen)
    check("an environment atom's inside occludes nothing: the QM bond behind shows",
          ink != 0 and owner in (1, 2), f"{frame.dot_at(*zero_screen)}")

    text = geometry_text.render(atoms, 30, 15, view, qm)
    check("bold and dim no longer mark the layers",
          all(not (span.style and (span.style.bold or span.style.dim)) for span in text.spans))


def test_vdw_draws_no_bond_sticks_in_text():
    print("\nvdW is drawn in text, with no bond sticks, framed so its spheres never clip")
    from chemchi.core.geometry import BALL_BOND_RGB, View, atom_radius
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, -0.9, 0.0), ("C", 0.0, 0.9, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)
    cpk = geometry_text.render_dots(atoms, 30, 15, view)
    vdw = geometry_text.render_dots(atoms, 30, 15,
                                    View(elev=0, azim=0, show_labels=False,
                                         representation="vdw"))
    mid = (int((cpk.projected[0][0] + cpk.projected[1][0]) / 2),
           int((cpk.projected[0][1] + cpk.projected[1][1]) / 2))
    check("CPK draws the bond at the midpoint between two discs", cpk.dot_at(*mid)[1] != 0)
    check("vdW draws no bond there, only the atoms' discs",
          vdw.dot_at(*mid)[2] != BALL_BOND_RGB and vdw.dot_at(*mid)[3] in (0, 1))

    frame = geometry_text.render_dots(
        geometry_fixture(), 50, 25,
        View(elev=0, azim=0, show_labels=False, representation="vdw"))
    out = []
    for atom_index, atom in enumerate(geometry_fixture()):
        R = atom_radius(atom[0], "vdw", False) * frame.scale
        sx, sy = frame.projected[atom_index][0], frame.projected[atom_index][1]
        if not (R <= sx <= frame.dots_w - 1 - R and R <= sy <= frame.dots_h - 1 - R):
            out.append(atom_index)
    check("every vdW atom's ring is inside the pane", not out, f"{out[:5]}")


def test_vdw_keeps_the_environment_in_text():
    print("\nvdW drops the QM bond sticks in text, not the "
          "environment's thin desaturated sticks")
    from chemchi.core.geometry import BALL_BOND_RGB, View, element_color
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0),          # QM
             ("C", 0.0, 4.0, 0.0), ("C", 1.5, 4.0, 0.0), ("C", 3.0, 4.0, 0.0)]
    qm = {0, 1}
    cells = (60, 30)

    def environment_dots(representation):
        view = View(elev=90, azim=0, representation=representation,
                    show_labels=False)
        frame = geometry_text.render_dots(atoms, *cells, view, qm)
        return (frame, sum(1 for k in range(len(frame.owner))
                           if frame.owner[k] in (2, 3, 4) and frame.ink[k]))

    cpk, cpk_env = environment_dots("cpk")
    vdw, vdw_env = environment_dots("vdw")
    check("CPK draws the environment's bond dots", cpk_env > 0, f"{cpk_env}")
    check("vdW draws them too", vdw_env > 0, f"{vdw_env}")

    x0, y0 = int(round(vdw.projected[0][0])), int(round(vdw.projected[0][1]))
    x1, y1 = int(round(vdw.projected[1][0])), int(round(vdw.projected[1][1]))
    middle = vdw.dot_at((x0 + x1) // 2, (y0 + y1) // 2)
    check("the QM C-O pair draws no stick of its own",
          middle[2] != BALL_BOND_RGB and middle[3] in (0, 1), f"{middle}")

    env_rgb = geometry_text._desaturate(element_color("C", View().background))
    colours = {vdw.colour[k] for k in range(len(vdw.owner))
               if vdw.owner[k] in (2, 3, 4) and vdw.ink[k]}
    check("the environment's vdW dots are its desaturated colour",
          colours and all(max(abs(a - b) for a, b in zip(colour, env_rgb)) <= 1
                          for colour in colours),
          f"{colours}")
    check("and no QM bond stick is drawn in CPK's grey",
          not any(vdw.colour[k] == BALL_BOND_RGB and vdw.ink[k]
                  for k in range(len(vdw.owner))))


def test_text_vdw_framing_agrees_with_picking():
    print("\nin vdW the drawing is screen_positions' rule, so drawing and "
          "picking agree")
    import chemchi.shared.geometry_text as _text
    from chemchi.core.geometry import View, atom_radius, screen_positions

    atoms = geometry_fixture()
    view = View(representation="vdw", show_labels=False)
    cells = (60, 30)
    frame = _text.render_dots(atoms, cells[0], cells[1], view)
    positions = screen_positions(atoms, view, (cells[0] * 2, cells[1] * 4))
    check("every atom is drawn where screen_positions projects it",
          _drawing_matches_screen_positions(frame, atoms, view),
          f"{frame.projected[:2]} vs {positions[:2]}")

    def owns_dot(atom, cell):
        x0, y0 = cell[0] * 2, cell[1] * 4
        return atom is not None and any(
            frame.owner[(y0 + dy) * frame.dots_w + x0 + dx] == atom
            for dy in range(4) for dx in (0, 1))

    in_pane = 0
    bad = []
    for i in range(len(atoms)):
        cell = (int(positions[i][0]) // 2, int(positions[i][1]) // 4)
        if not (0 <= cell[0] < cells[0] and 0 <= cell[1] < cells[1]):
            continue
        in_pane += 1
        picked = _text.atom_at(frame, cell, cells)
        if not owns_dot(picked, cell):
            bad.append((i, cell, picked))
    check("every vdW atom's centre cell picks an atom it draws in that cell",
          in_pane and not bad, f"{in_pane} checked, {bad[:5]}")

    outside = []
    for azim in range(0, 360, 30):
        for elev in (-60, 0, 60):
            turned = _text.render_dots(atoms, 50, 25, View(
                elev=elev, azim=azim, representation="vdw", show_labels=False))
            for i, (element, *_rest) in enumerate(atoms):
                R = atom_radius(element, "vdw", False) * turned.scale
                sx, sy = turned.projected[i][0], turned.projected[i][1]
                if not (R <= sx <= turned.dots_w - 1 - R
                        and R <= sy <= turned.dots_h - 1 - R):
                    outside.append((azim, elev, i))
    check("no atom's vdW ring leaves the pane at 12 rotations",
          not outside, f"{outside[:5]}")


def test_text_see_through_ghosts_the_environment():
    print("\nx ghosts the environment and hands the dot to the QM atom behind it")
    from chemchi.core.geometry import SEE_THROUGH_ALPHA, View, element_color
    from chemchi.shared import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),            # QM, behind the host bond
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]  # the host bond in front
    qm = {0}
    view = View(elev=0, azim=0, show_labels=False)
    solid = geometry_text.render_dots(atoms, 50, 25, view, qm)
    cx, cy = int(round(solid.projected[0][0])), int(round(solid.projected[0][1]))
    depth, ink, colour, owner = solid.dot_at(cx, cy)
    check("with x off the host bond in front owns the centre dot",
          ink != 0 and owner in (1, 2), f"{solid.dot_at(cx, cy)}")

    ghosted = geometry_text.render_dots(atoms, 50, 25,
                                        View(elev=0, azim=0, show_labels=False,
                                             see_through=True), qm)
    _depth, ink, colour, owner = ghosted.dot_at(cx, cy)
    host = geometry_text._desaturate(element_color("O", view.background))
    qm_only = geometry_text.render_dots(atoms, 50, 25, view, {0, 1, 2})
    # Render the QM atom alone at the same framing by passing only atom 0's
    # dot colour from the continuous sphere shader at the centre normal (0,0,1).
    diff_scale, _ = geometry_text._shade_factors(0.0, 0.0, 1.0)
    qm_behind = tuple(min(255.0, c * diff_scale)
                      for c in element_color("C", view.background))
    expected = tuple(SEE_THROUGH_ALPHA * h + (1 - SEE_THROUGH_ALPHA) * b
                     for h, b in zip(host, qm_behind))
    check("with x on the host dot is ghosted toward the QM colour behind it",
          ink != 0 and max(abs(a - b) for a, b in zip(colour, expected)) <= 2,
          f"{colour} vs {expected} (qm_only={qm_only.dot_at(cx, cy)})")
    check("and the QM atom behind owns the dot, so a click picks it",
          owner == 0 and geometry_text.atom_at(ghosted, (cx // 2, cy // 4), (50, 25)) == 0,
          f"{owner} {geometry_text.atom_at(ghosted, (cx // 2, cy // 4), (50, 25))}")

    far = None
    for k in range(len(ghosted.owner)):
        # An environment-owned dot has no QM atom behind it.
        if ghosted.owner[k] in (1, 2) and ghosted.ink[k]:
            far = ghosted.colour[k]
            break
    expected = tuple(SEE_THROUGH_ALPHA * h + (1 - SEE_THROUGH_ALPHA) * b
                     for h, b in zip(host, view.background))
    check("a host dot with no QM atom behind it fades toward the background",
          far is not None and max(abs(a - b) for a, b in zip(far, expected)) <= 1,
          f"{far} vs {expected}")


def test_text_labels_are_the_visible_unpicked_qm_atoms_numbers():
    print("\nl writes the visible, unpicked QM atoms' numbers")
    from chemchi.core.geometry import LABEL_RGB, View
    from chemchi.shared import geometry_text

    atoms = [("C", 2.0, 0.0, 0.0),      # 0: near, picked
             ("C", -2.0, 0.0, 0.0),     # 1: hidden directly behind 0
             ("C", 0.0, 2.0, 0.0),      # 2: visible, labelled
             ("O", 0.0, -4.0, 1.6), ("O", 0.0, -4.0, -1.6),  # environment
             ("H", 0.0, 0.0, 0.0)]      # hidden by show_hydrogens
    qm = {0, 1, 2}
    view = View(elev=0, azim=0, show_labels=True, show_hydrogens=False, selected=(0,))
    cells = (60, 30)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view, qm)
    labels = {chars: style for chars, style, _depth in frame.glyphs.values()}
    check("only the visible unpicked QM atom and the pick are labelled",
          labels == {"0": geometry_text._style(LABEL_RGB, view.background),
                     "2": geometry_text._style(LABEL_RGB, view.background)},
          f"{labels}")
    check("a hidden QM atom and a hidden hydrogen get no label",
          "1" not in labels and "5" not in labels)

    check("a label sits at its atom's own cell",
          all(frame.glyphs.get(int(projected[1]) // 4 * cells[0]
                               + int(projected[0]) // 2) is not None
              for projected in (frame.projected[0], frame.projected[2])))

    wire = [("C", 0.0, -0.9, 0.0), ("C", 0.0, 0.9, 0.0)]
    wire_view = View(elev=0, azim=0, representation="wireframe", show_labels=True)
    wire_frame = geometry_text.render_dots(wire, cells[0], cells[1], wire_view)
    wire_labels = {chars for chars, _style, _depth in wire_frame.glyphs.values()}
    check("in wireframe a bonded QM atom is labelled through its bond halves",
          wire_labels == {"0", "1"}, f"{wire_labels}")


def test_distance_labels_are_the_qm_qm_bond_lengths():
    print("\ndistances: each visible QM-QM bond's length, two decimals, centred on "
          "its midpoint")
    from chemchi.core.geometry import DISTANCE_RGB, View
    from chemchi.shared import geometry_text

    cells = (60, 30)

    def midpoint(frame, i, j):
        """The cell holding the pair's projected midpoint."""
        return (int((frame.projected[i][0] + frame.projected[j][0]) / 2) // 2,
                int((frame.projected[i][1] + frame.projected[j][1]) / 2) // 4)

    def written(frame, i, j, length):
        """The glyphs of a `length`-character label centred on the pair's
        midpoint cell, from the cell the centring starts at."""
        col, row = midpoint(frame, i, j)
        start = col - (length - 1) // 2
        out = []
        for offset in range(length):
            glyph = frame.glyphs.get(row * cells[0] + start + offset)
            if glyph is None:
                break
            out.append(glyph)
        return out

    def label(frame, i, j):
        glyphs = written(frame, i, j, 4)
        return "".join(chars for chars, _style, _depth in glyphs)[:4], glyphs

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.0, 0.96, 0.0),      # the QM pair
             ("C", 5.0, 0.0, 0.0), ("C", 5.0, 1.4, 0.0)]        # an environment pair
    view = View(elev=0, azim=0, show_labels=False)
    measured = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False,
                            show_distances=True), {0, 1})
    digits, glyphs = label(measured, 0, 1)
    check("the QM O-H distance is written at the pair's midpoint cell, two decimals",
          digits == "0.96", f"{digits!r} {glyphs}")
    check("in the shared distance colour",
          glyphs and all(style == geometry_text._style(DISTANCE_RGB, view.background)
                         for _chars, style, _depth in glyphs))
    col, row = midpoint(measured, 0, 1)
    start = col - (len("0.96") - 1) // 2
    check("the number straddles the midpoint: it starts left of it, and the "
          "midpoint cell holds its middle character",
          start == col - 1
          and measured.glyphs[col + row * cells[0]][0] == "0.96"[col - start]
          and set(measured.glyphs) == {row * cells[0] + start + offset
                                       for offset in range(len("0.96"))},
          f"midpoint {col}, start {start}, glyphs {measured.glyphs}")
    env = geometry_text.render_dots(
        [("O", 0.0, 0.0, 0.0), ("C", 5.0, 0.0, 0.0), ("C", 5.0, 1.4, 0.0)],
        *cells, View(elev=0, azim=0, show_labels=False,
                     show_distances=True), {0})
    check("an environment pair draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in env.glyphs.values()),
          f"{env.glyphs}")

    silent = geometry_text.render_dots(atoms, *cells, view, {0, 1})
    check("without show_distances nothing is written at the same cell",
          not written(silent, 0, 1, 4), f"{written(silent, 0, 1, 4)}")

    pair = [("H", 0.0, 0.0, 0.0), ("H", 0.0, 0.70, 0.0)]
    shown = geometry_text.render_dots(
        pair, *cells, View(elev=0, azim=0, show_labels=False,
                           show_distances=True), {0, 1})
    check("a QM H-H pair draws its distance when the hydrogens are shown",
          label(shown, 0, 1)[0] == "0.70", f"{shown.glyphs}")

    hidden = geometry_text.render_dots(
        pair, *cells, View(elev=0, azim=0, show_labels=False,
                           show_hydrogens=False, show_distances=True), {0, 1})
    check("a pair with show_hydrogens off draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in hidden.glyphs.values()),
          f"{hidden.glyphs}")

    # Occlusion: a much nearer, larger vdW ball covers atoms behind it.
    def vdw(pair_atoms):
        return geometry_text.render_dots(
            pair_atoms, *cells, View(elev=0, azim=0, show_labels=False,
                                     see_through=False, show_distances=True,
                                     representation="vdw"))

    covered = vdw([("K", 4.0, 0.0, 0.0), ("C", 0.0, -0.7, 0.0), ("C", 0.0, 0.7, 0.0)])
    check("a pair with both ends hidden behind a nearer atom draws no distance",
          not any(chars.isdigit() for chars, _style, _depth in covered.glyphs.values()),
          f"{covered.glyphs}")
    one_shown = vdw([("K", 4.0, 0.0, 0.0), ("C", 0.0, 0.0, 0.0), ("C", 0.0, 1.7, 0.0)])
    check("with one end visible the same pair draws it",
          label(one_shown, 1, 2)[0] == "1.70", f"{one_shown.glyphs}")


def test_a_pick_is_ringed_and_labelled_in_text():
    print("\na pick is a cyan ring at the shared ring scale, with its number at the centre")
    import math as _math
    from chemchi.core.geometry import (
        BALL_SCALE, DEFAULT_VDW_RADIUS, LABEL_RGB, SELECTION_RGB,
        SELECTION_RING_SCALE, VDW_RADII, View,
    )
    from chemchi.shared import geometry_text

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    for hidden in (False, True):
        view = View(elev=0, azim=0, show_labels=False, show_hydrogens=not hidden,
                    selected=(1,))
        frame = geometry_text.render_dots(atoms, 40, 12, view)
        sx, sy = frame.projected[1][0], frame.projected[1][1]
        ring = [k for k in range(len(frame.owner))
                if frame.colour[k] == SELECTION_RGB and frame.ink[k]]
        radii = [_math.hypot(k % frame.dots_w - sx, k // frame.dots_w - sy) for k in ring]
        expected = max(2.5, SELECTION_RING_SCALE * BALL_SCALE
                       * VDW_RADII.get("H", DEFAULT_VDW_RADIUS) * frame.scale)
        check(f"the pick's ring is at the shared scale, hidden={hidden}",
              ring and abs(max(radii) - expected) <= 1,
              f"{max(radii) if radii else None:.2f} vs {expected:.2f}")
        labels = {chars for chars, style, _depth in frame.glyphs.values()
                  if style == geometry_text._style(LABEL_RGB, view.background)}
        check(f"and the picked atom's number is at its centre, hidden={hidden}",
              "1" in labels, f"{labels}")

    atoms = geometry_text.render_dots(
        [("O", 0.0, 0.0, 0.0), ("C", -2.5, 0.0, 0.0), ("C", -2.5, 1.4, 0.0)],
        40, 12, View(elev=0, azim=0, show_labels=False, selected=(0,)), {1, 2})
    check("a picked atom behind the host is still ringed and labelled",
          atoms is not None
          and any(chars == "0" for chars, _style, _depth in atoms.glyphs.values()))


def test_a_pick_ring_leaves_the_owner_map_alone():
    print("\na pick's ring paints over the frame, it takes no dot in "
          "the owner map")
    from chemchi.core.geometry import SELECTION_RGB, View
    from chemchi.shared import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),   # 0: the picked atom, at the back
             ("O", 2.0, 0.0, 0.62)]   # 1: nearer, under the pick's ring
    cells = (40, 20)
    plain_view = View(elev=0, azim=0, show_labels=False)
    plain = geometry_text.render_dots(atoms, *cells, plain_view)
    picked = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False,
                            selected=(0,)))
    changed = [((col, row),
                geometry_text.atom_at(plain, (col, row), cells),
                geometry_text.atom_at(picked, (col, row), cells))
               for row in range(cells[1]) for col in range(cells[0])
               if geometry_text.atom_at(plain, (col, row), cells)
               != geometry_text.atom_at(picked, (col, row), cells)]
    check("atom_at answers the same in every cell with atom 0 picked as without",
          not changed, f"{changed[:8]}")
    check("the pick's ring is still drawn in its cyan",
          any(picked.colour[k] == SELECTION_RGB and picked.ink[k]
              for k in range(len(picked.owner))))

    grouped = geometry_text.render_dots(
        atoms, *cells, View(elev=0, azim=0, show_labels=False,
                            group=frozenset({0, 1})))
    changed_owners = [(k, grouped.owner[k], plain.owner[k])
                      for k in range(len(plain.owner))
                      if grouped.owner[k] != plain.owner[k]]
    check("the group's tint leaves every dot's owner alone",
          grouped.owner == plain.owner, f"{changed_owners[:5]}")


def test_a_pick_ring_owns_the_cells_it_touches():  # noqa: C901
    print("\ntext mode: a pick's ring owns every cell it touches, so its cyan "
          "never repaints the picture it crosses")
    from chemchi.core.geometry import SELECTION_RGB, View
    from chemchi.shared import geometry_text

    def cyan_cells(frame):
        """`{cell: the colours of its inked dots}` for every cyan cell."""
        out = {}
        for row in range(frame.height):
            for col in range(frame.width):
                c = row * frame.width + col
                if not frame.cell_bits[c]:
                    continue
                colours = set()
                for dy in range(row * 4, min(row * 4 + 4, frame.dots_h)):
                    for dx in range(col * 2, min(col * 2 + 2, frame.dots_w)):
                        k = dy * frame.dots_w + dx
                        if frame.ink[k]:
                            colours.add(frame.colour[k])
                if SELECTION_RGB in colours:
                    out[(col, row)] = colours
        return out

    def check_a_pick(frame, label):
        cells = cyan_cells(frame)
        leaks = [(cell, colours) for cell, colours in cells.items()
                 if len(colours) > 1]
        check(f"{label}: the ring is drawn and mixes with no other colour",
              cells and not leaks, f"{len(cells)} cells, leaks {leaks[:4]}")

    # A water molecule: the picked hydrogen's ring passes through cells that
    # hold the oxygen's ring.
    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.9295, 0.0)]
    view = View(elev=0, azim=0, show_labels=False, selected=(1,))
    frame = geometry_text.render_dots(water, 40, 12, view)
    check_a_pick(frame, "a picked hydrogen")
    check("the picked atom's own circle is still drawn in its colour",
          any(frame.ink[k] and frame.owner[k] == 1
              and frame.colour[k] != SELECTION_RGB for k in range(len(frame.owner))))

    # And on a real molecule, where the ring crosses bonds and neighbours.
    atoms = geometry_fixture()
    for representation in ("cpk", "vdw"):
        frame = geometry_text.render_dots(
            atoms, 100, 40, View(show_labels=False, representation=representation,
                                 selected=(20,)))
        check_a_pick(frame, f"{representation}: 133 atoms")


def test_the_group_tints_an_environment_atoms_bonds():
    print("\nan environment atom in the group has its bond halves tinted")
    from chemchi.core.geometry import GROUP_RGB, GROUP_TINT, View, element_color
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 0.0, 3.0, 0.0), ("O", 0.0, 4.4, 0.0)]
    qm = {0}
    view = View(elev=0, azim=0, show_labels=False, group=frozenset({1}))
    frame = geometry_text.render_dots(atoms, 50, 25, view, qm)
    colours = {frame.colour[k] for k in range(len(frame.owner))
               if frame.owner[k] == 1 and frame.ink[k]}
    base = geometry_text._desaturate(element_color("O", view.background))
    expected = tuple(c * (1 - GROUP_TINT) + g * GROUP_TINT for c, g in zip(base, GROUP_RGB))
    check("the environment bond half is drawn mixed toward GROUP_RGB",
          colours and max(max(abs(a - b) for a, b in zip(colour, expected))
                          for colour in colours) <= 1,
          f"{colours} vs {expected}")


def test_the_group_tints_once_with_see_through():
    print("\na group atom's dots get one GROUP_TINT mix, after the "
          "see-through composite")
    from chemchi.core.geometry import GROUP_RGB, GROUP_TINT, View
    from chemchi.shared import geometry_text

    atoms = [("C", -2.0, 0.0, 0.0),           # QM, behind the host bond
             ("O", 2.0, -0.7, 0.0), ("O", 2.0, 0.7, 0.0)]  # the host bond
    qm = {0}
    for see_through in (False, True):
        base = dict(elev=0, azim=0, show_labels=False,
                    see_through=see_through)
        plain = geometry_text.render_dots(atoms, 50, 25, View(**base), qm)
        for member in (0, 1):
            grouped = geometry_text.render_dots(
                atoms, 50, 25, View(**base, group=frozenset({member})), qm)
            seen = bad = 0
            for k in range(len(plain.owner)):
                if plain.owner[k] != member or not plain.ink[k]:
                    continue
                seen += 1
                want = tuple((1 - GROUP_TINT) * c + GROUP_TINT * g
                             for c, g in zip(plain.colour[k], GROUP_RGB))
                got = grouped.colour[k]
                if max(abs(a - b) for a, b in zip(want, got)) > 1:
                    if bad == 0:
                        first = (plain.colour[k], want, got)
                    bad += 1
            check(f"group atom {member} is tinted exactly once, x={see_through}",
                  seen > 0 and bad == 0,
                  f"{bad}/{seen} differ" + (f", e.g. {first}" if bad else ""))


def test_the_text_palette_is_one_shared_contrast_rule():
    print("\none contrast function, no text-only styles left")
    import re
    from chemchi.core.geometry import (
        MIN_CONTRAST_LUMA, View, element_color, luma,
    )
    from chemchi.shared import geometry_text

    source = Path(HERE).parent / "src" / "chemchi"
    stale = []
    helpers = []
    for path in sorted(source.rglob("*.py")):
        body = path.read_text()
        for name in ("SELECTED_STYLE", "GROUP_STYLE", "_STYLE_LIGHT",
                     "TEXT_ELEMENT_COLORS_LIGHT", "SHOW_HYDROGENS_UP_TO"):
            if re.search(r"\b%s\b" % re.escape(name), body):
                stale.append((path.name, name))
        if path.name == "geometry_text.py":
            helpers += [(path.name, name) for name in re.findall(r"def (\w+)", body)
                        if name in ("_is_light", "element_color", "contrast")]
    check("the text-only styles and the old hydrogen cap are gone", not stale, f"{stale}")
    check("the renderer defines no colour-contrast helper of its own",
          not helpers, f"{helpers}")

    for element in ("H", "C", "N", "O", "S", "Cl", "Br", "P"):
        adjusted = element_color(element, (240, 240, 240))
        gap = abs(240 - luma(adjusted))
        check(f"{element} on a 240 surface: a {gap:.0f} luma gap",
              gap >= MIN_CONTRAST_LUMA - 0.5 or element in ("H", "C"),
              f"{adjusted} {gap:.0f}")
    check("H keeps its (112, 112, 112) override",
          element_color("H", (240, 240, 240)) == (112, 112, 112))
    light = (216, 216, 216)
    check("on textual-light's 216 surface H keeps its override and C its #383838",
          element_color("H", light) == (112, 112, 112)
          and element_color("C", light) == (56, 56, 56))
    check("and every other listed element is adjusted to a 120 luma gap",
          all(abs(216 - luma(element_color(element, light))) >= MIN_CONTRAST_LUMA
              for element in ("N", "O", "S", "Cl", "Br", "P")),
          {element: element_color(element, light) for element in ("N", "O", "S", "Cl", "Br", "P")})
    check("a dark background adjusts nothing",
          all(element_color(element, (30, 30, 30))
              == tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
              for element, h in (("H", "#FFFFFF"), ("C", "#909090"), ("S", "#FFFF30"))))

    # On a light surface the renderer draws every element continuously shaded
    # from its adjusted colour, keeping the element's hue ratios.
    elements = ["H", "C", "N", "O", "S", "Cl", "Br", "P"]
    atoms = [(element, 5.0 * math.cos(2 * math.pi * k / len(elements)),
              5.0 * math.sin(2 * math.pi * k / len(elements)), 0.0)
             for k, element in enumerate(elements)]
    view = View(show_labels=False, background=(240, 240, 240))
    cells = (40, 20)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view)
    for i, element in enumerate(elements):
        own = element_color(element, (240, 240, 240))
        ring_cols = [frame.colour[k]
                     for k in _fill_dots(frame, i, geometry_text._RING)]
        fill_cols = [frame.colour[k]
                     for k in _fill_dots(frame, i, geometry_text._FILL)]

        def scaled_from_own(rgb):
            peak = max(own)
            ratio = max(rgb) / peak if peak else 0.0
            return (0.0 < ratio <= 1.0 + 1e-6
                    and all(abs(c - o * ratio) <= 1e-3 for c, o in zip(rgb, own)))

        check(f"{element} on a light surface: ring dots shade continuously from adjusted colour",
              bool(ring_cols) and all(scaled_from_own(c) for c in ring_cols)
              and len(set(ring_cols)) > 1,
              f"{len(ring_cols)} ring dots")
        check(f"{element} on a light surface: fill dots shade continuously from adjusted colour",
              bool(fill_cols) and all(scaled_from_own(c) for c in fill_cols)
              and len(set(fill_cols)) > 1,
              f"{len(fill_cols)} fill dots")
        brightest = max(ring_cols, key=sum)
        check(f"{element} on a light surface: brightest ring dot is near its adjusted colour",
              all(0.90 * o - 1.0 <= b <= o + 1.0 for b, o in zip(brightest, own)),
              f"{brightest} vs {own}")

    # The public styles the text pane had are no longer its own.
    check("geometry_text no longer carries a palette of its own",
          not hasattr(geometry_text, "TEXT_ELEMENT_COLORS_LIGHT")
          and not hasattr(geometry_text, "QM_BOND_STYLE_LIGHT"))


def test_bond_orders_draw_the_lines_the_reading_names():
    print("\nan order is one reading, drawn as the lines it names")
    from chemchi.core.bondorders import BondOrders, lines
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, -0.8, 0.0), ("O", 0.0, 0.8, 0.0)]
    view = View(elev=0, azim=0, show_labels=False)

    def orders(value, covered=(0, 1)):
        return BondOrders("Mayer", {} if value is None else {(0, 1): value}, frozenset(covered))

    check("the reading: None solid, 0.3 and 0.0 dashed, 1.0 one, 1.5 solid+dashed, 2.0 two, 3.0 three",
          lines(None) == ("solid",) and lines(0.3) == ("dashed",)
          and lines(0.0) == ("dashed",) and lines(1.0) == ("solid",)
          and lines(1.5) == ("solid", "dashed") and lines(2.0) == ("solid", "solid")
          and lines(3.0) == ("solid", "solid", "solid"),
          f"{lines(None)} {lines(0.3)} {lines(1.5)} {lines(2.0)} {lines(3.0)}")

    single = geometry_text.render_dots(atoms, 40, 20, view)
    double = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(2.0))
    mx = int((single.projected[0][0] + single.projected[1][0]) / 2)
    my = int((single.projected[0][1] + single.projected[1][1]) / 2)
    wire_view = View(elev=0, azim=0, show_labels=False,
                     representation="wireframe")
    wire_single = geometry_text.render_dots(atoms, 40, 20, wire_view)
    wire_double = geometry_text.render_dots(atoms, 40, 20, wire_view,
                                            bond_orders=orders(2.0))
    dbl_sep = max(geometry_text._BOND_DOUBLE_SEP_ANG * double.scale,
                  max(geometry_text._BOND_MIN_MULTI_DOTS,
                      geometry_text._BOND_DOUBLE_RADIUS_ANG * double.scale)
                  + geometry_text._BOND_MULTI_GAP_HALF)
    dbl_off = int(round(dbl_sep))
    check("text: in CPK a 2.0 order draws two symmetric shaded cylinders straddling a "
          "center gap, 1.0 draws one centered cylinder, and wireframe draws lines",
          double.dot_at(mx, my)[1] == 0
          and double.dot_at(mx, my - dbl_off)[1] != 0
          and double.dot_at(mx, my + dbl_off)[1] != 0
          and double.dot_at(mx, my + dbl_off + 1)[1] != 0
          and single.dot_at(mx, my)[1] != 0
          and wire_double.dot_at(mx, my + 2)[1] != 0
          and wire_single.dot_at(mx, my + 2)[1] == 0,
          f"mid={double.dot_at(mx, my)} -{dbl_off}={double.dot_at(mx, my - dbl_off)} "
          f"+{dbl_off}={double.dot_at(mx, my + dbl_off)}")

    triple = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(3.0))
    tri_br = max(geometry_text._BOND_MIN_MULTI_DOTS,
                 geometry_text._BOND_TRIPLE_RADIUS_ANG * triple.scale)
    tri_off = int(round(max(geometry_text._BOND_TRIPLE_SEP_ANG * triple.scale,
                            2.0 * tri_br + 1.0)))
    check("text: 3.0 draws three parallel shaded cylinders (center and both sides)",
          triple.dot_at(mx, my)[1] != 0
          and triple.dot_at(mx, my + tri_off)[1] != 0
          and triple.dot_at(mx, my - tri_off)[1] != 0,
          f"mid={triple.dot_at(mx, my)} +{tri_off}={triple.dot_at(mx, my + tri_off)} "
          f"-{tri_off}={triple.dot_at(mx, my - tri_off)}")

    def axis_dots(frame):
        return sum(1 for x, y in _bresenham(int(frame.projected[0][0]), int(frame.projected[0][1]),
                                            int(frame.projected[1][0]), int(frame.projected[1][1]))
                   if frame.dot_at(x, y)[1])

    solid, dashed = axis_dots(single), axis_dots(
        geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(0.3)))
    check("text: 0.3 and a covered pair the block omits draw a dashed cylinder, fewer dots than 1.0",
          dashed < solid
          and axis_dots(geometry_text.render_dots(atoms, 40, 20, view,
                                                  bond_orders=orders(0.0))) == dashed,
          f"solid {solid}, dashed {dashed}")

    aromatic = geometry_text.render_dots(atoms, 40, 20, view, bond_orders=orders(1.5))
    line = list(_bresenham(int(aromatic.projected[0][0]), my + dbl_off,
                           int(aromatic.projected[1][0]), my + dbl_off))
    aromatic_dots = sum(1 for x, y in line if aromatic.dot_at(x, y)[1])
    solid_line = sum(1 for x, y in _bresenham(int(double.projected[0][0]), my + dbl_off,
                                              int(double.projected[1][0]), my + dbl_off)
                     if double.dot_at(x, y)[1])
    check("text: 1.5 draws one solid cylinder and one dashed cylinder, the dashed one sparser",
          aromatic_dots > 0 and aromatic_dots < solid_line,
          f"{aromatic_dots} vs {solid_line}")

    uncovered = geometry_text.render_dots(atoms, 40, 20, view,
                                          bond_orders=BondOrders("Mayer", {}, frozenset({0})))
    check("text: an uncovered pair draws one solid line, the same as 1.0",
          uncovered.to_text() == geometry_text.render_dots(
              atoms, 40, 20, view, bond_orders=orders(1.0)).to_text())
    check("text: no orders block at all draws the same as order 1.0",
          single.to_text() == geometry_text.render_dots(
              atoms, 40, 20, view, bond_orders=orders(1.0)).to_text())


def test_bond_orders_come_from_the_core():
    print("\nthe renderer owns no rule for reading an order")
    import re
    source = Path(HERE).parent / "src" / "chemchi"
    body = (source / "shared" / "geometry_text.py").read_text()
    found = [definition for definition in re.findall(r"def (\w+)", body)
             if "order" in definition]
    check("no order-to-drawing function lives in the renderer", not found, f"{found}")
    from chemchi.core import bondorders
    check("the one reading is the core's", callable(bondorders.lines))


def test_a_dot_aspect_keeps_a_rings_shape():
    print("\na terminal cell's dot aspect stretches a ring and keeps it round")
    import math

    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0)]
    # Dots are 120x160 here, so the width frames the ring at both aspects and
    # a row's growth is the aspect's alone.
    cells = (60, 40)
    view = View(elev=0, azim=0, zoom=0.1, show_labels=False)

    def ring(aspect):
        frame = geometry_text.render_dots(atoms, cells[0], cells[1], view,
                                          dot_aspect=aspect)
        dots = [(k % frame.dots_w, k // frame.dots_w) for k in range(len(frame.owner))
                if frame.owner[k] == 0 and frame.ink[k]]
        return (max(x for x, _ in dots) - min(x for x, _ in dots),
                max(y for _, y in dots) - min(y for _, y in dots)), frame

    (wide, tall), frame = ring(1.0)
    R = atom_radius("C", "cpk", False) * frame.scale
    check("the carbon's ring is at least 3 dots across", R >= 3 and wide >= 3,
          f"R {R:.1f}, {wide} dots")
    (wide12, tall12), _frame = ring(1.2)
    check("at dot_aspect 1.2 the ring's row extent is ceil(1.2 x) its 1.0 extent (+/-1)",
          abs(tall12 - math.ceil(1.2 * tall)) <= 1 and wide12 == wide,
          f"x {wide} -> {wide12}, rows {tall} -> {tall12}")


def test_the_default_dot_aspect_draws_the_stage_four_frame():
    print("\nno aspect is byte-for-byte the 2x4 cell's frame")
    from chemchi.core.geometry import REPRESENTATIONS, View
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    layer = geometry_qm_region(atoms)
    same = []
    for qm in (None, layer):
        for representation in REPRESENTATIONS:
            view = View(representation=representation, show_labels=True)
            placed = geometry_text.render(atoms, 50, 25, view, qm)
            explicit = geometry_text.render(atoms, 50, 25, view, qm, dot_aspect=1.0)
            same.append(placed.plain == explicit.plain
                        and list(placed.spans) == list(explicit.spans))
    check("every representation and layer renders the same text and spans with "
          "the argument omitted and with 1.0", all(same), f"{same}")


def test_no_atom_leaves_the_pane_at_any_dot_aspect():
    print("\nan aspect stretches the frame so an atom's ring still fits the pane")
    import math

    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    cells = (60, 30)
    outside = []
    for aspect in (0.8, 1.2, 1.5):
        for representation in ("cpk", "vdw"):
            for azim in range(0, 360, 30):
                for elev in (-60, 0, 60):
                    frame = geometry_text.render_dots(
                        atoms, cells[0], cells[1],
                        View(elev=elev, azim=azim, representation=representation,
                             show_labels=False), dot_aspect=aspect)
                    for i, (element, *_rest) in enumerate(atoms):
                        R = atom_radius(element, representation) * frame.scale
                        across, down = math.ceil(R), math.ceil(R * aspect)
                        cxi, cyi = (int(round(frame.projected[i][0])),
                                    int(round(frame.projected[i][1])))
                        if not (across <= cxi < frame.dots_w - across
                                and down <= cyi < frame.dots_h - down):
                            outside.append((aspect, representation, azim, elev, i))
    check("every atom's ring stays inside the pane, at 12 azimuths x 3 elevations",
          not outside, f"{outside[:5]}")


def test_picking_follows_the_dot_aspect():
    print("\nthe fallback pick follows the aspect the frame was drawn with")
    from chemchi.core.geometry import View, pick_atom, screen_positions
    from chemchi.shared import geometry_text

    # World z is screen y at elev 0, azim 0, and these hydrogens are about a
    # dot and a half across here, so each is a couple of braille dots.
    atoms = [("H", 0.0, 0.0, 6.4), ("H", 0.0, 0.0, -6.4)]
    view = View(elev=0, azim=0, show_labels=False)
    frame, cells = (64, 100), (32, 25)
    click = (16, 3)  # the cell the aspect-1.2 position is drawn in
    drawn = geometry_text.render_dots(atoms, cells[0], cells[1], view, dot_aspect=1.2)
    check("at dot_aspect 1.2 this small atom's own dots are in the clicked cell",
          geometry_text.atom_at(drawn, click, cells) == 0,
          f"{[drawn.dot_at(dx, dy) for dx, dy in ((32, 15), (32, 14))]}")
    check("at dot_aspect 1.2 the fallback picks the atom drawn under the click",
          pick_atom(atoms, view, frame, cells, click, dot_aspect=1.2) == 0)
    check("at the default aspect the same click picks nothing: only the corrected "
          "position reaches PICK_RADIUS_CELLS",
          pick_atom(atoms, view, frame, cells, click) is None)

    plain = screen_positions(atoms, view, frame)
    stretched = screen_positions(atoms, view, frame, 1.2)
    check("screen_positions stretches y about the frame's centre by the aspect",
          abs((frame[1] / 2 - stretched[0][1])
              - 1.2 * (frame[1] / 2 - plain[0][1])) <= 1e-9,
          f"{plain[0]} vs {stretched[0]}")


def test_a_label_never_writes_over_a_picks_number():
    print("\npicks draw last, so with `l` on no neighbour's label "
          "writes over a pick's number")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    cells = (60, 30)
    view = View(elev=0, azim=0, show_labels=True, selected=(12,))
    # Twelve carbons spread out below, so the pick has a two-digit number;
    # atom 12 at the origin and atom 13 one cell to its right.
    placed = None
    for gap in (0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5):
        atoms = [("C", 0.0, -10.0 + 20.0 * k / 11, -6.0) for k in range(12)]
        atoms += [("C", 0.0, 0.0, 0.0), ("C", 0.0, gap, 0.0)]
        frame = geometry_text.render_dots(atoms, *cells, view)
        c12 = (int(frame.projected[12][0]) // 2, int(frame.projected[12][1]) // 4)
        c13 = (int(frame.projected[13][0]) // 2, int(frame.projected[13][1]) // 4)
        if c13 == (c12[0] + 1, c12[1]):
            placed = (atoms, c12)
            break
    check("a separation puts atom 13's label in the second cell of pick 12's number",
          placed is not None)
    if placed is not None:
        atoms, c12 = placed
        line = geometry_text.render(atoms, *cells, view).plain.split("\n")[c12[1]]
        check("the pick's cells read 12, not the neighbour's label",
              line[c12[0]:c12[0] + 2] == "12", repr(line[c12[0]:c12[0] + 3]))

    atoms = geometry_fixture()
    wrong = []
    for i in range(len(atoms)):
        picked = View(show_labels=True, selected=(i,))
        frame = geometry_text.render_dots(atoms, 100, 40, picked)
        col, row = int(frame.projected[i][0]) // 2, int(frame.projected[i][1]) // 4
        line = geometry_text.render(atoms, 100, 40, picked).plain.split("\n")[row]
        if line[col:col + len(str(i))] != str(i)[:100 - col]:
            wrong.append((i, line[col:col + 3]))
    check("on the 133-atom fixture with `l` on, every single pick shows its own number",
          not wrong, f"{len(wrong)} of {len(atoms)}, e.g. {wrong[:5]}")


def test_a_glyph_outside_the_pane_is_not_written():
    print("\na glyph outside the pane's columns is dropped, and one "
          "that runs past the right edge is clipped")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    cells = (30, 12)
    atoms = [("C", 1.5 * k, 1.5 * k, 0.0) for k in range(-6, 7)]
    for azim in (0, 90):
        view = View(elev=0, azim=azim, show_labels=False, zoom=3.0,
                    selected=(12,))
        text = geometry_text.render(atoms, *cells, view).plain
        lines = text.split("\n")
        check(f"atom 12's label is outside the pane at azim {azim} and is not written",
              "12" not in text, f"{[(r, line.index('12')) for r, line in enumerate(lines) if '12' in line]}")

    # A label that starts in the last column keeps its first character and
    # drops the second, so the row stays exactly the pane's width.
    line = [("C", 0.0, 1.5 * k, 0.0) for k in range(-6, 7)]
    zoom = None
    for tenth in range(80, 200):
        candidate = tenth / 100.0
        frame = geometry_text.render_dots(
            line, *cells, View(elev=0, azim=0, show_labels=False,
                               zoom=candidate, selected=(12,)))
        if int(frame.projected[12][0]) // 2 == cells[0] - 1:
            zoom = candidate
            break
    check("a zoom puts atom 12's centre in the pane's last column", zoom is not None,
          f"{zoom}")
    if zoom is not None:
        text = geometry_text.render(
            line, *cells, View(elev=0, azim=0, show_labels=False,
                               zoom=zoom, selected=(12,))).plain
        rows = text.split("\n")
        row = int(frame.projected[12][1]) // 4
        check("its clipped label writes the first digit in the last column",
              rows[row][cells[0] - 1] == "1" and "12" not in text,
              f"{rows[row]!r}")
        check("and no row wraps past the pane's width",
              all(len(each) == cells[0] for each in rows),
              f"{[len(each) for each in rows]}")


def test_the_text_owner_map_picks_the_atom_it_drew():
    print("\nthe dot owner map names the atom drawn under the click")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    view = View(show_labels=False)
    cells = (60, 30)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], view)

    def owns_dot(atom, cell):
        x0, y0 = cell[0] * 2, cell[1] * 4
        return atom is not None and any(
            frame.owner[(y0 + dy) * frame.dots_w + x0 + dx] == atom
            for dy in range(4) for dx in (0, 1))

    checked = 0
    bad = []
    for i, (sx, sy, _depth) in enumerate(frame.projected):
        cell = (int(sx) // 2, int(sy) // 4)
        if not (0 <= cell[0] < cells[0] and 0 <= cell[1] < cells[1]):
            continue
        checked += 1
        picked = geometry_text.atom_at(frame, cell, cells)
        if not owns_dot(picked, cell):
            bad.append((i, cell, picked))
    check("every visible atom's centre cell is checked",
          checked == sum(1 for sx, sy, _d in frame.projected
                         if 0 <= int(sx) // 2 < cells[0]
                         and 0 <= int(sy) // 4 < cells[1]),
          f"{checked} checked of {len(atoms)}")
    check("the pick names an atom that draws in the clicked cell", not bad, f"{bad[:5]}")

    hidden = View(show_labels=False, show_hydrogens=False)
    frame = geometry_text.render_dots(atoms, cells[0], cells[1], hidden)
    hydrogen = next(i for i, atom in enumerate(atoms) if atom[0] == "H")
    check("a hidden hydrogen owns no dot and cannot be clicked",
          not any(owner_index == hydrogen for owner_index in frame.owner)
          and geometry_text.atom_at(
              frame, (int(frame.projected[hydrogen][0]) // 2,
                      int(frame.projected[hydrogen][1]) // 4), cells) != hydrogen)

    check("with no atoms there is no frame and no pick",
          geometry_text.render_dots([], 20, 10) is None
          and geometry_text.atom_at(None, (1, 1), (20, 10)) is None)


def _braille_layout_mismatches(frame):
    """Return any dot or cell whose braille bits deviate from Unicode layout."""
    braille_bits = (0x01, 0x02, 0x04, 0x40, 0x08, 0x10, 0x20, 0x80)
    bad = []
    for row in range(frame.height):
        for col in range(frame.width):
            cell_mask = 0
            for dy in range(row * 4, row * 4 + 4):
                for dx in range(col * 2, col * 2 + 2):
                    k = dy * frame.dots_w + dx
                    if frame.ink[k]:
                        want_bit = braille_bits[((dx & 1) << 2) | (dy & 3)]
                        if frame.ink[k] != want_bit:
                            bad.append((dx, dy, frame.ink[k], want_bit))
                        cell_mask |= frame.ink[k]
            if cell_mask != frame.cell_bits[row * frame.width + col]:
                bad.append((col, row, cell_mask,
                            frame.cell_bits[row * frame.width + col]))
    return bad


def _check_occlusion_pair(atoms, near, view, qm):
    from chemchi.shared import geometry_text

    rep = view.representation
    st = view.see_through
    grp = bool(view.group)
    frame = geometry_text.render_dots(atoms, 40, 20, view, qm)
    cx = int(round(frame.projected[near][0]))
    cy = int(round(frame.projected[near][1]))
    _d, ink, _col, owner = frame.dot_at(cx, cy)
    check(f"{rep} near={near} st={st} grp={grp}: nearer sphere owns centre dot",
          ink != 0 and owner == near, f"{frame.dot_at(cx, cy)}")
    picked = geometry_text.atom_at(frame, (cx // 2, cy // 4), (40, 20))
    check(f"{rep} near={near} st={st}: atom_at picks nearer atom",
          picked == near, f"{picked}")
    bad_bits = _braille_layout_mismatches(frame)
    check(f"{rep} near={near} st={st}: standard braille bits",
          not bad_bits, f"{bad_bits[:3]}")


def test_front_to_back_and_atom_before_bond_occlusion():
    print("\nfront-to-back atoms and atom-before-bond drawing preserve occlusion, "
          "picking, bond orders and braille bits")
    from chemchi.core.bondorders import BondOrders
    from chemchi.core.geometry import View, atom_radius
    from chemchi.shared import geometry_text

    for rep in ("cpk", "vdw"):
        for atoms, near in (([("C", 1.5, 0.0, 0.0), ("O", -1.5, 0.3, 0.0)], 0),
                            ([("O", -1.5, 0.3, 0.0), ("C", 1.5, 0.0, 0.0)], 1)):
            for see_through, qm, grp in (
                    (False, None, frozenset()),
                    (False, {0, 1}, frozenset({near})),
                    (True, {0, 1}, frozenset({near}))):
                view = View(elev=0, azim=0, show_labels=False,
                            representation=rep, see_through=see_through, group=grp)
                _check_occlusion_pair(atoms, near, view, qm)

    pair = [("C", 0.0, -0.75, 0.0), ("C", 0.0, 0.75, 0.0)]
    orders = BondOrders("Mayer", {(0, 1): 2.0}, frozenset({0, 1}))
    for view, label in (
            (View(elev=0, azim=0, show_labels=False, representation="cpk"),
             "cpk"),
            (View(elev=0, azim=0, show_labels=False, representation="cpk",
                  group=frozenset({0})), "cpk group")):
        frame = geometry_text.render_dots(pair, 40, 20, view, bond_orders=orders)
        r = atom_radius("C", "cpk", True) * frame.scale
        # A shaded 3D cylinder meets the sphere at its outer 1-dot ring (which
        # sits at the sphere's centre depth); strictly inside the sphere body no
        # stick dot can win depth.
        inner_r = r - 1.0
        buried_sticks = []
        for idx in (0, 1):
            cxi = int(round(frame.projected[idx][0]))
            cyi = int(round(frame.projected[idx][1]))
            for k in range(len(frame.ink)):
                if not frame.ink[k]:
                    continue
                d = math.hypot(k % frame.dots_w - cxi, k // frame.dots_w - cyi)
                if d <= inner_r and frame.dots.kind[k] == geometry_text._STICK:
                    buried_sticks.append((idx, k % frame.dots_w, k // frame.dots_w, d))
        check(f"{label}: no buried stick dots inside endpoint spheres",
              not buried_sticks, f"{buried_sticks[:5]}")
        mx = int((frame.projected[0][0] + frame.projected[1][0]) / 2)
        my = int((frame.projected[0][1] + frame.projected[1][1]) / 2)
        dbl_off = int(round(max(
            geometry_text._BOND_DOUBLE_SEP_ANG * frame.scale,
            max(geometry_text._BOND_MIN_MULTI_DOTS,
                geometry_text._BOND_DOUBLE_RADIUS_ANG * frame.scale)
            + geometry_text._BOND_MULTI_GAP_HALF)))
        check(f"{label}: double-bond cylinders still draw outside spheres",
              frame.dot_at(mx, my - dbl_off)[1] != 0
              and frame.dot_at(mx, my + dbl_off)[1] != 0,
              f"{frame.dot_at(mx, my - dbl_off)} {frame.dot_at(mx, my + dbl_off)}")

    wire_frame = geometry_text.render_dots(
        pair, 40, 20,
        View(elev=0, azim=0, show_labels=False, representation="wireframe"),
        bond_orders=orders)
    mx = int((wire_frame.projected[0][0] + wire_frame.projected[1][0]) / 2)
    my = int((wire_frame.projected[0][1] + wire_frame.projected[1][1]) / 2)
    check("wireframe: double-bond lines draw across the bond",
          wire_frame.dot_at(mx, my)[1] != 0 and wire_frame.dot_at(mx, my + 2)[1] != 0,
          f"{wire_frame.dot_at(mx, my)} {wire_frame.dot_at(mx, my + 2)}")


def test_front_to_back_eliminates_occluded_overwrites():
    print("\nfront-to-back atom order and atom-before-bond drawing avoid _refresh_cell "
          "on concentric spheres and coplanar bonds")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    concentric = [("C", -4.0, 0.0, 0.0), ("C", -2.0, 0.0, 0.0),
                  ("C", 0.0, 0.0, 0.0), ("C", 2.0, 0.0, 0.0),
                  ("C", 4.0, 0.0, 0.0)]
    bonded_pair = [("C", 0.0, -0.75, 0.0), ("C", 0.0, 0.75, 0.0)]

    real_refresh = geometry_text._refresh_cell
    calls = []

    def counting_refresh(*args, **kwargs):
        calls.append(args)
        return real_refresh(*args, **kwargs)

    geometry_text._refresh_cell = counting_refresh
    try:
        for rep in ("cpk", "vdw"):
            calls.clear()
            frame = geometry_text.render_dots(
                concentric, 40, 20,
                View(elev=0, azim=0, show_labels=False, representation=rep))
            check(f"{rep} concentric spheres trigger 0 _refresh_cell calls",
                  len(calls) == 0 and frame is not None, f"{len(calls)} calls")
            cx = int(round(frame.projected[4][0]))
            cy = int(round(frame.projected[4][1]))
            check(f"{rep} concentric front atom 4 owns the centre",
                  frame.dot_at(cx, cy)[3] == 4, f"{frame.dot_at(cx, cy)}")

        calls.clear()
        geometry_text.render_dots(
            bonded_pair, 40, 20,
            View(elev=0, azim=0, show_labels=False, representation="cpk"))
        check("cpk bonded pair triggers 0 _refresh_cell calls when atoms draw before bonds",
              len(calls) == 0, f"{len(calls)} calls")
    finally:
        geometry_text._refresh_cell = real_refresh


def _assert_frame_parity(got, want, label):
    from chemchi.shared import geometry_text

    check(f"{label}: cells() identical", got.cells() == want.cells())
    check(f"{label}: to_text().plain identical",
          got.to_text().plain == want.to_text().plain)
    check(f"{label}: cell_bits identical", got.cell_bits == want.cell_bits)
    check(f"{label}: cell_colour identical", got.cell_colour == want.cell_colour)
    cells = (got.width, got.height)
    pick_mismatches = [
        (c, r) for r in range(got.height) for c in range(got.width)
        if geometry_text.atom_at(got, (c, r), cells)
        != geometry_text.atom_at(want, (c, r), cells)]
    check(f"{label}: atom_at identical everywhere", not pick_mismatches,
          f"{pick_mismatches[:3]}")


def test_reuse_frame_parity_and_buffer_identity():
    print("\nreuse=frame matches fresh render_dots bit-for-bit across modes, "
          "see_through, group, labels, picks and shrinks")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = geometry_fixture()
    qm = set(range(40))
    width, height = 60, 30
    cases = [
        ("cpk initial", View(elev=20, azim=-60, zoom=1.2, representation="cpk"), None),
        ("vdw rotated", View(elev=35, azim=45, zoom=1.0, representation="vdw",
                             show_labels=False), None),
        ("wireframe labels+dist", View(elev=10, azim=120, representation="wireframe",
                                       show_labels=True, show_distances=True), None),
        ("see_through + group + pick",
         View(elev=20, azim=-30, representation="cpk", see_through=True,
              group=frozenset({2, 3, 4}), selected=(5,), show_labels=True), qm),
        ("see_through shrunk",
         View(elev=60, azim=90, zoom=0.3, representation="cpk", see_through=True,
              show_labels=False), qm),
        ("shrunk small cpk",
         View(elev=0, azim=0, zoom=0.25, representation="cpk", show_labels=False), None),
    ]
    reused = None
    for label, view, subset in cases:
        want = geometry_text.render_dots(atoms, width, height, view, subset)
        reused = geometry_text.render_dots(atoms, width, height, view, subset,
                                           reuse=reused)
        _assert_frame_parity(reused, want, label)

    # Dimension mismatch allocates a fresh Frame.
    bigger = geometry_text.render_dots(
        atoms, width + 4, height + 2, cases[0][1], reuse=reused)
    check("dimension mismatch allocates a new Frame",
          bigger is not reused and bigger.width == width + 4)

    # Repeated see_through=True into the same reuse Frame keeps exact list identities.
    st_view_a = View(elev=15, azim=10, see_through=True, show_labels=False)
    st_view_b = View(elev=25, azim=70, see_through=True, show_labels=False)
    st_frame = geometry_text.render_dots(atoms, width, height, st_view_a, qm)
    ids_before = (
        id(st_frame), id(st_frame.depth), id(st_frame.ink),
        id(st_frame.cell_bits), id(st_frame.cell_colour),
        id(st_frame._qm_dots.depth), id(st_frame._env_dots.depth),
    )
    st_frame2 = geometry_text.render_dots(atoms, width, height, st_view_b, qm,
                                          reuse=st_frame)
    ids_after = (
        id(st_frame2), id(st_frame2.depth), id(st_frame2.ink),
        id(st_frame2.cell_bits), id(st_frame2.cell_colour),
        id(st_frame2._qm_dots.depth), id(st_frame2._env_dots.depth),
    )
    check("repeated see_through=True reuses frame, dot, cell and scratch list objects",
          ids_before == ids_after, f"{ids_before} vs {ids_after}")


def test_standalone_frames_are_independent():
    print("\nconsecutive render_dots calls without reuse return independent frames")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0)]
    f1 = geometry_text.render_dots(atoms, 30, 15, View(azim=0, show_labels=False))
    f2 = geometry_text.render_dots(atoms, 30, 15, View(azim=45, show_labels=False))
    check("frames and arrays are distinct objects",
          f1 is not f2 and f1.depth is not f2.depth and f1.ink is not f2.ink
          and f1.cell_bits is not f2.cell_bits and f1.cell_colour is not f2.cell_colour)
    snapshot = list(f2.ink)
    f1.ink[0] = 0xFF
    f1.cell_bits[0] = 0xFF
    check("mutating one frame leaves the other untouched", f2.ink == snapshot)


def test_active_rows_skips_blank_margins_and_updates_on_shrink_and_overlays():
    print("\nFrame.active_rows tightly bounds non-empty rows, narrows on shrink, "
          "and widens for glyphs, pick rings and see_through")
    from chemchi.core.geometry import View
    from chemchi.shared import geometry_text

    atoms = [("C", 0.0, -0.6, 0.0), ("O", 0.0, 0.6, 0.0)]
    width, height = 40, 30
    frame = geometry_text.render_dots(
        atoms, width, height, View(elev=0, azim=0, zoom=0.35, show_labels=False))
    r0, r1 = frame.active_rows
    check("(a) active_rows is strictly narrower than (0, height - 1)",
          r0 > 0 and r1 < height - 1, f"{frame.active_rows} vs (0, {height - 1})")
    rows = frame.cells()
    non_blank = [r for r, row in enumerate(rows) if any(ch != " " for ch, _ in row)]
    check("(a) active_rows tightly bounds non-empty rows",
          non_blank and min(non_blank) == r0 and max(non_blank) == r1,
          f"active={frame.active_rows}, non_blank={(min(non_blank), max(non_blank))}")
    plain_lines = frame.to_text().plain.split("\n")
    check("(b) margin rows outside active_rows are blank in cells() and to_text()",
          all(all(ch == " " for ch, _ in rows[r]) and plain_lines[r] == " " * width
              for r in range(height) if r < r0 or r > r1))

    shrunk = geometry_text.render_dots(
        atoms, width, height, View(elev=0, azim=0, zoom=0.12, show_labels=False),
        reuse=frame)
    sr0, sr1 = shrunk.active_rows
    shrunk_rows = shrunk.cells()
    shrunk_non_blank = [r for r, row in enumerate(shrunk_rows)
                        if any(ch != " " for ch, _ in row)]
    check("(c) zooming out into reused Frame clears outer rows and narrows active_rows",
          (sr0 > r0 or sr1 < r1) and sr0 >= r0 and sr1 <= r1
          and min(shrunk_non_blank) == sr0 and max(shrunk_non_blank) == sr1,
          f"old={(r0, r1)}, new={shrunk.active_rows}, "
          f"non_blank={(min(shrunk_non_blank), max(shrunk_non_blank))}")

    # (d) Pick ring / glyph extending past atom dots and see_through widen active_rows.
    tiny = [("C", 0.0, 0.0, 0.0)]
    bare = geometry_text.render_dots(
        tiny, width, height, View(elev=0, azim=0, zoom=0.1, show_labels=False))
    picked = geometry_text.render_dots(
        tiny, width, height, View(elev=0, azim=0, zoom=0.1, show_labels=False,
                                  selected=(0,)))
    check("(d) pick ring + label widen active_rows so nothing is clipped",
          picked.active_rows[0] <= bare.active_rows[0]
          and picked.active_rows[1] >= bare.active_rows[1]
          and "0" in picked.to_text().plain,
          f"bare={bare.active_rows}, picked={picked.active_rows}")

    st_atoms = [("C", -2.0, 0.0, 0.0), ("O", 2.0, -3.0, 0.0), ("O", 2.0, 3.0, 0.0)]
    st_frame = geometry_text.render_dots(
        st_atoms, width, height,
        View(elev=0, azim=0, zoom=0.5, see_through=True, show_labels=False), {0})
    st_rows = st_frame.cells()
    st_non_blank = [r for r, row in enumerate(st_rows)
                    if any(ch != " " for ch, _ in row)]
    check("(d) see_through=True active_rows bounds all composited rows",
          st_frame.active_rows == (min(st_non_blank), max(st_non_blank)),
          f"{st_frame.active_rows} vs {(min(st_non_blank), max(st_non_blank))}")


def test_a_click_picks_the_atom_under_it():
    print("\na click picks the atom its projection is nearest, and toggles it")
    from chemchi.core.geometry import (
        REPRESENTATIONS, View, pick_atom, screen_positions, toggle_selection,
    )
    from chemchi.shared import geometry_text

    molecules = [("C", 0.1, 0.2, 0.3), ("O", 1.3, -0.4, 0.2), ("H", -0.9, 0.8, -0.5),
                 ("N", 0.4, 1.5, 1.1), ("K", -1.2, -1.0, 0.6)]
    # The picking fixture of the plan: one atom on each axis, so the camera's
    # sign and the cell aspect can both be read off its positions.
    five = [("C", 0, 0, 0), ("O", 0, 2, 0), ("H", 0, -2, 0), ("N", 1, 0, 0), ("S", -1, 0, 0)]

    def matches(atoms, view):
        return _drawing_matches_screen_positions(
            geometry_text.render_dots(atoms, 45, 37, view), atoms, view)

    views = [View(), View(elev=35, azim=110, zoom=1.7, pan=(0.3, -0.2, 0.1))]
    agree = True
    for representation in REPRESENTATIONS:
        for view in views:
            view.representation = representation
            agree = agree and matches(molecules, view)
    check("the drawing uses screen_positions to 1e-9 in every representation and view",
          agree)

    positions = [tuple(round(c, 6) for c in p)
                 for p in screen_positions(five, View(elev=0, azim=0), (100, 100))]
    check("at (100, 100) the five fixture lands on the frame's own grid",
          positions == [(50.0, 50.0, 0.0), (90.0, 50.0, 0.0), (10.0, 50.0, 0.0),
                        (50.0, 50.0, 1.0), (50.0, 50.0, -1.0)], f"{positions}")

    def pick(click, view=None):
        return pick_atom(five, view if view is not None else View(elev=0, azim=0),
                         (100, 100), (20, 10), click)

    clicks = [(9, 4), (17, 5), (14, 5), (1, 4)]
    picked = [pick(click) for click in clicks]
    check("the nearest projected centre within 1.5 cells wins, ties to the nearest viewer",
          picked == [3, 1, None, 2], f"{picked}")

    check("a hidden hydrogen cannot be clicked",
          pick((1, 4), View(elev=0, azim=0, show_hydrogens=False)) is None)

    check("toggle_selection adds, drops, and drops the oldest past MAX_PICKED",
          toggle_selection((), 3) == (3,)
          and toggle_selection((3,), 3) == ()
          and toggle_selection((0, 1, 2, 3), 4) == (1, 2, 3, 4)
          and toggle_selection((0, 1), 2) == (0, 1, 2))

    check("nothing to pick, or no size to pick in, is None",
          pick_atom([], View(), (100, 100), (20, 10), (1, 1)) is None
          and pick_atom(five, View(), (100, 100), (0, 10), (1, 1)) is None)


def test_the_job_tree_rows():
    print("\nthe job list's rows are a pure function of entries and open folders")
    from chemchi.tui import jobtree

    E = [("a/bad", "a/bad/job.out"), ("a/ok", "a/ok/job.out"),
         ("b/c/deep", "b/c/deep/job.inp"), ("top", "top/job.out")]

    def rows(entries, open_folders, width=40):
        return [(r.key, r.text) for r in jobtree.build_rows(entries, open_folders, width)]

    got = rows(E, {"a"})
    check("an open folder shows its children and a closed one hides them",
          got == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▸ bad/"),
                  ("dir:a/ok", "  ▸ ok/"), ("dir:b/c/deep", "▸ b/c/deep/"),
                  ("dir:top", "▸ top/")], f"{got}")

    opened = jobtree.build_rows(E, {"a", "a/bad", "b/c/deep"})
    got = [(row.key, row.text) for row in opened]
    check("opening a job's own folder shows the file it is read from",
          got == [("dir:a", "▾ a/"), ("dir:a/bad", "  ▾ bad/"),
                  ("a/bad", "      job.out"), ("dir:a/ok", "  ▸ ok/"),
                  ("dir:b/c/deep", "▾ b/c/deep/"), ("b/c/deep", "    job.inp"),
                  ("dir:top", "▸ top/")], f"{got}")

    got = rows(E, set())
    check("folders start closed and their jobs are not rows",
          got == [("dir:a", "▸ a/"), ("dir:b/c/deep", "▸ b/c/deep/"),
                  ("dir:top", "▸ top/")], f"{got}")

    got = rows([(".", "job.out"), ("w", "w/job.inp")], {"w"})
    check("a job in the root itself is a file row at the top level",
          got == [(".", "  job.out"), ("dir:w", "▾ w/"),
                  ("w", "    job.inp")], f"{got}")

    got = rows([("x", "x/job.out"), ("x/y", "x/y/job.out")], {"x", "x/y"})
    check("a job directory holding another job's directory nests",
          got == [("dir:x", "▾ x/"), ("x", "    job.out"),
                  ("dir:x/y", "  ▾ y/"), ("x/y", "      job.out")], f"{got}")

    got = rows([("d/job", "d/job.out"), ("d/echo", "d/echo.toml")], {"d"})
    check("two jobs in one directory are two file rows",
          got == [("dir:d", "▾ d/"), ("d/job", "    job.out"),
                  ("d/echo", "    echo.toml")], f"{got}")

    holds = {row.key: row.holds_file for row in opened}
    above = {label: (jobtree.ancestors(label, E) or [None])[-1] for label, _ in E}
    check("the ancestors of a file row, the merged folders and the folder above it",
          jobtree.ancestors("a/bad", E) == ["a", "a/bad"]
          and jobtree.ancestors("b/c/deep", E) == ["b/c/deep"]
          and jobtree.folders(E) == ["a", "a/bad", "a/ok", "b/c/deep", "top"]
          and jobtree.folder_of("top/job.out") == "top"
          and jobtree.folder_of("b/c/deep/job.inp") == "b/c/deep"
          and jobtree.folder_of("job.out") is None
          and jobtree.folder_ancestors("a/bad", E) == ["a"]
          and holds["dir:a/bad"] is True and holds["dir:a"] is False, f"{holds}")
    check("the folder above a file row is the deepest folder its ancestors name",
          all(jobtree.folder_of(path) == above[label] for label, path in E),
          f"{[(label, path, above[label]) for label, path in E]}")

    got = jobtree.build_rows(
        [("a/b", "a/b/job.out"), ("a/" + "n" * 50, "a/" + "n" * 50 + "/job.out")],
        {"a"}, width=20)[2].text
    check("a name too long for the column is cut and ends in an ellipsis",
          got == "  ▸ " + "n" * 15 + "…", f"{got!r}")


def test_a_row_names_its_path():
    print("\na selected row names the exact path it stands for, inside the "
          "root, ignoring a colliding tree path's [stem] suffix")
    from chemchi.tui import jobtree

    root = Path("/tmp/opencode/rowpath")
    tree_paths = {
        "calc/opt1": "calc/opt1.out",
        "collide": "out.log [collide]",
        "top": "top.out [top]",
    }
    shown_files = {"calc/opt1": "opt1.out", "collide": "out.log", "top": "top.out"}
    row = lambda label: jobtree.Row(label, "  " + label, 0, label, None, False)
    folder = jobtree.Row("dir:a/b/c", "▾ a/b/c/", 0, None, "a/b/c", True)
    nameless = jobtree.Row("", "  ", 0, None, None, False)
    path = lambda label: jobtree.row_path(row(label), root, tree_paths, shown_files)

    check("a file row names its Shown file's real path under the root",
          path("calc/opt1") == root / "calc/opt1.out", f"{path('calc/opt1')}")

    check("a colliding file row ignores the [stem] display suffix",
          path("collide") == root / "out.log" and path("top") == root / "top.out",
          f"{path('collide')} {path('top')}")

    check("a folder row names that directory, including a merged path",
          jobtree.row_path(folder, root, tree_paths, shown_files) == root / "a/b/c",
          f"{jobtree.row_path(folder, root, tree_paths, shown_files)}")

    check("a row that names nothing returns None",
          jobtree.row_path(nameless, root, tree_paths, shown_files) is None, "")

    named = [path("calc/opt1"), path("collide"), path("top"),
             jobtree.row_path(folder, root, tree_paths, shown_files)]
    check("every returned path is inside the root",
          all(one == root or root in one.parents for one in named), f"{named}")


def test_the_job_list_searches():
    print("\nthe jobs list searches label and shown file by case-insensitive "
          "subsequence, as a flat list in order (search)")
    from chemchi.tui import jobtree

    E = [("calc/mol_opt", "calc/mol_opt/opt.out"),
         ("calc/scan", "calc/scan/scan.log"),
         ("mol_opt", "mol_opt/job.inp")]
    files = {"calc/mol_opt": "opt.out", "calc/scan": "scan.log", "mol_opt": "job.inp"}

    check("a query matches a label as a case-insensitive subsequence",
          jobtree.matches("calc/mol_opt", "opt.out", "MOPT")
          and jobtree.matches("calc/mol_opt", "opt.out", "mopt")
          and not jobtree.matches("calc/scan", "scan.log", "mopt"),
          "")

    check("a query matches the shown file as well as the label",
          jobtree.matches("calc/mol_opt", "opt.out", "opt.out")
          and not jobtree.matches("calc/scan", "scan.log", "opt.out"),
          "")

    got = [(r.key, r.text, r.depth, r.job, r.folder) for r in
           jobtree.build_view(E, set(), "o", files)]
    check("every match is a flat row naming the job's full label, in order",
          got == [(label, label, 0, label, None) for label, _ in E], f"{got}")

    check("a query that matches nothing gives no rows",
          jobtree.build_view(E, set(), "zzz", files) == [], "")

    folds = {"calc", "calc/mol_opt"}
    check("with no query the view is the tree, unchanged",
          jobtree.build_view(E, folds, "", files) == jobtree.build_rows(E, folds),
          "")

    check("with a query the view is the flat list",
          [(row.key, row.depth, row.job) for row in
           jobtree.build_view(E, folds, "scan", files)]
          == [("calc/scan", 0, "calc/scan")], "")


def test_the_job_list_sorts():
    print("\nthe jobs list sorts by status (needs a look first) or label, and "
          "reverses, as a flat list (sort)")
    from chemchi.tui import jobtree

    E = [
        ("run_b", "run_b/job.out"), ("quiet", "quiet/job.out"),
        ("plateau", "plateau/job.out"), ("failed", "failed/job.out"),
        ("stopped", "stopped/job.out"), ("queued", "queued/job.out"),
        ("fin_flag", "fin_flag/job.out"), ("finished", "finished/job.out"),
        ("not_run", "not_run/job.out"), ("run_a", "run_a/job.out"),
    ]
    files = {label: "job.out" for label, _ in E}
    statuses = {
        "run_b": "running", "run_a": "running", "plateau": "running",
        "quiet": "quiet", "failed": "failed", "stopped": "stopped",
        "queued": "queued", "fin_flag": "finished", "finished": "finished",
        "not_run": "not run",
    }
    order = lambda sort: [r.key for r in
                          jobtree.build_view(E, set(), "", files, sort=sort,
                                             statuses=statuses)]
    expected = ["plateau", "run_a", "run_b", "quiet", "failed", "stopped",
                "queued", "fin_flag", "finished", "not_run"]
    check("a status sort runs running first, ties by label, and ends at not run",
          order(("status", False)) == expected, f"{order(('status', False))}")
    check("the order has no stalled? slot", "stalled?" not in jobtree.STATUS_ORDER,
          f"{jobtree.STATUS_ORDER}")

    check("a reversed status sort flips the whole order",
          order(("status", True)) == list(reversed(expected)),
          f"{order(('status', True))}")

    check("a job sort is A to Z, reversed Z to A",
          order(("job", False)) == sorted(files)
          and order(("job", True)) == sorted(files, reverse=True),
          f"{order(('job', False))} {order(('job', True))}")

    check("the status rank puts running at the top and ranks by status alone",
          jobtree.status_rank("running") == 0
          and jobtree.status_rank("finished") < jobtree.status_rank("not run")
          and jobtree.status_rank("not run")
          == max(jobtree.status_rank(value) for value in statuses.values()),
          f"{jobtree.status_rank('finished')} "
          f"{jobtree.status_rank('not run')}")

    query = lambda sort: [r.key for r in
                          jobtree.build_view(E, set(), "e", files, sort=sort,
                                             statuses=statuses)]
    check("a search and a sort compose: the matches come back ordered",
          query(None) == ["quiet", "plateau", "failed", "stopped", "queued",
                          "finished"]
          and query(("job", False))
          == ["failed", "finished", "plateau", "queued", "quiet", "stopped"]
          and query(("status", False))
          == ["plateau", "quiet", "failed", "stopped", "queued", "finished"],
          f"{query(None)} {query(('job', False))} {query(('status', False))}")

    check("with no query and no sort the view is the tree, unchanged",
          jobtree.build_view(E, {"run_a"}, "", files, statuses=statuses)
          == jobtree.build_rows(E, {"run_a"}), "")


def test_the_job_list_ranks_substring_matches():
    print("\na search puts jobs whose label or shown file holds the query as "
          "one piece before subsequence-only matches, stably; a sort drops "
          "that ranking (search, sort)")
    from chemchi.tui import jobtree

    E = [("a_b", "a_b/job.out"), ("abinitio", "abinitio/job.out"),
         ("axb", "axb/job.out"), ("scan", "run_ab.log"),
         ("a__b", "a__b/job.out")]
    files = {label: shown for label, shown in E}

    order = [r.key for r in jobtree.build_view(E, set(), "ab", files)]
    check("jobs holding the query as one piece come first, each group in the "
          "entries' order",
          order == ["abinitio", "scan", "a_b", "axb", "a__b"], f"{order}")

    check("the ranking ignores case, as the predicate does",
          [r.key for r in jobtree.build_view(E, set(), "AB", files)] == order, "")

    got = [r.key for r in
           jobtree.build_view(E, set(), "ab", files, sort=("job", False))]
    check("an active sort orders every match by its column and drops the "
          "ranking", got == sorted(files), f"{got}")


def test_the_flat_list_shows_the_tail_of_a_long_label():
    print("\na flat row too long for the job column ends in the job's own "
          "label tail, so deep siblings stay distinguishable (search, sort)")
    from chemchi.tui import jobtree

    E = [("a/deep/very_long_directory/calc_a",
          "a/deep/very_long_directory/calc_a/job.out"),
         ("a/deep/very_long_directory/calc_b",
          "a/deep/very_long_directory/calc_b/job.out"),
         ("short", "short/job.out")]
    # A flat row's own layout, with no search to pick the rows for it.
    got = jobtree._flat_rows([label for label, _ in E], width=20)
    check("a flat label too long for the column starts with an ellipsis and "
          "ends with its tail",
          got[0].text == "…ng_directory/calc_a", f"{got[0].text!r}")
    check("two jobs under one long prefix differ in the tail their rows show",
          got[1].text == "…ng_directory/calc_b"
          and got[0].text != got[1].text, f"{got[0].text!r} {got[1].text!r}")
    check("a flat label that fits is shown whole, with no ellipsis",
          got[2].text == "short", f"{got[2].text!r}")


def test_the_jobs_list_owns_the_list():  # noqa: PLR0915
    print("\nthe JobsList owns the Job list, Search, Sort, folds and selection, "
          "and derives the rows from a "
          "job-column width")
    from types import SimpleNamespace

    from chemchi.tui.jobslist import JobsList
    from chemchi.tui import jobtree

    root = Path("/tmp/opencode/jobslist-owns")

    def job(label, status=Status.FINISHED):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = []
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    jobs = [job("a/bad", status=Status.FAILED), job("a/ok"),
            job("b/c/deep"), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    listing.entries()
    # The status sort reads the fact each row shows, recorded when a scan is
    # applied (#201); the first apply is also the first hand-out.
    listing.apply_scan([(one.label, report(one)) for one in jobs])

    check("entries() names each job's tree path",
          listing.entries() == [("a/bad", "a/bad/job.inp"),
                                ("a/ok", "a/ok/job.inp"),
                                ("b/c/deep", "b/c/deep/job.inp"),
                                ("top", "top/job.inp")],
          f"{listing.entries()}")

    rows = listing.rows(40)
    check("with no query or sort, rows(width) is the tree, folders closed",
          [row.key for row in rows] == ["dir:a", "dir:b/c/deep", "dir:top"]
          and listing.shown_keys == {"dir:a", "dir:b/c/deep", "dir:top"},
          f"{[row.key for row in rows]} {listing.shown_keys}")

    listing.set_query("deep")  # not built yet: reading must not build for us
    check("visible_rows is the last built view, so reading it rebuilds nothing",
          [row.key for row in listing.visible_rows]
          == ["dir:a", "dir:b/c/deep", "dir:top"],
          f"{[row.key for row in listing.visible_rows]}")

    rows = listing.rows(40)
    check("a query shows the flat list of matches and fills shown_keys",
          [row.key for row in rows] == ["b/c/deep"]
          and listing.shown_keys == {"b/c/deep"}, f"{[row.key for row in rows]}")
    listing.set_query("")

    check("cycle_sort activates, then reverses, then clears, saying if a sort "
          "is active",
          listing.cycle_sort("status") is True
          and listing.sort_column == "status" and not listing.sort_reverse
          and listing.cycle_sort("status") is True and listing.sort_reverse
          and listing.cycle_sort("status") is False
          and listing.sort_column is None and not listing.sort_reverse,
          f"{listing.sort_column!r} {listing.sort_reverse}")

    listing.cycle_sort("status")
    rows = listing.rows(40)
    check("a status sort runs the failed job first, ties by label",
          [row.key for row in rows] == ["a/bad", "a/ok", "b/c/deep", "top"],
          f"{[row.key for row in rows]}")
    listing.cycle_sort("status")
    rows = listing.rows(40)
    check("a second cycle_sort reverses the order",
          [row.key for row in rows] == ["top", "b/c/deep", "a/ok", "a/bad"],
          f"{[row.key for row in rows]}")
    listing.clear_sort()

    check("open_folder, close_folder and toggle_folder report each change",
          listing.open_folder("a") is True and "a" in listing.open_folders
          and listing.close_folder("a") is True and "a" not in listing.open_folders
          and listing.toggle_folder("a") is True and "a" in listing.open_folders,
          f"{listing.open_folders}")
    check("open_all_folders opens every folder; close_all_folders closes them",
          listing.open_all_folders() is True
          and listing.open_folders == set(jobtree.folders(listing.entries()))
          and listing.close_all_folders() is True and listing.open_folders == set(),
          f"{listing.open_folders}")

    check("select opens the folders above a job and sets the selection",
          listing.select("b/c/deep") is True
          and listing.selected == "b/c/deep"
          and "b/c/deep" in listing.open_folders,
          f"{listing.selected!r} {listing.open_folders}")

    listing.open_all_folders()
    listing.rows(40)
    listing.select("a/ok")
    check("the successor is the next shown job when one remains",
          listing.successor({"a/ok"}) == "b/c/deep", "")
    listing.select("top")
    check("selecting the last job and removing it falls back to the previous",
          listing.successor({"top"}) == "b/c/deep", "")

    check("jobs_under counts the Jobs with a status under a folder path",
          [one.label for one in listing.jobs_under("a")] == ["a/bad", "a/ok"],
          f"{[one.label for one in listing.jobs_under('a')]}")
    listing.jobs[0].status_known = False
    check("jobs_under can include a Job with no status when asked",
          [one.label for one in listing.jobs_under("a")] == ["a/ok"]
          and [one.label for one in listing.jobs_under("a", parsed_only=False)]
          == ["a/bad", "a/ok"], "")

    listing.entries()
    check("a record carries each job's shown file and tree path, and the list "
          "its status fact",
          listing.status_fact("a/bad") == ("fail", "failed", False)
          and listing.shown_files().get("a/bad") == "job.inp"
          and listing.tree_paths().get("a/bad") == "a/bad/job.inp",
          f"{listing.status_fact('a/bad')} {listing.tree_paths()}")
    check("removing a job deletes its one record, and add() takes a new one",
          listing.remove("a/bad") is True
          and "a/bad" not in listing.records
          and [one.label for one in listing.jobs] == ["a/ok", "b/c/deep", "top"]
          and listing.remove("a/bad") is False
          and listing.status_fact("a/bad") is None,
          f"{list(listing.records)}")
    listing.add(job("z/new"))
    check("an added job is recorded on the next build",
          "z/new" in [label for label, _ in listing.entries()]
          and "z/new" in listing.records, f"{list(listing.records)}")

    listing.set_offsets({"a/ok": 42, "gone": 7})
    check("set_offsets records the cache offset of a Job it holds, ignoring others",
          listing.offsets().get("a/ok") == 42 and "gone" not in listing.offsets(),
          f"{listing.offsets()}")
    listing.apply_discovery([job("w/extra")], {"a/ok"})
    check("apply_discovery drops a removed Job's record and takes in a new one",
          "a/ok" not in listing.records
          and "w/extra" in [one.label for one in listing.jobs],
          f"{list(listing.records)} {[one.label for one in listing.jobs]}")
    listing.close_all_folders()
    listing.apply_discovery([job("v/fresh")], set())
    check("apply_discovery opens a newly discovered Job's own folder at once",
          listing.open_folders == {"v/fresh"}, f"{listing.open_folders}")
    # Two Jobs in one directory at the root share the root itself, so their
    # tree paths name a file with no folder row above it.
    listing.apply_discovery(
        [Job(root / "shared", "job", root, label="s1"),
         Job(root / "shared", "job", root, label="s2")], set())
    check("a newly discovered top-level Job has no own folder to open",
          listing.open_folders == {"v/fresh"}, f"{listing.open_folders}")
    check("apply_scan ignores a result for a Label not in the list",
          listing.apply_scan([("ghost", object())]) == [], "")


def test_the_jobs_list_owns_the_status_facts():  # noqa: PLR0915
    print("\nthe JobsList hands out the unthemed status fact each visible job "
          "row shows and the rows whose fact changed since its last hand-out "
          "(#201)")
    from types import SimpleNamespace

    from chemchi.core.status import Flag
    from chemchi.tui.jobslist import JobsList

    root = Path("/tmp/opencode/jobslist-facts")

    def job(label, status=Status.FINISHED, flags=()):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = list(flags)
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    def scan(listing, ones):
        listing.entries()
        listing.apply_scan([(one.label, report(one)) for one in ones])

    jobs = [job("a/bad", status=Status.FAILED), job("a/ok"),
            job("a/flag", flags=[Flag("conv", "not converged")]), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    scan(listing, jobs)
    listing.take_changed()  # the first facts are the first hand-out

    listing.open_all_folders()
    listing.rows(40)
    check("each visible job row hands out its short status text, the status "
          "value the application styles and a flag that is always False (#209)",
          listing.facts() == {"a/bad": ("fail", "failed", False),
                              "a/ok": ("fin", "finished", False),
                              "a/flag": ("fin", "finished", False),
                              "top": ("fin", "finished", False)},
          f"{listing.facts()}")
    check("status_fact names one job's fact, or None when it has none",
          listing.status_fact("a/flag") == ("fin", "finished", False)
          and listing.status_fact("gone") is None,
          f"{listing.status_fact('a/flag')!r} {listing.status_fact('gone')!r}")
    check("the first build marks every row with a fact, and every folder whose "
          "opening emptied its count",
          listing.take_changed() == {"a/bad", "a/ok", "a/flag", "top", "dir:a",
                                     "dir:a/bad"},
          "the first hand-out is empty; showing marks every row with a fact")

    scan(listing, jobs)
    unchanged = listing.take_changed()
    check("a scan that changed no fact marks no row",
          unchanged == set(), f"{unchanged}")
    listing.rows(40)
    reread = listing.take_changed()
    check("reading the same rows again marks nothing",
          reread == set(), f"{reread}")

    jobs[1].status = Status.FAILED
    listing.apply_scan([("a/ok", report(jobs[1]))])
    moved = listing.take_changed()
    check("a scan that moves one job's status marks that row and the folder "
          "that counts it",
          moved == {"a/ok", "dir:a"}, f"{moved}")
    check("the moved row shows its new short status",
          listing.facts()["a/ok"] == ("fail", "failed", False),
          f"{listing.facts().get('a/ok')!r}")

    jobs[2].flags = []
    listing.apply_scan([("a/flag", report(jobs[2]))])
    unflagged = listing.take_changed()
    check("a job that loses its Attention flag marks no row: the fact is its "
          "status alone (#209)",
          unflagged == set()
          and listing.facts()["a/flag"] == ("fin", "finished", False),
          f"{unflagged} {listing.facts().get('a/flag')!r}")

    listing.close_all_folders()
    listing.rows(40)
    hidden = listing.take_changed()
    check("a fold that hides every job row marks only the folders whose "
          "opening had emptied them",
          hidden == {"dir:a/bad", "dir:a/ok"}, f"{hidden}")
    listing.open_folder("a")
    listing.open_folder("a/bad")
    listing.rows(40)
    revealed = listing.take_changed()
    check("a fold that reveals rows marks the revealed job row and the folder "
          "rows it brings on screen",
          revealed == {"a/bad", "dir:a/bad", "dir:a/ok"}, f"{revealed}")

    listing.close_all_folders()
    listing.rows(40)
    listing.take_changed()
    jobs[3].status = Status.FAILED
    listing.apply_scan([("top", report(jobs[3]))])
    listing.take_changed()  # the app skips a hidden row; its fact stays
    listing.open_folder("top")
    listing.rows(40)
    check("a hidden job keeps its last fact, so opening it shows current data "
          "without a rescan",
          listing.facts()["top"] == ("fail", "failed", False),
          f"{listing.facts().get('top')!r}")

    late = job("a/late")
    late.status_known = False
    listing.add(late)
    listing.entries()
    listing.apply_scan([("a/late", report(late))])
    listing.open_all_folders()
    listing.rows(40)
    check("a Job with no status has no fact, so its row keeps reading READING",
          listing.status_fact("a/late") is None
          and "a/late" not in listing.facts(),
          f"{listing.status_fact('a/late')!r} {sorted(listing.facts())}")

    listing.remove("a/bad")
    after_remove = listing.take_changed()
    check("removing a job drops its fact with its one record",
          listing.status_fact("a/bad") is None
          and "a/bad" not in after_remove,
          f"{listing.status_fact('a/bad')!r} {after_remove}")

    listing.mark_all_changed()
    again = listing.take_changed()
    check("a theme change makes every held job fact and folder count count as "
          "handed out again",
          again == {"a/ok", "a/flag", "top", "dir:a"}, f"{again}")


def test_the_jobs_list_owns_the_folder_facts():  # noqa: PLR0915
    print("\nthe JobsList hands out every visible folder row's rollup and marks "
          "the folders whose kind or count changed since its last hand-out "
          "(#202)")
    from types import SimpleNamespace

    from chemchi.tui.jobslist import JobsList

    root = Path("/tmp/opencode/jobslist-folder-facts")

    def job(label, status=Status.FINISHED, flags=()):
        one = Job(root / label, "job", root, label=label)
        one.parsed = True
        one.status_known = True
        one.status = status
        one.flags = list(flags)
        return one

    def report(one):
        return SimpleNamespace(label=one.label, status=one.status.value,
                               attention=[], flag_codes=[])

    def scan(listing, ones):
        listing.entries()
        listing.apply_scan([(one.label, report(one)) for one in ones])

    jobs = [job("a/one", status=Status.FAILED), job("a/two"),
            job("a/three"), job("top")]
    listing = JobsList()
    listing.set_jobs(jobs)
    scan(listing, jobs)
    recorded = listing.take_changed()
    check("the first recording marks every job row and each folder with a count; "
          "a folder showing nothing marks nothing",
          recorded == {"a/one", "a/two", "a/three", "top", "dir:a", "dir:a/one"},
          f"{recorded}")

    listing.rows(40)
    first = listing.take_changed()
    check("a folder row hands out the rollup's kind and count, not its cell "
          "text, and only the rows on screen are handed out",
          first == {"dir:a"}
          and listing.folder_facts() == {"dir:a": ("failed", 1),
                                         "dir:top": None},
          f"{first} {listing.folder_facts()}")
    check("a folder a fold hides keeps its recorded rollup",
          listing.folder_fact("a/one") == ("failed", 1)
          and listing.folder_fact("a/two") is None,
          f"{listing.folder_fact('a/one')!r} {listing.folder_fact('a/two')!r}")

    scan(listing, jobs)
    unchanged = listing.take_changed()
    check("a scan that changed no status or count marks no row",
          unchanged == set(), f"{unchanged}")

    listing.open_folder("a")
    listing.rows(40)
    opened = listing.take_changed()
    check("a fold that reveals a folder row with a count marks it, one showing "
          "nothing marks nothing",
          opened == {"dir:a/one"}
          and listing.folder_facts() == {"dir:a": ("failed", 1),
                                         "dir:a/one": ("failed", 1),
                                         "dir:a/two": None, "dir:a/three": None,
                                         "dir:top": None},
          f"{opened} {listing.folder_facts()}")

    listing.open_folder("a/one")
    listing.rows(40)
    emptied = listing.take_changed()
    check("a folder open directly over a file row rolls up to nothing, while a "
          "folder open over folders keeps counting",
          emptied == {"a/one", "dir:a/one"}
          and listing.folder_fact("a/one") is None
          and listing.folder_fact("a") == ("failed", 1),
          f"{emptied} {listing.folder_fact('a/one')!r} "
          f"{listing.folder_fact('a')!r}")

    jobs[1].status = Status.FAILED
    listing.apply_scan([("a/two", report(jobs[1]))])
    counted = listing.take_changed()
    check("a scan that changes what a folder counts marks that folder, and one "
          "that starts counting marks too",
          counted == {"a/two", "dir:a", "dir:a/two"}
          and listing.folder_fact("a") == ("failed", 2),
          f"{counted} {listing.folder_fact('a')!r}")

    listing.close_folder("a/one")
    listing.rows(40)
    restored = listing.take_changed()
    check("closing the folder over a file row brings its count back",
          restored == {"dir:a/one"}
          and listing.folder_fact("a/one") == ("failed", 1),
          f"{restored} {listing.folder_fact('a/one')!r}")

    listing.close_folder("a")
    listing.rows(40)
    hidden_rows = listing.take_changed()
    check("a fold that hides folder rows without changing a count marks nothing",
          hidden_rows == set(), f"{hidden_rows}")

    jobs[0].status = Status.RUNNING
    listing.apply_scan([("a/one", report(jobs[0]))])
    hidden = listing.take_changed()
    check("a scan records a hidden folder's new rollup and marks the folder a "
          "later fold will show",
          hidden == {"a/one", "dir:a", "dir:a/one"}
          and listing.folder_fact("a/one") == ("running", 1),
          f"{hidden} {listing.folder_fact('a/one')!r}")

    listing.open_folder("a")
    listing.rows(40)
    check("opening the folders shows the counts they recorded without a "
          "rescan",
          listing.take_changed() == {"dir:a/one", "dir:a/two"}
          and listing.folder_facts().get("dir:a/one") == ("running", 1),
          f"{listing.folder_facts()}")

    listing.apply_discovery([], {"a/two"})
    listing.rows(40)
    removed = listing.take_changed()
    check("a removal recomputes the folders above the Job it drops",
          removed == {"dir:a"} and listing.folder_fact("a") == ("running", 1),
          f"{removed} {listing.folder_fact('a')!r}")

    listing.mark_all_changed()
    again = listing.take_changed()
    check("a theme change makes every job fact and every folder count count as "
          "handed out again",
          again == {"a/one", "a/three", "top", "dir:a", "dir:a/one"},
          f"{again}")


def test_the_jobs_list_stays_linear_in_the_job_count():
    print("\nthe JobsList lists and takes in a tree of thousands in one pass "
          "over the Jobs, not one pass per Job")
    import time as _time
    from types import SimpleNamespace

    from chemchi.tui.jobslist import JobsList

    reads = []

    class Counted:
        """A Job stand-in counting every read of its state: the startup batch
        and the fold or search key both list the whole tree, and either one
        walking the tree per Job is what froze the pane on a large tree."""

        def __init__(self, label, directory):
            self.label = label
            self._state = SimpleNamespace(path=directory, stem="job")

        @property
        def state(self):
            reads.append(self.label)
            return self._state

        @property
        def shown_file(self):
            return "job.inp"

    count = 3000
    root = Path("/tmp/opencode/jobslist-linear")
    jobs = [Counted(f"d{index // 50:03d}/job{index:05d}",
                    root / f"d{index // 50:03d}" / f"job{index:05d}")
            for index in range(count)]

    listing = JobsList()
    started = _time.monotonic()
    listing.apply_discovery(jobs, set())
    batch_s = _time.monotonic() - started
    check(f"discovering {count} Jobs reads each one's state a handful of times, "
          "quickly",
          len(reads) <= 4 * count and batch_s < 5,
          f"{len(reads)} reads in {batch_s:.2f}s")
    check("and records each Job's one row, with its folder opened",
          len(listing.records) == count and len(listing.open_folders) == count,
          f"{len(listing.records)} records, {len(listing.open_folders)} folders")

    reads.clear()
    started = _time.monotonic()
    listing.entries()
    list_s = _time.monotonic() - started
    check("listing them again costs the same handful per Job, so a fold or a "
          "search key does not slow with the tree's size",
          len(reads) <= 4 * count and list_s < 5,
          f"{len(reads)} reads in {list_s:.2f}s")


def test_the_jobs_list_names_the_job_to_open_on():
    print("\nthe JobsList names the Job the TUI opens on: the latest-started "
          "running Job, else the newest file (#212, #215)")
    from chemchi.tui.jobslist import JobsList

    listing = JobsList()

    def opening(facts):
        return listing.opening([(label, status, start, newest)
                                for label, status, start, newest in facts])

    check("nothing runs: the newest-file Job wins",
          opening([("a", None, None, 10.0), ("b", None, None, 30.0),
                   ("c", None, None, 20.0)]) == "b", "")

    check("several run: the latest start wins, and a quiet and a queued Job "
          "with a later start and a newer file are ignored",
          opening([("a", "running", 100.0, 10.0),
                   ("quiet", "quiet", 900.0, 900.0),
                   ("b", "running", 300.0, 20.0),
                   ("queued", "queued", 800.0, 800.0)]) == "b", "")

    check("a running Job with a known start beats a running Job with an "
          "unknown start whose file is newer",
          opening([("unknown", "running", None, 900.0),
                   ("known", "running", 100.0, 10.0)]) == "known", "")

    check("when every running Job's start is unknown, the newest file wins",
          opening([("a", "running", None, 20.0),
                   ("b", "running", None, 40.0)]) == "b", "")

    check("two running Jobs at the same second: the newer file wins",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.0, 20.0)]) == "b", "")
    check("starts 0.4 s apart within one second tie on their whole second, "
          "and the newer file wins",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.4, 20.0)]) == "b", "")
    check("a same-second tie with the same file time goes to the earlier Job",
          opening([("a", "running", 100.0, 10.0),
                   ("b", "running", 100.9, 10.0)]) == "a", "")

    check("nothing runs: a Job with a newest-file time beats one with None",
          opening([("a", None, None, None),
                   ("b", None, None, 10.0)]) == "b", "")
    check("nothing runs and no Job has a file time: the first Job in order",
          opening([("a", None, None, None),
                   ("b", None, None, None)]) == "a", "")
    check("an empty list names nothing", opening([]) is None, "")


def test_the_edit_session_shows_a_job_and_a_point():
    print("\nthe EditSession owns the shown job and path point, with no terminal "
          "(#75)")
    from chemchi.tui.editsession import EditSession

    first = _session_job(cycles=2)
    second = _session_job(stem="other", cycles=2)
    _, late = first.state.points
    other_early, _ = second.state.points

    session = EditSession()
    check("a fresh session shows nothing",
          session.job is None and session.point is None,
          f"{session.job!r} {session.point!r}")

    session.show(first, late)
    check("show records the job and point it is given",
          session.job is first and session.point is late,
          f"{session.job!r} {session.point!r}")

    outcome = session.show(second, None)
    check("another job reports a change of job and of what is shown",
          outcome.job_changed and outcome.shown_changed, f"{outcome}")
    check("and the session now shows that job",
          session.job is second and session.point is None, f"{session.job!r}")

    outcome = session.show(second, other_early)
    check("another point of the same job reports a change of what is shown, "
          "not of the job",
          not outcome.job_changed and outcome.shown_changed, f"{outcome}")

    outcome = session.show(second, other_early)
    check("the same job and point report no change",
          not outcome.job_changed and not outcome.shown_changed, f"{outcome}")


def test_the_edit_session_owns_the_edit_state():  # noqa: PLR0915
    print("\nthe EditSession owns the picks, the group, the pending QM-region "
          "change and the pending edits, and drops them by its rules (#75)")
    from chemchi.core import edit as geometry_edit
    from chemchi.tui.editsession import EditSession, PendingEdit

    job = _session_job(cycles=2)
    other = _session_job(stem="other")
    early, late = job.state.points
    base = early.atoms

    picks = (3, 4)

    def value_edit(target=1.2):
        result = geometry_edit.set_value(base, picks, target)
        return PendingEdit(job=job, base=base, picked=picks, target=target,
                           result=result, action=geometry_edit.set_text(picks, result),
                           where="latest")

    def move_edit(distance=1.0):
        result = geometry_edit.move_group(base, {7, 8, 9}, {0, 1}, distance=distance)
        return PendingEdit(job=job, base=base, picked=picks, target=distance,
                           result=result, where="latest", group=frozenset({7, 8, 9}),
                           action=geometry_edit.move_text({7, 8, 9}, {0, 1}, result))

    session = EditSession()
    session.show(job, early)
    check("a fresh session has no picks, group, pending change or edits",
          session.picks == () and session.group == frozenset()
          and session.qm_change is None and not session.edits,
          f"{session.picks} {session.group} {session.qm_change} {session.edits}")

    session.set_picks(picks)
    session.set_group(frozenset({3, 4}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.set_preview(value_edit())
    check("the picks, group, pending change and edits are public state",
          session.picks == picks and session.group == frozenset({3, 4})
          and session.qm_change == (frozenset({0}), frozenset({0, 1}))
          and session.edits,
          f"{session.picks} {session.group} {session.qm_change} {session.edits}")

    check("the drawn QM region is the pending change's `after` for the shown job",
          session.qm_region(job) == {0, 1}, f"{session.qm_region(job)}")
    check("and the job's own split for another job",
          session.qm_region(other) is None, f"{session.qm_region(other)}")

    session.show(other, None)
    check("a new job clears the picks, the group and the pending change",
          session.picks == () and session.group == frozenset()
          and session.qm_change is None,
          f"{session.picks} {session.group} {session.qm_change}")

    session.show(job, late)
    session.set_picks(picks)
    session.set_group(frozenset({3, 4}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.show(job, early)
    check("another point of the same job keeps the picks, the group and the "
          "pending change",
          session.picks == picks and session.group == frozenset({3, 4})
          and session.qm_change is not None,
          f"{session.picks} {session.group} {session.qm_change}")

    session.set_preview(value_edit())
    dropped = session.drop_stale_preview(job, late)
    check("the pending edits are dropped, and the count reported, when the "
          "shown geometry is no longer the one they were made on",
          dropped.edits_dropped == 1 and not session.edits, f"{dropped}")

    session.set_preview(value_edit())
    dropped = session.drop_stale_preview(other, None)
    check("another job drops them the same way",
          dropped.edits_dropped == 1 and not session.edits, f"{dropped}")

    session.edits[:] = [value_edit(), value_edit(1.4)]
    dropped = session.drop_stale_preview(job, late)
    check("several edits are dropped together and report their count",
          dropped.edits_dropped == 2 and not session.edits, f"{dropped}")

    session.set_preview(value_edit())
    kept = session.drop_stale_preview(job, early)
    check("pending edits made on the geometry shown are kept and not reported",
          not kept.edits_dropped and session.edits, f"{kept}")

    session.set_picks((0, 1))
    check("setting other picks keeps a value edit",
          session.edits, f"{session.edits}")

    session.set_picks(picks)
    session.set_preview(value_edit())
    session.set_picks(picks)
    check("setting the same picks keeps a value edit",
          session.edits, f"{session.edits}")

    session.set_preview(move_edit())
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps a group-move edit",
          session.edits, f"{session.edits}")

    session.set_preview(value_edit())
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps a value edit",
          session.edits, f"{session.edits}")

    edit = value_edit()
    session.set_preview(edit)
    check("atoms is the list's newest edit while it is anchored",
          session.atoms is edit.result.atoms, f"{session.atoms}")
    session.set_preview(None)
    check("atoms is the job's own once the list is dropped",
          session.atoms is early.atoms, f"{session.atoms}")


def test_the_edit_session_walks_the_group():
    print("\nthe EditSession's group walks -- grow, take the molecule, shrink and "
          "move the picks -- and their refusals (#75)")
    from chemchi.core.geometry import bonds as geometry_bonds
    from chemchi.tui.editsession import EditSession

    wires = geometry_bonds(SELECT_ATOMS)
    session = EditSession()
    session.show(_session_job(), None)

    session.set_picks((7,))
    session.grow(wires)
    check("] grows from the picks when the group is empty",
          session.group == frozenset({7, 8, 9}), f"{session.group}")

    session.shrink(wires)
    check("then [ restores the group exactly",
          session.group == frozenset(), f"{session.group}")

    session.molecule(wires)
    check("M takes the molecule the picks sit in",
          session.group == frozenset({7, 8, 9}), f"{session.group}")
    session.shrink(wires)
    check("then [ restores M exactly",
          session.group == frozenset(), f"{session.group}")

    session.set_group(frozenset({0, 1, 2}))
    session.shrink(wires)
    check("with nothing to undo, [ takes the group's outer layer off",
          session.group == frozenset({1, 2}), f"{session.group}")

    session.set_picks((7,))
    session.grow(wires)
    session.set_group(frozenset({0, 1, 2}))
    session.shrink(wires)
    check("a group set from outside clears the undo, so the next [ peels",
          session.group == frozenset({1, 2}), f"{session.group}")

    session.set_group(frozenset())
    session.set_picks((7,))
    session.move_picks()
    check("g moves the picks into the group and clears them",
          session.group == frozenset({7}) and session.picks == (),
          f"{session.group} {session.picks}")

    session.set_group(frozenset({7, 8, 9}))
    session.set_picks((7,))
    session.move_picks()
    check("g moves the picks out when every one is already in the group",
          session.group == frozenset({8, 9}) and session.picks == (),
          f"{session.group} {session.picks}")

    session.set_picks(())
    session.set_group(frozenset())
    grew = session.grow(wires)
    check("] with nothing picked and no group refuses, unchanged",
          grew.refusal == "pick an atom first (click it), or ctrl+click to start a group"
          and session.group == frozenset() and not grew.changed,
          f"{grew.refusal!r} {session.group}")
    check("M refuses the same way, unchanged",
          session.molecule(wires).refusal
          == "pick an atom first (click it), or ctrl+click to start a group"
          and session.group == frozenset(), f"{session.group}")
    moved = session.move_picks()
    check("g with nothing picked refuses, unchanged",
          moved.refusal == "pick atoms first (s, or click them)"
          and session.picks == () and session.group == frozenset(),
          f"{moved.refusal!r} {session.picks} {session.group}")


def test_the_edit_session_cycles_the_qm_region():
    print("\nthe EditSession's G cycle toggles the QM region from the input's own "
          "QMAtoms, and refuses with today's wording (#75)")
    import tempfile

    from chemchi.tui.editsession import EditSession

    input_line = "! B97-3c\n%pal nprocs 1 end\nQMAtoms {0:3}\n* xyz 0 1\n*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = _session_job(stem="qmx", root=root, inp=input_line)

        session = EditSession()
        session.show(job, None)
        session.set_group(frozenset({7, 8, 9}))
        session.cycle_qm()
        check("G puts the group into the QM region, from the input's own QMAtoms",
              session.qm_change == (frozenset({0, 1, 2, 3}),
                                    frozenset({0, 1, 2, 3, 7, 8, 9})),
              f"{session.qm_change}")
        session.cycle_qm()
        check("a second G on the same atoms returns to no pending change",
              session.qm_change is None, f"{session.qm_change}")

        session.set_group(frozenset())
        session.set_picks(())
        refusal = session.cycle_qm()
        check("G with nothing picked and no group refuses, unchanged",
              refusal.refusal == "pick atoms (click them) or build a group first"
              and session.qm_change is None, f"{refusal.refusal!r}")

        empty = _session_job(stem="empty", root=root, inp="QMAtoms {7:9}\n")
        session.show(empty, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G refuses a QM region that would be empty, unchanged",
              refusal.refusal == "the QM region would be empty"
              and session.qm_change is None, f"{refusal.refusal!r}")

        plain = _session_job(stem="plain", root=root, inp="! B97-3c\n* xyz 0 1\n*\n")
        session.show(plain, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G on an input without a QMAtoms list refuses, unchanged",
              refusal.refusal == "this input has no QMAtoms list: G changes the QM "
                                 "region of a multilayer job" and session.qm_change is None,
              f"{refusal.refusal!r}")

        xtb = _session_job(stem="xtb", root=root, inp=input_line, program="xtb")
        session.show(xtb, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G on a job that is not ORCA refuses, naming the program",
              refusal.refusal == "G changes an ORCA job's QM region; this is a xtb job"
              and session.qm_change is None, f"{refusal.refusal!r}")

        big = _session_job(stem="big", root=root, inp=input_line, qm=range(12))
        session.show(big, None)
        session.set_group(frozenset({7, 8, 9}))
        refusal = session.cycle_qm()
        check("G refuses when the pane shows fewer atoms than the system has",
              refusal.refusal == "the pane shows 10 of the system's 12 atoms: "
                                 "pick a geometry of the whole system"
              and session.qm_change is None, f"{refusal.refusal!r}")


def test_the_edit_session_previews_and_steps_an_edit():
    print("\nthe EditSession previews a value edit and a group move, steps a "
          "live preview, and refuses with today's wording (#75)")
    from chemchi.core.geometry import measure
    from chemchi.tui.editsession import GROUP_MOVE_STEP, NUDGE_STEP, EditSession

    bad_picks = ("pick 2, 3 or 4 atoms first (s, or click them): a distance, "
                 "an angle or a dihedral")

    session = EditSession()
    session.show(_session_job(), None)
    session.set_picks((0,))
    check("fewer than 2 picks are refused with today's text",
          session.value_prompt().refusal == bad_picks
          and session.step(1.0).refusal == bad_picks, "")

    session.set_picks((0, 1, 2, 3, 4))
    check("more than 4 picks are refused with today's text",
          session.value_prompt().refusal == bad_picks
          and session.step(1.0).refusal == bad_picks, "")

    session.set_picks((3, 4))
    check("the e prompt names the kind, the job's value and the pre-fill",
          (session.value_prompt().info.kind,
           session.value_prompt().info.now,
           session.value_prompt().info.start) == ("distance", 1.82, 1.82),
          f"{session.value_prompt().info}")

    outcome = session.preview_value(1.2)
    check("a value edit that makes a new bond warns with today's text and "
          "still appends the edit",
          outcome.changed and session.edits
          and outcome.warning == ("the edit makes 1 new bond(s): 0-4 1.921 Å; "
                                  "w still writes it"),
          f"{outcome.warning!r}")
    check("atoms becomes the newest edit's own edited atoms",
          session.atoms is session.edits[-1].result.atoms, f"{session.atoms}")

    session.preview_value(1.4)
    check("a second e on the live edit replaces it, computed from the job's "
          "atoms rather than on top of itself",
          session.edits[-1].result.before == 1.82
          and session.edits[-1].result.after == 1.4,
          f"{session.edits[-1].result.before} {session.edits[-1].result.after}")

    kept = session.edits[-1]
    refused = session.preview_value(0.0)
    check("a refused value edit returns its message and leaves the list as it was",
          refused.refusal == "a distance must be positive" and session.edits[-1] is kept,
          f"{refused.refusal!r}")

    moved = EditSession()
    moved.show(_session_job(atoms=MOVE_ATOMS), None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    outcome = moved.preview_move(1.0)
    check("a group-move edit names its group",
          outcome.changed and moved.edits[-1].group == frozenset({2, 3, 4})
          and moved.edits[-1].target == 1.0, f"{moved.edits}")
    check("the t prompt is pre-filled with the live move's distance",
          moved.move_prompt().info.start == 1.0, f"{moved.move_prompt().info}")

    refused = moved.preview_move(0.0)
    check("a refused move returns its message and leaves the list as it was",
          refused.refusal == "a move of 0 Å changes nothing"
          and moved.edits[-1].group == frozenset({2, 3, 4}),
          f"{refused.refusal!r} {moved.edits}")

    session.set_preview(None)
    session.step(1.0)
    check("a step with no edit starts from the job's value",
          session.edits[-1].target == 1.82 + NUDGE_STEP[2],
          f"{session.edits[-1].target}")
    session.step(1.0)
    check("a step with an edit starts from its target",
          session.edits[-1].target == 1.82 + 2 * NUDGE_STEP[2],
          f"{session.edits[-1].target}")

    session.set_picks((0, 3, 4))
    session.step(1.0)
    check("an angle steps by its own size",
          session.edits[-1].target == measure(session.edits[-1].base, (0, 3, 4))[1]
          + NUDGE_STEP[3], f"{session.edits[-1].target}")

    session.set_picks((2, 0, 3, 4))
    session.step(1.0)
    check("a dihedral steps by its own size and wraps past 180° to the "
          "negative side",
          session.edits[-1].target == -175.0, f"{session.edits[-1].target}")

    moved.set_group(frozenset({2, 3, 4}))
    moved.set_picks((0, 1))
    moved.preview_move(1.0)
    moved.step(1.0)
    check("a group move steps by its own size",
          moved.edits[-1].target == 1.0 + GROUP_MOVE_STEP, f"{moved.edits[-1].target}")
    moved.preview_move(-GROUP_MOVE_STEP)
    moved.step(1.0)
    check("a group-move step through zero lands on the other side",
          moved.edits[-1].target == GROUP_MOVE_STEP, f"{moved.edits[-1].target}")


def test_the_edit_session_backs_out_in_order():
    print("\nthe EditSession backs out one step at a time: the newest edit, the "
          "pending QM-region change, then -- past the widget's animation -- "
          "the picks, then the group (#75)")
    from chemchi.tui.editsession import EditSession

    job = _session_job(cycles=2)
    early, _ = job.state.points

    session = EditSession()
    session.show(job, early)
    session.set_picks((3, 4))
    session.set_group(frozenset({7, 8, 9}))
    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    session.preview_value(2.0)

    first = session.back_out()
    check("with an edit, a pending change, picks and a group all set, back-out "
          "removes the edit first and keeps the rest",
          first.backed_out == "edit" and first.changed
          and not session.edits
          and session.qm_change == (frozenset({0}), frozenset({0, 1}))
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{first} {session.edits} {session.qm_change} {session.picks} "
          f"{session.group}")

    second = session.back_out()
    check("then the pending QM-region change, keeping the picks and the group",
          second.backed_out == "qm_change" and second.changed
          and session.qm_change is None
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{second} {session.qm_change} {session.picks} {session.group}")

    third = session.back_out()
    check("then it reports nothing of its own: the widget's animation comes "
          "before the picks",
          third.backed_out is None and not third.changed
          and session.picks == (3, 4) and session.group == frozenset({7, 8, 9}),
          f"{third} {session.picks} {session.group}")

    fourth = session.back_out(past_animation=True)
    check("asked for the later steps it clears the picks first",
          fourth.backed_out == "picks" and fourth.changed
          and session.picks == () and session.group == frozenset({7, 8, 9}),
          f"{fourth} {session.picks} {session.group}")

    fifth = session.back_out(past_animation=True)
    sixth = session.back_out(past_animation=True)
    check("then the group, then reports nothing to do",
          fifth.backed_out == "group" and fifth.changed
          and session.group == frozenset()
          and sixth.backed_out is None and not sixth.changed,
          f"{fifth} {sixth} {session.group}")


def test_escape_removes_one_edit_at_a_time():
    print("\nescape removes the newest pending edit, leaving the rest drawn and "
          "the picks and the group untouched; with none left the order goes on "
          "to the QM change, the widget's animation, the picks and the group "
          "(#122)")
    from chemchi.tui.editsession import EditSession

    job = _session_job(atoms=SELECT_ATOMS)
    session = EditSession()
    session.show(job, None)
    session.set_group(frozenset({9}))
    for picks, target in (((0, 3), 1.6), ((3, 4), 1.7), ((4, 5), 1.5)):
        session.set_picks(picks)
        session.preview_value(target)
    first, second, third = session.edits
    check("three edits are pending before the first press, the newest live",
          len(session.edits) == 3 and session.live_edit is third,
          f"{[edit.picked for edit in session.edits]} {session.live_edit}")

    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the first press removes the newest edit and draws the one before it, "
          "keeping the picks and the group",
          outcome.backed_out == "edit" and len(session.edits) == 2
          and session.edits == [first, second]
          and session.atoms is second.result.atoms
          and session.picks == picks and session.group == group,
          f"{outcome} {[edit.picked for edit in session.edits]} "
          f"{session.picks} {session.group}")
    check("it reports two edits remaining with the one now newest not live",
          outcome.info.remaining == 2 and not outcome.info.newest_live,
          f"{outcome.info}")

    # The first edit's picks are the ones the second was made away from:
    # re-picking them leaves the first live, so the next press removes the
    # second and reports a live newest.
    session.set_picks(first.picked)
    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the second press removes the next newest, draws the last, and keeps "
          "the picks and the group",
          outcome.backed_out == "edit" and session.edits == [first]
          and session.atoms is first.result.atoms
          and session.picks == picks and session.group == group,
          f"{outcome} {[edit.picked for edit in session.edits]} "
          f"{session.picks} {session.group}")
    check("it reports one edit remaining and that it is live",
          outcome.info.remaining == 1 and outcome.info.newest_live,
          f"{outcome.info}")

    picks, group = session.picks, session.group
    outcome = session.back_out()
    check("the third press removes the last edit and the pane draws the job "
          "again, keeping the picks and the group",
          outcome.backed_out == "edit" and not session.edits
          and session.atoms is geometry_shown(job, None)[0]
          and session.picks == picks and session.group == group,
          f"{outcome} {session.edits} {session.picks} {session.group}")
    check("it reports that no edit remains",
          outcome.info.remaining == 0, f"{outcome.info}")

    session.set_qm_change((frozenset({0}), frozenset({0, 1})))
    outcome = session.back_out()
    check("with no edits left the next press drops the pending QM change, "
          "keeping the picks and the group",
          outcome.backed_out == "qm_change" and session.qm_change is None
          and session.picks == picks and session.group == group,
          f"{outcome} {session.qm_change} {session.picks} {session.group}")

    outcome = session.back_out()
    check("then the session reports nothing of its own: the widget's running "
          "animation comes before the picks",
          outcome.backed_out is None and not outcome.changed
          and session.picks == picks and session.group == group,
          f"{outcome} {session.picks} {session.group}")

    outcome = session.back_out(past_animation=True)
    check("then the picks clear, keeping the group",
          outcome.backed_out == "picks" and session.picks == ()
          and session.group == group,
          f"{outcome} {session.picks} {session.group}")

    outcome = session.back_out(past_animation=True)
    check("then the group clears",
          outcome.backed_out == "group" and session.group == frozenset(),
          f"{outcome} {session.group}")


def test_the_edit_session_says_what_w_would_write():
    print("\nthe EditSession says what w would write -- the job, the atoms, the "
          "note, the QM atoms and the selection -- or that there is nothing to "
          "write (#75)")
    import tempfile

    from chemchi.tui.editsession import EditSession

    with tempfile.TemporaryDirectory() as tmp:
        job = _session_job(stem="qmx", root=tmp, cycles=2,
                           inp="! B97-3c\nQMAtoms {0:3}\n* xyz 0 1\n*\n")
        early, _ = job.state.points

        session = EditSession()
        session.show(job, early)
        check("with no edit and no pending change there is nothing to write",
              session.write_target().info is None, f"{session.write_target()}")

        session.set_picks((3, 4))
        session.set_group(frozenset({7, 8, 9}))
        session.preview_value(2.0)
        edit = session.edits[-1]
        plan = session.write_target().info
        check("an edit alone names the job, the cycle and its action, and "
              "writes the edit's own atoms",
              plan.job is job and plan.atoms is edit.result.atoms
              and plan.note == ("qmx · cycle 1 · set distance 3-4 to 2.000 Å "
                                "(was 1.820 Å)")
              and plan.qm_atoms is None and plan.picked == (3, 4)
              and plan.group == frozenset({7, 8, 9})
              and plan.atoms is not early.atoms,
              f"{plan}")

        session.set_preview(None)
        session.set_qm_change((frozenset({0, 1, 2, 3}),
                               frozenset({0, 1, 2, 3, 7, 8, 9})))
        plan = session.write_target().info
        check("a pending QM-region change alone writes the geometry shown, the "
              "note naming it, the new QM atoms, and the picks and group the "
              "written job is shown with",
              plan.job is job and plan.atoms is early.atoms
              and plan.note == "qmx · cycle 1 · QMAtoms 4 -> 7"
              and plan.qm_atoms == frozenset({0, 1, 2, 3, 7, 8, 9})
              and plan.picked == (3, 4) and plan.group == frozenset({7, 8, 9}),
              f"{plan}")

        session.preview_value(2.0)
        plan = session.write_target().info
        check("with both, the note names the edit's action first and the "
              "QM-region change second",
              plan.note == ("qmx · cycle 1 · set distance 3-4 to 2.000 Å "
                            "(was 1.820 Å) · QMAtoms 4 -> 7")
              and plan.atoms is session.edits[-1].result.atoms
              and plan.qm_atoms == frozenset({0, 1, 2, 3, 7, 8, 9}),
              f"{plan.note!r}")

        session.written()
        check("once the write is reported the edits and the pending change "
              "are gone",
              not session.edits and session.qm_change is None,
              f"{session.edits} {session.qm_change}")

        moved = EditSession()
        moved.show(_session_job(atoms=MOVE_ATOMS), None)
        moved.set_picks((0, 1))
        moved.set_group(frozenset({2, 3, 4}))
        moved.preview_move(1.0)
        plan = moved.write_target().info
        check("a group-move edit writes its own moved atoms and names the "
              "group the new job is shown with",
              plan.atoms is moved.edits[-1].result.atoms
              and plan.note.endswith("move 3 atoms (2:4) +1.00 Å away from 0:1")
              and plan.group == frozenset({2, 3, 4})
              and plan.picked == (0, 1), f"{plan}")


def test_one_pending_edit_composites_like_the_single_edit():
    print("\na session's one-element list of pending edits draws and writes the "
          "atoms the single preview did (#120)")
    from chemchi.core import edit as geometry_edit
    from chemchi.tui.editsession import EditSession, PendingEdit

    job = _session_job(cycles=2)
    early, late = job.state.points
    session = EditSession()
    session.show(job, late)
    session.set_picks((3, 4))
    outcome = session.preview_value(1.2)

    expected = geometry_edit.set_value(late.atoms, (3, 4), 1.2)
    check("a value edit appends one PendingEdit to the session's list",
          outcome.changed and len(session.edits) == 1
          and isinstance(session.edits[0], PendingEdit)
          and session.edits[0].base is late.atoms
          and session.edits[0].job is job,
          f"{session.edits}")
    check("the one edit composites to the atoms set_value makes directly",
          session.atoms_for(job, late) == expected.atoms
          and session.atoms is session.edits[-1].result.atoms,
          f"{session.atoms} {expected.atoms}")
    check("and the list does not composite on another point",
          session.atoms_for(job, early) is early.atoms,
          f"{session.atoms_for(job, early)}")

    plan = session.write_target().info
    check("w writes that one edit's atoms and names its action",
          plan.atoms is session.edits[-1].result.atoms
          and plan.atoms == expected.atoms
          and plan.note == ("job · cycle 2 · set distance 3-4 to 1.200 Å "
                            "(was 1.820 Å)"),
          f"{plan}")

    moved = EditSession()
    move_job = _session_job(atoms=MOVE_ATOMS)
    moved.show(move_job, None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    moved.preview_move(1.0)
    base, _ = geometry_shown(move_job, None)
    expected = geometry_edit.move_group(base, {2, 3, 4}, {0, 1}, distance=1.0)
    check("a group move appended one PendingEdit that composites to move_group's atoms",
          len(moved.edits) == 1
          and moved.atoms_for(move_job, None) == expected.atoms
          and moved.atoms is moved.edits[-1].result.atoms,
          f"{moved.atoms} {expected.atoms}")
    plan = moved.write_target().info
    check("w writes the move's atoms and its group",
          plan.atoms is moved.edits[-1].result.atoms
          and plan.atoms == expected.atoms
          and plan.picked == (0, 1)
          and plan.group == frozenset({2, 3, 4}),
          f"{plan}")


def test_the_edit_session_composes_several_edits():
    print("\nthe EditSession composes its pending edits in order, draws the "
          "composite, and steps only the newest (#121)")
    from chemchi.core.geometry import measure
    from chemchi.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water, cycles=2)
    early, late = job.state.points
    session = EditSession()
    session.show(job, late)

    session.set_picks((0, 1))
    session.preview_value(1.1)
    session.set_picks((1, 0, 2))
    session.preview_value(120.0)
    session.set_picks((0, 1))
    session.preview_value(0.9)

    check("three edits compose in the order they were made, each computed from "
          "the geometry before it",
          len(session.edits) == 3
          and session.edits[0].base is late.atoms
          and session.edits[1].base is session.edits[0].result.atoms
          and session.edits[2].base is session.edits[1].result.atoms,
          f"{[edit.base for edit in session.edits]}")
    check("the pane draws the composite of all three",
          session.atoms is session.edits[-1].result.atoms
          and round(measure(session.atoms, (0, 1))[1], 6) == 0.9
          and round(measure(session.atoms, (1, 0, 2))[1], 6) == 120.0,
          f"{measure(session.atoms, (0, 1))[1]} "
          f"{measure(session.atoms, (1, 0, 2))[1]}")

    first, second = session.edits[0], session.edits[1]
    outcome = session.step(1.0)
    check("with the newest edit live, a step replaces only it, recomputed from "
          "the geometry before it",
          outcome.changed and len(session.edits) == 3
          and session.edits[0] is first and session.edits[1] is second
          and session.edits[-1] is not second
          and session.edits[-1].base is second.result.atoms
          and abs(session.edits[-1].target - 0.95) < 1e-9
          and abs(session.edits[-1].result.before - 1.1) < 1e-9,
          f"{session.edits[-1].target} {session.edits[-1].result.before}")

    session.set_picks((1, 0, 2))
    check("an older edit's picks are not live",
          session.live_edit is None and not session.has_live_edit,
          f"{session.live_edit} {session.picks}")
    session.set_picks((7, 8))
    check("nor are a pair that made no edit",
          session.live_edit is None, f"{session.live_edit}")


def test_setting_the_picks_or_group_discards_no_edits():
    print("\nre-picking and regrouping discard no pending edit, g keeps them, "
          "and e on an older edit's atoms appends (#121)")
    from chemchi.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water, stem="qmx", cycles=2)
    session = EditSession()
    session.show(job, None)
    session.set_picks((0, 1))
    session.preview_value(1.1)
    session.set_picks((1, 0, 2))
    session.preview_value(120.0)
    edits = tuple(session.edits)

    session.set_picks((1, 2))
    check("setting other picks keeps every edit",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_picks((0, 1))
    check("re-picking an older edit's atoms keeps every edit",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_group(frozenset({2, 3}))
    check("setting another group keeps them",
          tuple(session.edits) == edits, f"{session.edits}")
    session.set_picks((1, 2))
    session.move_picks()
    check("g moves the picks into the group, clears them, and keeps the edits",
          session.picks == () and session.group == frozenset({1, 2, 3})
          and tuple(session.edits) == edits,
          f"{session.picks} {session.group} {session.edits}")

    session.set_picks((0, 1))
    before = session.atoms
    session.preview_value(0.9)
    check("re-picking an older edit's atoms and pressing e appends a new edit "
          "on the composite",
          len(session.edits) == 3
          and session.edits[-1].base is before
          and session.edits[-1].picked == (0, 1)
          and abs(session.edits[-1].target - 0.9) < 1e-9,
          f"{session.edits[-1].base is before} {session.edits[-1].target}")


def test_only_the_newest_edit_is_live_with_its_own_picks_and_group():
    print("\nthe newest edit is live only while the picks -- and for a group "
          "move, the group -- equal the ones it was made with (#121)")
    from chemchi.tui.editsession import EditSession

    job = _session_job(cycles=2)
    session = EditSession()
    session.show(job, None)
    session.set_picks((3, 4))
    session.preview_value(1.2)
    newest = session.edits[-1]
    check("a value edit is live with the ordered picks it was made with",
          session.live_edit is newest and session.has_live_edit,
          f"{session.live_edit}")
    session.set_picks((4, 3))
    check("the same atoms in the other order are not the live edit",
          session.live_edit is None, f"{session.live_edit}")
    session.set_picks((3, 4))
    check("and picking them in the edit's order makes it live again",
          session.live_edit is newest, f"{session.live_edit}")

    moved = EditSession()
    moved.show(_session_job(atoms=MOVE_ATOMS), None)
    moved.set_picks((0, 1))
    moved.set_group(frozenset({2, 3, 4}))
    moved.preview_move(1.0)
    move = moved.edits[-1]
    check("a group move is live while the picks and the group are its own",
          moved.live_edit is move, f"{moved.live_edit}")
    moved.set_group(frozenset({2, 3}))
    check("another group leaves it not live",
          moved.live_edit is None, f"{moved.live_edit}")
    moved.set_group(frozenset({2, 3, 4}))
    check("the group it was made with makes it live again",
          moved.live_edit is move, f"{moved.live_edit}")
    moved.set_picks((1, 0))
    check("and so do the picks in the other order",
          moved.live_edit is None, f"{moved.live_edit}")


def test_the_edit_prompts_measure_the_composite_and_the_geometry_before_the_live_edit():
    print("\na new edit's now is on the drawn composite, a live edit's now is on "
          "the geometry before it, and ten steps land half an angstrom on (#121)")
    from chemchi.core.geometry import measure
    from chemchi.tui.editsession import NUDGE_STEP, EditSession

    job = _session_job(atoms=MOVE_ATOMS)
    session = EditSession()
    session.show(job, None)
    session.set_picks((0, 1))
    session.set_group(frozenset({2, 3, 4}))
    session.preview_move(1.0)
    session.set_picks((1, 2))

    composite_now = measure(session.atoms, (1, 2))[1]
    job_now = measure(job.state.points[0].atoms, (1, 2))[1]
    prompt = session.value_prompt().info
    check("a new edit's prompt measures the composite the pane draws",
          prompt.now == composite_now and prompt.start == composite_now
          and abs(job_now - composite_now) > 1e-6,
          f"{prompt} {composite_now} {job_now}")

    session.preview_value(3.0)
    live_base = session.edits[-2].result.atoms
    prompt = session.value_prompt().info
    check("the live edit's prompt measures the geometry before it and "
          "pre-fills its target",
          prompt.now == measure(live_base, (1, 2))[1]
          and prompt.start == 3.0,
          f"{prompt} {measure(live_base, (1, 2))[1]}")

    stepped = EditSession()
    stepped.show(_session_job(cycles=2), None)
    stepped.set_picks((3, 4))
    stepped.preview_value(1.2)
    for _ in range(10):
        stepped.step(1.0)
    edit = stepped.edits[-1]
    check("ten + steps of 0.05 Å land 0.5 Å from where the edit started, and "
          "its action names that start",
          abs(edit.target - (1.2 + 10 * NUDGE_STEP[2])) < 1e-9
          and abs(edit.result.before - 1.82) < 1e-9
          and "(was 1.820 Å)" in edit.action,
          f"{edit.target} {edit.result.before} {edit.action!r}")


def test_write_target_names_every_edit_and_the_session_selection():
    print("\nw's plan takes the composite, names every edit oldest first, then "
          "the QM change, and holds the session's picks and group (#121)")
    import tempfile

    from chemchi.tui.editsession import EditSession

    with tempfile.TemporaryDirectory() as tmp:
        water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
                 ("H", -0.24, 0.93, 0.0)]
        job = _session_job(atoms=water, stem="qmx", root=tmp, cycles=2,
                           inp="! B97-3c\nQMAtoms {0:3}\n* xyz 0 1\n*\n")
        session = EditSession()
        session.show(job, None)
        session.set_picks((0, 1))
        session.preview_value(1.1)
        session.set_picks((1, 0, 2))
        session.preview_value(120.0)
        session.set_picks((0, 1))
        session.preview_value(0.9)
        session.set_picks((1, 2))
        session.set_group(frozenset({0, 1}))

        plan = session.write_target().info
        actions = [edit.action for edit in session.edits]
        check("w writes the composite and names the three edits in order",
              plan.atoms is session.edits[-1].result.atoms
              and plan.note == f"qmx · cycle 2 · {' · '.join(actions)}",
              f"{plan.note!r} {actions!r}")
        check("the written job is shown with the session's picks and group, not "
              "the newest edit's",
              plan.picked == (1, 2) and plan.group == frozenset({0, 1}),
              f"{plan.picked} {plan.group}")

        after = frozenset(range(8))
        session.set_qm_change((frozenset({0, 1, 2, 3}), after))
        plan = session.write_target().info
        check("a pending QM change follows every edit in the note",
              plan.note.endswith(f" · {' · '.join(actions)} · QMAtoms 4 -> 8")
              and plan.atoms is session.edits[-1].result.atoms
              and plan.qm_atoms == after,
              f"{plan.note!r}")


def test_twenty_edits_have_no_cap_and_write_in_order():
    print("\ntwenty pending edits are kept and w names all twenty in order (#121)")
    from chemchi.tui.editsession import EditSession

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0),
             ("H", -0.24, 0.93, 0.0)]
    job = _session_job(atoms=water)
    session = EditSession()
    session.show(job, None)
    pairs = ((0, 1), (0, 2))
    for k in range(20):
        session.set_picks(pairs[k % 2])
        session.preview_value(1.0 + k * 0.005)

    plan = session.write_target().info
    check("twenty edits are all kept, each on the geometry before it",
          len(session.edits) == 20
          and all(session.edits[i].base is session.edits[i - 1].result.atoms
                  for i in range(1, 20)),
          f"{len(session.edits)}")
    check("w's plan names all twenty in order and writes the composite",
          plan.atoms is session.edits[-1].result.atoms
          and plan.note.split(" · ")[2:] == [edit.action for edit in session.edits],
          f"{plan.note!r}")


def test_a_status_reads_in_five_letters():
    print("\nthe job list's status is short enough for its column")
    from chemchi.tui import jobtree

    order = (Status.RUNNING, Status.QUIET, Status.QUEUED,
             Status.FINISHED, Status.FAILED, Status.STOPPED, Status.NOT_RUN)
    short = [jobtree.status_short(status.value) for status in order]
    check("every status maps to its short word and none overflows",
          short == ["run", "quiet", "queue", "fin", "fail", "stop", "—"]
          and all(len(text) <= 7 for text in short),
          f"{short}")
    check("the table has no stalled? row", "stalled?" not in jobtree.STATUS_SHORT,
          f"{sorted(jobtree.STATUS_SHORT)}")


def test_a_folder_row_counts_its_worst_kind():
    print("\na folder row shows only its worst kind below it and that kind's "
          "count, or nothing")
    from chemchi.tui import jobtree

    folder = jobtree.Row("dir:a", "a/", 0, None, "a", False)
    rollup = lambda *pairs: jobtree._folder_rollup(folder.is_open,
                                                   folder.holds_file, list(pairs))

    check("failed or stopped is the worst kind, counted together",
          rollup("failed", "stopped", "running") == ("failed", 2),
          f"{rollup('failed', 'stopped')}")

    check("running and quiet are one kind, counted together",
          rollup("running", "quiet", "queued") == ("running", 2),
          f"{rollup('running', 'quiet')}")

    check("queued comes after every running kind",
          rollup("queued", "queued", "not run") == ("queued", 2),
          f"{rollup('queued', 'queued')}")

    check("a finished or never-started job is no kind, whatever it carries "
          "in its flags (#209)",
          rollup("finished", "not run", "finished") is None,
          f"{rollup('finished', 'not run')}")

    check("nothing that needs a look is no kind at all",
          rollup("finished", "not run") is None and rollup() is None,
          f"{rollup('finished')} {rollup()}")

    open_over_a_file = jobtree.Row("dir:a/b", "b/", 0, None, "a/b", True, True)
    check("a row open directly over a file row carries nothing",
          jobtree._folder_rollup(open_over_a_file.is_open,
                                 open_over_a_file.holds_file, ["failed"]) is None,
          f"{jobtree._folder_rollup(open_over_a_file.is_open, open_over_a_file.holds_file, ['failed'])}")
    closed_holding_a_file = jobtree.Row("dir:a", "a/", 0, None, "a", False, True)
    check("a closed folder holding a file still counts what is below it",
          jobtree._folder_rollup(closed_holding_a_file.is_open,
                                 closed_holding_a_file.holds_file,
                                 ["failed"]) == ("failed", 1), "")

    # Every folder row's rollup, as the list memoises them: a folder a fold
    # hides needs one too, so the reopened row shows the count it now has.
    entries = [("a/one", "a/one/job.inp"), ("a/two", "a/two/job.inp"),
               ("b/p/deep", "b/p/deep/job.inp"), ("b/q/late", "b/q/late/job.inp")]
    statuses = {"a/one": "failed", "a/two": "finished",
                "b/p/deep": "running", "b/q/late": "finished"}
    check("every folder row, open or hidden under a closed one, has its rollup "
          "keyed by its merged folder path",
          jobtree.folder_rollups(entries, set(), statuses)
          == {"a": ("failed", 1), "a/one": ("failed", 1), "a/two": None,
              "b": ("running", 1), "b/p/deep": ("running", 1),
              "b/q/late": None},
          f"{jobtree.folder_rollups(entries, set(), statuses)}")
    check("only a folder open directly over a file row empties; open over "
          "folders it keeps counting",
          jobtree.folder_rollups(entries, {"a"}, statuses)["a"] == ("failed", 1)
          and jobtree.folder_rollups(entries, {"a/one", "b"}, statuses)
          == {"a": ("failed", 1), "a/one": None, "a/two": None,
              "b": ("running", 1), "b/p/deep": ("running", 1),
              "b/q/late": None},
          f"{jobtree.folder_rollups(entries, {'a/one', 'b'}, statuses)}")
    check("a job with no fact -- not parsed yet -- counts as nothing",
          jobtree.folder_rollups(entries, set(), {"a/one": "failed"})
          == {"a": ("failed", 1), "a/one": ("failed", 1), "a/two": None,
              "b": None, "b/p/deep": None, "b/q/late": None},
          f"{jobtree.folder_rollups(entries, set(), {'a/one': 'failed'})}")
    check("each rollup is worded as its count and its kind's word, and an "
          "empty cell stays empty",
          [jobtree.folder_text(("failed", 2)), jobtree.folder_text(("running", 1)),
           jobtree.folder_text(("queued", 3)), jobtree.folder_text(None)]
          == ["2 fail", "1 run", "3 queue", ""],
          f"{[jobtree.folder_text(f) for f in (('failed', 2), ('running', 1), ('queued', 3), None)]}")


def test_every_marker_reaches_its_parser():
    print("\nevery marker line reaches its parser past the prefilter")
    check("validate.MARKER_CASES all read", validate.check_markers() == 0)


def test_the_phase_is_read_from_the_last_banner():
    print("\nthe job's phase is the last recognized banner in its output")

    def phase(*lines):
        state = JobState(path=Path("/nonexistent"), stem="job")
        feed_state(state, "\n".join(lines))
        return state.orca.phase

    check("SCF, Optimization, Hessian, IRC and the triples each read",
          phase("------------\nSCF SETTINGS") == "SCF"
          and phase("------------\n-------S-O-S-C-F-------") == "SCF"
          and phase("         *                GEOMETRY OPTIMIZATION CYCLE   1            *")
          == "Optimization"
          and phase("                           ORCA NUMERICAL FREQUENCIES") == "Hessian"
          and phase("         *                          FORWARD IRC                      *") == "IRC"
          and phase("Number of Triples that are to be computed   ...      1487")
          == "DLPNO triples",
          f"{phase('SCF SETTINGS')}")

    check("the LAST banner is the phase, however many precede it",
          phase("SCF SETTINGS",
                "         *                GEOMETRY OPTIMIZATION CYCLE   1            *",
                "                           ORCA NUMERICAL FREQUENCIES") == "Hessian",
          f"{phase('SCF SETTINGS', 'ORCA NUMERICAL FREQUENCIES')}")

    check("a job that prints no phase banner reads as None",
          phase("FINAL SINGLE POINT ENERGY      -1.0",
                "CARTESIAN COORDINATES (ANGSTROEM)") is None,
          f"{phase('FINAL SINGLE POINT ENERGY      -1.0')}")

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_text(state, "SCF SETTINGS\nNumber of Triples that are to be computed   ...      1487\n")
    check("the same phase is read past the feed_text prefilter",
          state.orca.phase == "DLPNO triples", f"{state.orca.phase!r}")


def test_irc_rows_are_parsed():
    print("\nan IRC's rows, monitors and trajectory files are read")
    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, IRC_OUT)

    check("the three trajectory files the log names",
          state.irc.files == {"full": "job_IRC_Full_trj.xyz",
                              "forward": "job_IRC_F_trj.xyz",
                              "backward": "job_IRC_B_trj.xyz"})
    check("the monitored internals the header names",
          state.irc.monitors == ["B(O 0,H 1)", "B(O 0,H 2)"])
    check("the per-direction rows, with ORCA's own dE and monitors",
          len(state.irc.rows["forward"]) == 3 and len(state.irc.rows["backward"]) == 2
          and state.irc.rows["forward"][2] == IrcRow(2, -100.004781, -3.0, [0.99, 0.94]))
    check("and the backward block keeps its own rows in printed order",
          state.irc.rows["backward"][0].monitors == [0.95, 0.97])
    check("only the direction whose MaxIter banner was printed is listed",
          state.irc.maxiter == ["forward"])

    fast = JobState(path=Path("/nonexistent"), stem="job")
    feed_text(fast, IRC_OUT.strip("\n") + "\n")
    check("the whole-chunk path reads the same rows",
          fast.irc.rows == state.irc.rows and fast.irc.maxiter == state.irc.maxiter
          and fast.irc.files == state.irc.files)

    lines = IRC_OUT.strip("\n").split("\n")
    cut = next(i for i, line in enumerate(lines)
               if line.startswith("    0     -100.000797")) + 1
    partial = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(partial, "\n".join(lines[:cut]))
    check("a direction still being written holds only what has been read",
          len(partial.irc.rows["backward"]) == 1 and in_block(partial))


def test_the_irc_path_is_built():
    print("\nan IRC's path is built from its rows and trajectories, once")
    import tempfile

    from chemchi.core.geometry import read_xyz_frames
    from chemchi.core.paths import PathPoint, reaction_path
    from chemchi.core.report import describe_point

    gone = Liveness(False, "process")
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        irc_tree(d)
        job = Job(d, "job", d.parent, label="irc")
        job.refresh(gone)
        view = reaction_path(job)

        check("the path is an IRC, in signed point order",
              view is not None and view.kind == "irc"
              and [p.index for p in view.points] == [-2, -1, 0, 1, 2, 3])
        check("labelled as ORCA numbers the iterations",
              [p.label for p in view.points] == [
                  "IRC backward 1", "IRC backward 0", "IRC TS",
                  "IRC forward 0", "IRC forward 1", "IRC forward 2"])
        check("with ORCA's own dE, converted from kcal/mol",
              [round(p.de_kj_mol, 3) for p in view.points]
              == [-6.276, -2.092, 0.0, -4.184, -8.368, -12.552])
        check("and each point's geometry from the full trajectory, in path order",
              [p.atoms[0][3] for p in view.points] == [0, 1, 2, 3, 4, 5])
        check("the TS carries the job's energy and is the focus of a finished job",
              view.focus == 2 and view.points[2].energy == -100.0)
        check("the last point's monitors are the row's, named by the header",
              view.points[-1].monitors == {"B(O 0,H 1)": 0.99, "B(O 0,H 2)": 0.94})
        check("a second build with nothing changed is the same object",
              reaction_path(job) is view)

        (d / "job_IRC_Full_trj.xyz").unlink()
        per_direction = reaction_path(job)
        check("without the full trajectory, the per-direction files and the input's TS",
              per_direction is not view and per_direction is not None
              and [p.atoms[0][3] for p in per_direction.points] == [0, 1, 2, 3, 4, 5])

        partial = d / "partial.xyz"
        partial.write_text(_irc_frame(0.0) + _irc_frame(1.0) + "3\ncomment\nO 0 0\n")
        check("a half-written frame is dropped, not read as atoms",
              len(read_xyz_frames(partial)) == 2)

        p = view.points[2]
        check("the panes take a path point's own geometry and label",
              geometry_shown(job, p) == (p.atoms, p) and describe_point(p) == "IRC TS"
              and geometry_shown(job, PathPoint("irc", 9, "IRC forward 8", None, 0.0, []))
              == ([], None))

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        lines = IRC_OUT.strip("\n").split("\n")
        end = next(i for i, line in enumerate(lines)
                   if line.startswith("    2     -100.004781")) + 1
        (d / "job.inp").write_text("! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n")
        (d / "job.out").write_text("\n".join(lines[:end]) + "\n")
        job = Job(d, "job", d.parent, label="irc")
        job.refresh(gone)
        running = reaction_path(job)
        check("an unfinished IRC follows its newest point, not the TS",
              running is not None and len(running.points) == 4 and running.focus == 3)


def test_the_irc_is_summarised_and_flagged():
    print("\nan IRC says where it is, and a direction that hit MaxIter is flagged")
    from chemchi.core.paths import path_summary
    from chemchi.core.status import FLAG_CODES

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, IRC_OUT)

    summary = ("IRC        backward 2 points, end -6.3 kJ/mol · "
               "forward 3 points (MaxIter), end -12.6 kJ/mol (from the TS)", "irc B2/F3")
    check("the summary names each direction, its size and its end",
          path_summary(state) == summary)

    inp = "! B97-3c IRC\n%irc MaxIter 3 end\n* xyzfile 0 1 start.xyz\n"
    report = build_report(report_job(state, inp, Liveness(False, "process")))
    check("`show` prints the summary line", summary[0] in render_plain(report))
    check("a direction that hit MaxIter raises irc_not_converged",
          {"code": "irc_not_converged", "message": "IRC forward hit MaxIter (3) before a minimum"}
          in report.attention, f"{report.attention}")

    # ORCA's own MaxIter banner is the only evidence a direction stopped
    # short; without it a finished IRC raises nothing.
    lines = IRC_OUT.strip("\n").split("\n")
    start = next(i for i, line in enumerate(lines)
                 if "MAXIMUM NUMBER OF ITERATIONS REACHED" in line) - 1
    clean = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(clean, "\n".join(lines[:start] + lines[start + 3:]))
    clean_report = build_report(report_job(clean, inp, Liveness(False, "process")))
    check("without the banner the direction is not called unconverged",
          "irc_not_converged" not in [f["code"] for f in clean_report.attention],
          f"{clean_report.attention}")

    check("and the code sits beside scan_incomplete in the contract",
          FLAG_CODES.index("irc_not_converged") == FLAG_CODES.index("scan_incomplete") + 1)


def test_the_neb_is_parsed_and_built():
    print("\nan NEB's iteration rows and its current path are read")
    import tempfile

    from chemchi.core.paths import path_summary, reaction_path

    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, _NEB_OUT)

    check("the three iteration rows, the last with its image, barrier and forces",
          len(state.neb.rows) == 3
          and state.neb.rows[-1] == NebRow(2, "CI", 2, 0.008, 0.015, 0.003),
          f"{state.neb.rows}")
    check("each row carries the phase its block's header named",
          [r.phase for r in state.neb.rows] == ["HEI", "HEI", "CI"])
    check("and the MEP trajectory the log names",
          state.neb.file == "job_MEP_trj.xyz", f"{state.neb.file}")

    summary = ("NEB        iteration 2 · climbing image 2 · E(CI)-E(0) +21.0 kJ/mol",
               "neb 2 CI2")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        neb_tree(d)
        job = Job(d, "job", d.parent, label="neb")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)

        check("the current path is an NEB, one point per image, CI on the latest row's",
              view is not None and view.kind == "neb"
              and [p.index for p in view.points] == [0, 1, 2, 3]
              and [p.label for p in view.points] == [
                  "NEB image 0", "NEB image 1", "NEB image 2 (CI)", "NEB image 3"])
        check("its dE is measured from image 0",
              view is not None
              and [round(p.de_kj_mol, 4) for p in view.points]
              == [0.0, 13.1275, 21.004, 5.251])
        check("the image the latest row names is the focus",
              view is not None and view.focus == 2)
        check("the summary says which image and what barrier it has",
              path_summary(state) == summary)

        trj = d / "job_MEP_trj.xyz"
        trj.write_text("".join(_neb_frame(z, e) for z, e in enumerate(_NEB_ENERGIES[:3]))
                       + "3\nCoordinates from ORCA-job job_MEP E -99.998000000000\n"
                         "O 0.000000 0.000000 3.000000\n")
        cut = reaction_path(job)
        check("a half-written frame ends the path there",
              cut is not None and [p.index for p in cut.points] == [0, 1, 2])

        trj.unlink()
        check("without the MEP file there is no path, but the summary still says where it is",
              reaction_path(job) is None and path_summary(state) == summary)


def test_an_neb_ts_keeps_its_path_after_the_ts_optimisation():
    print("\nan NEB-TS's path stays the MEP after its TS optimisation names its own "
          "trajectory")
    import tempfile

    from chemchi.core.paths import reaction_path

    # NEB-TS writes the path, then starts an OptTS from the climbing image,
    # which prints its own trajectory line.
    ts_out = (_NEB_OUT.strip("\n") + "\n\n"
              + "Current trajectory will be written to    ....  job_trj.xyz\n")
    state = JobState(path=Path("/nonexistent"), stem="job")
    feed_state(state, ts_out)
    check("the path file is still the MEP trajectory",
          state.neb.file == "job_MEP_trj.xyz", f"{state.neb.file}")

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        neb_tree(d)
        (d / "job.out").write_text(ts_out)
        # The OptTS cycles: a falling energy, highest first, which read as the
        # path would put its maximum at an end.
        (d / "job_trj.xyz").write_text(
            "".join(_neb_frame(z, e) for z, e in
                    enumerate(("-99.992000000000", "-99.992500000000"))))
        job = Job(d, "job", d.parent, label="neb")
        job.refresh(Liveness(False, "process"))
        view = reaction_path(job)
        check("the path is the four MEP images, its highest inside",
              view is not None and [p.energy for p in view.points]
              == [float(e) for e in _NEB_ENERGIES],
              f"{[p.energy for p in view.points] if view else view}")


def test_status_names_the_outcome():
    print("\nstatus says where the job is; it does not call a bad result a success")
    now = 1_000_000.0
    alive, gone, unknown = Liveness(True, "process"), Liveness(False, "process"), Liveness(None, "mtime")

    state = _fed(f"{_MAXITER}\n{_freq_block([-40.0, 10.0])}\n{_TERMINATED}")
    job = report_job(state, "! B97-3c Opt Freq\n* xyz 0 1\n*\n", gone, now)
    check("normal termination after MaxIter is FINISHED, not converged",
          job.status is Status.FINISHED, job.status.value)
    check("and carries opt_not_converged", "opt_not_converged" in [f.code for f in job.flags],
          f"{[f.code for f in job.flags]}")

    state = _fed("some output\n")
    check("a process gone without a termination line is STOPPED, not FAILED",
          compute_status(state, gone, now) is Status.STOPPED)
    state = _fed("ORCA finished by error termination in SCF\n")
    check("an ORCA error marker is FAILED", compute_status(state, gone, now) is Status.FAILED)
    check("even while a process is still there", compute_status(state, alive, now) is Status.FAILED)
    live_done = _fed(f"some output\n{_TERMINATED}")
    check("a normal termination is FINISHED even while the process is still there",
          compute_status(live_done, alive, now) is Status.FINISHED,
          f"{compute_status(live_done, alive, now)}")
    state = _fed("some output\n", mtime_age=_OLD)
    check("unknown liveness and old output is QUIET", compute_status(state, unknown, now) is Status.QUIET)
    state = _fed("some output\n", mtime_age=10)
    check("unknown liveness and fresh output is RUNNING", compute_status(state, unknown, now) is Status.RUNNING)
    check("unknown liveness never gives STOPPED",
          compute_status(_fed("x\n", mtime_age=10 * _OLD), unknown, now) is not Status.STOPPED)

    empty = JobState(path=Path("/nonexistent"))
    check("no output and no process is NOT_RUN", compute_status(empty, gone, now) is Status.NOT_RUN)
    check("no output and the scheduler has it pending is QUEUED",
          compute_status(empty, Liveness(False, "slurm", queued=True), now) is Status.QUEUED)
    check("no output yet but a live process is RUNNING", compute_status(empty, alive, now) is Status.RUNNING)


def test_a_gstep_abort_reads_as_failed():
    print("\n#334: ORCA's GSTEP abort is a failure, and its flag quotes the "
          "reason")
    now = 1_000_000.0
    gone = Liveness(False, "process")
    reason = "GSTEP: could not impose initial constraints"
    state = _fed(f"some output\n{reason}\n")
    job = report_job(state, "! XTB Opt\n* xyz 0 1\n*\n", gone, now)
    check("the GSTEP abort reads FAILED, not STOPPED",
          job.status is Status.FAILED, job.status.value)
    check("its reason is the flag's text",
          [flag.message for flag in job.flags if flag.code == "failed"]
          == [f"ORCA error: {reason}"],
          f"{[(flag.code, flag.message) for flag in job.flags]}")


def test_a_job_that_ends_during_its_refresh_is_not_stopped():
    print("\n#284: liveness is settled before the output is read, so a program that "
          "writes its last line and exits mid-refresh reads FINISHED, not STOPPED")
    import tempfile
    from chemchi.core import job as job_module

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "j"
        d.mkdir()
        (d / "job.inp").write_text("! XTB Opt\n* xyz 0 1\nH 0 0 0\n*\n")
        out = d / "job.out"
        out.write_text("some output\n")
        # Only the order inside one refresh decides this, so the pidfile
        # check is stood in for: the program finishes and exits exactly when
        # it is asked about, as CREST did between the read and the check.
        original = job_module.resolved

        def finishing(entry, job_dir, stem, program="orca"):
            with out.open("a") as handle:
                handle.write(f"{_TERMINATED}\n")
            return Liveness(False, "pidfile")

        job_module.resolved = finishing
        try:
            job = Job(d, "job", d.parent)
            job.refresh(Liveness(None, "mtime"))
        finally:
            job_module.resolved = original
        check("the job reads FINISHED", job.status is Status.FINISHED, job.status.value)


def _edited_angle_atoms(root):
    """One `chemchi edit --set-angle 0 1 3 90` on a literal five-atom job:
    the exit code, the atoms it wrote, whether the input is unchanged and the
    run's output."""
    job = root / "j"
    job.mkdir()
    original = ("! B97-3c Opt\n* xyz 0 1\n"
                "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nH -0.5 1.0 0.0\n"
                "O 2.0 1.0 0.0\nH 2.0 1.0 1.0\n*\n")
    (job / "job.inp").write_text(original)
    code, out, err = run_chemchi([
        "--root", str(root), "--liveness", "mtime", "--no-cache",
        "edit", "j", "--set-angle", "0", "1", "3", "90",
        "-o", str(root / "out.xyz"), "--no-focus"])
    rows = ((root / "out.xyz").read_text().splitlines()[2:]
            if (root / "out.xyz").is_file() else [])
    edited = [(row.split()[0], *(round(float(v), 6) for v in row.split()[1:4]))
              for row in rows]
    return code, edited, (job / "job.inp").read_text() == original, out + err


def test_vector_consolidation_preserves_caller_policies():
    """#501: the one dot and cross in `core.geometry`, and each caller's own
    degeneracy, handedness and normalisation policy kept. The expected numbers
    are hand-computed here, or come from the formula written in this test."""
    print("\n#501: one dot and cross, and the callers' own policies")
    import math
    import tempfile

    from chemchi.core import geometry
    from chemchi.tui import pairview

    check("dot of asymmetric vectors is the hand-computed 32",
          geometry.dot((1, 2, 3), (4, 5, 6)) == 32,
          f"{geometry.dot((1, 2, 3), (4, 5, 6))}")
    check("dot keeps a negative and a fractional term",
          geometry.dot((-2.0, 1.0, 0.5), (3.0, -4.0, 2.0)) == -9.0,
          f"{geometry.dot((-2.0, 1.0, 0.5), (3.0, -4.0, 2.0))}")
    check("cross of asymmetric vectors is the hand-computed (-3, 6, -3)",
          geometry.cross((1, 2, 3), (4, 5, 6)) == (-3, 6, -3),
          f"{geometry.cross((1, 2, 3), (4, 5, 6))}")
    check("cross is right-handed: x cross y is z",
          geometry.cross((1, 0, 0), (0, 1, 0)) == (0, 0, 1),
          f"{geometry.cross((1, 0, 0), (0, 1, 0))}")
    check("cross is antisymmetric",
          geometry.cross((4, 5, 6), (1, 2, 3)) == (3, -6, 3),
          f"{geometry.cross((4, 5, 6), (1, 2, 3))}")

    # The pair view's own unit rule: a direction of length 7e-13 (non-zero,
    # below 1e-12) is not turned, and one of length 1.4e-6 is.
    tiny = [("C", 0.0, 0.0, 0.0), ("H", 5e-13, 5e-13, 0.0)]
    laid_tiny, _ = pairview.layout(tiny, 1, [], None)
    check("a pick below the pair view's 1e-12 is not turned",
          laid_tiny == tiny, f"{laid_tiny}")
    small = [("C", 0.0, 0.0, 0.0), ("H", 1e-6, 1e-6, 0.0)]
    laid_small, _ = pairview.layout(small, 1, [], None)
    centre = (5e-7, 5e-7, 0.0)
    direction = (laid_small[1][1] - centre[0], laid_small[1][2] - centre[1],
                 laid_small[1][3] - centre[2])
    check("a pick above the threshold is turned onto +x from its centroid",
          direction[0] > 0
          and abs(direction[1]) < 1e-12 and abs(direction[2]) < 1e-12,
          f"{laid_small} {direction}")

    first = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.2, 0.1),
             ("H", -0.3, 0.9, 0.2)]
    second = [("C", 0.5, -0.4, 1.1), ("H", 1.4, 0.2, 1.5),
              ("O", -1.2, 0.3, 2.0)]

    def centroid(atoms):
        return tuple(sum(atom[axis] for atom in atoms) / len(atoms)
                     for axis in (1, 2, 3))

    def away_from(atoms, index):
        centre = centroid(atoms)
        return tuple(atoms[index][axis] - centre[axis - 1] for axis in (1, 2, 3))

    laid_first, laid_second = pairview.layout(first, 2, second, 1)
    a_dir, b_dir = away_from(laid_first, 2), away_from(laid_second, 1)
    nearest = min(math.dist(a[1:], b[1:]) for a in laid_first for b in laid_second)
    check("the pair view turns each first pick face to face and leaves 4 A between",
          a_dir[0] > 0 and abs(a_dir[1]) < 1e-9 and abs(a_dir[2]) < 1e-9
          and b_dir[0] < 0 and abs(b_dir[1]) < 1e-9 and abs(b_dir[2]) < 1e-9
          and abs(nearest - 4.0) < 1e-6,
          f"{a_dir} {b_dir} {nearest}")

    # An independent dot, cross, norm and torsion formula, so `measure`'s
    # signed answer is checked against arithmetic and not itself.
    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def dot3(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    def angle(p0, p1, p2):
        u, v = sub(p0, p1), sub(p2, p1)
        cosine = dot3(u, v) / (math.sqrt(dot3(u, u)) * math.sqrt(dot3(v, v)))
        return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    asymmetric = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0),
                  ("O", 2.0, 1.0, 0.0), ("H", 2.6, 1.2, 0.9)]
    points = [atom[1:] for atom in asymmetric]
    check("measure's angle is the test's own arccos formula",
          abs(geometry.measure(asymmetric, [0, 1, 2])[1]
              - angle(*points[:3])) < 1e-9,
          f"{geometry.measure(asymmetric, [0, 1, 2])[1]} {angle(*points[:3])}")

    plus = [("C", 0.0, 1.0, 0.0), ("C", 0.0, 0.0, 0.0),
            ("C", 1.0, 0.0, 0.0), ("C", 1.0, 0.0, 1.0)]
    minus = [("C", 0.0, 1.0, 0.0), ("C", 0.0, 0.0, 0.0),
             ("C", 1.0, 0.0, 0.0), ("C", 1.0, 0.0, -1.0)]
    right = [("C", 1.0, 0.0, 0.0), ("C", 0.0, 0.0, 0.0), ("C", 0.0, 1.0, 0.0)]
    check("the IUPAC dihedral is +90 and -90 on the two mirrored ends",
          round(geometry.measure(plus, [0, 1, 2, 3])[1], 6) == 90.0
          and round(geometry.measure(minus, [0, 1, 2, 3])[1], 6) == -90.0,
          f"{geometry.measure(plus, [0, 1, 2, 3])[1]} "
          f"{geometry.measure(minus, [0, 1, 2, 3])[1]}")
    # Hand-worked on x, y and z: b1 = (0,-1,0), b2 = (1,0,0), b3 = (0,1,1)
    # gives n1 = (0,0,1), n2 = (0,-1,1), x = 1 and y = |b2| * b1.(b2 x b3) = 1,
    # so the torsion is atan2(1, 1) = +45 degrees; its z mirror is -45.
    up = [("C", 0.0, 1.0, 0.0), ("C", 0.0, 0.0, 0.0),
          ("C", 1.0, 0.0, 0.0), ("C", 1.0, 1.0, 1.0)]
    down = up[:3] + [("C", 1.0, 1.0, -1.0)]
    check("an asymmetric dihedral reads +45 and its mirror -45",
          round(geometry.measure(up, [0, 1, 2, 3])[1], 6) == 45.0
          and round(geometry.measure(down, [0, 1, 2, 3])[1], 6) == -45.0,
          f"{geometry.measure(up, [0, 1, 2, 3])[1]} "
          f"{geometry.measure(down, [0, 1, 2, 3])[1]}")
    check("a right angle reads 90 degrees",
          round(geometry.measure(right, [0, 1, 2])[1], 6) == 90.0,
          f"{geometry.measure(right, [0, 1, 2])[1]}")

    # The edit command's own angle turn: the fixed atoms keep their places and
    # the input file is not touched. The moved arm's positions are the ones
    # `test_set_angle_turns_one_arm` works out by hand.
    with tempfile.TemporaryDirectory() as tmp:
        code, edited, unchanged, output = _edited_angle_atoms(Path(tmp))
        check("edit: the fixed atoms stay put and the moved O takes the hand value",
              code == 0 and edited == [
                  ("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0),
                  ("H", -0.5, 1.0, 0.0), ("O", 1.5, 1.118034, 0.0),
                  ("H", 1.5, 1.118034, 1.0)],
              f"exit {code} {edited} {output[-200:]}")
        check("edit: the angle after is 90 and the input file is unchanged",
              code == 0 and round(geometry.measure(edited, [0, 1, 3])[1], 6) == 90.0
              and unchanged,
              f"{code} {geometry.measure(edited, [0, 1, 3])[1]} {unchanged}")


def test_the_frame_pacer_answers_the_interval_plain_numbers_show():
    print("\nthe text pane's frame pacer answers the interval a frame cost calls for (#167)")
    from chemchi.tui.pacer import FramePacer

    ceiling = 1.0 / FramePacer.CEILING_FPS

    def paced(count, seconds, before=()):
        """A fresh pacer fed `before`, then `count` frames of `seconds`."""
        pacer = FramePacer()
        for frame in before:
            pacer.feed(frame)
        for _ in range(count):
            pacer.feed(seconds)
        return pacer.interval()

    check("before any frame is timed it answers the ceiling",
          abs(FramePacer().interval() - ceiling) < 1e-9,
          f"{FramePacer().interval()}")
    check("eight 5 ms frames still get the ceiling",
          abs(paced(8, 0.005) - ceiling) < 1e-9, f"{paced(8, 0.005)}")
    check("eight 20 ms frames get twice their build time, 40 ms",
          abs(paced(8, 0.020) - 0.040) < 0.001, f"{paced(8, 0.020)}")
    check("eight 30 ms frames get twice their build time, 60 ms",
          abs(paced(8, 0.030) - 0.060) < 0.001, f"{paced(8, 0.030)}")
    check("eight 200 ms frames stop at the floor, 100 ms",
          abs(paced(8, 0.200) - 0.100) < 1e-9, f"{paced(8, 0.200)}")
    one_slow = (0.005,) * 10 + (0.200,)
    check("one 200 ms frame among ten 5 ms ones does not drop the rate",
          abs(paced(0, 0, one_slow) - ceiling) < 1e-9, f"{paced(0, 0, one_slow)}")
    recovered = paced(8, 0.005, before=(0.200,) * 8)
    check("eight cheap frames after a sustained slowdown bring the ceiling back",
          abs(recovered - ceiling) < 1e-9, f"{recovered}")


def test_the_frame_pacer_paces_by_the_wire_backlog():
    print("\nthe text pane's pacer slows only for a wire that is really behind, "
          "and comes back at once")
    from chemchi.tui.pacer import FramePacer

    ceiling = 1.0 / FramePacer.CEILING_FPS
    cap = FramePacer.WIRE_MAX_S

    def paced(count, seconds, backlog):
        """A fresh pacer fed `count` frames, each preceded by `backlog`."""
        pacer = FramePacer()
        for _ in range(count):
            pacer.backlog(backlog)
            pacer.feed(seconds)
        return pacer

    one = FramePacer()
    one.backlog(3)
    one.feed(0.005)
    check("(a) one frame with backlog 3 waits longer than eight 5 ms builds alone",
          one.interval() > paced(8, 0.005, 0).interval(), f"{one.interval()}")

    depth = FramePacer()
    highest = 0.0
    for _ in range(20):
        depth.backlog(3)
        depth.feed(0.005)
        highest = max(highest, depth.interval())
    check("(b) twenty backlogged frames reach the 0.25 s cap and never exceed it",
          abs(depth.interval() - cap) < 1e-9 and highest <= cap,
          f"{depth.interval()} {highest}")

    drained = FramePacer()
    for _ in range(20):
        drained.backlog(3)
    frames = 0
    while abs(drained.interval() - ceiling) > 1e-9 and frames < 6:
        drained.backlog(0)
        frames += 1
    check("(c) from the cap, four drained frames bring back the ceiling",
          frames <= 4 and abs(drained.interval() - ceiling) < 1e-9,
          f"{frames} {drained.interval()}")

    in_flight = FramePacer()
    for _ in range(8):
        in_flight.backlog(1)
        in_flight.feed(0.005)
    check("(d) a queue one frame deep is the frame in flight: eight of them "
          "leave the ceiling alone", abs(in_flight.interval() - ceiling) < 1e-9,
          f"{in_flight.interval()}")

    marginal = FramePacer()
    for _ in range(10):
        marginal.backlog(3)
        marginal.backlog(0)
    check("(e) a wire behind every second frame (ten times) stays at the "
          "ceiling instead of ratcheting up",
          abs(marginal.interval() - ceiling) < 1e-9, f"{marginal.interval()}")

    idle = FramePacer()
    for _ in range(20):
        idle.backlog(3)
    idle.backlog(0, idle=FramePacer.IDLE_S)
    check("(f) the burst after an idle gap starts from the ceiling",
          abs(idle.interval() - ceiling) < 1e-9, f"{idle.interval()}")

    slow = paced(8, 0.200, 0)
    check("(g) eight 200 ms builds with a drained queue still answer 0.100 s",
          abs(slow.interval() - 0.100) < 1e-9, f"{slow.interval()}")

BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_vector_consolidation_preserves_caller_policies",
    "test_the_frame_pacer_answers_the_interval_plain_numbers_show",
    "test_the_frame_pacer_paces_by_the_wire_backlog",
    "test_text_draws_the_environment_as_thin_desaturated_bonds",
    "test_the_text_owner_map_picks_the_atom_it_drew",
    "test_front_to_back_and_atom_before_bond_occlusion",
    "test_front_to_back_eliminates_occluded_overwrites",
    "test_reuse_frame_parity_and_buffer_identity",
    "test_standalone_frames_are_independent",
    "test_active_rows_skips_blank_margins_and_updates_on_shrink_and_overlays",
    "test_bond_orders_draw_the_lines_the_reading_names",
    "test_bond_orders_come_from_the_core",
    "test_a_dot_aspect_keeps_a_rings_shape",
    "test_the_default_dot_aspect_draws_the_stage_four_frame",
    "test_no_atom_leaves_the_pane_at_any_dot_aspect",
    "test_picking_follows_the_dot_aspect",
    "test_a_glyph_outside_the_pane_is_not_written",
    "test_a_label_never_writes_over_a_picks_number",
    "test_vdw_draws_no_bond_sticks_in_text",
    "test_vdw_keeps_the_environment_in_text",
    "test_text_vdw_framing_agrees_with_picking",
    "test_text_see_through_ghosts_the_environment",
    "test_distance_labels_are_the_qm_qm_bond_lengths",
    "test_text_labels_are_the_visible_unpicked_qm_atoms_numbers",
    "test_a_pick_is_ringed_and_labelled_in_text",
    "test_a_pick_ring_leaves_the_owner_map_alone",
    "test_a_pick_ring_owns_the_cells_it_touches",
    "test_the_group_tints_an_environment_atoms_bonds",
    "test_the_group_tints_once_with_see_through",
    "test_the_text_palette_is_one_shared_contrast_rule",
    "test_a_click_picks_the_atom_under_it",
    "test_the_job_tree_rows",
    "test_a_row_names_its_path",
    "test_the_job_list_searches",
    "test_the_job_list_sorts",
    "test_the_job_list_ranks_substring_matches",
    "test_the_flat_list_shows_the_tail_of_a_long_label",
    "test_the_jobs_list_owns_the_list",
    "test_the_jobs_list_owns_the_status_facts",
    "test_the_jobs_list_owns_the_folder_facts",
    "test_the_jobs_list_stays_linear_in_the_job_count",
    "test_the_jobs_list_names_the_job_to_open_on",
    "test_the_edit_session_shows_a_job_and_a_point",
    "test_the_edit_session_owns_the_edit_state",
    "test_the_edit_session_walks_the_group",
    "test_the_edit_session_cycles_the_qm_region",
    "test_the_edit_session_previews_and_steps_an_edit",
    "test_the_edit_session_backs_out_in_order",
    "test_escape_removes_one_edit_at_a_time",
    "test_the_edit_session_says_what_w_would_write",
    "test_one_pending_edit_composites_like_the_single_edit",
    "test_the_edit_session_composes_several_edits",
    "test_setting_the_picks_or_group_discards_no_edits",
    "test_only_the_newest_edit_is_live_with_its_own_picks_and_group",
    "test_the_edit_prompts_measure_the_composite_and_the_geometry_before_the_live_edit",
    "test_write_target_names_every_edit_and_the_session_selection",
    "test_twenty_edits_have_no_cap_and_write_in_order",
    "test_a_status_reads_in_five_letters",
    "test_a_folder_row_counts_its_worst_kind",
    "test_every_marker_reaches_its_parser",
    "test_the_phase_is_read_from_the_last_banner",
    "test_irc_rows_are_parsed",
    "test_the_irc_path_is_built",
    "test_the_irc_is_summarised_and_flagged",
    "test_the_neb_is_parsed_and_built",
    "test_an_neb_ts_keeps_its_path_after_the_ts_optimisation",
    "test_status_names_the_outcome",
    "test_a_gstep_abort_reads_as_failed",
    "test_a_job_that_ends_during_its_refresh_is_not_stopped",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(),
                              FAILURES, SLOW_TESTS))
