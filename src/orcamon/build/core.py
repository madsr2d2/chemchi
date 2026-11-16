"""The build of a molecule from picked atoms: the one tested chemistry (D4-D6).

`orcamon build` replaces each atom a person picked, together with everything
on its far side, by one end of a fragment written as SMILES with `[*:1]` (and
`[*:2]`): one pick substitutes, two picks bridge (D4). The host is never
re-embedded -- embedding a macrocycle with its kept atoms pinned failed in
every variant tried -- so only the fragment is given 3D coordinates, with a
methyl stand-in at each attachment, fitted onto the picked sites, given its
hydrogens, and MMFF-relaxed with every kept atom fixed (D5). Bond orders come
from the geometry at the job's charge and a charge at which no valid ordering
exists is refused, never guessed around (D6). The product keeps the source's
kept atoms first, in their order, and appends the fragment's heavy atoms and
their hydrogens (D7).

RDKit and numpy are imported at module level: this module is only ever
imported by `orcamon build`, which keeps them out of the CLI's startup
(ADR 0058).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, rdDetermineBonds, rdMolAlign, rdMolDescriptors

from . import BuildError
from .embed import embed_and_relax


@dataclass
class Built:
    """What a build made: the new geometry and what it replaced.

    `atoms` is the product's `(element, x, y, z)` tuples with the kept atoms
    first (D7); `removed` is the number of atoms removed per pick, in pick
    order; `new_bonds` is `(anchor, end, length)` for each pick; `fit` is the
    two-pick RMS onto the picked sites, None for one pick; `contact` is the
    closest new non-bonded contact `(distance, new index, other index)`;
    `formula` and `charge` are before and after; `kept_atoms` is the source
    indices kept, in order.
    """
    atoms: list
    kept: int
    removed: list[int]
    new_bonds: list[tuple[int, int, float]]
    fit: float | None
    contact: tuple[float, int, int]
    formula: tuple[str, str]
    charge: tuple[int, int]
    kept_atoms: list[int]


def _molecule(atoms: list, charge: int) -> Chem.Mol:
    """The source as an RDKit molecule with bond orders from its geometry
    and the charge (D6). `DetermineBonds` raises a ValueError when no valid
    ordering exists at that charge; that is the build's refusal, not a guess.
    """
    block = "\n".join([str(len(atoms)), ""]
                      + [f"{el} {x!r} {y!r} {z!r}" for el, x, y, z in atoms]) + "\n"
    mol = Chem.MolFromXYZBlock(block)
    if mol is None:
        raise BuildError("the geometry could not be read as an XYZ block")
    try:
        rdDetermineBonds.DetermineBonds(mol, charge=charge)
    except ValueError as exc:
        raise BuildError(f"the bond orders cannot be read at charge {charge}: {exc}") from exc
    return mol


def _fragment(fragment: str, picks: int) -> tuple[Chem.Mol, list[int], dict[int, int]]:
    """The parsed fragment, its dummy indices sorted by map number, and the
    neighbour each `[*:k]` bonds to (D4).

    The dummies must be exactly the map numbers the picks ask for, and each
    must have one single bond to the fragment: that bond is where the
    fragment is attached.
    """
    mol = Chem.MolFromSmiles(fragment)
    if mol is None:
        raise BuildError(f"the fragment {fragment!r} is not SMILES")
    dummies = sorted((a for a in mol.GetAtoms() if a.GetAtomicNum() == 0),
                     key=lambda a: a.GetAtomMapNum())
    maps = [a.GetAtomMapNum() for a in dummies]
    if picks == 1:
        if maps != [1]:
            raise BuildError("1 atom(s) given: the fragment needs exactly [*:1]")
    elif maps != [1, 2]:
        raise BuildError("2 atom(s) given: the fragment needs exactly [*:1] and [*:2]")
    ends: dict[int, int] = {}
    for dummy in dummies:
        bonds = dummy.GetBonds()
        if len(bonds) != 1 or bonds[0].GetBondType() != Chem.BondType.SINGLE:
            raise BuildError("each [*:k] must have one single bond to the fragment")
        ends[dummy.GetAtomMapNum()] = bonds[0].GetOtherAtom(dummy).GetIdx()
    return mol, [a.GetIdx() for a in dummies], ends


def _conformers(mol: Chem.Mol, dummies: list[int], seed: int, count: int) -> Chem.Mol:
    """The fragment with every dummy turned into a methyl stand-in, embedded
    and MMFF-optimised: the shapes that will be fitted onto the sites (D5).
    The settings are this command's own: 500 iterations, and never UFF.
    """
    proxy = Chem.RWMol(mol)
    for idx in dummies:
        atom = proxy.GetAtomWithIdx(idx)
        atom.SetAtomicNum(6)
        atom.SetAtomMapNum(0)
    mol = Chem.AddHs(proxy.GetMol())
    try:
        mol, _field, _warnings = embed_and_relax(mol, conformers=count, seed=seed,
                                                 max_iters=500, allow_uff=False)
    except BuildError:
        raise BuildError("the fragment could not be given 3D coordinates") from None
    return mol


def _part(adj: dict[int, list[int]], picked: int, anchor: int) -> set[int]:
    """The part reachable from `picked` without crossing the bond to
    `anchor`: exactly the atoms that bond's far side separates off, with the
    picked atom. If it still reaches the anchor the bond is in a ring (D4).
    """
    seen = {picked}
    stack = [picked]
    while stack:
        atom = stack.pop()
        for other in adj[atom]:
            if (atom == picked and other == anchor) or (atom == anchor and other == picked):
                continue
            if other not in seen:
                seen.add(other)
                stack.append(other)
    return seen


def _picked_parts(source: Chem.Mol, picks: list[int]) -> tuple[list[set[int]], list[int]]:  # noqa: C901
    """The removed atoms and the anchor for each pick (D4).

    Per pick, over each neighbour, the part that neighbour's non-ring bond
    separates off; the smallest part wins and its neighbour is the anchor.
    Every refusal here is exact and in this order: ring-only, a part that is
    more than half the molecule, a bond that is not single, an anchor another
    pick replaces, and overlapping parts.
    """
    n = source.GetNumAtoms()
    adj = {i: [nb.GetIdx() for nb in source.GetAtomWithIdx(i).GetNeighbors()]
           for i in range(n)}
    removed: list[set[int]] = []
    anchors: list[int] = []
    for picked in picks:
        best: tuple[int, set[int]] | None = None
        for anchor in adj[picked]:
            part = _part(adj, picked, anchor)
            if anchor in part:
                continue  # the bond is in a ring: nothing is separated off
            if best is None or len(part) < len(best[1]):
                best = (anchor, part)
        if best is None:
            raise BuildError(f"atom {picked} has no bond whose far side can be "
                             "replaced (every bond of it is in a ring)")
        anchor, part = best
        if len(part) > n / 2:
            raise BuildError(f"replacing atom {picked} would remove {len(part)} "
                             f"of {n} atoms: pick the atom that leaves, not one that stays")
        # a fragment always attaches by one single bond (D2)
        bond = source.GetBondBetweenAtoms(picked, anchor)
        if bond.GetBondType() != Chem.BondType.SINGLE:
            name = str(bond.GetBondType()).lower()
            raise BuildError(f"atom {picked} is joined to atom {anchor} by a {name} "
                             "bond: build replaces an atom only across a single bond")
        removed.append(part)
        anchors.append(anchor)
    if len(picks) == 2:
        for k in (0, 1):
            if anchors[k] in removed[1 - k]:
                raise BuildError(f"atom {picks[k]}'s attachment atom {anchors[k]} "
                                 "is itself replaced by another pick")
        if removed[0] & removed[1]:
            raise BuildError("the two picked atoms replace overlapping parts of the molecule")
    return removed, anchors


def _align(fragment: Chem.Mol, conf_id: int, host: Chem.Mol,
           pairs: list[tuple[int, int]]) -> tuple[dict[int, np.ndarray], float]:
    """Every atom of one fragment conformer, moved by the rigid fit that takes
    each pair's fragment atom onto its host atom, and the RMS of that fit
    (ADR 0012). The fit is RDKit's and never takes the reflection.

    The pairs are checked first: the aligner fits any map it is given without
    complaint, so a wrong one would place the fragment somewhere plausible.
    """
    n_fragment, n_host = fragment.GetNumAtoms(), host.GetNumAtoms()
    if len(pairs) < 2:
        raise BuildError(f"a fit needs at least two matched atoms, not {len(pairs)}")
    for frag_atom, host_atom in pairs:
        if not (0 <= frag_atom < n_fragment and 0 <= host_atom < n_host):
            raise BuildError(f"the matched pair ({frag_atom}, {host_atom}) is outside "
                             f"the fragment ({n_fragment} atoms) or the host ({n_host} atoms)")
    if len({f for f, _ in pairs}) != len(pairs) or len({h for _, h in pairs}) != len(pairs):
        raise BuildError(f"the matched pairs {pairs} name an atom twice")
    rms, transform = rdMolAlign.GetAlignmentTransform(fragment, host, prbCid=conf_id,
                                                      atomMap=pairs)
    moved = fragment.GetConformer(conf_id).GetPositions() @ transform[:3, :3].T + transform[:3, 3]
    return dict(enumerate(moved)), float(rms)


def _turn(axis: np.ndarray, angle: float) -> np.ndarray:
    """The rotation matrix about a unit axis (Rodrigues)."""
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    return np.array([
        [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
        [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
        [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
    ])


def _product(source: Chem.Mol, frag: Chem.Mol, heavy: list[int], kept_atoms: list[int],  # noqa: PLR0913
             anchors: list[int], ends: list[int],
             placed: dict[int, np.ndarray]) -> tuple[Chem.Mol, float]:
    """One placed product, MMFF-relaxed with every kept atom fixed (D5).

    The kept atoms are copied in source order -- the molecular geometry is
    never re-embedded -- and the fragment's heavy atoms follow, in SMILES
    order, at their fitted coordinates. AddHs fills the new heavy atoms; the
    force field holds the kept atoms exactly where they were.
    """
    rw = Chem.RWMol()
    conf = Chem.Conformer(len(kept_atoms) + len(heavy))
    source_conf = source.GetConformer()
    kept_new: dict[int, int] = {}
    for new, old in enumerate(kept_atoms):
        atom = Chem.Atom(source.GetAtomWithIdx(old).GetAtomicNum())
        atom.SetFormalCharge(source.GetAtomWithIdx(old).GetFormalCharge())
        atom.SetIsAromatic(source.GetAtomWithIdx(old).GetIsAromatic())
        rw.AddAtom(atom)
        kept_new[old] = new
        conf.SetAtomPosition(new, source_conf.GetAtomPosition(old))
    for bond in source.GetBonds():
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if begin in kept_new and end in kept_new:
            rw.AddBond(kept_new[begin], kept_new[end], bond.GetBondType())
    end_new: dict[int, int] = {}
    for step, idx in enumerate(heavy):
        atom = Chem.Atom(frag.GetAtomWithIdx(idx).GetAtomicNum())
        atom.SetFormalCharge(frag.GetAtomWithIdx(idx).GetFormalCharge())
        atom.SetIsAromatic(frag.GetAtomWithIdx(idx).GetIsAromatic())
        rw.AddAtom(atom)
        end_new[idx] = len(kept_atoms) + step
        x, y, z = placed[idx]
        conf.SetAtomPosition(end_new[idx], Chem.rdGeometry.Point3D(float(x), float(y), float(z)))
    for bond in frag.GetBonds():
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if begin in end_new and end in end_new:
            rw.AddBond(end_new[begin], end_new[end], bond.GetBondType())
    for anchor, end in zip(anchors, ends):
        rw.AddBond(kept_new[anchor], end_new[end], Chem.BondType.SINGLE)
    mol = rw.GetMol()
    mol.AddConformer(conf, assignId=True)
    Chem.SanitizeMol(mol)
    mol = Chem.AddHs(mol, addCoords=True,
                     onlyOnAtoms=list(range(len(kept_atoms), mol.GetNumAtoms())))
    props = AllChem.MMFFGetMoleculeProperties(mol)
    if props is None:
        raise BuildError("MMFF has no parameters for this molecule")
    field = AllChem.MMFFGetMoleculeForceField(mol, props)
    for i in range(len(kept_atoms)):
        field.AddFixedPoint(i)
    field.Minimize(maxIts=5000)
    return mol, float(field.CalcEnergy())


def _two_pick_placements(conformers: Chem.Mol, source: Chem.Mol, pairs: list[tuple[int, int]],
                         placements: int) -> list[tuple[float, dict[int, np.ndarray]]]:
    """The best placements for a bridge: the conformers fitted onto the two
    anchors and two picks, keeping the `placements` smallest RMS (ties by
    conformer id) as the ones to relax (D5)."""
    fits = []
    for conf in conformers.GetConformers():
        placed, rms = _align(conformers, conf.GetId(), source, pairs)
        fits.append((rms, conf.GetId(), placed))
    fits.sort(key=lambda fit: (fit[0], fit[1]))
    return [(rms, placed) for rms, _cid, placed in fits[:placements]]


def _one_pick_placement(conformers: Chem.Mol, source: Chem.Mol, pairs: list[tuple[int, int]],  # noqa: PLR0913
                        anchor: np.ndarray, picked: np.ndarray,
                        kept_other: list[np.ndarray],
                        heavy_other: list[int]) -> dict[int, np.ndarray]:
    """The best placement for a substituent (D5): the fragment's stand-in and
    end fitted onto the anchor and the picked atom, then turned about that
    axis in 15 degree steps; the turn whose nearest other heavy atom to a kept
    atom is furthest wins. Two points leave that one rotation free, which is
    why the spin exists (ADR 0012).
    """
    axis = picked - anchor
    axis = axis / np.linalg.norm(axis)
    best: tuple[float, dict[int, np.ndarray]] | None = None
    for conf in conformers.GetConformers():
        base, _rms = _align(conformers, conf.GetId(), source, pairs)
        for step in range(24):
            spin = _turn(axis, math.radians(step * 15))
            placed = {i: anchor + spin @ (base[i] - anchor) for i in base}
            score = float("inf")
            for i in heavy_other:
                for kept in kept_other:
                    score = min(score, float(np.linalg.norm(placed[i] - kept)))
            if best is None or score > best[0]:
                best = (score, placed)
    assert best is not None  # only reached with at least one embedded conformer
    return best[1]


def build(atoms: list, charge: int, picks: list[int], fragment: str,  # noqa: C901, PLR0912, PLR0913, PLR0915
          seed: int = 11, conformers: int = 300, placements: int = 10) -> Built:
    """Replace each picked atom and its far side with one end of `fragment`.

    One pick with `[*:1]` substitutes; two picks with `[*:1]` and `[*:2]`
    bridge (D4). The heuristics -- ETKDG embedding with this seed, this many
    conformers, this many placements -- are the measured ones (D5).
    """
    n = len(atoms)
    if not picks or len(picks) > 2:
        raise BuildError("build takes one or two atoms")
    for picked in picks:
        if picked < 0 or picked >= n:
            raise BuildError(f"atom {picked} is not in the geometry ({n} atoms)")
    source = _molecule(atoms, charge)
    frag, dummies, ends = _fragment(fragment, len(picks))
    end_list = [ends[1]] if len(picks) == 1 else [ends[1], ends[2]]
    conformer_mol = _conformers(frag, dummies, seed, conformers)
    removed, anchors = _picked_parts(source, picks)
    removed_union = set().union(*removed)
    kept_atoms = [i for i in range(n) if i not in removed_union]
    source_conf = source.GetConformer()
    coords = {i: np.array(source_conf.GetAtomPosition(i)) for i in range(n)}
    heavy = [a.GetIdx() for a in frag.GetAtoms() if a.GetAtomicNum() != 0]

    if len(picks) == 2:
        pairs = [(dummies[0], anchors[0]), (end_list[0], picks[0]),
                 (end_list[1], picks[1]), (dummies[1], anchors[1])]
        candidates = _two_pick_placements(conformer_mol, source, pairs, placements)
        winner = None
        for rms, placed in candidates:
            product, energy = _product(source, frag, heavy, kept_atoms, anchors, end_list, placed)
            if winner is None or energy < winner[0]:
                winner = (energy, product, rms)
        assert winner is not None  # there is always at least one conformer
        mol, fit = winner[1], winner[2]
    else:
        anchor, picked = coords[anchors[0]], coords[picks[0]]
        kept_other = [coords[i] for i in kept_atoms if i != anchors[0]]
        heavy_other = [i for i in heavy if i != end_list[0]]
        pairs = [(dummies[0], anchors[0]), (end_list[0], picks[0])]
        placed = _one_pick_placement(conformer_mol, source, pairs, anchor, picked,
                                     kept_other, heavy_other)
        mol, _energy = _product(source, frag, heavy, kept_atoms, anchors, end_list, placed)
        fit = None

    product_conf = mol.GetConformer()
    out_atoms = []
    for i in range(mol.GetNumAtoms()):
        pos = product_conf.GetAtomPosition(i)
        out_atoms.append((mol.GetAtomWithIdx(i).GetSymbol(), pos.x, pos.y, pos.z))

    end_new: dict[int, int] = {}
    for step, idx in enumerate(heavy):
        end_new[idx] = len(kept_atoms) + step
    new_bonds = []
    for anchor, end in zip(anchors, end_list):
        anchor_new = kept_atoms.index(anchor)
        distance = float(product_conf.GetAtomPosition(anchor_new).Distance(
            product_conf.GetAtomPosition(end_new[end])))
        new_bonds.append((anchor_new, end_new[end], distance))

    neighbours = {i: set() for i in range(mol.GetNumAtoms())}
    for bond in mol.GetBonds():
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        neighbours[begin].add(end)
        neighbours[end].add(begin)
    contact = None
    for i in range(len(kept_atoms), mol.GetNumAtoms()):
        for j in range(mol.GetNumAtoms()):
            if i == j or j in neighbours[i] or neighbours[i] & neighbours[j]:
                continue
            distance = float(product_conf.GetAtomPosition(i).Distance(
                product_conf.GetAtomPosition(j)))
            if contact is None or distance < contact[0]:
                contact = (distance, i, j)
    assert contact is not None  # a product always has at least one new atom

    charge_after = (charge
                    - sum(source.GetAtomWithIdx(i).GetFormalCharge() for i in removed_union)
                    + Chem.GetFormalCharge(frag))
    return Built(
        atoms=out_atoms,
        kept=len(kept_atoms),
        removed=[len(part) for part in removed],
        new_bonds=new_bonds,
        fit=fit,
        contact=contact,
        formula=(rdMolDescriptors.CalcMolFormula(source),
                 rdMolDescriptors.CalcMolFormula(mol)),
        charge=(charge, charge_after),
        kept_atoms=kept_atoms,
    )
