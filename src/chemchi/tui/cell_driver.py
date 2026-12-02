"""The terminal driver the TUI runs on: the mouse is read in cells.

Textual asks the terminal whether it supports in-band resize (mode 2048) and,
on a yes, turns on pixel mouse coordinates (mode 1016) with it, without asking
whether the terminal supports those. Its parser then divides every mouse
coordinate by the pixel size of a cell from the first in-band size report on,
asked for or not. A terminal that offers in-band resize and keeps reporting
the mouse in cells therefore has every click land near the top-left corner.
chemchi resolves every click from the cell under it, so it never asks for
either mode and never rescales.

POSIX only: Textual's driver for Windows is left as it is (see
`MonitorApp.get_driver_class`).
"""
from __future__ import annotations

import os
import selectors
from codecs import getincrementaldecoder

from textual._parser import ParseError
from textual._xterm_parser import XTermParser
from textual.drivers.linux_driver import LinuxDriver
from textual.events import Key
from textual.message import Message
from textual.messages import InBandWindowResize

_NAV_KEYS = frozenset({"up", "down", "left", "right"})


def _collapse_nav_repeats(events) -> list[Message]:
    """Collapse consecutive identical arrow-key repeats within one `os.read`
    chunk so a brief PTY stall never causes rotation to overrun after key
    release."""
    out: list[Message] = []
    last_nav: str | None = None
    for event in events:
        if isinstance(event, Key) and event.key in _NAV_KEYS:
            if event.key == last_nav:
                continue
            last_nav = event.key
        else:
            last_nav = None
        out.append(event)
    return out


class _CellParser(XTermParser):
    """Textual's input parser with the switch to pixel scaling held off: an
    in-band size report still becomes a resize, and sets nothing else."""

    @property
    def mouse_pixels(self) -> bool:
        return False

    @mouse_pixels.setter
    def mouse_pixels(self, value: bool) -> None:
        pass


class CellMouseDriver(LinuxDriver):
    """Textual's POSIX driver, never in in-band resize or pixel mouse: the
    terminal's offer of them is dropped, both modes are turned off when the
    terminal is taken, and the input loop runs on `_CellParser`."""

    def process_message(self, message: Message) -> None:
        # The terminal's answer about in-band resize stops here: acting on it
        # is what turns modes 2048 and 1016 on. Resizes keep arriving through
        # SIGWINCH, as in a terminal without the mode.
        if isinstance(message, InBandWindowResize):
            return
        super().process_message(message)

    def _enable_mouse_support(self) -> None:
        # Every time the terminal is taken: a program that died in this pane
        # may have left either mode on, and a terminal that honours pixel
        # mouse would go on reporting pixels to a driver that reads cells.
        self.write("\x1b[?1016l\x1b[?2048l")
        super()._enable_mouse_support()

    def run_input_thread(self) -> None:
        """Textual's own input loop (`LinuxDriver.run_input_thread`, as of 8.2)
        on `_CellParser`. Textual builds its parser inside the loop, so
        the loop is the only place another parser can be put."""
        selector = selectors.SelectSelector()
        selector.register(self.fileno, selectors.EVENT_READ)
        parser = _CellParser(self._debug)
        decode = getincrementaldecoder("utf-8")().decode

        def process(ready: list, final: bool = False) -> None:
            for index, (_key, mask) in enumerate(ready):
                if mask & selectors.EVENT_READ:
                    last = index == len(ready) - 1
                    text = decode(os.read(self.fileno, 1024 * 4), final=final and last)
                    if not text:
                        # Stdin is a pipe that has closed.
                        break
                    for event in _collapse_nav_repeats(parser.feed(text)):
                        self.process_message(event)
            for event in parser.tick():
                self.process_message(event)

        try:
            while not self.exit_event.is_set():
                process(selector.select(0.1))
            selector.unregister(self.fileno)
            process(selector.select(0.1), final=True)
        finally:
            selector.close()
            try:
                for _event in parser.feed(""):
                    pass
            except (EOFError, ParseError):
                pass
