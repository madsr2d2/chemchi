"""The exploration's planning: which Candidates are kept, the
pools a Candidate's starts come from, the scans to run, the Bond-change set
signature and the Nested bound.
"""
from __future__ import annotations

import math
from pathlib import Path

from . import chain, pool
from .bondset import as_set
from .candidates import Candidates, as_candidates
from .explore_records import read_set

from . import explore_shared as shared
from .explore_shared import ExploreError
from .geometry import bonds



# --------------------------------------------------------------------------
# The Candidates document's choices
# --------------------------------------------------------------------------





# --------------------------------------------------------------------------
# The Candidates document as the chain reads it
# --------------------------------------------------------------------------
def partner_offsets(document: Candidates | dict) -> dict:
    document = as_candidates(document)
    offsets, offset = {}, 0
    for partner in document.partners:
        offsets[partner["label"]] = offset
        offset += len(partner["elements"])
    return offsets

def entry_for(document: Candidates | dict, candidate: dict) -> dict:
    """One Candidate's set as the chain's `entry`: the partners' atoms in one
    numbering, and their kept bonds."""
    document = as_candidates(document)
    offsets = partner_offsets(document)
    atoms, bonds = [], []
    for position, partner in enumerate(document.partners):
        for index, element in enumerate(partner["elements"]):
            atoms.append({"map": offsets[partner["label"]] + index + 1,
                          "element": element, "partner": position})
        for first, second in partner["bonds"]:
            bonds.append({"atoms": [offsets[partner["label"]] + first + 1,
                                    offsets[partner["label"]] + second + 1],
                          "state": "kept"})
    return {"id": f"c{candidate['rank']}", "atoms": atoms, "bonds": bonds,
            "smiles": [partner.get("smiles") or "" for partner in document.partners],
            "multiplicity": 1, "charge": 0, "forming_bonds": [], "pair_key": "",
            "scope": "in", "mapped": None}

def run_for(document: Candidates | dict, candidate: dict) -> dict:
    """One Candidate's run as the chain reads it: the partners' SMILES, the
    run's solvent and the Candidate's rank."""
    document = as_candidates(document)
    return {
        "smiles": [partner.get("smiles") or "" for partner in document.partners],
        "solvent": document.solvent,
        "given": None,
        "product": None,
        "mapped": None,
        # The Candidate's start count.
        "starts": document.starts or 1,
        "rank": candidate["rank"],
    }

def partner_jobs(document: Candidates | dict) -> dict:
    """Each partner's job as the document names it, defaulting to the names
    the chain's own plan uses for the benchmark arm's trees."""
    document = as_candidates(document)
    return {name: partner.get("job") or f"partners/{name}"
            for name, partner in zip(("A", "B"), document.partners)}

def drafts_for(arm: chain.ArmLike, tree: Path | str,
               document: Candidates | dict) -> dict:
    """The partner drafts the chain's docking and mapping read, taken from
    the jobs the Reaction folder already holds: A and B for two partners, A
    alone for one molecule."""
    document = as_candidates(document)
    reader = chain.Reader(arm, tree)
    jobs = partner_jobs(document)
    found = {}
    for name, partner in zip(("A", "B"), document.partners):
        job = jobs[name]
        shown = reader.geom(job) or {}
        atoms = [(atom[0], atom[1], atom[2], atom[3])
                 for atom in shown.get("atoms") or []]
        if not atoms:
            raise ExploreError(f"{job}: the partner's geometry cannot be read")
        data = (reader.input(job) or {}).get("input") or {}
        reactivity = reader.reactivity(job) or {}
        rigid = bool((reactivity.get("flexibility") or {}).get("rigid", True))
        found[name] = chain.Draft(name, partner.get("smiles") or "",
                                  data.get("charge"), data.get("mult"), atoms,
                                  bonds(atoms), rigid)
    return found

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

# The gridless starts and the notes a plan's text names one by one; the rest
# are counted, and `--json` lists them all.
PLAN_TAIL_SHOWN = 5


def plan_tail_lines(no_grid: list[str], notes: list[str]) -> list[str]:
    """The end of a plan's text: one line naming the starts that got no grid,
    and one line per note, each at most `PLAN_TAIL_SHOWN` named and the rest
    counted, so the plan stays a few lines however many Candidates it holds."""
    lines = []
    if no_grid:
        more = len(no_grid) - PLAN_TAIL_SHOWN
        lines.append("no grid: " + ", ".join(no_grid[:PLAN_TAIL_SHOWN])
                     + (f" and {more} more" if more > 0 else ""))
    lines += [f"note: {note}" for note in notes[:PLAN_TAIL_SHOWN]]
    if len(notes) > PLAN_TAIL_SHOWN:
        lines.append(f"note: {len(notes) - PLAN_TAIL_SHOWN} more in --json's notes")
    return lines


def _grid_key(grid: dict) -> tuple:
    # The name carries the Candidate's set signature: two Candidates with the
    # same start and Drivers own two grids.
    return (grid["start"], grid.get("name"),
            tuple((tuple(axis["atoms"]), round(float(axis["end"]), 6))
                  for axis in grid["axes"]),
            tuple(tuple(pair) for pair in grid["drivers"]))


def _grid_row(start: str, candidate: dict, pairs: list, kinds: list,
              geometry: tuple) -> dict | None:
    """One Candidate's grid from one start: the set's changes as atom pairs in
    the start's own numbering, classified into Drivers and Consequences. None
    when the set has no Driver."""
    from . import explore_grid

    changes = [{"bond": list(pair), "kind": kind}
               for pair, kind in zip(pairs, kinds, strict=True)]
    classes = explore_grid.classify(changes, list(geometry))
    drivers = classes["drivers"]
    if not drivers:
        return None
    axes = explore_grid.axes_for(drivers)
    return {
        "name": explore_grid.grid_name(
            start, shared.set_signature(candidate["changes"]), drivers),
        "start": start,
        "answer": candidate["rank"],
        "drivers": [list(driver["bond"]) for driver in drivers],
        "axes": axes,
        "atoms": sorted({atom for pair in pairs for atom in pair}),
        "changes": changes,
        "consequences": [
            {"bond": list(change["bond"]), "kind": change["kind"]}
            for change in classes["consequences"]],
        "set": candidate["changes"],
    }


def plan_grids(document: Candidates | dict, sets: dict, poses: list,
               starts: int, tree: Path | str | None = None) -> tuple[list, list]:
    """A one-molecule plan's Coordinate grids, and the (rank, start) pairs
    whose coordinate is degenerate in both axes.

    Every kept Candidate's shortlisted pool members are its starts, a start
    named `p<member>`. The changed bonds are classified into Drivers and
    Consequences, and a grid is one Candidate's, from one start and its
    ordered Driver list: two Candidates that share a member each have their
    own grid. The `atoms` and `changes` are the Candidate's whole resolved
    set, so the TS-active OptTS and the gate read one Candidate's set."""
    document = as_candidates(document)
    sets = {rank: as_set(setdoc) for rank, setdoc in sets.items()}
    grids, no_grid = [], []
    for candidate in document.candidates:
        rank = candidate["rank"]
        setdoc = sets.get(rank)
        if setdoc is None:
            continue
        for pose in pool.shortlist(setdoc, poses, starts):
            found = pool.resolve(setdoc, pose.atoms)
            if found is None:
                continue
            pairs = [tuple(sorted(pair)) for pair in found.changes]
            start = pose_start(pose.index)
            grid = _grid_row(start, candidate, pairs,
                             [change["kind"] for change in setdoc.changes],
                             pose.atoms)
            if grid is None:
                continue
            if all(axis["points"] == 1 for axis in grid["axes"]):
                no_grid.append((rank, start))
                continue
            grids.append(grid)
    return grids, no_grid


def pose_start(index: int) -> str:
    """The name a one-molecule pool member's grid refers to it by."""
    return f"p{index}"


def plan_start_grids(document: Candidates | dict,
                     built: list) -> tuple[list, list]:
    """A two-partner plan's Coordinate grids, one for each Aligned EC, and
    the (rank, start) pairs whose coordinate is degenerate in both axes. A
    start belongs to one Candidate, so its grid is that Candidate's and is
    shared with no other."""
    document = as_candidates(document)
    by_rank = {candidate["rank"]: candidate for candidate in document.candidates}
    grids, no_grid = [], []
    for start in built:
        candidate = by_rank[start.answer]
        grid = _grid_row(start.name, candidate, start.pairs,
                         [change["kind"] for change in candidate["changes"]],
                         start.atoms)
        if grid is None:
            continue
        if all(axis["points"] == 1 for axis in grid["axes"]):
            no_grid.append((start.answer, start.name))
            continue
        grids.append(grid)
    return grids, no_grid


def worst_case_points(grids: list) -> int:
    """Every grid computed in full: the product of each grid's axis points."""
    return sum(
        math.prod(axis["points"] for axis in grid["axes"])
        for grid in grids)


def replanned_grids(old: list, new: list) -> tuple[list, int]:
    """The re-planned grids: `old`'s that the new plan still wants, kept as
    they are, then the `new` ones it does not hold; and how many of `new` are
    new. A planned grid the new plan does not want leaves it, finished or
    not. What a dropped grid already found stays in its own `saddle.json`."""
    wanted = {_grid_key(grid) for grid in new}
    held = {_grid_key(grid) for grid in old}
    kept = [grid for grid in old if _grid_key(grid) in wanted]
    fresh = [grid for grid in new if _grid_key(grid) not in held]
    return [*kept, *fresh], len(fresh)


def refuse_unknown_sets(tree: Path | str) -> None:
    """Refuse a `c<rank>/set.json` or `c<rank>/ec-<G>/set.json` this chemchi
    does not read, naming its schema. The chain's raw reads and the
    shortlist's read an unknown schema as `None`, which a tier would report
    as `not pushed`; a folder written by another schema is refused before a
    tier reads it."""
    tree = Path(tree)
    paths = [*sorted(tree.glob("c*/set.json")),
             *sorted(tree.glob("c*/ec-*/set.json"))]
    for path in paths:
        read_set(path)


