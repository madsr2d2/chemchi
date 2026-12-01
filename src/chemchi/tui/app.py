from __future__ import annotations

import asyncio
import os
import signal
import threading
import time
from pathlib import Path

from rich.text import Text
from textual import constants as textual_constants
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.css.query import NoMatches
from textual.driver import Driver
from textual.events import (Click, Key, MouseDown, MouseScrollDown, MouseScrollLeft,
                            MouseScrollRight, MouseScrollUp, Resize)
from textual.widgets import DataTable, Input, Static
from textual.widgets.data_table import CellDoesNotExist, ColumnKey, RowDoesNotExist

from ..core import cache, cheap, paths, remote, steer, vibrations
from ..core.discovery import Listing
from ..core.geometry import REPRESENTATION_NAMES, describe_measurement
from ..core.job import Job
from ..core.liveness import QUIET_AFTER_S, lookup, make_probe, resolved
from ..core.report import (
    STATUS_STYLE, build_report, describe_point, geometry_shown,
    render_summary_markup, status_style_for, summary_lines,
)
from ..core.status import Status, may_still_run
from ..shared import skillcheck
from . import focus, jobtree, notify, pairview, scan, settings, viewdoc
from .chart import ConvergencePlot, energy_segment, geometry_energy
from .geometry_pane import Coalescer, TextGeometry, edits_dropped_notice
from .jobslist import JobsList
from .modals import DeletePrompt, InputPanel, KeysPanel, OverlayScreen, ThemePicker
from .theme import pickable_themes, summary_renderable, theme_palette, themed, themed_markup

REFRESH_SECONDS = 3.0

# How often a remote root's mirror is brought up to date while the TUI runs.
# `r` syncs at once; the periodic sync is started as a worker, so the
# screen never blocks on ssh.
REMOTE_SYNC_S = 15.0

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

# The list has a name and a short status; the summary carries the rest.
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

# Window over which repeated input is folded into one action. Long enough to
# swallow a held key's repeat rate, short enough that a single press still
# feels immediate -- which it is, because the first press of a burst is acted
# on at once (see Coalescer). The jobs list uses this fixed window; the
# geometry pane takes its window from its frame pacer instead.
COALESCE_S = 0.12

# How often the TUI looks for an agent's `chemchi focus` request. How long a
# request naming a job that is not parsed yet is kept is `focus.FOCUS_WAIT_S`.
FOCUS_CHECK_S = 0.5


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


# The style each kind a folder row's rollup holds takes in its
# row's status cell. The precedence and the plain wording stay in the pure
# tree, so the application only maps a kind to the palette.
FOLDER_STYLE = {
    "failed": STATUS_STYLE[Status.FAILED],
    "running": STATUS_STYLE[Status.RUNNING],
    "queued": STATUS_STYLE[Status.QUEUED],
}


def _folder_cell(rollup: tuple[str, int] | None, palette: dict[str, str]) -> Text:
    """A folder row's status cell: the list's unthemed rollup -- the
    pure tree's most severe kind and its count -- worded by the pure tree and
    themed here; empty when the rollup shows nothing, which includes the row
    shown open directly over a file row that carries the status."""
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
    """The job list, as a tree of folders and files that folds.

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

    _user_move = False

    def post_message(self, message) -> bool:
        """Tag row highlights produced by direct user cursor/click actions so
        programmatic rebuilds and focus moves never masquerade as user
        navigation."""
        if isinstance(message, DataTable.RowHighlighted):
            message._from_user = self._user_move
        return super().post_message(message)

    def _run_user_move(self, fn, *args, **kwargs):
        prev = self._user_move
        self._user_move = True
        try:
            return fn(*args, **kwargs)
        finally:
            self._user_move = prev

    def action_cursor_down(self) -> None:
        self._run_user_move(super().action_cursor_down)

    def action_cursor_up(self) -> None:
        self._run_user_move(super().action_cursor_up)

    def action_page_down(self) -> None:
        self._run_user_move(super().action_page_down)

    def action_page_up(self) -> None:
        self._run_user_move(super().action_page_up)

    def action_scroll_top(self) -> None:
        self._run_user_move(super().action_scroll_top)

    def action_scroll_bottom(self) -> None:
        self._run_user_move(super().action_scroll_bottom)

    async def on_event(self, event) -> None:
        if isinstance(event, Click):
            prev = self._user_move
            self._user_move = True
            try:
                await super().on_event(event)
            finally:
                self._user_move = prev
            return
        await super().on_event(event)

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


class MonitorApp(App):
    TITLE = "chemchi"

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

    # The `?` keys panel replaced Textual's ctrl+p command palette.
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
        """Where Textual would run on its own POSIX driver, run on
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
        # The theme chosen last time is applied before the first frame;
        # an unknown name (an older or another chemchi's setting) is ignored,
        # as is an ANSI theme the picker no longer offers.
        saved_theme = settings.load().get("theme")
        if isinstance(saved_theme, str) and saved_theme in pickable_themes(self):
            self.theme = saved_theme
        else:
            self.theme = "tokyo-night"
        self.root = root.resolve()
        # The mirror when ROOT is a remote root: the TUI syncs it on a
        # timer and on `r`, off the main thread, and reads its liveness from
        # the remote's last sync.
        self.mirror = mirror
        # The files this chemchi ships as its skill, for the stale-skill line.
        # `chemchi tui` hands them in; an app built without them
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
        # The first scan in which every job is parsed writes the cache
        # once, without waiting for the 60 s timer -- that cold scan is the
        # expensive one to repeat after a restart.
        self._first_save_done = False
        # The loop and signals `on_mount` registered, for `on_unmount`.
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
        # selection and the derived rows; the
        # application is a thin adapter that paints its rows and themes them.
        self.jobs_list = JobsList()
        self.maximized = False
        self.side_width = SIDE_WIDTH_DEFAULT
        # What each pane is currently SHOWING. Every widget update dirties the
        # widget and a dirty widget is a repaint, which over ssh is the whole
        # cost of a tick on which nothing actually changed -- so each of these
        # exists to let an unchanged pane be left alone entirely. The job and
        # folder rows' facts and repaint marks are the JobsList's;
        # only the summary, chart and geometry text still memoise here.
        self._rendered_text: dict[str, str] = {}
        self._detail = Coalescer(self, COALESCE_S, self.update_detail)
        # Held for the duration of a scan. Ticks are 3s apart but a scan can
        # outlast one on a big tree, and two of them would be mutating the
        # same JobState objects from two threads.
        self._scan_lock = threading.Lock()
        # True while a scan pass is running until its final batch is applied on
        # the main thread; `_first_pass_done` turns True when the first pass
        # ends so the view file can report scanning at start without rewriting
        # on later quiet ticks.
        self._scan_active = self._first_pass_done = False
        # What `_publish_view` last wrote, without its timestamp: a tick that
        # changed nothing must not rewrite the shared state file.
        self._published: dict | None = None
        # Set on the way out, so a scan still unwinding does not write its
        # cost file back after `on_unmount` removed it.
        self._exiting = False
        # The last full pass's part of the scan file, which every later pass
        # repeats, because a pass 3 s later would otherwise replace the only
        # record of a discovery and of the finished jobs.
        self._last_full_scan: dict | None = None
        # The agent's last `chemchi focus`, published for the agent to
        # read back in the view file.
        self._last_focus: dict | None = None
        # The focus request being taken, held while its job is not parsed yet;
        # `_check_focus` owns it from `take_focus` to `_finish_focus`.
        self._pending_focus: dict | None = None
        # Labels held open strictly for a pending focus request, separate from
        # `_pair_beside_label` so cancelling a pending focus never drops an
        # already-shown pair's retention.
        self._pending_focus_holds: set[str] = set()
        # Monotonic clock for focus deadlines; tests may supply their own.
        self._clock = time.monotonic
        # The pair view's second job: while it is named here the scan
        # counts it opened, reads it in full and does not release it.
        self._pair_beside_label: str | None = None
        # Where `b` returns to: (label, selection, mode index) as they were
        # before the agent's last focus. One level only, by decision.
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
    # one owner.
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
        """Set the line's resting content: the root, or a remote root's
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
        # naming a dead pid; take them before this one publishes its own.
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
        # Publish immediately with `scanning: True` so `chemchi view` and
        # `chemchi focus` see a live TUI even before a long first pass ends.
        self._publish_view(None, None)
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
            # No mirror: the subtitle names the tree this TUI watches.
            self._set_status_line(str(self.root))
        self._show_skill_warning()
        # A theme change re-themes what this app wrote from the palette.
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        # A pane the multiplexer closes gets SIGHUP before Textual can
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
        on disk would name a pid that no longer answers. It writes the
        cache first: this is the last point at which the jobs are still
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
        with a short lock timeout and exit."""
        if self.use_cache:
            self.save_cache(lock_timeout=1.0)
        self.exit()

    def _on_theme_changed(self, theme) -> None:
        """The theme's variables must be the new theme's before `_retheme`
        reads them: a signal fires with the theme, but `theme_variables`
        only follows it on the next refresh, so re-theme after that."""
        self.call_after_refresh(self._retheme)

    def _retheme(self) -> None:
        """Every colour this app wrote came from the old palette, so forget
        what was rendered and render again: the status cells, the folder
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
        """`b`: cancel any pending focus request and return to the job, atoms
        and mode that were on screen before the agent's last completed
        `chemchi focus`. One level, by decision."""
        cancelled = self._pending_focus is not None
        if cancelled:
            self._cancel_pending_focus()
        if self._back is None:
            if not cancelled:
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
        """Why this pane refuses to preview or write an edit, or None:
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
        the same atoms picked; a move draft also carries the group that
        moved, so it is highlighted like the edit was. An agent's
        waiting request is answered first, and the draft stays written: a
        person's `w` must never consume the answer an agent's `chemchi focus`
        waits for."""
        if self._pending_focus is not None:
            self.notify("draft written but not shown: an agent's focus request is waiting")
            return
        now = self._clock()
        request = {
            "id": None, "file": str(inp_path), "atoms": list(atoms),
            "_since": now, "_own": True,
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
        before = self.selected_label
        self._opening_armed = False
        self._rebuild_rows(to_top=self.jobs_list.cycle_sort(column))
        if self.selected_label is not None and self.selected_label != before:
            self._cancel_pending_focus()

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
            if job is None or not os.path.lexists(path) or not scan.job_on_disk(job):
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
        before = self.selected_label
        self.search_query = event.input.value
        # A Search is the person acting.
        self._opening_armed = False
        self._rebuild_rows()
        if self.selected_label is not None and self.selected_label != before:
            self._cancel_pending_focus()

    def _select_label(self, label: str) -> None:
        """Show the job someone chose. Choosing one retires the startup opening
        rule, which would otherwise move the view away again while
        the first pass runs."""
        self._opening_armed = False
        self._show_label(label)

    def _show_label(self, label: str) -> None:
        """Show `label`'s job, opening the folders above it first, then
        moving the table cursor to its row: the agent names the job, and its
        row can have moved since the agent read the view file. A label that
        names no job in the list is ignored -- the pane keeps whatever it was
        showing. A search that hides the job is cleared first, so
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
        """The facts `JobsList.opening` ranks, from `scan.opening_facts`."""
        return scan.opening_facts(self.jobs)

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

    def _cancel_pending_focus(self) -> None:
        """Cancel a pending own-draft or agent focus because the person
        deliberately navigated to another job or pressed `b`."""
        doc = self._pending_focus
        if doc is None:
            return
        beside_label = focus.beside_label_for(doc, self.jobs)
        self._finish_focus(
            doc, False, focus.CANCELLED_MESSAGE,
            beside_label=beside_label, notice=focus.cancel_notice(doc))

    def _check_focus(self) -> None:
        """Take an agent's `chemchi focus` request, if one waits, and show it.
        On a timer: the request file is claimed by a rename, so the
        CLI's own wait ends the moment the TUI has taken it, not when the
        person acknowledges it. A request naming a job that is not parsed yet
        is kept for one absolute `focus.FOCUS_WAIT_S` deadline across all
        pending states (and asks for one rescan for an absent job), so a draft
        input the agent has just written can still be shown.

        A request with `beside` waits for both jobs the same way: pending
        targets are held open for the scan without disturbing any already
        shown pair's retention, and the pair is drawn only once both are
        parsed. The answer echoes the second job's label, so `focus --beside`
        can tell a TUI that shows pairs from one that would silently show the
        first job alone."""
        now = self._clock()
        first_pass = not self._first_pass_done
        doc = self._pending_focus
        if doc is None or not doc.get("_own"):
            newer = steer.take_focus(os.getpid())
            if newer is not None:
                newer["_since"] = now
                self._pending_focus = newer
                self._pending_focus_holds.clear()
                # An agent focus wins over the startup opening rule and retires
                # it: one waiting at startup or arriving during the first pass.
                self._opening_armed = False
                doc = newer
        if doc is None:
            return
        request = focus.check(doc, self.root)
        if isinstance(request, str):
            self._finish_focus(doc, False, request)
            return
        waited = focus.elapsed(doc, now, first_pass=first_pass)
        try:
            self.query_one("#geometry")
            pane_ready = True
        except NoMatches:
            pane_ready = False
        target = next((j for j in self.jobs if j.file.resolve() == request.path), None)
        first_ready = target is not None and target.snapshot is not None
        decision = focus.decide(
            request, self.jobs, waited=waited,
            rescanned=bool(doc.get("_rescan")), scanning=self._scan_active,
            first_ready=first_ready, pane_ready=pane_ready,
            first_pass=first_pass)
        if decision.kind == focus.REFUSE:
            self._finish_focus(doc, False, decision.message,
                               beside_label=decision.beside_label)
            return
        self._pending_focus_holds = {
            label for label in (decision.hold_first, decision.hold)
            if label is not None}
        if decision.kind == focus.REDISCOVER:
            # A job may have appeared since the last discovery: ask for one,
            # and only one, so a draft input can be found.
            doc["_rescan"] = True
            self._force_discover = True
            self.refresh_all()
            return
        if decision.kind == focus.WAIT:
            if decision.scan:
                self.refresh_all()
            return
        self._show_focus(doc, request, decision.job, decision.other)

    def _show_focus(self, doc: dict, request: focus.Request, job: Job,
                    other: Job | None) -> None:
        """Show the job a focus request names, with its picks, or the pair of
        jobs in one view, then answer the request."""
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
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
        if other is None and geometry.session.pair is not None:
            # A plain focus arriving during the pair view leaves it and shows
            # its job as usual.
            geometry.session.clear_pair()
            self._pair_beside_label = None
        self._select_label(job.label)
        if geometry.session.job is not job:
            return
        chart = self.query_one("#chart", ConvergencePlot)
        notes = []
        for key, value in request.select:
            if not chart.select_point(**{key: value}):
                notes.append(focus.point_note(focus.POINT_NAMES[key], value))
        if other is None:
            self._focus_single(geometry, request, notes)
            beside_label = None
        else:
            self._focus_pair(geometry, request, (job, other), notes)
            self._pair_beside_label = other.label
            beside_label = other.label
        message = focus.message(job.label, beside_label, notes)
        self._back = doc["_back"]
        if doc.get("_own"):
            self.notify(f"showing the draft {job.label} (b goes back)", timeout=8)
        else:
            self.notify(f"agent: {message} (b goes back)", timeout=8)
        self._finish_focus(doc, True, message, beside_label=beside_label)

    def _focus_single(self, geometry, request: focus.Request, notes: list) -> None:
        """Pick the atoms, show the group and the mode a plain focus asks for,
        adding a note for each the pane could not show."""
        job = geometry.session.job
        atoms = geometry_shown(geometry.session.data_for(job),
                               self.query_one("#chart", ConvergencePlot).selected_point())[0]
        wanted = focus.picks(request, len(atoms))
        notes.extend(wanted.notes)
        if wanted.atoms:
            geometry.set_selection(wanted.atoms)
        if wanted.group is not None:
            geometry.set_group(wanted.group)
        if request.mode is not None and not geometry.show_mode(request.mode):
            notes.append(f"mode {request.mode} not shown: no such mode")

    def _focus_pair(self, geometry, request: focus.Request, jobs: tuple,
                    notes: list) -> None:
        """Draw two jobs in one view, laid out by `pairview`, with the picks
        of each, adding a note for a pick list that does not parse."""
        job, other = jobs
        first_point = self.query_one("#chart", ConvergencePlot).selected_point()
        first_atoms = geometry_shown(job.snapshot or job, first_point)[0]
        second_atoms = geometry_shown(other.snapshot or other, None)[0]
        wanted = focus.picks(request, len(first_atoms), with_group=False)
        second_picks, second_notes = focus.beside_picks(
            request, len(second_atoms), other.label)
        notes.extend(wanted.notes)
        notes.extend(second_notes)
        first, second = pairview.layout(
            first_atoms, wanted.atoms[0] if wanted.atoms else None,
            second_atoms, second_picks[0] if second_picks else None)
        # The pair is a snapshot: an animation would draw displaced atoms the
        # layout no longer describes.
        geometry.clear_mode()
        geometry.session.show_pair(
            job, first_point, job.label, first, other, other.label, second,
            first_picks=wanted.atoms, second_picks=second_picks,
            first_file=str(job.file), second_file=str(other.file))
        geometry.show_job(job, first_point, job.snapshot)

    def _finish_focus(self, doc: dict, ok: bool, message: str,
                      beside_label: str | None = None,
                      notice: str | None = None) -> None:
        """Finish one `chemchi focus` request: publish the answer the CLI
        waits for in the view file, warn the person when it could not be
        shown, and let the next request be taken. `focus.answer` says what is
        published and for which requests."""
        self._pending_focus = None
        self._pending_focus_holds.clear()
        reply = focus.answer(doc, ok, message, beside_label)
        if reply is not None:
            self._last_focus = reply
        if not ok:
            self.notify(
                notice if notice is not None else focus.refusal_notice(doc, message),
                severity="warning", timeout=8)
        self.update_detail()
        if reply is not None:
            self._ensure_focus_receipt_published()

    def _ensure_focus_receipt_published(self) -> None:
        """Publish `_last_focus` directly when detail could not render or the
        geometry pane is absent, so `chemchi focus` still receives its
        terminal receipt without waiting for a render."""
        if self._exiting or self._last_focus is None:
            return
        if (self._published is not None
                and self._published.get("focus") == self._last_focus):
            return
        if self._published is not None:
            doc = dict(self._published, focus=self._last_focus)
        else:
            doc = viewdoc.build(viewdoc.ViewValues(
                pid=os.getpid(), host=steer.host_name(),
                root=str(self.root), focus=self._last_focus,
                scanning=not self._first_pass_done))
        self._published = viewdoc.without_stamp(doc)
        doc[viewdoc.STAMP] = time.time()
        try:
            steer.write_json(steer.view_path(), doc)
        except OSError:
            pass

    def _geometry_title(self) -> str:
        """The title names the view -- representation, see-through,
        the mode -- and nothing about how it is drawn."""
        try:
            geometry = self.query_one("#geometry")
        except NoMatches:
            return "geometry"
        parts = [REPRESENTATION_NAMES[geometry.representation]]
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
        pane and push the status column's right edge under the bar."""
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
        """`m`: give the geometry the whole screen, or put the side back.
        Focus follows the pane that survives: hiding the side would
        otherwise leave the hidden search box holding the keyboard."""
        self.maximized = not self.maximized
        self.screen.set_class(self.maximized, "maximized")
        if self.maximized:
            self.query_one("#geometry").focus()
        else:
            self.query_one("#job_table", JobTree).focus()
        self._paint_status_line()

    def action_toggle_summary(self) -> None:
        """`S`: hide the summary so the job list grows into its rows."""
        self.screen.toggle_class("no-summary")

    def action_toggle_chart(self) -> None:
        """`C`: hide the convergence chart so the job list grows into its
        rows. A tiny terminal already hides the chart, so the key must
        not record a hide the person never saw."""
        if self.screen.has_class("tiny"):
            return
        self.screen.toggle_class("no-chart")

    def action_show_keys(self) -> None:
        """`?`: the key panel."""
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
        """`T`: choose the colour scheme, previewed as the highlight moves.
        Enter saves the kept name; an unwritable config says so and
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
        """Bring a remote root's mirror up to date, off the main thread.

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
        parse took.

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
        self._scan_active = True
        started = time.monotonic()
        # Whether this pass may end the startup opening rule on a remote root
        #: decided here, when the pass starts, so a pass already
        # running when the first sync ends does not count. It crosses to the
        # main thread with this pass's final apply.
        after_first_sync = self._first_sync_ended
        discover_s: float | None = None
        read: list[tuple[str, float]] = []
        completed = False
        try:
            offsets = self.call_from_thread(self.jobs_list.offsets)
            jobs = list(self.jobs)
            # The per-Job stat drops a Job removed from disk within
            # a tick, without asking the walk to decide it.
            gone_now = scan.gone_from_disk(jobs)
            if gone_now:
                self.call_from_thread(self._apply_discovery, [], gone_now)
                jobs = [job for job in jobs if job.label not in gone_now]
            full = scan.discovery_kind(self._listing is not None,
                                       self._force_discover) == "full"
            if full:
                self._force_discover = False
                self._listing, refs, discover_s = scan.full_discovery(
                    self.root, self.exclude)
            else:
                refs = self._listing.refresh()
            new, gone = scan.new_and_gone(self.jobs, refs, self.root)
            if new:
                self.call_from_thread(self._apply_discovery, new, gone)
            elif gone:
                self.call_from_thread(self._apply_discovery, [], gone)
            if full or new:
                # Newly discovered Jobs are read in this pass, so the rows have
                # their statuses at once rather than a tick later: the start
                # walk's list was empty, and a forced walk or relist may have
                # found Jobs the pass had not captured.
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
            last_apply = time.monotonic()
            batch = []
            cheap_batch = []

            def flush() -> None:
                """Push what this pass has so far to the table:
                rows fill in as the pass reads instead of only at its end."""
                nonlocal batch, cheap_batch, last_apply
                self.call_from_thread(self._apply_scan, list(batch),
                                      list(cheap_batch))
                batch, cheap_batch = [], []
                last_apply = time.monotonic()

            held_labels = self._focus_holds(jobs)
            for job in scan.read_order(jobs, selected, held_labels):
                liveness = live[job.label]
                choice = scan.choose(
                    job, liveness, full=full, selected=selected,
                    beside_label=self._pair_beside_label, cheap_status=self._cheap,
                    now=now, quiet_after=self.quiet_after,
                    held=held_labels)
                if choice.kind == scan.SKIP:
                    continue
                if choice.kind == scan.CHEAP:
                    if choice.release_first:
                        # Left while quiet or not run: the full state goes
                        # now, as for any Job the person moved away from.
                        self._release(job, offsets)
                    job.set_cheap(choice.answer.status, liveness,
                                  choice.answer.has_out)
                    cheap_batch.append(job.label)
                    if scan.progress_due(last_apply, time.monotonic()):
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
                job.publish()
                read.append((job.label, time.monotonic() - job_started))
                batch.append((job.label, report))
                if scan.progress_due(last_apply, time.monotonic()):
                    flush()
            # A Job the person has moved away from, and whose process is gone,
            # keeps no full state: its cache entry keeps what was
            # read, and the row shows the cheap status from now on.
            for job in scan.to_release(jobs, live, self.selected_label,
                                       self._pair_beside_label,
                                       self._focus_holds(jobs)):
                self._release(job, offsets)
                cheap_batch.append(job.label)
            if scan.cache_save_due(self.use_cache, self._last_cache_save,
                                   time.monotonic()):
                self.save_cache(offsets)
            if scan.first_save_due(self.use_cache, self._first_save_done, jobs):
                # The first scan that gave every Job its status is the
                # expensive one; write what it read now rather than risk a
                # pane closing in the 60 s before the timer's first save.
                self.save_cache(offsets)
                self._first_save_done = True
            self._publish_scan(started, full, discover_s, read)
            self.call_from_thread(self._apply_offsets, dict(offsets))
            completed = True
        finally:
            if not completed:
                self._scan_active = False
            self._scan_lock.release()
        self.call_from_thread(self._apply_scan, batch, cheap_batch, True, full,
                              after_first_sync)

    def _focus_holds(self, jobs: list[Job]) -> frozenset[str]:
        """Labels held open for a pending focus: explicit holds plus any job in
        `jobs` whose file matches the pending focus request."""
        return (frozenset(self._pending_focus_holds)
                | focus.target_labels(self._pending_focus, jobs))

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
        atomically beside the view file, by this TUI alone, after each pass.
        A pass still unwinding as the TUI exits writes nothing:
        `on_unmount` has already removed the file, and a stale one would name
        a dead pid."""
        if self._exiting:
            return
        cost = scan.pass_cost(time.monotonic() - started, discover_s, read,
                              time.time())
        doc = scan.scan_document(cost, full, self._last_full_scan, os.getpid(),
                                 self.root)
        if full:
            self._last_full_scan = cost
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

    def _tree_entries(self) -> list[tuple[str, str]]:
        """Every job's `(label, tree_path)`, for `jobtree`. Delegates to
        the JobsList, which also records each job's path and shown file."""
        return self.jobs_list.entries()

    def _jobs_under(self, folder: str, parsed_only: bool = True) -> list[Job]:
        """The jobs a folder row counts: parsed ones still on disk. With
        `parsed_only` False, every job under the folder, which is what the
        folder row's Delete names and removes (delete)."""
        return self.jobs_list.jobs_under(folder, parsed_only)

    def _row_cells(self, row: jobtree.Row,
                   facts: dict[str, tuple[str, str, bool]],
                   folders: dict[str, tuple[str, int] | None]) -> tuple:
        """The status cell of one tree row: a job's unthemed fact, or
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
        rebuild. A highlight delivered while the pane is unmounting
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
        folder row a fold still shows it under."""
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
        """Rebuild the visible list after a fold, a search or a sort.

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
        """The job row the cursor moves to when the selected job is removed:
        the next job row still in the pane, else the previous, else None for
        the placeholder."""
        return self.jobs_list.successor(removed)

    def _apply_discovery(self, new: list, removed: set) -> None:
        """Apply a discovery pair on the main thread. A removed job
        takes its row and its one list record with it; when it was the selected
        job, the selection moves to its neighbour so the panes never keep
        drawing a job that is not there. The list opens a newly discovered
        job's own folder itself."""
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
        if final:
            self._scan_active = False
            self._first_pass_done = True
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
        # A job that started and gained its log now names a different file:
        # its row shows a stale name until the tree is rebuilt. Every
        # rebuild repaints every row, so it waits for the pass to end rather
        # than running on each batch of it, which would rebuild the pane
        # several times a second while a scan reads. Outside a
        # pass there is none to wait for, so the check runs at once.
        if final or not self._scan_lock.locked():
            recorded = self._tree_files
            if any(job.shown_file != recorded.get(job.label) for job in self.jobs):
                self._rebuild_rows()
        self._follow_opening()
        self.update_detail()
        self._finish_pending_back()
        if final:
            self._finish_scan_apply(full, after_first_sync)
        if self._pending_focus is not None:
            self._check_focus()

    def _finish_scan_apply(self, full: bool, after_first_sync: bool) -> None:
        """Announce a completed pass's events and retire the startup opening
        rule when the pass qualifies."""
        if self._pending_events:
            announced, self._pending_events = self._pending_events, []
            self._announce(announced)
        # The startup opening rule retires for the rest of the session.
        # A local root retires it at the end of the first full pass that held
        # a Job. A remote root retires it at the end of the first pass that
        # starts after the first sync has ended, whether that sync succeeded
        # or failed: a pass over a still-empty, partly synced or stale mirror
        # must not end it, or a Job the sync brings later would never win.
        # `after_first_sync` is decided on the scan worker when the pass
        # starts, so a pass already running when the sync ends does not count.
        if scan.opening_retired(after_first_sync, self.mirror is not None,
                                full, bool(self.jobs)):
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
        # A folder row is not a job: the detail panes stay on the
        # last job, and only a job row moves the selection. Compare with the
        # row the cursor is actually on: a rebuild clears the table, and
        # adding its first row to the empty table posts a transient highlight
        # for that row before `_restore_cursor` has moved the cursor back --
        # without this, a fold with a job at row 0 would select it and drag
        # the panes off the last job.
        if (key is not None and not jobtree.is_folder_key(key)
                and key == self._cursor_key()):
            if self.selected_label != key:
                self.selected_label = key
                if getattr(event, "_from_user", False):
                    self._cancel_pending_focus()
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
        snapshot = job.snapshot
        if snapshot is None:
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
        # The panes render the snapshot the scan thread published after its
        # last read of this job, so the render never waits for the job's lock
        # and never skips.
        self._render_detail(job, snapshot=snapshot)

    def _render_detail(self, job: Job | None, placeholder: str = "No job selected",
                       snapshot: Job | None = None) -> None:
        try:
            summary = self.query_one("#summary", Static)
            chart = self.query_one("#chart", ConvergencePlot)
            geometry = self.query_one("#geometry")
        except NoMatches:
            # A coalesced update can fire after the screen is torn down.
            return

        chart.show_job(job, snapshot)
        point = chart.selected_point()
        dropped = geometry.session.drop_stale_preview(job, point, snapshot).edits_dropped
        if dropped:
            self.notify(edits_dropped_notice(dropped), severity="warning")
        geometry.show_job(job, point, snapshot)
        # The second job of a pair stays opened while the pair lasts;
        # pending-focus holds live in `_pending_focus_holds` separately.
        if geometry.session.pair is not None:
            self._pair_beside_label = geometry.session.pair.labels[1]
        else:
            self._pair_beside_label = None
        self._title_geometry(geometry, job, point, chart)

        if job is None:
            self._show_text(summary, placeholder)
            self._publish_view(None, None)
            return

        report = build_report(job if snapshot is None else snapshot)
        palette = theme_palette(self)
        # The key is the themed markup, not the renderable: it changes with
        # either the rows or the palette, which is exactly when the summary
        # must be replaced. The plain text alone would not.
        shown = themed_markup(render_summary_markup(report), palette)
        if self._rendered_text.get("summary") != shown:
            self._rendered_text["summary"] = shown
            summary.update(summary_renderable(summary_lines(report), palette))
        self._publish_view(job, point)

    def _publish_view(self, job: Job | None, point) -> None:
        """Write what the TUI is showing to the shared state file, so an
        agent's `chemchi view` can read which job, which geometry and which
        atoms the person means. Called from `_render_detail`, the one path
        every change on screen goes through.

        The values are read off the chart and the geometry session here and
        the document is built from them in `viewdoc`, which also compares it
        with the last one written: a tick that changed nothing must not
        rewrite the file."""
        if self._exiting:
            return
        try:
            chart = self.query_one("#chart", ConvergencePlot)
            geometry = self.query_one("#geometry")
        except NoMatches:
            # A last render can fire after the screen is torn down: nothing
            # is on screen to publish.
            return
        session = geometry.session
        common = {
            "pid": os.getpid(), "host": steer.host_name(), "root": str(self.root),
            "focus": self._last_focus, "pair": session.pair,
            "actions": tuple(edit.action for edit in session.edits),
            "scanning": not self._first_pass_done,
        }
        if job is None:
            values = viewdoc.ViewValues(**common)
        else:
            # Read from the snapshot the pane drew.
            data = session.data_for(job)
            atoms, shown = geometry_shown(data, point)
            energy, de, words, _label = geometry_energy(chart, data, point, shown)
            found = (vibrations.find_mode(data.state, geometry.mode_index)
                     if geometry.mode_index is not None else None)
            values = viewdoc.ViewValues(
                job_label=data.label, job_file=str(data.file), atoms=atoms,
                shown=shown, following=chart.following, energy=energy, de=de,
                de_from=words, picks=tuple(session.picks), group=session.group,
                qm_change=session.qm_change, pick_problem=session.pick_problem,
                mode=None if found is None else {"index": found.index, "cm1": found.cm1},
                **common)
        doc = viewdoc.build(values)
        if viewdoc.unchanged(doc, self._published):
            return
        self._published = viewdoc.without_stamp(doc)
        doc[viewdoc.STAMP] = time.time()
        try:
            steer.write_json(steer.view_path(), doc)
        except OSError:
            # A read-only state directory must not stop the TUI.
            pass

    def _title_geometry(self, geometry, job: Job | None, point, chart) -> None:  # noqa: C901, PLR0912, PLR0915
        """Say WHICH geometry the pane is drawing -- and, when the requested
        one had no coordinates printed or printed only a multilayer job's QM
        subsystem, that it is drawing another -- then its Geometry energy,
        what the atoms the person picked measure on it, and the pending edits:
        one names its action, several name their count and the newest action,
        with the new bonds the composite made against the job's geometry; the
        step hint appears only while the newest edit is live. The
        bottom border names the job the pane draws, so a maximized pane still
        names its file.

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
        data = geometry.session.data_for(job)
        _, shown = geometry_shown(data, point)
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
        segment = energy_segment(*geometry_energy(chart, data, point, shown))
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
        if data is not None and paths.live_path(data) is not None:
            # What the pane draws for a running CREST search is not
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
    parsed `chemchi tui` command line, when there is one; `skill_files` is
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
