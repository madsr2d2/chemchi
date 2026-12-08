"""A two-partner exploration's Aligned ECs: the fit as a pure function, the
conformer pairs and symmetry images a start is built from, and the plan that
builds each Candidate's starts from the partners' conformers and docks
nothing. Every expected distance comes from the covalent radii written here,
never from the code under test."""
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    step_doc,
    _explore_entry,
    _finished_supplied_search,
    _heavy_pair_atoms,
    _ensemble_frames,
    _plan_folder,
    _plan_two_flexible,
    _propose_enumerate,
    _proton_entry,
    _route_env,
    _route_plan_run,
    _two_heavy_entry,
    bench_arm_standins,
    pot_step_route,
    route_xtb,
    candidates_doc,
    drop_plan,
    plan_doc,
    reference_doc,
    write_candidates_doc,
)

from chemchi.build import aligned
from chemchi.core import pot_aligned as explaligned
from chemchi.core import pot_shared as exshared

# Cordero radii, as the spec's evidence quotes them.
RADII = {"H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66}
EXTRA = 1.2


def _target(first, second):
    return RADII[first] + RADII[second] + EXTRA


def _ethane(shift=0.0):
    """Ethane's seven heavy-and-H atoms as hand-built coordinates."""
    return [("C", shift, 0.0, 0.0), ("C", shift + 1.53, 0.0, 0.0),
            ("H", shift - 0.36, 1.03, 0.0), ("H", shift - 0.36, -0.51, 0.89),
            ("H", shift - 0.36, -0.51, -0.89), ("H", shift + 1.89, 1.03, 0.0),
            ("H", shift + 1.89, -0.51, 0.89), ("H", shift + 1.89, -0.51, -0.89)]


def _limit(first, second):
    return 2.0 if "H" in (first, second) else 2.8


# --------------------------------------------------------------------------
# The fit
# --------------------------------------------------------------------------
def test_the_fit_lands_a_reachable_pair_on_its_target_and_clashes_none():
    print("\nfit: a reachable forming pair lands within 0.05 A of its target, "
          "and no other contact is under its clash limit")
    a, b = _ethane(), _ethane()
    found = aligned.fit(a, b, [(1, 0)], seed=7)
    atoms = found.atoms
    count = len(a)
    distance = math.dist(atoms[1][1:], atoms[count][1:])
    want = _target("C", "C")
    check("the forming C-C sits at the covalent sum + 1.2 A",
          abs(distance - want) < 0.05 and abs(found.targets[0] - want) < 1e-9,
          f"{distance} against {want}")
    worst = min(math.dist(atoms[i][1:], atoms[count + j][1:])
                - _limit(atoms[i][0], atoms[count + j][0])
                for i in range(count) for j in range(len(b))
                if (i, j) != (1, 0))
    check("no other pair of atoms between the partners is under its limit",
          worst > -0.05, f"worst margin {worst}")
    check("the fit's cost is under the strain threshold",
          found.cost < aligned.STRAIN_COST, f"{found.cost}")
    check("partner A's atoms come back unmoved",
          [tuple(atom) for atom in atoms[:count]]
          == [tuple(atom) for atom in a], f"{atoms[:2]}")


def test_the_fit_repeats_for_a_seed_and_the_seed_is_the_only_randomness():
    print("\nfit: the same seed gives the same coordinates")
    a, b = _ethane(), _ethane(3.0)
    one = aligned.fit(a, b, [(1, 0)], seed=11)
    two = aligned.fit(a, b, [(1, 0)], seed=11)
    check("the same inputs and seed give the same atoms and cost",
          one.atoms == two.atoms and one.cost == two.cost, f"{one.cost}")
    other = aligned.fit(a, b, [(1, 0)], seed=12)
    check("another seed is allowed to differ but meets the target as well",
          abs(math.dist(other.atoms[1][1:], other.atoms[len(a)][1:])
              - _target("C", "C")) < 0.05, f"{other.cost}")


def test_two_pairs_that_cannot_both_be_met_cost_more_than_the_threshold():
    print("\nfit: forming pairs that cannot both be met give a cost above "
          "the strain threshold")
    # Partner A's two heavy atoms are 9 A apart and B's are 1.5 A apart: one
    # B atom cannot be 2.72 A from one and the other 2.72 A from the other.
    a = [("C", 0.0, 0.0, 0.0), ("C", 9.0, 0.0, 0.0)]
    b = [("C", 0.0, 0.0, 0.0), ("C", 1.5, 0.0, 0.0)]
    found = aligned.fit(a, b, [(0, 0), (1, 1)], seed=3)
    check("the cost is over the strain threshold",
          found.cost > aligned.STRAIN_COST, f"{found.cost}")


def test_the_strain_threshold_and_the_clash_limits_are_the_spec_values():
    print("\nfit: the named constants are the spec's")
    from chemchi.core import bondset

    check("strain 2.0, clash 2.8 heavy and 2.0 with H, extra 1.2 A",
          (aligned.STRAIN_COST, aligned.CLASH_HEAVY, aligned.CLASH_H,
           bondset.ALIGNED_EXTRA) == (2.0, 2.8, 2.0, 1.2),
          f"{aligned.STRAIN_COST} {aligned.CLASH_HEAVY} {aligned.CLASH_H}")


# --------------------------------------------------------------------------
# The conformer pairs and the symmetry images
# --------------------------------------------------------------------------
def _conformers(count, base=-10.0, step=0.001):
    return [explaligned.Conformer(number, (("C", 0.0, 0.0, 0.0),),
                                  base + (number - 1) * step)
            for number in range(1, count + 1)]


def test_conformer_pairs_spread_over_unused_conformers():
    print("\npairs: the lowest pair, then the lowest pair of unused conformers")
    rigid = _conformers(1)
    flexible = _conformers(6)

    def numbers(pairs):
        return [(a.number, b.number) for a, b in pairs]

    check("a rigid A gives N different conformers of B, in energy order",
          numbers(explaligned.choose_pairs(rigid, flexible, 3))
          == [(1, 1), (1, 2), (1, 3)],
          f"{numbers(explaligned.choose_pairs(rigid, flexible, 3))}")
    check("two rigid partners give one pair, however many are asked",
          numbers(explaligned.choose_pairs(rigid, _conformers(1), 2))
          == [(1, 1)], "")
    check("two flexible partners use a conformer of each that is unused",
          numbers(explaligned.choose_pairs(_conformers(4), _conformers(3), 3))
          == [(1, 1), (2, 2), (3, 3)],
          f"{numbers(explaligned.choose_pairs(_conformers(4), _conformers(3), 3))}")
    check("once one partner is used up the other's unused conformers follow",
          numbers(explaligned.choose_pairs(_conformers(4), _conformers(3), 4))
          == [(1, 1), (2, 2), (3, 3), (4, 1)],
          f"{numbers(explaligned.choose_pairs(_conformers(4), _conformers(3), 4))}")
    check("pairs are taken by summed energy, not by number",
          numbers(explaligned.choose_pairs(
              [explaligned.Conformer(1, (), -9.0),
               explaligned.Conformer(2, (), -10.0)],
              [explaligned.Conformer(1, (), -9.0),
               explaligned.Conformer(2, (), -8.0)], 1)) == [(2, 1)], "")


class _Document:
    """The partners of a set, as the symmetry search reads them."""

    def __init__(self, partners):
        self.partners = partners


def test_the_fit_tries_every_symmetry_image_and_keeps_the_exposed_one():
    print("\nsymmetry: a set whose reacting atom is buried by the conformer "
          "is fitted through its image")
    # B is a carbon with two equivalent oxygens and two equivalent methyls in
    # its graph; its conformer wraps a cage of fourteen atoms round oxygen 0
    # and leaves oxygen 1 open, so only the image of the set that reacts at
    # oxygen 1 fits.
    b_atoms = [("O", 0.0, 0.0, 0.0), ("O", 6.0, 0.0, 0.0),
               ("C", 3.0, 0.0, 0.0)]
    cage = [(x, y, z) for x in (-1.0, 1.0) for y in (-1.0, 1.0)
            for z in (-1.0, 1.0)]
    cage += [(1.4, 0.0, 0.0), (-1.4, 0.0, 0.0), (0.0, 1.4, 0.0),
             (0.0, -1.4, 0.0), (0.0, 0.0, 1.4), (0.0, 0.0, -1.4)]
    b_atoms += [("C", x, y, z) for x, y, z in cage]
    b_bonds = [[2, 0], [2, 1]] + [[2, 3 + index] for index in range(len(cage))]
    b_elements = [atom[0] for atom in b_atoms]
    a_atoms = [("C", 0.0, 0.0, 0.0), ("H", 0.0, 1.09, 0.0)]
    document = _Document([
        {"label": "A", "elements": ["C", "H"], "bonds": [[0, 1]]},
        {"label": "B", "elements": b_elements, "bonds": b_bonds}])
    changes = [{"atoms": [["A", 0], ["B", 0]], "classes": [0, 0],
                "kind": "formed"}]
    a = explaligned.Conformer(1, tuple(a_atoms), -1.0)
    b = explaligned.Conformer(1, tuple(b_atoms), -1.0)
    symmetry = explaligned.Symmetry(document)
    images = symmetry.images(changes)
    exposed = [image for image in images
               if image[0]["atoms"][1] == ["B", 1]]
    check("the set's own image comes first and the other oxygen is an image",
          images[0] == changes and len(exposed) == 1, f"{images}")
    fit, pairs, position, chosen = explaligned.fit_set(
        symmetry, a, b, changes, seed=5)
    own = aligned.fit(a.atoms, b.atoms, [(0, 0)], seed=5)
    check("the fit picks the exposed oxygen and is under the strain threshold",
          chosen[0]["atoms"][1] == ["B", 1] and pairs == [(0, 1)]
          and position != 0 and fit.cost < aligned.STRAIN_COST,
          f"{chosen} {pairs} {fit.cost}")
    check("without the image search the buried oxygen is strained",
          own.cost > aligned.STRAIN_COST and own.cost > fit.cost,
          f"{own.cost} against {fit.cost}")


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------
def _aligned_plan(root, folder, standins, xtb, *extra):
    with _route_env(root, folder, root / "prepared") as calls:
        code, out, err = _route_plan_run(root, folder, standins, xtb, *extra)
    return code, out, err, calls


def _candidates(folder):
    return candidates_doc(folder)["candidates"]


def _read(folder):
    return plan_doc(folder)


def test_a_plan_writes_starts_per_candidate_and_docks_nothing():
    print("\nplan: starts per Candidate over the lowest conformer pairs, with "
          "no docking")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 6, smiles=("C", "OCCC"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, calls = _aligned_plan(root, folder, standins, xtb,
                                      "--starts", "2")
        plan = _read(folder)
        candidates = _candidates(folder)
        by_rank = {}
        for entry in plan["aligned"]:
            by_rank.setdefault(entry["answer"], []).append(entry)
        check("the plan exits 0 and builds exactly two starts per Candidate",
              code == 0 and candidates
              and all(len(by_rank.get(item["rank"], [])) == 2
                      for item in candidates),
              f"{code} {[len(v) for v in by_rank.values()]} {(out + err)[-400:]}")
        check("the starts are the lowest pair, then the lowest pair with an "
              "unused conformer of B (A is rigid: its one geometry)",
              all([(e["conformers"]["A"], e["conformers"]["B"]) for e in rows]
                  == [(1, 1), (1, 2)] for rows in by_rank.values()),
              f"{[[e['conformers'] for e in rows] for rows in by_rank.values()][:1]}")
        text = calls.read_text() if calls.is_file() else ""
        check("it writes no dock folder and the stand-in saw no xtb dock",
              not (folder / "dock").exists()
              and " dock " not in f" {text} ".replace("\n", " "),
              f"{(folder / 'dock').exists()} {text[:200]}")
        check("the text and the JSON state the start, strained and grid "
              "counts",
              f"aligned: {len(plan['aligned'])} starts · 0 strained" in out
              and f"grids: {len(plan['grids'])}" in out,
              out[-500:])
        code, doc, _err = _aligned_json_plan(root, folder, standins, xtb)
        check("--plan --json counts aligned and strained and lists the grids",
              code == 0 and doc["aligned"] == len(plan["aligned"])
              and doc["strained"] == 0 and len(doc["grids"]) == len(plan["grids"]),
              f"{code} {doc and {k: doc[k] for k in ('aligned', 'strained')}}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 6, smiles=("C", "OCCC"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                       "--starts", "3")
        by_rank = {}
        for entry in _read(folder)["aligned"]:
            by_rank.setdefault(entry["answer"], []).append(entry)
        check("--starts 3 builds three per Candidate",
              code == 0 and all(len(rows) == 3 for rows in by_rank.values()),
              f"{code} {[len(v) for v in by_rank.values()]}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, None, smiles=("C", "C"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                       "--starts", "2")
        plan = _read(folder)
        check("two rigid partners give one start per Candidate and the plan "
              "states the count",
              code == 0 and len(plan["aligned"]) == len(_candidates(folder))
              and f"aligned: {len(plan['aligned'])} starts" in out,
              f"{code} {len(plan['aligned'])} {out[-300:]}")


def _aligned_json_plan(root, folder, standins, xtb):
    from support.fixtures import run_json

    with _route_env(root, folder, root / "prepared"):
        return run_json(["--root", str(root), "--liveness", "mtime",
                         "--no-cache", "pot", "ts", str(folder), "--plan-only", "--solvent", "none", "--orca", str(standins["orca"]),
                         "--xtb", str(xtb), "--crest", str(standins["crest"]),
                         "--cores", "1"])


def test_each_start_has_its_record_files_and_the_set_signature():
    print("\nstart: its folder holds the fit input, the held relaxation and "
          "its record, and carries the set signature")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, None, smiles=("C", "C"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, calls = _aligned_plan(root, folder, standins, xtb,
                                      "--solvent", "water")
        plan = _read(folder)
        candidates = {item["rank"]: item for item in _candidates(folder)}
        entry = plan["aligned"][0]
        directory = folder / "starts" / entry["name"]
        names = sorted(path.name for path in directory.iterdir())
        check("the folder holds the fit's input, the relaxation's input and "
              "output and the record",
              code == 0 and all(name in names for name in (
                  "fit-input.xyz", "relax.xyz", "hold.inp", "job.out",
                  "xtbopt.xyz", "start.json")), f"{code} {names}")
        record = json.loads((directory / "start.json").read_text())
        check("the record holds the fit cost, the relaxed forming distances "
              "and the energy",
              {"fit_cost", "forming", "energy_eh", "strained"} <= set(record)
              and record["energy_eh"] is not None
              and all({"atoms", "target", "distance"} == set(row)
                      for row in record["forming"]),
              f"{record}")
        signature = exshared.set_signature(candidates[entry["answer"]]["changes"])
        check("the record, the plan entry and the folder name carry the "
              "set's signature",
              record["signature"] == signature
              and entry["signature"] == signature
              and entry["name"].startswith("s" + explaligned._digest(signature)),
              f"{entry['name']}")
        hold = (directory / "hold.inp").read_text().splitlines()
        want = [row for row in record["forming"]]
        wanted = []
        for row in want:
            first, second = row["atoms"]
            wanted.append(f"  distance: {first + 1}, {second + 1}, "
                          f"{row['target']:.6f}")
        elements = [atom.split()[0] for atom in
                    (directory / "relax.xyz").read_text().splitlines()[2:]]
        sums = [RADII[elements[a]] + RADII[elements[b]] + EXTRA
                for a, b in (row["atoms"] for row in want)]
        check("the held input holds each forming pair at its covalent sum + "
              "1.2 A with force constant 1.0",
              hold[0] == "$constrain" and hold[1] == "  force constant=1.0"
              and hold[2:-1] == wanted and hold[-1] == "$end"
              and all(abs(row["target"] - total) < 1e-6
                      for row, total in zip(want, sums)),
              f"{hold} {sums}")
        command = (directory / "job.xtb").read_text().split()
        logged = [line for line in calls.read_text().splitlines()
                  if "hold.inp" in line]
        check("the relaxation is one xtb --opt --gfnff in the run's solvent at "
              "the complex's charge and spin, as the stand-in saw it",
              "--opt" in command and "--gfnff" in command
              and "--gfn2" not in command
              and command[command.index("--alpb") + 1]
              == "water" and command[command.index("--chrg") + 1] == "0"
              and command[command.index("--uhf") + 1] == "0"
              and logged and "--gfnff" in logged[0]
              and "--gfn2" not in logged[0]
              and "--alpb water" in logged[0]
              and "--chrg 0 --uhf 0" in logged[0],
              f"{command} {logged[:1]}")


def test_a_start_is_the_same_whatever_its_candidates_rank():
    print("\nseed: a Candidate's start does not depend on its rank")
    runs = []
    for order in ((1, 2), (2, 1)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entries = [{"rank": order[0], "entry": _explore_entry(True)},
                       {"rank": order[1], "entry": _proton_entry()}]
            folder, _ = _plan_folder(root, sorted(
                entries, key=lambda item: item["rank"]),
                poses=None)
            standins, xtb = bench_arm_standins(root), route_xtb(root)
            code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                           "--starts", "1")
            plan = _read(folder)
            found = {}
            for entry in plan["aligned"]:
                found[entry["signature"]] = (
                    entry["name"],
                    (folder / "starts" / entry["name"]
                     / "xtbopt.xyz").read_text())
            runs.append((code, found))
    check("both plans ran and hold the same two Candidates' starts, by "
          "signature, with the same names and coordinates",
          runs[0][0] == 0 and runs[1][0] == 0 and len(runs[0][1]) == 2
          and runs[0][1] == runs[1][1], f"{[sorted(r[1]) for r in runs]}"[:200])


def test_changed_inputs_rename_the_affected_starts_only():
    print("\nstale: a changed solvent, starts or conformer renames the "
          "affected starts and their grids, and an unchanged start keeps both")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 5, smiles=("C", "OCCC"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                       "--starts", "2")
        first = _read(folder)
        names = {(e["answer"], e["conformers"]["B"]): e["name"]
                 for e in first["aligned"]}
        grids = {(g["answer"], g["start"]): g["name"] for g in first["grids"]}
        marks = {name: (folder / "starts" / name / "start.json").stat().st_mtime_ns
                 for name in names.values()}
        # Another --starts keeps the first two starts and adds a third.
        code2, out2, err2, _calls = _aligned_plan(root, folder, standins, xtb,
                                          "--starts", "3")
        second = _read(folder)
        again = {(e["answer"], e["conformers"]["B"]): e["name"]
                 for e in second["aligned"]}
        check("--starts 3 keeps the two starts' names and files and adds one "
              "per Candidate",
              code == 0 and code2 == 0
              and all(again[key] == name for key, name in names.items())
              and len(again) == len(names) + len(_candidates(folder))
              and all((folder / "starts" / name / "start.json").stat()
                      .st_mtime_ns == marks[name] for name in names.values())
              and {g["name"] for g in second["grids"]}
              >= set(grids.values()),
              f"{code} {code2} {len(again)} {len(names)} {err2[-200:]}")
        # A replaced conformer of B changes only the starts built from it.
        crest = folder / "pools" / "B" / "crest_conformers.xyz"
        frames = crest.read_text().split("\n")
        size = int(frames[0])
        second_frame = size + 2
        for index in range(second_frame + 2, second_frame + 2 + size):
            parts = frames[index].split()
            frames[index] = (f"{parts[0]} {float(parts[1]) + 0.5:.8f} "
                             f"{parts[2]} {parts[3]}")
        crest.write_text("\n".join(frames))
        code3, out3, err3, _calls = _aligned_plan(root, folder, standins, xtb,
                                          "--starts", "3")
        third = _read(folder)
        renamed = {(e["answer"], e["conformers"]["B"]): e["name"]
                   for e in third["aligned"]}
        check("a replaced B conformer renames the starts built from it and "
              "no others",
              code3 == 0
              and all(renamed[key] != again[key] for key in again
                      if key[1] == 2)
              and all(renamed[key] == again[key] for key in again
                      if key[1] != 2), f"{code3} {err3[-200:]}")
        old_grids = {g["name"] for g in second["grids"]}
        new_grids = {g["name"] for g in third["grids"]}
        check("the rebuilt starts' grids are new folders that start fresh",
              any(name not in old_grids for name in new_grids)
              and not any((folder / "grids" / name / "grid.json").exists()
                          for name in new_grids - old_grids),
              f"{len(new_grids - old_grids)}")
    # A first plan at another solvent builds every start again.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, None, smiles=("C", "C"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb)
        before = _read(folder)
        drop_plan(folder)
        code4, out4, err4, _calls = _aligned_plan(root, folder, standins, xtb,
                                                  "--solvent", "water")
        after = _read(folder)
        check("a changed solvent gives every start a new name, and its grid",
              code == 0 and code4 == 0 and after["aligned"]
              and not ({e["name"] for e in after["aligned"]}
                       & {e["name"] for e in before["aligned"]})
              and not ({g["name"] for g in after["grids"]}
                       & {g["name"] for g in before["grids"]}),
              f"{code} {code4} {err4[-200:]}")


def test_a_set_that_cannot_be_met_is_marked_strained_and_still_gets_a_grid():
    print("\nstrain: a start over the fit threshold is marked strained and "
          "still runs")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = _heavy_pair_atoms(2.0)
        # Partner A's carbon and oxygen are 9 A apart: B's, 1.9 A apart, cannot
        # sit 2.7 A from the carbon and 2.5 A from the oxygen at once.
        atoms[1] = ("O", 0.0, 0.0, 9.0)
        folder, _written = _plan_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None, partner_atoms=(atoms[:5], atoms[5:]))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb)
        plan = _read(folder)
        entry = plan["aligned"][0] if plan["aligned"] else {}
        check("the start is marked strained with a cost over the threshold",
              code == 0 and entry.get("strained") is True
              and entry["fit_cost"] > aligned.STRAIN_COST,
              f"{code} {entry} {(out + err)[-300:]}")
        check("it still has a grid",
              any(grid["start"] == entry.get("name") for grid in plan["grids"]),
              f"{[g['start'] for g in plan['grids']]}")
        check("the text states the strained count",
              "aligned: 1 starts · 1 strained" in out, out[-400:])
        code, doc, _err = _aligned_json_plan(root, folder, standins, xtb)
        check("the JSON states it too",
              doc is not None and doc["strained"] == 1 and doc["aligned"] == 1,
              f"{doc and (doc['aligned'], doc['strained'])}")


def test_a_supplied_partners_conformers_are_the_ones_its_starts_use():
    print("\nsupplied: a supplied partner's starts come from the conformers "
          "under pool/<name>/")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 3, smiles=("C", "OCCC"))
        shutil.rmtree(folder / "pools" / "B")
        source = _finished_supplied_search(
            root, folder, conformers=5, lowest=-30.25,
            molecule=folder / "partners" / "B")
        (source / "crest_conformers.xyz").write_text(_ensemble_frames(
            (folder / "partners" / "B" / "job.xyz").read_text(), 5,
            lowest=-30.25, shift=1.0))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                       "--pool", f"B={source}",
                                       "--starts", "3")
        plan = _read(folder)
        frames = (folder / "pools" / "B" / "conformers.xyz").read_text().split("\n")
        size = int(frames[0])
        pool = [frames[number * (size + 2) + 2:number * (size + 2) + 2 + size]
                for number in range(5)]
        wrong = []
        for entry in plan["aligned"]:
            fit_input = (folder / "starts" / entry["name"]
                         / "fit-input.xyz").read_text().split("\n")[2:]
            b_rows = fit_input[-size - 1:-1] if fit_input[-1] == "" else fit_input[-size:]
            wanted = pool[entry["conformers"]["B"] - 1]
            same = all(
                abs(float(left.split()[1]) - float(right.split()[1])) < 1e-4
                for left, right in zip(b_rows, wanted))
            if not same:
                wrong.append(entry["name"])
        check("every start's B atoms are a conformer of the supplied pool, "
              "numbered as the pool numbers them",
              code == 0 and plan["aligned"] and not wrong
              and {e["conformers"]["B"] for e in plan["aligned"]} == {1, 2, 3},
              f"{code} {wrong} {(out + err)[-300:]}")


def test_the_reference_is_the_sum_of_each_partners_lowest_conformer():
    print("\nreference: unchanged by the docking leaving the plan")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 4, smiles=("C", "OCCC"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb)
        reference = reference_doc(folder)
        frames = (folder / "pools" / "B" / "crest_conformers.xyz").read_text()
        lines = frames.split("\n")
        size = int(lines[0])
        energies = [float(lines[number * (size + 2) + 1].split()[0])
                    for number in range(4)]
        # The stand-in xtb reports -20.0 Eh for the rigid partner's own
        # optimisation, and CREST's frames carry their energies.
        want = -20.0 + min(energies)
        check("reference.json is the rigid partner's xtb energy plus the "
              "lowest conformer of the other",
              code == 0 and abs(reference["energy_eh"] - want) < 1e-9,
              f"{code} {reference['energy_eh']} against {want}")


def test_the_docking_flags_are_gone_and_no_request_is_written():
    print("\nflags: --poses and --conformers are unrecognised and no "
          "request.json is written")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 3, smiles=("C", "OCCC"))
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        for flag in ("--poses", "--conformers"):
            code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                           flag, "3")
            check(f"{flag} exits 2 as an unrecognised argument",
                  code == 2 and f"unrecognized arguments: {flag} 3" in err,
                  f"{code} {err[-200:]}")
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb)
        check("a plan writes no request.json anywhere",
              code == 0 and not list(folder.rglob("request.json")),
              f"{code} {list(folder.rglob('request.json'))}")
        block = candidates_doc(folder)["consent"]
        listed = [name for kind in ("supplied", "defaults", "unknown")
                  for name in block[kind]]
        check("the Consent block has no poses or conformers",
              sorted(listed) == sorted(
                  ["bounds", "region", "starts", "solvent", "ceiling"]),
              f"{block}")


def test_enumeration_writes_five_consent_names():
    print("\nconsent: propose --enumerate writes a block of the five names")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, None, 3, smiles=("C", "OCCC"))
        written = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                     out="fresh.json")
        fresh = candidates_doc(folder / "fresh.json")
        check("a fresh enumeration is schema 1 and its block lists five names",
              written[0] == 0 and step_doc(folder / "fresh.json")["schema"] == 1
              and sorted(name for kind in ("supplied", "defaults", "unknown")
                         for name in fresh["consent"][kind])
              == sorted(["bounds", "region", "starts", "solvent", "ceiling"]),
              f"{written[0]} {fresh.get('consent')}")


def test_a_two_candidates_with_the_same_drivers_get_two_grids_and_starts():
    print("\ngrids: two Candidates with the same Drivers have separate grids, "
          "each naming its own start")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _written = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True)},
                   {"rank": 2, "entry": _explore_entry(True, "S3")}],
            poses=None)
        # The second entry names the same set as the first with another
        # second formed bond's hydrogens, so the sets differ and both drive
        # the one C-C pair.
        document = candidates_doc(folder)
        document["candidates"][1]["changes"] = [
            {**change, "atoms": [["A", 0], ["A", 3]]}
            if change["atoms"] == [["A", 1], ["A", 2]] else change
            for change in document["candidates"][1]["changes"]]
        write_candidates_doc(folder, document)
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb,
                                       "--starts", "1", "--every-candidate")
        plan = _read(folder)
        starts = {grid["start"] for grid in plan["grids"]}
        check("each Candidate has its own start and its own grid",
              code == 0 and len(plan["grids"]) == 2 and len(starts) == 2
              and {grid["answer"] for grid in plan["grids"]} == {1, 2}
              and all(grid["name"].startswith(grid["start"])
                      for grid in plan["grids"])
              and all("pose" not in grid for grid in plan["grids"]),
              f"{code} {[(g['name'], g['answer']) for g in plan['grids']]}")
        row = plan["grids"][0]
        check("a grid row names its start and keeps its answer",
              list(row)[:3] == ["name", "start", "answer"], f"{list(row)}")


def test_explore_ts_runs_a_grid_from_its_starts_relaxed_geometry():
    print("\nts: a grid's scan starts from its Aligned EC's relaxed geometry")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _written = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False)}], poses=None)
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        code, out, err, _calls = _aligned_plan(root, folder, standins, xtb)
        plan = _read(folder)
        grid = plan["grids"][0]
        with _route_env(root, folder, root / "prepared", {}):
            code2, out2, err2 = pot_step_route(
                root, folder, "--ts", "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
        relaxed = (folder / "starts" / grid["start"]
                   / "xtbopt.xyz").read_text().splitlines()[2:]
        scanned = (folder / "grids" / grid["name"]
                   / "pose.xyz").read_text().splitlines()[2:]
        same = all(
            left.split()[0] == right.split()[0] and all(
                abs(float(a) - float(b)) < 1e-5
                for a, b in zip(left.split()[1:], right.split()[1:]))
            for left, right in zip(relaxed, scanned))
        check("the scan input's geometry is the start's relaxed geometry",
              code == 0 and code2 == 0 and len(relaxed) == len(scanned)
              and same, f"{code} {code2} {(out2 + err2)[-300:]}")
        record = json.loads(
            (folder / "grids" / grid["name"] / "grid.json").read_text())
        check("grid.json carries start and no pose",
              record["start"] == grid["start"] and "pose" not in record,
              f"{sorted(record)}")


def _dying_relaxation_xtb(root, xtb, marker):
    """The route stand-in, except that while `marker` exists a held
    relaxation (an xtb run with `hold.inp`) dies without writing a geometry."""
    path = root / "dying-xtb"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys\n"
        f"if os.path.exists({str(marker)!r}) and 'hold.inp' in sys.argv:\n"
        "    print('xtb: killed')\n"
        "    sys.exit(1)\n"
        f"sys.exit(subprocess.call([{str(xtb)!r}, *sys.argv[1:]]))\n")
    path.chmod(0o755)
    return path


def test_a_dead_start_build_is_not_a_clean_empty_plan():
    print("\nbuild: a held relaxation that leaves no geometry stops --plan "
          "with a message and no plan, and --ts says to plan")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _written = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False)}], poses=None)
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        marker = root / "crash"
        marker.write_text("")
        dying = _dying_relaxation_xtb(root, xtb, marker)
        code, out, err, _calls = _aligned_plan(root, folder, standins, dying)
        check("--plan names the failure and writes no plan",
              code != 0 and "no Aligned EC could be built" in out + err
              and not (plan_doc(folder) is not None),
              f"{code} {(out + err)[-300:]}")
        with _route_env(root, folder, root / "prepared"):
            t_code, t_out, t_err = pot_step_route(
                root, folder, "--ts", "--solvent", "none",
                "--orca", str(standins["orca"]),
                "--xtb", str(dying), "--crest", str(standins["crest"]),
                "--cores", "1")
        check("--ts on that folder plans first and names the same failure, "
              "not a clean empty run",
              t_code == 2 and "no Aligned EC could be built" in (t_out + t_err)
              and not (plan_doc(folder) is not None),
              f"{t_code} {(t_out + t_err)[-300:]}")
        marker.unlink()
        code, out, err, _calls = _aligned_plan(root, folder, standins, dying)
        plan = _read(folder)
        check("the next --plan with a working xtb builds its starts and plans",
              code == 0 and plan["aligned"] and plan["grids"],
              f"{code} {len(plan['aligned'])} {len(plan['grids'])}")


def test_a_plan_holds_the_folder_and_a_stop_ends_its_builds():
    print("\nbuild: a plan holds the folder while it builds, and SIGTERM ends "
          "it at 130 with its xtb stopped and no plan invented")
    import signal
    import subprocess
    import time

    from support.runner import child_environment

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _written = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False)}], poses=None)
        standins, xtb = bench_arm_standins(root), route_xtb(root)
        marker = root / "scan-hang.marker"
        with _route_env(root, folder, root / "prepared", hang="starts"):
            process = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys; from chemchi.cli import main; "
                 "sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "pot", "ts", str(folder), "--plan-only", "--solvent", "none",
                 "--orca", str(standins["orca"]), "--xtb", str(xtb),
                 "--crest", str(standins["crest"]), "--cores", "2"],
                env=child_environment(), start_new_session=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                deadline = time.time() + 60
                while time.time() < deadline and not marker.is_file():
                    time.sleep(0.2)
                check("the stand-in reached the hanging build",
                      marker.is_file(), "")
                code, out, err = pot_step_route(
                    root, folder, "--plan", "--starts", "1",
                    "--orca", str(standins["orca"]), "--xtb", str(xtb),
                    "--crest", str(standins["crest"]), "--cores", "1")
                check("a second --plan refuses while the first builds",
                      code != 0 and "another pot ts (planning) is running" in out + err,
                      f"{code} {(out + err)[-300:]}")
                process.terminate()
                try:
                    text, _ = process.communicate(timeout=60)
                    timed_out = False
                except subprocess.TimeoutExpired:
                    timed_out = True
                    os.killpg(process.pid, signal.SIGKILL)
                    text, _ = process.communicate()
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass
        check("--plan ended on SIGTERM at 130 within 60 s",
              not timed_out and process.returncode == 130,
              f"{process.returncode} {timed_out} {text[-300:]}")
        check("no plan is invented",
              not (plan_doc(folder) is not None), "")


def test_rigid_conformer_cache_build_start_truncation_and_choose_pairs_scale():
    print("\naligned: rigid_conformer normal check, build_start truncation guard, choose_pairs slicing")
    import stat
    from chemchi.core import chain

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = (("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0))
        draft = chain.Draft("A", "CO", 0, 1, list(atoms), [(0, 1)], True)

        # Fake xtb that writes job.xtbopt.xyz WITHOUT normal termination.
        bad_xtb = root / "bad_xtb"
        bad_xtb.write_text(
            "#!/bin/sh\n"
            "printf '2\\nenergy: -5.0\\nC 0 0 0\\nO 1.2 0 0\\n' > job.xtbopt.xyz\n"
            "echo 'abnormal termination of xtb'\n"
            "exit 1\n")
        bad_xtb.chmod(bad_xtb.stat().st_mode | stat.S_IEXEC)
        xtb = explaligned.Xtb(bad_xtb, None, {})

        # Pre-seed a stale marker + geometry without normal termination in job.out.
        rigid_dir = root / explaligned.START_FOLDER / "rigid-A"
        rigid_dir.mkdir(parents=True)
        (rigid_dir / "identity").write_text("stale\n")
        (rigid_dir / "job.xtbopt.xyz").write_text("2\nenergy: -5.0\nC 0 0 0\nO 1.2 0 0\n")
        (rigid_dir / "job.out").write_text("killed mid-run\n")

        conf, note = explaligned.rigid_conformer("A", draft, root, xtb)
        check("rigid_conformer rejects abnormal xtb output and writes no marker",
              note is not None and not (rigid_dir / "identity").is_file()
              and conf.atoms == atoms,
              f"note={note!r} marker={(rigid_dir / 'identity').is_file()}")

        # Fake xtb that exits normally but writes a truncated 1-atom job.xtbopt.xyz.
        trunc_xtb = root / "trunc_xtb"
        trunc_xtb.write_text(
            "#!/bin/sh\n"
            "printf '1\\nenergy: -5.0\\nC 0 0 0\\n' > job.xtbopt.xyz\n"
            "echo 'normal termination of xtb'\n")
        trunc_xtb.chmod(trunc_xtb.stat().st_mode | stat.S_IEXEC)

        conf_a = explaligned.Conformer(1, (("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0)), -1.0)
        conf_b = explaligned.Conformer(1, (("H", 0.0, 0.0, 0.0), ("H", 0.74, 0.0, 0.0)), -1.0)
        from chemchi.core.candidates import as_candidates
        doc = as_candidates({
            "schema": 1,
            "partners": [
                {"label": "A", "elements": ["C", "O"], "bonds": [[0, 1]]},
                {"label": "B", "elements": ["H", "H"], "bonds": [[0, 1]]},
            ],
            "candidates": [],
        })
        symmetry = explaligned.Symmetry(doc)
        ctx = explaligned.BuildContext(
            folder=root, xtb=trunc_xtb, solvent=None, charge=0, mult=1,
            env={}, atoms_a=2, symmetry=symmetry)
        task = explaligned.Task(
            rank=1, changes=[{"kind": "formed", "atoms": [["A", 0], ["B", 0]]}],
            a=conf_a, b=conf_b)
        start, why = explaligned.build_start(ctx, task)
        check("build_start returns error cleanly on truncated geometry instead of IndexError",
              start is None and why is not None and "left no geometry" in why,
              f"start={start} why={why!r}")

    # choose_pairs on large unsorted pools matches lowest-energy disjoint pairs.
    big_a = [explaligned.Conformer(i + 1, (), float(200 - i)) for i in range(200)]
    big_b = [explaligned.Conformer(i + 1, (), float(200 - i)) for i in range(200)]
    pairs = explaligned.choose_pairs(big_a, big_b, 3)
    check("choose_pairs slices large pools and returns 3 lowest-energy disjoint pairs",
          [(a.number, b.number) for a, b in pairs] == [(200, 200), (199, 199), (198, 198)],
          f"pairs={[(a.number, b.number) for a, b in pairs]}")


BLACK_BOX_TESTS = [
    "test_the_docking_flags_are_gone_and_no_request_is_written",
]

SLOW_TESTS = [
    "test_changed_inputs_rename_the_affected_starts_only",
    "test_a_plan_writes_starts_per_candidate_and_docks_nothing",
]

TESTS = [
    "test_the_fit_lands_a_reachable_pair_on_its_target_and_clashes_none",
    "test_the_fit_repeats_for_a_seed_and_the_seed_is_the_only_randomness",
    "test_two_pairs_that_cannot_both_be_met_cost_more_than_the_threshold",
    "test_the_strain_threshold_and_the_clash_limits_are_the_spec_values",
    "test_conformer_pairs_spread_over_unused_conformers",
    "test_the_fit_tries_every_symmetry_image_and_keeps_the_exposed_one",
    "test_a_plan_writes_starts_per_candidate_and_docks_nothing",
    "test_each_start_has_its_record_files_and_the_set_signature",
    "test_a_start_is_the_same_whatever_its_candidates_rank",
    "test_changed_inputs_rename_the_affected_starts_only",
    "test_a_set_that_cannot_be_met_is_marked_strained_and_still_gets_a_grid",
    "test_a_supplied_partners_conformers_are_the_ones_its_starts_use",
    "test_the_reference_is_the_sum_of_each_partners_lowest_conformer",
    "test_the_docking_flags_are_gone_and_no_request_is_written",
    "test_enumeration_writes_five_consent_names",
    "test_a_two_candidates_with_the_same_drivers_get_two_grids_and_starts",
    "test_explore_ts_runs_a_grid_from_its_starts_relaxed_geometry",
    "test_a_dead_start_build_is_not_a_clean_empty_plan",
    "test_a_plan_holds_the_folder_and_a_stop_ends_its_builds",
    "test_rigid_conformer_cache_build_start_truncation_and_choose_pairs_scale",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
