"""One home for the values the parser builder and every command share.

The exit codes (with the table the global help prints), the JSON document's
schema number, the line cap's default, the shared `--point` help and the
message for a missing TUI extra live here and nowhere else.
"""
from __future__ import annotations

TUI_MISSING = "the TUI needs the tui extra: uv tool install 'orcamon[tui]'"

EXIT_OK, EXIT_JOB_BAD, EXIT_USAGE, EXIT_TIMEOUT, EXIT_INTERRUPTED = 0, 1, 2, 4, 130
EXIT_CODES = (
    (EXIT_OK, "success; for show and wait, the job is not failed or stopped"),
    (EXIT_JOB_BAD, "the command worked and the job (for ls: any listed job) is failed or stopped, "
                   "or (check) the input has an error, or (run) ORCA exited at once"),
    (EXIT_USAGE, "usage error, a job not found or ambiguous, or (view, focus) no TUI running"),
    (EXIT_TIMEOUT, "wait timed out, or focus was not taken by the TUI in time"),
    (EXIT_INTERRUPTED, "interrupted (Ctrl-C)"),
)

SCHEMA = 1
DEFAULT_MAX_LINES = 60
TAIL_CAP = 400

# The `--point` help every command that names a path point shares: an IRC or
# NEB path point, a position in a finished CREST ensemble, or an ORCA-DOCKER
# pose (D10).
POINT_HELP = ("a point on an IRC or NEB path, a CREST ensemble or an ORCA-DOCKER pose set: "
              "the signed IRC point (0 is the TS, negative is backward), the NEB image, the "
              "conformer (1 is the lowest), or the DOCKER pose (1 is the lowest by energy)")

# The xtb build an xtb docking needs, from the ticket that measured it: no
# version is parsed, so `dock` writes it in each job's header and the plan's
# note, and `run` names it for a docking killed by a signal.
XTB_DOCK_BUILD = "xtb 6.7.0 or a build containing PR #1089"
