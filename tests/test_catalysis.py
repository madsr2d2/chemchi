"""Catalysed Candidates (Relay proton shuttle and Spectator H-bonded
rearrangements) in `build.catalysis`, `build.enumeration`, `core.pot_aligned`,
and `cli.commands.propose`."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import candidates_doc, run_chemchi, step_doc
from support.runner import FAILURES, check, run_script

from chemchi.build import catalysis, enumeration
from chemchi.core import pot_aligned
from chemchi.core.candidates import as_candidates


def _cat_partner(label: str, smiles: str) -> dict:
    from rdkit import Chem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    elements = [atom.GetSymbol() for atom in mol.GetAtoms()]
    bonds = sorted([min(b.GetBeginAtomIdx(), b.GetEndAtomIdx()),
                    max(b.GetBeginAtomIdx(), b.GetEndAtomIdx())]
                   for b in mol.GetBonds())
    return {"label": label, "elements": elements, "bonds": bonds,
            "smiles": smiles}


def _cat_canon(smiles: str) -> str:
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    return Chem.MolToSmiles(mol, isomericSmiles=False) if mol else smiles


def test_detect_catalyst_auto_explicit_and_none():
    print("\n#570: detect_catalyst auto-enables small protic shuttles and respects explicit overrides")
    h2o2 = _cat_partner("A", "OO")
    h2o = _cat_partner("A", "O")
    acetone = _cat_partner("B", "CC(=O)C")
    ch2o = _cat_partner("B", "C=O")
    ethene_a = _cat_partner("A", "C=C")
    ethene_b = _cat_partner("B", "C=C")
    big_cat = _cat_partner("A", "c1ccc(O)cc1")  # phenol: 7 heavy atoms (> 6)

    check("H2O2 + acetone auto-detects A",
          catalysis.detect_catalyst([h2o2, acetone]) == "A",
          f"{catalysis.detect_catalyst([h2o2, acetone])}")
    check("acetone + H2O auto-detects B",
          catalysis.detect_catalyst([_cat_partner("A", "CC(=O)C"),
                                     _cat_partner("B", "O")]) == "B",
          "expected B")
    check("tiny pair H2O + CH2O returns None",
          catalysis.detect_catalyst([h2o, ch2o]) is None,
          f"{catalysis.detect_catalyst([h2o, ch2o])}")
    check("non-protic pair C=C + C=C returns None",
          catalysis.detect_catalyst([ethene_a, ethene_b]) is None,
          "expected None")
    check("large phenol (7 heavy atoms) is not auto-detected but honours --catalyst A",
          catalysis.detect_catalyst([big_cat, acetone]) is None
          and catalysis.detect_catalyst([big_cat, acetone], explicit="A") == "A",
          "expected None auto and A explicit")
    check("--catalyst none disables auto-detection",
          catalysis.detect_catalyst([h2o2, acetone], explicit="none") is None,
          "expected None")


def test_relay_and_spectator_candidates_on_bridge_and_acetic_acid():
    print("\n#570: Relay and Spectator Candidates capture enolisation, bifunctional shuttle and polar rearrangements")
    # 1. Acetic acid + acetone at max_form=1, max_break=1: ordinary enumeration
    # cannot form 2 bonds, while catalysis adds both 1-O and 1,3-bifunctional relays.
    acoh = _cat_partner("A", "CC(=O)O")
    acetone = _cat_partner("B", "CC(=O)C")
    check("AcOH exposes both 1-atom X-H and 1,3-bifunctional Y=Z-X-H sites",
          len(catalysis.protic_xh_sites(acoh)) == 1
          and len(catalysis.bifunctional_13_sites(acoh)) == 1,
          f"xh={catalysis.protic_xh_sites(acoh)} bi={catalysis.bifunctional_13_sites(acoh)}")
    acoh_cat: list = []
    acoh_cands = enumeration.enumerate_sets(
        [acoh, acetone], max_form=1, max_break=1, max_changes=2,
        catalyst="A", catalysed=acoh_cat)
    enol_smi = _cat_canon("C=C(C)O")
    acoh_smi = _cat_canon("CC(=O)O")
    enol_hits = [
        c for c in acoh_cands
        if {_cat_canon(p["smiles"]) for p in c["products"]} == {enol_smi, acoh_smi}
    ]
    check("AcOH + acetone generates both 1-O and 1,3-bifunctional enolisation relays",
          len(enol_hits) == 2 and len(acoh_cat) >= 2,
          f"enol_hits={len(enol_hits)} catalysed={len(acoh_cat)}")

    # 2. H2O2 + 1,3-diacetoxyacetone: enol (Relay) + 6-ring & oxetane (Spectator)
    h2o2 = _cat_partner("A", "OO")
    bridge = _cat_partner("B", "CC(=O)OCC(=O)COC(=O)C")
    region = [("A", i) for i in range(4)] + [
        ("B", i) for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 16, 17, 18)
    ]
    cat_entries = catalysis.catalysed_candidates(
        [h2o2, bridge], catalyst_label="A", region=region)
    prod_sets = [
        {_cat_canon(p["smiles"]) for p in c["products"]}
        for c in cat_entries
    ]
    want_enol = {_cat_canon("CC(=O)OC=C(O)COC(C)=O"), "OO"}
    want_6ring = {_cat_canon("CC(=O)OC1(C)OCC(=O)CO1"), "OO"}
    want_oxetane = {_cat_canon("CC(=O)OCC1(OC(C)=O)CO1"), "OO"}
    check("model system produces Relay enol and Spectator 6-ring & oxetane",
          want_enol in prod_sets and want_6ring in prod_sets
          and want_oxetane in prod_sets,
          f"cat_entries={len(cat_entries)}")

    # --catalyst none leaves out Spectator rearrangements at max_form=1, max_break=0
    with_cat = enumeration.enumerate_sets(
        [h2o2, bridge], max_form=1, max_break=0, max_changes=1, region=region)
    no_cat = enumeration.enumerate_sets(
        [h2o2, bridge], max_form=1, max_break=0, max_changes=1, region=region,
        catalyst="none")
    with_sets = [{_cat_canon(p["smiles"]) for p in c["products"]} for c in with_cat]
    no_sets = [{_cat_canon(p["smiles"]) for p in c["products"]} for c in no_cat]
    check("auto-catalysis adds Relay + Spectator while --catalyst none omits them",
          want_enol in with_sets and want_6ring in with_sets
          and want_6ring not in no_sets and len(no_cat) < len(with_cat),
          f"no_cat={len(no_cat)} with_cat={len(with_cat)}")


def test_spectator_docking_pairs_and_propose_catalyst_cli():
    print("\n#570: Spectator docking anchor and propose --catalyst CLI")
    h2o2 = _cat_partner("A", "OO")
    bridge = _cat_partner("B", "CC(=O)OCC(=O)COC(=O)C")
    spec_change = [
        {"atoms": [["B", 2], ["B", 5]], "classes": [2, 5], "kind": "formed"},
    ]
    doc = as_candidates({
        "schema": 5, "partners": [h2o2, bridge],
        "candidates": [{"rank": 1, "changes": spec_change, "products": []}],
    })
    sym = pot_aligned.Symmetry(doc)
    check("Spectator Candidate has no cross-partner forming_pairs but gets an H-bond docking anchor",
          pot_aligned.forming_pairs(spec_change) == []
          and len(pot_aligned.docking_pairs(sym, spec_change)) == 1,
          f"docking={pot_aligned.docking_pairs(sym, spec_change)}")
    a_idx, b_idx = pot_aligned.docking_pairs(sym, spec_change)[0]
    check("docking anchor pairs catalyst protic H with substrate acceptor O",
          h2o2["elements"][a_idx] == "H" and bridge["elements"][b_idx] == "O",
          f"A:{a_idx}({h2o2['elements'][a_idx]}) B:{b_idx}({bridge['elements'][b_idx]})")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, smi in (("A", "O"), ("B", "CC(=O)CO")):
            code, _out, err = run_chemchi(
                ["new", "--smiles", smi, "--draft", str(root / name),
                 "--no-focus"])
            check(f"draft {name} created", code == 0, err)
        out_auto = root / "auto.json"
        code_auto, out_text_auto, err_auto = run_chemchi(
            ["pot", "propose", str(root / "A"), str(root / "B"),
             "--enumerate", "--max-form", "1", "--max-break", "1",
             "--max-changes", "2", "--out", str(out_auto)])
        out_none = root / "none.json"
        code_none, out_text_none, err_none = run_chemchi(
            ["pot", "propose", str(root / "A"), str(root / "B"),
             "--enumerate", "--max-form", "1", "--max-break", "1",
             "--max-changes", "2", "--catalyst", "none",
             "--out", str(out_none)])
        code_bad, _out_bad, err_bad = run_chemchi(
            ["pot", "propose", str(root / "A"), "--enumerate",
             "--catalyst", "A", "--out", str(root / "bad.json")])
        auto_doc = candidates_doc(out_auto) if out_auto.is_file() else {}
        none_doc = candidates_doc(out_none) if out_none.is_file() else {}
        roles = {name: [partner["role"] for partner in step_doc(path)["partners"]]
                 for name, path in (("auto", out_auto), ("none", out_none))
                 if path.is_file()}
        check("the step document names the detected catalyst partner's role",
              roles == {"auto": ["catalyst", "substrate"],
                        "none": ["substrate", "substrate"]}, f"{roles}")
        check("propose --enumerate auto-enables catalysis and --catalyst none disables it",
              code_auto == 0 and code_none == 0
              and len(auto_doc.get("candidates") or []) > len(none_doc.get("candidates") or [])
              and "catalysed:" in out_text_auto
              and "catalysed:" not in out_text_none,
              f"auto={len(auto_doc.get('candidates') or [])} none={len(none_doc.get('candidates') or [])} out={out_text_auto!r} err={err_auto!r} {err_none!r}")
        check("--catalyst on one-partner enumeration is refused",
              code_bad != 0 and "--catalyst" in err_bad,
              f"exit={code_bad} err={err_bad!r}")


TESTS = [
    "test_detect_catalyst_auto_explicit_and_none",
    "test_relay_and_spectator_candidates_on_bridge_and_acetic_acid",
    "test_spectator_docking_pairs_and_propose_catalyst_cli",
]
SLOW_TESTS = []
BLACK_BOX_TESTS = []


if __name__ == "__main__":
    run_script(TESTS, SLOW_TESTS, globals(), FAILURES)
    sys.exit(1 if FAILURES else 0)
