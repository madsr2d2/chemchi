"""`orcamon tui`: the terminal UI. Everything about this command lives here:
its name, help line and example, its arguments, its handler and its two
declared facts. It takes no JOB and is never refused on a remote root -- it
opens the connection itself."""
from __future__ import annotations

import sys
from pathlib import Path

from ...core import remote
from ..constants import EXIT_OK, EXIT_USAGE, TUI_MISSING
from ._shared import Command, Result, read_common

NAME = "tui"
HELP = "the terminal UI: every job under ROOT, live"
EXAMPLE = "orcamon tui runs/"

# The TUI's own options. Declared here so the parser (and so the generated
# reference) lists them without importing Textual.
def add_arguments(p) -> None:
    p.add_argument("tui_root", nargs="?", metavar="ROOT",
                   help="directory to watch, or HOST:PATH on another machine (default: --root)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip jobs and directories matching GLOB (repeatable)")
    p.add_argument("--graphics", choices=("auto", "kitty", "text"), default="auto",
                   help="geometry pane: kitty pixels or text; auto picks text under herdr "
                        "(pixels need --graphics kitty and herdr >= 0.9.2) and inside tmux "
                        "or screen, else asks the terminal (default: auto)")
    p.add_argument("--notify", choices=("off", "bell", "osc", "all"), default="all",
                   help="how finished/failed/stopped/stalled jobs and new flags are announced: "
                        "terminal bell, OSC 9/777 desktop notification, or both. Inside tmux "
                        "the OSC needs `set -g allow-passthrough on` (default: all)")
    p.add_argument("--on-event", metavar="CMD",
                   help="run CMD through the shell per event, with ORCAMON_EVENT, ORCAMON_JOB, "
                        "ORCAMON_STATUS and ORCAMON_MESSAGE set (e.g. to push to a phone)")


def handler(args) -> Result:
    """Bare `orcamon` is the TUI, and an agent or a script that types it has
    no terminal: Textual would hang or fail there. Say what to use instead."""
    opts, tui_root = read_common(args), args.tui_root

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return Result(code=EXIT_USAGE, error="the TUI needs a terminal; from a script or an agent "
                                             "use `orcamon ls`, `orcamon show JOB` or `orcamon --help`")
    mirror = opts.mirror
    if mirror is not None:
        # D5: open the shared connection HERE, before Textual owns the
        # terminal, so ssh can ask the person for a password or a second
        # factor; the first sync then runs behind the opening screen.
        code = remote.connect(mirror.spec.host, interactive=True)
        if code != 0:
            return Result(code=EXIT_USAGE,
                          error=f"could not connect to {mirror.spec.host} (ssh exit {code})")
    try:
        from ...tui.app import run
    except ImportError as exc:
        if exc.name and exc.name.split(".")[0] in {"textual", "textual_plotext", "plotext", "rich"}:
            return Result(code=EXIT_USAGE, error=TUI_MISSING, error_prefixed=False)
        raise
    root = mirror.root if mirror is not None else (
        Path(tui_root).expanduser() if tui_root else opts.root)
    # The TUI application reads its own options from the parsed command line.
    run(root, args)
    return Result(code=EXIT_OK)


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
