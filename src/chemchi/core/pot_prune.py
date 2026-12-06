"""Pruning a finished step: `pot prune` keeps the step document, the
partners, the pools and every saddle the gate passed, and deletes the rest.

Each kept saddle's `full/` and `irc/` move to `ts-NN/`, numbered as `pot
status` numbers every saddle, in one order by height above the step's
reference; one folder holds a saddle however many grids reached it.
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
import json
import os
import re
import shutil
import statistics
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from . import pot_manifest as pmanifest
from . import pot_records as exrecords
from . import pot_status as exstatus
from .candidates import Candidates
from .inventory import scratch_files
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

# Additional ORCA/xtb scratch inside a kept `ts-NN/{full,irc}/` beyond
# `inventory.scratch_files`: intermediate Hessians (`job.001.hess`) and
# restart/scratch files not needed to read or derive from an XTB saddle.
_PART_SCRATCH_NAMES = frozenset({
    "job.gbw",
    "job.property.txt",
    "job.opt",
    "job.engrad",
    "job.xtbrestart",
    "job.bibtex",
    "job.orca.pid",
    "job.densities",
    "job.densitiesinfo",
})
_INTERMEDIATE_HESS_RE = re.compile(r"^job\.\d+\.hess$")
_TIMING_PHASE_ORDER = ("scan", "full", "irc", "end")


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


def layout(tree: Path | str, counts: dict) -> Layout:
    """The kept saddles' numbers and the rename map: every saddle at the
    provisional `ts-NN` number `pot status` shows it with, each with its
    `full/` and `irc/`; a pass the merge folded into a kept saddle maps its
    `full/` to that saddle's."""
    rows = [*(counts.get("ranked") or []),
            *(row for rows in (counts.get("unranked") or {}).values()
              for row in rows)]
    saddles, renames = [], {}
    for row in sorted(rows, key=lambda row: row["ts"]):
        name, scan = ts_name(row["ts"]), row["scan"]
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


def _part_scratch(part_dir: Path) -> list[Path]:
    """Scratch files inside one kept `full/` or `irc/` folder: `clean --scratch`
    families plus ORCA/xtb scratch files and intermediate numbered Hessians."""
    if not part_dir.is_dir():
        return []
    found = {p.name: p for p in scratch_files(part_dir, "job")}
    with os.scandir(part_dir) as entries:
        for entry in entries:
            if not entry.is_file(follow_symlinks=False):
                continue
            name = entry.name
            if name in _PART_SCRATCH_NAMES or _INTERMEDIATE_HESS_RE.match(name):
                found.setdefault(name, Path(entry.path))
    return [found[name] for name in sorted(found)]


def _timing_summary(tree: Path) -> dict | None:
    """Compact per-phase timing summary folded from `timings.jsonl` before it
    is deleted, or None when absent or holding no valid timing rows."""
    path = tree / "timings.jsonl"
    if not path.is_file():
        return None
    by_phase: dict[str, list[float]] = {}
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        kind, start, end = row.get("kind"), row.get("start"), row.get("end")
        if (isinstance(kind, str) and kind
                and isinstance(start, (int, float))
                and isinstance(end, (int, float))):
            by_phase.setdefault(kind, []).append(max(0.0, float(end) - float(start)))
    if not by_phase:
        return None
    ordered = [p for p in _TIMING_PHASE_ORDER if p in by_phase]
    ordered += sorted(p for p in by_phase if p not in _TIMING_PHASE_ORDER)
    return {
        phase: {
            "count": len(durs),
            "sum_s": round(sum(durs), 2),
            "median_s": round(statistics.median(durs), 2),
            "max_s": round(max(durs), 2),
        }
        for phase in ordered
        for durs in (by_phase[phase],)
    }


def _frees_bytes_for_scans(tree: Path, saddle_scans: Iterable[str]) -> int:
    """The bytes a prune deletes: the grids, the starts, the scratch files,
    and the ORCA scratch inside kept saddles' `full/` and `irc/`."""
    deleted = sum(_size(tree / name) for name in (GRIDS, START_FOLDER, *SCRATCH)
                  if (tree / name).exists())
    kept = 0
    for scan in saddle_scans:
        for part in KEPT_PARTS:
            part_dir = exrecords.grid_folder(tree, scan) / part
            if part_dir.is_dir():
                scratch = sum(_size(p) for p in _part_scratch(part_dir))
                kept += _size(part_dir) - scratch
    return deleted - kept


def frees_bytes(tree: Path | str, plan: Layout) -> int:
    """The bytes a prune deletes: the grids, the starts, the scratch files,
    and the ORCA scratch inside kept saddles' `full/` and `irc/`."""
    return _frees_bytes_for_scans(Path(tree), (scan for _name, scan in plan.saddles))


def offer(tree: Path | str, counts: dict) -> dict | None:
    """The prune `pot status` shows: `pruned` for a pruned step, `ready` with
    the saddles it keeps and the bytes it frees for a finished one, None
    while the search has work left."""
    if is_pruned(tree):
        return {"state": "pruned"}
    if unfinished(tree, counts) is not None:
        return None
    plan = layout(tree, counts)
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


def _renamed_thermo(tree: Path, renames: dict) -> dict | None:
    thermo = exrecords.read_thermo(tree)
    if not isinstance(thermo, dict):
        return None
    updated = copy.deepcopy(thermo)
    for rxn in updated.get("reactions") or []:
        if isinstance(rxn, dict) and isinstance(rxn.get("job"), str):
            moved = exrecords.renamed(renames, rxn["job"])
            if moved is not None:
                rxn["job"] = moved
    return updated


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
        plan = layout(tree, counts)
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
                    dest = tree / name / part
                    source.rename(dest)
                    for junk in _part_scratch(dest):
                        junk.unlink(missing_ok=True)
        saddles = [{"ts": name, "grid": scan,
                    "flags": [flag["code"] for flag
                              in grids[scan]["files"].get("quality") or []]}
                   for name, scan in plan.saddles]
        pruned_doc: dict = {"renames": plan.renames,
                            "saddles": saddles,
                            "grids": grids}
        timings = _timing_summary(tree)
        if timings is not None:
            pruned_doc["timings"] = timings
        updates: dict[str, object] = {"pruned": pruned_doc}
        updated_thermo = _renamed_thermo(tree, plan.renames)
        if updated_thermo is not None:
            updates["thermo"] = updated_thermo
        exrecords.update_step(tree, **updates)
        _delete(tree)
    return {"saddles": saddles, "renames": plan.renames, "freed_bytes": freed}


def _read_step_document(step_dir: Path) -> Candidates | None:
    try:
        return exrecords.read_candidates(step_dir)
    except Exception:
        return None


def _step_finished(step_dir: Path, plan: exrecords.Plan,
                   records: exrecords.FolderRecords) -> bool:
    """Fast finishedness check from grid records and attempt states, without
    reading CREST, pools, or route groups."""
    planned = plan.grids or []
    with exrecords.reading(records):
        skipped = exstatus.skipped_extra_grids(step_dir, planned, plan.ceiling)
        active = [grid for grid in planned
                  if exrecords.scan_folder_name(grid) not in skipped]
        if any(exstatus.grid_record(step_dir, exrecords.scan_folder_name(grid)) is None
               for grid in active):
            return False
        saddle_scans = {s.scan for s in records.saddles}
        saddle_answers = {s.answer for s in records.saddles if s.answer is not None}
        above = exstatus.above_ceiling(step_dir, planned, plan.ceiling)
        for grid in active:
            name = exrecords.scan_folder_name(grid)
            if (name in saddle_scans or name in above
                    or grid.get("answer") in saddle_answers):
                continue
            if exrecords.attempt_count(exrecords.grid_folder(step_dir, name)):
                if any(state in ("running", "stopped")
                       for state in exstatus.attempt_states(step_dir, name)):
                    return False
    return True


def pot_offer(pot_dir: Path | str,
              steps: Iterable[str] | None = None) -> dict | None:
    """Pot-level prune summary for `pot status POT`: the finished, unpruned
    steps ready to prune, their kept saddle count, and total freeable bytes;
    None when no step is ready."""
    pot = Path(pot_dir)
    step_list = list(steps) if steps is not None else pmanifest.discover_steps(pot)
    ready: list[dict] = []
    for rel in step_list:
        step_dir = pot / rel
        if is_pruned(step_dir):
            continue
        try:
            plan = exrecords.read_plan(step_dir)
        except Exception:
            continue
        if plan is None or route_owner(step_dir, plans=True) == "running":
            continue
        try:
            records = exrecords.read_folder_records(step_dir)
            if not _step_finished(step_dir, plan, records):
                continue
            saddle_scans = [s.scan for s in records.saddles if s.scan]
            freed = _frees_bytes_for_scans(step_dir, saddle_scans)
        except Exception:
            continue
        ready.append({"step": rel, "saddles": len(saddle_scans),
                      "frees_bytes": freed})
    if not ready:
        return None
    return {
        "state": "ready",
        "steps": [item["step"] for item in ready],
        "saddles": sum(item["saddles"] for item in ready),
        "frees_bytes": sum(item["frees_bytes"] for item in ready),
    }


def prune_pot(pot_dir: Path | str,
              on_pruned: Callable[[Path, Candidates], object] | None = None) -> dict:
    """Prune every finished, unpruned step under `pot_dir`, skipping already-
    pruned, running, or unfinished steps. Calls `on_pruned(step_dir, document)`
    after each pruned step and returns the pruned list, skipped list, and total
    bytes freed."""
    pot = Path(pot_dir)
    pruned_steps: list[dict] = []
    skipped: list[dict] = []
    for rel in pmanifest.discover_steps(pot):
        step_dir = pot / rel
        if is_pruned(step_dir):
            skipped.append({"step": rel, "reason": "already pruned"})
            continue
        document = _read_step_document(step_dir)
        if document is None:
            skipped.append({"step": rel, "reason": "step.json unreadable"})
            continue
        try:
            result = prune(step_dir, document)
        except PotStepError as exc:
            reason = str(exc).removeprefix("pot prune: ")
            skipped.append({"step": rel, "reason": reason})
            continue
        if on_pruned is not None:
            on_pruned(step_dir, document)
        pruned_steps.append({"step": rel, **result})
    return {
        "folder": str(pot),
        "tier": "prune",
        "pruned": pruned_steps,
        "skipped": skipped,
        "freed_bytes": sum(item["freed_bytes"] for item in pruned_steps),
    }
