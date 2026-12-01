"""`chemchi pot`'s manifest (`pot.toml`), provenance walk, typed
preparation edges, read-only member contract, and layer mismatch checks.
"""
import hashlib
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
                         ref_energy=-20.0):
    """Build a minimal valid Reaction folder with 1 or 2 partners, optional
    provenance comment lines, plan.json, and reference.json."""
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
    print("\ncampaign: multi-generation provenance walk (explore -> deprotonate -> explore -> tautomerize -> explore)")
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

        # The pot is the tree its steps sit in: a walk registers no ancestor
        # outside it.
        camp = root
        code, init_doc, err = run_json(
            ["--root", str(root), "pot", "init", str(camp), "--name", "multi-gen"])
        check("pot init writes pot.toml with schema 1",
              code == 0 and init_doc is not None and init_doc["schema"] == 1
              and init_doc["name"] == "multi-gen" and (camp / "pot.toml").is_file(),
              f"{code} {init_doc} {err!r}")

        # Duplicate init is refused.
        code_dup, _out_dup, err_dup = run_chemchi(
            ["--root", str(root), "pot", "init", str(camp)])
        check("duplicate campaign init exits 2",
              code_dup == 2 and "already exists" in err_dup,
              f"{code_dup} {err_dup!r}")

        # Adding only gen3 walks provenance and pulls all 5 folders + prep edges!
        code_add, add_doc, err_add = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(gen3)])
        member_paths = [m["path"] for m in (add_doc or {}).get("added_members", [])]
        edge_kinds = [e["kind"] for e in (add_doc or {}).get("added_edges", [])]
        check("provenance walk pulls gen1 -> deprot1 -> gen2 -> taut1 -> gen3",
              code_add == 0 and member_paths == [
                  "gen1", "deprot1", "gen2", "taut1", "gen3"]
              and "deprotonate" in edge_kinds and "tautomerize" in edge_kinds,
              f"{code_add} {member_paths} {edge_kinds} {err_add!r}")

        # Re-adding gen3 is idempotent (0 new members, 0 new edges).
        code_again, again_doc, err_again = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(gen3)])
        check("re-adding an existing lineage is idempotent",
              code_again == 0 and again_doc["added_members"] == []
              and again_doc["added_edges"] == []
              and again_doc["total_members"] == 5,
              f"{code_again} {again_doc} {err_again!r}")

        # campaign status inspects all members and edges cleanly.
        code_st, st_doc, err_st = run_json(
            ["--root", str(root), "pot", "status", str(camp)])
        code_txt, st_txt, err_txt = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("campaign status succeeds in JSON and text with 0 mismatches",
              code_st == 0 and code_txt == 0 and st_doc is not None
              and len(st_doc["members"]) == 5 and len(st_doc["prep_edges"]) == 2
              and st_doc["mismatches"] == []
              and "pot: multi-gen" in st_txt
              and "prep deprotonate" in st_txt and "prep tautomerize" in st_txt,
              f"{code_st} {code_txt} {st_doc} {st_txt!r} {err_st!r} {err_txt!r}")

        # Member folders must be strictly read-only.
        for folder in (gen1, deprot, gen2, taut, gen3):
            check(f"member {folder.name} is strictly untouched",
                  _camp_digest(folder) == snapshots[folder.name])


def test_campaign_explicit_prep_edges_and_level_mismatch():
    print("\ncampaign: add_partner / drop_fragment / supplied prep edges and level/solvent mismatch")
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
        _camp_explore_folder(
            root / "exp_ethene",
            [("A", ethene, 0, 1,
              "# chemchi draft: exp_water/grids/s1/irc/minB.xtbopt")],
            solvent="water", ref_energy=-7.0)
        bimol = _camp_explore_folder(
            root / "exp_bimol",
            [("A", ethene, 0, 1,
              "# chemchi draft: exp_ethene/partners/A/job.xyz"),
             ("B", nh3, 0, 1, "# chemchi new: smiles N")],
            solvent="water", ref_energy=-11.5)

        camp = root
        run_json(["--root", str(root), "pot", "init", str(camp)])
        code, add_doc, err = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(bimol)])
        inferred_kinds = [e["kind"] for e in (add_doc or {}).get("added_edges", [])]
        check("provenance walk infers drop_fragment and add_partner edges",
              code == 0 and "drop_fragment" in inferred_kinds
              and "add_partner" in inferred_kinds,
              f"{code} {add_doc} {err!r}")

        # Add exp_gas with --no-walk and declare an explicit supplied prep edge.
        code2, add2, err2 = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(gas_exp),
             "--no-walk", "--edge", "supplied",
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
        camp = root / "camp"
        run_json(["--root", str(root), "pot", "init", str(camp)])
        code, add_doc, err = run_json(
            ["--root", str(root), "pot", "add", str(camp), str(other),
             "--no-walk", "--edge", "supplied",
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
    print("\ncampaign: named errors for missing/moved members, bad schema, and bad endpoints")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        exp = _camp_explore_folder(
            root / "exp1", [("A", eth, 0, 1, None)], solvent="water")
        camp = root / "camp"
        run_json(["--root", str(root), "pot", "init", str(camp)])
        run_json(["--root", str(root), "pot", "add", str(camp), str(exp)])

        # Move member folder -> status must fail with named error, never silent skip.
        shutil.move(str(exp), str(root / "exp1_moved"))
        code, out, err = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("moved member exits 2 naming the missing member path",
              code == 2 and "../exp1" in (out + err),
              f"{code} {(out + err)!r}")

        # Unknown schema in pot.toml exits 2.
        (camp / "pot.toml").write_text('schema = 99\nname = "bad"\n')
        code2, out2, err2 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("unknown schema exits 2 naming pot.toml",
              code2 == 2 and "schema 99" in (out2 + err2),
              f"{code2} {(out2 + err2)!r}")

        # Malformed TOML exits 2.
        (camp / "pot.toml").write_text("schema = [unclosed\n")
        code3, out3, err3 = run_chemchi(
            ["--root", str(root), "pot", "status", str(camp)])
        check("malformed TOML exits 2 naming pot.toml",
              code3 == 2 and "malformed TOML" in (out3 + err3),
              f"{code3} {(out3 + err3)!r}")


def test_a_copied_pot_registers_only_its_own_steps():
    print("\npot: a copied pot's supplied pool names its own search, never the old pot's")
    import shutil

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        eth = _camp_smiles_atoms("CCO")
        old = root / "old"
        _camp_explore_folder(old / "step3", [("A", eth, 0, 1, None)])
        _camp_write_xyz(old / "step3" / "pools" / "A" / "crest_conformers.xyz", eth)
        step4 = _camp_explore_folder(old / "step4", [("A", eth, 0, 1, None)])
        (step4 / "pools" / "A").mkdir(parents=True)
        searched = (old / "step3" / "pools" / "A").resolve()
        # A record as `pot ts --pool` writes it now, relative to itself, and
        # one written before, holding the absolute path of the search.
        for name, source in (("relative", "../../../step3/pools/A"),
                             ("absolute", str(searched))):
            document = step_doc(step4)
            document["pools"] = {"A": {
                "source": "supplied", "inputs": {"from": source},
                "identity": "0" * 64, "frames": [], "lowest_eh": None,
                "charge": 0, "mult": 1}}
            write_step_doc(step4, document)
            copy = root / name
            shutil.copytree(old, copy)
            run_json(["--root", str(copy), "pot", "init", str(copy)])
            code, doc, err = run_json(
                ["--root", str(copy), "pot", "add", str(copy), str(copy / "step4")])
            code_txt, text, _err = run_chemchi(
                ["--root", str(copy), "pot", "add", str(copy), str(copy / "step4")])
            manifest = (copy / "pot.toml").read_text()
            members = [m["path"] for m in (doc or {}).get("added_members", [])]
            if name == "relative":
                check("a relative record pulls the copy's own step3, nothing outside",
                      code == 0 and members == ["step3", "step4"]
                      and doc["outside"] == [] and ".." not in manifest,
                      f"{code} {doc} {manifest!r} {err!r}")
            else:
                check("an absolute record into the old pot adds nothing outside "
                      "and names the path it left out",
                      code == 0 and members == ["step4"]
                      and doc["outside"] == [str(searched)]
                      and doc["added_edges"] == [] and ".." not in manifest
                      and code_txt == 0
                      and f"not added, outside the pot: {searched}" in text,
                      f"{code} {doc} {manifest!r} {text!r} {err!r}")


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
    "test_a_copied_pot_registers_only_its_own_steps",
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
