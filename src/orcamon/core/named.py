"""Named selections: "the substrate" said once and meant everywhere (D4).

A named selection belongs to a JOB, not to a file inside it: it lives under
`$XDG_STATE_HOME/orcamon/selections/` (or `~/.local/state/orcamon/...` when
the variable is unset), one JSON document per job, so the person and the
agent mean the same atoms across commands and sessions and nothing is ever
written into a job directory. The document's file name is a hash of the
job's key -- its resolved directory and stem -- because a job's name need
not be one a file name can take.

Each selection records how many atoms the geometry it was made on had and a
fingerprint of those atoms' elements, and is refused as stale on any other
geometry. A store that is missing, malformed or written by another schema
reads as nothing, and an entry that is not well-formed is skipped, so one
hand-mangled entry does not hide the rest.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

from . import steer

NAMED_SCHEMA = 1
# D4: a name a command line, a JSON object and a person can all carry:
# letters, digits, `_`, `.` and `-`, starting with a letter or a digit, at
# most 40 characters.
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")


def job_key(job_dir: Path, stem: str) -> str:
    """The key a job's named selections are stored under: its directory,
    resolved so two spellings of one path share a store, and the job's
    stem."""
    return str(Path(job_dir).resolve() / stem)


def store_path(key: str) -> Path:
    """The one file a job's selections live in, under the state directory
    and never in the job (D4). The file name is a hash, so no job name can
    put a path separator or a control character there."""
    name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".json"
    return steer.state_dir() / "selections" / name


def fingerprint(atoms: list) -> str:
    """A short fingerprint of the elements a geometry's atoms have, in
    order: two geometries that differ in any element are different, and a
    selection saved on one is stale on the other (D4)."""
    return hashlib.sha1(" ".join(a[0] for a in atoms).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Named:
    """One saved selection: the name it was saved under, its atoms
    ascending, the atom count and element fingerprint of the geometry it
    was made on, and when it was saved (Unix seconds)."""

    name: str
    atoms: tuple[int, ...]
    n_atoms: int
    fingerprint: str
    saved_unix_s: float


def _named(name: str, entry) -> Named | None:
    """The stored entry as a `Named`, or None when it is not well-formed.
    The store is human-readable JSON, and one mangled entry must not take
    the rest with it."""
    if not isinstance(entry, dict):
        return None
    atoms = entry.get("atoms")
    n_atoms = entry.get("n_atoms")
    element_hash = entry.get("fingerprint")
    saved = entry.get("saved_unix_s")
    if (not isinstance(atoms, list) or not all(isinstance(i, int) for i in atoms)
            or not isinstance(n_atoms, int) or not isinstance(element_hash, str)
            or not isinstance(saved, (int, float))):
        return None
    return Named(name, tuple(sorted(atoms)), n_atoms, element_hash, float(saved))


def _document(key: str, selections: dict[str, Named]) -> dict:
    """The whole store document: the schema, the job key it belongs to, and
    every selection in the shape `save` writes."""
    return {
        "schema": NAMED_SCHEMA,
        "key": key,
        "selections": {
            name: {
                "atoms": list(saved.atoms),
                "n_atoms": saved.n_atoms,
                "fingerprint": saved.fingerprint,
                "saved_unix_s": saved.saved_unix_s,
            }
            for name, saved in selections.items()
        },
    }


def load_all(key: str) -> dict[str, Named]:
    """Every selection saved for the job with this key, name to `Named`.

    `{}` when there is nothing readable: the store file is missing or
    malformed, or another schema wrote it. An entry of the wrong shape is
    skipped on its own (D4)."""
    doc = steer.read_json(store_path(key))
    if doc is None or doc.get("schema") != NAMED_SCHEMA:
        return {}
    raw = doc.get("selections")
    if not isinstance(raw, dict):
        return {}
    found: dict[str, Named] = {}
    for name, entry in raw.items():
        saved = _named(name, entry)
        if saved is not None:
            found[name] = saved
    return found


def save(key: str, name: str, sel: frozenset[int], geometry_atoms: list) -> bool:
    """Save `sel` as `name` for the job, recording the atom count and
    element fingerprint of `geometry_atoms`.

    A name that is not a selection name, and an empty selection, are
    `ValueError`s. Returns True when this replaced an earlier selection of
    the same name (D4)."""
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"not a selection name: {name!r} (letters, digits, _ . -, at most 40)")
    if not sel:
        raise ValueError("nothing selected: nothing to save")
    selections = load_all(key)
    replaced = name in selections
    selections[name] = Named(name, tuple(sorted(sel)), len(geometry_atoms),
                             fingerprint(geometry_atoms), time.time())
    steer.write_json(store_path(key), _document(key, selections))
    return replaced


def delete(key: str, name: str) -> bool:
    """Remove `name` from the job's store, rewriting the file without it.
    False when there was no such selection; a store with nothing to delete
    is left untouched (D4)."""
    selections = load_all(key)
    if name not in selections:
        return False
    del selections[name]
    steer.write_json(store_path(key), _document(key, selections))
    return True


def stale(named: Named, geometry_atoms: list) -> str | None:
    """Why `named` cannot be used on `geometry_atoms`, or None when it can:
    the geometry has a different atom count, or the same count with other
    elements somewhere (D4)."""
    if named.n_atoms != len(geometry_atoms):
        return f"saved for a geometry of {named.n_atoms} atoms; this one has {len(geometry_atoms)}"
    if named.fingerprint != fingerprint(geometry_atoms):
        return "saved for a geometry with other elements"
    return None
