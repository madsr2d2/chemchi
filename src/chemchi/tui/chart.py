"""The convergence, scan and path energy chart widget."""
from __future__ import annotations

from textual.color import Color
from textual_plotext import PlotextPlot

from ..core import paths
from ..core.crestlog import crest_progress
from ..core.job import Job
from ..core.parser import HISTORY_LEN
from ..core.units import EH_TO_KJ_PER_MOL
from .theme import theme_palette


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
        # What the plot reads: the job's published snapshot when it is given
        # one, else the job itself.
        self._data: Job | None = None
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
        progress while it has none."""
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
            # must move the signature.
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

    def show_job(self, job: Job | None, data: Job | None = None) -> None:  # noqa: C901, PLR0912, PLR0915
        """Plot `job`. `data` is what is read from: the job's snapshot, which
        no scan thread is writing; the job itself when none is
        given. The job alone decides whether the selection is new."""
        data = job if data is None else data
        is_new_selection = job is not self._job
        # Rebuilding tears down and replots the whole plotext figure and then
        # refreshes the widget -- a repaint of the chart pane. On a tick where
        # no new point arrived and the ring has not moved there is nothing to
        # redraw, and this ran unconditionally every 3 seconds.
        if not is_new_selection and self._signature_of(data) == self._signature:
            return
        self._job = job
        self._data = data
        self.plt.clear_data()
        self.plt.clear_figure()
        if is_new_selection:
            self._following_latest = True
            self._selected = None
        if job is None:
            self._points = []
            self._xs = []
            self.selected_index = None
            self._signature = self._signature_of(data)
            self.refresh()
            return

        state = data.state
        mode, points = self._series(data)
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
                        # spec's fixed provisional wording.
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
                # resolution instead: the dot itself in the palette's
                # readable red, drawn after the series so it is on top.
                self.plt.scatter(
                    [xs[i]], [ys[i]], marker=POINT_MARKER,
                    color=Color.parse(theme_palette(self.app)["red"]).rgb,
                )
        self._signature = self._signature_of(data)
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
        the person scrubbed back to -- what `chemchi view` reports."""
        return self._following_latest

    @property
    def baseline(self) -> tuple[float | None, str | None]:
        """The energy the chart plots against and the words it calls it.

        The one source of truth for the chart's own titles, the geometry
        pane's border and the published view document: a baseline is a fact
        about what the chart has chosen to plot, not about the job. It is
        None for the SCF chart of a single point, whose x axis is iterations
        rather than geometries. The words are the ones chemchi's output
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
            # first the job computed -- `chemchi energies` says the same.
            full = self._data is not None and len(self._data.state.points) >= HISTORY_LEN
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
        """Scrub to the point `chemchi focus` names, by the job's own
        numbering: an IRC/NEB point index, a scan step or an optimization
        cycle. False when this job's chart holds no such point, so the caller
        can say so and leave the newest showing."""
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
        if self._data is None or not self._data.state.scan.points:
            return
        self.all_cycles = not self.all_cycles
        self._following_latest = True
        self.app.update_detail()
