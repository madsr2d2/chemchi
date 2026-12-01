"""`chemchi pot check-prep` & `pot route` prep-edge annotations: isodesmic
pH/pKa math, on-the-fly reference cache, aqueous vs non-aqueous validation,
site ranking, and honest route annotations.
"""
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import _route_saddle, run_chemchi, run_json
from support.fixtures import write_candidates_doc, write_plan_doc, write_reference_doc
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _prep_smiles_atoms(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _prep_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _prep_fake_xtb(directory, log_file):
    """Stand-in xtb that logs each optimization call and returns deterministic
    energies keyed by `(chrg, atom_count)`."""
    script = Path(directory) / "fake-xtb"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if '--version' in args:\n"
        "    print('xtb version 6.7.0 (stand-in)')\n"
        "    sys.exit(0)\n"
        "chrg = 0\n"
        "if '--chrg' in args:\n"
        "    chrg = int(args[args.index('--chrg') + 1])\n"
        "xyz = pathlib.Path(args[0])\n"
        "lines = xyz.read_text().splitlines()\n"
        "nat = int(lines[0].strip())\n"
        f"with open({str(log_file)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(f'{chrg}:{nat}\\n')\n"
        "# Deterministic energies: AcOH(8,0)=-14.50, AcO-(7,-1)=-14.00,\n"
        "# NH4+(5,+1)=-5.40, NH3(4,0)=-5.00, fallback=-10.0 - 0.1*nat\n"
        "table = {(0, 8): -14.50, (-1, 7): -14.00, (1, 5): -5.40, (0, 4): -5.00}\n"
        "energy = table.get((chrg, nat), -10.0 - 0.1 * nat)\n"
        "pathlib.Path('xtbopt.xyz').write_text(xyz.read_text())\n"
        "print('GEOMETRY OPTIMIZATION CONVERGED')\n"
        "print(f'         | TOTAL ENERGY {energy:.10f} Eh |')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def _prep_state_job(folder, runtype, in_spec, out_frames, options=None):
    in_atoms, in_energy = in_spec
    opts = options or {}
    charge = opts.get("charge", 0)
    solvent = opts.get("solvent", "water")
    header = opts.get("header")
    comment = opts.get("comment")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    xyz_comment = (comment if comment is not None
                   else (f"energy: {in_energy:.6f}" if in_energy is not None else ""))
    _prep_write_xyz(folder / "job.xyz", in_atoms, comment=xyz_comment)
    lines = []
    if header:
        lines.append(header)
    lines += [
        'input = "job.xyz"',
        f'runtype = "{runtype}"',
        "[[calculation.level]]",
        'method = "gfn2"',
        f"chrg = {charge}",
        "uhf = 0",
    ]
    if solvent:
        lines.append(f'alpb = "{solvent}"')
    (folder / "job.toml").write_text("\n".join(lines) + "\n")
    ensemble_name = ("deprotonated.xyz" if runtype == "deprotonate"
                     else "protonated.xyz")
    blocks = []
    for atoms, energy in out_frames:
        blocks.append(
            f"{len(atoms)}\n{energy:.6f}\n"
            + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}"
                        for el, x, y, z in atoms) + "\n")
    (folder / ensemble_name).write_text("".join(blocks))
    return folder


def _prep_explore_folder(folder, partners_spec, *, solvent="water",
                         ref_energy=-20.0):
    from chemchi.core.geometry import bonds

    folder = Path(folder)
    partner_docs = []
    ref_partners = []
    for label, atoms, charge, mult, header in partners_spec:
        pdir = folder / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _prep_write_xyz(pdir / "job.xyz", atoms, comment=f"energy: {ref_energy:.6f}")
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
        "region": None, "source": {"kind": "enumerated"},
        "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "candidates": [{"rank": 1, "changes": [], "products": []}],
    }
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


def test_isodesmic_math_deprotonate_and_protonate():
    print("\npot_prep: balanced isodesmic ΔE, pKa, and ΔG(pH) math")
    from chemchi.core import pot_prep as pprep
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    rt_ln10 = pprep.rt_ln10_kj(298.15)
    check("RT ln(10) at 298.15 K is ~5.708 kJ/mol",
          abs(rt_ln10 - 5.708) < 0.01, f"{rt_ln10}")

    # Identical acid to AcOH (ΔE_iso = 0) at pH 9.0: ΔG = 5.708 * (4.76 - 9.0) = -24.20 kJ/mol.
    ref_acoh = pprep.RefEnergies(acid_ref_eh=-14.50, base_ref_eh=-14.00, ref_pka=4.76)
    s0 = pprep.isodesmic_prep_score(
        "deprotonate", (-14.50, -14.00), ref_acoh, ph=9.0)
    check("zero ΔE_iso gives pKa = ref_pka and exergonic ΔG in base",
          abs(s0.delta_e_iso_kj) < 1e-9
          and abs(s0.pka_est - 4.76) < 1e-9
          and abs(s0.delta_g_prep_kj - rt_ln10 * (4.76 - 9.0)) < 1e-6,
          f"{s0}")

    # Protonation is the exact negative of deprotonation for the same conjugate pair.
    deprot = pprep.isodesmic_prep_score(
        "deprotonate", (-10.50, -9.98), ref_acoh, ph=7.0)
    prot = pprep.isodesmic_prep_score(
        "protonate", (-9.98, -10.50), ref_acoh, ph=7.0)
    check("protonation ΔE_iso and ΔG_prep are exact negatives of deprotonation",
          abs(deprot.delta_e_iso_kj + prot.delta_e_iso_kj) < 1e-9
          and abs(deprot.delta_g_prep_kj + prot.delta_g_prep_kj) < 1e-9
          and abs(deprot.pka_est - prot.pka_est) < 1e-9,
          f"{deprot} vs {prot}")

    # Higher-energy anion (+0.02 Eh = +52.51 kJ/mol) raises pKa by ~9.2 units.
    s_high = pprep.isodesmic_prep_score(
        "deprotonate", (-14.50, -13.98), ref_acoh, ph=9.0)
    expected_de = 0.02 * EH_TO_KJ_PER_MOL
    check("uphill deprotonation raises pKa_est and ΔG_prep(pH) accurately",
          abs(s_high.delta_e_iso_kj - expected_de) < 1e-6
          and abs(s_high.pka_est - (4.76 + expected_de / rt_ln10)) < 1e-6
          and math.isclose(s_high.delta_g_prep_kj,
                           expected_de + rt_ln10 * (4.76 - 9.0), rel_tol=1e-9),
          f"{s_high}")


def test_ref_pair_aqueous_nonaqueous_and_cache():
    print("\npot_prep: aqueous defaults, non-aqueous refusal, cache hit/miss, and supplied refs")
    from chemchi.core import pot_manifest as pmanifest
    from chemchi.core import pot_prep as pprep

    # Aqueous defaults select charge-matched pairs.
    d_pair = pprep.select_ref_pair(None, "deprotonate", "water")
    p_pair = pprep.select_ref_pair(None, "protonate", "water")
    check("aqueous defaults: AcOH/AcO- (4.76) for deprotonate, NH4+/NH3 (9.25) for protonate",
          d_pair.acid_ref == "CC(=O)O" and d_pair.base_ref == "CC(=O)[O-]"
          and d_pair.ref_pka == 4.76
          and p_pair.acid_ref == "[NH4+]" and p_pair.base_ref == "N"
          and p_pair.ref_pka == 9.25,
          f"{d_pair} {p_pair}")

    # Non-aqueous / gas without custom ref pair is refused.
    for bad_solv in ("thf", "dmso", "none", None):
        refused = False
        try:
            pprep.select_ref_pair(None, "deprotonate", bad_solv)
        except pmanifest.PotError as exc:
            refused = "no built-in pKa reference" in str(exc)
        check(f"non-aqueous/gas ({bad_solv!r}) without custom ref is refused", refused)

    # Non-aqueous WITH custom ref pair succeeds.
    custom = pmanifest.Conditions(
        solvent="dmso", ph=10.0,
        acid_ref="CC(=O)O", base_ref="CC(=O)[O-]", ref_pka=12.6)
    c_pair = pprep.select_ref_pair(custom, "deprotonate", "dmso")
    check("non-aqueous with custom ref pair succeeds",
          not c_pair.builtin and c_pair.ref_pka == 12.6, f"{c_pair}")

    # Cache miss runs stand-in xtb twice (acid + base); cache hit runs xtb 0 times.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot_dir = root / "pot"
        pot_dir.mkdir()
        log_file = root / "xtb_calls.log"
        xtb_bin = _prep_fake_xtb(root, log_file)

        water_lookup = pprep.RefLookup(
            pot_dir=pot_dir, root=root, solvent="water", xtb=str(xtb_bin))
        first = pprep.resolve_ref_pair(water_lookup, None, "deprotonate")
        calls_after_first = log_file.read_text().splitlines()
        cache_dir = pprep.ref_cache_dir(pot_dir, "GFN2-xTB", "water")
        second = pprep.resolve_ref_pair(water_lookup, None, "deprotonate")
        calls_after_second = log_file.read_text().splitlines()
        check("first resolve caches under <pot>/refs/gfn2-xtb-water/ and second hits cache (0 new xtb)",
              first.acid_source == "xtb" and first.base_source == "xtb"
              and first.acid_ref_eh == -14.50 and first.base_ref_eh == -14.00
              and len(calls_after_first) == 2
              and cache_dir.is_dir() and len(list(cache_dir.glob("ref_*.json"))) == 2
              and second.acid_source == "cache" and second.base_source == "cache"
              and second.acid_ref_eh == -14.50 and second.base_ref_eh == -14.00
              and len(calls_after_second) == 2,
              f"{first} {second} calls={calls_after_second}")

        # Supplied finished job directories bypass xtb completely.
        acid_dir = root / "ref_acid"
        base_dir = root / "ref_base"
        _prep_write_xyz(acid_dir / "xtbopt.xyz", _prep_smiles_atoms("CC(=O)O"),
                        comment="energy: -14.550000")
        _prep_write_xyz(base_dir / "xtbopt.xyz", _prep_smiles_atoms("CC(=O)[O-]"),
                        comment="energy: -14.040000")
        supplied_cond = pmanifest.Conditions(
            solvent="dmso", ph=10.0,
            acid_ref=str(acid_dir), base_ref=str(base_dir), ref_pka=12.6)
        dmso_lookup = pprep.RefLookup(
            pot_dir=pot_dir, root=root, solvent="dmso", xtb=str(xtb_bin))
        sup = pprep.resolve_ref_pair(dmso_lookup, supplied_cond, "deprotonate")
        check("supplied finished job directories read energies with 0 xtb runs",
              sup.acid_source == "supplied" and sup.base_source == "supplied"
              and sup.acid_ref_eh == -14.55 and sup.base_ref_eh == -14.04
              and len(log_file.read_text().splitlines()) == 2,
              f"{sup}")


def test_pot_check_prep_ranking_and_route_annotations():
    print("\npot: pot check-prep site ranking and pot route prep-edge annotations")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        log_file = root / "xtb_calls.log"
        xtb_bin = _prep_fake_xtb(root, log_file)

        eth = _prep_smiles_atoms("CCO")
        alkoxide = _prep_smiles_atoms("CC[O-]")
        carbanion = _prep_smiles_atoms("[CH2-]CO")
        enolate = _prep_smiles_atoms("C=C[O-]")

        # Finished CREST deprotonate ensemble with 2 sites:
        # point 1: unfavorable C-H deprotonation (-10.95 Eh)
        # point 2: much more favorable O-H deprotonation (-11.01 Eh)
        deprot = _prep_state_job(
            root / "deprot1", "deprotonate", (eth, -11.50),
            [(carbanion, -10.95), (alkoxide, -11.01)],
            {"charge": 0, "solvent": "water",
             "header": "# chemchi crest job: gen1/partners/A/job.xyz"})

        pot_dir = root
        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--name", "deprot-study",
                  "--solvent", "water", "--medium", "basic", "--ph", "9.0"])

        code, doc, err = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        code_txt, txt, err_txt = run_chemchi([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        xtb_calls = log_file.read_text().splitlines()
        sites = (doc or {}).get("sites", [])
        check("pot check-prep ranks cheapest site first (point 2 before point 1) with 0 xtb on ensemble",
              code == 0 and code_txt == 0 and len(sites) == 2
              and sites[0]["rank"] == 1 and sites[0]["point"] == 2
              and sites[1]["rank"] == 2 and sites[1]["point"] == 1
              and sites[0]["delta_g_prep_kj"] < sites[1]["delta_g_prep_kj"]
              and len(xtb_calls) == 2
              and "exploratory xtb isodesmic, not a barrier" in txt
              and "AcOH / AcO-" in txt,
              f"{code} {code_txt} sites={sites} calls={xtb_calls} txt={txt!r} err={err!r} {err_txt!r}")

        # Now wire gen1 -> deprot1 -> gen2 (with a verified saddle in gen2) and run pot route!
        _prep_explore_folder(
            root / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.50)
        gen2 = _prep_explore_folder(
            root / "gen2",
            [("A", alkoxide, -1, 1, "# chemchi draft: deprot1 · point 2")],
            solvent="water", ref_energy=-11.01)
        _route_saddle(gen2, "s1", alkoxide, enolate, energy=-10.98,
                      height=78.8, barrier=78.8)

        run_json(["--root", str(root), "pot", "add", str(pot_dir), str(deprot)])
        # Route from gen1 to enolate in gen2 crosses the deprotonate prep edge.
        sp_code, sp_doc, _ = run_json(
            ["--root", str(root), "pot", "species", str(pot_dir), str(gen2)])
        enolate_id = next(row["id"] for row in sp_doc["species"] if not row["is_start"])
        code_r, r_doc, err_r = run_json([
            "--root", str(root), "pot", "route", str(pot_dir),
            "--to", enolate_id, "--xtb", str(xtb_bin),
        ])
        code_rt, r_txt, err_rt = run_chemchi([
            "--root", str(root), "pot", "route", str(pot_dir),
            "--to", enolate_id, "--xtb", str(xtb_bin),
        ])
        prep_step = (r_doc["routes"][0]["prep_steps"][0]
                     if r_doc and r_doc.get("routes") and r_doc["routes"][0].get("prep_steps")
                     else None)
        thermo = prep_step.get("prep_thermo") if prep_step else None
        check("pot route annotates deprotonate prep edge with exploratory ΔG_prep(pH) and keeps layer minimax separate",
              sp_code == 0 and code_r == 0 and code_rt == 0
              and r_doc["connected"] and r_doc["routes"][0]["via_prep"]
              and r_doc["routes"][0]["headline_kj"] is None
              and thermo is not None
              and thermo["label"] == "exploratory xtb isodesmic, not a barrier"
              and thermo["ph"] == 9.0
              and "\u0394G_prep(pH 9)=" in r_txt
              and "exploratory xtb isodesmic, not a barrier" in r_txt
              and "minimax +78.8 kJ/mol" in r_txt,
              f"{code_r} {code_rt} thermo={thermo} txt={r_txt!r} err={err_r!r} {err_rt!r}")

        # Clearing conditions removes the prep_thermo annotation and restores plain formatting.
        run_json(["--root", str(root), "pot", "conditions", str(pot_dir), "--clear"])
        code_r2, r2_doc, _ = run_json(
            ["--root", str(root), "pot", "route", str(pot_dir), "--to", enolate_id])
        code_rt2, r2_txt, _ = run_chemchi(
            ["--root", str(root), "pot", "route", str(pot_dir), "--to", enolate_id])
        check("pot route without pH omits prep_thermo and prints '(preparation, no barrier)'",
              code_r2 == 0 and code_rt2 == 0
              and "prep_thermo" not in r2_doc["routes"][0]["prep_steps"][0]
              and "(preparation, no barrier)" in r2_txt,
              f"{r2_doc} {r2_txt!r}")


def test_pot_check_prep_parent_energy_from_derived_job():
    print("\npot: pot check-prep resolves parent energy from derived-from job without xyz comment")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        log_file = root / "xtb_calls.log"
        xtb_bin = _prep_fake_xtb(root, log_file)

        eth = _prep_smiles_atoms("CCO")
        alkoxide = _prep_smiles_atoms("CC[O-]")

        # Optimised parent job (CREST ancopt or xtb opt) outside or inside pot,
        # carrying its GFN2-xTB energy in xtbopt.xyz.
        parent_dir = root / "parent-opt"
        parent_dir.mkdir()
        _prep_write_xyz(parent_dir / "job.xyz", eth, comment="initial geometry")
        _prep_write_xyz(parent_dir / "xtbopt.xyz", eth, comment="energy: -11.500000 gnorm: 0.0001")
        (parent_dir / "job.toml").write_text(
            'input = "job.xyz"\n'
            'runtype = "ancopt"\n'
            "[[calculation.level]]\n"
            'method = "gfn2"\n'
            "chrg = 0\n"
            "uhf = 0\n"
            'alpb = "water"\n'
        )

        # Deprotonate job derived from parent-opt: job.xyz comment has NO energy.
        pot_dir = root / "study"
        deprot = _prep_state_job(
            pot_dir / "deprot", "deprotonate", (eth, None),
            [(alkoxide, -11.01)],
            {"charge": 0, "solvent": "water",
             "comment": "parent-opt · latest",
             "header": "# chemchi crest job: parent-opt · latest"})

        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--name", "derived-parent",
                  "--solvent", "water", "--medium", "basic", "--ph", "9.0"])

        code, doc, err = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        code_txt, txt, err_txt = run_chemchi([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        xtb_calls = log_file.read_text().splitlines()
        check("check-prep reads parent energy from derived-from job with 0 extra xtb calls and names source",
              code == 0 and code_txt == 0
              and doc is not None
              and math.isclose(doc["parent_energy_eh"], -11.50, abs_tol=1e-6)
              and "parent-opt" in str(doc.get("parent_energy_source", ""))
              and "parent-opt" in txt
              and len(xtb_calls) == 2
              and len(doc["sites"]) == 1,
              f"code={code} {code_txt} doc={doc} calls={xtb_calls} txt={txt!r} err={err!r} {err_txt!r}")

        # A deprotonate job derived from a step: the step's start energy,
        # read from its step.json, is the parent's energy.
        _prep_explore_folder(
            pot_dir / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.40)
        from_step = _prep_state_job(
            pot_dir / "deprot-step", "deprotonate", (eth, None),
            [(alkoxide, -11.01)],
            {"charge": 0, "solvent": "water", "comment": "gen1",
             "header": "# chemchi crest job: gen1"})
        calls_before = len(log_file.read_text().splitlines())
        code_s, doc_s, err_s = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(from_step),
            "--xtb", str(xtb_bin),
        ])
        check("check-prep reads a parent step's start energy from its step.json with no xtb call and names the step",
              code_s == 0 and doc_s is not None
              and math.isclose(doc_s["parent_energy_eh"], -11.40, abs_tol=1e-6)
              and doc_s.get("parent_energy_source") == "derived from gen1"
              and len(log_file.read_text().splitlines()) == calls_before,
              f"code={code_s} doc={doc_s} err={err_s!r}")


def test_pot_check_prep_parent_energy_xtb_single_point_fallback():
    print("\npot: pot check-prep falls back to xtb single point when parent energy is absent or wrong level")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        log_file = root / "xtb_calls.log"
        xtb_bin = _prep_fake_xtb(root, log_file)

        eth = _prep_smiles_atoms("CCO")
        alkoxide = _prep_smiles_atoms("CC[O-]")

        # Case 1: no provenance header and no energy in job.xyz comment line.
        pot_dir = root / "study"
        deprot_bare = _prep_state_job(
            pot_dir / "deprot-bare", "deprotonate", (eth, None),
            [(alkoxide, -10.40)],
            {"charge": 0, "solvent": "water", "comment": "bare input"})

        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--name", "sp-fallback",
                  "--solvent", "water", "--medium", "basic", "--ph", "9.0"])

        code, doc, err = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot_bare),
            "--xtb", str(xtb_bin),
        ])
        code_txt, txt, err_txt = run_chemchi([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot_bare),
            "--xtb", str(xtb_bin),
        ])
        # Fake xtb returns -10.0 - 0.1 * 9 = -10.90 for 9-atom ethanol (charge 0).
        check("bare job.xyz without comment energy falls back to xtb single point and names source",
              code == 0 and code_txt == 0
              and doc is not None
              and math.isclose(doc["parent_energy_eh"], -10.90, abs_tol=1e-6)
              and doc.get("parent_energy_source") == "xtb single point"
              and "xtb single point" in txt,
              f"code={code} {code_txt} doc={doc} txt={txt!r} err={err!r} {err_txt!r}")

        # Case 2: derived from a DFT ORCA parent job (different level than GFN2-xTB):
        # must NOT reuse the DFT energy, must fall back to xtb single point.
        dft_parent = root / "dft-opt"
        dft_parent.mkdir()
        _prep_write_xyz(dft_parent / "job.xyz", eth, comment="energy: -155.123456")
        (dft_parent / "job.inp").write_text("! r2SCAN-3c Opt\n* xyzfile 0 1 job.xyz\n")

        deprot_dft = _prep_state_job(
            pot_dir / "deprot-from-dft", "deprotonate", (eth, None),
            [(alkoxide, -10.40)],
            {"charge": 0, "solvent": "water",
             "comment": "dft-opt · latest",
             "header": "# chemchi crest job: dft-opt · latest"})

        code2, doc2, err2 = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot_dft),
            "--xtb", str(xtb_bin),
        ])
        check("DFT parent energy at different level is skipped in favor of xtb single point",
              code2 == 0 and doc2 is not None
              and math.isclose(doc2["parent_energy_eh"], -10.90, abs_tol=1e-6)
              and doc2.get("parent_energy_source") == "xtb single point",
              f"code2={code2} doc2={doc2} err2={err2!r}")

        # Case 3: provenance header pointing directly to a DFT job.xyz file
        # must also reject the DFT energy and fall back to xtb single point.
        deprot_dft_file = _prep_state_job(
            pot_dir / "deprot-from-dft-file", "deprotonate", (eth, None),
            [(alkoxide, -10.40)],
            {"charge": 0, "solvent": "water",
             "comment": "dft-opt/job.xyz",
             "header": "# chemchi crest job: dft-opt/job.xyz"})
        code3, doc3, err3 = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot_dft_file),
            "--xtb", str(xtb_bin),
        ])
        check("DFT parent file target is also skipped in favor of xtb single point",
              code3 == 0 and doc3 is not None
              and math.isclose(doc3["parent_energy_eh"], -10.90, abs_tol=1e-6)
              and doc3.get("parent_energy_source") == "xtb single point",
              f"code3={code3} doc3={doc3} err3={err3!r}")


def test_pot_check_prep_flags_and_excludes_rearranged_protomers():
    print("\npot: pot check-prep flags rearranged protomers and excludes them from ranking")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        log_file = root / "xtb_calls.log"
        xtb_bin = _prep_fake_xtb(root, log_file)

        # Deprotonate: PhCH(OH)OOH -> rearranged PhC(OH)2O- (lowest energy, must be excluded)
        # alongside two intact deprotonations PhCH(OH)OO- and PhCH(O-)OOH.
        parent = _prep_smiles_atoms("c1ccccc1C(O)OO")
        rearranged_anion = _prep_smiles_atoms("c1ccccc1C(O)(O)[O-]")
        intact_ooh = _prep_smiles_atoms("c1ccccc1C(O)O[O-]")
        intact_oh = _prep_smiles_atoms("c1ccccc1C([O-])OO")

        pot_dir = root / "study"
        deprot = _prep_state_job(
            pot_dir / "adduct-deprot", "deprotonate", (parent, -30.50),
            [
                (rearranged_anion, -30.15),  # artificially much lower energy, but rearranged!
                (intact_ooh, -29.99),
                (intact_oh, -29.95),
            ],
            {"charge": 0, "solvent": "water"})

        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--name", "rearranged-study",
                  "--solvent", "water", "--medium", "basic", "--ph", "9.0"])

        code, doc, err = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        code_txt, txt, err_txt = run_chemchi([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(deprot),
            "--xtb", str(xtb_bin),
        ])
        sites = (doc or {}).get("sites", [])
        rearranged = (doc or {}).get("rearranged", [])
        check("rearranged anion is excluded from sites ranking and reported with reason",
              code == 0 and code_txt == 0
              and [s["point"] for s in sites] == [2, 3]
              and [s["rank"] for s in sites] == [1, 2]
              and len(rearranged) == 1
              and rearranged[0]["point"] == 1
              and "heavy-atom" in str(rearranged[0].get("reason", "")).lower()
              and "rearranged" in txt.lower()
              and "heavy-atom" in txt.lower()
              and "#1  point 2" in txt
              and "#1  point 1" not in txt,
              f"code={code} {code_txt} sites={sites} rearranged={rearranged} txt={txt!r} err={err!r} {err_txt!r}")

        # Protonate: CCO -> intact CC[OH2+] vs rearranged C[OH+]C (C-O-C backbone).
        eth = _prep_smiles_atoms("CCO")
        eth_prot = _prep_smiles_atoms("CC[OH2+]")
        ether_prot = _prep_smiles_atoms("C[OH+]C")
        prot = _prep_state_job(
            pot_dir / "eth-prot", "protonate", (eth, -11.50),
            [(ether_prot, -12.10), (eth_prot, -11.90)],
            {"charge": 0, "solvent": "water"})
        code_p, doc_p, err_p = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(prot),
            "--xtb", str(xtb_bin),
        ])
        check("protonate excludes rearranged C-O-C protomer and keeps intact CC[OH2+]",
              code_p == 0 and doc_p is not None
              and [s["point"] for s in doc_p["sites"]] == [2]
              and [r["point"] for r in doc_p["rearranged"]] == [1],
              f"code_p={code_p} doc_p={doc_p} err_p={err_p!r}")

        # H-shift with intact heavy-atom graph: C=CO -> C=C[O-] (intact) vs
        # C[C-]=O (same C-C-O backbone, but H shifted, not parent minus one H).
        vinyl_oh = _prep_smiles_atoms("C=CO")
        enolate = _prep_smiles_atoms("C=C[O-]")
        acyl_anion = _prep_smiles_atoms("C[C-]=O")
        hshift_job = _prep_state_job(
            pot_dir / "hshift-deprot", "deprotonate", (vinyl_oh, -10.50),
            [(acyl_anion, -10.20), (enolate, -10.05)],
            {"charge": 0, "solvent": "water"})
        code_h, doc_h, err_h = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(hshift_job),
            "--xtb", str(xtb_bin),
        ])
        check("H-shift with same heavy-atom graph is also flagged and excluded",
              code_h == 0 and doc_h is not None
              and [s["point"] for s in doc_h["sites"]] == [2]
              and [r["point"] for r in doc_h["rearranged"]] == [1]
              and "h-atom" in str(doc_h["rearranged"][0].get("reason", "")).lower(),
              f"code_h={code_h} doc_h={doc_h} err_h={err_h!r}")

        # Ensemble where EVERY frame rearranged: returns empty sites + rearranged list, not error.
        all_bad = _prep_state_job(
            pot_dir / "all-rearranged", "deprotonate", (parent, -30.50),
            [(rearranged_anion, -30.15)],
            {"charge": 0, "solvent": "water"})
        code_a, doc_a, err_a = run_json([
            "--root", str(root), "pot", "check-prep", str(pot_dir), str(all_bad),
            "--xtb", str(xtb_bin),
        ])
        check("ensemble with only rearranged frames succeeds with empty sites and populated rearranged",
              code_a == 0 and doc_a is not None
              and doc_a["sites"] == []
              and len(doc_a["rearranged"]) == 1,
              f"code_a={code_a} doc_a={doc_a} err_a={err_a!r}")


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_isodesmic_math_deprotonate_and_protonate",
    "test_ref_pair_aqueous_nonaqueous_and_cache",
    "test_pot_check_prep_ranking_and_route_annotations",
    "test_pot_check_prep_parent_energy_from_derived_job",
    "test_pot_check_prep_parent_energy_xtb_single_point_fallback",
    "test_pot_check_prep_flags_and_excludes_rearranged_protomers",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
