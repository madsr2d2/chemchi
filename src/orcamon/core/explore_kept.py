"""Which Candidates and scans a plan now keeps, for a derived record's reader:
the Candidates a ceiling keeps, the kept set built from them, and the identity
a shared scan answers to (ADR 0054)."""
from __future__ import annotations

from pathlib import Path

from . import bondset, candidates, pool
from .candidates import Candidates, as_candidates
from .explore_pools import dock_pool, source_poses, supplied_pool
from .explore_records import (Plan, Reference, as_reference, read_candidates,
                              read_plan, read_reference, read_provenance, read_set)
from .explore_shared import Kept, ScanIdentity, scan_folder_name, set_signature
from .units import EH_TO_KJ_PER_MOL


def partner_energy_kj(document: Candidates | dict) -> float | None:
    """The screen's summed partner energy in kJ/mol, or None until it saved
    every partner's."""
    document = as_candidates(document)
    values = [partner.get("energy_kj") for partner in document.partners]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def candidate_reaction_energy(document: Candidates | dict, candidate: dict,
                              reference: Reference | dict | None = None) -> float | None:
    """A Candidate's reaction energy in kJ/mol: its products' summed energy
    less the partners' -- the screen's own sum until `reference.json` exists,
    the reference's from then on. None when the screen
    saved no product energy or there is no base to take it from."""
    document = as_candidates(document)
    reference = as_reference(reference)
    product = (candidate.get("screen") or {}).get("product_energy_kj")
    if product is None:
        return None
    if reference is None:
        base = partner_energy_kj(document)
    elif reference.energy_eh is None:
        base = None
    else:
        base = reference.energy_eh * EH_TO_KJ_PER_MOL
    return None if base is None else product - base


def kept(document: Candidates | dict, ceiling: float | None, allow_open_shell: bool,
         reference: Reference | dict | None = None) -> list:
    """The Candidates a ceiling in kJ/mol keeps: stable, with a reaction
    energy under it, and with no unpaired electrons unless they may run. A
    null ceiling keeps every stable Candidate, which is a mapped reaction's
    one consent point. The reaction energy is `candidate_reaction_energy`'s:
    against the screen's partner sum, or `reference.json` once it exists."""
    document = as_candidates(document)
    reference = as_reference(reference)
    found = []
    for candidate in document.candidates:
        result = candidate["screen"]
        if not result or not result["stable"]:
            continue
        energy = candidate_reaction_energy(document, candidate, reference)
        if energy is None:
            continue
        if ceiling is not None and energy > ceiling:
            continue
        if result["open_shell"] and not allow_open_shell:
            continue
        found.append(candidate)
    return found


def one_consent(document: Candidates | dict) -> bool:
    """Whether a given mapped reaction made this document. Its one Candidate
    has no Energy ceiling and no top-K: the screen alone decides whether it
    runs."""
    return candidates.is_mapped(as_candidates(document))


def chosen(document: Candidates | dict, ceiling: float | None, allow_open_shell: bool,
           reference: Reference | dict | None = None) -> list:
    """The Candidates a tier runs: a mapped document's one Candidate, kept by
    the screen alone, or the Candidates a ceiling keeps."""
    return kept(document, None if one_consent(document) else ceiling,
                allow_open_shell, reference)


def _candidate_bonds(tree, candidate: dict, pose_index: int | None,  # noqa: C901, PLR0912, PLR0913
                     sets: dict | None = None, poses: dict | None = None,
                     cache: dict | None = None) -> set:
    """A Candidate's own changed bonds on a scan's pose, as pose atom pairs.
    A Candidate's set names partner atoms, so it is mapped onto the pose the
    plan mapped it; a test's set that already names pose atoms is read
    directly. A `set.json` whose changes are not this Candidate's is stale
    and gives it no bonds, as `write_set` compares them.
    `sets`, `poses` and `cache` let one render read each file once and
    resolve a shared set once per pose: two Candidates whose sets are equal
    share one answer."""
    rank = candidate["rank"]
    changes = candidate.get("changes") or []
    if changes and "bond" in changes[0]:
        direct_key: tuple = (id(changes), pose_index)
        if cache is not None and direct_key in cache:
            return cache[direct_key]
        found = {tuple(sorted(change["bond"])) for change in changes}
        if cache is not None:
            cache[direct_key] = found
        return found
    if sets is not None:
        setdoc = sets.get(rank)
    else:
        try:
            setdoc = read_set(Path(tree) / f"c{rank}" / "set.json")
        except (OSError, bondset.SetFileError):
            setdoc = None
    valid = setdoc is not None and setdoc.changes == changes
    cache_key: tuple
    if valid:
        cache_key = ((id(setdoc) if sets is not None else rank), pose_index)
    else:
        cache_key = (("stale", rank), pose_index)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    if not valid:
        found = set()
    else:
        if poses is not None:
            pose = poses.get(pose_index)
        else:
            pose = next((item for item in dock_pool(Path(tree) / "dock",
                                                    pin=False)
                         if item.index == pose_index), None)
        found = set()
        if pose is not None and setdoc is not None:
            resolved = pool.resolve(setdoc, pose.atoms)
            if resolved is not None:
                found = {tuple(sorted(pair)) for pair in resolved.changes}
    if cache is not None:
        cache[cache_key] = found
    return found


def scan_shared_with(tree: Path | str, scan: dict, candidate: dict,  # noqa: PLR0913
                      sets: dict | None = None, poses: dict | None = None,
                      cache: dict | None = None) -> bool:
    """Whether a Candidate shares a scan: a one-bond scan
    when its bond is one of the Candidate's own, a Concerted scan when its
    bond list is the Candidate's own."""
    bonds = {tuple(sorted(bond)) for bond in scan.get("bonds") or []}
    if not bonds:
        return False
    own = _candidate_bonds(tree, candidate, scan.get("pose"), sets=sets,
                           poses=poses, cache=cache)
    if not own:
        return False
    if scan.get("kind") == "concerted":
        return bonds == own
    return bonds <= own


def _scan_spec(scan) -> tuple:
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan.get("bonds") or []))
    held = round(float(scan.get("held_separation") or 0.0), 6)
    return (scan.get("kind"), scan.get("pose"), bonds, held,
            tuple(sorted(scan.get("scanned") or ())))


def _scan_resolver(tree, document, plan, kept_candidates, *,  # noqa: C901, PLR0913
                   sets=None, poses=None):
    """A function from a scan's folder to its identity: the scan's spec and
    the first Candidate in rank order that planned it. The answer is read
    from the plan that now stands, never from the sibling `answer.json`.
    `sets` and `poses` are a render's one read of them, so a caller that
    already has them passes them and reads nothing twice. Identities are
    worked out on the first record that asks for one, not for every scan."""
    from .explore_records import read_set
    scans = getattr(plan, "scans", None) or []
    rows = {scan_folder_name(scan): scan for scan in scans}
    kept_ranks = {candidate["rank"] for candidate in kept_candidates}
    ordered = sorted((candidate for candidate
                      in getattr(document, "candidates", []) or []
                      if candidate["rank"] in kept_ranks),
                     key=lambda candidate: candidate["rank"])
    tree = Path(tree)
    memo: dict = {}
    cache: dict = {}

    def resolve(name: str, answer) -> ScanIdentity:
        if name in memo:
            return memo[name]
        scan = rows.get(name)
        if scan is None:
            found = ScanIdentity(answer=answer, name=name)
        else:
            nonlocal sets, poses
            if sets is None:
                sets = {}
                for candidate in getattr(document, "candidates", []) or []:
                    try:
                        setdoc = read_set(
                            tree / f"c{candidate['rank']}" / "set.json")
                    except (OSError, bondset.SetFileError):
                        continue
                    if setdoc.changes == candidate.get("changes"):
                        setdoc = next(
                            (other for other in sets.values()
                             if other.changes == setdoc.changes), setdoc)
                        sets[candidate["rank"]] = setdoc
            if poses is None:
                source = ((getattr(plan, "pool", None) or {}).get("source")) \
                    or "dock"
                poses = {pose.index: pose
                         for pose in source_poses(tree, source)}
            first = scan.get("answer")
            for candidate in ordered:
                if scan_shared_with(tree, scan, candidate, sets=sets,
                                     poses=poses, cache=cache):
                    first = candidate["rank"]
                    break
            kind, pose, bonds, held, scanned = _scan_spec(scan)
            found = ScanIdentity(answer=first, name=name, pose=pose,
                                 bonds=bonds, held=held, scanned=scanned)
        memo[name] = found
        return found

    return resolve


def kept_sets(document: Candidates | dict | None, ceiling: float | None,  # noqa: PLR0913
              allow_open_shell: bool,
              reference: Reference | dict | None = None, *,
              plan: Plan | dict | None = None,
              tree: Path | str | None = None, sets: dict | None = None,
              poses: dict | None = None,
              by_screen: bool = False) -> Kept:
    """The kept set of the plan that now stands, for a derived record's
    reader: the signatures and ranks of the Candidates `chosen` keeps, and
    the scans the plan lists. `by_screen` says the document's one Candidate
    is kept by the screen alone (a mapped document), so `chosen` decides
    even with no ceiling."""
    if ceiling is None and not by_screen:
        # No ceiling has dropped anything: the folder's own document is the
        # plan that stands, and every Candidate in it is kept.
        kept = list(getattr(document, "candidates", []) or [])
    elif document is None:  # no document keeps nothing
        kept = []
    else:
        kept = chosen(document, ceiling, allow_open_shell, reference)
    known = list(getattr(document, "candidates", []) or [])
    scans = (_scan_resolver(tree, document, plan, kept, sets=sets,
                            poses=poses)
             if plan is not None and tree is not None else None)
    return Kept({set_signature(candidate.get("changes")) for candidate in kept},
                {candidate["rank"] for candidate in kept},
                {set_signature(candidate.get("changes")) for candidate in known},
                {candidate["rank"] for candidate in known},
                scans=scans)


def every_kept(document: Candidates | dict | None,
               plan: Plan | dict | None = None,
               tree: Path | str | None = None, *,
               sets: dict | None = None,
               poses: dict | None = None) -> Kept:
    """The kept set that holds every Candidate the document names, and every
    scan the standing plan lists. The callers whose output the base branch
    showed unfiltered -- the route status, the funnel, the route table and
    `explore.md`, the route's merge and the saddles the route returns --
    pass this, so their output does not change; a reader that shows only the
    Candidates a new ceiling keeps uses `kept_sets` instead."""
    return kept_sets(document, None, True, plan=plan, tree=tree,
                     sets=sets, poses=poses)


class _Unread:
    """A plan the caller has not read, distinct from a folder holding none."""


_UNREAD = _Unread()


def kept_for(tree: Path | str, document: Candidates | dict | None = None,  # noqa: PLR0913
             plan: Plan | dict | _Unread | None = _UNREAD, *,
             strict: bool = False,
             sets: dict | None = None, poses: dict | None = None):
    """The kept set the folder's standing plan keeps, for a derived record's
    reader. A folder that holds no readable Candidates document keeps
    nothing. A caller that already read the document and plan passes them,
    so neither is read twice."""
    if document is None:
        try:
            document = read_candidates(Path(tree) / "candidates.json")
        except candidates.CandidatesFileError:
            return kept_sets({}, None, True)
    document = as_candidates(document)
    if isinstance(plan, _Unread):
        plan = read_plan(tree, strict=strict)
    return kept_sets(document, document.ceiling, bool(document.open_shell),
                     read_reference(tree, strict=strict), plan=plan, tree=tree,
                     sets=sets, poses=poses, by_screen=one_consent(document))


def all_kept_for(tree: Path | str):
    """Every Candidate the folder's document names, and every scan its plan
    lists: the set a caller passes when the base branch's output showed the
    route's records unfiltered."""
    try:
        document = read_candidates(Path(tree) / "candidates.json")
    except candidates.CandidatesFileError:
        return every_kept(None)
    return every_kept(document, read_plan(tree), tree)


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
    if source not in ("dock", "conf", "crest/A", "supplied"):
        return {"source": source}
    directory = Path(tree) / "pool" / name if name else Path(tree) / "pool"
    if poses is None:
        poses = (supplied_pool(directory) if name
                 else source_poses(tree, source))
    lowest = min((pose.energy_eh for pose in poses), default=None)
    record = {"source": source, "members": len(poses), "lowest_eh": lowest}
    if source == "supplied":
        provenance = read_provenance(directory)
        record["from"] = provenance.source if provenance is not None else None
        record["runtype"] = provenance.runtype if provenance is not None else None
        record["verified"] = (provenance.identity == "read"
                              if provenance is not None else False)
    return record
