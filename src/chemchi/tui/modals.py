"""Modal overlays, prompts and panels shared across the TUI."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.content import Content
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from ..core.job import InputText
from .theme import pickable_themes


def popup(title: str, keys: str) -> Vertical:
    """The one frame every pop-up shares: a centred `#popup` Vertical
    with the shared border, titled `title` and subtitled with the keys that
    close it. Both are drawn as written: Textual reads a plain string as
    markup, which would eat a file name's `[red]`."""
    box = Vertical(id="popup")
    box.border_title = Content(title)
    box.border_subtitle = Content(keys)
    return box


class OverlayScreen(ModalScreen):
    """A prompt drawn over the app.

    Every pop-up's content sits in the one frame `popup()` builds, so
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
    on enter and None on escape. `title` names the box in the shared
    frame."""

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
        # about.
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


# What `?` shows: one entry per action group, as (what triggers it -- a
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
# · picks. Each name is a group from `KEY_PANEL`.
KEY_PANEL_COLUMNS = (("jobs", "app"), ("chart", "geometry · view"),
                     ("geometry · picks",))


class KeysPanel(OverlayScreen):
    """`?`: every key in three compact columns, grouped by the widget it acts
    on.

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
            # The columns can be wider than a narrow pane's frame; the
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
    """`T`: Textual's themes, previewed as the highlight moves.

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
