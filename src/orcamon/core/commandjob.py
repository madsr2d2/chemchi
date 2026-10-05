"""An xtb or CREST job read off the one-line job file that commands it.

ORCA's job is its `.inp`, and the input parser reads it directly. xtb and
CREST have no input format of their own: the person's command IS the job, so
orcamon writes it into `<stem>.xtb`/`<stem>.crest` -- comment lines and
exactly one command line -- and reads that back as the run's identity,
whether or not it has run (D1, D7)."""
from __future__ import annotations

import shlex
from pathlib import Path

# Each program's job-file suffix, and the program the file commands (D1).
JOB_FILE_SUFFIXES = {".xtb": "xtb", ".crest": "crest"}

# A job file is one command line; anything larger is not one, and is not read
# at all. The same bound log probing uses.
JOB_FILE_PROBE_BYTES = 64 * 1024


def job_file(directory: Path, stem: str, program: str) -> Path:
    """The job file that defines a run: `<stem>.<program>` (D1)."""
    return directory / f"{stem}.{program}"


def read_job_file(path: Path, program: str) -> list[str] | None:
    """The command line a job file holds, as argv, or None when it does not
    read as one (D1, D7).

    None when the file is unreadable or over 64 KB, when the lines that are
    neither blank nor a `#` comment are not exactly one, when that line does
    not shlex-split, or when it is not `<program> <non-flag token> ...`."""
    try:
        if path.stat().st_size > JOB_FILE_PROBE_BYTES:
            return None
        text = path.read_text(errors="replace")
    except OSError:
        return None
    commands = [line.strip() for line in text.splitlines()]
    commands = [line for line in commands if line and not line.startswith("#")]
    if len(commands) != 1:
        return None
    try:
        tokens = shlex.split(commands[0])
    except ValueError:
        return None
    if len(tokens) < 2 or tokens[0] != program or tokens[1].startswith("-"):
        return None
    return tokens
