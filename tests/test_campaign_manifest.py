"""`chemchi pot`'s document (`pot.json`), step discovery, a job's provenance
walk, a step's parent, typed preparation edges, the read-only member contract,
and layer mismatch checks.
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import _route_saddle, run_chemchi, run_json
from support.fixtures import step_doc, write_candidates_doc, write_plan_doc, write_reference_doc, write_step_doc
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _camp_digest(folder):
    found = {}
    for path in sorted(Path(folder).rglob("*")):
        key = str(path.relative_to(folder))
        if path.is_symlink():
            found[key] = "-> " + os.readlink(path)
        elif path.is_file():
            found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            found[key] = "dir"
    return found


def _camp_smiles_atoms(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _camp_write_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _camp_explore_folder(folder, partners_spec, *, solvent="water",
                         ref_energy=-20.0, parent=None):
    """Build a minimal valid Reaction folder with 1 or 2 partners, optional
    provenance comment lines, a plan and a reference. `parent` is `(parent
    step, atoms, charge, mult)`: the step and the geometry this step's
    partner came from, recorded as `pot propose` records it."""
    from chemchi.core.geometry import bonds

    folder = Path(folder)
    partner_docs = []
    ref_partners = []
    for label, atoms, charge, mult, header in partners_spec:
        pdir = folder / "partners" / label
        pdir.mkdir(parents=True, exist_ok=True)
        _camp_write_xyz(pdir / "job.xyz", atoms)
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
    if parent is not None:
        from chemchi.core.pot_species import species_id_of_atoms

        parent_step, atoms, charge, mult = parent
        document = step_doc(folder)
        document["parent"] = {
            "step": os.path.relpath(parent_step, folder),
            "species": species_id_of_atoms(atoms, charge, mult)}
        write_step_doc(folder, document)
    return folder


def _camp_state_job(folder, runtype, in_atoms, out_frames, options=None):
    """Build a minimal CREST protonate/deprotonate/tautomerize job directory."""
    opts = options or {}
    charge = opts.get("charge", 0)
    solvent = opts.get("solvent", "water")
    header = opts.get("header")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _camp_write_xyz(folder / "job.xyz", in_atoms, comment="energy: -15.0")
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
    ensemble_name = {
        "protonate": "protonated.xyz",
        "deprotonate": "deprotonated.xyz",
        "tautomerize": "tautomers.xyz",
    }[runtype]
    blocks = []
    for atoms, energy in out_frames:
        blocks.append(
            f"{len(atoms)}\nenergy: {energy:.6f}\n"
            + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}"
                        for el, x, y, z in atoms) + "\n")
    (folder / ensemble_name).write_text("".join(blocks))
    return folder


def test_campaign_init_add_walk_and_readonly_members():
    print("\ncampaign: steps are found, state jobs registered with their walk "
          "(explore -> deprotonate -> explore -> tautomerize -> explore)")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        eth_alt = _camp_smiles_atoms("COC")
        alkoxide = _camp_smiles_atoms("CC[O-]")
        enolate = _camp_smiles_atoms("C=C[O-]")
        acetald = _camp_smiles_atoms("CC=O")

        # Gen 1: neutral ethanol explore folder with verified saddle eth -> eth_alt
        gen1 = _camp_explore_folder(
            root / "gen1", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        _route_saddle(gen1, "s1", eth, eth_alt, energy=-11.45, height=131.0,
                      barrier=120.0)

        # State job 1: CREST deprotonate derived from gen1's IRC end
        deprot = _camp_state_job(
            root / "deprot1", "deprotonate", eth_alt, [(alkoxide, -11.01)],
            {"charge": 0, "solvent": "water",
             "header": "# chemchi crest job: gen1/grids/s1/irc/minB.xtbopt · point 1"})

        # Gen 2: anion explore folder derived from deprot1:1
        gen2 = _camp_explore_folder(
            root / "gen2",
            [("A", alkoxide, -1, 1, "# chemchi draft: deprot1 · point 1")],
            solvent="water", ref_energy=-11.01)
        _route_saddle(gen2, "s1", alkoxide, alkoxide, energy=-10.95,
                      height=150.0, barrier=150.0)

        # State job 2: CREST tautomerize derived from gen2's IRC end
        taut = _camp_state_job(
            root / "taut1", "tautomerize", enolate, [(acetald, -10.99)],
            {"charge": -1, "solvent": "water",
             "header": "# chemchi crest job: gen2/grids/s1/irc/minB.xtbopt"})

        # Gen 3: explore folder derived from taut1:1
        gen3 = _camp_explore_folder(
            root / "gen3",
            [("A", acetald, -1, 1, "# chemchi draft: taut1 · point 1")],
            solvent="water", ref_energy=-10.99)

        # Snapshot every member folder before any campaign command runs.
        snapshots = {p.name: _camp_digest(p) for p in (gen1, deprot, gen2, taut, gen3)}

        camp = root
        code, init_doc, err = run_json(
            ["--root", str(root), "pot", "init", str(camp), "--name", "multi-gen"])
        written = (json.loads((camp / "pot.json").read_text())
                   if (camp / "pot.json").is_file() else None)
        check("pot init writes pot.json with schema 2 and no steps list",
              code == 0 and init_doc is not None and init_doc["schema"] == 2
              and init_doc["name"] == "multi-gen" and written is not None
              and list(written) == ["schema", "name", "conditions", "target",
                                    "jobs", "prep_edges"]
              and not (camp / "pot.toml").exists(),
              f"{code} {init_doc} {written} {err!r}")

        # Duplicate init is refused.
        code_dup, _out_dup, err_dup = run_chemchi(
            ["--root", str(root), "pot", "init", str(camp)])
        check("duplicate campaign init exits 2",
              code_dup == 2 and "already exists" in err_dup,
              f"{code_dup} {err_dup!r}")

        # A step is found, never registered.
        code_step, _out_step, err_step = run_chemchi(
            ["--root", str(root), "pot", "add", str(camp), str(gen3)])
        check("pot add refuses a step: the pot finds it by its step.json",
              code_step == 2 and "a step is not registered" in err_step
              and "step.json" in err_step, f"{code_step} {err_step!r}")

        # Each state job's walk stops at the step it came from.
        code_add, add_doc, err_add = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(deprot), str(taut)])
        job_paths = [m["path"] for m in (add_doc or {}).get("added_jobs", [])]
        edges = [(e["kind"], e["parent"], e["child"])
                 for e in (add_doc or {}).get("added_edges", [])]
        check("pot add registers the state jobs and the edges from their steps",
              code_add == 0 and job_paths == ["deprot1", "taut1"]
              and edges == [
                  ("deprotonate", "gen1/grids/s1/irc/minB.xtbopt.xyz:1", "deprot1"),
                  ("tautomerize", "gen2/grids/s1/irc/minB.xtbopt.xyz", "taut1")],
              f"{code_add} {job_paths} {edges} {err_add!r}")

        code_again, again_doc, err_again = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(deprot), str(taut)])
        check("re-adding registered jobs is idempotent",
              code_again == 0 and again_doc["added_jobs"] == []
              and again_doc["added_edges"] == []
              and again_doc["total_jobs"] == 2,
              f"{code_again} {again_doc} {err_again!r}")

        code_st, st_doc, err_st = run_json(
            ["--root", str(root), "pot", "status", str(camp)])
        code_txt, st_txt, err_txt = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("campaign status lists the found steps, then the jobs, with 0 "
              "mismatches",
              code_st == 0 and code_txt == 0 and st_doc is not None
              and [m["path"] for m in st_doc["members"]]
              == ["gen1", "gen2", "gen3", "deprot1", "taut1"]
              and len(st_doc["prep_edges"]) == 2
              and st_doc["mismatches"] == []
              and "pot: multi-gen" in st_txt
              and "prep deprotonate" in st_txt and "prep tautomerize" in st_txt,
              f"{code_st} {code_txt} {st_doc} {st_txt!r} {err_st!r} {err_txt!r}")

        # Member folders must be strictly read-only.
        for folder in (gen1, deprot, gen2, taut, gen3):
            check(f"member {folder.name} is strictly untouched",
                  _camp_digest(folder) == snapshots[folder.name])


def test_campaign_explicit_prep_edges_and_level_mismatch():
    print("\ncampaign: add_partner / drop_fragment edges from each step's "
          "parent, a declared supplied edge, and level/solvent mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        ethene = _camp_smiles_atoms("C=C")
        water = _camp_smiles_atoms("O")
        nh3 = _camp_smiles_atoms("N")

        # Two explore folders at the same (formula, charge, mult) but different solvents!
        water_exp = _camp_explore_folder(
            root / "exp_water", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        gas_exp = _camp_explore_folder(
            root / "exp_gas", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent=None, ref_energy=-11.4)

        # Disconnected product (ethene + water) -> drop_fragment to ethene alone,
        # then add_partner (ethene + NH3).
        shifted_water = [(el, x + 8.0, y, z) for el, x, y, z in water]
        _route_saddle(water_exp, "s1", eth, ethene + shifted_water,
                      energy=-11.46, height=105.0, barrier=95.0)
        ethene_exp = _camp_explore_folder(
            root / "deeper" / "exp_ethene",
            [("A", ethene, 0, 1,
              "# chemchi draft: exp_water/grids/s1/irc/minB.xtbopt")],
            solvent="water", ref_energy=-7.0,
            parent=(water_exp, ethene + shifted_water, 0, 1))
        _camp_explore_folder(
            root / "deeper" / "exp_bimol",
            [("A", ethene, 0, 1,
              "# chemchi draft: exp_ethene/partners/A/job.xyz"),
             ("B", nh3, 0, 1, "# chemchi new: smiles N")],
            solvent="water", ref_energy=-11.5,
            parent=(ethene_exp, ethene, 0, 1))

        camp = root
        run_json(["--root", str(root), "pot", "init", str(camp)])
        code, st_doc, err = run_json(["--root", str(root), "pot", "status", str(camp)])
        derived = {(e["kind"], e["parent"], e["child"])
                   for e in (st_doc or {}).get("prep_edges", [])}
        check("each step's parent derives its drop_fragment and add_partner edge",
              code == 0 and derived == {
                  ("drop_fragment", "exp_water/grids/s1/irc/minB.xtbopt.xyz",
                   "deeper/exp_ethene"),
                  ("add_partner", "deeper/exp_ethene/partners/A/job.xyz",
                   "deeper/exp_bimol")},
              f"{code} {derived} {err!r}")

        code2, add2, err2 = run_json(
            ["--root", str(root), "pot", "add", str(camp),
             "--edge", "supplied",
             "--from", str(water_exp), "--to", str(gas_exp),
             "--reason", "re-evaluated in gas phase"])
        check("explicit --edge supplied is recorded with note",
              code2 == 0 and len(add2["added_edges"]) == 1
              and add2["added_edges"][0]["kind"] == "supplied"
              and add2["added_edges"][0]["note"] == "re-evaluated in gas phase",
              f"{code2} {add2} {err2!r}")

        code3, st_doc, err3 = run_json(
            ["--root", str(root), "pot", "status", str(camp)])
        code4, st_txt, err4 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("status detects the water vs gas mismatch on C2H6O (0, 1)",
              code3 == 0 and code4 == 0 and len(st_doc["mismatches"]) == 1
              and st_doc["mismatches"][0]["formula"] == "C2H6O"
              and len(st_doc["prep_edges"]) == 3
              and "warning: level/solvent mismatch" in st_txt,
              f"{code3} {st_doc and st_doc.get('mismatches')} {st_txt!r} {err3!r}")


def test_an_endpoint_geometry_with_no_energy_reads_its_reaction_folder():
    print("\ncampaign: a prep-edge endpoint whose geometry comment holds no "
          "energy takes its species' energy from the enclosing Reaction folder")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        exp = _camp_explore_folder(
            root / "exp", [("A", eth, 0, 1, "# chemchi new: smiles CCO")],
            solvent="water", ref_energy=-11.5)
        # The partner's geometry as `new --smiles` writes it: no energy.
        _camp_write_xyz(exp / "partners" / "A" / "job.xyz", eth,
                        comment="CCO")
        other = _camp_explore_folder(
            root / "other", [("A", eth, 0, 1, None)],
            solvent=None, ref_energy=-11.4)
        camp = root
        run_json(["--root", str(root), "pot", "init", str(camp)])
        code, add_doc, err = run_json(
            ["--root", str(root), "pot", "add", str(camp), "--edge", "supplied",
             "--from", str(exp / "partners" / "A" / "job.xyz"),
             "--to", str(other)])
        code2, status, err2 = run_json(
            ["--root", str(root), "pot", "status", str(camp)])
        edges = (status or {}).get("prep_edges") or []
        check("the endpoint's energy is the Reaction folder's start energy",
              code == 0 and code2 == 0 and len(edges) == 1
              and edges[0]["parent_info"]["energy_eh"] == -11.5,
              f"{code} {err!r} {code2} {err2!r} {edges}")


def test_campaign_refuses_missing_moved_or_malformed():
    print("\ncampaign: a step moved out leaves the pot; a moved job, a bad "
          "schema and malformed JSON are named errors")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        camp = root / "camp"
        run_json(["--root", str(root), "pot", "init", str(camp)])
        exp = _camp_explore_folder(
            camp / "exp1", [("A", eth, 0, 1, None)], solvent="water")
        job = _camp_state_job(camp / "prot1", "protonate", eth, [(eth, -11.0)])
        run_json(["--root", str(root), "pot", "add", str(camp), str(job)])
        code0, doc0, err0 = run_json(["--root", str(root), "pot", "status", str(camp)])

        # A step moved out of the pot is no longer one of its steps.
        shutil.move(str(exp), str(root / "exp1_moved"))
        code, doc, err = run_json(["--root", str(root), "pot", "status", str(camp)])
        check("a step moved out of the pot leaves its graph, with no error",
              code0 == 0 and [m["path"] for m in doc0["members"]] == ["exp1", "prot1"]
              and code == 0 and [m["path"] for m in doc["members"]] == ["prot1"],
              f"{code0} {doc0 and doc0['members']} {code} {doc} {err0!r} {err!r}")

        # A registered job moved away is a named error, never a silent skip.
        shutil.move(str(job), str(root / "prot1_moved"))
        code1, out1, err1 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("a moved job exits 2 naming its path",
              code1 == 2 and "prot1: member folder is missing or moved" in (out1 + err1),
              f"{code1} {(out1 + err1)!r}")

        (camp / "pot.json").write_text('{"schema": 99, "name": "bad"}\n')
        code2, out2, err2 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("unknown schema exits 2 naming pot.json",
              code2 == 2 and "schema 99" in (out2 + err2)
              and "pot.json" in (out2 + err2),
              f"{code2} {(out2 + err2)!r}")

        (camp / "pot.json").write_text('{"schema": [unclosed\n')
        code3, out3, err3 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("malformed JSON exits 2 naming pot.json",
              code3 == 2 and "malformed JSON" in (out3 + err3),
              f"{code3} {(out3 + err3)!r}")


def test_steps_are_found_at_any_depth_without_registration():
    print("\npot: every query finds the steps under the pot at any depth, not "
          "a step inside a step, not one in a hidden folder")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        eth_alt = _camp_smiles_atoms("COC")
        pot = root / "pot"
        run_json(["--root", str(root), "pot", "init", str(pot)])
        shallow = _camp_explore_folder(pot / "a", [("A", eth, 0, 1, None)],
                                       ref_energy=-11.5)
        _route_saddle(shallow, "s1", eth, eth_alt, energy=-11.45, height=131.0,
                      barrier=120.0)
        _camp_explore_folder(pot / "b" / "c" / "d",
                                    [("A", eth_alt, 0, 1, None)], ref_energy=-11.48)
        _camp_explore_folder(shallow / "inner", [("A", eth, 0, 1, None)])
        _camp_explore_folder(pot / ".hidden" / "e", [("A", eth, 0, 1, None)])

        code, doc, err = run_json(["--root", str(root), "pot", "status", str(pot)])
        check("pot status finds a and b/c/d, not a/inner nor .hidden/e",
              code == 0 and [m["path"] for m in doc["members"]] == ["a", "b/c/d"],
              f"{code} {doc} {err!r}")
        code_f, front, err_f = run_json(
            ["--root", str(root), "pot", "frontier", str(pot), "--all"])
        species = {row["species_id"] for row in (front or {}).get("frontier", [])}
        code_r, routed, err_r = run_json(
            ["--root", str(root), "pot", "route", str(pot), "--from", "a",
             "--to", "b/c/d"])
        check("pot frontier and pot route read the found steps",
              code_f == 0 and len(species) >= 2
              and code_r == 0 and routed["connected"] is True,
              f"{code_f} {front} {err_f!r} {code_r} {routed} {err_r!r}")
        code_s, _s, err_s = run_chemchi(["--root", str(root), "pot", "species", str(pot)])
        check("pot species without STEP_DIR names the found steps",
              code_s == 2 and "multiple steps" in err_s and "a, b/c/d" in err_s,
              f"{code_s} {err_s!r}")

        shutil.move(str(pot / "b"), str(root / "b"))
        code_m, doc_m, err_m = run_json(["--root", str(root), "pot", "status", str(pot)])
        code_one, one, err_one = run_json(
            ["--root", str(root), "pot", "species", str(pot)])
        code_ex, ex, err_ex = run_json(["--root", str(root), "pot", "species", str(shallow)])
        check("a step moved out leaves the pot, and the one left is its only step",
              code_m == 0 and [m["path"] for m in doc_m["members"]] == ["a"]
              and code_one == 0 and code_ex == 0 and one == ex,
              f"{code_m} {doc_m} {code_one} {err_one!r} {err_ex!r}")


def test_a_parent_link_survives_renaming_inside_the_parent_step():
    print("\npot: a step's parent names its parent step and species, so "
          "renaming the folder the partner came from keeps the link")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        ethene = _camp_smiles_atoms("C=C")
        water = [(el, x + 8.0, y, z) for el, x, y, z in _camp_smiles_atoms("O")]
        pot = root / "pot"
        run_json(["--root", str(root), "pot", "init", str(pot)])
        first = _camp_explore_folder(pot / "first", [("A", eth, 0, 1, None)],
                                     ref_energy=-11.5)
        _route_saddle(first, "s1", eth, ethene + water, energy=-11.46,
                      height=105.0, barrier=95.0)
        _camp_explore_folder(
            pot / "later" / "second",
            [("A", ethene, 0, 1, "# chemchi new: ../../first/grids/s1/irc/endB.xyz")],
            ref_energy=-7.0, parent=(first, ethene + water, 0, 1))

        def edges():
            code, doc, err = run_json(["--root", str(root), "pot", "status", str(pot)])
            assert code == 0, err
            return [(e["kind"], e["child"], e["parent_info"]["species_id"])
                    for e in doc["prep_edges"]]

        before = edges()
        source = first / "grids" / "s1" / "irc" / "endB.xyz"
        source.rename(source.with_name("renamed.xyz"))
        after = edges()
        check("the drop_fragment edge from first to later/second holds after "
              "the source geometry is renamed",
              len(before) == 1 and before[0][:2] == ("drop_fragment", "later/second")
              and after == before, f"{before} {after}")


def test_a_copied_pot_holds_only_its_own_steps():
    print("\npot: a copied pot finds its own steps, and a parent link inside "
          "it points at the copy's own step")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        ethene = _camp_smiles_atoms("C=C")
        old = root / "old"
        run_json(["--root", str(root), "pot", "init", str(old)])
        step3 = _camp_explore_folder(old / "step3", [("A", eth, 0, 1, None)])
        _camp_explore_folder(old / "step4", [("A", ethene, 0, 1, None)],
                             parent=(step3, eth, 0, 1))
        copy = root / "copy"
        shutil.copytree(old, copy)
        shutil.rmtree(old / "step3")
        code, doc, err = run_json(["--root", str(copy), "pot", "status", str(copy)])
        edges = (doc or {}).get("prep_edges") or []
        check("the copy's status lists its own two steps and the edge between "
              "them, nothing outside",
              code == 0 and [m["path"] for m in doc["members"]] == ["step3", "step4"]
              and [(e["kind"], e["child"]) for e in edges] == [("drop_fragment", "step4")]
              and all(".." not in e["parent"] for e in edges),
              f"{code} {doc} {err!r}")


def test_derive_from_crest_deprotonate_preserves_provenance_and_charge():
    print("\nderive: CREST deprotonate/protonate output point shifts charge and writes draft")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        alkoxide = _camp_smiles_atoms("CC[O-]")
        deprot = _camp_state_job(
            root / "deprot1", "deprotonate", eth, [(alkoxide, -11.01)],
            {"charge": 0, "solvent": "water"})
        (deprot / "job.out").write_text(
            "Conformer-Rotamer Ensemble Sampling Tool\n"
            "Command line input:\n"
            " $ crest job.toml\n"
            "CREST terminated normally.\n")
        # CREST writes the energy as the first float on the comment line.
        (deprot / "deprotonated.xyz").write_text(
            f"{len(alkoxide)}\n-11.010000\n"
            + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}"
                        for el, x, y, z in alkoxide) + "\n")

        draft_dir = root / "next_step"
        code, doc, err = run_json(
            ["--root", str(root), "derive", "deprot1", "--point", "1",
             "--keywords", "! XTB Opt", "--draft", str(draft_dir), "--no-focus"])
        inp_text = (draft_dir / "job.inp").read_text() if (draft_dir / "job.inp").is_file() else ""
        check("derive from deprotonate succeeds with inferred charge -1, 8 atoms and provenance",
              code == 0 and doc is not None
              and "* xyzfile -1 1 " in inp_text
              and "# chemchi draft: deprot1 · structure 1" in inp_text
              and (draft_dir / "job.xyz").read_text().splitlines()[0].strip() == "8",
              f"{code} {inp_text!r} {err!r}")


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_campaign_init_add_walk_and_readonly_members",
    "test_campaign_explicit_prep_edges_and_level_mismatch",
    "test_an_endpoint_geometry_with_no_energy_reads_its_reaction_folder",
    "test_campaign_refuses_missing_moved_or_malformed",
    "test_steps_are_found_at_any_depth_without_registration",
    "test_a_parent_link_survives_renaming_inside_the_parent_step",
    "test_a_copied_pot_holds_only_its_own_steps",
    "test_derive_from_crest_deprotonate_preserves_provenance_and_charge",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
