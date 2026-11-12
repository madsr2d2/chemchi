"""`orcamon connect`: open the ssh connection a remote root uses. Everything
about this command lives here. It takes no JOB and is never refused on a
remote root -- it opens the connection."""
from __future__ import annotations

import sys

from ...core import remote
from ..constants import EXIT_OK, EXIT_USAGE
from ._shared import Command, Result, Kind

NAME = "connect"
HELP = "open the ssh connection a remote root uses, typing a password or second factor if asked"
EXAMPLE = "orcamon connect cluster"


def add_arguments(p) -> None:
    p.add_argument("host", metavar="HOST")
    p.add_argument("--check", action="store_true", help="only say whether the connection is open")


def handler(args) -> Result:
    """Open the shared ssh connection a remote root uses (D5), so a password
    or a second factor is typed once in a terminal and later calls reuse it.
    `--check` only says whether it is already open, and never opens one."""
    host, check = args.host, args.check

    if check:
        if remote.connected(host):
            return Result(lines=[f"connected to {host}"], code=EXIT_OK, kind=Kind.UNCAPPED)
        return Result(code=EXIT_USAGE,
                      error=f"no open connection to {host}: run `orcamon connect {host}` in a terminal")
    code = remote.connect(host, interactive=sys.stdin.isatty())
    if code == 0:
        return Result(lines=[f"connected to {host}: orcamon reuses this connection for "
                             f"{remote.CONTROL_PERSIST} after its last use"],
                      code=EXIT_OK, kind=Kind.UNCAPPED)
    return Result(code=EXIT_USAGE, error=f"could not connect to {host} (ssh exit {code})")


COMMAND = Command(NAME, HELP, EXAMPLE, add_arguments, handler)
