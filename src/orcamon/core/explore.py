"""An exploration's chain tiers: the docking, the push and the TS search.

`orcamon explore REACTION_FOLDER --push` and `--ts` run this module. It takes
the Candidates document `propose --enumerate` wrote and drives the chain in
`core.chain` over the jobs of one Reaction folder: one unbiased docking under
`dock/`, the Start pool, and each Candidate's chains under
`c<rank>/ec-<G>/`. The jobs are the state, so a call resumes what a cut one
left, and a tier runs only what it was asked for.

Standard library only: the binaries an ORCA job needs are resolved by the
caller, and every step runs through the person's own `orcamon`. A read is a
fork from a helper that imported the CLI once (`core.chain.Reader`), and a
step that changes or waits on a job is a real process (#326).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import bondset, candidates, chain, paths, pool
from . import graph as cgr
from .geometry import read_xyz, read_xyz_frames
from .units import EH_TO_KJ_PER_MOL

# A ceiling and every energy `explore` prints and `candidates.json` stores
# are kJ/mol (#335, #349).

# The Energy ceiling's counts the screen prints, in kJ/mol, and its default.
# The screen and `explore.md`'s funnel both read them here (#337).
CEILINGS = (125, 250, 375)
DEFAULT_CEILING = 250

# A run's stages, least advanced first: the furthest any of its encounter
# complexes reached. `orcamon explore` names a Candidate's outcome in the same
# words, so one implementation decides both (#313). A chain that ended on a
# failed job ranks below a build that failed, and its stage names the job and
# the reason (#316).
JOB_FAILED = "job failed"
# What an EC whose furthest job is running or was killed reads. It is not a
# stage: it is not in `STAGES`, ranks below every one, and the scorer never
# sees it (#323).
NOT_FINISHED = "not finished"
STAGES = (JOB_FAILED, "built failed", "no stable product", "no barrier",
          "barrierless, product reached", "gate failed", "endpoints failed",
          "another reaction", "hit")
OUT_OF_SCOPE = "out of scope"
LIMIT = "limit"


def rank(stage: str) -> int:
    """A stage's place in `STAGES`, or -1 for a name that is not one."""
    return STAGES.index(stage) if stage in STAGES else -1

# A step's wait limit: an exploration runs on the person's machine for hours,
# so every `wait` gets one number it can pass to the binary.
STEP_TIMEOUT_S = 6 * 3600

# The exit status a step's own `orcamon` returns when Ctrl-C interrupted it
# (the CLI's `EXIT_INTERRUPTED`): not a job failure (#321).
INTERRUPTED = 130

# The exit status a step's own `orcamon` returns when it refused the command
# (the CLI's `EXIT_USAGE`), as `run` does for an input with errors: the job
# never started, so no failure and no output (#322).
USAGE = 2


class ExploreError(Exception):
    """An exploration step cannot run: a missing file, a partner it cannot
    read, or a job that failed."""


@dataclass(frozen=True)
class Failure:
    """A chain line that ended its job badly: the job it names and why. `job`
    is empty for a writer the chain could not run (a refused set), which no
    per-EC failure file records. `kind` is `failed` (the job's output shows an
    ORCA error) or `killed` (it ended with no ORCA error, as when stopped from
    outside: nothing is recorded and the next call runs it again). The reason is one line, so a table row
    holds it (#321, #323)."""
    job: str
    reason: str
    kind: str = "failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "reason",
                           " ".join(str(self.reason).split()))

    def __str__(self) -> str:
        return f"{self.job}: {self.reason}" if self.job else self.reason


class Stopped(Exception):
    """A step that stops the whole command without a job failure: an
    interrupted run, a `wait` that timed out with its job still running.
    Nothing is recorded as a failure (#321)."""


class Refused(Stopped):
    """A `run` refused for its input, or a `derive` refused for its draft: it
    ends only its own EC's chain, with a printed note, and records no failure.
    The next call tries the job again (#323). A caller with no EC to end it
    in -- the set writer, the docking -- lets it stop the command."""


@dataclass
class Report:
    """What one Candidate's tier pass noted: the failed or killed jobs, the
    refusals, and the stop that ended the whole command, if one did. It
    reads as the joined notes, so a caller prints it as it always did."""
    failures: list = field(default_factory=list)
    refusals: list = field(default_factory=list)
    stop: str | None = None

    def notes(self) -> list:
        return ([str(failure) for failure in self.failures] + list(self.refusals)
                + ([self.stop] if self.stop else []))

    def __bool__(self) -> bool:
        return bool(self.notes())

    def __str__(self) -> str:
        return "; ".join(self.notes())


# --------------------------------------------------------------------------
# The Candidates document's choices
# --------------------------------------------------------------------------

def partner_energy_kj(document: dict) -> float | None:
    """The screen's summed partner energy in kJ/mol, or None until it saved
    every partner's."""
    values = [partner.get("energy_kj") for partner in document["partners"]]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def candidate_reaction_energy(document: dict, candidate: dict,
                              reference: dict | None = None) -> float | None:
    """A Candidate's reaction energy in kJ/mol: its products' summed energy
    less the partners' -- the screen's own sum until `reference.json` exists,
    the reference's from then on (Decided at gates 4). None when the screen
    saved no product energy or there is no base to take it from."""
    product = (candidate.get("screen") or {}).get("product_energy_kj")
    if product is None:
        return None
    base = (reference["energy_eh"] * EH_TO_KJ_PER_MOL if reference is not None
            else partner_energy_kj(document))
    return None if base is None else product - base


def kept(document: dict, ceiling: float | None, allow_open_shell: bool,
         reference: dict | None = None) -> list:
    """The Candidates a ceiling in kJ/mol keeps: stable, with a reaction
    energy under it, and with no unpaired electrons unless they may run. A
    null ceiling keeps every stable Candidate, which is a mapped reaction's
    one consent point. The reaction energy is `candidate_reaction_energy`'s:
    against the screen's partner sum, or `reference.json` once it exists."""
    found = []
    for candidate in document["candidates"]:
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
    return candidates.is_mapped(document)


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
    document["ceiling"] = ceiling
    for candidate in document["candidates"]:
        result = candidate["screen"]
        energy = candidate_reaction_energy(document, candidate, reference)
        if result is None or energy is None:
            continue
        result["above_ceiling"] = energy > ceiling


# --------------------------------------------------------------------------
# The Candidates document as the chain reads it
# --------------------------------------------------------------------------

def _partner_offsets(document: dict) -> dict:
    offsets, offset = {}, 0
    for partner in document["partners"]:
        offsets[partner["label"]] = offset
        offset += len(partner["elements"])
    return offsets


def partner_index(document: dict, label: str) -> int:
    for position, partner in enumerate(document["partners"]):
        if partner["label"] == label:
            return position
    raise ExploreError(f"the Candidates name no partner {label}")


def entry_for(document: dict, candidate: dict) -> dict:
    """One Candidate's set as the chain's `entry`: the partners' atoms in one
    numbering, and their kept bonds."""
    offsets = _partner_offsets(document)
    atoms, bonds = [], []
    for position, partner in enumerate(document["partners"]):
        for index, element in enumerate(partner["elements"]):
            atoms.append({"map": offsets[partner["label"]] + index + 1,
                          "element": element, "partner": position})
        for first, second in partner["bonds"]:
            bonds.append({"atoms": [offsets[partner["label"]] + first + 1,
                                    offsets[partner["label"]] + second + 1],
                          "state": "kept"})
    return {"id": f"c{candidate['rank']}", "atoms": atoms, "bonds": bonds,
            "smiles": [partner.get("smiles") or "" for partner in document["partners"]],
            "multiplicity": 1, "charge": 0, "forming_bonds": [], "pair_key": "",
            "scope": "in", "mapped": None}


def docking_name(document: dict, candidate: dict) -> str:
    """The one docking job of a Reaction folder: every Candidate's starts come
    from its Start pool, so no pair names it (#350)."""
    return "dock"


def run_for(document: dict, candidate: dict) -> dict:
    """One Candidate's run as the chain reads it: the partners' SMILES, the
    run's solvent, the Start pool's one docking and the Candidate's rank."""
    return {
        "smiles": [partner.get("smiles") or "" for partner in document["partners"]],
        "solvent": document["solvent"],
        "given": None,
        "product": None,
        "mapped": None,
        # The chain writes one unbiased docking and reads its poses as the
        # Candidate's shortlisted starts (#350).
        "starts": document.get("starts") or 1,
        "rank": candidate["rank"],
    }


def partner_jobs(document: dict) -> dict:
    """Each partner's job as the document names it, defaulting to the names
    the chain's own plan uses for the benchmark arm's trees."""
    return {name: partner.get("job") or f"partners/{name}"
            for name, partner in zip(("A", "B"), document["partners"])}


def drafts_for(arm, tree, document: dict) -> dict:
    """The two partner drafts the chain's docking and mapping read, taken
    from the jobs the Reaction folder already holds."""
    reader = chain.Reader(arm, tree)
    jobs = partner_jobs(document)
    found = {}
    for name in ("A", "B"):
        partner = document["partners"][0 if name == "A" else 1]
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


def plan_for(arm, tree, document: dict, candidate: dict, cores: int,
             stage: str, dock: str | None = None) -> chain.Plan:
    """One Candidate's plan: its set, its run and the docking it shares. A
    Start pool's plan follows the Candidate's shortlisted pose numbers."""
    view = chain.View(chain.Reader(arm, tree))
    plan = chain.Plan(run_for(document, candidate), entry_for(document, candidate),
                      drafts_for(arm, tree, document), view, cores,
                      timeout=lambda name: str(STEP_TIMEOUT_S),
                      dock=dock or docking_name(document, candidate),
                      set_path=f"c{candidate['rank']}/set.json", stage=stage,
                      jobs=partner_jobs(document))
    plan.set_numbers(shortlist_numbers(plan))
    return plan


# The pool's poses are read once per process and folder: every Candidate
# scores its shortlist from the same poses, and a read costs one `geom` per
# pose (#348, #350).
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


def dock_pool(directory) -> list:
    """The Start pool an xTB docking folder holds: one `Pose` per final
    structure of every finished `g<N>` job, numbered from 1 by ascending
    energy across guest conformers, so `guest N · structure M` names each.
    A job that has not finished, or failed, holds no pose (#358)."""
    return [pool.Pose(index, atoms, energy, guest=guest, structure=structure)
            for index, (guest, structure, energy, atoms, _source) in enumerate(
                paths.xtb_dock_poses(directory), 1)]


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


PLAN_SCHEMA = 1
PLAN_KEYS = ("schema", "solvent", "ceiling", "starts", "poses", "scans",
             "charged_skipped")
SCAN_KEYS = ("kind", "pose", "bonds", "answer", "atoms", "changes")


def plan_path(tree):
    return Path(tree) / "plan.json"


def read_plan(tree) -> dict | None:
    """The folder's `plan.json`, or None when it holds none or it does not
    read as this schema."""
    try:
        document = json.loads(plan_path(tree).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or document.get("schema") != PLAN_SCHEMA:
        return None
    return document


def write_plan(tree, plan: dict) -> None:
    plan_path(tree).write_text(json.dumps(plan, indent=1) + "\n")


def pose_entries(poses) -> list:
    """The pool's poses as `plan.json` names them: the point, the guest and
    structure that label it, and its energy."""
    return [{"point": pose.index, "label": pose.label, "guest": pose.guest,
             "structure": pose.structure, "energy_eh": pose.energy_eh}
            for pose in poses]


def _scan_key(scan: dict) -> tuple:
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    return (scan["kind"], scan["pose"], bonds)


def plan_scans(document: dict, sets: dict, poses: list, starts: int,
               charged_concerted: bool = False) -> tuple[list, list]:
    """The scans a run plans, and the Candidates skipped by the charge rule.

    Every kept Candidate's shortlisted pose is mapped onto its set. A
    one-bond scan is planned for each changed bond, except a breaking bond to
    hydrogen; a concerted scan is planned for a charge-free Candidate, over
    all its changed bonds. A pose and bond (or pose and bond list) is one
    scan, whichever Candidates share it, and it answers to the first in rank
    order that planned it. Its `bonds` are the scanned bonds; its `atoms` and
    `changes` are that Candidate's whole resolved set, so the TS-active OptTS
    and the gate read one Candidate's set (#358)."""
    scans, seen, skipped = [], set(), []
    for candidate in document["candidates"]:
        rank = candidate["rank"]
        setdoc = sets.get(rank)
        if setdoc is None:
            continue
        shortlist = pool.shortlist(setdoc, poses, starts)
        if not shortlist:
            continue
        free = candidates.charge_free(document, candidate)
        if not free and rank not in skipped:
            skipped.append(rank)
        for pose in shortlist:
            found = pool.resolve(setdoc, pose.atoms)
            if found is None:
                continue
            pairs = [tuple(sorted(pair)) for pair in found.changes]
            changes = [{"bond": list(pair), "kind": change["kind"]}
                       for pair, change in zip(pairs, setdoc["changes"])]
            atoms = sorted({atom for pair in pairs for atom in pair})
            for change in changes:
                first, second = change["bond"]
                if change["kind"] == cgr.BROKEN and "H" in (
                        pose.atoms[first][0], pose.atoms[second][0]):
                    continue
                scan = {"kind": "one-bond", "pose": pose.index,
                        "bonds": [change["bond"]], "answer": rank,
                        "atoms": atoms, "changes": changes}
                key = _scan_key(scan)
                if key in seen:
                    continue
                seen.add(key)
                scans.append(scan)
            if not free and not charged_concerted:
                continue
            scan = {"kind": "concerted", "pose": pose.index,
                    "bonds": [list(pair) for pair in sorted(pairs)],
                    "answer": rank, "atoms": atoms, "changes": changes}
            key = _scan_key(scan)
            if key in seen:
                continue
            seen.add(key)
            scans.append(scan)
    return scans, skipped


def merged_scans(old: list, new: list) -> tuple[list, int]:
    """`old`'s scans kept as they are, then the `new` ones it does not hold;
    and how many of `new` are new."""
    held = {_scan_key(scan) for scan in old}
    fresh = [scan for scan in new if _scan_key(scan) not in held]
    return [*old, *fresh], len(fresh)


# --------------------------------------------------------------------------
# The route: xtb scans, two OptTS stages, the gate, the merge and one IRC
# --------------------------------------------------------------------------

# The two OptTS stages and the IRC use this many threads per job; at most
# `cores // 2` jobs run at once (gate 6). A lone core gets one thread and no
# `%pal`.
ROUTE_THREADS = 2
ROUTE_ENERGY = 0.4      # kJ/mol, the merge's energy
ROUTE_FREQUENCY = 5.0   # cm-1, the merge's lowest imaginary mode
SCAN_POINTS = 19


def scan_folder_name(scan: dict) -> str:
    """A scan's folder, named by its pose and atoms, never by a rank: a
    one-bond scan `p<pose>-<i>-<j>` (0-based, lower first), a concerted one
    `p<pose>-all-<first 8 hex of the sha1 of the sorted bond list>`."""
    if scan["kind"] == "one-bond":
        first, second = sorted(scan["bonds"][0])
        return f"p{scan['pose']}-{first}-{second}"
    bonds = tuple(sorted(tuple(sorted(bond)) for bond in scan["bonds"]))
    digest = hashlib.sha1(repr(bonds).encode("utf-8")).hexdigest()[:8]
    return f"p{scan['pose']}-all-{digest}"


def route_scan_paths(tree, scan: dict) -> Path:
    return Path(tree) / "scans" / scan_folder_name(scan)


def scan_xyz(atoms, comment: str) -> str:
    return (f"{len(atoms)}\n{comment}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))


def _scan_target(elements, change: dict) -> float:
    """The length a scanned bond moves to: a formed bond its covalent sum, a
    broken bond 1.6 times it."""
    first, second = change["bond"]
    length = bondset.covalent_sum(elements[first], elements[second])
    return length if change["kind"] == cgr.FORMED else length * bondset.TARGET_BROKEN


def scan_input(scan: dict, atoms) -> str:
    """The measured xtb `$scan` input: `$constrain` holds each scanned bond,
    and `$scan` moves it from the pose's own distance to its target in 19
    points. A concerted scan moves every bond together."""
    elements = [atom[0] for atom in atoms]
    changes = {tuple(sorted(change["bond"])): change
               for change in scan["changes"]}
    lines = ["$constrain", "  force constant=1.0"]
    for bond in scan["bonds"]:
        first, second = sorted(bond)
        lines.append(f"  distance: {first + 1}, {second + 1}, auto")
    lines.append("$scan")
    if scan["kind"] == "concerted":
        lines.append("  mode=concerted")
    for number, bond in enumerate(scan["bonds"], 1):
        first, second = sorted(bond)
        begin = math.dist(atoms[first][1:], atoms[second][1:])
        target = _scan_target(elements, changes[tuple(sorted(bond))])
        lines.append(f"  {number}: {begin:.6f}, {target:.6f}, {SCAN_POINTS}")
    lines.append("$end")
    return "\n".join(lines) + "\n"


def scan_command(xtb, solvent: str | None, charge: int, mult: int) -> list:
    """The command a scan runs: xtb on the pose with the scan's own input."""
    command = [str(xtb), "pose.xyz", "--opt", "--input", "scan.inp", "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1)]


def read_scan_profile(path) -> list:
    """A scan's frames as `(energy, atoms)`, from `xtbscan.log`'s comments
    (`energy: E`). Frames without an energy are left out."""
    found = []
    for comment, atoms in read_xyz_frames(Path(path)):
        match = re.search(r"energy:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
                          comment)
        if match and atoms:
            found.append((float(match.group(1)), atoms))
    return found


def scan_guess(profile: list):
    """A scan's TS guess: the highest frame's atoms when the log holds exactly
    19 frames and that frame is neither the first nor the last; else None."""
    if len(profile) != SCAN_POINTS:
        return None
    top = max(range(len(profile)), key=lambda index: profile[index][0])
    if top in (0, len(profile) - 1):
        return None
    return profile[top][1]


def _route_keywords(run_type: str, solvent: str | None) -> str:
    return "! XTB" + (f" ALPB({solvent})" if solvent else "") + f" {run_type}"


def ts_input(atoms, active, solvent: str | None, charge: int, mult: int,
             guess: str, threads: int) -> str:
    """The pinned OptTS input: `%pal` for a job above one thread, `OptTS
    Freq`, `Calc_Hess true`, `MaxIter 300`, and -- for TS-active -- the
    answering Candidate's atoms, 0-based."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("OptTS Freq", solvent))
    lines.append("%geom")
    lines.append("  Calc_Hess true")
    if active is not None:
        lines.append("  TS_Active_Atoms { "
                     + " ".join(str(atom) for atom in active) + " } end")
    lines.append("  MaxIter 300")
    lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {guess}")
    return "\n".join(lines) + "\n"


def irc_input(solvent: str | None, charge: int, mult: int, hess: str,
              geometry: str, threads: int) -> str:
    """The pinned IRC input: 50 cycles both ways, the full OptTS's Hessian
    and a 0.1 initial displacement."""
    lines = []
    if threads > 1:
        lines.append(f"%pal nprocs {threads} end")
    lines.append(_route_keywords("IRC", solvent))
    lines.append("%irc")
    lines.append("  MaxIter 50")
    lines.append("  Direction Both")
    lines.append("  InitHess Read")
    lines.append(f"  Hess_Filename {hess}")
    lines.append("  DE_Init_Displ 0.1")
    lines.append("end")
    lines.append(f"* xyzfile {charge} {mult} {geometry}")
    return "\n".join(lines) + "\n"


def end_command(xtb, side: str, solvent: str | None, charge: int,
                mult: int) -> list:
    """One IRC end's xtb minimisation, read back from `min<side>.xtbopt.xyz`."""
    command = [str(xtb), f"end{side}.xyz", "--opt", "tight", "--gfn2"]
    if solvent:
        command += ["--alpb", solvent]
    return command + ["--chrg", str(charge), "--uhf", str(mult - 1),
                      "--cycles", "500", "--namespace", f"min{side}"]


def _comment_energy(comment: str) -> float | None:
    match = re.search(r"energy:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
                      comment)
    if match is not None:
        return float(match.group(1))
    match = re.search(r"[-+]?\d+\.\d+", comment)
    return float(match.group(0)) if match else None


def read_end(path) -> dict | None:
    """A minimised IRC end: its energy, elements and bond graph, read from
    the geometry xtb wrote. None when the file cannot be read or has no
    energy in its comment."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    lines = text.splitlines()
    if len(lines) < 2:
        return None
    energy = _comment_energy(lines[1])
    try:
        atoms = read_xyz(path)
    except (OSError, ValueError):
        return None
    if energy is None or not atoms:
        return None
    return {"energy_eh": energy, "atoms": atoms,
            "elements": [atom[0] for atom in atoms],
            "bonds": chain.bond_pairs(atoms)}


def saddle_path(tree, scan: dict) -> Path:
    return route_scan_paths(tree, scan) / "saddle.json"


def read_saddles(tree) -> list:
    """Every saddle the route finished, from each scan folder's
    `saddle.json`, ordered by energy."""
    found = []
    for path in sorted(Path(tree).glob("scans/*/saddle.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            found.append(record)
    found.sort(key=lambda item: (item.get("energy_eh") is None,
                                 item.get("energy_eh") or 0.0,
                                 item.get("scan") or ""))
    return found


def _write_saddle(tree, scan: dict, record: dict) -> None:
    path = saddle_path(tree, scan)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1) + "\n")


def _recorded_answer(tree, scan_name: str) -> dict | None:
    """The Candidate a finished scan answered to, from its `answer.json`."""
    path = Path(tree) / "scans" / scan_name / "answer.json"
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def scan_answer_rank(tree, document: dict, scan: dict) -> int:
    """The rank a scan answers to in `document` now.

    A scan is identified by its atoms and never by a rank, so a finished scan
    keeps the Candidate it answered to even when a wider region renumbers the
    Candidates (#367). Its recorded set is matched against the document's
    Candidates; the rank falls back to the plan's own answer when the set is
    no longer there."""
    recorded = _recorded_answer(tree, scan_folder_name(scan))
    wanted = None if recorded is None else recorded.get("set")
    if wanted is not None:
        for candidate in document["candidates"]:
            if candidate.get("changes") == wanted:
                return candidate["rank"]
    return scan["answer"]


def answer_ranks(tree, document: dict, scans: list) -> dict:
    """Each scan folder's folder name mapped to the rank it answers to now."""
    return {scan_folder_name(scan): scan_answer_rank(tree, document, scan)
            for scan in scans}


def _saddle_end(tree, record: dict, side: str):
    """One IRC end of a saddle: its elements, bond graph and species."""
    ends = record.get("ends") or {}
    name = ends.get(side)
    if not name:
        return None
    try:
        atoms = read_xyz(Path(tree) / f"{name}.xyz")
    except (OSError, ValueError):
        return None
    if not atoms:
        return None
    elements = [atom[0] for atom in atoms]
    bonds = chain.bond_pairs(atoms)
    return {"elements": elements, "bonds": bonds,
            "species": species_of(elements, bonds)}


def _lone_h(species) -> bool:
    if species is None:
        return False
    return any(len(labels) == 1 and labels[0] == "H"
               for labels, _bonds in species.molecules)


def _record_reaction(tree, record: dict):
    rc, pc = _saddle_end(tree, record, "rc"), _saddle_end(tree, record, "pc")
    if rc is None or pc is None:
        return None, rc, pc
    return reaction_between(rc["elements"], rc["bonds"], pc["bonds"]), rc, pc


def _matches_a_candidate(document: dict, reaction) -> bool:
    if reaction is None:
        return False
    for candidate in document["candidates"]:
        graph = candidate_graph(document, candidate)
        if graph_mapping(graph, reaction["graph"]) is not None:
            return True
        if reaction.get("reverse") is not None \
                and graph_mapping(graph, reaction["reverse"]) is not None:
            return True
    return False


def route_marks(tree, document: dict, record: dict) -> dict:
    """What a saddle's ends say: whether the partners are at one end (a
    first step), whether its two ends are one bond graph (a same-graph
    reaction), whether an end lost a lone H, and whether it is the set's own
    reaction (a hit)."""
    reaction, rc, pc = _record_reaction(tree, record)
    if reaction is None:
        return {"reaction": None, "first_step": False, "same_graph": False,
                "h_atom_lost": False, "no_change": True, "hit": False}
    changes = reaction["changes"]
    no_change = not changes["formed"] and not changes["broken"]
    reactants = reactant_species(document)
    first = ((rc is not None and same_species(rc["species"], reactants))
             or (pc is not None and same_species(pc["species"], reactants)))
    return {
        "reaction": reaction,
        "first_step": bool(first),
        "same_graph": (not no_change and rc is not None and pc is not None
                       and same_species(rc["species"], pc["species"])),
        "h_atom_lost": (_lone_h(rc["species"] if rc else None)
                        or _lone_h(pc["species"] if pc else None)),
        "no_change": no_change,
        "hit": _matches_a_candidate(document, reaction),
    }


def route_groups(tree, document: dict, saddles: list) -> dict:
    """The saddles split as the table shows them: reactions grouped by their
    condensed graph, unverified saddles, H atom lost, and no change."""
    reactions, unverified, h_lost, no_change = [], [], [], []
    for record in saddles:
        if not record.get("verified") or record.get("reaction") is None:
            unverified.append(record)
            continue
        marks = route_marks(tree, document, record)
        if marks["h_atom_lost"]:
            h_lost.append({**record, **marks})
            continue
        if marks["no_change"]:
            no_change.append({**record, **marks})
            continue
        for group in reactions:
            if cgr.mapping(group["reaction"]["graph"],
                           marks["reaction"]["graph"]) is not None:
                group["saddles"].append({**record, **marks})
                group["first_step"] = group["first_step"] or marks["first_step"]
                group["same_graph"] = group["same_graph"] or marks["same_graph"]
                group["hit"] = group["hit"] or marks["hit"]
                break
        else:
            reactions.append({
                "reaction": marks["reaction"],
                "saddles": [{**record, **marks}],
                "first_step": marks["first_step"],
                "same_graph": marks["same_graph"],
                "hit": marks["hit"],
            })
    reactions.sort(key=lambda group: (
        not group["first_step"],
        min(record.get("height_kj") or float("inf")
            for record in group["saddles"])))
    return {"reactions": reactions, "unverified": unverified,
            "h_lost": h_lost, "no_change": no_change}


def route_funnel(tree, document: dict, plan: dict) -> dict:
    """The route's funnel: Candidates, stable, under the ceiling, poses,
    scans, TS guesses, gate passes, distinct saddles and verified saddles."""
    reference = read_reference(tree)
    screens = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    stable = sum(1 for screen in screens if screen["stable"])
    ceiling = plan.get("ceiling")
    under = len(chosen(document, ceiling, bool(document["open_shell"]),
                       reference))
    scans = len(plan.get("scans") or [])
    guesses = len(list(Path(tree).glob("scans/*/ts-active")))
    gates = len(list(Path(tree).glob("scans/*/pass.json")))
    saddles = read_saddles(tree)
    return {
        "candidates": len(document["candidates"]),
        "stable": stable,
        "under_ceiling": under,
        "poses": len(plan.get("poses") or []),
        "scans": scans,
        "guesses": guesses,
        "gate_passed": gates,
        "saddles": len(saddles),
        "verified": sum(1 for record in saddles if record.get("verified")),
    }


def _changes_words(changes: dict) -> str:
    words = []
    for kind, word in (("formed", "forms"), ("broken", "breaks")):
        for first, second in changes.get(kind) or []:
            words.append(f"{word} {first}\u2013{second}")
    return " \u00b7 ".join(words) or "no bonds change"


def _saddle_rows(records: list) -> list:
    lines = ["| saddle | candidate | height (kJ/mol) | IRC barrier (kJ/mol) | "
             "E(RC) (Eh) | E(PC) (Eh) | imaginary (cm-1) | verified | reaction |",
             "|---|---|---|---|---|---|---|---|---|"]
    for record in records:
        changes = (record.get("reaction") or {})
        modes = ", ".join(f"{mode:.2f}"
                          for mode in record.get("imaginary_modes") or [])
        marks = []
        if record.get("first_step"):
            marks.append("first step")
        if record.get("same_graph"):
            marks.append("same graph")
        if record.get("hit"):
            marks.append("hit")
        reaction = _changes_words(changes)
        if marks:
            reaction += " (" + ", ".join(marks) + ")"
        lines.append(
            f"| {record.get('job')} | c{record.get('candidate', record.get('answer'))} | "
            f"{_number(record.get('height_kj'), '+')} | "
            f"{_number(record.get('barrier_kj'), '+')} | "
            f"{_number(record.get('rc_energy_eh'))} | "
            f"{_number(record.get('pc_energy_eh'))} | {modes} | "
            f"{'yes' if record.get('verified') else 'no'} | {reaction} |")
    return lines


ROUTE_LIMITS = (
    "A reaction forming three bonds has no set. R76 and R82 are missed, at "
    "unknown height. R80 and R81 are not found by this route either, and R101 "
    "has a set but is not reached from the partners.",
    "+150 is an xtb height for choosing what to look at, not a chemical "
    "barrier.",
    "A clean result means not found in this search, not ruled out.",
    "Charged pairs have never been run on this route. All measurements are on "
    "neutral singlets.",
)


def render_route_table(document: dict, plan: dict, saddles: list,
                       notes=None, tree=None, docking=None) -> str:
    """`explore.md` for the route: the funnel, every reaction its saddles'
    IRCs show, the unverified, H-atom-lost and no-change saddles, and the
    route's known limits (#358)."""
    tree = Path(tree or ".")
    ranks = answer_ranks(tree, document, (plan or {}).get("scans") or [])
    saddles = [{**record, "candidate": ranks.get(record.get("scan"),
                                                 record.get("answer"))}
               for record in saddles]
    groups = route_groups(tree, document, saddles)
    funnel = route_funnel(tree, document, plan)
    lines = ["# The exploration route", ""]
    lines += [f"Candidates {funnel['candidates']} \u2192 stable "
              f"{funnel['stable']} \u2192 under the ceiling "
              f"{funnel['under_ceiling']} \u2192 poses {funnel['poses']} "
              f"\u2192 scans {funnel['scans']} \u2192 TS guesses "
              f"{funnel['guesses']} \u2192 gate passed "
              f"{funnel['gate_passed']} \u2192 distinct saddles "
              f"{funnel['saddles']} \u2192 verified {funnel['verified']}", ""]
    lines += ["Barriers are exploratory GFN2-xTB, E(TS) \u2212 E(RC) from the "
              "xtb-minimised ends, and every height is E(TS) \u2212 E(separated "
              "partners). \u0394G\u2021 appears only if an ORCA Opt Freq ran.",
              "", "## Reactions", ""]
    if not groups["reactions"]:
        lines += ["No reaction was found.", ""]
    for position, group in enumerate(groups["reactions"], 1):
        height = min((record.get("height_kj") for record in group["saddles"]
                      if record.get("height_kj") is not None), default=None)
        heading = f"### {position}. {_changes_words(group['reaction']['changes'])}"
        if height is not None:
            heading += f" \u00b7 {_number(height, '+')} kJ/mol"
        if group["first_step"]:
            heading += " \u00b7 first step"
        if group["same_graph"]:
            heading += " \u00b7 same graph"
        heading += " \u00b7 hit" if group["hit"] else " \u00b7 not the set's reaction"
        lines += [heading, ""]
        lines += _saddle_rows(group["saddles"])
        lines.append("")
    if groups["unverified"]:
        lines += ["## Unverified saddles (--no-irc)", "",
                  "These ran both OptTS stages and stopped at the merge; no "
                  "IRC read their reactions.", ""]
        lines += _saddle_rows(groups["unverified"])
        lines.append("")
    if groups["h_lost"]:
        lines += ["## H atom lost", "",
                  "These saddles' IRC ends hold a lone hydrogen, so they are "
                  "left out of the reactions.", ""]
        lines += _saddle_rows(groups["h_lost"])
        lines.append("")
    if groups["no_change"]:
        lines += ["## No change of bonds", ""]
        lines += _saddle_rows(groups["no_change"])
        lines.append("")
    if docking:
        lines += ["## Reactions seen while docking", "",
                  "These poses reacted before a scan: each is reported once, "
                  "as barrierless.", ""]
        for entry in docking:
            poses = ", ".join(str(number) for number in entry["poses"])
            lines.append(f"- pose{'' if len(entry['poses']) == 1 else 's'} "
                         f"{poses}: {_changes_words(entry['changes'])} "
                         "(barrierless)")
        lines.append("")
    lines += ["## Known limits", ""]
    lines += [f"- {limit}" for limit in ROUTE_LIMITS]
    lines.append("")
    for note in notes or []:
        lines.append(f"Note: {note}")
    if notes:
        lines.append("")
    return "\n".join(lines)


def route_scan_entries(tree) -> list:
    """`plan.json`'s scans with the folder each one runs in."""
    plan = read_plan(tree) or {"scans": []}
    return [{**scan, "folder": scan_folder_name(scan)} for scan in plan["scans"]]


def run_route(arm, tree, env, document: dict, plan: dict, binaries: dict,
              cores: int, progress=None, no_irc: bool = False) -> dict:
    """Run the route's jobs for a folder that holds `plan.json`: every
    planned scan, each guess's two OptTS stages, the gate, the merge and one
    IRC per distinct saddle, with both ends minimised. With `no_irc`, the
    route stops at the merge and records unverified saddles. Returns the
    saddles and the notes; a refused or failed job ends only its own guess."""
    from concurrent.futures import ThreadPoolExecutor

    tree = Path(tree)
    worker_count = max(1, cores // 2)
    threads = ROUTE_THREADS if cores >= 2 else 1
    run_env = dict(env)
    run_env["OMP_NUM_THREADS"] = str(threads)
    run_env["MKL_NUM_THREADS"] = str(threads)
    run_env["OMP_STACKSIZE"] = "1G"
    timings_lock = threading.Lock()
    stop = threading.Event()
    active = set()
    active_lock = threading.Lock()

    def run_child(command, cwd) -> str:
        """One xtb step, with its process registered so a SIGTERM that stops
        the run ends it at once instead of waiting for it."""
        process = subprocess.Popen(
            command, cwd=cwd, env=run_env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with active_lock:
            active.add(process)
        try:
            out, _ = process.communicate()
            return out
        finally:
            with active_lock:
                active.discard(process)

    def interrupt(signum, frame):
        stop.set()
        with active_lock:
            for process in list(active):
                try:
                    process.terminate()
                except OSError:
                    pass
        raise KeyboardInterrupt

    try:
        previous = signal.signal(signal.SIGTERM, interrupt)
    except (ValueError, AttributeError):
        previous = None

    def timing(kind: str, scan: str, start: float, end: float) -> None:
        with timings_lock:
            path = tree / "timings.jsonl"
            with path.open("a") as handle:
                handle.write(json.dumps({"kind": kind, "scan": scan,
                                         "start": start, "end": end}) + "\n")

    def note(text: str) -> None:
        if progress is not None:
            progress(text)

    try:
        poses = {pose.index: pose for pose in dock_pool(tree / "dock")}
        entries = route_scan_entries(tree)
        notes = []
        scans = {}
        charge, mult = pair_charge_mult(arm, tree, document)

        def run_scan(entry: dict) -> None:
            scan = entry
            folder = route_scan_paths(tree, scan)
            job = folder / "scan"
            job.mkdir(parents=True, exist_ok=True)
            answer = folder / "answer.json"
            if not answer.is_file():
                recorded = next((candidate for candidate in document["candidates"]
                                 if candidate["rank"] == scan["answer"]), None)
                answer.write_text(json.dumps({
                    "answer": scan["answer"], "atoms": scan["atoms"],
                    "changes": scan["changes"],
                    "set": None if recorded is None
                    else recorded.get("changes")}, indent=1) + "\n")
            if stop.is_set():
                return
            pose = poses.get(scan["pose"])
            if pose is None:
                notes.append(f"{entry['folder']}: no pose {scan['pose']} in the pool")
                return
            if not (job / "pose.xyz").is_file():
                (job / "pose.xyz").write_text(scan_xyz(pose.atoms, pose.label))
            if not (job / "scan.inp").is_file():
                (job / "scan.inp").write_text(scan_input(scan, pose.atoms))
            command = scan_command(binaries["xtb"], plan.get("solvent") or None,
                                   charge, mult)
            (job / "job.xtb").write_text(" ".join(command) + "\n")
            finished = (job / "job.out").is_file() and _normal_termination(job / "job.out")
            if not finished:
                start = time.time()
                try:
                    text = run_child(command, job)
                    (job / "job.out").write_text(text)
                except OSError as exc:
                    (job / "job.out").write_text(str(exc) + "\n")
                timing("scan", entry["folder"], start, time.time())
            profile = read_scan_profile(job / "xtbscan.log")
            scans[entry["folder"]] = scan_guess(profile)

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(run_scan, entries))

        guesses = {name: guess for name, guess in scans.items() if guess is not None}
        passes = []

        def run_stages(name: str) -> None:
            if stop.is_set():
                return
            scan = next(entry for entry in entries if entry["folder"] == name)
            folder = route_scan_paths(tree, scan)
            solvent = plan.get("solvent") or None
            guess = guesses[name]
            active = folder / "ts-active"
            active.mkdir(parents=True, exist_ok=True)
            (active / "guess.xyz").write_text(scan_xyz(guess, "the scan's top frame"))
            if not (active / "job.inp").is_file():
                (active / "job.inp").write_text(ts_input(
                    scan["atoms"], scan["atoms"], solvent, charge, mult,
                    "guess.xyz", threads))
            start = time.time()
            failure = _run_orca_job(arm, tree, run_env, active.relative_to(tree))
            timing("ts-active", name, start, time.time())
            if failure and not failure.startswith("stopped"):
                notes.append(f"{name} ts-active: {failure}")
            view = chain.View(chain.Reader(arm, tree))
            try:
                final = view.reader.json("geom", str((active.relative_to(tree))),
                                         "--json") or {}
            except Exception:  # noqa: BLE001 -- a job without a geometry is no geometry
                final = {}
            full = folder / "full"
            full.mkdir(parents=True, exist_ok=True)
            atoms = final.get("atoms") or []
            (full / "guess.xyz").write_text(
                scan_xyz(atoms, "the TS-active final geometry") if atoms
                else scan_xyz(guess, "the scan's top frame"))
            if not (full / "job.inp").is_file():
                (full / "job.inp").write_text(ts_input(
                    scan["atoms"], None, solvent, charge, mult, "guess.xyz",
                    threads))
            start = time.time()
            failure = _run_orca_job(arm, tree, run_env, full.relative_to(tree))
            timing("full", name, start, time.time())
            if failure:
                if not failure.startswith("stopped"):
                    notes.append(f"{name} full: {failure}")
                view.reader.close()
                return
            pairs = [tuple(change["bond"]) for change in scan["changes"]]
            if not chain.gate(view, str(full.relative_to(tree)), pairs):
                view.reader.close()
                return
            geometry = view.reader.json("geom", str(full.relative_to(tree)), "--json") or {}
            full_atoms = [tuple(atom) for atom in geometry.get("atoms") or []]
            if full_atoms:
                (full / "ts.xyz").write_text(scan_xyz(full_atoms, "the full OptTS geometry"))
            energy = view.energy(str(full.relative_to(tree)))
            imaginary = view.imaginary(str(full.relative_to(tree))) or []
            stiff = chain.stiff_modes(imaginary)
            view.reader.close()
            if energy is None or not stiff:
                notes.append(f"{name}: the full OptTS has no energy or no stiff mode")
                return
            pass_record = {"scan": name, "kind": scan["kind"],
                           "answer": scan["answer"],
                           "energy_eh": energy, "imaginary": stiff[0]["cm1"],
                           "imaginary_modes": [mode["cm1"] for mode in imaginary],
                           "pairs": pairs}
            (folder / "pass.json").write_text(json.dumps(pass_record, indent=1) + "\n")
            passes.append(pass_record)

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(run_stages, sorted(guesses)))

        kept = []
        for candidate in sorted(passes, key=lambda item: (item["energy_eh"],
                                                          item["scan"])):
            if any(abs(candidate["energy_eh"] - known["energy_eh"])
                   * EH_TO_KJ_PER_MOL <= ROUTE_ENERGY
                   and abs(candidate["imaginary"] - known["imaginary"])
                   <= ROUTE_FREQUENCY
                   for known in kept):
                continue
            kept.append(candidate)

        reference = read_reference(tree)

        if no_irc:
            for pass_record in kept:
                scan = next(entry for entry in entries
                            if entry["folder"] == pass_record["scan"])
                record = {
                    "scan": pass_record["scan"], "kind": scan["kind"],
                    "answer": scan["answer"],
                    "job": f"scans/{pass_record['scan']}/full",
                    "energy_eh": pass_record["energy_eh"],
                    "imaginary": pass_record["imaginary"],
                    "imaginary_modes": pass_record["imaginary_modes"],
                    "height_kj": (None if reference is None else
                                  (pass_record["energy_eh"] - reference["energy_eh"])
                                  * EH_TO_KJ_PER_MOL),
                    "verified": False, "no_irc": True, "reaction": None,
                    "ends": None, "rc_energy_eh": None, "pc_energy_eh": None,
                    "barrier_kj": None,
                }
                _write_saddle(tree, scan, record)
            return {"saddles": read_saddles(tree), "guesses": len(guesses),
                    "scans": len(entries), "notes": notes}

        def run_irc(pass_record: dict) -> None:
            if stop.is_set():
                return
            name = pass_record["scan"]
            scan = next(entry for entry in entries if entry["folder"] == name)
            folder = route_scan_paths(tree, scan)
            if saddle_path(tree, scan).is_file():
                return
            solvent = plan.get("solvent") or None
            irc = folder / "irc"
            irc.mkdir(parents=True, exist_ok=True)
            hess = folder / "full" / "job.hess"
            geometry = folder / "full" / "ts.xyz"
            if not geometry.is_file():
                notes.append(f"{name}: no full OptTS geometry for the IRC")
                return
            if not (irc / "job.inp").is_file():
                (irc / "job.inp").write_text(irc_input(
                    solvent, charge, mult, "../full/job.hess", "../full/ts.xyz",
                    threads))
            start = time.time()
            failure = _run_orca_job(arm, tree, run_env,
                                    irc.relative_to(tree),
                                    retry=(irc / "job.out").is_file())
            timing("irc", name, start, time.time())
            if failure:
                notes.append(f"{name} irc: {failure}")
                return
            if not hess.is_file():
                # A prepared or real full OptTS may write the Hessian under the
                # job's own name; the IRC reads what is there.
                notes.append(f"{name} irc: the full OptTS wrote no job.hess")
            ends = {}
            for side in ("F", "B"):
                atoms = irc_end(folder / "irc", side)
                if atoms is None:
                    notes.append(f"{name} irc: no {side} end")
                    return
                (irc / f"end{side}.xyz").write_text(scan_xyz(atoms, f"IRC {side} end"))
                product = irc / f"min{side}.xtbopt.xyz"
                if not product.is_file():
                    command = end_command(binaries["xtb"], side, solvent, charge, mult)
                    start = time.time()
                    try:
                        text = run_child(command, irc)
                        (irc / f"min{side}.out").write_text(text)
                    except OSError as exc:
                        (irc / f"min{side}.out").write_text(str(exc) + "\n")
                    timing("end", name, start, time.time())
                ends[side] = read_end(product)
                if ends[side] is None:
                    notes.append(f"{name} irc: the {side} end was not minimised")
                    return
            reaction = reaction_between(ends["F"]["elements"],
                                        ends["F"]["bonds"], ends["B"]["bonds"])
            record = {
                "scan": name, "kind": scan["kind"], "answer": scan["answer"],
                "job": f"scans/{name}/full", "energy_eh": pass_record["energy_eh"],
                "imaginary": pass_record["imaginary"],
                "imaginary_modes": pass_record["imaginary_modes"],
                "height_kj": (None if reference is None else
                              (pass_record["energy_eh"] - reference["energy_eh"])
                              * EH_TO_KJ_PER_MOL),
                "verified": reaction is not None,
                "no_irc": False,
                "reaction": None if reaction is None else {
                    "formed": reaction["changes"]["formed"],
                    "broken": reaction["changes"]["broken"]},
                "ends": {"rc": f"scans/{name}/irc/endF",
                         "pc": f"scans/{name}/irc/endB"},
                "rc_energy_eh": ends["F"]["energy_eh"],
                "pc_energy_eh": ends["B"]["energy_eh"],
                "barrier_kj": (None if ends["F"]["energy_eh"] is None else
                               (pass_record["energy_eh"] - ends["F"]["energy_eh"])
                               * EH_TO_KJ_PER_MOL),
            }
            _write_saddle(tree, scan, record)

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(run_irc, kept))

        return {"saddles": read_saddles(tree), "guesses": len(guesses),
                "scans": len(entries), "notes": notes}
    finally:
        if previous is not None:
            try:
                signal.signal(signal.SIGTERM, previous)
            except (ValueError, AttributeError):
                pass



def pair_charge_mult(arm, tree, document: dict) -> tuple:
    """The pair's whole-system charge and multiplicity, from each partner
    job's own input, as the docking combines them."""
    reader = chain.Reader(arm, tree)
    try:
        charge, mult = 0, 1
        for name, job in sorted(partner_jobs(document).items()):
            found = reader.json("input", job, "--json") or {}
            data = found.get("input") or {}
            charge += int(data.get("charge") or 0)
            mult += int(data.get("mult") or 1) - 1
        return charge, max(1, mult)
    finally:
        reader.close()


def _normal_termination(path) -> bool:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return any(line.strip() == "normal termination of xtb"
               for line in text.splitlines())


def irc_end(folder, side: str):
    """An IRC's end geometry: `job_IRC_<side>.xyz`, else the last complete
    frame of `job_IRC_<side>_trj.xyz`."""
    single = Path(folder) / f"job_IRC_{side}.xyz"
    if single.is_file():
        try:
            atoms = read_xyz(single)
        except (OSError, ValueError):
            atoms = []
        if atoms:
            return atoms
    frames = read_xyz_frames(Path(folder) / f"job_IRC_{side}_trj.xyz")
    return frames[-1][1] if frames else None


def _run_orca_job(arm, tree, env, job, retry: bool = False) -> str | None:
    """Start and wait for one route job through the arm's own `orcamon`.
    None when it finished, a note when it was refused, failed or stopped.
    `retry` starts a job whose output ended badly again, keeping the old
    output: the route retries a failed IRC on the next `--ts` (#367)."""
    tree = Path(tree)
    view = chain.View(chain.Reader(arm, tree))
    try:
        end = chain.job_end(view, job)
        if end.kind == "finished":
            return None
        # A job that stopped without an answer is resumed; one that failed is
        # this guess's answer and starts again only when the caller asks (an
        # IRC retry). A job still running is stopped first: this tier owns it.
        restart = retry or end.kind in ("killed", "running", "never run",
                                        "absent")
        if end.kind == "running":
            chain.execute(arm, tree, env, f"orcamon stop {job} --grace 1")
        if end.kind == "failed" and not retry:
            return f"failed: {end.status or 'ended'}"
        if (tree / job / "job.out").is_file() and not restart:
            return f"failed: {end.status or 'ended'}"
        # The route's own waits are short: the old chain's 3 s settle and
        # 15 s poll were most of the 12.9 s it added between jobs (#368).
        line = f"orcamon run {job} --no-focus --settle 1"
        if restart and (tree / job / "job.out").is_file():
            line += " --rerun"
        done = chain.execute(arm, tree, env, line)
        if done is None:
            return "stopped"
        if done.returncode != 0:
            text = (done.stdout + done.stderr).strip()[-300:]
            if done.returncode == USAGE:
                return f"refused: {text or 'refused'}"
            return f"failed: {text or 'failed'}"
        wait = chain.execute(
            arm, tree, env,
            f"orcamon wait {job} --until done --interval 1 "
            f"--timeout {STEP_TIMEOUT_S}")
        if wait is None:
            return "stopped"
        status = view.status(str(job))
        if status == "finished":
            return None
        text = (wait.stdout + wait.stderr).strip()[-300:]
        return f"failed: {text or status}"
    finally:
        view.reader.close()


def shortlist_numbers(plan, count: int | None = None) -> list:
    """A Candidate's shortlisted pose numbers: the closest distinct poses of
    the Start pool, the shortlist grown to the run's `starts` when that is
    above three (#350, #351)."""
    if plan.tree is None:
        return []
    try:
        document = bondset.read(plan.tree / plan.set_path)
    except (OSError, bondset.SetFileError):
        return []
    poses = pool_poses(plan)
    if not poses:
        return []
    wanted = count if count is not None else max(
        pool.SHORTLIST, int(plan.run.get("starts") or 1))
    return [pose.index for pose in pool.shortlist(document, poses, wanted)]


def ec_numbers(plan: chain.Plan, dock: str) -> list:
    """The encounter complexes the Candidate follows: its shortlisted Start
    pool poses (a pose number may be any, such as 33)."""
    return list(plan.numbers)


# --------------------------------------------------------------------------
# Running the chain's lines
# --------------------------------------------------------------------------

class Arm:
    """What `core.chain` needs of a caller: the folder its `orcamon` is in,
    and the environment a step runs with. `orcamon explore` builds one around
    a launcher for this checkout."""

    def __init__(self, bin_dir, environment: dict):
        self.bin = Path(bin_dir)
        self.environment = dict(environment)

    def check_env(self, tree) -> dict:
        env = dict(self.environment)
        env["PWD"] = str(tree)
        env.pop("ORCAMON_ROOT", None)
        return env

    def root_env(self, tree, driver: str) -> dict:
        return self.check_env(tree)


@contextlib.contextmanager
def launcher():
    """A folder holding an `orcamon` that runs this checkout's code, and the
    environment its children inherit. `core.chain` starts a step as a real
    process and reads through a helper started from this same code, so both
    need a real executable and this checkout on `PYTHONPATH` (#326)."""
    with tempfile.TemporaryDirectory(prefix="orcamon_explore_") as scratch:
        bin_dir = Path(scratch) / "bin"
        bin_dir.mkdir()
        source = str(Path(__file__).resolve().parents[2])
        script = bin_dir / "orcamon"
        script.write_text(f"#!{sys.executable}\n"
                          "import sys\n"
                          "from orcamon.cli import main\n"
                          "raise SystemExit(main(sys.argv[1:]))\n")
        script.chmod(0o755)
        env = dict(os.environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = source + (os.pathsep + existing if existing else "")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        yield bin_dir, env


def _preexisting(tree) -> set:
    """Every job folder the tree already holds, so a draft a cut run left is
    run again rather than written again."""
    found = set()
    for pattern in ("job.inp", "job.toml", "job.xtb"):
        for path in Path(tree).rglob(pattern):
            found.add(str(path.parent.relative_to(tree)))
    return found


def _refuse(tree, line, done) -> str:
    """`propose` refused a set: write its message beside the set it could not
    write, where the table's miss stage reads it."""
    argv = shlex.split(line)
    out = argv[argv.index("--out") + 1] if "--out" in argv else "set.json"
    path = Path(tree) / out
    text = "" if done is None else (done.stdout + done.stderr).strip()[-300:]
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / "set.refused").write_text(text + "\n")
    return text


def _reason(view, job: str, fallback: str = "") -> str:
    """Why a failed job failed, from its own diagnostics (`chain.job_end`):
    its iteration limit, else the failed flag's message (a lost NEB image
    names its xtb error there), else `fallback`, else "failed". The reason is
    always short: never `wait`'s printout (#322)."""
    return chain.job_end(view, job).reason or fallback or "failed"


def _ended(view, job: str, fallback: str = "") -> Failure | None:
    """The `Failure` a job that ended badly makes, or None when it did not:
    `failed` for an ORCA error, `killed` for a job stopped from outside."""
    end = chain.job_end(view, job)
    if end.kind == "failed":
        return Failure(job, end.reason or fallback or "failed")
    if end.kind == "killed":
        return Failure(job, f"stopped: {end.reason}" if end.reason
                       else "stopped", kind="killed")
    return None


def drive(arm, tree, env, view, lines: list, preexisting: set,
          plan: chain.Plan | None = None, progress=None) -> Failure | None:
    """Run a chain's printed lines, resuming what the tree holds. Returns the
    line whose job ended badly as a `Failure`, or None when every line ran. A
    cut wait and a wait that timed out with its job still running raise
    `Stopped` (the whole command stops); a `run` or `derive` the program
    refused raises `Refused` (that EC ends): neither records a failure
    (#321, #323). A draft's `%geom` block is added once `derive` has written
    it (#316). `progress`, when given, is told each job as it starts (#340)."""
    for line in lines:
        if line.startswith(("mkdir ", "mv ")):
            try:
                chain.execute(arm, tree, env, line)
            except OSError as exc:
                return Failure(line, str(exc))
            continue
        if not line.startswith("orcamon "):
            continue
        argv = shlex.split(line)
        verb = argv[1]
        job = chain._job_of(line)
        if verb == "run" and progress is not None:
            progress(f"job: {job}")
        if verb in ("derive", "displace"):
            draft = chain._draft_of(line)
            if draft:
                (Path(tree) / Path(draft).parent).mkdir(parents=True,
                                                          exist_ok=True)
            if draft in preexisting and not view.finished(draft):
                # The interrupted run wrote this draft; the run line after it
                # starts it again.
                if plan is not None:
                    chain.draft_geom(plan, tree, draft)
                continue
        if verb == "run" and job in preexisting and not view.finished(job) \
                and "--rerun" not in line:
            # The tree's unfinished job is started again, as a rerun of a
            # stopped or killed arm does (#265).
            line += " --rerun"
        if verb == "propose":
            done = chain.execute(arm, tree, env, line)
            if done is not None and done.returncode != 0:
                return Failure("", _refuse(tree, line, done))
            continue
        if verb in ("derive", "displace") and plan is not None:
            draft = chain._draft_of(line)
        else:
            draft = ""
        done = chain.execute(arm, tree, env, line)
        if done is None:
            raise Stopped(f"{job or line}: the run was stopped")
        if done.returncode < 0 or done.returncode == INTERRUPTED:
            raise Stopped(f"{job or line}: the run was interrupted")
        if done.returncode != 0:
            text = (done.stdout + done.stderr).strip()[-300:]
            if verb in ("derive", "displace"):
                # `derive` refused the draft (a folder in its way, a blocked
                # path): this EC ends with the note (#323).
                raise Refused(f"{draft or job or line}: {text or 'refused'}")
            if verb == "run":
                # `run` refused the command, so the job never started: no
                # output, no failure. The next call starts it once the input
                # is fixed (#322). A run that started and whose program died
                # at once exits EXIT_JOB_BAD instead, and is a failure like
                # any other.
                if done.returncode == USAGE:
                    raise Refused(f"{job or line}: {text or 'refused'}")
                return _ended(view, job, text) or Failure(job, text or "failed",
                                                          kind="killed")
            if verb == "wait":
                ended = _ended(view, job)
                if ended is None:
                    shown = chain.job_end(view, job).status or "unknown"
                    raise Stopped(f"{job}: the wait stopped before it finished"
                                  f" ({text or shown})")
                return ended
            return Failure(job or line, _reason(view, job, text)
                           if job else text or "failed")
        if verb in ("derive", "displace") and plan is not None:
            chain.draft_geom(plan, tree, draft)
        if verb == "wait":
            ended = _ended(view, job)
            if ended is not None:
                return ended
    return None


def run_lines(arm, tree, env, view, plan, lines, preexisting) -> Failure | None:
    return drive(arm, tree, env, view, lines, preexisting, plan)


# --------------------------------------------------------------------------
# One tier's steps
# --------------------------------------------------------------------------

def write_set(arm, tree, env, view, document: dict, candidate: dict) -> str | None:
    """Write Candidate N's partner set into its own folder, once.

    A wider region renumbers the Candidates, so a rank's set may now be a
    different one: a set whose changes are not this Candidate's is written
    again (#367)."""
    path = Path(tree) / f"c{candidate['rank']}" / "set.json"
    if path.is_file():
        try:
            held = bondset.read(path)
        except (OSError, bondset.SetFileError):
            held = None
        if held is not None and held.get("changes") == candidate.get("changes"):
            return None
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (f"orcamon propose --pick {candidate['rank']} --candidates "
            f"candidates.json --out c{candidate['rank']}/set.json")
    return drive(arm, tree, env, view, [line], _preexisting(tree))


def dock(arm, tree, env, document: dict, candidate: dict, cores: int,
         preexisting: set) -> str | None:
    """The conformer searches and one docking for the Start pool, resumable
    from the jobs. The docking's solvent is the run's. A docking DOCKER's
    topology check emptied is docked once more without the check (#297)."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="push")
    for attempt in range(2):
        lines = chain._plan_prefix(plan)
        if not lines:
            return None
        failure = drive(arm, tree, env, plan.view, lines, preexisting, plan)
        if failure is None:
            return None
        retry = (attempt == 0
                 and plan.view.flagged(plan.dock, "docker_topology"))
        if not retry:
            return failure
    return None


def push_candidate(arm, tree, env, document: dict, candidate: dict, cores: int,
                   preexisting: set) -> Report:
    """One Candidate's chains through the push tier, on every EC its docking
    kept, one step at a time so a cut call resumes. A failed job ends only its
    own EC's chain, and so does a refused one; the notes are returned
    together (#316, #323). A stop that ends the command is in `stop`, with
    the notes taken before it."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="push")
    plan.pal = ""      # the push tier's small optimisations are single-core
    numbers = ec_numbers(plan, plan.dock)
    report = Report()
    for number in numbers:
        ec = f"c{candidate['rank']}/ec-{number}"
        (Path(tree) / ec).mkdir(parents=True, exist_ok=True)
        try:
            chain.clear_finished_failure(plan.view, tree, ec)
            record = chain.read_failure(tree, ec)
            if record is not None and chain.gstep_abort(plan.view, record["job"]):
                # ORCA could not impose the push's constraints; the same
                # input cannot, so this EC is not retried (#334).
                continue
            for _attempt in range(60):
                # A record whose job no longer shows an ORCA error names
                # nothing, so the next failure in this EC is recorded and
                # named (#323).
                chain.clear_finished_failure(plan.view, tree, ec)
                lines = chain._chain(plan, ec, number)
                if not any(line.startswith(("orcamon ", "mv "))
                           for line in lines):
                    break
                failure = drive(arm, tree, env, plan.view, lines, preexisting,
                                plan)
                if failure is None:
                    continue
                if failure.job and failure.kind == "failed":
                    if chain.restore_unheld(tree, failure.job):
                        # The held redo was refused: the unheld step is back,
                        # and the chain goes on without the guard (#284).
                        continue
                    chain.write_failure(tree, ec, failure.job, failure.reason)
                report.failures.append(failure)
                break
        except Refused as refusal:
            report.refusals.append(str(refusal))
        except Stopped as stop:
            report.stop = str(stop)
            break
    return report


def push_states(arm, tree, document: dict, candidates: list, cores: int) -> dict:
    """Each Candidate's push peak per EC, whether its push reached the
    product, and the same per start, read from the jobs that hold both. An
    EC's peak is the highest of s1..sN minus S, in kJ/mol; the Candidate's is
    its best start's, the lowest (#316). Each start's `top` is that highest
    point itself, in Eh: the one number comparable across starts and across
    Candidates, whose S differ. It and whether the start's Target complex
    holds the product give the push-chosen order (#351)."""
    states = {}
    for candidate in candidates:
        # A Candidate with no encounter complex on disk holds no push job, so
        # it costs no reader and no plan: a screen's render stays independent
        # of how many Candidates the document holds (#343).
        if not any((Path(tree) / f"c{candidate['rank']}").glob("ec-*")):
            states[candidate["rank"]] = {"peak": None, "top": None,
                                         "reached": False, "peaks": {},
                                         "starts": []}
            continue
        plan = plan_for(arm, tree, document, candidate, cores, stage="push")
        numbers = ec_numbers(plan, plan.dock)
        peaks, starts = {}, []
        for number in numbers:
            ec = f"c{candidate['rank']}/ec-{number}"
            profile = plan.push_profile(ec)
            peak = ((max(profile[1:]) - profile[0]) * EH_TO_KJ_PER_MOL
                    if profile else None)
            top = max(profile[1:]) if profile else None
            if peak is not None:
                peaks[f"ec-{number}"] = peak
            source = plan.source(ec)
            reached = bool(plan.view is not None
                           and plan.view.finished(f"{ec}/target")
                           and plan.check(source, f"{ec}/target",
                                          f"{ec}/set.json") is True)
            starts.append({"number": number, "ec": f"ec-{number}",
                           "peak": peak, "top": top, "reached": reached})
        values = list(peaks.values())
        tops = [start["top"] for start in starts if start["top"] is not None]
        states[candidate["rank"]] = {
            "peak": min(values) if values else None,
            "top": min(tops) if tops else None,
            "reached": any(start["reached"] for start in starts),
            "peaks": peaks,
            "starts": starts,
        }
    return states


def starts_count(document: dict) -> int:
    """How many starts a Candidate's TS search takes, at least one (#351)."""
    return max(1, int(document.get("starts") or 1))


def ordered_starts(state: dict) -> list:
    """A Candidate's pushed starts, the push-chosen order: a start whose
    Target complex holds the product first, then the lowest absolute push
    top, ties to the pose number (#351)."""
    return sorted(state.get("starts") or [],
                  key=lambda start: (not start.get("reached"),
                                     start.get("top") is None,
                                     start.get("top") or 0.0,
                                     start["number"]))


def chosen_numbers(state: dict | None, count: int) -> list:
    """The pose numbers a Candidate's TS search takes: the first `count` in
    the push-chosen order (#351)."""
    return [start["number"] for start in ordered_starts(state or {})[:max(1, count)]]


def start_ts_started(tree, rank: int, number: int) -> bool:
    """Whether this start was entered into the TS tier: its NEB-TS or push
    fallback input was written, even if the program refused to run it."""
    base = Path(tree) / f"c{rank}" / f"ec-{number}"
    return (base / "ts" / "job.inp").is_file() \
        or (base / "push" / "ts" / "job.inp").is_file()


def report_numbers(plan: chain.Plan, candidate: dict,
                   state: dict | None) -> list:
    """The starts whose state the table and `--status` report: the chosen
    ones and any start a search actually entered. A pushed start that was
    never chosen is neither waiting nor `not searched` (#351)."""
    numbers = ec_numbers(plan, plan.dock)
    if not state:
        # A Candidate with EC folders but no push profile (a refused set, a
        # step not run) has no chosen order to filter by (#351, #352).
        return numbers
    chosen = set(chosen_numbers(state, starts_count(plan.run)))
    started = {number for number in numbers
               if start_ts_started(plan.tree, candidate["rank"], number)}
    return [number for number in numbers if number in chosen or number in started]


def _partner_bonds(document: dict) -> list:
    """Every partner's kept bond in the partners' one numbering."""
    index, _labels = bondset.numbering(document)
    return [tuple(sorted((index[(item["label"], first)],
                          index[(item["label"], second)])))
            for item in document["partners"] for first, second in item["bonds"]]


def candidate_product(document: dict):
    """A Candidate set's planned product as a graph: every partner bond kept
    unless the set breaks it, plus every formed bond."""
    clusters = cgr
    index, labels = bondset.numbering(document)
    before = set(_partner_bonds(document))
    after = set(before)
    for change in document["changes"]:
        pair = tuple(sorted(index[tuple(atom)] for atom in change["atoms"]))
        (after.add if change["kind"] == cgr.FORMED else after.discard)(pair)
    return clusters.product(labels, sorted(after))


def pose_reaction(document: dict, atoms, bonds=None):
    """The reaction a docking pose shows against the set's partners, or None
    when its bond graph is the partners' own. The pose's atoms may be in
    either partner's order; the order that differs least is taken, as
    `propose --resolve` reads one (#297, #353)."""
    from .edit import bonded_pairs

    observed = {tuple(sorted(pair)) for pair in
                (bonds if bonds is not None else bonded_pairs(atoms))}
    elements = [atom[0] for atom in atoms]
    best = None
    for order in (document["partners"], document["partners"][::-1]):
        if [element for item in order for element in item["elements"]] != elements:
            continue
        start, before = 0, set()
        for item in order:
            before |= {tuple(sorted((start + first, start + second)))
                       for first, second in item["bonds"]}
            start += len(item["elements"])
        formed = tuple(sorted(observed - before))
        broken = tuple(sorted(before - observed))
        if not formed and not broken:
            return None
        if best is None or len(formed) + len(broken) < len(best[0]) + len(best[1]):
            best = (formed, broken, order)
    if best is None:
        return None
    formed, broken, order = best
    return {"formed": formed, "broken": broken,
            "product": cgr.product(elements, sorted(observed)),
            "elements": elements, "order": [item["label"] for item in order]}


def _reaction_changes(document: dict, found: dict) -> dict:
    """A pose reaction's changed bonds as element pairs."""
    elements = found["elements"]
    return {"formed": sorted((elements[one], elements[other])
                             for one, other in found["formed"]),
            "broken": sorted((elements[one], elements[other])
                             for one, other in found["broken"])}


def docking_answer(plan: chain.Plan) -> dict | None:
    """The reaction a Start pool pose already shows that this Candidate's set
    plans, or None: a Candidate whose product matches a reacted pose reads
    `barrierless, product reached` and takes no TS search (#353)."""
    if plan.tree is None or plan.view is None:
        return None
    try:
        document = bondset.read(plan.tree / plan.set_path)
    except (OSError, bondset.SetFileError):
        return None
    product = candidate_product(document)
    for pose in pool_poses(plan):
        found = pose_reaction(document, pose.atoms)
        if found is not None and cgr.mapping(found["product"], product) is not None:
            return {**found, "pose": pose.index, "changes":
                    _reaction_changes(document, found)}
    return None


def docking_reactions(arm, tree, document: dict, plan=None) -> list:
    """Every reaction the Start pool shows that no Candidate's product
    matches, one entry per distinct reaction however many poses show it
    (#353). Each entry holds the pose numbers and the element pairs formed
    and broken."""
    if plan is None:
        candidates_list = document["candidates"]
        if not candidates_list:
            return []
        try:
            plan = plan_for(arm, tree, document, candidates_list[0], 1,
                            stage="push")
        except Exception:  # noqa: BLE001 -- no pool to read is no reaction
            return []
    if plan.tree is None:
        return []
    products = []
    for candidate in document["candidates"]:
        try:
            found = bondset.read(plan.tree / f"c{candidate['rank']}/set.json")
        except (OSError, bondset.SetFileError):
            continue
        products.append(candidate_product(found))
    document_set = None
    for candidate in document["candidates"]:
        try:
            document_set = bondset.read(plan.tree / f"c{candidate['rank']}/set.json")
            break
        except (OSError, bondset.SetFileError):
            continue
    if document_set is None:
        return []
    grouped: list = []
    for pose in pool_poses(plan):
        found = pose_reaction(document_set, pose.atoms)
        if found is None:
            continue
        if any(cgr.mapping(found["product"], product) is not None
               for product in products):
            continue
        for entry in grouped:
            if cgr.mapping(entry["reaction"]["product"], found["product"]) is not None:
                entry["poses"].append(pose.index)
                break
        else:
            grouped.append({"reaction": found, "poses": [pose.index],
                            "changes": _reaction_changes(document_set, found)})
    return grouped


def same_as_text(tree, ec: str):
    """The `same as` line a start that relaxed to an earlier Aligned EC
    recorded, or None. The second start stops there; no replacement runs
    (#351)."""
    try:
        text = (Path(tree) / ec / "same.as").read_text().strip()
    except OSError:
        return None
    return text or None


def write_same_as(tree, ec: str, earlier: int) -> str:
    """Record that this start relaxed to the Aligned EC of `ec-<earlier>`."""
    path = Path(tree) / ec / "same.as"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f"ec-{earlier}"
    path.write_text(text + "\n")
    return text


def _aligned_resolved(plan: chain.Plan, ec: str):
    """An Aligned EC mapped onto its Candidate's set, with its energy, or None
    when the geometry, its bonds or the set cannot be read."""
    document = plan.set_document(ec)
    if document is None or plan.view is None:
        return None
    atoms = (plan.view.reader.json("geom", f"{ec}/aligned", "--json")
             or {}).get("atoms") or []
    bonds = plan.view.reader.bonds(f"{ec}/aligned")
    energy = plan.view.energy(f"{ec}/aligned")
    if not atoms or bonds is None or energy is None:
        return None
    found = pool.resolve(document,
                         [tuple(atom) for atom in atoms], bonds)
    return None if found is None else (found, energy)


def aligned_same_as(plan: chain.Plan, number: int,
                    earlier=None) -> int | None:
    """The earlier start whose Aligned EC this one repeats under the pool's
    duplicate rule, or None: within 0.4 kJ/mol and 0.15 A of contacts (#351).
    Only an Aligned EC that is on disk is compared."""
    if plan.view is None:
        return None
    rank = plan.run.get("rank")
    prefix = f"c{rank}" if rank is not None else ""
    ec = f"{prefix}/ec-{number}" if prefix else f"ec-{number}"
    mine = _aligned_resolved(plan, ec)
    if mine is None:
        return None
    numbers = list(plan.numbers if earlier is None else earlier)
    for other in sorted(n for n in numbers if n != number):
        other_ec = f"{prefix}/ec-{other}" if prefix else f"ec-{other}"
        found = _aligned_resolved(plan, other_ec)
        if found is None:
            continue
        if pool.duplicates(mine[0], found[0], mine[1], found[1]):
            return other
    return None



def ts_candidate(arm, tree, env, document: dict, candidate: dict, cores: int,
                 preexisting: set, progress=None, starts=None,
                 count=None) -> Report:
    """One Candidate's TS tier: only the push-chosen starts run, `count` of
    them (default the document's `starts`), in the push-chosen order. A
    chosen start whose chain ends `job failed` hands over to the next
    shortlisted start; another reaction, a gate failure and the like end the
    Candidate at that start, and a barrierless product is its answer. A start
    that relaxed to an earlier start's Aligned EC stops as `same as ec-G`,
    with no replacement (#351). A failed NEB-TS goes to the fallback; any
    other failed job ends only its own start, as does a refused one, and the
    notes are returned together (#316, #323). A stop that ends the command is
    in `stop`, with the notes taken before it."""
    plan = plan_for(arm, tree, document, candidate, cores, stage="ts")
    plan.pal = chain.pal_keyword(cores, 1)
    report = Report()
    if docking_answer(plan) is not None:
        # A pool pose already shows this Candidate's product: its answer takes
        # no TS search (#353).
        return report
    all_numbers = list(starts) if starts is not None else ec_numbers(plan, plan.dock)
    count = max(1, int(count if count is not None else starts_count(document)))
    queue = all_numbers[:count]
    rest = [number for number in all_numbers if number not in queue]
    attempted = []
    while queue:
        number = queue.pop(0)
        ec = f"c{candidate['rank']}/ec-{number}"
        (Path(tree) / ec).mkdir(parents=True, exist_ok=True)
        started = [other for other in attempted
                   if start_ts_started(tree, candidate["rank"], other)]
        same = aligned_same_as(plan, number, earlier=started or attempted)
        if same is not None:
            write_same_as(tree, ec, same)
            attempted.append(number)
            continue
        attempted.append(number)
        failed_ts, failed_jobs = set(), {}
        try:
            chain.clear_finished_failure(plan.view, tree, ec)
            record = chain.read_failure(tree, ec)
            if record is not None and chain.gstep_abort(plan.view, record["job"]):
                # ORCA could not impose the push's constraints; the same
                # input cannot, so this EC is not retried (#334).
                break
            for _attempt in range(200):
                # A record whose job no longer shows an ORCA error names
                # nothing: the next failure in this EC is recorded and named
                # (#323).
                chain.clear_finished_failure(plan.view, tree, ec)
                lines = chain._chain(plan, ec, number,
                                     failed_ts=failed_ts,
                                     failed_jobs=failed_jobs)
                if not any(line.startswith(("orcamon ", "mv "))
                           for line in lines):
                    break
                failure = drive(arm, tree, env, plan.view, lines, preexisting,
                                plan, progress)
                if failure is None:
                    continue
                if failure.kind != "failed":
                    # A job killed from outside (a reboot, `orcamon stop`) is
                    # named but not recorded and its fallback is not tried:
                    # the next call runs it again (#323).
                    report.failures.append(failure)
                    break
                if failure.job == f"{ec}/ts":
                    # A NEB-TS with an ORCA error goes to the push fallback on
                    # the next pass. Its failure is recorded as this EC's
                    # first, so a fallback that never passes the gate still
                    # names the NEB's reason.
                    chain.write_neb_failure(tree, ec, failure.job, failure.reason)
                    chain.write_failure(tree, ec, failure.job, failure.reason)
                    failed_ts.add(ec)
                    continue
                if failure.job:
                    chain.write_failure(tree, ec, failure.job, failure.reason,
                                        keep_first=True)
                report.failures.append(failure)
                break
        except Refused as refusal:
            report.refusals.append(str(refusal))
            break
        except Stopped as stop:
            report.stop = str(stop)
            break
        if report.stop:
            break
        stage = candidate_stage(plan.view.reader, [ec])
        if stage == "barrierless, product reached":
            # The start's own answer: no other start is searched.
            break
        if stage == JOB_FAILED and rest:
            # A crash says nothing about the chemistry: hand over to the next
            # shortlisted start (#351).
            queue.append(rest.pop(0))
    return report


# --------------------------------------------------------------------------
# What the chain found
# --------------------------------------------------------------------------

def _endpoint(reader, ts_job: str, side: str):
    for job in (f"{ts_job}/{side}-2", f"{ts_job}/{side}"):
        if reader.exists(job) and reader.json("freqs", job, "--json") is not None:
            return job
    return None


def _energy(reader, job: str):
    rows = reader.scan_rows(job)
    return rows[-1].get("energy_eh") if rows else None


def passing(reader, ec: str, pairs) -> list:
    """Every TS job of the EC that passed the gate, NEB-TS first: the chain's
    gate decides, so the table and the scorer agree (#313)."""
    return _passing_ts(reader, ec, pairs)


def reaction_between(rc_elements, rc_bonds, pc_bonds):
    """A reaction read from two end geometries: the condensed graph, its
    reverse and the changed bonds as element pairs. None when the two ends
    do not hold the same atoms."""
    from . import graph as cgr

    if rc_elements is None or rc_bonds is None or pc_bonds is None:
        return None
    old = {tuple(sorted(pair)) for pair in rc_bonds}
    new = {tuple(sorted(pair)) for pair in pc_bonds}
    indices = ({atom for pair in old for atom in pair}
               | {atom for pair in new for atom in pair})
    if indices - set(range(len(rc_elements))):
        return None
    tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
    pairs = lambda items: sorted((rc_elements[i], rc_elements[j])
                                 for i, j in items)
    return {"graph": tree,
            # The same step read the other way, so a Candidate's condensed
            # graph matches whichever way its TS's IRC ran (#342).
            "reverse": cgr.cgr(rc_elements, pc_bonds, rc_bonds),
            "changes": {"formed": pairs(new - old), "broken": pairs(old - new)},
            "bonds": {"formed": sorted(new - old), "broken": sorted(old - new)},
            "elements": rc_elements}


def reaction_of(reader, ts_job: str):
    """A TS's observed reaction: its endpoints' condensed graph, and the
    changes as element pairs. None when an endpoint cannot be read."""
    rc, pc = _endpoint(reader, ts_job, "RC"), _endpoint(reader, ts_job, "PC")
    if rc is None or pc is None:
        return None
    rc_bonds, pc_bonds = reader.bonds(rc), reader.bonds(pc)
    rc_elements, pc_elements = reader.elements(rc), reader.elements(pc)
    if rc_elements is None or pc_elements is None \
            or len(rc_elements) != len(pc_elements):
        return None
    found = reaction_between(rc_elements, rc_bonds, pc_bonds)
    return None if found is None else {**found, "rc": rc, "pc": pc}


def final_energy(reader, job: str):
    """A job's final single point energy as `show` reads it, or None. This is
    the TS energy `orcamon barrier` uses: for a NEB-TS the last row of the
    NEB path is its product end, not its saddle (#342)."""
    document = reader.json("show", job, "--json") or {}
    energy = (document.get("job") or {}).get("energy_eh")
    return float(energy) if isinstance(energy, (int, float)) else None


def barrier(reader, ts_job: str, found: dict):
    """A TS's forward electronic barrier in kJ/mol, from
    `orcamon barrier TS RC PC`, or None."""
    document = reader.json("barrier", ts_job, found["rc"], found["pc"], "--json")
    try:
        return float(document["barrier"]["forward_kj_mol"])
    except (TypeError, KeyError, ValueError):
        return None


def _changed_bonds(reader, record: dict) -> dict | None:
    """The lengths, on a TS, of the bonds its observed reaction forms and
    breaks, grouped by the change and the two elements and sorted: the
    record's own atom numbers never enter, so two Candidates' TSs compare
    whatever their sets and however their atoms are numbered."""
    found = record["reaction"]
    groups: dict = {}
    for kind in ("formed", "broken"):
        for one, other in found["bonds"][kind]:
            value = reader.measure(record["job"], one, other)
            if value is None:
                return None
            label = tuple(sorted((found["elements"][one],
                                  found["elements"][other])))
            groups.setdefault((kind, label), []).append(value)
    return {key: sorted(values) for key, values in groups.items()}


def duplicate(reader, first: dict, other: dict) -> bool:
    """The chain's duplicate rule across Candidates: energy within
    0.4 kJ/mol, imaginary frequency within 5 cm-1, and every bond the
    observed reaction changes within 0.02 A. The caller compares only TSs
    of one observed reaction, and the bonds are matched by their change and
    their elements, not by either Candidate's set, so a TS that Candidates
    with different sets both found is one TS."""
    from .chain import HARTREE_KJ, ONE_DISTANCE, ONE_ENERGY, ONE_FREQUENCY

    if first.get("compared_energy") is None or other.get("compared_energy") is None:
        return False
    if abs(first["compared_energy"] - other["compared_energy"]) * HARTREE_KJ > ONE_ENERGY:
        return False
    if abs(first["imaginary"] - other["imaginary"]) > ONE_FREQUENCY:
        return False
    left, right = _changed_bonds(reader, first), _changed_bonds(reader, other)
    if left is None or right is None or left.keys() != right.keys():
        return False
    return all(len(left[key]) == len(right[key])
               and all(abs(one - two) <= ONE_DISTANCE
                       for one, two in zip(left[key], right[key]))
               for key in left)


def _species_graph(labels, bonds) -> "cgr.Graph":
    return cgr.graph(list(labels), [(one, other, "") for one, other in bonds])


def _molecule_signature(labels, bonds) -> tuple:
    """A cheap fingerprint before graph isomorphism: the elements, each
    atom's degree and the bond count. Two molecules whose fingerprints differ
    are different; equal ones are not necessarily alike (#339)."""
    degree = {index: 0 for index in range(len(labels))}
    for one, other in bonds:
        degree[one] = degree.get(one, 0) + 1
        degree[other] = degree.get(other, 0) + 1
    colours = cgr.colours(list(labels), [(one, other, "") for one, other in bonds])
    return (tuple(sorted(labels)), tuple(sorted(degree.values())), len(bonds),
            tuple(sorted(colours)))


def _hill_formula(labels) -> str:
    """A molecule's formula in the Hill order: C, H, then the rest by
    element name."""
    counts = {}
    for element in labels:
        counts[element] = counts.get(element, 0) + 1
    order = ([element for element in ("C", "H") if element in counts]
             + sorted(element for element in counts if element not in ("C", "H")))
    return "".join(element + (str(counts[element]) if counts[element] > 1 else "")
                   for element in order)


class Species:
    """A species at an IRC end: the multiset of molecules it holds, each
    molecule its connected bond graph with atoms unmapped (#339)."""

    __slots__ = ("molecules",)

    def __init__(self, molecules):
        self.molecules = tuple(
            (tuple(labels), tuple(sorted(tuple(sorted(pair)) for pair in bonds)))
            for labels, bonds in molecules)

    @property
    def key(self) -> str:
        """A stable key for a name a caller computes once per species."""
        return " | ".join(
            sorted(f"{_molecule_signature(labels, bonds)}:{_hill_formula(labels)}"
                   for labels, bonds in self.molecules))

    @property
    def formula(self) -> str:
        """The species' formula: its molecules' formulas, joined."""
        return " + ".join(sorted(_hill_formula(labels)
                                 for labels, _bonds in self.molecules))


def _same_molecule(one, other) -> bool:
    if _molecule_signature(*one) != _molecule_signature(*other):
        return False
    return cgr.mapping(_species_graph(*one), _species_graph(*other)) is not None


def _match_molecules(ones, others) -> bool:
    if not ones:
        return True
    head = ones[0]
    for position, other in enumerate(others):
        if _same_molecule(head, other) \
                and _match_molecules(ones[1:], others[:position] + others[position + 1:]):
            return True
    return False


def same_species(one, other, notes=None) -> bool:
    """Whether two species are the same multiset of molecules, by graph
    isomorphism. A comparison whose fingerprints agree but whose graphs do
    not is noted, so a mapping limit is never silently a "different"
    (#339, gate 5)."""
    if len(one.molecules) != len(other.molecules):
        return False
    if sorted(_molecule_signature(*molecule) for molecule in one.molecules) \
            != sorted(_molecule_signature(*molecule) for molecule in other.molecules):
        return False
    if _match_molecules(list(one.molecules), list(other.molecules)):
        return True
    if notes is not None:
        notes.append("a species comparison reached the graph's mapping limit "
                     "and read the two as different")
    return False


def _components(elements, bonds) -> list:
    """The molecule each connected component of a bond graph is."""
    neighbours = {index: set() for index in range(len(elements))}
    for one, other in bonds:
        neighbours[one].add(other)
        neighbours[other].add(one)
    seen, molecules = set(), []
    for start in range(len(elements)):
        if start in seen:
            continue
        stack, component = [start], []
        seen.add(start)
        while stack:
            atom = stack.pop()
            component.append(atom)
            for other in neighbours[atom]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        place = {atom: position for position, atom in enumerate(sorted(component))}
        labels = [elements[atom] for atom in sorted(component)]
        found = sorted((place[one], place[other]) for one, other in bonds
                       if one in place and other in place)
        molecules.append((tuple(labels), tuple(found)))
    return molecules


def species_of(elements, bonds) -> Species | None:
    """The species a geometry and its bond graph hold, or None when either
    cannot be read."""
    if elements is None or bonds is None:
        return None
    return Species(_components(elements, bonds))


def species_at(reader, job: str) -> Species | None:
    """The species an IRC end's job holds, or None when its geometry or
    bonds cannot be read."""
    return species_of(reader.elements(job), reader.bonds(job))


def reactant_species(document: dict) -> Species:
    """The reactants' species from the partners' own `elements` and `bonds`,
    as `candidate_graph` reads them (#339, gate 4)."""
    molecules = []
    for partner in document["partners"]:
        molecules.append((tuple(partner["elements"]),
                          tuple(sorted(tuple(sorted(pair))
                                       for pair in partner["bonds"]))))
    return Species(molecules)


def every_species(document: dict, records: list) -> list:
    """Each distinct species the table names, reactants first: what a caller
    needs to compute every name once (#339, gate 6)."""
    found = [reactant_species(document)]
    for record in records:
        for species in record.get("species") or ():
            if not any(same_species(species, other) for other in found):
                found.append(species)
    return found


def ts_records(arm, tree, document: dict, candidates: list, cores: int) -> list:
    """Every passing TS the selected Candidates' jobs hold, with its
    Candidate, its reaction, its two end species and its barrier, duplicates
    merged. A passing TS whose IRC ends cannot be read is kept with
    `unreadable`, so `TS found` counts it and the table still shows it
    (#339)."""
    from . import graph as cgr

    reader = chain.Reader(arm, tree)
    records = []
    for candidate in candidates:
        plan = plan_for(arm, tree, document, candidate, cores, stage="ts")
        for number in ec_numbers(plan, plan.dock):
            ec = f"c{candidate['rank']}/ec-{number}"
            changed = plan.set_pairs(ec)
            if not changed:
                continue
            for job in passing(reader, ec, changed):
                imaginary = reader.imaginary(job) or []
                stiff = chain.stiff_modes(imaginary)
                found = reaction_of(reader, job)
                base = {
                    "candidate": candidate, "ec": ec, "job": job,
                    # The TS's own final energy, not a NEB path's last image:
                    # the height is E(TS) - E(partners), as `barrier` reads it
                    # (#342).
                    "energy": final_energy(reader, job),
                    # What the duplicate rule compares: a job's last row, for
                    # a NEB-TS its path's last image. `energy` above is the
                    # TS's own, which would merge near-identical TSs that
                    # nothing shows are one saddle (#330).
                    "compared_energy": _energy(reader, job),
                    # The reaction mode is the stiffest, not whichever a
                    # job's block lists first; every mode is kept beside it
                    # (#336).
                    "imaginary": stiff[0]["cm1"] if stiff else 0.0,
                    "imaginary_modes": [mode["cm1"] for mode in imaginary],
                    "pairs": changed,
                }
                if found is None:
                    records.append({**base, "reaction": None, "species": None,
                                    "barrier": None, "unreadable": True})
                    continue
                rc = species_at(reader, found["rc"])
                pc = species_at(reader, found["pc"])
                record = {**base, "reaction": found, "species": (rc, pc),
                          "barrier": barrier(reader, job, found)}
                same_rows = [item for item in records
                             if item.get("reaction") is not None
                             and cgr.mapping(item["reaction"]["graph"],
                                             found["graph"]) is not None]
                merged = False
                for item in same_rows:
                    if duplicate(reader, item, record):
                        item.setdefault("duplicates", []).append(job)
                        merged = True
                        break
                if not merged:
                    records.append(record)
    return records


# --------------------------------------------------------------------------
# A Candidate's stage, in the scorer's words
# --------------------------------------------------------------------------

_NAMED_BOND = re.compile(r"([A-Z][a-z]?)\d+\u2013([A-Z][a-z]?)\d+")


def reacted_changes(ec: str, refusal: str) -> list:
    """A reacted EC's bond changes, as the Another reaction table lists a
    TS's: the element pairs the refusal names as formed and broken."""
    found = re.search(r"formed (.*?) and broke (.*)$", refusal)
    if found is None:
        # The one-bond reading, for a complex whose atoms are not in the
        # partners' order: `the encounter complex's O0–C3 is a bond ...`.
        one = re.search(r"complex's (\S+) is a bond", refusal)
        pairs = _NAMED_BOND.findall(one.group(1)) if one else []
        return [{"ts": f"{ec}/opt", "formed": [list(pair) for pair in pairs],
                 "broken": []}] if pairs else []
    return [{"ts": f"{ec}/opt",
             "formed": [list(pair) for pair in _NAMED_BOND.findall(found.group(1))],
             "broken": [list(pair) for pair in _NAMED_BOND.findall(found.group(2))]}]


def _change_pairs(document: dict) -> list:
    """Every changed bond's two atoms in the EC's numbering, in the set's
    order (the Reacting pair first)."""
    return [tuple(pair) for pair in document["resolved"]["changes"]]


def _final_energy(reader, job: str):
    """A job's final energy, or None when it has no readable energy."""
    rows = reader.scan_rows(job)
    if not rows:
        return None
    return rows[-1].get("energy_eh")


def _source(reader, ec: str, document):
    """The EC's start S, by the chain's own drift rule."""
    return chain.source_of(ec, document, reader.exists, reader.measure)


def _no_barrier(reader, ec: str, document):
    """The push profile's reason for `no barrier` when its highest energy is S
    or its last step, or None when the profile has an interior maximum, a
    step whose energy cannot be read, or no push step at all."""
    profile, step = [], 1
    while reader.exists(f"{ec}/push/s{step}"):
        profile.append(f"{ec}/push/s{step}")
        step += 1
    if not profile:
        return None
    jobs = [_source(reader, ec, document), *profile]
    energies = [_final_energy(reader, job) for job in jobs]
    if any(energy is None for energy in energies):
        return None
    top = max(range(len(energies)), key=lambda index: energies[index])
    if top not in (0, len(energies) - 1):
        return None
    if top == 0:
        return "the push profile's highest energy is S"
    return "the push profile's highest energy is its last step"


def _neb_edge(reader, job: str) -> bool:
    """The NEB path's highest image is its first or its last: the path
    reaches the product with no maximum."""
    if not reader.exists(job):
        return False
    document = reader.json("energies", job, "--json")
    if document is None or document.get("mode") != "neb":
        return False
    rows = document.get("rows") or []
    energies = [row.get("energy_eh") for row in rows]
    if not rows or any(energy is None for energy in energies):
        return False
    top = max(range(len(energies)), key=lambda index: energies[index])
    return top in (0, len(rows) - 1)


def _stable_endpoint(reader, ts_job: str, name: str):
    """The endpoint's bonds and elements, from its `-2` re-optimisation when
    it exists: None when the job is missing, keeps an imaginary mode of
    SOFT_MODE or more, or cannot be read."""
    job = None
    for candidate in (f"{ts_job}/{name}-2", f"{ts_job}/{name}"):
        if reader.exists(candidate):
            job = candidate
            break
    if job is None:
        return None
    imaginary = reader.imaginary(job)
    if imaginary is None or chain.stiff_modes(imaginary):
        return None
    bonds, elements = reader.bonds(job), reader.elements(job)
    if bonds is None or elements is None:
        return None
    return job, bonds, elements


def _passing_ts(reader, ec: str, pairs):
    """Every TS job of the EC that passes the gate with the set's atoms: the
    NEB-TS and the push's fallback TS."""
    view = chain.View(reader)
    return [job for job in (f"{ec}/ts", f"{ec}/push/ts")
            if chain.gate(view, job, pairs)]


def _sibling(graph, siblings) -> str | None:
    """The in-scope entry of the pair whose reference CGR is `graph`, or None.
    A TS that does a sibling's reaction is "another reaction" naming it."""
    for sibling in siblings or []:
        if cgr.mapping(graph, sibling["graph"]) is not None:
            return sibling["id"]
    return None


def _element_changes(labels, rc_bonds, pc_bonds) -> dict:
    """The tree's bond changes as element pairs, for a TS that is not a hit."""
    rc = {tuple(sorted(pair)) for pair in rc_bonds}
    pc = {tuple(sorted(pair)) for pair in pc_bonds}

    def pairs(items):
        return sorted((labels[i], labels[j]) for i, j in items)

    return {"formed": pairs(pc - rc), "broken": pairs(rc - pc)}


def ec_stage(reader, ec: str, reference=None, reference_product=None,
             siblings=None, result=None):
    """One encounter complex's stage, or None when the chain had not reached a
    stage that can be named. The most advanced reachable stage wins.

    `result` builds the caller's own answer (`scorer._result(entry, ...)`);
    without it the answers are plain dicts holding the stage. `reference` and
    `reference_product` are the benchmark entry's graphs: without them a TS
    that read both endpoints is `hit`, since no reference says otherwise."""
    def answer(stage: str, **extra):
        if result is not None:
            return result(stage, **extra)
        return {"stage": stage, **extra}

    same = same_as_text(reader.tree, ec)
    if same:
        return answer(f"same as {same}")
    document = reader.set_document(ec)
    if document is None:
        refusal = reader.set_refusal(ec)
        if refusal:
            if chain.PRODUCT_REACHED in refusal:
                return answer("barrierless, product reached", reason=refusal)
            if chain.REACTED in refusal:
                return answer("another reaction", reason=refusal,
                              reached="built failed",
                              other_changes=reacted_changes(ec, refusal))
            return answer("built failed", reason=refusal)
        return None
    pairs = _change_pairs(document)
    reacting = list(pairs[0]) if pairs else None
    setpath = f"{ec}/set.json"
    candidates = []

    def offer(item):
        candidates.append(item)

    # A job still running or killed means nothing has ended this chain, so it
    # comes before every stage: the jobs around it say nothing yet (#316). A
    # caller that builds its own answer is the benchmark's scorer, whose arm
    # accounts for its failures in `run.json` and must keep its own stage: it
    # reads the recorded failure and sees no unfinished job (#322).
    failed = ended = fallback = None
    if result is None:
        failed, unfinished, ended, fallback = _chain_state(reader, ec)
        if unfinished is not None:
            return answer(NOT_FINISHED, job=unfinished["job"],
                          status=unfinished["status"])
        if failed is not None and _neb_concluded(reader, ec, failed["job"]):
            failed = None

    aligned = f"{ec}/aligned"
    constrained = f"{ec}/aligned-constrained"
    if reader.exists(aligned) and reader.exists(f"{ec}/opt") \
            and reader.match(f"{ec}/opt", aligned, setpath) is True:
        return answer("barrierless, product reached", reacting_pair=reacting)

    sources = [job for job in (aligned, constrained) if reader.exists(job)]
    target = f"{ec}/target"
    target_match = None
    if sources and reader.exists(target):
        answers = [reader.match(source, target, setpath) for source in sources]
        if any(value is True for value in answers):
            target_match = True
        elif any(value is False for value in answers):
            target_match = False
    if target_match is False:
        # A reverted Target complex is no stable product, unless a TS takes
        # the entry further: the NEB-TS to another minimum it reverted to, or
        # the push fallback's.
        offer(answer("no stable product", reacting_pair=reacting,
                     target=False, reason="the Target complex reverted"))
    # Only a NEB-TS that finished has said its path has no barrier, as the
    # chain reads it: a crashed one's partial path is no result (#316).
    if target_match is True and (ended is None or f"{ec}/ts" in ended) \
            and _neb_edge(reader, f"{ec}/ts"):
        return answer("barrierless, product reached", reacting_pair=reacting,
                      target=True)

    if target_match is False:
        # Only a Target complex that reverted to another minimum gets a
        # NEB-TS; one back at S, or a NEB-TS path with no barrier to that
        # minimum, sent the chain to the push fallback alone.
        elsewhere = all(reader.moved(source, target) is True for source in sources)
        named = (f"{ec}/ts", f"{ec}/push/ts") \
            if elsewhere and not _neb_edge(reader, f"{ec}/ts") else (f"{ec}/push/ts",)
    else:
        named = (f"{ec}/ts",)
    if (Path(reader.tree) / ec / "neb.concluded").is_file() \
            and f"{ec}/push/ts" not in named:
        # The NEB-TS crashed and the fallback answered for it: that TS job is
        # the one a gate failure names, whatever the Target complex held.
        named = (*named, f"{ec}/push/ts")
    passing = _passing_ts(reader, ec, pairs) if pairs else []
    # The fallback's jobs are the chain's only while its NEB-TS has not passed
    # or found no barrier, the case returned above: a retried NEB-TS can leave
    # an older killed fallback that no `--ts` will run again (#316).
    if fallback is not None and f"{ec}/ts" not in passing:
        return answer(NOT_FINISHED, job=fallback["job"],
                      status=fallback["status"])
    # Only a chain with no passing TS can end on a failed job (#322).
    if passing:
        failed = ended = None
    elif result is not None:
        failed = _recorded_failure(reader, ec)
        if failed is not None and _neb_concluded(reader, ec, failed["job"]):
            failed = None
    failed_job = failed["job"] if failed is not None else None
    ts_jobs = [job for job in named
               if reader.exists(job) and job != failed_job
               and (ended is None or job in ended)]
    if target_match is False:
        passing = [job for job in passing if job in named]
    if passing:
        best = answer("endpoints failed", reacting_pair=reacting,
                      ts=passing[0], target=target_match)
        for ts_job in passing:
            rc = _stable_endpoint(reader, ts_job, "RC")
            pc = _stable_endpoint(reader, ts_job, "PC")
            if rc is None or pc is None:
                continue
            _rc_job, rc_bonds, rc_elements = rc
            _pc_job, pc_bonds, pc_elements = pc
            if len(rc_elements) != len(pc_elements):
                # The two complexes are one system in the same atom order; a
                # different count cannot share one condensed graph.
                continue
            tree = cgr.cgr(rc_elements, rc_bonds, pc_bonds)
            if reference is None or cgr.mapping(tree, reference) is not None:
                return answer("hit", reacting_pair=reacting, ts=ts_job,
                              product_graph_matches=(None if reference is None
                                                     else True),
                              target=target_match)
            if rank("another reaction") > rank(best["stage"]):
                matches = (None if reference_product is None else
                           cgr.mapping(cgr.product(pc_elements, pc_bonds),
                                       reference_product) is not None)
                best = answer("another reaction", reacting_pair=reacting,
                              ts=ts_job, product_graph_matches=matches,
                              sibling=_sibling(tree, siblings), target=target_match,
                              other_changes=[{"ts": ts_job,
                                              **_element_changes(rc_elements, rc_bonds,
                                                                 pc_bonds)}])
        offer(best)
    elif failed is not None:
        # A chain that ended on a failed job without a passing TS is job
        # failed, whatever its other jobs reached: never gate failed or no
        # stable product (#321). Its `ts` is the TS job that ended it, when
        # one did.
        return answer(JOB_FAILED, job=failed["job"],
                      reason=failed["reason"] or "failed",
                      ts=(failed["job"]
                          if failed["job"].endswith("/ts") else None))
    elif ts_jobs:
        reason = _no_barrier(reader, ec, document) if target_match is True else None
        if reason is not None:
            offer(answer("no barrier", reacting_pair=reacting,
                         target=target_match, reason=reason, ts=ts_jobs[0]))
        else:
            offer(answer("gate failed", reacting_pair=reacting,
                         target=target_match, reason="no TS passed the gate",
                         ts=ts_jobs[0]))
    if not candidates:
        return None
    return max(candidates, key=lambda item: rank(item["stage"]))


def _neb_concluded(reader, ec: str, job: str) -> bool:
    """Whether the push fallback concluded this EC after its NEB-TS failed,
    so that failure is not the EC's stage (the job's record stays for the
    table)."""
    if not job.endswith("/ts") or not (Path(reader.tree) / ec / "neb.concluded").is_file():
        return False
    return True


def _recorded_failure(reader, ec: str) -> dict | None:
    """The scorer's reading of a failed job: the EC's record, while its job is
    still there and did not finish. The benchmark's arm records the failures
    it accepts in `run.json` and `job.failed` (#322)."""
    found = chain.read_failure(reader.tree, ec)
    if found is not None and reader.exists(found["job"]) \
            and _job_status(reader, found["job"]) != "finished":
        return found
    return None


def _job_status(reader, job: str) -> str:
    """A job's status word from `show`, or "absent" when it cannot answer."""
    document = reader.json("show", job, "--json") or {}
    return ((document.get("job") or {}).get("status")) or "absent"


def _chain_state(reader, ec: str) -> tuple:
    """How an EC's own chain jobs stand, each classified by `chain.job_end`:
    `(failed, unfinished, finished, fallback)`. `failed` is the first job, in
    chain order, whose output shows an ORCA error; `unfinished` the furthest
    job outside the push fallback that is running or was killed, wherever it
    sits (then `failed` is not the EC's answer); `finished` the set of
    finished jobs; `fallback` the furthest such job of the push fallback,
    which `ec_stage` weighs once it knows whether the NEB-TS passed. A failure
    record may add a reason, never change what the job says (#323)."""
    view = chain.View(reader)
    ends = [(job, chain.job_end(view, job)) for job in _chain_jobs(reader, ec)]
    record = chain.read_failure(reader.tree, ec)
    finished = {job for job, end in ends if end.kind == "finished"}
    unfinished = fallback = None
    for job, end in reversed(ends):
        if end.kind not in ("running", "killed"):
            continue
        state = {"job": job, "status": end.status}
        if job != f"{ec}/push/ts" and not job.startswith(f"{ec}/push/ts/"):
            unfinished = state
            break
        fallback = fallback or state
    failed = None
    for job, end in ends:
        if end.kind == "failed":
            reason = end.reason or (record["reason"] if record is not None
                                    and record["job"] == job else "")
            failed = {"job": job, "reason": reason or "failed"}
            break
    return failed, unfinished, finished, fallback


# The chain's own jobs under an EC, in the order the chain reaches them.
_JOB_PLACES = {"opt": 0, "aligned-constrained": 2, "aligned": 3, "target": 5,
               "ts": 6, "push/ts": 7}
_ENDPOINTS = ("irc", "RC", "PC", "RC-2", "PC-2")
_STEP_DIRS = (("align", 1), ("push", 4))


def _job_place(job: str, ec: str) -> tuple:
    """Where a chain job sits in its EC's chain, for ordering a scan."""
    rest = job[len(ec) + 1:]
    if rest in _JOB_PLACES:
        return (_JOB_PLACES[rest], 0)
    parts = rest.split("/")
    for name, place in _STEP_DIRS:
        if len(parts) == 2 and parts[0] == name and re.fullmatch(r"s\d+", parts[1]):
            return (place, int(parts[1][1:]))
    for prefix, place in (("ts", 8), ("push/ts", 9)):
        if rest.startswith(prefix + "/") and rest[len(prefix) + 1:] in _ENDPOINTS:
            return (place, _ENDPOINTS.index(rest[len(prefix) + 1:]))
    return (10, 0)


def _chain_jobs(reader, ec: str) -> list:
    """The jobs the chain itself writes under an EC that hold an input, in
    chain order: `opt`, the align steps, `aligned-constrained`, `aligned`,
    `push/sN`, `target`, `ts`, `push/ts`, and the endpoints and their
    retries. Any other folder -- a job moved aside as `ts.crashed`, a
    superseded `-unheld-N` redo, a refused one -- is not the EC's (#323)."""
    names = list(_JOB_PLACES)
    names += [f"{prefix}/{side}" for prefix in ("ts", "push/ts")
              for side in _ENDPOINTS]
    for directory, _place in _STEP_DIRS:
        try:
            entries = (reader.tree / ec / directory).iterdir()
            names += [f"{directory}/{path.name}" for path in entries
                      if re.fullmatch(r"s\d+", path.name)]
        except OSError:
            continue
    jobs = [f"{ec}/{name}" for name in names if reader.exists(f"{ec}/{name}")]
    return sorted(jobs, key=lambda job: (_job_place(job, ec), job))


def _candidate_found(reader, ecs: list) -> dict | None:
    """A Candidate's furthest EC answer, or None when no EC reached a stage
    that can be named. `not finished` is no stage, but it outranks `job
    failed`, the lowest: a Candidate with a job still to run has not ended
    because another EC crashed (#316)."""
    def standing(found: dict) -> float:
        return 0.5 if found["stage"] == NOT_FINISHED else rank(found["stage"])

    best = None
    for ec in ecs:
        found = ec_stage(reader, ec)
        if found is None:
            continue
        if best is None or standing(found) > standing(best):
            best = found
    return best


def candidate_stage(reader, ecs: list) -> str | None:
    """A Candidate's stage: its furthest EC's, or None when no EC reached a
    stage that can be named."""
    found = _candidate_found(reader, ecs)
    return found["stage"] if found is not None else None


NOT_PUSHED = "not pushed: run --push to push it"
NOT_SEARCHED = "not searched"
ABOVE_CEILING = "above the ceiling"


def ts_started(tree, rank: int) -> bool:
    """Whether a `--ts` has entered Candidate `rank` into the TS tier: an
    NEB-TS or a push fallback was written under one of its ECs. It counts as
    searched even where the program refused to run it (#323)."""
    base = Path(tree) / f"c{rank}"
    return any(base.glob("ec-*/ts/job.inp")) or any(base.glob("ec-*/push/ts/job.inp"))


def _ts_ran(view, ecs: list) -> bool:
    """Whether any TS job of these ECs ran: its end is more than an input
    nobody ran."""
    return any(chain.job_end(view, job).kind not in ("absent", "never run")
               for ec in ecs for job in (f"{ec}/ts", f"{ec}/push/ts"))


def waits_for_a_search(plan: chain.Plan, tree, candidate: dict,
                       numbers: list) -> bool:
    """Whether a pushed Candidate has run no TS job and its chain has not
    ended: some chosen start's next step is still to do -- the Target complex
    or the TS job -- as for a refusal left it waiting. The table and
    `--status` read the same rule (#323)."""
    if plan.view is None:
        return False
    ecs = [f"c{candidate['rank']}/ec-{number}" for number in numbers]
    return not _ts_ran(plan.view, ecs) and _steps_left(plan, candidate, numbers)


def _steps_left(plan: chain.Plan, candidate: dict, numbers: list) -> bool:
    """Whether an EC of the Candidate, none of whose jobs failed, has a next
    step for the chain to run. A failed job is retried on the next call, but
    it has ended that EC, so it is no step left to do."""
    if plan.view is None:
        return False
    for number in numbers:
        ec = f"c{candidate['rank']}/ec-{number}"
        if plan.push_profile(ec) is None:
            continue
        lines = chain._chain(plan, ec, number)
        if any(line.startswith(("orcamon derive", "orcamon displace",
                                "orcamon run", "orcamon wait", "orcamon propose",
                                "mv "))
               for line in lines) \
                and _chain_state(plan.view.reader, ec)[0] is None:
            return True
    return False


def ran_ts(reader, ecs: list) -> str | None:
    """The first TS job of the ECs that ran, the NEB-TS before the fallback.
    `--status` names it when no stage answer does, a barrierless NEB-TS
    included (#322)."""
    view = chain.View(reader)
    for ec in ecs:
        for job in (f"{ec}/ts", f"{ec}/push/ts"):
            if chain.job_end(view, job).kind not in ("absent", "never run"):
                return job
    return None


def above_ceiling(document: dict, candidate: dict, tree) -> float | None:
    """A Candidate's reaction energy when it is over the folder's ceiling, on
    the value the table shows. The ceiling judges that value, so a Candidate
    pushed against the screen's partners can cross it once `reference.json`
    exists, and only its stage says why it gets no search."""
    ceiling = document.get("ceiling")
    if ceiling is None or one_consent(document):
        return None
    value = candidate_reaction_energy(document, candidate, read_reference(tree))
    return value if value is not None and value > ceiling else None


def above_ceiling_text(value: float) -> str:
    """The stage of a Candidate over the ceiling, and how to release it."""
    return (f"{ABOVE_CEILING}: {_number(value, '+')} kJ/mol; "
            "--ts --ceiling X searches it")


def _waiting_stage(document: dict | None, candidate: dict, tree) -> str:
    """The stage of a pushed Candidate with no search yet: over the ceiling
    no search will come, so it is not waiting for one."""
    value = None if document is None else above_ceiling(document, candidate, tree)
    return NOT_SEARCHED if value is None else above_ceiling_text(value)


def miss_stage(plan: chain.Plan, candidate: dict, numbers: list,
               pushed: bool = True, found=None, document: dict | None = None):
    """The stage a Candidate ended without a TS at, in the scorer's names,
    or the line for one that has not ended. A Candidate whose furthest answer
    is a job running or killed reads `not finished: <job> (<status>)`; then
    a pushed Candidate whose chain has run no TS and has steps to do reads
    `not searched`, even if another EC crashed, since a later call would
    still search it; then an EC that crashed reads `job failed: <job>
    (<reason>)`, before a stage an early EC could name. A Candidate whose
    chain shows no stage and that has no push peak was never pushed, as
    after a `--push` cut short: nothing of it failed (#323)."""
    ecs = [f"c{candidate['rank']}/ec-{number}" for number in numbers]
    for ec in ecs:
        same = same_as_text(plan.view.tree, ec)
        if same:
            return f"same as {same}"
    answered = docking_answer(plan)
    if answered is not None:
        return "barrierless, product reached"
    if found is None:
        found = _candidate_found(plan.view.reader, ecs)
    if found is not None and found["stage"] == NOT_FINISHED:
        return f"{NOT_FINISHED}: {found['job']} ({found['status']})"
    if pushed and waits_for_a_search(plan, plan.view.tree, candidate, numbers):
        return _waiting_stage(document, candidate, plan.view.tree)
    if found is not None and found["stage"] == JOB_FAILED:
        reason = " ".join(str(found.get("reason") or "failed").split())
        return f"{JOB_FAILED}: {found.get('job', '')} ({reason})"
    if found is not None:
        return found["stage"]
    if not pushed:
        return NOT_PUSHED
    # No stage and nothing crashed: only a chain with nothing left to do, and
    # a TS job that ran, has failed to build.
    return ("built failed" if _ts_ran(plan.view, ecs)
            and not _steps_left(plan, candidate, numbers)
            else _waiting_stage(document, candidate, plan.view.tree))


def changes_text(changes: dict) -> str:
    """A reaction's changes as "forms C–O · breaks O–H"."""
    words = []
    for kind, label in (("formed", "forms"), ("broken", "breaks")):
        counts = {}
        for first, second in changes.get(kind) or []:
            counts[(first, second)] = counts.get((first, second), 0) + 1
        for (first, second), number in sorted(counts.items()):
            bond = f"{first}\u2013{second}"
            if number > 1:
                bond += f" \u00d7{number}"
            words.append(f"{label} {bond}")
    return " \u00b7 ".join(words) or "no bonds change"


def _same_reaction(one: dict, other: dict) -> bool:
    return graph_mapping(one["reaction"]["graph"],
                         other["reaction"]["graph"]) is not None


def graph_mapping(one, other):
    from . import graph as cgr

    return cgr.mapping(one, other)


def candidate_graph(document: dict, candidate: dict):
    """A Candidate's own condensed graph of reaction, in the partners' one
    numbering, to compare with an observed reaction's."""
    from . import graph as cgr

    offsets = _partner_offsets(document)
    elements, before = [], set()
    for partner in document["partners"]:
        offset = offsets[partner["label"]]
        elements.extend(partner["elements"])
        before |= {tuple(sorted((offset + one, offset + two)))
                   for one, two in partner["bonds"]}
    after = set(before)
    for change in candidate["changes"]:
        pair = tuple(sorted(offsets[label] + index
                            for label, index in change["atoms"]))
        (after.add if change["kind"] == "formed" else after.discard)(pair)
    return cgr.cgr(elements, sorted(before), sorted(after))


def reaction_energy(document: dict, reaction: dict,
                   reference: dict | None = None):
    """An observed reaction's energy in kJ/mol: a Candidate's whose set is
    that reaction, taken against the screen's partner sum or `reference.json`
    (Decided at gates 4). None when no screened Candidate is, as when every
    IRC that reached it began from another set."""
    for candidate in document["candidates"]:
        if (candidate.get("screen") or {}).get("product_energy_kj") is None:
            continue
        graph = candidate_graph(document, candidate)
        if graph_mapping(graph, reaction["graph"]) is not None:
            return candidate_reaction_energy(document, candidate, reference)
        reverse = reaction.get("reverse")
        if reverse is not None and graph_mapping(graph, reverse) is not None:
            return candidate_reaction_energy(document, candidate, reference)
    return None


def _same_step(one, other) -> bool:
    left, right = one
    first, second = other
    return ((same_species(left, first) and same_species(right, second))
            or (same_species(left, second) and same_species(right, first)))


def reaction_groups(records: list) -> list:
    """The observed steps `records` hold, one group of distinct TSs each, in
    the order the first TS of each was found. A step is the unordered pair of
    its two end species, so a step and its reverse are one group; a TS whose
    IRC ends cannot be read is no step (#339)."""
    groups: list = []
    for record in records:
        species = record.get("species")
        if not species:
            continue
        for group in groups:
            if _same_step(group[0]["species"], species):
                group.append(record)
                break
        else:
            groups.append([record])
    return groups


# --------------------------------------------------------------------------
# The reference every TS is measured against: the separated partners
# --------------------------------------------------------------------------

REFERENCE_SCHEMA = 1
REFERENCE_LEVEL = "GFN2-xTB"


def refuse_unknown_sets(tree) -> None:
    """Refuse a `c<rank>/set.json` or `c<rank>/ec-<G>/set.json` this orcamon
    does not read, naming its schema. The chain's raw reads and the
    shortlist's read an unknown schema as `None`, which a tier would report
    as `not pushed`; a folder written by another schema is refused before a
    tier reads it (#286)."""
    tree = Path(tree)
    paths = [*sorted(tree.glob("c*/set.json")),
             *sorted(tree.glob("c*/ec-*/set.json"))]
    for path in paths:
        bondset.read(path)


def reference_path(tree):
    return Path(tree) / "reference.json"


def read_reference(tree) -> dict | None:
    """The folder's `reference.json`, or None when it holds none or cannot
    be read. `--status` and a re-render only read it (#338)."""
    try:
        data = json.loads(reference_path(tree).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != REFERENCE_SCHEMA \
            or not isinstance(data.get("energy_eh"), (int, float)) \
            or not isinstance(data.get("partners"), list):
        return None
    return data


def write_reference(tree, document: dict, partners: list) -> dict:
    """Write `reference.json`: each partner's source and energy, the level
    and solvent, and the sum the TS heights are measured from. It is written
    once, and a later call reads it (#338)."""
    data = {
        "schema": REFERENCE_SCHEMA,
        "level": REFERENCE_LEVEL,
        "solvent": document.get("solvent"),
        "partners": partners,
        "energy_eh": sum(float(partner["energy_eh"]) for partner in partners),
    }
    reference_path(tree).write_text(json.dumps(data, indent=1) + "\n")
    return data


def reference_wanted(tree) -> bool:
    """Whether the folder holds what a reference is made from: an optimised
    EC or a TS. `--screen` never makes one (#338)."""
    tree = Path(tree)
    for pattern in ("c*/ec-*/opt/job.out", "c*/ec-*/ts/job.out",
                    "c*/ec-*/push/ts/job.out"):
        if any(tree.glob(pattern)):
            return True
    return False


def crest_lowest(reader, job: str):
    """A CREST job's lowest conformer energy, read from the run's own
    `E lowest` (its report's final energy), or None when the job has none
    (#338)."""
    document = reader.json("show", job, "--json") or {}
    energy = (document.get("job") or {}).get("energy_eh")
    if not isinstance(energy, (int, float)):
        return None
    return float(energy)


def lowest_docked(reader, tree) -> float | None:
    """The lowest optimised encounter complex in the folder, in Eh: the
    lowest `c*/ec-*/opt` energy the tree holds. Only an optimisation that
    finished is a docked complex; a crashed one's last energy is no result
    (#338, #342)."""
    tree = Path(tree)
    view = chain.View(reader)
    energies = []
    for path in tree.glob("c*/ec-*/opt/job.out"):
        job = str(path.parent.relative_to(tree))
        if not view.finished(job):
            continue
        energies.append(_energy(reader, job))
    energies = [value for value in energies if value is not None]
    return min(energies) if energies else None


def height(energy_eh, reference: dict | None) -> float | None:
    """`energy_eh` on the common scale: E − E(separated partners), in
    kJ/mol. Negative values are allowed; None when the reference or the
    energy is missing (#338)."""
    if energy_eh is None or reference is None:
        return None
    total = reference.get("energy_eh")
    if not isinstance(total, (int, float)):
        return None
    return (energy_eh - total) * EH_TO_KJ_PER_MOL


def result_counts(tree, candidates: list, records: list) -> dict:
    """The three counts `--ts` prints and `explore.md`'s header carries, from
    one place: the Candidates that entered the TS tier, the distinct TSs that
    passed the gate, and the distinct observed reactions (#316)."""
    searched = sum(1 for candidate in candidates
                   if ts_started(tree, candidate["rank"]))
    return {"searched": searched, "ts": len(records),
            "reactions": len(reaction_groups(records))}


# The jobs whose recorded wall times a tier's `Stands at` adds up. A tier's
# minutes are the jobs' own, never the clock's, so two renders of one folder
# agree (#337).
_TIER_PATTERNS = {
    "screen": (),
    "push": ("c*/ec-*/opt/job.inp", "c*/ec-*/align/s*/job.inp",
             "c*/ec-*/aligned/job.inp", "c*/ec-*/aligned-constrained/job.inp",
             "c*/ec-*/push/s*/job.inp", "c*/ec-*/target/job.inp"),
    "ts": ("c*/ec-*/ts/job.inp", "c*/ec-*/ts/*/job.inp",
           "c*/ec-*/ts/irc/job.inp", "c*/ec-*/push/ts/job.inp",
           "c*/ec-*/push/ts/*/job.inp"),
}


def _screened_count(document: dict) -> int:
    return sum(1 for candidate in document["candidates"]
               if candidate["screen"] is not None)


def _tier(tree, counts: dict, document: dict) -> str:
    """The furthest tier the folder holds: `ts`, `push`, `screen` or `none`."""
    tree = Path(tree)
    if counts.get("searched") or counts.get("neb") or counts.get("ts") \
            or any(tree.glob("c*/ec-*/ts/job.inp")) \
            or any(tree.glob("c*/ec-*/push/ts/job.inp")):
        return "ts"
    if counts.get("pushed") or any(tree.glob("c*/ec-*/push/s1/job.inp")) \
            or any(tree.glob("dock/job.inp")) or any(tree.glob("dock-*/job.inp")):
        return "push"
    if _screened_count(document):
        return "screen"
    return "none"


def _recorded_minutes(reader, tree, patterns) -> float | None:
    """The jobs of one tier whose output recorded a wall time, added up in
    minutes; None when none recorded one. A reader that cannot answer adds
    nothing."""
    if reader is None:
        return None
    tree = Path(tree)
    total, found = 0.0, False
    # The patterns overlap: `ts/*/job.inp` already matches `ts/irc/job.inp`,
    # so a job once each (#342).
    jobs = {path.parent for pattern in patterns for path in tree.glob(pattern)}
    for folder in sorted(jobs):
        job = str(folder.relative_to(tree))
        document = reader.json("show", job, "--json") or {}
        wall = (document.get("job") or {}).get("wall_time_s")
        if isinstance(wall, (int, float)):
            total += wall
            found = True
    return total / 60.0 if found else None


def _minutes_text(minutes: float | None) -> str:
    if minutes is None:
        return ""
    if minutes < 90:
        return f", {minutes:.0f} min"
    return f", {minutes / 60:.1f} h"


def stands_at(document: dict, counts: dict, tree=None, reader=None) -> str:
    """`Stands at`: the furthest tier the folder holds, whether that tier is
    finished or how many of its targets are done, and the minutes its own
    jobs recorded (#337)."""
    if tree is None:
        return "Stands at: not read"
    tier = _tier(tree, counts, document)
    minutes = _minutes_text(_recorded_minutes(
        reader, tree, _TIER_PATTERNS.get(tier, ())))
    if tier == "ts":
        # "Searched" only means a TS input was written: the search is finished
        # when every searched Candidate's own jobs have ended, and otherwise
        # the line counts the ones not ended (#343).
        rows = counts.get("candidates") or []
        if isinstance(rows, dict):
            rows = list(rows.values())
        searched = [row["rank"] for row in rows
                    if ts_started(tree, row["rank"])]
        if reader is None:
            done, total = counts.get("searched", 0), counts.get("pushed", 0)
            return (f"Stands at: TS search, {done} of {total} Candidates "
                    f"searched{minutes}")
        view = chain.View(reader)
        open_searches = 0
        for rank in searched:
            base = Path(tree) / f"c{rank}"
            jobs = [job for ec in sorted(base.glob("ec-*"))
                    for job in _chain_jobs(reader, f"c{rank}/{ec.name}")
                    if "/ts" in job]
            if any(chain.job_end(view, job).kind
                   in ("running", "killed", "never run") for job in jobs):
                open_searches += 1
        if not open_searches:
            return f"Stands at: TS search finished{minutes}"
        return (f"Stands at: TS search, {open_searches} of {len(searched)} "
                f"Candidates not ended{minutes}")
    if tier == "push":
        done, total = counts.get("pushed", 0), counts.get("kept", 0)
        if total and done >= total:
            return f"Stands at: push finished{minutes}"
        return f"Stands at: push, {done} of {total} Candidates pushed{minutes}"
    if tier == "screen":
        done = _screened_count(document)
        total = len(document["candidates"])
        if done >= total:
            return f"Stands at: screen finished{minutes}"
        return f"Stands at: screen, {done} of {total} Candidates screened{minutes}"
    return "Stands at: screen not run"


def _level_line(document: dict) -> str:
    solvent = document.get("solvent")
    medium = f"ALPB({solvent})" if solvent else "gas phase"
    return f"GFN2-xTB, {medium} \u00b7 exploratory, not a result"


def _bounds_line(document: dict) -> str:
    bounds = document.get("bounds") or {}
    ceiling = document.get("ceiling")
    line = (f"Bounds: form {bounds.get('max_form', 0)}, "
            f"break {bounds.get('max_break', 0)}")
    if ceiling is not None:
        return line + f" \u00b7 ceiling {round(ceiling, 1):+g}"
    if one_consent(document):
        return line + " \u00b7 ceiling none"
    return line + f" \u00b7 ceiling +{DEFAULT_CEILING} (default)"


def _kept_count(document: dict, counts: dict, tree=None) -> int:
    """The funnel's `under the ceiling`: the stored ceiling's count, or -- on
    a folder a `--screen` has only just written -- the recommended default's,
    the same one the screen prints (#337)."""
    if document.get("ceiling") is not None or one_consent(document):
        return counts["kept"]
    return len(kept(document, DEFAULT_CEILING, bool(document["open_shell"]),
                    read_reference(tree) if tree is not None else None))


def summary_head(document: dict, counts: dict, tree=None, reader=None,
                 reference: dict | None = None,
                 reference_note: str | None = None,
                 first_steps: int | None = None,
                 reference_due: bool = False) -> list:
    """`explore.md`'s head: the partners, the level and solvent, the bounds
    and ceiling, where the folder stands, the funnel and counts that `--ts`
    prints, and the reference the TS heights are measured from (#337,
    #338)."""
    title = " + ".join(partner.get("smiles") or "?"
                       for partner in document["partners"])
    # The funnel counts what the folder has reached, so a ceiling lowered
    # after a push cannot read "under the ceiling 0 -> pushed 1" (#343).
    kept = max(_kept_count(document, counts, tree), counts.get("pushed", 0))
    lines = [f"# {title}", _level_line(document), _bounds_line(document), "",
             stands_at(document, counts, tree, reader),
             (f"Candidates {counts['candidate_count']} \u2192 "
              f"stable {counts['stable']} \u2192 "
              f"under the ceiling {kept} \u2192 "
              f"pushed {counts['pushed']} \u2192 searched {counts['searched']}"),
             (f"First steps {first_steps} \u00b7 " if first_steps is not None else "")
             + f"TS found {counts['ts']} \u00b7 reactions {counts['reactions']}",
             ""]
    if reference is not None:
        value = None
        if reader is not None and tree is not None:
            value = height(lowest_docked(reader, tree), reference)
        lines.append(f"Reference: separated partners = 0 \u00b7 lowest docked "
                     f"complex {_number(value, '+')} kJ/mol "
                     "(electronic energy, no entropy)")
    elif reference_note:
        lines.append(f"Reference: not available: {reference_note}")
    elif reference_due:
        # The folder holds what a reference is made from, so saying it holds
        # nothing would be false (#343).
        lines.append("Reference: not made yet: --push or --ts makes it")
    else:
        lines.append("Reference: not made yet: no optimised encounter complex "
                     "or TS")
    lines.append("")
    return lines


class Step:
    """One observed step: the unordered pair of its IRC end species and every
    distinct TS that reached it. `state` is `first`, `later` or `not
    connected`; `no_change` marks a TS whose two ends are one species, which
    adds no route (#339)."""

    __slots__ = ("records", "ends", "energies", "height", "barrier",
                 "screen_kj", "no_change", "state", "parent", "product_end",
                 "number", "node")

    def __init__(self):
        self.records = []
        self.ends = ()
        self.energies = (None, None)
        self.height = None
        self.barrier = None
        self.screen_kj = None
        self.no_change = False
        self.state = "not connected"
        self.parent = None
        self.product_end = 1
        self.number = 0
        self.node = (0, 0)


def _step_key(step) -> tuple:
    record = step.records[0]
    return (record["job"], record["candidate"].get("rank", 0))


def _find_node(nodes, species, notes) -> int:
    for index, node in enumerate(nodes):
        if same_species(species, node, notes):
            return index
    nodes.append(species)
    return len(nodes) - 1


def _build_steps(reader, document: dict, records: list,
                 reference: dict | None, notes: list) -> list:
    """Every observed step, its ends and the facts the table prints. Every
    fact on a step line comes from one TS, the step's lowest-height one, so
    the line never mixes a height from one saddle with another's barrier or
    ends (#342)."""
    steps = []
    for group in reaction_groups(records):
        def measured(record):
            return height(record.get("energy"), reference)

        # By energy, not height: a height is blank with no reference, and E(TS)
        # orders them the same.
        group = sorted(group, key=lambda record: (record.get("energy") is None,
                                                  record.get("energy") or 0.0,
                                                  record["job"]))
        step = Step()
        step.records = group
        representative = group[0]
        step.ends = representative["species"]
        step.height = measured(representative)
        step.barrier = representative.get("barrier")
        rc = representative["reaction"]["rc"]
        pc = representative["reaction"]["pc"]
        step.energies = (_energy(reader, rc), _energy(reader, pc))
        for record in group:
            value = reaction_energy(document, record["reaction"], reference)
            if value is not None:
                step.screen_kj = value
                break
        step.no_change = same_species(step.ends[0], step.ends[1], notes)
        steps.append(step)
    return steps


def _route(steps, reactants, notes):
    """The species nodes, which are connected to the reactants, the BFS route
    tree that names a later step's parent, and the minimax headline: the
    lowest, over connected routes, of the route's highest TS height (#339)."""
    nodes = [reactants]

    def node_index(species):
        return _find_node(nodes, species, notes)

    edges = []
    for step in steps:
        if step.no_change:
            step.node = (node_index(step.ends[0]),) * 2
            continue
        u, v = node_index(step.ends[0]), node_index(step.ends[1])
        if u == v:
            step.no_change = True
            step.node = (u, u)
            continue
        step.node = (u, v)
        edges.append((step.height, _step_key(step), len(edges), step, u, v))
    edges.sort(key=lambda item: (item[0] is None, item[0] or 0.0,
                                 item[1], item[2]))

    reach = [False] * len(nodes)
    parent = [None] * len(nodes)
    depth = [0] * len(nodes)
    reach[0] = True
    queue = [0]
    while queue:
        here = queue.pop(0)
        for _weight, _key, _index, step, u, v in edges:
            if u == here:
                other = v
            elif v == here:
                other = u
            else:
                continue
            if reach[other]:
                continue
            reach[other] = True
            parent[other] = step
            depth[other] = depth[here] + 1
            queue.append(other)

    infinite = float("inf")
    dist = [infinite] * len(nodes)
    # The zero is a floor only when heights are positive; a route below the
    # partners has a negative maximum, so the reactants start at -infinity
    # (#342).
    dist[0] = -infinite
    for _round in range(len(nodes) + 1):
        changed = False
        for weight, _key, _index, step, u, v in edges:
            if weight is None:
                continue
            for first, second in ((u, v), (v, u)):
                if dist[first] == infinite:
                    continue
                candidate = max(dist[first], weight)
                if candidate < dist[second] - 1e-9:
                    dist[second] = candidate
                    changed = True
        if not changed:
            break
    return nodes, reach, parent, depth, dist


def _states(steps, reactants, nodes, reach, parent, depth, dist, notes) -> None:
    """Give each step its connection state, its parent and the end it reaches
    (#339, gates 8 and 11)."""
    for step in steps:
        u, v = step.node
        if step.no_change:
            if same_species(step.ends[0], reactants, notes):
                step.state, step.product_end = "first", 0
            elif reach[u] and parent[u] is not step:
                step.state, step.parent = "later", parent[u]
            elif reach[u]:
                step.state, step.parent = "later", None
                step.state = "not connected"
            else:
                step.state = "not connected"
            continue
        first0 = same_species(step.ends[0], reactants, notes)
        first1 = same_species(step.ends[1], reactants, notes)
        if first0 or first1:
            step.state, step.product_end = "first", (1 if first0 else 0)
            continue
        if not reach[u] and not reach[v]:
            step.state, step.product_end = "not connected", 1
            continue
        # The end whose route does not come through this step is the parent
        # side; the other end is the child the step reaches.
        parent_end = None
        for index, node in ((0, u), (1, v)):
            if reach[node] and parent[node] is not step:
                parent_end = index
                break
        if parent_end is None:
            step.state, step.product_end = "not connected", 1
            continue
        step.parent = parent[u if parent_end == 0 else v]
        step.state = "later"
        child = 1 - parent_end
        child_node = u if child == 0 else v
        parent_node = u if parent_end == 0 else v
        if dist[u] != float("inf") or dist[v] != float("inf"):
            best = max(dist[u], dist[v])
            candidates = [index for index, value in ((0, dist[u]), (1, dist[v]))
                          if value == best]
            if len(candidates) == 1:
                child = candidates[0]
        elif depth[child_node] < depth[parent_node]:
            # Equal headlines and no known height: the deeper end is the
            # child in the route tree.
            child = parent_end
        step.product_end = child


def _name(species, names) -> str:
    """The name the caller computed for `species`: the entry that is the same
    species by graph isomorphism, not merely the same fingerprint, so two
    species whose fingerprints collide keep their own names (#342)."""
    for candidate, name in names or ():
        if candidate is species or same_species(species, candidate):
            return name
    return species.formula


def _state_text(step) -> str:
    if step.state == "first":
        text = "first"
    elif step.state == "later":
        text = (f"later (step {step.parent.number})"
                if step.parent is not None and step.parent.number else "later")
    else:
        text = "not connected"
    if step.no_change:
        text += ", no change of bonds"
    return text


def _ordered_records(step) -> list:
    """A step's TSs, lowest height first: the order `_build_steps` set."""
    return list(step.records)


def _seed_paths(record) -> list:
    return [f"{record['ec']}/opt", record["job"],
            record["reaction"]["rc"], record["reaction"]["pc"]]


def _render_step(step, reference, names) -> list:
    left, right = step.ends
    changes = changes_text(step.records[0]["reaction"]["changes"])
    lines = [f"**Step {step.number}** `{_name(left, names)}` \u2192 "
             f"`{_name(right, names)}` \u00b7 {_state_text(step)} \u00b7 "
             f"{changes} \u00b7 "
             f"height {_number(step.height, '+')} kJ/mol \u00b7 "
             f"IRC-local {_number(step.barrier, '+')} kJ/mol", "",
             "| end | complex (kJ/mol) | screen (kJ/mol) |",
             "|---|---|---|"]
    for index, species in enumerate(step.ends):
        screen = ""
        # The screen's reaction energy is the product's, so it stands beside
        # the end this step reaches, whichever way its TS's IRC ran (#342).
        if index == step.product_end and step.screen_kj is not None:
            screen = f"{_number(step.screen_kj, '+')} (screen)"
        lines.append(f"| `{_name(species, names)}` | "
                     f"{_number(height(step.energies[index], reference), '+')} | "
                     f"{screen or _number(None)} |")
    lines += ["",
              "| TS | height (kJ/mol) | IRC-local (kJ/mol) | imaginary (cm-1) | candidate | seed set |",
              "|---|---|---|---|---|---|"]
    for record in _ordered_records(step):
        lines.append(
            f"| {record['job']} | "
            f"{_number(height(record.get('energy'), reference), '+')} | "
            f"{_number(record['barrier'], '+')} | "
            f"{', '.join(f'{mode:.2f}' for mode in record['imaginary_modes'])} | "
            f"c{record['candidate']['rank']} | "
            + ", ".join(f"`{path}`" for path in _seed_paths(record)) + " |")
    lines.append("")
    return lines


def _found_by_rank(records: list) -> dict:
    """The passing TS jobs each Candidate holds, the duplicate rule's merged
    jobs included. A failed EC line may name only one of these: a TS job that
    merely ran is no TS found (#343)."""
    found: dict = {}
    for record in records:
        found.setdefault(record["candidate"]["rank"], []).append(record["job"])
        for job in record.get("duplicates") or []:
            rank = int(job.split("/", 1)[0].lstrip("c"))
            found.setdefault(rank, []).append(job)
    return found


def render_table(document: dict, candidates: list, records: list,
                 misses: list, counts: dict, unsearched=None,
                 held=None, tree=None, reader=None, docking=None,
                 reference: dict | None = None,
                 reference_note: str | None = None,
                 names: list | None = None,
                 reference_due: bool = False) -> str:
    """`explore.md`: the head, then the products cheapest route first, each
    with its steps, their ends and every distinct TS; then the Candidates
    that ended without one per EC; then the refinement's next steps. A step
    is the unordered pair of its ends, marked first, later (naming its step)
    or not connected, and shows both ends' complex energies beside the
    screen's. Every TS shows its height above the separated partners beside
    its IRC-local barrier (#338, #339)."""
    notes: list = []
    reactants = reactant_species(document)
    steps = _build_steps(reader, document, records, reference, notes)
    nodes, reach, parent, depth, dist = _route(steps, reactants, notes)
    _states(steps, reactants, nodes, reach, parent, depth, dist, notes)
    first_steps = sum(1 for step in steps if step.state == "first")
    lines = summary_head(document, counts, tree, reader, reference,
                         reference_note, first_steps, reference_due)
    lines += ["Barriers are exploratory GFN2-xTB, E(TS) \u2212 E(RC) and every "
              "height is E(TS) \u2212 E(separated partners); \u0394G\u2021 has no "
              "standard-state term here because RC, TS and PC are one species each.",
              ""]
    groups: dict = {}
    for step in steps:
        if step.no_change and same_species(step.ends[0], reactants, notes):
            groups.setdefault(-1, []).append(step)
            continue
        node = step.node[step.product_end]
        groups.setdefault(node, []).append(step)
    product_nodes = [node for node in groups if node != -1]
    product_nodes.sort(key=lambda node: (
        0 if dist[node] != float("inf") else 1,
        dist[node] if dist[node] != float("inf") else 0.0,
        depth[node], nodes[node].key))
    first = 0
    for node in product_nodes:
        for step in sorted(groups[node],
                           key=lambda item: (item.height is None,
                                             item.height or 0.0,
                                             _step_key(item))):
            step.number = first + 1
            first += 1
    number = first
    for step in sorted(groups.get(-1, []), key=_step_key):
        step.number = number + 1
        number += 1

    lines += ["## Products, cheapest route first", ""]
    if not product_nodes and not groups.get(-1):
        lines += ["No reaction reached a product.", ""]
    for position, node in enumerate(product_nodes, 1):
        headline = None if dist[node] == float("inf") else dist[node]
        heading = f"### {position}. `{_name(nodes[node], names)}`"
        if headline is not None:
            heading += f" \u00b7 {_number(headline, '+')} kJ/mol"
        lines += [heading, ""]
        for step in sorted(groups[node],
                           key=lambda item: (item.height is None,
                                             item.height or 0.0,
                                             _step_key(item))):
            lines += _render_step(step, reference, names)
    if groups.get(-1):
        lines += [f"### No change of bonds: `{_name(reactants, names)}`", ""]
        for step in sorted(groups[-1], key=_step_key):
            lines += _render_step(step, reference, names)

    unreadable = [record for record in records if record.get("unreadable")]
    if unreadable:
        lines += ["## IRC ends not readable", "",
                  "Each TS's IRC end could not be read, so it is not connected.",
                  "",
                  "| TS | state | height (kJ/mol) | imaginary (cm-1) | candidate | seed set |",
                  "|---|---|---|---|---|---|"]
        for record in sorted(unreadable, key=lambda item: item["job"]):
            seed = [f"{record['ec']}/opt", record["job"]]
            lines.append(
                f"| {record['job']} | not connected | "
                f"{_number(height(record.get('energy'), reference), '+')} | "
                f"{', '.join(f'{mode:.2f}' for mode in record['imaginary_modes'])} | "
                f"c{record['candidate']['rank']} | "
                + ", ".join(f"`{path}`" for path in seed) + " |")
        lines.append("")

    lines += ["## Candidates with no TS, and why", ""]
    for candidate, stage in misses:
        if stage.startswith(NOT_FINISHED + ":"):
            lines.append(f"- c{candidate['rank']} {stage}")
        else:
            lines.append(f"- c{candidate['rank']} ended without a TS: {stage}")
    found_jobs = _found_by_rank(records)
    for row in counts.get("candidates") or []:
        jobs = found_jobs.get(row["rank"]) or []
        found = f" (TS found: {', '.join(jobs)})" if jobs else ""
        for entry in row.get("ec_stages") or []:
            lines.append(f"- {entry['ec']}: {entry['stage']}"
                         + (f": {entry['reason']}" if entry.get("reason") else "")
                         + found)
    if misses or any(row.get("ec_stages") for row in counts.get("candidates") or []):
        lines.append("")
    for candidate, note in held or []:
        lines.append(f"- c{candidate['rank']} {NOT_SEARCHED}: {note}")
    if held:
        lines.append("")
    for candidate, peak in unsearched or []:
        lines.append(f"- c{candidate['rank']} not searched: its push peak is "
                     f"{_number(peak, '+')} kJ/mol")
    if unsearched:
        lines.append("")
    if docking:
        lines += ["## Reactions seen while docking", ""]
        for entry in docking:
            poses = ", ".join(str(number) for number in entry["poses"])
            lines.append(f"- pose{'' if len(entry['poses']) == 1 else 's'} {poses}: "
                         f"{changes_text(entry['changes'])}")
        lines.append("")

    lines += ["## Next steps: refining a Seed set", ""]
    connected = [step for step in steps if step.state in ("first", "later")]
    connected.sort(key=lambda step: (step.height is None, step.height or 0.0,
                                     step.number))
    if not connected:
        lines += ["No connected step has a Seed set to refine.", ""]
    for step in connected:
        # Every TS of the step has its own Seed set and its own height, so a
        # second saddle is never hidden behind the first (#342).
        for record in _ordered_records(step):
            lines.append(
                f"- Step {step.number} (`{record['job']}`, height "
                f"{_number(height(record.get('energy'), reference), '+')} kJ/mol): "
                "refine with `ts-multilevel.md` from Seed set "
                + ", ".join(f"`{path}`" for path in _seed_paths(record)) + ".")
    if connected:
        lines.append("")
    for note in notes:
        lines.append(f"Note: {note}")
    if notes:
        lines.append("")
    return "\n".join(lines)


def _number(value, sign: str = "") -> str:
    if value is None:
        return "\u2014"
    return f"{value:{sign}.1f}"


def _ec_stages(reader, ecs: list) -> list:
    """Every EC of a Candidate that ended without a passing TS, with its
    stage and reason. `hit` is the one stage that has a TS, so it is left
    out; a `not finished` EC keeps its job and status as the reason (#337)."""
    found = []
    for ec in ecs:
        try:
            answer = ec_stage(reader, ec)
        except Exception:  # noqa: BLE001 -- one EC that cannot be read answers nothing
            continue
        if answer is None or answer["stage"] == "hit":
            continue
        entry = {"ec": ec, "stage": answer["stage"]}
        reason = answer.get("reason")
        if answer["stage"] == NOT_FINISHED:
            reason = f"{answer.get('job', '')} ({answer.get('status', '')})"
        if reason:
            entry["reason"] = " ".join(str(reason).split())
        found.append(entry)
    return found


def _route_counts(tree, document: dict, counts: dict) -> None:
    """The route's plan, scans, saddles, funnel and reactions on a status
    document. A folder with no `plan.json` is the old route's and gains
    nothing."""
    plan = read_plan(tree)
    if plan is None:
        return
    counts["plan"] = {
        "scans": len(plan.get("scans") or []),
        "poses": len(plan.get("poses") or []),
        "starts": plan.get("starts"),
        "ceiling": plan.get("ceiling"),
        "solvent": plan.get("solvent"),
    }
    counts["scans"] = counts["plan"]["scans"]
    counts["saddles"] = read_saddles(tree)
    counts["funnel"] = route_funnel(tree, document, plan)
    counts["reactions"] = len(route_groups(tree, document,
                                           counts["saddles"])["reactions"])
    counts["ts"] = len(counts["saddles"])
    counts["searched"] = len({
        scan["answer"] for scan in plan.get("scans") or []
        if (Path(tree) / "scans" / scan_folder_name(scan) / "ts-active").is_dir()})


def route_reacted_candidate(tree, document: dict, candidate: dict):
    """The reaction a pool pose already shows for this Candidate's set: the
    route's only source of `barrierless`."""
    from types import SimpleNamespace

    plan = SimpleNamespace(
        tree=Path(tree), set_path=f"c{candidate['rank']}/set.json",
        dock="dock", view=SimpleNamespace(tree=str(tree)))
    try:
        return docking_answer(plan)
    except Exception:  # noqa: BLE001 -- a pool that cannot be read is no answer
        return None


def route_status_row(tree, document: dict, plan: dict, candidate: dict) -> dict:
    """One Candidate's route row: its scans and guesses, its saddles and the
    stage its own set's chemistry reads."""
    rank = candidate["rank"]
    ranks = answer_ranks(tree, document, plan.get("scans") or [])
    scans = [scan for scan in plan.get("scans") or []
             if ranks.get(scan_folder_name(scan)) == rank]
    guesses = [scan for scan in scans
               if (Path(tree) / "scans" / scan_folder_name(scan)
                   / "ts-active").is_dir()]
    saddles = [record for record in read_saddles(tree)
               if ranks.get(record.get("scan"), record.get("answer")) == rank]
    if not guesses:
        stage = ("barrierless, product reached"
                 if route_reacted_candidate(tree, document, candidate)
                 is not None else "no peak")
    elif not saddles:
        stage = "gate failed"
    else:
        stages = []
        for record in saddles:
            marks = route_marks(tree, document, record)
            if not record.get("verified"):
                stages.append("unverified")
            elif marks["h_atom_lost"]:
                stages.append("H atom lost")
            elif marks["no_change"]:
                stages.append("no change")
            elif marks["hit"]:
                stages.append("hit")
            else:
                stages.append("another reaction")
        stage = ("hit" if "hit" in stages else stages[0] if stages
                 else "gate failed")
    first = saddles[0] if saddles else {}
    return {
        "rank": rank, "stage": stage, "scans": len(scans),
        "guesses": len(guesses), "saddles": len(saddles),
        "ts": first.get("job"), "imaginary_modes": first.get("imaginary_modes"),
    }


def read_status(tree, document: dict, arm=None, cores: int = 1,
                records: list | None = None, reader=None) -> dict:
    """The totals and each Candidate's state `--status` prints.

    A count is a result, not an attempt: `reached` counts the Candidates whose
    Target complex holds the product, by the same check `--push` prints.
    `searched`, `ts` and `reactions` are `result_counts`'s, the same three
    `--ts` prints and `explore.md`'s header carries (#316). Each Candidate's
    row names its rank, stage, reached flag, push peak per EC and its TS job;
    a tree read without an arm cannot give the job-derived fields (#313)."""
    tree = Path(tree)
    results = [candidate["screen"] for candidate in document["candidates"]
               if candidate["screen"] is not None]
    rows = {candidate["rank"]: {
        "rank": candidate["rank"], "stage": "not pushed", "reached": False,
        "push_peaks": {}, "ts": None, "ec_stages": []}
        for candidate in document["candidates"]}
    counts = {
        "candidates": rows,
        "candidate_count": len(document["candidates"]),
        "stable": sum(1 for result in results if result["stable"]),
        "unstable": sum(1 for result in results if not result["stable"]),
        "open_shell": sum(1 for result in results if result["open_shell"]),
        "screened": bool(results),
        "kept": 0, "pushed": 0, "reached": 0, "searched": 0, "ts": 0,
        "reactions": 0, "neb": 0,
    }
    ceiling = document.get("ceiling")
    if ceiling is not None or one_consent(document):
        counts["kept"] = len(chosen(
            document, ceiling, bool(document["open_shell"]),
            read_reference(tree)))
    pushed = []
    neb = 0
    for candidate in document["candidates"]:
        folder = tree / f"c{candidate['rank']}"
        ecs = sorted(folder.glob("ec-*")) if folder.is_dir() else []
        if not any((ec / "push" / "s1").is_dir() for ec in ecs):
            continue
        pushed.append(candidate)
        if any((ec / "ts" / "job.inp").is_file() for ec in ecs):
            neb += 1
    counts["pushed"] = len(pushed)
    counts["neb"] = neb
    _route_counts(tree, document, counts)
    if arm is None:
        counts["candidates"] = [rows[candidate["rank"]]
                                for candidate in document["candidates"]]
        counts.update(result_counts(tree, document["candidates"], []))
        return counts
    if reader is None:
        reader = chain.Reader(arm, tree)
    try:
        states = push_states(arm, tree, document, pushed, cores)
    except Exception:  # noqa: BLE001 -- a tree that cannot answer counts none
        states = {}
    counts["reached"] = sum(1 for state in states.values() if state["reached"])
    if states:
        # A pushed Candidate has a push peak, as `--push` and `--ts` count it,
        # not only a first push folder (#316).
        counts["pushed"] = sum(1 for state in states.values()
                               if state.get("peak") is not None)
    route_plan = read_plan(tree)
    for candidate in document["candidates"]:
        rank = candidate["rank"]
        if route_plan is not None:
            rows[rank] = route_status_row(tree, document, route_plan, candidate)
            continue
        row = rows[rank]
        row["reached"] = bool(states.get(rank, {}).get("reached"))
        row["push_peaks"] = states.get(rank, {}).get("peaks") or {}
        folder = tree / f"c{rank}"
        if not any(folder.glob("ec-*")):
            # No encounter complex of this Candidate is on disk, so there is
            # no chain to plan and no job to read: a screen's render costs the
            # same per candidate with jobs, not per Candidate (#343). A
            # reacted pool pose may still be its answer (#353), read only when
            # a docking job exists.
            answered = None
            if any((tree / "dock").glob("job.*")):
                try:
                    bare = plan_for(arm, tree, document, candidate, cores,
                                    stage="ts")
                    answered = docking_answer(bare)
                except Exception:  # noqa: BLE001 -- the same tree cannot be read
                    answered = None
            row["stage"] = ("barrierless, product reached"
                            if answered is not None else "not pushed")
            continue
        pushed_here = (states[rank].get("peak") is not None if rank in states
                       else any((ec / "push" / "s1").is_dir()
                                for ec in sorted(folder.glob("ec-*"))))
        try:
            # The TS tier's plan, so `waits_for_a_search` reads the step
            # after the Target complex (#322); a status line's stage does not
            # depend on the plan's stage otherwise.
            plan = plan_for(arm, tree, document, candidate, cores, stage="ts")
        except Exception:  # noqa: BLE001 -- the same tree cannot be read
            row["stage"] = NOT_SEARCHED if pushed_here else "not pushed"
            continue
        numbers = report_numbers(plan, candidate, states.get(rank))
        ecs = [f"c{rank}/ec-{number}" for number in numbers]
        found = _candidate_found(reader, ecs)
        # Every EC that ended without a passing TS, with its stage and its
        # reason: one EC's TS no longer hides another's failure (#337). The
        # table's section and this row read the same list.
        row["ec_stages"] = _ec_stages(reader, ecs)
        if found is not None:
            row["ts"] = found.get("ts")
        if not row["ts"]:
            # "any TS job that ran", whatever stage the EC ended at: a
            # barrierless NEB-TS ran too (#322).
            row["ts"] = ran_ts(reader, ecs)
        if row["ts"]:
            # Every imaginary mode the TS job holds, beside the reaction
            # mode the duplicate rule compares (#336).
            row["imaginary_modes"] = [mode["cm1"] for mode
                                      in reader.imaginary(row["ts"]) or []]
        # The same function as the table's miss lines, so a status row and the
        # table never disagree (#321, #323).
        stage = miss_stage(plan, candidate, numbers, pushed=pushed_here,
                           found=found, document=document)
        row["stage"] = "not pushed" if stage == NOT_PUSHED else stage
    if records is None:
        if route_plan is not None:
            records = []
        else:
            try:
                records = ts_records(arm, tree, document, pushed, cores)
            except Exception:  # noqa: BLE001 -- the same tree cannot be read
                records = []
    counts.update(result_counts(tree, document["candidates"], records))
    _route_counts(tree, document, counts)
    counts["candidates"] = [rows[candidate["rank"]]
                            for candidate in document["candidates"]]
    return counts


# The encounter complexes one Candidate has before its docking has run: the
# guest points the chain plans by default. A tier's per-Candidate default is
# measured on it, so the per-EC default is that divided by this (#340).
DEFAULT_ECS = chain.LOWEST_GUEST_POINTS


def measured_minutes(arm, tree, document: dict, pattern: str, default: float,
                     count: int, ecs: float | None = None) -> float:
    """A tier's estimated minutes for `count` Candidates, each with `ecs`
    encounter complexes: the mean, over the Candidates whose jobs of the tier
    have finished in this folder, of the wall time those jobs took together
    divided by the ECs they ran, times `count * ecs`. Until there are any it
    is `default` minutes a Candidate on `DEFAULT_ECS`, divided the same way,
    so a default run's estimate does not move (#340).

    `ecs` is the real count where the folder or the plan knows it, the
    default after `--screen`."""
    if ecs is None:
        ecs = DEFAULT_ECS
    reader = chain.Reader(arm, tree)
    per_ec = []
    for candidate in document["candidates"]:
        base = Path(tree) / f"c{candidate['rank']}"
        if not base.is_dir():
            continue
        seconds, measured, ecs_done = 0.0, False, set()
        for job in sorted(base.glob(pattern)):
            relative = str(job.parent.relative_to(tree))
            document_job = reader.json("show", relative, "--json") or {}
            wall = (document_job.get("job") or {}).get("wall_time_s")
            if isinstance(wall, (int, float)):
                seconds += wall
                measured = True
                found = re.match(rf"c{candidate['rank']}/(ec-\d+)/", relative)
                if found:
                    ecs_done.add(found.group(1))
        if measured:
            per_ec.append(seconds / 60.0 / max(1, len(ecs_done)))
    if not per_ec:
        return default / DEFAULT_ECS * count * ecs
    return sum(per_ec) / len(per_ec) * count * ecs
