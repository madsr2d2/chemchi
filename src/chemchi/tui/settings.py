"""The person's own settings, kept between runs (D6).

Only the theme is stored today: `{"theme": NAME}` in
`$XDG_CONFIG_HOME/chemchi/settings.json`, or `~/.config/chemchi/settings.json`
when the variable is unset or empty. A reader treats a missing, unreadable,
malformed or non-object file as no settings at all; a write merges into what
is there and lands through a temporary file beside it and `os.replace`, so a
settings file is never half-written.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def config_dir() -> Path:
    """`$XDG_CONFIG_HOME/chemchi`, or `~/.config/chemchi` when the variable
    is unset or empty (D6). Not `mkdir`ed here: a reader must not create the
    directory just by looking."""
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        return Path(root) / "chemchi"
    return Path.home() / ".config" / "chemchi"


def load() -> dict:
    """The settings document, or `{}` when it is missing, unreadable,
    malformed or not an object: every one of those is nothing to read."""
    try:
        doc = json.loads((config_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def save(changes: dict) -> None:
    """Merge `changes` into the settings on disk and write them atomically:
    a temporary file in the same directory, then `os.replace` (D6). The
    directory is created. An `OSError` reaches the caller -- the theme is in
    use either way, and the command says it was not saved."""
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    doc = load()
    doc.update(changes)
    target = directory / "settings.json"
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(doc))
        os.replace(tmp, target)
    except BaseException:
        os.unlink(tmp)
        raise
