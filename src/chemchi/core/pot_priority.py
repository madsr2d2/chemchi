"""Barrier-priority ordering for a plan's Driver sets.

Each gridded Driver set is ranked before `pot ts` runs so the lowest-barrier
pathways are searched first and adaptive early stopping can exit once
discoveries dry up.

Step 1 (electronic and topological, before Aligned ECs) averages equal-weight
percentile ranks across the plan's Driver sets:
- `prep_cost`: cheapest broken-bond reorganization among Candidates sharing
  the Driver set (distinguishing multiple-bond reduction, strained 3- and
  4-membered ring cleavage and weak heteroatom bonds from unstrained C-C
  sigma cleavage);
- `has_neutral_product`: whether any Candidate sharing the Driver set yields
  all neutral closed-shell products;
- when GFN2-xTB `--vfukui` descriptors are available, Klopman-Salem frontier
  overlap (`p_fukui`) and electrostatic complementarity (`p_elec` from
  `-q_i * q_j`) over the Driver set's forming interactions (4-way average);
- otherwise, `roles_share` from perceived functional-group site roles as a
  no-xTB fallback (3-way average).

Step 2 (steric clash hinge, from built Aligned ECs) subtracts a soft penalty
when every start of a Driver set sits above `CLASH_THRESHOLD_KJ` relative to
the step's reference or is marked strained.
"""
from __future__ import annotations

import collections
import math
from dataclasses import dataclass
from pathlib import Path

from . import pot_descriptors
from . import pot_drivers as exdrivers
from . import graph as cgr
from .candidates import (
    Candidates,
    as_candidates,
    baseline_charge_separation,
    charge_separation,
)
from .pot_records import Reference
from .geometry import read_xyz
from .units import EH_TO_KJ_PER_MOL

_ELECTRON_PAIR = ("nucleophile", "H acceptor")
_DONOR_ELEMENTS = ("O", "N", "S")
_CARBONYL_GROUPS = frozenset({
    "ketone", "aldehyde", "ester", "amide", "carboxylic acid", "carboxylate",
    "carbonate", "acyl halide", "peroxy acid", "peroxycarboxylate",
})

# Multiple-bond order cutoff: a broken bond above this is treated as a pi-bond
# reduction rather than sigma cleavage.
_MULTIPLE_ORDER = 1.35

# Encounter-complex energy above separated partners before the steric hinge
# begins penalising a Driver set, its slope per kJ/mol, cap and strain add-on.
CLASH_THRESHOLD_KJ = 25.0
CLASH_SLOPE = 0.01
CLASH_CAP = 0.80
STRAINED_PENALTY = 0.25


def partner_sites(tree: Path | str, document: Candidates | dict) -> dict[str, list]:
    """Each partner's perceived reaction sites from `build.structure.reactivity`,
    mapped by partner label. A partner whose geometry or perception cannot be
    read maps to an empty list so planning never fails on a site read."""
    from ..build import structure

    document = as_candidates(document)
    sites: dict[str, list] = {}
    for partner in document.partners or []:
        label = partner["label"]
        partner_dir = Path(tree) / (partner.get("job") or f"partners/{label}")
        geometry = partner_dir / "job.xyz"
        if not geometry.is_file():
            sites[label] = []
            continue
        try:
            atoms = read_xyz(geometry)
            if not atoms:
                sites[label] = []
                continue
            smiles = partner.get("smiles") or ""
            charge, _unpaired = pot_descriptors.partner_state(partner_dir, smiles)
            result = structure.reactivity(atoms, charge, smiles or None, [])
            sites[label] = list(result.document.get("sites") or [])
        except Exception:
            sites[label] = []
    return sites


def _bond_cost(elements: list, pair: tuple[int, int], order: float,
               strained: bool, aromatic: bool = False) -> float:
    first, second = pair
    ea, eb = elements[first], elements[second]
    if aromatic:
        return 1.65
    if order > _MULTIPLE_ORDER:
        return 0.35
    if strained:
        return 0.45
    if "H" in (ea, eb):
        return 0.50 if (ea != "C" and eb != "C") else 0.75
    if ea == "C" and eb == "C":
        return 1.35
    if ea != "C" and eb != "C":
        return 0.45 * order
    return 0.90 * min(order, 1.2)


def _candidate_prep(candidate: dict, elements: dict[str, list],
                    orders: dict, strained: dict[str, set],
                    aromatic: dict[str, set] | None = None) -> float:
    total = 0.0
    for change in candidate.get("changes") or []:
        if change["kind"] != cgr.BROKEN:
            continue
        (la, first), (lb, second) = change["atoms"]
        if la != lb or la not in elements:
            total += 1.0
            continue
        pair = (min(first, second), max(first, second))
        order = orders.get(la, {}).get(pair, exdrivers.UNLISTED_ORDER)
        is_arom = bool(aromatic and pair in aromatic.get(la, ()))
        total += _bond_cost(elements[la], pair, order, pair in strained[la], is_arom)
    return total


def _candidate_complexity(candidate: dict,
                          elements: dict[str, list] | None = None) -> float:
    """Bond-change count discounting transferred hydrogens (each H in both a
    formed and a broken bond counts as one shuttle), with an extra penalty for
    3+ simultaneous heavy-atom cleavages."""
    h_formed: set[tuple[str, int]] = set()
    h_broken: set[tuple[str, int]] = set()
    heavy_broken = 0
    total = 0
    for change in candidate.get("changes") or []:
        kind = change.get("kind")
        if kind not in (cgr.FORMED, cgr.BROKEN):
            continue
        total += 1
        atoms = change.get("atoms") or []
        h_atoms = [
            (label, idx) for label, idx in atoms
            if elements and label in elements and idx < len(elements[label])
            and elements[label][idx] == "H"
        ]
        if kind == cgr.FORMED:
            h_formed.update(h_atoms)
        else:
            h_broken.update(h_atoms)
            if not h_atoms:
                heavy_broken += 1
    transferred = len(h_formed & h_broken)
    return float(total - transferred) + (1.5 if heavy_broken >= 3 else 0.0)


def _is_neutral(candidate: dict, baseline: int = 0) -> bool:
    products = candidate.get("products") or []
    return (bool(products)
            and all((prod.get("charge") or 0) == 0
                    and (prod.get("unpaired") or 0) == 0
                    for prod in products)
            and sum(charge_separation(prod.get("smiles") or "")
                    for prod in products) <= baseline)


class _RoleMatcher:
    """Driver-level role compatibility from each partner's perceived sites."""

    def __init__(self, document: Candidates, sites: dict[str, list]) -> None:
        self.elements = {p["label"]: p["elements"] for p in document.partners or []}
        self.adj: dict[str, dict[int, list[int]]] = {}
        for partner in document.partners or []:
            around: dict[int, list[int]] = {
                i: [] for i in range(len(partner["elements"]))}
            for first, second in partner.get("bonds") or []:
                around[first].append(second)
                around[second].append(first)
            self.adj[partner["label"]] = around
        self.site_of: dict[tuple[str, int], dict] = {}
        for label, found in sites.items():
            for site in found or ():
                for atom in site.get("atoms") or ():
                    self.site_of[(label, atom)] = site

    def _carbonyl_oxygen(self, label: str, index: int) -> bool:
        site = self.site_of.get((label, index))
        return (self.elements[label][index] == "O"
                and len(self.adj[label][index]) == 1
                and site is not None
                and site.get("group") in _CARBONYL_GROUPS)

    def _alpha_to_carbonyl(self, label: str, index: int) -> bool:
        elems, around = self.elements[label], self.adj[label]
        if not any(elems[nb] == "H" for nb in around[index]):
            return False
        return any(
            elems[carbon] == "C"
            and any(self._carbonyl_oxygen(label, ox) for ox in around[carbon])
            for carbon in around[index])

    def _roles(self, atom: tuple[str, int]) -> tuple[str, ...]:
        label, index = atom
        element = self.elements[label][index]
        site = self.site_of.get(atom)
        if site is None or element == "H":
            if element == "C" and self._alpha_to_carbonyl(label, index):
                return ("H donor",)
            return ()
        return tuple(site.get("roles") or ())

    def _driver_matches(self, item: tuple) -> bool:
        kind = item[0]
        if kind == "broken":
            return False
        if kind == "H":
            _, _h, acc, don = item
            dr, ar = self._roles(don), self._roles(acc)
            donor_ok = ("H donor" in dr
                        or self.elements[don[0]][don[1]] in _DONOR_ELEMENTS)
            return donor_ok and "H acceptor" in ar
        _, first, second = item
        ra, rb = self._roles(first), self._roles(second)
        sup_a = any(word in role for role in ra for word in _ELECTRON_PAIR)
        sup_b = any(word in role for role in rb for word in _ELECTRON_PAIR)
        acc_a = any("electrophile" in role for role in ra)
        acc_b = any("electrophile" in role for role in rb)
        return (sup_a and acc_b) or (sup_b and acc_a)

    def share(self, key: tuple) -> float:
        if not key:
            return 0.0
        return sum(1 for item in key if self._driver_matches(item)) / len(key)


def _percentile_ranks(values: dict[int, float],
                      higher_is_better: bool) -> dict[int, float]:
    """Map each key to a tie-averaged percentile rank in [0, 1] (1 = best)."""
    if not values:
        return {}
    count = len(values)
    if count == 1:
        return {next(iter(values)): 1.0}
    ordered = sorted(values.items(), key=lambda pair: pair[1],
                     reverse=not higher_is_better)
    out: dict[int, float] = {}
    start = 0
    while start < count:
        end = start
        while (end + 1 < count
               and math.isclose(ordered[end + 1][1], ordered[start][1],
                                rel_tol=1e-9, abs_tol=1e-12)):
            end += 1
        rank = (start + end) / 2.0 / (count - 1)
        for pos in range(start, end + 1):
            out[ordered[pos][0]] = rank
        start = end + 1
    return out


def _steric_penalty(aligned: list, ref_eh: float | None) -> float:
    """Soft hinge penalty for a Driver set whose Aligned ECs clash or strain."""
    if not aligned or ref_eh is None:
        return 0.0
    deltas = [(entry["energy_eh"] - ref_eh) * EH_TO_KJ_PER_MOL
              for entry in aligned if entry.get("energy_eh") is not None]
    excess = max(0.0, min(deltas) - CLASH_THRESHOLD_KJ) if deltas else 0.0
    strained = all(entry.get("strained", False) for entry in aligned)
    return min(CLASH_CAP, CLASH_SLOPE * excess) + (STRAINED_PENALTY if strained else 0.0)


def _driver_pair(item: tuple) -> tuple[tuple[str, int], tuple[str, int]] | None:
    kind = item[0]
    if kind == "H":
        return item[1], item[2]
    if kind == "formed":
        return item[1], item[2]
    return None


def _klopman_salem(key: tuple, descriptors: dict[str, dict]) -> tuple[float, float]:
    """Mean Klopman-Salem Fukui overlap and electrostatic complementarity
    (`-q_i * q_j`) over a Driver set's forming interactions."""
    if not key:
        return 0.0, 0.0
    fukui_sum = 0.0
    elec_sum = 0.0
    for item in key:
        pair = _driver_pair(item)
        if pair is None:
            continue
        (la, ia), (lb, ib) = pair
        da, db = descriptors.get(la), descriptors.get(lb)
        if da is None or db is None:
            continue
        fp_a, fm_a, q_a = da.get("fp"), da.get("fm"), da.get("charges")
        fp_b, fm_b, q_b = db.get("fp"), db.get("fm"), db.get("charges")
        if (fp_a is None or fm_a is None or q_a is None
                or fp_b is None or fm_b is None or q_b is None):
            continue
        if ia >= len(fp_a) or ib >= len(fp_b):
            continue
        fukui_sum += max(fm_a[ia] * fp_b[ib], fp_a[ia] * fm_b[ib])
        elec_sum += -(q_a[ia] * q_b[ib])
    return fukui_sum / len(key), elec_sum / len(key)


@dataclass(frozen=True)
class PriorityContext:
    """Partner bond orders, Driver-set membership, perceived sites, optional
    GFN2-xTB descriptors and built starts that priority scoring reads."""
    orders: dict
    shared: dict[int, int]
    sites: dict[str, list]
    aligned: list | None = None
    reference: Reference | None = None
    descriptors: dict[str, dict] | None = None


def _base_scores(document: Candidates, members: dict[int, list[dict]],
                 by_rank: dict[int, dict],
                 context: PriorityContext) -> dict[int, float]:
    elements = {p["label"]: p["elements"] for p in document.partners or []}
    strained = {p["label"]: exdrivers.small_ring_bonds(p.get("bonds") or [])
                for p in document.partners or []}
    aromatic = {p["label"]: exdrivers.aromatic_ring_bonds(p)
                for p in document.partners or []}
    baseline = baseline_charge_separation(document)
    prep_vals: dict[int, float] = {}
    neut_vals: dict[int, float] = {}
    nchg_vals: dict[int, float] = {}
    keys: dict[int, tuple] = {}
    for rank, group in members.items():
        prep_vals[rank] = min(
            _candidate_prep(cand, elements, context.orders, strained, aromatic)
            for cand in group)
        neut_vals[rank] = (1.0 if any(_is_neutral(cand, baseline)
                                      for cand in group) else 0.0)
        nchg_vals[rank] = min(_candidate_complexity(cand, elements)
                              for cand in group)
        keys[rank] = exdrivers.driver_key(document, by_rank[rank])

    p_prep = _percentile_ranks(prep_vals, higher_is_better=False)
    p_neut = _percentile_ranks(neut_vals, higher_is_better=True)
    p_nchg = _percentile_ranks(nchg_vals, higher_is_better=False)

    if context.descriptors is not None:
        fukui_vals: dict[int, float] = {}
        elec_vals: dict[int, float] = {}
        for rank, key in keys.items():
            f_val, e_val = _klopman_salem(key, context.descriptors)
            fukui_vals[rank] = f_val
            elec_vals[rank] = e_val
        p_fukui = _percentile_ranks(fukui_vals, higher_is_better=True)
        p_elec = _percentile_ranks(elec_vals, higher_is_better=True)
        return {
            rank: (p_prep[rank] + p_neut[rank] + p_nchg[rank]
                   + p_fukui[rank] + p_elec[rank]) / 5.0
            for rank in members
        }

    matcher = _RoleMatcher(document, context.sites)
    role_vals = {rank: matcher.share(key) for rank, key in keys.items()}
    p_role = _percentile_ranks(role_vals, higher_is_better=True)
    return {
        rank: (p_prep[rank] + p_neut[rank] + p_nchg[rank] + p_role[rank]) / 4.0
        for rank in members
    }


def priority_scores(document: Candidates | dict, ranks: list[int],
                    context: PriorityContext) -> dict[int, float]:
    """Two-step priority score per gridded Candidate rank (higher runs first)."""
    document = as_candidates(document)
    if not ranks:
        return {}
    by_rank = {c["rank"]: c for c in document.candidates}
    members: dict[int, list[dict]] = {r: [by_rank[r]] for r in ranks if r in by_rank}
    for other, holder in context.shared.items():
        if holder in members and other in by_rank:
            members[holder].append(by_rank[other])

    base = _base_scores(document, members, by_rank, context)
    aligned_by_rank: dict[int, list] = collections.defaultdict(list)
    for entry in context.aligned or []:
        aligned_by_rank[entry["answer"]].append(entry)
    ref_eh = None if context.reference is None else context.reference.energy_eh

    return {
        rank: base[rank] - _steric_penalty(aligned_by_rank.get(rank, []), ref_eh)
        for rank in members
    }


def order_grids(document: Candidates | dict, grids: list[dict],
                context: PriorityContext) -> list[dict]:
    """Return `grids` ordered by descending Driver-set priority score, keeping
    all starts of each Driver set grouped together."""
    if len(grids) <= 1:
        return list(grids)
    ranks = list(dict.fromkeys(grid["answer"] for grid in grids))
    scores = priority_scores(document, ranks, context)
    indexed = list(enumerate(grids))
    indexed.sort(key=lambda pair: (-scores.get(pair[1]["answer"], 0.0),
                                   pair[1]["answer"], pair[0]))
    return [grid for _pos, grid in indexed]
