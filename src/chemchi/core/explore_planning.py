"""The exploration's planning: which Candidates are kept, the
pools a Candidate's starts come from, the scans to run, the Bond-change set
signature and the Nested bound.
"""
from __future__ import annotations

import math
from pathlib import Path

from . import bondset, candidates, chain, pool
from .bondset import BondSet, as_set
from .candidates import Candidates, as_candidates
from .explore_kept import candidate_reaction_energy
from .explore_pools import dock_pool
from .explore_records import Reference, as_reference, read_set
from . import graph as cgr

from . import explore_shared as shared
from .explore_shared import ExploreError, NESTED_HOLDS, PROTON_HOLDS, scan_target
from .geometry import bonds



# --------------------------------------------------------------------------
# The Candidates document's choices
# --------------------------------------------------------------------------





def mark(document: Candidates | dict, ceiling: float,
         reference: Reference | dict | None = None) -> None:
    """Record a ceiling given in kJ/mol, and each screened Candidate's place
    against it. A Candidate above it stays in the document, marked, never
    deleted; with `reference.json` present the verdict is taken against it."""
    document = as_candidates(document)
    reference = as_reference(reference)
    document.ceiling = ceiling
    for candidate in document.candidates:
        result = candidate["screen"]
        energy = candidate_reaction_energy(document, candidate, reference)
        if result is None or energy is None:
            continue
        result["above_ceiling"] = energy > ceiling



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

def docking_name(document: Candidates | dict, candidate: dict) -> str:
    """The one docking job of a Reaction folder: every Candidate's starts come
    from its Start pool, so no pair names it."""
    return "dock"

def run_for(document: Candidates | dict, candidate: dict) -> dict:
    """One Candidate's run as the chain reads it: the partners' SMILES, the
    run's solvent, the Start pool's one docking and the Candidate's rank."""
    document = as_candidates(document)
    return {
        "smiles": [partner.get("smiles") or "" for partner in document.partners],
        "solvent": document.solvent,
        "given": None,
        "product": None,
        "mapped": None,
        # The chain writes one unbiased docking and reads its poses as the
        # Candidate's shortlisted starts.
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

def plan_for(arm: chain.ArmLike, tree: Path | str,  # noqa: PLR0913
             document: Candidates | dict, candidate: dict, cores: int,
             dock: str | None = None) -> chain.Plan:
    """One Candidate's plan: its set, its run and the docking it shares. A
    Start pool's plan follows the Candidate's shortlisted pose numbers."""
    view = chain.View(chain.Reader(arm, tree))
    plan = chain.Plan(run_for(document, candidate), entry_for(document, candidate),
                      drafts_for(arm, tree, document), view, cores,
                      timeout=lambda name: str(shared.STEP_TIMEOUT_S),
                      dock=dock or docking_name(document, candidate),
                      set_path=f"c{candidate['rank']}/set.json",
                      jobs=partner_jobs(document))
    plan.set_numbers(shortlist_numbers(plan))
    return plan



# The pool's poses are read once per process and folder: every Candidate
# scores its shortlist from the same poses, and a read costs one `geom` per
# pose.
_POOL_CACHE: dict = {}

def _pool_key(plan) -> tuple:
    base = Path(plan.view.tree) / plan.dock
    stamps = []
    names = [*(base.glob("job.docker*.xyz")),
             *(base.glob("a*-b*/final_structures.xyz")),
             *(base.glob("a*-b*/job.out")),
             base / "final_structures.xyz", base / "job.out"]
    for path in sorted(names):
        try:
            stat = path.stat()
        except OSError:
            continue
        stamps.append((str(path), stat.st_mtime_ns, stat.st_size))
    return (str(base), tuple(stamps))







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

def pool_poses(plan: chain.Plan) -> list:
    """Every pose of the docking folder's Start pool, numbered and read as
    the path reads them: `(point, atoms, Eopt)` per pose, the lowest energy
    first. A folder with no finished docking job holds no pose."""
    if plan.view is None or not plan.dock:
        return []
    key = _pool_key(plan)
    if key in _POOL_CACHE:
        return _POOL_CACHE[key]
    base = Path(plan.view.tree) / plan.dock
    if any(base.glob("a*-b*/final_structures.xyz")) \
            or (base / "final_structures.xyz").is_file():
        poses = dock_pool(base)
        _POOL_CACHE[key] = poses
        return poses
    poses = []
    for row in plan.view.scan(plan.dock):
        point = row.get("point")
        energy = row.get("energy_eh")
        if point is None or energy is None:
            continue
        document = plan.view.reader.geom(plan.dock, point=point) or {}
        atoms = tuple(tuple(atom) for atom in document.get("atoms") or [])
        if atoms:
            poses.append(pool.Pose(int(point), atoms, float(energy)))
    _POOL_CACHE[key] = poses
    return poses

def _scan_key(scan: dict) -> tuple:
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    held = round(float(scan.get("held_separation") or 0.0), 6)
    return (scan["kind"], scan["pose"], bonds, held)

def _is_hydrogen(element: str) -> bool:
    return element == "H"

def heavy_changes(changes: list, atoms: list) -> list:
    """The changed bonds with a heavy atom at each end."""
    return [change for change in changes
            if not any(_is_hydrogen(atoms[atom][0])
                       for atom in change["bond"])]

def _proton_transfers(changes: list, atoms) -> list:
    """Each transferring hydrogen in a resolved set: `(h, donor, acceptor)`
    for a broken bond to H and a formed bond from the same H. A Candidate
    with no such pair moves no proton."""
    donors: dict = {}
    acceptors: dict = {}
    for change in changes:
        first, second = change["bond"]
        for h, other in ((first, second), (second, first)):
            if not _is_hydrogen(atoms[h][0]):
                continue
            table = donors if change["kind"] == cgr.BROKEN else acceptors
            table.setdefault(h, []).append(other)
    found = []
    for h in sorted(donors):
        if h not in acceptors:
            continue
        found.append((h, sorted(donors[h])[0], sorted(acceptors[h])[0]))
    return found

def _held_heavy_bond(changes: list, atoms, h: int, donor: int,
                     acceptor: int):
    """The heavy bond a proton scan holds: the forming heavy bond sharing a
    heavy atom with the H's donor or acceptor, the largest pose-to-target
    change on a tie; a set with no such forming bond holds the changed heavy
    bond with the largest change."""
    heavy = heavy_changes(changes, atoms)
    if not heavy:
        return None

    def change_size(change: dict) -> float:
        first, second = change["bond"]
        begin = math.dist(atoms[first][1:], atoms[second][1:])
        target = scan_target([atom[0] for atom in atoms], change)
        return abs(begin - target)

    forming = [change for change in heavy if change["kind"] == cgr.FORMED]
    sharing = [change for change in forming
               if donor in change["bond"] or acceptor in change["bond"]]
    chosen = sharing or heavy
    best = max(chosen, key=lambda change: (change_size(change),
                                           tuple(sorted(change["bond"]))))
    return sorted(best["bond"])

def _proton_scans(changes: list, atoms, pose, rank: int, candidate: dict):
    """The Proton-transfer scans one pose plans: one per transferring H and
    held separation, each holding a heavy bond near its TS separation while
    the proton moves from donor to acceptor."""
    scans = []
    for h, donor, acceptor in _proton_transfers(changes, atoms):
        held = _held_heavy_bond(changes, atoms, h, donor, acceptor)
        if held is None:
            continue
        covalent = bondset.covalent_sum(atoms[held[0]][0], atoms[held[1]][0])
        for extra in PROTON_HOLDS:
            scan = {"kind": "proton-transfer", "pose": pose.index,
                    "bonds": sorted([held, sorted([h, acceptor])]),
                    "held": held, "proton": sorted([h, acceptor]),
                    "held_separation": round(covalent + extra, 6),
                    "answer": rank, "atoms": sorted({atom for change in changes
                                                     for atom in change["bond"]}),
                    "changes": changes, "set": candidate["changes"]}
            scans.append(scan)
    return scans

def set_heavy_changes(setdoc: BondSet | dict) -> list:
    """A set's changed bonds with a heavy atom at each end."""
    setdoc = as_set(setdoc)
    return [change for change in setdoc.changes
            if all(not _is_hydrogen(bondset.element(setdoc, atom))
                   for atom in change["atoms"])]

def nested_bound(document: Candidates | dict, sets: dict, poses: list,
                 starts: int) -> int:
    """The Nested fallback's worst case: three holds for every shortlisted
    pose of a Candidate with at least two changed heavy-atom bonds."""
    document = as_candidates(document)
    count = 0
    for candidate in document.candidates:
        setdoc = sets.get(candidate["rank"])
        if setdoc is None:
            continue
        if len(set_heavy_changes(setdoc)) < 2:
            continue
        count += len(pool.shortlist(setdoc, poses, starts))
    return NESTED_HOLDS * count

def plan_scans(document: Candidates | dict, sets: dict, poses: list,  # noqa: C901, PLR0912, PLR0913
               starts: int, charged_concerted: bool = False,
               tree: Path | str | None = None) -> tuple[list, list]:
    """The scans a run plans, and the Candidates skipped by the charge rule.

    Every kept Candidate's shortlisted pose is mapped onto its set. A
    one-bond scan is planned for each changed bond, except a breaking bond to
    hydrogen. A proton-transfer Candidate -- one whose step breaks a bond to
    H and forms one from the same H while a heavy bond changes -- gets
    Proton-transfer scans in place of its Concerted scan; every other
    charge-free Candidate gets the Concerted scan over all its changed bonds.
    A pose and bond (or pose and bond list) is one scan, whichever Candidates
    share it, and it answers to the first in rank order that planned it. Its
    `bonds` are the scanned bonds; its `atoms` and `changes` are that
    Candidate's whole resolved set, so the TS-active OptTS and the gate read
    one Candidate's set."""
    document = as_candidates(document)
    sets = {rank: as_set(setdoc) for rank, setdoc in sets.items()}
    scans, seen, skipped = [], set(), []
    for candidate in document.candidates:
        rank = candidate["rank"]
        setdoc = sets.get(rank)
        if setdoc is None:
            continue
        shortlist = pool.shortlist(setdoc, poses, starts)
        if not shortlist:
            continue
        free = candidates.charge_free(document, candidate, tree)
        for pose in shortlist:
            found = pool.resolve(setdoc, pose.atoms)
            if found is None:
                continue
            pairs = [tuple(sorted(pair)) for pair in found.changes]
            changes = [{"bond": list(pair), "kind": change["kind"]}
                       for pair, change in zip(pairs, setdoc.changes)]
            atoms = sorted({atom for pair in pairs for atom in pair})
            for change in changes:
                first, second = change["bond"]
                if change["kind"] == cgr.BROKEN and "H" in (
                        pose.atoms[first][0], pose.atoms[second][0]):
                    continue
                scan = {"kind": "one-bond", "pose": pose.index,
                        "bonds": [change["bond"]], "answer": rank,
                        "atoms": atoms, "changes": changes,
                        "set": candidate["changes"]}
                key = _scan_key(scan)
                if key in seen:
                    continue
                seen.add(key)
                scans.append(scan)
            protons = _proton_scans(changes, pose.atoms, pose, rank, candidate)
            if protons:
                # A proton-moving Candidate's linear Concerted path is the
                # asynchronous one the Proton-transfer scans exist to
                # replace. A proton transfer is allowed for a charged
                # Candidate, so the charge-free rule does not gate it.
                for scan in protons:
                    key = _scan_key(scan)
                    if key in seen:
                        continue
                    seen.add(key)
                    scans.append(scan)
                continue
            if not free and not charged_concerted:
                if rank not in skipped:
                    skipped.append(rank)
                continue
            scan = {"kind": "concerted", "pose": pose.index,
                    "bonds": [list(pair) for pair in sorted(pairs)],
                    "answer": rank, "atoms": atoms, "changes": changes,
                    "set": candidate["changes"]}
            key = _scan_key(scan)
            if key in seen:
                continue
            seen.add(key)
            scans.append(scan)
    return scans, skipped

def merged_scans(old: list, new: list) -> tuple[list, int]:
    """The re-planned scans: `old`'s that the new plan still wants, kept as
    they are, then the `new` ones it does not hold; and how many of `new` are
    new. A planned scan the new plan does not want leaves it, finished or
    not, so a smaller region or fewer --starts plans less.
    What a dropped scan already found stays in its own `saddle.json`."""
    wanted = {_scan_key(scan) for scan in new}
    held = {_scan_key(scan) for scan in old}
    kept = [scan for scan in old if _scan_key(scan) in wanted]
    fresh = [scan for scan in new if _scan_key(scan) not in held]
    return [*kept, *fresh], len(fresh)


def shortlist_numbers(plan: chain.Plan | None,
                      count: int | None = None) -> list:
    """A Candidate's shortlisted pose numbers: the closest distinct poses of
    the Start pool, the shortlist grown to the run's `starts` when that is
    above three."""
    if plan is None or plan.tree is None:
        return []
    try:
        document = read_set(plan.tree / plan.set_path)
    except (OSError, bondset.SetFileError):
        return []
    poses = pool_poses(plan)
    if not poses:
        return []
    wanted = count if count is not None else int(
        plan.run.get("starts") or 2)
    return [pose.index for pose in pool.shortlist(document, poses, wanted)]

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


