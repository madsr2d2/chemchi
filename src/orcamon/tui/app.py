from __future__ import annotations

import asyncio
import math
import os
import re
import shlex
import signal
import struct
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from rich.color import ColorType
from rich.console import Group
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import constants as textual_constants
from textual import work
from textual.app import App, ComposeResult
from textual.color import Color
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.content import Content
from textual.css.query import NoMatches
from textual.driver import Driver
from textual.events import (Click, Key, MouseDown, MouseScrollDown, MouseScrollLeft,
                            MouseScrollRight, MouseScrollUp, Resize)
from textual.geometry import Region
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import DataTable, Input, OptionList, Static
from textual.widgets.data_table import CellDoesNotExist, ColumnKey, RowDoesNotExist
from textual.widgets.option_list import Option
from textual_plotext import PlotextPlot

from ..core import cache, cheap, paths, remote, selection, steer, vibrations
from ..core.commandjob import job_file
from ..core.crestlog import crest_progress
from ..core.discovery import Listing, discover
from ..core.draft import (
    DraftError, default_draft_dir, finish_draft, keyword_line, load_written, write_draft,
)
from ..core.geometry import (
    REPRESENTATIONS, REPRESENTATION_NAMES, View, bonds, camera_basis,
    describe_measurement, measure, parse_atom_list, pick_atom, principal_axes,
    toggle_selection, view_along,
)
from ..core.job import InputText, Job
from ..core.liveness import QUIET_AFTER_S, lookup, make_probe, resolved
from ..core.parser import HISTORY_LEN, Program
from ..core import bondorders
from ..core.report import (
    STATUS_STYLE, Line, build_report, describe_point,
    geometry_shown, render_summary_markup, status_style_for, summary_lines,
)
from ..core.status import TERMINAL, Status, may_still_run
from ..core.units import EH_TO_KJ_PER_MOL
from ..shared import geometry_text, skillcheck
from . import jobtree, notify, pairview, settings
from .editsession import PAIR_REFUSAL, EditSession, Outcome
from .jobslist import JobsList

REFRESH_SECONDS = 3.0

# How often a remote root's mirror is brought up to date while the TUI runs
# (D7). `r` syncs at once; the periodic sync is started as a worker, so the
# screen never blocks on ssh.
REMOTE_SYNC_S = 15.0

# How often a scan in progress pushes what it has so far to the table, so the
# rows fill while the first scan reads every job.out end to end. An idle scan
# finishes well inside this and still writes once (ADR-0048).
PROGRESS_APPLY_S = 0.25

# How often the scan thread writes changed jobs to the state cache. It also
# writes on exit; this bounds what a killed TUI loses.
CACHE_SAVE_S = 60.0

READING = "reading…"
READING_STYLE = "dim italic"

# How long a notice the status line carries stays up before the line returns
# to its resting content, unless the next key that raises no notice clears it
# first. Tests shorten it.
STATUS_MESSAGE_S = 5.0

# The status line's style per severity. Information is the line's own; a
# warning and an error have to be told apart at a glance.
STATUS_STYLES = {
    "information": "",
    "warning": "bold yellow",
    "error": "bold red",
}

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
# Below these terminal heights the side column takes the compact layout
#: 30 rows is search 1 + an eleven-row jobs list (eight job rows below
# its border and header) + an eight-row summary + a ten-row chart, and 24 is
# the first height where the compact chart and a six-row summary still fit
# beside that list.
COMPACT_BELOW_ROWS = 30
TINY_BELOW_ROWS = 24
GEOMETRY_MIN_WIDTH = 40

ROTATE_STEP_DEG = 5.0

# Window over which repeated input is folded into one action. Long enough to
# swallow a held key's repeat rate, short enough that a single press still
# feels immediate -- which it is, because the first press of a burst is acted
# on at once (see Coalescer). The jobs list uses this fixed window; the
# geometry pane takes its window from its frame pacer instead.
COALESCE_S = 0.12

# How often the TUI looks for an agent's `orcamon focus` request, and how long
# a request naming a job that is not parsed yet is kept while one rescan runs
# (D9): a focus is taken without confirmation, and `b` returns the person to
# where they were before the agent's last one.
FOCUS_CHECK_S = 0.5
FOCUS_WAIT_S = 10.0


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


# One braille sub-dot per point: a whole-cell marker quantises a 16-row chart
# to about a tenth of its range per row, and near-equal energies merge.
POINT_MARKER = "braille"
# The modes whose points are a path -- an IRC, an NEB, a finished CREST
# ensemble, a running CREST search or an ORCA-DOCKER pose set -- rather than
# the job's own cycle history. Module-level so every method of
# `ConvergencePlot` can branch on it by name.
PATH_MODES = ("irc", "neb", "ensemble", "docker", "live")


def geometry_energy(chart, job, point, shown):
    """The Geometry energy the border and the view document quote, with its
    value relative to the chart's baseline, the baseline's words and ORCA's
    label.

    The energy belongs to the geometry the pane DRAWS: the borrowed earlier
    point when the scrubbed-to one printed no coordinates, and never the
    job's final energy. A file geometry the pane draws carries no energy. The
    one exception is a multilayer point whose printed block was only the QM
    subsystem: the pane draws the whole system from a file, but its energy is
    still that cycle's. A path point keeps ORCA's or the file's own dE; every
    other mode's dE is its height above the chart's baseline. Everything is
    None when the energy is unknown, so no stale number is quoted.
    """
    if job is None:
        return None, None, None, None
    source = shown
    if point is not None and shown is not point and getattr(point, "atoms", None):
        source = point
    if source is None:
        source = point
    energy = getattr(source, "energy", None)
    if energy is None:
        return None, None, None, None
    base, words = chart.baseline
    label = getattr(source, "energy_label", None)
    if isinstance(source, paths.PathPoint):
        # A path point's relative value is ORCA's or the file's own dE, not a
        # subtraction done here; its baseline's own energy is not needed.
        if words is None:
            return energy, None, None, label
        return energy, source.de_kj_mol, words, label
    if base is None:
        return energy, None, None, label
    return energy, (energy - base) * EH_TO_KJ_PER_MOL, words, label


def energy_segment(energy, de, words, label) -> str:
    """The border's energy segment: the absolute energy in Eh, ORCA's label
    when the geometry has one, and -- only when both the point's energy and a
    baseline are known -- the signed height above the baseline in kJ/mol.
    A value that rounds to zero reads `+0.0`, never `-0.0`."""
    if energy is None:
        return ""
    text = f"{energy:.6f} Eh"
    if label:
        text += f" ({label})"
    if de is not None and words:
        value = 0.0 if abs(de) < 0.05 else de
        text += f" · {value:+.1f} kJ/mol from {words}"
    return text


class ConvergencePlot(PlotextPlot):
    """Energy per geometry -- one dot each -- or, for a job with only one
    geometry, its SCF iterations.

    Energies are drawn as dE, in kJ/mol, from the first point plotted: absolute
    energies differ in the fifth significant figure, which a terminal axis
    cannot label. A relaxed scan is drawn as its PROFILE by default, one dot
    per scan step (the step's latest geometry, against the scanned coordinate's
    value for a one-parameter scan); `a` switches to every cycle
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
        if state.scan.points and not self.all_cycles:
            return "scan", [p for _, p in sorted(state.scan.points.items()) if p.energy is not None]
        points = [p for p in state.points if p.energy is not None]
        if len(points) > 1 or state.cycle > 0:
            return ("all" if state.scan.points else "opt"), points
        return "scf", []

    def _signature_of(self, job) -> tuple | None:
        if job is None:
            return None
        state = job.state
        last = state.points[-1] if state.points else None
        return (
            self.all_cycles,
            len(state.points),
            len(state.scan.points),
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

    def show_job(self, job: Job | None) -> None:  # noqa: C901, PLR0912, PLR0915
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
                    self.plt.title(f"IRC: {len(points)} points, dE from {self.baseline[1]}")
                    self.plt.xlabel("point (backward < 0, TS 0, forward > 0)")
                elif mode == "neb":
                    self.plt.title(f"NEB: {len(points)} images, dE from {self.baseline[1]}")
                    self.plt.xlabel("image")
                elif mode == "docker":
                    self.plt.title(f"ORCA-DOCKER: {len(points)} poses, "
                                   f"dE from {self.baseline[1]}")
                    self.plt.xlabel("pose (by ascending energy)")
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
                                   f"dE from {self.baseline[1]}")
                    self.plt.xlabel("conformer")
            else:
                ref = self.baseline[0]
                if ref is None:
                    ref = 0.0
                ys = [(p.energy - ref) * EH_TO_KJ_PER_MOL for p in points]
                if mode == "scan":
                    if state.scan.values and all(p.scan_step in state.scan.values for p in points):
                        xs = [state.scan.values[p.scan_step] for p in points]
                        self.plt.xlabel(state.scan.label or "scanned coordinate")
                    else:
                        xs = [p.scan_step for p in points]
                        self.plt.xlabel("scan step")
                    total = f"/{state.scan.total}" if state.scan.total else ""
                    self.plt.title(f"relaxed scan: {len(points)}{total} steps  [a: all cycles]")
                elif mode == "all":
                    xs = list(range(1, len(points) + 1))
                    self.plt.xlabel("geometry")
                    self.plt.title(f"all cycles of {len(state.scan.points)} scan steps  [a: profile]")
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

    @property
    def baseline(self) -> tuple[float | None, str | None]:
        """The energy the chart plots against and the words it calls it.

        The one source of truth for the chart's own titles, the geometry
        pane's border and the published view document: a baseline is a fact
        about what the chart has chosen to plot, not about the job. It is
        None for the SCF chart of a single point, whose x axis is iterations
        rather than geometries. The words are the ones orcamon's output
        already uses for each mode."""
        if self._mode == "irc":
            return next((p.energy for p in self._points if p.index == 0), None), "the TS"
        if self._mode == "neb":
            return (self._points[0].energy if self._points else None), "image 0"
        if self._mode in ("ensemble", "docker", "live"):
            energies = [p.energy for p in self._points if p.energy is not None]
            return (min(energies) if energies else None), "the lowest"
        if self._mode == "scan":
            return (self._points[0].energy if self._points else None), "the first step"
        if self._mode in ("opt", "all"):
            # These points come from the job's bounded history: once it is
            # full, the oldest point plotted is the oldest one kept, not the
            # first the job computed -- `orcamon energies` says the same.
            full = self._job is not None and len(self._job.state.points) >= HISTORY_LEN
            words = "the oldest geometry kept" if full else "the first geometry"
            return (self._points[0].energy if self._points else None), words
        return None, None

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
        if self._job is None or not self._job.state.scan.points:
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
    several (D9)."""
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


def _border_content(content) -> Content:
    """One border's content as Content, taken literally.

    A plain string is what Textual would parse as markup, so a job label or a
    root path holding brackets would draw as a style instead of as written.
    `Content(...)` takes a string as its text, never as markup; a notice's
    `Text` carries its severity style across. The result is shaped as Textual
    stores a border title -- tabs expanded, the rest of a newline dropped --
    so a label it would normalise compares the same on every tick."""
    if isinstance(content, Content):
        pass
    elif isinstance(content, Text):
        content = Content.from_rich_text(content)
    else:
        content = Content(content)
    return content.expand_tabs(4).split()[0]


def popup(title: str, keys: str) -> Vertical:
    """The one frame every pop-up shares (D2): a centred `#popup` Vertical
    with the shared border, titled `title` and subtitled with the keys that
    close it. Both are drawn as written: Textual reads a plain string as
    markup, which would eat a file name's `[red]`."""
    box = Vertical(id="popup")
    box.border_title = Content(title)
    box.border_subtitle = Content(keys)
    return box


class OverlayScreen(ModalScreen):
    """A prompt drawn over the app (D6).

    Every pop-up's content sits in the one frame `popup()` builds (D2), so
    the base class styles it once here. A pane the prompt covers is handled
    by Textual's compositor, which paints the pop-up above the pane's own
    cells and repaints the pane whole once it closes."""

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
        # `back_out` would discard the pending edits this prompt is deciding
        # about (D7).
        event.stop()
        self.dismiss(None)


class PendingEditsPanel(OverlayScreen):
    """`E`: the pending edits, oldest first, in a read-only list.

    Each row is the edit's own action line -- the same text the draft's note
    carries -- so the list cannot describe an edit differently from the note
    that writes it, plus how many atoms a value edit moved (a group move's line
    names its count already). It holds no control that could change an
    edit."""

    DEFAULT_CSS = """
    PendingEditsPanel ScrollableContainer {
        width: 1fr;
        height: 1fr;
    }
    """

    def __init__(self, actions: list[str]) -> None:
        super().__init__()
        self._actions = actions

    def compose(self) -> ComposeResult:
        with popup("pending edits", "esc close"):
            with ScrollableContainer():
                for number, action in enumerate(self._actions, 1):
                    yield Static(f"{number}. {action}")

    def key_escape(self, event: Key) -> None:
        # Stop the key, or it bubbles on to the geometry's `escape` binding
        # and backs an edit out.
        event.stop()
        self.dismiss(None)


class DeletePrompt(OverlayScreen):
    """`d`: confirm removing one row's target -- a file, or a folder with
    everything under it (delete).

    A normal target offers confirm: `⏎` deletes, `esc` cancels. A target that
    may still be running (`force` True) warns in the same popup and still
    confirms: its border reads `⏎ delete anyway · esc cancel`, so the person
    can remove it after reading what is running. Either way the message names
    what the confirmation is about."""

    BINDINGS = [("enter", "confirm", "Delete"), ("escape", "cancel", "Cancel")]

    def __init__(self, message: str, force: bool = False) -> None:
        super().__init__()
        self._message = message
        self._force = force

    def compose(self) -> ComposeResult:
        keys = "⏎ delete anyway · esc cancel" if self._force else "⏎ delete · esc cancel"
        with popup("delete", keys):
            yield Static(self._message)

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


def is_multilayer(job: Job | None) -> bool:
    """D5: a job is multilayer when its parsed output named QM atoms or its
    input carries a `%qmmm` block -- ORCA's QM/MM, QM/XTB, QM/QM2 and ONIOM
    all use `%qmmm`."""
    if job is None:
        return False
    return bool(job.state.orca.qm_atom_indices) or bool(getattr(job.input, "multilayer", False))


class RotatableGeometryImage(Widget):
    """Shared elev/azim state, key bindings, and the drawing hooks for the
    geometry pane: the camera and view options, the edit session and its
    actions, the picks and the group, the label, bond and order helpers, and
    the click. `TextGeometry` supplies the drawing itself."""

    can_focus = True
    BINDINGS = GEOMETRY_BINDINGS
    # Which representations this pane can tell apart: VMD's three (P1, D7).
    SUPPORTED = REPRESENTATIONS
    # None means hydrogens are always shown; an integer means shown up to that
    # many atoms until the person says otherwise.
    HYDROGENS_BY_DEFAULT_UP_TO: int | None = None
    # An animation's frames per second: the pane couples it to its own frame
    # pacer, so this is the base class's default only.
    ROCK_FPS = 5

    def __init__(self, *args, session: EditSession | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.elev = 20.0
        self.azim = -60.0
        self.show_distances = False
        # Atom labels: the atom's index number. Off shows the bare structure.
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
        # and the atoms drawn -- and the edit state built on it (D7, D12): the
        # picks, the group and its undo, the pending QM-region change and the
        # pending edits. The widget asks the session what to do and keeps no
        # copy. A pane built without one makes its own.
        self.session = EditSession() if session is None else session
        # The last frame's pick map, `(atoms, view, Frame)`, or None (D5,
        # D14): a click reads the atom drawn under it from it. It is set only
        # while no mode animates, because every animated frame displaces the
        # atoms the map describes.
        self._pick_map: tuple | None = None
        self._bond_cache: tuple[list, list] | None = None  # (atoms, bonds)
        # The bond orders last read, `(job, point, BondOrders | None, label)`,
        # cached per (job, point) beside `_bond_cache` (D16).
        self._orders_cache: tuple | None = None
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
            # D8: the pane's background is the theme's surface, so the
            # renderer paints and fogs toward it and picks its greys from it.
            background = Color.parse(self.app.theme_variables["surface"]).rgb
        except Exception:
            # No app or no surface yet: the historical dark grey.
            background = (30, 30, 30)
        pair = self.session.pair
        return View(
            elev=self.elev, azim=self.azim + self._rock_offset, zoom=self.zoom,
            pan=self.pan, representation=self.representation, fog=self.fog,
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
        """The bond orders the pane draws for the shown geometry (D16), and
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
        _atoms, shown = geometry_shown(job, self.session.point)
        shown_block = None if shown is None else getattr(shown, "bond_orders", None)
        start = None
        if shown is not None and shown_block is None:
            start = next((candidate for candidate in job.state.points
                          if candidate.atoms is job.state.start_atoms), None)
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
        """One animation tick, on the interim-then-settle path a held key
        takes (`_on_change`): a small frame now, the full one once the
        animation stops. Each tick resets the settle timer -- it fires only
        when the ticks have stopped -- so the animation costs what a held
        rotation costs and sharpens the moment it ends. The text pane
        overrides this with a plain repaint of cheap cells."""
        self._on_change()

    def action_cycle_modes(self) -> None:
        """`i`: off -> the most negative imaginary mode -> ... -> off.

        A mode animation would draw over the pending edits, so it refuses
        while any are pending (D9); with none the whole set comes from the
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

        Like `i`, it refuses while edits are pending (D9), and in the pair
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
        draw over them (D9); `i`/`n` refuse instead, so their cycle never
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
        """Stop animating a mode, as the `i` and `n` cycles do after their
        last one."""
        self._stop_modes()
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
        self._mode_resolved = None
        self.mode_label = ""
        self._mode_s = 0.0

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
        """`s`: type up to four atom numbers to ring and measure (D8). In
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
            # D8: a bad entry is refused and changes nothing.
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
        pane title (D5, D7). The edits stay; only the newest, made for other
        atoms, stops being live. The session changes; the pane redraws and its
        detail follows."""
        self.session.set_picks(atoms)
        self._input.request()
        self.app.update_detail()

    def set_group(self, atoms, keep_undo: bool = False) -> None:
        """Show `atoms` as the group (D1): tinted by the renderer, never
        ringed. The session owns the rule -- every change empties the undo
        stack except those `[`/`]`/`M` make, and the edits stay with only the
        newest group move stopping live (D4, D5); the pane redraws."""
        self.session.set_group(atoms, keep_undo=keep_undo)
        self._input.request()
        self.app.update_detail()

    def _shown_bonds(self) -> list:
        """The bonds of the atoms drawn now, off the widget's own cache, for
        the session's walks (D2): the session builds the graph from them."""
        return self._bonds_for(self.session.atoms)

    def _after_session(self, outcome: Outcome) -> None:
        """The pane's side of a session operation (D12): say a refusal, and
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
        it is empty (D5, D6)."""
        self._after_session(self.session.grow(self._shown_bonds()))

    def action_group_molecule(self) -> None:
        """`M`: the whole molecule(s) the group -- or the picks, when the
        group is empty -- sit in (D5, D6)."""
        self._after_session(self.session.molecule(self._shown_bonds()))

    def action_shrink_group(self) -> None:
        """`[`: undo the last `]`/`M`; with nothing to undo, take the group's
        outer layer off (D5)."""
        self._after_session(self.session.shrink(self._shown_bonds()))

    def action_group_picks(self) -> None:
        """`g`: move the picks into the group, or out when every one of them
        is already in it; either way the picks clear (D6)."""
        self._after_session(self.session.move_picks())

    def action_cycle_layer(self) -> None:
        """`G`: toggle the group -- or the picks when there is no group --
        between the QM region and the environment of an ORCA multilayer job,
        as a pending layer change the pane draws and `w` writes (D5-D7).

        The mirror refusal is the application's; the session owns every other
        rule and every refusal's wording."""
        reason = self.app.drafts_refused()
        if reason:
            self.notify(reason, severity="error")
            return
        self._after_session(self.session.cycle_qm())

    def _after_preview(self, outcome: Outcome) -> None:
        """The pane's side of an edit operation (D9, D12): a refusal or a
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
        have; enter previews it (D7)."""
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
        # pane shows now (D11), and refuses a pick that can no longer be
        # edited, saying why.
        self._after_preview(self.session.preview_value(target))

    def action_move_group(self) -> None:
        """`t`: type a distance and preview moving the whole group away from
        the picks (D4)."""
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
        """`+`: open the live edit by one step (D7)."""
        self._step(1.0)

    def action_step_down(self) -> None:
        """`-`: close the live edit by one step (D7)."""
        self._step(-1.0)

    def action_more(self) -> None:
        """`+`/`=`: step the live edit, or zoom the camera in when the newest
        edit is not live (D1)."""
        if self.session.has_live_edit:
            self._step(1.0)
        else:
            self.action_zoom_in()

    def action_less(self) -> None:
        """`-`: step the live edit, or zoom the camera out when the newest
        edit is not live (D1)."""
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
        """`escape`: back out one step, the way the person clicked in (D1, D5).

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
        a new job directory (D6, D10).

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
        cannot be written (D7)."""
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
        # focus intent: the TUI shows the draft itself (D5), so it never
        # writes a focus request.
        outcome = finish_draft(written,
                               lambda path: load_written(path, self.app.root), None)
        found = outcome.findings
        # One line for the result: the per-warning notices are
        # dropped because `orcamon check` lists them; the first error is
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

    def _pick_aspect(self) -> float:
        """The dot width / dot height a nearest-centre fallback is picked
        with (D13): a square dot grid unless the pane overrides it."""
        return 1.0

    def on_click(self, event: Click) -> None:
        """A click in the pane toggles the atom under it (D8); one that lands
        on nothing does nothing.

        The pane decides from the owner map of the frame on screen (D5, D14):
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
            # D6: ctrl+click adjusts the group and leaves the picks alone.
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

    def _on_change(self) -> None:
        raise NotImplementedError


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


def _rgb_hex(rgb) -> str:
    """`(r, g, b)` as a Rich style colour string."""
    return "#%02x%02x%02x" % tuple(rgb)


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


class TextGeometry(RotatableGeometryImage):
    """The molecule in braille and filled atoms (`geometry_text`): the
    geometry pane. Ordinary cells, so it draws anywhere -- tmux, screen,
    mosh, a plain ssh session -- and a 256-colour frame is about 12-27 KB,
    measured at 30 to 600 atoms.

    A terminal cell is not always exactly 2:1, so the pane reads its pixel
    size from `cell_pixels` and draws with the cell's dot width / dot height
    (D13); with no answer, 1.0.

    The pane paces its own frames: `render` times its own build and
    feeds it to its `pacer`, and one animation tick, rescheduled from the
    pacer's answer, drives the rocking and the mode together. Both read their
    phase from elapsed time, so the rate never changes an animation's speed.
    Before each paced frame it also hands the pacer the terminal writer
    queue's depth, so a link that cannot carry 24 frames a second
    settles at the rate it can instead of filling the queue and stalling the
    UI thread; the depth comes through the replaceable `backlog_depth`
    callable, as the cell size comes through `cell_pixels`.

    A paced frame sends only the cells that changed since the last one
: it builds the frame once, diffs its cells against the last
    painted picture, and writes one span per changed run to the terminal.
    An unchanged frame writes nothing. A repaint the cache cannot describe
    -- a new job, a resize, a theme -- still goes through Textual whole, and
    so does a paced frame while a pop-up or a widget on a higher layer is
    over the pane: the direct write is only used while the pane is the
    uncovered current screen.

    The atoms are bound in `show_job`, which runs under the job's lock,
    rather than read in `render`, which Textual calls whenever it likes --
    iterating a job's history while the scan thread appends to it raises."""

    SUPPORTED = REPRESENTATIONS
    # The cell-size source: no argument, `(width, height)` in pixels or None.
    cell_pixels = staticmethod(_pane_cell_pixels)
    # The wire-backlog source: the driver, and the depth of its writer queue
    # (0 when there is no queue). Replaced on the instance by the tests.
    backlog_depth = staticmethod(_driver_backlog)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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
        # The last frame's cells handed to Textual, `(width, height)` it was
        # built for, and the frame a paced paint built and is waiting for
        # Textual to render. A repaint the cache cannot describe --
        # a new job, a resize -- leaves `_rows` None until a full pass fills
        # it, so a stale cell cannot survive.
        self._rows: list | None = None
        self._frame_size: tuple[int, int] | None = None
        self._pending: tuple | None = None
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

    def _schedule_tick(self, delay: float | None = None) -> None:
        """Wait one pacer interval, then draw the next frame.

        `delay` is the rest of the interval after a frame's build, which the
        timer cannot count because it starts only when the frame returns. A
        zero delay is floored at a millisecond: Textual's timer skips a
        zero-interval tick forever instead of firing it, which ends the
        animation on the one frame that overruns its interval."""
        self._anim_timer = self.set_timer(
            self.pacer.interval() if delay is None else max(0.001, delay),
            self._anim_tick)

    def _stop_tick(self) -> None:
        if self._anim_timer is not None:
            self._anim_timer.stop()
            self._anim_timer = None

    def _anim_tick(self) -> None:
        """One frame for whichever animation runs."""
        self._anim_timer = None
        if self._rock_timer is None and self._mode_timer is None:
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
        # Scheduled after the frame, for what is left of the interval it
        # answered: Textual's timer starts counting only when this callback
        # returns, so waiting a whole interval here would add every build to
        # the wait and cost the pane its 24 frames a second.
        self._schedule_tick(self.pacer.interval() - (time.monotonic() - started))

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
        """The terminal cell's dot width / dot height (D13): `(w / 2) /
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
        frame = geometry_text.render_dots(
            atoms, size.width, size.height, view,
            self.session.qm_region(self.session.job), self._bonds_for(atoms),
            orders, dot_aspect=self._dot_aspect())
        if frame is not None:
            rows = frame.cells()
            # The pane hands Textual a renderable that is not a Text: a Text
            # would become Content, whose RGB colours turn every 256-colour
            # style back into truecolour.
            text = frame.renderable(rows)
            self.pacer.feed(time.monotonic() - started)
        else:
            rows, text = None, ""
        # D14: the map keeps the atoms and view it describes, and the picks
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
        """Render the pending frame into Textual's own caches as well as
        `_rows`, without asking Textual to paint anything.

        The spans reach the terminal past Textual, so its render cache and its
        per-line styles cache would otherwise keep the frame before them; a
        repaint Textual then makes from those caches -- a screen refresh, a
        pop-up closing -- re-sends that older frame over the spans, and the
        diff goes on from a picture the terminal no longer shows.
        `_render_content` calls `render`, which consumes `_pending` as the
        frame's one render, once the visual Textual keeps in its layout cache
        is dropped, as `refresh` drops it."""
        self._layout_cache.clear()
        self._render_content()
        self._styles_cache.clear()

    def _write_spans(self, rows, spans) -> bool:
        """Write one span per changed run straight to the terminal.

        Each run is the pane's background once, then a cursor move, the
        changed characters and one foreground escape per run of one colour;
        at most one more restores the cursor. The background is written
        because the full paint ends on a reset and a span's cells would
        otherwise land on the terminal's default background.

        Direct writing bypasses the compositor, so it happens only while the
        pane is the uncovered current screen (`_uncovered`). Returns False
        when there is no driver to write to or something is painted over the
        pane, so the caller can fall back to Textual's own repaint, which
        composites correctly and covers the pane whole when a pop-up goes."""
        driver = self.app._driver
        if driver is None or not self._uncovered():
            return False
        origin = self.content_region
        default = _fg_escape(Style(
            color=_rgb_hex(Color.parse(self.app.theme_variables["foreground"]).rgb)))
        pieces = [_bg_escape(tuple(self.background_colors[1].rgb))]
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
        driver.write("".join(pieces))
        return True

    def show_job(self, job: Job | None, point=None) -> None:
        if self.session.show(job, point).job_changed:
            # D4: a new job opens in its type's display defaults. The session
            # has already cleared the picks, the group, its undo and a
            # pending QM-region change (D5, D14, D6).
            self._hydrogens = None
            self._stop_modes()
            self._apply_display_defaults(job)
        atoms = self.session.atoms_for(job, point)
        qm = job.qm_region() if job is not None else None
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
        """The pane's own owner map (D14), read from the dot buffer it drew.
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
            self._rows = rows
            self._frame_size = (size.width, size.height)
            return text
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


def pickable_themes(app: App) -> list[str]:
    """The themes the picker offers (D3): every built-in theme except the two
    ANSI ones, whose surface and text are the terminal's own colours, so the
    chart and the geometry pane have no colour of their own to draw with."""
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


def _job_on_disk(job: Job) -> bool:
    """The cheap test that a job has been deleted (ADR-0002).

    Checked every tick; a miss drops the row at once (ADR-0002), so it
    leaves the pane within a tick. The directory catches a whole job removed,
    for every program. ORCA's input is checked too, because discovery keys an
    ORCA job on its `<stem>.inp` exactly, so an absent input means the job has
    been removed -- caught even while its directory survives. An xtb or CREST
    run is keyed on a set of possible files (job file, log, fixed files, a
    launcher), so no single absent file implies removal; only the directory is
    authoritative there, and a deleted run whose directory survives is caught
    when its parent directory is re-listed."""
    try:
        if not job.state.path.is_dir():
            return False
        if job.state.program == Program.ORCA:
            return job.inp_path.is_file()
        return True
    except OSError:
        return False


# D5, D9: the style each kind a folder row's rollup holds takes in its
# row's status cell. The precedence and the plain wording stay in the pure
# tree, so the application only maps a kind to the palette.
FOLDER_STYLE = {
    "failed": STATUS_STYLE[Status.FAILED],
    "running": STATUS_STYLE[Status.RUNNING],
    "queued": STATUS_STYLE[Status.QUEUED],
}


def _newest_file_time(job: Job) -> float | None:
    """The latest modification time across a Job's input and its log, or None
    when it has neither.

    The input is the `.inp` for ORCA and the job file for an xtb or CREST run
    when one exists; the log is the file the Job's state names. A missing file
    is skipped, so a Job with no log still counts its fresh input (story 4)."""
    paths = []
    if job.state.program == Program.ORCA:
        paths.append(job.inp_path)
    else:
        paths.append(job_file(job.state.path, job.state.file_stem, job.state.program))
    out_path = job.out_path
    if out_path is not None:
        paths.append(out_path)
    times = []
    for path in paths:
        try:
            times.append(path.stat().st_mtime)
        except OSError:
            continue
    return max(times) if times else None


def _folder_cell(rollup: tuple[str, int] | None, palette: dict[str, str]) -> Text:
    """A folder row's status cell (D5, D9): the list's unthemed rollup -- the
    pure tree's most severe kind and its count -- worded by the pure tree and
    themed here; empty when the rollup shows nothing, which includes the row
    shown open directly over a file row that carries the status (D10)."""
    if rollup is None:
        return Text("")
    return Text(jobtree.folder_text(rollup),
                style=themed(FOLDER_STYLE[rollup[0]], palette))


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
        rows = self.app.jobs_list.visible_rows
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
        rows = self.app.jobs_list.visible_rows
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
        ("I", ("show_input",), "input"),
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
        ("i n", ("cycle_modes", "cycle_real_modes"), "imaginary / real modes"),
    ),
    "geometry · picks": (
        ("s", ("select_atoms",), "pick atoms"),
        ("[ ]", ("shrink_group", "grow_group"), "group − / +"),
        ("M g", ("group_molecule", "group_picks"), "group mol / picks"),
        ("t", ("move_group",), "move group"),
        ("e", ("edit_value",), "set value"),
        ("E", ("list_edits",), "list edits"),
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
        padding: 0 1 0 0;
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


def input_renderable(shown: InputText) -> Text:
    """The pop-up's text as drawn: the file's own text, never markup; a file
    the core cut at 1 MiB ends with its truncation line, drawn dim."""
    if not shown.truncated:
        return Text(shown.text)
    body, _, cut = shown.text.rpartition("\n")
    return Text.assemble((body + "\n", ""), (cut, "dim"))


class InputPanel(OverlayScreen):
    """`I`: the selected job's input file, read-only, in the shared frame.

    The text is the snapshot the core took when the key opened the panel, so
    it does not follow refreshes. It sits unwrapped in a container that
    scrolls both ways, so a long `!` or geometry line keeps its columns, and
    the file's own line breaks are the only ones shown. `I` and `esc` both
    stop the key and dismiss, as the keys panel's keys do, so neither reaches
    the panes behind."""

    DEFAULT_CSS = """
    InputPanel ScrollableContainer {
        width: 1fr;
        height: 1fr;
        overflow: auto auto;
    }
    InputPanel #input-text {
        width: auto;
        text-wrap: nowrap;
    }
    """

    def __init__(self, shown: InputText) -> None:
        super().__init__()
        self._shown = shown

    def compose(self) -> ComposeResult:
        with popup(self._shown.title, "I · esc close"):
            with ScrollableContainer():
                yield Static(input_renderable(self._shown), id="input-text",
                             markup=False)

    def key_upper_i(self, event: Key) -> None:
        # Stop the key, as `KeysPanel.key_question_mark` does: otherwise it
        # bubbles on to the app's `I` binding and opens the panel again.
        event.stop()
        self.dismiss(None)

    def key_escape(self, event: Key) -> None:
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
        /* Eight job rows below the round border and the column header. */
        min-height: 11;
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
        max-height: 8;
        padding: 0 1;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
    }
    #chart {
        height: 10;
        border: round $panel-darken-2;
        border-title-color: $text-muted;
    }
    /* Short terminals: the chart shrinks first, then the summary
       yields so the jobs list keeps its eight job rows, and below 24 rows
       the chart goes rather than take them. */
    Screen.compact #summary { max-height: 6; }
    Screen.compact #chart { height: 6; }
    Screen.compact.tiny #chart { display: none; }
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
        ("I", "show_input", "Input"),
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

    def __init__(  # noqa: PLR0913
        self, root: Path, liveness: str = "auto", quiet_after: float = QUIET_AFTER_S,
        exclude: tuple[str, ...] = (), use_cache: bool = True,
        notify_mode: str = "off", on_event: str | None = None,
        mirror: remote.Mirror | None = None,
        skill_files: dict[str, str] | None = None,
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
        # the remote's last sync.
        self.mirror = mirror
        # The files this orcamon ships as its skill, for the stale-skill line.
        # `orcamon tui` hands them in (ADR 0054); an app built without them
        # has nothing to compare an installed copy to and shows no line.
        self.skill_files = skill_files
        self.exclude = tuple(exclude)
        self.use_cache = use_cache
        self.notify_mode = notify_mode
        self._hook = notify.Hook(on_event)
        # The status line: the line's resting content (the root,
        # or a remote root's sync state), the one notice on it now, and the
        # timer that clears it. The line raises no toasts; `notify` writes
        # here, so every existing notice reaches it.
        self._resting_line = ""
        self._status_message: tuple[str, str] | None = None
        self._status_timer = None
        # Counts notices and keys, so a key that raises one keeps it: the
        # bubbled key event sees whether the same key added a notice.
        self._status_serial = 0
        self._key_serial = 0
        # The job the geometry pane names on its bottom border, which a
        # notice replaces only while the pane is maximized.
        self._geometry_label = ""
        # The tree's directories as the last listing saw them:
        # the scan worker walks the whole root once, then re-lists the
        # directories whose mtime changed, and any still young enough to be
        # settling. `_force_discover` asks for the whole walk again (`r`, a
        # remote sync that moved anything, a focus naming an unknown Job).
        self._listing: Listing | None = None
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
        # The cheap status's tail memo: one entry per log, so a
        # row whose output is unchanged costs a stat per tick.
        self._cheap = cheap.CheapStatus()
        # The jobs list owns the Job list, Search, Sort, the folds, the
        # selection and the derived rows (search, sort, D7, D8, D10); the
        # application is a thin adapter that paints its rows and themes them.
        self.jobs_list = JobsList()
        self.maximized = False
        self.side_width = SIDE_WIDTH_DEFAULT
        # What each pane is currently SHOWING. Every widget update dirties the
        # widget and a dirty widget is a repaint, which over ssh is the whole
        # cost of a tick on which nothing actually changed -- so each of these
        # exists to let an unchanged pane be left alone entirely. The job and
        # folder rows' facts and repaint marks are the JobsList's (D5, D9);
        # only the summary, chart and geometry text still memoise here.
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
        # The last full pass's part of the scan file, which every later pass
        # repeats, because a pass 3 s later would otherwise replace the only
        # record of a discovery and of the finished jobs.
        self._last_full_scan: dict | None = None
        # The agent's last `orcamon focus` (D1), published for the agent to
        # read back in the view file.
        self._last_focus: dict | None = None
        # The focus request being taken, held while its job is not parsed yet
        # (D9); `_check_focus` owns it from `take_focus` to `_finish_focus`.
        self._pending_focus: dict | None = None
        # The pair view's second job: while it is named here the scan
        # counts it opened, reads it in full and does not release it.
        self._pair_beside_label: str | None = None
        # Where `b` returns to: (label, selection, mode index) as they were
        # before the agent's last focus (D1). One level only, by decision.
        self._back: tuple | None = None
        # A `b` whose Job is being read: applied when the read lands.
        self._pending_back: tuple | None = None
        # The startup opening rule: while it is armed the
        # selection follows `JobsList.opening` as the first full pass lands.
        # The person's first key, mouse press or agent focus retires it. On
        # a local root the end of the first full pass that held a Job retires
        # it too; on a remote root, the end of the first pass that starts
        # after the first sync has ended, which
        # `_first_sync_ended` records.
        self._opening_armed = True
        self._first_sync_ended = False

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
            yield TextGeometry(id="geometry")

    def _set_status_line(self, text: str) -> None:
        """Set the line's resting content (D1): the root, or a remote root's
        sync state. It shows whenever no notice stands on the line. Before the
        pane is composed there is nothing to write it on; `sub_title` still
        holds it for anything that reads the app."""
        self._resting_line = text
        self.sub_title = text
        if self._status_message is None:
            self._paint_status_line()

    def notify(
        self, message: str, *, title: str = "",
        severity: str = "information", timeout: float | None = None,
        markup: bool = True,
    ) -> None:
        """Show one notice on the status line, and raise no toast.

        Every notice the application raises already goes through here, so
        Textual's own as well: the message replaces the one on the line, is
        styled by its severity, and clears after `STATUS_MESSAGE_S` or on the
        next key that raises no notice. Textual's notification registry is
        never touched, so no toast can mount."""
        text = f"{title}: {message}" if title else str(message)
        if self._thread_id != threading.get_ident():
            self.call_from_thread(self._show_status_message, text, severity)
            return
        self._show_status_message(text, severity)

    def _show_status_message(self, text: str, severity: str) -> None:
        self._status_message = (text, severity)
        self._status_serial += 1
        if self._status_timer is not None:
            self._status_timer.stop()
        self._status_timer = self.set_timer(STATUS_MESSAGE_S,
                                            self._clear_status_message)
        self._paint_status_line()

    def _clear_status_message(self) -> None:
        if self._status_message is None:
            return
        self._status_message = None
        if self._status_timer is not None:
            self._status_timer.stop()
            self._status_timer = None
        self._paint_status_line()

    def _status_content(self, text: str, severity: str) -> Text:
        """A notice as the border shows it: its text with its severity's
        style, never as markup the text might contain."""
        return Text(text, style=STATUS_STYLES.get(severity, ""))

    def _paint_status_line(self) -> None:
        """Put the notice, or the resting content, on the border that is
        showing: the jobs pane's bottom border, or -- the geometry pane
        maximized with `m` -- the geometry pane's, so a refusal is never
        silent."""
        try:
            table = self.query_one("#job_table", JobTree)
        except NoMatches:
            table = None
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            geometry = None
        if self._status_message is not None and self.maximized and geometry is not None:
            self._write_border(geometry, self._status_content(*self._status_message))
        else:
            if geometry is not None:
                self._write_border(geometry, self._geometry_label)
            if self._status_message is not None and table is not None:
                self._write_border(table, self._status_content(*self._status_message))
        if self._status_message is None and table is not None:
            self._write_border(table, self._resting_line)

    def _write_border(self, widget, content) -> None:
        """Write a bottom border only when it differs, so a quiet tick does
        not dirty the pane.

        The two sides are compared by the markup each holds, not by parsing
        the getter's markup back: `Content.markup` leaves a tag-like label
        (`[Fe]`) or a stray `[/` unescaped, so the round trip would change the
        text or raise, and `Content` equality compares text alone and would
        drop a notice's severity. The content a quiet tick builds has
        the same markup as the one the border stores, so it writes nothing,
        while a new severity's markup differs and is written."""
        wanted = _border_content(content)
        if widget.border_subtitle != wanted.markup:
            widget.border_subtitle = wanted

    def _write_title(self, widget, content) -> None:
        """The title's half of `_write_border`, with the same comparison and
        the same reason."""
        wanted = _border_content(content)
        if widget.border_title != wanted.markup:
            widget.border_title = wanted

    async def on_event(self, event) -> None:
        """A key that raises no notice clears the one on the line. The first,
        unforwarded key records the notice count; the same
        key's bubbled copy clears only when no notice was raised meanwhile,
        so a refusal's own key leaves its refusal up."""
        if isinstance(event, Key):
            if event.is_forwarded:
                if self._status_serial == self._key_serial:
                    self._clear_status_message()
            else:
                self._key_serial = self._status_serial
                # Any key at all is the person acting, in any pane: once
                # they have pressed one, the startup opening rule
                # never moves the cursor again. The rule's own moves raise no
                # key.
                self._opening_armed = False
        elif isinstance(event, (MouseDown, MouseScrollDown, MouseScrollUp,
                                MouseScrollLeft, MouseScrollRight)):
            # Any mouse button press or wheel scroll, on either axis, is the
            # person acting too. Taken here, before the event is
            # forwarded: a pane the wheel scrolled, or its scrollbar, stops
            # the event before it could bubble back to a handler on the App.
            self._opening_armed = False
        await super().on_event(event)

    def on_resize(self, event: Resize) -> None:
        """Keep the compact layout in step with the terminal's height.

        Every screen on the stack takes the classes, so a resize while a modal
        is open still leaves the screen beneath it fitted when the modal
        closes."""
        self._fit_terminal_height(event.size.height)

    def _fit_terminal_height(self, height: int) -> None:
        """The compact classes for a terminal `height` rows tall."""
        compact = height < COMPACT_BELOW_ROWS
        tiny = compact and height < TINY_BELOW_ROWS
        for screen in self.screen_stack:
            screen.set_class(compact, "compact")
            screen.set_class(tiny, "tiny")

    def on_mount(self) -> None:
        # A TUI that died without cleaning up leaves view and focus files
        # naming a dead pid; take them before this one publishes its own (D4).
        try:
            steer.remove_stale()
        except OSError:
            pass
        # The walk that fills the list runs on the scan worker,
        # so the app draws at once and the first rows appear when it ends.
        self.jobs = []

        table = self.query_one("#job_table", JobTree)
        table.border_title = "jobs"
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_column("job", width=self._job_col_width(), key="job")
        table.add_column("status", width=STATUS_COL_WIDTH, key="status")
        self._rebuild_rows()

        self.query_one("#geometry").border_title = self._geometry_title()
        self.query_one("#summary", Static).border_title = "summary"
        self.query_one("#chart", ConvergencePlot).border_title = "convergence"

        if self.size.height:
            self._fit_terminal_height(self.size.height)

        table.focus()
        self.refresh_all()
        self.set_interval(REFRESH_SECONDS, self.refresh_all)
        self.set_interval(FOCUS_CHECK_S, self._check_focus)
        if self.mirror is not None:
            # The first sync fills the empty mirror the scan above ran on;
            # `_synced` asks for a whole walk when it brought anything.
            self._set_status_line(f"{self.mirror.spec} · connecting")
            self._sync()
            self.set_interval(REMOTE_SYNC_S, self._sync)
        else:
            # No mirror: the subtitle names the tree this TUI watches (D9).
            self._set_status_line(str(self.root))
        self._show_skill_warning()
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

    def _show_skill_warning(self) -> None:
        """: put the stale-or-edited-skill line on the status line at
        start, every start. It is the same line the CLI prints on stderr, at
        the warning severity the app's other warnings use; the CLI's
        once-a-day cap does not apply to the TUI. A remote root checks the
        user install only, and two copies are joined on the one line."""
        if self.skill_files is None:
            return
        try:
            root = None if self.mirror is not None else self.root
            lines = skillcheck.warning_lines(root, self.skill_files)
        except Exception:  # a failed check never breaks the TUI
            return
        if lines:
            self.notify(" ".join(lines), severity="warning")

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
        own frame. The list's facts are unthemed but unchanged, so it is told
        to count every one -- the folder counts included -- as changed; the
        chart's signature is cleared so the next `show_job` redraws instead of
        skipping."""
        self.jobs_list.mark_all_changed()
        self._rendered_text.clear()
        self.query_one("#chart", ConvergencePlot)._signature = None
        self._apply_scan()
        self.query_one("#geometry")._input.request()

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
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            # The pane can be gone while the app shuts down; `_back` stays,
            # so a pane that comes back still gets the return.
            return
        if geometry.session.pair is not None:
            # `b` leaves the pair view; the return below then puts
            # back the job, atoms and mode the agent's focus interrupted.
            geometry.session.clear_pair()
            self._pair_beside_label = None
        self._select_label(label)
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            # The pane can be gone while the app shuts down; `_back` stays,
            # so a pane that comes back still gets the return.
            return
        job = self.selected_job()
        if job is None or geometry.session.job is not job:
            # The Job left behind may have been released, so it is
            # being read again: keep `_back` and apply it when the read lands.
            # `b` again also retries it.
            self._pending_back = self._back
            self._ensure_read(job)
            return
        self._back = None
        self._pending_back = None
        self._apply_back(selection, mode, group)

    def _apply_back(self, selection, mode, group) -> None:
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            return
        geometry.set_selection(selection)
        geometry.set_group(group)
        if mode is not None:
            geometry.show_mode(mode)
        else:
            geometry.clear_mode()

    def _finish_pending_back(self) -> None:
        """Apply a `b` that had to wait for its Job's full read."""
        if self._pending_back is None:
            return
        label = self._pending_back[0]
        job = self.selected_job()
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            return
        if (job is None or job.label != label or not job.parsed
                or geometry.session.job is not job):
            return
        _label, selection, mode, group = self._pending_back
        self._pending_back = None
        self._back = None
        self._apply_back(selection, mode, group)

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
        moved, so it is highlighted like the edit was (D5). An agent's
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
        # Leaving a Sort is the person acting.
        self._opening_armed = False
        self.jobs_list.clear_sort()
        self._rebuild_rows()
        self.query_one("#job_table", JobTree).focus()

    def cycle_sort(self, column: str) -> None:
        """The `s`/`a` keys and a header click: sort by `column` A→Z /
        needs-a-look-first, a second application reverses it, a third returns
        to the tree (sort). A sort that starts or reverses shows the top of
        the list -- the cursor, the scroll and the selected job move to the
        first row; leaving the sort keeps the selected job."""
        # A Sort -- by `s`/`a` or a header click -- is the person acting.
        self._opening_armed = False
        self._rebuild_rows(to_top=self.jobs_list.cycle_sort(column))

    def delete_selected(self, row: jobtree.Row | None) -> None:
        """`d`: confirm removing the selected row -- one file, or a folder with
        everything under it -- then remove it, drop its rows at once and rescan
        (delete). The folder's popup names the directory and how many files and
        Jobs it holds. A Job that may still be running is warned about, naming
        the Job or the count, and its popup still confirms (`⏎` deletes anyway):
        the person may insist. A remote root refuses outright, and a row whose
        path is no longer on disk says so and rescans. Nothing selected, an
        empty list or a row that names neither a Job nor a folder does
        nothing."""
        if row is None:
            return
        reason = self.delete_refused()
        if reason is not None:
            self.notify(reason)
            return
        path = jobtree.row_path(row, self.root, self._tree_paths, self._tree_files)
        if path is None:
            return
        request = self._delete_request(row, path)
        if request is None:
            return
        message, force = request

        def done(answer: bool | None) -> None:
            if not answer:
                return
            if row.folder is not None:
                self._delete_folder(path, row.folder)
            else:
                self._delete_file(path, row.job)

        self.push_screen(DeletePrompt(message, force=force), done)

    def _delete_request(self, row: jobtree.Row, path: Path) -> tuple[str, bool] | None:
        """The confirmation text for a row's target and whether it warns that
        something may still be running (delete). None means there is nothing
        to delete: the row names neither a Job nor a folder, its target is
        gone, or a folder row no longer points at a directory."""
        if row.job is not None:
            job = next((one for one in self.jobs if one.label == row.job), None)
            if job is None or not os.path.lexists(path) or not _job_on_disk(job):
                self._nothing_to_delete()
                return None
            if may_still_run(job):
                return (f"delete {path}? {job.label} may still be running "
                        f"({job.status.value})", True)
            return f"delete {path}?", False
        if row.folder is None:
            return None
        if path.is_symlink():
            # A link row: the link goes and nothing it points at is named,
            # walked or removed (delete).
            return f"delete {path}?", False
        if not path.is_dir():
            self._nothing_to_delete()
            return None
        under = self._jobs_under(row.folder, parsed_only=False)
        running = [one for one in under if may_still_run(one)]
        message = (f"delete {path}/ and everything in it "
                   f"({_files_under(path)} files, {len(under)} jobs)?")
        if running:
            return f"{message} {len(running)} of its jobs may still be running", True
        return message, False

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
        # A Search is the person acting.
        self._opening_armed = False
        self._rebuild_rows()

    def _select_label(self, label: str) -> None:
        """Show the job someone chose. Choosing one retires the startup opening
        rule, which would otherwise move the view away again while
        the first pass runs."""
        self._opening_armed = False
        self._show_label(label)

    def _show_label(self, label: str) -> None:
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
        self._ensure_read(self.selected_job())

    def _opening_facts(self) -> list[tuple[str, str | None, float | None, float | None]]:
        """The facts `JobsList.opening` ranks, in the list's
        order: each Job's status value (None until a scan knows it), its
        liveness start time (None when the source cannot give one) and its
        newest-file time (None with no input or log to stat). The list stays
        terminal- and filesystem-free: the stat happens here."""
        facts = []
        for job in self.jobs:
            liveness = job.liveness
            facts.append((
                job.label,
                job.status.value if job.status_known else None,
                None if liveness is None else liveness.since,
                _newest_file_time(job),
            ))
        return facts

    def _open_at(self, label: str) -> None:
        """Open the list on `label`: select it, make its folders
        the only ones open, put the cursor on its row scrolled into view, and
        show it in the panes, reading it in full as any opened Job is."""
        self.selected_label = label
        self.jobs_list.set_folds(
            set(jobtree.ancestors(label, self._tree_entries())))
        self._rebuild_rows()
        table = self.query_one("#job_table", JobTree)
        try:
            table.move_cursor(row=table.get_row_index(label))
        except RowDoesNotExist:
            pass
        self.update_detail()
        self._ensure_read(self.selected_job())

    def _follow_opening(self) -> None:
        """Ask `JobsList.opening` again and move the opening to its answer
        while the startup rule is armed: the selection, the
        starting folds, the cursor and the panes follow, and the Job newly
        opened is read in full. The rule's own moves are not the person
        acting; a person's key, mouse press or agent focus has already
        retired the rule."""
        if not self._opening_armed:
            return
        label = self.jobs_list.opening(self._opening_facts())
        if label is None or label == self.selected_label:
            return
        self._open_at(label)

    def _ensure_read(self, job: Job | None) -> None:
        """Ask for a scan when the opened Job has no full state: opening it
        reads it in full, on the scan worker as ever."""
        if job is not None and not job.parsed and not self._scan_lock.locked():
            self.refresh_all()

    def _check_focus(self) -> None:  # noqa: C901, PLR0912, PLR0915
        """Take an agent's `orcamon focus` request, if one waits, and show it
        (D1, D9). On a timer: the request file is claimed by a rename, so the
        CLI's own wait ends the moment the TUI has taken it, not when the
        person acknowledges it. A request naming a job that is not parsed yet
        is kept for FOCUS_WAIT_S and asks for one rescan, so a draft input the
        agent has just written can still be shown.

        A request with `beside` waits for both jobs the same way: the
        second counts as opened while the pair lasts, so the scan reads it in
        full, and the pair is drawn only once both are parsed. The answer
        echoes the second job's label, so `focus --beside` can tell a TUI
        that shows pairs from one that would silently show the first job
        alone."""
        doc = self._pending_focus
        if doc is None:
            doc = steer.take_focus(os.getpid())
            if doc is None:
                return
            doc["_since"] = time.monotonic()
            self._pending_focus = doc
            # An agent focus wins over the startup opening rule and retires it
            #: one waiting at startup or arriving during the
            # first pass.
            self._opening_armed = False
        path = Path(str(doc.get("file", ""))).resolve()
        beside = doc.get("beside")
        beside_path = (Path(str(beside.get("file", ""))).resolve()
                       if isinstance(beside, dict) else None)
        if not path.is_relative_to(self.root):
            self._finish_focus(doc, False, f"{path} is outside the TUI's root {self.root}")
            return
        if beside_path is not None and not beside_path.is_relative_to(self.root):
            self._finish_focus(doc, False,
                               f"{beside_path} is outside the TUI's root {self.root}")
            return
        job = next((j for j in self.jobs if j.file.resolve() == path), None)
        other = (next((j for j in self.jobs if j.file.resolve() == beside_path), None)
                 if beside_path is not None else None)
        # A Job the scan has given only the cheap status is found all the
        # same: selecting it makes it the opened Job, which is read in full.
        waiting = job is None or not job.status_known
        if beside_path is not None:
            waiting = waiting or other is None or not other.status_known
        if waiting:
            if time.monotonic() - doc["_since"] >= FOCUS_WAIT_S:
                missing = path if job is None else (
                    beside_path if other is None else None)
                self._finish_focus(doc, False,
                                   f"{missing} not found under {self.root} within 10 s")
                return
            if (job is None or (beside_path is not None and other is None)) \
                    and not doc.get("_rescan"):
                # A job may have appeared since the last discovery: ask for
                # one, and only one, so a draft input can be found.
                doc["_rescan"] = True
                self._force_discover = True
                self.refresh_all()
            return
        if other is not None:
            # The second job counts as opened for as long as the pair view
            # lasts: the scan reads it in full and never releases it.
            self._pair_beside_label = other.label
            if not other.parsed:
                if time.monotonic() - doc["_since"] >= FOCUS_WAIT_S:
                    self._finish_focus(doc, False,
                                       f"{beside_path} was not read within 10 s",
                                       beside_label=other.label)
                    return
                if not self._scan_lock.locked():
                    self.refresh_all()
                return
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            # The pane can be gone while the app shuts down; the request
            # stays in `_pending_focus` and the next tick retries.
            return
        if "_back" not in doc:
            pair = geometry.session.pair
            picks = geometry.session.picks
            if pair is not None:
                # The pair view's picks are indices in the combined list: only
                # the first job's own ones mean anything in its single view.
                picks = tuple(index for index in picks if index < pair.first_count)
            doc["_back"] = (self.selected_label, picks,
                            geometry.mode_index, geometry.session.group)
        if beside_path is None and geometry.session.pair is not None:
            # A plain focus arriving during the pair view leaves it and shows
            # its job as usual.
            geometry.session.clear_pair()
            self._pair_beside_label = None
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
        picked = ()
        if atoms:
            try:
                picked = parse_atom_list(" ".join(map(str, atoms)),
                                         len(geometry_shown(job, chart.selected_point())[0]))
            except ValueError as exc:
                notes.append(f"atoms not picked: {exc}")
        if other is None:
            if picked:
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
            message = "; ".join([f"showing {job.label}", *notes])
            beside_label = None
        else:
            first_point = chart.selected_point()
            first_atoms = geometry_shown(job, first_point)[0]
            second_atoms = geometry_shown(other, None)[0]
            second_picks = ()
            asked = beside.get("atoms") if isinstance(beside, dict) else None
            if asked:
                try:
                    second_picks = parse_atom_list(
                        " ".join(map(str, asked)), len(second_atoms))
                except ValueError as exc:
                    notes.append(f"{other.label}'s atoms not picked: {exc}")
            first, second = pairview.layout(
                first_atoms, picked[0] if picked else None,
                second_atoms, second_picks[0] if second_picks else None)
            # The pair is a snapshot: an animation would draw displaced
            # atoms the layout no longer describes.
            geometry.clear_mode()
            geometry.session.show_pair(
                job, first_point, job.label, first, other, other.label, second,
                first_picks=picked, second_picks=second_picks,
                first_file=str(job.file), second_file=str(other.file))
            geometry.show_job(job, first_point)
            message = "; ".join([f"showing {job.label} | {other.label}", *notes])
            beside_label = other.label
        self._back = doc["_back"]
        if doc.get("_own"):
            self.notify(f"showing the draft {job.label} (b goes back)", timeout=8)
        else:
            self.notify(f"agent: {message} (b goes back)", timeout=8)
        self._finish_focus(doc, True, message, beside_label=beside_label)

    def _finish_focus(self, doc: dict, ok: bool, message: str,
                      beside_label: str | None = None) -> None:
        """Finish one `orcamon focus` request: publish the answer the CLI
        waits for in the view file (D9), warn the person when it could not be
        shown, and let the next request be taken. A draft shown through the
        TUI's own focus never answers an agent (D10): `_last_focus` is left
        alone, so a person's `w` cannot consume the agent's answer.

        An answer to a pair request echoes `beside`: the second job's
        label, or its file when no job by that name was found. `focus
        --beside` refuses a TUI that does not echo it."""
        self._pending_focus = None
        own = doc.get("_own")
        if not own:
            answer = {"id": doc.get("id"), "ok": ok, "message": message}
            beside = doc.get("beside")
            if isinstance(beside, dict):
                answer["beside"] = beside_label or beside.get("file")
            self._last_focus = answer
        if not ok:
            prefix = "draft not shown" if own else "agent's focus not shown"
            self.notify(f"{prefix}: {message}", severity="warning", timeout=8)
            try:
                geometry = self.query_one("#geometry")
            except NoMatches:
                geometry = None
            if geometry is not None and geometry.session.pair is None:
                # A pair request that failed leaves no second job to keep
                # read.
                self._pair_beside_label = None
        self.update_detail()

    def _geometry_title(self) -> str:
        """D3: the title names the view -- representation, fog, see-through,
        the mode -- and nothing about how it is drawn."""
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
        self._paint_status_line()

    def action_toggle_summary(self) -> None:
        """`S`: hide the summary so the job list grows into its rows (D6)."""
        self.screen.toggle_class("no-summary")

    def action_toggle_chart(self) -> None:
        """`C`: hide the convergence chart so the job list grows into its
        rows (D6). A tiny terminal already hides the chart, so the key must
        not record a hide the person never saw."""
        if self.screen.has_class("tiny"):
            return
        self.screen.toggle_class("no-chart")

    def action_show_keys(self) -> None:
        """`?`: the key panel (D10)."""
        self.push_screen(KeysPanel())

    def action_show_input(self) -> None:
        """`I`: the selected job's input file, read-only, in the shared pop-up
        frame.

        The job is the row under the jobs list's cursor, so a folder row never
        opens the last job's file. The core picks the file and the TUI decides
        nothing about which one to read. With another pop-up on top the key
        opens nothing, so pop-ups never stack."""
        if isinstance(self.screen, OverlayScreen):
            return
        table = self.query_one("#job_table", JobTree)
        rows = self.jobs_list.visible_rows
        index = table.cursor_coordinate.row
        row = rows[index] if 0 <= index < len(rows) else None
        label = row.job if row is not None else None
        job = next((one for one in self.jobs if one.label == label), None)
        if job is None:
            self.notify("no job selected")
            return
        shown = job.input_text()
        if shown is None:
            self.notify("this job has no input file")
            return
        if shown.error is not None:
            self.notify(f"cannot read {shown.title}: {shown.error}",
                        severity="warning")
            return
        self.push_screen(InputPanel(shown))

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
        self._scan()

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
        # still runs: walk again so the jobs just arrived get rows.
        self._force_discover = True
        self.refresh_all()

    def _synced(self, error: str | None, changed: bool) -> None:
        """Show the last sync's outcome on the status line, and bring the
        table in line when the sync moved anything. The first sync's ending --
        success or failure -- lets the next pass retire the startup opening
        rule: a pass already running when it ends must not
        count, so the scan worker reads this when a pass starts."""
        self._first_sync_ended = True
        if error is not None:
            # The status line already says the sync failed; a second notice
            # would say it twice.
            self._set_status_line(f"{self.mirror.spec} · sync failed: {error}")
        else:
            self._set_status_line(f"{self.mirror.spec} · synced {time.strftime('%H:%M:%S')}")
            if changed:
                self._force_discover = True
                self.refresh_all()

    @work(thread=True, exclusive=True)
    def _scan(self) -> None:  # noqa: C901, PLR0912, PLR0915
        """Read every job's new output, off the main thread.

        The first pass reads each job.out end to end -- 667 MB across this
        tree -- so it runs here rather than on the main thread: later passes
        are cheap because nothing has usually been appended, but a job writing
        hard, or a tree with big outputs, would stall the UI for as long as the
        parse took (ADR-0048).

        The selected job is read first, so the job being looked at is ready
        before the rest, then the others by how much each has left to read --
        the tree's outputs run from 1 KB to 85 MB, so most rows fill almost at
        once and the few big ones last. Results are pushed to the table every
        PROGRESS_APPLY_S rather than only at the end.

        Nothing here writes the list: `offsets` is a snapshot taken once this
        pass holds the lock and handed back before it lets go, so the next pass
        always knows what this one released; the parsed `(Label, JobReport)`
        results and the discovery pair cross back as plain data for
        the main thread to apply."""
        if not self._scan_lock.acquire(blocking=False):
            return  # a previous scan is still going; this tick can be skipped
        started = time.monotonic()
        # Whether this pass may end the startup opening rule on a remote root
        #: decided here, when the pass starts, so a pass already
        # running when the first sync ends does not count. It crosses to the
        # main thread with this pass's final apply.
        after_first_sync = self._first_sync_ended
        discover_s: float | None = None
        read: list[tuple[str, float]] = []
        try:
            offsets = self.call_from_thread(self.jobs_list.offsets)
            jobs = list(self.jobs)
            # ADR-0002: the per-Job stat drops a Job removed from disk within
            # a tick, without asking the walk to decide it.
            gone_now = {job.label for job in jobs if not _job_on_disk(job)}
            if gone_now:
                self.call_from_thread(self._apply_discovery, [], gone_now)
                jobs = [job for job in jobs if job.label not in gone_now]
            full = False
            start_walk = self._listing is None
            if start_walk:
                # The one full walk at start, off the UI thread.
                self._force_discover = False
                refs, discover_s = self._full_discovery()
                full = True
            elif self._force_discover:
                self._force_discover = False
                refs, discover_s = self._full_discovery()
                full = True
            else:
                refs = self._listing.refresh()
            new, gone = self._new_and_gone(refs)
            if new:
                self.call_from_thread(self._apply_discovery, new, gone)
            elif gone:
                self.call_from_thread(self._apply_discovery, [], gone)
            if full:
                # A full walk's Jobs are read in this pass, so the rows have
                # their statuses at once rather than a tick later: the start
                # walk's list was empty, and a forced walk (`r`, a sync) may
                # have found Jobs the pass had not captured (`start_walk`).
                jobs = list(self.jobs)
            snapshot = self.probe.snapshot([job.state.path for job in jobs])
            now = time.time()
            selected = self.selected_job()

            def liveness_of(job) -> object:
                return resolved(
                    lookup(snapshot, self.probe, job.state.path, job.state.stem,
                           program=job.state.program),
                    job.state.path, job.state.stem, job.state.program)

            live = {job.label: liveness_of(job) for job in jobs}
            order = sorted(jobs, key=lambda j: (j is not selected, j.pending_bytes()))
            last_apply = time.monotonic()
            batch = []
            cheap_batch = []

            def flush() -> None:
                """Push what this pass has so far to the table (ADR-0048):
                rows fill in as the pass reads instead of only at its end."""
                nonlocal batch, cheap_batch, last_apply
                self.call_from_thread(self._apply_scan, list(batch),
                                      list(cheap_batch))
                batch, cheap_batch = [], []
                last_apply = time.monotonic()

            for job in order:
                liveness = live[job.label]
                # A finished, failed or stopped Job only changes if it is
                # re-run, so between full passes it is not read -- unless its
                # process is back or its log moved, which is a re-run.
                if (not full and job.parsed and job.status in TERMINAL
                        and not (liveness.alive or liveness.queued)
                        and not job.log_moved()):
                    continue
                # The last full read left it running or queued: read it once
                # more after its process goes, so it reaches its final status
                # and raises its job event through a full read.
                was_live = job.parsed and job.status in (
                    Status.RUNNING, Status.QUEUED)
                needs_full = (job is selected
                              or job.label == self._pair_beside_label
                              or bool(liveness.alive)
                              or liveness.queued or was_live)
                answer = None
                if not needs_full:
                    answer = self._cheap.answer(
                        job.state.path, job.state.stem, job.state.program,
                        job.state.log_name, liveness, now=now,
                        quiet_after=self.quiet_after,
                        job_stem=job.state.job_stem)
                    # Running under unknown liveness: the full read has the
                    # Phase, convergence and summary a running Job shows.
                    if answer is None or (answer.status is Status.RUNNING
                                          and liveness.alive is None):
                        needs_full = True
                if not needs_full:
                    if job.parsed:
                        # Left while quiet or not run: the full state goes
                        # now, as for any Job the person moved away from.
                        self._release(job, offsets)
                    job.set_cheap(answer.status, liveness, answer.has_out)
                    cheap_batch.append(job.label)
                    if time.monotonic() - last_apply >= PROGRESS_APPLY_S:
                        flush()
                    continue
                if self.use_cache and offsets.get(job.label) is None:
                    # Resume the read from the Job's cache entry where one is
                    # valid. The snapshot names only Jobs a pass has tried, so
                    # a restore is attempted once per Job.
                    restored = cache.restore(job.parser)
                    offsets[job.label] = job.state.offset if restored else -1
                job_started = time.monotonic()
                job.refresh(liveness, now=now, quiet_after=self.quiet_after)
                report = build_report(job)
                read.append((job.label, time.monotonic() - job_started))
                batch.append((job.label, report))
                if time.monotonic() - last_apply >= PROGRESS_APPLY_S:
                    flush()
            # A Job the person has moved away from, and whose process is gone,
            # keeps no full state: its cache entry keeps what was
            # read, and the row shows the cheap status from now on.
            for job in jobs:
                liveness = live[job.label]
                # The selection can move while a pass runs: read the live
                # label, so a Job the person has just opened is not released.
                # The pair view's second job counts as opened.
                if (not job.parsed or job.label == self.selected_label
                        or job.label == self._pair_beside_label):
                    continue
                if (liveness.alive or liveness.queued
                        or job.status in (Status.RUNNING, Status.QUEUED)):
                    continue
                self._release(job, offsets)
                cheap_batch.append(job.label)
            if self.use_cache and time.monotonic() - self._last_cache_save >= CACHE_SAVE_S:
                self.save_cache(offsets)
            if (self.use_cache and not self._first_save_done
                    and jobs and all(job.status_known for job in jobs)):
                # D10: the first scan that gave every Job its status is the
                # expensive one; write what it read now rather than risk a
                # pane closing in the 60 s before the timer's first save.
                self.save_cache(offsets)
                self._first_save_done = True
            self._publish_scan(started, full, discover_s, read)
            self.call_from_thread(self._apply_offsets, dict(offsets))
        finally:
            self._scan_lock.release()
        self.call_from_thread(self._apply_scan, batch, cheap_batch, True, full,
                              after_first_sync)

    def _publish_scan(self, started: float, full: bool, discover_s: float | None,
                      read: list[tuple[str, float]]) -> None:
        """Publish what this scan pass cost, so an agent can answer "why is
        the TUI slow?" without a profiler: the pass's wall time, the
        discovery's, and every job it read with its parse time, slowest
        first. A job the pass skipped is absent. A full pass is a whole walk
        -- at start, on `r`, on a sync that moved anything, or on a focus's
        rescan: `last_full` repeats those four values of the last one,
        since only a full pass has a walk and the finished jobs, and the next
        pass follows seconds later. Written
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

    def _release(self, job: Job, offsets: dict) -> None:
        """Drop a Job's full state after writing its cache entry, so the next
        full read resumes from it. Scan thread."""
        with job.lock:
            if self.use_cache:
                cache.save(job.parser)
            job.release()
        offsets[job.label] = None

    def _full_discovery(self) -> tuple[list, float]:
        """Walk the whole tree once, timing it, and keep the listing the
        later ticks re-list from. Runs on the scan thread; the
        walk's states are handed to `Listing` so the tree is not walked a
        second time."""
        states: dict = {}
        started = time.monotonic()
        refs = discover(self.root, self.exclude, states)
        self._listing = Listing(self.root, self.exclude, states)
        return refs, time.monotonic() - started

    def _new_and_gone(self, refs: list) -> tuple[list, set]:
        """Find jobs that appeared since the last listing and those whose
        directory or input is no longer there (ADR-0002). `refs` is the
        listing's current jobs -- the full walk at start or on `r`, else the
        re-listing of the directories that changed. Runs in the scan thread
        and returns the new Jobs and the removed Labels as plain data; the
        main thread applies them to the list, which is mutated only there."""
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

    def _row_cells(self, row: jobtree.Row,
                   facts: dict[str, tuple[str, str, bool]],
                   folders: dict[str, tuple[str, int] | None]) -> tuple:
        """The status cell of one tree row (D5, D9): a job's unthemed fact, or
        a folder's unthemed rollup, styled here. A job row the list holds no
        fact for is not parsed yet and keeps reading READING."""
        if row.job is None:
            return (_folder_cell(folders.get(row.key), theme_palette(self)),)
        fact = facts.get(row.job)
        if fact is None:
            return (Text(READING, style=READING_STYLE),)
        text, status_value, _no_flag = fact
        style = status_style_for(Status(status_value), False)
        return (Text(text, style=themed(style, theme_palette(self))),)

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
        if jobtree.is_folder_key(remembered):
            above = jobtree.folder_ancestors(jobtree.folder_path(remembered), entries)
        else:
            above = jobtree.ancestors(remembered, entries)
        targets = [remembered]
        targets += [jobtree.folder_key(ancestor) for ancestor in reversed(above)]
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
        rows = self.jobs_list.visible_rows
        if rows and rows[0].job is not None:
            self.selected_label = rows[0].job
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
        A job a fold hides keeps its fact in the list's memo, so opening the
        folder shows current data without a rescan; the cursor returns to the
        row it was on, or to the folder that now hides it. While a search or
        a sort is active the rows are the flat list and the cursor follows the
        selected job, or the first row when it is absent. A sort that starts or
        reverses (`to_top`) instead shows row 0 at the top and follows its job
        (sort); a search and a sort's leaving keep the selection-preserving
        path."""
        table = self.query_one("#job_table", JobTree)
        remembered = self._cursor_key()
        table.clear()
        self._update_headers(table)
        rows = self.jobs_list.rows(self._job_col_width())
        facts = self.jobs_list.facts()
        folders = self.jobs_list.folder_facts()
        # Every row is about to be painted from its fact, so any mark the
        # list holds -- a fold's revealed rows included -- is now spent.
        self.jobs_list.take_changed()
        for row in rows:
            table.add_row(row.text, *self._row_cells(row, facts, folders),
                          key=row.key)
        if to_top and rows:
            table.move_cursor(row=0)
            table.scroll_y = 0
            if rows[0].job is not None:
                self.selected_label = rows[0].job
                self.update_detail()
        elif self.search_query or self.sort_column:
            self._restore_selection(table)
        else:
            self._restore_cursor(table, remembered)

    def open_folder(self, folder: str) -> None:
        # A fold -- `l`/`h`, `E`/`W`, `⏎`, a click on a folder row -- is the
        # person acting.
        self._opening_armed = False
        if self.jobs_list.open_folder(folder):
            self._rebuild_rows()

    def close_folder(self, folder: str) -> None:
        self._opening_armed = False
        if self.jobs_list.close_folder(folder):
            self._rebuild_rows()

    def toggle_folder(self, folder: str) -> None:
        self._opening_armed = False
        if self.jobs_list.toggle_folder(folder):
            self._rebuild_rows()

    def open_all_folders(self) -> None:
        self._opening_armed = False
        if self.jobs_list.open_all_folders():
            self._rebuild_rows()

    def close_all_folders(self) -> None:
        self._opening_armed = False
        if self.jobs_list.close_all_folders():
            self._rebuild_rows()

    def _successor_label(self, removed: set) -> str | None:
        """The job row the cursor moves to when the selected job is removed
        (ADR-0002): the next job row still in the pane, else the previous,
        else None for the placeholder."""
        return self.jobs_list.successor(removed)

    def _apply_discovery(self, new: list, removed: set) -> None:
        """Apply a discovery pair on the main thread (ADR-0002). A removed job
        takes its row and its one list record with it; when it was the selected
        job, the selection moves to its neighbour so the panes never keep
        drawing a job that is not there. The list opens a newly discovered
        job's own folder itself (D10)."""
        selected_removed = self.selected_label in removed
        successor = self._successor_label(removed) if selected_removed else None
        first = self.selected_label is None and (bool(new) or bool(self.jobs))
        self.jobs_list.apply_discovery(new, removed)
        if selected_removed:
            self.selected_label = successor
        if first and self.jobs:
            # The first Jobs arrive from the worker's walk: the
            # tree opens on the Job the list names -- with no
            # status known yet, the one with the newest input or log.
            label = self.jobs_list.opening(self._opening_facts())
            if label is not None:
                self._open_at(label)
        self._follow_opening()
        self._rebuild_rows()
        if first:
            self.update_detail()
        if removed:
            if successor is not None:
                self._show_label(successor)
            else:
                self.update_detail()

    def _announce(self, raised: list) -> None:
        """Tell the person about a job event: the terminal's own notification
        (bell, OSC 9/777 -- through ssh, and through tmux with passthrough on)
        and the `--on-event` hook. A job event raises no notice on the status
        line and no toast: the person asked for these with
        `--notify` and `--on-event`, and the lines are for refusals and
        consequences."""
        driver = self._driver
        for event in raised:
            seq = notify.sequences(event, self.notify_mode)
            if seq and driver is not None:
                driver.write(seq)
            self._hook(event)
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
                if cache.save(job.parser):
                    offsets[job.label] = job.state.offset
            finally:
                job.lock.release()
        self._last_cache_save = time.monotonic()

    def _apply_scan(self, batch=(), cheap=(), final: bool = False,  # noqa: C901
                    full: bool = False, after_first_sync: bool = False) -> None:
        """Apply a batch of scan results on the main thread and repaint the
        status cells. `batch` is the Jobs a pass read in full; `cheap` names
        the Jobs it gave the cheap status. The JobsList returns the
        events the full reads raised; they are announced once, when `final`
        says the scan is done. `after_first_sync` is the pass-start fact that
        lets a remote root end the startup opening rule."""
        raised = self.jobs_list.apply_scan(batch, cheap)
        if raised:
            self._pending_events.extend(raised)
        if self._closed:
            return
        try:
            table = self.query_one("#job_table", JobTree)
        except NoMatches:
            # The app is closing: the scan worker's last batch crossed the
            # teardown, and there is no table left to paint.
            return
        # The list records each changed row's fact as it applies the batch --
        # a job's status, a folder's count -- and hands out the rows to
        # rewrite. On a tick that changed nothing the set is empty and no cell
        # is written: every widget update dirties the widget, and a repaint is
        # the whole cost of a quiet tick over ssh.
        facts = self.jobs_list.facts()
        folders = self.jobs_list.folder_facts()
        palette = theme_palette(self)
        for key in self.jobs_list.take_changed():
            if jobtree.is_folder_key(key):
                if key not in folders:
                    continue  # a fold hides the folder row
                table.update_cell(key, "status", _folder_cell(folders[key], palette),
                                  update_width=False)
                continue
            fact = facts.get(key)
            if fact is None:
                continue  # a fold hides the row, or the Job is not parsed yet
            text, status_value, _no_flag = fact
            style = status_style_for(Status(status_value), False)
            table.update_cell(key, "status",
                              Text(text, style=themed(style, palette)),
                              update_width=False)
        # A job that started and gained its log now names a different file
        # (D9): its row shows a stale name until the tree is rebuilt. Every
        # rebuild repaints every row, so it waits for the pass to end rather
        # than running on each batch of it, which would rebuild the pane
        # several times a second while a scan reads (ADR-0050). Outside a
        # pass there is none to wait for, so the check runs at once.
        if final or not self._scan_lock.locked():
            recorded = self._tree_files
            if any(job.shown_file != recorded.get(job.label) for job in self.jobs):
                self._rebuild_rows()
        self._follow_opening()
        self.update_detail()
        self._finish_pending_back()
        if final and self._pending_events:
            announced, self._pending_events = self._pending_events, []
            self._announce(announced)
        if final:
            # The startup opening rule retires for the rest of the session.
            # A local root retires it at the end of the
            # first full pass that held a Job. A remote root retires it at
            # the end of the first pass that starts after the first sync has
            # ended, whether that sync succeeded or failed: a pass over a
            # still-empty, partly synced or stale mirror must not end it, or
            # a Job the sync brings later would never win. `after_first_sync`
            # is decided on the scan worker when the pass starts, so a pass
            # already running when the sync ends does not count.
            retired = (after_first_sync if self.mirror is not None
                       else full and bool(self.jobs))
            if retired:
                self._opening_armed = False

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
        if (key is not None and not jobtree.is_folder_key(key)
                and key == self._cursor_key()):
            if self.selected_label != key:
                self.selected_label = key
                job = self.selected_job()
                if job is not None and not job.parsed:
                    self._ensure_read(job)
        # Coalesced: scrolling the job list with a held arrow key would
        # otherwise rebuild the summary, the convergence table, the whole
        # output tail and the chart once per key repeat.
        self._detail.request()

    def update_detail(self) -> None:
        job = self.selected_job()
        if job is None:
            self._render_detail(None)
            return
        if not job.status_known:
            # No scan has a status for it yet: show that, and leave the
            # half-built state alone. The scan's next apply comes back here.
            self._render_detail(None, placeholder=f"[b]{job.label}[/b]\n[dim]{READING}[/dim]")
            return
        if not job.parsed:
            # The cheap status is known while the full read is still going
            #: show the Job's identity and status at once, and
            # fill the rest when the scan's read finishes. A pane that already
            # draws this Job keeps its geometry and picks; a new one clears
            # what the last Job left, edits included.
            try:
                geometry = self.query_one("#geometry")
                summary = self.query_one("#summary", Static)
            except NoMatches:
                return
            if geometry.session.job is job:
                self._show_text(summary, f"[b]{job.label}[/b]\n{job.status.value}")
            else:
                self._render_detail(
                    None, placeholder=f"[b]{job.label}[/b]\n{job.status.value}")
            self._ensure_read(job)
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
        dropped = geometry.session.drop_stale_preview(job, point).edits_dropped
        if dropped:
            self.notify(edits_dropped_notice(dropped), severity="warning")
        geometry.show_job(job, point)
        # The second job of a pair stays opened while the pair lasts, and an
        # open pair's request is still pending; otherwise the scan is free to
        # release it.
        if geometry.session.pair is not None:
            self._pair_beside_label = geometry.session.pair.labels[1]
        elif self._pending_focus is None:
            self._pair_beside_label = None
        self._title_geometry(geometry, job, point, chart)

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

    def _publish_view(self, job: Job | None, point) -> None:  # noqa: C901, PLR0912, PLR0915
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
            # The pair view's second job and every pick with its own job;
            # both are empty or None for a single job.
            "beside": None,
            "picks": [],
            "focus": self._last_focus,
        }
        pair = geometry.session.pair
        # The pair view draws neither job's pending edits nor a QM split, so
        # it does not publish them either: they stay the session's, for the
        # single view it leaves to.
        if geometry.session.edits and pair is None:
            #: every pending edit, oldest first; `action` stays the
            # newest so a reader of an older document still works.
            actions = [edit.action for edit in geometry.session.edits]
            doc["draft"] = {"action": actions[-1], "actions": actions}
        if job is not None:
            atoms, shown = geometry_shown(job, point)
            following = chart.following
            args = steer.geometry_address(shown, following)
            file = str(job.file)
            doc["job"] = {"label": job.label, "file": file}
            where = describe_point(shown) or "latest"
            provisional = getattr(shown, "provisional", False)
            energy, de, words, _label = geometry_energy(chart, job, point, shown)
            if provisional:
                # ADR 0008: what is drawn is not a result, and the agent
                # reading this is told so in the same words the pane uses.
                where += " · provisional (not a result)"
            doc["geometry"] = {
                "shown": where,
                "following": following,
                "args": args,
                "energy_eh": energy,
                "dE_kj_mol": None if de is None else round(de, 4),
                "dE_from": words if de is not None else None,
            }
            doc["as_xyz"] = shlex.join(["orcamon", "geom", file, *args])
            if pair is not None:
                # The pair view: `selection`, `selection_atoms` and
                # `measurement` are the first job's picks in its own
                # numbering, `picks` gives every pick with the job it belongs
                # to, and every command stays None because the view is
                # read-only.
                first_count = pair.first_count
                doc["atoms_shown"] = first_count
                a_picks = [i for i in geometry.session.picks if i < first_count]
                doc["selection"] = a_picks
                doc["selection_atoms"] = [
                    {"atom": i, "element": pair.atoms[i][0]} for i in a_picks]
                if 2 <= len(a_picks) <= 4:
                    kind, value = measure(pair.atoms[:first_count], a_picks)
                    doc["measurement"] = {
                        "kind": kind, "value": round(value, 4),
                        "unit": "angstrom" if kind == "distance" else "degree",
                    }
                doc["picks"] = [
                    {"job": pair.owners[index][0], "atom": pair.owners[index][1],
                     "element": pair.atoms[index][0]}
                    for index in geometry.session.picks]
                doc["beside"] = {
                    "label": pair.labels[1], "file": pair.files[1],
                    "atoms_shown": len(pair.atoms) - first_count,
                }
                # Every as_* value is null: the pair view is read-only.
                doc["as_xyz"] = None
            else:
                doc["atoms_shown"] = len(atoms)
                doc["selection_atoms"] = [
                    {"atom": i, "element": atoms[i][0] if 0 <= i < len(atoms) else None}
                    for i in geometry.session.picks
                ]
                if 2 <= len(geometry.session.picks) <= 4 and all(
                        0 <= i < len(atoms) for i in geometry.session.picks):
                    doc["as_measure"] = shlex.join(
                        ["orcamon", "measure", file, *(str(i) for i in geometry.session.picks), *args])
                    flag = {2: "--set-distance", 3: "--set-angle",
                            4: "--set-dihedral"}[len(geometry.session.picks)]
                    doc["as_edit"] = shlex.join(
                        ["orcamon", "edit", file, flag,
                         *(str(i) for i in geometry.session.picks), "VALUE", *args,
                         "--draft", "DIR"])
                    picked = tuple(geometry.session.picks)
                    doc["selection_note"] = geometry.session.pick_problem(atoms, picked)
                if 1 <= len(geometry.session.picks) <= 2 and all(
                        0 <= i < len(atoms) for i in geometry.session.picks):
                    # D2: the person's picks are the build's --at; the agent
                    # copies this line and fills in FRAGMENT and DIR.
                    doc["as_build"] = shlex.join(
                        ["orcamon", "build", file, "--at",
                         *(str(i) for i in geometry.session.picks), "--fragment", "FRAGMENT",
                         *args, "--draft", "DIR"])
                if geometry.mode_index is not None:
                    mode = vibrations.find_mode(job.state, geometry.mode_index)
                    if mode is not None:
                        doc["mode"] = {"index": mode.index, "cm1": mode.cm1}
                doc["selection"] = list(geometry.session.picks)
                doc["group"] = sorted(geometry.session.group)
                chosen = geometry.session.group or frozenset(geometry.session.picks)
                if chosen:
                    doc["as_select"] = shlex.join(
                        ["orcamon", "select", file, "--atoms",
                         selection.cli_ranges(chosen), *args])
                if 2 <= len(geometry.session.picks) <= 4:
                    try:
                        kind, value = measure(atoms, geometry.session.picks)
                    except ValueError:
                        kind = None
                    if kind is not None:
                        doc["measurement"] = {
                            "kind": kind,
                            "value": round(value, 4),
                            "unit": "angstrom" if kind == "distance" else "degree",
                        }
                if geometry.session.qm_change is not None:
                    before, after = geometry.session.qm_change
                    doc["qm_change"] = {"before": sorted(before), "after": sorted(after)}
                    doc["as_derive"] = shlex.join(
                        ["orcamon", "derive", file, "--qm-atoms",
                         selection.cli_ranges(after), *args, "--draft", "DIR"])
                # Every pick with its own job, as the pair view gives it: for
                # one job the job is this one and the number is ORCA's.
                doc["picks"] = [
                    {"job": job.label, "atom": i,
                     "element": atoms[i][0] if 0 <= i < len(atoms) else None}
                    for i in geometry.session.picks]
                if provisional:
                    # No command may stand for a provisional geometry:
                    # `--point` is refused for it, and a command without an
                    # address would answer for the job's input geometry --
                    # another structure than the one drawn. The agent is told
                    # what is shown, and nothing addresses it until the run
                    # ends (ADR 0008).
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

    def _title_geometry(self, geometry, job: Job | None, point, chart) -> None:  # noqa: C901, PLR0912, PLR0915
        """Say WHICH geometry the pane is drawing -- and, when the requested
        one had no coordinates printed or printed only a multilayer job's QM
        subsystem, that it is drawing another -- then its Geometry energy,
        what the atoms the person picked measure on it, and the pending edits:
        one names its action, several name their count and the newest action,
        with the new bonds the composite made against the job's geometry; the
        step hint appears only while the newest edit is live (D7). The
        bottom border names the job the pane draws, so a maximized pane still
        names its file (D3).

        The pair view names both jobs as `A | B`. A measurement is drawn
        only between picks inside one molecule -- two to four of them, in that
        molecule's own numbering -- and never across the two, which is an
        artefact of the layout; the first job's is preferred when both
        molecules have two picks. The `view` document's `measurement` stays the
        first job's, so picks inside the second job draw a title measurement
        but no document one."""
        pair = geometry.session.pair
        if pair is not None:
            first = pair.atoms[:pair.first_count]
            second = pair.atoms[pair.first_count:]
            picks = tuple(geometry.session.picks)
            a_picks = tuple(i for i in picks if i < pair.first_count)
            b_picks = tuple(i - pair.first_count for i in picks
                            if i >= pair.first_count)
            title = f"{pair.labels[0]} | {pair.labels[1]} · {self._geometry_title()}"
            if len(a_picks) >= 2:
                picked = describe_measurement(first, a_picks)
            elif len(b_picks) >= 2:
                picked = describe_measurement(second, b_picks)
            elif len(a_picks) == 1:
                # One pick on the first job names its atom, as the single view
                # does; the doc's selection is likewise the first job's.
                picked = describe_measurement(first, a_picks)
            else:
                picked = ""
            if picked:
                title += f" · {picked}"
            self._write_title(geometry, title)
            self._geometry_label = _border_content(
                f"{pair.labels[0]} | {pair.labels[1]}")
            if self._status_message is not None and self.maximized:
                return
            self._write_border(geometry, self._geometry_label)
            return
        _, shown = geometry_shown(job, point)
        atoms = geometry.session.atoms_for(job, point)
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
        _orders, orders_label = geometry._orders_for(job, point)
        if orders_label:
            title += f" · orders: {orders_label}"
        segment = energy_segment(*geometry_energy(chart, job, point, shown))
        if segment:
            # Before the picks: a narrow pane clips a measurement, not the
            # number the person came for.
            title += f" · {segment}"
        picked = describe_measurement(atoms, geometry.session.picks)
        if picked:
            title += f" · {picked}"
        if geometry.session.group:
            title += f" · group {len(geometry.session.group)}"
        edits = geometry.session.edits
        if edits:
            if len(edits) == 1:
                title += f" · DRAFT {edits[-1].action}"
            else:
                title += (f" · DRAFT {len(edits)} edits · "
                          f"newest {edits[-1].action}")
            new = len(geometry.session.new_bonds())
            if new:
                title += f" · {new} NEW BOND{'S' if new != 1 else ''}"
            title += (" · +/- step, w write, esc removes newest"
                      if geometry.session.has_live_edit
                      else " · w write, esc removes newest")
        change = geometry.session.qm_change
        if change is not None:
            title += (f" · QM {len(change[0])} → {len(change[1])} · "
                      "w writes · esc drops")
        if job is not None and paths.live_path(job) is not None:
            # ADR 0008: what the pane draws for a running CREST search is not
            # a result, and the border always says so -- at the end, so no
            # measurement or group can come after it.
            title += " · running · provisional (not a result)"
        self._write_title(geometry, title)
        label = job.label if job is not None else ""
        self._geometry_label = _border_content(label)
        # A maximized pane carries the status line's notice on its bottom
        # border until the notice clears.
        if self._status_message is not None and self.maximized:
            return
        self._write_border(geometry, self._geometry_label)


def run(root: Path, args=None, skill_files: dict[str, str] | None = None) -> None:
    """Watch every ORCA job (every `<stem>.inp`) under `root`. `args` is the
    parsed `orcamon tui` command line, when there is one; `skill_files` is
    what the command hands the stale-skill check."""
    app = MonitorApp(
        root,
        liveness=getattr(args, "liveness", "auto"),
        quiet_after=getattr(args, "quiet_after", QUIET_AFTER_S),
        exclude=tuple(getattr(args, "exclude", ()) or ()),
        use_cache=not getattr(args, "no_cache", False),
        notify_mode=getattr(args, "notify", "off"),
        on_event=getattr(args, "on_event", None),
        mirror=getattr(args, "mirror", None),
        skill_files=skill_files,
    )
    app.run()
