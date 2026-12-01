"""The Start pool a plan's source holds: the conformers of a rigid molecule,
of a finished conformer search or of a supplied pool, read from the folder,
and the record and line a plan and status show for it."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import pool
from .pot_records import provenance_source, read_provenance
from .geometry import read_xyz, read_xyz_frames
from .pot_shared import pool_job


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


def conf_pool(directory: Path) -> list:
    """The members a rigid molecule's ETKDG ensemble holds: one `Pose` per
    `<N>/` whose GFN2 optimisation finished and kept the member's bond graph,
    numbered from 1 as first read. A changed bond graph is not a member."""
    from ..build import species as chemistry

    directory = Path(directory)
    found = []
    try:
        entries = sorted((path for path in directory.iterdir() if path.is_dir()),
                         key=lambda path: (not path.name.isdigit(),
                                           int(path.name) if path.name.isdigit() else 0))
    except OSError:
        return []
    for path in entries:
        if not path.name.isdigit():
            continue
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
            try:
                comment = final.read_text(errors="replace").splitlines()[1]
            except (OSError, IndexError):
                comment = ""
            match = re.search(r"energy\s*[:=]\s*(-?\d+(?:\.\d+)?)", comment)
            energy = float(match.group(1)) if match else None
        if not atoms or not before or energy is None:
            continue
        if chemistry.geometry_bonds(atoms) != chemistry.geometry_bonds(before):
            continue
        found.append(pool.Pose(int(path.name), tuple(atoms), energy,
                               structure=int(path.name), side="conf"))
    return found


def crest_pool(directory: Path) -> list:
    """The members a flexible molecule's finished CREST search holds: its
    own conformers, read directly and not re-optimised, numbered from 1 in
    the energy-sorted order the search wrote. A search with no frames holds
    no member."""
    directory = Path(directory)

    frames = read_xyz_frames(directory / "crest_conformers.xyz")
    found = []
    for number, (comment, atoms) in enumerate(frames, 1):
        try:
            energy = float(str(comment).split()[0])
        except (ValueError, IndexError):
            continue
        found.append(pool.Pose(number, tuple(atoms), energy,
                               structure=number, side="crest/A"))
    return found


def supplied_pool(directory: Path) -> list:
    """The members a supplied pool holds: the frames of its `conformers.xyz`,
    copied from a finished search the plan did not derive, numbered from 1 in
    the order that search wrote. A frame with no energy in its comment is not
    a member."""
    directory = Path(directory)

    frames = read_xyz_frames(directory / "conformers.xyz")
    found = []
    for number, (comment, atoms) in enumerate(frames, 1):
        try:
            energy = float(str(comment).split()[0])
        except (ValueError, IndexError):
            continue
        found.append(pool.Pose(number, tuple(atoms), energy,
                               structure=number, side="supplied"))
    return found


def source_poses(tree: Path | str, source: str) -> list:
    """The Start pool a plan's `pool.source` names, read from `pools/A/`:
    `conf` for a rigid one molecule, `crest/A` for a flexible one and
    `supplied` for conformers copied from a finished search; any other source
    holds none."""
    directory = Path(tree) / pool_job("A")
    if source == "conf":
        return conf_pool(directory)
    if source == "crest/A":
        return crest_pool(directory)
    if source == "supplied":
        return supplied_pool(directory)
    return []


def text_identity(text: str) -> str:
    """A text's identity: its SHA-256 digest."""
    return hashlib.sha256(text.encode()).hexdigest()


def file_identity(path: Path) -> str | None:
    """A file's identity: the SHA-256 digest of its bytes, or None when it
    cannot be read."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def source_identity(tree: Path | str, source: str, poses: list) -> str | None:
    """The identity of the pool a one-molecule plan's `source` names: a
    supplied pool's conformers file or a search's ensemble, as written, and
    a `conf` ensemble's members by number and energy, since its members are
    many folders."""
    tree = Path(tree)
    if source == "supplied":
        return file_identity(tree / pool_job("A") / "conformers.xyz")
    if source == "crest/A":
        return file_identity(tree / pool_job("A") / "crest_conformers.xyz")
    return text_identity(json.dumps([[pose.index, pose.energy_eh]
                                     for pose in poses]))


def pool_record(tree: Path | str, source: str, poses: list | None = None,
                name: str | None = None) -> dict:
    """A plan's pool as display reads it from the source now: its source, the
    members kept and the lowest energy. `poses`, when the caller already read
    them, is the pool read once. A supplied pool also names the search
    it was copied from, that search's runtype and whether an identity could be
    read from it.

    A two-partner plan's pool is per partner, and `name` reads that partner's
    own: a supplied one from `pools/<name>/`, while a partner whose conformers
    the plan derived or whose draft is its pose reads nothing."""
    if source not in ("conf", "crest/A", "supplied"):
        return {"source": source}
    directory = Path(tree) / pool_job(name or "A")
    if poses is None:
        poses = (supplied_pool(directory) if name
                 else source_poses(tree, source))
    lowest = min((pose.energy_eh for pose in poses), default=None)
    record = {"source": source, "members": len(poses), "lowest_eh": lowest}
    if source == "supplied":
        provenance = read_provenance(directory)
        record["from"] = (str(provenance_source(directory, provenance))
                          if provenance is not None else None)
        record["runtype"] = provenance.runtype if provenance is not None else None
        record["verified"] = (provenance.identity == "read"
                              if provenance is not None else False)
    return record


def _pool_energy(lowest) -> str:
    return (f"lowest {lowest:.5f} Eh"
            if isinstance(lowest, (int, float)) else "lowest — Eh")


def pool_line(record: dict, name: str | None = None) -> str:
    """The one pool line a one-molecule plan and status print: a rigid
    molecule's `conf` ensemble, a flexible molecule's CREST reuse line, or the
    supplied search a supplied pool was copied from, which never claims to be
    this plan's own search. A two-partner plan prints one per supplied
    partner, prefixed `pool <name>:`."""
    prefix = f"pool {name}" if name else "pool"
    source = record.get("source")
    if source == "conf":
        members = record.get("members")
        count = f"{members} members" if members is not None else "— members"
        return f"{prefix}: conf · {count} · {_pool_energy(record.get('lowest_eh'))}"
    if source == "supplied":
        members = record.get("members")
        count = (f"{members} conformers" if members is not None
                 else "— conformers")
        origin = record.get("from")
        origin_name = Path(str(origin)).name if origin else "—"
        runtype = record.get("runtype")
        return (f"{prefix}: supplied · {count} · "
                f"{_pool_energy(record.get('lowest_eh'))} · from {origin_name} "
                f"({runtype or 'identity unreadable'}, not this plan's search)")
    return f"{prefix}: " + str(source)
