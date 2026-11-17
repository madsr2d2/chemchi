"""`chemchi connect`: open the ssh connection a remote root uses. Everything
about this command lives here. It takes no JOB and is never refused on a
remote root -- it opens the connection."""
from __future__ import annotations

import argparse

import sys
from dataclasses import dataclass

from ...core import remote
from ..constants import EXIT_USAGE
from ._shared import Answer, Command, Result, Kind

NAME = "connect"
HELP = "open the ssh connection a remote root uses, typing a password or second factor if asked"
EXAMPLE = "chemchi connect cluster"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("host", metavar="HOST")
    p.add_argument("--check", action="store_true", help="only say whether the connection is open")


@dataclass(frozen=True)
class ConnectRequest:
    """`connect`: the host, whether to only check, and whether a terminal is
    there to type a password or a second factor in."""
    host: str
    check: bool
    interactive: bool


class ConnectAnswer(Answer):
    """`connect`'s answer: the connection's state as a line, or the error."""


def _read(args) -> ConnectRequest:
    return ConnectRequest(host=args.host, check=args.check,
                          interactive=sys.stdin.isatty())


def _render(answer: ConnectAnswer) -> Result:
    return Result(lines=answer.lines, code=answer.code, error=answer.error,
                  kind=Kind.UNCAPPED)


def open_connection(request: ConnectRequest) -> ConnectAnswer:
    """Open the shared ssh connection a remote root uses (D5), so a password
    or a second factor is typed once in a terminal and later calls reuse it.
    `--check` only says whether it is already open, and never opens one."""
    host = request.host
    if request.check:
        if remote.connected(host):
            return ConnectAnswer(lines=[f"connected to {host}"])
        return ConnectAnswer(code=EXIT_USAGE,
                             error=f"no open connection to {host}: run `chemchi connect {host}` in a terminal")
    code = remote.connect(host, interactive=request.interactive)
    if code == 0:
        return ConnectAnswer(lines=[f"connected to {host}: chemchi reuses this connection for "
                                    f"{remote.CONTROL_PERSIST} after its last use"])
    return ConnectAnswer(code=EXIT_USAGE, error=f"could not connect to {host} (ssh exit {code})")


def handler(args: argparse.Namespace) -> Result:
    """Open the shared ssh connection a remote root uses."""
    return _render(open_connection(_read(args)))


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
