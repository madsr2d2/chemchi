"""The exploration's planning: which Candidates are kept, the
pools a Candidate's starts come from, the scans to run, the Bond-change set
signature and the Nested bound.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from . import bondset, candidates, chain, paths, pool
from .explore_records import as_candidates, as_reference, as_set, read_set
from . import graph as cgr
from .geometry import read_xyz, read_xyz_frames
from .units import EH_TO_KJ_PER_MOL

from . import explore_shared as shared
from .explore_shared import ExploreError, NESTED_HOLDS, PROTON_HOLDS, _scan_target



# --------------------------------------------------------------------------
# The Candidates document's choices
# --------------------------------------------------------------------------
def partner_energy_kj(document: dict) -> float | None:
    """The screen's summed partner energy in kJ/mol, or None until it saved
    every partner's."""
    document = as_candidates(document)
    values = [partner.get("energy_kj") for partner in document.partners]
    if not values or any(value is None for value in values):
        return None
    return sum(values)

def candidate_reaction_energy(document: dict, candidate: dict,
                              reference: dict | None = None) -> float | None:
    """A Candidate's reaction energy in kJ/mol: its products' summed energy
    less the partners' -- the screen's own sum until `reference.json` exists,
    the reference's from then on. None when the screen
    saved no product energy or there is no base to take it from."""
    document = as_candidates(document)
    reference = as_reference(reference)
    product = (candidate.get("screen") or {}).get("product_energy_kj")
    if product is None:
        return None
    base = (reference.energy_eh * EH_TO_KJ_PER_MOL if reference is not None
            else partner_energy_kj(document))
    return None if base is None else product - base

def kept(document: dict, ceiling: float | None, allow_open_shell: bool,
         reference: dict | None = None) -> list:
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

def one_consent(document: dict) -> bool:
    """Whether a given mapped reaction made this document. Its one Candidate
    has no Energy ceiling and no top-K: the screen alone decides whether it
    runs."""
    return candidates.is_mapped(as_candidates(document))

def chosen(document: dict, ceiling: float | None, allow_open_shell: bool,
           reference: dict | None = None) -> list:
    """The Candidates a tier runs: a mapped document's one Candidate, kept by
    the screen alone, or the Candidates a ceiling keeps."""
    return kept(document, None if one_consent(document) else ceiling,
                allow_open_shell, reference)

def mark(document: dict, ceiling: float, reference: dict | None = None) -> None:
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
def _partner_offsets(document: dict) -> dict:
    document = as_candidates(document)
    offsets, offset = {}, 0
    for partner in document.partners:
        offsets[partner["label"]] = offset
        offset += len(partner["elements"])
    return offsets

def entry_for(document: dict, candidate: dict) -> dict:
    """One Candidate's set as the chain's `entry`: the partners' atoms in one
    numbering, and their kept bonds."""
    document = as_candidates(document)
    offsets = _partner_offsets(document)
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

def docking_name(document: dict, candidate: dict) -> str:
    """The one docking job of a Reaction folder: every Candidate's starts come
    from its Start pool, so no pair names it."""
    return "dock"

def run_for(document: dict, candidate: dict) -> dict:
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

def partner_jobs(document: dict) -> dict:
    """Each partner's job as the document names it, defaulting to the names
    the chain's own plan uses for the benchmark arm's trees."""
    document = as_candidates(document)
    return {name: partner.get("job") or f"partners/{name}"
            for name, partner in zip(("A", "B"), document.partners)}

def drafts_for(arm, tree, document: dict) -> dict:
    """The partner drafts the chain's docking and mapping read, taken from
    the jobs the Reaction folder already holds: A and B for two partners, A
    alone for one molecule."""
    document = as_candidates(document)
    reader = chain.Reader(arm, tree)
    jobs = partner_jobs(document)
    found = {}
    for name, partner in zip(("A", "B"), document.partners):
        job = jobs[name]
        shown = reader.json("geom", job, "--json") or {}
        atoms = [(atom[0], atom[1], atom[2], atom[3])
                 for atom in shown.get("atoms") or []]
        if not atoms:
            raise ExploreError(f"{job}: the partner's geometry cannot be read")
        data = (reader.json("input", job, "--json") or {}).get("input") or {}
        sites = reader.json("sites", job, "--no-fukui", "--json") or {}
        rigid = bool((sites.get("flexibility") or {}).get("rigid", True))
        found[name] = chain.Draft(name, partner.get("smiles") or "",
                                  data.get("charge"), data.get("mult"), atoms,
                                  chain.bond_pairs(atoms), rigid)
    return found

def plan_for(arm, tree, document: dict, candidate: dict, cores: int,  # noqa: PLR0913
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
             *(base.glob("g*/final_structures.xyz")),
             *(base.glob("g*/job.out")),
             base / "final_structures.xyz", base / "job.out"]
    for path in sorted(names):
        try:
            stat = path.stat()
        except OSError:
            continue
        stamps.append((str(path), stat.st_mtime_ns, stat.st_size))
    return (str(base), tuple(stamps))

def dock_pool(directory, pin: bool = True) -> list:
    """The Start pool an xTB docking folder holds: one `Pose` per final
    structure of every finished `g<N>` guest and `h<N>` host job, at its
    pinned number, so `guest N · structure M` and `host N · structure M`
    name each. A job that has not finished, or failed, holds no pose.

    With `pin`, a pose's number is recorded in `dock/pool.json` the first
    time the docking is read: a conformer that finishes later takes the next
    numbers, and a rerun never changes the pose an existing start refers to.
    A read passes `pin=False`, so only `--plan` pins."""
    found = paths.pinned_dock_poses(directory, pin=pin)
    return [pool.Pose(point, atoms, energy, guest=number,
                      structure=structure, side=side)
            for point, side, number, structure, energy, atoms, _source in found]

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

def conf_pool(directory) -> list:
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

def crest_pool(directory) -> list:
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

def supplied_pool(directory) -> list:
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

def source_poses(tree, source: str) -> list:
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

def _pool_energy(lowest) -> str:
    return (f"lowest {lowest:.5f} Eh"
            if isinstance(lowest, (int, float)) else "lowest — Eh")

def pool_line(record: dict) -> str:
    """The one pool line a one-molecule plan and status print: a rigid
    molecule's `conf` ensemble, a flexible molecule's CREST reuse line, or the
    supplied search a supplied pool was copied from, which never claims to be
    this plan's own search."""
    source = record.get("source")
    if source == "conf":
        members = record.get("members")
        count = f"{members} members" if members is not None else "— members"
        return f"pool: conf · {count} · {_pool_energy(record.get('lowest_eh'))}"
    if source == "supplied":
        members = record.get("members")
        count = (f"{members} conformers" if members is not None
                 else "— conformers")
        origin = record.get("from")
        name = Path(str(origin)).name if origin else "—"
        runtype = record.get("runtype")
        return (f"pool: supplied · {count} · "
                f"{_pool_energy(record.get('lowest_eh'))} · from {name} "
                f"({runtype or 'identity unreadable'}, not this plan's search)")
    return "pool: " + str(source)

def pool_poses(plan) -> list:
    """Every pose of the docking folder's Start pool, numbered and read as
    the path reads them: `(point, atoms, Eopt)` per pose, the lowest energy
    first. A folder with no finished docking job holds no pose."""
    if plan.view is None or not plan.dock:
        return []
    key = _pool_key(plan)
    if key in _POOL_CACHE:
        return _POOL_CACHE[key]
    base = Path(plan.view.tree) / plan.dock
    if any(base.glob("g*/final_structures.xyz")) \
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
        document = plan.view.reader.json("geom", plan.dock, "--point",
                                         str(point), "--json") or {}
        atoms = tuple(tuple(atom) for atom in document.get("atoms") or [])
        if atoms:
            poses.append(pool.Pose(int(point), atoms, float(energy)))
    _POOL_CACHE[key] = poses
    return poses

def _scan_key(scan: dict) -> tuple:
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    held = round(float(scan.get("held_separation") or 0.0), 6)
    return (scan["kind"], scan["pose"], bonds, held)

def _set_signature(changes) -> str:
    """A Candidate's changes as one stable string, for a Nested folder's
    identity: a Nested attempt answers to one Candidate, so two Candidates
    with the same changed heavy bonds but different H bonds must not collide."""
    return json.dumps(
        sorted(changes or [], key=lambda change: json.dumps(change,
                                                            sort_keys=True)),
        sort_keys=True, separators=(",", ":"))

def _is_hydrogen(element: str) -> bool:
    return element == "H"

def _heavy_changes(changes: list, atoms) -> list:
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
    heavy = _heavy_changes(changes, atoms)
    if not heavy:
        return None

    def change_size(change: dict) -> float:
        first, second = change["bond"]
        begin = math.dist(atoms[first][1:], atoms[second][1:])
        target = _scan_target([atom[0] for atom in atoms], change)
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

def _set_heavy_changes(setdoc: dict) -> list:
    """A set's changed bonds with a heavy atom at each end."""
    setdoc = as_set(setdoc)
    return [change for change in setdoc.changes
            if all(not _is_hydrogen(bondset.element(setdoc, atom))
                   for atom in change["atoms"])]

def nested_bound(document: dict, sets: dict, poses: list, starts: int) -> int:
    """The Nested fallback's worst case: three holds for every shortlisted
    pose of a Candidate with at least two changed heavy-atom bonds."""
    document = as_candidates(document)
    count = 0
    for candidate in document.candidates:
        setdoc = sets.get(candidate["rank"])
        if setdoc is None:
            continue
        if len(_set_heavy_changes(setdoc)) < 2:
            continue
        count += len(pool.shortlist(setdoc, poses, starts))
    return NESTED_HOLDS * count

def plan_scans(document: dict, sets: dict, poses: list, starts: int,  # noqa: C901, PLR0912, PLR0913
               charged_concerted: bool = False, tree=None) -> tuple[list, list]:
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

def scan_folder_name(scan: dict) -> str:
    """A scan's folder, named by its pose and atoms, never by a rank: a
    one-bond scan `p<pose>-<i>-<j>` (0-based, lower first), a concerted one
    `p<pose>-all-<first 8 hex of the sha1 of the sorted bond list>`, a
    proton-transfer one `p<pose>-proton-<digest>` and a nested one
    `p<pose>-nested-<digest>`, the digest over the full spec."""
    if scan["kind"] == "one-bond":
        first, second = sorted(scan["bonds"][0])
        return f"p{scan['pose']}-{first}-{second}"
    if scan["kind"] in ("proton-transfer", "nested"):
        scanned = scan.get("proton") if scan["kind"] == "proton-transfer" \
            else scan.get("scanned")
        spec = (scan["pose"], tuple(sorted(scan["held"])),
                tuple(sorted(scanned or ())),
                round(float(scan.get("held_separation") or 0.0), 6))
        if scan["kind"] == "nested":
            spec += (_set_signature(scan.get("set")),)
        digest = hashlib.sha1(repr(spec).encode("utf-8")).hexdigest()[:8]
        word = "proton" if scan["kind"] == "proton-transfer" else "nested"
        return f"p{scan['pose']}-{word}-{digest}"
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    digest = hashlib.sha1(repr(bonds).encode("utf-8")).hexdigest()[:8]
    return f"p{scan['pose']}-all-{digest}"

def shortlist_numbers(plan, count: int | None = None) -> list:
    """A Candidate's shortlisted pose numbers: the closest distinct poses of
    the Start pool, the shortlist grown to the run's `starts` when that is
    above three."""
    if plan.tree is None:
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

def refuse_unknown_sets(tree) -> None:
    """Refuse a `c<rank>/set.json` or `c<rank>/ec-<G>/set.json` this orcamon
    does not read, naming its schema. The chain's raw reads and the
    shortlist's read an unknown schema as `None`, which a tier would report
    as `not pushed`; a folder written by another schema is refused before a
    tier reads it."""
    tree = Path(tree)
    paths = [*sorted(tree.glob("c*/set.json")),
             *sorted(tree.glob("c*/ec-*/set.json"))]
    for path in paths:
        read_set(path)

def _candidate_bonds(tree, candidate: dict, pose_index: int,  # noqa: C901, PLR0912, PLR0913
                     sets: dict | None = None, poses: dict | None = None,
                     cache: dict | None = None,
                     keys: dict | None = None) -> set:
    """A Candidate's own changed bonds on a scan's pose, as pose atom pairs.
    A Candidate's set names partner atoms, so it is mapped onto the pose the
    plan mapped it; a test's set that already names pose atoms is read
    directly. A `set.json` whose changes are not this Candidate's is stale
    and gives it no bonds, as `write_set` compares them.
    `sets`, `poses`, `keys` and `cache` let one render read each file once
    and resolve a shared set once per pose."""
    rank = candidate["rank"]
    cache_key = (keys.get(rank, rank) if keys is not None else rank,
                 pose_index)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    changes = candidate.get("changes") or []
    if changes and "bond" in changes[0]:
        found = {tuple(sorted(change["bond"])) for change in changes}
        if cache is not None:
            cache[cache_key] = found
        return found
    if sets is not None:
        setdoc = sets.get(rank)
    else:
        try:
            setdoc = read_set(Path(tree) / f"c{rank}" / "set.json")
        except (OSError, bondset.SetFileError):
            setdoc = None
    if setdoc is None or setdoc.changes != changes:
        found = set()
    else:
        if poses is not None:
            pose = poses.get(pose_index)
        else:
            pose = next((item for item in dock_pool(Path(tree) / "dock",
                                                    pin=False)
                         if item.index == pose_index), None)
        found = set()
        if pose is not None:
            resolved = pool.resolve(setdoc, pose.atoms)
            if resolved is not None:
                found = {tuple(sorted(pair)) for pair in resolved.changes}
    if cache is not None:
        cache[cache_key] = found
    return found

def _scan_shared_with(tree, scan: dict, candidate: dict,  # noqa: PLR0913
                      sets: dict | None = None, poses: dict | None = None,
                      cache: dict | None = None,
                      keys: dict | None = None) -> bool:
    """Whether a Candidate shares a scan: a one-bond scan
    when its bond is one of the Candidate's own, a Concerted scan when its
    bond list is the Candidate's own."""
    bonds = {tuple(sorted(bond)) for bond in scan.get("bonds") or []}
    if not bonds:
        return False
    own = _candidate_bonds(tree, candidate, scan.get("pose"), sets=sets,
                           poses=poses, cache=cache, keys=keys)
    if not own:
        return False
    if scan.get("kind") == "concerted":
        return bonds == own
    return bonds <= own
