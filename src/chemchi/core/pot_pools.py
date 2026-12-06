"""A partner's Start pool, whatever its source: the conformers file its
folder holds, the one record the step keeps of it, and the summary and line a
plan and status show for it.

Every pool lives in `pools/<label>/`. A supplied search and a rigid
molecule's ETKDG ensemble hold their frames in `conformers.xyz`; a CREST
search's are its own `crest_conformers.xyz`, read directly. Each frame states
its energy first in its comment, so one reader serves all three."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import pool
from .geometry import read_xyz
from .pot_records import (PoolRecord, frames_digest, frames_file, pool_frames,
                          pool_identity, pool_origin, read_pool_record,
                          write_pool_record)
from .pot_shared import pool_job

_COMMENT_ENERGY = re.compile(r"energy\s*[:=]\s*(-?\d+(?:\.\d+)?)")


def text_energy(text: str) -> float | None:
    """The last `TOTAL ENERGY ... Eh` line's Hartree value, or None."""
    found = None
    for line in text.splitlines():
        if "TOTAL ENERGY" in line and "Eh" in line:
            parts = line.split()
            try:
                found = float(parts[3])
            except (IndexError, ValueError):
                continue
    return found


def comment_energy(geometry: Path) -> float | None:
    """The Hartree energy stated in an xyz file's comment line, or None."""
    try:
        comment = geometry.read_text(errors="replace").splitlines()[1]
    except (OSError, IndexError):
        return None
    match = _COMMENT_ENERGY.search(comment)
    return float(match.group(1)) if match else None


def text_identity(text: str) -> str:
    """A text's identity: its SHA-256 digest."""
    return hashlib.sha256(text.encode()).hexdigest()


def etkdg_members(directory: Path) -> list:
    """The members a rigid molecule's ETKDG ensemble holds: each `<N>/` whose
    GFN2 optimisation finished and kept the member's bond graph, as its
    number, its optimised atoms and its energy. A changed bond graph is not a
    member."""
    from ..build import species as chemistry

    found = []
    entries = sorted((path for path in directory.iterdir()
                      if path.is_dir() and path.name.isdigit()),
                     key=lambda path: int(path.name))
    for path in entries:
        final, start = path / "xtbopt.xyz", path / "job.xyz"
        if not final.is_file():
            matches = sorted(path.glob("*.xtbopt.xyz"))
            final = matches[0] if matches else final
        try:
            atoms = read_xyz(final)
            before = read_xyz(start)
            energy = text_energy((path / "job.out").read_text(errors="replace"))
        except (OSError, ValueError):
            continue
        if energy is None:
            # A member's own final geometry may carry its energy in the
            # comment, as xtb writes it; a stand-in that prints no TOTAL
            # ENERGY line is read the same.
            energy = comment_energy(final)
        if not atoms or not before or energy is None:
            continue
        if chemistry.geometry_bonds(atoms) != chemistry.geometry_bonds(before):
            continue
        found.append((int(path.name), atoms, energy))
    return found


def settle_pool(tree: Path | str, label: str, source: str, inputs: dict,  # noqa: PLR0913
                charge: int | None = None, mult: int | None = None) -> PoolRecord:
    """Record partner `label`'s pool as its folder holds it now: the source,
    the inputs it was built from, each frame's energy and the identity they
    make together with the conformers file. The step's reference names that
    identity, so a pool whose source, inputs or conformers changed is
    measured again."""
    path = frames_file(Path(tree) / pool_job(label), source)
    frames = pool_frames(path)
    record = PoolRecord(
        source=source, inputs=inputs,
        identity=pool_identity(source, inputs, frames_digest(path)),
        frames=[{"frame": number, "energy_eh": energy}
                for number, _atoms, energy in frames],
        lowest_eh=min((energy for _n, _a, energy in frames), default=None),
        charge=charge, mult=mult)
    write_pool_record(tree, label, record)
    return record


def pool_poses(tree: Path | str, label: str) -> list:
    """Partner `label`'s pool members as poses, numbered from 1 in the order
    its file lists them, each named by its pool's source; none when the step
    records no pool for it."""
    record = read_pool_record(tree, label)
    if record is None:
        return []
    path = frames_file(Path(tree) / pool_job(label), record.source)
    return [pool.Pose(number, atoms, energy, structure=number,
                      side=record.source)
            for number, atoms, energy in pool_frames(path)]


def pool_summary(tree: Path | str, label: str, source: str) -> dict:
    """A partner's pool as a plan and status show it: its source, the members
    its record holds and the lowest energy. A supplied pool also names the
    search it was copied from, that search's runtype and whether an identity
    could be read from it. A partner with no pool (a rigid partner of a pair,
    whose own draft is its pose) shows its source alone."""
    record = read_pool_record(tree, label)
    if record is None or record.source != source:
        return {"source": source}
    summary = {"source": source, "members": len(record.frames or []),
               "lowest_eh": record.lowest_eh}
    if source == "supplied":
        inputs = record.inputs or {}
        origin = pool_origin(Path(tree) / pool_job(label), record)
        summary["from"] = str(origin) if origin is not None else None
        summary["runtype"] = inputs.get("runtype")
        summary["verified"] = inputs.get("identity") == "read"
    return summary


def _pool_energy(lowest) -> str:
    return (f"lowest {lowest:.5f} Eh"
            if isinstance(lowest, (int, float)) else "lowest — Eh")


def pool_line(summary: dict, name: str) -> str:
    """The pool line a plan and status print for a partner whose pool is not
    a search of the plan's own: a rigid molecule's ETKDG ensemble, or the
    supplied search a supplied pool was copied from, which never claims to be
    this plan's own search. A CREST search prints its own search line."""
    prefix = f"pool {name}"
    source = summary.get("source")
    members = summary.get("members")
    if source == "etkdg":
        count = f"{members} members" if members is not None else "— members"
        return (f"{prefix}: etkdg · {count} · "
                f"{_pool_energy(summary.get('lowest_eh'))}")
    if source == "supplied":
        count = (f"{members} conformers" if members is not None
                 else "— conformers")
        origin = summary.get("from")
        origin_name = Path(str(origin)).name if origin else "—"
        runtype = summary.get("runtype")
        return (f"{prefix}: supplied · {count} · "
                f"{_pool_energy(summary.get('lowest_eh'))} · from {origin_name} "
                f"({runtype or 'identity unreadable'}, not this plan's search)")
    return f"{prefix}: " + str(source)
