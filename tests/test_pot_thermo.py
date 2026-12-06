"""`chemchi pot thermo`: quasi-RRHO parsing, 1 M standard-state stoichiometry
adjustment (unimolecular vs bimolecular vs termolecular, solution vs gas),
lowest-unique-saddle selection, caching in `step.json["thermo"]`, and
preservation across `pot prune`.
"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import (
    run_chemchi,
    run_json,
    write_candidates_doc,
    write_grid_section,
    write_plan_doc,
    write_reference_doc,
)
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _th_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n",
        encoding="utf-8",
    )


def _th_fake_xtb(directory, log_path):
    """Stand-in `xtb` binary that records every invocation and emits
    deterministic quasi-RRHO `--hess` output based on atom count."""
    script = Path(directory) / "fake_xtb.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        f"log = Path({str(log_path)!r})\n"
        "argv = sys.argv[1:]\n"
        "xyz_lines = Path(argv[0]).read_text().splitlines()\n"
        "n_atoms = int(xyz_lines[0].strip())\n"
        "ctrl_text = ''\n"
        "if '--input' in argv:\n"
        "    ctrl_text = Path(argv[argv.index('--input') + 1]).read_text()\n"
        "with log.open('a') as fh:\n"
        "    fh.write(json.dumps({'argv': argv, 'n_atoms': n_atoms, 'ctrl': ctrl_text}) + '\\n')\n"
        "if '--hess' not in argv:\n"
        "    sys.exit(2)\n"
        "# Distinct G_corr per species size: 0.010 Eh per atom\n"
        "g_corr = 0.010 * n_atoms\n"
        "energy = -5.0 * n_atoms\n"
        "free_e = energy + g_corr\n"
        "imag = 1 if n_atoms >= 6 else 0\n"
        "print(f' :  # imaginary freq.                       {imag}      :')\n"
        "print(' ::                  THERMODYNAMIC                  ::')\n"
        "print(f' :: zero point energy           {g_corr + 0.02:.12f} Eh   ::')\n"
        "print(f' :: G(RRHO) contrib.            {g_corr:.12f} Eh   ::')\n"
        "print(f' | TOTAL ENERGY              {energy:.12f} Eh   |')\n"
        "print(f' | TOTAL FREE ENERGY         {free_e:.12f} Eh   |')\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def _th_build_step(
    step_dir,
    *,
    solvent="water",
    include_duplicate=True,
    partner_smiles=("O", "O"),
):
    """Build a finished bimolecular step with two unique reactions (and an
    optional higher-barrier duplicate conformer saddle for the first reaction)."""
    from chemchi.core.geometry import bonds

    step_dir = Path(step_dir)
    # Partner A: H2O (3 atoms); Partner B: H2 (2 atoms) -> complex 5 atoms?
    # Use 3-atom H2O + 3-atom H2O-like (H-O-H and H-H-H? No, H2O + CH2O or H2O + H2O -> 6 atoms)
    partner_a = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    partner_b = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, -0.93, 0.0)]
    ref_e = -10.0

    partners_doc = []
    ref_partners = []
    for (label, atoms, energy), smi in zip(
        (("A", partner_a, -5.0), ("B", partner_b, -5.0)),
        partner_smiles,
    ):
        pdir = step_dir / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _th_write_xyz(pdir / "job.xyz", atoms, comment=f"energy: {energy:.6f}")
        (pdir / "job.inp").write_text("! XTB Opt\n* xyzfile 0 1 job.xyz\n", encoding="utf-8")
        partners_doc.append({
            "label": label,
            "job": f"partners/{label}",
            "smiles": smi,
            "elements": [a[0] for a in atoms],
            "bonds": [list(pair) for pair in bonds(atoms)],
        })
        ref_partners.append({
            "label": label,
            "job": f"partners/{label}",
            "source": "xtb",
            "identity": f"id-{label}",
            "energy_eh": energy,
        })

    # Separated RC geometry: A at origin, B shifted by 4 A
    rc_atoms = list(partner_a) + [(el, x + 4.0, y, z) for el, x, y, z in partner_b]
    # Product 1: H3O + OH (proton transfer)
    pc1_atoms = [
        ("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0),
        ("O", 4.0, 0.0, 0.0), ("H", 0.0, -0.96, 0.0), ("H", 4.96, 0.0, 0.0),
    ]
    # Product 2: H2O2 + H2 (O-O bond formed, H-H bond formed)
    pc2_atoms = [
        ("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", 4.0, 0.0, 0.0),
        ("O", 1.45, 0.0, 0.0), ("H", 2.41, 0.0, 0.0), ("H", 4.74, 0.0, 0.0),
    ]
    ts1_low = [(el, x + 0.01, y, z) for el, x, y, z in rc_atoms]
    ts1_high = [(el, x + 0.02, y, z) for el, x, y, z in rc_atoms]
    ts2 = [(el, x + 0.03, y, z) for el, x, y, z in rc_atoms]

    write_candidates_doc(step_dir, {
        "schema": 5,
        "partners": partners_doc,
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None,
        "source": {"kind": "enumerated"},
        "solvent": solvent,
        "ceiling": 150.0,
        "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    })
    write_reference_doc(step_dir, {
        "schema": 1,
        "level": "GFN2-xTB",
        "solvent": solvent,
        "partners": ref_partners,
        "energy_eh": ref_e,
    })

    scans = [
        ("scan-rxn1-low", ts1_low, rc_atoms, pc1_atoms, -9.96),   # +105.02 kJ/mol
        ("scan-rxn2", ts2, rc_atoms, pc2_atoms, -9.94),           # +157.53 kJ/mol
    ]
    if include_duplicate:
        scans.append(
            ("scan-rxn1-high", ts1_high, rc_atoms, pc1_atoms, -9.95),  # +131.27 kJ/mol
        )

    plan_grids = []
    for scan_name, ts_atoms, rc_a, pc_a, ts_e in scans:
        plan_grids.append({
            "name": scan_name,
            "start": "s1",
            "answer": 1,
            "candidates": [1],
            "drivers": [],
        })
        grid_dir = step_dir / "grids" / scan_name
        full_dir = grid_dir / "full"
        irc_dir = grid_dir / "irc"
        full_dir.mkdir(parents=True, exist_ok=True)
        irc_dir.mkdir(parents=True, exist_ok=True)
        _th_write_xyz(full_dir / "ts.xyz", ts_atoms, comment="the full OptTS geometry")
        _th_write_xyz(full_dir / "job.xyz", ts_atoms, comment="ts")
        (full_dir / "job.inp").write_text("! XTB OptTS\n* xyzfile 0 1 guess.xyz\n", encoding="utf-8")
        (full_dir / "job.out").write_text("****ORCA TERMINATED NORMALLY****\n", encoding="utf-8")
        (irc_dir / "job.out").write_text("****ORCA TERMINATED NORMALLY****\n", encoding="utf-8")
        _th_write_xyz(irc_dir / "minF.xtbopt.xyz", rc_a, comment="rc")
        _th_write_xyz(irc_dir / "minB.xtbopt.xyz", pc_a, comment="pc")
        height_kj = (ts_e - ref_e) * 2625.4996394799
        saddle = {
            "scan": scan_name,
            "job": f"grids/{scan_name}/full",
            "energy_eh": ts_e,
            "height_kj": height_kj,
            "barrier_kj": height_kj + 5.0,
            "rc_energy_eh": ref_e - 0.002,
            "pc_energy_eh": ref_e + 0.01,
            "ends": {
                "rc": f"grids/{scan_name}/irc/minF.xtbopt",
                "pc": f"grids/{scan_name}/irc/minB.xtbopt",
            },
            "imaginary_modes": [-500.0],
            "verified": True,
            "reaction": {"formed": [], "broken": []},
            "candidate": 1,
        }
        write_grid_section(
            step_dir,
            scan_name,
            name=scan_name,
            start="s1",
            drivers=[],
            axes=[],
            e_stop=None,
            rows=[],
            computed=0,
            not_computed=0,
            above_ceiling=False,
            saddle=saddle,
            answer={"status": "done", "candidates": [1]},
            guess=1,
            guess_energy=ts_e,
            reference={"energy_eh": ref_e},
        )
    write_plan_doc(step_dir, {
        "schema": 8,
        "solvent": solvent,
        "ceiling": 150.0,
        "starts": 1,
        "pool": {},
        "poses": [],
        "aligned": [],
        "grids": plan_grids,
        "conformers": 1,
        "crest": {},
    })


def test_thermo_parses_quasi_rrho_and_fallback():
    print("\npot thermo: parses xtb --hess quasi-RRHO output and falls back to G - E")
    from chemchi.core.pot_thermo import parse_hess_thermo

    sample = """
          :  # imaginary freq.                       1      :
          :  imag. cutoff                  -20.0000000 cm^-1 :
         ::                  THERMODYNAMIC                  ::
         :: zero point energy           0.153272725405 Eh   ::
         :: G(RRHO) w/o ZPVE           -0.037745807212 Eh   ::
         :: G(RRHO) contrib.            0.115526918193 Eh   ::
          | TOTAL ENERGY              -32.137523288689 Eh   |
          | TOTAL ENTHALPY            -31.972089702128 Eh   |
          | TOTAL FREE ENERGY         -32.021996370496 Eh   |
    """
    parsed = parse_hess_thermo(sample)
    check(
        "parses G_corr, ZPVE, total E/G and imaginary count from xtb --hess stdout",
        parsed is not None
        and abs(parsed["g_corr_eh"] - 0.115526918193) < 1e-12
        and abs(parsed["zpve_eh"] - 0.153272725405) < 1e-12
        and abs(parsed["energy_eh"] - (-32.137523288689)) < 1e-12
        and abs(parsed["free_energy_eh"] - (-32.021996370496)) < 1e-12
        and parsed["imag_count"] == 1,
        repr(parsed),
    )

    fallback = """
          | TOTAL ENERGY               -9.067541681454 Eh   |
          | TOTAL FREE ENERGY          -9.065367236504 Eh   |
    """
    parsed_fb = parse_hess_thermo(fallback)
    check(
        "falls back to TOTAL FREE ENERGY - TOTAL ENERGY when G(RRHO) contrib. is absent",
        parsed_fb is not None
        and abs(parsed_fb["g_corr_eh"] - 0.002174444950) < 1e-11
        and parsed_fb["zpve_eh"] is None
        and parsed_fb["imag_count"] is None,
        repr(parsed_fb),
    )

    check(
        "returns None on output with no thermodynamic lines",
        parse_hess_thermo("abnormal termination of xtb\n") is None,
    )


def test_thermo_standard_state_stoichiometry_and_gas_phase():
    print("\npot thermo: 1 M standard-state stoichiometry adjustment and gas-phase handling")
    from chemchi.core.pot_thermo import (
        neat_solvent_molarity,
        standard_state_adjustment_kj,
    )

    uni = standard_state_adjustment_kj(298.15, 1, "water")
    bi = standard_state_adjustment_kj(298.15, 2, "water")
    ter = standard_state_adjustment_kj(298.15, 3, "water")
    bi_hot = standard_state_adjustment_kj(350.0, 2, "water")
    bi_water_partner = standard_state_adjustment_kj(
        298.15, 2, "water", solvent_partners=1,
    )
    bi_meoh_partner = standard_state_adjustment_kj(
        298.15, 2, "methanol", solvent_partners=1,
    )

    check("unimolecular in solution has 0.0 kJ/mol 1 M shift", uni == 0.0, repr(uni))
    check(
        "bimolecular in solution at 298.15 K shifts ΔG‡ by -7.93 kJ/mol",
        bi is not None and abs(bi - (-7.9259)) < 0.01,
        repr(bi),
    )
    check(
        "termolecular in solution at 298.15 K shifts ΔG‡ by 2x bimolecular (-15.85 kJ/mol)",
        ter is not None and bi is not None and abs(ter - 2.0 * bi) < 1e-9,
        repr((bi, ter)),
    )
    check(
        "bimolecular with 1 neat water partner (55.5 M) shifts ΔG‡ by -17.88 kJ/mol (-9.96 extra)",
        bi_water_partner is not None and abs(bi_water_partner - (-17.8823)) < 0.02,
        repr(bi_water_partner),
    )
    check(
        "bimolecular with 1 neat methanol partner (24.7 M) shifts ΔG‡ by -15.88 kJ/mol",
        bi_meoh_partner is not None and abs(bi_meoh_partner - (-15.8755)) < 0.02,
        repr(bi_meoh_partner),
    )
    check(
        "neat_solvent_molarity returns expected values and None for gas/unknown",
        neat_solvent_molarity("water") == 55.5
        and neat_solvent_molarity("toluene") == 9.4
        and neat_solvent_molarity(None) is None
        and neat_solvent_molarity("exotic_solvent") is None,
    )
    check(
        "higher temperature increases magnitude of 1 M shift",
        bi_hot is not None and bi is not None and bi_hot < bi,
        repr((bi, bi_hot)),
    )
    check(
        "gas phase (solvent=None or 'none') returns None (no 1 M adjustment)",
        standard_state_adjustment_kj(298.15, 2, None) is None
        and standard_state_adjustment_kj(298.15, 2, "none") is None,
    )


def test_thermo_selects_lowest_saddle_per_unique_reaction():
    print("\npot thermo: selects lowest verified first-step saddle per unique reaction")
    from chemchi.core.pot_thermo import select_unique_saddles

    edges = [
        {"scan": "s1", "ts": 2, "state": "first", "height_kj": 130.0,
         "job": "ts-02/full", "rc_species": "sp_a", "pc_species": "sp_b"},
        {"scan": "s2", "ts": 0, "state": "first", "height_kj": 105.0,
         "job": "ts-00/full", "rc_species": "sp_b", "pc_species": "sp_a"},
        {"scan": "s3", "ts": 1, "state": "first", "height_kj": 120.0,
         "job": "ts-01/full", "rc_species": "sp_a", "pc_species": "sp_c"},
        {"scan": "s4", "ts": None, "state": "later", "height_kj": 50.0,
         "job": "ts-03/full", "rc_species": "sp_d", "pc_species": "sp_e"},
        {"scan": "s5", "ts": None, "state": "not connected", "height_kj": 40.0,
         "job": "ts-04/full", "rc_species": "sp_f", "pc_species": "sp_g"},
    ]
    selected = select_unique_saddles(edges)
    check(
        "deduplicates reversed (rc, pc) conformers, skips later/not-connected, sorts by height",
        [e["scan"] for e in selected] == ["s2", "s3"],
        repr([e["scan"] for e in selected]),
    )


def test_thermo_cli_caches_in_step_json_and_survives_pot_prune():
    print("\npot thermo CLI: deduplicates saddles, caches in step.json['thermo'], survives pot prune")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        code, _out, err = run_chemchi([
            "--root", str(root), "pot", "init", str(pot),
            "--solvent", "water", "--temperature", "298.15",
        ])
        check("pot init succeeds", code == 0, err)

        step = pot / "step01"
        _th_build_step(step, solvent="water", include_duplicate=True, partner_smiles=(None, None))

        log_path = root / "xtb_calls.jsonl"
        fake_xtb = _th_fake_xtb(root, log_path)

        # First run: 2 partners + 2 unique saddles = 4 xtb calls (duplicate conformer skipped)
        code1, doc1, err1 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--cores", "2", "--xtb", str(fake_xtb),
        ])
        check("first pot thermo exits 0", code1 == 0, err1 or repr(doc1))
        calls1 = (
            [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
            if log_path.is_file() else []
        )
        check(
            "runs xtb --hess exactly 4 times (2 partners + 2 unique saddles, skipping duplicate)",
            len(calls1) == 4 and doc1["computed"] == 4 and doc1["cached"] == 0,
            repr((len(calls1), doc1.get("computed"), doc1.get("cached"))),
        )
        check(
            "passes --hess, --alpb water, and temp=298.15 to xtb",
            all("--hess" in c["argv"] and "--alpb" in c["argv"] and "water" in c["argv"]
                and "temp=298.15" in c["ctrl"] for c in calls1),
            repr(calls1[0]),
        )

        step_res = doc1["steps"][0]
        rxns = step_res["reactions"]
        check(
            "reports 2 unique reactions ordered by ΔE‡ with bimolecular 1 M shift (-7.93 kJ/mol)",
            len(rxns) == 2
            and rxns[0]["scan"] == "scan-rxn1-low"
            and rxns[1]["scan"] == "scan-rxn2"
            and rxns[0]["molecularity"] == 2
            and rxns[0]["standard_state_kj"] == -7.93
            and abs(rxns[0]["delta_g_1m_kj"] - (rxns[0]["delta_g_1atm_kj"] - 7.93)) < 0.02,
            repr(rxns),
        )

        # Verify persistence in step.json["thermo"]
        step_raw = json.loads((step / "step.json").read_text())
        check(
            "caches thermo entries keyed by geometry hash in step.json['thermo']",
            isinstance(step_raw.get("thermo"), dict)
            and len(step_raw["thermo"].get("entries") or {}) == 4
            and len(step_raw["thermo"].get("reactions") or []) == 2,
            repr(list(step_raw.keys())),
        )

        # Second run: instant cache hit, 0 new xtb calls
        code2, doc2, err2 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        calls2 = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
        check(
            "second pot thermo is a full cache hit (0 new xtb calls)",
            code2 == 0 and len(calls2) == 4 and doc2["computed"] == 0 and doc2["cached"] == 4
            and all(r["cached"] for r in doc2["steps"][0]["reactions"]),
            repr((code2, len(calls2), doc2.get("computed"), doc2.get("cached"))),
        )

        # Prune the pot and confirm step.json["thermo"] is preserved and paths renamed
        code_p, _doc_p, err_p = run_json(["--root", str(root), "pot", "prune", str(pot)])
        check("pot prune succeeds", code_p == 0, err_p)
        pruned_raw = json.loads((step / "step.json").read_text())
        pruned_thermo = pruned_raw.get("thermo") or {}
        check(
            "pot prune preserves step.json['thermo'] entries and renames reaction jobs to ts-NN/full",
            len(pruned_thermo.get("entries") or {}) == 4
            and len(pruned_thermo.get("reactions") or []) == 2
            and all(r["job"].startswith("ts-") for r in pruned_thermo["reactions"]),
            repr(pruned_thermo.get("reactions")),
        )

        # Third run after prune: still 0 new xtb calls, identical free energies
        code3, doc3, err3 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        calls3 = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
        check(
            "pot thermo after pot prune reuses cache (0 new xtb calls) with same ΔG‡(1 M)",
            code3 == 0 and len(calls3) == 4 and doc3["computed"] == 0 and doc3["cached"] == 4
            and doc3["steps"][0]["reactions"][0]["delta_g_1m_kj"] == rxns[0]["delta_g_1m_kj"],
            repr((code3, len(calls3), doc3.get("computed"), doc3.get("cached"))),
        )


def test_thermo_gas_phase_omits_1m_and_temperature_invalidates_cache():
    print("\npot thermo: gas phase omits 1 M correction and changing temperature recomputes")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        run_chemchi([
            "--root", str(root), "pot", "init", str(pot),
            "--solvent", "none", "--temperature", "350.0",
        ])
        step = pot / "step01"
        _th_build_step(step, solvent=None, include_duplicate=False)

        log_path = root / "xtb_gas.jsonl"
        fake_xtb = _th_fake_xtb(root, log_path)

        code1, doc1, err1 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--step", "step01", "--xtb", str(fake_xtb),
        ])
        check("gas-phase pot thermo exits 0", code1 == 0, err1 or repr(doc1))
        calls1 = (
            [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
            if log_path.is_file() else []
        )
        rxn0 = doc1["steps"][0]["reactions"][0]
        check(
            "gas-phase run omits --alpb, passes temp=350.00, and leaves delta_g_1m_kj None",
            code1 == 0
            and all("--alpb" not in c["argv"] and "temp=350.00" in c["ctrl"] for c in calls1)
            and rxn0["standard_state_kj"] is None
            and rxn0["delta_g_1m_kj"] is None,
            repr((code1, err1, rxn0)),
        )

        # Text output should not print ΔG‡(1 M) in gas phase
        code_t, out_t, err_t = run_chemchi([
            "--root", str(root), "pot", "thermo", str(pot),
            "--step", "step01", "--xtb", str(fake_xtb),
        ])
        check(
            "text output prints ΔE‡ and ΔG‡(1 atm) without ΔG‡(1 M) in gas phase",
            code_t == 0 and "\u0394E\u2021" in out_t and "\u0394G\u2021(1 atm)" in out_t
            and "\u0394G\u2021(1 M)" not in out_t,
            out_t + err_t,
        )

        # Changing pot temperature invalidates geometry-temperature hash and recomputes
        run_chemchi([
            "--root", str(root), "pot", "conditions", str(pot),
            "--temperature", "400.0",
        ])
        code2, doc2, _err2 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--step", "step01", "--xtb", str(fake_xtb),
        ])
        calls2 = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
        check(
            "changing pot temperature recomputes at new temperature (temp=400.00)",
            code2 == 0 and doc2["computed"] == 4 and len(calls2) == 8
            and all("temp=400.00" in c["ctrl"] for c in calls2[4:]),
            repr((code2, doc2.get("computed"), len(calls2))),
        )

        # Direct step-folder invocation picks up enclosing pot temperature (400 K) and hits cache
        code3, doc3, err3 = run_json([
            "--root", str(root), "pot", "thermo", str(step),
            "--xtb", str(fake_xtb),
        ])
        check(
            "direct step-folder invocation uses enclosing pot temperature and hits cache",
            code3 == 0 and doc3["temperature_k"] == 400.0
            and doc3["computed"] == 0 and doc3["cached"] == 4,
            repr((code3, err3, doc3.get("temperature_k"), doc3.get("computed"), doc3.get("cached"))),
        )


def test_thermo_skips_xtb_on_finished_step_with_no_verified_saddles():
    print("\npot thermo: skips xtb calls when a finished step has no verified first-step saddles")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        run_chemchi(["--root", str(root), "pot", "init", str(pot), "--solvent", "water"])
        step = pot / "step01"
        pdir = step / "partners" / "A"
        pdir.mkdir(parents=True, exist_ok=True)
        atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
        _th_write_xyz(pdir / "job.xyz", atoms, comment="energy: -5.0")
        (pdir / "job.inp").write_text("! XTB Opt\n* xyzfile 0 1 job.xyz\n", encoding="utf-8")
        write_candidates_doc(step, {
            "schema": 5,
            "partners": [{"label": "A", "job": "partners/A", "smiles": "O",
                          "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]}],
            "bounds": {"max_form": 1, "max_break": 1, "max_changes": 2},
            "region": None, "source": {"kind": "enumerated"},
            "solvent": "water", "ceiling": 150.0, "starts": 1,
            "candidates": [{"rank": 1, "changes": [], "products": []}],
        })
        write_reference_doc(step, {
            "schema": 1, "level": "GFN2-xTB", "solvent": "water",
            "partners": [{"label": "A", "job": "partners/A", "source": "xtb",
                          "identity": "id-A", "energy_eh": -5.0}],
            "energy_eh": -5.0,
        })
        write_plan_doc(step, {
            "schema": 8, "solvent": "water", "ceiling": 150.0, "starts": 1,
            "pool": {}, "poses": [], "aligned": [], "grids": [],
            "conformers": 1, "crest": {},
        })

        log_path = root / "xtb_empty.jsonl"
        fake_xtb = _th_fake_xtb(root, log_path)
        code, doc, err = run_json([
            "--root", str(root), "pot", "thermo", str(pot), "--xtb", str(fake_xtb),
        ])
        check(
            "finished step with 0 saddles exits 0, invokes xtb 0 times, and leaves thermo absent",
            code == 0 and doc["computed"] == 0 and doc["cached"] == 0
            and not log_path.exists()
            and "thermo" not in json.loads((step / "step.json").read_text()),
            repr((code, err, doc)),
        )


def test_thermo_preserves_species_json_freshness():
    print("\npot thermo: skips step.json rewrite on cache hit and refreshes species.json on write")
    from chemchi.core import pot_network as exnetwork
    from chemchi.core.pot_folder import ReactionFolder
    from chemchi.core.pot_records import read_candidates

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        run_chemchi([
            "--root", str(root), "pot", "init", str(pot),
            "--solvent", "water", "--temperature", "298.15",
        ])
        step = pot / "step01"
        _th_build_step(step, solvent="water", include_duplicate=False)
        ReactionFolder.open(step, read_candidates(step)).write_species()
        check("species.json is fresh before pot thermo",
              exnetwork.stored_species_summary(step) is not None, "stale")

        log_path = root / "xtb_fresh.jsonl"
        fake_xtb = _th_fake_xtb(root, log_path)

        # First run writes step.json['thermo'] and must refresh species.json
        code1, _doc1, err1 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        check("first pot thermo refreshes species.json so it stays fresh",
              code1 == 0 and exnetwork.stored_species_summary(step) is not None,
              err1)

        # Second run is a cache hit and must not touch step.json at all
        step_mtime_before = (step / "step.json").stat().st_mtime_ns
        code2, doc2, err2 = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        check("cache-hit pot thermo leaves step.json mtime unchanged and species.json fresh",
              code2 == 0 and doc2["computed"] == 0
              and (step / "step.json").stat().st_mtime_ns == step_mtime_before
              and exnetwork.stored_species_summary(step) is not None,
              err2)


def test_thermo_applies_neat_solvent_molarity_for_solvent_partner():
    print("\npot thermo: applies 55.5 M neat-water standard-state shift when a partner is H2O")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        step = pot / "step1"
        _th_build_step(step, solvent="water", include_duplicate=False, partner_smiles=(None, "O"))
        run_chemchi(["--root", str(root), "pot", "init", str(pot), "--solvent", "water"])
        fake_xtb = _th_fake_xtb(root, root / "xtb.log")

        code, doc, err = run_json([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        step_row = (doc or {}).get("steps", [{}])[0]
        rxns = step_row.get("reactions", [])
        check("pot thermo exits 0 and reports 55.5 M water standard state",
              code == 0 and len(rxns) >= 1
              and step_row.get("solvent_molarity") == 55.5
              and step_row.get("standard_state_label") == "1 M solutes, 55.5 M water"
              and step_row.get("standard_state_kj") == -17.88
              and rxns[0].get("solvent_molarity") == 55.5
              and rxns[0].get("standard_state_kj") == -17.88
              and abs(rxns[0]["delta_g_1m_kj"] - (rxns[0]["delta_g_1atm_kj"] - 17.88)) < 0.02,
              err or repr(doc))

        code_txt, out_txt, err_txt = run_chemchi([
            "--root", str(root), "pot", "thermo", str(pot),
            "--xtb", str(fake_xtb),
        ])
        check("text output labels '1 M solutes, 55.5 M water'",
              code_txt == 0 and "1 M solutes, 55.5 M water" in out_txt,
              err_txt or out_txt)


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_thermo_parses_quasi_rrho_and_fallback",
    "test_thermo_standard_state_stoichiometry_and_gas_phase",
    "test_thermo_selects_lowest_saddle_per_unique_reaction",
    "test_thermo_cli_caches_in_step_json_and_survives_pot_prune",
    "test_thermo_gas_phase_omits_1m_and_temperature_invalidates_cache",
    "test_thermo_skips_xtb_on_finished_step_with_no_verified_saddles",
    "test_thermo_preserves_species_json_freshness",
    "test_thermo_applies_neat_solvent_molarity_for_solvent_partner",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
