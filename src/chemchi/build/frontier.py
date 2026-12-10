"""RDKit-backed chemical context and Target proximity for `chemchi pot frontier`.

Keeps all RDKit imports inside `build/` per the package layering rules:
- specific functional-group motifs and intramolecular 5-/6-ring closure cues,
- spectator SMILES canonicalization (reagents and common solvents),
- SMILES Target bond-order-exact MCS overlap on the best-matching fragment
  + that fragment's formula delta,
- Motif Target largest connected sub-pattern + 0-based atom indices.
"""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass

from rdkit import Chem, rdBase
from rdkit.Chem import rdFMCS

from . import reactivity, structure

COMMON_SOLVENT_SMILES: dict[str, str] = {
    "water": "O",
    "h2o": "O",
    "methanol": "CO",
    "meoh": "CO",
    "ethanol": "CCO",
    "etoh": "CCO",
    "acetonitrile": "CC#N",
    "mecn": "CC#N",
    "ch3cn": "CC#N",
    "dmso": "CS(C)=O",
    "thf": "C1CCOC1",
    "acetone": "CC(C)=O",
    "dcm": "ClCCl",
    "ch2cl2": "ClCCl",
    "chcl3": "ClC(Cl)Cl",
    "chloroform": "ClC(Cl)Cl",
    "dmf": "CN(C)C=O",
    "toluene": "Cc1ccccc1",
    "benzene": "c1ccccc1",
    "acoh": "CC(=O)O",
    "ether": "CCOCC",
    "diethylether": "CCOCC",
}


def canonical_smiles(text: str | None) -> str | None:
    """Canonical heavy-atom SMILES for `text`, or None if unparseable."""
    if not text or not text.strip():
        return None
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(text.strip())
        if mol is None or mol.GetNumAtoms() == 0:
            return None
        return Chem.MolToSmiles(Chem.RemoveHs(mol), canonical=True)


def solvent_smiles(solvent: str | None) -> str | None:
    """Canonical SMILES for a common ALPB solvent name, or None."""
    if not solvent or not solvent.strip():
        return None
    raw = COMMON_SOLVENT_SMILES.get(solvent.strip().lower())
    return canonical_smiles(raw) if raw is not None else None


_EXTRA_ROLE_MOTIFS: tuple[tuple[str, str], ...] = (
    ("enol C", "enol"),
    ("enamine C", "enamine"),
    ("imine C", "imine"),
    ("alkene C", "alkene"),
    ("alkyne C", "alkyne"),
    ("radical", "radical"),
)


def species_context(
    atoms: list, charge: int | None,
) -> tuple[list[str], list[dict[str, object]]] | None:
    """Specific functional-group motifs and intramolecular 5-/6-ring closure
    pairs for one geometry, or None when bond-order perception cannot run."""
    if not atoms:
        return None
    mol, _bonds = structure._perceive_molecule(atoms, charge, None)
    if mol is None:
        return None
    groups = structure.group_matches(mol)
    found_roles = reactivity.roles(mol)
    motifs: list[str] = []
    seen: set[str] = set()
    for group in groups:
        name = str(group["name"])
        if name not in seen:
            seen.add(name)
            motifs.append(name)
    role_envs = set(found_roles.values())
    for env, label in _EXTRA_ROLE_MOTIFS:
        if env in role_envs and label not in seen:
            seen.add(label)
            motifs.append(label)
    closures = reactivity.ring_closures(mol, found_roles=found_roles, groups=groups)
    return motifs, closures


def _element_counts_from_mol(mol: Chem.Mol) -> Counter[str]:
    mol_h = Chem.AddHs(mol)
    return Counter(atom.GetSymbol() for atom in mol_h.GetAtoms())


def _hill_formula(counts: dict[str, int]) -> str:
    parts: list[str] = []
    if "C" in counts:
        n = counts["C"]
        parts.append("C" if n == 1 else f"C{n}")
        if "H" in counts:
            nh = counts["H"]
            parts.append("H" if nh == 1 else f"H{nh}")
    for el in sorted(counts):
        if "C" in counts and el in ("C", "H"):
            continue
        n = counts[el]
        parts.append(el if n == 1 else f"{el}{n}")
    return "".join(parts)


def _format_charge_suffix(delta_q: int) -> str:
    if delta_q == 0:
        return ""
    if delta_q == 1:
        return "+"
    if delta_q == -1:
        return "-"
    return f"{delta_q:+d}"


def _split_element_diffs(
    sp_counts: Counter[str], tg_counts: Counter[str],
) -> tuple[dict[str, int], dict[str, int]]:
    added: dict[str, int] = {}
    removed: dict[str, int] = {}
    for el in set(sp_counts) | set(tg_counts):
        diff = tg_counts[el] - sp_counts[el]
        if diff > 0:
            added[el] = diff
        elif diff < 0:
            removed[el] = -diff
    return added, removed


def _formula_delta(species_mol: Chem.Mol, species_charge: int | None,
                   target_mol: Chem.Mol) -> str:
    sp_q = (species_charge if species_charge is not None
            else sum(int(a.GetFormalCharge()) for a in species_mol.GetAtoms()))
    tg_q = sum(int(a.GetFormalCharge()) for a in target_mol.GetAtoms())
    dq = tg_q - sp_q
    added, removed = _split_element_diffs(
        _element_counts_from_mol(species_mol),
        _element_counts_from_mol(target_mol),
    )

    if not added and not removed and dq == 0:
        return "isomer"
    if added == {"H": 1} and not removed and dq == 1:
        return "+H+"
    if removed == {"H": 1} and not added and dq == -1:
        return "-H+"

    parts: list[str] = []
    if added:
        parts.append("+" + _hill_formula(added))
    if removed:
        parts.append("-" + _hill_formula(removed))
    if dq != 0:
        if len(parts) == 1 and ((dq > 0 and added) or (dq < 0 and removed)):
            parts[0] += _format_charge_suffix(dq)
        else:
            parts.append(f"q{dq:+d}")
    return ", ".join(parts)


@dataclass(frozen=True)
class _Overlap:
    """One fragment's overlap with a SMILES Target: the bond-order-exact MCS
    size, and how many mapped atoms carry the Target atom's hydrogen count."""
    fragment: Chem.Mol
    atoms: int
    bonds: int
    h_agree: int


def _h_agreement(fragment: Chem.Mol, target: Chem.Mol, smarts: str) -> int:
    """The most MCS-mapped atoms whose total hydrogen count equals the
    Target atom's, over the MCS's placements in both. It tells a hydrate
    (the carbonyl carbon still CH) from an alcohol (CH2) when both share the
    same bond-order-exact core with an aldehyde."""
    query = Chem.MolFromSmarts(smarts) if smarts else None
    if query is None or query.GetNumAtoms() == 0:
        return 0
    # A symmetric core (a phenyl ring) places many ways; a few dozen
    # placements on each side reach the best pairing without a quadratic blowup.
    frag_hits = fragment.GetSubstructMatches(query, uniquify=False, maxMatches=24)
    tg_hits = target.GetSubstructMatches(query, uniquify=False, maxMatches=24)
    best = 0
    for f_hit in frag_hits:
        for t_hit in tg_hits:
            agree = sum(
                1 for f_idx, t_idx in zip(f_hit, t_hit)
                if fragment.GetAtomWithIdx(f_idx).GetTotalNumHs()
                == target.GetAtomWithIdx(t_idx).GetTotalNumHs())
            best = max(best, agree)
    return best


def _best_mcs(species_mol: Chem.Mol, target_mol: Chem.Mol) -> _Overlap:
    """The species fragment that overlaps the Target best on heavy-atom
    graphs: the most bond-order-exact MCS bonds, then the most atoms, then
    the most hydrogen counts in agreement, then the smallest fragment."""
    t_heavy = Chem.RemoveHs(target_mol)
    s_heavy = Chem.RemoveHs(species_mol)
    best: _Overlap | None = None
    with rdBase.BlockLogs():
        for cand in Chem.GetMolFrags(s_heavy, asMols=True, sanitizeFrags=False):
            if cand.GetNumAtoms() == 0:
                continue
            res = rdFMCS.FindMCS(
                [cand, t_heavy],
                bondCompare=rdFMCS.BondCompare.CompareOrderExact,
                atomCompare=rdFMCS.AtomCompare.CompareElements,
                ringMatchesRingOnly=False,
                timeout=2,
            )
            here = _Overlap(cand, int(res.numAtoms), int(res.numBonds),
                            _h_agreement(cand, t_heavy, res.smartsString))
            if best is None or _overlap_key(here) > _overlap_key(best):
                best = here
    return best if best is not None else _Overlap(s_heavy, 0, 0, 0)


def _overlap_key(item: _Overlap) -> tuple[int, int, int, int]:
    return (item.bonds, item.atoms, item.h_agree, -item.fragment.GetNumAtoms())


def smiles_target_proximity(species_smiles: str | None,
                            species_charge: int | None,
                            target_smiles: str) -> dict[str, object] | None:
    """Overlap of a species' best-matching fragment with a SMILES Target: the
    bond-order-exact heavy-atom MCS, the mapped atoms whose hydrogen count
    agrees, and the formula delta from that fragment to the Target ("exact"
    when the fragment is the Target). `score` weighs Target bonds and atoms
    alike, so the Target itself scores 1.0 and a fragment one dehydration
    away outranks one an oxidation away."""
    if not species_smiles:
        return None
    with rdBase.BlockLogs():
        sp_mol = Chem.MolFromSmiles(species_smiles)
        tg_mol = Chem.MolFromSmiles(target_smiles)
    if sp_mol is None or tg_mol is None:
        return None
    tg_heavy = Chem.RemoveHs(tg_mol)
    tg_atoms = int(tg_heavy.GetNumAtoms())
    tg_bonds = int(tg_heavy.GetNumBonds())
    overlap = _best_mcs(sp_mol, tg_mol)
    score = round(min(1.0, (overlap.bonds + overlap.h_agree)
                      / max(1, tg_bonds + tg_atoms)), 3)
    summary = (f"{overlap.bonds}/{tg_bonds} bonds, "
               f"{overlap.h_agree}/{tg_atoms} atoms H-matched")
    fragment = overlap.fragment
    single = len(Chem.GetMolFrags(sp_mol)) == 1
    frag_smiles = canonical_smiles(Chem.MolToSmiles(fragment))
    if frag_smiles is not None and frag_smiles == canonical_smiles(target_smiles):
        delta = "exact"
    else:
        delta = _formula_delta(fragment, species_charge if single else None, tg_mol)
    return {
        "kind": "smiles",
        "fragment": frag_smiles,
        "mcs_atoms": overlap.atoms,
        "target_atoms": tg_atoms,
        "mcs_bonds": overlap.bonds,
        "target_bonds": tg_bonds,
        "h_agree_atoms": overlap.h_agree,
        "score": score,
        "summary": summary,
        "delta_formula": delta,
    }


def _connected_subgraphs(pattern: Chem.Mol,
                         max_nodes: int = 12) -> list[tuple[int, ...]]:
    """Connected induced atom subsets of `pattern`, ordered largest-first."""
    n = min(pattern.GetNumAtoms(), max_nodes)
    adj: dict[int, set[int]] = {i: set() for i in range(n)}
    for bond in pattern.GetBonds():
        u, v = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if u < n and v < n:
            adj[u].add(v)
            adj[v].add(u)

    found: set[tuple[int, ...]] = set()
    queue: deque[tuple[int, ...]] = deque((i,) for i in range(n))
    for i in range(n):
        found.add((i,))
    while queue:
        cur = queue.popleft()
        cur_set = set(cur)
        neighbors: set[int] = set()
        for u in cur:
            neighbors.update(adj[u])
        for nxt in sorted(neighbors - cur_set):
            cand = tuple(sorted((*cur, nxt)))
            if cand not in found:
                found.add(cand)
                queue.append(cand)
    return sorted(found, key=lambda subset: (-len(subset), subset))


def _subpattern_from_atoms(pattern: Chem.Mol,
                           atom_subset: tuple[int, ...]) -> tuple[Chem.Mol, int]:
    """Build a connected SMARTS query sub-pattern for `atom_subset` and return
    `(sub_mol, bond_count)`."""
    rw = Chem.RWMol()
    mapping: dict[int, int] = {}
    for idx in atom_subset:
        mapping[idx] = rw.AddAtom(pattern.GetAtomWithIdx(idx))
    bond_count = 0
    subset_set = set(atom_subset)
    for bond in pattern.GetBonds():
        u, v = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if u in subset_set and v in subset_set:
            rw.AddBond(mapping[u], mapping[v])
            new_bond = rw.GetBondBetweenAtoms(mapping[u], mapping[v])
            if new_bond is not None:
                rw.ReplaceBond(new_bond.GetIdx(), bond)
            bond_count += 1
    return rw.GetMol(), bond_count


def motif_target_proximity(atoms: list, charge: int | None,
                           motif: structure.Motif) -> dict[str, object] | None:
    """Largest connected sub-pattern of `motif` present in `atoms`, returning
    0-based atom indices ready for `pot propose --atoms`."""
    if not atoms:
        return None
    mol, _bonds = structure._perceive_molecule(atoms, charge, None)
    if mol is None:
        return None
    with rdBase.BlockLogs():
        pattern = Chem.MolFromSmarts(motif.smarts)
    if pattern is None or pattern.GetNumAtoms() == 0:
        return None

    total_atoms = int(pattern.GetNumAtoms())
    total_bonds = int(pattern.GetNumBonds())
    for subset in _connected_subgraphs(pattern):
        sub_pat, sub_bonds = _subpattern_from_atoms(pattern, subset)
        try:
            matches = mol.GetSubstructMatches(sub_pat)
        except (ValueError, RuntimeError):
            continue
        if matches:
            matched_indices = sorted(int(i) for i in matches[0])
            matched_atoms = len(subset)
            if total_bonds > 0:
                score = round(min(1.0, sub_bonds / total_bonds), 3)
            else:
                score = round(min(1.0, matched_atoms / total_atoms), 3)
            return {
                "kind": "motif",
                "matched_atoms": matched_atoms,
                "motif_atoms": total_atoms,
                "matched_bonds": sub_bonds,
                "motif_bonds": total_bonds,
                "score": score,
                "atom_indices": matched_indices,
                "summary": f"{matched_atoms}/{total_atoms} motif atoms",
            }
    return {
        "kind": "motif",
        "matched_atoms": 0,
        "motif_atoms": total_atoms,
        "matched_bonds": 0,
        "motif_bonds": total_bonds,
        "score": 0.0,
        "atom_indices": [],
        "summary": f"0/{total_atoms} motif atoms",
    }
