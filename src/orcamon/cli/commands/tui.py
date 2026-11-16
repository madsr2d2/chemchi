"""`orcamon tui`: the terminal UI. Everything about this command lives here:
its name, help line and example, its arguments, its handler and its two
declared facts. It takes no JOB and is never refused on a remote root -- it
opens the connection itself."""
from __future__ import annotations

import argparse

import sys
from dataclasses import dataclass
from pathlib import Path

from ...core import remote
from ...shared import skillcheck
from .. import skill
from ..constants import EXIT_USAGE, TUI_MISSING
from ._shared import Answer, Command, Common, Result, read_common, Kind

NAME = "tui"
HELP = "the terminal UI: every job under ROOT, live"
EXAMPLE = "orcamon tui runs/"

# The TUI's own options. Declared here so the parser (and so the generated
# reference) lists them without importing Textual.
def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("tui_root", nargs="?", metavar="ROOT",
                   help="directory to watch, or HOST:PATH on another machine (default: --root)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip jobs and directories matching GLOB (repeatable)")
    p.add_argument("--notify", choices=("off", "bell", "osc", "all"), default="off",
                   help="how finished/failed/stopped/quiet jobs and new flags are announced: "
                        "terminal bell, OSC 9/777 desktop notification, or both. Inside tmux "
                        "the OSC needs `set -g allow-passthrough on` (default: off)")
    p.add_argument("--on-event", metavar="CMD",
                   help="run CMD through the shell per event, with ORCAMON_EVENT, ORCAMON_JOB, "
                        "ORCAMON_STATUS and ORCAMON_MESSAGE set (e.g. to push to a phone)")


@dataclass(frozen=True)
class TuiRequest:
    """`tui`: the root options, the directory asked for, whether a terminal is
    there, and the parsed command line the application reads its own options
    from."""
    opts: Common
    tui_root: str | None
    terminal: bool
    args: argparse.Namespace


@dataclass(frozen=True)
class TuiAnswer(Answer):
    """`tui`'s answer: the exit once the TUI ends, or why it did not start."""
    unprefixed: bool = False


def _read(args) -> TuiRequest:
    return TuiRequest(opts=read_common(args), tui_root=args.tui_root,
                      terminal=sys.stdin.isatty() and sys.stdout.isatty(), args=args)


def _render(answer: TuiAnswer) -> Result:
    return Result(kind=Kind.UNPREFIXED_ERROR if answer.unprefixed else Kind.CAPPED,
                  code=answer.code, error=answer.error)


def start_tui(request: TuiRequest) -> TuiAnswer:
    """Run the TUI, or say what to use where there is no terminal for it."""
    opts, tui_root = request.opts, request.tui_root

    if not request.terminal:
        return TuiAnswer(code=EXIT_USAGE, error="the TUI needs a terminal; from a script or an agent "
                                                "use `orcamon ls`, `orcamon show JOB` or `orcamon --help`")
    mirror = opts.mirror
    if mirror is not None:
        # D5: open the shared connection HERE, before Textual owns the
        # terminal, so ssh can ask the person for a password or a second
        # factor; the first sync then runs behind the opening screen.
        code = remote.connect(mirror.spec.host, interactive=True)
        if code != 0:
            return TuiAnswer(code=EXIT_USAGE,
                             error=f"could not connect to {mirror.spec.host} (ssh exit {code})")
    try:
        from ...tui.app import run
    except ImportError as exc:
        if exc.name and exc.name.split(".")[0] in {"textual", "textual_plotext", "plotext", "rich"}:
            return TuiAnswer(unprefixed=True, code=EXIT_USAGE, error=TUI_MISSING)
        raise
    root = mirror.root if mirror is not None else (
        Path(tui_root).expanduser() if tui_root else opts.root)
    # The TUI application reads its own options from the parsed command line.
    run(root, request.args, skill_files(request.args))
    return TuiAnswer()


def skill_files(args: argparse.Namespace) -> dict[str, str] | None:
    """The files this orcamon ships as its skill, which the TUI compares an
    installed copy to: the hand-written ones and `reference.md`, rendered from
    the parser the command line was parsed by. None when the person turned the
    check off or there is no parser."""
    parser = getattr(args, "parser", None)
    if parser is None or skillcheck.disabled():
        return None
    try:
        return skill.all_files(parser)
    except Exception:  # a failed check never breaks the TUI
        return None


def handler(args: argparse.Namespace) -> Result:
    """Bare `orcamon` is the TUI, and an agent or a script that types it has
    no terminal: Textual would hang or fail there. Say what to use instead."""
    return _render(start_tui(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
