"""Pruning a finished step: `pot prune` keeps the step document, the
partners, the pools and every saddle the gate passed, and deletes the rest.

Each kept saddle's `full/` and `irc/` move to `ts-NN/`, numbered as `pot
status` numbers the ranked first steps (the rest of the kept saddles after
them, by energy); one folder holds a saddle however many grids reached it.
Every grid's record goes into the step document's `pruned` section with what
its deleted files said, so `pot status`, `pot species` and the pot-level
queries read the step as before. The section's rename map takes each old
`grids/<name>/{full,irc}` to its new place, so a path named before the prune
still resolves (`pot_records.pruned_path`).

A pruned step is final: a wider search is a new step folder. Deleting data is
the person's call, so nothing prunes a step but the explicit command, and it
refuses a step whose route is running or whose search is not finished.
"""
from __future__ import annotations

import copy
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import pot_records as exrecords
from . import pot_status as exstatus
from .candidates import Candidates
from .pot_aligned import START_FOLDER
from .pot_quality import saddle_quality
from .pot_ranked import ts_name
from .pot_runtime import folder_lock, route_owner
from .pot_shared import GRIDS, ROUTE_STOPPED, PotStepError

# What `pot ts` and `pot propose` say on a pruned step.
FINAL = "pruned: a wider search is a new step folder"

# The step's own scratch files: the stop marker a stopped route left and the
# route's per-job timings.
SCRATCH = (ROUTE_STOPPED, "timings.jsonl")

# The Candidate stages of a search that has work left.
UNFINISHED = ("running", "stopped", "grids waiting")

# The folders of one attempt a kept saddle keeps.
KEPT_PARTS = ("full", "irc")


@dataclass(frozen=True)
class Layout:
    """Where a prune puts a step's saddles: each kept saddle's folder name
    and grid, in number order, and the rename map of old paths to new."""

    saddles: list
    renames: dict


def is_pruned(tree: Path | str) -> bool:
    return exrecords.read_pruned(tree) is not None


def refuse_pruned(tree: Path | str, tier: str) -> None:
    """Refuse a tier that would widen a pruned step's search."""
    if is_pruned(tree):
        raise PotStepError(f"pot {tier}: {tree} is {FINAL}")


def unfinished(tree: Path | str, counts: dict, route: bool = True) -> str | None:
    """Why a step's search is not finished, from its status counts, or None.
    With `route`, a live route or plan holding the folder is a reason too."""
    if counts.get("plan") is None:
        return "it has no plan: run `chemchi pot ts`"
    if route and route_owner(tree, plans=True) == "running":
        return "a pot ts is running on it: wait for it, or stop it"
    for row in counts.get("candidates") or []:
        if row["stage"] in UNFINISHED:
            return (f"c{row['rank']} is {row['stage']}: finish the search "
                    "with `chemchi pot ts`")
    return None


def layout(tree: Path | str, counts: dict,
           records: exrecords.FolderRecords) -> Layout:
    """The kept saddles' numbers and the rename map: the ranked first steps
    in their `pot status` order, then every other saddle by energy, each
    with its `full/` and `irc/`; a pass the merge folded into a kept saddle
    maps its `full/` to that saddle's."""
    order = [row["scan"] for row in counts.get("ranked") or []]
    order += [record.scan for record in records.saddles
              if record.scan not in order]
    saddles, renames = [], {}
    for number, scan in enumerate(order):
        name = ts_name(number)
        saddles.append((name, scan))
        for part in KEPT_PARTS:
            if (exrecords.grid_folder(tree, scan) / part).is_dir():
                renames[f"{GRIDS}/{scan}/{part}"] = f"{name}/{part}"
    for item in counts.get("merged") or []:
        target = renames.get(f"{GRIDS}/{item['into']}/full")
        if target is not None and (exrecords.grid_folder(
                tree, item["scan"]) / "full").is_dir():
            renames[f"{GRIDS}/{item['scan']}/full"] = target
    return Layout(saddles=saddles, renames=renames)


def _size(path: Path) -> int:
    """The bytes of every file under `path`, or of `path` itself; a link
    is counted as itself and never followed."""
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    total = 0
    for here, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(here) / name).lstat().st_size
            except OSError:
                continue
    return total


def frees_bytes(tree: Path | str, plan: Layout) -> int:
    """The bytes a prune deletes: the grids, the starts and the scratch
    files, less the kept saddles' `full/` and `irc/`."""
    tree = Path(tree)
    deleted = sum(_size(tree / name) for name in (GRIDS, START_FOLDER, *SCRATCH)
                  if (tree / name).exists())
    kept = sum(_size(exrecords.grid_folder(tree, scan) / part)
               for _name, scan in plan.saddles for part in KEPT_PARTS
               if (exrecords.grid_folder(tree, scan) / part).is_dir())
    return deleted - kept


def offer(tree: Path | str, counts: dict,
          records: exrecords.FolderRecords) -> dict | None:
    """The prune `pot status` shows: `pruned` for a pruned step, `ready` with
    the saddles it keeps and the bytes it frees for a finished one, None
    while the search has work left."""
    if is_pruned(tree):
        return {"state": "pruned"}
    if unfinished(tree, counts) is not None:
        return None
    plan = layout(tree, counts, records)
    return {"state": "ready", "saddles": len(plan.saddles),
            "frees_bytes": frees_bytes(tree, plan)}


def _folded(tree: Path, name: str, record: dict, plan: Layout) -> dict:
    """A grid's record as the pruned step keeps it: what its files said
    folded in, and its saddle's paths through the rename map."""
    folded = copy.deepcopy(record)
    files = exstatus.grid_file_facts(tree, name)
    saddle = folded.get("saddle")
    if isinstance(saddle, dict):
        files["quality"] = saddle_quality(tree, saddle)
        moved = exrecords.renamed(plan.renames, saddle.get("job") or "")
        if moved is not None:
            saddle["job"] = moved
        ends = saddle.get("ends")
        if isinstance(ends, dict):
            for side, path in ends.items():
                moved = exrecords.renamed(plan.renames, path or "")
                if moved is not None:
                    ends[side] = moved
    folded["files"] = files
    return folded


def _check_targets(tree: Path, plan: Layout) -> None:
    """Refuse a prune whose `ts-NN/` folder name is already taken."""
    for name, _scan in plan.saddles:
        if (tree / name).exists():
            raise PotStepError(f"pot prune: {tree / name} already exists: "
                               "move it aside before pruning")


def _delete(tree: Path) -> None:
    for name in (GRIDS, START_FOLDER):
        if (tree / name).is_dir():
            shutil.rmtree(tree / name)
    for name in SCRATCH:
        (tree / name).unlink(missing_ok=True)


def prune(tree: Path | str, document: Candidates) -> dict:
    """Prune the finished step `tree`: move its kept saddles to `ts-NN/`,
    write the `pruned` section, then delete the grids, the starts and the
    scratch files. Returns the kept saddles, the rename map and the bytes
    freed."""
    tree = Path(tree)
    if is_pruned(tree):
        raise PotStepError(f"pot prune: {tree} is already pruned")
    if route_owner(tree, plans=True) == "running":
        raise PotStepError(f"pot prune: a pot ts is running on {tree}; wait "
                           "for it, or stop it, before pruning")
    with folder_lock(tree, "prune"):
        records = exrecords.read_folder_records(tree, strict=True)
        counts = exstatus.read_status(tree, document, strict=True,
                                      records=records)
        why = unfinished(tree, counts, route=False)
        if why is not None:
            raise PotStepError(f"pot prune: {tree} is not finished: {why}")
        plan = layout(tree, counts, records)
        _check_targets(tree, plan)
        with exrecords.reading(records):
            grids = {name: _folded(tree, name, record, plan)
                     for name, record in sorted((records.grids or {}).items())}
        freed = frees_bytes(tree, plan)
        for name, scan in plan.saddles:
            (tree / name).mkdir()
            for part in KEPT_PARTS:
                source = exrecords.grid_folder(tree, scan) / part
                if source.is_dir():
                    source.rename(tree / name / part)
        saddles = [{"ts": name, "grid": scan,
                    "flags": [flag["code"] for flag
                              in grids[scan]["files"].get("quality") or []]}
                   for name, scan in plan.saddles]
        exrecords.update_step(tree, pruned={"renames": plan.renames,
                                            "saddles": saddles,
                                            "grids": grids})
        _delete(tree)
    return {"saddles": saddles, "renames": plan.renames, "freed_bytes": freed}
