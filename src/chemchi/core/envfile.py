"""A per-project environment file for the jobs `chemchi run` starts.

The nearest `.chemchi.env` at or above the root -- overridable with
`run --env-file FILE` -- holds plain `KEY=VALUE` lines so a project can give
ORCA something the caller's shell does not export, the sharpest case being
ORCA's `XTBEXE` for a QM/XTB job. Blank lines, and lines whose first
non-space character is `#`, are skipped; a value
is taken verbatim, with no quoting and no `$VAR` expansion, because there is no
shell here to evaluate them -- what the file shows is what the child gets. A
line that is not `KEY=VALUE` (no `=`, or a key that is not a shell name) is
refused naming its number, so a typo is never silently dropped. A missing file
is not an error: a root without one behaves as it always did.

The file's entries are merged into the child's environment with the process
environment winning on a clash, so a one-off `XTBEXE=… chemchi run` still
overrides the file. The merge is done by the caller; this module only reads and
parses.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from .errors import UsageError

# The file `run` reads at the root or above it unless `--env-file` names another.
ENV_FILE_NAME = ".chemchi.env"

# A shell identifier: what a child environment can actually hold.
_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class EnvFileError(ValueError):
    """An environment file that cannot be read or parsed."""


def parse(text: str) -> dict[str, str]:
    """The `KEY=VALUE` lines of `text`, in order, as a dict.

    Blank lines and whole-line `#` comments are skipped. The key and value are
    stripped of surrounding space; the value is otherwise verbatim (after the
    first `=`, so a value may itself hold `=`). A line without an `=` whose
    left side is a shell name is a `EnvFileError` naming its line number."""
    values: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition("=")
        key = key.strip()
        if not sep or not _KEY_RE.match(key):
            raise EnvFileError(f"line {number}: not KEY=VALUE: {line!r}")
        values[key] = value.strip()
    return values


def read(path: Path | str) -> dict[str, str] | None:
    """The parsed `path`, or None when the file does not exist.

    An unreadable file is a `EnvFileError`; a present file with no `KEY=VALUE`
    line parses to an empty dict. The missing/empty distinction lets `run` say
    whether a file was used at all."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise EnvFileError(f"cannot read {path}: {exc}") from None
    return parse(text)


def _is_trusted(path: Path) -> bool:
    """True when `path` is a regular file owned by the current user and not
    world-writable, so an upward walk on a shared machine cannot load another
    user's `.chemchi.env`."""
    try:
        st = path.stat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False
    return not (st.st_mode & 0o002)


def find(start: Path | str) -> Path | None:
    """The nearest trusted `.chemchi.env` at `start` or in a directory above it.

    A Reaction folder is its own root, so a search started in one has to see
    the project file above it. The walk is lexical (`abspath`, not `resolve`)
    so the path named in a message is the one the person gave. The
    nearest file wins, at `start` before any parent, so a project can override
    a file further up. Files owned by another user or world-writable are
    skipped. None when there is no such file."""
    path = Path(os.path.abspath(Path(start).expanduser()))
    for directory in (path, *path.parents):
        candidate = directory / ENV_FILE_NAME
        if _is_trusted(candidate):
            return candidate
    return None


def root_environment(root: Path, environment: dict[str, str]) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run`: the nearest `.chemchi.env` at or above `root`, merged UNDER
    `environment` so the caller's environment still wins on a clash. Returns `(the file looked for, the mapping)`. A
    malformed file is a `UsageError`, as it is for `run`; a missing one is
    not an error. The environment is the request's, never the process's: a
    read called in another thread must resolve binaries the caller's way."""
    path = find(root) or root / ENV_FILE_NAME
    try:
        values = read(path)
    except EnvFileError as exc:
        raise UsageError(str(exc)) from None
    return path, {**(values or {}), **environment}
