"""Which Candidates and scans a plan now keeps, for a derived record's reader:
every Candidate the document names, the kept set built from them, and the
identity a grid answers to."""
from __future__ import annotations

from pathlib import Path

from . import candidates
from .candidates import Candidates, as_candidates
from .explore_pools import source_poses, supplied_pool
from .explore_records import (Plan, provenance_source, read_candidates,
                              read_plan, read_provenance)
from .explore_shared import Kept, ScanIdentity, scan_folder_name, set_signature


def chosen(document: Candidates | dict) -> list:
    """The Candidates a tier runs: every Candidate the document names."""
    return list(as_candidates(document).candidates)


def one_consent(document: Candidates | dict) -> bool:
    """Whether a given mapped reaction made this document. Its one Candidate
    has no Energy ceiling and no top-K: the reaction itself is the consent."""
    return candidates.is_mapped(as_candidates(document))


def _scan_resolver(tree, document, plan, kept_candidates):
    """A function from a grid's folder to its identity: the grid's start and
    the Candidate it belongs to. A grid belongs to the Candidate its start
    does, read from the plan that now stands, never from the sibling
    `answer.json`."""
    scans = getattr(plan, "grids", None) or getattr(plan, "scans", None) or []
    rows = {scan_folder_name(scan): scan for scan in scans}

    def resolve(name: str, answer) -> ScanIdentity:
        scan = rows.get(name)
        if scan is None:
            return ScanIdentity(answer=answer, name=name)
        return ScanIdentity(answer=scan.get("answer"), name=name,
                            start=str(scan.get("start") or ""))

    return resolve


def kept_sets(document: Candidates | dict | None, *,
              plan: Plan | dict | None = None,
              tree: Path | str | None = None) -> Kept:
    """The kept set of the plan that now stands, for a derived record's
    reader: the signatures and ranks of every Candidate the document names,
    and the scans the plan lists. The Energy ceiling judges a Candidate's
    guess, never whether it is planned, so no ceiling drops one."""
    kept = list(getattr(document, "candidates", []) or [])
    scans = (_scan_resolver(tree, document, plan, kept)
             if plan is not None and tree is not None else None)
    signatures = {set_signature(candidate.get("changes")) for candidate in kept}
    ranks = {candidate["rank"] for candidate in kept}
    # Every named Candidate is kept, so the known sets are the kept ones.
    return Kept(signatures, ranks, signatures, ranks, scans=scans)


def all_kept_for(tree: Path | str):
    """Every Candidate the folder's document names, and every scan its plan
    lists: the kept set a record reader takes from a folder."""
    try:
        document = read_candidates(Path(tree) / "candidates.json")
    except candidates.CandidatesFileError:
        return kept_sets(None)
    return kept_sets(document, plan=read_plan(tree), tree=tree)


def pool_record(tree: Path | str, source: str, poses: list | None = None,
                name: str | None = None) -> dict:
    """A plan's pool as display reads it from the source now: its source, the
    members kept and the lowest energy. `poses`, when the caller already read
    them, is the pool read once. A supplied pool also names the search
    it was copied from, that search's runtype and whether an identity could be
    read from it.

    A two-partner plan's pool is per partner, and `name` reads that partner's
    own: a supplied one from `pool/<name>/`, while a partner whose conformers
    the plan derived or whose draft is its pose reads nothing."""
    if source not in ("conf", "crest/A", "supplied"):
        return {"source": source}
    directory = Path(tree) / "pool" / name if name else Path(tree) / "pool"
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
