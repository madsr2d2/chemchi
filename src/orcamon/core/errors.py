"""The one error a command refuses with: exit 2 and its message on stderr.

It lives in the core because a read the chain calls in-process refuses with
the same exception the command tier catches.
"""


class UsageError(Exception):
    """Exit 2 with this message on stderr."""
