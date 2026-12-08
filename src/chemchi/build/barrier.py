"""Fast graph-based barrier pre-ranking and nitrogen-ylide detection for
Candidate screening (`build.barrier`).

Estimates each Candidate's activation barrier in kJ/mol from standard average
bond energies, small-ring strain, nitrogen-ylide penalties, and a
Bell-Evans-Polanyi (BEP) relation with a microscopic-reversibility floor.
Runs in milliseconds on RDKit graphs before any 3D geometry or xTB job starts.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from rdkit import Chem

from ..core import graph as cgr

if TYPE_CHECKING:
    from ..core.candidates import Candidates

# Average covalent bond energies (kJ/mol) keyed by `(el1, el2, bond_order)`
# with `el1 <= el2`. Unlisted bonds fall back to `350.0 * bond_order`.
_BOND_ENERGY: dict[tuple[str, str, float], float] = {
    ("H", "H", 1.0): 436.0,
    ("C", "H", 1.0): 413.0,
    ("H", "N", 1.0): 391.0,
    ("H", "O", 1.0): 463.0,
    ("H", "S", 1.0): 347.0,
    ("F", "H", 1.0): 567.0,
    ("Cl", "H", 1.0): 431.0,
    ("Br", "H", 1.0): 366.0,
    ("C", "C", 1.0): 347.0,
    ("C", "C", 1.5): 518.0,
    ("C", "C", 2.0): 614.0,
    ("C", "C", 3.0): 839.0,
    ("C", "N", 1.0): 305.0,
    ("C", "N", 1.5): 480.0,
    ("C", "N", 2.0): 615.0,
    ("C", "N", 3.0): 891.0,
    ("C", "O", 1.0): 358.0,
    ("C", "O", 1.5): 530.0,
    ("C", "O", 2.0): 745.0,
    ("C", "O", 3.0): 1072.0,
    ("C", "S", 1.0): 272.0,
    ("C", "S", 2.0): 536.0,
    ("C", "F", 1.0): 485.0,
    ("C", "Cl", 1.0): 339.0,
    ("C", "Br", 1.0): 276.0,
    ("N", "N", 1.0): 160.0,
    ("N", "N", 1.5): 380.0,
    ("N", "N", 2.0): 418.0,
    ("N", "N", 3.0): 945.0,
    ("N", "O", 1.0): 201.0,
    ("N", "O", 1.5): 400.0,
    ("N", "O", 2.0): 607.0,
    ("O", "O", 1.0): 146.0,
    ("O", "O", 2.0): 498.0,
    ("B", "H", 1.0): 389.0,
    ("B", "N", 1.0): 389.0,
    ("B", "N", 2.0): 520.0,
    ("B", "O", 1.0): 536.0,
}

_DEFAULT_BOND_ENERGY = 350.0
_THREE_RING_STRAIN = 115.0
_FOUR_RING_STRAIN = 110.0
_FUSED_THREE_RING_STRAIN = 120.0
_UNSAT_THREE_RING_STRAIN = 90.0
_NITROGEN_YLIDE_PENALTY = 200.0
_UNPAIRED_PENALTY = 200.0
_BROKEN_INTRINSIC_FRAC = 0.25
_FORMED_INTRINSIC_KJ = 25.0
_BEP_ALPHA = 0.35


def _bond_energy(first: str, second: str, order: float) -> float:
    key = (first, second, order) if first <= second else (second, first, order)
    return _BOND_ENERGY.get(key, _DEFAULT_BOND_ENERGY * order)


def _is_nitrogen_ylide_bond(bond) -> bool:
    """True for a bonded `[N+]-[C-]`, `[N+]=[C-]`, or `[N+]-[N-]` ylide
    (excluding closed-shell dative isonitriles `[N+]#[C-]` and diazo/azide
    `[N+]=[N-]` / `[N+]#[N-]`)."""
    a1, a2 = bond.GetBeginAtom(), bond.GetEndAtom()
    q1, q2 = a1.GetFormalCharge(), a2.GetFormalCharge()
    if q1 * q2 >= 0:
        return False
    pos, neg = (a1, a2) if q1 > 0 else (a2, a1)
    pair = (pos.GetSymbol(), neg.GetSymbol())
    order = bond.GetBondTypeAsDouble()
    return ((pair == ("N", "C") and order < 2.5)
            or (pair == ("N", "N") and order < 1.5))


def has_nitrogen_ylide(smiles: str) -> bool:
    """Whether `smiles` contains a bonded `[N+]-[C-]`, `[N+]=[C-]`, or
    `[N+]-[N-]` ylide."""
    if not smiles or ("[N+" not in smiles and "[n+" not in smiles):
        return False
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return False
    return any(_is_nitrogen_ylide_bond(bond) for bond in mol.GetBonds())


def _ring_strain(mol) -> float:
    """Small-ring strain penalty (kJ/mol) for 3- and 4-membered rings, fused
    3-3 bicycles, and endocyclic multiple bonds in 3-membered rings."""
    rings = [set(ring) for ring in mol.GetRingInfo().AtomRings()]
    strain = 0.0
    three_rings = []
    for ring in rings:
        size = len(ring)
        if size == 3:
            strain += _THREE_RING_STRAIN
            three_rings.append(ring)
        elif size == 4:
            strain += _FOUR_RING_STRAIN
    for idx, first in enumerate(three_rings):
        for second in three_rings[idx + 1:]:
            if len(first & second) >= 2:
                strain += _FUSED_THREE_RING_STRAIN
    for ring in three_rings:
        if any(bond.GetBeginAtomIdx() in ring and bond.GetEndAtomIdx() in ring
               and bond.GetBondTypeAsDouble() >= 2.0
               for bond in mol.GetBonds()):
            strain += _UNSAT_THREE_RING_STRAIN
    return strain


def _mol_energy_and_penalty(smiles: str) -> tuple[float, float] | None:
    """`(sum_bond_energy_kj, strain_and_ylide_penalty_kj)` for `smiles`, or
    None when RDKit cannot parse it."""
    if not smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    mol_h = Chem.AddHs(mol)
    bond_e = 0.0
    penalty = _ring_strain(mol_h)
    for bond in mol_h.GetBonds():
        bond_e += _bond_energy(
            bond.GetBeginAtom().GetSymbol(),
            bond.GetEndAtom().GetSymbol(),
            bond.GetBondTypeAsDouble(),
        )
        if _is_nitrogen_ylide_bond(bond):
            penalty += _NITROGEN_YLIDE_PENALTY
    return bond_e, penalty


def _broken_bond_energy(partners: dict[str, list[str]], candidate: dict) -> float:
    total = 0.0
    for change in candidate.get("changes") or []:
        if change["kind"] != cgr.BROKEN:
            continue
        (la, first), (lb, second) = change["atoms"]
        if la != lb or la not in partners:
            continue
        elements = partners[la]
        if 0 <= first < len(elements) and 0 <= second < len(elements):
            total += _bond_energy(elements[first], elements[second], 1.0)
    return total


def product_key(candidate: dict,
                expected_elements: dict[str, int]) -> tuple:
    """Canonical product multiset `(smiles, charge, unpaired)` for
    product-graph deduplication, or `()` when products are absent or do not
    conserve the partners' element counts."""
    products = candidate.get("products") or []
    if not products:
        return ()
    if expected_elements:
        counts: dict[str, int] = {}
        for item in products:
            mol = Chem.MolFromSmiles(str(item.get("smiles") or ""))
            if mol is None:
                return ()
            for atom in Chem.AddHs(mol).GetAtoms():
                sym = atom.GetSymbol()
                counts[sym] = counts.get(sym, 0) + 1
        if counts != expected_elements:
            return ()
    return tuple(sorted(
        (str(item.get("smiles") or ""),
         int(item.get("charge") or 0),
         int(item.get("unpaired") or 0))
        for item in products
    ))


def _products_energy(products: list[dict],
                     cached) -> tuple[float, float, int] | None:
    """Summed `(bond_energy, penalty, unpaired)` over `products`, or None."""
    p_energy = 0.0
    p_penalty = 0.0
    unpaired = 0
    for product in products:
        parsed = cached(product.get("smiles") or "")
        if parsed is None:
            return None
        p_energy += parsed[0]
        p_penalty += parsed[1]
        unpaired += int(product.get("unpaired") or 0)
    return p_energy, p_penalty, unpaired


def barrier_scores(document: Candidates | dict,
                   candidates: list[dict]) -> dict[int, float]:
    """BEP-estimated activation barrier (kJ/mol) keyed by Candidate rank.

    Returns `0.0` for any Candidate whose products or partner SMILES cannot be
    scored, so callers fall back cleanly to rank order.
    """
    from ..core.candidates import as_candidates

    if not candidates:
        return {}
    doc = as_candidates(document)
    partners_list = doc.partners or []
    cache: dict[str, tuple[float, float] | None] = {}

    def _cached(smi: str) -> tuple[float, float] | None:
        if smi not in cache:
            cache[smi] = _mol_energy_and_penalty(smi)
        return cache[smi]

    r_energy = 0.0
    r_penalty = 0.0
    for partner in partners_list:
        parsed = _cached(partner.get("smiles") or "")
        if parsed is None:
            return {cand["rank"]: 0.0 for cand in candidates}
        r_energy += parsed[0]
        r_penalty += parsed[1]

    elements_by_partner = {p["label"]: p.get("elements") or []
                           for p in partners_list}
    scores: dict[int, float] = {}
    for cand in candidates:
        products = cand.get("products") or []
        totals = _products_energy(products, _cached) if products else None
        if totals is None:
            scores[cand["rank"]] = 0.0
            continue
        p_energy, p_penalty, unpaired = totals
        dh = (r_energy - p_energy) + (p_penalty - r_penalty)
        formed = sum(1 for ch in cand.get("changes") or []
                     if ch["kind"] == cgr.FORMED)
        ea0 = (_BROKEN_INTRINSIC_FRAC * _broken_bond_energy(elements_by_partner, cand)
               + _FORMED_INTRINSIC_KJ * formed
               + _UNPAIRED_PENALTY * unpaired)
        scores[cand["rank"]] = ea0 + _BEP_ALPHA * dh + max(0.0, (1.0 - _BEP_ALPHA) * dh)
    return scores
