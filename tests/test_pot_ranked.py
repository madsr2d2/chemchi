"""The ranked saddles: the projection that numbers a route's First-step
saddles by their stored height, which a step's `pot status` prints as its
`ranked` saddles and the `unranked` ones by why they take no number."""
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
    grid_section,
    write_grid_section,
    _bridged_h_atoms,
    _hh_pair_atoms,
    _route_plan,
    _route_saddle,
    _route_table_folder,
    bench_pair_atoms,
    one_molecule_plan,
    one_molecule_rigid_folder,
    run_chemchi,
    run_json,
    drop_plan,
    reference_doc,
    write_plan_doc,
)
import hashlib
import json
import tempfile
from pathlib import Path
from unittest import mock

# The first-step saddles of the ranked folder below: three heights in two
# reactions, the lowest in the first reaction (scan p1-0-6).
_FIRST = (("p1-0-5", 55.5, 30.0, -75.0), ("p1-0-6", 12.25, 20.0, -75.0001))


def _lost_h():
    """The bonded pair with one hydrogen far from everything: an IRC end that
    holds a lone H atom."""
    atoms = list(bench_pair_atoms(1.40))
    atoms[1] = ("H", 20.0, 20.0, 20.0)
    return atoms


def _h_moved_to_another_carbon(atoms):
    """The molecule with its first hydrogen moved onto a carbon it was not on,
    1.05 A out from the carbons' centre: one bond broken, one formed, no atom
    left alone."""
    import math
    from chemchi.core.geometry import bonds

    atoms = [tuple(atom) for atom in atoms]
    hydrogen = next(i for i, atom in enumerate(atoms) if atom[0] == "H")
    owner = next(j if i == hydrogen else i for i, j in bonds(atoms)
                 if hydrogen in (i, j))
    carbons = [i for i, atom in enumerate(atoms) if atom[0] == "C"]
    centre = [sum(atoms[i][axis] for i in carbons) / len(carbons)
              for axis in (1, 2, 3)]
    target = next(i for i in carbons if i != owner)
    out = [atoms[target][axis] - centre[axis - 1] for axis in (1, 2, 3)]
    length = math.sqrt(sum(value * value for value in out))
    moved = [atoms[target][axis] + 1.05 * out[axis - 1] / length
             for axis in (1, 2, 3)]
    atoms[hydrogen] = ("H", *moved)
    return atoms


def _ranked_folder(root):
    """A route folder whose nine saddles fall into the seven classes the index
    names, with literal heights. The reactants end is the pair at 2.10 A."""
    pair = bench_pair_atoms
    folder, document = _route_table_folder(root)
    for scan, height, barrier, energy in _FIRST:
        _route_saddle(folder, scan, pair(2.10), pair(1.40), energy=energy,
                      height=height, barrier=barrier)
    _route_saddle(folder, "p1-0-7", pair(2.10), _bridged_h_atoms(),
                  energy=-75.0002, height=30.0, barrier=25.0)
    _route_saddle(folder, "p2-0-5", pair(1.40), _bridged_h_atoms(),
                  energy=-75.0003, height=5.0)
    _route_saddle(folder, "p3-0-5", _hh_pair_atoms(),
                  _hh_pair_atoms(second_pair=True), energy=-75.0004)
    _route_saddle(folder, "p4-0-5", pair(2.10), pair(1.40), verified=False)
    _route_saddle(folder, "p5-0-5", pair(2.10), _lost_h(), energy=-75.0005)
    _route_saddle(folder, "p6-0-5", pair(2.10), pair(2.10), energy=-75.0006)
    _route_saddle(folder, "p7-0-5", pair(2.10), _bridged_h_atoms(),
                  energy=-75.0007, height=None)
    write_plan_doc(folder, _route_plan())
    return folder, document


def _row(scan, height, barrier, ts, verified=True):
    return {"scan": scan, "height_kj": height, "barrier_kj": barrier,
            "candidate": 1, "verified": verified, "job": f"grids/{scan}/full",
            "ts": ts, "flags": []}


# Written out by hand from the spec, never read back from the code: every
# saddle numbered in one order by its height above the reference, ties by
# barrier, then TS energy (p6 -75.0006, p5 -75.0005, p4 -75.0 at 40 kJ/mol);
# the saddles with no height from the reference -- the Later step, the Not
# connected one and the null height -- after them, by barrier and then
# energy (p7 -75.0007, p3 -75.0004, p2 -75.0003). The ranked saddles are in
# `ranked`, the others in the array that names why.
_EXPECTED_INDEX = {
    "ranked": [_row("p1-0-6", 12.25, 20.0, 0),
               _row("p1-0-7", 30.0, 25.0, 1),
               _row("p1-0-5", 55.5, 30.0, 5)],
    "later_step": [_row("p2-0-5", 5.0, 30.0, 8)],
    "not_connected": [_row("p3-0-5", 40.0, 30.0, 7)],
    "unverified": [_row("p4-0-5", 40.0, 30.0, 4, verified=False)],
    "h_atom_lost": [_row("p5-0-5", 40.0, 30.0, 3)],
    "no_change": [_row("p6-0-5", 40.0, 30.0, 2)],
    "no_height": [_row("p7-0-5", None, 30.0, 6)],
}


def _digest(folder):
    """Every file's hash and every link's target under `folder`, with
    each entry's own mode: what a refused or read-only command must leave."""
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


def _status(root, folder):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "pot", "status", str(folder)])


def _status_text(root, folder):
    return run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "pot", "status", str(folder)])


def _unranked(index):
    return {name: rows for name, rows in index.items() if name != "ranked"}


def test_ts_one_is_the_lowest_first_step():
    print("\nts-00 is the First-step saddle with the lowest stored height; "
          "pot status lists the others by why they have no rank, and writes "
          "no view")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _ranked_folder(root)
        before = _digest(folder)
        code, status, err = _status(root, folder)
        check("--json carries the hand-written ranked rows, and still the ts "
              "count and each Candidate's ts path",
              code == 0 and status["ranked"] == _EXPECTED_INDEX["ranked"]
              and status["schema"] == 10 and status["ts"] == 9
              and [row["ts"] for row in status["candidates"]]
              == ["grids/p7-0-5/full"],
              f"{code} {status and status.get('ranked')} {err[-200:]}")
        check("--json carries every unranked saddle in the array that names "
              "why, in the spec's order",
              code == 0 and list(status["unranked"]) == [
                  "later_step", "not_connected", "unverified", "h_atom_lost",
                  "no_change", "no_height"]
              and status["unranked"] == _unranked(_EXPECTED_INDEX),
              f"{status and status.get('unranked')}")
        code, out, err = _status_text(root, folder)
        lines = out.splitlines()
        numbered = [line for line in lines if line.startswith("ts-")]
        check("the text lists every saddle in number order, each with its "
              "height, barrier, TS job with its imaginary mode, and IRC ends",
              code == 0
              and [line.split("  ")[:2] for line in numbered] == [
                  ["ts-00", "p1-0-6"], ["ts-01", "p1-0-7"], ["ts-02", "p6-0-5"],
                  ["ts-03", "p5-0-5"], ["ts-04", "p4-0-5"], ["ts-05", "p1-0-5"],
                  ["ts-06", "p7-0-5"], ["ts-07", "p3-0-5"], ["ts-08", "p2-0-5"]]
              and numbered[0] == ("ts-00  p1-0-6  height +12.25 kJ/mol  "
                                  "barrier +20.00 kJ/mol  c1  "
                                  "grids/p1-0-6/full (-460.00 cm-1)  ends "
                                  "grids/p1-0-6/irc/minF.xtbopt, "
                                  "grids/p1-0-6/irc/minB.xtbopt")
              and numbered[5].startswith("ts-05  p1-0-5  height +55.50 kJ/mol"),
              f"{code} {numbered} {err[-200:]}")
        flags = {line.split("  ")[1]: line.split("  ")[2]
                 for line in numbered if line.split("  ")[1] in (
                     "p2-0-5", "p3-0-5", "p4-0-5", "p5-0-5", "p6-0-5",
                     "p7-0-5")}
        check("the text gives each unranked saddle why beside its number",
              flags == {"p2-0-5": "Later step", "p3-0-5": "Not connected",
                        "p4-0-5": "unverified", "p5-0-5": "H atom lost",
                        "p6-0-5": "no change of bonds",
                        "p7-0-5": "no height"}, f"{flags} {out}")
        check("status wrote nothing: no reactions.md, no ts/",
              _digest(folder) == before,
              f"{sorted(set(_digest(folder)) - set(before))}")


def test_ranked_classes_take_the_first_that_applies():
    print("\n#430: a saddle in two classes lands in the first of: unverified, "
          "H atom lost, no change, First step, Later step, Not connected")
    pair = bench_pair_atoms
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        _route_saddle(folder, "p1-0-5", pair(2.10), pair(1.40),
                      energy=-75.0, height=40.0)
        # unverified and H atom lost: the record is not verified.
        _route_saddle(folder, "p2-0-5", pair(2.10), _lost_h(), verified=False)
        # H atom lost and no change: both ends are one graph, with a lone H.
        _route_saddle(folder, "p3-0-5", _lost_h(), _lost_h())
        # no change and a Later step: both ends are the species p1-0-5 reaches.
        _route_saddle(folder, "p4-0-5", pair(1.40), pair(1.40))
        # no height and Not connected: it has no rank to miss.
        _route_saddle(folder, "p5-0-5", _hh_pair_atoms(),
                      _hh_pair_atoms(second_pair=True), height=None)
        # a pass folded into p1-0-5 has no saddle record of its own.
        write_grid_section(folder, "p1-0-8", **{"pass": {
            "scan": "p1-0-8", "kind": "one-bond", "answer": 1,
            "energy_eh": -75.0, "imaginary": -460.0,
            "imaginary_modes": [-460.0], "pairs": [],
            "merged_into": "p1-0-5"}})
        write_plan_doc(folder, _route_plan())
        code, status, err = _status(root, folder)
        index = {"ranked": status["ranked"], **status["unranked"]}
        where = {name: [row["scan"] for row in index[name]] for name in index}
        check("each saddle is in the first array that applies, and the folded "
              "pass is in none",
              where == {"ranked": ["p1-0-5"], "later_step": [],
                        "not_connected": ["p5-0-5"], "unverified": ["p2-0-5"],
                        "h_atom_lost": ["p3-0-5"], "no_change": ["p4-0-5"],
                        "no_height": []}, f"{where}")

        # A verified record whose IRC end cannot be read is an error naming the
        # scan, not a row that disappears.
        _route_saddle(folder, "p9-0-5", pair(2.10), pair(1.40))
        (folder / "grids" / "p9-0-5" / "irc" / "minF.xtbopt.xyz").unlink()
        code, doc, err = _status(root, folder)
        check("--status names the scan whose IRC end cannot be read",
              code == 2 and "scan p9-0-5" in err and "cannot be read" in err,
              f"{code} {err[-300:]}")


def _entry(scan, height, barrier=None, energy=None, kind="first"):
    return {"scan": scan, "class": kind, "height_kj": height,
            "barrier_kj": barrier, "energy_eh": energy, "candidate": 1,
            "verified": True, "job": f"grids/{scan}/full"}


def _order(items):
    from chemchi.core import pot_ranked

    return [row["scan"] for row in pot_ranked.project(items)["ranked"]]


def test_rank_ties_break_by_barrier_then_energy_then_name():
    print("\n#430: ranks sort by height, then barrier, then TS energy, then "
          "scan name; a null follows a number and a nonfinite value is a null")
    from chemchi.core import pot_ranked

    permutations = [(0, 1, 2), (2, 1, 0), (1, 2, 0)]

    def ordered(items, expected, label):
        orders = {tuple(_order([items[i] for i in perm]))
                  for perm in permutations if len(perm) == len(items)}
        check(label, orders == {tuple(expected)}, f"{orders}")

    ordered([_entry("a", 10.0, 5.0, -75.0), _entry("b", 10.0, 3.0, -74.0),
             _entry("c", 11.0, 1.0, -80.0)], ["b", "a", "c"],
            "an equal height falls to the lower barrier, not the lower energy")
    ordered([_entry("a", 10.0, 5.0, -75.0), _entry("b", 10.0, 5.0, -75.1),
             _entry("c", 10.0, 5.0, -75.05)], ["b", "c", "a"],
            "an equal height and barrier fall to the lower TS energy")
    ordered([_entry("p2-0-5", 10.0, 5.0, -75.0),
             _entry("p10-0-5", 10.0, 5.0, -75.0),
             _entry("p1-0-5", 10.0, 5.0, -75.0)],
            ["p1-0-5", "p10-0-5", "p2-0-5"],
            "all three equal fall to the scan name, as text: p10 before p2")
    ordered([_entry("a", 10.0, None, -75.0), _entry("b", 10.0, 100.0, -75.0),
             _entry("c", 10.0, 7.0, None)], ["c", "b", "a"],
            "a finite barrier precedes a null one")
    ordered([_entry("a", 10.0, 5.0, None), _entry("b", 10.0, 5.0, -1.0),
             _entry("c", 10.0, 5.0, 3.0)], ["b", "c", "a"],
            "a finite energy precedes a null one")
    ordered([_entry("a", 0.0, 1.0, -1.0), _entry("b", -5.0, 1.0, -1.0),
             _entry("c", 5.0, 1.0, -1.0)], ["b", "a", "c"],
            "zero and negative heights are heights")
    ordered([_entry("a", 12.2500000001, 1.0, -1.0),
             _entry("b", 12.25, 2.0, -1.0), _entry("c", 12.25, 1.0, -1.0)],
            ["c", "b", "a"], "heights compare at full precision")
    inf, nan = float("inf"), float("nan")
    index = pot_ranked.project([
        _entry("a", inf, 1.0, -1.0), _entry("b", 5.0, nan, -1.0),
        _entry("c", 5.0, 1.0, -1.0), _entry("d", nan, 1.0, -1.0),
        _entry("e", 5.0, inf, inf)])
    check("a nonfinite height never ranks; a nonfinite barrier or energy is a "
          "null that follows every number",
          [row["scan"] for row in index["ranked"]] == ["c", "b", "e"]
          and [row["scan"] for row in index["no_height"]] == ["a", "d"]
          and index["ranked"][1]["barrier_kj"] is None
          and index["ranked"][2]["barrier_kj"] is None,
          f"{index['ranked']} {index['no_height']}")
    check("and the index serialises with no NaN or Infinity",
          "NaN" not in json.dumps(index, allow_nan=False)
          and json.dumps(index, allow_nan=False) is not None)
    repeated = pot_ranked.project([_entry("a", 3.0, 1.0, -1.0),
                                       _entry("a", 3.0, 1.0, -1.0),
                                       _entry("b", 4.0, 1.0, -1.0)])
    check("an identical repeated scan is ranked once",
          [(row["scan"], row["ts"]) for row in repeated["ranked"]]
          == [("a", 0), ("b", 1)], f"{repeated['ranked']}")
    try:
        pot_ranked.project([_entry("a", 3.0, 1.0, -1.0),
                                _entry("a", 4.0, 1.0, -1.0)])
    except pot_ranked.RankError as exc:
        check("two different records of one scan are a named error, in either "
              "order",
              "scan a" in str(exc), f"{exc}")
        try:
            pot_ranked.project([_entry("a", 4.0, 1.0, -1.0),
                                    _entry("a", 3.0, 1.0, -1.0)])
        except pot_ranked.RankError as other:
            check("the error does not depend on input order",
                  str(other) == str(exc), f"{other}")
        else:
            check("the error does not depend on input order", False, "none")
    else:
        check("two different records of one scan are a named error", False,
              "no error")

    # The barrier is the displayed one: read from the end the partners are at.
    pair = bench_pair_atoms
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        _route_saddle(folder, "p1-0-5", pair(2.10), pair(1.40), energy=-75.0,
                      height=40.0, barrier=26.254996)
        _route_saddle(folder, "p2-0-5", pair(1.40), pair(2.10), energy=-75.0,
                      height=40.0, barrier=1.0)
        for scan, rc, pc in (("p1-0-5", -75.01, -75.1), ("p2-0-5", -75.1, -75.02)):
            record = grid_section(folder, scan, "saddle")
            record["rc_energy_eh"], record["pc_energy_eh"] = rc, pc
            write_grid_section(folder, scan, saddle=record)
        write_plan_doc(folder, _route_plan())
        code, index, err = _status(root, folder)
        reverse = (-75.0 - -75.02) * 2625.4996394799
        check("a saddle whose partners are at its PC end is ranked by the "
              "barrier the table shows from them, not its stored one",
              [row["scan"] for row in index["ranked"]] == ["p1-0-5", "p2-0-5"]
              and abs(index["ranked"][1]["barrier_kj"] - reverse) < 1e-6,
              f"{index['ranked']} expected {reverse}")


def test_an_unplaceable_saddle_still_keeps_the_interrupt():
    print("\nan interrupted pot ts over a saddle the ranking cannot place "
          "names the scan and still exits 130")
    from chemchi.core import pot_step_route as exroute
    from support.fixtures import (_route_env, _route_folder, _route_ts,
                                  _explore_entry, bench_pair_at)

    pair = bench_pair_atoms
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        _route_saddle(folder, "p9-0-5", pair(2.10), pair(1.40))
        (folder / "grids" / "p9-0-5" / "irc" / "minF.xtbopt.xyz").unlink()
        with _route_env(root, folder, root / "prepared"), \
                mock.patch.object(exroute, "run_route",
                                  side_effect=KeyboardInterrupt):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("an interrupted pot ts over an unplaceable saddle exits 130 and "
              "names the scan",
              code == 130 and "p9-0-5" in err, f"{code} {(out + err)[-300:]}")


def test_status_of_a_folder_with_no_saddle_ranks_nothing():
    print("\na plan with no saddles, and a folder with no plan, rank nothing")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        write_plan_doc(folder, _route_plan())
        empty = {name: [] for name in ("later_step", "not_connected",
                                       "unverified", "h_atom_lost",
                                       "no_change", "no_height")}
        code, status, err = _status(root, folder)
        check("a plan with no saddles has ranked: [] and every unranked "
              "array empty",
              code == 0 and status["ranked"] == []
              and status["unranked"] == empty,
              f"{code} {status and status.get('ranked')} {err[-200:]}")
        drop_plan(folder)
        code, status, err = _status(root, folder)
        check("an unplanned folder has ranked: [] and every unranked array "
              "empty",
              code == 0 and status["ranked"] == []
              and status["unranked"] == empty, f"{code} {err[-200:]}")


def test_one_molecule_ranks_from_the_pool_lowest_conformer():
    print("\n#430: a one-molecule exploration ranks by the height its table "
          "prints, from the pool's lowest conformer")
    import re
    from chemchi.core import pot_pools as expools

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        reference = reference_doc(folder)
        energies = [float(re.search(r"TOTAL ENERGY\s+(-?\d+\.\d+)",
                                    path.read_text()).group(1))
                    for path in sorted((folder / "pools" / "A").glob("*/job.out"))]
        check("the plan's reference is the pool's lowest conformer",
              code == 0 and reference["energy_eh"] == min(energies),
              f"{code} {reference['energy_eh']} {energies} {(out + err)[-200:]}")
        lowest = min(energies)
        rc = [tuple(atom) for atom in
              expools.pool_poses(folder, "A")[0].atoms]
        stretched = _h_moved_to_another_carbon(rc)
        # Two TS energies, each above the lowest conformer by a literal.
        for scan, above in (("p1-0-1", 0.020), ("p1-0-2", 0.010)):
            _route_saddle(folder, scan, rc, stretched,
                          energy=lowest + above,
                          height=above * 2625.4996394799)
        code, index, err = _status(root, folder)
        expected = {"p1-0-2": 0.010 * 2625.4996394799,
                    "p1-0-1": 0.020 * 2625.4996394799}
        check("the first step with the lower stored height is ts-00, and each "
              "height is the TS's energy above the pool's lowest conformer",
              [row["scan"] for row in index["ranked"]] == ["p1-0-2", "p1-0-1"]
              and all(abs(row["height_kj"] - expected[row["scan"]]) < 1e-9
                      for row in index["ranked"]),
              f"{code} {index and index['ranked']} {err[-200:]}")
        code, out, err = _status_text(root, folder)
        check("the text prints the same heights by rank",
              code == 0 and "ts-00  p1-0-2  height +26.25 kJ/mol" in out
              and "ts-01  p1-0-1  height +52.51 kJ/mol" in out, out[-1500:])


SLOW_TESTS = []

TESTS = [
    "test_ts_one_is_the_lowest_first_step",
    "test_ranked_classes_take_the_first_that_applies",
    "test_rank_ties_break_by_barrier_then_energy_then_name",
    "test_an_unplaceable_saddle_still_keeps_the_interrupt",
    "test_status_of_a_folder_with_no_saddle_ranks_nothing",
    "test_one_molecule_ranks_from_the_pool_lowest_conformer",
]

BLACK_BOX_TESTS = []


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
