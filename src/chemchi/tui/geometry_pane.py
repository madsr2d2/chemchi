"""The 3D molecule pane, input coalescer and direct-terminal frame writer."""
from __future__ import annotations

import asyncio
import math
import re
import struct
import sys
import time
from dataclasses import replace
from pathlib import Path

from rich.color import ColorType
from rich.style import Style
from textual.color import Color
from textual.events import Click
from textual.geometry import Region
from textual.widget import Widget

from ..core import bondorders, vibrations
from ..core.draft import (
    DraftError, default_draft_dir, finish_draft, keyword_line, load_written, write_draft,
)
from ..core.geometry import (
    REPRESENTATIONS, View, bonds, camera_basis,
    parse_atom_list, pick_atom, principal_axes,
    toggle_selection, view_along,
)
from ..core.job import Job
from ..core.report import describe_point, geometry_shown
from ..shared import geometry_text
from .editsession import PAIR_REFUSAL, EditSession, Outcome
from .modals import AtomPrompt, PendingEditsPanel, ValuePrompt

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
    afresh at each request -- the geometry pane ties its window to its frame
    pacer, so the window follows the rate the pane is drawing at.

    By default every request restarts the trailing timer a whole window from
    itself, so input arriving faster than the window fires on every second
    request at best. `steady=True` instead lets a pending trailing call stand
    and times it a window after the last call: a held key then fires once per
    window, and the trailing call still acts on the newest state. The geometry
    pane, which draws at up to its pacer's rate, takes it; the jobs list keeps
    the default."""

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
    ("plus", "more", "Zoom + / step +"),
    ("equals_sign", "more", "Zoom +"),
    ("minus", "less", "Zoom - / step -"),
    ("shift+left", "pan_left", "Pan -"),
    ("shift+right", "pan_right", "Pan +"),
    ("shift+up", "pan_up", "Pan up"),
    ("shift+down", "pan_down", "Pan down"),
    ("e", "edit_value", "Set value"),
    ("E", "list_edits", "List edits"),
    ("escape", "back_out", "Back out / clear"),
    ("w", "write_draft", "Write draft"),
    ("right_square_bracket", "grow_group", "Group +"),
    ("left_square_bracket", "shrink_group", "Group -"),
    ("M", "group_molecule", "Group molecule"),
    ("g", "group_picks", "Group picks"),
    ("G", "cycle_layer", "QM layer"),
    ("t", "move_group", "Move group"),
]
ZOOM_STEP = 1.2
ZOOM_MIN = 0.2
ZOOM_MAX = 5.0
PAN_STEP = 0.6  # angstrom, per keypress -- about half a bond length
ROCK_AMPLITUDE_DEG = 15.0
ROCK_PERIOD_S = 6.0


def edits_dropped_notice(count: int) -> str:
    """The one notice a change of geometry -- or a mode animation -- gives
    when it discards pending edits: today's wording for one, the count for
    several."""
    if count == 1:
        return ("draft discarded: the pane no longer shows the geometry it was "
                "made on")
    return (f"{count} edits discarded: the pane no longer shows the geometry "
            "they were made on")


def edit_removed_notice(remaining: int, newest_live: bool) -> str:
    """What escape says when it removes the newest pending edit: today's
    wording when the last one goes; otherwise how many remain, and, while the
    edit now newest is not live, how to make it steppable again."""
    if not remaining:
        return "draft discarded"
    notice = "1 edit remains" if remaining == 1 else f"{remaining} edits remain"
    if not newest_live:
        notice += ", re-pick to step the newest"
    return notice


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


def _fg_escape(style: Style) -> str:
    """The terminal escape that sets `style`'s foreground.

    A 256-colour style is written as `38;5;N`, a truecolour one as
    `38;2;R;G;B`; a style with no colour as the terminal's default."""
    colour = style.color
    if colour is None:
        return "\x1b[39m"
    if colour.type in (ColorType.EIGHT_BIT, ColorType.STANDARD) and colour.number is not None:
        return f"\x1b[38;5;{colour.number}m"
    triplet = colour.triplet
    if triplet is None:
        return "\x1b[39m"
    return f"\x1b[38;2;{triplet.red};{triplet.green};{triplet.blue}m"


def _bg_escape(rgb) -> str:
    """The terminal escape that sets the cell background to `rgb`.

    A direct span write sets only each run's foreground, and Textual ends its
    own frame on an SGR reset, so without this every cell of a span would
    land on the terminal's default background instead of the pane's."""
    return "\x1b[48;2;%d;%d;%dm" % tuple(rgb)


def _changed_spans(previous, rows) -> list[tuple[int, int, int]]:
    """One `(x, y, width)` span for each run of cells that differ between two
    frames' rows, and nothing where a row is unchanged.

    `rows` are `Frame.cells()`' lists of `(character, style)`. A run of
    adjacent changed cells is one span, which is one region for Textual and
    one write to the terminal; an unchanged pane gives no spans at all, so
    an idle frame sends nothing."""
    spans = []
    for y, (old, new) in enumerate(zip(previous, rows)):
        x = 0
        while x < len(new):
            if x < len(old) and old[x] == new[x]:
                x += 1
                continue
            start = x
            while x < len(new) and (x >= len(old) or old[x] != new[x]):
                x += 1
            spans.append((start, y, x - start))
    return spans


def _driver_backlog(driver) -> int:
    """How many frames are still queued in Textual's terminal writer.

    Textual writes each frame into a 30-deep writer queue; a `put` on a full
    queue blocks, and that blocks the UI thread. The depth is the only
    observable of a link that is behind, so the pacer reads it through this
    duck-typed callable -- no Textual import, no attribute that must exist.
    A headless or Windows driver, a thread with no queue, or a read that
    raises all answer 0: there is no backlog to pace.
    """
    try:
        return driver._writer_thread._queue.qsize()
    except Exception:
        return 0


class TextGeometry(Widget):
    """The molecule in braille and filled atoms (`geometry_text`): the
    geometry pane. Ordinary cells, so it draws anywhere -- tmux, screen,
    mosh, a plain ssh session -- and a 256-colour frame is about 12-27 KB,
    measured at 30 to 600 atoms.

    A terminal cell is not always exactly 2:1, so the pane reads its pixel
    size from `cell_pixels` and draws with the cell's dot width / dot height;
    with no answer, 1.0.

    The pane paces its own frames: `render` times its own build and
    feeds it to its `pacer`, and one animation tick, rescheduled from the
    pacer's answer, drives the rocking and the mode together. Both read their
    phase from elapsed time, so the rate never changes an animation's speed.
    Before each paced frame it also hands the pacer the terminal writer
    queue's depth, so a link that cannot carry the ceiling rate
    settles at the rate it can instead of filling the queue and stalling the
    UI thread; the depth comes through the replaceable `backlog_depth`
    callable, as the cell size comes through `cell_pixels`.

    A paced frame sends only the cells that changed since the last one: it
    builds the frame once, diffs its cells against the last
    painted picture, and writes one span per changed run to the terminal.
    An unchanged frame writes nothing. A repaint the cache cannot describe
    -- a new job, a resize, a theme -- still goes through Textual whole, and
    so does a paced frame while a pop-up or a widget on a higher layer is
    over the pane: the direct write is only used while the pane is the
    uncovered current screen.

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
    # The wire-backlog source: the driver, and the depth of its writer queue
    # (0 when there is no queue). Replaced on the instance by the tests.
    backlog_depth = staticmethod(_driver_backlog)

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
        # One pacer per pane, imported here so the app's other modules never
        # pay for it.
        from .pacer import FramePacer
        self.pacer = FramePacer()
        # The one animation tick: a pending one-shot timer while the rock or a
        # mode runs. `_rock_timer` and `_mode_timer` stay non-None while their
        # own animation runs (the keys, `escape` and the tests read them that
        # way), but both are driven by this one tick, so running both draws one
        # frame per interval rather than one per animation.
        self._anim_timer = None
        self._next_tick: float | None = None
        # The last frame's cells handed to Textual, `(width, height)` it was
        # built for, and the frame a paced paint built and is waiting for
        # Textual to render. A repaint the cache cannot describe --
        # a new job, a resize -- leaves `_rows` None until a full pass fills
        # it, so a stale cell cannot survive.
        self._rows: list | None = None
        self._frame_size: tuple[int, int] | None = None
        self._pending: tuple | None = None
        self._held_visual: tuple | None = None
        # Two-slot double buffer so `_pick_map`'s Frame stays untouched while
        # the next frame builds into the spare slot.
        self._frame_slots: list[geometry_text.Frame | None] = [None, None]
        self._frame_slot = 0
        # Whether the last paced or Textual pass found something painted over
        # the pane. Frames drawn while covered may never reach the
        # terminal, so the first frame after the cover repaints whole.
        self._cover_seen = False
        # When the previous paced frame was drawn, so `_pace` can tell the
        # pacer how long the pane has been idle -- long enough to forget the
        # wire's backlog, so the next burst starts at full speed.
        self._last_pace: float | None = None
        self._input = Coalescer(self, self.pacer.interval, self._on_change,
                                steady=True)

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
        if job is None or self.mode_index is not None or self.session.edits:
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

    def action_rotate_left(self) -> None:
        self.azim = (self.azim - ROTATE_STEP_DEG) % 360
        self._input.request()

    def action_rotate_right(self) -> None:
        self.azim = (self.azim + ROTATE_STEP_DEG) % 360
        self._input.request()

    def action_rotate_up(self) -> None:
        # No clamp, same as azim: elev just keeps turning past the pole
        # rather than stopping there -- a full tumble, not a fixed
        # "top/bottom" limit. `camera_basis` keeps it continuous through the
        # pole; it snapped the picture upside down there until 2026-10-01.
        self.elev = (self.elev + ROTATE_STEP_DEG) % 360
        self._input.request()

    def action_rotate_down(self) -> None:
        self.elev = (self.elev - ROTATE_STEP_DEG) % 360
        self._input.request()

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
        if self.session.edits:
            self.notify("w writes them, esc removes them", severity="error")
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
        if self.session.edits:
            self.notify("w writes them, esc removes them", severity="error")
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
        on is the resolver's answer, made on the first frame. Shared by the
        `i`/`n` cycle and `show_mode`, so a mode the agent names is labelled
        exactly as one reached by hand. A mode animation drops the pending
        edits with the notice a change of geometry gives, because it would
        draw over them; `i`/`n` refuse instead, so their cycle never
        reaches this with edits pending."""
        dropped = len(self.session.edits)
        if dropped:
            self.session.set_preview(None)
            self.notify(edits_dropped_notice(dropped), severity="warning")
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
        none, or the resolver refuses to draw it on these atoms.

        A mode drawn on another structure replaces `atoms` whole; the
        renderer keeps `job.state.orca.qm_atom_indices` for the host/guest split,
        which is the same global index set on either structure."""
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

    def action_cycle_layer(self) -> None:
        """`G`: toggle the group -- or the picks when there is no group --
        between the QM region and the environment of an ORCA multilayer job,
        as a pending layer change the pane draws and `w` writes.

        The mirror refusal is the application's; the session owns every other
        rule and every refusal's wording."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        self._after_session(self.session.cycle_qm())

    def _after_preview(self, outcome: Outcome) -> None:
        """The pane's side of an edit operation: a refusal or a
        warning becomes today's notification, and an edit that was made
        stops a running mode's animation -- which would otherwise draw over it
        -- then redraws and updates the detail pane."""
        if outcome.refusal is not None:
            self.notify(outcome.refusal, severity="error")
            return
        if outcome.warning is not None:
            self.notify(outcome.warning, severity="warning")
        if not outcome.changed:
            return
        self._stop_modes()
        self._input.request()
        self.app.update_detail()

    def action_edit_value(self) -> None:
        """`e`: type the value the picked distance, angle or dihedral should
        have; enter previews it."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        outcome = self.session.value_prompt()
        if outcome.refusal is not None:
            self.notify(outcome.refusal, severity="error")
            return
        facts = outcome.info
        distance = facts.kind == "distance"
        unit = "Å" if distance else "degrees"
        now_text = f"{facts.now:.3f} Å" if distance else f"{facts.now:.1f}°"
        start_text = f"{facts.start:.3f}" if distance else f"{facts.start:.1f}"
        label = (f"set {facts.kind} "
                 f"{'-'.join(str(i) for i in self.session.picks)} "
                 f"(now {now_text}) to, in {unit}; enter previews it, escape cancels")
        self.app.push_screen(
            ValuePrompt(label, start_text, title="set value"), self._value_entered)

    def _value_entered(self, value: str | None) -> None:
        if value is None:
            return
        try:
            target = float(value)
        except ValueError:
            self.notify(f"not a number: {value!r}", severity="error")
            return
        # The prompt is answered later, so the scan may have printed a new
        # cycle while it was open: the session previews on the geometry the
        # pane shows now, and refuses a pick that can no longer be
        # edited, saying why.
        self._after_preview(self.session.preview_value(target))

    def action_move_group(self) -> None:
        """`t`: type a distance and preview moving the whole group away from
        the picks."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        outcome = self.session.move_prompt()
        if outcome.refusal is not None:
            self.notify(outcome.refusal, severity="error")
            return
        label = (f"move the group of {len(self.session.group)} atoms away from "
                 f"the picked atoms by, in Å (negative moves it closer); enter "
                 f"previews it, escape cancels")
        self.app.push_screen(
            ValuePrompt(label, f"{outcome.info.start:.2f}", title="move group"),
            self._move_entered)

    def _move_entered(self, value: str | None) -> None:
        if value is None:
            return
        try:
            distance = float(value)
        except ValueError:
            self.notify(f"not a number: {value!r}", severity="error")
            return
        self._after_preview(self.session.preview_move(distance))

    def action_step_up(self) -> None:
        """`+`: open the live edit by one step."""
        self._step(1.0)

    def action_step_down(self) -> None:
        """`-`: close the live edit by one step."""
        self._step(-1.0)

    def action_more(self) -> None:
        """`+`/`=`: step the live edit, or zoom the camera in when the newest
        edit is not live."""
        if self.session.has_live_edit:
            self._step(1.0)
        else:
            self.action_zoom_in()

    def action_less(self) -> None:
        """`-`: step the live edit, or zoom the camera out when the newest
        edit is not live."""
        if self.session.has_live_edit:
            self._step(-1.0)
        else:
            self.action_zoom_out()

    def _step(self, sign: float) -> None:
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        self._after_preview(self.session.step(sign))

    def action_list_edits(self) -> None:
        """`E`: list the pending edits, oldest first, in a read-only pop-up;
        with none pending, say so and open nothing."""
        edits = tuple(self.session.edits)
        if not edits:
            self.notify("no pending edits: e or t makes a change first")
            return
        rows = []
        for edit in edits:
            moved = len(edit.result.moved)
            rows.append(edit.action if edit.group is not None else
                        f"{edit.action} · {moved} atom{'s' if moved != 1 else ''} moved")
        self.app.push_screen(PendingEditsPanel(rows))

    def action_back_out(self) -> None:
        """`escape`: back out one step, the way the person clicked in.

        The session owns the order between its own steps and says which one
        it took; the widget stops what animates at its place in that order.
        The newest pending edit goes first, one per press, and the picks stay:
        they were there before the edits and `escape` is undo, not clear. The
        session reports how many edits remain; the notice wording is ours.
        The pending QM-region change goes next, keeping the picks for
        the same reason. With no edit and no change, a mode animation or a
        rocking molecule stops -- both together, as `o` stops the rock -- and
        the picks still stay. With nothing animating either, the picks clear,
        then the group; with none of those, there is nothing to do."""
        outcome = self.session.back_out()
        if outcome.backed_out == "edit":
            facts = outcome.info
            self.notify(edit_removed_notice(facts.remaining, facts.newest_live))
        elif outcome.backed_out is None:
            if self.mode_index is not None or self._rock_timer is not None:
                self._stop_rock()
                self.clear_mode()
                return
            outcome = self.session.back_out(past_animation=True)
        self._after_session(outcome)

    def action_write_draft(self) -> None:
        """`w`: write the pending edits, or the pending QM-region change, as
        a new job directory.

        The prompt is pre-filled with the first free `<job>_edit<N>` beside
        the job; a path outside the TUI's root is refused, because the TUI
        could not show a draft it does not watch."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        plan = self.session.write_target()
        if plan.refusal is not None:
            self.notify(plan.refusal, severity="error")
            return
        if plan.info is None:
            self.notify("nothing to write: e, t or G makes a change first")
            return
        start = str(default_draft_dir(plan.info.job.state.path, self.app.root))
        self.app.push_screen(
            ValuePrompt("write the draft as a new job in this directory "
                        "(it must not exist); enter writes, escape cancels", start,
                        title="draft directory"),
            self._draft_path_entered)

    def _draft_path_entered(self, value: str | None) -> None:
        """The directory answer: refuse it here when it exists or lies
        outside the root, so the keywords are not asked for a draft that
        cannot be written."""
        if value is None:
            return
        plan = self.session.write_target()
        if plan.info is None:
            # The change was dropped while the prompt was open: nothing to
            # write.
            return
        job = plan.info.job
        path = Path(value.strip()).expanduser()
        if not path.is_absolute():
            path = self.app.root / path
        if not path.resolve().is_relative_to(Path(self.app.root).resolve()):
            self.notify(f"{path} is outside the TUI's root {self.app.root}: "
                        "write the draft inside it", severity="error")
            return
        if path.exists():
            # Refused at once; `write_draft` would refuse it again after
            # the keywords.
            self.notify(f"{path} exists: a draft never goes into an existing directory",
                        severity="error")
            return
        try:
            source = job.inp_path.read_text(errors="replace")
        except OSError:
            source = ""
        self.app.push_screen(
            ValuePrompt("keywords for the draft (the source's are filled in); "
                        "enter writes, escape cancels", keyword_line(source),
                        title="draft keywords"),
            lambda answer: self._draft_keywords_entered(path, answer))

    def _draft_keywords_entered(self, path: Path, value: str | None) -> None:
        """The keywords answer: None writes nothing and keeps the
        edits; an empty line is refused by `write_draft`; the draft lands
        in `path`, the directory the first prompt accepted. What is written
        -- the job, the atoms, the note and the QM atoms -- is the session's
        (`write_target`)."""
        if value is None:
            return
        plan = self.session.write_target()
        if plan.info is None:
            # The change was dropped while the prompt was open: nothing to
            # write.
            return
        facts = plan.info
        try:
            written = write_draft(facts.job, facts.atoms, path, facts.note,
                                  keywords=value, qm_atoms=facts.qm_atoms)
        except DraftError as error:
            # The edits are kept: a refused line or a bad input changes
            # nothing, and the person can answer `w` again.
            self.notify(str(error), severity="error")
            return
        # The same operation the commands use, with the plain loader and no
        # focus intent: the TUI shows the draft itself, so it never
        # writes a focus request.
        outcome = finish_draft(written,
                               lambda path: load_written(path, self.app.root), None)
        found = outcome.findings
        # One line for the result: the per-warning notices are
        # dropped because `chemchi check` lists them; the first error is
        # named, since it is what made the draft unusable.
        notice = (f"draft written: {outcome.job.label} · {len(found.errors)} error(s), "
                  f"{len(found.warnings)} warning(s)")
        if found.errors:
            notice += f" · {found.errors[0].message}"
        self.notify(notice, severity="error" if found.errors else "information")
        self._after_session(self.session.written())
        self.app.show_draft(written.input, facts.picked, group=facts.group)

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
        self._input.request()

    def action_zoom_out(self) -> None:
        self.zoom = max(ZOOM_MIN, self.zoom / ZOOM_STEP)
        self._input.request()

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
        self._input.request()

    def _schedule_tick(self, delay: float | None = None) -> None:
        """Wait until the next animation deadline, then draw the next frame.

        Uses the asyncio loop's lightweight `call_later` handle when a loop is
        running (avoiding per-frame Task creation and wakeup jitter), falling
        back to Textual's `set_timer` otherwise. A zero delay is floored at a
        millisecond so an overrun frame yields back to input handling before
        drawing again."""
        wait = self.pacer.interval() if delay is None else max(0.001, delay)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._anim_timer = self.set_timer(wait, self._anim_tick)
            return
        self._anim_timer = loop.call_later(wait, self._anim_tick)

    def _stop_tick(self) -> None:
        if self._anim_timer is not None:
            cancel = getattr(self._anim_timer, "cancel", None)
            if cancel is not None:
                cancel()
            else:
                self._anim_timer.stop()
            self._anim_timer = None
        self._next_tick = None

    def _anim_tick(self) -> None:
        """One frame for whichever animation runs."""
        self._anim_timer = None
        if self._rock_timer is None and self._mode_timer is None:
            self._next_tick = None
            return
        started = time.monotonic()
        now = started
        if self._rock_timer is not None:
            self._rock_offset = ROCK_AMPLITUDE_DEG * math.sin(
                2.0 * math.pi * (now - self._rock_t0) / ROCK_PERIOD_S)
        if self._mode_timer is not None:
            self._mode_s = vibrations.phase_sine(now - self._mode_t0)
        self._pace()
        self._paced_paint()
        # Phase-lock the next tick to the cadence so small timer or build
        # variations do not accumulate into uneven presentation intervals.
        interval = self.pacer.interval()
        finished = time.monotonic()
        if self._next_tick is None:
            self._next_tick = started + interval
        else:
            self._next_tick += interval
        if self._next_tick < finished + 0.001:
            self._next_tick = finished + 0.001
        self._schedule_tick(self._next_tick - finished)

    def action_toggle_rock(self) -> None:
        if self._rock_timer is not None:
            self._stop_rock()
            self._rock_redraw()
            return
        self._rock_t0 = time.monotonic()
        self._rock_timer = True
        if self._anim_timer is None:
            self._schedule_tick()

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
        if self._anim_timer is None:
            self._schedule_tick()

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

    def _rock_redraw(self) -> None:
        self._pace()
        self._paced_paint()

    def _pace(self) -> None:
        """Hand the pacer the wire's queue depth, and how long the pane has
        been idle, before a paced frame."""
        now = time.monotonic()
        idle = 0.0 if self._last_pace is None else now - self._last_pace
        self._last_pace = now
        self.pacer.backlog(self.backlog_depth(self.app._driver), idle)

    def _uncovered(self) -> bool:
        """Whether the pane's own cells are what the compositor paints there.

        A direct span write bypasses Textual's compositor, so it may be used
        only when the compositor would write the pane's cells anyway: the
        pane is on the app's current screen, and no widget composited above
        it -- a modal screen's dialog, a widget on a higher layer -- overlaps
        its region. `visible_widgets` is in painting order, highest first
        (the order `Screen.get_widget_at` reads), so a widget before the pane
        that overlaps it would be painted over the spans."""
        try:
            if self.app.screen is not self.screen:
                return False
            visible = self.screen._compositor.visible_widgets
            region, clip = visible[self]
            mine = region.intersection(clip)
            for widget, (other, other_clip) in visible.items():
                if widget is self:
                    return True
                if other.intersection(other_clip).overlaps(mine):
                    return False
            return True
        except Exception:
            # No screen, no compositor, or a compositor mid-update: Textual's
            # own repaint composites correctly, so anything unknown takes it.
            return False

    def _covered_now(self) -> bool:
        """Whether something covers the pane, remembering that it did.

        A frame drawn while a pop-up or a higher-layer widget covers the pane
        may never reach the terminal, so the diff's `_rows` no longer
        describes the screen: the first pass after the cover has gone drops
        it and repaints the pane whole."""
        if self._uncovered():
            if self._cover_seen:
                self._cover_seen = False
                self._invalidate()
                self.refresh()
            return False
        self._cover_seen = True
        self._invalidate()
        return True

    def _invalidate(self) -> None:
        """Drop the cached picture: the next pass paints the pane whole."""
        self._rows = None
        self._frame_size = None
        self._pending = None
        self._held_visual = None

    def _use_truecolour(self) -> bool:
        """True unless the active console explicitly advertises a non-truecolour
        system (`256`, `standard`, `windows`)."""
        try:
            system = getattr(self.app.console, "color_system", "truecolor")
        except Exception:
            return True
        return system in (None, "truecolor")

    def _draw_frame(self, size):
        """Build one frame and the cells `render` will draw for it.

        The atoms are bound once and the mode applied once, so the frame,
        the text and the pick map all describe the same picture."""
        atoms = self._atoms
        if not atoms or size.width <= 0 or size.height <= 0:
            self._pick_map = None
            return None, None, ""
        atoms = self._apply_mode(atoms, self.session.job)
        view = self.view()
        orders, _label = self._orders_for(self.session.job, self.session.point)
        # What the pacer sees is the frame's own build: the dots and the cells
        # they become. Textual's compositing and the terminal write are not
        # timed; the budget fraction leaves them their share.
        started = time.monotonic()
        next_slot = 1 - self._frame_slot
        spare = self._frame_slots[next_slot]
        if self._pick_map is not None and spare is self._pick_map[2]:
            next_slot = self._frame_slot
            spare = self._frame_slots[next_slot]
        frame = geometry_text.render_dots(
            atoms, size.width, size.height, view,
            self.session.qm_region(self.session.job), self._bonds_for(atoms),
            orders, dot_aspect=self._dot_aspect(), reuse=spare,
            truecolour=self._use_truecolour())
        if frame is not None:
            self._frame_slots[next_slot] = frame
            self._frame_slot = next_slot
            rows = frame.cells()
            # The pane hands Textual a renderable that is not a Text: a Text
            # would become Content, whose RGB colours turn every 256-colour
            # style back into truecolour.
            text = frame.renderable(rows)
            self.pacer.feed(time.monotonic() - started)
        else:
            rows, text = None, ""
        # The map keeps the atoms and view it describes, and the picks
        # and the group are left out of that view -- a pick's ring and the
        # group's tint are drawn over the dots, and neither changes a dot's
        # owner (`plot(owns=False)` for the ring, a colour-only mix for the
        # group).
        self._pick_map = None if frame is None or self.mode_index is not None else (
            atoms, replace(view, selected=(), group=frozenset()), frame)
        return frame, rows, text

    def _paced_paint(self) -> None:
        """Draw one paced frame, sending only the cells that changed since
        the last picture.

        The frame is built once, diffed against `_rows`, and one span per run
        of changed cells is written to the terminal. `render` is called once
        for the frame -- the pane's frame, and what the tests count -- and
        consumed from `_pending`, so Textual does not repaint the pane again
        on this pass. An unchanged frame sends nothing at all.

        The spans are written here rather than asked of `refresh(*spans)`
        because Textual 8.2's partial update chops a line only at widget
        boundaries: with the pane spanning the row, a one-cell region is
        written as the whole line from its start, and a scattered turn writes
        the pane several times over (measured: 86,260 bytes for a one-degree
        turn against 25,676 for the full frame). A whole repaint the cache
        cannot describe still goes through Textual."""
        size = self.content_size
        if size.width <= 0 or size.height <= 0:
            return
        if self._covered_now():
            # A direct write would draw over the cover, so the frame goes
            # through Textual's own repaint, which composites it under the
            # cover: the pane keeps turning where it shows, and repaints whole
            # once the cover is gone.
            self.refresh()
            return
        _frame, rows, text = self._draw_frame(size)
        if rows is None:
            return
        if self._rows is None or self._frame_size != (size.width, size.height):
            self._pending = (size, text, rows)
            self.refresh()
            return
        spans = _changed_spans(self._rows, rows)
        # The frame is rendered even when nothing changed: a paced tick is
        # still a frame to the pane's rate, and an unchanged one writes no
        # bytes at all.
        self._pending = (size, text, rows)
        self._hold_as_painted()
        if spans and not self._write_spans(rows, spans):
            # Textual's own repaint, not the changed spans: there is no
            # driver, or the pane stopped being uncovered between the checks.
            # Textual composites correctly either way, and a cover's close
            # leaves a whole repaint behind it.
            self._pending = (size, text, rows)
            self.refresh()

    def _hold_as_painted(self) -> None:
        """Consume the pending frame into `_rows` and mark Textual's caches
        stale without scheduling a repaint or rebuilding strips eagerly.

        The spans reach the terminal past Textual, so its render cache and
        per-line styles cache would otherwise keep an older frame; marking
        `_dirty_regions` after clearing `_layout_cache` and `_styles_cache`
        means a later compositor repaint (a screen refresh, another widget on
        the same rows updating, or a pop-up closing) lazily calls
        `_render_content` once on demand. `_held_visual` retains the already-
        built renderable so that lazy pass reuses it without re-running
        `render_dots` when the geometry and view have not changed."""
        pending = self._pending
        self.render()
        if pending is not None:
            size, text, _rows = pending
            self._held_visual = (size, self._atoms, self.mode_index,
                                 self._mode_s, self.view(), text)
        self._layout_cache.clear()
        self._styles_cache.clear()
        self._dirty_regions.add(Region(0, 0, self.size.width, self.size.height))

    def _write_spans(self, rows, spans) -> bool:
        """Write one span per changed run straight to the terminal.

        Each run is wrapped in DEC synchronized output (mode 2026) when the
        terminal supports it so multi-span updates present atomically without
        tearing, followed by the pane's background once, then a cursor move,
        the changed characters and one foreground escape per run of one
        colour; at most one more restores the cursor. The background is
        written because the full paint ends on a reset and a span's cells
        would otherwise land on the terminal's default background.

        Direct writing bypasses the compositor, so it happens only while the
        pane is the uncovered current screen (`_uncovered`). Returns False
        when there is no driver to write to or something is painted over the
        pane, so the caller can fall back to Textual's own repaint, which
        composites correctly and covers the pane whole when a pop-up goes."""
        driver = self.app._driver
        if driver is None or not self._uncovered():
            return False
        origin = self.content_region
        default = "\x1b[39m"
        sync = bool(getattr(self.app, "_sync_available", False))
        pieces = ["\x1b[?2026h"] if sync else []
        pieces.append(_bg_escape(tuple(self.background_colors[1].rgb)))
        # The terminal's foreground at the start of a write is whatever the
        # last write left, so the first cell always emits its own escape.
        colour = object()
        for x, y, width in spans:
            pieces.append(f"\x1b[{origin.y + y + 1};{origin.x + x + 1}H")
            for ch, style in rows[y][x:x + width]:
                if style != colour:
                    pieces.append(default if style is None else _fg_escape(style))
                    colour = style
                pieces.append(ch)
        cursor = self.app._previous_cursor_position or (0, 0)
        pieces.append(f"\x1b[{int(cursor[1]) + 1};{int(cursor[0]) + 1}H")
        if sync:
            pieces.append("\x1b[?2026l")
        driver.write("".join(pieces))
        return True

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
            # A new geometry is not a moved one: the diff's rows describe
            # the old picture, so drop them and paint the pane whole.
            self._invalidate()
            self.refresh()

    def _on_change(self) -> None:
        self._pace()
        self._paced_paint()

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

    def _paints_whole(self) -> bool:
        """Whether the pass Textual is in has marked the pane's whole content
        dirty, so nothing needs to be asked for twice."""
        whole = Region(0, 0, self.size.width, self.size.height)
        return any(region.contains_region(whole) for region in self._dirty_regions)

    def render(self):
        size = self.content_size
        if size.width <= 0 or size.height <= 0:
            self._pending = None
            self._invalidate()
            self._pick_map = None
            return ""
        if self._covered_now():
            # Textual is compositing a repaint of the pane under a cover. The
            # frame it gets is current, but it is not the terminal's own
            # picture of the pane, so the diff keeps nothing; the first pass
            # after the cover repaints the pane whole.
            _frame, _rows, text = self._draw_frame(size)
            return text
        if self._pending is not None and self._pending[0] == size:
            # The paced paint built this frame and asked for its changed
            # spans; Textual is rendering exactly that picture now.
            _size, text, rows = self._pending
            self._pending = None
            self._held_visual = None
            self._rows = rows
            self._frame_size = (size.width, size.height)
            return text
        if self._held_visual is not None:
            held_size, held_atoms, held_mode, held_s, held_view, held_text = self._held_visual
            self._held_visual = None
            if (held_size == size and held_atoms is self._atoms
                    and held_mode == self.mode_index and held_s == self._mode_s
                    and held_view == self.view()):
                return held_text
        # A repaint Textual asked for on its own -- a theme, a focus restyle,
        # a pop-up closing over the pane. Its dirty regions may be only part
        # of the pane, so anything the new frame changes outside them is
        # asked for again on the next pass; an unchanged pane asks for
        # nothing.
        _frame, rows, text = self._draw_frame(size)
        if rows is None:
            self._invalidate()
            return text
        previous, previous_size = self._rows, self._frame_size
        self._rows, self._frame_size = rows, (size.width, size.height)
        if (previous is not None and previous_size == (size.width, size.height)
                and not self._paints_whole()):
            spans = _changed_spans(previous, rows)
            if spans:
                self.refresh(*(Region(x, y, width, 1)
                               for x, y, width in spans))
        return text
