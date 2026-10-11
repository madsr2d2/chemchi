"""The command package: one module per command, one shared module, and -- until
the last ticket -- one transitional module.

`COMMANDS` is the one explicit ordered list of the commands that have moved.
The parser is built by walking it, then by adding the commands not yet moved
from `_pending`, in their old order, so `orcamon --help` lists every command in
today's order at every step.
"""
from __future__ import annotations

import argparse

from . import (
    _pending, barrier, build, check, clean, compare, connect, connectivity, conv,
    derive, displace, edit, energies, errors, files, focus, freqs, geom, input, ls,
    measure, new, notes, run, select, show, skill as skill_command, snapshot, stop,
    tail, tui, view, wait,
)
from ._shared import Command, add_command, attach_remote, common

# The commands that have moved, in the order they appear in `--help`. Commands
# move in that order, so the old builder's remainder always follows it.
COMMANDS: list[Command] = [
    tui.COMMAND,
    ls.COMMAND,
    show.COMMAND,
    files.COMMAND,
    conv.COMMAND,
    energies.COMMAND,
    barrier.COMMAND,
    geom.COMMAND,
    measure.COMMAND,
    compare.COMMAND,
    select.COMMAND,
    edit.COMMAND,
    derive.COMMAND,
    new.COMMAND,
    build.COMMAND,
    displace.COMMAND,
    check.COMMAND,
    connectivity.COMMAND,
    run.COMMAND,
    stop.COMMAND,
    clean.COMMAND,
    connect.COMMAND,
    view.COMMAND,
    focus.COMMAND,
    snapshot.COMMAND,
    freqs.COMMAND,
    input.COMMAND,
    notes.COMMAND,
    errors.COMMAND,
    tail.COMMAND,
    wait.COMMAND,
    skill_command.COMMAND,
]

__all__ = ["COMMANDS", "attach_remote", "build_parser"]


def build_parser(description: str, version: str) -> argparse.ArgumentParser:
    """The parser, built by walking the registration list and then adding the
    commands not yet moved, so the help order never changes."""
    parser = argparse.ArgumentParser(prog="orcamon", description=description,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"orcamon {version}")
    common(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for cmd in COMMANDS:
        add_command(sub, cmd)
    _pending.add_commands(sub)
    return parser
