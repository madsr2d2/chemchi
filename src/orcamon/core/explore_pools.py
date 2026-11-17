"""The Start pool a plan's source holds: the poses of an xTB docking, of a
rigid molecule's conformers, of a finished conformer search or of a supplied
pool, read from the folder (ADR 0054)."""
from __future__ import annotations

import re
from pathlib import Path

from . import paths, pool
from .geometry import read_xyz, read_xyz_frames


def dock_pool(directory: Path, pin: bool = True) -> list:
    """The Start pool an xTB docking folder holds: one `Pose` per final
    structure of every finished `a<N>-b<M>` pair job at its pinned number, so
    `A<N> · B<M>, structure S` names each. A job that has not finished, or
    failed, holds no pose. A folder of an unlabelled standalone docking's
    `g<N>` and `h<N>` jobs reads as `guest N · structure M` and `host N ·
    structure M`.

    With `pin`, a pair pose's number is recorded in `dock/pool.json` the first
    time the docking is read: a pair that finishes later takes the next
    numbers, and a rerun never changes the pose an existing start refers to.
    A read passes `pin=False`, so only `--plan` pins (ADR 0060)."""
    found = paths.pinned_dock_poses(directory, pin=pin)
    poses = []
    for point, who, structure, energy, atoms, _source in found:
        if who[0] == "pair":
            poses.append(pool.Pose(point, atoms, energy, structure=structure,
                                   a=who[1], b=who[2]))
        else:
            poses.append(pool.Pose(point, atoms, energy, guest=who[1],
                                   structure=structure, side=who[0]))
    return poses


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
    """The members a rigid molecule's `conf/` folder holds: one `Pose` per
    `<N>/` whose GFN2 optimisation finished and kept the member's bond graph,
    numbered from 1 as first read. A changed bond graph is not a member
    (ADR 0027)."""
    from ..build import screen as chemistry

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
    """The members a flexible molecule's finished `crest/A` folder holds: its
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
    """The members a supplied pool holds: the frames of `pool/conformers.xyz`,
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
    """The Start pool a plan's `pool.source` names: `dock` for two partners,
    `conf` for a rigid one molecule, `crest/A` for a flexible one and
    `supplied` for conformers copied from a finished search."""
    tree = Path(tree)
    if source == "conf":
        return conf_pool(tree / "conf")
    if source == "crest/A":
        return crest_pool(tree / "crest" / "A")
    if source == "supplied":
        return supplied_pool(tree / "pool")
    return dock_pool(tree / "dock", pin=False)
