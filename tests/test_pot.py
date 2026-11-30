"""`chemchi pot`: `pot.toml` + `[conditions]`, backwards-compatible `campaign.toml`
loading, the step actions (`propose`, `plan`, `ts`, `species`, a step's
`status`) with auto-registration, and the exploration commands `pot` replaced.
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
            "label": label, "job": f"crest/{label}", "source": "crest",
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
    (folder / "candidates.json").write_text(json.dumps(cand_doc, indent=1) + "\n")
    plan_doc = {
        "schema": 8, "solvent": solvent, "ceiling": 150.0, "starts": 1,
        "pool": {}, "poses": [], "aligned": [], "grids": [],
        "conformers": 1, "crest": {},
    }
    (folder / "plan.json").write_text(json.dumps(plan_doc, indent=1) + "\n")
    ref_doc = {
        "schema": 1, "level": "GFN2-xTB", "solvent": solvent,
        "partners": ref_partners, "energy_eh": ref_energy,
    }
    (folder / "reference.json").write_text(json.dumps(ref_doc, indent=1) + "\n")
    return folder


def test_pot_toml_roundtrip_and_conditions_validation():
    print("\npot: pot.toml round-trip, [conditions] updates, and validation")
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
        check("pot init writes pot.toml (not campaign.toml) with full [conditions]",
              code == 0 and doc is not None
              and (pot_dir / "pot.toml").is_file()
              and not (pot_dir / "campaign.toml").exists()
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

        # Validation errors exit 2 and never corrupt pot.toml.
        before = (pot_dir / "pot.toml").read_text()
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
                  bcode == 2 and (pot_dir / "pot.toml").read_text() == before,
                  f"{label}: {bcode} {berr!r}")

        # --clear removes [conditions] cleanly.
        code_clr, clr_doc, err_clr = run_json(
            ["--root", str(root), "pot", "conditions", str(pot_dir), "--clear"])
        check("pot conditions --clear removes [conditions]",
              code_clr == 0 and clr_doc["conditions"] is None
              and "[conditions]" not in (pot_dir / "pot.toml").read_text(),
              f"{code_clr} {clr_doc} {err_clr!r}")


def test_pot_reads_and_updates_a_legacy_campaign_toml():
    print("\npot: a folder holding campaign.toml is read and updated in place")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _pot_smiles_atoms("CCO")
        eth_alt = _pot_smiles_atoms("COC")
        gen1 = _pot_explore_folder(
            root / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        _route_saddle(gen1, "s1", eth, eth_alt, energy=-11.45, height=131.0,
                      barrier=120.0)

        # A folder written before pot existed holds campaign.toml.
        legacy_dir = root / "legacy_camp"
        legacy_dir.mkdir()
        (legacy_dir / "campaign.toml").write_text('schema = 1\nname = "old"\n')

        # `pot add`, `pot conditions`, `pot target`, `pot status`, `pot route`
        # transparently read and update campaign.toml in place.
        code_pa, pa_doc, err_pa = run_json(
            ["--root", str(root), "pot", "add", str(legacy_dir), str(gen1)])
        code_pc, pc_doc, err_pc = run_json(
            ["--root", str(root), "pot", "conditions", str(legacy_dir),
             "--solvent", "water", "--medium", "neutral"])
        code_pt, pt_doc, err_pt = run_json(
            ["--root", str(root), "pot", "target", str(legacy_dir), "--smiles", "COC"])
        check("pot commands update legacy campaign.toml without creating pot.toml",
              code_pa == 0 and code_pc == 0 and code_pt == 0
              and (legacy_dir / "campaign.toml").is_file()
              and not (legacy_dir / "pot.toml").exists()
              and len(pt_doc["target_species"]) == 1,
              f"{code_pa} {code_pc} {code_pt} {err_pa!r} {err_pc!r} {err_pt!r}")

        code_ps, ps_doc, err_ps = run_json(
            ["--root", str(root), "pot", "status", str(legacy_dir)])
        check("pot status reads the legacy manifest",
              code_ps == 0 and ps_doc["name"] == "old"
              and len(ps_doc["members"]) == 1,
              f"{code_ps} {ps_doc} {err_ps!r}")

        sp_id = pt_doc["target_species"][0]["species_id"]
        code_pr, pr_doc, err_pr = run_json(
            ["--root", str(root), "pot", "route", str(legacy_dir), "--to", sp_id])
        check("pot route reads the legacy manifest",
              code_pr == 0 and pr_doc["connected"], f"{pr_doc} {err_pr!r}")


def test_pot_step_wrappers_auto_register_and_default_step():
    print("\npot: pot ts --plan-only / species auto-registration, default step, and explore parity")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _pot_smiles_atoms("CCO")
        eth_alt = _pot_smiles_atoms("COC")
        step1 = _pot_explore_folder(
            root / "step1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        _route_saddle(step1, "s1", eth, eth_alt, energy=-11.45, height=131.0,
                      barrier=120.0)
        step2 = _pot_explore_folder(
            root / "step2", [("A", eth_alt, 0, 1, "# chemchi new: smiles COC")],
            solvent="water", ref_energy=-11.48)

        pot_dir = root / "study"
        run_json(["--root", str(root), "pot", "init", str(pot_dir),
                  "--solvent", "water"])

        # With 0 registered steps, omitting STEP_DIR is refused cleanly.
        code0, _o0, err0 = run_chemchi(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species with 0 steps refuses when STEP_DIR omitted",
              code0 == 2 and "no step registered" in err0,
              f"{code0} {err0!r}")

        # `pot species POT STEP` matches `explore STEP --species` and auto-registers STEP.
        code_ps, ps_doc, err_ps = run_json(
            ["--root", str(root), "pot", "species", str(pot_dir), str(step1)])
        code_ex, ex_doc, err_ex = run_json(
            ["--root", str(root), "pot", "species", str(step1)])
        code_st, st_doc, _ = run_json(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        check("pot species POT STEP matches pot species STEP and auto-registers step1",
              code_ps == 0 and code_ex == 0 and ps_doc == ex_doc
              and [m["path"] for m in st_doc["members"]] == ["../step1"],
              f"{code_ps} {code_ex} {st_doc and st_doc.get('members')} {err_ps!r} {err_ex!r}")

        # With 1 registered step, omitting STEP_DIR defaults to that step!
        code_def, def_doc, err_def = run_json(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species defaults to the pot's only explore step when unambiguous",
              code_def == 0 and def_doc["species"] == ex_doc["species"],
              f"{code_def} {err_def!r}")

        # Adding a second explore step makes omitting STEP_DIR ambiguous -> exit 2.
        run_json(["--root", str(root), "pot", "add", str(pot_dir), str(step2)])
        code_amb, _oa, err_amb = run_chemchi(
            ["--root", str(root), "pot", "species", str(pot_dir)])
        check("pot species refuses ambiguous default when >1 explore steps exist",
              code_amb == 2 and "multiple steps" in err_amb,
              f"{code_amb} {err_amb!r}")

        # `pot ts --plan-only` plans, inherits [conditions].solvent, and auto-registers.
        plan_pot = root / "plan_pot"
        run_json(["--root", str(root), "pot", "init", str(plan_pot),
                  "--solvent", "none"])
        rxn = one_molecule_rigid_folder(root)
        standin_xtb = route_xtb(root)
        code_pl, pl_doc, err_pl = run_json(
            ["--root", str(root), "pot", "ts", str(plan_pot), str(rxn), "--plan-only",
             "--xtb", str(standin_xtb), "--cores", "1"])
        code_pst, pst_doc, _ = run_json(
            ["--root", str(root), "pot", "status", str(plan_pot)])
        check("pot ts --plan-only plans, inherits solvent, and auto-registers rxn",
              code_pl == 0 and pl_doc is not None and pl_doc["tier"] == "plan"
              and code_pst == 0
              and [m["path"] for m in pst_doc["members"]] == [f"../{rxn.name}"],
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
                        "--max-break", "1", "--out", str(step / "candidates.json")])


def test_pot_propose_registers_its_step_in_the_enclosing_pot():
    print("\npot propose: a step's Candidates written inside a pot register "
          "the step in its pot.toml; outside a pot nothing is registered")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot_dir = root / "study"
        run_json(["--root", str(root), "pot", "init", str(pot_dir)])
        step = pot_dir / "step1"
        _pot_partner(step, "C1CO1")
        code, out, err = _pot_propose(step)
        code_st, st_doc, err_st = run_json(
            ["--root", str(root), "pot", "status", str(pot_dir)])
        check("pot propose --enumerate inside a pot registers the step",
              code == 0 and (step / "candidates.json").is_file()
              and "registered" in out and "pot.toml" in out
              and code_st == 0
              and [m["path"] for m in st_doc["members"]] == ["step1"],
              f"{code} {out!r} {err!r} {st_doc} {err_st!r}")

        lone = root / "lone"
        _pot_partner(lone, "C1CO1")
        code_l, out_l, err_l = _pot_propose(lone)
        check("pot propose outside a pot registers nothing",
              code_l == 0 and (lone / "candidates.json").is_file()
              and "registered" not in out_l,
              f"{code_l} {out_l!r} {err_l!r}")


def test_pot_status_prints_a_steps_candidates():
    print("\npot status DIR STEP: the step's Candidates, grids and outcomes; a "
          "Reaction folder alone reads the same, and a plan on a step inside a "
          "pot registers it there")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rxn = one_molecule_rigid_folder(root)
        run_json(["--root", str(root), "pot", "init", str(root), "--solvent", "none"])
        code_pl, pl_doc, err_pl = run_json(
            ["--root", str(root), "pot", "ts", str(rxn), "--plan-only",
             "--xtb", str(route_xtb(root)), "--cores", "1"])
        code_pot, pot_doc, err_pot = run_json(
            ["--root", str(root), "pot", "status", str(root)])
        check("pot ts --plan-only on a Reaction folder inside a pot registers it there",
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

        code_t, text, err_t = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), rxn.name, "--all"])
        check("pot status STEP --all prints every Candidate's row",
              code_t == 0 and "plan: " in text
              and any(line.startswith("c1  ") for line in text.splitlines()),
              f"{code_t} {text!r} {err_t!r}")

        code_a, _out_a, err_a = run_chemchi(
            ["--root", str(root), "pot", "status", str(root), "--all"])
        check("pot status POT --all without a step exits 2",
              code_a == 2 and "STEP_DIR" in err_a, f"{code_a} {err_a!r}")


BLACK_BOX_TESTS = [
    "test_pot_is_the_only_exploration_command",
    "test_pot_propose_registers_its_step_in_the_enclosing_pot",
]
SLOW_TESTS = []
TESTS = [
    "test_pot_toml_roundtrip_and_conditions_validation",
    "test_pot_reads_and_updates_a_legacy_campaign_toml",
    "test_pot_step_wrappers_auto_register_and_default_step",
    "test_pot_is_the_only_exploration_command",
    "test_pot_propose_registers_its_step_in_the_enclosing_pot",
    "test_pot_status_prints_a_steps_candidates",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
