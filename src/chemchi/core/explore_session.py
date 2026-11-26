"""The exploration's session: what a tier runs with, and the files and
binaries it resolves before it starts.

The options a tier runs with are plain values the command line filled in.
This module turns them into the environment the binaries are found in, the
binaries themselves, and the folder's Candidates document.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import candidates, consent, envfile
from .explore_shared import ExploreError
from .explore_records import Plan, read_candidates, write_candidates


@dataclass(frozen=True)
class ExploreRequest:
    """What `explore`'s command line asks for, as plain values."""
    root: Path
    liveness: str
    quiet_after: float
    no_cache: bool
    folder: str
    status: bool
    all_rows: bool
    plan: bool
    push: bool
    ts: bool
    no_irc: bool
    solvent: str | None
    ceiling: float | None
    starts: int | None
    every_candidate: bool
    pool: list | None
    crest_ok: list | None
    crest_floor: int | None
    refresh_crest: list | None
    orca: str | None
    xtb: str | None
    crest: str | None
    cores: int | None
    no_early_stop: bool = False
    species: bool = False


def environment(options: ExploreRequest) -> tuple[Path, dict[str, str]]:
    """The environment a binary is resolved in for a command that is not
    `run`: the nearest `.chemchi.env` at or above the root, merged UNDER the
    process environment so the process still wins on a clash. Returns `(the file looked for, the mapping)`. A
    malformed file is an error, as it is for `run`; a missing one is not."""
    path = envfile.find(options.root) or options.root / envfile.ENV_FILE_NAME
    try:
        values = envfile.read(path)
    except envfile.EnvFileError as exc:
        raise ExploreError(str(exc)) from None
    return path, {**(values or {}), **os.environ}


def read_document(options: ExploreRequest) -> candidates.Candidates:
    """The folder's Candidates document, or an error naming the file."""
    path = Path(options.folder) / "candidates.json"
    try:
        return read_candidates(path)
    except candidates.CandidatesFileError as exc:
        raise ExploreError(str(exc)) from None


def cores(options: ExploreRequest) -> int:
    """The physical cores an exploration divides between its single-core
    xtb processes: `--cores` when given, else the machine's."""
    if options.cores is not None:
        if options.cores < 1:
            raise ExploreError("--cores takes at least 1")
        return options.cores
    from .inputcheck import physical_cores

    return physical_cores() or 1


def name_of(value: str | None) -> str | None:
    """A `--solvent` value as the run's ALPB name: None for gas phase."""
    if value is None:
        return None
    name = value.strip()
    return None if name.lower() in ("none", "gas", "gas-phase",
                                    "gasphase") else name


def plan_solvent(options: ExploreRequest, document: candidates.Candidates,
                 plan: Plan | None) -> tuple[str | None, str | None]:
    """The run's ALPB solvent, None for gas phase, and how this plan knows it:
    `consent.SUPPLIED` when `--solvent` named it, `consent.DEFAULT` when a
    first plan takes the gas phase as its default, and None when the folder's
    plan already holds it. The first plan must name it; a later one that names
    a different solvent is refused."""
    held = None if plan is None else name_of(plan.solvent)
    if options.solvent is not None:
        named = name_of(options.solvent)
        if plan is not None and named != held:
            raise ExploreError(f"explore --plan: this folder's solvent is "
                               f"{held or 'none'}: later plans read it from "
                               "plan.json")
        return named, consent.SUPPLIED
    if plan is not None:
        return held, None
    if document.solvent is not None:
        return name_of(document.solvent), None
    if document.schema < 4:
        # An older folder chose the solvent before a plan could, gas phase
        # included; its own record is the evidence that it did.
        return None, None
    raise ExploreError("explore --plan needs the solvent: --solvent NAME "
                       "(ALPB) or --solvent none (gas phase)")


def record_starts(options: ExploreRequest, document: candidates.Candidates,
                  path: Path) -> None:
    """Store `--starts N` in candidates.json before a tier reads it."""
    if options.starts is None:
        return
    if options.starts < 1:
        raise ExploreError("--starts takes at least 1")
    document.starts = options.starts
    consent.note(document, "starts", consent.SUPPLIED)
    write_candidates(path, document)
