"""The commands not yet moved to a module of their own.

Empty: every command now has a module of its own and is in `COMMANDS`. This
module and the central remote-refused set it once held are deleted by the
ticket that writes down how a command is added.
"""
from __future__ import annotations

REMOTE_REFUSED: frozenset = frozenset()


def add_commands(sub) -> None:
    """Nothing left to add: every command is built from the registration list."""
