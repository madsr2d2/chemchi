"""The command package: one module per command and one shared module.

`COMMANDS` is the one explicit ordered list of the commands, in the order they
appear in `--help`. The parser is built by walking it, so moving a command's
module does not reorder the help.
"""
from __future__ import annotations

import argparse

from . import (
    barrier, build, campaign, changes, check, clean, compare, connect, connectivity, conv, derive,
    describe, displace, dock, edit, energies, errors, explore, files, focus,
    freqs, geom, input, ls,
    measure, new, notes, pot, propose, run, select, show, skill as skill_command,
    snapshot, stop, tail, tui, view, wait,
)
from ._shared import Command, add_command, attach_remote, common

# Every command, in the order `chemchi --help` lists them.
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
    dock.COMMAND,
    new.COMMAND,
    build.COMMAND,
    displace.COMMAND,
    check.COMMAND,
    connectivity.COMMAND,
    describe.COMMAND,
    propose.COMMAND,
    pot.COMMAND,
    explore.COMMAND,
    campaign.COMMAND,
    changes.COMMAND,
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
    """The parser, built by walking the registration list and nothing else."""
    parser = argparse.ArgumentParser(prog="chemchi", description=description,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"chemchi {version}")
    common(parser, suppress=False)
    # A command that needs the whole parser (the skill's reference, rendered
    # from it) reads it off its own arguments: importing the module that builds
    # the parser from a module the parser imports would close an import cycle.
    parser.set_defaults(parser=parser)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for cmd in COMMANDS:
        add_command(sub, cmd)
    return parser
