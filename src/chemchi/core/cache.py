"""Parsed job state kept on disk, so a finished job's output is read once.

An entry is the parsed record, serialised as JSON under the job's own cache
key, and `update_job` then reads only what was appended since -- the same
incremental read the TUI does between ticks.

An entry is trusted only when all of these hold, and is otherwise discarded
and the output parsed from zero:

- its `version` is this build's `CACHE_VERSION`, and the record's own type is
  the one the caller reads into;
- the log is the same file (inode) and at least as long as the entry's
  offset -- a re-run replaces or truncates it.

Any failure to read, decode or check an entry means "no entry", never an
error: the cache can only make chemchi faster, not make it fail.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from array import array
from collections import deque
from dataclasses import fields, is_dataclass
from pathlib import Path

from . import crestlog, parser, xtblog
from .parser import Parser, Program

# A change to a record's or a parser's declared fields is a change to what an
# entry means: bump this with it.
# `test_the_cache_version_and_record_shape_stay_in_step` pins the pair, so a
# field added without a deliberate bump fails.
CACHE_VERSION = 3

ENTRY_SUFFIX = ".json"
_HEAD_BYTES = 4096
_TAIL_BYTES = 256


def _fingerprint(out: Path, offset: int) -> str:
    """Digest of the log's opening bytes and the slice ending at `offset`.

    Catches an in-place overwrite (`> job.out`) that keeps the same inode
    and grows past the cached offset."""
    digest = hashlib.sha256()
    with open(out, "rb") as handle:
        digest.update(handle.read(min(_HEAD_BYTES, offset)))
        if offset > _HEAD_BYTES:
            tail_start = max(_HEAD_BYTES, offset - _TAIL_BYTES)
            handle.seek(tail_start)
            digest.update(handle.read(offset - tail_start))
    return digest.hexdigest()


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "chemchi"


def _key(out_path: Path) -> str:
    return hashlib.sha1(str(out_path.resolve()).encode()).hexdigest()


def entry_path(out_path: Path) -> Path:
    return cache_dir() / (_key(out_path) + ENTRY_SUFFIX)


def _encode(value):
    """`value` as plain JSON data, with a tag for everything JSON cannot hold
    itself: a Path, an array, a tuple, a set, a deque and a dataclass."""
    if isinstance(value, Program):
        return {"program": value.value}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {"dict": [[_encode(key), _encode(item)]
                         for key, item in value.items()]}
    return _encode_tagged(value)


def _encode_tagged(value):
    if isinstance(value, Path):
        return {"path": str(value)}
    if isinstance(value, array):
        return {"array": list(value)}
    if isinstance(value, tuple):
        return {"tuple": [_encode(item) for item in value]}
    if isinstance(value, frozenset):
        return {"frozenset": [_encode(item) for item in value]}
    if isinstance(value, set):
        return {"set": [_encode(item) for item in value]}
    if isinstance(value, deque):
        return {"deque": {"items": [_encode(item) for item in value],
                          "maxlen": value.maxlen}}
    if is_dataclass(value):
        return {"dataclass": type(value).__name__,
                "fields": {f.name: _encode(getattr(value, f.name))
                           for f in fields(value)}}
    raise TypeError(f"the cache cannot store a {type(value).__name__}")


def _record_type(name: str):
    # The xtb and CREST records live beside their parsers, so a record's type
    # is looked up by name in each, at decode time.
    for module in (parser, xtblog, crestlog):
        found = getattr(module, name, None)
        if isinstance(found, type) and is_dataclass(found):
            return found
    raise ValueError(f"unknown record type {name!r}")


def _decode(value):
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if isinstance(value, dict):
        return _decode_dict(value)
    return value


def _decode_dict(value):
    if "program" in value:
        return Program(value["program"])
    if "path" in value:
        return Path(value["path"])
    if "array" in value:
        return array("d", (float(item) for item in value["array"]))
    if "tuple" in value:
        return tuple(_decode(item) for item in value["tuple"])
    if "frozenset" in value:
        return frozenset(_decode(item) for item in value["frozenset"])
    if "set" in value:
        return {_decode(item) for item in value["set"]}
    if "deque" in value:
        inner = value["deque"]
        return deque((_decode(item) for item in inner["items"]),
                     maxlen=inner["maxlen"])
    if "dict" in value:
        return {_decode(key): _decode(item) for key, item in value["dict"]}
    if "dataclass" in value:
        kind = _record_type(value["dataclass"])
        return kind(**{name: _decode(item)
                       for name, item in value["fields"].items()})
    raise ValueError("unknown cache value")


def _point_index(points, point):
    """Where `point` sits in `points`, by identity, or None."""
    for index, candidate in enumerate(points):
        if candidate is point:
            return index
    return None


def _parser_fields(parser: Parser) -> dict:
    """The parser's own fields beside its record: the pending values and
    flags that last outside a block, and `_start_point` as the index of the
    record point it names, so a restore can put the same object back."""
    saved = {}
    for item in fields(parser):
        if item.name == "state":
            continue
        value = getattr(parser, item.name)
        if item.name == "_start_point":
            value = _point_index(parser.state.points, value)
        saved[item.name] = value
    return saved


def _restore_parser_fields(parser: Parser, saved: dict) -> None:
    for name, value in saved.items():
        if name == "_start_point":
            points = parser.state.points
            value = points[value] if isinstance(value, int) \
                and 0 <= value < len(points) else None
        setattr(parser, name, value)


def _relink(state, start_point=None) -> None:
    """Put back the identity JSON cannot keep: the first
    point's atoms are `start_atoms` itself, so a lookup by `is` still finds
    the first geometry."""
    if not state.start_atoms:
        return
    if start_point is not None and start_point.atoms == state.start_atoms:
        start_point.atoms = state.start_atoms
        return
    for point in state.points:
        if point.atoms == state.start_atoms:
            point.atoms = state.start_atoms
            break


def restore(parser: Parser) -> bool:
    """Replace `parser`'s record with the cached entry for its log, when one
    exists at this version and is still valid. Returns whether it did."""
    state = parser.state
    out = state.log_path()
    if out is None:
        return False
    try:
        st = out.stat()
        document = json.loads(entry_path(out).read_text(encoding="utf-8"))
        if document.get("version") != CACHE_VERSION:
            return False
        cached = _decode(document["record"])
        if type(cached) is not type(state):
            return False
        if cached.inode != st.st_ino or st.st_size < cached.offset:
            return False
        fp = document.get("fingerprint")
        if not isinstance(fp, str) or _fingerprint(out, cached.offset) != fp:
            return False
        saved = _decode(document.get("parser") or {})
    except Exception:  # any bad entry is simply no entry
        return False
    # Keep the caller's identity (path as it resolved THIS time), take the
    # rest from the entry.
    cached.path, cached.stem = state.path, state.stem
    cached.job_stem = state.job_stem
    state.__dict__.update(cached.__dict__)
    _restore_parser_fields(parser, saved)
    _relink(state, parser._start_point)
    return True


def save(parser: Parser) -> bool:
    """Write the parser's record for its log. Skipped when there is nothing
    to save, and when the parser is inside a block: the partial block would
    be restored as if it were complete-so-far state, which it is not -- the
    next call reparses from the last good entry or from zero instead."""
    state = parser.state
    out = state.log_path()
    if out is None or not state.has_out or state.offset == 0 or parser._in_block():
        return False
    target = entry_path(out)
    try:
        fp = _fingerprint(out, state.offset)
    except OSError:
        return False
    document = {"version": CACHE_VERSION, "fingerprint": fp,
                "record": _encode(state),
                "parser": _encode(_parser_fields(parser))}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(document, handle)
                handle.write("\n")
            os.replace(tmp, target)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError:
        return False
    return True
