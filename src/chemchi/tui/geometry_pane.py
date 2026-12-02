"""The 3D molecule pane and input coalescer."""
from __future__ import annotations

import math
import re
import struct
import sys
import time
from dataclasses import replace

from textual.color import Color
from textual.events import Click
from textual.strip import Strip
from textual.widget import Widget

from ..core import bondorders, vibrations
from ..core.geometry import (
    REPRESENTATIONS, View, bonds, camera_basis,
    parse_atom_list, pick_atom, principal_axes,
    toggle_selection, view_along,
)
from ..core.job import Job
from ..core.report import describe_point, geometry_shown
from ..shared import geometry_text
from .editsession import PAIR_REFUSAL, EditSession, Outcome
from .modals import AtomPrompt

ROTATE_STEP_DEG = 5.0


class Coalescer:
    """Leading-edge-then-trailing debounce for repeated input.

    Acts on the first event immediately, then folds everything arriving within
    `delay` into a single trailing action. Holding an arrow key otherwise
    queued one full geometry render per key repeat, which over ssh arrives
    faster than it can drain; Textual's output queue is bounded, so a backlog
    there stalls the writer thread and with it the UI. `owner` is any Textual
    MessagePump (a widget or the app), whose set_timer keeps the trailing call
    on the main thread.

    `delay` is a number of seconds, or a callable answering one, which is read
    afresh at each request.

    By default every request restarts the trailing timer a whole window from
    itself, so input arriving faster than the window fires on every second
    request at best. `steady=True` instead lets a pending trailing call stand
    and times it a window after the last call: a held key then fires once per
    window, and the trailing call still acts on the newest state. The geometry
    pane takes it; the jobs list keeps the default."""

    def __init__(self, owner, delay, action, steady: bool = False) -> None:
        self._owner = owner
        self._delay = delay
        self._action = action
        self._steady = steady
        self._timer = None
        self._last_fired = 0.0

    def _window(self) -> float:
        return self._delay() if callable(self._delay) else self._delay

    def request(self) -> None:
        if self._steady and self._timer is not None:
            return
        self.cancel()
        delay = self._window()
        elapsed = time.monotonic() - self._last_fired
        if elapsed >= delay:
            self._fire()
        else:
            wait = delay - elapsed if self._steady else delay
            self._timer = self._owner.set_timer(wait, self._fire)

    def _fire(self) -> None:
        self._timer = None
        self._last_fired = time.monotonic()
        self._action()

    def cancel(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None


GEOMETRY_BINDINGS = [
    ("left", "rotate_left", "Rotate -"),
    ("right", "rotate_right", "Rotate +"),
    ("up", "rotate_up", "Tilt +"),
    ("down", "rotate_down", "Tilt -"),
    ("l", "toggle_labels", "Labels"),
    ("x", "toggle_see_through", "See-through"),
    ("i", "cycle_modes", "Modes"),
    ("n", "cycle_real_modes", "Real modes"),
    ("s", "select_atoms", "Select atoms"),
    ("v", "next_representation", "View"),
    ("h", "toggle_hydrogens", "Hydrogens"),
    ("p", "next_axis", "Principal"),
    ("o", "toggle_rock", "Rock"),
    ("0", "reset_view", "Reset"),
    ("plus", "zoom_in", "Zoom +"),
    ("equals_sign", "zoom_in", "Zoom +"),
    ("minus", "zoom_out", "Zoom -"),
    ("shift+left", "pan_left", "Pan -"),
    ("shift+right", "pan_right", "Pan +"),
    ("shift+up", "pan_up", "Pan up"),
    ("shift+down", "pan_down", "Pan down"),
    ("escape", "back_out", "Back out / clear"),
    ("right_square_bracket", "grow_group", "Group +"),
    ("left_square_bracket", "shrink_group", "Group -"),
    ("M", "group_molecule", "Group molecule"),
    ("g", "group_picks", "Group picks"),
]
ZOOM_STEP = 1.2
ZOOM_MIN = 0.2
ZOOM_MAX = 5.0
PAN_STEP = 0.6  # angstrom, per keypress -- about half a bond length
ROCK_AMPLITUDE_DEG = 15.0
ROCK_PERIOD_S = 6.0
ANIM_FPS = 15
ANIM_INTERVAL_S = 1.0 / ANIM_FPS


def is_multilayer(job: Job | None) -> bool:
    """A job is multilayer when its parsed output named QM atoms or its
    input carries a `%qmmm` block -- ORCA's QM/MM, QM/XTB, QM/QM2 and ONIOM
    all use `%qmmm`."""
    if job is None:
        return False
    return bool(job.state.orca.qm_atom_indices) or bool(getattr(job.input, "multilayer", False))


def _cell_pixels(fd: int) -> tuple[int, int] | None:
    """The pixel size of one terminal cell, from TIOCGWINSZ on `fd`, or None
    when the size cannot be read (no ioctl, no tty, or no pixel fields)."""
    try:
        import fcntl
        import termios
    except ImportError:
        return None
    try:
        rows, cols, x_px, y_px = struct.unpack(
            "HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
    except (OSError, ValueError):
        return None
    if not (rows and cols and x_px and y_px):
        return None
    width, height = x_px // cols, y_px // rows
    if width <= 0 or height <= 0:
        return None
    return width, height


def _pane_cell_pixels() -> tuple[int, int] | None:
    """The pixel size of one cell, from the terminal Textual writes to:
    TIOCGWINSZ on `sys.__stderr__`, the stream its Linux driver writes.
    None when there is no such stream, or it has no tty to ask."""
    stream = sys.__stderr__
    if stream is None or stream.closed:
        return None
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return None
    return _cell_pixels(fd)


class TextGeometry(Widget):
    """The molecule in braille and filled atoms (`geometry_text`): the
    geometry pane. Ordinary cells, so it draws anywhere -- tmux, screen,
    mosh, a plain ssh session.

    A terminal cell is not always exactly 2:1, so the pane reads its pixel
    size from `cell_pixels` and draws with the cell's dot width / dot height;
    with no answer, 1.0.

    One fixed-rate animation timer drives rocking and normal-mode vibration
    together through Textual's normal `refresh()`. Both read their phase from
    elapsed time, so frame rate never changes an animation's speed.

    The atoms are bound in `show_job`, which runs under the job's lock,
    rather than read in `render`, which Textual calls whenever it likes --
    iterating a job's history while the scan thread appends to it raises."""

    can_focus = True
    BINDINGS = GEOMETRY_BINDINGS
    # Which representations this pane can tell apart: VMD's three.
    SUPPORTED = REPRESENTATIONS
    # None means hydrogens are always shown; an integer means shown up to that
    # many atoms until the person says otherwise.
    HYDROGENS_BY_DEFAULT_UP_TO: int | None = None
    # The cell-size source: no argument, `(width, height)` in pixels or None.
    cell_pixels = staticmethod(_pane_cell_pixels)

    def __init__(self, *args, session: EditSession | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.elev = 20.0
        self.azim = -60.0
        self.show_distances = False
        # Atom labels: the atom's index number. Off shows the bare structure.
        self.show_labels = False
        self.representation = "cpk"
        self.see_through = False
        self.zoom = 1.0
        self.pan: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._hydrogens: bool | None = None
        # Added to `azim` by `view()` only, so turning rocking off returns to
        # where the person left the molecule.
        self._rock_offset = 0.0
        self._rock_timer = None
        self._rock_t0 = 0.0
        # The imaginary mode `i` is animating: ORCA's own mode index (None
        # when off) and the title mark. `_mode_s` is the phase, a sine of
        # the elapsed time. The resolver's answer for the geometry on screen
        # is `_mode_resolved`, made when the animation starts or the shown
        # geometry changes, never per frame.
        self.mode_index = None
        self._mode_resolved: tuple | None = None
        self.mode_label = ""
        self._mode_s = 0.0
        self._mode_t0 = 0.0
        self._mode_timer = None
        # Which principal axis `p` looks along next, and the job it belongs to
        # so a new selection restarts the cycle.
        self._axis_step = 0
        self._axis_job: Job | None = None
        # The edit session owns what the pane shows -- the job, the path point
        # and the atoms drawn -- and the edit state built on it: the
        # picks, the group and its undo, the pending QM-region change and the
        # pending edits. The widget asks the session what to do and keeps no
        # copy. A pane built without one makes its own.
        self.session = EditSession() if session is None else session
        # The last frame's pick map, `(atoms, view, Frame)`, or None: a click reads the atom drawn under it from it. It is set only
        # while no mode animates, because every animated frame displaces the
        # atoms the map describes.
        self._pick_map: tuple | None = None
        self._bond_cache: tuple[list, list] | None = None  # (atoms, bonds)
        # The bond orders last read, `(job, point, BondOrders | None, label)`,
        # cached per (job, point) beside `_bond_cache`.
        self._orders_cache: tuple | None = None
        self._atoms: list = []
        self._qm: set | None = None
        # The one animation timer while rocking or a normal mode runs.
        # `_rock_timer` and `_mode_timer` stay non-None while their own
        # animation runs, but both share this timer so running both draws
        # one frame per tick rather than one per animation.
        self._anim_timer = None
        self._settle_timer = None
        self._motion_burst = False
        self._last_render_s = 0.0
        # Two-slot double buffer so `_pick_map`'s Frame stays untouched while
        # the next frame builds into the spare slot.
        self._frame_slots: list[geometry_text.Frame | None] = [None, None]
        self._frame_slot = 0
        self._last_frame: geometry_text.Frame | None = None
        self._strips: list[Strip] = []
        self._direct_strips = False
        self._input = Coalescer(self, ANIM_INTERVAL_S, self.refresh,
                                steady=True)

    @property
    def is_animating(self) -> bool:
        """True while rocking, animating a mode, or inside a key-repeat burst."""
        return (self._rock_timer is not None or self._mode_timer is not None
                or self._motion_burst)

    def _apply_display_defaults(self, job: Job | None) -> None:
        """Every job opens in CPK; a multilayer job also opens with
        see-through on. The person's `v` and `x` last until the next job
        change."""
        self.representation = "cpk"
        self.see_through = is_multilayer(job)
        self.show_labels = False

    def view(self) -> View:
        """The shared view description every render call takes."""
        try:
            # The pane's background is the theme's surface, so the
            # renderer paints against it and picks its greys from it.
            background = Color.parse(self.app.theme_variables["surface"]).rgb
        except Exception:
            # No app or no surface yet: the historical dark grey.
            background = (30, 30, 30)
        pair = self.session.pair
        return View(
            elev=self.elev, azim=self.azim + self._rock_offset, zoom=self.zoom,
            pan=self.pan, representation=self.representation,
            show_labels=self.show_labels, show_distances=self.show_distances,
            show_hydrogens=self._show_hydrogens(), see_through=self.see_through,
            selected=self.session.picks, group=self.session.group, background=background,
            # The pair view numbers each atom in its own job; a single job
            # keeps the drawn index, which is its own number.
            atom_labels=None if pair is None else pair.label_map(),
        )

    def _show_hydrogens(self) -> bool:
        if self._hydrogens is not None:
            return self._hydrogens
        if self.HYDROGENS_BY_DEFAULT_UP_TO is None:
            return True
        return len(self._atoms) <= self.HYDROGENS_BY_DEFAULT_UP_TO

    def _bonds_for(self, atoms: list) -> list:
        """The bond list, cached by atom-list identity -- a geometry's bonds
        do not change as it is rotated.

        The cache holds the LIST, not `id(atoms)`. An id is an address, and
        CPython hands a freed list's address to the next list it makes, so a
        superseded geometry's id can come back on a new one and be served the
        old bonds -- out of range, if the new structure is smaller, which
        kills the render worker. Holding the list keeps its address taken.
        The tuple is read and replaced whole, so a reader never sees half of
        a new one."""
        cached = self._bond_cache
        if cached is None or cached[0] is not atoms:
            cached = (atoms, bonds(atoms))
            self._bond_cache = cached
        return cached[1]

    def _orders_for(self, job: Job | None, point=None):
        """The bond orders the pane draws for the shown geometry, and
        the label of the first printed geometry when it borrowed them.

        The orders belong to the point `geometry_shown` returns. When that
        point has none and the pane is following the job (no scrubbed point),
        the first printed geometry's block applies, as `connectivity` falls
        back, and the caller says so in the border title. A pending edit, a
        mode animation and a scrubbed point without a block draw none. The
        answer is cached per (job, point), so a rocking frame reads the wbo
        file once.

        The key holds the printed blocks themselves, not just the points: a
        running job prints a cycle's geometry before its Mayer block arrives,
        and the parser sets `bond_orders` on that same `GeometryPoint`, so
        the identity of `bond_orders` (None, then the dict) is what says the
        cache is stale. The first printed geometry's block can arrive later
        the same way."""
        if job is None or self.mode_index is not None:
            return None, None
        # The pane's point is one of the snapshot's, so the point it borrows
        # a geometry from is looked up in the snapshot too.
        data = self.session.data_for(job)
        _atoms, shown = geometry_shown(data, self.session.point)
        shown_block = None if shown is None else getattr(shown, "bond_orders", None)
        start = None
        if shown is not None and shown_block is None:
            start = next((candidate for candidate in data.state.points
                          if candidate.atoms is data.state.start_atoms), None)
        start_block = None if start is None else getattr(start, "bond_orders", None)
        cached = self._orders_cache
        if (cached is not None and cached[0] is job and cached[1] is shown
                and cached[2] is shown_block and cached[3] is start
                and cached[4] is start_block):
            direct, borrowed = cached[5], cached[6]
        else:
            direct = bondorders.for_point(job, shown) if shown is not None else None
            borrowed = None
            if direct is None and start is not None:
                borrowed = bondorders.for_point(job, start)
            self._orders_cache = (job, shown, shown_block, start, start_block,
                                  direct, borrowed)
        if direct is not None:
            return direct, None
        # The fallback applies only while the pane follows the job: a point
        # scrubbed to that has no block draws none, even when it is the same
        # point the fallback would have been read for.
        if self.session.point is None and borrowed is not None:
            return borrowed, describe_point(start) or "cycle 1"
        return None, None

    def _request_motion(self) -> None:
        """Request a redraw for camera motion; a rapid key-repeat burst renders
        in fast LOD and schedules one crisp settle frame after keys stop."""
        self._input.request()
        if self._input._timer is not None:
            self._motion_burst = True
            if self._settle_timer is not None:
                self._settle_timer.stop()
            self._settle_timer = self.set_timer(0.12, self._settle_motion)

    def _settle_motion(self) -> None:
        self._settle_timer = None
        if self._motion_burst:
            self._motion_burst = False
            self.refresh()

    def action_rotate_left(self) -> None:
        self.azim = (self.azim - ROTATE_STEP_DEG) % 360
        self._request_motion()

    def action_rotate_right(self) -> None:
        self.azim = (self.azim + ROTATE_STEP_DEG) % 360
        self._request_motion()

    def action_rotate_up(self) -> None:
        # No clamp, same as azim: elev just keeps turning past the pole
        # rather than stopping there -- a full tumble, not a fixed
        # "top/bottom" limit. `camera_basis` keeps it continuous through the
        # pole; it snapped the picture upside down there until 2026-10-01.
        self.elev = (self.elev + ROTATE_STEP_DEG) % 360
        self._request_motion()

    def action_rotate_down(self) -> None:
        self.elev = (self.elev - ROTATE_STEP_DEG) % 360
        self._request_motion()

    def action_toggle_labels(self) -> None:
        self.show_labels = not self.show_labels
        self._input.request()

    def action_toggle_see_through(self) -> None:
        self.see_through = not self.see_through
        self._input.request()
        # The pane title names the see-through state, so it has to be rebuilt
        # too.
        self.app.update_detail()

    def action_next_representation(self) -> None:
        options = self.SUPPORTED
        try:
            index = options.index(self.representation)
        except ValueError:
            index = -1
        self.representation = options[(index + 1) % len(options)]
        self._input.request()
        self.app.update_detail()

    def action_toggle_hydrogens(self) -> None:
        self._hydrogens = not self._show_hydrogens()
        self._input.request()

    def action_next_axis(self) -> None:
        """Look along the next principal axis: smallest variance first, so the
        molecule lies face-on, then the middle, then the largest, then wrap.

        Read off the atoms CURRENTLY shown -- the QM region when there is one,
        else every atom -- so `p` frames what the pane is actually drawing.
        A new job selection restarts the cycle."""
        atoms = self.session.atoms
        qm = self.session.qm_region(self.session.job)
        if self.session.job is not self._axis_job:
            self._axis_step = 0
            self._axis_job = self.session.job
        n = len(atoms)
        multilayer = qm is not None and 0 < len(qm) < n
        region = [(x, y, z) for i, (_el, x, y, z) in enumerate(atoms) if not multilayer or i in qm]
        if len(region) < 2:
            return
        axes = principal_axes(region)      # largest variance first
        axis = axes[(2 - self._axis_step % 3) % 3][0]  # 2, 1, 0, wrap
        self.elev, self.azim = view_along(axis)
        self.pan = (0.0, 0.0, 0.0)
        self._axis_step += 1
        self._input.request()
        self.app.update_detail()

    def action_reset_view(self) -> None:
        """Back to the opening view. Representation, labels and hydrogens
        are left as the person set them; only the camera and the helpers are
        reset."""
        self.elev, self.azim, self.zoom = 20.0, -60.0, 1.0
        self.pan = (0.0, 0.0, 0.0)
        self._stop_rock()
        self._axis_step = 0
        self._input.request()
        self.app.update_detail()

    def action_cycle_modes(self) -> None:
        """`i`: off -> the most negative imaginary mode -> ... -> off.

        A mode animation would draw over the pending edits, so it refuses
        while any are pending; with none the whole set comes from the
        job's own `NORMAL MODES` block, so a job with no Hessian (or one whose
        only Hessian printed no modes) shows nothing and says so rather than
        animating something else. The pair view is a laid-out snapshot, so it
        animates nothing."""
        if self.session.pair is not None:
            self.notify(PAIR_REFUSAL, severity="error")
            return
        modes = vibrations.imaginary_modes(self.session.job.state) if self.session.job is not None else []
        if not modes:
            if self.session.job is not None and self.session.job.state.frequencies is None:
                self.notify("this job computes no frequencies (no Freq or NumFreq step)")
            else:
                self.notify("no imaginary mode in this job")
            return
        self._cycle_through(modes, "")

    def action_cycle_real_modes(self) -> None:
        """`n`: off -> the lowest real mode -> ... -> the highest -> off.

        Like `i`, it refuses while edits are pending, and in the pair
        view. Real modes come from the FINAL Hessian only, lowest
        frequency first; a job whose Hessian printed no displacement patterns
        (or printed them mid-optimization) has none to show and says so."""
        if self.session.pair is not None:
            self.notify(PAIR_REFUSAL, severity="error")
            return
        modes = vibrations.real_modes(self.session.job.state) if self.session.job is not None else []
        if not modes:
            if self.session.job is not None and self.session.job.state.frequencies is None:
                self.notify("this job computes no frequencies (no Freq or NumFreq step)")
            else:
                self.notify("no real mode with a displacement pattern in this job")
            return
        self._cycle_through(modes, "real ")

    def _cycle_through(self, modes: list, kind: str) -> None:
        """Step `position` through `modes`, off after the last, naming the
        cycle in the label: `kind` is `""` for imaginary, `"real "` for real."""
        indices = [mode.index for mode in modes]
        if self.mode_index is None:
            position = 0
        else:
            position = indices.index(self.mode_index) + 1 if self.mode_index in indices else 0
        if position >= len(indices):
            self._stop_modes()
        else:
            self._start_mode_at(modes, kind, position)
        self._input.request()
        self.app.update_detail()

    def _start_mode_at(self, modes: list, kind: str, position: int) -> None:
        """Start the mode at `position` in `modes`: the animation and the
        title label naming its place in the cycle. The structure it is drawn
        on is the resolver's answer, made on the first frame."""
        indices = [mode.index for mode in modes]
        self.mode_index = indices[position]
        self._start_modes()
        self.mode_label = (f"mode {indices[position]} {modes[position].cm1:.1f} cm-1 "
                           f"({kind}{position + 1}/{len(indices)})")

    def show_mode(self, index: int) -> bool:
        """Animate the job's mode `index` (ORCA's own number), imaginary or
        real, if its frequency block holds one. False when there is no job or
        no such mode, so `chemchi focus --mode` can say which."""
        if self.session.job is None:
            return False
        state = self.session.job.state
        for kind, modes in (("", vibrations.imaginary_modes(state)),
                            ("real ", vibrations.real_modes(state))):
            indices = [mode.index for mode in modes]
            if index in indices:
                self._start_mode_at(modes, kind, indices.index(index))
                self._input.request()
                self.app.update_detail()
                return True
        return False

    def clear_mode(self) -> None:
        """Stop animating a mode, as the `i` and `n` cycles do after their
        last one."""
        self._stop_modes()
        self._input.request()
        self.app.update_detail()

    def _resolved_mode(self, atoms: list, job: Job, index: int):
        """The resolver's answer for the mode animating now on the geometry
        shown: the atoms it is drawn on, with the mode and the QM indices to
        draw it with, or a `ModeRefusal`.

        The answer is made once and held until the mode or the geometry on
        screen changes -- several animation frames a second must not each ask
        the resolver, which reads a file from disk to find the job's
        alternate structures. The job, the mode number and the atom list are
        held by identity, the way the pane compares a geometry, so a recycled
        `id` cannot pass for the geometry the answer was made for."""
        cached = self._mode_resolved
        if (cached is not None and cached[0] is job
                and cached[1] == index and cached[2] is atoms):
            return cached[3]
        answer = vibrations.resolve_mode(job, index, atoms)
        self._mode_resolved = (job, index, atoms, answer)
        return answer

    def _apply_mode(self, atoms: list, job: Job | None) -> list:
        """The atoms to draw: displaced along the current mode's own pattern
        at the current phase, or unchanged when there is no mode, the job has
        none, or the resolver refuses to draw it on these atoms."""
        # Read once: a paced frame is drawn beside the keys that change the
        # mode, and the answer is cached under it.
        index = self.mode_index
        if index is None or job is None:
            return atoms
        resolution = self._resolved_mode(atoms, job, index)
        if isinstance(resolution, vibrations.ModeRefusal):
            return atoms
        offs = vibrations.offsets(resolution.atoms, resolution.qm_atom_indices, resolution.mode)
        if offs is None:
            return atoms
        return vibrations.displaced(resolution.atoms, offs, self._mode_s)

    def _bond_base_atoms(self, atoms: list) -> list:
        """Undisplaced atoms whose bond graph applies to the current frame."""
        cached = self._mode_resolved
        if (self.mode_index is not None and cached is not None
                and not isinstance(cached[3], vibrations.ModeRefusal)):
            return cached[3].atoms
        return atoms

    def action_select_atoms(self) -> None:
        """`s`: type up to four atom numbers to ring and measure. In
        the pair view each number carries its molecule's letter, `a3 b5`, so
        each pick stays in the numbering of the job it belongs to."""
        pair = self.session.pair
        if pair is None:
            start = " ".join(str(i) for i in self.session.picks)
        else:
            start = " ".join(
                ("a" if index < pair.first_count else "b") + str(pair.owners[index][1])
                for index in self.session.picks)
        self.app.push_screen(AtomPrompt(start), self._atoms_entered)

    def _atoms_entered(self, value: str | None) -> None:
        # Escape dismisses with None: the person changed their mind, and the
        # selection stays as it was.
        if value is None:
            return
        if self.session.pair is not None:
            try:
                chosen = self._pair_picks(value)
            except ValueError as exc:
                self.notify(str(exc), severity="error")
                return
            self.set_selection(chosen)
            return
        n = len(self.session.atoms)
        try:
            chosen = parse_atom_list(value, n)
        except ValueError as exc:
            # A bad entry is refused and changes nothing.
            self.notify(str(exc), severity="error")
            return
        self.set_selection(chosen)

    def _pair_picks(self, text: str) -> tuple[int, ...]:
        """The drawn indices `s` names in the pair view: each token is
        a molecule letter and that job's own atom number, `a3 b5`; the
        letters are case-insensitive and today's spaces and commas separate
        them. A bare number, a third letter, a number outside the named
        job's atoms, a repeat and a fifth pick are ValueError, saying how."""
        pair = self.session.pair
        tokens = [token for token in re.split(r"[\s,]+", text.strip()) if token]
        if not tokens:
            return ()
        if len(tokens) > 4:
            raise ValueError("at most 4 atoms: 2 measure a distance, 3 an angle, "
                             "4 a dihedral")
        chosen = []
        for token in tokens:
            match = re.fullmatch(r"([A-Za-z])(\d+)", token)
            if match is None or match.group(1).lower() not in ("a", "b"):
                raise ValueError(f"name each atom with its molecule, a3 b5: {token!r}")
            letter = match.group(1).lower()
            number = int(match.group(2))
            side = 0 if letter == "a" else 1
            count = (pair.first_count if side == 0
                     else len(pair.atoms) - pair.first_count)
            if not 0 <= number < count:
                raise ValueError(f"{token} is out of range: {pair.labels[side]} has "
                                 f"{count} atoms (0-{count - 1})")
            index = number + (0 if side == 0 else pair.first_count)
            if index in chosen:
                raise ValueError("an atom is named twice")
            chosen.append(index)
        return tuple(chosen)

    def set_selection(self, atoms) -> None:
        """Show `atoms` as picked: ringed and labelled, and measured in the
        pane title. The edits stay; only the newest, made for other
        atoms, stops being live. The session changes; the pane redraws and its
        detail follows."""
        self.session.set_picks(atoms)
        self._input.request()
        self.app.update_detail()

    def set_group(self, atoms, keep_undo: bool = False) -> None:
        """Show `atoms` as the group: tinted by the renderer, never
        ringed. The session owns the rule -- every change empties the undo
        stack except those `[`/`]`/`M` make, and the edits stay with only the
        newest group move stopping live; the pane redraws."""
        self.session.set_group(atoms, keep_undo=keep_undo)
        self._input.request()
        self.app.update_detail()

    def _shown_bonds(self) -> list:
        """The bonds of the atoms drawn now, off the widget's own cache, for
        the session's walks: the session builds the graph from them."""
        return self._bonds_for(self.session.atoms)

    def _after_session(self, outcome: Outcome) -> None:
        """The pane's side of a session operation: say a refusal, and
        redraw with the detail update the widget does itself. The session
        never touches the screen."""
        if outcome.refusal is not None:
            self.notify(outcome.refusal, severity="error")
            return
        if outcome.changed:
            self._input.request()
            self.app.update_detail()

    def action_grow_group(self) -> None:
        """`]`: add one bond shell to the group, starting from the picks when
        it is empty."""
        self._after_session(self.session.grow(self._shown_bonds()))

    def action_group_molecule(self) -> None:
        """`M`: the whole molecule(s) the group -- or the picks, when the
        group is empty -- sit in."""
        self._after_session(self.session.molecule(self._shown_bonds()))

    def action_shrink_group(self) -> None:
        """`[`: undo the last `]`/`M`; with nothing to undo, take the group's
        outer layer off."""
        self._after_session(self.session.shrink(self._shown_bonds()))

    def action_group_picks(self) -> None:
        """`g`: move the picks into the group, or out when every one of them
        is already in it; either way the picks clear."""
        self._after_session(self.session.move_picks())

    def action_back_out(self) -> None:
        """`escape`: back out one step -- stop rocking/modes, then clear picks,
        then clear the group (or in pair view, clear picks then leave pair)."""
        outcome = self.session.back_out()
        if outcome.backed_out is None:
            if self.mode_index is not None or self._rock_timer is not None:
                self._stop_rock()
                self.clear_mode()
                return
            outcome = self.session.back_out(past_animation=True)
        self._after_session(outcome)

    def _pick_frame(self, width, height):
        """The dot frame a click is picked in: a cell is 2 dots across and 4
        down."""
        return (2 * width, 4 * height)

    def on_click(self, event: Click) -> None:
        """A click in the pane toggles the atom under it; one that lands
        on nothing does nothing.

        The pane decides from the owner map of the frame on screen:
        the atom drawn under the click, the front one where two rings
        overlap, or the atom a bond half touches. When the map is missing or
        does not describe the atoms and view on screen now -- a mode
        animates, the molecule rocks, a new frame is still rendering --
        today's nearest-centre `pick_atom` decides."""
        offset = event.get_content_offset(self)
        if offset is None:
            return
        width, height = self.content_size.width, self.content_size.height
        atoms = self.session.atoms
        atom = None
        pick_map = self._pick_map
        if (pick_map is not None and self.mode_index is None
                and pick_map[0] is atoms
                and pick_map[1] == replace(self.view(), selected=(), group=frozenset())):
            atom = self._pick_from_map(pick_map, (offset.x, offset.y), (width, height))
        if atom is None:
            atom = pick_atom(atoms, self.view(), self._pick_frame(width, height),
                             (width, height), (offset.x, offset.y),
                             dot_aspect=self._pick_aspect())
        if atom is None:
            return
        if event.ctrl:
            # Ctrl+click adjusts the group and leaves the picks alone.
            self.set_group(self.session.group ^ {atom})
            return
        self.set_selection(toggle_selection(self.session.picks, atom))

    def action_zoom_in(self) -> None:
        self.zoom = min(ZOOM_MAX, self.zoom * ZOOM_STEP)
        self._request_motion()

    def action_zoom_out(self) -> None:
        self.zoom = max(ZOOM_MIN, self.zoom / ZOOM_STEP)
        self._request_motion()

    def action_pan_left(self) -> None:
        self._pan_by(-PAN_STEP, 0.0)

    def action_pan_right(self) -> None:
        self._pan_by(PAN_STEP, 0.0)

    def action_pan_up(self) -> None:
        self._pan_by(0.0, PAN_STEP)

    def action_pan_down(self) -> None:
        self._pan_by(0.0, -PAN_STEP)

    def _pan_by(self, dx: float, dy: float) -> None:
        # `pan` shifts the camera TARGET, and the picture moves the opposite
        # way -- so to move the molecule in the arrow's direction the step has
        # to be SUBTRACTED. Adding it (the old form, on the old -right basis)
        # sent every pan key backwards.
        right, up = camera_basis(self.elev, self.azim)
        px, py, pz = self.pan
        self.pan = (
            px - right[0] * dx - up[0] * dy,
            py - right[1] * dx - up[1] * dy,
            pz - right[2] * dx - up[2] * dy,
        )
        self._request_motion()

    def _next_tick_delay(self) -> float:
        """Self-pacing delay: subtract recent render cost and back off when
        the terminal writer queue is backed up."""
        delay = max(0.005, ANIM_INTERVAL_S - self._last_render_s)
        try:
            writer = getattr(getattr(self.app, "_driver", None), "_writer_thread", None)
            queue = getattr(writer, "_queue", None)
            if queue is not None and queue.qsize() >= 2:
                delay = min(0.25, max(delay, ANIM_INTERVAL_S) * 2.0)
        except Exception:
            pass
        return delay

    def _start_tick(self) -> None:
        if self._anim_timer is None:
            self._anim_timer = self.set_timer(ANIM_INTERVAL_S, self._anim_tick)

    def _stop_tick(self) -> None:
        if self._anim_timer is not None:
            self._anim_timer.stop()
            self._anim_timer = None

    def _anim_tick(self) -> None:
        """One frame for whichever animation runs."""
        self._anim_timer = None
        if self._rock_timer is None and self._mode_timer is None:
            return
        now = time.monotonic()
        if self._rock_timer is not None:
            self._rock_offset = ROCK_AMPLITUDE_DEG * math.sin(
                2.0 * math.pi * (now - self._rock_t0) / ROCK_PERIOD_S)
        if self._mode_timer is not None:
            self._mode_s = vibrations.phase_sine(now - self._mode_t0)
        self.refresh()
        self._anim_timer = self.set_timer(self._next_tick_delay(), self._anim_tick)

    def action_toggle_rock(self) -> None:
        if self._rock_timer is not None:
            self._stop_rock()
            self.refresh()
            return
        self._rock_t0 = time.monotonic()
        self._rock_timer = True
        self._start_tick()

    def _stop_rock(self) -> None:
        self._rock_timer = None
        self._rock_offset = 0.0
        if self._mode_timer is None:
            self._stop_tick()

    def _start_modes(self) -> None:
        """Start the mode's phase. The tick already running for a rock, or
        for the previous mode in the cycle, carries the new mode too."""
        self._mode_t0 = time.monotonic()
        self._mode_s = 0.0
        self._mode_timer = True
        self._start_tick()

    def _stop_modes(self) -> None:
        self._mode_timer = None
        self.mode_index = None
        self._mode_resolved = None
        self.mode_label = ""
        self._mode_s = 0.0
        if self._rock_timer is None:
            self._stop_tick()

    def _dot_aspect(self) -> float:
        """The terminal cell's dot width / dot height: `(w / 2) /
        (h / 4)`, or 1.0 when the terminal gives no cell size."""
        cells = self.cell_pixels()
        if cells is None or cells[0] <= 0 or cells[1] <= 0:
            return 1.0
        return (cells[0] / 2) / (cells[1] / 4)

    def _pick_aspect(self) -> float:
        """A fallback pick follows the aspect the frame was drawn with."""
        return self._dot_aspect()

    def on_unmount(self) -> None:
        self._stop_modes()
        self._stop_rock()
        if self._settle_timer is not None:
            self._settle_timer.stop()
            self._settle_timer = None
        self._motion_burst = False

    def _use_truecolour(self) -> bool:
        """True unless the active console explicitly advertises a non-truecolour
        system (`256`, `standard`, `windows`)."""
        try:
            system = getattr(self.app.console, "color_system", "truecolor")
        except Exception:
            return True
        return system in (None, "truecolor")

    def show_job(self, job: Job | None, point=None, view: Job | None = None) -> None:
        """Show `job` at `point`, reading its geometry from `view`, the job's
        snapshot, when one is given."""
        if self.session.show(job, point, view).job_changed:
            # A new job opens in its type's display defaults. The session
            # has already cleared the picks, the group, its undo and a
            # pending QM-region change.
            self._hydrogens = None
            self._stop_modes()
            self._apply_display_defaults(job)
        atoms = self.session.atoms_for(job, point)
        qm = self.session.data_for(job).qm_region() if job is not None else None
        if atoms is not self._atoms or qm is not self._qm:
            self._atoms, self._qm = atoms, qm
            self.refresh()

    def _pick_from_map(self, stored: tuple, cell: tuple[int, int],
                       cells: tuple[int, int]) -> int | None:
        """The pane's own owner map, read from the dot buffer it drew.
        A map drawn for another pane size -- a resize the next frame has not
        painted yet -- does not describe the cells the click is in, so it
        decides nothing and the caller falls back."""
        frame = stored[2]
        if (frame.width, frame.height) != cells:
            return None
        return geometry_text.atom_at(frame, cell, cells)

    def render_line(self, y: int) -> Strip:
        """Build cached Textual `Strip`s directly from `Frame` without Rich's
        `Console.render_lines` / `split_and_crop_lines` pass."""
        if self._dirty_regions:
            self._dirty_regions.clear()
            self._direct_strips = True
            try:
                self.render()
            finally:
                self._direct_strips = False
            base = self.rich_style
            frame = self._last_frame
            width, height = self.content_size.width, self.content_size.height
            blank = Strip.blank(width, base)
            if frame is None or frame.active_rows is None or width <= 0 or height <= 0:
                self._strips = [blank] * max(0, height)
            else:
                r0, r1 = frame.active_rows
                self._strips = [
                    Strip(frame.row_segments(row, base), width)
                    if r0 <= row <= r1 else blank
                    for row in range(height)
                ]
        if 0 <= y < len(self._strips):
            return self._strips[y]
        return Strip.blank(self.content_size.width, self.rich_style)

    def render(self):
        size = self.content_size
        atoms = self._atoms
        if not atoms or size.width <= 0 or size.height <= 0:
            self._pick_map = None
            self._last_frame = None
            return ""
        started = time.monotonic()
        atoms = self._apply_mode(atoms, self.session.job)
        base_atoms = self._bond_base_atoms(atoms)
        view = self.view()
        orders, _label = self._orders_for(self.session.job, self.session.point)
        next_slot = 1 - self._frame_slot
        spare = self._frame_slots[next_slot]
        if self._pick_map is not None and spare is self._pick_map[2]:
            next_slot = self._frame_slot
            spare = self._frame_slots[next_slot]
        frame = geometry_text.render_dots(
            atoms, size.width, size.height, view,
            self.session.qm_region(self.session.job), self._bonds_for(base_atoms),
            orders, dot_aspect=self._dot_aspect(), reuse=spare,
            truecolour=self._use_truecolour(), fast=self.is_animating)
        self._last_frame = frame
        if frame is not None:
            self._frame_slots[next_slot] = frame
            self._frame_slot = next_slot
            # The pane hands Textual a renderable that is not a Text: a Text
            # would become Content, whose RGB colours turn every 256-colour
            # style back into truecolour.
            text = "" if self._direct_strips else frame.renderable(frame.cells())
        else:
            text = ""
        self._last_render_s = time.monotonic() - started
        # The map keeps the atoms and view it describes, and the picks
        # and the group are left out of that view -- a pick's ring and the
        # group's tint are drawn over the dots, and neither changes a dot's
        # owner (`plot(owns=False)` for the ring, a colour-only mix for the
        # group).
        self._pick_map = None if frame is None or self.mode_index is not None else (
            atoms, replace(view, selected=(), group=frozenset()), frame)
        return text
