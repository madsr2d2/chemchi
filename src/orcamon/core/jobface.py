"""What a core reader needs of a job, without importing `job` itself.

`job` imports the readers that fill it -- the command checks, the path builder,
the CREST TOML reader -- so each of those needs the job's fields without a
module-level import back, which would close the import cycle `tests/test_layers`
refuses. This Protocol states that surface; a `Job` satisfies it structurally.
Every member is read-only, so a plain attribute and a property both fit, and a
reader annotates its `job` with `JobLike`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .orca_input import JobInput
from .parser import JobState


class JobLike(Protocol):
    """The parsed record, the input, and the fields a check or a path reads."""

    @property
    def state(self) -> JobState: ...

    @property
    def input(self) -> JobInput | None: ...

    @property
    def inp_path(self) -> Path: ...

    @property
    def out_path(self) -> Path | None: ...

    path_view: tuple | None
    live_view: tuple | None
