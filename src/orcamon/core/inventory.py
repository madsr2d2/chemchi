"""A job directory's files, counted by kind -- never one line per file.

A numerical Hessian writes one file per displaced geometry beside the job
(`job_D00001.gbw`, ...), so `ls -l` on a TS directory costs hundreds of lines
and thousands of names. `family` says which kind a name is, `group_files`
walks ONE directory (no recursion) and counts and sums each kind, and
`human_bytes` keeps the text bounded."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .discovery import stems_in

# (name, regex) in family order; the FIRST match wins, so a displaced
# Hessian's scratch (`job_D00001.gbw`) is `displaced`, never `gbw`.
_FAMILIES: tuple[tuple[str, re.Pattern], ...] = (
    # ORCA's per-displacement Hessian scratch: <stem>_D<digits>.<ext>.
    ("displaced", re.compile(r"_D\d+\.")),
    ("cosmo", re.compile(r"\.cosmo$")),
    ("gbw", re.compile(r"\.gbw[12]?$")),
    ("tmp", re.compile(r"\.tmp$")),
    # `<stem>.001.hess` and ORCA's own `.carthess` are one Hessian each.
    ("hessian", re.compile(r"\.(?:cart)?hess$")),
    # A CREST dynamics run's trajectory and restart.
    ("trajectory", re.compile(r"\.trj$|\.mdrestart$")),
    # The structures a CREST search writes beside its input.
    ("ensemble", re.compile(
        r"^(?:crest_(?:conformers|rotamers|ensemble|best)\.xyz"
        r"|\.cre_\d+\.xyz|protonated\.xyz|deprotonated\.xyz|tautomers\.xyz)$")),
    ("log", re.compile(r"\.out(?:\.[0-9]+)?$")),
    ("input", re.compile(r"\.(?:inp|toml|xcontrol|xtb|crest)$")),
)

# `orcamon clean --scratch` removes exactly these families.
SCRATCH_FAMILIES = ("displaced", "cosmo", "gbw", "tmp")

OTHER = "other"


@dataclass
class Group:
    name: str
    files: int
    bytes: int


@dataclass
class Inventory:
    total_files: int
    total_bytes: int
    groups: list[Group]


def family(name: str) -> str:
    """The first family whose pattern matches `name`, else "other"."""
    for name_of_family, pattern in _FAMILIES:
        if pattern.search(name):
            return name_of_family
    return OTHER


def group_files(directory: Path | str) -> Inventory:
    """Count and sum the files directly in `directory`, by family.

    One `os.scandir` pass; subdirectories are skipped, other than that every
    entry is counted. Groups keep the family order; `other` is present only
    when it holds something."""
    counts = {name: [0, 0] for name, _ in _FAMILIES}
    counts[OTHER] = [0, 0]
    total_files = total_bytes = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.is_file():
                continue
            size = entry.stat().st_size
            total_files += 1
            total_bytes += size
            tally = counts[family(entry.name)]
            tally[0] += 1
            tally[1] += size
    groups = [Group(name, files, nbytes) for name, (files, nbytes) in counts.items() if files]
    return Inventory(total_files, total_bytes, groups)


def scratch_files(directory: Path | str, stem: str) -> list[Path]:
    """The job's own scratch files directly in `directory`, sorted by name.

    Only names starting `<stem>.` or `<stem>_` in a scratch family (D9), so
    another job's files in the same directory stay. A name belongs to the
    LONGEST job stem it starts with, so a sibling job whose stem extends this
    one (`<stem>_ts`) keeps its files and this job never claims them.
    `<stem>.gbw` is the final wavefunction a restart reads with MORead — it is
    never scratch."""
    dot, underscore = f"{stem}.", f"{stem}_"
    kept = f"{stem}.gbw"
    stems = set(stems_in(Path(directory))) | {stem}
    found: list[Path] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            name = entry.name
            if not entry.is_file() or name == kept:
                continue
            if not (name.startswith(dot) or name.startswith(underscore)):
                continue
            owner = max((s for s in stems
                         if name.startswith(s + ".") or name.startswith(s + "_")),
                        key=len)
            if owner != stem:
                continue
            if family(name) in SCRATCH_FAMILIES:
                found.append(Path(entry.path))
    return sorted(found, key=lambda path: path.name)


# 1024-based, as `du -h` uses; the exact byte count is in `--json`.
_UNITS = ("B", "kB", "MB", "GB", "TB")


def human_bytes(n: int) -> str:
    """`n` bytes as a short string, so a text line stays bounded."""
    value = float(n)
    for unit in _UNITS[:-1]:
        # Compare what is printed, so 1048575 bytes reads "1.0 MB", not "1024.0 kB".
        shown = value if unit == "B" else round(value, 1)
        if shown < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} {_UNITS[-1]}"
