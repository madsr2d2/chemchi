"""Which geometry pane this terminal can show: kitty or text.

    auto  text under herdr, and text inside tmux or screen (Kitty graphics
          through a multiplexer is fragile, and `--graphics kitty` forces
          it); otherwise ASK the terminal, and use kitty only if it says it
          supports the protocol.
    text  always works, everywhere.

The pixel mode also needs the `images` extra; without it the answer is
text, with a note saying why.

Asking is a Kitty graphics query followed by a primary device-attributes
request (DA1). Every terminal answers DA1; one that speaks the Kitty
protocol answers the query first. So: OK before DA1 means kitty, DA1 alone
means no, silence past the timeout means no. This runs before Textual
starts, with the terminal briefly in raw mode and restored in a `finally`.
"""
from __future__ import annotations

import os
import re
import select
import struct
import sys
import time

GRAPHICS_MODES = ("auto", "kitty", "text")
PROBE_TIMEOUT_S = 0.5
KITTY_QUERY = "\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\"
DA1_QUERY = "\x1b[c"

_KITTY_OK_RE = re.compile(rb"\x1b_Gi=31;OK\x1b\\")
_DA1_RE = re.compile(rb"\x1b\[\?[\d;]*c")


def parse_probe_reply(reply: bytes) -> bool | None:
    """True: the Kitty OK arrived before DA1. False: DA1 without it. None:
    no DA1 yet (keep reading, or give up at the timeout)."""
    da1 = _DA1_RE.search(reply)
    if da1 is None:
        return None
    ok = _KITTY_OK_RE.search(reply)
    return ok is not None and ok.start() < da1.start()


def images_available() -> bool:
    # The `images` extra is numpy and Pillow. Found, not imported: the pixel
    # widget imports them lazily, so startup does not pay for it.
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in ("numpy", "PIL"))


def probe_kitty(timeout: float = PROBE_TIMEOUT_S) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    try:
        import termios
        import tty
    except ImportError:
        return False
    fd = sys.stdin.fileno()
    try:
        saved = termios.tcgetattr(fd)
    except termios.error:
        return False
    reply = b""
    try:
        tty.setraw(fd)
        sys.stdout.write(KITTY_QUERY + DA1_QUERY)
        sys.stdout.flush()
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            ready, _, _ = select.select([fd], [], [], left)
            if not ready:
                return False
            reply += os.read(fd, 1024)
            verdict = parse_probe_reply(reply)
            if verdict is not None:
                return verdict
    except OSError:
        return False
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def cell_pixels(fd: int) -> tuple[int, int] | None:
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


def choose(requested: str = "auto", environ=None, kitty_probe=None,
           have_images=None) -> tuple[str, str | None]:
    """(mode, note). The hooks are for tests; each defaults to asking."""
    environ = os.environ if environ is None else environ
    if have_images is None:
        have_images = images_available()
    if requested == "text":
        return "text", None
    if requested == "kitty":
        if not have_images:
            return "text", "images extra not installed"
        return "kitty", None
    if environ.get("HERDR_ENV") == "1":
        # The pane cannot see what the outer terminal shows, and herdr
        # answers the Kitty probe itself, so `auto` never asks it there.
        if not have_images:
            return "text", "images extra not installed"
        if environ.get("TMUX") or environ.get("STY"):
            return "text", None
        return "text", "text under herdr; --graphics kitty for pixels"
    if environ.get("TMUX") or environ.get("STY"):
        return "text", None
    if not have_images:
        return "text", "images extra not installed"
    kitty = (kitty_probe or probe_kitty)()
    return ("kitty", None) if kitty else ("text", None)
