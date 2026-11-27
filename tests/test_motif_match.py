"""Motif resolution and perceived-structure matching (`build/structure.py`).

Tests the shared Motif matcher used by `campaign target` against synthetic 3D
geometries perceived through the same RDKit pipeline as `species_metadata` and
matched through the same SMARTS engine as `describe --smarts`.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script


def _motif_embed(smiles: str, seed: int = 42) -> list[tuple[str, float, float, float]]:
    from rdkit import Chem, rdBase
    from rdkit.Chem import AllChem

    with rdBase.BlockLogs():
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        assert AllChem.EmbedMolecule(mol, randomSeed=seed) == 0, f"embed failed for {smiles}"
        AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    return [
        (atom.GetSymbol(), conf.GetAtomPosition(i).x,
         conf.GetAtomPosition(i).y, conf.GetAtomPosition(i).z)
        for i, atom in enumerate(mol.GetAtoms())
    ]


def _motif_shift(atoms: list[tuple[str, float, float, float]],
                 dx: float) -> list[tuple[str, float, float, float]]:
    return [(el, x + dx, y, z) for el, x, y, z in atoms]


def test_motif_dioxirane_matches_catalogue_and_raw_smarts_equally():
    print("\nmotif: dioxirane matches by catalogue name and raw SMARTS identically, across charges")
    from chemchi.build import structure
    from chemchi.core.geometry import bonds

    # Dioxirane anion (charge -1) and neutral dioxirane (charge 0): a pattern
    # without charges matches every charge state.
    anion_atoms = _motif_embed("CC(=O)OCC1(CO[C@@](C)([O-])O)OO1")
    by_name = structure.match_motif(anion_atoms, -1, "dioxirane")
    by_smarts = structure.match_motif(
        anion_atoms, -1, "[OX2;r3]1[OX2;r3][CX4;r3]1")

    check("catalogue name dioxirane matches once on the dioxirane anion",
          by_name.status == structure.MOTIF_YES and by_name.count == 1
          and len(by_name.matches) == 1, f"{by_name}")
    check("raw SMARTS gives the exact same MotifMatch",
          by_smarts == by_name, f"{by_smarts} vs {by_name}")

    ring_1based = by_name.matches[0]
    ring_elements = sorted(anion_atoms[idx - 1][0] for idx in ring_1based)
    check("1-based match indices name the C and two ring O atoms",
          ring_elements == ["C", "O", "O"], f"{ring_1based} -> {ring_elements}")
    bond_set = {tuple(sorted(pair)) for pair in bonds(anion_atoms)}
    ring_0based = [idx - 1 for idx in ring_1based]
    ring_pairs = [tuple(sorted((ring_0based[i], ring_0based[j])))
                  for i in range(3) for j in range(i + 1, 3)]
    check("the three matched atoms form a bonded 3-membered ring",
          all(pair in bond_set for pair in ring_pairs), f"{ring_pairs}")

    neutral_atoms = _motif_embed("C1OO1")
    neutral = structure.match_motif(neutral_atoms, 0, "dioxirane")
    check("no charge filter: neutral dioxirane also matches",
          neutral.status == structure.MOTIF_YES and neutral.count == 1
          and neutral.fragment == "C1OO1", f"{neutral}")


def test_motif_ketone_relies_on_perceived_bond_orders():
    print("\nmotif: ketone matches a perceived C=O ketone and rejects an alcohol")
    from chemchi.build import structure

    acetone = _motif_embed("CC(=O)C")
    isopropanol = _motif_embed("CC(O)C")

    hit = structure.match_motif(acetone, 0, "ketone")
    miss = structure.match_motif(isopropanol, 0, "ketone")

    check("ketone matches acetone once",
          hit.status == structure.MOTIF_YES and hit.count == 1
          and len(hit.matches) == 1, f"{hit}")
    elems = sorted(acetone[idx - 1][0] for idx in hit.matches[0])
    check("ketone match indices name the three carbons and carbonyl oxygen",
          elems == ["C", "C", "C", "O"], f"{hit.matches[0]} -> {elems}")
    check("ketone does not match isopropanol (C-O single bond)",
          miss.status == structure.MOTIF_NO and miss.count == 0
          and miss.matches == () and miss.fragment is None, f"{miss}")


def test_motif_reports_holding_fragment_in_multifragment_species():
    print("\nmotif: multi-fragment species reports the fragment holding the match and 1-based offsets")
    from chemchi.build import structure

    water = _motif_embed("O")
    dioxirane = _motif_embed("C1OO1")
    combined = water + _motif_shift(dioxirane, 6.0)

    res = structure.match_motif(combined, 0, "dioxirane")
    check("matches once in the two-fragment species",
          res.status == structure.MOTIF_YES and res.count == 1, f"{res}")
    check("names the dioxirane fragment, not water",
          res.fragment == "C1OO1" and res.fragment_formula == "CH2O2", f"{res}")
    check("1-based indices are offset past the leading water fragment",
          all(idx > len(water) for idx in res.matches[0]),
          f"water={len(water)} match={res.matches[0]}")
    check("1-based indices point at C and two O atoms in the combined geometry",
          sorted(combined[idx - 1][0] for idx in res.matches[0]) == ["C", "O", "O"],
          f"{res.matches[0]}")


def test_motif_failed_perception_is_reported_as_not_searched():
    print("\nmotif: failed bond-order perception reports not searched with no connectivity fallback")
    from chemchi.build import structure

    methane = _motif_embed("C")
    # Charge +3 on CH4 cannot be perceived by RDKit DetermineBondOrders.
    failed = structure.match_motif(methane, 3, "[#6]")
    check("impossible charge reports not searched even for element-only SMARTS",
          failed.status == structure.MOTIF_NOT_SEARCHED and failed.count == 0
          and failed.matches == () and failed.fragment is None
          and failed.fragment_formula is None, f"{failed}")

    no_charge = structure.match_motif(methane, None, "ketone")
    check("missing charge reports not searched",
          no_charge.status == structure.MOTIF_NOT_SEARCHED, f"{no_charge}")

    empty = structure.match_motif([], 0, "ketone")
    check("empty geometry reports not searched",
          empty.status == structure.MOTIF_NOT_SEARCHED, f"{empty}")


def test_motif_unknown_name_raises_named_error_listing_catalogue():
    print("\nmotif: unknown name or invalid SMARTS raises MotifError listing catalogue names")
    from chemchi.build import structure

    all_names = structure.catalogue_names()
    check("catalogue_names includes dioxirane and ketone",
          "dioxirane" in all_names and "ketone" in all_names, f"{all_names}")

    for bad in ("not_a_motif", "", "   ", "[unclosed"):
        try:
            structure.resolve_motif(bad)
        except structure.MotifError as exc:
            msg = str(exc)
            check(f"{bad!r} raises MotifError listing every catalogue name",
                  all(name in msg for name in all_names), msg)
        else:
            check(f"{bad!r} raises MotifError", False, "no error raised")

    # Catalogue lookup is case-insensitive and trims whitespace; raw SMARTS keeps case.
    cat = structure.resolve_motif("  Ketone  ")
    check("trimmed/cased catalogue name resolves to catalogue entry",
          cat.catalogue_name == "ketone" and cat.smarts == "[#6][CX3](=[OX1])[#6]",
          f"{cat}")
    raw = structure.resolve_motif("c1ccccc1")
    check("raw SMARTS preserves case and has no catalogue_name",
          raw.catalogue_name is None and raw.smarts == "c1ccccc1", f"{raw}")

    # Invalid motif fails fast in match_motif even when geometry is empty.
    try:
        structure.match_motif([], None, "not_a_motif")
    except structure.MotifError:
        check("match_motif validates the motif before perception", True, "")
    else:
        check("match_motif validates the motif before perception", False, "no error")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_motif_dioxirane_matches_catalogue_and_raw_smarts_equally",
    "test_motif_ketone_relies_on_perceived_bond_orders",
    "test_motif_reports_holding_fragment_in_multifragment_species",
    "test_motif_failed_perception_is_reported_as_not_searched",
    "test_motif_unknown_name_raises_named_error_listing_catalogue",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
