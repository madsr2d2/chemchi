"""`chemchi campaign route`: cross-folder layered species graph, minimax route
ranking, unreachable targets, non-teleporting tautomer preparation edges,
cross-layer sub-routes, and strict method/solvent refusal.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import _route_saddle, run_chemchi, run_json
from support.runner import FAILURES, check, run_script, suite_tmpdir

_CR_EH_TO_KJ = 2625.4996394798254


def _cr_embed(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _cr_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _cr_explore(folder, atoms, opts=None):
    from chemchi.core.geometry import bonds

    cfg = opts or {}
    charge = cfg.get("charge", 0)
    solvent = cfg.get("solvent", "water")
    ref_energy = cfg.get("ref_energy", -20.0)
    header = cfg.get("header")
    folder = Path(folder)
    pdir = folder / "partners" / "A"
    pdir.mkdir(parents=True, exist_ok=True)
    _cr_write_xyz(pdir / "job.xyz", atoms, comment=f"energy: {ref_energy:.6f}")
    inp_lines = ([header] if header else []) + [
        "! XTB Opt", f"* xyzfile {charge} 1 job.xyz"]
    (pdir / "job.inp").write_text("\n".join(inp_lines) + "\n")
    cand = {
        "schema": 5,
        "partners": [{
            "label": "A", "job": "partners/A",
            "elements": [a[0] for a in atoms],
            "bonds": [list(pair) for pair in bonds(atoms)],
        }],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    }
    (folder / "candidates.json").write_text(json.dumps(cand, indent=1) + "\n")
    plan = {
        "schema": 8, "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "pool": {}, "poses": [], "aligned": [], "grids": [],
        "conformers": 1, "crest": {},
    }
    (folder / "plan.json").write_text(json.dumps(plan, indent=1) + "\n")
    ref = {
        "schema": 1, "level": "GFN2-xTB", "solvent": solvent,
        "partners": [{"label": "A", "job": "conf", "source": "conf",
                      "energy_eh": ref_energy}],
        "energy_eh": ref_energy,
    }
    (folder / "reference.json").write_text(json.dumps(ref, indent=1) + "\n")
    return folder


def _cr_state_job(folder, runtype, in_atoms, out_atoms, opts=None):
    cfg = opts or {}
    charge = cfg.get("charge", 0)
    solvent = cfg.get("solvent", "water")
    out_energy = cfg.get("out_energy", -19.5)
    header = cfg.get("header")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _cr_write_xyz(folder / "job.xyz", in_atoms, comment="energy: -20.0")
    lines = ([header] if header else []) + [
        'input = "job.xyz"', f'runtype = "{runtype}"',
        "[[calculation.level]]", 'method = "gfn2"', f"chrg = {charge}",
        "uhf = 0",
    ]
    if solvent:
        lines.append(f'alpb = "{solvent}"')
    (folder / "job.toml").write_text("\n".join(lines) + "\n")
    fname = {
        "protonate": "protonated.xyz",
        "deprotonate": "deprotonated.xyz",
        "tautomerize": "tautomers.xyz",
    }[runtype]
    _cr_write_xyz(folder / fname, out_atoms, comment=f"energy: {out_energy:.6f}")
    return folder


def test_cross_folder_minimax_ranking_and_unreachable_target():
    print("\ncampaign route: cross-folder minimax route, cheapest first, --from override, and no connected route")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Four C3H6O isomers: propanal (A), acetone (B), allyl alcohol (C), oxetane (D),
        # plus methoxyethene (E, unconnected).
        sp_a = _cr_embed("CCC=O")
        sp_b = _cr_embed("CC(=O)C")
        sp_c = _cr_embed("C=CCO")
        sp_d = _cr_embed("C1COC1")
        sp_e = _cr_embed("C=COC")

        start_e = -12.000000
        # Folder 1 explores from A:
        #   Route 1 step 1: A -> B at +80 kJ/mol
        #   Direct high path: A -> D at +160 kJ/mol
        #   Unconnected saddle: E -> E (actually E <-> another unconnected, so D vs E)
        f1 = _cr_explore(root / "f1", sp_a, {"solvent": "water", "ref_energy": start_e})
        _route_saddle(f1, "s_ab", sp_a, sp_b,
                      energy=start_e + 80.0 / _CR_EH_TO_KJ, height=80.0, barrier=80.0)
        _route_saddle(f1, "s_ad", sp_a, sp_d,
                      energy=start_e + 160.0 / _CR_EH_TO_KJ, height=160.0, barrier=160.0)
        _route_saddle(f1, "s_ac", sp_a, sp_c,
                      energy=start_e + 110.0 / _CR_EH_TO_KJ, height=110.0, barrier=110.0)

        # Folder 2 explores from B:
        #   Route 1 step 2: B -> D at +95 kJ/mol above A (minimax = max(80, 95) = 95 kJ/mol!)
        #   Route 2 step 2: C -> D at +120 kJ/mol above A (minimax = max(110, 120) = 120 kJ/mol!)
        f2 = _cr_explore(root / "f2", sp_b, {"solvent": "water", "ref_energy": start_e - 0.01})
        _route_saddle(f2, "s_bd", sp_b, sp_d,
                      energy=start_e + 95.0 / _CR_EH_TO_KJ, height=121.0, barrier=95.0)
        _route_saddle(f2, "s_cd", sp_c, sp_d,
                      energy=start_e + 120.0 / _CR_EH_TO_KJ, height=146.0, barrier=120.0)

        # Separate unconnected target file holding E.
        unconn_xyz = root / "f2" / "unconn.xyz"
        _cr_write_xyz(unconn_xyz, sp_e, comment=f"energy: {start_e:.6f}")

        camp = root / "camp"
        run_json(["--root", str(root), "campaign", "init", str(camp)])
        run_json(["--root", str(root), "campaign", "add", str(camp), str(f1), str(f2)])

        target_d = f2 / "scans" / "s_bd" / "irc" / "minB.xtbopt.xyz"
        code, doc, err = run_json(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(target_d)])
        code_txt, text, err_txt = run_chemchi(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(target_d)])
        headlines = [round(r["headline_kj"], 1) for r in (doc or {}).get("routes", [])]
        check("three connected routes ranked cheapest-first: +95.0, +120.0, +160.0 kJ/mol",
              code == 0 and code_txt == 0 and doc["connected"] is True
              and headlines == [95.0, 120.0, 160.0]
              and doc["routes"][0]["via_prep"] is False
              and [s["folder"] for s in doc["routes"][0]["segments"][0]["steps"]]
              == ["../f1", "../f2"],
              f"{code} {headlines} {doc} {err!r}")
        check("text prints start, cheapest minimax route, folders and imaginary modes",
              "start: ../f1" in text and "minimax +95.0 kJ/mol" in text
              and "../f1" in text and "../f2" in text and "-460.0 cm-1" in text,
              f"{text!r}")

        # Override start via --from f2 (starts at B, energy = start_e - 0.01 Eh = -26.25 kJ/mol lower).
        code_from, doc_from, err_from = run_json(
            ["--root", str(root), "campaign", "route", str(camp),
             "--to", str(target_d), "--from", str(f2)])
        expected_from_b = (0.01 * _CR_EH_TO_KJ) + 95.0
        check("--from shifts start reference and headline height cleanly",
              code_from == 0 and doc_from["connected"] is True
              and abs(doc_from["routes"][0]["headline_kj"] - expected_from_b) < 0.2,
              f"{code_from} {doc_from and doc_from['routes'][0]['headline_kj']} vs {expected_from_b} {err_from!r}")

        # Unreachable species E -> no connected route.
        code_u, doc_u, err_u = run_json(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(unconn_xyz)])
        code_ut, txt_u, err_ut = run_chemchi(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(unconn_xyz)])
        check("unreachable target returns connected=False and prints 'no connected route'",
              code_u == 0 and code_ut == 0 and doc_u["connected"] is False
              and doc_u["routes"] == [] and "no connected route" in txt_u,
              f"{code_u} {doc_u} {txt_u!r} {err_u!r}")


def test_tautomer_prep_never_teleports_and_cross_layer_route():
    print("\ncampaign route: tautomerize is a non-barrier prep edge; cross-layer deprotonate splits segments")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Same-layer tautomer pair: propanal (A) and propen-1-ol (B), plus anion (C-) after deprotonation,
        # and anion product (D-).
        sp_a = _cr_embed("CCC=O")
        sp_b = _cr_embed("CC=CO")
        sp_c = _cr_embed("C=CC[O-]")
        sp_d = _cr_embed("CC=C[O-]")

        gen1 = _cr_explore(root / "gen1", sp_a, {"charge": 0, "solvent": "water", "ref_energy": -12.0})
        # Tautomerize job in SAME (C3H6O, 0, 1, GFN2-xTB, water) layer — NO TS connecting A <-> B!
        _cr_state_job(
            root / "taut1", "tautomerize", sp_a, sp_b,
            {"charge": 0, "solvent": "water", "out_energy": -11.98,
             "header": "# chemchi crest job: gen1/partners/A/job.xyz"})
        gen1_b = _cr_explore(
            root / "gen1_b", sp_b,
            {"charge": 0, "solvent": "water", "ref_energy": -11.98,
             "header": "# chemchi draft: taut1 · point 1"})

        # Deprotonate B -> C-, then explore anion layer C- -> D- at +65.0 kJ/mol above C-.
        _cr_state_job(
            root / "deprot1", "deprotonate", sp_b, sp_c,
            {"charge": 0, "solvent": "water", "out_energy": -11.50,
             "header": "# chemchi crest job: gen1_b/partners/A/job.xyz"})
        gen2 = _cr_explore(
            root / "gen2", sp_c,
            {"charge": -1, "solvent": "water", "ref_energy": -11.50,
             "header": "# chemchi draft: deprot1 · point 1"})
        _route_saddle(gen2, "s_cd", sp_c, sp_d,
                      energy=-11.50 + 65.0 / _CR_EH_TO_KJ, height=65.0, barrier=65.0)

        camp = root / "camp"
        run_json(["--root", str(root), "campaign", "init", str(camp)])
        run_json(["--root", str(root), "campaign", "add", str(camp), str(gen2)])

        # Query 1: same-layer tautomer target (gen1 -> taut1 -> gen1_b).
        # Must NOT report a 0 kJ/mol reaction barrier; must mark via_prep=True, headline_kj=None!
        code_t, doc_t, err_t = run_json(
            ["--root", str(root), "campaign", "route", str(camp),
             "--from", str(gen1), "--to", str(gen1_b)])
        code_tt, txt_t, _ = run_chemchi(
            ["--root", str(root), "campaign", "route", str(camp),
             "--from", str(gen1), "--to", str(gen1_b)])
        check("tautomer prep hop does not teleport as a 0-barrier reaction route",
              code_t == 0 and code_tt == 0 and doc_t["connected"] is True
              and doc_t["routes"][0]["via_prep"] is True
              and doc_t["routes"][0]["headline_kj"] is None
              and doc_t["routes"][0]["prep_steps"][0]["kind"] == "tautomerize"
              and "preparation, no barrier" in txt_t,
              f"{code_t} {doc_t} {txt_t!r} {err_t!r}")

        # Query 2: multi-generation cross-layer target D- (gen1 -> taut -> deprot -> gen2 -> D-).
        target_d = gen2 / "scans" / "s_cd" / "irc" / "minB.xtbopt.xyz"
        code_x, doc_x, err_x = run_json(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(target_d)])
        route_x = (doc_x or {}).get("routes", [{}])[0]
        prep_kinds = [p["kind"] for p in route_x.get("prep_steps", [])]
        last_seg = route_x.get("segments", [{}])[-1]
        check("cross-layer route quotes barrier (+65.0 kJ/mol) only inside anion layer, joined by named prep edges",
              code_x == 0 and doc_x["connected"] is True
              and route_x["via_prep"] is True and route_x["headline_kj"] is None
              and "deprotonate" in prep_kinds
              and abs(last_seg["max_height_kj"] - 65.0) < 0.2
              and last_seg["layer"]["charge"] == -1,
              f"{code_x} {route_x} {err_x!r}")


def test_campaign_route_refuses_method_or_solvent_mismatch():
    print("\ncampaign route: strict refusal when explore members mix solvents in one composition")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sp_a = _cr_embed("CCO")
        f_water = _cr_explore(root / "f_water", sp_a, {"solvent": "water", "ref_energy": -11.5})
        f_gas = _cr_explore(root / "f_gas", sp_a, {"solvent": None, "ref_energy": -11.4})

        camp = root / "camp"
        run_json(["--root", str(root), "campaign", "init", str(camp)])
        run_json(["--root", str(root), "campaign", "add", str(camp), str(f_water), str(f_gas)])

        code, out, err = run_chemchi(
            ["--root", str(root), "campaign", "route", str(camp), "--to", str(f_water)])
        check("mixed water/gas explore folders exit 2 naming the mismatch",
              code == 2 and "method/solvent mismatch" in (out + err)
              and "water" in (out + err) and "gas" in (out + err),
              f"{code} {(out + err)!r}")


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_cross_folder_minimax_ranking_and_unreachable_target",
    "test_tautomer_prep_never_teleports_and_cross_layer_route",
    "test_campaign_route_refuses_method_or_solvent_mismatch",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
