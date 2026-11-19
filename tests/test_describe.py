"""`chemchi describe`: one structure's constitution, perception and charge.

Every test builds its own synthetic job or `.xyz` file and drives the
command; expected values are hand-written from the spec or from the synthetic
molecule's own construction, never read back from the command.
"""
import math
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    ACETATE_XYZ,
    _water_job,
    acetate_toml,
    bench_job,
    bench_scan,
    irc_tree,
    multilayer_job,
    new_smiles_job,
    run_chemchi,
    run_json,
    _fake_xtb_on_path,
    describe_cli,
)

# The top-level key set `describe` prints in every case, this ticket's shape.
KEYS = {
    "schema", "target", "point", "atom_count", "charge", "mult",
    "charge_source", "mult_source", "headline", "formula", "fragments", "rings",
    "atoms", "bonds", "bond_orders", "smiles", "smiles_explicit_h", "inchikey",
    "inchikey_fixed_h", "stereocentres", "primitives", "groups", "your_patterns",
    "catalogue", "flexibility", "sites", "role_atoms", "no_role", "site_counts",
    "fukui", "pairs", "three_membered", "ensemble", "perception", "reference",
    "mapping", "diff", "verdict", "why", "warnings",
}


def _smiles_atoms(smiles):
    """A synthetic geometry from a SMILES: RDKit in the test, never the
    package, and every hydrogen explicit so the formula is hand-countable."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    conformer = mol.GetConformer()
    return [(atom.GetSymbol(),) + tuple(conformer.GetAtomPosition(atom.GetIdx()))
            for atom in mol.GetAtoms()]


def _write_xyz(path, atoms):
    path.write_text(str(len(atoms)) + "\n\n"
                    + "\n".join(f"{element} {x!r} {y!r} {z!r}"
                                for element, x, y, z in atoms) + "\n")
    return path


CREST_ENSEMBLES = {"protonate": "protonated.xyz",
                   "deprotonate": "deprotonated.xyz",
                   "tautomerize": "tautomers.xyz",
                   "conformers": "crest_conformers.xyz"}


def _crest_product(root, name, runtype, charge, input_atoms, output_atoms,  # noqa: PLR0913
                   order=None):
    """A finished CREST screen: its TOML input and geometry, a log, the
    runtype's ensemble file and (optionally) `original.atomorder`."""
    from support.fixtures import ACETATE_XYZ  # noqa: F401  (the suite's import)

    from support.fixtures import acetate_toml

    folder = root / name
    folder.mkdir(parents=True)
    _write_xyz(folder / "job.xyz", input_atoms)
    (folder / "job.toml").write_text(
        acetate_toml(runtype=runtype, charge=charge, geometry="job.xyz"))
    (folder / "job.out").write_text(
        "Conformer-Rotamer Ensemble Sampling Tool\n"
        "Command line input:\n"
        " $ crest job.toml\n"
        "CREST terminated normally.\n")
    frame = (str(len(output_atoms)) + "\n-10.0\n"
             + "\n".join(f"{element} {x!r} {y!r} {z!r}"
                          for element, x, y, z in output_atoms) + "\n")
    (folder / CREST_ENSEMBLES[runtype]).write_text(frame * 2)
    if order is not None:
        (folder / "original.atomorder").write_text(
            "  <atom was at>  <atom is now>\n"
            + "".join(f"{was} {now}\n" for was, now in order))
    return folder


def _crest_ensemble(root, name, runtype, charge, input_smiles, frames,  # noqa: PLR0913
                    order=None):
    """A finished CREST screen whose ensemble file holds `frames`, one
    (SMILES, energy) pair per point, on an input geometry from `input_smiles`."""
    folder = root / name
    folder.mkdir(parents=True)
    _write_xyz(folder / "job.xyz", _smiles_atoms(input_smiles))
    (folder / "job.toml").write_text(
        acetate_toml(runtype=runtype, charge=charge, geometry="job.xyz"))
    (folder / "job.out").write_text(
        "Conformer-Rotamer Ensemble Sampling Tool\n"
        "Command line input:\n"
        " $ crest job.toml\n"
        "CREST terminated normally.\n")
    blocks = []
    for smiles, energy in frames:
        atoms = _smiles_atoms(smiles)
        blocks.append(str(len(atoms)) + "\n" + f"{energy:.6f}\n"
                      + "\n".join(f"{element} {x!r} {y!r} {z!r}"
                                   for element, x, y, z in atoms) + "\n")
    (folder / CREST_ENSEMBLES[runtype]).write_text("".join(blocks))
    if order is not None:
        (folder / "original.atomorder").write_text(
            "  <atom was at>  <atom is now>\n"
            + "".join(f"{was} {now}\n" for was, now in order))
    return folder


def _describe(root, *argv):
    return run_json([*describe_cli(root), "describe", *argv])


def _text(root, *argv):
    return run_chemchi([*describe_cli(root), "describe", *argv])


def _first_line(out):
    return out.splitlines()[0] if out.splitlines() else ""


def test_describe_is_registered_with_help_arguments_and_a_matrix_row():
    print("\ndescribe: registered, takes a JOB, refuses a remote root, documented")
    from chemchi.cli import build_parser, subcommands
    from chemchi.cli.commands import COMMANDS
    from pathlib import Path

    names = [command.name for command in COMMANDS]
    check("describe is in COMMANDS after connectivity",
          names.index("describe") > names.index("connectivity"),
          f"{names[max(0, names.index('describe') - 1):names.index('describe') + 2]}")
    command = next(item for item in COMMANDS if item.name == "describe")
    check("describe takes a JOB and is refused on a remote root",
          command.takes_job and command.remote_refused, f"{command}")
    check("describe is the one command that declares a structure-file JOB",
          command.takes_structure
          and [item.name for item in COMMANDS if item.takes_structure] == ["describe"],
          f"{[item.name for item in COMMANDS if item.takes_structure]}")
    parser = subcommands(build_parser())["describe"]
    options = {action.dest for action in parser._actions}
    check("the parser has --point, --step, --charge, --mult and --max-lines",
          {"point", "step", "charge", "mult", "max_lines"} <= options,
          f"{sorted(options)}")
    root = Path(__file__).resolve().parents[1]
    manual = (root / "docs" / "commands.md").read_text()
    check("the manual pastes the describe --help block",
          "### `chemchi describe`" in manual and "--charge N" in manual
          and "--mult M" in manual, "the describe block is missing")
    check("compare_trees has describe in its matrix and read commands",
          "describe" in compare_matrix()[0] and "describe" in compare_matrix()[1],
          f"{compare_matrix()[0].get('describe')}")
    code, out, err = run_chemchi(["sites", "nothing"])
    check("chemchi sites is an unknown command, with no alias",
          code == 2 and "error:" in err, f"{code} {(out + err)!r}")


def compare_matrix():
    """The matrix entry and read command list, read through the tool's own
    module so a command missing from either fails here."""
    from compare_trees import MATRIX, READ_COMMANDS

    return MATRIX, READ_COMMANDS


def test_describe_headline_holds_formula_charge_fragments_and_rings():
    print("\ndescribe: the first line holds the Hill formula, charge, fragments and rings")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ester = _smiles_atoms("CC(=O)OCC")
        water = [(element, x + 12.0, y, z) for element, x, y, z in _smiles_atoms("O")]
        atoms = ester + water
        bench_job(root, "mix", "! B97-3c Opt", atoms, charge=0, mult=1)
        code, doc, err = _describe(root, "mix")
        check("the job's document is printed", code == 0 and doc is not None,
              f"{code} {err!r}")
        if doc is None:
            return
        check("the headline is C4H10O3, charge 0, 2 fragments, no ring, with "
              "its role counts",
              {name: doc["headline"][name] for name in
               ("formula", "charge", "fragments", "rings", "ring_sizes")}
              == {"formula": "C4H10O3", "charge": 0, "fragments": 2,
                  "rings": 0, "ring_sizes": []}
              and set(doc["headline"]["sites"]) == {
                  "strong nucleophile", "weak nucleophile", "electrophile",
                  "H donor", "H acceptor", "radical"}
              and isinstance(doc["headline"]["no_role"], int),
              f"{doc['headline']}")
        check("the first text line holds the same facts",
              _first_line(_text(root, "mix")[1]).startswith(
                  "C4H10O3  charge 0 (job input)  fragments 2  rings 0"),
              f"{_first_line(_text(root, 'mix')[1])!r}")
        code, doc, err = _describe(root, "mix", "--json")
        fragments = doc["fragments"] if doc else None
        check("the fragments carry their Hill formulas and atoms",
              fragments == [
                  {"formula": "C4H8O2", "atoms": list(range(14))},
                  {"formula": "H2O", "atoms": [14, 15, 16]}],
              f"{fragments}")


def test_describe_lists_rings_with_size_and_atoms():
    print("\ndescribe: a cyclohexanol has one six-membered ring of its six carbons")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "OC1CCCCC1", "cyclohexanol")
        check("the SMILES job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "cyclohexanol")
        check("one ring, six atoms, the six carbons in the written order",
              code == 0 and doc is not None
              and doc["rings"] == [[1, 2, 3, 4, 5, 6]]
              and doc["headline"]["rings"] == 1
              and doc["headline"]["ring_sizes"] == [6],
              f"{code} {(doc or {}).get('rings')} {err!r}")


def test_describe_smiles_forms_and_both_inchikeys():
    print("\ndescribe: canonical and H-explicit SMILES, and the standard and fixed-H keys")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        original = _smiles_atoms("OCCO")
        moved = list(original)
        # The H on O0 is atom 4 in this SMILES's explicit order; put it on O3,
        # 0.97 A from O3 along the direction away from C2.
        oxygen = moved[3][1:]
        carbon = moved[2][1:]
        direction = [oxygen[i] - carbon[i] for i in range(3)]
        length = math.sqrt(sum(value * value for value in direction))
        moved[4] = (moved[4][0],) + tuple(
            oxygen[i] + 0.97 * direction[i] / length for i in range(3))
        _write_xyz(root / "diol.xyz", original)
        _write_xyz(root / "moved.xyz", moved)
        code_a, first, err_a = _describe(root, str(root / "diol.xyz"), "--charge", "0")
        code_b, second, err_b = _describe(root, str(root / "moved.xyz"), "--charge", "0")
        check("both diol tautomers are read", code_a == 0 and code_b == 0,
              f"{code_a} {code_b} {err_a!r} {err_b!r}")
        if first is None or second is None:
            return
        check("the formula stays C2H6O2 while the H-explicit SMILES changes",
              first["formula"] == second["formula"] == "C2H6O2"
              and first["smiles_explicit_h"] != second["smiles_explicit_h"]
              and "[H]" in first["smiles_explicit_h"],
              f"{first['formula']} {second['formula']} "
              f"{first['smiles_explicit_h']} {second['smiles_explicit_h']}")
        check("the canonical SMILES holds no explicit hydrogen atom",
              "[H]" not in first["smiles"], f"{first['smiles']}")

        code, out, err = new_smiles_job(root, "CCO", "eth")
        code, ethanol, err = _describe(root, "eth")
        check("ethanol's standard InChIKey is the independent one",
              code == 0 and ethanol is not None
              and ethanol["inchikey"] == "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
              f"{code} {(ethanol or {}).get('inchikey')} {err!r}")

        _write_xyz(root / "amide.xyz", _smiles_atoms("CC(=O)N"))
        _write_xyz(root / "imidic.xyz", _smiles_atoms("CC(O)=N"))
        code_a, amide, err_a = _describe(root, str(root / "amide.xyz"), "--charge", "0")
        code_b, imidic, err_b = _describe(root, str(root / "imidic.xyz"), "--charge", "0")
        check("acetamide and acetimidic acid share a standard key but differ at fixed H",
              code_a == 0 and code_b == 0 and amide is not None and imidic is not None
              and amide["inchikey"] == imidic["inchikey"]
              and amide["inchikey_fixed_h"] != imidic["inchikey_fixed_h"],
              f"{code_a} {code_b} {err_a!r} {err_b!r} "
              f"{(amide or {}).get('inchikey')} {(imidic or {}).get('inchikey')}")


def test_describe_reports_cip_stereocentres_and_no_confident_flat_centre():
    print("\ndescribe: CIP R and S, mirrored, and a near-planar centre with no label")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "CC[C@@H](C)O", "one")
        check("the R job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "one")
        check("one centre at atom 2 labelled R",
              code == 0 and doc is not None
              and [(centre["atom"], centre["cip"])
                   for centre in doc["stereocentres"]] == [(2, "R")],
              f"{code} {(doc or {}).get('stereocentres')} {err!r}")
        code, out, err = new_smiles_job(root, "CC[C@H](C)O", "other")
        code, doc, err = _describe(root, "other")
        check("the mirror image reports S at the same atom",
              code == 0 and doc is not None
              and [(centre["atom"], centre["cip"])
                   for centre in doc["stereocentres"]] == [(2, "S")],
              f"{code} {(doc or {}).get('stereocentres')} {err!r}")

        # CHBrClF: four distinct substituents. At z = 0.2 A out of the plane
        # the centre is tetrahedral (RDKit says S); at 0.1 A the measured
        # distance to the substituents' plane is 0.09 A, under the 0.10 A
        # threshold, so no label is confident.
        def bromo(z):
            distances = (("H", 1.09), ("F", 1.35), ("Cl", 1.77), ("Br", 1.94))
            angles = (0.0, 90.0, 180.0, 275.0)
            atoms = [("C", 0.0, 0.0, 0.0)]
            for number, ((element, length), angle) in enumerate(
                    zip(distances, angles), 1):
                radians = math.radians(angle)
                atoms.append((element, length * math.cos(radians),
                              length * math.sin(radians),
                              z * (1 if number % 2 else -1)))
            return atoms

        _write_xyz(root / "flat.xyz", bromo(0.1))
        _write_xyz(root / "tetra.xyz", bromo(0.2))
        code, flat, err = _describe(root, str(root / "flat.xyz"), "--charge", "0")
        code2, tetra, err2 = _describe(root, str(root / "tetra.xyz"), "--charge", "0")
        check("the tetrahedral CHBrClF is labelled S",
              code2 == 0 and tetra is not None
              and [(centre["atom"], centre["cip"])
                   for centre in tetra["stereocentres"]] == [(0, "S")],
              f"{code2} {(tetra or {}).get('stereocentres')} {err2!r}")
        check("the flattened centre has no label and a warning names atom 0",
              code == 0 and flat is not None
              and [(centre["atom"], centre["cip"])
                   for centre in flat["stereocentres"]] == [(0, None)]
              and any("atom 0" in warning and "near-planar" in warning
                      for warning in flat["warnings"]),
              f"{code} {(flat or {}).get('stereocentres')} "
              f"{(flat or {}).get('warnings')} {err!r}")


def test_describe_prints_every_objective_primitive():
    print("\ndescribe: bond and atom primitives, with an aromatic bond never a C=C")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = {
            "mix": ("CC(=O)OOC(=O)C=C", {
                "C=O": (2, [[1, 2], [5, 6]]), "C-O": (2, [[1, 3], [4, 5]]),
                "O-O": (1, [[3, 4]]), "C=C": (1, [[7, 8]])}),
            "amino": ("CNO", {"C-N": (1, [[0, 1]]), "N-O": (1, [[1, 2]])}),
            "sulfone": ("CS(=O)(=O)C", {"S=O": (2, [[1, 2], [1, 3]])}),
            "phos": ("CP(=O)(O)O", {"P=O": (1, [[1, 2]])}),
        }
        for name, (smiles, _expected) in cases.items():
            code, out, err = new_smiles_job(root, smiles, name)
            check(f"the {name} job is written", code == 0, f"{code} {(out + err)!r}")
        for name, (smiles, expected) in cases.items():
            code, doc, err = _describe(root, name)
            if doc is None:
                check(f"{name}'s document is printed", False, f"{code} {err!r}")
                continue
            for primitive, (count, bonds) in expected.items():
                check(f"{smiles}: {primitive} is {count} with the hand-written bonds",
                      doc["primitives"][primitive] == {"count": count, "bonds": bonds},
                      f"{doc['primitives'][primitive]}")
        code, out, err = new_smiles_job(root, "c1ccccc1", "benzene")
        _, benzene, err = _describe(root, "benzene")
        check("benzene has six aromatic atoms and no C=C or C-O",
              benzene is not None and benzene["primitives"]["aromatic"]
              == {"count": 6, "atoms": [0, 1, 2, 3, 4, 5]}
              and benzene["primitives"]["C=C"] == {"count": 0, "bonds": []}
              and benzene["primitives"]["C-O"] == {"count": 0, "bonds": []},
              f"{(benzene or {}).get('primitives')} {err!r}")
        code, out, err = new_smiles_job(root, "[NH4+]", "ammonium")
        _, ammonium, err = _describe(root, "ammonium")
        check("the ammonium N is the one formal charge",
              ammonium is not None and ammonium["primitives"]["formal_charges"]
              == {"count": 1, "atoms": [[0, 1]]},
              f"{(ammonium or {}).get('primitives')} {err!r}")
        code, out, err = new_smiles_job(root, "[CH3]", "methyl")
        _, methyl, err = _describe(root, "methyl")
        check("the methyl C is the one radical",
              methyl is not None and methyl["primitives"]["radicals"]
              == {"count": 1, "atoms": [0]},
              f"{(methyl or {}).get('primitives')} {err!r}")


def test_describe_prints_the_perception_route_and_rdkit_version():
    print("\ndescribe: bond orders from SMILES, else from the geometry, with RDKit's version")
    import tempfile
    from pathlib import Path
    from rdkit import rdBase

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "CCO", "from_smiles")
        check("the SMILES job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "from_smiles")
        check("a matching provenance SMILES gives bond orders from SMILES",
              code == 0 and doc is not None
              and doc["perception"] == {"route": "smiles", "bond_orders": "from SMILES",
                                        "rdkit_version": rdBase.rdkitVersion},
              f"{code} {(doc or {}).get('perception')} {err!r}")
        lines = (root / "from_smiles" / "job.xyz").read_text().splitlines()
        rows = [line.split() for line in lines[2:]]
        # Stretch the C-H bond at atom 3 past the C-H limit, so the SMILES
        # connectivity no longer matches the geometry; the fragments still
        # perceive a valid bond ordering.
        carbon, hydrogen = [float(value) for value in rows[0][1:]], \
            [float(value) for value in rows[3][1:]]
        direction = [hydrogen[i] - carbon[i] for i in range(3)]
        length = math.sqrt(sum(value * value for value in direction))
        rows[3] = [rows[3][0]] + [repr(carbon[i] + 1.35 * direction[i] / length)
                                  for i in range(3)]
        (root / "from_smiles" / "job.xyz").write_text(
            "\n".join(lines[:2] + [" ".join(row) for row in rows]) + "\n")
        code, doc, err = _describe(root, "from_smiles")
        check("a stretched geometry falls back to perceived bond orders with a warning",
              code == 0 and doc is not None
              and doc["perception"]["route"] == "geometry"
              and doc["perception"]["bond_orders"] == "perceived from geometry"
              and any("does not match" in warning for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('perception')} "
              f"{(doc or {}).get('warnings')} {err!r}")
        _write_xyz(root / "bare.xyz", _smiles_atoms("CCO"))
        code, doc, err = _describe(root, str(root / "bare.xyz"), "--charge", "0")
        check("a bare .xyz is perceived from the geometry",
              code == 0 and doc is not None
              and doc["perception"]["route"] == "geometry"
              and doc["perception"]["bond_orders"] == "perceived from geometry",
              f"{code} {(doc or {}).get('perception')} {err!r}")


def test_describe_uses_the_one_bond_rule():
    print("\ndescribe: the bonds are core.geometry.bonds, and changes sees the same diff")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        code, doc, err = _describe(root, "water")
        code2, connectivity, err2 = run_json([*describe_cli(root), "connectivity",
                                              "water", "--list"])
        check("describe's bond list is connectivity's current bond list",
              code == 0 and code2 == 0 and doc is not None and connectivity is not None
              and doc["bonds"] == [entry["atoms"] for entry in connectivity["current"]],
              f"{code} {code2} {(doc or {}).get('bonds')} "
              f"{[(entry['atoms']) for entry in (connectivity or {}).get('current', [])]} "
              f"{err!r} {err2!r}")
        from chemchi.core.geometry import bonds, read_xyz

        _write_xyz(root / "rule.xyz", _smiles_atoms("CCO"))
        _, rule, err = _describe(root, str(root / "rule.xyz"), "--charge", "0")
        check("the bond list is the package's one bond rule",
              rule is not None
              and rule["bonds"] == [list(pair) for pair in
                                    bonds(read_xyz(root / "rule.xyz"))],
              f"{(rule or {}).get('bonds')} {err!r}")

        # One H moved from a carbon to the oxygen changes exactly two bonds.
        atoms = _smiles_atoms("CCO")
        moved = list(atoms)
        # H7 is on C1; place it 0.97 A from O2 along O2-C1, so it moves from
        # the carbon to the oxygen.
        carbon, oxygen = atoms[1][1:], atoms[2][1:]
        direction = [oxygen[i] - carbon[i] for i in range(3)]
        length = math.sqrt(sum(value * value for value in direction))
        moved[7] = (moved[7][0],) + tuple(
            oxygen[i] + 0.97 * direction[i] / length for i in range(3))
        _write_xyz(root / "a.xyz", atoms)
        _write_xyz(root / "b.xyz", moved)
        _, a, err_a = _describe(root, str(root / "a.xyz"), "--charge", "0")
        _, b, err_b = _describe(root, str(root / "b.xyz"), "--charge", "0")
        code_c, changed, err_c = run_json([*describe_cli(root), "changes",
                                           str(root / "a.xyz"), str(root / "b.xyz")])
        if None in (a, b, changed):
            check("the pair is read", False, f"{err_a!r} {err_b!r} {err_c!r}")
            return
        before = {tuple(pair) for pair in a["bonds"]}
        after = {tuple(pair) for pair in b["bonds"]}
        formed = {tuple(pair) for pair in changed["formed"]}
        broken = {tuple(pair) for pair in changed["broken"]}
        check("changes reports exactly the bonds describe's two lists differ by",
              formed == after - before and broken == before - after,
              f"formed {formed} broken {broken} "
              f"describe {after - before} {before - after}")

        import subprocess
        from pathlib import Path as _Path

        source = _Path(__file__).resolve().parents[1] / "src" / "chemchi"
        found = subprocess.run(["grep", "-rn", "DetermineBonds(", str(source)],
                               capture_output=True, text=True).stdout.splitlines()
        files = {line.split(":", 1)[0] for line in found}
        bare = {name.rsplit("/", 1)[-1] for name in files}
        check("the only DetermineBonds call is the build command's and sites's",
              bare <= {"core.py", "sites.py"},
              f"{files}")


def test_describe_warns_of_a_pair_near_the_bond_cutoff():
    print("\ndescribe: 0.97x and 1.03x the C-O limit are borderline; 0.90x is not")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The limit the test computes for itself, from the Cordero radii.
        limit = 1.2 * (0.76 + 0.66)
        for factor in (0.90, 0.97, 1.03):
            _write_xyz(root / f"co{factor}.xyz",
                 [("C", 0.0, 0.0, 0.0), ("O", limit * factor, 0.0, 0.0)])
            code, doc, err = _describe(root, str(root / f"co{factor}.xyz"),
                                       "--charge", "0")
            warnings = (doc or {}).get("warnings", [])
            borderline = [warning for warning in warnings
                          if "borderline" in warning and "0 C" in warning
                          and "1 O" in warning]
            if factor == 0.90:
                check("0.90x the limit draws no borderline warning",
                      code == 0 and doc is not None and not borderline,
                      f"{code} {warnings} {err!r}")
            else:
                check(f"{factor}x the limit draws a warning naming both atoms",
                      code == 0 and doc is not None and len(borderline) == 1
                      and f"{factor:.2f}" in borderline[0],
                      f"{code} {warnings} {err!r}")


def test_describe_keeps_connectivity_facts_when_bond_orders_fail():
    print("\ndescribe: a failed perception still gives formula, fragments, rings and bonds")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A carbon with five bonds is no valid valence.
        atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
                 ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09)]
        _write_xyz(root / "ch5.xyz", atoms)
        code, doc, err = _describe(root, str(root / "ch5.xyz"), "--charge", "1")
        check("the report still exits 0", code == 0 and doc is not None,
              f"{code} {err!r}")
        if doc is None:
            return
        check("formula, fragments, rings and bonds are present",
              doc["formula"] == "CH5" and doc["fragments"] == [
                  {"formula": "CH5", "atoms": [0, 1, 2, 3, 4, 5]}]
              and doc["rings"] == [] and len(doc["bonds"]) == 5,
              f"{doc['formula']} {doc['fragments']} {doc['rings']} {doc['bonds']}")
        check("every field that needs bond orders is null with a why",
              all(doc[name] is None for name in (
                  "smiles", "smiles_explicit_h", "inchikey", "inchikey_fixed_h",
                  "stereocentres", "primitives"))
              and set(doc["why"]) == {"smiles", "smiles_explicit_h", "inchikey",
                                      "inchikey_fixed_h", "stereocentres", "primitives",
                                      "bond_orders", "groups", "sites", "role_atoms",
                                      "no_role", "flexibility", "fukui"},
              f"{ {name: doc[name] for name in ('smiles', 'primitives')} } {doc['why']}")
        check("a warning names the failed perception and the charge",
              any("bond orders cannot be perceived" in warning and "charge 1" in warning
                  for warning in doc["warnings"]), f"{doc['warnings']}")
        check("standard error holds no RDKit log line", err == "", repr(err))


def test_describe_resolves_the_charge_and_multiplicity():
    print("\ndescribe: flag, job input, total layer, and an assumed multiplicity")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        code, doc, err = _describe(root, "water", "--charge", "-1", "--mult", "2")
        check("--charge and --mult win and the report says so",
              code == 0 and doc is not None and doc["charge"] == -1
              and doc["mult"] == 2 and doc["charge_source"] == "flag"
              and doc["mult_source"] == "flag",
              f"{code} {(doc or {}).get('charge')} {(doc or {}).get('charge_source')} "
              f"{(doc or {}).get('mult_source')} {err!r}")
        code, doc, err = _describe(root, "water")
        check("a job's own input states the charge and multiplicity",
              code == 0 and doc is not None and doc["charge"] == 0
              and doc["charge_source"] == "job input"
              and doc["mult_source"] == "job input",
              f"{code} {(doc or {}).get('charge_source')} "
              f"{(doc or {}).get('mult_source')} {err!r}")

        multilayer_job(root)
        code, doc, err = _describe(root, "multi")
        check("a multilayer job reads the total layer's charge 0 and mult 1",
              code == 0 and doc is not None and doc["charge"] == 0 and doc["mult"] == 1
              and doc["charge_source"] == "job input",
              f"{code} {(doc or {}).get('charge')} {(doc or {}).get('mult')} "
              f"{(doc or {}).get('charge_source')} {err!r}")

        # A methyl radical's nine electrons make the assumed multiplicity 2.
        atoms = _smiles_atoms("[CH3]")
        _write_xyz(root / "methyl.xyz", atoms)
        code, doc, err = _describe(root, str(root / "methyl.xyz"), "--charge", "0")
        check("an unstated multiplicity of an odd electron count is 2, assumed",
              code == 0 and doc is not None and doc["mult"] == 2
              and doc["mult_source"] == "assumed",
              f"{code} {(doc or {}).get('mult')} {(doc or {}).get('mult_source')} "
              f"{err!r}")
        code, doc, err = _describe(root, str(root / "methyl.xyz"))
        check("a bare .xyz with no --charge exits 2 naming the missing charge",
              code == 2 and doc is None and "--charge" in err,
              f"{code} {err!r}")


def test_describe_reads_a_crest_runtype_charge():
    print("\ndescribe: protonate +1 and deprotonate -1 from the run, tautomerize keeps it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def crest(name, runtype, charge, flags=None):
            folder = root / name
            folder.mkdir(parents=True)
            (folder / "job.xyz").write_text(ACETATE_XYZ)
            if flags is None:
                (folder / "job.toml").write_text(acetate_toml(runtype=runtype,
                                                              charge=charge))
                command = "crest job.toml"
            else:
                command = f"crest job.xyz --{runtype} --chrg {charge}"
            (folder / "job.out").write_text(
                "Conformer-Rotamer Ensemble Sampling Tool\n"
                "Command line input:\n"
                f" $ {command}\n"
                "CREST terminated normally.\n")
            frame = "7\n-10.0\n" + "\n".join(ACETATE_XYZ.splitlines()[2:])
            ensemble = {"protonate": "protonated.xyz",
                        "deprotonate": "deprotonated.xyz",
                        "tautomerize": "tautomers.xyz"}[runtype]
            (folder / ensemble).write_text((frame + "\n") * 2)
            return folder

        crest("proton", "protonate", -1)
        code, doc, err = _describe(root, "proton", "--point", "1")
        check("a TOML protonate product is input -1 + 1 = 0, inferred from runtype",
              code == 0 and doc is not None and doc["charge"] == 0
              and doc["charge_source"] == "inferred from runtype",
              f"{code} {(doc or {}).get('charge')} "
              f"{(doc or {}).get('charge_source')} {err!r}")

        crest("deprotonate_x", "protonate", 0)
        code, doc, err = _describe(root, "deprotonate_x", "--point", "1")
        check("a protonate job in a folder named deprotonate_x still reads +1",
              code == 0 and doc is not None and doc["charge"] == 1
              and doc["charge_source"] == "inferred from runtype",
              f"{code} {(doc or {}).get('charge')} {err!r}")

        crest("loss", "deprotonate", 0)
        code, doc, err = _describe(root, "loss", "--point", "1")
        check("a deprotonate product is input 0 - 1 = -1",
              code == 0 and doc is not None and doc["charge"] == -1
              and doc["charge_source"] == "inferred from runtype",
              f"{code} {(doc or {}).get('charge')} {err!r}")

        crest("taut", "tautomerize", -1)
        code, doc, err = _describe(root, "taut", "--point", "1")
        check("a tautomerize product keeps the input charge with CREST's charge-0 warning",
              code == 0 and doc is not None and doc["charge"] == -1
              and doc["charge_source"] == "job input"
              and any("tautomerize at charge 0" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('charge')} "
              f"{(doc or {}).get('charge_source')} {(doc or {}).get('warnings')} {err!r}")

        (root / "proton" / "protonated.xyz").unlink()
        code, doc, err = _describe(root, "proton")
        check("a CREST job with no ensemble reads its input charge, with no inference",
              code == 0 and doc is not None and doc["charge"] == -1
              and doc["charge_source"] == "job input"
              and (doc["point"] or {}).get("source") == "input geometry, job.xyz"
              and any("protonated.xyz" in warning for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('charge')} "
              f"{(doc or {}).get('charge_source')} {(doc or {}).get('point')} {err!r}")

        crest("flagrun", "protonate", -1, flags=True)
        code, doc, err = _describe(root, "flagrun", "--point", "1")
        check("a command-line --protonate run is read the same way",
              code == 0 and doc is not None and doc["charge"] == 0
              and doc["charge_source"] == "inferred from runtype",
              f"{code} {(doc or {}).get('charge')} "
              f"{(doc or {}).get('charge_source')} {err!r}")


def test_describe_addresses_jobs_files_points_and_steps():
    print("\ndescribe: a job, .inp, .out, label part, .xyz, a point, a step, and refusals")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        for argument, label in ((str(root / "water"), "folder"),
                                (str(root / "water" / "job.inp"), ".inp file"),
                                (str(root / "water" / "job.out"), ".out file"),
                                ("wat", "label part")):
            code, doc, err = _describe(root, argument)
            check(f"the target {label} is read", code == 0 and doc is not None
                  and doc["formula"] == "H2O", f"{code} {err!r}")
        _write_xyz(root / "free.xyz", _smiles_atoms("O"))
        code, doc, err = _describe(root, str(root / "free.xyz"), "--charge", "0")
        check("a .xyz file is read with its own charge flag",
              code == 0 and doc is not None and doc["formula"] == "H2O",
              f"{code} {err!r}")

        irc_tree(root / "irc")
        code, doc, err = _describe(root, "irc", "--point", "-1")
        check("--point selects an IRC end",
              code == 0 and doc is not None and doc["formula"] == "H2O"
              and (doc["point"] or {}).get("scan_step") is None
              and (doc["point"] or {}).get("cycle") == 0
              and (doc["point"] or {}).get("source"),
              f"{code} {(doc or {}).get('point')} {err!r}")
        code, out, err = _text(root, "irc", "--point", "99")
        check("an out-of-range point exits 2", code == 2 and out == "",
              f"{code} {out!r} {err!r}")

        bench_scan(root, "scanjob", [-1.0, -2.0, -3.0])
        code, doc, err = _describe(root, "scanjob", "--step", "2")
        check("--step selects a scan step",
              code == 0 and doc is not None
              and (doc["point"] or {}).get("scan_step") == 2,
              f"{code} {(doc or {}).get('point')} {err!r}")
        code, out, err = _text(root, "scanjob", "--step", "99")
        check("an out-of-range step exits 2", code == 2 and out == "",
              f"{code} {out!r} {err!r}")

        code, out, err = _text(root, "no-such-job")
        check("an unreadable target exits 2", code == 2 and out == "",
              f"{code} {out!r} {err!r}")
        code, out, err = _text(root, str(root / "missing.xyz"))
        check("an unreadable structure file exits 2", code == 2 and out == "",
              f"{code} {out!r} {err!r}")


def test_describe_warns_of_the_forms_to_doubt():
    print("\ndescribe: bridging H, zwitterion, odd valence, radical and metal warnings")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_xyz(root / "bridge.xyz", [("O", -1.0, 0.0, 0.0), ("O", 1.0, 0.0, 0.0),
                                   ("H", 0.0, 0.0, 0.0)])
        code, doc, err = _describe(root, str(root / "bridge.xyz"), "--charge", "0")
        check("a bridging H is reported shared, naming both heavy atoms",
              code == 0 and doc is not None
              and any("shared (bridging)" in warning and "0, 1" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('warnings')} {err!r}")

        types = _smiles_atoms("OCCO")
        zwitterion = list(types)
        oxygen, carbon = zwitterion[3][1:], zwitterion[2][1:]
        direction = [oxygen[i] - carbon[i] for i in range(3)]
        length = math.sqrt(sum(value * value for value in direction))
        zwitterion[4] = (zwitterion[4][0],) + tuple(
            oxygen[i] + 0.97 * direction[i] / length for i in range(3))
        _write_xyz(root / "zwitter.xyz", zwitterion)
        code, doc, err = _describe(root, str(root / "zwitter.xyz"), "--charge", "0")
        check("a charge-separated form is named with its atoms",
              code == 0 and doc is not None
              and any("charge-separated" in warning for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('warnings')} {err!r}")

        atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
                 ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09)]
        _write_xyz(root / "ch5.xyz", atoms)
        code, doc, err = _describe(root, str(root / "ch5.xyz"), "--charge", "1")
        check("an odd valence is named with its atom",
              code == 0 and doc is not None
              and any("odd valence" in warning and "atom 0" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('warnings')} {err!r}")

        code, out, err = new_smiles_job(root, "[CH3]", "methyl")
        _, doc, err = _describe(root, "methyl")
        check("a radical is named with its atom",
              doc is not None and any("radical electron" in warning and "0" in warning
                                      for warning in doc["warnings"]),
              f"{(doc or {}).get('warnings')} {err!r}")

        _write_xyz(root / "metal.xyz", [("Na", 0.0, 0.0, 0.0)])
        code, doc, err = _describe(root, str(root / "metal.xyz"), "--charge", "1")
        check("a metal is named with its atom",
              code == 0 and doc is not None
              and any("metals" in warning and "0" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('warnings')} {err!r}")


def test_describe_prints_the_same_json_key_set_in_every_case():
    print("\ndescribe: schema 1, one key set, null with a why, fixed order, byte-identical")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        _write_xyz(root / "ch5.xyz",
             [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
              ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09)])
        _write_xyz(root / "free.xyz", _smiles_atoms("O"))
        cases = (("water",), (str(root / "ch5.xyz"), "--charge", "1"),
                 (str(root / "free.xyz"), "--charge", "0"))
        documents = []
        for case in cases:
            code, doc, err = _describe(root, *case)
            check(f"{case[0]} prints every key", code == 0 and doc is not None
                  and set(doc) == KEYS, f"{code} {set(doc or {}) ^ KEYS} {err!r}")
            documents.append(doc)
        check("the document is schema 1",
              all(doc is not None and doc["schema"] == 1 for doc in documents),
              f"{[doc and doc['schema'] for doc in documents]}")
        check("the exact top-level key set is the same in all three",
              all(doc is not None and set(doc) == KEYS for doc in documents),
              f"{[set(doc or {}) for doc in documents]}")
        check("a field that could not be computed is null and its why names it",
              documents[1] is not None and documents[1]["smiles"] is None
              and "smiles" in documents[1]["why"],
              f"{(documents[1] or {}).get('why')}")
        check("the lists are in atom order",
              documents[0] is not None
              and [atom["index"] for atom in documents[0]["atoms"]]
              == list(range(documents[0]["atom_count"]))
              and documents[0]["rings"] == sorted(documents[0]["rings"],
                                                  key=lambda ring: (len(ring), ring)),
              f"{(documents[0] or {}).get('rings')}")

        first_run = _text(root, "water")
        second_run = _text(root, "water")
        first_json = _describe(root, "water", "--json")
        second_json = _describe(root, "water", "--json")
        check("two runs print byte-identical text and JSON",
              first_run == second_run
              and first_json[1] == second_json[1],
              f"{first_run[1]!r} != {second_run[1]!r}")

        from test_commands_json import EXPECTED

        check("test_commands_json pins describe's shape",
              "describe" in EXPECTED, f"{sorted(EXPECTED)}")


def test_describe_caps_the_text_at_max_lines():
    print("\ndescribe: --max-lines, and 60 by default, with the cap's notice")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = [("He", 5.0 * index, 0.0, 0.0) for index in range(50)]
        _write_xyz(root / "helium.xyz", atoms)
        code, out, err = _text(root, str(root / "helium.xyz"), "--charge", "0",
                               "--max-lines", "10")
        lines = out.splitlines()
        check("--max-lines 10 prints at most 10 lines plus the notice",
              code == 0 and len(lines) == 10
              and "more lines" in lines[-1] and "raise --max-lines" in lines[-1],
              f"{code} {len(lines)} {lines[-1:]!r} {err!r}")
        code, out, err = _text(root, str(root / "helium.xyz"), "--charge", "0")
        lines = out.splitlines()
        check("the default cap is 60 lines",
              code == 0 and len(lines) == 60 and "more lines" in lines[-1],
              f"{code} {len(lines)} {lines[-1:]!r} {err!r}")


def test_describe_numbers_atoms_from_zero():
    print("\ndescribe: the first atom of the file is 0 in text and JSON")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_xyz(root / "water.xyz", _smiles_atoms("O"))
        code, doc, err = _describe(root, str(root / "water.xyz"), "--charge", "0")
        check("the first atom is index 0 and the element the file's",
              code == 0 and doc is not None and doc["atoms"][0]["index"] == 0
              and doc["atoms"][0]["element"] == "O",
              f"{code} {(doc or {}).get('atoms')} {err!r}")
        code, out, err = _text(root, str(root / "water.xyz"), "--charge", "0")
        check("the text's fragment line starts at atom 0",
              code == 0 and "atoms 0 1 2" in out, f"{out!r} {err!r}")



# The schema-1 catalogue, written out from the spec, row for row.
SPEC_CATALOGUE = (
    ("dioxirane", "[OX2;r3]1[OX2;r3][CX4;r3]1", (0, 1, 2), (0, 1, 2)),
    ("epoxide", "[OX2;r3]1[CX4;r3][CX4;r3]1", (0, 1, 2), (0, 1, 2)),
    ("peroxy acid", "[CX3](=[OX1])[OX2][OX2H]", (0, 1, 2, 3), (0, 1, 2, 3)),
    ("peroxycarboxylate", "[CX3](=[OX1])[OX2][OX1-]", (0, 1, 2, 3), (0, 1, 2, 3)),
    ("hydroperoxide", "[OX2H][OX2]", (0, 1), (0, 1)),
    ("peroxide anion", "[OX1-][OX2]", (0, 1), (0, 1)),
    ("peroxide", "[OX2]-[OX2]", (0, 1), (0, 1)),
    ("acyl halide", "[CX3](=[OX1])[F,Cl,Br,I]", (0, 1, 2), (0, 1, 2)),
    ("carboxylic acid", "[CX3](=[OX1])[OX2H]", (0, 1, 2), (0, 1, 2)),
    ("carboxylate", "[CX3](=[OX1])[OX1-]", (0, 1, 2), (0, 1, 2)),
    ("carbonate", "[#6][OX2][CX3](=[OX1])[OX2][#6]", (1, 2, 3, 4), (1, 2, 3, 4)),
    ("ester", "[CX3](=[OX1])[OX2][#6]", (0, 1, 2), (0, 1, 2)),
    ("amide", "[CX3](=[OX1])[NX3]", (0, 1, 2), (0, 1, 2)),
    ("aldehyde", "[CX3;H1,H2]=[OX1]", (0, 1), (0, 1)),
    ("ketone", "[#6][CX3](=[OX1])[#6]", (1, 2), (1, 2)),
    ("hemiacetal", "[CX4]([OX2H])[OX2][#6]", (0,), (0, 1, 2)),
    ("acetal or ketal", "[CX4]([OX2][#6])[OX2][#6]", (0,), (0, 1, 3)),
    ("phenol", "[OX2H]c", (0,), (0,)),
    ("alcohol", "[OX2H][CX4]", (0,), (0,)),
    ("alkoxide", "[OX1-][#6]", (0,), (0,)),
    ("ether", "[OX2]([#6])[#6]", (0,), (0,)),
    ("nitro", "[NX3+](=[OX1])[OX1-]", (0, 1, 2), (0, 1, 2)),
    ("nitrile", "[CX2]#[NX1]", (0, 1), (0, 1)),
    ("amine", "[NX3;+0;!$(N[#6,#16,#15]=[O,S,N])]", (0,), (0,)),
    ("ammonium", "[NX4+]", (0,), (0,)),
    ("sulfonate ester", "[SX4](=[OX1])(=[OX1])[OX2][#6]", (0, 1, 2, 3), (0, 1, 2, 3)),
    ("sulfone", "[SX4](=[OX1])(=[OX1])([#6])[#6]", (0, 1, 2), (0, 1, 2)),
    ("sulfoxide", "[SX3](=[OX1])([#6])[#6]", (0, 1), (0, 1)),
    ("thiol", "[SX2H]", (0,), (0,)),
    ("thioether", "[SX2]([#6])[#6]", (0,), (0,)),
    ("alkyl halide", "[CX4][F,Cl,Br,I]", (0, 1), (0, 1)),
)

# Positive and negative structure per row; the positive's atoms are read by
# hand with the SMARTS positions.
CATALOGUE_CASES = (
    ("dioxirane", "C1OO1", [0, 1, 2], "C1CO1"),
    ("epoxide", "C1CO1", [0, 1, 2], "C1OO1"),
    ("peroxy acid", "CC(=O)OO", [1, 2, 3, 4], "CC(=O)OC"),
    ("peroxycarboxylate", "CC(=O)O[O-]", [1, 2, 3, 4], "CC(=O)O"),
    ("hydroperoxide", "COO", [1, 2], "CO"),
    ("peroxide anion", "CO[O-]", [1, 2], "CC[O-]"),
    ("peroxide", "COOC", [1, 2], "COC"),
    ("acyl halide", "CC(=O)Cl", [1, 2, 3], "CC(=O)O"),
    ("carboxylic acid", "CC(=O)O", [1, 2, 3], "CC(=O)OC"),
    ("carboxylate", "CC(=O)[O-]", [1, 2, 3], "CC(=O)O"),
    ("carbonate", "COC(=O)OC", [1, 2, 3, 4], "COC(C)=O"),
    ("ester", "CC(=O)OC", [1, 2, 3], "CC(=O)O"),
    ("amide", "CC(=O)N", [1, 2, 3], "CC(=O)O"),
    ("aldehyde", "CC=O", [1, 2], "CC(=O)C"),
    ("ketone", "CC(=O)C", [1, 2], "CC=O"),
    ("hemiacetal", "COC(C)O", [1, 2, 4], "COC(C)OC"),
    ("acetal or ketal", "COC(C)OC", [1, 2, 4], "COC(C)O"),
    ("phenol", "Oc1ccccc1", [0], "OC1CCCCC1"),
    ("alcohol", "CCO", [2], "COC"),
    ("alkoxide", "CC[O-]", [2], "CCO"),
    ("ether", "COC", [1], "CCO"),
    ("nitro", "C[N+](=O)[O-]", [1, 2, 3], "CN"),
    ("nitrile", "CC#N", [1, 2], "CC=N"),
    ("amine", "CCN", [2], "CC[NH3+]"),
    ("ammonium", "CC[NH3+]", [2], "CCN"),
    ("sulfonate ester", "COS(=O)(=O)C", [1, 2, 3, 4], "CS(=O)(=O)C"),
    ("sulfone", "CS(=O)(=O)C", [1, 2, 3], "CS(=O)C"),
    ("sulfoxide", "CS(=O)C", [1, 2], "CSC"),
    ("thiol", "CS", [1], "CSC"),
    ("thioether", "CSC", [1], "CS"),
    ("alkyl halide", "CCF", [1, 2], "CC(=O)F"),
)


def test_describe_catalogue_table_matches_the_spec():
    print("\ndescribe: the catalogue is the spec's 31 rows, in order")
    from chemchi.build.structure import CATALOGUE

    rows = tuple((row.name, row.smarts, row.key, row.claims) for row in CATALOGUE)
    check("the catalogue equals the spec row for row",
          rows == SPEC_CATALOGUE, f"{[row[0] for row in rows]}")
    swapped = list(rows)
    swapped[11], swapped[20] = swapped[20], swapped[11]
    check("the planted violation (swapping rows 12 and 21) fails the comparison",
          tuple(swapped) != SPEC_CATALOGUE, "the swap was not seen")


def test_describe_catalogue_matches_each_row_and_its_negative():
    print("\ndescribe: 31 positives and 31 negatives, each on a synthetic SMILES")
    from chemchi.build.reactivity import parse_smiles
    from chemchi.build.structure import group_matches

    for name, positive, atoms, negative in CATALOGUE_CASES:
        found = [(group["name"], group["atoms"])
                 for group in group_matches(parse_smiles(positive))]
        check(f"{name}: {positive} matches with atoms {atoms}",
              (name, atoms) in found, f"{found}")
        missing = [group["name"] for group in group_matches(parse_smiles(negative))]
        check(f"{name}: {negative} does not match", name not in missing,
              f"{missing}")


def test_describe_catalogue_resolves_overlapping_matches():
    print("\ndescribe: an ester's O is not an ether, a ketal keeps both labels, ...")
    from chemchi.build.reactivity import parse_smiles
    from chemchi.build.structure import group_matches

    def names(smiles):
        return [group["name"] for group in group_matches(parse_smiles(smiles))]

    cases = (
        ("CC(=O)OC", (), ("ether",), "an ester's O is not also an ether"),
        ("COO", (), ("alcohol",), "a hydroperoxide's O is not also an alcohol"),
        ("COC(C)OC", (), ("ether",), "a ketal's O is not also an ether"),
        ("CC(=O)OO", (), ("ester",), "a peroxy acid is not an ester"),
        ("CC(=O)[O-]", (), ("alkoxide",), "a carboxylate's O- is not an alkoxide"),
        ("COC(=O)OC", (), ("ester", "ether"),
         "a carbonate is not an ester plus an ether"),
        ("OC1(O)COCO1", ("hemiacetal", "acetal or ketal"), (),
         "a ring ketal sharing an O with a hemiketal keeps both labels"),
        ("COC(O)OC", ("hemiacetal", "ether"), (),
         "a hemi-orthoester reads as hemiacetal plus ether"),
    )
    for smiles, required, forbidden, why in cases:
        found = names(smiles)
        check(f"{smiles}: {why}",
              all(name in found for name in required)
              and not any(name in found for name in forbidden),
              f"{found}")


def test_describe_prints_groups_and_says_the_catalogue_is_not_exhaustive():
    print("\ndescribe: groups show name, SMARTS and atoms; the catalogue is a hint")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "CC(=O)OC", "ester")
        code, doc, err = _describe(root, "ester")
        ester = [group for group in (doc or {}).get("groups", [])
                 if group["name"] == "ester"]
        check("the ester group is name, SMARTS and atoms",
              code == 0 and ester == [{"name": "ester",
                                       "smarts": "[CX3](=[OX1])[OX2][#6]",
                                       "atoms": [1, 2, 3]}],
              f"{code} {ester} {err!r}")
        check("the JSON names the catalogue version and that it is not exhaustive",
              doc is not None and doc["catalogue"] == {"version": 1, "exhaustive": False},
              f"{(doc or {}).get('catalogue')}")
        code, text, err = _text(root, "ester")
        check("the text shows the group's SMARTS and atoms and the non-exhaustive note",
              code == 0 and "ester" in text and "[CX3](=[OX1])[OX2][#6]" in text
              and "atoms 1 2 3" in text and "not exhaustive" in text,
              f"{code} {text!r} {err!r}")

        code, out, err = new_smiles_job(root, "C", "methane")
        code, doc, err = _describe(root, "methane")
        check("a molecule with no catalogue group says so without overclaiming",
              code == 0 and doc is not None and doc["groups"] == [],
              f"{code} {(doc or {}).get('groups')} {err!r}")
        code, text, err = _text(root, "methane")
        check("the text says no catalogue group matched and that the list is not exhaustive",
              code == 0
              and "no catalogue group matched; the catalogue is not exhaustive" in text
              and "no functional group" not in text,
              f"{code} {text!r} {err!r}")


def test_describe_smarts_lists_every_match_and_refuses_a_bad_pattern():
    print("\ndescribe: --smarts is a separate list, outside the claim rule")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "CC(=O)OC", "ester")
        code, doc, err = _describe(root, "ester", "--smarts", "C=O", "--smarts", "CO")
        check("the two patterns are listed in the order given",
              code == 0 and doc is not None
              and [entry["smarts"] for entry in doc["your_patterns"]] == ["C=O", "CO"],
              f"{code} {(doc or {}).get('your_patterns')} {err!r}")
        check("C=O matches the carbonyl carbon and oxygen",
              doc is not None and doc["your_patterns"][0]["matches"] == [[1, 2]],
              f"{(doc or {}).get('your_patterns')}")
        check("every CO match is shown, including the ester's claimed oxygen",
              doc is not None and [1, 3] in doc["your_patterns"][1]["matches"]
              and [4, 3] in doc["your_patterns"][1]["matches"],
              f"{(doc or {}).get('your_patterns')}")
        code, text, err = _text(root, "ester", "--smarts", "C=O")
        check("the text has a your-patterns block with the match",
              code == 0 and "your patterns" in text and "atoms 1 2" in text,
              f"{code} {text!r} {err!r}")

        code, out, err = _text(root, "ester", "--smarts", "C[")
        check("an invalid SMARTS exits 2 and names the pattern",
              code == 2 and "C[" in err and "SMARTS" in err,
              f"{code} {err!r}")


def test_describe_groups_are_null_when_bond_orders_fail_but_smarts_still_runs():
    print("\ndescribe: a failed perception nulls groups and still matches --smarts")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
                 ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09)]
        _write_xyz(root / "ch5.xyz", atoms)
        code, doc, err = _describe(root, str(root / "ch5.xyz"), "--charge", "1",
                                   "--smarts", "C")
        check("groups is null with a why",
              code == 0 and doc is not None and doc["groups"] is None
              and "groups" in doc["why"],
              f"{code} {(doc or {}).get('groups')} {(doc or {}).get('why')} {err!r}")
        check("--smarts still runs on the connectivity-only molecule",
              doc is not None and doc["your_patterns"] == [
                  {"smarts": "C", "matches": [[0]]}],
              f"{(doc or {}).get('your_patterns')}")
        check("the catalogue is still named, so its version is readable",
              doc is not None and doc["catalogue"] == {"version": 1, "exhaustive": False},
              f"{(doc or {}).get('catalogue')}")



def test_describe_atom_order_reads_both_directions_and_refuses_malformed():
    print("\ndescribe: CREST's original.atomorder is one line per input atom")
    import tempfile
    from pathlib import Path

    from chemchi.core import atomorder

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "original.atomorder"
        # An asymmetric permutation: input 1->3, 2->1, 3->5, 4->2, 5->4.
        path.write_text("# atom was at  atom is now\n"
                        "1 3\n2 1\n3 5\n4 2\n5 4\n")
        check("the map is 0-based and points input -> output",
              atomorder.read(path, 5, 5) == [2, 0, 4, 1, 3],
              f"{atomorder.read(path, 5, 5)}")
        check("the wrong direction is a different map (the test that would fail)",
              atomorder.read(path, 5, 5) != [1, 3, 0, 4, 2],
              "the two directions agree")
        # CREST 3.0.2 writes the header its columns are named by.
        path.write_text("  <atom was at>  <atom is now>\n"
                        "1 3\n2 1\n3 5\n4 2\n5 4\n")
        check("the header line is skipped",
              atomorder.read(path, 5, 5) == [2, 0, 4, 1, 3],
              f"{atomorder.read(path, 5, 5)}")
        # A deprotonation writes a line for every input atom, including the
        # dropped proton, whose sorted position is past the product.
        path.write_text("  <atom was at>  <atom is now>\n"
                        "1 1\n2 2\n3 3\n")
        check("a dropped input atom maps to None, and both columns are input positions",
              atomorder.read(path, 3, 2) == [0, 1, None],
              f"{atomorder.read(path, 3, 2)}")
        path.write_text("1 1\n2 2\n")
        try:
            atomorder.read(path, 3, 3)
        except atomorder.AtomOrderError as exc:
            check("a file with a line for every input atom is required",
                  "2 atom lines" in str(exc) and "3 input atoms" in str(exc),
                  f"{exc}")
        else:
            check("a file with a line for every input atom is required", False,
                  "no error")
        for text, why in (("1 1\n2 x\n3 3\n", "not two integers"),
                          ("9 1\n2 2\n3 3\n", "input atom outside"),
                          ("1 9\n2 2\n3 3\n", "sorted position outside"),
                          ("1 1\n2 1\n3 3\n", "the same position twice")):
            path.write_text(text)
            try:
                atomorder.read(path, 3, 3)
            except atomorder.AtomOrderError as exc:
                check(f"a malformed file ({why}) is refused naming the line",
                      "line 1" in str(exc) or "line 2" in str(exc),
                      f"{exc}")
            else:
                check(f"a malformed file ({why}) is refused", False, "no error")


def test_describe_maps_one_jobs_frames_by_identity_and_two_jobs_by_graph():
    print("\ndescribe: one job's points map by identity; a separate job maps by graph")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz
    from support.fixtures import bench_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        irc_tree(root / "irc")
        code, doc, err = _describe(root, "irc", "--point", "-1",
                                   "--ref", "irc", "--ref-point", "1")
        check("two points of one IRC job map by identity",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "identity"
              and doc["mapping"]["unmapped_target"] == []
              and doc["mapping"]["unmapped_ref"] == [],
              f"{code} {(doc or {}).get('mapping')} {err!r}")
        atoms = read_xyz(root / "irc" / "start.xyz")
        bench_job(root, "ts", "! B97-3c OptTS", atoms, charge=0, mult=1)
        code, doc, err = _describe(root, "irc", "--ref", "ts")
        check("a separate OptTS job with the same order maps by graph, never identity",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "graph",
              f"{code} {(doc or {}).get('mapping')} {err!r}")


def test_describe_maps_a_crest_product_through_the_atom_order():
    print("\ndescribe: a CREST product and its input map through original.atomorder")
    import tempfile
    from pathlib import Path

    water = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", -0.24, 0.93, 0.0)]
    hydroxide = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0)]
    hydronium = water + [("H", -0.24, -0.93, 0.0)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _crest_product(root, "loss", "deprotonate", 0, water, hydroxide,
                       order=[(1, 1), (2, 2), (3, 3)])
        code, doc, err = _describe(root, "loss", "--point", "1", "--ref", "loss")
        check("the product against its input maps by crest-atomorder",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "crest-atomorder"
              and doc["mapping"]["unmapped_target"] == []
              and doc["mapping"]["unmapped_ref"] == [],
              f"{code} {(doc or {}).get('mapping')} {err!r}")
        check("the deprotonation is one O -1 H in the reference's numbering",
              doc is not None and doc["diff"]["hydrogens"]["per_heavy"]
              == [{"atom": 0, "delta": -1, "ambiguous": False}],
              f"{(doc or {}).get('diff')}")
        _write_xyz(root / "loss_input.xyz", water)
        code, doc, err = _describe(root, str(root / "loss_input.xyz"), "--charge", "0",
                                   "--ref", "loss", "--ref-point", "1")
        check("the reverse direction maps too, with the H gained",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "crest-atomorder"
              and doc["diff"]["hydrogens"]["per_heavy"]
              == [{"atom": 0, "delta": 1, "ambiguous": False}],
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('diff')} {err!r}")

        _crest_product(root, "gain", "protonate", 0, water, hydronium,
                       order=[(1, 1), (2, 2), (3, 3)])
        code, doc, err = _describe(root, "gain", "--point", "1", "--ref", "gain")
        check("a protonate product with one atom more maps and gains an H",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "crest-atomorder"
              and doc["diff"]["hydrogens"]["per_heavy"]
              == [{"atom": 0, "delta": 1, "ambiguous": False}],
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('diff')} {err!r}")

        # A conformer screen whose output reverses the atom order: the diff
        # must hold no false formed or broken bond in either direction.
        reordered = [water[2], water[1], water[0]]
        _crest_product(root, "sorted", "conformers", 0, water, reordered,
                       order=[(1, 3), (2, 2), (3, 1)])
        code, doc, err = _describe(root, "sorted", "--point", "1", "--ref", "sorted")
        check("a sorted conformer maps through the atom order with an empty bond diff",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "crest-atomorder"
              and doc["diff"]["bonds"]["formed"] == []
              and doc["diff"]["bonds"]["broken"] == [],
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('diff')} {err!r}")
        _write_xyz(root / "sorted_input.xyz", water)
        code, doc, err = _describe(root, str(root / "sorted_input.xyz"),
                                   "--charge", "0", "--ref", "sorted",
                                   "--ref-point", "1")
        check("the reverse direction is also clean",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "crest-atomorder"
              and doc["diff"]["bonds"]["formed"] == []
              and doc["diff"]["bonds"]["broken"] == [],
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('diff')} {err!r}")

        _crest_product(root, "missing", "protonate", 0, water, hydronium)
        code, doc, err = _describe(root, "missing", "--point", "1", "--ref", "missing")
        check("a missing atom-order file falls back with a warning naming it",
              code == 0 and doc is not None
              and doc["mapping"]["method"] != "crest-atomorder"
              and any("original.atomorder" in warning for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('warnings')} {err!r}")

        _crest_product(root, "broken", "deprotonate", 0, water, hydroxide,
                       order=[(1, 1), (2, 9), (3, 3)])
        code, doc, err = _describe(root, "broken", "--point", "1", "--ref", "broken")
        check("an atom-order file that does not fit falls back with its line named",
              code == 0 and doc is not None
              and doc["mapping"]["method"] != "crest-atomorder"
              and any("line 3" in warning and "original.atomorder" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('warnings')} {err!r}")
        _crest_product(root, "short", "deprotonate", 0, water, hydroxide,
                       order=[(1, 1), (2, 2)])
        code, doc, err = _describe(root, "short", "--point", "1", "--ref", "short")
        check("a short atom-order file falls back to the graph match, with a warning",
              code == 0 and doc is not None
              and doc["mapping"]["method"] != "crest-atomorder"
              and any("atom lines" in warning and "original.atomorder" in warning
                      for warning in doc["warnings"]),
              f"{code} {(doc or {}).get('mapping')} {(doc or {}).get('warnings')} {err!r}")


def test_describe_diffs_pent_4_en_1_ol_and_2_methyltetrahydrofuran():
    print("\ndescribe: an MCS pair reports the ring, the C=C change and the H move")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_xyz(root / "ref.xyz", _smiles_atoms("OCCCC=C"))
        _write_xyz(root / "target.xyz", _smiles_atoms("CC1CCCO1"))
        code, doc, err = _describe(root, str(root / "target.xyz"), "--charge", "0",
                                   "--ref", str(root / "ref.xyz"), "--ref-charge", "0")
        check("the pair maps by mcs, because the heavy graphs differ",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "mcs"
              and doc["mapping"]["unmapped_target"] == []
              and doc["mapping"]["unmapped_ref"] == [],
              f"{code} {(doc or {}).get('mapping')} {err!r}")
        diff = (doc or {}).get("diff") or {}
        bonds, hydrogens, rings = diff.get("bonds"), diff.get("hydrogens"), diff.get("rings")
        check("exactly one O-C bond is formed in the reference's numbering",
              bonds is not None and bonds["formed"] == [[0, 4]]
              and bonds["broken"] == [], f"{bonds}")
        check("the C=C is changed to a C-C",
              bonds is not None and bonds["changed"] == [
                  {"atoms": [4, 5], "from": "double", "to": "single"}],
              f"{bonds}")
        check("one five-membered ring is formed in the reference's numbering",
              rings is not None and len(rings["formed"]) == 1
              and len(rings["formed"][0]) == 5, f"{rings}")
        check("the O loses one H and C5 gains one",
              hydrogens is not None
              and hydrogens["per_heavy"] == [
                  {"atom": 0, "delta": -1, "ambiguous": False},
                  {"atom": 5, "delta": 1, "ambiguous": False}],
              f"{hydrogens}")
        code, doc, err = _describe(root, str(root / "ref.xyz"), "--charge", "0",
                                   "--ref", str(root / "target.xyz"), "--ref-charge", "0")
        check("the reverse pair reports the ring opened",
              code == 0 and doc is not None
              and len(doc["diff"]["rings"]["opened"]) == 1
              and len(doc["diff"]["rings"]["opened"][0]) == 5,
              f"{code} {(doc or {}).get('diff')} {err!r}")


def test_describe_marks_a_bridging_proton_ambiguous_and_a_symmetry_tie():
    print("\ndescribe: a shared H is ambiguous; a symmetric map is settled by RMSD")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # A bridging H between two O, in both structures.
        bridging = [("O", -1.0, 0.0, 0.0), ("O", 1.0, 0.0, 0.0), ("H", 0.0, 0.0, 0.0)]
        _write_xyz(root / "bridge_a.xyz", bridging)
        _write_xyz(root / "bridge_b.xyz", bridging)
        code, doc, err = _describe(root, str(root / "bridge_a.xyz"), "--charge", "0",
                                   "--ref", str(root / "bridge_b.xyz"),
                                   "--ref-charge", "0")
        check("a bridging proton makes its heavy atoms' H diff ambiguous",
              code == 0 and doc is not None
              and doc["diff"]["hydrogens"]["bridging"]
              and any(entry["ambiguous"] for entry in
                      doc["diff"]["hydrogens"]["per_heavy"]),
              f"{code} {(doc or {}).get('diff')} {err!r}")

        _write_xyz(root / "diol_a.xyz", _smiles_atoms("OCCO"))
        _write_xyz(root / "diol_b.xyz", _smiles_atoms("OCCO"))
        code, doc, err = _describe(root, str(root / "diol_a.xyz"), "--charge", "0",
                                   "--ref", str(root / "diol_b.xyz"),
                                   "--ref-charge", "0")
        check("a symmetric diol's tie is settled and reported ambiguous",
              code == 0 and doc is not None
              and doc["mapping"]["method"] == "graph"
              and doc["mapping"]["ambiguous"] is True,
              f"{code} {(doc or {}).get('mapping')} {err!r}")

        # butane-1,4-diol vs tetrahydrofuran and water: the heavy graphs differ
        # (so the equal-count fallback, not the graph match, maps them), and
        # either diol oxygen can be the ring oxygen with the same bonds kept.
        _write_xyz(root / "diol.xyz", _smiles_atoms("OCCCCO"))
        thf = _smiles_atoms("C1CCOC1")
        water = [(element, x + 8.0, y, z)
                 for element, x, y, z in _smiles_atoms("O")]
        _write_xyz(root / "thf_water.xyz", thf + water)
        code, doc, err = _describe(root, str(root / "thf_water.xyz"), "--charge", "0",
                                   "--ref", str(root / "diol.xyz"),
                                   "--ref-charge", "0")
        mapping = (doc or {}).get("mapping") or {}
        check("a tie in the equal-count fallback is settled and reported ambiguous",
              code == 0 and mapping.get("method") == "mcs"
              and mapping.get("ambiguous") is True
              and mapping.get("unmapped_target") == []
              and mapping.get("unmapped_ref") == [],
              f"{code} {mapping} {err!r}")
        by_target = dict(map(tuple, mapping.get("map") or []))
        oxygens = {index for index, atom in enumerate(doc["atoms"])
                   if atom["element"] == "O"}
        check("the two oxygens are assigned one to each diol oxygen",
              len(oxygens) == 2
              and {by_target.get(index) for index in oxygens} == {0, 5},
              f"{oxygens} {by_target}")


def test_describe_lists_an_unmapped_fragment_and_an_unmapped_bond():
    print("\ndescribe: an extra fragment stays unmapped and its bonds say so")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ethanol = _smiles_atoms("CCO")
        water = [(element, x + 12.0, y, z)
                 for element, x, y, z in _smiles_atoms("O")]
        _write_xyz(root / "target.xyz", ethanol + water)
        _write_xyz(root / "ref.xyz", ethanol)
        code, doc, err = _describe(root, str(root / "target.xyz"), "--charge", "0",
                                   "--ref", str(root / "ref.xyz"), "--ref-charge", "0")
        check("the extra water's heavy atom is unmapped on the target side",
              code == 0 and doc is not None
              and len(doc["mapping"]["unmapped_target"]) == 1,
              f"{code} {(doc or {}).get('mapping')} {err!r}")
        check("a bond involving it is reported as involving an unmapped atom",
              doc is not None
              and any("unmapped atom" in entry["reason"]
                      for entry in doc["diff"]["bonds"]["unmapped"]),
              f"{(doc or {}).get('diff')}")


def test_describe_mcs_timeout_says_so_and_returns_a_partial_map():
    print("\ndescribe: a tiny MCS limit reports timed_out")
    from chemchi.build.mapping import map_structures
    from test_describe import _smiles_atoms

    result = map_structures(_smiles_atoms("CCO"), _smiles_atoms("CCCCCC"), limit=1e-9)
    check("the search reports timed_out and a dictionary of a partial map",
          result.timed_out is True and isinstance(result.mapping, dict),
          f"{result}")
    normal = map_structures(_smiles_atoms("CCO"), _smiles_atoms("CCO"))
    check("the default limit does not report a timeout for a small pair",
          normal.timed_out is False, f"{normal}")


def test_describe_reference_addressing_charge_and_numbering():
    print("\ndescribe: REF takes the same addresses, needs --ref-charge, and is numbered")
    import tempfile
    from pathlib import Path

    from support.fixtures import _water_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        _write_xyz(root / "free.xyz", _smiles_atoms("O"))
        for argument, label in ((str(root / "water"), "a job folder"),
                                (str(root / "water" / "job.inp"), "a .inp"),
                                (str(root / "water" / "job.out"), "a .out"),
                                ("wat", "a label part")):
            code, doc, err = _describe(root, "water", "--ref", argument)
            check(f"REF accepts {label}", code == 0 and doc is not None,
                  f"{code} {err!r}")
        code, doc, err = _describe(root, "water", "--ref", str(root / "free.xyz"),
                                   "--ref-charge", "0")
        check("REF accepts an .xyz with --ref-charge",
              code == 0 and doc is not None
              and doc["reference"]["charge_source"] == "flag",
              f"{code} {err!r}")
        code, out, err = _text(root, "water", "--ref", str(root / "free.xyz"))
        check("a bare .xyz REF without --ref-charge exits 2 and names the reference "
              "and its flag",
              code == 2 and out == ""
              and "the reference structure has no charge" in err
              and "pass --ref-charge" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = _text(root, "water", "--ref", "water", "--ref-point", "99")
        check("an out-of-range --ref-point exits 2",
              code == 2 and out == "", f"{code} {out!r} {err!r}")
        code, doc, err = _describe(root, "water", "--ref", "water")
        check("REF resolves the same charge order as the target",
              code == 0 and doc is not None
              and doc["reference"]["charge"] == 0
              and doc["reference"]["charge_source"] == "job input",
              f"{code} {(doc or {}).get('reference')} {err!r}")
        code, text, err = _text(root, "water", "--ref", "water")
        check("the reference text names both numberings beside each atom",
              code == 0 and "O0 (ref O0)" in text,
              f"{code} {text!r} {err!r}")
        code, doc, err = _describe(root, "water", "--ref", "water")
        check("the JSON atom carries its reference number",
              doc is not None
              and all((entry["ref"] == entry["index"] if entry["element"] != "H"
                       else entry["ref"] is None) for entry in doc["atoms"]),
              f"{(doc or {}).get('atoms')} {err!r}")


def test_describe_marks_every_named_atom_with_its_reference_number():
    print("\ndescribe --ref: the site, no-role and pair lines name both numberings")
    import re
    import tempfile
    from pathlib import Path

    label = r"[A-Z][a-z]?\d+ \(ref (?:[A-Z][a-z]?\d+|-)\)"
    sequence = re.compile(rf"{label}(?: {label})*")
    one = re.compile(r"([A-Z][a-z]?)(\d+) \(ref ([A-Z][a-z]?)(\d+|-)\)")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _smiles_atoms("OC(C)CC=C")
        _write_xyz(root / "ref.xyz", atoms)
        _write_xyz(root / "target.xyz", list(reversed(atoms)))
        argv = [str(root / "target.xyz"), "--charge", "0", "--ref",
                str(root / "ref.xyz"), "--ref-charge", "0", "--pairs"]
        code, doc, err = _describe(root, *argv)
        code2, text, err2 = _text(root, *argv, "--max-lines", "200")
        ref_of = {entry["index"]: entry["ref"]
                  for entry in (doc or {}).get("atoms", [])}
        elements = {entry["index"]: entry["element"]
                    for entry in (doc or {}).get("atoms", [])}

        def consistent(segment):
            segment = segment.strip()
            if not sequence.fullmatch(segment):
                return False
            return all(elements.get(int(index)) == element
                       and ref_of.get(int(index)) == (None if reference == "-"
                                                      else int(reference))
                       for element, index, _symbol, reference
                       in one.findall(segment))

        named = []
        for line in (text or "").splitlines():
            stripped = line.strip()
            if stripped.startswith("site ") and "  atoms " in line:
                named.append(("site", line.split("  atoms ", 1)[1].split("  roles", 1)[0]))
            elif stripped.startswith("no role ") and ": " in line:
                named.append(("no role", line.split(": ", 1)[1]))
            elif ") -> " in line:
                first, rest = line.split(") -> ", 1)
                second = rest.split("  ", 1)[0]
                named.append(("pair", first + ")"))
                named.append(("pair", second))
        check("every atom the site, no-role and pair lines name shows its reference "
              "number, and it is the mapped one",
              code == 0 and code2 == 0 and named
              and all(consistent(segment) for _kind, segment in named),
              f"{code} {code2} {named} {text!r} {err!r} {err2!r}")
        check("all three kinds of line were read",
              {kind for kind, _segment in named} == {"site", "no role", "pair"},
              f"{sorted({kind for kind, _segment in named})} {text!r}")


def test_describe_connectivity_diff_when_bond_orders_fail():
    print("\ndescribe: a failed side still gives formed/broken with changed null")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ethane = _smiles_atoms("CC")
        # A carbon with five bonds cannot be perceived; the second methane
        # keeps the atom count and elements equal, so the graph maps.
        target = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
                  ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0),
                  ("H", 0.0, 0.0, 1.09)]
        target += [(element, x + 3.0, y, z)
                   for element, x, y, z in _smiles_atoms("C")]
        _write_xyz(root / "ref.xyz", ethane)
        _write_xyz(root / "target.xyz", target)
        code, doc, err = _describe(root, str(root / "target.xyz"), "--charge", "0",
                                   "--ref", str(root / "ref.xyz"), "--ref-charge", "0")
        bonds = ((doc or {}).get("diff") or {}).get("bonds") or {}
        check("the C-C bond is broken and changed is null with a why",
              code == 0 and doc is not None
              and [0, 1] in bonds.get("broken", [])
              and bonds.get("changed") is None
              and "changed" in bonds.get("why", {}),
              f"{code} {bonds} {err!r}")


def test_the_diff_reader_imports_no_rdkit():
    print("\ndescribe: core.diff is plain data and imports no chemistry engine")
    import subprocess
    from support.runner import child_environment

    done = subprocess.run(
        [sys.executable, "-c",
         "import sys; from chemchi.core import diff; "
         "print('rdkit' in sys.modules)"],
        capture_output=True, text=True, env=child_environment())
    check("a child importing the diff reader has no rdkit in sys.modules",
          done.returncode == 0 and done.stdout.strip() == "False",
          f"{done.returncode} {done.stdout!r} {done.stderr[-400:]!r}")



def test_describe_verdict_is_one_of_the_seven():
    print("\ndescribe: one verdict per pair, in the spec's names")
    import tempfile
    from pathlib import Path

    from support.fixtures import new_smiles_job

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def pair(name, a, ca, b, cb):
            _write_xyz(root / f"{name}_a.xyz", _smiles_atoms(a))
            _write_xyz(root / f"{name}_b.xyz", _smiles_atoms(b))
            return _describe(root, str(root / f"{name}_a.xyz"), "--charge", str(ca),
                             "--ref", str(root / f"{name}_b.xyz"),
                             "--ref-charge", str(cb))

        cases = (
            ("same", "CCO", 0, "CCO", 0, "same species"),
            ("stereo", "CC[C@@H](C)O", 0, "CC[C@H](C)O", 0, "stereo change"),
            ("protomer", "CC(=O)O", 0, "CC(=O)[O-]", -1, "protomer"),
            ("tautomer", "CC(=O)N", 0, "CC(O)=N", 0, "tautomer"),
        )
        for name, a, ca, b, cb, expected in cases:
            code, doc, err = pair(name, a, ca, b, cb)
            check(f"a {name} pair reports {expected}",
                  code == 0 and doc is not None
                  and doc["verdict"] is not None
                  and doc["verdict"]["name"] == expected,
                  f"{code} {(doc or {}).get('verdict')} {err!r}")

        new_smiles_job(root, "O=C=O", "co2")
        new_smiles_job(root, "[O-][C+]=O", "co2_resonance")
        code, doc, err = _describe(root, "co2", "--ref", "co2_resonance")
        check("a charge-separated resonance form is not a new species",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] == "resonance form"
              and "not a new species" in doc["verdict"]["reason"],
              f"{code} {(doc or {}).get('verdict')} {err!r}")

        _write_xyz(root / "epoxide_a.xyz", _smiles_atoms("C=C"))
        _write_xyz(root / "epoxide_b.xyz", _smiles_atoms("C1CO1"))
        code, doc, err = _describe(root, str(root / "epoxide_a.xyz"), "--charge", "0",
                                   "--ref", str(root / "epoxide_b.xyz"),
                                   "--ref-charge", "0")
        check("an epoxidation is a constitution change or a partial map, never a species",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] in ("constitution change", "partial map"),
              f"{code} {(doc or {}).get('verdict')} {err!r}")

        ethanol = _smiles_atoms("CCO")
        water = [(element, x + 12.0, y, z)
                 for element, x, y, z in _smiles_atoms("O")]
        _write_xyz(root / "partial_a.xyz", ethanol + water)
        _write_xyz(root / "partial_b.xyz", ethanol)
        code, doc, err = _describe(root, str(root / "partial_a.xyz"), "--charge", "0",
                                   "--ref", str(root / "partial_b.xyz"),
                                   "--ref-charge", "0")
        check("an unmapped fragment reports partial map",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] == "partial map",
              f"{code} {(doc or {}).get('verdict')} {err!r}")
        code, text, err = _text(root, str(root / "partial_a.xyz"), "--charge", "0",
                                "--ref", str(root / "partial_b.xyz"),
                                "--ref-charge", "0")
        check("the text carries one verdict line",
              code == 0 and sum(1 for line in text.splitlines()
                                if line.startswith("verdict  ")) == 1,
              f"{code} {text!r} {err!r}")


def test_describe_verdict_order_and_predicates():
    print("\ndescribe: the fixed order, dehydrogenation and redox")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def compare(a, ca, b, cb):
            _write_xyz(root / "a.xyz", _smiles_atoms(a))
            _write_xyz(root / "b.xyz", _smiles_atoms(b))
            return _describe(root, str(root / "a.xyz"), "--charge", str(ca),
                             "--ref", str(root / "b.xyz"), "--ref-charge", str(cb))

        code, doc, err = compare("C[C@@H](O)C(=O)O", 0, "C[C@H](O)C(=O)[O-]", -1)
        check("a protomer with a changed centre reports the protomer, not constitution",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] == "protomer",
              f"{code} {(doc or {}).get('verdict')} {err!r}")

        code, doc, err = compare("CCO", 0, "CC=O", 0)
        check("a dehydrogenation is a constitution change",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] == "constitution change",
              f"{code} {(doc or {}).get('verdict')} {err!r}")
        code, doc, err = compare("[CH3]", 0, "[CH3+]", 1)
        check("a redox pair (same H, charge changed) is a constitution change",
              code == 0 and doc is not None and doc["verdict"] is not None
              and doc["verdict"]["name"] == "constitution change",
              f"{code} {(doc or {}).get('verdict')} {err!r}")


def test_describe_verdict_compares_handedness_not_cip_labels():
    print("\ndescribe: a CIP label that flips with the substituent is not a stereo change")
    from chemchi.core.diff import _stereo_same

    target = {"atoms": [{"index": i, "element": element, "formal_charge": 0}
                        for i, element in enumerate(("O", "C", "C", "F", "C"))],
              "stereocentres": [{"atom": 1, "cip": "R", "neighbours": [0, 2, 3, 4],
                                 "handedness": 1}]}
    reference = {"atoms": [{"index": i, "element": element, "formal_charge": 0}
                           for i, element in enumerate(("C", "C", "O", "C", "F"))],
                 "stereocentres": [{"atom": 1, "cip": "S", "neighbours": [0, 2, 3, 4],
                                    "handedness": 1}]}
    mapping = {0: 2, 1: 1, 2: 0, 3: 4, 4: 3}
    same, warnings = _stereo_same(target, reference, mapping)
    check("different CIP labels with the same handedness are not a stereo change",
          same is True and warnings == [], f"{same} {warnings}")


def test_describe_verdict_is_null_when_the_bond_orders_are_missing():
    print("\ndescribe: a same-shape pair with no orders cannot get the order-dependent verdicts")
    import tempfile
    from pathlib import Path

    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0), ("H", -1.09, 0.0, 0.0),
             ("H", 0.0, 1.09, 0.0), ("H", 0.0, -1.09, 0.0), ("H", 0.0, 0.0, 1.09)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_xyz(root / "a.xyz", atoms)
        _write_xyz(root / "b.xyz", atoms)
        code, doc, err = _describe(root, str(root / "a.xyz"), "--charge", "1",
                                   "--ref", str(root / "b.xyz"), "--ref-charge", "1")
        check("the verdict is null with a why naming the bond orders",
              code == 0 and doc is not None and doc["verdict"] is None
              and "bond orders" in doc["why"].get("verdict", ""),
              f"{code} {(doc or {}).get('verdict')} {(doc or {}).get('why')} {err!r}")



def test_describe_sites_lists_each_class_once_and_keeps_every_atom():
    print("\ndescribe: one site per symmetry class, its atoms, roles and environment")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "COOC", "peroxide")
        check("the peroxide job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "peroxide")
        check("the document is printed", code == 0 and doc is not None,
              f"{code} {err!r}")
        if doc is None:
            return
        sites = doc["sites"]
        # COOC: C0 O1 O2 C3 then six H. The two O are one class, named 1.
        check("the two peroxide O are one site named by its lowest atom",
              len(sites) == 2 and sites[0]["name"] == 1
              and sites[0]["atoms"] == [1, 2],
              f"{[(site['name'], site['atoms']) for site in sites]}")
        site = sites[0]
        check("the site lists its roles, environments, group and charge",
              site["roles"] == ["electrophile", "H acceptor"]
              and site["environments"] == ["peroxide O", "lone-pair O"]
              and site["group"] == "peroxide" and site["charge"] == 0
              and site["flags"] == [] and site["fukui"] is None,
              f"{site}")
        check("the JSON keeps every atom-role row",
              [(row["atom"], row["role"]) for row in doc["role_atoms"]]
              == [(1, "electrophile"), (2, "electrophile"),
                  (4, "H donor"), (5, "H donor"), (6, "H donor"),
                  (7, "H donor"), (8, "H donor"), (9, "H donor"),
                  (1, "H acceptor"), (2, "H acceptor")],
              f"{doc['role_atoms']}")
        check("heavy atoms with no role are listed in the JSON",
              doc["no_role"] == [0, 3], f"{doc['no_role']}")
        code, text, err = _text(root, "peroxide")
        check("the text names each site once with its roles and group",
              code == 0 and "reacting sites (2)" in text
              and "site 1  atoms 1 2  roles electrophile (peroxide O), "
                  "H acceptor (lone-pair O)  group peroxide  charge 0" in text,
              f"{code} {text!r} {err!r}")


def test_describe_sites_flags_weak_nucleophile_and_h_acceptor_only():
    print("\ndescribe: the flag rule names a weak-only nucleophile and an "
          "H-acceptor-only site, and keeps both in the JSON")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "CC(=O)C", "acetone")
        code, doc, err = _describe(root, "acetone")
        carbonyl = next(site for site in (doc or {}).get("sites", [])
                        if "H acceptor" in site["roles"])
        check("acetone's carbonyl O is H acceptor only, with its reason",
              code == 0 and carbonyl["roles"] == ["H acceptor"]
              and [flag["name"] for flag in carbonyl["flags"]]
              == ["H acceptor only"]
              and carbonyl["flags"][0]["reason"],
              f"{code} {carbonyl} {err!r}")
        check("its two methyl carbons are counted as heavy atoms with no role",
              doc["no_role"] == [0, 3] and doc["headline"]["no_role"] == 2,
              f"{doc['no_role']} {doc['headline']}")

        code, out, err = new_smiles_job(root, "[O-]O", "hoo")
        code, doc, err = _describe(root, "hoo")
        weak = next(site for site in (doc or {}).get("sites", [])
                    if "weak nucleophile" in site["roles"])
        check("the weak nucleophile whose H is an H-donor site carries no flag",
              code == 0 and "strong nucleophile" not in weak["roles"]
              and weak["flags"] == [], f"{code} {weak} {err!r}")
        strong = next(site for site in doc["sites"]
                      if "strong nucleophile" in site["roles"])
        check("the anion is a strong nucleophile with no weak-only flag",
              strong["flags"] == [], f"{strong}")


def test_describe_sites_give_the_on_atom_and_the_region_atoms():
    print("\ndescribe: an H site names the heavy atom it sits on, and every "
          "site names the atoms a region must mark")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "benzyl")
        check("the benzyl alcohol job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "benzyl")
        if doc is None or "on" not in doc["sites"][0]:
            check("the benzylic site carries an on atom and region_atoms", False,
                  f"{code} {doc} {err!r}")
            return
        # OCc1ccccc1: O0, the benzylic C1, the ring C2..C7, then H8 on O,
        # H9 and H10 on C1, and the ring H11..H15.
        hydroxyl = next(site for site in doc["sites"]
                        if site["atoms"] == [8])
        check("the hydroxyl H site sits on the alcohol O",
              code == 0 and hydroxyl["on"] == 0
              and hydroxyl["region_atoms"] == [0], f"{code} {hydroxyl} {err!r}")
        benzylic = next(site for site in doc["sites"] if site["atoms"] == [9, 10])
        check("the benzylic H site reports the benzylic carbon as its on atom",
              benzylic["on"] == 1, f"{benzylic}")
        check("its region_atoms is exactly that carbon",
              benzylic["region_atoms"] == [1], f"{benzylic}")
        check("a heavy site's on atom is null",
              all(site["on"] is None for site in doc["sites"]
                  if site["atoms"] != [8] and site["atoms"] != [9, 10]),
              f"{[(site['name'], site['on']) for site in doc['sites']]}")
        code, text, err = _text(root, "benzyl")
        check("the text prints on and region_atoms for the benzylic H site",
              code == 0 and "site 9  atoms 9 10  roles H donor (benzylic C–H)  "
                            "group none  charge 0  on 1  region_atoms 1" in text,
              f"{code} {text!r} {err!r}")

        code, out, err = new_smiles_job(root, "C1OO1", "dioxirane")
        code, doc, err = _describe(root, "dioxirane")
        electrophile = next(site for site in (doc or {}).get("sites", [])
                            if "electrophile" in site["roles"])
        # C1OO1: the ring C0 and the two O1 O2.
        check("the dioxirane electrophile's region_atoms is the whole ring",
              code == 0 and set(electrophile["region_atoms"]) == {0, 1, 2},
              f"{code} {electrophile} {err!r}")

        code, out, err = new_smiles_job(root, "C1CO1", "epoxide")
        code, doc, err = _describe(root, "epoxide")
        ring_site = next(site for site in (doc or {}).get("sites", [])
                         if "electrophile" in site["roles"])
        # C1CO1: C0, C1 and O2.
        check("an epoxide site's region_atoms is the whole ring",
              code == 0 and sorted(ring_site["region_atoms"]) == [0, 1, 2],
              f"{code} {ring_site} {err!r}")

        code, out, err = new_smiles_job(root, "CCOO", "hydroperoxide")
        code, doc, err = _describe(root, "hydroperoxide")
        # CCOO: C0, C1, O2, O3 with H on O3; the O-H oxygen is site 3.
        hydroxyl = next(site for site in (doc or {}).get("sites", [])
                        if site["atoms"] == [3])
        check("the hydroperoxide O-H oxygen's region_atoms is both O atoms",
              code == 0 and sorted(hydroxyl["region_atoms"]) == [2, 3],
              f"{code} {hydroxyl} {err!r}")


def test_describe_sites_scope_the_weak_nucleophile_flag_to_its_role():
    print("\ndescribe: the weak-nucleophile flag names its role and is left "
          "off a site whose atom carries a transferable H")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for smiles, name in (("CCO", "ethanol"), ("OCc1ccccc1", "benzyl")):
            code, out, err = new_smiles_job(root, smiles, name)
            code, doc, err = _describe(root, name)
            if doc is None:
                check(f"{name} describes", False, f"{code} {err!r}")
                return
            if "on" not in doc["sites"][0]:
                check(f"{name}'s sites carry an on atom", False, f"{doc['sites']}")
                return
            oxygen = next(site for site in doc["sites"]
                          if "weak nucleophile" in site["roles"])
            donor = next(site for site in doc["sites"]
                         if "H donor" in site["roles"]
                         and site["on"] == oxygen["name"])
            check(f"{name}'s O-H oxygen carries no weak-nucleophile flag",
                  code == 0 and oxygen["flags"] == []
                  and "weak nucleophile" in oxygen["roles"],
                  f"{code} {oxygen} {err!r}")
            check(f"{name}'s H-donor site sits on that oxygen",
                  donor["on"] == oxygen["name"], f"{donor} {oxygen}")

        code, out, err = new_smiles_job(root, "COC", "dme")
        code, doc, err = _describe(root, "dme")
        ether = next(site for site in (doc or {}).get("sites", [])
                     if "weak nucleophile" in site["roles"])
        flag = next(flag for flag in ether["flags"]
                    if flag["name"] == "weak nucleophile only")
        check("dimethyl ether's O keeps the flag, which names its role",
              code == 0 and flag["role"] == "weak nucleophile",
              f"{code} {ether} {err!r}")


def test_describe_sites_headline_counts_distinct_sites_per_role():
    print("\ndescribe: the headline carries one count per role and the no-role total")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "COOC", "peroxide")
        code, doc, err = _describe(root, "peroxide")
        expected = {"strong nucleophile": 0, "weak nucleophile": 0,
                    "electrophile": 1, "H donor": 1, "H acceptor": 1,
                    "radical": 0}
        check("the JSON headline counts one class per role",
              code == 0 and doc["headline"]["sites"] == expected
              and doc["headline"]["no_role"] == 2,
              f"{code} {(doc or {}).get('headline')} {err!r}")
        code, text, err = _text(root, "peroxide")
        first = text.splitlines()[0] if text.splitlines() else ""
        check("the first text line names the site total, its role counts and "
              "the heavy atoms with no role",
              code == 0 and first.endswith(
                  "sites 2 (electrophile 1, H donor 1, H acceptor 1)  "
                  "no role 2 heavy atoms"),
              f"{code} {first!r} {err!r}")


def test_describe_sites_fukui_fills_each_site_from_the_stand_in_xtb():
    print("\ndescribe --fukui: each site takes the highest index of its role; "
          "the JSON keeps every atom's values")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        code, out, err = new_smiles_job(root, "COOC", "peroxide")
        check("the peroxide job is written", code == 0, f"{code} {(out + err)!r}")
        # COOC: C0 O1 O2 C3, H4-H9. The two O are electrophiles; atom 2's
        # f(+) is the higher, so its value is the site's index.
        values = [[0.0, 0.0, 0.0] for _ in range(10)]
        values[1] = [0.15, 0.05, 0.0]
        values[2] = [0.31, 0.07, 0.0]
        with _fake_xtb_on_path(binaries, values):
            code, doc, err = _describe(root, "peroxide", "--fukui")
            code2, text, err2 = _text(root, "peroxide", "--fukui")
        site = next(site for site in (doc or {}).get("sites", [])
                    if site["name"] == 1)
        electrophiles = [row for row in (doc or {}).get("role_atoms", [])
                         if row["role"] == "electrophile"]
        check("the site carries its electrophile's highest f(+)",
              code == 0 and site["fukui"] == {"role": "electrophile",
                                              "index": 0.31},
              f"{code} {site} {err!r}")
        check("the per-atom rows keep every atom's index and rank",
              [(row["atom"], row["rank"]) for row in electrophiles]
              == [(2, 1), (1, 2)]
              and abs(electrophiles[1]["index"] - 0.15) < 1e-9,
              f"{electrophiles}")
        check("the Fukui table says GFN2 and is in atom order",
              doc["fukui"]["method"] == "GFN2"
              and len(doc["fukui"]["f_plus"]) == 10
              and abs(doc["fukui"]["f_plus"][2] - 0.31) < 1e-9,
              f"{doc['fukui']}")
        check("the text prints the site's index and the provenance line",
              code2 == 0 and "fukui f(+) 0.310" in text
              and "fukui: GFN2 gas phase, this geometry · bonds: from SMILES" in text,
              f"{code2} {text!r} {err2!r}")


def test_describe_sites_keep_roles_when_the_fukui_indices_are_absent():
    print("\ndescribe --fukui: a failed, missing, timed-out or skipped xtb leaves "
          "the roles in place with a warning")
    import tempfile
    from pathlib import Path

    from chemchi.core import reads as reads_core

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        code, out, err = new_smiles_job(root, "COCCOC", "ether")
        check("the ether job is written", code == 0, f"{code} {(out + err)!r}")
        values = [[0.0, 0.1, 0.05] for _ in range(16)]

        def absent(label, argv, warning):
            code, doc, err = _describe(root, "ether", *argv)
            doc = doc or {}
            h_donors = [row for row in doc.get("role_atoms", [])
                        if row["role"] == "H donor"]
            check(f"{label}: exit 0, roles kept, index and rank null",
                  code == 0 and doc.get("fukui") is None
                  and len(doc.get("sites") or []) > 0
                  and len(h_donors) == 10
                  and all(row["index"] is None and row["rank"] is None
                          for row in doc.get("role_atoms", [])),
                  f"{code} {doc.get('fukui')} {doc.get('site_counts')} {err!r}")
            check(f"{label}: {'a warning says why' if warning else 'a why says it'}",
                  (bool(doc.get("warnings")) and warning in " ".join(doc["warnings"]))
                  if warning else "fukui" in doc.get("why", {}),
                  f"{doc.get('warnings')} {doc.get('why')}")

        with _fake_xtb_on_path(binaries, values, fail=True):
            absent("the stand-in fails", ["--fukui"], "exited with status 1")
        with _fake_xtb_on_path(binaries, values):
            absent("--fukui is off", [], "")
        with _fake_xtb_on_path(binaries, values):
            absent("--xtb /nonexistent", ["--fukui", "--xtb", "/nonexistent"],
                   "is not an executable file")
        saved = reads_core.FUKUI_TIMEOUT_S
        reads_core.FUKUI_TIMEOUT_S = 0.5
        try:
            with _fake_xtb_on_path(binaries, values, hang=True):
                absent("a lowered timeout", ["--fukui"], "did not finish within 0.5 s")
        finally:
            reads_core.FUKUI_TIMEOUT_S = saved


def test_describe_sites_pairs_lists_candidate_forming_pairs():
    print("\ndescribe --pairs: within 4.5 A, not bonded, ring size from the graph, "
          "ranked and capped")
    import math
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        # 3-hydroxypropanoate anion: O0 is the alkoxide, C3 the acyl carbon,
        # O5 the alcohol O. The bond graph has O0-C1-C2-C3, so forming O0-C3
        # closes a 4-membered ring. O5-C3 is already bonded.
        code, out, err = new_smiles_job(root, "[O-]CCC(=O)O", "chain")
        check("the chain job is written", code == 0, f"{code} {(out + err)!r}")
        atoms = read_xyz(root / "chain" / "job.xyz")
        code, doc, err = _describe(root, "chain", "--pairs")
        code2, text, err2 = _text(root, "chain", "--pairs")
        code3, plain, err3 = _text(root, "chain")
        pairs = (doc or {}).get("pairs", [])
        distance = math.dist(atoms[0][1:], atoms[3][1:])
        entry = next((pair for pair in pairs
                      if pair["first"][0] == 0 and pair["second"][0] == 3), None)
        check("a nucleophile and electrophile within the cutoff are one pair, "
              "with the geometry's distance, the 4-membered ring and its sites",
              code == 0 and entry is not None
              and entry["group"] == "nucleophile -> electrophile"
              and abs(entry["distance_a"] - distance) <= 0.01
              and entry["ring_size"] == 4 and entry["distance_informative"] is True
              and entry["kind"] is None and entry["sites"] == [0, 3],
              f"{code} {entry} expected distance {distance} {err!r}")
        check("both groups appear and an already-bonded pair is absent",
              code == 0 and {pair["group"] for pair in pairs}
              == {"nucleophile -> electrophile", "H donor -> H acceptor"}
              and all(not (pair["first"][0] == 5 and pair["second"][0] == 3)
                      for pair in pairs),
              f"{ {pair['group'] for pair in pairs} }")
        check("the text line names both atoms and elements, the distance and "
              "the ring",
              code2 == 0 and f"0 O -> 3 C  {distance:.2f} A  4-membered" in text,
              f"{code2} {[line for line in text.splitlines() if '->' in line]} "
              f"{err2!r}")
        check("without --pairs there is no block and the JSON list is empty",
              code3 == 0 and plain and "forming pairs" not in plain
              and " -> " not in plain and doc is not None
              and _describe(root, "chain")[1]["pairs"] == [],
              f"{code3} {plain!r} {err3!r}")

        code, out, err = new_smiles_job(root, "[O-]CCCCC(=O)O", "long")
        long_atoms = read_xyz(root / "long" / "job.xyz")
        far = math.dist(long_atoms[0][1:], long_atoms[5][1:])
        code2, far_doc, err2 = _describe(root, "long", "--pairs")
        check("a pair beyond 4.5 A is absent",
              code == 0 and code2 == 0 and far > 4.5
              and all(not (pair["first"][0] == 0 and pair["second"][0] == 5)
                      for pair in far_doc["pairs"]),
              f"{code} {code2} {far:.2f} {err2!r}")

        fragments = root / "frag"
        fragments.mkdir()
        coords = [
            ("C", 0.0, 0.0, 0.0), ("H", 0.63, 0.89, 0.0),
            ("H", 0.63, -0.45, 0.77), ("H", 0.63, -0.45, -0.77),
            ("O", -1.42, 0.0, 0.0), ("C", -1.42, 0.0, 3.0),
            ("O", -1.42, 0.0, 4.22), ("H", -0.90, 0.85, 3.45),
            ("H", -0.50, -0.60, 3.20),
        ]
        (fragments / "job.xyz").write_text(
            str(len(coords)) + "\nfragments\n"
            + "\n".join(f"{e} {x} {y} {z}" for e, x, y, z in coords) + "\n")
        (fragments / "job.inp").write_text(
            "# chemchi new: fragments.xyz\n! XTB Opt\n* xyzfile -1 1 job.xyz\n")
        code, frag_doc, err = _describe(root, "frag", "--pairs")
        code2, frag_text, err2 = _text(root, "frag", "--pairs")
        frag_entry = next((pair for pair in (frag_doc or {}).get("pairs", [])
                           if pair["first"][0] == 4 and pair["second"][0] == 5),
                          None)
        check("a pair with no path in the bond graph reads no ring",
              code == 0 and code2 == 0 and frag_entry is not None
              and frag_entry["ring_size"] is None
              and "4 O -> 5 C  3.00 A  no ring" in frag_text,
              f"{code} {code2} {frag_entry} {frag_text!r} {(err + err2)!r}")


def test_describe_sites_pairs_collapse_per_class_and_cap_each_group():
    print("\ndescribe --pairs: one pair per class pair, 12 per group, and the "
          "3-membered block uncapped")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "[O-]CCC(=O)OCCOCCOC", "crowd")
        check("the crowded job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "crowd", "--pairs")
        pairs = (doc or {}).get("pairs", [])
        three = (doc or {}).get("three_membered", [])
        keys = [(pair["group"], tuple(sorted(pair["sites"]))) for pair in pairs]
        check("each class pair appears once, at its shortest distance",
              code == 0 and len(keys) == len(set(keys)), f"{keys}")
        by_group = {}
        for pair in pairs:
            by_group.setdefault(pair["group"], []).append(pair)
        h_pairs = by_group.get("H donor -> H acceptor", [])
        nucleophiles = by_group.get("nucleophile -> electrophile", [])
        check("each group is capped at 12 and ordered by distance then atom",
              len(h_pairs) == 12
              and [(p["distance_a"], p["first"][0], p["second"][0]) for p in h_pairs]
              == sorted((p["distance_a"], p["first"][0], p["second"][0])
                        for p in h_pairs)
              and any(pair["first"][0] == 0 and pair["second"][0] == 3
                      for pair in nucleophiles),
              f"{len(h_pairs)} {by_group}")
        check("every JSON pair carries ring_size and distance_informative, and "
              "the 3-membered block is unranked",
              all("ring_size" in pair and "distance_informative" in pair
                  for pair in pairs + three)
              and all(pair["ring_size"] == 3
                      and pair["distance_informative"] is False
                      and pair["kind"] is not None for pair in three),
              f"{three[:2]}")

        from chemchi.cli import build_parser, subcommands
        from chemchi.cli.commands import describe as describe_command

        parser = build_parser()
        commands = subcommands(parser)
        saved = os.environ.get("COLUMNS")
        os.environ["COLUMNS"] = "90"
        try:
            help_text = commands["describe"].format_help()
        finally:
            if saved is None:
                os.environ.pop("COLUMNS", None)
            else:
                os.environ["COLUMNS"] = saved
        check("the 4.5 A cutoff is a module constant named in --pairs' help",
              describe_command.PAIR_CUTOFF_A == 4.5 and "--pairs" in help_text
              and "4.5" in help_text,
              f"{getattr(describe_command, 'PAIR_CUTOFF_A', None)} "
              f"{[line for line in help_text.splitlines() if '--pairs' in line]}")


def test_describe_sites_three_membered_block_names_the_closure():
    print("\ndescribe --pairs: a pair sharing a bonded neighbour closes a "
          "3-membered ring, unranked, with a kind phrase")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = new_smiles_job(root, "[O-]C(OO)", "peroxol")
        code2, doc, err2 = _describe(root, "peroxol", "--pairs")
        code3, text, err3 = _text(root, "peroxol", "--pairs")
        three = (doc or {}).get("three_membered", [])
        dioxirane = next((pair for pair in three
                          if pair["kind"] is not None
                          and "dioxirane-type" in pair["kind"]), None)
        check("an alkoxide O and a peroxide O on the same C name the "
              "dioxirane-type closure",
              code == 0 and code2 == 0 and dioxirane is not None
              and dioxirane["first"] == [0, "O"]
              and dioxirane["second"] == [2, "O"]
              and dioxirane["kind"]
              == "alkoxide O → peroxide O on the same C (dioxirane-type)",
              f"{code} {code2} {dioxirane} {err2!r}")
        check("the pair is not in the ranked block, and the text has its own block",
              code2 == 0 and all(pair not in (doc or {}).get("pairs", [])
                                 for pair in three)
              and code3 == 0
              and "3-membered closures (not ranked by distance)" in text
              and "(dioxirane-type)" in text,
              f"{code3} {text!r} {err3!r}")

        code, out, err = new_smiles_job(root, "OCc1ccccc1", "benzyl")
        code2, doc, err2 = _describe(root, "benzyl", "--pairs")
        shift = next((pair for pair in (doc or {}).get("three_membered", [])
                      if pair["kind"] is not None and "1,2-H shift" in pair["kind"]),
                     None)
        check("a C-H and an O on the same C name a 1,2-H shift",
              code == 0 and code2 == 0 and shift is not None
              and shift["ring_size"] == 3
              and shift["distance_informative"] is False
              and "on the same C (1,2-H shift)" in shift["kind"],
              f"{code} {code2} {shift} {err2!r}")


def test_describe_sites_perceive_from_the_one_bond_rule_and_the_smiles():
    print("\ndescribe: the reactivity reads the same bonds the constitution does: "
          "the SMILES when it matches, the geometry otherwise")
    import tempfile
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import AllChem

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "from_smiles")
        check("the SMILES job is written", code == 0, f"{code} {(out + err)!r}")
        mol = Chem.AddHs(Chem.MolFromSmiles("OCc1ccccc1"))
        AllChem.EmbedMolecule(mol, randomSeed=7)
        conformer = mol.GetConformer()
        lines = [str(mol.GetNumAtoms()), "benzyl alcohol"]
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            lines.append(f"{atom.GetSymbol()} {position.x!r} {position.y!r} "
                         f"{position.z!r}")
        (root / "benzyl.xyz").write_text("\n".join(lines) + "\n")
        code, out, err = run_chemchi([*describe_cli(root), "new", str(root / "benzyl.xyz"),
                                      "--charge", "0", "--mult", "1",
                                      "--draft", str(root / "from_file"), "--no-focus"])
        check("the FILE job is written", code == 0, f"{code} {(out + err)!r}")
        code, geometry, err = _describe(root, "from_file")
        code2, smiles, err2 = _describe(root, "from_smiles")
        pairs = lambda doc: sorted((row["atom"], row["role"])
                                   for row in doc["role_atoms"])
        check("the FILE job's bonds come from the geometry and its (atom, role) "
              "pairs are the SMILES job's",
              code == 0 and code2 == 0
              and geometry["perception"]["bond_orders"] == "perceived from geometry"
              and geometry["warnings"] == []
              and pairs(geometry) == pairs(smiles),
              f"{code} {code2} {geometry['perception']} {geometry['warnings']} "
              f"{pairs(geometry)} != {pairs(smiles)} {err!r} {err2!r}")

        # A derived job with a slightly displaced geometry still reads its SMILES.
        code, out, err = run_chemchi([*describe_cli(root), "derive", "from_smiles",
                                      "--draft", str(root / "derived"), "--no-focus"])
        atoms = read_xyz(root / "derived" / "job.xyz")
        from chemchi.core.draft import xyz_text
        (root / "derived" / "job.xyz").write_text(
            xyz_text([(element, x + 0.001, y + 0.001, z + 0.001)
                      for element, x, y, z in atoms], "derived"))
        code2, doc, err2 = _describe(root, "derived")
        check("a derived job with a slightly displaced geometry reads its SMILES",
              code == 0 and code2 == 0
              and doc["perception"]["bond_orders"] == "from SMILES"
              and doc["warnings"] == [], f"{code} {code2} {doc} {err2!r}")

        # A permuted atom order disagrees with the SMILES.
        lines = (root / "from_smiles" / "job.xyz").read_text().splitlines()
        head, body = lines[:2], lines[2:]
        body[0], body[1] = body[1], body[0]
        (root / "permuted").mkdir()
        (root / "permuted" / "job.xyz").write_text("\n".join(head + body) + "\n")
        (root / "permuted" / "job.inp").write_text(
            (root / "from_smiles" / "job.inp").read_text())
        code, doc, err = _describe(root, "permuted")
        check("a hand-permuted job disagrees with its SMILES, so the geometry "
              "gives the bonds with a warning",
              code == 0 and doc["perception"]["bond_orders"] == "perceived from geometry"
              and any("elements in order" in warning
                      and "geometry" in warning for warning in doc["warnings"]),
              f"{code} {doc['perception']} {doc['warnings']} {err!r}")

        # Two hydrogens 0.9 A apart: the one H-H exception makes the SMILES agree.
        h2 = root / "h2"
        h2.mkdir()
        (h2 / "job.inp").write_text(
            "# chemchi new: smiles [H][H] · canonical [H][H]\n"
            "! B97-3c\n* xyz 0 1\nH 0 0 0\nH 0.9 0 0\n*\n")
        code, doc, err = _describe(root, "h2")
        check("the one bond rule's H-H exception makes the SMILES's bond the "
              "geometry's",
              code == 0 and doc["perception"]["bond_orders"] == "from SMILES"
              and doc["warnings"] == [], f"{code} {doc} {err!r}")


def test_describe_sites_read_a_smiles_through_every_lineage():
    print("\ndescribe: a SMILES is found through a CREST job, an ORCA child and a "
          "--like draft, and a broken lineage says why not")
    import shutil
    import tempfile
    from pathlib import Path

    def bonds_from(label):
        code, doc, err = _describe(root, label)
        return (code, doc and doc["perception"]["bond_orders"],
                doc and doc["warnings"], err[-200:])

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        made = [new_smiles_job(root, "OCc1ccccc1", "ba"),
                new_smiles_job(root, "OCc1ccccc1", "tmpl",
                               "--keywords", "! r2SCAN-3c Opt")]
        for args in (["derive", "ba", "--crest", "imtd-gc", "--method", "gfn2",
                      "--draft", str(root / "ba-crest"), "--no-focus"],
                     ["derive", "ba-crest", "--keywords", "r2SCAN-3c Opt",
                      "--draft", str(root / "ba-orca"), "--no-focus"],
                     ["derive", "ba", "--like", "tmpl",
                      "--draft", str(root / "ba-like"), "--no-focus"]):
            made.append(run_chemchi([*describe_cli(root), *args]))
        check("the lineage is written", all(code == 0 for code, _, _ in made),
              f"{[(code, (out + err)[-120:]) for code, out, err in made if code]}")

        got = bonds_from("ba-crest")
        check("a CREST job of a new --smiles draft reads its parent's SMILES, "
              "and says its ensemble is not there yet",
              got[0] == 0 and got[1] == "from SMILES"
              and got[2] == ["no finished ensemble (crest_conformers.xyz): its "
                             "input geometry is described"],
              f"{got}")
        got = bonds_from("ba-orca")
        check("an ORCA job derived from a CREST child of a SMILES draft reads it",
              got[0] == 0 and got[1] == "from SMILES" and got[2] == [], f"{got}")
        got = bonds_from("ba-like")
        check("a --like draft of a SMILES draft reads the SMILES",
              got[0] == 0 and got[1] == "from SMILES" and got[2] == [], f"{got}")

        shutil.rmtree(root / "ba")
        for label in ("ba-crest", "ba-orca", "ba-like"):
            got = bonds_from(label)
            check(f"{label}: with ba gone the bonds come from the geometry, and a "
                  "warning names ba",
                  got[0] == 0 and got[1] == "perceived from geometry"
                  and any("ba" in warning and "geometry" in warning
                          for warning in got[2] or []), f"{got}")


def test_describe_sites_follow_the_protomer_and_the_aromatic_roles():
    print("\ndescribe: nucleophiles split by protomer, anionic peroxide O, and the "
          "aromatic ring roles survive the move")
    import tempfile
    from pathlib import Path

    cases = [
        ("CCO", "O", {"weak nucleophile"}, {"strong nucleophile"}),
        ("CC[O-]", "O", {"strong nucleophile"}, {"weak nucleophile"}),
        ("CN", "N", {"strong nucleophile"}, {"weak nucleophile"}),
        ("COC", "O", {"weak nucleophile"}, {"strong nucleophile"}),
        ("CCS", "S", {"strong nucleophile"}, {"weak nucleophile"}),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        for n, (smiles, element, must, must_not) in enumerate(cases):
            code, out, err = new_smiles_job(root, smiles, f"n{n}")
            code2, doc, err2 = _describe(root, f"n{n}")
            rows = (doc or {}).get("role_atoms", [])
            by_atom = {}
            element_of = {}
            for row in rows:
                by_atom.setdefault(row["atom"], set()).add(row["role"])
                element_of[row["atom"]] = row["element"]
            found = [atom for atom, roles in by_atom.items()
                     if element_of[atom] == element
                     and roles & {"strong nucleophile", "weak nucleophile"}]
            have = by_atom[found[0]] if found else set()
            check(f"{smiles}: the {element} is {' and '.join(sorted(must))} and "
                  f"not {' or '.join(sorted(must_not))}",
                  code == 0 and code2 == 0 and bool(found)
                  and must <= have and not (must_not & have),
                  f"{code} {code2} {by_atom} {(err + err2)!r}")

        code, out, err = new_smiles_job(root, "[O-]O", "hoo")
        code2, doc, err2 = _describe(root, "hoo")
        by_atom = {}
        for row in (doc or {}).get("role_atoms", []):
            by_atom.setdefault(row["atom"], set()).add(row["role"])
        check("the anion O is a strong nucleophile; the other O is an electrophile",
              code == 0 and code2 == 0
              and "strong nucleophile" in by_atom.get(0, set())
              and "electrophile" not in by_atom.get(0, set())
              and "electrophile" in by_atom.get(1, set()),
              f"{code} {code2} {by_atom} {(err + err2)!r}")

        # Aromatic N, O and S roles, an acidic N-H, and activated rings.
        aromatic = [
            ("c1ccncc1", {3: {"H acceptor", "strong nucleophile"}}, {}),
            ("[H]n1cccc1", {0: {"H donor"}},
             {1: {"H acceptor", "strong nucleophile"}}),
            ("c1cc[nH+]cc1", {}, {3: {"H acceptor", "strong nucleophile"}}),
            ("o1cccc1", {0: {"H acceptor"}}, {}),
            ("s1cccc1", {0: {"H acceptor"}}, {}),
        ]
        for n, (smiles, must, must_not) in enumerate(aromatic):
            code, out, err = new_smiles_job(root, smiles, f"r{n}")
            code2, doc, err2 = _describe(root, f"r{n}")
            rows = (doc or {}).get("role_atoms", [])
            have = {atom: {row["role"] for row in rows if row["atom"] == atom}
                    for atom in {*must, *must_not}}
            check(f"{smiles}: the named roles are present and the excluded absent",
                  code == 0 and code2 == 0
                  and all(roles <= have[atom] for atom, roles in must.items())
                  and all(not (roles & have[atom]) for atom, roles in must_not.items()),
                  f"{code} {code2} {have} {(err + err2)!r}")
        activated = [("COc1cccs1", [2, 3, 4, 5]), ("Nc1ccco1", [1, 2, 3, 4]),
                     ("COc1ccccc1", [2, 3, 4, 5, 6, 7]), ("c1ccsc1", [])]
        for n, (smiles, expected) in enumerate(activated):
            code, out, err = new_smiles_job(root, smiles, f"a{n}")
            code2, doc, err2 = _describe(root, f"a{n}")
            found = sorted(row["atom"] for row in (doc or {}).get("role_atoms", [])
                           if row["environment"] == "activated aromatic C")
            check(f"{smiles}: the activated aromatic C are {expected}",
                  code == 0 and code2 == 0 and found == expected,
                  f"{code} {code2} {found} {(err + err2)!r}")

        # Dimethyl dioxirane: both ring O are electrophiles, in one class.
        code, out, err = new_smiles_job(root, "CC1(C)OO1", "dmdo")
        code2, doc, err2 = _describe(root, "dmdo")
        electrophiles = [row for row in (doc or {}).get("role_atoms", [])
                         if row["role"] == "electrophile"]
        check("DMDO's two ring O are electrophiles of one site",
              code == 0 and code2 == 0
              and sorted(row["atom"] for row in electrophiles) == [3, 4]
              and len({row["class"] for row in electrophiles}) == 1,
              f"{code} {code2} {electrophiles} {(err + err2)!r}")
        check("DMDO is rigid",
              doc["flexibility"] == {"rotatable_bonds": 0, "flexible_rings": [],
                                     "rigid": True}, f"{doc['flexibility']}")


def test_describe_sites_are_null_when_the_bonds_cannot_be_perceived():
    print("\ndescribe: a metal complex whose bond orders fail keeps the Fukui "
          "table and nulls the roles with a why")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries = base / "root", base / "bin"
        root.mkdir()
        job = root / "pdcl4"
        job.mkdir()
        (job / "job.xyz").write_text(
            "5\n\nPd 0 0 0\nCl 2.3 0 0\nCl -2.3 0 0\n"
            "Cl 0 2.3 0\nCl 0 -2.3 0\n")
        (job / "job.inp").write_text(
            "# chemchi new: pdcl4.xyz\n! XTB Opt\n* xyzfile -2 1 job.xyz\n")
        values = [[0.1, 0.2, 0.3] for _ in range(5)]
        with _fake_xtb_on_path(binaries, values):
            code, doc, err = _describe(root, "pdcl4", "--fukui")
            code2, text, err2 = _text(root, "pdcl4", "--fukui")
        check("exit 0 with sites, role rows and flexibility null, saying why",
              code == 0 and doc["sites"] is None and doc["role_atoms"] == []
              and doc["no_role"] is None and doc["flexibility"] is None
              and "sites" in doc["why"] and "flexibility" in doc["why"]
              and any("has no valences defined" in warning
                      for warning in doc["warnings"]),
              f"{code} {doc} {err!r}")
        check("the Fukui indices are still given",
              doc["fukui"] is not None and doc["fukui"]["method"] == "GFN2"
              and len(doc["fukui"]["f_plus"]) == 5
              and abs(doc["fukui"]["f_plus"][0] - 0.1) < 1e-9,
              f"{doc['fukui']}")
        check("the text says the sites are null and carries the warning",
              code2 == 0 and "reacting sites" in text and "null" in text
              and "warning:" in text and "no valences defined" in text,
              f"{code2} {text!r} {err2!r}")


def test_describe_sites_leave_the_root_and_its_temporary_folder_clean():
    print("\ndescribe --fukui: the root is untouched and the temporary folder is "
          "deleted")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root, binaries, scratch = base / "root", base / "bin", base / "scratch"
        root.mkdir()
        scratch.mkdir()
        code, out, err = new_smiles_job(root, "OCc1ccccc1", "benzyl")
        check("the job is written", code == 0, f"{code} {(out + err)!r}")
        before = sorted((str(path.relative_to(root)), path.stat().st_mtime_ns,
                         path.stat().st_size)
                        for path in root.rglob("*") if path.is_file())
        saved_env = os.environ.get("TMPDIR")
        saved_tempdir = tempfile.tempdir
        os.environ["TMPDIR"] = str(scratch)
        tempfile.tempdir = str(scratch)
        try:
            with _fake_xtb_on_path(binaries, [[0.0, 0.0, 0.0] for _ in range(16)]):
                code, out, err = _text(root, "benzyl", "--fukui")
        finally:
            tempfile.tempdir = saved_tempdir
            if saved_env is None:
                os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = saved_env
        after = sorted((str(path.relative_to(root)), path.stat().st_mtime_ns,
                        path.stat().st_size)
                       for path in root.rglob("*") if path.is_file())
        check("describe exits 0 and the root's files and mtimes are unchanged",
              code == 0 and before == after, f"{code} {before} != {after} {err!r}")
        check("TMPDIR is empty afterwards: the temporary folder is gone",
              list(scratch.iterdir()) == [], f"{list(scratch.iterdir())}")


def test_describe_sites_skip_the_class_search_when_no_row_needs_it():
    print("\ndescribe: a large molecule with no role does not pay for the orbit "
          "search")
    import tempfile
    import time
    from pathlib import Path

    from rdkit import Chem
    from rdkit.Chem import AllChem

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        mol = Chem.AddHs(Chem.MolFromSmiles("C" * 60))
        AllChem.EmbedMolecule(mol, randomSeed=7)
        conformer = mol.GetConformer()
        lines = [str(mol.GetNumAtoms()), "big alkane"]
        for atom in mol.GetAtoms():
            position = conformer.GetAtomPosition(atom.GetIdx())
            lines.append(f"{atom.GetSymbol()} {position.x!r} {position.y!r} "
                         f"{position.z!r}")
        (root / "big.xyz").write_text("\n".join(lines) + "\n")
        code, out, err = run_chemchi([*describe_cli(root), "new", str(root / "big.xyz"),
                                      "--charge", "0", "--mult", "1",
                                      "--draft", str(root / "big"), "--no-focus"])
        start = time.monotonic()
        code2, doc, err2 = _describe(root, "big")
        elapsed = time.monotonic() - start
        check("a 182-atom alkane's job is written and describes with no site",
              code == 0 and code2 == 0 and doc is not None
              and doc["atom_count"] == 182 and doc["sites"] == []
              and doc["role_atoms"] == [] and elapsed < 15.0,
              f"{code} {code2} {elapsed:.1f} s {doc and doc.get('sites')} "
              f"{(err + err2)!r}")


def test_describe_sites_text_lists_classes_and_says_when_there_is_none():
    print("\ndescribe: the text lists classes, not atoms, and says there is no "
          "candidate")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        code, out, err = new_smiles_job(root, "COCCOC", "ether")
        check("the COCCOC job is written", code == 0, f"{code} {(out + err)!r}")
        code, doc, err = _describe(root, "ether")
        code2, text, err2 = _text(root, "ether")
        h_donors = [row for row in (doc or {}).get("role_atoms", [])
                    if row["role"] == "H donor"]
        sites = [site for site in (doc or {}).get("sites", [])
                 if "H donor" in site["roles"]]
        check("--json keeps all 10 H donor atoms but the text lists their classes",
              code == 0 and code2 == 0 and len(h_donors) == 10
              and [row["atom"] for row in h_donors] == list(range(6, 16))
              and len(sites) == 2
              and sum(len(site["atoms"]) for site in sites) == 10
              and "site 6  atoms 6 7 8 13 14 15" in text,
              f"{code} {code2} {len(h_donors)} {sites} {err!r} {err2!r}")

        code, out, err = new_smiles_job(root, "C", "methane")
        code2, doc, err2 = _describe(root, "methane")
        code3, text, err3 = _text(root, "methane")
        check("methane has no candidate: an empty sites list, the line, and exit 0",
              code == 0 and code2 == 0 and code3 == 0 and doc["sites"] == []
              and doc["role_atoms"] == [] and doc["no_role"] == [0]
              and "no candidate reacting atoms" in text,
              f"{code} {code2} {code3} {doc} {text!r} {err3!r}")



def test_describe_sites_keep_aromatic_electrophiles_and_ring_flexibility():
    print("\ndescribe: an electron-poor ring's leaving-group C stays an "
          "electrophile, and flexibility tells the rings apart")
    import tempfile
    from pathlib import Path

    cases = [("Clc1ccc([N+](=O)[O-])s1", 1), ("Clc1nccs1", 1),
             ("Clc1ccccn1", 1), ("Clc1ccc([N+](=O)[O-])cc1", 1),
             ("Clc1ccc[nH]1", None), ("Clc1cccn1C", None),
             ("Clc1ccccc1", None)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        for n, (smiles, expected) in enumerate(cases):
            code, out, err = new_smiles_job(root, smiles, f"e{n}")
            code2, doc, err2 = _describe(root, f"e{n}")
            found = [row["atom"] for row in (doc or {}).get("role_atoms", [])
                     if row["role"] == "electrophile"
                     and row["environment"] == "aromatic C bearing a leaving group"]
            check(f"{smiles}: the aromatic electrophile is "
                  f"{'atom %d' % expected if expected is not None else 'absent'}",
                  code == 0 and code2 == 0
                  and found == ([expected] if expected is not None else []),
                  f"{code} {code2} {found} {(err + err2)!r}")

        code, out, err = new_smiles_job(root, "C1CCCCC1", "cyclohexane")
        code2, doc, err2 = _describe(root, "cyclohexane")
        check("cyclohexane has 0 rotatable bonds, one six-atom flexible ring, "
              "and is not rigid",
              code == 0 and code2 == 0
              and doc["flexibility"] == {"rotatable_bonds": 0,
                                         "flexible_rings": [[0, 1, 2, 3, 4, 5]],
                                         "rigid": False},
              f"{code} {code2} {doc['flexibility']} {err2!r}")
        code, out, err = new_smiles_job(root, "O=C1C=CC(=O)C=C1", "benzoquinone")
        code2, doc, err2 = _describe(root, "benzoquinone")
        check("benzoquinone has no sp3 ring atom, so it is rigid",
              code == 0 and code2 == 0
              and doc["flexibility"] == {"rotatable_bonds": 0,
                                         "flexible_rings": [], "rigid": True},
              f"{code} {code2} {doc['flexibility']} {err2!r}")



def test_describe_summarises_a_crest_ensemble_by_species():
    print("\ndescribe: a CREST ensemble without --point is its species, by "
          "fixed-H InChIKey plus charge, with no energy")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames = [("[OH2+]CC", -10.0), ("C[OH+]C", -10.1),
                  ("CC=[OH+]", -9.4), ("[OH2+]CC", -10.2),
                  ("C[OH+]C", -10.3), ("CC=[OH+]", -9.6)]
        _crest_ensemble(root, "screen", "protonate", 0, "CCO", frames)
        code, doc, err = _describe(root, "screen")
        groups = (doc or {}).get("ensemble", {}).get("groups", [])
        check("the six points make three species, in lowest-point order",
              code == 0 and len(groups) == 3
              and [group["points"] for group in groups]
              == [[1, 4], [2, 5], [3, 6]], f"{code} {groups} {err!r}")
        check("each group is one fixed-H identity at the runtype's charge",
              code == 0 and len({group["identity"] for group in groups}) == 3
              and all(group["charge"] == 1 for group in groups)
              and [group["headline"]["formula"] for group in groups]
              == ["C2H7O", "C2H7O", "C2H5O"],
              f"{code} {[(g['identity'], g['headline']) for g in groups]} {err!r}")
        check("the charge is inferred from the protonate runtype",
              doc["charge"] == 1 and doc["charge_source"] == "inferred from runtype",
              f"{doc['charge']} {doc['charge_source']}")
        code, text, err = _text(root, "screen")
        check("the text names the species, their points and a representative "
              "headline",
              code == 0 and "3 species in 6 points  protonated.xyz" in text
              and "group 1  points 1 4  C2H7O  charge +1" in text
              and "group 3  points 3 6  C2H5O  charge +1" in text,
              f"{code} {text!r} {err!r}")
        check("no energy appears in the text or the JSON",
              "energy" not in json.dumps(doc).lower()
              and "energy" not in text.lower()
              and "Eh" not in text and "kcal" not in text,
              f"{[key for key in doc if 'energy' in key.lower()]} {text!r}")

        code2, pointed, err2 = _describe(root, "screen", "--point", "4")
        check("a group's point number is one --point accepts",
              code2 == 0 and pointed["ensemble"] is None
              and pointed["point"] is not None
              and pointed["formula"] == "C2H7O",
              f"{code2} {pointed and pointed.get('ensemble')} "
              f"{pointed and pointed.get('point')} {err2!r}")

        code3, compared, err3 = _describe(root, "screen", "--ref", "screen")
        verdicts = [group["verdict"] for group in
                    (compared or {}).get("ensemble", {}).get("groups", [])]
        check("with --ref every group carries a verdict, and protonated ethanol "
              "is a protomer of the input",
              code3 == 0 and len(verdicts) == 3
              and all(verdict is not None for verdict in verdicts)
              and any(verdict["name"] == "protomer" for verdict in verdicts),
              f"{code3} {verdicts} {err3!r}")


def test_describe_ensemble_groups_carry_their_verdict_against_the_reference():
    print("\ndescribe --ref: each ensemble group carries its own verdict, and "
          "the standard InChIKey does not separate tautomers")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames = [("CC(=O)N", -10.0), ("CC(O)=N", -10.1),
                  ("CC(=O)N", -10.2)]
        _crest_ensemble(root, "tauto", "tautomerize", 0, "CC(=O)N", frames)
        code, doc, err = _describe(root, "tauto", "--ref", "tauto")
        groups = (doc or {}).get("ensemble", {}).get("groups", [])
        check("the acetamide and acetimidic acid frames are two species",
              code == 0 and [group["points"] for group in groups]
              == [[1, 3], [2]], f"{code} {groups} {err!r}")
        check("the standard InChIKeys are equal and the fixed-H ones differ",
              len(groups) == 2 and groups[0]["inchikey"] == groups[1]["inchikey"]
              and groups[0]["identity"] != groups[1]["identity"],
              f"{[(g['inchikey'], g['identity']) for g in groups]}")
        check("the unchanged structure is same species and the other a tautomer",
              len(groups) == 2
              and groups[0]["verdict"] is not None
              and groups[0]["verdict"]["name"] == "same species"
              and groups[1]["verdict"] is not None
              and groups[1]["verdict"]["name"] == "tautomer",
              f"{[(g['points'], g['verdict']) for g in groups]}")
        check("the top-level verdict is null with a why naming the groups",
              doc["verdict"] is None
              and "ensemble" in doc["why"].get("verdict", ""),
              f"{doc['verdict']} {doc['why']}")
        code, text, err = _text(root, "tauto", "--ref", "tauto")
        check("the text prints each group's verdict",
              code == 0 and "verdict  same species" in text
              and "verdict  tautomer" in text,
              f"{code} {text!r} {err!r}")


def test_describe_describes_a_non_crest_multi_point_job_by_default():
    print("\ndescribe: an IRC without --point describes its default geometry, "
          "not an ensemble")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        irc_tree(root / "irc")
        code, doc, err = _describe(root, "irc")
        check("the IRC prints one structure and no ensemble",
              code == 0 and doc is not None and doc["ensemble"] is None
              and doc["atom_count"] > 0 and doc["formula"],
              f"{code} {doc and doc.get('ensemble')} {err!r}")
        check("its document says no ensemble was read",
              "ensemble" not in doc["why"], f"{doc['why']}")


def test_describe_describes_the_input_when_a_crest_ensemble_is_missing():
    print("\ndescribe: a CREST job with no ensemble file yet describes its input "
          "geometry with a warning")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _crest_ensemble(root, "running", "protonate", 0, "CCO",
                        [("[OH2+]CC", -10.0)])
        (root / "running" / "protonated.xyz").unlink()
        code, doc, err = _describe(root, "running")
        check("it describes the input geometry and says the ensemble is absent",
              code == 0 and doc["ensemble"] is None
              and doc["headline"]["formula"] == "C2H6O"
              and any("no finished ensemble" in warning and "protonated.xyz" in warning
                      and "input geometry" in warning
                      for warning in doc["warnings"]),
              f"{code} {doc and doc.get('headline')} "
              f"{doc and doc.get('warnings')} {err!r}")


def test_describe_does_not_summarise_an_unfinished_crest_ensemble():
    print("\ndescribe: a killed CREST run's leftover file is not its ensemble")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _crest_ensemble(root, "killed", "protonate", 0, "CCO",
                        [("[OH2+]CC", -10.0)])
        (root / "killed" / "job.out").write_text(
            "Conformer-Rotamer Ensemble Sampling Tool\n"
            "Command line input:\n"
            " $ crest job.toml\n")
        code, doc, err = _describe(root, "killed")
        check("it describes the input geometry, because no ensemble finished",
              code == 0 and doc is not None and doc["ensemble"] is None
              and doc["headline"]["formula"] == "C2H6O"
              and any("no finished ensemble" in warning
                      and "protonated.xyz" in warning
                      and "input geometry" in warning
                      for warning in doc["warnings"]),
              f"{code} {doc and doc.get('headline')} "
              f"{doc and doc.get('ensemble')} {doc and doc.get('warnings')} {err!r}")
        code, out, err = _text(root, "killed", "--point", "1")
        check("a leftover point the summary would have listed is not addressable",
              code == 2 and "finished CREST ensemble" in err,
              f"{code} {out!r} {err!r}")


def test_describe_smarts_applies_to_an_ensemble():
    print("\ndescribe: --smarts runs on an ensemble's frames, and a bad pattern "
          "is refused")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _crest_ensemble(root, "screen", "conformers", 0, "CCO",
                        [("CCO", -10.0), ("CCO", -10.1)])
        code, doc, err = _describe(root, "screen", "--smarts", "[OX2H]")
        check("the pattern's matches are reported for the ensemble",
              code == 0 and doc is not None
              and doc["your_patterns"] == [{"smarts": "[OX2H]",
                                             "matches": [[2]]}],
              f"{code} {(doc or {}).get('your_patterns')} {err!r}")
        code2, pointed, err2 = _describe(root, "screen", "--point", "1",
                                         "--smarts", "[OX2H]")
        check("the ensemble's answer is the point's answer",
              code2 == 0 and pointed is not None
              and pointed["your_patterns"] == doc["your_patterns"],
              f"{code2} {(pointed or {}).get('your_patterns')} {err2!r}")
        code, out, err = _text(root, "screen", "--smarts", "C[")
        check("an invalid pattern on the ensemble exits 2 and names it",
              code == 2 and "C[" in err and "SMARTS" in err,
              f"{code} {out!r} {err!r}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_describe_is_registered_with_help_arguments_and_a_matrix_row",
    "test_describe_headline_holds_formula_charge_fragments_and_rings",
    "test_describe_lists_rings_with_size_and_atoms",
    "test_describe_smiles_forms_and_both_inchikeys",
    "test_describe_reports_cip_stereocentres_and_no_confident_flat_centre",
    "test_describe_prints_every_objective_primitive",
    "test_describe_prints_the_perception_route_and_rdkit_version",
    "test_describe_uses_the_one_bond_rule",
    "test_describe_warns_of_a_pair_near_the_bond_cutoff",
    "test_describe_keeps_connectivity_facts_when_bond_orders_fail",
    "test_describe_resolves_the_charge_and_multiplicity",
    "test_describe_reads_a_crest_runtype_charge",
    "test_describe_addresses_jobs_files_points_and_steps",
    "test_describe_warns_of_the_forms_to_doubt",
    "test_describe_prints_the_same_json_key_set_in_every_case",
    "test_describe_caps_the_text_at_max_lines",
    "test_describe_numbers_atoms_from_zero",
    "test_describe_catalogue_table_matches_the_spec",
    "test_describe_catalogue_matches_each_row_and_its_negative",
    "test_describe_catalogue_resolves_overlapping_matches",
    "test_describe_prints_groups_and_says_the_catalogue_is_not_exhaustive",
    "test_describe_smarts_lists_every_match_and_refuses_a_bad_pattern",
    "test_describe_groups_are_null_when_bond_orders_fail_but_smarts_still_runs",
    "test_describe_atom_order_reads_both_directions_and_refuses_malformed",
    "test_describe_maps_one_jobs_frames_by_identity_and_two_jobs_by_graph",
    "test_describe_maps_a_crest_product_through_the_atom_order",
    "test_describe_diffs_pent_4_en_1_ol_and_2_methyltetrahydrofuran",
    "test_describe_marks_a_bridging_proton_ambiguous_and_a_symmetry_tie",
    "test_describe_lists_an_unmapped_fragment_and_an_unmapped_bond",
    "test_describe_mcs_timeout_says_so_and_returns_a_partial_map",
    "test_describe_reference_addressing_charge_and_numbering",
    "test_describe_marks_every_named_atom_with_its_reference_number",
    "test_describe_connectivity_diff_when_bond_orders_fail",
    "test_the_diff_reader_imports_no_rdkit",
    "test_describe_verdict_is_one_of_the_seven",
    "test_describe_verdict_order_and_predicates",
    "test_describe_verdict_compares_handedness_not_cip_labels",
    "test_describe_verdict_is_null_when_the_bond_orders_are_missing",
    "test_describe_sites_lists_each_class_once_and_keeps_every_atom",
    "test_describe_sites_flags_weak_nucleophile_and_h_acceptor_only",
    "test_describe_sites_give_the_on_atom_and_the_region_atoms",
    "test_describe_sites_scope_the_weak_nucleophile_flag_to_its_role",
    "test_describe_sites_headline_counts_distinct_sites_per_role",
    "test_describe_sites_fukui_fills_each_site_from_the_stand_in_xtb",
    "test_describe_sites_keep_roles_when_the_fukui_indices_are_absent",
    "test_describe_sites_pairs_lists_candidate_forming_pairs",
    "test_describe_sites_pairs_collapse_per_class_and_cap_each_group",
    "test_describe_sites_three_membered_block_names_the_closure",
    "test_describe_sites_perceive_from_the_one_bond_rule_and_the_smiles",
    "test_describe_sites_read_a_smiles_through_every_lineage",
    "test_describe_sites_follow_the_protomer_and_the_aromatic_roles",
    "test_describe_sites_are_null_when_the_bonds_cannot_be_perceived",
    "test_describe_sites_leave_the_root_and_its_temporary_folder_clean",
    "test_describe_sites_skip_the_class_search_when_no_row_needs_it",
    "test_describe_sites_text_lists_classes_and_says_when_there_is_none",
    "test_describe_sites_keep_aromatic_electrophiles_and_ring_flexibility",
    "test_describe_summarises_a_crest_ensemble_by_species",
    "test_describe_ensemble_groups_carry_their_verdict_against_the_reference",
    "test_describe_describes_a_non_crest_multi_point_job_by_default",
    "test_describe_describes_the_input_when_a_crest_ensemble_is_missing",
    "test_describe_does_not_summarise_an_unfinished_crest_ensemble",
    "test_describe_smarts_applies_to_an_ensemble",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
