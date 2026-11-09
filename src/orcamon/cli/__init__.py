"""`orcamon` -- the command line. Standard library only.

    orcamon [ROOT]                 the TUI (needs the `tui` extra)
    orcamon tui [ROOT]             the same
    orcamon HOST:PATH              the TUI on a directory of another machine,
                                   mirrored over ssh (--root takes it too)
    orcamon <command> [args]       one bounded answer about a job, for agents,
                                   scripts and people in a shell

Every command takes `--json` and prints one JSON document; without it, plain
text of at most `--max-lines` lines. Exit status: 0 success, 1 the job (or,
for `ls`, any listed job) is failed or stopped, or (check) the input has an
error, or (run) ORCA exited at once, 2 usage error, no such job or no running
TUI, 4 `wait` timed out or `focus` not taken, 130 interrupted.
"""
from __future__ import annotations

import argparse
import os
import sys

from .. import __version__
from . import skill  # noqa: F401 -- re-exported for `orcamon.cli.skill`
from ..core import remote
from .commands import attach_remote, build_parser as _build_parser
from .constants import EXIT_INTERRUPTED

# Options (on the main parser and every subcommand) that take a value, so
# that value is not mistaken for the first positional word.
_VALUED_OPTIONS = {"--root", "--liveness", "--quiet-after"}


def build_parser() -> argparse.ArgumentParser:
    """The parser, built by walking the command package's registration list.
    The global help's description is this module's own docstring, so it does
    not move."""
    return _build_parser(__doc__, __version__)


def subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """Subcommand name -> its parser, in registration order."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _first_positional(argv: list[str]) -> int | None:
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            return i + 1 if i + 1 < len(argv) else None
        if a in _VALUED_OPTIONS:
            i += 2
            continue
        if not a.startswith("-"):
            return i
        i += 1
    return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    known = set(subcommands(parser))
    # `orcamon [ROOT]` is the TUI: a first positional word that is not a
    # command is a root.
    first = _first_positional(argv)
    if first is None and not any(a in ("-h", "--help", "--version") for a in argv):
        argv = [*argv, "tui"]
    elif first is not None and argv[first] not in known:
        argv = [*argv[:first], "tui", *argv[first:]]
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    # The automatic stale-skill check (#136): every command but the TUI,
    # which shows the same line on its status line instead. A remote root
    # checks the user install only. The copy `skill install` repairs, or
    # `skill --check` reports in detail, is left to that command: warning
    # about it would tell the person to run the command they are running.
    # Any other differing copy still warns. `--file` wins over both in the
    # handler, so it must win here too: nothing else reports the copy then.
    acting = None
    if (getattr(args, "command", None) == "skill"
            and getattr(args, "file", None) is None
            and (getattr(args, "check", False)
                 or getattr(args, "action", None) == "install")):
        acting = skill.target(getattr(args, "project", None)).parent
    if getattr(args, "command", None) != "tui" and not skill.disabled():
        try:
            root = None if remote.parse_spec(args.root) is not None else args.root
            skill.warn_on_stderr(root, parser, acting)
        except Exception:  # noqa: BLE001 -- a failed check never fails a command
            pass
    try:
        code = attach_remote(args)
        if code is not None:
            return code
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # `orcamon tail ... | head`: the reader left, which is not an error.
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
