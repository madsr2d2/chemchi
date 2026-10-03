"""Moving a job's directory into the root's trash (D8): one `os.rename`,
instant on one filesystem and reversible by moving the directory back.

Nothing here erases a job's files: the move is the whole operation, the
trash is a hidden directory under the root so discovery and the mirror skip
it, and a target that already exists is refused rather than overwritten.
The layout is
`<root>/.orcamon-trash/<stamp>/<the job directory relative to the root>`,
`stamp` the local time `%Y-%m-%dT%H-%M-%S`.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

TRASH_DIR = ".orcamon-trash"


class TrashError(ValueError):
    """A move into the trash that was refused: the root itself, a path
    outside the root, a path already in the trash, or an existing target."""


def trash_target(root: Path, job_dir: Path, stamp: str) -> Path:
    """Where `job_dir` goes in `root`'s trash at `stamp` (D8)."""
    root = root.resolve()
    job_dir = job_dir.resolve()
    return root / TRASH_DIR / stamp / job_dir.relative_to(root)


def move_to_trash(root: Path, job_dir: Path, stamp: str | None = None) -> Path:
    """Move `job_dir` into `root`'s trash and return the target.

    One `os.rename` after every refusal; nothing is copied, overwritten or
    erased. `stamp` defaults to the local time `%Y-%m-%dT%H-%M-%S`."""
    root = root.resolve()
    job_dir = job_dir.resolve()
    if job_dir == root:
        raise TrashError("the root itself cannot go to the trash")
    try:
        rel = job_dir.relative_to(root)
    except ValueError:
        raise TrashError(f"{job_dir} is not inside {root}") from None
    if rel.parts and rel.parts[0] == TRASH_DIR:
        raise TrashError("it is already in the trash")
    if stamp is None:
        stamp = time.strftime("%Y-%m-%dT%H-%M-%S")
    target = trash_target(root, job_dir, stamp)
    if target.exists():
        raise TrashError(f"{target} exists: nothing moved")
    target.parent.mkdir(parents=True, exist_ok=True)
    os.rename(job_dir, target)
    return target


def dir_summary(path: Path) -> tuple[int, int]:
    """(files, bytes) for the whole directory tree: every file counted once,
    its apparent size, not the disk blocks it takes."""
    files = 0
    size = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                size += os.stat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
            files += 1
    return files, size


def format_size(n: int) -> str:
    """A byte count for a person: whole bytes below 1 KiB, then one decimal
    and the familiar KB/MB/GB (`du -h`'s labels, powers of 1024)."""
    if n < 1024:
        return f"{n:.0f} B"
    kb = n / 1024
    if kb < 1024:
        return f"{kb:.1f} KB"
    mb = kb / 1024
    if mb < 1024:
        return f"{mb:.1f} MB"
    return f"{mb / 1024:.1f} GB"
