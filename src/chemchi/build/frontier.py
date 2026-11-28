"""RDKit-backed chemical hints and Target proximity for `chemchi pot frontier`.

Keeps all RDKit imports inside `build/` per the package layering rules:
- compact `describe` role hints conditioned on the pot's acid-base medium,
- spectator SMILES canonicalization (reagents and common solvents),
- SMILES Target MCS overlap + exact formula delta,
- Motif Target largest connected sub-pattern + 0-based atom indices.
"""
from __future__ import annotations

from collections import Counter, deque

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
    "dmf": "CN(C)C=O",
    "toluene": "Cc1ccccc1",
    "benzene": "c1ccccc1",
    "acoh": "CC(=O)O",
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


def describe_hints(atoms: list, charge: int | None,
                   medium: str | None = None) -> list[str]:
    """Compact chemical activation hints from `describe` role perception."""
    if not atoms:
        return []
    mol, _bonds = structure._perceive_molecule(atoms, charge, None)
    if mol is None:
        return []
    found_roles = {role for _atom_idx, role in reactivity.roles(mol)}
    hints: list[str] = []
    if "strong nucleophile" in found_roles:
        hints.append("strong-nuc")
    if "weak nucleophile" in found_roles:
        if medium == "basic":
            hints.append("weak-nuc (needs deprot)")
        else:
            hints.append("weak-nuc")
    if "electrophile" in found_roles:
        if medium == "acidic":
            hints.append("electrophile (acid-act)")
        else:
            hints.append("electrophile")
    if "radical" in found_roles:
        hints.append("radical")
    return hints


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


def _best_mcs(species_mol: Chem.Mol,
              target_mol: Chem.Mol) -> tuple[int, int]:
    """Return `(mcs_atoms, mcs_bonds)` on heavy-atom graphs, checking whole
    species and individual fragments to pick the strongest overlap."""
    t_heavy = Chem.RemoveHs(target_mol)
    s_heavy = Chem.RemoveHs(species_mol)
    candidates = [s_heavy, *Chem.GetMolFrags(s_heavy, asMols=True)]
    best = (0, 0)
    with rdBase.BlockLogs():
        for cand in candidates:
            if cand.GetNumAtoms() == 0:
                continue
            res = rdFMCS.FindMCS(
                [cand, t_heavy],
                bondCompare=rdFMCS.BondCompare.CompareAny,
                atomCompare=rdFMCS.AtomCompare.CompareElements,
                ringMatchesRingOnly=False,
                timeout=2,
            )
            pair = (int(res.numAtoms), int(res.numBonds))
            if (pair[1], pair[0]) > (best[1], best[0]):
                best = pair
    return best


def smiles_target_proximity(species_smiles: str | None,
                            species_charge: int | None,
                            target_smiles: str) -> dict[str, object] | None:
    """Heavy-atom/bond RDKit MCS overlap + exact formula delta against a SMILES
    Target."""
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
    mcs_atoms, mcs_bonds = _best_mcs(sp_mol, tg_mol)
    if tg_bonds > 0:
        score = round(min(1.0, mcs_bonds / tg_bonds), 3)
        summary = f"{mcs_bonds}/{tg_bonds} bonds"
    else:
        score = round(min(1.0, mcs_atoms / max(1, tg_atoms)), 3)
        summary = f"{mcs_atoms}/{tg_atoms} atoms"
    delta = _formula_delta(sp_mol, species_charge, tg_mol)
    return {
        "kind": "smiles",
        "mcs_atoms": mcs_atoms,
        "target_atoms": tg_atoms,
        "mcs_bonds": mcs_bonds,
        "target_bonds": tg_bonds,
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
    0-based atom indices ready for `propose --atoms`."""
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
