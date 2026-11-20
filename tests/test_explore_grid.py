"""The Coordinate grid: a Candidate's Drivers and Consequences, its axes,
its product region, the bottleneck path that gives its TS guess, and the
planned and run grid through the command seam."""
import json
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
    _explore_entry,
    _heavy_pair_atoms,
    _route_env,
    _route_folder,
    _route_prepare,
    _two_heavy_entry,
    bench_pair_at,
    bench_ts,
    explore_route,
    run_json,
)

from chemchi.core import explore_grid
from chemchi.core import explore_shared as exshared
from chemchi.core.geometry import COVALENT_RADII


def _covalent(first, second):
    return COVALENT_RADII[first] + COVALENT_RADII[second]


# --------------------------------------------------------------------------
# Classification: one form per test, expected Drivers written by hand.
# --------------------------------------------------------------------------
def test_classification_h_transfer_has_the_heavy_and_h_formed_bonds():
    print("\nclassification: a transferred H and its heavy partner are the Drivers")
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
             ("O", 3.0, 0.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "broken"},
               {"bond": [0, 2], "kind": "formed"},
               {"bond": [1, 2], "kind": "formed"}]
    found = explore_grid.classify(changes, atoms)
    drivers = [tuple(driver["bond"]) for driver in found["drivers"]]
    check("the O insertion drives C-O and the transferred H's O-H",
          drivers == [(0, 2), (1, 2)]
          and [driver["hydrogen"] for driver in found["drivers"]] == [False, True],
          f"{found['drivers']}")
    check("the broken C-H is a Consequence, not a Driver",
          [(change["bond"], change["kind"]) for change in found["consequences"]]
          == [([0, 1], "broken")],
          f"{found['consequences']}")


def test_classification_two_formed_heavy_bonds_are_both_drivers():
    print("\nclassification: a cycloaddition drives both formed heavy bonds")
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 3.0, 0.0, 0.0),
             ("C", 0.0, 3.0, 0.0), ("C", 3.0, 3.0, 0.0)]
    changes = [{"bond": [0, 2], "kind": "formed"},
               {"bond": [1, 3], "kind": "formed"}]
    found = explore_grid.classify(changes, atoms)
    check("both formed heavy bonds are Drivers",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 2), (1, 3)] and not found["consequences"],
          f"{found}")


def test_classification_one_formed_bond_is_the_only_driver():
    print("\nclassification: one formed bond is one Driver")
    atoms = [("C", 0.0, 0.0, 0.0), ("O", 3.0, 0.0, 0.0)]
    found = explore_grid.classify([{"bond": [0, 1], "kind": "formed"}], atoms)
    check("the one formed bond is the Driver",
          [tuple(driver["bond"]) for driver in found["drivers"]] == [(0, 1)]
          and not found["consequences"], f"{found}")


def test_classification_keeps_the_two_largest_changes():
    print("\nclassification: three formed heavy bonds keep the two with the "
          "largest pose-to-target change, and the plan can name the third")
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 3.0, 0.0, 0.0),
             ("C", 0.0, 2.5, 0.0), ("C", 0.0, 0.0, 2.0)]
    changes = [{"bond": [0, 1], "kind": "formed"},
               {"bond": [0, 2], "kind": "formed"},
               {"bond": [0, 3], "kind": "formed"}]
    found = explore_grid.classify(changes, atoms)
    check("the two largest changes are kept, the smallest becomes a Consequence",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 1), (0, 2)]
          and [(change["bond"], change["kind"]) for change in found["consequences"]]
          == [([0, 3], "formed")],
          f"{found}")


def test_classification_a_dissociation_drives_the_broken_bond_to_one_point_six():
    print("\nclassification: with no formed bond the largest broken heavy bond "
          "is a Driver to 1.6 x its covalent sum")
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0)]
    found = explore_grid.classify([{"bond": [0, 1], "kind": "broken"}], atoms)
    driver = found["drivers"][0]
    check("the broken C-C is the Driver",
          tuple(driver["bond"]) == (0, 1) and driver["kind"] == "broken",
          f"{found['drivers']}")
    check("its target is 1.6 x the covalent sum",
          math.isclose(driver["target"], 1.6 * _covalent("C", "C")),
          f"{driver['target']} against {1.6 * _covalent('C', 'C')}")


def test_classification_serves_one_molecule_and_two_partners():
    print("\nclassification: the same rule classifies a one-molecule set")
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
             ("O", 3.0, 0.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "broken"},
               {"bond": [0, 2], "kind": "formed"},
               {"bond": [1, 2], "kind": "formed"}]
    found = explore_grid.classify(changes, atoms)
    check("the H transfer still drives the heavy and H formed bonds",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 2), (1, 2)], f"{found['drivers']}")


def test_a_driver_is_formed_at_its_axis_end_or_within_the_bond_limit():
    print("\ndriver formed: the approach axis ends past the bond rule's limit")
    end = 1.72
    axis = {"atoms": [0, 1], "kind": "approach", "begin": 1.60,
            "end": end, "points": 2, "driver": 0}
    check("the axis end counts as formed even though it is past the rule's limit",
          explore_grid.satisfied(axis, 1, ["C", "O"])
          and end > 1.2 * _covalent("C", "O"),
          f"{end} against {1.2 * _covalent('C', 'O')}")
    check("a point inside the bond limit is formed too",
          explore_grid.satisfied(axis, 0, ["C", "O"]),
          f"{explore_grid.axis_value(axis, 0)}")


# --------------------------------------------------------------------------
# The bottleneck path and the guess.
# --------------------------------------------------------------------------
def test_bottleneck_takes_the_longer_lower_max_route():
    print("\nbottleneck: the lower-max route wins even when it is longer")
    energies = [[0, 1, 9, 9],
                [1, 2, 9, 9],
                [9, 2, 2, 1],
                [9, 9, 2, 0]]
    found = explore_grid.guess(energies, {(3, 3)})
    check("the guess is the lower route's maximum, 2",
          found is not None and found["energy"] == 2
          and max(energies[row][column]
                  for row, column in found["path"]) == 2,
          f"{found}")
    check("the route is longer than the direct high one",
          found is not None and len(found["path"]) > 4, f"{found}")


def test_bottleneck_a_cliff_gives_the_last_point_before_it():
    print("\nbottleneck: a cliff is not crossed when the product region ends before it")
    energies = [[0, 1, 2, 10, 0]]
    found = explore_grid.guess(energies, {(0, 2)})
    check("the guess is the point before the cliff",
          found is not None and found["point"] == (0, 2)
          and found["energy"] == 2, f"{found}")


def test_bottleneck_with_no_product_region_gives_no_peak():
    print("\nbottleneck: no product region gives no guess")
    check("there is no path, so no guess",
          explore_grid.guess([[0, 1], [1, 2]], set()) is None)


def test_bottleneck_with_the_pose_as_the_highest_gives_no_peak():
    print("\nbottleneck: a surface whose highest point is the pose gives no guess")
    check("the pose is the maximum, so the grid gives no peak",
          explore_grid.guess([[5]], {(0, 0)}) is None)


# --------------------------------------------------------------------------
# The plan, the run and the ceiling.
# --------------------------------------------------------------------------
def _plan_json(root, folder, standins, xtb, *extra):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "explore", str(folder), "--plan", "--solvent", "none",
                     "--orca", str(standins["orca"]),
                     "--xtb", str(xtb), "--crest", str(standins["crest"]),
                     "--cores", "1", *extra])


def test_plan_writes_grids_and_shares_one_by_its_drivers():
    print("\nplan: one grid per (pose, Driver list), answered by the "
          "higher-ranked Candidate, with the worst-case point count")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root,
            [{"rank": 1, "entry": _explore_entry(True),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
             {"rank": 2, "entry": _explore_entry(True),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        grid = plan["grids"][0]
        check("two Candidates with the same Drivers from one pose share one grid",
              len(plan["grids"]) == 1 and grid["answer"] == 1,
              f"{[(item['name'], item['answer']) for item in plan['grids']]}")
        check("the grid names its Drivers and axes",
              grid["drivers"] == [[0, 5]] and grid["axes"][0]["kind"] == "approach"
              and grid["axes"][0]["begin"] == 2.0,
              f"{grid}")
        check("the planned axis runs to the covalent sum + 0.3 A",
              math.isclose(grid["axes"][0]["end"], 1.82, abs_tol=1e-9),
              f"{grid['axes'][0]['end']}")
        check("there is no scans or nested_bound key",
              "scans" not in plan and "nested_bound" not in plan,
              f"{sorted(plan)}")
        code, doc, err = _plan_json(root, folder, standins, xtb)
        check("--plan --json carries grids, worst_case_points and no charged keys",
              code == 0 and doc is not None
              and doc["grids"] and doc["worst_case_points"] == 2
              and "scans" not in doc and "nested_bound" not in doc
              and "charged_skipped" not in doc,
              f"{code} {doc and sorted(doc)} {err[-300:]}")
        code, out, err = explore_route(
            root, folder, "--plan", "--solvent", "none",
            "--orca", str(standins["orca"]), "--xtb", str(xtb),
            "--crest", str(standins["crest"]), "--cores", "1")
        check("the text states the grid count and worst-case points",
              code == 0 and "grids: 1 \u00b7 worst-case points 2" in out,
              f"{code} {out[-400:]} {err[-200:]}")


def test_ts_starts_from_the_bottleneck_point_and_records_the_guess_start():
    print("\nts: the TS-active input starts from the grid's guess")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        grid = plan["grids"][0]
        modes = {exshared.scan_folder_name(grid): "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        folder_path = folder / "scans" / exshared.scan_folder_name(grid)
        guess = (folder_path / "ts-active" / "guess.xyz").read_text()
        record = (folder_path / "pass.json")
        check("the route runs and starts TS-active from the grid's guess",
              code == 0 and guess.splitlines()[1] == "the grid's guess"
              and "TS_Active_Atoms { 0 5 } end"
              in (folder_path / "ts-active" / "job.inp").read_text(),
              f"{code} {guess.splitlines()[:2]} {(out + err)[-400:]}")
        check("a converging guess records start guess in pass.json",
              record.is_file()
              and json.loads(record.read_text()).get("start") == "guess",
              f"{record.read_text() if record.is_file() else 'absent'}")


def test_a_failed_ts_active_retries_once_from_the_next_path_point():
    print("\nts: a failed TS-active retries once from the next point on the "
          "product side and records start retry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        modes = {name: "interior",
                 **{f"{name}/row-{index}": "first" for index in range(19)}}
        modes[f"{name}/row-9"] = "retry"
        prepared = _route_prepare(root, folder, plan, modes)
        bench_ts(prepared, f"scans/{name}/ts-active-retry", bench_pair_at(1.60),
                 imaginary=(-150.0,))
        (prepared / "scans" / name / "ts-active-retry" / "job.hess").write_text(
            "$hessian\n$end\n")
        saved = os.environ.get("CHEMCHI_TEST_FAIL")
        os.environ["CHEMCHI_TEST_FAIL"] = f"scans/{name}/ts-active"
        try:
            with _route_env(root, folder, prepared, modes):
                code, out, err = explore_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_FAIL", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL"] = saved
        retry = folder / "scans" / name / "ts-active-retry"
        record = folder / "scans" / name / "pass.json"
        check("the retry folder exists and the pass names start retry",
              retry.is_dir() and record.is_file()
              and json.loads(record.read_text()).get("start") == "retry",
              f"{retry.exists()} {record.read_text() if record.is_file() else ''} "
              f"{(out + err)[-400:]}")


def _row_folders(folder, name):
    return sorted(path.name for path in (folder / "scans" / name).glob("row-*")
                  if path.is_dir())


def test_early_stop_runs_no_row_after_the_stopping_row():
    print("\nearly stop: a row wholly above E_stop stops the grid, and the "
          "counts are reported")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        modes = {name: "last", f"{name}/row-0": "last",
                 f"{name}/row-1": "high", f"{name}/row-2": "last"}
        prepared = root / "prepared"
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        rows = _row_folders(folder, name)
        record = json.loads((folder / "scans" / name / "grid.json").read_text())
        check("only the rows before the stopping row ran",
              rows == ["row-0", "row-1"], f"{rows}")
        check("grid.json reports the computed and not-computed points",
              record["computed"] == 4 and record["not_computed"] >= 2,
              f"{record['computed']} {record['not_computed']}")
        code, doc, err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--status"])
        facts = (doc or {}).get("grids") or []
        check("--status reports the same counts",
              code == 0 and facts and facts[0]["computed"] == 4
              and facts[0]["not_computed"] >= 2,
              f"{code} {facts} {err[-200:]}")


def test_raising_the_ceiling_runs_only_the_not_computed_rows():
    print("\nceiling: raising it on a stopped grid runs only its not-computed rows")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]),
            )
        # The fixture plans at 150; lower the plan's ceiling to 40 so a row
        # above E_stop = 90 stops the grid.
        path = folder / "plan.json"
        document = json.loads(path.read_text())
        document["ceiling"] = 40.0
        path.write_text(json.dumps(document, indent=1) + "\n")
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        modes = {name: "last", f"{name}/row-0": "last",
                 f"{name}/row-1": "high", f"{name}/row-2": "last"}
        prepared = root / "prepared"
        calls = root / "route-xtb-calls.log"
        with _route_env(root, folder, prepared, modes):
            explore_route(root, folder, "--ts", "--orca", str(standins["orca"]),
                          "--xtb", str(xtb), "--crest", str(standins["crest"]),
                          "--cores", "1")
        before = [line for line in calls.read_text().splitlines()
                  if f"scans/{name}/row-" in line] if calls.is_file() else []
        rows_before = _row_folders(folder, name)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(
                root, folder, "--ts", "--ceiling", "5000",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        after = [line for line in calls.read_text().splitlines()
                 if f"scans/{name}/row-" in line] if calls.is_file() else []
        rows_after = _row_folders(folder, name)
        new_rows = sorted(set(rows_after) - set(rows_before))
        check("raising the ceiling runs only the rows that were not computed",
              code == 0 and set(new_rows) == {f"row-{index}"
                                              for index in range(2, 19)}
              and len(after) - len(before) == len(new_rows),
              f"{rows_before} -> {rows_after} {len(before)}->{len(after)} "
              f"{(out + err)[-400:]}")


def test_old_plan_schema_makes_ts_name_plan_and_plan_replaces_it():
    print("\nold plan: --ts exits 2 naming --plan, and --plan replaces it with grids")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        path = folder / "plan.json"
        old = json.loads(path.read_text())
        old["schema"] = 6
        old["scans"] = []
        old["nested_bound"] = 0
        path.write_text(json.dumps(old, indent=1) + "\n")
        before = path.read_text()
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        text = (out + err).strip()
        check("--ts refuses the schema-6 plan and names --plan",
              code == 2 and "plan.json is schema 6, not 7" in text
              and "--plan" in text, f"{code} {text[-400:]}")
        check("--ts leaves the old plan in place",
              path.read_text() == before, f"{path.read_text()[:100]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(
                root, folder, "--plan", "--solvent", "none",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        written = json.loads(path.read_text())
        check("--plan replaces the old plan with schema 7 grids",
              code == 0 and written["schema"] == 7 and "grids" in written
              and "scans" not in written and "nested_bound" not in written,
              f"{code} {written.get('schema')} {sorted(written)}")


def test_charged_concerted_is_an_unknown_option():
    print("\nflags: --charged-concerted is gone")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        code, out, err = explore_route(root, folder, "--plan",
                                       "--charged-concerted")
        check("--charged-concerted exits 2 as an unknown option",
              code == 2 and "unrecognized arguments: --charged-concerted" in err,
              f"{code} {err[-300:]}")


def test_the_old_scan_kinds_are_gone_from_the_package():
    print("\nsource: no old scan kind, nested bound or charged-concerted remains")
    import re
    from pathlib import Path

    pattern = re.compile(r"proton.?transfer scan|nested scan|concerted scan|"
                         r"one-bond scan|nested_bound|charged_concerted",
                         re.IGNORECASE)
    hits = []
    for path in Path("src/chemchi").rglob("*.py"):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if pattern.search(line):
                hits.append(f"{path}:{number}: {line.strip()}")
    check("the package holds none of the old names", not hits, f"{hits[:10]}")


BLACK_BOX_TESTS = [
    "test_plan_writes_grids_and_shares_one_by_its_drivers",
    "test_ts_starts_from_the_bottleneck_point_and_records_the_guess_start",
    "test_a_failed_ts_active_retries_once_from_the_next_path_point",
    "test_early_stop_runs_no_row_after_the_stopping_row",
    "test_raising_the_ceiling_runs_only_the_not_computed_rows",
    "test_old_plan_schema_makes_ts_name_plan_and_plan_replaces_it",
    "test_charged_concerted_is_an_unknown_option",
]

SLOW_TESTS = []

TESTS = [
    "test_classification_h_transfer_has_the_heavy_and_h_formed_bonds",
    "test_classification_two_formed_heavy_bonds_are_both_drivers",
    "test_classification_one_formed_bond_is_the_only_driver",
    "test_classification_keeps_the_two_largest_changes",
    "test_classification_a_dissociation_drives_the_broken_bond_to_one_point_six",
    "test_classification_serves_one_molecule_and_two_partners",
    "test_a_driver_is_formed_at_its_axis_end_or_within_the_bond_limit",
    "test_bottleneck_takes_the_longer_lower_max_route",
    "test_bottleneck_a_cliff_gives_the_last_point_before_it",
    "test_bottleneck_with_no_product_region_gives_no_peak",
    "test_bottleneck_with_the_pose_as_the_highest_gives_no_peak",
    "test_plan_writes_grids_and_shares_one_by_its_drivers",
    "test_ts_starts_from_the_bottleneck_point_and_records_the_guess_start",
    "test_a_failed_ts_active_retries_once_from_the_next_path_point",
    "test_early_stop_runs_no_row_after_the_stopping_row",
    "test_raising_the_ceiling_runs_only_the_not_computed_rows",
    "test_old_plan_schema_makes_ts_name_plan_and_plan_replaces_it",
    "test_charged_concerted_is_an_unknown_option",
    "test_the_old_scan_kinds_are_gone_from_the_package",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
