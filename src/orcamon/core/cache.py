"""Parsed job state kept on disk, so a finished job's output is read once.

An entry is the pickled `JobState` at some offset into the file, and
`update_job` then reads only what was appended since -- the same incremental
read the TUI does between ticks. ADR-0037 records the measured cost this
saves and why the key is the parser's own source.

An entry is trusted only when all of these hold, and is otherwise discarded
and the output parsed from zero:

- `CACHE_KEY` matches. It is the hash of the source of every parser module
  (`_PARSER_SOURCES`: `parser.py` and each program's parser), so a change to
  any of them invalidates every entry by itself; there is no version number
  for anyone to forget to bump.
- the log is the same file (inode) and at least as long as the entry's
  offset -- a re-run replaces or truncates it.

Any failure to read, unpickle or check an entry means "no entry", never an
error: the cache can only make orcamon faster, not make it fail.
"""
from __future__ import annotations

import hashlib
import os
import pickle
import tempfile
from pathlib import Path

from . import parser
from .parser import Parser

# Every source file whose dataclasses and parsing can reach the pickled
# state, in hash order; a program's parser is added here by its task.
_PARSER_SOURCES = ("parser.py", "xtblog.py", "crestlog.py")


def _parser_key() -> str:
    directory = Path(parser.__file__).parent
    sources = []
    for name in _PARSER_SOURCES:
        try:
            sources.append((directory / name).read_bytes())
        except OSError:
            sources.append(b"")
    return hashlib.sha1(b"".join(sources)).hexdigest()


CACHE_KEY = _parser_key()


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "orcamon"


def entry_path(out_path: Path) -> Path:
    return cache_dir() / (hashlib.sha1(str(out_path.resolve()).encode()).hexdigest() + ".pickle")


def restore(parser: Parser) -> bool:
    """Replace `parser`'s record and parse state with the cached entry for its
    log, when one exists and is still valid. Returns whether it did."""
    state = parser.state
    out = state.log_path()
    if out is None:
        return False
    try:
        st = out.stat()
        with open(entry_path(out), "rb") as f:
            key, cached = pickle.load(f)
        if key != CACHE_KEY or type(cached) is not type(parser):
            return False
        if cached.state.inode != st.st_ino or st.st_size < cached.state.offset:
            return False
    except Exception:  # any bad entry is simply no entry
        return False
    # Keep the caller's identity (path as it resolved THIS time), take the
    # rest from the entry.
    cached.state.path, cached.state.stem = state.path, state.stem
    cached.state.job_stem = state.job_stem
    parser.__dict__.update(cached.__dict__)
    return True


def save(parser: Parser) -> bool:
    """Write `parser` for its log. Skipped when there is nothing to save,
    and when the parser is inside a block: the partial block would be
    restored as if it were complete-so-far state, which it is not -- the next
    call reparses from the last good entry or from zero instead."""
    state = parser.state
    out = state.log_path()
    if out is None or not state.has_out or state.offset == 0 or parser._in_block():
        return False
    target = entry_path(out)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                pickle.dump((CACHE_KEY, parser), f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, target)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError:
        return False
    return True
