from __future__ import annotations

import asyncio
import math
import os
import re
import shlex
import signal
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import constants as textual_constants
from textual import work
from textual.app import App, ComposeResult
from textual.color import Color
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.css.query import NoMatches
from textual.driver import Driver
from textual.events import Click, Key
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import DataTable, Input, OptionList, Static
from textual.widgets.data_table import CellDoesNotExist, ColumnKey, RowDoesNotExist
from textual.widgets.option_list import Option
from textual_plotext import PlotextPlot

from ..core import cache, paths, remote, selection, steer, vibrations
from ..core import edit as geometry_edit
from ..core.crestlog import crest_progress
from ..core.discovery import discover
from ..core.draft import (
    DraftError, default_draft_dir, finish_draft, keyword_line, load_written, write_draft,
)
from ..core.geometry import (
    REPRESENTATIONS, REPRESENTATION_NAMES, TEXT_REPRESENTATIONS, View, bonds, camera_basis,
    describe_measurement, measure, parse_atom_list, pick_atom, principal_axes,
    toggle_selection, view_along,
)
from ..core.job import Job
from ..core.liveness import lookup, make_probe
from ..core.orca_input import qm_atoms
from ..core.report import (
    FINISHED_WITH_FLAGS_STYLE, STATUS_STYLE, Line, build_report, describe_point,
    geometry_shown, render_summary_markup, summary_lines,
)
from ..core.status import QUIET_AFTER_S, TERMINAL, Status, may_still_run
from ..core.units import EH_TO_KJ_PER_MOL
from . import geometry_text, graphics_probe, herdr_graphics, jobtree, kitty, notify, settings
from .editsession import EditSession
from .jobslist import JobsList

# `geometry_render` (numpy, PIL -- the `images` extra) is imported
# inside the two pixel widgets' render paths, never here, so the TUI starts
# without it.

REFRESH_SECONDS = 3.0

# How often a remote root's mirror is brought up to date while the TUI runs
# (D7). `r` syncs at once; the periodic sync is started as a worker, so the
# screen never blocks on ssh.
REMOTE_SYNC_S = 15.0

# How often the tree is walked again for jobs submitted since launch, and
# finished jobs re-checked for a re-run. Discovery is ~0.03 s on a local tree,
# but on Lustre or NFS an rglob is metadata-heavy, which is why this is not
# every tick. `r` forces it.
REDISCOVER_SECONDS = 30.0

# How often a scan in progress pushes what it has so far to the table. The
# first scan reads every job.out end to end -- 667 MB and ~5 s on this tree --
# and the table used to be written once, at the end, so every row read
# "not run" until the last job was parsed. An idle scan finishes well inside
# this and still writes once.
PROGRESS_APPLY_S = 0.25

# How often the scan thread writes changed jobs to the state cache. It also
# writes on exit; this bounds what a killed TUI loses.
CACHE_SAVE_S = 60.0

READING = "reading…"
READING_STYLE = "dim italic"

# D5: the list has a name and a short status; the summary carries the rest.
STATUS_COL_WIDTH = 7

# What the jobs table spends on its own chrome: its round border, the cell
# padding DataTable draws on each side of every column, and the vertical
# scrollbar (Textual's default 2 cells). `_job_col_width` leaves the job
# column what remains of the side pane after them and the status column.
TABLE_BORDER_WIDTH = 2
TABLE_CELL_PADDING = 1
TABLE_SCROLLBAR_WIDTH = 2

SIDE_WIDTH_DEFAULT = 36
SIDE_WIDTH_MIN = 24
SIDE_WIDTH_MAX = 72
SIDE_WIDTH_STEP = 4
GEOMETRY_MIN_WIDTH = 40

ROTATE_STEP_DEG = 5.0

# D7: what `+`/`-` step the previewed value by, per selection size.
NUDGE_STEP = {2: 0.05, 3: 1.0, 4: 5.0}

# D4: what `+`/`-` step a live group-move preview by (angstrom).
GROUP_MOVE_STEP = 0.25

# Window over which repeated input is folded into one action. Long enough to
# swallow a held key's repeat rate, short enough that a single press still
# feels immediate -- which it is, because the first press of a burst is acted
# on at once (see Coalescer).
COALESCE_S = 0.12

# How often the TUI looks for an agent's `orcamon focus` request, and how long
# a request naming a job that is not parsed yet is kept while one rescan runs
# (D9): a focus is taken without confirmation, and `b` returns the person to
# where they were before the agent's last one.
FOCUS_CHECK_S = 0.5
FOCUS_WAIT_S = 10.0

# Linear size of the herdr backend's interim preview frame, as a fraction of
# the pane. At a typical pane this is ~330x315 and ~10 KB of palette PNG.
PREVIEW_SCALE = 0.35


class Coalescer:
    """Leading-edge-then-trailing debounce for repeated input.

    Acts on the first event immediately, then folds everything arriving within
    `delay` into a single trailing action. Holding an arrow key otherwise
    queued one full geometry render -- and one image transmission -- per key
    repeat, which over ssh arrives faster than it can drain; Textual's output
    queue is bounded, so a backlog there stalls the writer thread and with it
    the UI. `owner` is any Textual MessagePump (a widget or the app), whose
    set_timer keeps the trailing call on the main thread."""

    def __init__(self, owner, delay: float, action) -> None:
        self._owner = owner
        self._delay = delay
        self._action = action
        self._timer = None
        self._last_fired = 0.0

    def request(self) -> None:
        self.cancel()
        if time.monotonic() - self._last_fired >= self._delay:
            self._fire()
        else:
            self._timer = self._owner.set_timer(self._delay, self._fire)

    def _fire(self) -> None:
        self._timer = None
        self._last_fired = time.monotonic()
        self._action()

    def cancel(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None


# One braille sub-dot per point: a whole-cell marker quantises a 16-row chart
# to about a tenth of its range per row, and near-equal energies merge.
POINT_MARKER = "braille"
# The modes whose points are a path -- an IRC, an NEB, a finished CREST
# ensemble, a running CREST search or an ORCA-DOCKER pose set -- rather than
# the job's own cycle history. Module-level so every method of
# `ConvergencePlot` can branch on it by name.
PATH_MODES = ("irc", "neb", "ensemble", "docker", "live")


class ConvergencePlot(PlotextPlot):
    """Energy per geometry -- one dot each -- or, for a job with only one
    geometry, its SCF iterations.

    Energies are drawn as dE in kJ/mol from the first point plotted: absolute
    energies differ in the fifth significant figure, which a terminal axis
    cannot label. A relaxed scan is drawn as its PROFILE by default, one dot
    per scan step (the step's latest geometry, against the scanned
    coordinate's value for a one-parameter scan); `a` switches to every cycle
    of every step.

    For a multi-geometry job, left/right when this widget is focused scrubs a
    ring through the plotted points and the geometry pane follows it via
    `MonitorApp.update_detail`, which reads `selected_point()`. The ring moves
    to the point immediately left or right on the chart, ordered by the plotted
    x, so the arrows follow the graph even when the scanned coordinate falls;
    `end` resumes following the newest point."""

    can_focus = True
    BINDINGS = [
        ("left", "select_prev", "Prev geom"),
        ("right", "select_next", "Next geom"),
        ("end", "select_latest", "Latest"),
        ("a", "toggle_all_cycles", "All cycles"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._job: Job | None = None
        self._points: list = []
        # The plotted x of each point, aligned with `_points`, for the arrow order.
        self._xs: list = []
        # The path view when the job is an IRC, NEB or CREST ensemble,
        # otherwise None, and the mode `_series` chose -- the selection rules
        # below branch on both.
        self._mode: str | None = None
        self._view = None
        self.selected_index: int | None = None
        # The selected GeometryPoint itself, so a selection survives the
        # bounded history shifting underneath it -- an index would silently
        # slide onto a different geometry once the deque is full.
        self._selected = None
        # True until the user deliberately scrubs backward: keeps the ring
        # (and the geometry pane) tracking the newest point as a running
        # optimization writes more cycles, rather than freezing wherever it
        # happened to be the first time a multi-point series appeared.
        self._following_latest = True
        self.all_cycles = False
        self._signature: tuple | None = ()

    def _series(self, job) -> tuple[str, list]:
        """Which points to plot, and in what mode. A reaction path -- an IRC
        or an NEB -- is drawn as its own points: its dots are the path, not
        the job's SCF iterations or optimization cycles. A running CREST
        search is drawn live: its conformers so far once it has any, its
        progress while it has none (ADR 0008)."""
        live = paths.live_path(job)
        if live is not None:
            self._view = live
            return "live", live.points
        view = paths.reaction_path(job)
        self._view = view
        if view is not None:
            return view.kind, view.points
        state = job.state
        if state.scan_points and not self.all_cycles:
            return "scan", [p for _, p in sorted(state.scan_points.items()) if p.energy is not None]
        points = [p for p in state.points if p.energy is not None]
        if len(points) > 1 or state.cycle > 0:
            return ("all" if state.scan_points else "opt"), points
        return "scf", []

    def _signature_of(self, job) -> tuple | None:
        if job is None:
            return None
        state = job.state
        last = state.points[-1] if state.points else None
        return (
            self.all_cycles,
            len(state.points),
            len(state.scan_points),
            id(last),
            None if last is None else last.energy,
            len(state.scf_iterations),
            self.selected_index,
            # A running CREST search's progress sits in the title before it
            # has any point to plot, so a new stage, iteration or MTD count
            # must move the signature (ADR 0008).
            getattr(state, "stage", None),
            getattr(state, "iteration", None),
            getattr(state, "mtd_done", None),
            # The path view is rebuilt when the path grows; its identity moves
            # with it, so a new point replots the chart and its ring. A running
            # CREST search's live view is rebuilt when CREST rewrites its
            # conformer file, which is exactly when the list grew.
            id(paths.reaction_path(job)),
            id(paths.live_path(job)),
        )

    def show_job(self, job: Job | None) -> None:
        is_new_selection = job is not self._job
        # Rebuilding tears down and replots the whole plotext figure and then
        # refreshes the widget -- a repaint of the chart pane. On a tick where
        # no new point arrived and the ring has not moved there is nothing to
        # redraw, and this ran unconditionally every 3 seconds.
        if not is_new_selection and self._signature_of(job) == self._signature:
            return
        self._job = job
        self.plt.clear_data()
        self.plt.clear_figure()
        if is_new_selection:
            self._following_latest = True
            self._selected = None
        if job is None:
            self._points = []
            self._xs = []
            self.selected_index = None
            self._signature = self._signature_of(job)
            self.refresh()
            return

        state = job.state
        mode, points = self._series(job)
        self._mode = mode
        self._points = points
        self._xs = []
        if mode == "scf":
            self.selected_index = None
            if state.scf_iterations:
                xs = [i for i, _ in state.scf_iterations]
                ys = [e for _, e in state.scf_iterations]
                self.plt.title("SCF: energy per iteration")
                self.plt.xlabel("iteration")
                self.plt.ylabel("E (Eh)")
                self.plt.scatter(xs, ys, marker=POINT_MARKER)
            else:
                self.plt.title("no energies yet")
        else:
            if mode in PATH_MODES:
                xs = [p.index for p in points]
                ys = [p.de_kj_mol for p in points]
                if mode == "irc":
                    self.plt.title(f"IRC: {len(points)} points, dE from the TS")
                    self.plt.xlabel("point (backward < 0, TS 0, forward > 0)")
                elif mode == "neb":
                    self.plt.title(f"NEB: {len(points)} images, dE from image 0")
                    self.plt.xlabel("image")
                elif mode == "docker":
                    self.plt.title(f"ORCA-DOCKER: {len(points)} poses, dE from the lowest")
                    self.plt.xlabel("structure (ORCA's number)")
                elif mode == "live":
                    if points:
                        # CREST has written conformers: the chart plots them
                        # like any finished ensemble, but the title is the
                        # spec's fixed provisional wording (ADR 0008).
                        self.plt.title(f"CREST ensemble so far: {len(points)} conformers "
                                       "(running — not a result)")
                        self.plt.xlabel("conformer")
                    else:
                        # Nothing written yet: the chart has nothing to plot,
                        # so the title carries the search's progress, and says
                        # it is provisional.
                        progress = crest_progress(state)
                        self.plt.title(f"CREST search (running): {progress} · provisional"
                                       if progress else "CREST search (running) · provisional")
                else:
                    self.plt.title(f"CREST ensemble: {len(points)} conformers, "
                                   "dE from the lowest")
                    self.plt.xlabel("conformer")
            else:
                ref = points[0].energy if points else 0.0
                ys = [(p.energy - ref) * EH_TO_KJ_PER_MOL for p in points]
                if mode == "scan":
                    if state.scan_values and all(p.scan_step in state.scan_values for p in points):
                        xs = [state.scan_values[p.scan_step] for p in points]
                        self.plt.xlabel(state.scan_label or "scanned coordinate")
                    else:
                        xs = [p.scan_step for p in points]
                        self.plt.xlabel("scan step")
                    total = f"/{state.scan_total}" if state.scan_total else ""
                    self.plt.title(f"relaxed scan: {len(points)}{total} steps  [a: all cycles]")
                elif mode == "all":
                    xs = list(range(1, len(points) + 1))
                    self.plt.xlabel("geometry")
                    self.plt.title(f"all cycles of {len(state.scan_points)} scan steps  [a: profile]")
                else:
                    xs = [p.cycle for p in points]
                    self.plt.xlabel("cycle")
                    self.plt.title("optimization: energy per cycle")
            self._xs = xs
            self.plt.ylabel("dE (kJ/mol)")
            if points:
                self.plt.scatter(xs, ys, marker=POINT_MARKER)
            self._place_selection()
            if self.selected_index is not None and len(points) > 1:
                i = self.selected_index
                # A cell marker (`○`) sat up to half a cell off its dot: a cell
                # holds 2x4 braille dots. Mark the point in the chart's own
                # resolution instead (D4): the dot itself in the palette's
                # readable red (D1), drawn after the series so it is on top.
                self.plt.scatter(
                    [xs[i]], [ys[i]], marker=POINT_MARKER,
                    color=Color.parse(theme_palette(self.app)["red"]).rgb,
                )
        self._signature = self._signature_of(job)
        self.refresh()

    def _place_selection(self) -> None:
        if not self._points:
            self.selected_index = None
            return
        if self._mode in PATH_MODES and self._view is not None:
            if not self._following_latest and self._selected is not None:
                # A path's points are rebuilt when the path grows, so the old
                # selection is re-found by index, never by identity.
                for i, p in enumerate(self._points):
                    if p.index == self._selected.index:
                        self.selected_index = i
                        self._selected = p
                        return
            # Following, or the point is not on the rebuilt path any more:
            # the focus is where the pane goes.
            self.selected_index = self._view.focus
            self._selected = self._points[self.selected_index]
            return
        if not self._following_latest and self._selected is not None:
            for i, p in enumerate(self._points):
                if p is self._selected:
                    self.selected_index = i
                    return
        # Following, or the selected point fell out of the history.
        self.selected_index = len(self._points) - 1
        self._selected = self._points[-1]

    def selected_point(self):
        """The scrubbed-to point, or None while following the newest geometry
        -- which may be one whose energy has not been printed yet, and so has
        no dot to put a ring on. A path point is returned while following too:
        its focus IS a point, and the pane draws it rather than the job's
        printed geometry."""
        if self._mode in PATH_MODES:
            if self.selected_index is None:
                return None
            return self._points[self.selected_index]
        if self._following_latest or self.selected_index is None:
            return None
        return self._points[self.selected_index]

    @property
    def following(self) -> bool:
        """Whether the chart is tracking the newest point, rather than one
        the person scrubbed back to -- what `orcamon view` reports."""
        return self._following_latest

    def _select(self, index: int) -> None:
        self.selected_index = index
        self._selected = self._points[index]
        if self._mode in PATH_MODES:
            # A person who scrubbed stays where they scrubbed, even at the
            # last point of the path: `end` is how following resumes.
            self._following_latest = False
        else:
            self._following_latest = index == len(self._points) - 1
        self.app.update_detail()

    def select_point(self, point=None, step=None, cycle=None) -> bool:
        """Scrub to the point `orcamon focus` names, by the job's own
        numbering: an IRC/NEB point index, a scan step or an optimization
        cycle. False when this job's chart holds no such point, so the caller
        can say so and leave the newest showing (D1)."""
        for i, p in enumerate(self._points):
            if (
                (point is not None and self._mode in PATH_MODES and p.index == point)
                or (step is not None and self._mode == "scan" and p.scan_step == step)
                or (cycle is not None and self._mode == "opt" and p.cycle == cycle)
            ):
                self._following_latest = False
                self._select(i)
                return True
        return False

    def _visual_order(self) -> list:
        """The points left to right on the chart, by the x each is plotted at
        (series order breaks a tie), so the arrows follow the picture."""
        return sorted(range(len(self._points)), key=lambda i: (self._xs[i], i))

    def _step_visually(self, delta: int) -> None:
        if self.selected_index is None or len(self._points) <= 1:
            return
        order = self._visual_order()
        position = order.index(self.selected_index)
        target = position + delta
        if 0 <= target < len(order):
            self._select(order[target])

    def action_select_prev(self) -> None:
        self._step_visually(-1)

    def action_select_next(self) -> None:
        self._step_visually(1)

    def action_select_latest(self) -> None:
        if self._mode in PATH_MODES:
            self._following_latest = True
            # Re-place the focus HERE: `update_detail` -> `show_job`
            # early-returns while the signature is unchanged, and
            # `_following_latest` is not part of it.
            self._place_selection()
            self.app.update_detail()
            return
        if self._points:
            self._select(len(self._points) - 1)

    def action_toggle_all_cycles(self) -> None:
        if self._job is None or not self._job.state.scan_points:
            return
        self.all_cycles = not self.all_cycles
        self._following_latest = True
        self.app.update_detail()


GEOMETRY_BINDINGS = [
    ("left", "rotate_left", "Rotate -"),
    ("right", "rotate_right", "Rotate +"),
    ("up", "rotate_up", "Tilt +"),
    ("down", "rotate_down", "Tilt -"),
    ("l", "toggle_labels", "Labels"),
    ("f", "toggle_fog", "Fog"),
    ("x", "toggle_see_through", "See-through"),
    ("i", "cycle_modes", "Modes"),
    ("I", "cycle_real_modes", "Real modes"),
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
    ("escape", "back_out", "Discard / clear"),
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


@dataclass
class DraftEdit:
    """One previewed edit of the pane's own geometry (D7).

    `base` is the atom list the result was computed from, held by identity so
    the preview is dropped the moment the pane stops showing it. `w` is what
    writes `result.atoms`; nothing is written before then. `result` is an
    `EditResult` for a value edit and a `GroupMove` for a group move; `group`
    names the moved atoms of a group move and is None for a value edit (D4).
    """

    job: Job
    base: list
    picked: tuple
    target: float
    result: geometry_edit.EditResult | geometry_edit.GroupMove
    action: str
    where: str
    group: frozenset | None = None


def popup(title: str, keys: str) -> Vertical:
    """The one frame every pop-up shares (D2): a centred `#popup` Vertical
    with the shared border, titled `title` and subtitled with the keys that
    close it."""
    box = Vertical(id="popup")
    box.border_title = title
    box.border_subtitle = keys
    return box


class OverlayScreen(ModalScreen):
    """A prompt drawn over the app, with the pixel image hidden while it is
    open (D6).

    herdr and kitty draw the molecule in a layer above Textual's cells, so a
    prompt left the person unable to see what they type. Every pop-up derives
    from this and the app counts them, because a prompt's dismiss callback
    still runs while its screen is mounted (Textual's `Screen.dismiss`), and a
    callback that opens the next prompt must not uncover the pane in between.

    Every pop-up's content sits in the one frame `popup()` builds (D2), so
    the base class styles it once here. Textual dispatches `on_mount` and
    `on_unmount` along the MRO, so a subclass that defines one must NOT call
    the base's itself (that ran the cover count twice)."""

    DEFAULT_CSS = """
    OverlayScreen {
        align: center middle;
    }
    OverlayScreen #popup {
        width: 96;
        height: 24;
        max-width: 100%;
        max-height: 100%;
        border: round $accent;
        border-title-color: $accent;
        border-title-style: bold;
        padding: 0 1;
    }
    """

    def on_mount(self) -> None:
        self.app.cover_graphics(True)

    def on_unmount(self) -> None:
        self.app.cover_graphics(False)


class AtomPrompt(OverlayScreen):
    """`s` in the geometry pane: up to four atom numbers."""

    def __init__(self, value: str) -> None:
        super().__init__()
        self._value = value

    def compose(self) -> ComposeResult:
        with popup("pick atoms", "⏎ pick · esc cancel"):
            yield Static(
                "atom numbers as the labels show them: 2 give a distance, "
                "3 an angle, 4 a dihedral; empty clears"
            )
            yield Input(value=self._value, id="atoms")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def key_escape(self) -> None:
        self.dismiss(None)


class ValuePrompt(OverlayScreen):
    """`e`, `t` and `w`: one value typed into a box, dismissed with the text
    on enter and None on escape (D7). `title` names the box in the shared
    frame (D2)."""

    def __init__(self, label: str, value: str, title: str = "value") -> None:
        super().__init__()
        self._label = label
        self._value = value
        self._title = title

    def compose(self) -> ComposeResult:
        with popup(self._title, "⏎ ok · esc cancel"):
            yield Static(self._label)
            yield Input(value=self._value, id="value")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def key_escape(self, event: Key) -> None:
        # Stop the key, or it bubbles on to the geometry's `escape` binding:
        # `back_out` would discard the preview this prompt is deciding about
        # (D7).
        event.stop()
        self.dismiss(None)


class DeletePrompt(OverlayScreen):
    """`d`: confirm removing one row's target -- a file, or a folder with
    everything under it (delete).

    A normal target offers confirm: `⏎` deletes, `esc` cancels. A job that may
    still be running offers no confirm (`confirm` False): the popup only warns,
    its border reads `esc close`, and `⏎` does nothing. Either way the message
    names what the confirmation is about."""

    BINDINGS = [("enter", "confirm", "Delete"), ("escape", "cancel", "Cancel")]

    def __init__(self, message: str, confirm: bool = True) -> None:
        super().__init__()
        self._message = message
        self._confirm = confirm

    def compose(self) -> ComposeResult:
        keys = "⏎ delete · esc cancel" if self._confirm else "esc close"
        with popup("delete", keys):
            yield Static(self._message)

    def action_confirm(self) -> None:
        if self._confirm:
            self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


def is_multilayer(job: Job | None) -> bool:
    """D5: a job is multilayer when its parsed output named QM atoms or its
    input carries a `%qmmm` block -- ORCA's QM/MM, QM/XTB, QM/QM2 and ONIOM
    all use `%qmmm`."""
    if job is None:
        return False
    return bool(job.state.qm_atom_indices) or bool(getattr(job.input, "multilayer", False))


class RotatableGeometryImage(Widget):
    """Shared elev/azim state, key bindings, and stale-completion guarding
    for both geometry-image backends.

    @work(thread=True, exclusive=True) only stops a push that has not yet
    STARTED; a push already running in its own thread completes regardless,
    so two pushes (a rotation and the 3s periodic refresh, or two rotations
    in quick succession) can run concurrently and finish in either order --
    an older, slower one finishing after a newer one visibly reverts the
    display to a stale angle. `_next_seq`/`_is_stale`, checked immediately
    before the actual write and while holding `_write_lock` (so the check
    and the write are one atomic step relative to any other push for this
    widget), fix that without needing true thread cancellation."""

    can_focus = True
    BINDINGS = GEOMETRY_BINDINGS
    # Which representations this backend can tell apart -- text has no shading
    # or occlusion, so it offers only two (see `core.geometry`).
    SUPPORTED = REPRESENTATIONS
    # None means hydrogens are always shown; an integer means shown up to that
    # many atoms until the person says otherwise.
    HYDROGENS_BY_DEFAULT_UP_TO: int | None = None
    # Rocking frames per second. Text is cheap cells and can afford more than
    # the pixel panes, whose frames are tens of KB each.
    ROCK_FPS = 5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.elev = 20.0
        self.azim = -60.0
        self.show_distances = False
        # Atom labels: the index numbers on the pixel render, the element
        # symbols in text mode. Off shows the bare structure.
        self.show_labels = False
        self.representation = "cpk"
        self.fog = True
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
        # when off), the structures tried when the pane's own geometry does
        # not hold it, and the title mark. `_mode_s` is the phase, a sine of
        # the elapsed time.
        self.mode_index = None
        self._mode_alternates: list = []
        self.mode_label = ""
        self._mode_s = 0.0
        self._mode_t0 = 0.0
        self._mode_timer = None
        # Which principal axis `p` looks along next, and the job it belongs to
        # so a new selection restarts the cycle.
        self._axis_step = 0
        self._axis_job: Job | None = None
        # ORCA's 0-based numbers of the atoms the person picked (D5): kept
        # while the job stays the same -- a scrub re-measures them on the new
        # geometry -- and cleared when the pane changes job.
        self.selection: tuple = ()
        # The person's group (D1, D5): a second, unordered selection of any
        # size, separate from the picks. `_group_undo` holds the groups `]`
        # and `M` replaced, so `[` undoes them exactly.
        self.group: frozenset = frozenset()
        self._group_undo: list[frozenset] = []
        # The previewed edit the pane draws instead of the job's geometry, or
        # None (D7); never written until `w`.
        self.draft: DraftEdit | None = None
        # The pending QM-region change `G` made (D6): (before, after) as the
        # input's QMAtoms and the region the pane draws, or None. The pane
        # draws `after` as the QM split, escape drops it, a new job drops it,
        # and `w` writes it as a checked draft.
        self.layer_change: tuple[frozenset, frozenset] | None = None
        # The edit session owns what the pane shows and the edit state built
        # on it (D7, D12). At this point it owns the shown job and path point;
        # the picks, the group, the pending QM-region change and the preview
        # move onto it as later tickets land. The widget asks it what to do
        # and keeps no private copy of what it owns.
        self.session = EditSession()
        self._request_seq = 0
        self._write_lock = threading.Lock()
        # The last pixel frame's owner map, `(atoms, view, owner)`, or None
        # (D5): a click reads the atom drawn under it from it. Only the pixel
        # backends set it, in `_push`'s locked write, and only while no mode
        # animates; the text pane has no map and always falls back to
        # `pick_atom`.
        self._pick_map: tuple | None = None
        # True while a pop-up is open over the pane (D6): no push or self-heal
        # may place the image the person has to read past.
        self._covered = False
        self._bond_cache: tuple[list, list] | None = None  # (atoms, bonds)
        self._input = Coalescer(self, COALESCE_S, self._on_change)

    def _apply_display_defaults(self, job: Job | None) -> None:
        """D4/D5: every job opens with CPK and fog; a multilayer job also
        opens with see-through on. The person's `v`, `f` and `x` last until
        the next job change."""
        self.representation = "cpk"
        self.fog = True
        self.see_through = is_multilayer(job)
        self.show_labels = False

    def render(self) -> str:
        return ""

    def view(self) -> View:
        """The shared view description every render call takes."""
        try:
            # D8: the pane's background is the theme's surface, so both
            # renderers paint and fog toward it and text mode picks its greys.
            background = Color.parse(self.app.theme_variables["surface"]).rgb
        except Exception:
            # No app or no surface yet: the historical dark grey.
            background = (30, 30, 30)
        return View(
            elev=self.elev, azim=self.azim + self._rock_offset, zoom=self.zoom,
            pan=self.pan, representation=self.representation, fog=self.fog,
            show_labels=self.show_labels, show_distances=self.show_distances,
            show_hydrogens=self._show_hydrogens(), see_through=self.see_through,
            selected=self.selection, group=self.group, background=background,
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
        The tuple is read and replaced whole because the pixel panes call
        this from worker threads."""
        cached = self._bond_cache
        if cached is None or cached[0] is not atoms:
            cached = (atoms, bonds(atoms))
            self._bond_cache = cached
        return cached[1]

    def _next_seq(self) -> int:
        self._request_seq += 1
        return self._request_seq

    def _is_stale(self, seq: int) -> bool:
        return seq != self._request_seq

    def set_covered(self, covered: bool) -> None:
        """Hide the image while a pop-up is open and show it again after (D6).

        Only a CHANGE acts: `MonitorApp.cover_graphics` counts overlays, so a
        second prompt opening over the first must not delete an already-hidden
        image again."""
        if covered == self._covered:
            return
        self._covered = covered
        if covered:
            self._hide_image()
        else:
            self._show_image()

    def _hide_image(self) -> None:
        """Nothing to hide in the text pane: its cells are Textual's own."""

    def _show_image(self) -> None:
        """Nothing to restore: the text pane repaints with the app."""

    def _atoms_for(self, job: Job | None, point) -> list:
        """The atoms the pane draws: the preview's own while a draft made on
        exactly this geometry is live (D7), the job's otherwise. Free of side
        effects -- worker threads call it, so `self.draft` is read once."""
        draft = self.draft
        if (draft is not None and draft.job is job
                and draft.base is geometry_shown(job, point)[0]):
            return draft.result.atoms
        return geometry_shown(job, point)[0]

    def set_layer_change(self, change: tuple[frozenset, frozenset] | None) -> None:
        """Show `change` as the pane's QM split, or drop it with None (D6):
        `G` builds it, escape and a new job drop it, `w` writes it. The pane
        redraws with the new split and the title that names it is rebuilt."""
        self.layer_change = change
        self._input.request()
        self.app.update_detail()

    def _layer_qm(self, job: Job | None) -> set | None:
        """The QM region the pane draws (D6): the pending change's `after`
        while one is set for this job, else the job's own split, or None."""
        change = self.layer_change
        if change is not None and job is self.session.job:
            return set(change[1])
        return job.qm_region() if job is not None else None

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

    def action_toggle_fog(self) -> None:
        self.fog = not self.fog
        self._input.request()
        # The pane title names the fog state, so it has to be rebuilt too.
        self.app.update_detail()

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
        atoms = self._atoms_for(self.session.job, self.session.point)
        qm = self._layer_qm(self.session.job)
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
        """Back to the opening view. Representation, fog, labels and hydrogens
        are left as the person set them; only the camera and the helpers are
        reset."""
        self.elev, self.azim, self.zoom = 20.0, -60.0, 1.0
        self.pan = (0.0, 0.0, 0.0)
        self._stop_rock()
        self._axis_step = 0
        self._input.request()
        self.app.update_detail()

    def action_toggle_rock(self) -> None:
        if self._rock_timer is not None:
            self._stop_rock()
            self._rock_redraw()
            return
        self._rock_t0 = time.monotonic()
        self._rock_timer = self.set_interval(1.0 / self.ROCK_FPS, self._rock_tick)

    def _rock_tick(self) -> None:
        self._rock_offset = ROCK_AMPLITUDE_DEG * math.sin(
            2.0 * math.pi * (time.monotonic() - self._rock_t0) / ROCK_PERIOD_S)
        self._rock_redraw()

    def _stop_rock(self) -> None:
        if self._rock_timer is not None:
            self._rock_timer.stop()
            self._rock_timer = None
        self._rock_offset = 0.0

    def _rock_redraw(self) -> None:
        """The pixel backends push a full frame directly. The preview-then-
        settle path would never settle here -- every frame differs, so the
        settle timer would be reset forever and only previews would show."""
        self._push(self._next_seq(), quality="full")

    def action_cycle_modes(self) -> None:
        """`i`: off -> the most negative imaginary mode -> ... -> off.

        The whole set comes from the job's own `NORMAL MODES` block, so a job
        with no Hessian (or one whose only Hessian printed no modes) shows
        nothing and says so rather than animating something else."""
        modes = vibrations.imaginary_modes(self.session.job.state) if self.session.job is not None else []
        if not modes:
            if self.session.job is not None and self.session.job.state.frequencies is None:
                self.notify("this job computes no frequencies (no Freq or NumFreq step)")
            else:
                self.notify("no imaginary mode in this job")
            return
        self._cycle_through(modes, "")

    def action_cycle_real_modes(self) -> None:
        """`I`: off -> the lowest real mode -> ... -> the highest -> off.

        Real modes come from the FINAL Hessian only, lowest frequency first;
        a job whose Hessian printed no displacement patterns (or printed
        them mid-optimization) has none to show and says so."""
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
            self._mode_alternates = []
        else:
            self._start_mode_at(modes, kind, position)
        self._input.request()
        self.app.update_detail()

    def _start_mode_at(self, modes: list, kind: str, position: int) -> None:
        """Start the mode at `position` in `modes`: the animation, the
        structures to try when the pane's own geometry does not hold it, and
        the title label naming its place in the cycle. Shared by the `i`/`I`
        cycle and `show_mode`, so a mode the agent names is labelled exactly
        as one reached by hand. A mode animation replaces the preview (D9)."""
        self.draft = None
        indices = [mode.index for mode in modes]
        self.mode_index = indices[position]
        self._start_modes()
        self._mode_alternates = vibrations.alternate_geometries(self.session.job)
        self.mode_label = (f"mode {indices[position]} {modes[position].cm1:.1f} cm-1 "
                           f"({kind}{position + 1}/{len(indices)})")

    def show_mode(self, index: int) -> bool:
        """Animate the job's mode `index` (ORCA's own number), imaginary or
        real, if its frequency block holds one. False when there is no job or
        no such mode, so `orcamon focus --mode` can say which (D1)."""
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
        """Stop animating a mode, as the `i` and `I` cycles do after their
        last one."""
        self._stop_modes()
        self._mode_alternates = []
        self._input.request()
        self.app.update_detail()

    def _start_modes(self) -> None:
        # A cycle from one mode straight to the next must not leave the
        # previous mode's timer running: two ticks per frame, and only the
        # newest timer is the one `_stop_modes` can stop.
        if self._mode_timer is not None:
            self._mode_timer.stop()
        self._mode_t0 = time.monotonic()
        self._mode_timer = self.set_interval(1.0 / self.ROCK_FPS, self._mode_tick)

    def _mode_tick(self) -> None:
        self._mode_s = vibrations.phase_sine(time.monotonic() - self._mode_t0)
        self._rock_redraw()

    def _stop_modes(self) -> None:
        if self._mode_timer is not None:
            self._mode_timer.stop()
            self._mode_timer = None
        self.mode_index = None
        self.mode_label = ""
        self._mode_s = 0.0

    def _apply_mode(self, atoms: list, job: Job | None) -> list:
        """The atoms to draw: displaced along the current mode's own pattern
        at the current phase, or unchanged when there is no mode, the job has
        none, or none maps onto these atoms.

        A mode drawn on a fallback structure replaces `atoms` whole; the
        renderer keeps `job.state.qm_atom_indices` for the host/guest split,
        which is the same global index set on either structure."""
        if self.mode_index is None or job is None:
            return atoms
        mode = vibrations.find_mode(job.state, self.mode_index)
        if mode is None:
            return atoms
        chosen = vibrations.mode_geometry([atoms] + self._mode_alternates,
                                          job.state.qm_atom_indices, mode)
        if chosen is None:
            return atoms
        drawn, qm = chosen
        offs = vibrations.offsets(drawn, qm, mode)
        if offs is None:
            return atoms
        return vibrations.displaced(drawn, offs, self._mode_s)

    def action_select_atoms(self) -> None:
        """`s`: type up to four atom numbers to ring and measure (D8)."""
        self.app.push_screen(AtomPrompt(" ".join(str(i) for i in self.selection)),
                             self._atoms_entered)

    def _atoms_entered(self, value: str | None) -> None:
        # Escape dismisses with None: the person changed their mind, and the
        # selection stays as it was.
        if value is None:
            return
        n = len(self._atoms_for(self.session.job, self.session.point))
        try:
            chosen = parse_atom_list(value, n)
        except ValueError as exc:
            # D8: a bad entry is refused and changes nothing.
            self.notify(str(exc), severity="error")
            return
        self.set_selection(chosen)

    def set_selection(self, atoms) -> None:
        """Show `atoms` as picked: ringed and labelled, and measured in the
        pane title (D5, D7). A preview was made for other atoms, so it goes."""
        self.selection = tuple(atoms)
        if self.draft is not None and self.draft.picked != self.selection:
            self.draft = None
        self._input.request()
        self.app.update_detail()

    def set_group(self, atoms, keep_undo: bool = False) -> None:
        """Show `atoms` as the group (D1): tinted in both renderers, never
        ringed. Every change empties the undo stack except those `[`/`]`/`M`
        make, which keep it so `[` undoes them exactly (D5). A group-move
        preview was made for other atoms, so it goes (D4)."""
        self.group = frozenset(atoms)
        if (self.draft is not None and self.draft.group is not None
                and self.draft.group != self.group):
            self.draft = None
        if not keep_undo:
            self._group_undo.clear()
        self._input.request()
        self.app.update_detail()

    def _group_graph(self) -> tuple[int, list[list[int]]]:
        """The bond graph of the atoms drawn now, for the group's walks (D2)."""
        atoms = self._atoms_for(self.session.job, self.session.point)
        return len(atoms), selection.adjacency(len(atoms), self._bonds_for(atoms))

    def action_grow_group(self) -> None:
        """`]`: add one bond shell to the group, starting from the picks when
        it is empty (D5, D6)."""
        base = self.group or frozenset(self.selection)
        if not base:
            self.notify("pick an atom first (click it), or ctrl+click to start a group",
                        severity="error")
            return
        _, adj = self._group_graph()
        self._group_undo.append(self.group)
        self.set_group(selection.grow(adj, base), keep_undo=True)

    def action_group_molecule(self) -> None:
        """`M`: the whole molecule(s) the group -- or the picks, when the
        group is empty -- sit in (D5, D6)."""
        base = self.group or frozenset(self.selection)
        if not base:
            self.notify("pick an atom first (click it), or ctrl+click to start a group",
                        severity="error")
            return
        _, adj = self._group_graph()
        self._group_undo.append(self.group)
        self.set_group(selection.molecule(adj, base), keep_undo=True)

    def action_shrink_group(self) -> None:
        """`[`: undo the last `]`/`M`; with nothing to undo, take the group's
        outer layer off (D5)."""
        if self._group_undo:
            self.set_group(self._group_undo.pop(), keep_undo=True)
        elif self.group:
            _, adj = self._group_graph()
            self.set_group(selection.shrink(adj, self.group), keep_undo=True)

    def action_group_picks(self) -> None:
        """`g`: move the picks into the group, or out when every one of them
        is already in it; either way the picks clear (D6)."""
        picks = frozenset(self.selection)
        if not picks:
            self.notify("pick atoms first (s, or click them)", severity="error")
            return
        if picks <= self.group:
            self.set_group(self.group - picks)
        else:
            self.set_group(self.group | picks)
        self.set_selection(())

    def action_cycle_layer(self) -> None:
        """`G`: toggle the group -- or the picks when there is no group --
        between the QM region and the environment of an ORCA multilayer job,
        as a pending layer change the pane draws and `w` writes (D5-D7).

        Every refusal says why and changes nothing; the `before` set is
        always the input's own `QMAtoms`, never the output's (D7)."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        job = self.session.job
        if job is None:
            return
        if job.state.program != "orca":
            self.notify(f"G changes an ORCA job's QM region; this is a "
                        f"{job.state.program} job", severity="error")
            return
        try:
            text = job.inp_path.read_text(errors="replace")
        except OSError:
            text = ""
        found = qm_atoms(text)
        if found is None:
            self.notify("this input has no QMAtoms list: G changes the QM "
                        "region of a multilayer job", severity="error")
            return
        before = frozenset(found)
        shown = self._atoms_for(job, self.session.point)
        system = job.system_atoms()
        if system is not None and len(shown) < system:
            self.notify(f"the pane shows {len(shown)} of the system's {system} "
                        "atoms: pick a geometry of the whole system", severity="error")
            return
        target = self.group or frozenset(self.selection)
        if not target:
            self.notify("pick atoms (click them) or build a group first",
                        severity="error")
            return
        current = self.layer_change[1] if self.layer_change is not None else before
        after = current - target if target <= current else current | target
        if not after:
            self.notify("the QM region would be empty", severity="error")
            return
        self.set_layer_change(None if after == before else (before, after))

    def _edit_context(self) -> tuple[list, tuple] | None:
        """The geometry and picked atoms `e`/`+`/`-` act on, or None after
        saying why the pane refuses (D7, D11)."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return None
        selection = self.selection
        if self.session.job is None or len(selection) not in (2, 3, 4):
            self.notify(
                "pick 2, 3 or 4 atoms first (s, or click them): a distance, "
                "an angle or a dihedral", severity="error")
            return None
        base = geometry_shown(self.session.job, self.session.point)[0]
        problem = self.app.selection_note(base, selection)
        if problem:
            self.notify(problem, severity="error")
            return None
        return base, selection

    def _draft_target(self, selection) -> float | None:
        """The target of the live value preview for `selection`, when there is
        one. A group-move draft's `target` is the distance the group travels,
        not the picked value `e` sets, so it never answers here (D4)."""
        if (self.draft is not None and self.draft.group is None
                and self.draft.picked == tuple(selection)):
            return self.draft.target
        return None

    def action_edit_value(self) -> None:
        """`e`: type the value the picked distance, angle or dihedral should
        have; enter previews it (D7)."""
        context = self._edit_context()
        if context is None:
            return
        base, selection = context
        kind, now = measure(base, selection)
        target = self._draft_target(selection)
        if target is None:
            target = now
        if kind == "distance":
            unit = "Å"
            now_text = f"{now:.3f} Å"
            start_text = f"{target:.3f}"
        else:
            unit = "degrees"
            now_text = f"{now:.1f}°"
            start_text = f"{target:.1f}"
        label = (f"set {kind} {'-'.join(str(i) for i in selection)} "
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
        # cycle while it was open: re-resolve what `e` acts on and preview the
        # value on the geometry the pane shows now (D11). `_edit_context`
        # refuses a selection that can no longer be edited and says why.
        context = self._edit_context()
        if context is None:
            return
        base, selection = context
        self.preview(base, selection, target)

    def action_move_group(self) -> None:
        """`t`: type a distance and preview moving the whole group away from
        the picks (D4)."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        if not self.group or not self.selection:
            self.notify("ctrl+click the atoms to move, then click the atoms to move them away from",
                        severity="error")
            return
        start = "1.00"
        draft = self.draft
        if draft is not None and draft.group is not None:
            start = f"{draft.target:.2f}"
        label = (f"move the group of {len(self.group)} atoms away from the picked atoms by, "
                 f"in Å (negative moves it closer); enter previews it, escape cancels")
        self.app.push_screen(
            ValuePrompt(label, start, title="move group"), self._move_entered)

    def _move_entered(self, value: str | None) -> None:
        if value is None:
            return
        try:
            distance = float(value)
        except ValueError:
            self.notify(f"not a number: {value!r}", severity="error")
            return
        self.preview_move(distance)

    def action_nudge_up(self) -> None:
        """`+`: open the previewed value by one step (D7)."""
        self._nudge(1.0)

    def action_nudge_down(self) -> None:
        """`-`: close the previewed value by one step (D7)."""
        self._nudge(-1.0)

    def _steps_a_preview(self) -> bool:
        """Whether `+`/`-`/`=` have a live preview to step, rather than a
        camera zoom to change; picks alone do not start one (D1)."""
        return self.draft is not None

    def action_more(self) -> None:
        """`+`/`=`: step a live preview, or zoom the camera in when there is
        none (D1)."""
        if self._steps_a_preview():
            self._nudge(1.0)
        else:
            self.action_zoom_in()

    def action_less(self) -> None:
        """`-`: step a live preview, or zoom the camera out when there is
        none (D1)."""
        if self._steps_a_preview():
            self._nudge(-1.0)
        else:
            self.action_zoom_out()

    def _nudge(self, sign: float) -> None:
        if self.draft is not None and self.draft.group is not None:
            target = self.draft.target + sign * GROUP_MOVE_STEP
            if abs(target) < 1e-9:
                # D4: a 0 Å move is refused, so a step heading through zero
                # goes one more step and lands on the other side.
                target += sign * GROUP_MOVE_STEP
            self.preview_move(target)
            return
        context = self._edit_context()
        if context is None:
            return
        base, selection = context
        kind, now = measure(base, selection)
        target = self._draft_target(selection)
        if target is None:
            target = now
        target += sign * NUDGE_STEP[len(selection)]
        if kind == "dihedral":
            target = ((target + 180.0) % 360.0) - 180.0
        self.preview(base, selection, target)

    def preview(self, base: list, selection, target: float) -> None:
        """Preview `target` on the pane without writing anything (D7).

        `base` and `selection` are the ones the caller already checked with
        `_edit_context` (D12). The result is computed from the job's own
        atoms every time, never from the previous preview, so "was" always
        names the job's value; a refused edit changes nothing."""
        try:
            result = geometry_edit.set_value(base, selection, target)
        except geometry_edit.EditError as error:
            self.notify(str(error), severity="error")
            return
        # The preview is what the pane draws now, so a running mode's
        # animation would draw over it (D9).
        self._stop_modes()
        self._mode_alternates = []
        _, shown = geometry_shown(self.session.job, self.session.point)
        self.draft = DraftEdit(
            job=self.session.job, base=base, picked=tuple(selection), target=target,
            result=result, action=geometry_edit.set_text(selection, result),
            where=describe_point(shown) or "latest")
        if result.new_bonds:
            bonds = ", ".join(f"{a}-{b} {d:.3f} Å" for a, b, d in result.new_bonds)
            self.notify(f"the edit makes {len(result.new_bonds)} new bond(s): "
                        f"{bonds}; w still writes it", severity="warning")
        self._input.request()
        self.app.update_detail()

    def preview_move(self, distance: float) -> None:
        """Preview moving the group away from the picks by `distance` Å (D4).

        The result is computed from the job's own atoms every time, like
        `preview`; a refused move says why and changes nothing."""
        base, shown = geometry_shown(self.session.job, self.session.point)
        try:
            result = geometry_edit.move_group(base, self.group, set(self.selection),
                                              distance=distance)
        except ValueError as error:
            self.notify(str(error), severity="error")
            return
        # The preview is what the pane draws now, so a running mode's
        # animation would draw over it (D9).
        self._stop_modes()
        self._mode_alternates = []
        self.draft = DraftEdit(
            job=self.session.job, base=base, picked=tuple(self.selection), target=distance,
            result=result,
            action=geometry_edit.move_text(self.group, self.selection, result),
            where=describe_point(shown) or "latest", group=frozenset(self.group))
        if result.new_bonds:
            bonds = ", ".join(f"{a}-{b} {d:.3f} Å" for a, b, d in result.new_bonds)
            self.notify(f"the edit makes {len(result.new_bonds)} new bond(s): "
                        f"{bonds}; w still writes it", severity="warning")
        self._input.request()
        self.app.update_detail()

    def action_back_out(self) -> None:
        """`escape`: back out one step, the way the person clicked in (D1, D5).

        A live preview goes first, and the picks stay: they were there before
        the preview and `escape` is undo, not clear. The pending QM-region
        change goes next, keeping the picks for the same reason. With no
        preview and no change, a mode animation or a rocking molecule stops --
        both together, as `o` stops the rock -- and the picks still stay. With
        nothing animating either, the picks clear, then the group; with none
        of those, there is nothing to do."""
        if self.draft is not None:
            self.action_discard_draft()
        elif self.layer_change is not None:
            self.set_layer_change(None)
        elif self.mode_index is not None or self._rock_timer is not None:
            self._stop_rock()
            self.clear_mode()
        elif self.selection:
            self.set_selection(())
        elif self.group:
            self.set_group(frozenset())

    def action_discard_draft(self) -> None:
        """Drop the preview, writing nothing; `action_back_out`'s first step."""
        if self.draft is None:
            return
        self.draft = None
        self.notify("draft discarded")
        self._input.request()
        self.app.update_detail()

    def action_write_draft(self) -> None:
        """`w`: write the live preview, or the pending QM-region change, as a
        new job directory (D6, D10).

        The prompt is pre-filled with the first free `<job>_edit<N>` beside
        the job; a path outside the TUI's root is refused, because the TUI
        could not show a draft it does not watch."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        draft = self.draft
        if draft is None and self.layer_change is None:
            self.notify("nothing to write: e, t or G makes a change first")
            return
        job = draft.job if draft is not None else self.session.job
        start = str(default_draft_dir(job.state.path, self.app.root))
        self.app.push_screen(
            ValuePrompt("write the draft as a new job in this directory "
                        "(it must not exist); enter writes, escape cancels", start,
                        title="draft directory"),
            self._draft_path_entered)

    def _draft_path_entered(self, value: str | None) -> None:
        """The directory answer: refuse it here when it exists or lies
        outside the root, so the keywords are not asked for a draft that
        cannot be written (D7)."""
        if value is None:
            return
        draft = self.draft
        if draft is None and self.layer_change is None:
            # The change was dropped while the prompt was open: nothing to
            # write.
            return
        job = draft.job if draft is not None else self.session.job
        path = Path(value.strip()).expanduser()
        if not path.is_absolute():
            path = self.app.root / path
        if not path.resolve().is_relative_to(Path(self.app.root).resolve()):
            self.notify(f"{path} is outside the TUI's root {self.app.root}: "
                        "write the draft inside it", severity="error")
            return
        if path.exists():
            # D7: refused at once; `write_draft` would refuse it again after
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
        """The keywords answer (D7): None writes nothing and keeps the
        preview; an empty line is refused by `write_draft`; the draft lands
        in `path`, the directory the first prompt accepted."""
        if value is None:
            return
        draft = self.draft
        change = self.layer_change
        if draft is None and change is None:
            # The change was dropped while the prompt was open: nothing to
            # write.
            return
        if draft is not None:
            job = draft.job
            atoms, where = draft.result.atoms, draft.where
            picked, group = draft.picked, draft.group
        else:
            job = self.session.job
            atoms, shown = geometry_shown(self.session.job, self.session.point)
            where = describe_point(shown) or "latest"
            picked, group = tuple(self.selection), self.group or None
        actions = [draft.action] if draft is not None else []
        if change is not None:
            actions.append(f"QMAtoms {len(change[0])} -> {len(change[1])}")
        try:
            written = write_draft(job, atoms, path,
                                  f"{job.label} · {where} · {' · '.join(actions)}",
                                  keywords=value,
                                  qm_atoms=change[1] if change is not None else None)
        except DraftError as error:
            # The preview is kept: a refused line or a bad input changes
            # nothing, and the person can answer `w` again.
            self.notify(str(error), severity="error")
            return
        # The same operation the commands use, with the plain loader and no
        # focus intent: the TUI shows the draft itself (D5), so it never
        # writes a focus request.
        outcome = finish_draft(written,
                               lambda path: load_written(path, self.app.root), None)
        found = outcome.findings
        self.notify(f"draft written: {outcome.job.label} · {len(found.errors)} error(s), "
                    f"{len(found.warnings)} warning(s)",
                    severity="error" if found.errors else "information")
        for warning in written.warnings:
            self.notify(warning, severity="warning")
        for finding in found.warnings:
            if finding.code in ("qm_parity", "qm_boundary_cut", "qm_boundary_h"):
                self.notify(finding.message, severity="warning")
        self.draft = None
        self.set_layer_change(None)
        self.app.show_draft(written.input, picked, group=group)

    def drop_stale_draft(self, job: Job | None, point) -> bool:
        """Drop the preview when the pane no longer shows the geometry it was
        made on (D9); True when one was dropped, so the caller can say so."""
        draft = self.draft
        if draft is None or (draft.job is job
                             and draft.base is geometry_shown(job, point)[0]):
            return False
        self.draft = None
        return True

    def _pick_frame(self, width, height):
        """The pixel frame a click is picked in: the text pane draws braille
        dots, 2 across and 4 down per cell."""
        return (2 * width, 4 * height)

    def _shown_map(self, atoms: list, view: View, owner: list) -> tuple | None:
        """The pick map for a frame `_push` just wrote (D5), or None while a
        mode animates: every animated frame displaces the atoms, so no stored
        map describes what is on screen. `selected` and `group` are dropped
        from the view because picking rings and tinting pixels without
        changing any pixel's owner."""
        if self.mode_index is not None:
            return None
        return (atoms, replace(view, selected=(), group=frozenset()), owner[0])

    def on_click(self, event: Click) -> None:
        """A click in the pane toggles the atom under it (D8); one that lands
        on nothing does nothing.

        The pixel panes decide from the owner map of the frame on screen
        (D5): the atom drawn under the click, the front one where two spheres
        overlap, or the atom a bond half touches. When the map is missing or
        does not describe the atoms and view on screen now -- a mode animates,
        the molecule rocks, a new frame is still rendering -- today's
        nearest-centre `pick_atom` decides. The text pane has no map and
        always falls back."""
        offset = event.get_content_offset(self)
        if offset is None:
            return
        width, height = self.content_size.width, self.content_size.height
        atoms = self._atoms_for(self.session.job, self.session.point)
        atom = None
        pick_map = self._pick_map
        if (pick_map is not None and self.mode_index is None
                and pick_map[0] is atoms
                and pick_map[1] == replace(self.view(), selected=(), group=frozenset())):
            # numpy lives with the pixel renderer: the text pane must not
            # need it just to click.
            from . import raster

            atom = raster.atom_at(pick_map[2], len(atoms),
                                  (offset.x, offset.y), (width, height))
        if atom is None:
            atom = pick_atom(atoms, self.view(), self._pick_frame(width, height),
                             (width, height), (offset.x, offset.y))
        if atom is None:
            return
        if event.ctrl:
            # D6: ctrl+click adjusts the group and leaves the picks alone.
            self.set_group(self.group ^ {atom})
            return
        self.set_selection(toggle_selection(self.selection, atom))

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

    def _on_change(self) -> None:
        raise NotImplementedError


class KittyGeometryImage(RotatableGeometryImage):
    """Real pixel image via the raw Kitty graphics protocol, ABSOLUTE
    placement -- transmitted straight to the terminal driver's own output
    queue, positioned by moving the cursor first. Confirmed to render
    correctly over plain ssh with no herdr in the way; textual-image's
    TGPImage only implements the placeholder/diacritic placement method,
    which is broken on WezTerm (see its own source comment) -- that is why
    this exists instead of just using the library.

    Used only when NOT running under herdr; HerdrGeometryImage handles that
    case, because herdr's own graphics API draws in a layer immune to
    Textual's own repaints, and raw escape sequences injected into the
    ordinary character grid are not -- Textual can and will overwrite this
    region on any repaint nearby (focus change, row selection, the periodic
    refresh), so the placement has to be re-asserted on every tick as a
    self-heal.

    Re-asserting it does NOT mean re-sending the pixels, which is what this
    used to do: ~58 KB of base64 every 3 seconds whether or not the picture
    had changed, about 155 kbit/s of ssh traffic for a screen sitting still.
    The Kitty protocol separates transmission from placement, so the pixels go
    once and each self-heal is a ~50-byte `a=p` re-placement of an image the
    terminal already holds. RETRANSMIT_EVERY bounds the one risk in that --
    if the terminal ever drops the stored image, place-only would leave the
    pane blank -- to one minute, at 1/20th of the old traffic."""

    IMAGE_ID = 1
    RETRANSMIT_EVERY = 20  # self-heal ticks between full re-transmissions
    # The frame the pixel renderer draws by default, which the terminal
    # scales into the pane. A preview is this times PREVIEW_SCALE: ~9.5 KB
    # against ~35 KB, which over ssh is the difference a held key feels.
    FULL_PX = (900, 750)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._settle_timer = None
        self._last_atoms: list | None = None
        # Region the currently-stored image was rendered for. Placing it into
        # a different one would scale the wrong pixels into the wrong box.
        self._placed_region: tuple[int, int, int, int] | None = None
        self._heals_since_transmit = 0

    def on_resize(self) -> None:
        self._input.request()

    def _pick_frame(self, width, height):
        # The terminal scales the fixed FULL_PX frame into the pane, so a
        # click is picked against that frame whatever the pane's cell size.
        return self.FULL_PX

    def _hide_image(self) -> None:
        # Taking a sequence number under the write lock makes every push
        # still in flight stale, so none can place an image after this delete.
        with self._write_lock:
            self._next_seq()
            self._write(kitty.delete(self.IMAGE_ID))
            # The next heal must transmit rather than re-place the pixels the
            # terminal no longer displays.
            self._placed_region = None

    def _show_image(self) -> None:
        self._push(self._next_seq(), quality="full")

    def on_unmount(self) -> None:
        self._stop_modes()
        self._stop_rock()
        self._input.cancel()
        if self._settle_timer is not None:
            self._settle_timer.stop()
        # Taking a sequence number under the write lock makes every push
        # still in flight stale, so none can place an image after this delete.
        with self._write_lock:
            self._next_seq()
            self._write(kitty.delete(self.IMAGE_ID))

    def show_job(self, job: Job | None, point=None) -> None:
        shown = self.session.show(job, point)
        if shown.job_changed:
            self._stop_modes()
            # D5: a new job starts with nothing picked; a new geometry of the
            # same job keeps the selection, re-measured on its atoms. D14:
            # the group is cleared with the job, its undo together with it,
            # and so is a pending QM-region change (D6). D4: so is the
            # person's view -- the job opens in its type's defaults.
            self.selection = ()
            self.group = frozenset()
            self._group_undo = []
            self.layer_change = None
            self._apply_display_defaults(job)
        if shown.shown_changed:
            self._last_atoms = None
            self._input.request()
            return
        # Same job, same cycle: the periodic refresh. The parser installs a
        # new list object for each geometry block it accepts, so identity
        # answers "did the picture change?" -- and when it did not, all that
        # is owed is the self-heal placement.
        atoms = self._atoms_for(job, point)
        if atoms is not self._last_atoms:
            self._last_atoms = atoms
            self._push(self._next_seq(), quality="full")
            return
        self._heal()

    def _heal(self) -> None:
        if self._covered:
            # A pop-up is over the pane (D6): placing the hidden image would
            # draw it over the prompt again. `_show_image` pushes a full frame
            # when the last overlay closes.
            return
        region = self.content_region
        if region.width <= 0 or region.height <= 0:
            return
        self._heals_since_transmit += 1
        if (
            self._placed_region != (region.x, region.y, region.width, region.height)
            or self._heals_since_transmit >= self.RETRANSMIT_EVERY
        ):
            self._push(self._next_seq(), quality="full")
            return
        self._write(self._placement(region))

    def _placement(self, region) -> str:
        return kitty.place(self.IMAGE_ID, region.x, region.y, region.width, region.height)

    def _on_change(self) -> None:
        """Interaction: a small frame now, the full one once input settles --
        the behaviour HerdrGeometryImage has, for the same reason."""
        if self._settle_timer is not None:
            self._settle_timer.stop()
        self._push(self._next_seq(), quality="preview")
        self._settle_timer = self.set_timer(HerdrGeometryImage.SETTLE_DELAY_S, self._push_settled)

    def _push_settled(self) -> None:
        self._settle_timer = None
        self._push(self._next_seq(), quality="full")

    def _write(self, data: str) -> None:
        driver = self.app._driver
        if driver is not None:
            driver.write(data)

    @work(thread=True, exclusive=True)
    def _push(self, seq: int, quality: str = "full") -> None:
        # Bind the selection ONCE. This body runs in a worker thread while the
        # main thread can still be reassigning `_job`/`_point` underneath it,
        # so reading them more than once could pair one job's atoms with
        # another job's QM indices -- or, if the selection cleared in between,
        # dereference None and kill the worker.
        job, point = self.session.job, self.session.point
        atoms = self._atoms_for(job, point)
        if not atoms:
            with self._write_lock:
                if not self._is_stale(seq) and not self._covered:
                    self._write(kitty.delete(self.IMAGE_ID))
            return
        region = self.content_region
        if region.width <= 0 or region.height <= 0:
            return
        atoms_drawn = atoms
        atoms = self._apply_mode(atoms, job)

        from . import geometry_render

        size = self.FULL_PX
        if quality == "preview":
            size = (max(1, int(size[0] * PREVIEW_SCALE)), max(1, int(size[1] * PREVIEW_SCALE)))
        # Bound once, so the map stored below describes exactly the frame that
        # was rendered even if the main thread changes the view meanwhile.
        view = self.view()
        owner: list = []
        image = geometry_render.render(
            atoms, view, qm_atom_indices=self._layer_qm(job),
            size_px=size, bond_list=self._bonds_for(atoms), owner_out=owner,
        )
        sequence = kitty.transmit(
            geometry_render.frame_png(image), self.IMAGE_ID,
            region.x, region.y, region.width, region.height,
        )

        with self._write_lock:
            if self._is_stale(seq) or self._covered:
                # A pop-up is over the pane (D6): the frame may not be placed
                # until the last overlay closes.
                return
            self._write(sequence)
            # `a=T` stores under IMAGE_ID as well as displaying, so later
            # self-heals can re-place these pixels instead of resending them.
            self._placed_region = (region.x, region.y, region.width, region.height)
            self._heals_since_transmit = 0
            self._pick_map = self._shown_map(atoms_drawn, view, owner)


class TextGeometry(RotatableGeometryImage):
    """The molecule in braille and element symbols (`geometry_text`), for
    terminals the pixel paths cannot reach -- tmux, screen, mosh, anything
    that drops image escapes. Ordinary cells: a few KB a frame.

    The atoms are bound in `show_job`, which runs under the job's lock,
    rather than read in `render`, which Textual calls whenever it likes --
    iterating a job's history while the scan thread appends to it raises."""

    SUPPORTED = TEXT_REPRESENTATIONS
    HYDROGENS_BY_DEFAULT_UP_TO = geometry_text.SHOW_HYDROGENS_UP_TO
    ROCK_FPS = 10  # a text frame is a few KB, not tens

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._atoms: list = []
        self._qm: set | None = None

    def on_unmount(self) -> None:
        self._stop_modes()
        self._stop_rock()

    def _rock_redraw(self) -> None:
        self.refresh()

    def show_job(self, job: Job | None, point=None) -> None:
        if self.session.show(job, point).job_changed:
            self._hydrogens = None
            self._stop_modes()
            # D5: a new job starts with nothing picked. D14: the group goes
            # with it, its undo stack too, and a pending QM-region change
            # (D6). D4: so does the person's view: the job opens in its
            # type's defaults.
            self.selection = ()
            self.group = frozenset()
            self._group_undo = []
            self.layer_change = None
            self._apply_display_defaults(job)
        atoms = self._atoms_for(job, point)
        qm = job.qm_region() if job is not None else None
        if atoms is not self._atoms or qm is not self._qm:
            self._atoms, self._qm = atoms, qm
            self.refresh()

    def _on_change(self) -> None:
        self.refresh()

    def render(self):
        size = self.content_size
        atoms = self._atoms
        if not atoms:
            return ""
        atoms = self._apply_mode(atoms, self.session.job)
        return geometry_text.render(atoms, size.width, size.height, self.view(),
                                    self._layer_qm(self.session.job), self._bonds_for(atoms))


class HerdrGeometryImage(RotatableGeometryImage):
    """Real pixel image of the latest geometry, drawn by herdr itself as a
    compositor layer over this widget's own screen region (herdr 0.9.0+'s
    pane.graphics API) -- not through Textual's character grid at all.
    MonitorApp only mounts this when herdr_graphics.available() at startup;
    otherwise KittyGeometryImage (raw Kitty protocol, no herdr) is used."""

    LAYER_ID = "geometry"

    # A full-quality push costs ~100-200ms over this project's ssh-relayed
    # herdr link -- measured as data-transfer time, not fixed overhead (a
    # preview-sized frame round-trips in single-digit ms). Rather than pick
    # one size that has to compromise between "responsive to rotate" and
    # "sharp at rest", every change fires an immediate small preview and
    # schedules one full-quality frame once input goes quiet.
    #
    # PNG cut a full-quality frame from ~638 KB to ~31 KB, which on the local
    # socket is 194 ms down to 7 ms -- enough that the preview looks
    # unnecessary. It is kept because that measurement was taken WITHOUT ssh
    # in the path, and the link this exists for cannot be measured from here.
    # A preview costs one cheap render and about 10 KB; since frames went to
    # a 256-colour palette (`geometry_render.frame_png`) a full one is ~35 KB
    # at 940x900, against 129 KB as truecolour PNG.
    SETTLE_DELAY_S = 0.35

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._settle_timer = None
        self._last_atoms: list | None = None

    def on_resize(self) -> None:
        # A font-size change is the only thing that moves the cell size, and it
        # resizes the pane too -- so this is where the cached value is due for
        # re-probing.
        herdr_graphics.cell_size(refresh=True)
        self._input.request()

    def _pick_frame(self, width, height):
        # The layer is drawn at the pane's own pixel extent, from the
        # terminal's reported cell size -- 10x20 before the first probe.
        cells = herdr_graphics.cell_size()
        if cells is None:
            return (width * 10, height * 20)
        return (width * cells.width_px, height * cells.height_px)

    def _hide_image(self) -> None:
        with self._write_lock:
            self._next_seq()
            herdr_graphics.clear(self.LAYER_ID)

    def _show_image(self) -> None:
        self._push(self._next_seq(), quality="full")

    def on_unmount(self) -> None:
        self._stop_modes()
        self._stop_rock()
        self._input.cancel()
        if self._settle_timer is not None:
            self._settle_timer.stop()
        # herdr draws the layer over the PANE, not the app, so one set after
        # the app has gone stays on screen over whatever the pane shows next.
        # A push already rendering in a worker thread would do exactly that:
        # it checks staleness under this lock, so taking a fresh sequence
        # number here, under it, makes the clear the last word.
        with self._write_lock:
            self._next_seq()
            herdr_graphics.clear(self.LAYER_ID)

    def show_job(self, job: Job | None, point=None) -> None:
        # `Job` instances persist for the app's lifetime and are mutated in
        # place (see Job.refresh), so an `is` check tells a genuine selection
        # change (worth the preview flash for snappy feedback) apart from the
        # periodic refresh re-showing the SAME job -- and a `cycle` change
        # (the chart scrubbing to a different geometry) is exactly as much a
        # "new selection" as a different job, interaction-wise.
        shown = self.session.show(job, point)
        if shown.job_changed:
            self._stop_modes()
            # D5: a new job starts with nothing picked. D14: the group goes
            # with it, its undo stack too, and a pending QM-region change
            # (D6). D4: so does the person's view: the job opens in its
            # type's defaults.
            self.selection = ()
            self.group = frozenset()
            self._group_undo = []
            self.layer_change = None
            self._apply_display_defaults(job)
        if shown.shown_changed:
            self._last_atoms = None
            self._input.request()
            return
        # A running optimization writes new coordinates between ticks, so a
        # periodic refresh is still worth a redraw -- but only when the
        # geometry actually shown advanced, not unconditionally every 3s. A
        # scrubbed-to historical geometry is frozen (its cycle is fixed), so
        # this also makes the periodic tick a no-op while reviewing one.
        #
        # The parser installs a NEW list object for every geometry block it
        # accepts, so object identity is exactly the question being asked --
        # "was the geometry replaced?" -- where the old
        # (len(atoms), cycle) fingerprint was blind to fresh coordinates
        # arriving at an unchanged atom count and cycle number.
        atoms = self._atoms_for(job, point)
        if atoms is self._last_atoms:
            return
        self._last_atoms = atoms
        self._push(self._next_seq(), quality="full")

    def _on_change(self) -> None:
        if self._settle_timer is not None:
            self._settle_timer.stop()
        self._push(self._next_seq(), quality="preview")
        self._settle_timer = self.set_timer(self.SETTLE_DELAY_S, self._push_settled)

    def _push_settled(self) -> None:
        """The deferred full-quality frame, on a FRESH sequence number.

        Reusing the seq `_on_change` captured meant anything that bumped
        `_request_seq` inside the settle window -- the periodic refresh's own
        full-quality push, most easily -- made this frame stale before it was
        ever sent, so it was dropped and the pane sat at preview resolution
        until the next interaction. When this fires it IS the newest intent:
        anything the user did since would have stopped the timer."""
        self._settle_timer = None
        self._push(self._next_seq(), quality="full")

    @work(thread=True, exclusive=True)
    def _push(self, seq: int, quality: str = "full") -> None:
        # Bound once, for the reason given on KittyGeometryImage._push.
        job, point = self.session.job, self.session.point
        atoms = self._atoms_for(job, point)
        if not atoms:
            with self._write_lock:
                if not self._is_stale(seq) and not self._covered:
                    herdr_graphics.clear(self.LAYER_ID)
            return
        region = self.content_region
        if region.width <= 0 or region.height <= 0:
            return
        cells = herdr_graphics.cell_size()
        if cells is None:
            return
        atoms_drawn = atoms
        atoms = self._apply_mode(atoms, job)
        # Render straight to the size that will actually be sent, which for a
        # full-quality frame is now simply the pane's own pixel extent. It
        # used to be whatever a 480 KB raw-RGBA budget allowed -- about
        # 411x291, well under the pane -- and that budget went away with the
        # switch to PNG, which carries a full-resolution frame in ~35 KB.
        width = max(1, region.width * cells.width_px)
        height = max(1, region.height * cells.height_px)
        if quality == "preview":
            width = max(1, int(width * PREVIEW_SCALE))
            height = max(1, int(height * PREVIEW_SCALE))
        target = (width, height)
        from . import geometry_render

        # Bound once, as on KittyGeometryImage._push: the stored map must
        # describe the frame that was rendered.
        view = self.view()
        owner: list = []
        image = geometry_render.render(
            atoms, view, qm_atom_indices=self._layer_qm(job),
            size_px=target, bond_list=self._bonds_for(atoms), owner_out=owner,
        )
        with self._write_lock:
            if self._is_stale(seq) or self._covered:
                # A pop-up is over the pane (D6): the frame may not be placed
                # until the last overlay closes.
                return
            herdr_graphics.set_image(
                image,
                grid_cols=region.width,
                grid_rows=region.height,
                viewport_col=region.x,
                viewport_row=region.y,
                layer_id=self.LAYER_ID,
            )
            self._pick_map = self._shown_map(atoms_drawn, view, owner)


def pickable_themes(app: App) -> list[str]:
    """The themes the picker offers (D3): every built-in theme except the two
    ANSI ones, whose surface and text are the terminal's own colours, so the
    chart and the pixel pane have no colour of their own to draw with."""
    return sorted(name for name in app.available_themes
                  if not name.startswith("ansi-"))


def _luminance(rgb: tuple[int, int, int]) -> float:
    """The WCAG relative luminance of an sRGB colour (0.0 black, 1.0 white)."""
    channels = []
    for value in rgb:
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928
                        else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(a: str, b: str) -> float:
    """The WCAG contrast ratio of two `hex` colours (1.0 to 21.0)."""
    first, second = _luminance(Color.parse(a).rgb), _luminance(Color.parse(b).rgb)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def readable(hex_color: str, surface_hex: str, minimum: float = 3.0) -> str:
    """`hex_color` made readable on `surface_hex` (D4): the colour unchanged
    when its contrast with the surface is already `minimum`, else stepped
    away from the surface (darkened on a light surface, lightened on a dark
    one) up to 20 times, stopping at the first step that reaches `minimum`."""
    color = Color.parse(hex_color)
    if contrast(color.hex, surface_hex) >= minimum:
        return color.hex
    light_surface = _luminance(Color.parse(surface_hex).rgb) > 0.5
    for _ in range(20):
        color = color.darken(0.05) if light_surface else color.lighten(0.05)
        if contrast(color.hex, surface_hex) >= minimum:
            break
    return color.hex


def theme_palette(app: App) -> dict[str, str]:
    """The style words `core/report.py` uses, mapped to the current theme's
    colours (D7): Rich's `red`, `green`, `yellow` and `cyan` become the
    theme's `error`, `success`, `warning` and `primary`, each made readable
    against the theme's surface (D4)."""
    v = app.theme_variables
    return {"red": readable(v["error"], v["surface"]),
            "green": readable(v["success"], v["surface"]),
            "yellow": readable(v["warning"], v["surface"]),
            "cyan": readable(v["primary"], v["surface"])}


def themed(style: str, palette: dict[str, str]) -> str:
    """A style with each of its words that names a palette colour replaced by
    that colour; a word the palette does not know (`bold`, `dim`) stays."""
    return " ".join(palette.get(word, word) for word in style.split())


def themed_markup(markup: str, palette: dict[str, str]) -> str:
    """A Rich markup string from `core/report.py`, with every tag's style
    themed. A bracket escaped as `\\[` is left alone."""
    return re.sub(
        r"(?<!\\)\[(/?)([a-z][a-z #0-9]*)\]",
        lambda m: f"[{m.group(1)}{themed(m.group(2), palette)}]",
        markup,
    )


def summary_renderable(lines: list[Line], palette: dict[str, str]) -> Group:
    """The summary pane's rows as Rich renderables: every labelled row is a
    two-column grid whose value wraps under itself, not under the label."""
    items = []
    for key, segs in lines:
        assembled = [(t, themed(s, palette)) if s else t for t, s in segs]
        if key in ("flag", "crash"):
            items.append(Text.assemble(*assembled))
            continue
        table = Table.grid(padding=0)
        table.add_column(width=9, no_wrap=True)
        table.add_column(ratio=1)
        table.add_row(Text(segs[0][0].rstrip()),
                      Text.assemble(*assembled[1:]))
        items.append(table)
    return Group(*items)


def _status_style(job: Job, palette: dict[str, str]) -> str:
    if job.status is Status.FINISHED and job.flags:
        return themed(FINISHED_WITH_FLAGS_STYLE, palette)
    return themed(STATUS_STYLE[job.status], palette)


def _job_on_disk(job: Job) -> bool:
    """The cheap test that a job has been deleted (ADR-0002).

    Checked every tick; a miss makes the scan run the full discovery at once
    rather than waiting for REDISCOVER_SECONDS, so the row leaves the pane
    within a tick. The directory catches a whole job removed, for every
    program. ORCA's input is checked too, because discovery keys an ORCA job
    on its `<stem>.inp` exactly, so an absent input means the job has been
    removed -- caught even while its directory survives. An xtb or CREST run
    is keyed on a set of possible files (job file, log, fixed files, a
    launcher), so no single absent file implies removal; only the directory is
    authoritative there, and a deleted run whose directory survives waits for
    the regular rediscovery."""
    try:
        if not job.state.path.is_dir():
            return False
        if job.state.program == "orca":
            return job.inp_path.is_file()
        return True
    except OSError:
        return False


def _folder_status(jobs, palette: dict[str, str]) -> Text:
    """A folder row's status cell (D5): only its most severe kind and its
    count -- failed or stopped before running, stalled? or quiet, before
    queue, before flag -- and empty when nothing needs a look. `jobs` are the
    parsed jobs under the folder; the caller filters them."""
    failed = sum(job.status in (Status.FAILED, Status.STOPPED) for job in jobs)
    running = sum(job.status in (Status.RUNNING, Status.STALLED, Status.QUIET)
                  for job in jobs)
    queued = sum(job.status is Status.QUEUED for job in jobs)
    flagged = sum(
        bool(job.flags) and job.status not in (
            Status.RUNNING, Status.STALLED, Status.QUIET,
            Status.QUEUED, Status.FAILED, Status.STOPPED)
        for job in jobs
    )
    if failed:
        return Text(f"{failed} fail", style=themed(STATUS_STYLE[Status.FAILED], palette))
    if running:
        return Text(f"{running} run", style=themed(STATUS_STYLE[Status.RUNNING], palette))
    if queued:
        return Text(f"{queued} queue", style=themed(STATUS_STYLE[Status.QUEUED], palette))
    if flagged:
        return Text(f"{flagged} flag", style=themed(FINISHED_WITH_FLAGS_STYLE, palette))
    return Text("")


def _files_under(directory: Path) -> int:
    """How many files a folder row's Delete would remove: every file under
    `directory`, counted without entering a symlinked directory (delete)."""
    return sum(len(names) for _root, _dirs, names in os.walk(directory))


def _remove_path(path: Path) -> list[tuple[Path, str]]:
    """Remove `path` and everything under it, attempting every entry and
    collecting what failed (delete).

    A symlink is unlinked, never followed. A directory is only removed once
    its children are gone, so a failure does not cascade into a misleading
    "directory not empty" for every ancestor. Returns `(path, reason)` for each
    entry that could not be removed -- empty on full success -- so the caller
    can report how many failed and the first reason instead of staying
    silent."""
    failures: list[tuple[Path, str]] = []

    def remove(entry: Path) -> bool:
        if not entry.is_dir() or entry.is_symlink():
            try:
                entry.unlink()
                return True
            except OSError as exc:
                failures.append((entry, str(exc)))
                return False
        try:
            children = list(entry.iterdir())
        except OSError as exc:
            failures.append((entry, str(exc)))
            return False
        complete = True
        for child in children:
            complete = remove(child) and complete
        if not complete:
            return False
        try:
            entry.rmdir()
        except OSError as exc:
            failures.append((entry, str(exc)))
            return False
        return True

    remove(path)
    return failures


class SearchField(Input):
    """The jobs pane's search box (search): `/` focuses it, typing filters the
    list live, and `esc` clears the query and returns focus to the table."""

    BINDINGS = [("escape", "clear_search", "Clear search")]

    def action_clear_search(self) -> None:
        self.app.clear_search()


class JobTree(DataTable):
    """The job list, as a tree of folders and files that folds (D7, D8).

    The rows are `jobtree`'s pure output; the widget holds no tree state, it
    asks the app to change `open_folders` and rebuild. `enter`/`space` fold,
    `l`/`h` and the arrows open and close or step in and out, and `E`/`W`
    open and close everything. `/` opens the search box; `s`/`a` cycle the
    status/job sort, clicking a column header sorts by it (sort); `esc`
    leaves sort mode, keeping the search. `d` (or Delete) asks to delete the
    selected row's file (delete)."""

    BINDINGS = [
        ("j", "cursor_down", "Down"),
        ("k", "cursor_up", "Up"),
        ("l", "open_or_enter", "Open"),
        ("right", "open_or_enter", "Open"),
        ("h", "close_or_leave", "Close"),
        ("left", "close_or_leave", "Close"),
        ("enter", "toggle_folder", "Fold"),
        ("space", "toggle_folder", "Fold"),
        ("E", "open_all", "Open all"),
        ("W", "close_all", "Close all"),
        ("slash", "focus_search", "Search"),
        ("a", "cycle_job_sort", "Sort by job"),
        ("s", "cycle_status_sort", "Sort by status"),
        ("d", "delete_selected", "Delete"),
        ("delete", "delete_selected", "Delete"),
        ("escape", "clear_sort", "Leave sort"),
    ]

    def action_focus_search(self) -> None:
        self.app.focus_search()

    def action_clear_sort(self) -> None:
        self.app.clear_sort()

    def action_cycle_job_sort(self) -> None:
        """`a`: cycle the job (label) sort (sort)."""
        self.app.cycle_sort("job")

    def action_cycle_status_sort(self) -> None:
        """`s`: cycle the status sort (sort)."""
        self.app.cycle_sort("status")

    def action_delete_selected(self) -> None:
        """`d` (or Delete): ask to delete the selected row's file (delete)."""
        self.app.delete_selected(self._current())

    def on_data_table_header_selected(self, event: DataTable.HeaderSelected) -> None:
        """A column header was clicked: sort by it (sort)."""
        key = event.column_key.value
        if key in ("job", "status"):
            self.app.cycle_sort(key)

    def _current(self) -> jobtree.Row | None:
        rows = self.app._rows
        index = self.cursor_coordinate.row
        return rows[index] if 0 <= index < len(rows) else None

    def action_open_or_enter(self) -> None:
        row = self._current()
        if row is None or row.folder is None:
            return
        if row.is_open:
            self.action_cursor_down()  # into the open folder's first row
        else:
            self.app.open_folder(row.folder)

    def action_close_or_leave(self) -> None:
        row = self._current()
        if row is None:
            return
        if row.folder is not None and row.is_open:
            self.app.close_folder(row.folder)
            return
        # Not folded open (or a plain job): step out to the nearest folder
        # row above, which is this row's parent.
        rows = self.app._rows
        for index in range(self.cursor_coordinate.row - 1, -1, -1):
            if rows[index].folder is not None and rows[index].depth < row.depth:
                self.move_cursor(row=index)
                return

    def action_toggle_folder(self) -> None:
        row = self._current()
        if row is not None and row.folder is not None:
            self.app.toggle_folder(row.folder)

    def action_open_all(self) -> None:
        self.app.open_all_folders()

    def action_close_all(self) -> None:
        self.app.close_all_folders()


# What `?` shows (D5): one entry per action group, as (what triggers it -- a
# key or, for the sort, the header a person clicks -- the actions it fires,
# what it does). The geometry keys split into viewing and picking so the column
# stays inside the panel's box. A test holds the actions equal to the widgets'
# own BINDINGS, so the panel cannot drift from them.
KEY_PANEL = {
    "jobs": (
        ("j k", ("cursor_down", "cursor_up"), "move"),
        ("h l", ("close_or_leave", "open_or_enter"), "close / open"),
        ("⏎/␣", ("toggle_folder",), "fold"),
        ("E W", ("open_all", "close_all"), "open / close"),
        ("/", ("focus_search",), "search"),
        ("s a", ("cycle_status_sort", "cycle_job_sort"), "sort"),
        ("d", ("delete_selected",), "delete"),
        ("esc", ("clear_sort",), "leave sort"),
    ),
    "chart": (
        ("← →", ("select_prev", "select_next"), "prev / next"),
        ("end", ("select_latest",), "newest"),
        ("a", ("toggle_all_cycles",), "all cycles"),
    ),
    "app": (
        ("?", ("show_keys",), "keys"),
        ("r", ("refresh_now",), "refresh"),
        ("m", ("toggle_maximize",), "maximize"),
        ("< >", ("shrink_side", "grow_side"), "side width"),
        ("S", ("toggle_summary",), "summary"),
        ("C", ("toggle_chart",), "chart"),
        ("T", ("pick_theme",), "theme"),
        ("tab ⇧tab", ("focus_next", "focus_previous"), "next / prev"),
        ("b", ("agent_back",), "back"),
        ("q", ("quit",), "quit"),
    ),
    "geometry · view": (
        ("←→↑↓", ("rotate_left", "rotate_right", "rotate_up", "rotate_down"), "rotate / tilt"),
        ("⇧←→↑↓", ("pan_left", "pan_right", "pan_up", "pan_down"), "pan"),
        ("+ = -", ("more", "less"), "zoom; preview: step"),
        ("0", ("reset_view",), "reset view"),
        ("p", ("next_axis",), "principal axes"),
        ("o", ("toggle_rock",), "rock"),
        ("v", ("next_representation",), "CPK · vdW · wire"),
        ("l", ("toggle_labels",), "labels"),
        ("h", ("toggle_hydrogens",), "hydrogens"),
        ("f", ("toggle_fog",), "fog"),
        ("x", ("toggle_see_through",), "see-through"),
        ("i I", ("cycle_modes", "cycle_real_modes"), "modes / real modes"),
    ),
    "geometry · picks": (
        ("s", ("select_atoms",), "pick atoms"),
        ("[ ]", ("shrink_group", "grow_group"), "group − / +"),
        ("M g", ("group_molecule", "group_picks"), "group mol / picks"),
        ("t", ("move_group",), "move group"),
        ("e", ("edit_value",), "set value"),
        ("G", ("cycle_layer",), "QM ⇄ environment"),
        ("w", ("write_draft",), "write draft"),
        ("esc", ("back_out",), "back out"),
    ),
}

# The panel's three columns: jobs and app; chart and geometry · view; geometry
# · picks (D5). Each name is a group from `KEY_PANEL`.
KEY_PANEL_COLUMNS = (("jobs", "app"), ("chart", "geometry · view"),
                     ("geometry · picks",))


class KeysPanel(OverlayScreen):
    """`?`: every key in three compact columns, grouped by the widget it acts
    on (D6).

    The entries are `KEY_PANEL`, whose actions a test holds equal to the four
    widgets' own BINDINGS. It replaces the footer, which showed only the
    focused widget's slice, cut to the terminal width."""

    DEFAULT_CSS = """
    KeysPanel ScrollableContainer {
        width: 1fr;
        height: 1fr;
        overflow: auto auto;
    }
    KeysPanel Horizontal {
        width: auto;
        height: auto;
        padding: 0 1;
    }
    KeysPanel Horizontal > Vertical {
        width: auto;
        height: auto;
        padding: 0 1;
    }
    KeysPanel Horizontal > Vertical > Static {
        width: auto;
    }
    KeysPanel .key-title {
        color: $accent;
        text-style: bold;
    }
    """

    def compose(self) -> ComposeResult:
        with popup("keys", "esc close"):
            # The columns can be wider than a narrow pane's frame (D2); the
            # scrollable container fills the frame and scrolls both ways.
            with ScrollableContainer():
                with Horizontal():
                    for column in KEY_PANEL_COLUMNS:
                        with Vertical():
                            for group in column:
                                yield Static(group, classes="key-title")
                                for keys, _actions, text in KEY_PANEL[group]:
                                    # The keys bold and padded, so the texts line up.
                                    yield Static(Text.assemble((f"{keys:<5} ", "bold"), text))

    def key_escape(self, event: Key) -> None:
        # Stop the key, or it bubbles on to `MonitorApp`'s bindings (`?`
        # would reopen the panel it just closed).
        event.stop()
        self.dismiss(None)

    def key_question_mark(self, event: Key) -> None:
        event.stop()
        self.dismiss(None)


class ThemePicker(OverlayScreen):
    """`T`: Textual's themes, previewed as the highlight moves (D6).

    Enter keeps the previewed theme and Escape puts back the one the picker
    opened on; the app saves a kept theme, never a previewed one."""

    DEFAULT_CSS = """
    ThemePicker OptionList {
        border: none;
    }
    """

    def compose(self) -> ComposeResult:
        with popup("theme", "↑↓ preview · ⏎ keep · esc cancel"):
            yield OptionList(
                *(Option(name, id=name) for name in pickable_themes(self.app)))

    def on_mount(self) -> None:
        self._opened_with = self.app.theme
        options = self.query_one(OptionList)
        options.highlighted = pickable_themes(self.app).index(self.app.theme)
        options.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_id is not None:
            self.app.theme = event.option_id

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_id)

    def key_escape(self, event: Key) -> None:
        # Stop the key as `KeysPanel.key_escape` does: the dismiss ends this
        # Escape, and the theme goes back before the picker closes.
        event.stop()
        self.app.theme = self._opened_with
        self.dismiss(None)


class MonitorApp(App):
    TITLE = "orcamon"

    CSS = """
    Screen {
        background: $surface;
    }

    #side { width: 36; }
    #search {
        height: 1;
        border: none;
        padding: 0 1;
        background: $panel;
    }
    #search:focus {
        background: $boost;
    }
    #job_table {
        height: 1fr;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
        overflow-x: hidden;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    #job_table:focus {
        border: round $accent;
        border-title-color: $accent;
        border-title-style: bold;
    }
    #job_table > .datatable--header {
        text-style: bold;
        background: $panel;
    }
    #geometry {
        width: 1fr;
        height: 1fr;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
    }
    #geometry:focus {
        border: round $accent;
        border-title-color: $accent;
        border-title-style: bold;
    }

    Screen.no-summary #summary { display: none; }
    Screen.no-chart #chart { display: none; }
    Screen.maximized #side { display: none; }

    #summary {
        height: auto;
        max-height: 16;
        padding: 0 1;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
    }
    #chart {
        height: 10;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
    }
    #chart:focus {
        border: round $accent;
        border-title-color: $accent;
        border-title-style: bold;
    }
    """

    # The `?` keys panel replaced Textual's ctrl+p command palette (D14).
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("r", "refresh_now", "Refresh"),
        ("m", "toggle_maximize", "Maximize geometry"),
        ("S", "toggle_summary", "Summary"),
        ("C", "toggle_chart", "Chart"),
        ("T", "pick_theme", "Theme"),
        ("less_than_sign", "shrink_side", "Narrow side"),
        ("greater_than_sign", "grow_side", "Widen side"),
        ("tab", "focus_next", "Next pane"),
        ("shift+tab", "focus_previous", "Previous pane"),
        ("b", "agent_back", "Back"),
        ("question_mark", "show_keys", "Keys"),
    ]

    def get_driver_class(self) -> type[Driver]:
        """ADR-0004: where Textual would run on its own POSIX driver, run on
        the one built on it that reads the mouse in cells. Any other choice
        of Textual's stands: the driver `TEXTUAL_DRIVER` names, and the one
        for Windows, where ours cannot even be imported."""
        chosen = super().get_driver_class()
        if textual_constants.DRIVER is not None or os.name == "nt":
            return chosen
        from .cell_driver import CellMouseDriver

        return CellMouseDriver if chosen is CellMouseDriver.__base__ else chosen

    def __init__(
        self, root: Path, liveness: str = "auto", quiet_after: float = QUIET_AFTER_S,
        exclude: tuple[str, ...] = (), use_cache: bool = True,
        graphics: str = "text", graphics_note: str | None = None,
        notify_mode: str = "all", on_event: str | None = None,
        mirror: remote.Mirror | None = None,
    ):
        super().__init__()
        # D6: the theme chosen last time is applied before the first frame;
        # an unknown name (an older or another orcamon's setting) is ignored,
        # as is an ANSI theme the picker no longer offers (D3).
        saved_theme = settings.load().get("theme")
        if isinstance(saved_theme, str) and saved_theme in pickable_themes(self):
            self.theme = saved_theme
        else:
            self.theme = "tokyo-night"
        self.root = root.resolve()
        # The mirror when ROOT is a remote root (D1): the TUI syncs it on a
        # timer and on `r`, off the main thread, and reads its liveness from
        # the remote's last sync. `_sync_error` is the previous sync's error,
        # so a persistent failure is announced once, not every 15 s.
        self.mirror = mirror
        self._sync_error = None
        self.exclude = tuple(exclude)
        self.use_cache = use_cache
        # Chosen BEFORE the app starts (see `run`): asking the terminal what
        # it supports needs it in raw mode, which Textual then owns.
        self.graphics = graphics
        self.graphics_note = graphics_note
        self.notify_mode = notify_mode
        self._hook = notify.Hook(on_event)
        self._last_discover = time.monotonic()
        self._force_discover = False
        # The events the JobsList raised during a scan, announced once when the
        # scan finishes rather than at each progress apply. The list's own
        # records hold each Job's last report and cache offset now, so the
        # worker hands them over as data and never writes them.
        self._pending_events: list = []
        self._last_cache_save = time.monotonic()
        # D10: the first scan in which every job is parsed writes the cache
        # once, without waiting for the 60 s timer -- that cold scan is the
        # expensive one to repeat after a restart.
        self._first_save_done = False
        # The loop and signals `on_mount` registered, for `on_unmount` (D10).
        self._signal_handlers: list[tuple[asyncio.AbstractEventLoop, int]] = []
        if mirror is not None:
            self.probe = mirror.probe(liveness, quiet_after=quiet_after)
        else:
            self.probe = make_probe(liveness, quiet_after=quiet_after)
        self.quiet_after = quiet_after
        # The jobs list owns the Job list, Search, Sort, the folds, the
        # selection and the derived rows (search, sort, D7, D8, D10); the
        # application is a thin adapter that paints its rows and themes them.
        self.jobs_list = JobsList()
        self.maximized = False
        self.side_width = SIDE_WIDTH_DEFAULT
        # How many overlays are open (D6): the geometry image is hidden while
        # any is, so `s`, `e`, `w` and `?` are readable over it. A count, not
        # a flag, because a prompt's dismiss callback runs while it is still
        # mounted and may open the next prompt before this one unmounts.
        self._overlays = 0
        # What each pane is currently SHOWING. Every widget update dirties the
        # widget and a dirty widget is a repaint, which over ssh is the whole
        # cost of a tick on which nothing actually changed -- so each of these
        # exists to let an unchanged pane be left alone entirely.
        self._rendered_rows: dict[str, tuple] = {}
        self._rendered_folders: dict[str, str] = {}
        self._rendered_text: dict[str, str] = {}
        self._detail = Coalescer(self, COALESCE_S, self.update_detail)
        # Held for the duration of a scan. Ticks are 3s apart but a scan can
        # outlast one on a big tree, and two of them would be mutating the
        # same JobState objects from two threads.
        self._scan_lock = threading.Lock()
        # What `_publish_view` last wrote, without its timestamp: a tick that
        # changed nothing must not rewrite the shared state file (D3).
        self._published: dict | None = None
        # Set on the way out, so a scan still unwinding does not write its
        # cost file back after `on_unmount` removed it (D3).
        self._exiting = False
        # How long the discovery at start took, until the first scan pass
        # reports it; and the last full pass's part of the scan file, which
        # every later pass repeats, because a pass 3 s later would otherwise
        # replace the only record of a discovery and of the finished jobs.
        self._startup_discover_s: float | None = None
        self._last_full_scan: dict | None = None
        # The last `selection_problem` answer for a (geometry atoms, selection)
        # pair, so the pane's edits and a redraw do not recompute every bond
        # (`selection_note`).
        self._note_cache: tuple | None = None
        # The agent's last `orcamon focus` (D1), published for the agent to
        # read back in the view file.
        self._last_focus: dict | None = None
        # The focus request being taken, held while its job is not parsed yet
        # (D9); `_check_focus` owns it from `take_focus` to `_finish_focus`.
        self._pending_focus: dict | None = None
        # Where `b` returns to: (label, selection, mode index) as they were
        # before the agent's last focus (D1). One level only, by decision.
        self._back: tuple | None = None

    # Thin forwards to the JobsList, so existing call sites (and the headless
    # TUI tests that read them) keep working unchanged while the list gains
    # one owner (D8, search, sort).
    @property
    def jobs(self) -> list[Job]:
        return self.jobs_list.jobs

    @jobs.setter
    def jobs(self, jobs: list[Job]) -> None:
        self.jobs_list.set_jobs(jobs)

    @property
    def selected_label(self) -> str | None:
        return self.jobs_list.selected

    @selected_label.setter
    def selected_label(self, label: str | None) -> None:
        self.jobs_list.selected = label

    @property
    def search_query(self) -> str:
        return self.jobs_list.query

    @search_query.setter
    def search_query(self, query: str) -> None:
        self.jobs_list.query = query

    @property
    def sort_column(self) -> str | None:
        return self.jobs_list.sort_column

    @sort_column.setter
    def sort_column(self, column: str | None) -> None:
        self.jobs_list.sort_column = column

    @property
    def sort_reverse(self) -> bool:
        return self.jobs_list.sort_reverse

    @sort_reverse.setter
    def sort_reverse(self, reverse: bool) -> None:
        self.jobs_list.sort_reverse = reverse

    @property
    def open_folders(self) -> set[str]:
        return self.jobs_list.open_folders

    @open_folders.setter
    def open_folders(self, folders: set[str]) -> None:
        self.jobs_list.open_folders = folders

    @property
    def _rows(self) -> list[jobtree.Row]:
        return self.jobs_list._rows

    @property
    def _shown_keys(self) -> set[str]:
        return self.jobs_list._shown_keys

    @property
    def _tree_paths(self) -> dict[str, str]:
        return self.jobs_list.tree_paths()

    @property
    def _tree_files(self) -> dict[str, str]:
        return self.jobs_list.shown_files()

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="side"):
                yield SearchField(placeholder="search label or file", id="search")
                yield JobTree(id="job_table")
                yield Static(id="summary")
                yield ConvergencePlot(id="chart")
            widget = {"herdr": HerdrGeometryImage, "kitty": KittyGeometryImage}.get(
                self.graphics, TextGeometry)
            yield widget(id="geometry")

    def _set_status_line(self, text: str) -> None:
        """Show the root or the mirror's sync state on the jobs pane's bottom
        border (D1), where the header's subtitle used to be. Before the pane
        is composed there is nothing to write it on; `sub_title` still holds
        it for anything that reads the app."""
        self.sub_title = text
        try:
            self.query_one("#job_table", JobTree).border_subtitle = text
        except NoMatches:
            pass

    def on_mount(self) -> None:
        # A TUI that died without cleaning up leaves view and focus files
        # naming a dead pid; take them before this one publishes its own (D4).
        try:
            steer.remove_stale()
        except OSError:
            pass
        discover_started = time.monotonic()
        refs = discover(self.root, self.exclude)
        self._startup_discover_s = time.monotonic() - discover_started
        self.jobs = [Job.from_ref(ref, self.root) for ref in refs]

        table = self.query_one("#job_table", JobTree)
        table.border_title = "jobs"
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_column("job", width=self._job_col_width(), key="job")
        table.add_column("status", width=STATUS_COL_WIDTH, key="status")
        if self.jobs:
            self.selected_label = self.jobs[0].label
            # The tree opens on the selected job: its branch open, every
            # other folder closed (D2, D10).
            entries = self._tree_entries()
            self.open_folders = set(jobtree.ancestors(self.jobs[0].label, entries))
        self._rebuild_rows()

        self.query_one("#geometry").border_title = self._geometry_title()
        # D3: with the backend's name no longer in the title, its note (the
        # images extra is what forces text) is said once, here.
        if self.graphics_note:
            self.notify(f"graphics: {self.graphics_note}", timeout=8)
        self.query_one("#summary", Static).border_title = "summary"
        self.query_one("#chart", ConvergencePlot).border_title = "convergence"

        table.focus()
        self.refresh_all()
        self.set_interval(REFRESH_SECONDS, self.refresh_all)
        self.set_interval(FOCUS_CHECK_S, self._check_focus)
        if self.mirror is not None:
            # The first sync fills the empty mirror the scan above ran on;
            # `_synced` asks for a rediscovery when it brought anything.
            self._set_status_line(f"{self.mirror.spec} · connecting")
            self._sync()
            self.set_interval(REMOTE_SYNC_S, self._sync)
        else:
            # No mirror: the subtitle names the tree this TUI watches (D9).
            self._set_status_line(str(self.root))
        # D7: a theme change re-themes what this app wrote from the palette.
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        # D10: a pane the multiplexer closes gets SIGHUP before Textual can
        # shut down cleanly; handle that and SIGTERM by saving and exiting.
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            for sig in (signal.SIGHUP, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, self._hang_up)
                except (NotImplementedError, RuntimeError, ValueError):
                    continue
                self._signal_handlers.append((loop, sig))

    def on_unmount(self) -> None:
        """A TUI that exits takes its own two files with it: a view file still
        on disk would name a pid that no longer answers (D4). It writes the
        cache first (D10): this is the last point at which the jobs are still
        here, and it is what a `run_test` or an ordinary quit reaches."""
        self._exiting = True
        if self.use_cache:
            self.save_cache(lock_timeout=1.0)
        for loop, sig in self._signal_handlers:
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError, ValueError):
                pass
        self._signal_handlers.clear()
        for path in (steer.view_path(), steer.focus_path(os.getpid()),
                     steer.scan_path()):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _hang_up(self) -> None:
        """SIGHUP/SIGTERM: the terminal (or the multiplexer) is going away,
        so there is no clean shutdown to save from later. Write the cache
        with a short lock timeout and exit (D10)."""
        if self.use_cache:
            self.save_cache(lock_timeout=1.0)
        self.exit()

    def _on_theme_changed(self, theme) -> None:
        """The theme's variables must be the new theme's before `_retheme`
        reads them (D7): a signal fires with the theme, but `theme_variables`
        only follows it on the next refresh, so re-theme after that."""
        self.call_after_refresh(self._retheme)

    def _retheme(self) -> None:
        """Every colour this app wrote came from the old palette, so forget
        what was rendered and render again (D7): the status cells, the folder
        counts, the summary, the chart's selected dot and the geometry pane's
        own frame. The chart's signature is cleared so the next `show_job`
        redraws instead of skipping."""
        self._rendered_rows.clear()
        self._rendered_folders.clear()
        self._rendered_text.clear()
        self.query_one("#chart", ConvergencePlot)._signature = None
        self._apply_scan()
        self.query_one("#geometry")._input.request()

    def cover_graphics(self, covered: bool) -> None:
        """Hide the geometry image while any pop-up is open (D6), and show it
        again once the last one closes. An overlay mounting or unmounting
        before the geometry pane exists is ignored."""
        self._overlays = max(0, self._overlays + (1 if covered else -1))
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            return
        geometry.set_covered(self._overlays > 0)

    def action_refresh_now(self) -> None:
        self._force_discover = True
        self.refresh_all()
        if self.mirror is not None:
            self._sync()

    def action_agent_back(self) -> None:
        """`b`: return to the job, atoms and mode that were on screen before
        the agent's last `orcamon focus` (D1). One level, by decision."""
        if self._back is None:
            self.notify("nothing to go back to")
            return
        label, selection, mode, group = self._back
        self._select_label(label)
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            # The pane can be gone while the app shuts down; `_back` stays,
            # so a pane that comes back still gets the return.
            return
        job = self.selected_job()
        if job is None or geometry.session.job is not job:
            # The scan held the job's lock, so the pane skipped the render;
            # keep `_back` and let the next press retry.
            self.notify("the job is being read; press b again")
            return
        self._back = None
        geometry.set_selection(selection)
        geometry.set_group(group)
        if mode is not None:
            geometry.show_mode(mode)
        else:
            geometry.clear_mode()

    def drafts_refused(self) -> str | None:
        """Why this pane refuses to preview or write an edit, or None (D11):
        a mirror cannot write on the machine that holds the jobs."""
        return self._mirror_refusal(
            "drafts are written on the machine that holds the jobs")

    def delete_refused(self) -> str | None:
        """Why this pane refuses to Delete, or None (delete): a mirror holds
        only a local copy, so deleting there would be undone by the next sync."""
        return self._mirror_refusal(
            "deleting would only change the local mirror, which the next sync restores")

    def _mirror_refusal(self, why: str) -> str | None:
        if self.mirror is None:
            return None
        return f"this TUI mirrors {self.mirror.spec}: {why}"

    def show_draft(self, inp_path, atoms, group=None) -> None:
        """Show a draft this TUI itself wrote, through the focus path and with
        the same atoms picked (D10); a move draft also carries the group that
        moved, so it is highlighted like the preview was (D5). An agent's
        waiting request is answered first, and the draft stays written: a
        person's `w` must never consume the answer an agent's `orcamon focus`
        waits for."""
        if self._pending_focus is not None:
            self.notify("draft written but not shown: an agent's focus request is waiting")
            return
        request = {
            "id": None, "file": str(inp_path), "atoms": list(atoms),
            "_since": time.monotonic(), "_own": True,
        }
        if group is not None:
            request["group"] = sorted(group)
        self._pending_focus = request
        self._check_focus()

    def focus_search(self) -> None:
        """`/`: put the cursor in the jobs pane's search box (search)."""
        self.query_one("#search", SearchField).focus()

    def clear_search(self) -> None:
        """`esc` in the search box: clear the query, keep any active sort,
        rebuild and give the table back the focus (search)."""
        field = self.query_one("#search", SearchField)
        if field.value:
            field.value = ""
        self.jobs_list.set_query("")
        self._rebuild_rows()
        self.query_one("#job_table", JobTree).focus()

    def clear_sort(self) -> None:
        """`esc` on the table: with a sort active, leave it, keeping any active
        search, and give the table the focus; with none, do nothing (sort)."""
        if self.sort_column is None:
            return
        self.jobs_list.clear_sort()
        self._rebuild_rows()
        self.query_one("#job_table", JobTree).focus()

    def cycle_sort(self, column: str) -> None:
        """The `s`/`a` keys and a header click: sort by `column` A→Z /
        needs-a-look-first, a second application reverses it, a third returns
        to the tree (sort). A sort that starts or reverses shows the top of
        the list -- the cursor, the scroll and the selected job move to the
        first row; leaving the sort keeps the selected job."""
        self._rebuild_rows(to_top=self.jobs_list.cycle_sort(column))

    def delete_selected(self, row: jobtree.Row | None) -> None:
        """`d`: confirm removing the selected row -- one file, or a folder with
        everything under it -- then remove it, drop its rows at once and rescan
        (delete). The folder's popup names the directory and how many files and
        Jobs it holds. A Job that may still be running is never deleted: its
        row, or a folder holding one, opens the warning-only popup instead. A
        remote root refuses outright, and a row whose path is no longer on disk
        says so and rescans. Nothing selected, an empty list or a row that
        names neither a Job nor a folder does nothing."""
        if row is None:
            return
        reason = self.delete_refused()
        if reason is not None:
            self.notify(reason)
            return
        path = jobtree.row_path(row, self.root, self._tree_paths, self._tree_files)
        if path is None:
            return
        if row.job is not None:
            job = next((one for one in self.jobs if one.label == row.job), None)
            if job is None or not os.path.lexists(path) or not _job_on_disk(job):
                self._nothing_to_delete()
                return
            if may_still_run(job):
                self.push_screen(DeletePrompt(
                    f"{job.label} may still be running ({job.status.value}): "
                    "not deleted", confirm=False))
                return
            message = f"delete {path}?"
        elif row.folder is not None:
            if path.is_symlink():
                # A link row: the link goes and nothing it points at is named,
                # walked or removed (delete).
                message = f"delete {path}?"
            elif path.is_dir():
                under = self._jobs_under(row.folder, parsed_only=False)
                running = [one for one in under if may_still_run(one)]
                if running:
                    self.push_screen(DeletePrompt(
                        f"{path}/: {len(running)} of its jobs may still be running: "
                        "not deleted", confirm=False))
                    return
                message = (f"delete {path}/ and everything in it "
                           f"({_files_under(path)} files, {len(under)} jobs)?")
            else:
                self._nothing_to_delete()
                return
        else:
            return

        def done(answer: bool | None) -> None:
            if not answer:
                return
            if row.folder is not None:
                self._delete_folder(path, row.folder)
            else:
                self._delete_file(path, row.job)

        self.push_screen(DeletePrompt(message), done)

    def _delete_file(self, path: Path, label: str) -> None:
        """Remove one file, then take its row off the list at once and rescan,
        so a Job that re-pointed at its input or vanished is shown; a file that
        could not be removed keeps its row (delete)."""
        failures = _remove_path(path)
        if not failures:
            self._apply_discovery([], {label})
        self.action_refresh_now()
        self._report_failures(failures)

    def _delete_folder(self, path: Path, folder: str) -> None:
        """Remove a folder row's directory and everything under it, then take
        its rows and the rows of the Jobs it held off the list at once and
        rescan (delete). Only `path` goes: an ancestor left empty by the
        removal stays. A `path` that is itself a symlink is unlinked -- the link
        goes and nothing it points at is walked or removed."""
        removed = {job.label for job in self._jobs_under(folder, parsed_only=False)}
        failures = _remove_path(path)
        self._apply_discovery([], removed)
        self.action_refresh_now()
        self._report_failures(failures)

    def _report_failures(self, failures: list[tuple[Path, str]]) -> None:
        """Say how many paths a Delete could not remove and the first reason,
        so a directory only partly removed is not silent (delete)."""
        if failures:
            self.notify(
                f"{len(failures)} path(s) could not be deleted: {failures[0][1]}",
                severity="error")

    def _nothing_to_delete(self) -> None:
        """A row whose target is no longer on disk, before the scan drops it:
        say there is nothing to Delete and rescan, rather than ask the person
        to confirm a path that does not exist (delete)."""
        self.notify("nothing to delete: it is already gone")
        self.action_refresh_now()

    def on_input_changed(self, event: Input.Changed) -> None:
        """Filter the jobs list as the person types in the search box; the
        geometry prompts' inputs are not the search box. The box's live value
        is read, so a change queued before `clear_search` does not put the
        cleared query back."""
        if event.input.id != "search":
            return
        if event.input.value == self.search_query:
            return
        self.search_query = event.input.value
        self._rebuild_rows()

    def _select_label(self, label: str) -> None:
        """Show `label`'s job, opening the folders above it first (D8), then
        moving the table cursor to its row: the agent names the job, and its
        row can have moved since the agent read the view file. A label that
        names no job in the list is ignored -- the pane keeps whatever it was
        showing (ADR-0002). A search that hides the job is cleared first, so
        the job a focus names is shown rather than filtered away (search)."""
        table = self.query_one("#job_table", JobTree)
        self.jobs_list.entries()
        if self.search_query and not jobtree.matches(
                label, self._tree_files.get(label, ""), self.search_query):
            self.clear_search()
        if self.jobs_list.select(label):
            self._rebuild_rows()
        try:
            table.move_cursor(row=table.get_row_index(label))
        except RowDoesNotExist:
            pass
        self.selected_label = label
        self.update_detail()

    def _check_focus(self) -> None:
        """Take an agent's `orcamon focus` request, if one waits, and show it
        (D1, D9). On a timer: the request file is claimed by a rename, so the
        CLI's own wait ends the moment the TUI has taken it, not when the
        person acknowledges it. A request naming a job that is not parsed yet
        is kept for FOCUS_WAIT_S and asks for one rescan, so a draft input the
        agent has just written can still be shown."""
        doc = self._pending_focus
        if doc is None:
            doc = steer.take_focus(os.getpid())
            if doc is None:
                return
            doc["_since"] = time.monotonic()
            self._pending_focus = doc
        path = Path(str(doc.get("file", ""))).resolve()
        if not path.is_relative_to(self.root):
            self._finish_focus(doc, False, f"{path} is outside the TUI's root {self.root}")
            return
        job = next((j for j in self.jobs if j.file.resolve() == path), None)
        if job is None or not job.parsed:
            if time.monotonic() - doc["_since"] >= FOCUS_WAIT_S:
                self._finish_focus(doc, False, f"{path} not found under {self.root} within 10 s")
                return
            if job is None and not doc.get("_rescan"):
                # The job may have appeared since the last discovery: ask for
                # one, and only one, so a draft input can be found.
                doc["_rescan"] = True
                self._force_discover = True
                self.refresh_all()
            return
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            # The pane can be gone while the app shuts down; the request
            # stays in `_pending_focus` and the next tick retries.
            return
        if "_back" not in doc:
            doc["_back"] = (self.selected_label, geometry.selection,
                            geometry.mode_index, geometry.group)
        self._select_label(job.label)
        if geometry.session.job is not job:
            # The scan holds the job's lock, so the render was skipped; the
            # next check retries with the request still pending.
            return
        chart = self.query_one("#chart", ConvergencePlot)
        notes = []
        for key, name in (("point", "point"), ("step", "scan step"), ("cycle", "cycle")):
            value = doc.get(key)
            if value is None:
                continue
            if not chart.select_point(**{key: value}):
                notes.append(f"{name} {value} is not on the chart, showing the newest")
        atoms = doc.get("atoms")
        if atoms:
            try:
                picked = parse_atom_list(" ".join(map(str, atoms)),
                                         len(geometry_shown(job, chart.selected_point())[0]))
            except ValueError as exc:
                notes.append(f"atoms not picked: {exc}")
            else:
                geometry.set_selection(picked)
        group = doc.get("group")
        if isinstance(group, list) and group:
            n = len(geometry_shown(job, chart.selected_point())[0])
            if all(isinstance(i, int) and 0 <= i < n for i in group):
                geometry.set_group(frozenset(group))
            else:
                notes.append(f"group not shown: an atom is out of range "
                             f"(the geometry has {n} atoms)")
        if doc.get("mode") is not None and not geometry.show_mode(doc["mode"]):
            notes.append(f"mode {doc['mode']} not shown: no such mode")
        self._back = doc["_back"]
        if doc.get("_own"):
            self.notify(f"showing the draft {job.label} (b goes back)", timeout=8)
        else:
            self.notify(f"agent: showing {job.label} (b goes back)", timeout=8)
        self._finish_focus(doc, True, "; ".join([f"showing {job.label}", *notes]))

    def _finish_focus(self, doc: dict, ok: bool, message: str) -> None:
        """Finish one `orcamon focus` request: publish the answer the CLI
        waits for in the view file (D9), warn the person when it could not be
        shown, and let the next request be taken. A draft shown through the
        TUI's own focus never answers an agent (D10): `_last_focus` is left
        alone, so a person's `w` cannot consume the agent's answer."""
        self._pending_focus = None
        own = doc.get("_own")
        if not own:
            self._last_focus = {"id": doc.get("id"), "ok": ok, "message": message}
        if not ok:
            prefix = "draft not shown" if own else "agent's focus not shown"
            self.notify(f"{prefix}: {message}", severity="warning", timeout=8)
        self.update_detail()

    def _geometry_title(self) -> str:
        """D3: the title names the view -- representation, fog, see-through,
        the mode -- and not the graphics backend that draws it."""
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            return "geometry"
        parts = [REPRESENTATION_NAMES[geometry.representation]]
        if geometry.fog:
            parts.append("fog")
        if geometry.see_through:
            parts.append("see-through")
        if geometry.mode_label:
            parts.append(geometry.mode_label)
        return f"geometry ({' · '.join(parts)})"

    def _job_col_width(self) -> int:
        """The job column's cell width: the side pane less the table's border
        and vertical scrollbar, the status column with its cell padding, and
        this column's own padding. The scrollbar's cells are reserved even
        while it is hidden, so a longer list cannot grow the table past its
        pane and push the status column's right edge under the bar (D5)."""
        padding = 2 * TABLE_CELL_PADDING
        return (self.side_width
                - TABLE_BORDER_WIDTH
                - TABLE_SCROLLBAR_WIDTH
                - (STATUS_COL_WIDTH + padding)
                - padding)

    def _set_side_width(self, width: int) -> None:
        limit = max(SIDE_WIDTH_MIN, min(SIDE_WIDTH_MAX, self.size.width - GEOMETRY_MIN_WIDTH))
        width = max(SIDE_WIDTH_MIN, min(width, limit))
        if width == self.side_width:
            return
        self.side_width = width
        side = self.query_one("#side")
        side.styles.width = width
        table = self.query_one("#job_table", JobTree)
        table.columns[ColumnKey("job")].width = self._job_col_width()
        table.refresh()
        self._rebuild_rows()

    def action_grow_side(self) -> None:
        self._set_side_width(self.side_width + SIDE_WIDTH_STEP)

    def action_shrink_side(self) -> None:
        self._set_side_width(self.side_width - SIDE_WIDTH_STEP)

    def action_toggle_maximize(self) -> None:
        """`m`: give the geometry the whole screen, or put the side back
        (D6). Focus follows the pane that survives: hiding the side would
        otherwise leave the hidden search box holding the keyboard."""
        self.maximized = not self.maximized
        self.screen.set_class(self.maximized, "maximized")
        if self.maximized:
            self.query_one("#geometry").focus()
        else:
            self.query_one("#job_table", JobTree).focus()

    def action_toggle_summary(self) -> None:
        """`S`: hide the summary so the job list grows into its rows (D6)."""
        self.screen.toggle_class("no-summary")

    def action_toggle_chart(self) -> None:
        """`C`: hide the convergence chart so the job list grows into its
        rows (D6)."""
        self.screen.toggle_class("no-chart")

    def action_show_keys(self) -> None:
        """`?`: the key panel (D10)."""
        self.push_screen(KeysPanel())

    def action_pick_theme(self) -> None:
        """`T`: choose the colour scheme, previewed as the highlight moves
        (D6). Enter saves the kept name; an unwritable config says so and
        keeps the theme anyway."""
        def chosen(name: str | None) -> None:
            if name is None:
                return
            try:
                settings.save({"theme": name})
            except OSError as exc:
                self.notify(f"the theme is used but not saved: {exc}",
                            severity="warning")

        self.push_screen(ThemePicker(), chosen)

    def refresh_all(self) -> None:
        self._scan(self.jobs_list.offsets())

    @work(thread=True, exclusive=True, group="sync")
    def _sync(self) -> None:
        """Bring a remote root's mirror up to date, off the main thread (D7).

        The progress callback and the outcome come back to the main thread.
        A failed sync changes only the status line and is announced once: the
        mirror keeps working with what the last complete sync left, so the
        screen stays usable while the connection is down."""
        try:
            result = self.mirror.sync(
                progress=lambda done, total: self.call_from_thread(self._mirror_progress))
        except remote.RemoteError as exc:
            self.call_from_thread(self._synced, str(exc), False)
            return
        self.call_from_thread(self._synced, None, result.changed)

    def _mirror_progress(self) -> None:
        # More bytes are in the mirror while the first sync of a big tree
        # still runs: rediscover so the jobs just arrived get rows.
        self._force_discover = True
        self.refresh_all()

    def _synced(self, error: str | None, changed: bool) -> None:
        """Show the last sync's outcome on the status line, and bring the
        table in line when the sync moved anything."""
        if error is not None:
            self._set_status_line(f"{self.mirror.spec} · sync failed: {error}")
            if self._sync_error is None:
                self.notify(error, title="remote sync failed", severity="error")
        else:
            self._set_status_line(f"{self.mirror.spec} · synced {time.strftime('%H:%M:%S')}")
            if changed:
                self._force_discover = True
                self.refresh_all()
        self._sync_error = error

    @work(thread=True, exclusive=True)
    def _scan(self, offsets: dict) -> None:
        """Read every job's new output, off the main thread.

        The first pass reads each job.out end to end -- 667 MB across this
        tree -- and it used to run on the main thread inside on_mount, so
        nothing appeared until it finished. Later passes are cheap, but only
        because nothing has usually been appended; a job writing hard, or a
        tree with big outputs, would stall the UI for as long as the parse
        took.

        The selected job is read first, so the job being looked at is ready
        before the rest, then the others by how much each has left to read --
        the tree's outputs run from 1 KB to 85 MB, so most rows fill almost at
        once and the few big ones last. Results are pushed to the table every
        PROGRESS_APPLY_S rather than only at the end.

        Nothing here writes the list: `offsets` is a snapshot the main thread
        handed in, and the parsed `(Label, JobReport)` results and the
        discovery pair cross back as plain data for the main thread to apply."""
        if not self._scan_lock.acquire(blocking=False):
            return  # a previous scan is still going; this tick can be skipped
        started = time.monotonic()
        discover_s: float | None = None
        read: list[tuple[str, float]] = []
        try:
            jobs = list(self.jobs)
            if self.use_cache:
                # Before the first read of each job, resume from its cache
                # entry: a finished job then costs a stat, not a parse. Done
                # before ordering, so the order sees what is really left.
                for job in jobs:
                    if not job.parsed and job.label not in offsets:
                        restored = cache.restore(job.state)
                        offsets[job.label] = job.state.offset if restored else -1
            removed = any(not _job_on_disk(job) for job in jobs)
            full = (self._force_discover or removed
                    or time.monotonic() - self._last_discover >= REDISCOVER_SECONDS)
            if full:
                self._force_discover = False
                discover_started = time.monotonic()
                new, gone = self._rediscover()
                discover_s = time.monotonic() - discover_started
                if new or gone:
                    self.call_from_thread(self._apply_discovery, new, gone)
            snapshot = self.probe.snapshot([job.state.path for job in jobs])
            selected = self.selected_job()
            order = sorted(jobs, key=lambda j: (j is not selected, j.pending_bytes()))
            last_apply = time.monotonic()
            batch = []
            for job in order:
                # A finished, failed or stopped job only changes if it is
                # re-run, and `update_job` notices a replaced file whenever it
                # is next read -- so between rediscoveries it is not stat'ed.
                if not full and job.parsed and job.status in TERMINAL:
                    continue
                job_started = time.monotonic()
                job.refresh(lookup(snapshot, self.probe, job.state.path, job.state.stem,
                                   program=job.state.program),
                            quiet_after=self.quiet_after)
                report = build_report(job)
                read.append((job.label, time.monotonic() - job_started))
                batch.append((job.label, report))
                if time.monotonic() - last_apply >= PROGRESS_APPLY_S:
                    self.call_from_thread(self._apply_scan, list(batch))
                    batch = []
                    last_apply = time.monotonic()
            if self.use_cache and time.monotonic() - self._last_cache_save >= CACHE_SAVE_S:
                self.save_cache(offsets)
            if (self.use_cache and not self._first_save_done
                    and jobs and all(job.parsed for job in jobs)):
                # D10: the first scan that read every job is the expensive
                # one; write it now rather than risk a pane closing in the
                # 60 s before the timer's first save.
                self.save_cache(offsets)
                self._first_save_done = True
            # The first pass follows the discovery at start and reads every
            # job, so it is reported as a full pass with that discovery's time.
            startup, self._startup_discover_s = self._startup_discover_s, None
            if startup is not None and not full:
                full, discover_s = True, startup
            self._publish_scan(started, full, discover_s, read)
        finally:
            self._scan_lock.release()
        self.call_from_thread(self._apply_scan, batch, True)
        self.call_from_thread(self._apply_offsets, dict(offsets))

    def _publish_scan(self, started: float, full: bool, discover_s: float | None,
                      read: list[tuple[str, float]]) -> None:
        """Publish what this scan pass cost, so an agent can answer "why is
        the TUI slow?" without a profiler: the pass's wall time, the
        discovery's, and every job it read with its parse time, slowest
        first. A job the pass skipped is absent. `last_full` repeats those
        four values of the last full pass -- the first pass, or one that
        rediscovered the tree -- since only a full pass has a discovery and
        the finished jobs, and the next pass follows seconds later. Written
        atomically beside the view file, by this TUI alone, after each pass
        (D3). A pass still unwinding as the TUI exits writes nothing:
        `on_unmount` has already removed the file, and a stale one would name
        a dead pid."""
        if self._exiting:
            return
        cost = {
            "updated_unix_s": time.time(),
            "pass_s": time.monotonic() - started,
            "discover_s": discover_s,
            "jobs": [{"job": label, "parse_s": seconds}
                     for label, seconds in sorted(read, key=lambda item: item[1],
                                                  reverse=True)],
        }
        if full:
            self._last_full_scan = cost
        doc = {
            "schema": 1,
            "pid": os.getpid(),
            "root": str(self.root),
            "updated_unix_s": cost["updated_unix_s"],
            "pass_s": cost["pass_s"],
            "full": full,
            "discover_s": discover_s,
            "jobs": cost["jobs"],
            "last_full": self._last_full_scan,
        }
        try:
            steer.write_json(steer.scan_path(), doc)
        except OSError:
            # A read-only state directory must not stop the TUI.
            pass

    def _rediscover(self) -> tuple[list, set]:
        """Find jobs that appeared since launch and those whose directory or
        input is no longer on disk (ADR-0002). Runs in the scan thread and
        returns the new Jobs and the removed Labels as plain data; the main
        thread applies them to the list, which is mutated only there."""
        self._last_discover = time.monotonic()
        refs = discover(self.root, self.exclude)
        known = {job.label for job in self.jobs}
        current = {ref.label for ref in refs}
        by_label = {job.label: job for job in self.jobs}
        for ref in refs:
            job = by_label.get(ref.label)
            if job is not None and ref.log != job.state.log_name:
                # A run's log may have appeared since the job was built; read
                # the file discovered now, not the one it had (D2).
                job.set_log(ref.log)
        new = [Job.from_ref(ref, self.root) for ref in refs if ref.label not in known]
        removed = known - current
        return new, removed

    def _tree_entries(self) -> list[tuple[str, str]]:
        """Every job's `(label, tree_path)`, for `jobtree` (D8). Delegates to
        the JobsList, which also records each job's path and shown file."""
        return self.jobs_list.entries()

    def _jobs_under(self, folder: str, parsed_only: bool = True) -> list[Job]:
        """The jobs a folder row counts (D9): parsed ones still on disk. With
        `parsed_only` False, every job under the folder, which is what the
        folder row's Delete names and removes (delete)."""
        return self.jobs_list.jobs_under(folder, parsed_only)

    def _row_cells(self, row: jobtree.Row, jobs: dict[str, Job]) -> tuple:
        """The status cell of one tree row (D5): a job's cached short status,
        or the folder's count of its most severe kind."""
        if row.job is None:
            if row.is_open and row.holds_file:
                # D10: the file row below carries the status.
                return (Text(""),)
            return (_folder_status(self._jobs_under(row.folder), theme_palette(self)),)
        job = jobs[row.job]
        if job.parsed and job.label in self._rendered_rows:
            status = self._rendered_rows[job.label][0]
            return (Text(status, style=_status_style(job, theme_palette(self))),)
        return (Text(READING, style=READING_STYLE),)

    def _cursor_key(self) -> str | None:
        """The key of the row under the cursor, for keeping it across a
        rebuild (D8). A highlight delivered while the pane is unmounting
        finds no table, and has no row to name."""
        try:
            table = self.query_one("#job_table", JobTree)
        except NoMatches:
            return None
        try:
            return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        except CellDoesNotExist:
            return None

    def _restore_cursor(self, table: JobTree, remembered: str | None) -> None:
        """Put the cursor back on `remembered`, or on the nearest ancestor
        folder row a fold still shows it under (D8)."""
        if remembered is None:
            return
        entries = self._tree_entries()
        if remembered.startswith("dir:"):
            above = jobtree.folder_ancestors(remembered[4:], entries)
        else:
            above = jobtree.ancestors(remembered, entries)
        targets = [remembered]
        targets += ["dir:" + ancestor for ancestor in reversed(above)]
        for key in targets:
            try:
                table.move_cursor(row=table.get_row_index(key))
                return
            except RowDoesNotExist:
                continue

    def _restore_selection(self, table: JobTree) -> None:
        """In the flat list, keep the selected job's row under the cursor, or
        the first row when the query filtered it out (search)."""
        if self.selected_label is not None:
            try:
                table.move_cursor(row=table.get_row_index(self.selected_label))
                return
            except RowDoesNotExist:
                pass
        if self._rows and self._rows[0].job is not None:
            self.selected_label = self._rows[0].job
            table.move_cursor(row=0)
            self.update_detail()

    def _sort_marker(self, column: str) -> str:
        """The ▲/▼ marker an active sort column's header carries (sort)."""
        if self.sort_column != column:
            return ""
        return "▼" if self.sort_reverse else "▲"

    def _update_headers(self, table: JobTree) -> None:
        """Write the ▲/▼ marker into the active column's header (sort).

        `clear()` above dropped the header caches, so the next render reads
        the new label."""
        for key in ("job", "status"):
            table.columns[ColumnKey(key)].label = Text(key + self._sort_marker(key))

    def _rebuild_rows(self, to_top: bool = False) -> None:
        """Rebuild the visible list after a fold, a search or a sort
        (D7, D8, search, sort).

        `clear()` keeps the two columns (`columns=False` is its default).
        A job a fold hides keeps its cells in `_rendered_rows`, so opening
        the folder shows current data without a rescan; the cursor returns
        to the row it was on, or to the folder that now hides it. While a
        search or a sort is active the rows are the flat list and the cursor
        follows the selected job, or the first row when it is absent. A sort
        that starts or reverses (`to_top`) instead shows row 0 at the top and
        follows its job (sort); a search and a sort's leaving keep the
        selection-preserving path."""
        table = self.query_one("#job_table", JobTree)
        remembered = self._cursor_key()
        table.clear()
        self._update_headers(table)
        self.jobs_list.rows(self._job_col_width())
        self._rendered_folders = {}
        jobs = {job.label: job for job in self.jobs}
        for row in self._rows:
            cells = self._row_cells(row, jobs)
            if row.job is None:
                self._rendered_folders[row.key] = cells[0].plain
            table.add_row(row.text, *cells, key=row.key)
        if to_top and self._rows:
            table.move_cursor(row=0)
            table.scroll_y = 0
            if self._rows[0].job is not None:
                self.selected_label = self._rows[0].job
                self.update_detail()
        elif self.search_query or self.sort_column:
            self._restore_selection(table)
        else:
            self._restore_cursor(table, remembered)

    def open_folder(self, folder: str) -> None:
        if self.jobs_list.open_folder(folder):
            self._rebuild_rows()

    def close_folder(self, folder: str) -> None:
        if self.jobs_list.close_folder(folder):
            self._rebuild_rows()

    def toggle_folder(self, folder: str) -> None:
        if self.jobs_list.toggle_folder(folder):
            self._rebuild_rows()

    def open_all_folders(self) -> None:
        if self.jobs_list.open_all_folders():
            self._rebuild_rows()

    def close_all_folders(self) -> None:
        if self.jobs_list.close_all_folders():
            self._rebuild_rows()

    def _refresh_folder_rows(self, table: JobTree) -> None:
        """Keep each shown folder row's count of what needs a look below it
        current, writing only a cell whose text changed (D9)."""
        for row in self._rows:
            if row.job is not None:
                continue
            if row.is_open and row.holds_file:
                status = Text("")  # D10: the file row below carries the status
            else:
                status = _folder_status(self._jobs_under(row.folder), theme_palette(self))
            if self._rendered_folders.get(row.key) == status.plain:
                continue
            self._rendered_folders[row.key] = status.plain
            table.update_cell(row.key, "status", status, update_width=False)

    def _successor_label(self, removed: set) -> str | None:
        """The job row the cursor moves to when the selected job is removed
        (ADR-0002): the next job row still in the pane, else the previous,
        else None for the placeholder."""
        return self.jobs_list.successor(removed)

    def _apply_discovery(self, new: list, removed: set) -> None:
        """Apply a discovery pair on the main thread (ADR-0002). A removed job
        takes its row and its one list record with it; when it was the selected
        job, the selection moves to its neighbour so the panes never keep
        drawing a job that is not there."""
        selected_removed = self.selected_label in removed
        successor = self._successor_label(removed) if selected_removed else None
        for label in removed:
            # The repaint cache is the widget's own; the list drops the Job's
            # one record (and its report and offset) itself.
            self._rendered_rows.pop(label, None)
        self.jobs_list.apply_discovery(new, removed)
        if selected_removed:
            self.selected_label = successor
        if new:
            # D10: a job discovered later opens its own folder at once.
            entries = self._tree_entries()
            for job in new:
                own = jobtree.own_folder(job.label, entries)
                if own is not None:
                    self.open_folders.add(own)
        self._rebuild_rows()
        if removed:
            if successor is not None:
                self._select_label(successor)
            else:
                self.update_detail()

    def _announce(self, raised: list) -> None:
        """Tell the person: the terminal's own notification (bell, OSC 9/777
        -- through ssh, and through tmux with passthrough on), the
        `--on-event` hook, and a toast in the app itself."""
        driver = self._driver
        for event in raised:
            seq = notify.sequences(event, self.notify_mode)
            if seq and driver is not None:
                driver.write(seq)
            self._hook(event)
            severity = "error" if event.status in ("failed", "stopped") else "warning" if event.kind == "flag" else "information"
            self.notify(event.text, severity=severity, timeout=8)
    def save_cache(self, offsets: dict | None = None,
                   lock_timeout: float | None = None) -> None:
        """Write every job whose output was read since its last save. From
        the scan thread (which holds no job lock between jobs), or at exit
        with `lock_timeout` so a scan still unwinding cannot hang the quit.
        `offsets` is the scan's own snapshot of what each Job's cache was last
        written at; at exit it comes fresh from the JobsList's records."""
        if offsets is None:
            offsets = self.jobs_list.offsets()
        for job in self.jobs:
            if not job.parsed or job.state.offset == offsets.get(job.label):
                continue
            if not job.lock.acquire(timeout=-1 if lock_timeout is None else lock_timeout):
                continue
            try:
                if cache.save(job.state):
                    offsets[job.label] = job.state.offset
            finally:
                job.lock.release()
        self._last_cache_save = time.monotonic()

    def _apply_scan(self, batch=(), final: bool = False) -> None:
        """Apply a batch of scan results on the main thread and repaint the
        status cells. The JobsList returns the events the batch raised; they
        are announced once, when `final` says the scan is done."""
        raised = self.jobs_list.apply_scan(batch)
        if raised:
            self._pending_events.extend(raised)
        table = self.query_one("#job_table", JobTree)
        for job in self.jobs:
            if not job.parsed:
                continue  # still showing READING from add_row
            # D5: the list carries the short status; the summary has the
            # cycles, the negative eigenvalues and the wall time.
            cells = (jobtree.status_short(job.status.value, bool(job.flags)),)
            # This was rewritten every tick regardless of whether anything had
            # moved -- on this tree that is 15 jobs x 1 cell with, typically,
            # zero jobs whose data had actually changed, and each update_cell
            # repaints the whole table.
            changed = self._rendered_rows.get(job.label) != cells
            # Recorded for every job, but written only when its row is shown
            # (D7): a fold hides rows, not the data a later open needs.
            self._rendered_rows[job.label] = cells
            if not changed or job.label not in self._shown_keys:
                continue
            table.update_cell(
                job.label,
                "status",
                Text(cells[0], style=_status_style(job, theme_palette(self))),
                update_width=False,
            )
        # A job that started and gained its log now names a different file
        # (D9): its row shows a stale tree path until the tree is rebuilt.
        recorded = self._tree_files
        if any(job.shown_file != recorded.get(job.label) for job in self.jobs):
            self._rebuild_rows()
        self._refresh_folder_rows(table)
        self.update_detail()
        if final and self._pending_events:
            announced, self._pending_events = self._pending_events, []
            self._announce(announced)

    def _apply_offsets(self, offsets: dict) -> None:
        """Record the cache offset each Job was last written at or restored
        from, so a later scan's snapshot knows what a save may skip."""
        self.jobs_list.set_offsets(offsets)

    def _show_text(self, widget: Static, text: str) -> None:
        """Update a Static only when its content actually differs."""
        if self._rendered_text.get(widget.id) == text:
            return
        self._rendered_text[widget.id] = text
        widget.update(text)

    def selected_job(self) -> Job | None:
        for job in self.jobs:
            if job.label == self.selected_label:
                return job
        return None

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        key = event.row_key.value
        # A folder row is not a job (D7, D8): the detail panes stay on the
        # last job, and only a job row moves the selection. Compare with the
        # row the cursor is actually on: a rebuild clears the table, and
        # adding its first row to the empty table posts a transient highlight
        # for that row before `_restore_cursor` has moved the cursor back --
        # without this, a fold with a job at row 0 would select it and drag
        # the panes off the last job (D8).
        if (key is not None and not key.startswith("dir:")
                and key == self._cursor_key()):
            self.selected_label = key
        # Coalesced: scrolling the job list with a held arrow key would
        # otherwise rebuild the summary, the convergence table, the whole
        # output tail and the chart once per key repeat.
        self._detail.request()

    def update_detail(self) -> None:
        job = self.selected_job()
        if job is None:
            self._render_detail(None)
            return
        if not job.parsed:
            # First read still going: show that, and leave the half-built
            # state alone. The scan's next apply comes back here.
            self._render_detail(None, placeholder=f"[b]{job.label}[/b]\n[dim]{READING}[/dim]")
            return
        # A tick's re-read of this job is in progress: skip rather than wait
        # (the UI thread must never block on the scan). The scan re-renders
        # when it finishes.
        if not job.lock.acquire(blocking=False):
            return
        try:
            self._render_detail(job)
        finally:
            job.lock.release()

    def _render_detail(self, job: Job | None, placeholder: str = "No job selected") -> None:
        try:
            summary = self.query_one("#summary", Static)
            chart = self.query_one("#chart", ConvergencePlot)
            geometry = self.query_one("#geometry")
        except NoMatches:
            # A coalesced update can fire after the screen is torn down.
            return

        chart.show_job(job)
        point = chart.selected_point()
        if geometry.drop_stale_draft(job, point):
            self.notify("draft discarded: the pane no longer shows the geometry "
                        "it was made on", severity="warning")
        geometry.show_job(job, point)
        self._title_geometry(geometry, job, point)

        if job is None:
            self._show_text(summary, placeholder)
            self._publish_view(None, None)
            return

        report = build_report(job)
        palette = theme_palette(self)
        # The key is the themed markup, not the renderable: it changes with
        # either the rows or the palette, which is exactly when the summary
        # must be replaced (D7). The plain text alone would not.
        shown = themed_markup(render_summary_markup(report), palette)
        if self._rendered_text.get("summary") != shown:
            self._rendered_text["summary"] = shown
            summary.update(summary_renderable(summary_lines(report), palette))
        self._publish_view(job, point)

    def selection_note(self, atoms, selection) -> str | None:
        """The refusal `set_value` would give for `selection` on `atoms`, or
        None when it is fine -- cached by the atom list and the picks (D12),
        so the pane's `e`/`+`/`-` and a redraw do not each rerun the whole
        edit, and a `+` press computes the bonds of the geometry it starts
        from once.

        The cache holds the atom LIST, not its id, because an id can be
        reused by a superseded geometry."""
        cached = self._note_cache
        if cached is not None and cached[0] is atoms and cached[1] == selection:
            return cached[2]
        note = geometry_edit.selection_problem(atoms, selection)
        self._note_cache = (atoms, selection, note)
        return note

    def _publish_view(self, job: Job | None, point) -> None:
        """Write what the TUI is showing to the shared state file (D3), so an
        agent's `orcamon view` can read which job, which geometry and which
        atoms the person means. Called from `_render_detail`, the one path
        every change on screen goes through.

        The document is compared with the last one written: a tick that
        changed nothing must not rewrite the file, or the newest live TUI
        would be the one whose timestamp merely moved."""
        try:
            chart = self.query_one("#chart", ConvergencePlot)
            geometry = self.query_one("#geometry")
        except NoMatches:
            # A last render can fire after the screen is torn down: nothing
            # is on screen to publish.
            return
        doc = {
            "schema": steer.STEER_SCHEMA,
            "pid": os.getpid(),
            "host": steer.host_name(),
            "root": str(self.root),
            "job": None,
            "geometry": None,
            "mode": None,
            "selection": [],
            "measurement": None,
            "group": [],
            "as_xyz": None,
            "as_select": None,
            "atoms_shown": None,
            "selection_atoms": [],
            "as_measure": None,
            "as_edit": None,
            "as_build": None,
            "selection_note": None,
            "draft": None,
            "qm_change": None,
            "as_derive": None,
            "focus": self._last_focus,
        }
        if geometry.draft is not None:
            doc["draft"] = {"action": geometry.draft.action}
        if job is not None:
            atoms, shown = geometry_shown(job, point)
            following = chart.following
            args = steer.geometry_address(shown, following)
            file = str(job.file)
            doc["job"] = {"label": job.label, "file": file}
            where = describe_point(shown) or "latest"
            provisional = getattr(shown, "provisional", False)
            if provisional:
                # ADR 0008: what is drawn is not a result, and the agent
                # reading this is told so in the same words the pane uses.
                where += " · provisional (not a result)"
            doc["geometry"] = {
                "shown": where,
                "following": following,
                "args": args,
            }
            doc["as_xyz"] = shlex.join(["orcamon", "geom", file, *args])
            doc["atoms_shown"] = len(atoms)
            doc["selection_atoms"] = [
                {"atom": i, "element": atoms[i][0] if 0 <= i < len(atoms) else None}
                for i in geometry.selection
            ]
            if 2 <= len(geometry.selection) <= 4 and all(
                    0 <= i < len(atoms) for i in geometry.selection):
                doc["as_measure"] = shlex.join(
                    ["orcamon", "measure", file, *(str(i) for i in geometry.selection), *args])
                flag = {2: "--set-distance", 3: "--set-angle",
                        4: "--set-dihedral"}[len(geometry.selection)]
                doc["as_edit"] = shlex.join(
                    ["orcamon", "edit", file, flag,
                     *(str(i) for i in geometry.selection), "VALUE", *args,
                     "--draft", "DIR"])
                picked = tuple(geometry.selection)
                doc["selection_note"] = self.selection_note(atoms, picked)
            if 1 <= len(geometry.selection) <= 2 and all(
                    0 <= i < len(atoms) for i in geometry.selection):
                # D2: the person's picks are the build's --at; the agent
                # copies this line and fills in FRAGMENT and DIR.
                doc["as_build"] = shlex.join(
                    ["orcamon", "build", file, "--at",
                     *(str(i) for i in geometry.selection), "--fragment", "FRAGMENT",
                     *args, "--draft", "DIR"])
            if geometry.mode_index is not None:
                mode = vibrations.find_mode(job.state, geometry.mode_index)
                if mode is not None:
                    doc["mode"] = {"index": mode.index, "cm1": mode.cm1}
            doc["selection"] = list(geometry.selection)
            doc["group"] = sorted(geometry.group)
            chosen = geometry.group or frozenset(geometry.selection)
            if chosen:
                doc["as_select"] = shlex.join(
                    ["orcamon", "select", file, "--atoms",
                     selection.cli_ranges(chosen), *args])
            if 2 <= len(geometry.selection) <= 4:
                try:
                    kind, value = measure(atoms, geometry.selection)
                except ValueError:
                    kind = None
                if kind is not None:
                    doc["measurement"] = {
                        "kind": kind,
                        "value": round(value, 4),
                        "unit": "angstrom" if kind == "distance" else "degree",
                    }
            if geometry.layer_change is not None:
                before, after = geometry.layer_change
                doc["qm_change"] = {"before": sorted(before), "after": sorted(after)}
                doc["as_derive"] = shlex.join(
                    ["orcamon", "derive", file, "--qm-atoms",
                     selection.cli_ranges(after), *args, "--draft", "DIR"])
            if provisional:
                # No command may stand for a provisional geometry: `--point`
                # is refused for it, and a command without an address would
                # answer for the job's input geometry -- another structure
                # than the one drawn. The agent is told what is shown, and
                # nothing addresses it until the run ends (ADR 0008).
                for key in doc:
                    if key.startswith("as_"):
                        doc[key] = None
        if doc != self._published:
            doc["updated_unix_s"] = time.time()
            try:
                steer.write_json(steer.view_path(), doc)
            except OSError:
                # A read-only state directory must not stop the TUI.
                pass
            self._published = {k: v for k, v in doc.items() if k != "updated_unix_s"}

    def _title_geometry(self, geometry, job: Job | None, point) -> None:
        """Say WHICH geometry the pane is drawing -- and, when the requested
        one had no coordinates printed or printed only a multilayer job's QM
        subsystem, that it is drawing another -- and what the atoms the
        person picked measure on it, plus the preview's action while one is
        live (D7). The bottom border names the job the pane
        draws, so a maximized pane still names its file (D3)."""
        _, shown = geometry_shown(job, point)
        atoms = geometry._atoms_for(job, point)
        title = self._geometry_title()
        where = describe_point(shown)
        if point is not None and shown is not point:
            asked = describe_point(point)
            if getattr(point, "atoms", None):
                where = f"{asked}: subsystem only, showing {where or 'none'}"
            else:
                where = f"{asked}: not printed, showing {where or 'none'}"
        if where:
            title += f" · {where}"
        picked = describe_measurement(atoms, geometry.selection)
        if picked:
            title += f" · {picked}"
        if geometry.group:
            title += f" · group {len(geometry.group)}"
        draft = geometry.draft
        if draft is not None:
            title += f" · DRAFT {draft.action}"
            new = len(draft.result.new_bonds)
            if new:
                title += f" · {new} NEW BOND{'S' if new != 1 else ''}"
            title += " · +/- nudge, w write, esc discard"
        change = geometry.layer_change
        if change is not None:
            title += (f" · QM {len(change[0])} → {len(change[1])} · "
                      "w writes · esc drops")
        if job is not None and paths.live_path(job) is not None:
            # ADR 0008: what the pane draws for a running CREST search is not
            # a result, and the border always says so -- at the end, so no
            # measurement or group can come after it.
            title += " · running · provisional (not a result)"
        if geometry.border_title != title:
            geometry.border_title = title
        label = job.label if job is not None else ""
        if geometry.border_subtitle != label:
            geometry.border_subtitle = label


def run(root: Path, args=None) -> None:
    """Watch every ORCA job (every `<stem>.inp`) under `root`. `args` is the
    parsed `orcamon tui` command line, when there is one."""
    graphics, note = graphics_probe.choose(getattr(args, "graphics", "auto"))
    app = MonitorApp(
        root,
        liveness=getattr(args, "liveness", "auto"),
        quiet_after=getattr(args, "quiet_after", QUIET_AFTER_S),
        exclude=tuple(getattr(args, "exclude", ()) or ()),
        use_cache=not getattr(args, "no_cache", False),
        graphics=graphics, graphics_note=note,
        notify_mode=getattr(args, "notify", "all"),
        on_event=getattr(args, "on_event", None),
        mirror=getattr(args, "mirror", None),
    )
    app.run()
