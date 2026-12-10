"""`chemchi pot target`: store a Target (Motif or exact SMILES) in
`pot.json` and list its Target species ranked by minimax route height.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import bnoh_hpp_tree, run_chemchi, run_json
from support.fixtures import write_candidates_doc, write_plan_doc, write_reference_doc
from support.runner import FAILURES, check, run_script, suite_tmpdir

_CT_EH_TO_KJ = 2625.4996394798254


def _ct_embed_one(smiles: str, seed: int = 7) -> tuple[list[tuple[str, float, float, float]], list[list[int]]]:
    from rdkit import Chem, rdBase
    from rdkit.Chem import AllChem

    with rdBase.BlockLogs():
        mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
        assert AllChem.EmbedMolecule(mol, randomSeed=seed) == 0, f"embed failed: {smiles}"
        AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    atoms = [
        (atom.GetSymbol(), conf.GetAtomPosition(i).x,
         conf.GetAtomPosition(i).y, conf.GetAtomPosition(i).z)
        for i, atom in enumerate(mol.GetAtoms())
    ]
    bonds = sorted(
        [min(b.GetBeginAtomIdx(), b.GetEndAtomIdx()),
         max(b.GetBeginAtomIdx(), b.GetEndAtomIdx())]
        for b in mol.GetBonds()
    )
    return atoms, bonds


def _ct_embed_complex(*smiles_parts: str) -> tuple[list[tuple[str, float, float, float]], list[list[int]]]:
    """Embed one or more molecules separated along +x so each is its own fragment."""
    all_atoms: list[tuple[str, float, float, float]] = []
    all_bonds: list[list[int]] = []
    offset = 0
    for idx, smi in enumerate(smiles_parts):
        atoms, bonds = _ct_embed_one(smi, seed=7 + idx)
        shift = idx * 6.0
        all_atoms.extend((el, x + shift, y, z) for el, x, y, z in atoms)
        all_bonds.extend([u + offset, v + offset] for u, v in bonds)
        offset += len(atoms)
    return all_atoms, all_bonds


def _ct_write_xyz(path: Path, atoms: list, comment: str = "energy: -10.0") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _ct_explore(folder: Path, partners: list[tuple[str, list, list[list[int]]]], *,
                charge: int = 0, ref_energy: float = -20.0) -> Path:
    solvent = "water"
    folder = Path(folder)
    partner_docs = []
    ref_partners = []
    for idx, (label, atoms, bonds) in enumerate(partners):
        pdir = folder / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        p_charge = charge if idx == 0 else 0
        _ct_write_xyz(pdir / "job.xyz", atoms,
                      comment=f"energy: {ref_energy / len(partners):.6f}")
        (pdir / "job.inp").write_text(f"! XTB Opt\n* xyzfile {p_charge} 1 job.xyz\n")
        partner_docs.append({
            "label": label, "job": f"partners/{label}",
            "elements": [a[0] for a in atoms],
            "bonds": bonds,
        })
        ref_partners.append({
            "label": label, "job": "pools/A", "source": "etkdg",
            "energy_eh": ref_energy / len(partners),
        })
    cand = {
        "schema": 5,
        "partners": partner_docs,
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    }
    write_candidates_doc(folder, cand)
    plan = {
        "schema": 8, "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "pool": {}, "poses": [], "aligned": [], "grids": [],
        "conformers": 1, "crest": {},
    }
    write_plan_doc(folder, plan)
    ref = {
        "schema": 1, "level": "GFN2-xTB", "solvent": solvent,
        "partners": ref_partners,
        "energy_eh": ref_energy,
    }
    write_reference_doc(folder, ref)
    return folder


def _ct_saddle(tree: Path, scan: str, rc: list, pc: list,
               height: float) -> None:
    """Write a minimal verified grid record's saddle and its IRC end geometries
    without importing package internals (for black-box conformance)."""
    irc_dir = tree / "grids" / scan / "irc"
    _ct_write_xyz(irc_dir / "minF.xtbopt.xyz", rc, "energy: -20.0 gnorm: 0.001")
    _ct_write_xyz(irc_dir / "minB.xtbopt.xyz", pc, "energy: -20.0 gnorm: 0.001")
    record = {
        "scan": scan, "kind": "grid", "answer": 1,
        "job": f"grids/{scan}/full",
        "energy_eh": -20.0 + height / _CT_EH_TO_KJ,
        "imaginary": -460.0, "imaginary_modes": [-460.0],
        "height_kj": height, "verified": True, "no_irc": False,
        "reaction": {"formed": [["C", "N"]], "broken": [["C", "O"]]},
        "ends": {"rc": f"grids/{scan}/irc/minF.xtbopt",
                 "pc": f"grids/{scan}/irc/minB.xtbopt"},
        "rc_energy_eh": -20.0, "pc_energy_eh": -20.0, "barrier_kj": height,
    }
    (tree / "grids" / scan / "grid.json").write_text(
        json.dumps({"schema": 2, "saddle": record}, indent=1) + "\n")


def _ct_build_ammonolysis_campaign(root: Path) -> Path:
    """Build a synthetic methyl-formate + ammonia (C2H7NO2) campaign:
      start: COC=O + N  (methyl formate + ammonia)
      s_add (+90 kJ): COC=O . N -> COC(N)O  (tetrahedral intermediate)
      s_elim (+75 kJ): COC(N)O -> NC=O . CO  (formamide + methanol; amide, reachable at +90 kJ)
      s_unconn (+50 kJ): CC(=O)N . O -> CC(=O)O . N  (acetamide + water; amide, unreachable)
    """
    mf_atoms, mf_bonds = _ct_embed_one("COC=O", seed=7)
    nh3_atoms, nh3_bonds = _ct_embed_one("N", seed=8)
    start_atoms = mf_atoms + [(el, x + 6.0, y, z) for el, x, y, z in nh3_atoms]
    ti_atoms, _ = _ct_embed_complex("COC(N)O")
    prod_atoms, _ = _ct_embed_complex("NC=O", "CO")
    acet_atoms, _ = _ct_embed_complex("CC(=O)N", "O")
    acid_atoms, _ = _ct_embed_complex("CC(=O)O", "N")

    e0 = -20.000000
    f1 = _ct_explore(
        root / "ammonolysis",
        [("A", mf_atoms, mf_bonds), ("B", nh3_atoms, nh3_bonds)],
        charge=0, ref_energy=e0)
    _ct_saddle(f1, "s_add", start_atoms, ti_atoms, 90.0)
    _ct_saddle(f1, "s_elim", ti_atoms, prod_atoms, 75.0)
    _ct_saddle(f1, "s_unconn", acet_atoms, acid_atoms, 50.0)

    camp = root
    code_i, _, err_i = run_json(["--root", str(root), "pot", "init", str(camp)])
    assert code_i == 0, err_i
    return camp


def test_campaign_target_motif_smiles_stored_nomatch_and_errors():
    print("\ncampaign target: motif, --smiles, no match, stored re-query, and no-target error")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        camp = _ct_build_ammonolysis_campaign(root)

        # 1. No Target set yet -> named error.
        code_none, out_none, err_none = run_chemchi(
            ["--root", str(root), "pot", "target", str(camp)])
        check("querying with no stored Target exits 2 naming the missing Target",
              code_none == 2 and "no Target is set" in (out_none + err_none),
              f"{code_none} {(out_none + err_none)!r}")

        # 2. Motif query: --motif amide ranks reachable formamide+methanol first
        #    at +90.0 kJ/mol and unreachable acetamide+water last as no connected route.
        code_m, doc_m, err_m = run_json(
            ["--root", str(root), "pot", "target", str(camp), "--motif", "amide"])
        code_mt, txt_m, _ = run_chemchi(
            ["--root", str(root), "pot", "target", str(camp)])
        rows = (doc_m or {}).get("target_species", [])
        check("motif amide finds two Target species ranked reachable-first then unreachable",
              code_m == 0 and code_mt == 0 and len(rows) == 2
              and rows[0]["connected"] is True
              and abs(rows[0]["route_height_kj"] - 90.0) < 0.2
              and rows[0]["fragment"] == "NC=O"
              and rows[0]["match_count"] == 1
              and len(rows[0]["first_match"]) == 3
              and len(rows[0]["matches"]) == 1
              and rows[1]["connected"] is False
              and rows[1]["route_height_kj"] is None
              and rows[1]["fragment"] == "CC(N)=O",
              f"{code_m} {rows} {err_m!r}")
        check("text output shows route height, fragment, 1-based atoms, no connected route, and footer",
              "+90.0 kJ/mol" in txt_m and "no connected route" in txt_m
              and "fragment: NC=O" in txt_m and "searched 5 species (0 not searched)" in txt_m
              and "across 1 step" in txt_m,
              f"{txt_m!r}")

        # 3. Stored Target re-queried with no flags returns the exact same result.
        code_re, doc_re, err_re = run_json(
            ["--root", str(root), "pot", "target", str(camp)])
        check("stored motif Target re-queried with no flags gives identical JSON",
              code_re == 0 and doc_re == doc_m, f"{code_re} {err_re!r}")

        # 4. Exact --smiles query replaces stored Target and matches by species_id.
        code_s, doc_s, err_s = run_json(
            ["--root", str(root), "pot", "target", str(camp),
             "--smiles", "NC=O.CO"])
        s_rows = (doc_s or {}).get("target_species", [])
        check("--smiles NC=O.CO matches formamide+methanol by species_id at +90.0 kJ/mol",
              code_s == 0 and len(s_rows) == 1
              and s_rows[0]["species_id"] == rows[0]["species_id"]
              and s_rows[0]["connected"] is True
              and abs(s_rows[0]["route_height_kj"] - 90.0) < 0.2,
              f"{code_s} {doc_s} {err_s!r}")

        # Re-querying with no flags now uses the stored --smiles Target.
        code_sre, doc_sre, _ = run_json(
            ["--root", str(root), "pot", "target", str(camp)])
        check("stored --smiles Target replaced the earlier motif Target",
              code_sre == 0 and doc_sre["target"]["kind"] == "smiles"
              and doc_sre == doc_s, f"{doc_sre}")

        # 5. No match: --motif dioxirane prints `no verified species matches` with counts.
        code_nm, doc_nm, err_nm = run_json(
            ["--root", str(root), "pot", "target", str(camp), "--motif", "dioxirane"])
        code_nmt, txt_nm, _ = run_chemchi(
            ["--root", str(root), "pot", "target", str(camp)])
        check("no-match query exits 0, returns empty target_species, and prints counts",
              code_nm == 0 and code_nmt == 0
              and doc_nm["target_species"] == []
              and doc_nm["searched"] == 5 and doc_nm["not_searched"] == 0
              and doc_nm["member_count"] == 1
              and "no verified species matches" in txt_nm
              and "searched 5 species (0 not searched) across 1 step" in txt_nm,
              f"{code_nm} {doc_nm} {txt_nm!r} {err_nm!r}")

        # 6. Invalid motif and invalid SMILES exit 2 without overwriting stored Target.
        code_bm, _, err_bm = run_chemchi(
            ["--root", str(root), "pot", "target", str(camp), "--motif", "not_a_motif"])
        code_bs, _, err_bs = run_chemchi(
            ["--root", str(root), "pot", "target", str(camp), "--smiles", "[invalid"])
        code_after, doc_after, _ = run_json(
            ["--root", str(root), "pot", "target", str(camp)])
        check("invalid motif lists catalogue names and invalid SMILES is refused",
              code_bm == 2 and "dioxirane" in err_bm
              and code_bs == 2 and "not a valid SMILES" in err_bs,
              f"{code_bm} {err_bm!r} / {code_bs} {err_bs!r}")
        check("failed queries do not overwrite the stored Target in pot.json",
              code_after == 0 and doc_after["target"]["value"] == "dioxirane",
              f"{doc_after}")


def test_campaign_target_reports_failed_perception_as_not_searched():
    print("\ncampaign target: species with failed bond-order perception is counted as not searched")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        methane, ch4_bonds = _ct_embed_one("C")
        # Impossible charge +3 on CH4: DetermineBondOrders fails.
        _ct_explore(root / "bad_charge", [("A", methane, ch4_bonds)],
                         charge=3, ref_energy=-10.0)
        camp = root
        run_json(["--root", str(root), "pot", "init", str(camp)])

        code, doc, err = run_json(
            ["--root", str(root), "pot", "target", str(camp), "--motif", "[#6]"])
        check("failed perception is reported as not_searched, never dropped silently",
              code == 0 and doc["target_species"] == []
              and doc["searched"] == 0 and doc["not_searched"] == 1
              and len(doc["not_searched_species"]) == 1,
              f"{code} {doc} {err!r}")


def test_campaign_status_target_states_and_route_by_species_id():
    print("\ncampaign status & route: Target line in all three states, and route --to <species id>")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        camp = _ct_build_ammonolysis_campaign(root)

        # State 1: no Target set -> no target line in text, target=None in JSON.
        c0, d0, e0 = run_json(["--root", str(root), "pot", "status", str(camp)])
        c0t, t0, _ = run_chemchi(["--root", str(root), "pot", "status", str(camp)])
        check("status with no Target omits target line and sets target=None",
              c0 == 0 and c0t == 0 and d0["target"] is None
              and "target:" not in t0, f"{c0} {d0} {t0!r} {e0!r}")

        # State 2: Target set, not reached -> `target: dioxirane — not reached`.
        run_json(["--root", str(root), "pot", "target", str(camp), "--motif", "dioxirane"])
        c1, d1, e1 = run_json(["--root", str(root), "pot", "status", str(camp)])
        c1t, t1, _ = run_chemchi(["--root", str(root), "pot", "status", str(camp)])
        check("status with unreached Target prints 'target: dioxirane — not reached'",
              c1 == 0 and c1t == 0
              and d1["target"] is not None and d1["target"]["reached"] is False
              and d1["target"]["best_height_kj"] is None
              and "target: dioxirane \u2014 not reached" in t1,
              f"{c1} {d1.get('target')} {t1!r} {e1!r}")

        # State 3: Target set, reached -> `target: amide — reached, best 90.0 kJ`.
        _, doc_amide, _ = run_json(
            ["--root", str(root), "pot", "target", str(camp), "--motif", "amide"])
        best_row = doc_amide["target_species"][0]
        sp_id = best_row["species_id"]
        geom_rel = best_row["geometry"]

        c2, d2, e2 = run_json(["--root", str(root), "pot", "status", str(camp)])
        c2t, t2, _ = run_chemchi(["--root", str(root), "pot", "status", str(camp)])
        check("status with reached Target prints 'target: amide — reached, best 90.0 kJ'",
              c2 == 0 and c2t == 0
              and d2["target"] is not None and d2["target"]["reached"] is True
              and abs(d2["target"]["best_height_kj"] - 90.0) < 0.2
              and d2["target"]["best_species_id"] == sp_id
              and "target: amide \u2014 reached, best 90.0 kJ" in t2,
              f"{c2} {d2.get('target')} {t2!r} {e2!r}")

        # Route by species id matches route by that species' geometry.
        cr_id, dr_id, er_id = run_json(
            ["--root", str(root), "pot", "route", str(camp), "--to", sp_id])
        cr_gm, dr_gm, er_gm = run_json(
            ["--root", str(root), "pot", "route", str(camp),
             "--to", str((camp / geom_rel).resolve())])
        check("route --to <species id> gives the exact same routes as --to <geometry>",
              cr_id == 0 and cr_gm == 0
              and dr_id["connected"] == dr_gm["connected"] is True
              and dr_id["routes"] == dr_gm["routes"]
              and dr_id["target"]["species_id"] == sp_id,
              f"{cr_id} {er_id!r} vs {cr_gm} {er_gm!r}")

        # Unknown species id and non-existent reference both exit 2 with named errors.
        cu1, _, eu1 = run_chemchi(
            ["--root", str(root), "pot", "route", str(camp),
             "--to", "sp_0000000000000000"])
        cu2, _, eu2 = run_chemchi(
            ["--root", str(root), "pot", "route", str(camp),
             "--to", "neither_id_nor_path"])
        check("unknown species id and bogus ref exit 2 with named errors",
              cu1 == 2 and "species id not found" in eu1
              and cu2 == 2 and "endpoint does not exist" in eu2,
              f"{cu1} {eu1!r} / {cu2} {eu2!r}")


def test_pot_target_smiles_finds_a_one_molecule_target_as_a_fragment():
    print("\npot target --smiles: a one-molecule Target matches as a fragment of a bimolecular species")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bnoh_hpp_tree(root)
        pot = root
        code_i, _, err_i = run_json(["--root", str(root), "pot", "init", str(pot)])
        assert code_i == 0, err_i

        code, doc, err = run_json(["--root", str(root), "pot", "target", str(pot),
                                   "--smiles", "O=Cc1ccccc1"])
        code_t, txt, _ = run_chemchi(["--root", str(root), "pot", "target", str(pot)])
        rows = (doc or {}).get("target_species", [])
        check("benzaldehyde is found inside CC(C)(O)OO.O=Cc1ccccc1.[H][H], fragment named",
              code == 0 and code_t == 0 and len(rows) == 1
              and rows[0]["smiles"] == "CC(C)(O)OO.O=Cc1ccccc1.[H][H]"
              and rows[0]["fragment"] == "O=Cc1ccccc1"
              and rows[0]["fragment_formula"] == "C7H6O"
              and rows[0]["match_count"] == 1
              and len(rows[0]["first_match"]) == 14
              and rows[0]["connected"] is True
              and abs(rows[0]["route_height_kj"] - 115.0) < 0.2
              and "fragment: O=Cc1ccccc1" in txt
              and "no verified species matches" not in txt,
              f"{code} {rows} {txt!r} {err!r}")

        code_m, doc_m, err_m = run_json(["--root", str(root), "pot", "target", str(pot),
                                         "--smiles", "O=Cc1ccccc1.[H][H]"])
        code_3, doc_3, err_3 = run_json(["--root", str(root), "pot", "target", str(pot),
                                         "--smiles", "O=Cc1ccccc1", "--mult", "3"])
        check("a multi-fragment Target matches the whole species only, and the mult must agree",
              code_m == 0 and doc_m["target_species"] == []
              and code_3 == 0 and doc_3["target_species"] == [],
              f"{doc_m} {err_m!r} / {doc_3} {err_3!r}")


def test_pot_target_smiles_matches_imine_isolated_and_with_water():
    print("\npot target --smiles: CC=NC matches isolated CC=NC and two-fragment CC=NC.O, rejects isomers/mult/charge")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        hemi_atoms, hemi_bonds = _ct_embed_one("CNC(C)O", seed=7)
        imine_water_atoms, _ = _ct_embed_complex("CC=NC", "O")
        imine_atoms, imine_bonds = _ct_embed_one("CC=NC", seed=9)
        enamine_atoms, _ = _ct_embed_one("C=CNC", seed=10)
        water_atoms, water_bonds = _ct_embed_one("O", seed=11)
        imine_two_water_atoms, _ = _ct_embed_complex("CC=NC", "O", "O")

        # Step 1: dehydration CNC(C)O -> CC=NC.O (two-fragment product with E/Z imine)
        f_dehyd = _ct_explore(
            root / "dehydration", [("A", hemi_atoms, hemi_bonds)],
            charge=0, ref_energy=-20.0)
        _ct_saddle(f_dehyd, "s_dehyd", hemi_atoms, imine_water_atoms, 65.0)

        # Step 2: isolated CC=NC -> C=CNC (constitutional isomer of CC=NC)
        f_iso = _ct_explore(
            root / "isolated", [("A", imine_atoms, imine_bonds)],
            charge=0, ref_energy=-15.0)
        _ct_saddle(f_iso, "s_taut", imine_atoms, enamine_atoms, 80.0)

        # Step 3: extra-water complex CNC(C)O.O -> CC=NC.O.O (superset of CC=NC.O)
        hemi_water_atoms, _ = _ct_embed_complex("CNC(C)O", "O")
        f_extra = _ct_explore(
            root / "extra_water",
            [("A", hemi_atoms, hemi_bonds), ("B", water_atoms, water_bonds)],
            charge=0, ref_energy=-25.0)
        _ct_saddle(f_extra, "s_extra", hemi_water_atoms, imine_two_water_atoms, 40.0)

        # Step 4: wrong-charge CC=NC (charge +1)
        _ct_explore(
            root / "charged", [("A", imine_atoms, imine_bonds)],
            charge=1, ref_energy=-14.5)

        pot = root
        code_i, _, err_i = run_json(["--root", str(root), "pot", "init", str(pot)])
        assert code_i == 0, err_i

        # 1. Single-fragment --smiles CC=NC matches isolated CC=NC (fragment_match=False)
        #    and both multi-fragment complexes CC=NC.O and CC=NC.O.O (fragment_match=True),
        #    and skips the isomer C=CNC and charged CC=NC (+1).
        code, doc, err = run_json(
            ["--root", str(root), "pot", "target", str(pot), "--smiles", "CC=NC"])
        rows = (doc or {}).get("target_species", [])
        by_formula = {r["formula"]: r for r in rows}
        check("CC=NC matches isolated CC=NC and multi-fragment CC=NC.O with fragment_match flags",
              code == 0 and len(rows) == 3
              and "C3H7N" in by_formula
              and by_formula["C3H7N"]["fragment_match"] is False
              and by_formula["C3H7N"]["charge"] == 0
              and "C3H9NO" in by_formula
              and by_formula["C3H9NO"]["fragment_match"] is True
              and by_formula["C3H9NO"]["fragment"] == "CC=NC"
              and by_formula["C3H9NO"]["connected"] is True
              and abs(by_formula["C3H9NO"]["route_height_kj"] - 65.0) < 0.2
              and "C3H11NO2" in by_formula
              and by_formula["C3H11NO2"]["fragment_match"] is True,
              f"{code} {rows} {err!r}")

        # 2. pot route --to <sp_id> works directly on the fragment-matched CC=NC.O species.
        sp_complex = by_formula["C3H9NO"]["species_id"]
        cr, dr, er = run_json(
            ["--root", str(root), "pot", "route", str(pot), "--to", sp_complex])
        check("pot route --to <sp_id> routes directly to the fragment-matched CC=NC.O species",
              cr == 0 and dr["connected"] is True and dr["target"]["species_id"] == sp_complex,
              f"{cr} {dr} {er!r}")

        # 3. Multi-fragment --smiles CC=NC.O requires the exact full multiset:
        #    matches CC=NC.O (fragment_match=False), not isolated CC=NC or CC=NC.O.O.
        cm, dm, em = run_json(
            ["--root", str(root), "pot", "target", str(pot), "--smiles", "CC=NC.O"])
        m_rows = (dm or {}).get("target_species", [])
        check("multi-fragment --smiles CC=NC.O matches only exact CC=NC.O multiset",
              cm == 0 and len(m_rows) == 1
              and m_rows[0]["species_id"] == sp_complex
              and m_rows[0]["fragment_match"] is False,
              f"{cm} {m_rows} {em!r}")

        # 4. Non-matching constitutional isomer (CCC=N), wrong multiplicity (--mult 3),
        #    and wrong charge with identical C3H7N connectivity (CC=[N+]C):
        #    CC=[N+]C (charge +1) must not match any neutral CC=NC or CC=NC.O species.
        ci, di, _ = run_json(
            ["--root", str(root), "pot", "target", str(pot), "--smiles", "CCC=N"])
        c3, d3, _ = run_json(
            ["--root", str(root), "pot", "target", str(pot), "--smiles", "CC=NC", "--mult", "3"])
        cc, dc, _ = run_json(
            ["--root", str(root), "pot", "target", str(pot), "--smiles", "CC=[N+]C"])
        cc_rows = (dc or {}).get("target_species", [])
        check("isomer, wrong multiplicity, and wrong charge do not match neutral species",
              ci == 0 and di["target_species"] == []
              and c3 == 0 and d3["target_species"] == []
              and cc == 0 and len(cc_rows) == 1
              and cc_rows[0]["charge"] == 1
              and cc_rows[0]["fragment_match"] is False,
              f"{di} / {d3} / {dc}")


BLACK_BOX_TESTS = [
    "test_pot_target_smiles_finds_a_one_molecule_target_as_a_fragment",
    "test_pot_target_smiles_matches_imine_isolated_and_with_water",
    "test_campaign_target_motif_smiles_stored_nomatch_and_errors",
    "test_campaign_target_reports_failed_perception_as_not_searched",
    "test_campaign_status_target_states_and_route_by_species_id",
]

SLOW_TESTS = []

TESTS = [
    "test_campaign_target_motif_smiles_stored_nomatch_and_errors",
    "test_pot_target_smiles_finds_a_one_molecule_target_as_a_fragment",
    "test_pot_target_smiles_matches_imine_isolated_and_with_water",
    "test_campaign_target_reports_failed_perception_as_not_searched",
    "test_campaign_status_target_states_and_route_by_species_id",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
