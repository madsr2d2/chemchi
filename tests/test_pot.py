"""`chemchi pot`: `pot.json` and its conditions, the step actions
(`propose`, `plan`, `ts`, `species`, a step's `status`) on steps the pot finds
under it, a step's parent, and the exploration commands `pot` replaced.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import (
    _route_saddle,
    one_molecule_rigid_folder,
    route_xtb,
    run_chemchi,
    run_json,
    write_candidates_doc,
    write_plan_doc,
    write_reference_doc,
)
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _pot_smiles_atoms(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _pot_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _pot_explore_folder(folder, partners_spec, *, solvent="water",
                        ref_energy=-20.0):
    from chemchi.core.geometry import bonds

    folder = Path(folder)
    partner_docs = []
    ref_partners = []
    for label, atoms, charge, mult, header in partners_spec:
        pdir = folder / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _pot_write_xyz(pdir / "job.xyz", atoms)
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
        "schema": 5,
        "partners": partner_docs,
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
        "region": None,
        "source": {"kind": "enumerated"},
        "solvent": solvent,
        "ceiling": 150.0,
        "starts": 1,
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


def test_pot_json_roundtrip_and_conditions_validation():
    print("\npot: pot.json round-trip, conditions updates, and validation")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot_dir = root / "epox"
        partner_job = root / "sub_job"
        partner_job.mkdir()

        code, doc, err = run_json([
            "--root", str(root), "pot", "init", str(pot_dir),
            "--name", "epoxidation",
            "--solvent", "water",
            "--temperature", "310.0",
            "--medium", "basic",
            "--ph", "9.0",
            "--reagent", "H2O2:reagent=OO",
            "--reagent", f"sub:substrate=@{partner_job}",
            "--acid-ref", "CC(=O)O",
            "--base-ref", "CC(=O)[O-]",
            "--ref-pka", "4.76",
        ])
        written = (json.loads((pot_dir / "pot.json").read_text())
                   if (pot_dir / "pot.json").is_file() else {})
        check("pot init writes pot.json (no TOML) with the full conditions",
              code == 0 and doc is not None
              and written.get("conditions") == doc["conditions"]
              and not (pot_dir / "pot.toml").exists()
              and doc["name"] == "epoxidation"
              and doc["conditions"]["solvent"] == "water"
              and doc["conditions"]["temperature_k"] == 310.0
              and doc["conditions"]["medium"] == "basic"
              and doc["conditions"]["ph"] == 9.0
              and len(doc["conditions"]["reagents"]) == 2
              and doc["conditions"]["reagents"][0] == {
                  "name": "H2O2", "smiles": "OO", "job": None, "role": "reagent"}
              and doc["conditions"]["reagents"][1] == {
                  "name": "sub", "smiles": None, "job": "../sub_job", "role": "substrate"}
              and doc["conditions"]["acid_ref"] == "CC(=O)O"
              and doc["conditions"]["base_ref"] == "CC(=O)[O-]"
              and doc["conditions"]["ref_pka"] == 4.76,
              f"{code} {doc} {err!r}")

        # Duplicate init is refused.
        code_dup, _o, err_dup = run_chemchi(
            ["--root", str(root), "pot", "init", str(pot_dir)])
        check("duplicate pot init exits 2",
              code_dup == 2 and "already exists" in err_dup,
              f"{code_dup} {err_dup!r}")

        # pot status surfaces [conditions] in both JSON and text.
        code_st, st_doc, err_st = run_json(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        code_txt, st_txt, err_txt = run_chemchi(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        check("pot status surfaces conditions in JSON and text",
              code_st == 0 and code_txt == 0
              and st_doc["conditions"]["solvent"] == "water"
              and "pot: epoxidation" in st_txt
              and "conditions: water" in st_txt
              and "310 K" in st_txt
              and "basic (pH 9)" in st_txt
              and "H2O2 (reagent)" in st_txt
              and "ref: CC(=O)O / CC(=O)[O-] (pKa 4.76)" in st_txt,
              f"{code_st} {code_txt} {st_txt!r} {err_st!r} {err_txt!r}")

        # Incremental update via pot conditions: update pH, add/replace/remove reagent, clear-ref.
        code_u, u_doc, err_u = run_json([
            "--root", str(root), "pot", "conditions", str(pot_dir),
            "--ph", "8.5",
            "--reagent", "H2O2:oxidant=OO",
            "--reagent", "cat:catalyst=O",
            "--remove-reagent", "sub",
            "--clear-ref",
        ])
        reagents = (u_doc or {}).get("conditions", {}).get("reagents", [])
        check("pot conditions updates pH, replaces/adds/removes reagents, clears ref",
              code_u == 0 and u_doc["conditions"]["ph"] == 8.5
              and u_doc["conditions"]["acid_ref"] is None
              and u_doc["conditions"]["base_ref"] is None
              and u_doc["conditions"]["ref_pka"] is None
              and [(r["name"], r["role"]) for r in reagents]
              == [("H2O2", "oxidant"), ("cat", "catalyst")],
              f"{code_u} {u_doc} {err_u!r}")

        # Validation errors exit 2 and never corrupt pot.json.
        before = (pot_dir / "pot.json").read_text()
        bad_invocations = [
            ("non-positive temperature", ["--temperature", "0"]),
            ("negative temperature", ["--temperature", "-5"]),
            ("incomplete ref pair", ["--acid-ref", "O"]),
            ("bad reagent syntax", ["--reagent", "broken_spec"]),
            ("unknown remove-reagent", ["--remove-reagent", "ghost"]),
            ("clear combined with update", ["--clear", "--solvent", "thf"]),
        ]
        for label, extra in bad_invocations:
            bcode, _bo, berr = run_chemchi(
                ["--root", str(root), "pot", "conditions", str(pot_dir), *extra])
            check(f"pot conditions refuses {label}",
                  bcode == 2 and (pot_dir / "pot.json").read_text() == before,
                  f"{label}: {bcode} {berr!r}")

        # --clear removes the conditions cleanly.
        code_clr, clr_doc, err_clr = run_json(
            ["--root", str(root), "pot", "conditions", str(pot_dir), "--clear"])
        check("pot conditions --clear removes the conditions",
              code_clr == 0 and clr_doc["conditions"] is None
              and json.loads((pot_dir / "pot.json").read_text())["conditions"] is None,
              f"{code_clr} {clr_doc} {err_clr!r}")


def test_pot_step_wrappers_find_their_step_and_default_step():
    print("\npot: pot ts --plan-only / species on steps found under the pot, "
          "the default step, and explore parity")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot_dir = root / "study"
        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--solvent", "water"])

        # With no step under the pot, omitting STEP_DIR is refused cleanly.
        code0, _o0, err0 = run_chemchi(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species with no step refuses when STEP_DIR omitted",
              code0 == 2 and "holds step.json" in err0 and "STEP_DIR" in err0,
              f"{code0} {err0!r}")

        eth = _pot_smiles_atoms("CCO")
        eth_alt = _pot_smiles_atoms("COC")
        step1 = _pot_explore_folder(
            pot_dir / "step1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        _route_saddle(step1, "s1", eth, eth_alt, energy=-11.45, height=131.0,
                      barrier=120.0)

        # `pot species POT STEP` matches `pot species STEP`, and the pot's
        # document is unchanged: nothing is registered.
        manifest = (pot_dir / "pot.json").read_text()
        code_ps, ps_doc, err_ps = run_json(
            ["--root", str(root), "pot", "species", str(pot_dir), str(step1)])
        code_ex, ex_doc, err_ex = run_json(
            ["--root", str(root), "pot", "species", str(step1)])
        code_st, st_doc, _ = run_json(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        check("pot species POT STEP matches pot species STEP, and the pot finds step1",
              code_ps == 0 and code_ex == 0 and ps_doc == ex_doc
              and [m["path"] for m in st_doc["members"]] == ["step1"]
              and (pot_dir / "pot.json").read_text() == manifest,
              f"{code_ps} {code_ex} {st_doc and st_doc.get('members')} {err_ps!r} {err_ex!r}")

        # With one step under the pot, omitting STEP_DIR defaults to it.
        code_def, def_doc, err_def = run_json(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species defaults to the pot's only step",
              code_def == 0 and def_doc["species"] == ex_doc["species"],
              f"{code_def} {err_def!r}")

        # A second step makes omitting STEP_DIR ambiguous -> exit 2.
        _pot_explore_folder(
            pot_dir / "more" / "step2", [("A", eth_alt, 0, 1, "# chemchi new: smiles COC")],
            solvent="water", ref_energy=-11.48)
        code_amb, _oa, err_amb = run_chemchi(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species refuses an ambiguous default naming both steps",
              code_amb == 2 and "multiple steps" in err_amb
              and "more/step2, step1" in err_amb,
              f"{code_amb} {err_amb!r}")

        # `pot ts --plan-only` plans and inherits the conditions' solvent.
        plan_pot = root / "plan_pot"
        run_json(["--root", str(root), "pot", "init", str(plan_pot),
                  "--solvent", "none"])
        rxn = one_molecule_rigid_folder(plan_pot)
        standin_xtb = route_xtb(root)
        code_pl, pl_doc, err_pl = run_json(
            ["--root", str(root), "pot", "ts", str(plan_pot), "--plan-only",
             "--xtb", str(standin_xtb), "--cores", "1"])
        code_pst, pst_doc, _ = run_json(
            ["--root", str(root), "pot", "status", str(plan_pot)])
        check("pot ts --plan-only on the pot's only step plans it, solvent inherited",
              code_pl == 0 and pl_doc is not None and pl_doc["tier"] == "plan"
              and code_pst == 0
              and [m["path"] for m in pst_doc["members"]] == [rxn.name]
              and pst_doc["members"][0]["layer"]["solvent"] is None,
              f"{code_pl} {pl_doc} {pst_doc and pst_doc.get('members')} {err_pl!r}")


def test_pot_is_the_only_exploration_command():
    print("\npot: --help lists pot and not explore, campaign or propose, and "
          "each of those words is refused naming its pot action")
    code, out, err = run_chemchi(["--help"])
    listed = {line.split()[0] for line in out.splitlines()
              if line.startswith("    ") and line.split()}
    check("--help lists pot and none of explore, campaign, propose",
          code == 0 and "pot" in listed
          and not listed & {"explore", "campaign", "propose"},
          f"{code} {sorted(listed)} {err!r}")
    for word, action in (("explore", "pot ts"), ("campaign", "pot init"),
                         ("propose", "pot propose")):
        code, out, err = run_chemchi([word, "reaction"])
        check(f"`chemchi {word}` exits 2 naming `{action}`",
              code == 2 and action in err and out == "", f"{code} {out!r} {err!r}")


def _pot_partner(step, smiles):
    """A one-molecule step folder holding the partner draft `partners/A`."""
    (step / "partners").mkdir(parents=True)
    code, out, err = run_chemchi(["--root", str(step), "new", "--smiles", smiles,
                                  "--draft", str(step / "partners" / "A"),
                                  "--no-focus"])
    assert code == 0, (code, out, err)


def _pot_propose(step):
    return run_chemchi(["--root", str(step), "--no-cache", "pot", "propose",
                        "partners/A", "--enumerate", "--max-form", "0",
                        "--max-break", "1", "--out", str(step / "step.json")])


def test_pot_propose_records_the_step_its_partner_came_from():
    print("\npot propose: a step's Candidates name, as its parent, the step "
          "and species its partner came from; the pot finds the step with "
          "nothing registered")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot_dir = root / "study"
        run_json(["--root", str(root), "pot", "init", str(pot_dir)])
        manifest = (pot_dir / "pot.json").read_text()
        first = pot_dir / "first"
        _pot_partner(first, "C1CO1")
        code, out, err = _pot_propose(first)
        later = pot_dir / "deeper" / "later"
        (later / "partners").mkdir(parents=True)
        code_new, _out_new, err_new = run_chemchi(
            ["--root", str(later), "new", str(first / "partners" / "A" / "job.xyz"),
             "--charge", "0", "--mult", "1", "--draft", str(later / "partners" / "A"),
             "--no-focus"])
        code_l, out_l, err_l = _pot_propose(later)
        code_st, st_doc, err_st = run_json(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        members = {m["path"]: m for m in (st_doc or {}).get("members", [])}
        later_doc = (json.loads((later / "step.json").read_text())
                     if (later / "step.json").is_file() else {})
        first_doc = (json.loads((first / "step.json").read_text())
                     if (first / "step.json").is_file() else {})
        check("the later step's parent is the first step and its start species",
              code == 0 and code_new == 0 and code_l == 0 and code_st == 0
              and first_doc.get("parent") is None
              and later_doc.get("parent") == {
                  "step": "../../first",
                  "species": members.get("first", {}).get("start_species_id")},
              f"{code} {err!r} {code_new} {err_new!r} {code_l} {err_l!r} "
              f"{later_doc.get('parent')} {members} {err_st!r}")
        check("the pot finds both steps and its document is unchanged",
              sorted(members) == ["deeper/later", "first"]
              and "registered" not in out + out_l
              and (pot_dir / "pot.json").read_text() == manifest,
              f"{sorted(members)} {out!r} {out_l!r}")


def test_pot_status_prints_a_steps_candidates():
    print("\npot status DIR STEP: the step's Candidates, grids and outcomes; a "
          "Reaction folder alone reads the same, and the pot finds a planned "
          "step inside it")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rxn = one_molecule_rigid_folder(root)
        run_json(["--root", str(root), "pot", "init", str(root), "--solvent", "none"])
        code_pl, pl_doc, err_pl = run_json(
            ["--root", str(root), "pot", "ts", str(rxn), "--plan-only",
             "--xtb", str(route_xtb(root)), "--cores", "1"])
        code_pot, pot_doc, err_pot = run_json(
            ["--root", str(root), "pot", "status", str(root)])
        check("pot ts --plan-only on a Reaction folder inside a pot: the pot finds it",
              code_pl == 0 and pl_doc["tier"] == "plan" and code_pot == 0
              and [m["path"] for m in pot_doc["members"]] == [rxn.name],
              f"{code_pl} {err_pl!r} {pot_doc} {err_pot!r}")

        code_s, s_doc, err_s = run_json(
            ["--root", str(root), "pot", "status", str(root), rxn.name])
        code_b, b_doc, err_b = run_json(
            ["--root", str(root), "pot", "status", str(rxn)])
        check("pot status POT STEP prints the step's per-Candidate document",
              code_s == 0 and s_doc["tier"] == "status" and s_doc["schema"] == 10
              and len(s_doc["candidates"]) >= 1 and s_doc.get("plan")
              and all("stage" in row for row in s_doc["candidates"]),
              f"{code_s} {s_doc} {err_s!r}")
        check("pot status REACTION_FOLDER reads the same step document",
              code_b == 0 and b_doc == s_doc, f"{code_b} {err_b!r}")

        code_d, d_text, err_d = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), rxn.name])
        d_lines = d_text.splitlines()
        check("default pot status STEP prints 1-line grid summary and no per-grid dump",
              code_d == 0
              and any(line.startswith("grids: ") and "--grids" in line
                      for line in d_lines)
              and not any(line.startswith("grid ") for line in d_lines),
              f"{code_d} {d_text!r} {err_d!r}")

        code_g, g_text, err_g = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), rxn.name, "--grids"])
        g_lines = g_text.splitlines()
        check("pot status STEP --grids prints per-grid lines",
              code_g == 0
              and any(line.startswith("grid ") for line in g_lines)
              and not any(line.startswith("grids: ") for line in g_lines),
              f"{code_g} {g_text!r} {err_g!r}")

        code_t, text, err_t = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), rxn.name, "--all"])
        t_lines = text.splitlines()
        check("pot status STEP --all prints every Candidate's row and per-grid lines",
              code_t == 0 and "plan: " in text
              and any(line.startswith("c1  ") for line in t_lines)
              and any(line.startswith("grid ") for line in t_lines),
              f"{code_t} {text!r} {err_t!r}")

        code_a, _out_a, err_a = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), "--all"])
        check("pot status POT --all without a step exits 2",
              code_a == 2 and "STEP_DIR" in err_a, f"{code_a} {err_a!r}")

        code_pg, _out_pg, err_pg = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), "--grids"])
        check("pot status POT --grids without a step exits 2",
              code_pg == 2 and "STEP_DIR" in err_pg, f"{code_pg} {err_pg!r}")

        from chemchi.cli.commands._pot_step import _grid_status_line, _grid_summary_line
        summary = _grid_summary_line(
            [
                {"name": "g1", "computed": 10, "not_computed": 0, "guess": [1], "above_ceiling": False, "attempts": 1},
                {"name": "g2", "computed": 10, "not_computed": 0, "guess": [2], "above_ceiling": False, "attempts": 1},
                {"name": "g3", "computed": 10, "not_computed": 0, "guess": [3], "above_ceiling": False, "attempts": 1},
                {"name": "g4", "computed": 10, "not_computed": 0, "guess": None, "above_ceiling": False, "attempts": 0},
                {"name": "g5", "computed": 10, "not_computed": 0, "guess": [4], "above_ceiling": True, "attempts": 0},
                {"name": "g9", "computed": 0, "not_computed": 0, "guess": None, "above_ceiling": False, "failed": True, "attempts": 0},
                {"name": "g6", "computed": 0, "not_computed": 0, "guess": None, "above_ceiling": False, "skipped": True, "attempts": 0},
                {"name": "g7", "computed": 0, "not_computed": 0, "guess": None, "above_ceiling": False, "attempts": 0},
                {"name": "g8", "computed": 10, "not_computed": 0, "guess": [5], "above_ceiling": False, "attempts": 0},
            ],
            {"saddles": [{"scan": "g1"}], "merged": [{"scan": "g2"}]},
        )
        check("_grid_summary_line counts every grid bucket accurately",
              summary == (
                  "grids: 9 (1 saddle, 1 merged, 1 no saddle, 1 no peak, "
                  "1 above ceiling, 1 failed, 1 skipped, 2 waiting) \u2014 "
                  "pass --grids for per-grid detail"
              ),
              summary)
        check("_grid_status_line marks a failed grid as failed",
              _grid_status_line({"name": "g9", "computed": 0, "not_computed": 0,
                                 "guess": None, "failed": True})
              == "grid g9: 0 computed, 0 not computed \u00b7 failed",
              _grid_status_line({"name": "g9", "computed": 0, "not_computed": 0,
                                 "guess": None, "failed": True}))


def test_pot_status_grids_uncapped_failed_bucket_and_enumerate_warnings():
    print("\npot status --grids/--all are uncapped past 60 lines, failed scans "
          "bucket as failed, and pot propose --enumerate prints provenance warnings")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core import pot_records

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rxn = root / "rxn"
        partner = rxn / "mol"
        partner.mkdir(parents=True)
        (partner / "job.inp").write_text(
            "# chemchi draft: missing_ancestor\n"
            "! B97-3c Opt\n* xyz 0 1\n"
            "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        code_p, out_p, err_p = run_chemchi(
            ["--root", str(root), "pot", "propose", "rxn/mol", "rxn/mol",
             "--enumerate", "--out", str(rxn / "step.json")])
        check("pot propose --enumerate prints provenance warnings before table",
              code_p == 0 and any(line.startswith("warning: ")
                                  for line in out_p.splitlines())
              and out_p.index("warning: ") < out_p.index("wrote "),
              f"{code_p}\n{out_p}\n{err_p}")

        # Populate 65 planned grids, with grid 0 failed, to verify uncapped
        # --grids/--all output and failed-scan bucketing through the CLI.
        grids = [{"name": f"g-{i:02d}", "answer": 1, "drivers": []}
                 for i in range(65)]
        pot_records.update_step(
            rxn,
            plan={"candidates": [], "solvent": "water", "ceiling": 120.0,
                  "starts": 2, "pool": {}, "poses": [], "aligned": [],
                  "grids": grids, "conformers": None, "crest": {}},
        )
        g0 = rxn / "grids" / "g-00"
        g0.mkdir(parents=True)
        (g0 / "grid.json").write_text(json.dumps({
            "schema": 2, "name": "g-00", "computed": 0, "not_computed": 0,
            "guess": None, "above_ceiling": False, "failed": True,
        }))

        code_c, out_c, err_c = run_chemchi(
            ["--root", str(root), "pot", "status", str(rxn)])
        check("compact pot status buckets failed scan as failed",
              code_c == 0 and "1 failed" in out_c and "64 waiting" in out_c,
              f"{code_c}\n{out_c}\n{err_c}")

        code_g, out_g, err_g = run_chemchi(
            ["--root", str(root), "pot", "status", str(rxn), "--grids"])
        grid_lines = [line for line in out_g.splitlines()
                      if line.startswith("grid ")]
        check("pot status --grids is not truncated at 60 lines and shows failed",
              code_g == 0 and len(grid_lines) == 65
              and "grid g-00: 0 computed, 0 not computed \u00b7 failed" in grid_lines
              and "... (" not in out_g,
              f"{code_g} count={len(grid_lines)}\n{out_g[-300:]}\n{err_g}")

        code_a, out_a, err_a = run_chemchi(
            ["--root", str(root), "pot", "status", str(rxn), "--all"])
        all_grid_lines = [line for line in out_a.splitlines()
                          if line.startswith("grid ")]
        check("pot status --all is not truncated at 60 lines",
              code_a == 0 and len(all_grid_lines) == 65 and "... (" not in out_a,
              f"{code_a} count={len(all_grid_lines)}\n{out_a[-300:]}\n{err_a}")


BLACK_BOX_TESTS = [
    "test_pot_is_the_only_exploration_command",
    "test_pot_propose_records_the_step_its_partner_came_from",
]
SLOW_TESTS = []
TESTS = [
    "test_pot_json_roundtrip_and_conditions_validation",
    "test_pot_step_wrappers_find_their_step_and_default_step",
    "test_pot_is_the_only_exploration_command",
    "test_pot_propose_records_the_step_its_partner_came_from",
    "test_pot_status_prints_a_steps_candidates",
    "test_pot_status_grids_uncapped_failed_bucket_and_enumerate_warnings",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
