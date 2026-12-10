"""`chemchi pot frontier`: open vs already-branched (including spectator-stripped)
detection, minimax barrier + ΔE_kj, spectator & describe hints, SMILES Target
MCS + Δformula, Motif Target partial-match + atom indices, and --sort barrier
vs --sort target.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import _route_saddle, bnoh_hpp_tree, run_chemchi, run_json
from support.fixtures import write_candidates_doc, write_plan_doc, write_reference_doc
from support.fixtures import grid_section, write_grid_section, fake_vfukui_xtb
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _fr_smiles_atoms(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _fr_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _fr_explore_folder(folder, partners_spec, *, solvent="water",
                       ref_energy=-20.0, source=None):
    from chemchi.core.geometry import bonds

    folder = Path(folder)
    partner_docs = []
    ref_partners = []
    for label, atoms, charge, mult, header in partners_spec:
        pdir = folder / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _fr_write_xyz(pdir / "job.xyz", atoms, comment=f"energy: {ref_energy:.6f}")
        inp_lines = []
        if header:
            inp_lines.append(header)
        inp_lines += ["! XTB Opt", f"* xyzfile {charge} {mult} job.xyz"]
        (pdir / "job.inp").write_text("\n".join(inp_lines) + "\n")
        partner_docs.append({
            "label": label,
            "job": f"partners/{label}",
            "elements": [a[0] for a in atoms],
            "bonds": [list(pair) for pair in bonds(atoms)],
        })
        ref_partners.append({
            "label": label, "job": f"pools/{label}", "source": "crest",
            "energy_eh": ref_energy / len(partners_spec),
        })
    cand_doc = {
        "schema": 5, "partners": partner_docs,
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None, "source": source,
        "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    }
    if source is None:
        del cand_doc["source"]
    write_candidates_doc(folder, cand_doc)
    plan_doc = {
        "schema": 8, "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "pool": {}, "poses": [], "aligned": [], "grids": [],
        "conformers": 1, "crest": {},
    }
    write_plan_doc(folder, plan_doc)
    ref_doc = {
        "schema": 1, "level": "GFN2-xTB", "solvent": solvent,
        "partners": ref_partners, "energy_eh": ref_energy,
    }
    write_reference_doc(folder, ref_doc)
    return folder


def _shift(atoms, dx=8.0):
    return [(el, x + dx, y, z) for el, x, y, z in atoms]


def _set_end_energy(folder, scan, side, energy_eh):
    irc = Path(folder) / "grids" / scan / "irc"
    for name in (f"min{side}.xtbopt.xyz", f"end{side}.xyz"):
        path = irc / name
        if path.is_file():
            lines = path.read_text().splitlines()
            lines[1] = f"energy: {energy_eh:.6f} gnorm: 0.001"
            path.write_text("\n".join(lines) + "\n")
    doc = grid_section(folder, scan, "saddle")
    if doc is not None:
        key = "rc_energy_eh" if side == "F" else "pc_energy_eh"
        doc[key] = energy_eh
        write_grid_section(folder, scan, saddle=doc)


def test_frontier_open_branched_spectators_delta_e_and_hints():
    print("\npot frontier: open vs spectator-stripped branched, ΔE_kj, spectators, describe hints, filters")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _fr_smiles_atoms("CCO")
        ethene = _fr_smiles_atoms("C=C")
        water = _fr_smiles_atoms("O")
        acetald = _fr_smiles_atoms("CC=O")
        h2 = _fr_smiles_atoms("[H][H]")
        dme = _fr_smiles_atoms("COC")

        # Layer 1 starts from ethanol (E=-11.500000 Eh) with 3 verified saddles:
        # s1: eth -> ethene + H2O (barrier 80 kJ, product E=-11.490000 -> ΔE=+26.3 kJ)
        # s2: eth -> acetaldehyde + H2 (barrier 110 kJ, product E=-11.495000 -> ΔE=+13.1 kJ)
        # s3: eth -> dimethyl ether (barrier 140 kJ, product E=-11.505000 -> ΔE=-13.1 kJ)
        gen1 = _fr_explore_folder(
            root / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.500000)
        _route_saddle(gen1, "s1", eth, ethene + _shift(water),
                      energy=-11.47, height=80.0, barrier=80.0)
        _set_end_energy(gen1, "s1", "F", -11.500000)
        _set_end_energy(gen1, "s1", "B", -11.490000)
        _route_saddle(gen1, "s2", eth, acetald + _shift(h2),
                      energy=-11.458, height=110.0, barrier=110.0)
        _set_end_energy(gen1, "s2", "F", -11.500000)
        _set_end_energy(gen1, "s2", "B", -11.495000)
        _route_saddle(gen1, "s3", eth, dme,
                      energy=-11.446, height=140.0, barrier=140.0)
        _set_end_energy(gen1, "s3", "F", -11.500000)
        _set_end_energy(gen1, "s3", "B", -11.505000)

        # Branch ethene (stripping spectator H2O) into gen2!
        _fr_explore_folder(
            root / "gen2",
            [("A", ethene, 0, 1, "# chemchi draft: gen1/grids/s1/irc/minB.xtbopt")],
            solvent="water", ref_energy=-7.000000, source={"kind": "enumerated"})

        pot_dir = root
        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--name", "eth-frontier",
                  "--solvent", "water", "--medium", "basic", "--ph", "9.0"])

        # Default frontier: hides ethene+H2O (branched via stripped fragment in gen2)
        # and starts, leaving only acetald+H2 (110 kJ) and dme (140 kJ) sorted by barrier!
        code, doc, err = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir)])
        code_txt, txt, err_txt = run_chemchi(
            ["--root", str(root), "pot", "frontier", str(pot_dir)])
        rows = (doc or {}).get("frontier", [])
        check("default frontier hides spectator-stripped branched species and sorts by barrier",
              code == 0 and code_txt == 0
              and doc["counts"]["open"] == 2
              and doc["counts"]["branched"] == 1
              and len(rows) == 2
              and abs(rows[0]["height_kj"] - 110.3) < 0.2
              and abs(rows[1]["height_kj"] - 141.8) < 0.2
              and abs(rows[0]["delta_e_kj"] - 13.1) < 0.2
              and abs(rows[1]["delta_e_kj"] - (-13.1)) < 0.2
              and "aldehyde" in rows[0]["motifs"]
              and "aldehyde" in rows[0]["new_motifs"]
              and "ether" in rows[1]["motifs"]
              and "ether" in rows[1]["new_motifs"]
              and rows[0]["ring_closures"] == []
              and rows[1]["ring_closures"] == []
              and "motifs: +aldehyde" in txt
              and "motifs: +ether" in txt
              and "hints:" not in txt,
              f"{code} {code_txt} counts={doc and doc.get('counts')} rows={rows} txt={txt!r} {err!r} {err_txt!r}")

        # --all reveals the branched ethene+H2O with spectator H2O flagged!
        code_all, all_doc, _ = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--all"])
        branched_rows = [r for r in (all_doc or {}).get("frontier", [])
                         if r["status"] == "branched"]
        check("--all reveals spectator-stripped branched species with spectator: H2O",
              code_all == 0 and len(branched_rows) == 1
              and "H2O" in branched_rows[0]["spectators"],
              f"{branched_rows}")

        # --ceiling 120 and --top 1 filter cleanly.
        code_c, c_doc, _ = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--ceiling", "120"])
        code_t, t_doc, _ = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--top", "1"])
        check("--ceiling and --top filter frontier rows",
              code_c == 0 and len(c_doc["frontier"]) == 1
              and abs(c_doc["frontier"][0]["height_kj"] - 110.3) < 0.2
              and code_t == 0 and len(t_doc["frontier"]) == 1,
              f"{c_doc} {t_doc}")


def test_frontier_keeps_product_probed_species_open_until_enumerated():
    print("\npot frontier: a --product child step leaves its parent open and probed; an enumerating one branches it")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _fr_smiles_atoms("CCO")
        ethene = _fr_smiles_atoms("C=C")
        water = _fr_smiles_atoms("O")
        gen1 = _fr_explore_folder(
            root / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            ref_energy=-11.5, source={"kind": "product", "value": "C=C.O"})
        _route_saddle(gen1, "s1", eth, ethene + _shift(water),
                      energy=-11.47, height=80.0, barrier=80.0)
        _set_end_energy(gen1, "s1", "F", -11.5)
        _set_end_energy(gen1, "s1", "B", -11.49)
        _fr_explore_folder(
            root / "gen2",
            [("A", ethene, 0, 1, "# chemchi draft: gen1/grids/s1/irc/minB.xtbopt")],
            ref_energy=-7.0, source={"kind": "mapped", "value": "[CH2:1]=[CH2:2]>>"})
        run_json(["--root", str(root), "pot", "init", str(root), "--solvent", "water"])

        code, doc, err = run_json(["--root", str(root), "pot", "frontier", str(root), "--all"])
        code_t, txt, _ = run_chemchi(["--root", str(root), "pot", "frontier", str(root), "--all"])
        pair = next((r for r in (doc or {}).get("frontier", []) if not r["is_start"]
                     and len(r["fragments"]) == 2), {})
        starts = [r for r in (doc or {}).get("frontier", []) if r["is_start"]]
        check("a species only a --mapped step starts from stays open and probed; "
              "each --product/--mapped start reports its own probe",
              code == 0 and code_t == 0
              and pair.get("status") == "open" and pair.get("probed_steps") == 1
              and len(starts) == 2 and all(r["probed_steps"] == 1 for r in starts)
              and doc["counts"]["branched"] == 0
              and "probed: 1 hypothesis" in txt,
              f"{code} {pair} {starts} {txt!r} {err!r}")

        # Linking gen2 to its parent species (as `pot branch` does) keeps the probe.
        import json
        gen2_step = root / "gen2" / "step.json"
        gen2_doc = json.loads(gen2_step.read_text(encoding="utf-8"))
        gen2_doc["parent"] = {"step": "../gen1", "species": pair.get("species_id")}
        gen2_step.write_text(json.dumps(gen2_doc), encoding="utf-8")
        code_p, doc_p, err_p = run_json(["--root", str(root), "pot", "frontier", str(root)])
        pair_p = next((r for r in (doc_p or {}).get("frontier", [])
                       if len(r["fragments"]) == 2), {})
        check("a --mapped child step linked by its parent section leaves the parent open",
              code_p == 0 and pair_p.get("status") == "open"
              and pair_p.get("probed_steps") == 1,
              f"{code_p} {pair_p} {err_p!r}")

        # A third step without `source` (written before the key) enumerates ethene.
        _fr_explore_folder(
            root / "gen3",
            [("A", ethene, 0, 1, "# chemchi draft: gen1/grids/s1/irc/minB.xtbopt")],
            ref_energy=-7.0)
        code3, doc3, err3 = run_json(["--root", str(root), "pot", "frontier", str(root), "--all"])
        pair3 = next((r for r in (doc3 or {}).get("frontier", []) if not r["is_start"]
                      and len(r["fragments"]) == 2), {})
        check("an enumerating (or legacy, sourceless) child step branches it and clears the probe",
              code3 == 0 and pair3.get("status") == "branched"
              and pair3.get("probed_steps") == 0 and doc3["counts"]["open"] == 0,
              f"{code3} {pair3} {doc3 and doc3.get('counts')} {err3!r}")


def test_frontier_target_steering_smiles_and_motif():
    print("\npot frontier: SMILES MCS + Δformula, Motif partial-match + atom indices, and --sort target")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Start: propane (CCC) -> two open intermediates:
        # s1 (low barrier 60 kJ): propene (C=CC) — far from acetic acid target (CC(=O)O)
        # s2 (higher barrier 130 kJ): acetaldehyde + methane (CC=O + C) — closer to CC(=O)O!
        start_mol = _fr_smiles_atoms("CCCO")
        far_mol = _fr_smiles_atoms("C=CC")
        water = _fr_smiles_atoms("O")
        close_mol = _fr_smiles_atoms("CCC=O")
        h2 = _fr_smiles_atoms("[H][H]")

        gen1 = _fr_explore_folder(
            root / "gen1", [("A", start_mol, 0, 1, "# chemchi new: smiles CCCO")],
            solvent="water", ref_energy=-15.0)
        _route_saddle(gen1, "s1", start_mol, far_mol + _shift(water),
                      energy=-14.977, height=60.0, barrier=60.0)
        _set_end_energy(gen1, "s1", "F", -15.0)
        _set_end_energy(gen1, "s1", "B", -14.99)
        _route_saddle(gen1, "s2", start_mol, close_mol + _shift(h2),
                      energy=-14.95, height=130.0, barrier=130.0)
        _set_end_energy(gen1, "s2", "F", -15.0)
        _set_end_energy(gen1, "s2", "B", -14.98)

        pot_dir = root
        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--solvent", "water"])

        # 1. SMILES Target: propanoic acid (CCC(=O)O) — not yet reached.
        # close_mol (CCC=O + H2) shares 3 heavy bonds (C-C-C=O) vs far_mol (C=CC + O) shares 2.
        run_json(["--root", str(root), "pot", "target", str(pot_dir),
                  "--smiles", "CCC(=O)O"])
        code_b, b_doc, _ = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--sort", "barrier"])
        code_t, t_doc, _ = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--sort", "target"])
        code_tt, t_txt, _ = run_chemchi(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--sort", "target"])
        b_rows = (b_doc or {}).get("frontier", [])
        t_rows = (t_doc or {}).get("frontier", [])
        check("SMILES target: --sort barrier puts 60 kJ first, --sort target bubbles closest MCS precursor first",
              code_b == 0 and code_t == 0 and code_tt == 0
              and len(b_rows) == 2 and len(t_rows) == 2
              and b_rows[0]["height_kj"] < 70.0
              and t_rows[0]["height_kj"] > 120.0
              and t_rows[0]["target_proximity"]["kind"] == "smiles"
              and t_rows[0]["target_proximity"]["score"] > t_rows[1]["target_proximity"]["score"]
              and bool(t_rows[0]["target_proximity"]["delta_formula"])
              and "bonds" in t_txt and "\u0394formula:" in t_txt,
              f"barrier={b_rows} target={t_rows} txt={t_txt!r}")

        # 2. Motif Target: carboxylic acid (`C(=O)[OH]`) — not yet reached.
        # close_mol (CCC=O) matches the C=O sub-pattern (2/3 motif atoms) with 0-based atom indices!
        run_json(["--root", str(root), "pot", "target", str(pot_dir),
                  "--motif", "C(=O)[OH]"])
        code_m, m_doc, err_m = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--sort", "target"])
        code_mt, m_txt, _ = run_chemchi(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--sort", "target"])
        m_rows = (m_doc or {}).get("frontier", [])
        top_prox = m_rows[0]["target_proximity"] if m_rows else None
        check("Motif target: finds largest connected sub-pattern with 0-based atom indices and sorts by target",
              code_m == 0 and code_mt == 0 and len(m_rows) == 2
              and m_rows[0]["height_kj"] > 120.0
              and top_prox is not None and top_prox["kind"] == "motif"
              and top_prox["matched_atoms"] == 2 and top_prox["motif_atoms"] == 3
              and len(top_prox["atom_indices"]) == 2
              and all(isinstance(i, int) and i >= 0 for i in top_prox["atom_indices"])
              and "motif atoms (atoms:" in m_txt,
              f"m_rows={m_rows} txt={m_txt!r} err={err_m!r}")


def test_frontier_ranks_target_fragments_by_bond_order_and_flags_weak_tss():
    print("\npot frontier --sort target: fragment-level MCS and Δformula; pot frontier / species flag weak IRCs")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bnoh_hpp_tree(root)
        pot = root
        run_json(["--root", str(root), "pot", "init", str(pot)])
        run_json(["--root", str(root), "pot", "target", str(pot), "--smiles", "O=Cc1ccccc1"])

        code, doc, err = run_json(["--root", str(root), "pot", "frontier", str(pot),
                                   "--sort", "target"])
        code_t, txt, _ = run_chemchi(["--root", str(root), "pot", "frontier", str(pot),
                                      "--sort", "target"])
        rows = (doc or {}).get("frontier", [])
        prox = [r["target_proximity"] or {} for r in rows]
        check("exact Target > hydrate (-H2O) > unreacted alcohol (-H2), scores not tied",
              code == 0 and code_t == 0 and len(rows) == 3
              and [p.get("fragment") for p in prox]
              == ["O=Cc1ccccc1", "OC(O)c1ccccc1", "OCc1ccccc1"]
              and [p.get("delta_formula") for p in prox] == ["exact", "-H2O", "-H2"]
              and prox[0]["score"] == 1.0
              and prox[0]["score"] > prox[1]["score"] > prox[2]["score"]
              and doc["target"]["reached"] is True
              and "\u0394formula: -H2O" in txt and "\u0394formula: exact" in txt
              and "-C3H10O3" not in txt,
              f"{code} {prox} {txt!r} {err!r}")
        check("the row reached through the weak TS carries its IRC and OptTS flags; others none",
              len(rows) == 3
              and [f["code"] for f in rows[0]["quality"]]
              == ["irc_not_converged", "irc_short", "ts_relaxed"]
              and all(f["scan"] == "s_ald" for f in rows[0]["quality"])
              and rows[1]["quality"] == [] and rows[2]["quality"] == []
              and "! irc_not_converged (s_ald)" in txt
              and "! irc_short (s_ald): IRC forward descended 0.3 kJ/mol" in txt,
              f"{rows and [r['quality'] for r in rows]} {txt!r}")

        code_s, sp_doc, err_s = run_json(["--root", str(root), "pot", "species", str(pot)])
        code_st, sp_txt, _ = run_chemchi(["--root", str(root), "pot", "species", str(pot)])
        flagged = {row["smiles"]: [f["code"] for f in row["quality"]]
                   for row in (sp_doc or {}).get("species", [])}
        check("pot species shows the same flags on the species its weak TS reaches",
              code_s == 0 and code_st == 0
              and flagged.get("CC(C)(O)OO.O=Cc1ccccc1.[H][H]")
              == ["irc_not_converged", "irc_short", "ts_relaxed"]
              and flagged.get("CC(C)(O)O.OC(O)c1ccccc1") == []
              and "! ts_relaxed (s_ald): OptTS converged on ORCA's relaxed rule" in sp_txt,
              f"{code_s} {flagged} {sp_txt!r} {err_s!r}")


def test_quality_and_proximity_edge_cases():
    print("\nsaddle quality with missing outputs or a missing IRC direction; SMILES proximity on one fragment")
    from chemchi.build.frontier import smiles_target_proximity
    from chemchi.core.pot_quality import saddle_quality

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        record = {"job": "grids/s/full", "energy_eh": -20.0}
        check("a saddle with no IRC or OptTS output carries no flags",
              saddle_quality(tree, record) == [] and saddle_quality(tree, {}) == [],
              f"{saddle_quality(tree, record)}")
        irc = tree / "grids" / "s" / "irc"
        irc.mkdir(parents=True)
        (irc / "job.out").write_text(
            "         *                          FORWARD IRC                      *\n\n"
            "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
            "    0     -20.050000   -0.100000    0.010000  0.001000\n\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        flags = saddle_quality(tree, record)
        check("an IRC that printed only its forward path is short on the backward side",
              [f["code"] for f in flags] == ["irc_short"]
              and flags[0]["message"] == "IRC backward printed no points",
              f"{flags}")

        # A capped tight retry that descended >= 4 kJ/mol on both sides raises no flags.
        from chemchi.core.pot_quality import irc_descended
        (tree / "grids" / "s" / "irc-short").mkdir(parents=True)
        (irc / "job.out").write_text(
            "         *                          FORWARD IRC                      *\n\n"
            "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
            "    0     -20.010000   -6.275000    0.010000  0.001000\n\n"
            "         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *\n\n"
            "         *                          BACKWARD IRC                     *\n\n"
            "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
            "    0     -20.010000   -6.275000    0.010000  0.001000\n\n"
            "         *  MAXIMUM NUMBER OF ITERATIONS REACHED - STOPPING IRC RUN  *\n\n"
            "                             ****ORCA TERMINATED NORMALLY****\n")
        clean_retry_flags = saddle_quality(tree, record)
        check("a capped tight retry that descended cleanly raises no irc_not_converged",
              clean_retry_flags == []
              and irc_descended(irc / "job.out", -20.0, ("forward", "backward"), 20.0)
              and not irc_descended(irc / "job.out", -20.0, ("forward", "backward"), 30.0),
              f"{clean_retry_flags}")

    acid = smiles_target_proximity("CC(=O)O", 0, "CC(=O)[O-]")
    hydrate = smiles_target_proximity("OC(O)c1ccccc1.CC(C)(O)O", 0, "O=Cc1ccccc1")
    check("a one-fragment species keeps its charge in the delta; a fragment's delta is its own",
              acid is not None and acid["delta_formula"] == "-H+"
              and hydrate is not None and hydrate["fragment"] == "OC(O)c1ccccc1"
              and hydrate["delta_formula"] == "-H2O"
              and hydrate["summary"] == "7/8 bonds, 7/8 atoms H-matched",
              f"{acid} {hydrate}")


def test_ts_relaxed_suppresses_xtb_gradient_overachieved_but_keeps_loose_and_dft():
    print("\nts_relaxed: suppress GFN2-xTB gradient overachieved, keep energy nearly converged and DFT")
    from chemchi.core.pot_quality import saddle_quality

    grad_out = (
        "The gradient convergence is overachieved with\n"
        "reasonable convergence on the next cycle\n"
        "***********************HURRAY********************\n"
        "***        THE OPTIMIZATION HAS CONVERGED     ***\n"
        "*************************************************\n"
        "         ****ORCA TERMINATED NORMALLY****\n"
    )
    energy_out = (
        "Everything but the energy has converged. However, the energy\n"
        "is close enough to convergence\n"
        "***********************HURRAY********************\n"
        "***        THE OPTIMIZATION HAS CONVERGED     ***\n"
        "*************************************************\n"
        "         ****ORCA TERMINATED NORMALLY****\n"
    )

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        record = {"job": "grids/s/full", "energy_eh": -20.0}
        full = tree / "grids" / "s" / "full"
        full.mkdir(parents=True)

        # GFN2-xTB + gradient overachieved -> clean (no ts_relaxed).
        (full / "job.inp").write_text("! XTB ALPB(water) OptTS Freq\n* xyzfile 0 1 guess.xyz\n")
        (full / "job.out").write_text(grad_out)
        flags_xtb_grad = saddle_quality(tree, record)
        check("GFN2-xTB gradient overachieved raises no ts_relaxed",
              flags_xtb_grad == [], f"{flags_xtb_grad}")

        # GFN2-xTB + energy nearly converged -> still raises ts_relaxed.
        (full / "job.out").write_text(energy_out)
        flags_xtb_energy = saddle_quality(tree, record)
        check("GFN2-xTB energy nearly converged keeps ts_relaxed",
              [f["code"] for f in flags_xtb_energy] == ["ts_relaxed"]
              and "energy nearly converged" in flags_xtb_energy[0]["message"],
              f"{flags_xtb_energy}")

        # DFT + gradient overachieved -> still raises ts_relaxed.
        (full / "job.inp").write_text("! r2SCAN-3c OptTS Freq\n* xyzfile 0 1 guess.xyz\n")
        (full / "job.out").write_text(grad_out)
        flags_dft_grad = saddle_quality(tree, record)
        check("DFT gradient overachieved keeps ts_relaxed",
              [f["code"] for f in flags_dft_grad] == ["ts_relaxed"]
              and "gradient overachieved" in flags_dft_grad[0]["message"],
              f"{flags_dft_grad}")

        # QM/XTB + gradient overachieved -> still raises ts_relaxed.
        (full / "job.inp").write_text("! B3LYP def2-SVP QM/XTB OptTS Freq\n* xyzfile 0 1 guess.xyz\n")
        flags_qmxtb = saddle_quality(tree, record)
        check("QM/XTB gradient overachieved keeps ts_relaxed",
              [f["code"] for f in flags_qmxtb] == ["ts_relaxed"], f"{flags_qmxtb}")

        # GFN2-xTB detected from output banner when job.inp is absent -> clean.
        (full / "job.inp").unlink()
        (full / "job.out").write_text("  * xtb version 6.6.1\n" + grad_out)
        flags_banner = saddle_quality(tree, record)
        check("GFN2-xTB output banner without job.inp suppresses gradient overachieved",
              flags_banner == [], f"{flags_banner}")


def _pf_write_xyz(path: Path, atoms: list, energy: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\nenergy: {energy:.6f}\n"
        + "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n" for el, x, y, z in atoms),
        encoding="utf-8",
    )


def _pf_write_step_partners(
    step_dir: Path,
    partners: list[tuple[str, str, list, float]],
) -> None:
    from support.fixtures import write_candidates_doc
    from chemchi.core.geometry import bonds

    partner_docs = []
    for label, smi, atoms, energy in partners:
        _pf_write_xyz(step_dir / "partners" / label / "job.xyz", atoms, energy)
        partner_docs.append({
            "label": label,
            "job": f"partners/{label}",
            "smiles": smi,
            "elements": [a[0] for a in atoms],
            "bonds": [list(p) for p in bonds(atoms)],
        })
    write_candidates_doc(step_dir, {
        "partners": partner_docs,
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": "water", "ceiling": 200.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    })


def _pf_h2o2_atoms() -> list:
    return [
        ("O", 0.0, 0.0, 0.0), ("O", 1.45, 0.0, 0.0),
        ("H", -0.3, 0.9, 0.0), ("H", 1.75, -0.9, 0.3),
    ]


def _pf_formaldehyde_atoms() -> list:
    return [
        ("C", 0.0, 0.0, 0.0), ("O", 1.21, 0.0, 0.0),
        ("H", -0.58, 0.94, 0.0), ("H", -0.58, -0.94, 0.0),
    ]


def _pf_methanol_atoms() -> list:
    return [
        ("C", 0.0, 0.0, 0.0), ("O", 1.43, 0.0, 0.0),
        ("H", -0.36, 1.03, 0.0), ("H", -0.36, -0.51, 0.89),
        ("H", -0.36, -0.51, -0.89), ("H", 1.78, 0.89, 0.0),
    ]


def _pf_layer(barrier_kj: float, start_e: float = -10.0, prod_e: float = -10.05):
    from chemchi.core.pot_graph import FolderStart, LayerKey, PotLayer, ReactionEdge, SpeciesNode
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    key = LayerKey("CH4O", 0, 1, "GFN2-xTB", "water")
    start = SpeciesNode(
        id="sp_start", formula="CH4O", charge=0, mult=1, smiles="CO",
        inchikey_fixed_h=None,
        fragments=({"formula": "CH4O", "smiles": "CO", "atom_count": 6},),
        energy_eh=start_e, geometry="step01/sp_start.xyz", folders=("step01",),
    )
    prod = SpeciesNode(
        id="sp_ald", formula="CH2O", charge=0, mult=1, smiles="C=O",
        inchikey_fixed_h=None,
        fragments=({"formula": "CH2O", "smiles": "C=O", "atom_count": 4},),
        energy_eh=prod_e, geometry="step01/sp_ald.xyz", folders=("step01",),
    )
    edge = ReactionEdge(
        folder="step01", scan="s1", job=None, ts=0,
        rc_species="sp_start", pc_species="sp_ald",
        ts_energy_eh=start_e + barrier_kj / EH_TO_KJ_PER_MOL,
        rc_energy_eh=start_e, pc_energy_eh=prod_e,
        imaginary_cm1=-500.0, changes={"formed": [], "broken": []},
        rc_geometry="step01/sp_start.xyz", pc_geometry="step01/sp_ald.xyz",
    )
    return PotLayer(
        key=key, start_ref="step01", start_species_id="sp_start",
        start_energy_eh=start_e,
        nodes={"sp_start": start, "sp_ald": prod},
        edges=(edge,), folders=("step01",),
        folder_starts={"step01": FolderStart("sp_start", start_e)},
    )


def test_frontier_kinetics_advisory_flags_slow_barrier_and_respects_temperature():
    print("\npot frontier: Eyring kinetic advisory fires above 7-day threshold and clears below")
    from chemchi.cli.commands import pot as pot_cmd
    from chemchi.core.pot_frontier import eyring_threshold_kj, pot_frontier
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_manifest import Conditions, PotManifest

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        pot.mkdir()
        layer = _pf_layer(barrier_kj=130.0)
        atoms_map = {
            "step01/sp_start.xyz": _pf_methanol_atoms(),
            "step01/sp_ald.xyz": _pf_formaldehyde_atoms(),
        }

        thresh_298 = eyring_threshold_kj(298.15)
        check("7-day Eyring threshold at 298.15 K is ~106.9 kJ/mol",
              104.0 < thresh_298 < 110.0, f"{thresh_298}")

        old_xtb = os.environ.get("CHEMCHI_XTB")
        os.environ["CHEMCHI_XTB"] = str(Path(tmp) / "no_xtb")
        try:
            manifest_298 = PotManifest(
                schema=2, name="kin",
                conditions=Conditions(solvent="water", temperature_k=298.15),
            )
            graph_298 = PotGraph.in_memory(
                manifest_298, [layer], atoms=atoms_map, pot_dir=pot)
            doc = pot_frontier(graph_298)
            adv = doc["kinetics_advisory"]
            check("kinetics_advisory fires for 130 kJ/mol barrier at 298.15 K",
                  isinstance(adv, dict)
                  and adv["best_barrier_kj"] == 130.0
                  and adv["temperature_k"] == 298.15
                  and "130.0 kJ/mol" in str(adv["message"]),
                  f"{adv}")
            lines = pot_cmd._frontier_lines(doc)
            check("text output prints 1-line kinetics: warning",
                  any(line.startswith("kinetics:") and "130.0 kJ/mol" in line
                      for line in lines),
                  f"{lines}")

            manifest_500 = PotManifest(
                schema=2, name="kin",
                conditions=Conditions(solvent="water", temperature_k=500.0),
            )
            graph_500 = PotGraph.in_memory(
                manifest_500, [layer], atoms=atoms_map, pot_dir=pot)
            doc_hot = pot_frontier(graph_500)
            check("kinetics_advisory is None at 500 K where 130 kJ/mol is fast",
                  doc_hot["kinetics_advisory"] is None,
                  f"{doc_hot['kinetics_advisory']}")
            check("no kinetics: line when advisory is None",
                  not any(line.startswith("kinetics:")
                          for line in pot_cmd._frontier_lines(doc_hot)))
        finally:
            if old_xtb is None:
                os.environ.pop("CHEMCHI_XTB", None)
            else:
                os.environ["CHEMCHI_XTB"] = old_xtb


def test_frontier_pairings_rank_untried_pairs_and_fallback_without_xtb():
    print("\npot frontier: untried pairings rank by HOMO-LUMO gap + softness and degrade without xtb")
    import json
    import stat

    from chemchi.cli.commands import pot as pot_cmd
    from chemchi.core.pot_frontier import pot_frontier
    from chemchi.core.pot_graph import PotGraph
    from chemchi.core.pot_manifest import Conditions, PotManifest, Reagent

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        # Parented child step named alphabetically BEFORE root step ("a_child" < "step01")
        # must not be mistaken for the initial step's bulk reagents.
        _pf_write_step_partners(
            pot / "a_child",
            [("A", "C=O", _pf_formaldehyde_atoms(), -6.0),
             ("B", "OO", _pf_h2o2_atoms(), -4.0)],
        )
        child_step = pot / "a_child" / "step.json"
        child_doc = json.loads(child_step.read_text(encoding="utf-8"))
        child_doc["parent"] = {"step": "../step01", "species": "sp_ald"}
        child_step.write_text(json.dumps(child_doc), encoding="utf-8")
        _pf_write_step_partners(
            pot / "step01",
            [("A", "CO", _pf_methanol_atoms(), -6.0),
             ("B", "OO", _pf_h2o2_atoms(), -4.0)],
        )
        # Also test a @JOB reagent with smiles=None.
        nh3_atoms = [
            ("N", 0.0, 0.0, 0.0), ("H", 1.01, 0.0, 0.0),
            ("H", -0.34, 0.95, 0.0), ("H", -0.34, -0.48, 0.82),
        ]
        _pf_write_xyz(pot / "reagents" / "nh3" / "job.xyz", nh3_atoms, -5.0)
        layer = _pf_layer(barrier_kj=70.0)
        atoms_map = {
            "step01/sp_start.xyz": _pf_methanol_atoms(),
            "step01/sp_ald.xyz": _pf_formaldehyde_atoms(),
        }
        manifest = PotManifest(
            schema=2, name="pairpot",
            conditions=Conditions(
                solvent="water", temperature_k=298.15,
                reagents=(Reagent(name="ammonia", smiles=None,
                                  job="reagents/nh3", role="reagent"),),
            ),
        )
        graph = PotGraph.in_memory(manifest, [layer], atoms=atoms_map, pot_dir=pot)

        fake_xtb = Path(tmp) / "fake_xtb.py"
        fake_xtb.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "from pathlib import Path\n"
            "if '--version' in sys.argv:\n"
            "    print('xtb version 6.7.1')\n"
            "    sys.exit(0)\n"
            "xyz = Path(sys.argv[1]).read_text().splitlines()\n"
            "n = int(xyz[0].strip())\n"
            "els = [line.split()[0] for line in xyz[2:2+n]]\n"
            "if 'N' in els:\n"
            "    homo, lumo = -8.0, -1.0\n"
            "elif 'C' in els and n == 4:\n"
            "    homo, lumo = -10.5, -6.5\n"
            "elif 'C' in els:\n"
            "    homo, lumo = -9.5, -2.0\n"
            "else:\n"
            "    homo, lumo = -11.5, 2.0\n"
            "Path('charges').write_text(''.join('0.0\\n' for _ in range(n)))\n"
            "Path('wbo').write_text('')\n"
            "print(f'  1 2.0 -0.3 {homo:.4f} (HOMO)')\n"
            "print(f'  2     0.1 {lumo:.4f} (LUMO)')\n"
            "print('Fukui functions:')\n"
            "print('  # f(+) f(-) f(0)')\n"
            "for i, el in enumerate(els, 1):\n"
            "    val = 0.600 if i == 1 else 0.100\n"
            "    print(f'  {i}{el} {val:.3f} {val:.3f} {val:.3f}')\n",
            encoding="utf-8",
        )
        fake_xtb.chmod(fake_xtb.stat().st_mode | stat.S_IXUSR)

        old_xtb = os.environ.get("CHEMCHI_XTB")
        os.environ["CHEMCHI_XTB"] = str(fake_xtb)
        try:
            doc = pot_frontier(graph)
            pairings = doc["pairings"]
            check("pairings excludes already-tried C=O + OO",
                  isinstance(pairings, list)
                  and all(p["reagent_smiles"] != "OO" for p in pairings),
                  f"{pairings}")
            check("pairings ranks smallest intermolecular HOMO-LUMO gap first (NH3 < CO < H2O)",
                  isinstance(pairings, list)
                  and [p["reagent_smiles"] for p in pairings[:3]] == ["N", "CO", "O"]
                  and pairings[0]["gap_ev"] == 1.5,
                  f"{pairings}")
            lines = pot_cmd._frontier_lines(doc)
            check("text output prints pairings: section with top entries",
                  "pairings:" in lines and any("ammonia" in line for line in lines),
                  f"{lines}")

            cache_dir = pot / "refs" / "vfukui"
            check("vfukui descriptors persisted under refs/vfukui/",
                  cache_dir.is_dir() and any(cache_dir.glob("*.json")),
                  f"{list(cache_dir.glob('*')) if cache_dir.is_dir() else 'missing'}")

            os.environ["CHEMCHI_XTB"] = str(Path(tmp) / "missing_xtb")
            doc_cached = pot_frontier(graph)
            check("second call reuses refs/vfukui/ cache even without xtb",
                  doc_cached["pairings"] == pairings,
                  f"{doc_cached['pairings']}")

            import shutil
            shutil.rmtree(cache_dir)
            doc_no_xtb = pot_frontier(graph)
            check("unavailable xtb with no cache returns empty pairings list without error",
                  doc_no_xtb["pairings"] == [], f"{doc_no_xtb['pairings']}")
        finally:
            if old_xtb is None:
                os.environ.pop("CHEMCHI_XTB", None)
            else:
                os.environ["CHEMCHI_XTB"] = old_xtb


def test_frontier_reagent_point_and_job_toml_ionic_charge():
    print("\npot frontier: @JOB:POINT reagent reads frame index and job.toml ionic charge")
    from chemchi.core.pot_frontier import _conditions_reagents
    from chemchi.core.pot_manifest import Conditions, Reagent

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        state_job = pot / "prot_job"
        state_job.mkdir(parents=True)
        # CREST protonate job: neutral input (chrg = 0), protonated ensemble (+1)
        (state_job / "job.toml").write_text(
            'input = "job.xyz"\n'
            'runtype = "protonate"\n'
            '[[calculation.level]]\n'
            'method = "gfn2"\n'
            'chrg = 0\n'
            'uhf = 0\n',
            encoding="utf-8",
        )
        # Frame 1: H3O+, Frame 2: NH4+
        h3o = [("O", 0.0, 0.0, 0.0), ("H", 0.98, 0.0, 0.0),
               ("H", -0.49, 0.85, 0.0), ("H", -0.49, -0.85, 0.0)]
        nh4 = [("N", 0.0, 0.0, 0.0), ("H", 1.02, 0.0, 0.0),
               ("H", -0.34, 0.96, 0.0), ("H", -0.34, -0.48, 0.83),
               ("H", -0.34, -0.48, -0.83)]
        blocks = []
        for energy, atoms in ((-5.0, h3o), (-6.0, nh4)):
            body = "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n" for el, x, y, z in atoms)
            blocks.append(f"{len(atoms)}\n{energy:.6f}\n{body}")
        (state_job / "protonated.xyz").write_text("".join(blocks), encoding="utf-8")

        cond = Conditions(
            reagents=(Reagent(name="ammonium", smiles=None,
                              job="prot_job:2", role="reagent"),),
        )
        reagents = _conditions_reagents(pot, cond)
        check("loaded frame 2 (NH4+) with +1 charge from job.toml + protonate delta",
              len(reagents) == 1
              and "[NH4+]" in reagents
              and reagents["[NH4+]"].charge == 1
              and reagents["[NH4+]"].unpaired == 0
              and reagents["[NH4+]"].atoms is not None
              and len(reagents["[NH4+]"].atoms) == 5,
              repr(reagents))


def test_frontier_surfaces_new_motifs_and_intramolecular_ring_closures():
    print("\npot frontier: highlights new motifs vs start and intramolecular 5-/6-ring closures")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        start_atoms = _fr_smiles_atoms("CC(=O)OCC(=O)COC(=O)C")
        # Downstream cyclized isomer (C7H10O5: hemiacetal ring + retained ester)
        cyc_atoms = _fr_smiles_atoms("CC(=O)OCC1(O)OCC(=C)O1")

        gen1 = _fr_explore_folder(
            root / "gen1",
            [("A", start_atoms, 0, 1, "# chemchi new: smiles CC(=O)OCC(=O)COC(=O)C")],
            solvent="water", ref_energy=-30.0)
        _route_saddle(gen1, "s1", start_atoms, cyc_atoms,
                      energy=-29.99, height=25.0, barrier=25.0)
        _set_end_energy(gen1, "s1", "F", -30.0)
        _set_end_energy(gen1, "s1", "B", -29.995)

        pot_dir = root
        run_json(["--root", str(root), "pot", "init", str(pot_dir), "--solvent", "water"])

        code, doc, err = run_json(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--all"])
        code_t, txt, err_t = run_chemchi(
            ["--root", str(root), "pot", "frontier", str(pot_dir), "--all"])
        rows = (doc or {}).get("frontier", [])
        start_row = next((r for r in rows if r["is_start"]), None)
        cyc_row = next((r for r in rows if not r["is_start"]), None)
        check("start row carries ester/ketone motifs, no new_motifs, and O2->C5 ring-5 closure",
              code == 0 and code_t == 0 and start_row is not None
              and set(start_row["motifs"]) >= {"ester", "ketone"}
              and start_row["new_motifs"] == []
              and any(c["ring_size"] == 5 and c["nucleophile"] == 2
                      and c["electrophile"] == 5
                      and c["label"] == "ring-5: O2->C5 (ester-O -> ketone-C)"
                      for c in start_row["ring_closures"])
              and "cyclize: ring-5: O2->C5 (ester-O -> ketone-C)" in txt,
              f"{start_row} {txt!r} {err!r} {err_t!r}")
        check("downstream intermediate flags newly formed hemiacetal motif while keeping ester unflagged",
              cyc_row is not None
              and "ester" in cyc_row["motifs"]
              and "hemiacetal" in cyc_row["motifs"]
              and "hemiacetal" in cyc_row["new_motifs"]
              and "ester" not in cyc_row["new_motifs"]
              and "+hemiacetal" in txt,
              f"{cyc_row} {txt!r}")


def test_qm_sites_pick_fukui_atoms_and_weakest_covalent_bonds():
    print("\nqm_sites: top f+/f- heavy atoms with charges, weakest heavy-atom or X-H bonds")
    from chemchi.core.pot_descriptors import qm_sites

    # H2O2 + CH3: O0 O1 C2 H3(on O0) H4(on O1) H5(on C2)
    atoms = [("O", 0, 0, 0), ("O", 1.45, 0, 0), ("C", 3, 0, 0),
             ("H", -0.5, 0.8, 0), ("H", 1.9, 0.8, 0), ("H", 3.5, 0.8, 0)]
    desc = {
        "fp": [0.10, 0.12, 0.30, 0.90, 0.05, 0.80],
        "fm": [0.40, 0.20, 0.01, 0.95, 0.30, 0.70],
        "charges": [-0.30, -0.28, 0.45, 0.20, 0.21, 0.05],
        # C2-H5 is the weakest pair but C-H is never labile; O1-C2 at 0.3 is a contact.
        "wbo": {(0, 1): 0.94, (0, 3): 0.88, (1, 4): 0.97, (2, 5): 0.70, (1, 2): 0.30},
    }
    sites = qm_sites(atoms, desc)
    check("electrophilic atoms are the heavy atoms by f+ with their charges",
          sites is not None and sites["electrophilic"] == [
              {"atom": 2, "element": "C", "f_plus": 0.3, "charge": 0.45},
              {"atom": 1, "element": "O", "f_plus": 0.12, "charge": -0.28},
              {"atom": 0, "element": "O", "f_plus": 0.1, "charge": -0.3}], f"{sites}")
    check("nucleophilic atoms are the heavy atoms by f-",
          sites is not None and [s["atom"] for s in sites["nucleophilic"]] == [0, 1, 2],
          f"{sites}")
    check("weakest bonds skip C-H and sub-0.5 contacts, keep O-H and O-O",
          sites is not None and sites["weak_bonds"] == [
              {"atoms": [0, 3], "elements": ["O", "H"], "order": 0.88},
              {"atoms": [0, 1], "elements": ["O", "O"], "order": 0.94},
              {"atoms": [1, 4], "elements": ["O", "H"], "order": 0.97}], f"{sites}")
    check("the label names each atom 0-based with its value and charge",
          sites is not None and sites["label"] ==
          "elec C2(f+=0.30, q=+0.45), O1(f+=0.12, q=-0.28), O0(f+=0.10, q=-0.30) \u00b7 "
          "nuc O0(f-=0.40, q=-0.30), O1(f-=0.20, q=-0.28), C2(f-=0.01, q=+0.45) \u00b7 "
          "weak O0-H3(0.88), O0-O1(0.94), O1-H4(0.97)", f"{sites and sites['label']}")
    check("descriptors of another geometry or none give None",
          qm_sites(atoms[:5], desc) is None and qm_sites(atoms, None) is None)


def test_frontier_rows_carry_cached_qm_sites_and_degrade_without_xtb():
    print("\npot frontier: open rows carry GFN2-xTB qm_sites, cached, null without xtb")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        start_atoms = _fr_smiles_atoms("CC(=O)OCC(=O)COC(=O)C")
        cyc_atoms = _fr_smiles_atoms("CC(=O)OCC1(O)OCC(=C)O1")
        gen1 = _fr_explore_folder(
            root / "gen1",
            [("A", start_atoms, 0, 1, "# chemchi new: smiles CC(=O)OCC(=O)COC(=O)C")],
            solvent="water", ref_energy=-30.0)
        _route_saddle(gen1, "s1", start_atoms, cyc_atoms,
                      energy=-29.99, height=25.0, barrier=25.0)
        _set_end_energy(gen1, "s1", "F", -30.0)
        _set_end_energy(gen1, "s1", "B", -29.995)
        run_json(["--root", str(root), "pot", "init", str(root), "--solvent", "water"])
        fake = fake_vfukui_xtb(root / "bin")
        calls = root / "bin" / "calls.log"
        frontier = ["--root", str(root), "pot", "frontier", str(root)]

        old_xtb = os.environ.get("CHEMCHI_XTB")
        os.environ["CHEMCHI_XTB"] = str(fake)
        try:
            code, doc, err = run_json(frontier)
            rows = (doc or {}).get("frontier", [])
            open_row = next((r for r in rows if r["status"] == "open"), None)
            sites = (open_row or {}).get("qm_sites") or {}
            heavy = [i for i, atom in enumerate(cyc_atoms) if atom[0] != "H"]
            check("the open row names its last heavy atom most electrophilic and its "
                  "first most nucleophilic, 0-based, under ALPB water",
                  code == 0 and sites.get("electrophilic", [{}])[0].get("atom") == heavy[-1]
                  and sites.get("nucleophilic", [{}])[0].get("atom") == heavy[0]
                  and len(sites.get("weak_bonds") or []) == 3
                  and "--alpb water" in calls.read_text(),
                  f"{code} {err!r} {sites}")
            code_t, txt, _ = run_chemchi(frontier)
            check("text output prints the row's qm: line",
                  code_t == 0 and f"    qm: {sites.get('label')}" in txt, txt)
            runs = len(calls.read_text().splitlines())

            os.environ["CHEMCHI_XTB"] = str(root / "missing_xtb")
            _, doc_cached, _ = run_json(frontier)
            cached_row = next((r for r in doc_cached["frontier"]
                               if r["status"] == "open"), None)
            check("a repeated call reuses refs/vfukui/ without running xtb again",
                  cached_row is not None and cached_row["qm_sites"] == sites
                  and len(calls.read_text().splitlines()) == runs,
                  f"{cached_row and cached_row['qm_sites']}")

            shutil.rmtree(root / "refs" / "vfukui")
            code_none, doc_none, err_none = run_json(frontier)
            check("without xtb or a cache every row's qm_sites is null and the call succeeds",
                  code_none == 0 and all(r["qm_sites"] is None
                                         for r in doc_none["frontier"]),
                  f"{code_none} {err_none!r}")
        finally:
            if old_xtb is None:
                os.environ.pop("CHEMCHI_XTB", None)
            else:
                os.environ["CHEMCHI_XTB"] = old_xtb


BLACK_BOX_TESTS = [
    "test_frontier_ranks_target_fragments_by_bond_order_and_flags_weak_tss",
]
SLOW_TESTS = []
TESTS = [
    "test_frontier_open_branched_spectators_delta_e_and_hints",
    "test_frontier_keeps_product_probed_species_open_until_enumerated",
    "test_frontier_target_steering_smiles_and_motif",
    "test_frontier_ranks_target_fragments_by_bond_order_and_flags_weak_tss",
    "test_quality_and_proximity_edge_cases",
    "test_ts_relaxed_suppresses_xtb_gradient_overachieved_but_keeps_loose_and_dft",
    "test_frontier_kinetics_advisory_flags_slow_barrier_and_respects_temperature",
    "test_frontier_pairings_rank_untried_pairs_and_fallback_without_xtb",
    "test_frontier_reagent_point_and_job_toml_ionic_charge",
    "test_frontier_surfaces_new_motifs_and_intramolecular_ring_closures",
    "test_qm_sites_pick_fukui_atoms_and_weakest_covalent_bonds",
    "test_frontier_rows_carry_cached_qm_sites_and_degrade_without_xtb",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
