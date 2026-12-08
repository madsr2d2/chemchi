"""Driver sets: the atom pairs a Candidate's grid drives, and the one
Candidate a plan grids for each set (ADR 0071).

A grid drives its Candidate's Drivers from its starts; the Candidate's other
changes are not driven. Two Candidates whose Drivers are the same atom pairs
scan the same coordinates, so a plan grids one of them: the Candidate that
breaks the weakest bonds (the summed Wiberg bond order of the bonds it breaks,
from one xtb single point per partner), then the lowest rank. A one-molecule
document's symmetry images are not gridded either; they already read as
images.

The key reads no geometry: a Transferred hydrogen (an H in both a formed and
a broken change) names its H, its acceptor and its donor; every other formed
bond between heavy atoms names its pair; with neither, the broken bonds
between heavy atoms name the set. Atoms are `(label, index)`.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from . import bondorders, pot_descriptors
from . import pot_records as exrecords
from . import graph as cgr
from .candidates import Candidates, as_candidates, candidate_needs_solvent, is_mapped
from .geometry import read_xyz

# The stage a Candidate with no grid of its own reads when a gridded
# Candidate holds its Driver set: `same Drivers as c<N>`.
SAME_DRIVERS = "same Drivers as"

# How long one partner's single point may take before its bond orders count
# as unread and the plan falls back to rank order.
SINGLE_POINT_TIMEOUT_S = 300.0

# The bond order a broken bond weighs when the partner's `wbo` file does not
# list it (xtb prints only orders above its own threshold).
UNLISTED_ORDER = 1.0


def _element(document: Candidates, atom: tuple) -> str:
    """The atom's element, or "" for an atom its partner does not hold."""
    for partner in document.partners or []:
        if partner["label"] == atom[0] and 0 <= atom[1] < len(partner["elements"]):
            return partner["elements"][atom[1]]
    return ""


def _pairs(candidate: dict, kind: str) -> list:
    return [tuple(sorted(tuple(atom) for atom in change["atoms"]))
            for change in candidate.get("changes") or [] if change["kind"] == kind]


def _hydrogen_ends(document: Candidates, pairs: list) -> dict:
    """Each hydrogen in `pairs`, mapped to the atoms it pairs with."""
    ends: dict = {}
    for pair in pairs:
        for first, second in (pair, pair[::-1]):
            if _element(document, first) == "H":
                ends.setdefault(first, []).append(second)
    return ends


def _heavy(document: Candidates, pairs: list) -> list:
    return [pair for pair in pairs
            if not any(_element(document, atom) == "H" for atom in pair)]


def driver_key(document: Candidates | dict, candidate: dict) -> tuple:
    """The Candidate's Driver set, as a sorted tuple that two Candidates
    driving the same atom pairs share."""
    document = as_candidates(document)
    formed, broken = _pairs(candidate, cgr.FORMED), _pairs(candidate, cgr.BROKEN)
    gains, losses = _hydrogen_ends(document, formed), _hydrogen_ends(document, broken)
    items = {("H", h, acceptor, donor) for h in set(gains) & set(losses)
             for acceptor in gains[h] for donor in losses[h]}
    items |= {("formed", *pair) for pair in _heavy(document, formed)}
    if not items:
        items = {("broken", *pair) for pair in _heavy(document, broken)}
    return tuple(sorted(items))


def bond_orders(binary: Path | str, tree: Path | str,
                document: Candidates | dict, solvent: str | None,
                env: dict) -> tuple[dict, list]:
    """Each partner's Wiberg bond orders, `{label: {(i, j): order}}`, from one
    GFN2 single point on its job's geometry in a throwaway folder; and a note
    for each partner whose orders could not be read."""
    document = as_candidates(document)
    found: dict = {}
    notes: list = []
    for partner in document.partners or []:
        label = partner["label"]
        partner_dir = Path(tree) / (partner.get("job") or f"partners/{label}")
        geometry = partner_dir / "job.xyz"
        atoms = read_xyz(geometry) if geometry.is_file() else None
        charge, unpaired = pot_descriptors.partner_state(
            partner_dir, partner.get("smiles") or "")
        orders = _single_point(binary, atoms, (charge, unpaired), solvent, env) if atoms else None
        if orders is None:
            notes.append(f"Driver sets: partner {label}'s bond orders could not be "
                         "read, so its Candidates are taken in rank order")
            continue
        found[label] = orders
    return found, notes


def _single_point(binary: Path | str, atoms: list, state: tuple,
                  solvent: str | None, env: dict) -> dict | None:
    charge, unpaired = state
    with tempfile.TemporaryDirectory(prefix="chemchi_orders_") as scratch:
        path = Path(scratch) / "partner.xyz"
        path.write_text(f"{len(atoms)}\n\n" + "".join(
            f"{element} {x:.8f} {y:.8f} {z:.8f}\n" for element, x, y, z in atoms))
        command = [str(binary), path.name, "--gfn", "2", "--sp",
                   "--chrg", str(charge), "--uhf", str(unpaired)]
        if solvent:
            command += ["--alpb", solvent]
        run_env = {**env, "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        try:
            subprocess.run(command, cwd=scratch, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True,
                           timeout=SINGLE_POINT_TIMEOUT_S, env=run_env)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return bondorders.read_wbo(Path(scratch) / "wbo", len(atoms))


def weakness(candidate: dict, orders: dict) -> float:
    """The summed bond order of the bonds the Candidate breaks within one
    partner whose orders were read; zero for a partner that has none."""
    total = 0.0
    for change in candidate.get("changes") or []:
        if change["kind"] != cgr.BROKEN:
            continue
        (label, first), (other, second) = change["atoms"]
        if label != other or label not in orders:
            continue
        total += orders[label].get((min(first, second), max(first, second)),
                                   UNLISTED_ORDER)
    return total


def eligible_candidates(document: Candidates | dict) -> tuple[list, int]:
    """The Candidates eligible to be gridded under the document's solvent, and
    how many solvent-only zwitterionic Candidates were skipped in gas phase."""
    document = as_candidates(document)
    all_candidates = exrecords.chosen(document)
    if document.solvent is not None:
        return all_candidates, 0
    kept = []
    skipped = 0
    for candidate in all_candidates:
        if candidate_needs_solvent(document, candidate):
            skipped += 1
        else:
            kept.append(candidate)
    return kept, skipped


def _dedup_products(ordered: list[dict],
                    expected_elements: dict[str, int]) -> list[dict]:
    """Keep the lowest-barrier Driver set for each distinct product graph."""
    from ..build import barrier

    seen: set[tuple] = set()
    kept: list[dict] = []
    for candidate in ordered:
        key = barrier.product_key(candidate, expected_elements)
        if key:
            if key in seen:
                continue
            seen.add(key)
        kept.append(candidate)
    return kept


def gridded(document: Candidates | dict, orders: dict,
            images: dict | None = None) -> tuple[list, dict]:
    """The Candidates a plan grids, ordered by predicted barrier, and each
    other Candidate that shares a gridded one's Driver set mapped to that
    one's rank. Symmetry images, gas-phase zwitterions, and higher-barrier
    duplicate-product Driver sets are neither gridded nor mapped."""
    from ..build import barrier, enumeration

    document = as_candidates(document)
    eligible, _skipped = eligible_candidates(document)
    if images is None:
        images = enumeration.symmetry_images(document)
    clean = [item for item in eligible if item["rank"] not in images]
    scores = ({} if is_mapped(document)
              else barrier.barrier_scores(document, clean))
    groups: dict[tuple, list[dict]] = {}
    for candidate in clean:
        groups.setdefault(driver_key(document, candidate), []).append(candidate)
    chosen: list[tuple[float, dict]] = []
    shared: dict = {}
    for members in groups.values():
        rep = min(
            members,
            key=lambda item: (round(weakness(item, orders), 6), item["rank"]),
        )
        rep_rank = rep["rank"]
        for item in members:
            if item["rank"] != rep_rank:
                shared[item["rank"]] = rep_rank
        group_score = min(scores.get(item["rank"], 0.0) for item in members)
        chosen.append((round(group_score, 6), rep))
    chosen.sort(key=lambda pair: (pair[0], pair[1]["rank"]))
    ordered = [rep for _score, rep in chosen]
    expected_elements: dict[str, int] = {}
    for partner in document.partners or []:
        for el in partner.get("elements") or []:
            expected_elements[el] = expected_elements.get(el, 0) + 1
    kept = (ordered if is_mapped(document)
            else _dedup_products(ordered, expected_elements))
    kept_ranks = {item["rank"] for item in kept}
    shared = {rank: target for rank, target in shared.items()
              if target in kept_ranks}
    return kept, shared


def same_drivers(document: Candidates | dict, gridded_ranks: set) -> dict:
    """Each Candidate with no grid of its own whose Driver set a gridded
    Candidate holds, mapped to the lowest such rank: what a reader shows for a
    Candidate the plan did not grid."""
    document = as_candidates(document)
    holder: dict = {}
    for candidate in sorted(document.candidates, key=lambda item: item["rank"]):
        if candidate["rank"] in gridded_ranks:
            holder.setdefault(driver_key(document, candidate), candidate["rank"])
    return {candidate["rank"]: holder[key]
            for candidate in document.candidates
            if candidate["rank"] not in gridded_ranks
            and (key := driver_key(document, candidate)) in holder}
