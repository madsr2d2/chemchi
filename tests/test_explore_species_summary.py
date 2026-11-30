"""Per-folder compact species and reaction-edges summary (`species.json` and
`chemchi explore FOLDER --species`).
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.fixtures import (
    _bridged_h_atoms,
    _hh_pair_atoms,
    _route_plan,
    _route_saddle,
    _route_table_folder,
    bench_pair_atoms,
    run_chemchi,
    run_json,
)
from support.runner import FAILURES, check, run_script, suite_tmpdir


def _species_tree_digest(folder):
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


def _embed_smiles(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conf = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conf.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _dump_xyz(path, atoms, comment="energy: -10.0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"{len(atoms)}\n{comment}\n"
        + "\n".join(f"{el} {x:.6f} {y:.6f} {z:.6f}" for el, x, y, z in atoms)
        + "\n")


def _dump_reference(folder, energy_eh=-20.0, solvent=None, level="GFN2-xTB",
                    partners=None):
    record = {
        "schema": 1,
        "level": level,
        "solvent": solvent,
        "partners": partners or [
            {"label": "A", "job": "crest/A", "source": "crest",
             "energy_eh": energy_eh / 2.0},
            {"label": "B", "job": "crest/B", "source": "crest",
             "energy_eh": energy_eh / 2.0},
        ],
        "energy_eh": energy_eh,
    }
    (folder / "reference.json").write_text(json.dumps(record, indent=1) + "\n")


def test_canonical_species_id_invariance_and_separation():
    print("\nspecies_id: invariant to atom/fragment order, separates isomers/charge/mult")
    from chemchi.core import explore_species as exspecies
    from chemchi.core.geometry import bonds

    ethanol = _embed_smiles("CCO")
    reversed_ethanol = list(reversed(ethanol))
    ether = _embed_smiles("COC")
    water = _embed_smiles("O")

    sp_eth = exspecies.species_of([a[0] for a in ethanol], bonds(ethanol))
    sp_eth_rev = exspecies.species_of([a[0] for a in reversed_ethanol],
                                      bonds(reversed_ethanol))
    sp_ether = exspecies.species_of([a[0] for a in ether], bonds(ether))

    id_eth = exspecies.species_id(sp_eth, 0, 1)
    id_eth_rev = exspecies.species_id(sp_eth_rev, 0, 1)
    id_ether = exspecies.species_id(sp_ether, 0, 1)
    id_eth_cat = exspecies.species_id(sp_eth, 1, 2)
    id_eth_trip = exspecies.species_id(sp_eth, 0, 3)

    check("reversed atom order produces identical species_id",
          id_eth.startswith("sp_") and len(id_eth) == 19 and id_eth == id_eth_rev,
          f"{id_eth} vs {id_eth_rev}")
    check("constitutional isomers (CCO vs COC) have distinct species_ids",
          id_eth != id_ether, f"{id_eth} == {id_ether}")
    check("different charge or multiplicity produces distinct species_ids",
          len({id_eth, id_eth_cat, id_eth_trip}) == 3,
          f"{id_eth} {id_eth_cat} {id_eth_trip}")

    # Multi-fragment order invariance: (ethanol + water) vs (water + ethanol).
    shifted_water = [(el, x + 10.0, y, z) for el, x, y, z in water]
    pair_ab = ethanol + shifted_water
    pair_ba = shifted_water + ethanol
    sp_ab = exspecies.species_of([a[0] for a in pair_ab], bonds(pair_ab))
    sp_ba = exspecies.species_of([a[0] for a in pair_ba], bonds(pair_ba))
    check("multi-fragment species_id is independent of fragment order",
          exspecies.species_id(sp_ab, 0, 1) == exspecies.species_id(sp_ba, 0, 1),
          f"{exspecies.species_id(sp_ab, 0, 1)} vs {exspecies.species_id(sp_ba, 0, 1)}")

    # Symmetric molecules (ethane, benzene, neopentane) canonicalize fast.
    t0 = time.monotonic()
    for smi in ("CC", "c1ccccc1", "CC(C)(C)C"):
        atoms = _embed_smiles(smi)
        sp_fwd = exspecies.species_of([a[0] for a in atoms], bonds(atoms))
        rev = list(reversed(atoms))
        sp_rev = exspecies.species_of([a[0] for a in rev], bonds(rev))
        check(f"{smi}: canonical ID matches reversed order",
              exspecies.species_id(sp_fwd, 0, 1) == exspecies.species_id(sp_rev, 0, 1))
    check("symmetric molecules canonicalize well under 1 second",
          time.monotonic() - t0 < 1.0, f"{time.monotonic() - t0:.3f}s")


def test_species_summary_builds_minimax_and_filters_artifacts():
    print("\nspecies.json: minimax heights across 2 steps, orientation, and artifact filtering")
    from chemchi.core import explore_network as exnetwork
    from chemchi.core.explore_folder import ReactionFolder

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = bench_pair_atoms
        folder, document = _route_table_folder(root)
        _dump_reference(folder, energy_eh=-20.0, solvent="water")
        plan_doc = _route_plan()
        plan_doc["solvent"] = "water"
        (folder / "plan.json").write_text(json.dumps(plan_doc))

        # First step: start (2.10 A) -> bonded (1.40 A) at two heights (55.5 and 18.0).
        # Put the 18.0 one with reversed IRC ends (pc=start, rc=bonded) to verify orientation.
        _route_saddle(folder, "p1-0-5", pair(2.10), pair(1.40),
                      energy=-19.97886, height=55.5, barrier=30.0)
        rev = _route_saddle(folder, "p1-0-6", pair(1.40), pair(2.10),
                            energy=-19.99314, height=18.0, barrier=22.0)
        # Update energies on p1-0-6 so minB (start) is -20.00 and minF (bonded) is -20.015 (lower!).
        rev["rc_energy_eh"] = -20.015
        rev["pc_energy_eh"] = -20.000
        (folder / "scans" / "p1-0-6" / "saddle.json").write_text(json.dumps(rev, indent=1) + "\n")

        # Second step (later): bonded (1.40 A) -> bridged H at height 32.0 (minimax = max(18.0, 32.0) = 32.0).
        _route_saddle(folder, "p2-0-5", pair(1.40), _bridged_h_atoms(),
                      energy=-19.98781, height=32.0, barrier=25.0)
        # Another 2nd-step route to bridged H at height 9.0: minimax = max(18.0, 9.0) = 18.0!
        _route_saddle(folder, "p2-0-6", pair(1.40), _bridged_h_atoms(),
                      energy=-19.99657, height=9.0, barrier=12.0)

        # Not connected saddle (disconnected from start).
        _route_saddle(folder, "p3-0-5", _hh_pair_atoms(),
                      _hh_pair_atoms(second_pair=True),
                      energy=-19.985, height=40.0, barrier=15.0)

        # Excluded artifacts: unverified, H atom lost, no change.
        _route_saddle(folder, "p4-0-5", pair(2.10), pair(1.40), verified=False)
        lost = list(pair(1.40))
        lost[1] = ("H", 20.0, 20.0, 20.0)
        _route_saddle(folder, "p5-0-5", pair(2.10), lost, energy=-19.98)
        _route_saddle(folder, "p6-0-5", pair(2.10), pair(2.10), energy=-19.98)

        scans_before = _species_tree_digest(folder / "scans")
        ReactionFolder.open(folder, document).write_summary()
        check("write_summary leaves scans/ untouched and writes species.json",
              _species_tree_digest(folder / "scans") == scans_before
              and (folder / "species.json").is_file())

        summary = exnetwork.read_species_summary(folder, strict=True)
        check("schema and layer metadata are recorded",
              summary is not None and summary["schema"] == 1
              and summary["layer"]["solvent"] == "water"
              and summary["layer"]["method"] == "GFN2-xTB"
              and summary["layer"]["charge"] == 0
              and summary["layer"]["mult"] == 1,
              f"{summary and summary['layer']}")

        # Expect 5 chemistry edges: p1-0-5, p1-0-6, p2-0-5, p2-0-6, p3-0-5.
        edge_scans = [e["scan"] for e in summary["edges"]]
        check("unverified, h_atom_lost and no_change saddles are excluded from edges",
              set(edge_scans) == {"p1-0-5", "p1-0-6", "p2-0-5", "p2-0-6", "p3-0-5"},
              f"{edge_scans}")

        start_id = summary["start"]["species_id"]
        e_rev = next(e for e in summary["edges"] if e["scan"] == "p1-0-6")
        check("reversed first-step IRC is oriented with start on rc and carries ts rank 1",
              e_rev["rc_species"] == start_id and e_rev["pc_species"] != start_id
              and e_rev["ts"] == 1 and e_rev["rc_geometry"] == "scans/p1-0-6/irc/minB.xtbopt.xyz"
              and e_rev["pc_geometry"] == "scans/p1-0-6/irc/minF.xtbopt.xyz",
              f"{e_rev}")

        by_id = {row["id"]: row for row in summary["species"]}
        bonded_id = e_rev["pc_species"]
        e_later = next(e for e in summary["edges"] if e["scan"] == "p2-0-6")
        bridged_id = (e_later["pc_species"] if e_later["rc_species"] == bonded_id
                      else e_later["rc_species"])

        check("start species is first, reachable, with min_height_kj 0.0",
              summary["species"][0]["id"] == start_id
              and summary["species"][0]["is_start"] is True
              and summary["species"][0]["min_height_kj"] == 0.0)
        check("bonded product picks lowest energy geometry (-20.015 Eh) and min_height 18.0",
              by_id[bonded_id]["reachable"] is True
              and abs(by_id[bonded_id]["min_height_kj"] - 18.0) < 1e-6
              and abs(by_id[bonded_id]["energy_eh"] - (-20.015)) < 1e-6
              and by_id[bonded_id]["geometry"] == "scans/p1-0-6/irc/minF.xtbopt.xyz",
              f"{by_id[bonded_id]}")
        check("2-step bridged intermediate gets minimax height max(18.0, 9.0) = 18.0",
              by_id[bridged_id]["reachable"] is True
              and abs(by_id[bridged_id]["min_height_kj"] - 18.0) < 1e-6,
              f"{by_id[bridged_id]}")

        e_unreach = next(e for e in summary["edges"] if e["scan"] == "p3-0-5")
        unreach_row = by_id[e_unreach["rc_species"]]
        check("not-connected species has reachable=False, min_height_kj=None, min_barrier_kj=15.0",
              unreach_row["reachable"] is False
              and unreach_row["min_height_kj"] is None
              and abs(unreach_row["min_barrier_kj"] - 15.0) < 1e-6,
              f"{unreach_row}")


def test_species_summary_handles_unimolecular_multifragment_and_perception_failure():
    print("\nspecies.json: unimolecular multi-fragment product and graceful RDKit failure")
    from chemchi.core import explore_network as exnetwork
    from chemchi.core.geometry import bonds

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "uni"
        (folder / "partners" / "A").mkdir(parents=True)

        # Ethanol (unimolecular) -> ethene + water (disconnected 2-fragment product)
        # plus a pentavalent carbon geometry where RDKit bond-order perception fails.
        eth = _embed_smiles("CCO")
        _dump_xyz(folder / "partners" / "A" / "job.xyz", eth)
        (folder / "partners" / "A" / "job.inp").write_text(
            "! XTB Opt\n* xyzfile 0 1 job.xyz\n")
        eth_bonds = [list(pair) for pair in bonds(eth)]
        doc = {
            "schema": 5,
            "partners": [{
                "label": "A", "job": "partners/A",
                "elements": [a[0] for a in eth], "bonds": eth_bonds,
            }],
            "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
            "region": None,
            "source": {"kind": "enumerated"},
            "solvent": None,
            "ceiling": 150.0,
            "starts": 1,
            "candidates": [{"rank": 1, "changes": [], "products": []}],
        }
        (folder / "candidates.json").write_text(json.dumps(doc, indent=1) + "\n")
        _dump_reference(folder, energy_eh=-20.5, solvent=None,
                        partners=[{"label": "A", "job": "conf", "source": "conf",
                                   "energy_eh": -20.5}])

        # Disconnected product: C2H4 + H2O (same atoms as C2H6O).
        ethene = _embed_smiles("C=C")
        water = [(el, x + 8.0, y, z) for el, x, y, z in _embed_smiles("O")]
        prod = ethene + water
        _route_saddle(folder, "s1", eth, prod, energy=-11.46, height=105.0, barrier=95.0)

        # Unperceivable geometry: force 5 bonds on C0 (same formula C2H6O).
        weird = [
            ("C", 0.0, 0.0, 0.0), ("C", 1.4, 0.0, 0.0), ("O", -1.3, 0.0, 0.0),
            ("H", 0.0, 1.0, 0.0), ("H", 0.0, -1.0, 0.0), ("H", 0.0, 0.0, 1.0),
            ("H", 0.0, 0.0, -1.0), ("H", 1.9, 0.8, 0.0), ("H", 1.9, -0.8, 0.0),
        ]
        _route_saddle(folder, "s2", eth, weird, energy=-11.44, height=140.0, barrier=130.0)

        summary = exnetwork.build_species_summary(folder, doc)
        check("start species perceives ethanol SMILES and fixed-H InChIKey",
              summary["species"][0]["smiles"] == "CCO"
              and summary["species"][0]["inchikey_fixed_h"] is not None
              and summary["species"][0]["geometry"] == "partners/A/job.xyz",
              f"{summary['species'][0]}")

        prod_row = next(row for row in summary["species"]
                        if len(row["fragments"]) == 2)
        frag_formulas = sorted(f["formula"] for f in prod_row["fragments"])
        frag_smiles = sorted(f["smiles"] for f in prod_row["fragments"] if f["smiles"])
        check("disconnected product reports both fragments with formulas and SMILES",
              frag_formulas == ["C2H4", "H2O"] and frag_smiles == ["C=C", "O"]
              and prod_row["reachable"] is True,
              f"{prod_row}")

        weird_row = next(row for row in summary["species"]
                         if row["smiles"] is None and not row["is_start"])
        check("unperceivable geometry keeps connectivity ID and formula with null RDKit fields",
              weird_row["id"].startswith("sp_") and weird_row["formula"] == "C2H6O"
              and weird_row["inchikey_fixed_h"] is None
              and weird_row["stereocentres"] is None
              and weird_row["reachable"] is True,
              f"{weird_row}")


def test_a_partner_with_no_geometry_file_reads_by_connectivity():
    print("\npot species: a partner folder with no .xyz (an ORCA input with "
          "inline coordinates) gives the start its formula and no SMILES")
    from chemchi.core.geometry import bonds

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "inline"
        (folder / "partners" / "A").mkdir(parents=True)
        eth = _embed_smiles("CCO")
        (folder / "partners" / "A" / "job.inp").write_text(
            "! XTB Opt\n* xyz 0 1\n"
            + "".join(f"{el} {x:.6f} {y:.6f} {z:.6f}\n" for el, x, y, z in eth)
            + "*\n")
        doc = {
            "schema": 5,
            "partners": [{
                "label": "A", "job": "partners/A",
                "elements": [a[0] for a in eth],
                "bonds": [list(pair) for pair in bonds(eth)],
            }],
            "bounds": {"max_form": 2, "max_break": 2, "max_changes": 3},
            "region": None,
            "source": {"kind": "enumerated"},
            "solvent": None,
            "ceiling": 150.0,
            "starts": 1,
            "candidates": [{"rank": 1, "changes": [], "products": []}],
        }
        (folder / "candidates.json").write_text(json.dumps(doc, indent=1) + "\n")
        _dump_reference(folder, energy_eh=-20.5, solvent=None,
                        partners=[{"label": "A", "job": "conf", "source": "conf",
                                   "energy_eh": -20.5}])
        code, summary, err = run_json(["--root", str(root), "--no-cache",
                                       "pot", "species", str(folder)])
        start = ((summary or {}).get("species") or [{}])[0]
        check("the start row carries its formula by connectivity and no SMILES",
              code == 0 and start.get("is_start") is True
              and start.get("formula") == "C2H6O"
              and start.get("smiles") is None
              and start.get("inchikey_fixed_h") is None
              and start.get("geometry") is None,
              f"{code} {err!r} {start}")


def test_explore_species_cli_is_readonly_and_strict():
    print("\nexplore --species: read-only text & JSON, uses cache when fresh, refuses corrupt file")
    from chemchi.core.explore_folder import ReactionFolder

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = bench_pair_atoms
        folder, document = _route_table_folder(root)
        _dump_reference(folder, energy_eh=-20.0, solvent="water")
        plan_doc = _route_plan()
        plan_doc["solvent"] = "water"
        (folder / "plan.json").write_text(json.dumps(plan_doc))
        _route_saddle(folder, "p1-0-5", pair(2.10), pair(1.40),
                      energy=-19.985, height=40.0, barrier=25.0)

        # Before species.json exists, --species computes in memory without writing!
        before = _species_tree_digest(folder)
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "pot", "species", str(folder)])
        code2, text, err2 = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                         "--no-cache", "pot", "species", str(folder)])
        check("--species works before species.json exists and writes nothing to disk",
              code == 0 and code2 == 0 and doc is not None
              and doc["tier"] == "species" and doc["schema"] == 1
              and len(doc["species"]) == 2 and len(doc["edges"]) == 1
              and _species_tree_digest(folder) == before,
              f"{code} {code2} {err!r} {err2!r}")
        check("text output shows layer, start, and reachable product barrier",
              "species: 2 (2 reachable)" in text and "GFN2-xTB / water" in text
              and "+40.0 kJ/mol" in text and "start" in text,
              f"{text!r}")

        # After write_summary, species.json is on disk and fresh.
        ReactionFolder.open(folder, document).write_summary()
        code3, doc3, err3 = run_json(["--root", str(root), "--liveness", "mtime",
                                      "--no-cache", "pot", "species", str(folder)])
        check("--species --json matches species.json when fresh",
              code3 == 0 and doc3 is not None
              and doc3["species"][1]["id"] == doc["species"][1]["id"]
              and doc3["edges"][0]["ts"] == 1,
              f"{code3} {doc3} {err3!r}")

        # Corrupt species.json is refused cleanly with exit 2.
        (folder / "species.json").write_text("{not json")
        code4, out4, err4 = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                         "--no-cache", "pot", "species", str(folder)])
        check("corrupt species.json exits 2 naming species.json",
              code4 == 2 and "species.json" in (out4 + err4),
              f"{code4} {(out4 + err4)!r}")


BLACK_BOX_TESTS = []
SLOW_TESTS = []
TESTS = [
    "test_canonical_species_id_invariance_and_separation",
    "test_species_summary_builds_minimax_and_filters_artifacts",
    "test_species_summary_handles_unimolecular_multifragment_and_perception_failure",
    "test_explore_species_cli_is_readonly_and_strict",
    "test_a_partner_with_no_geometry_file_reads_by_connectivity",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
