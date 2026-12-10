"""The Coordinate grid: a Candidate's Drivers and Consequences, its axes,
its product region, the bottleneck path that gives its TS guess, and the
planned and run grid through the command seam."""
import contextlib
import json
import math
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    _explore_entry,
    attempt_section,
    record_section,
    _finish_scan,
    _flexible_route_folder,
    _heavy_pair_atoms,
    _route_env,
    _route_folder,
    _route_prepare,
    _one_proton_entry,
    _proton_entry,
    _two_heavy_entry,
    _two_proton_entry,
    bench_arm_standins,
    bench_frame,
    bench_irc10,
    bench_pair_atoms,
    bench_pair_at,
    pot_step_route,
    one_molecule_plan,
    one_molecule_rigid_folder,
    route_xtb,
    run_json,
    candidates_doc,
    plan_doc,
    write_candidates_doc,
    write_plan_doc,
)

from chemchi.core import pot_grid
from chemchi.core import pot_records as exrecords
from chemchi.core import pot_step_route as exroute


@contextlib.contextmanager
def _single_approach_end():
    """Plan with the single-approach end distance. A double-approach grid
    ends closer, which gives each axis more than `COARSE_MIN_POINTS` points,
    so it always runs the coarse pass; the tests planning under this drive
    the row path of a 2D grid of at most 7x7 points with the same
    two-heavy-bond fixture."""
    from unittest import mock

    with mock.patch.object(pot_grid, "DOUBLE_APPROACH_EXTRA",
                           pot_grid.APPROACH_EXTRA):
        yield


def _row_path_route_folder(*args, **kwargs):
    """`_route_folder` planned under `_single_approach_end`."""
    with _single_approach_end():
        return _route_folder(*args, **kwargs)
from chemchi.core import pot_runtime as exruntime
from chemchi.core import pot_shared as exshared
from chemchi.core import pot_status as exstatus
from chemchi.core.geometry import COVALENT_RADII


def _covalent(first, second):
    return COVALENT_RADII[first] + COVALENT_RADII[second]

def test_a_donor_never_ends_past_the_start_h_acceptor_distance():
    print("\nclassification: a donor whose broken target lies past the start's "
          "H...acceptor distance ends at that distance")
    # O-H 0.97 A, H...O 1.40 A: the O-H broken target, 1.6 x (0.66 + 0.31)
    # = 1.552 A, is past 1.40 A, so the donor ends at 1.40 A.
    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.97, 0.0, 0.0),
             ("O", 2.37, 0.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "broken"},
               {"bond": [1, 2], "kind": "formed"}]
    hydrogen = pot_grid.classify(changes, atoms)["drivers"][0]
    check("the donor ends at the start's H...O, 1.40 A",
          hydrogen["hydrogen"] and math.isclose(hydrogen["donor"]["end"], 1.40),
          f"{hydrogen}")


def test_an_h_h_donor_keeps_the_start_h_acceptor_end():
    print("\nclassification: H2 adding across a centre keeps each H's donor "
          "end at the start's H...acceptor distance")
    # Si with H2 2.62 A away: both H form a bond to Si and the H-H breaks, so
    # each H is a Transferred hydrogen whose donor is the other H. Its broken
    # target, 1.6 x (0.31 + 0.31) = 0.992 A, would stop the H-H stretching
    # where the insertion needs it long.
    atoms = [("Si", 0.0, 0.0, 0.0), ("H", 2.62, 0.37, 0.0),
             ("H", 2.62, -0.37, 0.0)]
    changes = [{"bond": [0, 1], "kind": "formed"},
               {"bond": [0, 2], "kind": "formed"},
               {"bond": [1, 2], "kind": "broken"}]
    drivers = pot_grid.classify(changes, atoms)["drivers"]
    ends = [(driver["donor"]["end"], math.dist(atoms[driver["bond"][0]][1:],
                                               atoms[driver["bond"][1]][1:]))
            for driver in drivers if driver.get("donor")]
    check("every H Driver's donor ends at its start's H...Si distance",
          ends and all(math.isclose(end, start) for end, start in ends),
          f"{drivers}")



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
    found = pot_grid.classify(changes, atoms)
    drivers = [tuple(driver["bond"]) for driver in found["drivers"]]
    check("the O insertion drives C-O and the transferred H's O-H",
          drivers == [(0, 2), (1, 2)]
          and [driver["hydrogen"] for driver in found["drivers"]] == [False, True],
          f"{found['drivers']}")
    check("the broken C-H is the H Driver's donor, so it is no Consequence",
          found["consequences"] == [], f"{found['consequences']}")
    hydrogen = found["drivers"][1]
    # The C-H's broken target, from the Cordero radii: 1.6 x (0.76 + 0.31)
    # = 1.712 A, inside the start's H...O of 1.91 A.
    check("the donor pair runs from the start's C-H to its broken target",
          hydrogen["donor"]["atoms"] == [0, 1]
          and math.isclose(hydrogen["donor"]["begin"], 1.09)
          and math.isclose(hydrogen["donor"]["end"], 1.712),
          f"{hydrogen['donor']}")
    check("the heavy Driver has no donor",
          "donor" not in found["drivers"][0], f"{found['drivers'][0]}")


def test_a_dropped_hydrogen_driver_leaves_its_donor_bond_a_consequence():
    print("\nclassification: only a kept Driver's donor bond leaves the "
          "Consequences")
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
             ("H", 0.0, 1.09, 0.0), ("H", 0.0, 0.0, 1.09),
             ("C", 3.0, 0.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "broken"},
               {"bond": [0, 2], "kind": "broken"},
               {"bond": [0, 3], "kind": "broken"},
               {"bond": [1, 4], "kind": "formed"},
               {"bond": [2, 4], "kind": "formed"},
               {"bond": [3, 4], "kind": "formed"}]
    found = pot_grid.classify(changes, atoms)
    kept = {tuple(driver["donor"]["atoms"]) for driver in found["drivers"]}
    left = {tuple(change["bond"]) for change in found["consequences"]}
    check("two hydrogens are Drivers and the third's two changes are Consequences",
          len(found["drivers"]) == 2 and len(kept) == 2
          and not kept & left and len(left) == 2,
          f"{found}")


def test_classification_an_h_h_bond_formed_by_two_transferred_hydrogens_is_one_driver():
    print("\nclassification: H2 release drives its H-H bond once")
    # Formaldehyde losing H2: both C-H bonds break and H-H forms, so both
    # hydrogens are transferred and both name the one H-H bond.
    atoms = [("C", 0.0, 0.0, 0.0), ("O", -1.2, 0.0, 0.0),
             ("H", 0.6, 0.9, 0.0), ("H", 0.6, -0.9, 0.0)]
    changes = [{"bond": [0, 2], "kind": "broken"},
               {"bond": [0, 3], "kind": "broken"},
               {"bond": [2, 3], "kind": "formed"}]
    found = pot_grid.classify(changes, atoms)
    drivers = [tuple(driver["bond"]) for driver in found["drivers"]]
    check("the H-H bond is the one Driver, never twice", drivers == [(2, 3)],
          f"{found['drivers']}")


def test_classification_two_formed_heavy_bonds_are_both_drivers():
    print("\nclassification: a cycloaddition drives both formed heavy bonds")
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 3.0, 0.0, 0.0),
             ("C", 0.0, 3.0, 0.0), ("C", 3.0, 3.0, 0.0)]
    changes = [{"bond": [0, 2], "kind": "formed"},
               {"bond": [1, 3], "kind": "formed"}]
    found = pot_grid.classify(changes, atoms)
    check("both formed heavy bonds are Drivers",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 2), (1, 3)] and not found["consequences"],
          f"{found}")


def test_classification_one_formed_bond_is_the_only_driver():
    print("\nclassification: one formed bond is one Driver")
    atoms = [("C", 0.0, 0.0, 0.0), ("O", 3.0, 0.0, 0.0)]
    found = pot_grid.classify([{"bond": [0, 1], "kind": "formed"}], atoms)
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
    found = pot_grid.classify(changes, atoms)
    check("the two largest changes are kept, the smallest becomes a Consequence",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 1), (0, 2)]
          and [(change["bond"], change["kind"]) for change in found["consequences"]]
          == [([0, 3], "formed")],
          f"{found}")


def test_classification_keeps_two_heavy_drivers_over_a_larger_hydrogen_one():
    print("\nclassification: two heavy formed bonds and a transferred H keep "
          "the heavy pair, the H relaxing along the grid")
    atoms = [("C", 0.0, 0.0, 0.0), ("O", 2.0, 0.0, 0.0),
             ("C", 0.0, 5.0, 0.0), ("O", 2.0, 5.0, 0.0),
             ("H", 0.97, 10.0, 0.0), ("O", 0.0, 10.0, 0.0),
             ("O", 4.5, 10.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "formed"},
               {"bond": [2, 3], "kind": "formed"},
               {"bond": [4, 5], "kind": "broken"},
               {"bond": [4, 6], "kind": "formed"}]
    found = pot_grid.classify(changes, atoms)
    check("the heavy formed bonds are the Drivers, the H transfer Consequences",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 1), (2, 3)]
          and sorted(change["bond"] for change in found["consequences"])
          == [[4, 5], [4, 6]],
          f"{found}")


def test_classification_a_dissociation_drives_the_broken_bond_to_one_point_six():
    print("\nclassification: with no formed bond the largest broken heavy bond "
          "is a Driver to 1.6 x its covalent sum")
    atoms = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0)]
    found = pot_grid.classify([{"bond": [0, 1], "kind": "broken"}], atoms)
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
    found = pot_grid.classify(changes, atoms)
    check("the H transfer still drives the heavy and H formed bonds",
          [tuple(driver["bond"]) for driver in found["drivers"]]
          == [(0, 2), (1, 2)], f"{found['drivers']}")


def test_a_driver_is_formed_at_its_axis_end_or_within_the_bond_limit():
    print("\ndriver formed: the approach axis ends past the bond rule's limit")
    end = 1.72
    axis = {"atoms": [0, 1], "kind": "approach", "begin": 1.60,
            "end": end, "points": 2, "driver": 0}

    def frame(distance):
        return [("C", 0.0, 0.0, 0.0), ("O", distance, 0.0, 0.0)]

    check("the axis end counts as formed even though it is past the rule's limit",
          pot_grid.satisfied_on(axis, frame(end), ["C", "O"])
          and end > 1.2 * _covalent("C", "O"),
          f"{end} against {1.2 * _covalent('C', 'O')}")
    check("a geometry inside the bond limit is formed too",
          pot_grid.satisfied_on(axis, frame(1.60), ["C", "O"]),
          f"{pot_grid.axis_value(axis, 0)}")
    check("a geometry past both the end and the limit is not formed",
          not pot_grid.satisfied_on(axis, frame(1.80), ["C", "O"]),
          "1.80")


# --------------------------------------------------------------------------
# The bottleneck path and the guess.
# --------------------------------------------------------------------------
def test_bottleneck_takes_the_longer_lower_max_route():
    print("\nbottleneck: the lower-max route wins even when it is longer")
    energies = [[0, 1, 9, 9],
                [1, 2, 9, 9],
                [9, 2, 2, 1],
                [9, 9, 2, 0]]
    found = next(iter(pot_grid.guesses(energies, {(3, 3)}, limit=1)), None)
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
    found = next(iter(pot_grid.guesses(energies, {(0, 2)}, limit=1)), None)
    check("the guess is the point before the cliff",
          found is not None and found["point"] == (0, 2)
          and found["energy"] == 2, f"{found}")


def test_bottleneck_with_no_product_region_gives_no_peak():
    print("\nbottleneck: no product region gives no guess")
    check("there is no path, so no guess",
          not pot_grid.guesses([[0, 1], [1, 2]], set(), limit=1))


def test_bottleneck_with_the_pose_as_the_highest_gives_no_peak():
    print("\nbottleneck: a surface whose highest point is the pose gives no guess")
    check("the pose is the maximum, so the grid gives no peak",
          not pot_grid.guesses([[5]], {(0, 0)}, limit=1))


def test_guesses_cross_a_second_ridge_and_stop_above_the_ceiling():
    print("\nguesses: a two-door wall gives two crosses, and a guess above "
          "the ceiling ends the list")
    # Row 2 is a wall; its two doors are (2, 1) at 5 and (2, 3) at 8. The
    # lowest path crosses at 5, and blocking that guess leaves the 8 door.
    energies = [[0, 0, 0, 0, 0],
                [0, 0, 0, 0, 0],
                [9, 5, 9, 8, 9],
                [0, 0, 0, 0, 0],
                [0, 0, 0, 0, 0]]
    found = pot_grid.guesses(energies, {(4, 4)})
    check("guess 1 is the lower door's highest point",
          [guess["point"] for guess in found] == [(2, 1), (2, 3)]
          and [guess["energy"] for guess in found] == [5, 8],
          f"{[(guess['point'], guess['energy']) for guess in found]}")
    check("the first guess is not above a ceiling it is under",
          [guess["above_ceiling"] for guess in found] == [False, False],
          f"{found}")
    found = pot_grid.guesses(energies, {(4, 4)},
                                 above=lambda energy: energy >= 8)
    check("a guess above the ceiling ends the list",
          [guess["point"] for guess in found] == [(2, 1), (2, 3)]
          and [guess["above_ceiling"] for guess in found] == [False, True],
          f"{[(guess['point'], guess['above_ceiling']) for guess in found]}")
    found = pot_grid.guesses([[0, 5, 0]], {(0, 2)})
    check("one narrow pass gives one guess",
          [guess["point"] for guess in found] == [(0, 1)], f"{found}")


# --------------------------------------------------------------------------
# The plan, the run and the ceiling.
# --------------------------------------------------------------------------
def _plan_json(root, folder, standins, xtb, *extra):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "pot", "ts", str(folder), "--plan-only", "--solvent", "none",
                     "--orca", str(standins["orca"]),
                     "--xtb", str(xtb), "--crest", str(standins["crest"]),
                     "--cores", "1", *extra])


def test_plan_writes_one_grid_per_start_with_the_worst_case_point_count():
    print("\nplan: one grid per (start, Driver list), each its Candidate's own, "
          "with the worst-case point count")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root,
            [{"rank": 1, "entry": _explore_entry(True),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
             {"rank": 2, "entry": _explore_entry(False),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        grid = plan["grids"][0]
        check("two Candidates with the same Drivers have a grid each, from "
              "their own starts",
              len(plan["grids"]) == 2
              and [item["answer"] for item in plan["grids"]] == [1, 2]
              and len({item["start"] for item in plan["grids"]}) == 2
              and plan["grids"][0]["drivers"] == plan["grids"][1]["drivers"],
              f"{[(item['name'], item['answer']) for item in plan['grids']]}")
        # The forming pair is placed at its covalent sum + 1.2 A and the axis
        # ends 0.3 A past the covalent sum, both written here from the radii.
        begin = _covalent("C", "C") + 1.2
        end = _covalent("C", "C") + 0.3
        check("the grid names its Drivers and axes, from the Aligned EC's "
              "forming distance to the covalent sum + 0.3 A",
              grid["drivers"] == [[0, 5]] and grid["axes"][0]["kind"] == "approach"
              and math.isclose(grid["axes"][0]["begin"], begin, abs_tol=0.05)
              and math.isclose(grid["axes"][0]["end"], end, abs_tol=1e-9)
              and grid["axes"][0]["points"] == 7,
              f"{grid['axes']}")
        check("there is no scans or nested_bound key",
              "scans" not in plan and "nested_bound" not in plan,
              f"{sorted(plan)}")
        code, doc, err = _plan_json(root, folder, standins, xtb, "--every-candidate")
        check("--plan --json carries grids, worst_case_points and no charged keys",
              code == 0 and doc is not None
              and len(doc["grids"]) == 2 and doc["worst_case_points"] == 14
              and "scans" not in doc and "nested_bound" not in doc
              and "charged_skipped" not in doc,
              f"{code} {doc and sorted(doc)} {err[-300:]}")
        code, out, err = pot_step_route(
            root, folder, "--plan", "--solvent", "none",
            "--orca", str(standins["orca"]), "--xtb", str(xtb),
            "--crest", str(standins["crest"]), "--cores", "1", "--every-candidate")
        check("the text states the grid count and worst-case points",
              code == 0 and "grids: 2 \u00b7 worst-case points 14" in out,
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
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        folder_path = folder / "grids" / exshared.scan_folder_name(grid)
        guess = (folder_path / "full" / "guess.xyz").read_text()
        record = record_section(folder_path, "pass")
        inp = (folder_path / "full" / "job.inp").read_text()
        check("the route runs and starts full OptTS directly from the grid's guess",
              code == 0 and guess.splitlines()[1] == "the grid's guess"
              and not (folder_path / "ts-active").exists()
              and f"MaxIter {exroute.FULL_MAX_ITER}" in inp and "Recalc_Hess 40" in inp,
              f"{code} {guess.splitlines()[:2]} {inp} {(out + err)[-400:]}")
        check("a converging guess records start guess in its grid record's pass",
              record is not None and record.get("start") == "guess",
              f"{record}")


def _unconverged_full_out(geometries):
    """An ORCA full OptTS that ran out of cycles: one cycle per (atoms, RMS
    gradient), cycle 1's table without its Energy change row, and no
    convergence line."""
    out = []
    for cycle, (atoms, rms) in enumerate(geometries, 1):
        out.append(f"         *                GEOMETRY OPTIMIZATION CYCLE  {cycle:>2}"
                   "            *\nCARTESIAN COORDINATES (ANGSTROEM)\n"
                   "---------------------------------\n"
                   + "\n".join(f"  {el:<2}  {x:12.6f}  {y:12.6f}  {z:12.6f}"
                               for el, x, y, z in atoms) + "\n")
        # About 50 kJ/mol above the route's -20.0 Eh reference, as a saddle
        # sits; a run below the reference reads as collapsed and is not retried.
        out.append(f"FINAL SINGLE POINT ENERGY     {-19.98 + cycle * 1e-4:.9f}")
        if cycle > 1:
            out.append("          Energy change      -0.0000100000   0.0000050000      NO")
        out.append(f"          RMS gradient        {rms:.10f}   0.0001000000      NO")
        out.append("          MAX gradient        0.0090000000   0.0003000000      NO")
        out.append("          RMS step            0.0100000000   0.0020000000      NO")
        out.append("          MAX step            0.0500000000   0.0040000000      NO")
    out.append("The optimization has not yet converged - more geometry cycles are needed")
    out.append("                             ****ORCA TERMINATED NORMALLY****")
    return "\n".join(out) + "\n"


def _retry_run(root, unconverged_exists=False):
    """A one-grid route whose first full OptTS runs out of cycles over three
    cycles, the second with the lowest RMS gradient; its retry converges."""
    folder, plan, standins, xtb = _route_folder(
        root, [{"rank": 1, "entry": _explore_entry(False),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[bench_pair_at(2.0)])
    grid = plan["grids"][0]
    name = exshared.scan_folder_name(grid)
    modes = {name: "interior"}
    prepared = _route_prepare(root, folder, plan, modes)
    cycles = [(bench_pair_at(1.70), 0.003), (bench_pair_at(1.60), 0.001),
              (bench_pair_at(1.50), 0.002)]
    (prepared / "grids" / name / "full" / "unconverged.out").write_text(
        _unconverged_full_out(cycles))
    if unconverged_exists:
        (folder / "grids" / name / "full-unconverged").mkdir(parents=True)
    with _route_env(root, folder, prepared, modes):
        code, out, err = pot_step_route(
            root, folder, "--ts", "--orca", str(standins["orca"]),
            "--xtb", str(xtb), "--crest", str(standins["crest"]),
            "--cores", "1")
    return folder / "grids" / name, code, out + err


def test_an_unconverged_full_optts_retries_once_from_its_lowest_gradient_geometry():
    print("\nts: a full OptTS that runs out of cycles runs once more from the "
          "cycle with the lowest RMS gradient, recomputing its Hessian every 20")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base, code, text = _retry_run(Path(tmp))
        first = base / "full-unconverged" / "job.inp"
        retry = base / "full" / "job.inp"
        check("the first full OptTS recomputes its Hessian every 40 cycles and "
              "steps aside as full-unconverged",
              code == 0 and first.is_file() and "Recalc_Hess 40" in first.read_text(),
              f"{code} {text[-400:]}")
        check("the retry caps at 100 cycles and recomputes Hessian every 40",
              retry.is_file() and "MaxIter 100" in retry.read_text()
              and "Recalc_Hess 40" in retry.read_text(),
              retry.read_text() if retry.is_file() else "absent")
        guess = (base / "full" / "guess.xyz").read_text().splitlines()
        wanted = bench_pair_at(1.60)
        rows = [line.split() for line in guess[2:2 + len(wanted)]]
        check("the retry starts from cycle 2's geometry, the lowest gradient, "
              "not the last",
              len(rows) == len(wanted)
              and all(math.isclose(float(row[1]), atom[1], abs_tol=1e-5)
                      for row, atom in zip(rows, wanted)), f"{guess[:4]}")
        check("the converged retry passes the gate",
              record_section(base, "pass") is not None, text[-300:])


def test_a_spent_retry_is_not_run_again():
    print("\nts: a grid whose full-unconverged folder already stands runs no "
          "second retry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base, code, text = _retry_run(Path(tmp), unconverged_exists=True)
        full = base / "full" / "job.inp"
        check("full/ holds the first run, unconverged, and no pass",
              full.is_file() and "Recalc_Hess 40" in full.read_text()
              and record_section(base, "pass") is None, f"{code} {text[-300:]}")
        check("the standing full-unconverged folder holds nothing new",
              not any((base / "full-unconverged").iterdir()),
              f"{list((base / 'full-unconverged').iterdir())}")


def test_the_lowest_gradient_geometry_reads_every_cycle():
    print("\nts: the lowest-gradient geometry is read from every cycle, cycle "
          "1's included, and none from an output without cycles")
    # Internal: the restart frame's choice is one function the route calls;
    # the route test above shows it reaches the retry.
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "job.out"
        out.write_text(_unconverged_full_out(
            [(bench_pair_at(1.70), 0.0005), (bench_pair_at(1.60), 0.001)]))
        found = exroute.lowest_gradient_geometry(out)
        check("cycle 1, whose table has no Energy change row, is the lowest",
              found and math.isclose(found[0][1], bench_pair_at(1.70)[0][1])
              and math.isclose(found[-1][1], bench_pair_at(1.70)[-1][1]),
              f"{found[:2]}")
        out.write_text("****ORCA TERMINATED NORMALLY****\n")
        check("an output with no cycle gives none",
              exroute.lowest_gradient_geometry(out) == [], "")


def test_failed_optts_attempts_cap_at_two_while_irc_step_asides_keep_going():
    print("\nattempts: failed OptTS attempts cap at 2 while IRC step-asides stay exempt")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        outer, inner = grid["axes"][0], grid["axes"][1]
        energies = {name: [-20.001] * outer["points"]}
        for row in range(outer["points"]):
            values = [-20.001] * inner["points"]
            if row == 5:
                values = [-19.90] * inner["points"]
                for column, energy in ((1, -19.99), (3, -19.98), (5, -19.97)):
                    values[column] = energy
            energies[f"{name}/row-{row}"] = values
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        saved = os.environ.get("CHEMCHI_TEST_FAIL")
        os.environ["CHEMCHI_TEST_FAIL"] = f"grids/{name}/full"
        try:
            with _scan_energies(root, energies):
                with _route_env(root, folder, prepared, modes):
                    code, out, err = pot_step_route(
                        root, folder, "--ts", "--orca", str(standins["orca"]),
                        "--xtb", str(xtb), "--crest", str(standins["crest"]),
                        "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_FAIL", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL"] = saved
        grid_folder = folder / "grids" / name
        record = json.loads((grid_folder / "grid.json").read_text())
        attempts = len(exrecords.attempt_indices(grid_folder)) + 1
        check("three guesses ran only two failed OptTS attempts and noted the cap",
              code == 0 and len(record["guesses"]) == 3 and attempts == 2
              and "2 failed OptTS attempts; skipping remaining guesses" in (out + err),
              f"{code} {len(record['guesses'])} guesses, {attempts} attempts "
              f"{(out + err)[-400:]}")
        # An attempt moved aside with an irc/ folder (NO_CHANGE / ION_PAIR)
        # does not count toward the failed-OptTS cap.
        synthetic = root / "irc-exempt"
        (synthetic / "attempt-1" / "irc").mkdir(parents=True)
        (synthetic / "attempt-2" / "irc").mkdir(parents=True)
        (synthetic / "attempt-3" / "full").mkdir(parents=True)
        check("IRC step-asides do not consume the failed-OptTS budget",
              exroute._failed_attempts(synthetic) == 1,
              f"{exroute._failed_attempts(synthetic)}")


def _row_folders(folder, name):
    return sorted(path.name for path in (folder / "grids" / name).glob("row-*")
                  if path.is_dir())


def _two_door_energies(grid):
    """A 2-D grid's energies: one wall row across the inner axis with two
    doors, a lower one at column 1 and a higher at column 3. Its first guess
    crosses at the lower door; blocking that guess leaves the higher one."""
    name = exshared.scan_folder_name(grid)
    outer, inner = grid["axes"][0], grid["axes"][1]
    energies = {name: [-20.001] * outer["points"]}
    for row in range(outer["points"]):
        values = [-20.001] * inner["points"]
        if row == 5 and inner["points"] > 4:
            values = [-19.90] * inner["points"]
            values[1] = -19.99
            values[3] = -19.98
        energies[f"{name}/row-{row}"] = values
    return name, energies


@contextlib.contextmanager
def _scan_energies(root, energies):
    path = root / "scan-energies.json"
    path.write_text(json.dumps(energies))
    saved = os.environ.get("ROUTE_SCAN_ENERGIES")
    os.environ["ROUTE_SCAN_ENERGIES"] = str(path)
    try:
        yield path
    finally:
        if saved is None:
            os.environ.pop("ROUTE_SCAN_ENERGIES", None)
        else:
            os.environ["ROUTE_SCAN_ENERGIES"] = saved


def _same_atoms(left, right):
    import math
    return len(left) == len(right) and all(
        one[0] == two[0]
        and all(math.isclose(one[axis], two[axis], abs_tol=1e-6)
                for axis in (1, 2, 3))
        for one, two in zip(left, right))


def test_a_failed_attempt_moves_aside_and_the_next_guess_runs():
    print("\nattempts: a failed attempt steps aside and the next guess runs")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        name, energies = _two_door_energies(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        marker = root / "failed-once"
        saved = os.environ.get("CHEMCHI_TEST_FAIL_ONCE")
        saved_marker = os.environ.get("CHEMCHI_TEST_FAIL_ONCE_MARKER")
        os.environ["CHEMCHI_TEST_FAIL_ONCE"] = f"grids/{name}/full"
        os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = str(marker)
        try:
            with _scan_energies(root, energies):
                with _route_env(root, folder, prepared, modes):
                    code, out, err = pot_step_route(
                        root, folder, "--ts", "--orca", str(standins["orca"]),
                        "--xtb", str(xtb), "--crest", str(standins["crest"]),
                        "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_FAIL_ONCE", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL_ONCE"] = saved
            if saved_marker is None:
                os.environ.pop("CHEMCHI_TEST_FAIL_ONCE_MARKER", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = saved_marker
        grid_folder = folder / "grids" / name
        profile = exroute.read_scan_profile(grid_folder / "row-5" / "xtbscan.log")
        first = read_xyz(grid_folder / "attempt-1" / "full" / "guess.xyz")
        second = read_xyz(grid_folder / "full" / "guess.xyz")
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 1's folders moved aside",
              code == 0 and (grid_folder / "attempt-1" / "full").is_dir(),
              f"{code} {(out + err)[-400:]}")
        check("attempt 2 starts from guess 2's geometry and attempt 1 from "
              "guess 1's",
              _same_atoms(first, profile[1][1])
              and _same_atoms(second, profile[3][1]),
              f"{first[0]} {second[0]} {[frame[1][0] for frame in profile[:5]]}")
        check("the saddle is recorded with attempt 2, and no attempt 3 runs",
              saved_pass.get("attempt") == 2
              and not (grid_folder / "attempt-2").exists(),
              f"{saved_pass.get('attempt')} {(out + err)[-300:]}")


def test_an_attempt_that_passes_runs_no_second_attempt():
    print("\nattempts: a passing first attempt runs no second attempt")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        name, energies = _two_door_energies(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _scan_energies(root, energies):
            with _route_env(root, folder, prepared, modes):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        grid_folder = folder / "grids" / name
        saved_pass = record_section(grid_folder, "pass") or {}
        check("the first attempt passes and no attempt folder is made",
              code == 0 and saved_pass.get("attempt") == 1
              and not (grid_folder / "attempt-1").exists(),
              f"{saved_pass.get('attempt')} {(out + err)[-400:]}")


def _ion_pair_irc(prepared, name):
    """A first IRC whose forward end is an ion pair (a methyl anion, a
    methane and a bare proton) and whose backward end is the neutral pair."""
    job = bench_irc10(prepared, name, (2.10,) * 7)
    neutral = bench_pair_atoms(2.00)
    apart = list(neutral)
    apart[1] = ("H", 0.0, 8.0, 0.0)
    (job / "job_IRC_F_trj.xyz").write_text(
        bench_frame(neutral, "IRC forward") + bench_frame(apart, "IRC forward"))
    (job / "job_IRC_B_trj.xyz").write_text(
        bench_frame(neutral, "IRC backward") * 2)


def _two_door_route(root, unchanged_irc, first="still", solvent=None):
    """The two-door grid run through `--ts`. The first IRC's ends are one
    bond graph (the pair stays 2.10 Å apart at both), or with `first` "ion
    pair" its forward end is an ion pair; a later IRC is the standard one,
    whose ends differ by the carbons' bond, unless `unchanged_irc` is
    "always". `solvent` is written into the plan."""
    atoms = _heavy_pair_atoms(4.0)
    folder, plan, standins, xtb = _route_folder(
        root, [{"rank": 1, "entry": _two_heavy_entry(),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
    if solvent is not None:
        plan["solvent"] = solvent
        write_plan_doc(folder, plan)
    name, energies = _two_door_energies(plan["grids"][0])
    modes = {name: "interior"}
    prepared = _route_prepare(root, folder, plan, modes)
    still = (2.10,) * 7
    if first == "ion pair":
        _ion_pair_irc(prepared, f"grids/{name}/irc-first")
    else:
        bench_irc10(prepared, f"grids/{name}/irc-first", still)
    if unchanged_irc == "always":
        bench_irc10(prepared, f"grids/{name}/irc", still)
    for stage in ("irc-first", "irc"):
        with (prepared / "grids" / name / stage / "job.out").open("a") as handle:
            handle.write("TOTAL RUN TIME: 0 days 0 hours 0 minutes "
                         "0 seconds 0 msec\n")
    with _scan_energies(root, energies):
        with _route_env(root, folder, prepared, modes):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
    return folder / "grids" / name, code, out + err


def test_a_saddle_with_no_change_steps_aside_and_the_next_guess_runs():
    print("\nattempts: a saddle whose IRC shows no change tries the next guess")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        grid_folder, code, output = _two_door_route(Path(tmp), "once")
        moved = grid_folder / "attempt-1"
        first = attempt_section(grid_folder, 1, "saddle") or {}
        second = record_section(grid_folder, "saddle") or {}
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 1 steps aside with its pass, IRC and no-change saddle",
              code == 0 and (moved / "full").is_dir()
              and (moved / "irc").is_dir()
              and attempt_section(grid_folder, 1, "pass") is not None
              and attempt_section(grid_folder, 1, "guess") is not None
              and first.get("reaction") == {"formed": [], "broken": []},
              f"{code} {first} {output[-400:]}")
        check("attempt 2's saddle stands, and it changes the carbons' bond",
              saved_pass.get("attempt") == 2
              and (second.get("reaction") or {}).get("broken") == [["C", "C"]],
              f"{saved_pass} {second.get('reaction')} {output[-400:]}")
        check("the run says why the grid tried its next guess",
              "no change" in output, output[-600:])


def test_a_gas_phase_ion_pair_saddle_steps_aside_and_the_next_guess_runs():
    print("\nattempts: a gas-phase saddle with an ion-pair end is no find, and "
          "the grid tries its next guess")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        grid_folder, code, output = _two_door_route(Path(tmp), "once",
                                                    first="ion pair")
        first = attempt_section(grid_folder, 1, "saddle") or {}
        saved_pass = record_section(grid_folder, "pass") or {}
        reaction = first.get("reaction") or {}
        check("attempt 1's bond-changing ion-pair saddle steps aside",
              code == 0 and (reaction.get("formed") or reaction.get("broken"))
              and saved_pass.get("attempt") == 2,
              f"{code} {first.get('reaction')} {saved_pass} {output[-400:]}")
        check("the run says why", "ion-pair end" in output, output[-600:])


def test_an_ion_pair_saddle_stands_in_a_solvent():
    print("\nattempts: with a solvent, an ion-pair saddle is a find and ends "
          "its grid")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        grid_folder, code, output = _two_door_route(
            Path(tmp), "once", first="ion pair", solvent="water")
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 1 stands and nothing steps aside",
              code == 0 and saved_pass.get("attempt") == 1
              and not (grid_folder / "attempt-1").exists(),
              f"{code} {saved_pass} {output[-400:]}")


def test_the_last_guesss_no_change_saddle_stands():
    print("\nattempts: a no-change saddle with no guess left stands")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        grid_folder, code, output = _two_door_route(Path(tmp), "always")
        standing = record_section(grid_folder, "saddle") or {}
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 2's no-change saddle stands, and no attempt 3 runs",
              code == 0 and saved_pass.get("attempt") == 2
              and standing.get("reaction") == {"formed": [], "broken": []}
              and (grid_folder / "attempt-1").is_dir()
              and not (grid_folder / "attempt-2").exists()
              and not (grid_folder / "long-donor").exists(),
              f"{code} {saved_pass} {standing} {output[-400:]}")


def test_a_pass_merged_into_a_no_change_saddle_tries_its_next_guess():
    print("\nattempts: a pass merged into a no-change saddle tries its next guess")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _flexible_route_folder(root, 2, 2)
        grids = [grid for grid in plan["grids"] if grid["answer"] == 1][:2]
        energies, modes = {}, {}
        for grid in grids:
            name, doors = _two_door_energies(grid)
            energies.update(doors)
            modes[name] = "interior"
        first, second = (exshared.scan_folder_name(grid) for grid in grids)
        # First grid has a single door with a NO_CHANGE IRC and no long-donor
        # peak; second grid merges into it and must step its attempt aside.
        energies[f"{first}/row-5"][3] = -19.90
        modes[f"{first}/long-donor"] = "last"
        prepared = _route_prepare(root, folder, plan, modes, full={
            first: (-75.0001, -463.0), second: (-75.0, -460.0)})
        bench_irc10(prepared, f"grids/{first}/irc", (2.10,) * 7)
        with (prepared / "grids" / first / "irc" / "job.out").open(
                "a") as handle:
            handle.write("TOTAL RUN TIME: 0 days 0 hours 0 minutes "
                         "0 seconds 0 msec\n")
        with _scan_energies(root, energies):
            with _route_env(root, folder, prepared, modes):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--no-early-stop",
                    "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        held = attempt_section(folder / "grids" / second, 1, "pass") or {}
        standing = record_section(folder / "grids" / second, "pass") or {}
        check("the merged grid steps its attempt aside and runs its next guess",
              code == 0 and held.get("merged_into") == first
              and standing.get("attempt", 0) >= 2,
              f"{code} {held} {standing} {(out + err)[-400:]}")


def _one_proton_route(root, irc_first, fail_full=False):
    """A one-axis Transferred-hydrogen grid run through `--ts`, one guess on
    each scan. With `irc_first` the first IRC's ends are one bond graph
    (the carbons stay 2.10 A apart); every later IRC is the standard one.
    With `fail_full` the first full OptTS fails."""
    folder, plan, standins, xtb = _route_folder(
        root, [{"rank": 1, "entry": _one_proton_entry(),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[bench_pair_at(2.0)])
    grid = plan["grids"][0]
    name = exshared.scan_folder_name(grid)
    modes = {name: "interior", f"{name}/long-donor": "interior"}
    prepared = _route_prepare(root, folder, plan, {name: "interior"})
    if irc_first:
        bench_irc10(prepared, f"grids/{name}/irc-first", (2.10,) * 7)
        with (prepared / "grids" / name / "irc-first" / "job.out").open(
                "a") as handle:
            handle.write("TOTAL RUN TIME: 0 days 0 hours 0 minutes "
                         "0 seconds 0 msec\n")

    def run():
        keys = ("CHEMCHI_TEST_FAIL_ONCE", "CHEMCHI_TEST_FAIL_ONCE_MARKER")
        saved = {key: os.environ.get(key) for key in keys}
        if fail_full:
            os.environ["CHEMCHI_TEST_FAIL_ONCE"] = f"grids/{name}/full"
            os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = str(root / "failed")
        try:
            with _route_env(root, folder, prepared, modes):
                return pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    code, out, err = run()
    return grid, folder / "grids" / name, code, out + err, run


def test_a_hydrogen_grid_with_no_change_rescans_on_the_long_donor_end():
    print("\nlong donor: a hydrogen grid with no change rescans on the old "
          "donor end and tries its guess")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        grid, grid_folder, code, output, run = _one_proton_route(
            Path(tmp), irc_first=True)
        axis = grid["axes"][0]
        record = record_section(grid_folder, "long_donor") or {}
        wide_axis = (record.get("axes") or [{}])[0]
        check("the plan's donor end is short of the start's H...acceptor",
              axis["donor"]["end"] < axis["begin"] - 0.1, f"{axis}")
        check("the rescan's donor end is the start's H...acceptor distance",
              code == 0 and (wide_axis.get("donor") or {}).get("end")
              == axis["begin"] and record.get("guesses"),
              f"{code} {wide_axis} {output[-400:]}")
        standing = record_section(grid_folder, "saddle") or {}
        saved_pass = record_section(grid_folder, "pass") or {}
        check("the rescan's guess is attempt 2, and its saddle changes a bond",
              saved_pass.get("attempt") == 2
              and attempt_section(grid_folder, 1, "saddle") is not None
              and ((standing.get("reaction") or {}).get("broken")
                   or (standing.get("reaction") or {}).get("formed")),
              f"{saved_pass} {standing.get('reaction')} {output[-400:]}")
        check("the run says why it rescanned", "long-donor" in output,
              output[-600:])
        from chemchi.core.geometry import read_xyz
        frames = exroute.read_scan_profile(
            grid_folder / "long-donor" / "xtbscan.log")
        column = record["guesses"][0]["point"][1] if record.get("guesses") else 0
        started = read_xyz(grid_folder / "full" / "guess.xyz")
        check("attempt 2 starts from the long-donor scan's guess frame",
              bool(frames) and _same_atoms(started, frames[column][1]),
              f"{started[:2]} {frames[column][1][:2] if frames else None}")
        code, out, err = run()
        again = record_section(grid_folder, "pass") or {}
        check("a second run keeps attempt 2 and steps nothing aside",
              code == 0 and again.get("attempt") == 2
              and not (grid_folder / "attempt-2").exists(),
              f"{code} {again} {(out + err)[-400:]}")


def test_a_hydrogen_grid_whose_own_attempt_fails_rescans():
    print("\nlong donor: a hydrogen grid whose own attempt passes no gate "
          "rescans")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        _grid, grid_folder, code, output, _run = _one_proton_route(
            Path(tmp), irc_first=False, fail_full=True)
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 1 steps aside unpassed and the long-donor guess passes",
              code == 0 and (grid_folder / "long-donor").is_dir()
              and (grid_folder / "attempt-1" / "full").is_dir()
              and attempt_section(grid_folder, 1, "pass") is None
              and saved_pass.get("attempt") == 2,
              f"{code} {saved_pass} {output[-400:]}")


def test_a_hydrogen_grid_whose_saddle_changes_bonds_runs_no_rescan():
    print("\nlong donor: a hydrogen grid with a bond-changing saddle runs no "
          "rescan")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        _grid, grid_folder, code, output, _run = _one_proton_route(
            Path(tmp), irc_first=False)
        saved_pass = record_section(grid_folder, "pass") or {}
        check("attempt 1 stands and no long-donor scan ran",
              code == 0 and saved_pass.get("attempt") == 1
              and not (grid_folder / "long-donor").exists(),
              f"{code} {saved_pass} {output[-400:]}")


def _embedded(smiles, apart=6.0):
    """Atoms for `smiles` embedded by RDKit, each dot-separated fragment
    moved `apart` angstrom along x from the one before, so no contact
    between fragments reads as a bond."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    atoms = []
    for index, part in enumerate(smiles.split(".")):
        molecule = Chem.AddHs(Chem.MolFromSmiles(part))
        AllChem.EmbedMolecule(molecule, randomSeed=7)
        AllChem.MMFFOptimizeMolecule(molecule)
        position = molecule.GetConformer().GetPositions()
        for atom, (x, y, z) in zip(molecule.GetAtoms(), position):
            atoms.append((atom.GetSymbol(), float(x) + index * apart,
                          float(y), float(z)))
    return atoms


def test_a_structures_charge_class_follows_its_formal_charges():
    print("\ncharges: a structure is neutral, an ylide, a zwitterion or an ion "
          "pair by the formal charges its perceived bond orders carry")
    from chemchi.build import charges

    cases = {
        "neutral": ("CCO", 0),
        "ylide": ("[NH3+][BH3-]", 0),
        "zwitterion": ("[NH3+]CC([O-])=O", 0),
        "ion pair": ("[OH3+].[OH-]", 0),
        "a cation alone": ("C[NH3+]", 1),
        "a cation beside a neutral": ("C[NH3+].O", 1),
    }
    want = {"neutral": "neutral", "ylide": "ylide", "zwitterion": "zwitterion",
            "ion pair": "ion pair", "a cation alone": "neutral",
            "a cation beside a neutral": "neutral"}
    got = {name: charges.charge_class(_embedded(smiles), charge)
           for name, (smiles, charge) in cases.items()}
    check("each structure reads as its class", got == want, f"{got}")
    check("a structure with no valid bond orders at its charge is unperceived",
          charges.charge_class(_embedded("CCO"), 1) == "unperceived",
          charges.charge_class(_embedded("CCO"), 1))


def test_grid_json_records_every_guess_and_status_counts_attempts():
    print("\nstatus: grid.json lists the guesses and --status counts attempts")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        name, energies = _two_door_energies(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        marker = root / "failed-once"
        saved = os.environ.get("CHEMCHI_TEST_FAIL_ONCE")
        saved_marker = os.environ.get("CHEMCHI_TEST_FAIL_ONCE_MARKER")
        os.environ["CHEMCHI_TEST_FAIL_ONCE"] = f"grids/{name}/full"
        os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = str(marker)
        try:
            with _scan_energies(root, energies):
                with _route_env(root, folder, prepared, modes):
                    code, out, err = pot_step_route(
                        root, folder, "--ts", "--orca", str(standins["orca"]),
                        "--xtb", str(xtb), "--crest", str(standins["crest"]),
                        "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_FAIL_ONCE", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL_ONCE"] = saved
            if saved_marker is None:
                os.environ.pop("CHEMCHI_TEST_FAIL_ONCE_MARKER", None)
            else:
                os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = saved_marker
        record = json.loads(
            (folder / "grids" / name / "grid.json").read_text())
        code_s, status, err_s = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        facts = (status or {}).get("grids") or [{}]
        check("grid.json keeps guess 1's keys and lists every guess",
              code == 0 and record["guess"] == [5, 1]
              and record["above_ceiling"] is False
              and [guess["point"] for guess in record["guesses"]]
              == [[5, 1], [5, 3], [5, plan["grids"][0]["axes"][1]["points"] - 1]],
              f"{record.get('guess')} {record.get('guesses')} "
              f"{(out + err)[-300:]}")
        check("--status --json counts the attempts",
              code_s == 0 and facts[0].get("attempts") == 2,
              f"{code_s} {facts[0]} {(err_s or '')[-200:]}")
        code_t, text, err_t = pot_step_route(root, folder, "--status", "--grids")
        check("the status --grids text names the grid that needed two attempts",
              code_t == 0 and "2 attempts" in text,
              f"{code_t} {text[-500:]} {(err_t or '')[-200:]}")


def _stop_route_in_attempt_two(root, folder, standins, xtb, sleep_marker):
    """Start the route and SIGTERM it once attempt 2's TS-active is the
    stand-in job that sleeps. Returns the process's output."""
    import signal
    import subprocess
    import time

    process = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from chemchi.cli import main; "
         "sys.exit(main(sys.argv[1:]))",
         "--root", str(root), "--liveness", "mtime",
         "--no-cache", "pot", "ts", str(folder), "--orca", str(standins["orca"]), "--xtb", str(xtb),
         "--crest", str(standins["crest"]), "--cores", "1"],
        env=child_environment(), start_new_session=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.time() + 60
    while time.time() < deadline and not sleep_marker.is_file():
        time.sleep(0.2)
    check("attempt 2's TS-active is the job that slept",
          sleep_marker.is_file(), "")
    process.terminate()
    try:
        out, _ = process.communicate(timeout=60)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(process.pid, signal.SIGKILL)
        out, _ = process.communicate()
    check("the route stopped within 60 s", not timed_out, f"{out[-400:]}")
    return out


def test_a_rerun_continues_the_attempt_it_stopped_in():
    print("\nattempts: a rerun after a stop in attempt 2 does not rerun "
          "attempt 1")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        name, energies = _two_door_energies(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        calls = root / "orca-calls.log"
        fail_marker = root / "failed-once"
        sleep_marker = root / "sleeping.marker"
        keys = ("CHEMCHI_TEST_FAIL_ONCE", "CHEMCHI_TEST_FAIL_ONCE_MARKER",
                "CHEMCHI_TEST_SLEEP_IN", "CHEMCHI_TEST_SLEEP_WHEN",
                "CHEMCHI_TEST_SLEEP_MARKER")
        saved = {key: os.environ.get(key) for key in keys}
        os.environ["CHEMCHI_TEST_FAIL_ONCE"] = f"grids/{name}/full"
        os.environ["CHEMCHI_TEST_FAIL_ONCE_MARKER"] = str(fail_marker)
        os.environ["CHEMCHI_TEST_SLEEP_IN"] = f"grids/{name}/full"
        os.environ["CHEMCHI_TEST_SLEEP_WHEN"] = str(
            folder / "grids" / name / "attempt-1")
        os.environ["CHEMCHI_TEST_SLEEP_MARKER"] = str(sleep_marker)
        try:
            with _scan_energies(root, energies):
                with _route_env(root, folder, prepared, modes):
                    _stop_route_in_attempt_two(root, folder, standins, xtb,
                                               sleep_marker)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        def jobs() -> list:
            if not calls.is_file():
                return []
            return [line for line in calls.read_text().splitlines()
                    if Path(line.split("|")[1]).name == "full"]

        before = len(jobs())
        with _scan_energies(root, energies):
            with _route_env(root, folder, prepared, modes):
                code, out2, err2 = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        after = len(jobs())
        grid_folder = folder / "grids" / name
        saved_pass = record_section(grid_folder, "pass") or {}
        check("the rerun finishes attempt 2",
              code == 0 and saved_pass.get("attempt") == 2
              and not (grid_folder / "attempt-2").exists(),
              f"{code} {saved_pass.get('attempt')} {(out2 + err2)[-400:]}")
        check("the rerun runs attempt 2's full ORCA job and attempt 1's none",
              after - before == 1 and before > 0,
              f"{before} -> {after} full calls")


def test_early_stop_runs_no_row_after_the_stopping_row():
    print("\nearly stop: a row wholly above E_stop stops the grid, and the "
          "counts are reported")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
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
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        rows = _row_folders(folder, name)
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        full = math.prod(axis["points"] for axis in grid["axes"])
        last = grid["axes"][0]["points"] - 1
        print("computed", record["computed"], "of", full, "points in the full grid")
        check("only the rows before the stopping row (plus the pre-screened boundary row) ran",
              rows == ["row-0", "row-1", f"row-{last}"], f"{rows}")
        inner = grid["axes"][1]["points"]
        check("grid.json reports the computed and not-computed points",
              record["computed"] == 3 * inner and record["not_computed"] >= inner,
              f"{record['computed']} {record['not_computed']}")
        check("the early stop computed fewer points than the full grid",
              record["computed"] < full,
              f"{record['computed']} of {full}")
        code, doc, err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "pot", "status", str(folder)])
        facts = (doc or {}).get("grids") or []
        check("--status reports the same counts",
              code == 0 and facts and facts[0]["computed"] == 3 * inner
              and facts[0]["not_computed"] >= inner,
              f"{code} {facts} {err[-200:]}")


def test_raising_the_ceiling_runs_only_the_not_computed_rows():
    print("\nceiling: raising it on a stopped grid runs only its not-computed rows")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]),
            )
        # The fixture plans at 150; lower the plan's ceiling to 40 so a row
        # above E_stop = 90 stops the grid.
        document = plan_doc(folder)
        document["ceiling"] = 40.0
        write_plan_doc(folder, document)
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        modes = {name: "last", f"{name}/row-0": "last",
                 f"{name}/row-1": "high", f"{name}/row-2": "last"}
        prepared = root / "prepared"
        calls = root / "route-xtb-calls.log"
        with _route_env(root, folder, prepared, modes):
            pot_step_route(root, folder, "--ts", "--orca", str(standins["orca"]),
                          "--xtb", str(xtb), "--crest", str(standins["crest"]),
                          "--cores", "1")
        before = [line for line in calls.read_text().splitlines()
                  if f"grids/{name}/row-" in line] if calls.is_file() else []
        rows_before = _row_folders(folder, name)
        with _route_env(root, folder, prepared, modes), _single_approach_end():
            code, out, err = pot_step_route(
                root, folder, "--ts", "--ceiling", "5000",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        after = [line for line in calls.read_text().splitlines()
                 if f"grids/{name}/row-" in line] if calls.is_file() else []
        rows_after = _row_folders(folder, name)
        new_rows = sorted(set(rows_after) - set(rows_before))
        check("raising the ceiling runs only the rows that were not computed",
              code == 0 and set(new_rows) == {
                  f"row-{index}"
                  for index in range(2, grid["axes"][0]["points"] - 1)}
              and len(after) - len(before) == len(new_rows),
              f"{rows_before} -> {rows_after} {len(before)}->{len(after)} "
              f"{(out + err)[-400:]}")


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
        code, out, err = pot_step_route(root, folder, "--plan",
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


# --------------------------------------------------------------------------
# The xtb inputs, the returned geometry and the review's failures.
# --------------------------------------------------------------------------
def test_the_axis_inputs_are_the_measured_ones():
    print("\ninput: the scanned axis is constraint 1 and a held value is in A")
    from chemchi.core.pot_step_route import axis_scan_input

    outer = {"atoms": [0, 2], "kind": "approach", "begin": 3.0,
             "end": 1.72, "points": 3, "driver": 0}
    inner = {"atoms": [1, 2], "kind": "hydrogen", "begin": 1.91,
             "end": 0.97, "points": 2, "driver": 1}
    outer_scan = """$constrain
  force constant=1.0
  distance: 1, 3, auto
  distance: 2, 3, auto
$scan
  1: 3.000000, 1.720000, 3
$end
"""
    row_scan = """$constrain
  force constant=1.0
  distance: 2, 3, auto
  distance: 1, 3, 1.720000
$scan
  1: 1.910000, 0.970000, 2
$end
"""
    one_d = """$constrain
  force constant=1.0
  distance: 1, 3, auto
$scan
  1: 3.000000, 1.720000, 3
$end
"""
    written_outer = axis_scan_input(
        outer, outer["points"], [{"atoms": [1, 2], "value": None}])
    written_row = axis_scan_input(
        inner, inner["points"], [{"atoms": [0, 2], "value": 1.72}])
    written_one = axis_scan_input(outer, outer["points"])
    check("the outer 2D scan drives its own axis and holds the inner at auto",
          written_outer == outer_scan, written_outer)
    check("a row scan drives the inner axis and holds the outer in A",
          written_row == row_scan, written_row)
    check("a 1D grid writes one scanned axis", written_one == one_d,
          written_one)
    check("no held distance is written in Bohr",
          "1.8897" not in written_row and "3.250000" not in written_row,
          written_row)


def test_the_stand_in_places_each_frame_at_its_constraint():
    print("\nstand-in: every frame sits at the distance its input drove")
    import math
    import tempfile
    from pathlib import Path

    from chemchi.core.pot_step_route import read_scan_profile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        with _route_env(root, folder, root / "prepared", {name: "last"}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        profile = read_scan_profile(
            folder / "grids" / name / "xtbscan.log")
        first, last = profile[0][1], profile[-1][1]
        axis = grid["axes"][0]
        distances = [math.dist(atoms[axis["atoms"][0]][1:],
                               atoms[axis["atoms"][1]][1:])
                     for _energy, atoms in profile]
        check("the frames run from the pose to the axis end",
              code == 0 and math.isclose(distances[0], axis["begin"], abs_tol=1e-4)
              and math.isclose(distances[-1], axis["end"], abs_tol=1e-4),
              f"{code} {distances[:2]} ... {distances[-1]} "
              f"{(out + err)[-200:]}")
        check("the geometry moved, not just the comment",
              first != last, f"{first[:2]} {last[:2]}")

    # Two concerted constraints: a Transferred hydrogen's axis drives its
    # H...acceptor and its donor-H distance, both frame by frame.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pose = bench_pair_at(2.0)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _one_proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[pose])
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        with _route_env(root, folder, root / "prepared", {name: "last"}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        profile = read_scan_profile(folder / "grids" / name / "xtbscan.log")
        axis = grid["axes"][0]
        count = axis["points"]
        worst = 0.0
        for index, (_energy, atoms) in enumerate(profile):
            for pair, begin, end in (
                    (axis["atoms"], axis["begin"], axis["end"]),
                    (axis["donor"]["atoms"], axis["donor"]["begin"],
                     axis["donor"]["end"])):
                want = begin + (end - begin) * index / (count - 1)
                got = math.dist(atoms[pair[0]][1:], atoms[pair[1]][1:])
                worst = max(worst, abs(got - want))
        check("every frame sits at both concerted distances of its point",
              code == 0 and len(profile) == count and worst < 1e-4,
              f"{code} {len(profile)} frames, worst deviation {worst} "
              f"{(out + err)[-200:]}")


def test_the_product_region_is_read_from_the_returned_geometry():
    print("\nregion: a point is formed from the geometry xtb returned, not "
          "from the value the plan asked for")
    axes = [{"atoms": [0, 1], "kind": "approach", "begin": 2.0,
             "end": 1.82, "points": 3, "driver": 0}]

    def frame(distance):
        return [("C", 0.0, 0.0, 0.0), ("C", distance, 0.0, 0.0)]

    # The plan's last value is the axis end; the run came back at 2.40 there
    # and at the end on the middle point.
    geometries = [[frame(2.0), frame(1.82), frame(2.40)]]
    region = pot_grid.product_region(axes, geometries, ["C", "C"])
    check("the region follows the returned frames",
          region == [(0, 1)], f"{region}")


def test_a_strained_axis_end_short_of_its_target_is_still_the_product():
    print("\nregion: the last point of an axis counts within one step of its end")
    # Measured in the model-system gate run: xtb's soft constraint leaves a
    # strained forming C-O at about 1.79 A when it is held at 1.72 A.
    axes = [{"atoms": [0, 1], "kind": "approach", "begin": 3.0,
             "end": 1.72, "points": 3, "driver": 0}]

    def frame(distance):
        return [("C", 0.0, 0.0, 0.0), ("O", distance, 0.0, 0.0)]

    region = pot_grid.product_region(
        axes, [[frame(3.0), frame(2.36), frame(1.79)]], ["C", "O"])
    check("the axis end that came back 0.07 A short is the product region",
          region == [(0, 2)], f"{region}")
    region = pot_grid.product_region(
        axes, [[frame(3.0), frame(1.79), frame(2.36)]], ["C", "O"])
    check("the same distance away from the axis end is not",
          region == [], f"{region}")
    region = pot_grid.product_region(
        axes, [[frame(3.0), frame(2.36), frame(1.90)]], ["C", "O"])
    check("an axis end more than one step short of its target is not",
          region == [], f"{region}")


def test_bottleneck_a_stopped_point_on_the_only_route_gives_no_guess():
    print("\nearly stop: a point that was stopped to None cuts the only route")
    found = next(iter(pot_grid.guesses(
        [[0, 1], [1, 2], [None, None]], {(2, 1)}, limit=1)), None)
    check("the product is unreachable through a stopped point",
          found is None, f"{found}")


def test_early_stop_keeps_the_same_guess_under_the_ceiling():
    print("\nearly stop: rows stopped after the guess row do not move it")
    full = [[0, 1], [1, 2], [2, 3], [9, 9], [9, 9]]
    stopped = [[0, 1], [1, 2], [2, 3], [None, None], [None, None]]
    product = {(2, 1)}
    before = next(iter(pot_grid.guesses(full, product, limit=1)), None)
    after = next(iter(pot_grid.guesses(stopped, product, limit=1)), None)
    print("guess", before and before["point"], before and before["energy"],
          "with rows 3-4 stopped")
    check("the same guess comes back with and without the early stop",
          before is not None and after is not None
          and before["point"] == after["point"]
          and before["energy"] == after["energy"], f"{before} {after}")


def _failing_xtb(root, real, only=None):
    """An xtb stand-in whose `--input` run ends as the real one did on the
    branch's 1-D input: a fatal error and xtb's abnormal end. With `only`,
    just the folder with that name fails."""
    from pathlib import Path

    path = Path(root) / "failing-xtb"
    path.write_text(f"""#!{sys.executable}
import os, sys
REAL = {str(real)!r}
ONLY = {only!r}
args = sys.argv[1:]
if "--input" in args and (ONLY is None
                         or os.path.basename(os.getcwd()) == ONLY):
    print("[ERROR] Program stopped due to fatal error")
    print("-1- userdata_scan: Constraint '1' is not defined")
    print("abnormal termination of xtb")
    sys.exit(128)
os.execv(REAL, [REAL] + args)
""")
    path.chmod(0o755)
    return path


def test_a_grid_whose_xtb_failed_reads_job_failed():
    print("\nstatus: a grid whose xtb scan ended in error reads job failed, "
          "and an outer scan with no frames starts no row")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        failing = _failing_xtb(root, xtb)
        name = exshared.scan_folder_name(plan["grids"][0])
        with _route_env(root, folder, root / "prepared", {name: "interior"}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(failing), "--crest", str(standins["crest"]),
                "--cores", "1")
        record = json.loads(
            (folder / "grids" / name / "grid.json").read_text())
        code_s, status, err_s = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("grid.json records the failed scan",
              record.get("failed") is True and record.get("failure"),
              f"{record.get('failed')} {record.get('failure')}")
        check("--status reads job failed, not no peak",
              code_s == 0 and stage == "job failed",
              f"{code_s} {stage} {(err_s or '')[-200:]}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        failing = _failing_xtb(root, xtb)
        name = exshared.scan_folder_name(plan["grids"][0])
        with _route_env(root, folder, root / "prepared", {name: "last"}):
            pot_step_route(root, folder, "--ts",
                          "--orca", str(standins["orca"]),
                          "--xtb", str(failing),
                          "--crest", str(standins["crest"]), "--cores", "1")
        rows = sorted(path.name for path in
                      (folder / "grids" / name).glob("row-*"))
        check("an outer scan with no frames starts no row", not rows, f"{rows}")


def test_a_sigterm_during_a_two_axis_grid_ends_the_route():
    print("\nstop: SIGTERM while a 2-D grid's outer scan runs ends the route")
    import signal
    import subprocess
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        name = exshared.scan_folder_name(plan["grids"][0])
        marker = root / "scan-hang.marker"
        with _route_env(root, folder, root / "prepared", {name: "last"},
                        hang=name):
            process = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys; from chemchi.cli import main; "
                 "sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "pot", "ts", str(folder), "--orca", str(standins["orca"]), "--xtb", str(xtb),
                 "--crest", str(standins["crest"]), "--cores", "2"],
                env=child_environment(), start_new_session=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline = time.time() + 60
            while time.time() < deadline and not marker.is_file():
                time.sleep(0.2)
            check("the stand-in reached the hanging outer scan",
                  marker.is_file(), "")
            process.terminate()
            try:
                out, _ = process.communicate(timeout=60)
                timed_out = False
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(process.pid, signal.SIGKILL)
                out, _ = process.communicate()
        rows = sorted(path.name for path in
                      (folder / "grids" / name).glob("row-*"))
        check("the route exits within 60 s of SIGTERM", not timed_out,
              f"exit {process.returncode} {out[-300:]}")
        check("no row starts after the stop", not rows, f"{rows}")


def test_rows_run_in_parallel_across_the_workers():
    print("\nrows: two rows of one grid are in flight together at two workers")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        name = exshared.scan_folder_name(plan["grids"][0])
        times = root / "xtb-times.jsonl"
        saved = os.environ.get("ROUTE_XTB_TIMES")
        saved_sleep = os.environ.get("ROUTE_SCAN_SLEEP")
        os.environ["ROUTE_XTB_TIMES"] = str(times)
        os.environ["ROUTE_SCAN_SLEEP"] = "0.3"
        try:
            with _route_env(root, folder, root / "prepared", {name: "last"}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "2")
        finally:
            if saved is None:
                os.environ.pop("ROUTE_XTB_TIMES", None)
            else:
                os.environ["ROUTE_XTB_TIMES"] = saved
            if saved_sleep is None:
                os.environ.pop("ROUTE_SCAN_SLEEP", None)
            else:
                os.environ["ROUTE_SCAN_SLEEP"] = saved_sleep
        events = [json.loads(line) for line in times.read_text().splitlines()
                  if line.strip()] if times.is_file() else []
        spans = {}
        for event in events:
            if "/row-" in event["cwd"]:
                spans.setdefault(Path(event["cwd"]).name, {})[
                    event["event"]] = event["time"]
        rows = [(name_, span["start"], span["end"])
                for name_, span in spans.items()
                if "start" in span and "end" in span]
        overlaps = [(a[0], b[0]) for index, a in enumerate(rows)
                    for b in rows[index + 1:]
                    if a[1] < b[2] and b[1] < a[2]]
        moments = sorted([[start, 1] for _n, start, _e in rows]
                         + [[end, -1] for _n, _s, end in rows])
        live = peak = 0
        for _moment, step in moments:
            live += step
            peak = max(peak, live)
        check("two rows ran at the same time", bool(overlaps), f"{overlaps[:4]}")
        check("at most the two workers were in flight", peak <= 2, f"peak {peak}")
        check("the route ran", code == 0, f"{code} {(out + err)[-300:]}")


def test_stage_resource_policy_blocktime_and_core_detection():
    print("\nresources: per-stage workers/threads, KMP_BLOCKTIME, and physical_cores")
    from chemchi.core import inputcheck

    check("stage_resources handles empty, full, partial, and >8-core single-job units",
          exshared.stage_resources(0, 8) == (0, 1)
          and exshared.stage_resources(8, 8) == (8, 1)
          and exshared.stage_resources(12, 8) == (8, 1)
          and exshared.stage_resources(3, 8) == (3, 2)
          and exshared.stage_resources(1, 8) == (1, 8)
          and exshared.stage_resources(1, 16) == (1, 8))
    base = {"PATH": "/usr/bin"}
    e1 = exshared.child_env(base, 1)
    e2 = exshared.child_env(base, 2)
    e_set = exshared.child_env({**base, "KMP_BLOCKTIME": "5"}, 4)
    e_empty = exshared.child_env({**base, "KMP_BLOCKTIME": ""}, 4)
    check("KMP_BLOCKTIME is added only for multi-thread unset envs, never mutating base",
          "KMP_BLOCKTIME" not in base
          and "KMP_BLOCKTIME" not in e1 and e1["OMP_NUM_THREADS"] == "1"
          and e2.get("KMP_BLOCKTIME") == "100000" and e2["OMP_NUM_THREADS"] == "2"
          and e_set.get("KMP_BLOCKTIME") == "5"
          and e_empty.get("KMP_BLOCKTIME") == "",
          f"{e1} {e2} {e_set} {e_empty}")
    saved = os.environ.get("CHEMCHI_MACHINE_CPUS")
    try:
        os.environ["CHEMCHI_MACHINE_CPUS"] = "6"
        pos = inputcheck.physical_cores()
        os.environ["CHEMCHI_MACHINE_CPUS"] = "0"
        zero = inputcheck.physical_cores()
        os.environ["CHEMCHI_MACHINE_CPUS"] = "-3"
        neg = inputcheck.physical_cores()
        os.environ["CHEMCHI_MACHINE_CPUS"] = "nope"
        bad = inputcheck.physical_cores()
    finally:
        if saved is None:
            os.environ.pop("CHEMCHI_MACHINE_CPUS", None)
        else:
            os.environ["CHEMCHI_MACHINE_CPUS"] = saved
    check("physical_cores honours positive override and falls through on non-positive/invalid",
          pos == 6 and (zero or 0) > 0 and (neg or 0) > 0 and (bad or 0) > 0,
          f"{pos} {zero} {neg} {bad}")


def _two_start_folder(root):
    """A planned folder whose first Candidate has two Aligned ECs, so two
    grids. Returns the folder, the plan, the stand-ins, the xtb and the first
    Candidate's two grids."""
    from support.fixtures import _flexible_route_folder

    folder, plan, standins, xtb = _flexible_route_folder(root, 2, 2)
    own = [grid for grid in plan["grids"] if grid["answer"] == 1]
    if len(own) != 2:
        raise AssertionError(f"the first Candidate has {len(own)} grids")
    return folder, plan, standins, xtb, own


def test_a_died_grid_reads_job_failed_while_the_route_runs_on():
    print("\nstatus: one grid whose scan died reads job failed, and the "
          "route still runs the next grid")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb, (first, second) = _two_start_folder(root)
        first_name = exshared.scan_folder_name(first)
        second_name = exshared.scan_folder_name(second)
        failing = _failing_xtb(root, xtb, only=first_name)
        with _route_env(root, folder, root / "prepared", {}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(failing), "--crest", str(standins["crest"]),
                "--cores", "1")
        first_record = json.loads(
            (folder / "grids" / first_name / "grid.json").read_text())
        second_record = json.loads(
            (folder / "grids" / second_name / "grid.json").read_text())
        check("the died grid is failed and the other grid ran",
              code == 0 and first_record.get("failed") is True
              and second_record.get("failed") is False
              and second_record.get("computed", 0) > 0,
              f"{code} {first_record.get('failed')} "
              f"{second_record.get('failed')} {second_record.get('computed')} "
              f"{(out + err)[-300:]}")


def test_a_failed_grid_starts_no_optts():
    print("\na failure: a grid with no guess starts no TS-active stage")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        failing = _failing_xtb(root, xtb)
        name = exshared.scan_folder_name(plan["grids"][0])
        with _route_env(root, folder, root / "prepared", {name: "interior"}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(failing), "--crest", str(standins["crest"]),
                "--cores", "1")
        full = folder / "grids" / name / "full"
        check("a failed grid starts no OptTS", code == 0 and not full.is_dir(),
              f"{code} {full.is_dir()} {(out + err)[-300:]}")


def test_the_funnel_counts_distinct_ordered_driver_lists():
    print("\nfunnel: two starts of one Candidate are one coordinate and two grids")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb, (first, second) = _two_start_folder(root)
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        funnel = (status or {}).get("funnel") or {}
        coordinates = {tuple(tuple(pair) for pair in grid["drivers"])
                       for grid in plan["grids"]}
        check("two starts give one coordinate and two grids",
              code == 0 and first["drivers"] == second["drivers"]
              and funnel.get("grids") == len(plan["grids"])
              and funnel.get("coordinates") == len(coordinates)
              and len(coordinates) < len(plan["grids"]),
              f"{code} {len(plan['grids'])} {funnel} {(err or '')[-200:]}")


def test_early_stop_with_no_route_to_the_product_reads_above_the_ceiling():
    print("\nearly stop: a high row before the product reads above the ceiling")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {name: "last", f"{name}/row-3": "high"}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        check("the stopped-before-product grid has no guess and is not failed",
              code == 0 and record["guess"] is None
              and record.get("failed") is False
              and record["not_computed"] > 0, f"{code} {record}")
        code_s, status, err_s = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("--status reads above the ceiling: the stop is a barrier, "
              "never no peak and never barrierless",
              code_s == 0 and stage == "above the ceiling",
              f"{code_s} {stage} {(err_s or '')[-200:]}")
        facts = ((status or {}).get("grids") or [{}])[0]
        check("the grid's own facts agree that it is above the ceiling",
              facts.get("above_ceiling") is True, f"{facts}")
        code_t, text, _err_t = pot_step_route(root, folder, "--status", "--all")
        line = next((item for item in text.splitlines()
                     if item.startswith(f"grid {name}")), "")
        check("the grid's text line does not read no peak",
              code_t == 0 and line and "no peak" not in line
              and "above the ceiling" in line, line)
        # With no ceiling there is no early stop, so uncomputed points are not
        # a barrier: the same record under `e_stop: null` reads no peak.
        record["e_stop"] = None
        (folder / "grids" / name / "grid.json").write_text(json.dumps(record))
        _code_n, status_n, _err_n = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage_n = (status_n or {}).get("candidates", [{}])[0].get("stage")
        check("a grid with no E_stop is never read as stopped early",
              stage_n == "no peak", f"{stage_n}")


def test_the_stopping_row_is_the_third_row():
    print("\nearly stop: with one worker the grid stops after its third row")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {name: "last", f"{name}/row-2": "high"}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        rows = sorted(path.name for path in
                      (folder / "grids" / name).glob("row-*"))
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        last = plan["grids"][0]["axes"][0]["points"] - 1
        check("rows 0, 1 and the stopping row 2 (plus pre-screened boundary row) ran, and no later interior row",
              code == 0 and rows == ["row-0", "row-1", "row-2", f"row-{last}"],
              f"{code} {rows} {(out + err)[-300:]}")
        check("the counts report the stopped rows",
              record["computed"] == 4 * plan["grids"][0]["axes"][1]["points"]
              and record["not_computed"] > 0,
              f"{record['computed']} {record['not_computed']}")


def test_story_six_an_unfinished_second_grid_reads_waiting():
    print("\nstory 6: two grids, one finished and one unfinished, read waiting "
          "(and start 0 no-peak skips start 1 under a ceiling)")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb, (first, second) = _two_start_folder(root)
        for other in plan["grids"]:
            if other["answer"] != 1:
                _finish_scan(folder, other)
        # When start 0 is still unfinished while start 1 finished, stage waits.
        _finish_scan(folder, second)
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("start 1 finished with start 0 unfinished reads grids waiting",
              code == 0 and stage == "grids waiting",
              f"{code} {stage} {(err or '')[-200:]}")
        # Once start 0 also finishes with no peak, stage reads no peak.
        _finish_scan(folder, first)
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("both finished with no peak reads no peak",
              code == 0 and stage == "no peak",
              f"{code} {stage} {(err or '')[-200:]}")
        # Removing start 1's grid.json leaves start 0 finished as no peak under
        # a ceiling: #564 marks start 1 skipped so stage still reads no peak.
        second_name = exshared.scan_folder_name(second)
        (folder / "grids" / second_name / "grid.json").unlink()
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        second_fact = next(
            (g for g in (status or {}).get("grids") or []
             if g["name"] == second_name), {})
        check("start 0 no-peak under a ceiling skips start 1 and reads no peak",
              code == 0 and stage == "no peak"
              and second_fact.get("skipped") is True,
              f"{code} {stage} {second_fact} {(err or '')[-200:]}")
        # Without a ceiling (--mapped), start 1 is never skipped and waits.
        plan["ceiling"] = None
        write_plan_doc(folder, plan)
        code, status, err = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("without a ceiling, an unfinished second grid still reads waiting",
              code == 0 and stage == "grids waiting",
              f"{code} {stage} {(err or '')[-200:]}")


def test_a_candidate_reads_only_the_grids_of_its_own_starts():
    print("\nstatus: two Candidates with the same Drivers read one grid each")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        document = candidates_doc(folder)
        rows = {row["rank"]: row
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("each Candidate reads exactly its own grid and is planned",
              len(plan["grids"]) == 2
              and rows[1]["grids"] == 1 and rows[2]["grids"] == 1
              and rows[1]["stage"] != "not planned"
              and rows[2]["stage"] != "not planned",
              f"{rows}")


def test_a_failed_grid_reads_job_failed_while_the_route_lives():
    print("\nstatus: a failed grid while a route is alive")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        failing = _failing_xtb(root, xtb)
        name = exshared.scan_folder_name(plan["grids"][0])
        with _route_env(root, folder, root / "prepared", {name: "interior"}):
            pot_step_route(root, folder, "--ts", "--orca", str(standins["orca"]),
                          "--xtb", str(failing), "--crest", str(standins["crest"]),
                          "--cores", "1")
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        document = candidates_doc(folder)
        gone = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        # This process stands in for a live route: the died grid's stage
        # must not wait on the route's owner.
        exruntime.write_route_pid(folder)
        alive = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        print("failed:", record.get("failed"), "| no route:", gone, "| route alive:", alive)
        check("no route: the failed grid reads job failed (control)",
              gone == "job failed", gone)
        check("route alive: the failed grid still reads job failed",
              alive == "job failed", alive)


def test_two_one_d_grids_share_the_workers():
    print("\ngrids: two 1-D grids at two workers")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _one_proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        times = root / "xtb-times.jsonl"
        os.environ["ROUTE_XTB_TIMES"] = str(times)
        os.environ["ROUTE_SCAN_SLEEP"] = "0.5"
        try:
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "4")
        finally:
            os.environ.pop("ROUTE_XTB_TIMES", None)
            os.environ.pop("ROUTE_SCAN_SLEEP", None)
        events = [json.loads(line) for line in times.read_text().splitlines()
                  if line.strip()] if times.is_file() else []
        spans = {}
        for event in events:
            if "/grids/" in event["cwd"] and "/row-" not in event["cwd"]:
                spans.setdefault(event["cwd"], {})[event["event"]] = event["time"]
        rows = [(k, s["start"], s["end"]) for k, s in spans.items()
                if "start" in s and "end" in s]
        print("scan spans:", [(Path(k).name, round(s, 2), round(e, 2)) for k, s, e in rows])
        overlaps = [(a[0], b[0]) for i, a in enumerate(rows) for b in rows[i + 1:]
                    if a[1] < b[2] and b[1] < a[2]]
        check("the route ran", code == 0, f"{code} {(out + err)[-300:]}")
        check("two scans ran", len(rows) >= 2, f"{rows}")
        check("the two 1-D grids ran at the same time on two workers",
              bool(overlaps), f"{rows}")


# --------------------------------------------------------------------------
# A Transferred hydrogen's axis moves both of its bonds.
# --------------------------------------------------------------------------
def _read_scan_input(path):
    """An xtb `$scan` input read back: its constrained pairs as 0-based
    (first, second, value or None for auto), its scan mode and its numbered
    scan lines as (begin, end, points)."""
    constraints, scans, mode = [], {}, None
    for line in path.read_text().splitlines():
        text = line.strip()
        if text.startswith("distance:"):
            fields = [field.strip() for field in text[9:].split(",")]
            constraints.append((int(fields[0]) - 1, int(fields[1]) - 1,
                                None if fields[2] == "auto"
                                else float(fields[2])))
        elif text.startswith("mode="):
            mode = text[5:]
        elif ":" in text and text.split(":")[0].strip().isdigit():
            begin, end, points = [field.strip() for field in
                                  text.split(":", 1)[1].split(",")]
            scans[int(text.split(":")[0])] = (float(begin), float(end),
                                              int(points))
    return {"constraints": constraints, "mode": mode, "scans": scans}


def _start_atoms(folder, grid):
    """The relaxed geometry of the Aligned EC a grid starts from."""
    from chemchi.core import pot_aligned

    return pot_aligned.read_start_atoms(folder, grid["start"])


def _run_ts_last(root, folder, plan, standins, xtb):
    name = exshared.scan_folder_name(plan["grids"][0])
    with _route_env(root, folder, root / "prepared", {name: "last"}):
        code, out, err = pot_step_route(
            root, folder, "--ts", "--orca", str(standins["orca"]),
            "--xtb", str(xtb), "--crest", str(standins["crest"]),
            "--cores", "1")
    return name, code, out, err


def test_an_inner_hydrogen_axis_scans_both_bonds_concerted():
    print("\nH axis: a row's inner Transferred hydrogen scans H...acceptor and "
          "donor-H as one concerted scan, holding the outer pair")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        grid = plan["grids"][0]
        pose = _start_atoms(folder, grid)
        name, code, out, err = _run_ts_last(root, folder, plan, standins, xtb)
        # A methyl hydrogen leaves its carbon for the other partner's: the
        # expected ends are the start's measured distances and the covalent
        # radii. The axis names which hydrogen the Aligned EC fitted.
        hydrogen = grid["axes"][1]
        heavy = grid["axes"][0]
        h_atoms, donor_atoms = hydrogen["atoms"], hydrogen["donor"]["atoms"]
        h_acceptor = math.dist(pose[h_atoms[0]][1:], pose[h_atoms[1]][1:])
        donor_start = math.dist(pose[donor_atoms[0]][1:],
                                pose[donor_atoms[1]][1:])
        h_end = _covalent("H", "C")
        row = _read_scan_input(folder / "grids" / name / "row-0" / "scan.inp")
        points = grid["axes"][1]["points"]
        check("the grid is a heavy approach axis then a hydrogen axis",
              [axis["kind"] for axis in grid["axes"]] == ["approach", "hydrogen"],
              f"{grid['axes']}")
        check("the row scan is concerted with two scanned distances",
              code == 0 and row["mode"] == "concerted"
              and sorted(row["scans"]) == [1, 2],
              f"{code} {row} {(out + err)[-300:]}")
        begin, end, count = row["scans"][1]
        check("H...acceptor runs from the start's value to the H-C covalent sum",
              math.isclose(begin, h_acceptor, abs_tol=1e-5)
              and math.isclose(end, h_end, abs_tol=1e-5) and count == points,
              f"{row['scans'][1]} against {h_acceptor} -> {h_end}")
        begin, end, count = row["scans"][2]
        donor_end = min(h_acceptor, 1.6 * _covalent(
            pose[donor_atoms[0]][0], pose[donor_atoms[1]][0]))
        check("donor-H runs from the start's value to its broken target, "
              "never past the start's H...acceptor",
              math.isclose(begin, donor_start, abs_tol=1e-5)
              and math.isclose(end, donor_end, abs_tol=1e-5)
              and count == points,
              f"{row['scans'][2]} against {donor_start} -> {donor_end}")
        donor = {"atoms": donor_atoms, "begin": donor_start, "end": donor_end}
        recorded = json.loads(
            (folder / "grids" / name / "grid.json").read_text())["axes"]
        planned = grid["axes"][1]["donor"]
        written_donor = recorded[1]["donor"]
        check("plan.json and grid.json both record the donor pair as "
              "atoms, begin and end, and an approach axis records none",
              all(record["atoms"] == donor["atoms"]
                  and math.isclose(record["begin"], donor["begin"],
                                   abs_tol=1e-6)
                  and math.isclose(record["end"], donor["end"], abs_tol=1e-6)
                  and sorted(record) == ["atoms", "begin", "end"]
                  for record in (planned, written_donor))
              and "donor" not in grid["axes"][0]
              and "donor" not in recorded[0],
              f"{planned} {written_donor}")
        check("the scanned pairs are constraints 1 and 2 and the outer pair "
              "is held after them",
              [(a, b) for a, b, _v in row["constraints"]]
              == [tuple(h_atoms), tuple(donor_atoms), tuple(heavy["atoms"])]
              and row["constraints"][2][2] is not None
              and math.isclose(row["constraints"][2][2],
                               math.dist(pose[heavy["atoms"][0]][1:],
                                         pose[heavy["atoms"][1]][1:]),
                               abs_tol=1e-4),
              f"{row['constraints']}")


def test_an_outer_hydrogen_axis_is_concerted_and_rows_hold_both_distances():
    print("\nH axis: an outer Transferred hydrogen scans concerted, and each "
          "row holds both of its distances at the outer frame's values")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None)
        grid = plan["grids"][0]
        pose = _start_atoms(folder, grid)
        name, code, out, err = _run_ts_last(root, folder, plan, standins, xtb)
        scans = folder / "grids" / name
        outer = _read_scan_input(scans / "scan.inp")
        first = grid["axes"][0]["atoms"]
        h_acceptor = math.dist(pose[first[0]][1:], pose[first[1]][1:])
        check("both Drivers are hydrogens, each axis with a donor",
              [axis["kind"] for axis in grid["axes"]] == ["hydrogen"] * 2
              and all(axis.get("donor") for axis in grid["axes"]),
              f"{grid['axes']}")
        # The donor is a C-H: it ends at its broken target, 1.6 x the C-H
        # covalent sum, unless the start's H...acceptor is shorter.
        donor_end = min(h_acceptor, 1.6 * _covalent("C", "H"))
        check("the outer scan is concerted over both distances, ending at the "
              "H-C covalent sum and at the donor's broken target",
              code == 0 and outer["mode"] == "concerted"
              and math.isclose(outer["scans"][1][1], _covalent("H", "C"),
                               abs_tol=1e-5)
              and math.isclose(outer["scans"][2][1], donor_end, abs_tol=1e-5),
              f"{code} {outer} {(out + err)[-300:]}")
        frames = exroute.read_scan_profile(scans / "xtbscan.log")
        axis = grid["axes"][0]
        rows_ok, shown, checked = True, [], 0
        for prefix in ("coarse-row", "row"):
            for index in range(axis["points"]):
                inp_path = scans / f"{prefix}-{index}" / "scan.inp"
                if not inp_path.is_file():
                    continue
                checked += 1
                row = _read_scan_input(inp_path)
                frame = frames[index][1]
                held = row["constraints"][2:]
                want = [(a, b, math.dist(frame[a][1:], frame[b][1:]))
                        for a, b in (tuple(axis["atoms"]),
                                     tuple(axis["donor"]["atoms"]))]
                same = (len(held) == 2 and all(
                    (a, b) == (c, d) and math.isclose(v, w, abs_tol=1e-4)
                    for (a, b, v), (c, d, w) in zip(held, want)))
                rows_ok = rows_ok and same and row["mode"] == "concerted"
                shown.append((f"{prefix}-{index}", held, want))
        check("each row holds both outer distances at that row's outer frame",
              checked > 0 and rows_ok, f"checked={checked} {shown[:3]}")


def test_a_one_molecule_grid_writes_the_same_concerted_axis():
    print("\nH axis: a one-molecule Transferred hydrogen scans concerted too")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_h_shift_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        plan = plan_doc(folder)
        grid = plan["grids"][0] if plan.get("grids") else {}
        check("the plan holds a grid with one hydrogen axis",
              code == 0 and len(grid.get("axes", [])) == 1
              and grid["axes"][0]["kind"] == "hydrogen"
              and grid["axes"][0].get("donor"),
              f"{code} {grid.get('axes')} {(out + err)[-400:]}")
        standins = bench_arm_standins(root)
        name = exshared.scan_folder_name(grid)
        with _route_env(root, folder, root / "prepared", {name: "last"}):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(route_xtb(root)), "--cores", "1")
        written = _read_scan_input(folder / "grids" / name / "scan.inp")
        axis = grid["axes"][0]
        # The shifted H leaves a carbon: its donor ends at the C-H broken
        # target, 1.6 x the C-H covalent sum, unless the start's
        # H...acceptor is shorter.
        donor_end = min(axis["begin"], 1.6 * _covalent("C", "H"))
        check("the outer scan is concerted: H...acceptor to the covalent sum, "
              "donor-H to its broken target",
              written["mode"] == "concerted"
              and math.isclose(written["scans"][1][1],
                               _covalent("H", "O"), abs_tol=1e-5)
              and math.isclose(written["scans"][2][0], axis["donor"]["begin"],
                               abs_tol=1e-5)
              and math.isclose(written["scans"][2][1], donor_end,
                               abs_tol=1e-5),
              f"{written} {axis}")


def _one_molecule_h_shift_folder(root):
    """A screened one-molecule folder whose one Candidate moves a hydrogen:
    acetaldehyde's methyl H to the oxygen, an enolisation."""
    from chemchi.build import enumeration

    folder = one_molecule_rigid_folder(root, smiles="CC=O")
    document = candidates_doc(folder)
    labels, _side_of, before, _number = enumeration._side(document["partners"])
    after = sorted((before - {(0, 3)}) | {(2, 3)})
    chosen = enumeration.enumerate_sets(
        document["partners"], region=(("A", 0), ("A", 2), ("A", 3)),
        max_form=1, max_break=1, max_changes=2, product=(labels, after))
    if not chosen:
        raise AssertionError("the fixture found no hydrogen shift for CC=O")
    document["candidates"] = chosen
    write_candidates_doc(folder, document)
    return folder


def test_formed_reads_the_h_acceptor_pair_and_never_the_donor():
    print("\nformed: a hydrogen Driver is formed by its H...acceptor distance, "
          "whatever the donor-H pair reads")
    elements = ["C", "H", "O"]
    end = _covalent("H", "O")
    axes = [{"atoms": [1, 2], "kind": "hydrogen", "begin": 1.91, "end": end,
             "points": 3, "driver": 0,
             "donor": {"atoms": [0, 1], "begin": 1.09, "end": 1.91}}]

    def frame(h_acceptor, donor):
        # The hydrogen sits on the line between the carbon and the oxygen.
        return [("C", 0.0, 0.0, 0.0), ("H", donor, 0.0, 0.0),
                ("O", donor + h_acceptor, 0.0, 0.0)]

    def region(h_acceptor, donor):
        # Only the last point is the one asked about.
        return pot_grid.product_region(
            axes, [[frame(1.91, 1.09), frame(1.5, 1.5),
                    frame(h_acceptor, donor)]], elements)

    check("H...acceptor at its start with donor-H at its end is no product",
          region(1.91, 1.91) == [], f"{region(1.91, 1.91)}")
    check("H...acceptor at its end with donor-H at its start is the product",
          region(end, 1.09) == [(0, 2)], f"{region(end, 1.09)}")


def test_the_donor_pair_is_never_a_driver():
    print("\nformed: the donor-H pair is not a Driver in any grid")
    atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
             ("O", 3.0, 0.0, 0.0)]
    changes = [{"bond": [0, 1], "kind": "broken"},
               {"bond": [1, 2], "kind": "formed"}]
    found = pot_grid.classify(changes, atoms)
    axes = pot_grid.axes_for(found["drivers"])
    check("the grid has one axis and its donor pair is not among the Drivers",
          len(axes) == 1 and [tuple(d["bond"]) for d in found["drivers"]]
          == [(1, 2)] and axes[0]["donor"]["atoms"] == [0, 1],
          f"{axes} {found['drivers']}")


def test_a_hydrogen_axis_input_names_both_distances_and_the_held_pair():
    print("\ninput: a hydrogen axis writes a concerted scan of two distances")
    from chemchi.core.pot_step_route import axis_scan_input

    axis = {"atoms": [1, 2], "kind": "hydrogen", "begin": 1.91,
            "end": 0.97, "points": 2, "driver": 1,
            "donor": {"atoms": [0, 1], "begin": 1.09, "end": 1.91}}
    expected = """$constrain
  force constant=1.0
  distance: 2, 3, auto
  distance: 1, 2, auto
  distance: 1, 3, 1.720000
$scan
  mode=concerted
  1: 1.910000, 0.970000, 2
  2: 1.090000, 1.910000, 2
$end
"""
    written = axis_scan_input(axis, 2, [{"atoms": [0, 2], "value": 1.72}])
    check("both scanned pairs come first, then the held pair, in one "
          "concerted $scan", written == expected, written)


def test_resumed_optts_preserves_pal_and_refuses_over_budget():
    print("\nresources: resumed ORCA input keeps its %pal bytes and refuses over-budget --cores")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        full_dir = folder / "grids" / name / "full"
        full_dir.mkdir(parents=True, exist_ok=True)
        preserved = "%pal\n  nprocs 4\nend\n! XTB OptTS Freq\n* xyzfile 0 1 guess.xyz\n"
        (full_dir / "job.inp").write_text(preserved)
        with _route_env(root, folder, prepared, modes):
            code_bad, out_bad, err_bad = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "2")
        check("over-budget preserved input is refused before running and bytes stay intact",
              code_bad != 0
              and "requests 4 threads, exceeding --cores 2" in (out_bad + err_bad)
              and (full_dir / "job.inp").read_text() == preserved,
              f"{code_bad} {(out_bad + err_bad)[-400:]}")
        with _route_env(root, folder, prepared, modes):
            code_ok, out_ok, err_ok = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "4")
        check("sufficient --cores runs and preserves the original input bytes",
              code_ok == 0 and (full_dir / "job.inp").read_text() == preserved
              and record_section(folder / "grids" / name, "pass") is not None,
              f"{code_ok} {(out_ok + err_ok)[-400:]}")


def test_a_replan_keeps_two_candidates_grids_on_one_start_apart():
    """Two one-molecule Candidates on one pool member with the same Driver and
    different broken bonds own two grids; a replan that adds the second keeps
    both, and one that swaps them carries the new Candidate's grid."""
    from chemchi.core import pot_grid as ep
    from chemchi.core import graph as cgr
    atoms = (("C", 0.0, 0.0, 0.0), ("C", 1.54, 0.0, 0.0),
             ("C", 3.08, 0.0, 0.0), ("O", 0.0, 3.0, 0.0))
    x = {"rank": 1, "changes": [
        {"kind": cgr.FORMED, "atoms": [["A", 0], ["A", 3]]},
        {"kind": cgr.BROKEN, "atoms": [["A", 0], ["A", 1]]}]}
    y = {"rank": 2, "changes": [
        {"kind": cgr.FORMED, "atoms": [["A", 0], ["A", 3]]},
        {"kind": cgr.BROKEN, "atoms": [["A", 1], ["A", 2]]}]}
    kinds = [cgr.FORMED, cgr.BROKEN]
    gx = ep._grid_row("p1", x, [(0, 3), (0, 1)], kinds, atoms)
    gy = ep._grid_row("p1", y, [(0, 3), (1, 2)], kinds, atoms)
    check("two Candidates' grids are named apart", gx["name"] != gy["name"])
    merged, fresh = ep.replanned_grids([gx], [gx, gy])
    check("adding Y keeps both grids",
          sorted(g["answer"] for g in merged) == [1, 2] and fresh == 1,
          f"{[g['answer'] for g in merged]}, fresh {fresh}")
    merged, fresh = ep.replanned_grids([gy], [gx])
    check("swapping Y for X carries X's grid",
          [g["name"] for g in merged] == [gx["name"]] and fresh == 1,
          f"{[g['name'] for g in merged]}")

# --------------------------------------------------------------------------
# One Candidate per Driver set (ADR 0071).
# --------------------------------------------------------------------------
def test_a_plan_grids_one_candidate_per_driver_set():
    print("\nplan: two Candidates with the same Drivers get one grid set, and "
          "the other reads same Drivers as its holder")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root,
            [{"rank": 1, "entry": _explore_entry(True),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
             {"rank": 2, "entry": _explore_entry(False),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None, every_candidate=False)
        check("only the lower-ranked Candidate is gridded when neither breaks a bond",
              plan["grids"] and {grid["answer"] for grid in plan["grids"]} == {1},
              f"{[(grid['name'], grid['answer']) for grid in plan['grids']]}")
        code, out, err = pot_step_route(
            root, folder, "--plan", "--solvent", "none",
            "--orca", str(standins["orca"]), "--xtb", str(xtb),
            "--crest", str(standins["crest"]), "--cores", "1")
        check("the plan says how many Candidates it grids and names --every-candidate",
              code == 0 and "driver sets: 1 of 2 Candidates gridded \u00b7 1 share a "
              "gridded Candidate's Drivers \u00b7 0 symmetry images "
              "(--every-candidate grids each)" in out,
              f"{code} {out[-500:]} {err[-200:]}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                   "pot", "status", str(folder)])
        rows = {row["rank"]: row for row in (doc or {}).get("candidates") or []}
        check("--status reads the other Candidate as same Drivers as c1",
              code == 0 and rows.get(2, {}).get("stage") == "same Drivers as c1"
              and rows.get(2, {}).get("grids") == 0,
              f"{code} {rows} {err[-200:]}")
        code, out, err = pot_step_route(root, folder, "--status")
        check("its text row is quiet, like a Candidate with nothing to report",
              code == 0 and "same Drivers as" not in out
              and "1 more Candidates with nothing to report" in out,
              f"{code} {out[-500:]}")
        code, doc, err = _plan_json(root, folder, standins, xtb, "--every-candidate")
        check("--every-candidate grids both Candidates and says so",
              code == 0 and doc is not None
              and {grid["answer"] for grid in doc["grids"]} == {1, 2}
              and doc["driver_sets"]["every_candidate"] is True,
              f"{code} {doc and doc.get('driver_sets')} {err[-300:]}")
        code, out, err = pot_step_route(root, folder, "--status", "--every-candidate")
        check("--every-candidate is refused by a read tier",
              code == 2 and "unrecognized arguments: --every-candidate" in err,
              f"{code} {err[-200:]}")


def _driver_document(broken_second):
    """Two Candidates of a C2H6 + H2O pair forming the same C-O bond, the
    first breaking A's C-C bond (atoms 0-1), the second `broken_second`."""
    partner_a = {"label": "A", "job": "partners/A", "smiles": "CC",
                 "elements": ["C", "C", "H", "H", "H", "H", "H", "H"],
                 "bonds": [[0, 1], [0, 2], [0, 3], [0, 4], [1, 5], [1, 6], [1, 7]]}
    partner_b = {"label": "B", "job": "partners/B", "smiles": "O",
                 "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]}

    def changes(broken):
        return [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                {"atoms": [["A", broken[0]], ["A", broken[1]]], "kind": "broken"}]
    return {"schema": 5, "partners": [partner_a, partner_b],
            "candidates": [{"rank": 1, "changes": changes((0, 1)), "products": []},
                           {"rank": 2, "changes": changes(broken_second), "products": []}]}


def test_the_candidate_breaking_the_weakest_bonds_stands_for_its_driver_set():
    print("\ndriver sets: the Candidate whose broken bonds have the lowest Wiberg "
          "order is gridded, else the lowest rank")
    from chemchi.core import pot_drivers as exdrivers

    document = _driver_document((0, 2))
    check("two Candidates forming the same bond share a Driver set",
          exdrivers.driver_key(document, document["candidates"][0])
          == exdrivers.driver_key(document, document["candidates"][1]))
    orders = {"A": {(0, 1): 1.01, (0, 2): 0.92}}
    kept, shared = exdrivers.gridded(document, orders)
    check("the one breaking the weaker bond is gridded, and the other maps to it",
          [item["rank"] for item in kept] == [2] and shared == {1: 2},
          f"{[item['rank'] for item in kept]} {shared}")
    kept, shared = exdrivers.gridded(document, {})
    check("with no bond orders read, the lowest rank is gridded",
          [item["rank"] for item in kept] == [1] and shared == {2: 1},
          f"{[item['rank'] for item in kept]} {shared}")
    check("a reader maps the ungridded Candidate to the gridded one",
          exdrivers.same_drivers(document, {2}) == {1: 2})
    transfer = {"schema": 5, "partners": document["partners"], "candidates": [
        {"rank": 1, "products": [], "changes": [
            {"atoms": [["A", 2], ["B", 0]], "kind": "formed"},
            {"atoms": [["A", 0], ["A", 2]], "kind": "broken"}]},
        {"rank": 2, "products": [], "changes": [
            {"atoms": [["A", 5], ["B", 0]], "kind": "formed"},
            {"atoms": [["A", 1], ["A", 5]], "kind": "broken"}]}]}
    check("a Transferred hydrogen from another donor is another Driver set",
          exdrivers.driver_key(transfer, transfer["candidates"][0])
          != exdrivers.driver_key(transfer, transfer["candidates"][1]))


BLACK_BOX_TESTS = [
    "test_plan_writes_one_grid_per_start_with_the_worst_case_point_count",
    "test_ts_starts_from_the_bottleneck_point_and_records_the_guess_start",
    "test_resumed_optts_preserves_pal_and_refuses_over_budget",
    "test_early_stop_runs_no_row_after_the_stopping_row",
    "test_raising_the_ceiling_runs_only_the_not_computed_rows",
    "test_charged_concerted_is_an_unknown_option",
    "test_a_grid_whose_xtb_failed_reads_job_failed",
    "test_a_sigterm_during_a_two_axis_grid_ends_the_route",
    "test_rows_run_in_parallel_across_the_workers",
    "test_a_died_grid_reads_job_failed_while_the_route_runs_on",
    "test_a_failed_grid_starts_no_optts",
    "test_the_funnel_counts_distinct_ordered_driver_lists",
    "test_early_stop_with_no_route_to_the_product_reads_above_the_ceiling",
    "test_the_stopping_row_is_the_third_row",
    "test_story_six_an_unfinished_second_grid_reads_waiting",
]

def test_refined_guesses_never_jump_across_disjoint_bands():
    print("\ngrid: refined_guesses keeps disjoint refinement bands separate")
    from chemchi.core import pot_grid

    # Two disjoint bands: rows [0, 1, 2] and [6, 7, 8] out of 9 total rows,
    # with an uncomputed gap [3, 4, 5].
    sub_matrix = [
        [0.0, 10.0],   # row 0
        [5.0, 2.0],    # row 1
        [1.0, 3.0],    # row 2
        [1.0, 4.0],    # row 6
        [2.0, 6.0],    # row 7
        [0.5, 1.5],    # row 8
    ]
    guesses = pot_grid.refined_guesses(
        sub_matrix, {(5, 0)}, ([0, 1, 2, 6, 7, 8], 9))
    check("refined_guesses returns guesses from the disjoint bands",
          bool(guesses), f"guesses={guesses}")
    jumped = any(
        abs(a[0] - b[0]) > 1
        for guess in guesses
        for a, b in zip(guess["path"], guess["path"][1:])
    )
    check("no refined guess path jumps across an uncomputed row gap",
          not jumped, f"paths={[g['path'] for g in guesses]}")


def test_long_donor_queue_skips_exhausted_own_guesses_and_irc_skips_attempted():
    print("\nroute: long-donor queue skips exhausted own guesses and wave IRC tracks attempts")
    import tempfile
    from pathlib import Path
    from chemchi.core import pot_records, pot_step_route
    from chemchi.core.pot_plan import _how_ceiling
    from chemchi.core.pot_runtime import PotStepRequest

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        folder = tree / "grids" / "g1"
        folder.mkdir(parents=True)
        (folder / "attempt-1").mkdir()
        (folder / "attempt-2").mkdir()
        own = [
            {"base": folder, "point": [1, 1], "above_ceiling": False},
            {"base": folder, "point": [2, 2], "above_ceiling": False},
            {"base": folder, "point": [3, 3], "above_ceiling": False},
        ]
        ld_dir = folder / pot_step_route.LONG_DONOR
        ld = [{"base": ld_dir, "point": [1, 2], "above_ceiling": False}]
        pot_records.update_grid(
            folder,
            attempts=[
                {"attempt": 1, "guess": pot_step_route.guess_key(own[0])},
                {"attempt": 2, "guess": pot_step_route.guess_key(own[1])},
            ],
        )
        run = object.__new__(pot_step_route._RouteRun)
        run.tree = tree
        run.guesses = {"g1": [*own, *ld]}
        run.entries = [{"name": "g1", "folder": "g1"}]
        run.irc_attempted = set()
        queue = run._attempt_queue("g1", folder, run.guesses["g1"])
        check("exhausted own guesses are skipped so long-donor runs next",
              len(queue) == 1
              and pot_step_route.guess_key(queue[0][1])["scan"] == pot_step_route.LONG_DONOR,
              f"queue={queue}")
        check("_has_next_guess agrees when long-donor is left",
              run._has_next_guess("g1"), "expected True")
        # Once the long-donor guess is also tried, _has_next_guess must be False
        # even though own[2] was never tried.
        pot_records.update_grid(
            folder,
            attempts=[
                {"attempt": 1, "guess": pot_step_route.guess_key(own[0])},
                {"attempt": 2, "guess": pot_step_route.guess_key(own[1])},
                {"attempt": 3, "guess": pot_step_route.guess_key(ld[0])},
            ],
        )
        check("_has_next_guess ignores skipped own guesses after long-donor",
              not run._has_next_guess("g1"), "expected False")

        # Verify wave IRC records failed attempts so later waves do not re-run them.
        import threading
        run.stop = threading.Event()
        run.plan = pot_records.Plan(
            candidates=[], solvent=None, ceiling=150.0, starts=1, pool={},
            poses=[], aligned=[], grids=run.entries, conformers=None, crest={})
        run.charge = 0
        run.mult = 1
        run.cores = 1
        run.notes = []
        fake_pass = pot_records.Pass(
            scan="g1", kind="grid", answer=1, energy_eh=-1.0,
            imaginary=-500.0, imaginary_modes=[-500.0], pairs=[], attempt=1)
        run.run_irc(fake_pass)
        notes_after_first = len(run.notes)
        run.run_irc(fake_pass)
        check("failed IRC is recorded in irc_attempted and not re-run",
              ("g1", 1) in run.irc_attempted and len(run.notes) == notes_after_first,
              f"irc_attempted={run.irc_attempted}, notes={run.notes}")

        # Verify _how_ceiling preserves prior ceiling on replan.
        req = PotStepRequest(
            root=tree, liveness="auto", quiet_after=30.0, no_cache=False,
            folder=str(tree), status=False, plan_only=True, orca=None,
            xtb=None, crest=None, cores=1, solvent="water", ceiling=None,
            starts=None, pool=(), refresh_crest=(), crest_floor=None,
            no_irc=False, no_early_stop=False, all_rows=False, ts=None,
            every_candidate=False, crest_ok=False)
        check("_how_ceiling returns None when carrying over a prior ceiling",
              _how_ceiling(req, prior=200.0) is None,
              f"got {_how_ceiling(req, prior=200.0)!r}")


def test_prescreen_rejects_early_when_all_three_paths_exceed_margin():
    print("\nprescreen: rejects early when all three 1D paths exceed ceiling + 150")
    import tempfile
    from pathlib import Path

    check("PRESCREEN_MARGIN_KJ is 150.0",
          pot_grid.PRESCREEN_MARGIN_KJ == 150.0,
          f"{pot_grid.PRESCREEN_MARGIN_KJ}")
    check("should_prescreen requires a 2D grid with >= 3 points per axis",
          not pot_grid.should_prescreen([{"points": 7}])
          and not pot_grid.should_prescreen([{"points": 7}, {"points": 2}])
          and pot_grid.should_prescreen([{"points": 7}, {"points": 7}]),
          "")
    check("prescreen_exceeds is True only when every path has a point above cutoff",
          pot_grid.prescreen_exceeds([[0.0, 5.0], [4.0, 0.0], [0.0, 6.0]],
                                     lambda e: e > 3.0)
          and not pot_grid.prescreen_exceeds([[0.0, 5.0], [1.0, 2.0], [0.0, 6.0]],
                                             lambda e: e > 3.0)
          and not pot_grid.prescreen_exceeds([[None, None], [5.0], [5.0]],
                                             lambda e: e > 3.0),
          "")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        last = grid["axes"][0]["points"] - 1
        inner_pts = grid["axes"][1]["points"]
        # One high spike (> ceiling + 150) on each boundary leg and diagonal,
        # while other points stay low so row-wise E_stop alone would not stop.
        spike = [-20.001] * inner_pts
        spike[inner_pts // 2] = -19.8
        diag_pts = max(grid["axes"][0]["points"], inner_pts)
        diag_spike = [-20.001] * diag_pts
        diag_spike[diag_pts // 2] = -19.8
        energies = {
            name: [-20.001] * grid["axes"][0]["points"],
            f"{name}/row-0": spike,
            f"{name}/row-{last}": spike,
            f"{name}/prescreen-diag": diag_spike,
        }
        with _scan_energies(root, energies):
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        rows = _row_folders(folder, name)
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        check("only boundary rows ran and interior rows were skipped",
              code == 0 and rows == ["row-0", f"row-{last}"]
              and (folder / "grids" / name / "prescreen-diag").is_dir(),
              f"{code} rows={rows} {(out + err)[-300:]}")
        check("grid.json records above_ceiling=True and stopped_early=True",
              record.get("above_ceiling") is True
              and record.get("stopped_early") is True
              and record.get("guess") is None
              and record.get("not_computed", 0) > 0,
              f"{record}")
        code_s, status, err_s = run_json([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "pot", "status", str(folder)])
        stage = (status or {}).get("candidates", [{}])[0].get("stage")
        check("--status reads above the ceiling for a pre-screened grid",
              code_s == 0 and stage == "above the ceiling",
              f"{code_s} {stage} {(err_s or '')[-200:]}")


def test_prescreen_reuses_boundary_rows_when_any_path_stays_under_margin():
    print("\nprescreen: proceeds and reuses boundary rows when a 1D path stays under cutoff")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        n_rows = grid["axes"][0]["points"]
        last = n_rows - 1
        inner_pts = grid["axes"][1]["points"]
        # Both boundary legs exceed ceiling + 150, while the concerted diagonal
        # stays below it -> grid must proceed and reuse row-0 and row-{last}
        # with zero duplicate xtb runs.
        spike = [-20.001] * inner_pts
        spike[inner_pts // 2] = -19.8
        diag_pts = max(n_rows, inner_pts)
        energies = {
            name: [-20.001] * n_rows,
            f"{name}/row-0": spike,
            f"{name}/row-{last}": spike,
            f"{name}/prescreen-diag": [-20.001] * diag_pts,
        }
        calls_log = root / "route-xtb-calls.log"
        with _scan_energies(root, energies):
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        rows = _row_folders(folder, name)
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        lines = calls_log.read_text().splitlines() if calls_log.is_file() else []
        row0_calls = [ln for ln in lines if ln.endswith(f"/grids/{name}/row-0")]
        last_calls = [ln for ln in lines if ln.endswith(f"/grids/{name}/row-{last}")]
        check("all rows ran when diagonal stayed below threshold",
              code == 0 and len(rows) == n_rows
              and record.get("stopped_early") is not True
              and record["not_computed"] == 0,
              f"{code} rows={rows} stopped_early={record.get('stopped_early')} "
              f"not_computed={record.get('not_computed')} {(out + err)[-300:]}")
        check("pre-screened boundary rows row-0 and row-last ran exactly once",
              len(row0_calls) == 1 and len(last_calls) == 1,
              f"row-0 calls={len(row0_calls)}, row-{last} calls={len(last_calls)}")


def test_no_early_stop_bypasses_1d_prescreen():
    print("\nprescreen: --no-early-stop bypasses 1D pre-screen and evaluates all rows")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        n_rows = grid["axes"][0]["points"]
        last = n_rows - 1
        inner_pts = grid["axes"][1]["points"]
        spike = [-20.001] * inner_pts
        spike[inner_pts // 2] = -19.8
        diag_pts = max(n_rows, inner_pts)
        diag_spike = [-20.001] * diag_pts
        diag_spike[diag_pts // 2] = -19.8
        energies = {
            name: [-20.001] * n_rows,
            f"{name}/row-0": spike,
            f"{name}/row-{last}": spike,
            f"{name}/prescreen-diag": diag_spike,
        }
        with _scan_energies(root, energies):
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--no-early-stop",
                    "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        rows = _row_folders(folder, name)
        record = json.loads((folder / "grids" / name / "grid.json").read_text())
        grid_dir = folder / "grids" / name
        check("--no-early-stop skips prescreen folders and computes every row",
              code == 0 and len(rows) == n_rows
              and not (grid_dir / "prescreen-col").exists()
              and not (grid_dir / "prescreen-diag").exists()
              and record.get("stopped_early") is not True
              and record["not_computed"] == 0,
              f"{code} rows={rows} record={record} {(out + err)[-300:]}")


def test_prescreen_coarse_rejection_and_leg2_column_pass():
    print("\nprescreen: coarse-to-fine rejects early, and leg-2 column pass skips diagonal")
    import tempfile
    from pathlib import Path

    # (a) Coarse-to-fine (> 7x7) rejects early when all 3 coarse 1D paths exceed cutoff.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(4.0)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[atoms], partner_atoms=(atoms[:5], atoms[5:]))
        grid = plan["grids"][0]
        doc = plan_doc(folder)
        for axis in doc["grids"][0]["axes"]:
            axis["points"] = 9
        write_plan_doc(folder, doc)
        grid = doc["grids"][0]
        name = exshared.scan_folder_name(grid)
        c_rows = pot_grid.coarse_indices(grid["axes"][0]["points"])
        c_inner_pts = len(pot_grid.coarse_indices(grid["axes"][1]["points"]))
        spike = [-20.001] * c_inner_pts
        spike[c_inner_pts // 2] = -19.8
        diag_pts = max(len(c_rows), c_inner_pts)
        diag_spike = [-20.001] * diag_pts
        diag_spike[diag_pts // 2] = -19.8
        energies = {
            name: [-20.001] * grid["axes"][0]["points"],
            f"{name}/coarse-row-0": spike,
            f"{name}/coarse-row-{c_rows[-1]}": spike,
            f"{name}/prescreen-diag": diag_spike,
        }
        with _scan_energies(root, energies):
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        grid_dir = folder / "grids" / name
        coarse_folders = sorted(p.name for p in grid_dir.glob("coarse-row-*"))
        record = json.loads((grid_dir / "grid.json").read_text())
        check("coarse-to-fine grid rejects early with only coarse boundary rows",
              code == 0 and coarse_folders == ["coarse-row-0", f"coarse-row-{c_rows[-1]}"]
              and record.get("coarse_to_fine") is True
              and record.get("above_ceiling") is True
              and record.get("stopped_early") is True
              and record.get("refined_rows") == [],
              f"{code} folders={coarse_folders} record={record} {(out + err)[-300:]}")

    # (b) Leg 1 fails (row-last high), Leg 2 passes (row-0 + prescreen-col low)
    # -> skips prescreen-diag and proceeds with full 2D grid.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _row_path_route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        grid = plan["grids"][0]
        name = exshared.scan_folder_name(grid)
        n_rows = grid["axes"][0]["points"]
        inner_pts = grid["axes"][1]["points"]
        spike = [-20.001] * inner_pts
        spike[inner_pts // 2] = -19.8
        energies = {
            name: [-20.001] * n_rows,
            f"{name}/row-{n_rows - 1}": spike,
            f"{name}/row-0": [-20.001] * inner_pts,
            f"{name}/prescreen-col": [-20.001] * n_rows,
        }
        with _scan_energies(root, energies):
            with _route_env(root, folder, root / "prepared", {}):
                code, out, err = pot_step_route(
                    root, folder, "--ts", "--orca", str(standins["orca"]),
                    "--xtb", str(xtb), "--crest", str(standins["crest"]),
                    "--cores", "1")
        grid_dir = folder / "grids" / name
        rows = _row_folders(folder, name)
        check("leg-2 column pass short-circuits before prescreen-diag and runs all rows",
              code == 0 and len(rows) == n_rows
              and (grid_dir / "prescreen-col").is_dir()
              and not (grid_dir / "prescreen-diag").exists(),
              f"{code} rows={rows} col={(grid_dir / 'prescreen-col').exists()} "
              f"diag={(grid_dir / 'prescreen-diag').exists()} {(out + err)[-300:]}")


def test_double_approach_stops_closer_to_covalent_sum():
    print("\nclassification: a double-approach grid stops at covalent sum + "
          "DOUBLE_APPROACH_EXTRA, while a single-approach grid keeps APPROACH_EXTRA")
    atoms = [("C", 0.0, 0.0, 0.0), ("O", 2.6, 0.0, 0.0),
             ("C", 0.0, 2.6, 0.0), ("O", 2.6, 2.6, 0.0)]
    single = pot_grid.classify([{"bond": [0, 1], "kind": "formed"}], atoms)
    double = pot_grid.classify([{"bond": [0, 1], "kind": "formed"},
                                {"bond": [2, 3], "kind": "formed"}], atoms)
    co_sum = _covalent("C", "O")
    check("single approach uses APPROACH_EXTRA",
          math.isclose(single["drivers"][0]["target"],
                       co_sum + pot_grid.APPROACH_EXTRA),
          f"{single['drivers'][0]['target']}")
    check("double approach uses DOUBLE_APPROACH_EXTRA",
          all(math.isclose(driver["target"],
                           co_sum + pot_grid.DOUBLE_APPROACH_EXTRA)
              for driver in double["drivers"]),
          f"{double['drivers']}")


def test_imaginary_mode_and_displaced_geometries():
    print("\ndisplaced IRC: parses the most negative normal mode from job.hess "
          "and displaces ts.xyz symmetrically by IRC_DISPL_ANGSTROM")
    import tempfile
    from pathlib import Path
    from chemchi.core.pot_step_route import (
        IRC_DISPL_ANGSTROM,
        _displaced_geometries,
        _imaginary_mode,
    )

    hess_text = (
        "$orca_hessian_file\n"
        "$vibrational_frequencies\n2\n0 0.0\n1 -450.5\n"
        "$normal_modes\n6 2\n0 1\n"
        "0 0.0 0.3\n1 0.0 0.4\n2 0.0 0.0\n"
        "3 0.0 -0.3\n4 0.0 -0.4\n5 0.0 0.0\n$end\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "full").mkdir()
        (folder / "full" / "job.hess").write_text(hess_text)
        (folder / "full" / "ts.xyz").write_text(
            "2\nts\nH 0.0 0.0 0.0\nH 1.0 0.0 0.0\n")
        mode = _imaginary_mode(folder / "full" / "job.hess")
        check("parses the 2-atom imaginary eigenvector",
              mode == [(0.3, 0.4, 0.0), (-0.3, -0.4, 0.0)], f"{mode}")
        displaced = _displaced_geometries(folder)
        assert displaced is not None
        f0, b0 = displaced["F"][0], displaced["B"][0]
        step = math.hypot(f0[1], f0[2])
        check("displaces symmetrically by IRC_DISPL_ANGSTROM",
              math.isclose(step, IRC_DISPL_ANGSTROM, abs_tol=1e-6)
              and math.isclose(f0[1], -b0[1], abs_tol=1e-6)
              and math.isclose(f0[2], -b0[2], abs_tol=1e-6),
              f"{displaced}")
        (folder / "full" / "job.hess").write_text(
            "$vibrational_frequencies\n1\n0 120.0\n$end\n")
        check("returns None when no imaginary frequency exists",
              _imaginary_mode(folder / "full" / "job.hess") is None)


def test_optts_collapsed_detects_drop_below_floor():
    print("\n_optts_collapsed detects an OptTS starting above the floor and "
          "dropping below it")
    import tempfile
    from pathlib import Path
    from chemchi.core.pot_step_route import _optts_collapsed

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "job.out"
        out.write_text(
            "FINAL SINGLE POINT ENERGY -75.000000\n"
            "FINAL SINGLE POINT ENERGY -75.020000\n")
        check("collapses when starting above -75.01 and dropping below it",
              _optts_collapsed(out, -75.01))
        check("does not collapse when floor is below both energies",
              not _optts_collapsed(out, -75.05))
        check("does not collapse when starting already below the floor",
              not _optts_collapsed(out, -74.99))


SLOW_TESTS = [
    "test_a_died_grid_reads_job_failed_while_the_route_runs_on",
    "test_a_pass_merged_into_a_no_change_saddle_tries_its_next_guess",
]

TESTS = [
    "test_a_plan_grids_one_candidate_per_driver_set",
    "test_the_candidate_breaking_the_weakest_bonds_stands_for_its_driver_set",
    "test_classification_h_transfer_has_the_heavy_and_h_formed_bonds",
    "test_a_donor_never_ends_past_the_start_h_acceptor_distance",
    "test_an_h_h_donor_keeps_the_start_h_acceptor_end",
    "test_classification_an_h_h_bond_formed_by_two_transferred_hydrogens_is_one_driver",
    "test_classification_two_formed_heavy_bonds_are_both_drivers",
    "test_classification_one_formed_bond_is_the_only_driver",
    "test_classification_keeps_the_two_largest_changes",
    "test_classification_keeps_two_heavy_drivers_over_a_larger_hydrogen_one",
    "test_classification_a_dissociation_drives_the_broken_bond_to_one_point_six",
    "test_classification_serves_one_molecule_and_two_partners",
    "test_a_driver_is_formed_at_its_axis_end_or_within_the_bond_limit",
    "test_bottleneck_takes_the_longer_lower_max_route",
    "test_bottleneck_a_cliff_gives_the_last_point_before_it",
    "test_bottleneck_with_no_product_region_gives_no_peak",
    "test_bottleneck_with_the_pose_as_the_highest_gives_no_peak",
    "test_guesses_cross_a_second_ridge_and_stop_above_the_ceiling",
    "test_plan_writes_one_grid_per_start_with_the_worst_case_point_count",
    "test_a_replan_keeps_two_candidates_grids_on_one_start_apart",
    "test_ts_starts_from_the_bottleneck_point_and_records_the_guess_start",
    "test_failed_optts_attempts_cap_at_two_while_irc_step_asides_keep_going",
    "test_a_failed_attempt_moves_aside_and_the_next_guess_runs",
    "test_an_attempt_that_passes_runs_no_second_attempt",
    "test_a_saddle_with_no_change_steps_aside_and_the_next_guess_runs",
    "test_the_last_guesss_no_change_saddle_stands",
    "test_a_gas_phase_ion_pair_saddle_steps_aside_and_the_next_guess_runs",
    "test_an_ion_pair_saddle_stands_in_a_solvent",
    "test_a_pass_merged_into_a_no_change_saddle_tries_its_next_guess",
    "test_a_hydrogen_grid_with_no_change_rescans_on_the_long_donor_end",
    "test_a_hydrogen_grid_whose_own_attempt_fails_rescans",
    "test_a_hydrogen_grid_whose_saddle_changes_bonds_runs_no_rescan",
    "test_a_structures_charge_class_follows_its_formal_charges",
    "test_grid_json_records_every_guess_and_status_counts_attempts",
    "test_a_rerun_continues_the_attempt_it_stopped_in",
    "test_early_stop_runs_no_row_after_the_stopping_row",
    "test_raising_the_ceiling_runs_only_the_not_computed_rows",
    "test_charged_concerted_is_an_unknown_option",
    "test_the_old_scan_kinds_are_gone_from_the_package",
    "test_the_axis_inputs_are_the_measured_ones",
    "test_the_stand_in_places_each_frame_at_its_constraint",
    "test_the_product_region_is_read_from_the_returned_geometry",
    "test_a_strained_axis_end_short_of_its_target_is_still_the_product",
    "test_bottleneck_a_stopped_point_on_the_only_route_gives_no_guess",
    "test_early_stop_keeps_the_same_guess_under_the_ceiling",
    "test_a_grid_whose_xtb_failed_reads_job_failed",
    "test_a_sigterm_during_a_two_axis_grid_ends_the_route",
    "test_rows_run_in_parallel_across_the_workers",
    "test_stage_resource_policy_blocktime_and_core_detection",
    "test_a_died_grid_reads_job_failed_while_the_route_runs_on",
    "test_a_failed_grid_starts_no_optts",
    "test_the_funnel_counts_distinct_ordered_driver_lists",
    "test_early_stop_with_no_route_to_the_product_reads_above_the_ceiling",
    "test_the_stopping_row_is_the_third_row",
    "test_story_six_an_unfinished_second_grid_reads_waiting",
    "test_a_failed_grid_reads_job_failed_while_the_route_lives",
    "test_a_candidate_reads_only_the_grids_of_its_own_starts",
    "test_two_one_d_grids_share_the_workers",
    "test_a_dropped_hydrogen_driver_leaves_its_donor_bond_a_consequence",
    "test_an_inner_hydrogen_axis_scans_both_bonds_concerted",
    "test_an_outer_hydrogen_axis_is_concerted_and_rows_hold_both_distances",
    "test_a_one_molecule_grid_writes_the_same_concerted_axis",
    "test_formed_reads_the_h_acceptor_pair_and_never_the_donor",
    "test_the_donor_pair_is_never_a_driver",
    "test_a_hydrogen_axis_input_names_both_distances_and_the_held_pair",
    "test_resumed_optts_preserves_pal_and_refuses_over_budget",
    "test_an_unconverged_full_optts_retries_once_from_its_lowest_gradient_geometry",
    "test_a_spent_retry_is_not_run_again",
    "test_the_lowest_gradient_geometry_reads_every_cycle",
    "test_refined_guesses_never_jump_across_disjoint_bands",
    "test_long_donor_queue_skips_exhausted_own_guesses_and_irc_skips_attempted",
    "test_prescreen_rejects_early_when_all_three_paths_exceed_margin",
    "test_prescreen_reuses_boundary_rows_when_any_path_stays_under_margin",
    "test_no_early_stop_bypasses_1d_prescreen",
    "test_prescreen_coarse_rejection_and_leg2_column_pass",
    "test_imaginary_mode_and_displaced_geometries",
    "test_optts_collapsed_detects_drop_below_floor",
    "test_double_approach_stops_closer_to_covalent_sum",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
