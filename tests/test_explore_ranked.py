"""The ranked saddles: the projection that numbers a route's First-step
saddles by their stored height, the table's `ts` column, `--status`' `ranked`,
and the owned `ts/` folder that shows the projection as a filesystem view."""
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
    _bridged_h_atoms,
    _hh_pair_atoms,
    _route_plan,
    _route_saddle,
    _route_table_folder,
    bench_job,
    bench_pair_atoms,
    one_molecule_plan,
    one_molecule_rigid_folder,
    run_json,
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
    from orcamon.core.geometry import bonds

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
    (folder / "plan.json").write_text(json.dumps(_route_plan()))
    return folder, document


def _row(scan, height, barrier, verified=True, ts=None):
    row = {"scan": scan, "height_kj": height, "barrier_kj": barrier,
           "candidate": 1, "verified": verified, "job": f"scans/{scan}/full"}
    if ts is not None:
        row["ts"] = ts
    return row


# Written out by hand from the spec, never read back from the code: the
# ranked saddles by stored height, the others in the array that names why.
_EXPECTED_INDEX = {
    "schema": 1,
    "ranked": [_row("p1-0-6", 12.25, 20.0, ts=1),
               _row("p1-0-7", 30.0, 25.0, ts=2),
               _row("p1-0-5", 55.5, 30.0, ts=3)],
    "later_step": [_row("p2-0-5", 5.0, 30.0)],
    "not_connected": [_row("p3-0-5", 40.0, 30.0)],
    "unverified": [_row("p4-0-5", 40.0, 30.0, verified=False)],
    "h_atom_lost": [_row("p5-0-5", 40.0, 30.0)],
    "no_change": [_row("p6-0-5", 40.0, 30.0)],
    "no_height": [_row("p7-0-5", None, 30.0)],
}


def _write_table(folder, document):
    from orcamon.core import explore_records as exrecords
    from orcamon.core import explore_summary as exsummary

    return exsummary.write_route_table(
        folder, document, exrecords.read_plan(folder), [])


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
                     "explore", str(folder), "--status"])


def test_ts_one_is_the_lowest_first_step():
    print("\n#430: ts/1 is the First-step saddle with the lowest stored "
          "height; the other saddles are listed by why they have no rank")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _ranked_folder(root)
        scans_before = _digest(folder / "scans")
        _write_table(folder, document)
        index = json.loads((folder / "ts" / "index.json").read_text())
        check("the index is schema 1 with the keys in the spec's order",
              list(index) == ["schema", "ranked", "later_step", "not_connected",
                              "unverified", "h_atom_lost", "no_change",
                              "no_height"], f"{list(index)}")
        check("the index is exactly the hand-written one: three ranked "
              "First-step saddles by height, and every other class in its array",
              index == _EXPECTED_INDEX, f"{json.dumps(index)[:1500]}")
        check("a ranked row ends with ts and never carries a rank",
              [list(row) for row in index["ranked"]] == [
                  ["scan", "height_kj", "barrier_kj", "candidate", "verified",
                   "job", "ts"]] * 3, f"{[list(r) for r in index['ranked']]}")
        names = sorted(path.name for path in (folder / "ts").iterdir())
        check("ts/ holds the index and one link per ranked saddle",
              names == ["1", "2", "3", "index.json"], f"{names}")
        links = {name: os.readlink(folder / "ts" / name) for name in "123"}
        check("each link is the relative ../scans/<scan> of its saddle",
              links == {"1": "../scans/p1-0-6", "2": "../scans/p1-0-7",
                        "3": "../scans/p1-0-5"}, f"{links}")
        check("each link resolves to the stable scan folder",
              all((folder / "ts" / name).resolve()
                  == (folder / "scans" / scan).resolve()
                  for name, scan in (("1", "p1-0-6"), ("2", "p1-0-7"),
                                     ("3", "p1-0-5"))))
        check("no scan folder was renamed or written",
              _digest(folder / "scans") == scans_before)
        text = (folder / "explore.md").read_text()
        headings = [line for line in text.splitlines() if line.startswith("### ")]
        check("the headings keep their numbering and order, and carry ts/N for "
              "a reaction's lowest ranked saddle",
              [heading.split(" · ")[0] for heading in headings] == [
                  "### 1. forms C–C", "### 2. forms C–C",
                  "### 3. forms H–C", "### 4. forms H–H"]
              and headings[0].endswith(" · ts/1")
              and headings[1].endswith(" · ts/2")
              and "ts/" not in headings[2] and "ts/" not in headings[3],
              f"{headings}")
        cells = {}
        for line in text.splitlines():
            if line.startswith("| scans/"):
                row = [cell.strip() for cell in line.strip("|").split("|")]
                cells[row[0]] = row[-1]
        check("the table's ts column is blank for every unranked saddle",
              cells == {"scans/p1-0-6/full": "ts/1", "scans/p1-0-7/full": "ts/2",
                        "scans/p1-0-5/full": "ts/3", "scans/p7-0-5/full": "",
                        "scans/p2-0-5/full": "", "scans/p3-0-5/full": "",
                        "scans/p4-0-5/full": "", "scans/p5-0-5/full": "",
                        "scans/p6-0-5/full": ""}, f"{cells}")
        code, status, err = _status(root, folder)
        check("--status carries the same ranked rows, and still the ts count "
              "and each Candidate's ts path",
              code == 0 and status["ranked"] == _EXPECTED_INDEX["ranked"]
              and status["schema"] == 6 and status["ts"] == 9
              and [row["ts"] for row in status["candidates"]]
              == ["scans/p7-0-5/full"],
              f"{code} {status and status.get('ranked')} {err[-200:]}")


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
        folded = folder / "scans" / "p1-0-8"
        folded.mkdir(parents=True)
        (folded / "pass.json").write_text(json.dumps({
            "scan": "p1-0-8", "kind": "one-bond", "answer": 1,
            "energy_eh": -75.0, "imaginary": -460.0,
            "imaginary_modes": [-460.0], "pairs": [],
            "merged_into": "p1-0-5"}))
        (folder / "plan.json").write_text(json.dumps(_route_plan()))
        _write_table(folder, document)
        index = json.loads((folder / "ts" / "index.json").read_text())
        where = {name: [row["scan"] for row in index[name]]
                 for name in index if name != "schema"}
        check("each saddle is in the first array that applies, and the folded "
              "pass is in none",
              where == {"ranked": ["p1-0-5"], "later_step": [],
                        "not_connected": ["p5-0-5"], "unverified": ["p2-0-5"],
                        "h_atom_lost": ["p3-0-5"], "no_change": ["p4-0-5"],
                        "no_height": []}, f"{where}")

        # A verified record whose IRC end cannot be read is an error naming the
        # scan, not a row that disappears.
        _route_saddle(folder, "p9-0-5", pair(2.10), pair(1.40))
        (folder / "scans" / "p9-0-5" / "irc" / "minF.xtbopt.xyz").unlink()
        digest = _digest(folder / "ts")
        code, doc, err = _status(root, folder)
        check("--status names the scan whose IRC end cannot be read",
              code == 2 and "scan p9-0-5" in err and "cannot be read" in err,
              f"{code} {err[-300:]}")
        try:
            _write_table(folder, document)
        except Exception as exc:
            check("the table writer raises the same named error and leaves ts/ "
                  "as it was",
                  type(exc).__name__ == "RankError" and "p9-0-5" in str(exc)
                  and _digest(folder / "ts") == digest, f"{exc!r}")
        else:
            check("the table writer raises the named error", False, "no error")
        (folder / "scans" / "p9-0-5" / "saddle.json").unlink()

        # A write that fails is visible: a read-only ts/ is not skipped.
        _write_table(folder, document)
        (folder / "ts").chmod(0o555)
        try:
            _write_table(folder, document)
        except Exception as exc:
            check("an index write error names ts/ and is raised",
                  type(exc).__name__ == "RankError" and "ts/" in str(exc),
                  f"{exc!r}")
        else:
            check("an index write error is raised", False, "no error")
        finally:
            (folder / "ts").chmod(0o755)


def _entry(scan, height, barrier=None, energy=None, kind="first"):
    return {"scan": scan, "class": kind, "height_kj": height,
            "barrier_kj": barrier, "energy_eh": energy, "candidate": 1,
            "verified": True, "job": f"scans/{scan}/full"}


def _order(items):
    from orcamon.core import explore_ranked

    return [row["scan"] for row in explore_ranked.project(items)["ranked"]]


def test_rank_ties_break_by_barrier_then_energy_then_name():
    print("\n#430: ranks sort by height, then barrier, then TS energy, then "
          "scan name; a null follows a number and a nonfinite value is a null")
    from orcamon.core import explore_ranked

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
    index = explore_ranked.project([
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
    repeated = explore_ranked.project([_entry("a", 3.0, 1.0, -1.0),
                                       _entry("a", 3.0, 1.0, -1.0),
                                       _entry("b", 4.0, 1.0, -1.0)])
    check("an identical repeated scan is ranked once",
          [(row["scan"], row["ts"]) for row in repeated["ranked"]]
          == [("a", 1), ("b", 2)], f"{repeated['ranked']}")
    try:
        explore_ranked.project([_entry("a", 3.0, 1.0, -1.0),
                                _entry("a", 4.0, 1.0, -1.0)])
    except explore_ranked.RankError as exc:
        check("two different records of one scan are a named error, in either "
              "order",
              "scan a" in str(exc), f"{exc}")
        try:
            explore_ranked.project([_entry("a", 4.0, 1.0, -1.0),
                                    _entry("a", 3.0, 1.0, -1.0)])
        except explore_ranked.RankError as other:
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
            path = folder / "scans" / scan / "saddle.json"
            record = json.loads(path.read_text())
            record["rc_energy_eh"], record["pc_energy_eh"] = rc, pc
            path.write_text(json.dumps(record))
        (folder / "plan.json").write_text(json.dumps(_route_plan()))
        _write_table(folder, document)
        index = json.loads((folder / "ts" / "index.json").read_text())
        reverse = (-75.0 - -75.02) * 2625.4996394799
        check("a saddle whose partners are at its PC end is ranked by the "
              "barrier the table shows from them, not its stored one",
              [row["scan"] for row in index["ranked"]] == ["p1-0-5", "p2-0-5"]
              and abs(index["ranked"][1]["barrier_kj"] - reverse) < 1e-6,
              f"{index['ranked']} expected {reverse}")


def _generation(*scans):
    """An index document that ranks `scans`, in that order."""
    return {"schema": 1,
            "ranked": [{"scan": scan, "height_kj": float(number),
                        "barrier_kj": None, "candidate": 1, "verified": True,
                        "job": f"scans/{scan}/full", "ts": number}
                       for number, scan in enumerate(scans, 1)],
            "later_step": [], "not_connected": [], "unverified": [],
            "h_atom_lost": [], "no_change": [], "no_height": []}


def _scans(folder, *names):
    for name in names:
        (folder / "scans" / name).mkdir(parents=True, exist_ok=True)
        (folder / "scans" / name / "saddle.json").write_text(name + "\n")


def test_a_stale_rank_link_is_removed():
    print("\n#430: a rebuild removes the rank links the new generation does "
          "not want, keeps the right ones, and repairs a partial build")
    from orcamon.core import explore_ranked

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "reaction"
        outside = Path(tmp) / "outside"
        outside.mkdir()
        (outside / "sentinel.txt").write_text("keep\n")
        _scans(folder, "x", "y", "z")
        explore_ranked.rebuild_view(folder, _generation("x", "y", "z"))
        scans = _digest(folder / "scans")
        explore_ranked.rebuild_view(folder, _generation("z", "x"))
        links = {path.name: os.readlink(path)
                 for path in sorted((folder / "ts").iterdir())
                 if path.is_symlink()}
        check("ts/3 is gone and ts/1 and ts/2 name the new order",
              links == {"1": "../scans/z", "2": "../scans/x"},
              f"{links} {sorted(p.name for p in (folder / 'ts').iterdir())}")
        index = json.loads((folder / "ts" / "index.json").read_text())
        check("the index is the new generation's",
              index == _generation("z", "x"), f"{index}")
        check("every scan folder is untouched",
              _digest(folder / "scans") == scans)
        # A link pointing outside the folder is not a rank link in generated
        # form: the view refuses and leaves the target alone.
        (folder / "ts" / "2").unlink()
        (folder / "ts" / "2").symlink_to(outside)
        before = _digest(folder)
        try:
            explore_ranked.rebuild_view(folder, _generation("x"))
        except explore_ranked.RankError as exc:
            check("a link out of the folder is refused by name",
                  "ts/2" in str(exc), f"{exc}")
        else:
            check("a link out of the folder is refused", False, "no error")
        check("the outside target and the rest of the view are untouched",
              _digest(folder) == before
              and (outside / "sentinel.txt").read_text() == "keep\n")
        (folder / "ts" / "2").unlink()
        # A partial build: generated-form links and no index is repaired.
        (folder / "ts" / "index.json").unlink()
        (folder / "ts" / "7").symlink_to("../scans/y")
        explore_ranked.rebuild_view(folder, _generation("y"))
        names = sorted(path.name for path in (folder / "ts").iterdir())
        check("a partial build with only generated links and no index is "
              "repaired: stale links gone, the complete index back",
              names == ["1", "index.json"]
              and os.readlink(folder / "ts" / "1") == "../scans/y",
              f"{names}")


# What a person (or another tool) may already have put at the view's paths:
# each case is the steps that make it, a file, a folder holding a file, or a
# link; "@outside" is a folder beside the Reaction folder.
_UNOWNED = {
    "ts is a regular file": [("file", "ts", "mine\n")],
    "ts is a symlink to a folder outside": [("link", "ts", "@outside")],
    "index.json is a symlink": [("dir", "ts"),
                                ("link", "ts/index.json", "@outside")],
    "index.json is a directory": [("dir", "ts/index.json")],
    "index.json has another schema": [("dir", "ts"),
                                      ("file", "ts/index.json", '{"schema": 7}')],
    "index.json is not JSON": [("dir", "ts"),
                               ("file", "ts/index.json", "{not json")],
    "ts/1 is a real file": [("dir", "ts"), ("file", "ts/1", "mine\n")],
    "ts/1 is a real directory with content": [
        ("dir", "ts/1"), ("file", "ts/1/keep.txt", "keep\n")],
    "ts/2 links to a folder outside": [("dir", "ts"),
                                       ("link", "ts/2", "@outside")],
    "ts/2 links to a folder with another prefix": [
        ("dir", "ts"), ("link", "ts/2", "../elsewhere/x")],
    "ts holds an unknown file": [("dir", "ts"), ("file", "ts/notes.txt", "x\n")],
    "ts holds an unknown subdirectory": [
        ("dir", "ts/sub"), ("file", "ts/sub/keep.txt", "keep\n")],
    "ts holds a leading-zero number": [("dir", "ts"),
                                       ("link", "ts/01", "../scans/x")],
    "the managed temporary name is a directory": [
        ("dir", "ts/.index.json.partial")],
}


def _build(folder, outside, steps):
    for kind, name, *rest in steps:
        path = folder / name
        if kind == "dir":
            path.mkdir(parents=True, exist_ok=True)
        elif kind == "file":
            path.write_text(rest[0])
        else:
            path.symlink_to(outside if rest[0] == "@outside" else rest[0])


def test_rank_view_refuses_unowned_paths():
    print("\n#430: the ranked view refuses a ts/ it does not own, names the "
          "path, and changes nothing")
    from orcamon.core import explore_ranked

    with tempfile.TemporaryDirectory() as tmp:
        for number, (name, steps) in enumerate(_UNOWNED.items()):
            folder = Path(tmp) / f"reaction{number}"
            outside = Path(tmp) / f"outside{number}"
            outside.mkdir()
            (outside / "sentinel.txt").write_text("keep\n")
            _scans(folder, "x", "y")
            _build(folder, outside, steps)
            before, outside_before = _digest(folder), _digest(outside)
            try:
                explore_ranked.rebuild_view(folder, _generation("x", "y"))
            except explore_ranked.RankError as exc:
                check(f"{name}: refused, naming ts/", "ts/" in str(exc),
                      f"{exc}")
            else:
                check(f"{name}: refused", False, "no error")
            check(f"{name}: nothing changed, nothing outside touched, nothing "
                  "deleted recursively",
                  _digest(folder) == before and _digest(outside) == outside_before,
                  f"{sorted(set(_digest(folder).items()) ^ set(before.items()))}")


def test_rank_index_is_invalidated_before_link_mutation():
    print("\n#430: an interrupted rebuild leaves no index, never yesterday's; "
          "a retry completes a generation and repairs only its own output")
    from orcamon.core import explore_ranked

    faults = [
        ("after the old index is removed", explore_ranked, "_remove_stale",
         OSError(28, "no space")),
        ("after the stale links are removed", explore_ranked, "_create_links",
         OSError(28, "no space")),
        ("after the new links are made", explore_ranked, "_install",
         OSError(28, "no space")),
        ("before the index is installed", os, "replace",
         OSError(28, "no space")),
    ]
    for label, owner, name, error in faults:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "reaction"
            _scans(folder, "x", "y", "z")
            explore_ranked.rebuild_view(folder, _generation("x", "y"))
            scans = _digest(folder / "scans")
            index = folder / "ts" / "index.json"
            check(f"{label}: yesterday's generation is complete first",
                  index.is_file() and os.readlink(folder / "ts" / "2")
                  == "../scans/y")
            with mock.patch.object(owner, name, side_effect=error):
                try:
                    explore_ranked.rebuild_view(folder, _generation("z", "x"))
                except explore_ranked.RankError as exc:
                    raised = "ts/" in str(exc)
                else:
                    raised = False
            check(f"{label}: the failure is raised, naming ts/", raised)
            check(f"{label}: there is no index, yesterday's included",
                  not index.exists(),
                  f"{sorted(path.name for path in (folder / 'ts').iterdir())}")
            explore_ranked.rebuild_view(folder, _generation("z", "x"))
            links = {path.name: os.readlink(path)
                     for path in (folder / "ts").iterdir() if path.is_symlink()}
            check(f"{label}: the retry installs the complete generation and "
                  "leaves no managed leftover",
                  json.loads(index.read_text()) == _generation("z", "x")
                  and links == {"1": "../scans/z", "2": "../scans/x"}
                  and sorted(path.name for path in (folder / "ts").iterdir())
                  == ["1", "2", "index.json"]
                  and _digest(folder / "scans") == scans, f"{links}")


def test_rank_view_rebuilds_on_every_table_write():
    print("\n#430: planning, a screen re-render, a finished TS run and an "
          "interrupted one each rewrite the view with the table")
    import shutil
    from orcamon.core import explore_route as exroute
    from support.fixtures import (_route_env, _route_folder, _route_plan_run,
                                  _route_ts, _explore_entry, bench_pair_at,
                                  explore_route, screen_env, screen_standin)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        pair = bench_pair_atoms
        # Two First-step saddles far below anything a stand-in run records.
        for scan, height in (("p1-0-5", -2.0e6), ("p1-0-6", -1.0e6)):
            _route_saddle(folder, scan, pair(2.10), pair(1.40), height=height)
        wanted = ["../scans/p1-0-5", "../scans/p1-0-6"]

        def view_links():
            ts = folder / "ts"
            return [os.readlink(ts / name) for name in ("1", "2")
                    if (ts / name).is_symlink()]

        def reset():
            shutil.rmtree(folder / "ts", ignore_errors=True)

        reset()
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("--plan writes the view with the table",
              code == 0 and view_links() == wanted
              and (folder / "ts" / "index.json").is_file(),
              f"{code} {view_links()} {(out + err)[-300:]}")
        reset()
        screen = screen_standin(root, {})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                           "none", "--xtb", str(screen),
                                           "--cores", "1")
        check("a --screen over a planned folder re-renders the table and the view",
              code == 0 and view_links() == wanted, f"{code} {view_links()} "
              f"{(out + err)[-300:]}")
        reset()
        finished = {"notes": [], "guesses": 0, "scans": 0}
        with _route_env(root, folder, root / "prepared"), \
                mock.patch.object(exroute, "run_route", return_value=finished):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("a finished --ts rewrites the view",
              code == 0 and view_links() == wanted,
              f"{code} {view_links()} {(out + err)[-300:]}")
        reset()
        with _route_env(root, folder, root / "prepared"), \
                mock.patch.object(exroute, "run_route",
                                  side_effect=KeyboardInterrupt):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("an interrupted --ts rewrites the view and exits 130",
              code == 130 and view_links() == wanted,
              f"{code} {view_links()} {(out + err)[-300:]}")


def test_a_rank_error_still_writes_the_table_and_keeps_the_interrupt():
    print("\n#430: a saddle the view cannot place is a named error raised after "
          "explore.md is written, and an interrupted --ts still exits 130")
    from orcamon.core import explore_route as exroute
    from support.fixtures import (_route_env, _route_folder, _route_ts,
                                  _explore_entry, bench_pair_at)

    pair = bench_pair_atoms
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        _route_saddle(folder, "p1-0-5", pair(2.10), pair(1.40),
                      energy=-75.0, height=40.0)
        (folder / "plan.json").write_text(json.dumps(_route_plan()))
        _write_table(folder, document)
        # A second saddle finishes; its IRC end then cannot be read.
        _route_saddle(folder, "p9-0-5", pair(2.10), pair(1.40))
        (folder / "scans" / "p9-0-5" / "irc" / "minF.xtbopt.xyz").unlink()
        try:
            _write_table(folder, document)
        except Exception as exc:
            raised = exc
        else:
            raised = None
        table = (folder / "explore.md").read_text()
        check("the named error is raised and explore.md lists the new saddle",
              type(raised).__name__ == "RankError" and "p9-0-5" in str(raised)
              and "p9-0-5" in table, f"{raised!r} {'p9-0-5' in table}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        _route_saddle(folder, "p9-0-5", pair(2.10), pair(1.40))
        (folder / "scans" / "p9-0-5" / "irc" / "minF.xtbopt.xyz").unlink()
        with _route_env(root, folder, root / "prepared"), \
                mock.patch.object(exroute, "run_route",
                                  side_effect=KeyboardInterrupt):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("an interrupted --ts over an unplaceable saddle exits 130, names "
              "the scan and writes the table",
              code == 130 and "p9-0-5" in err
              and "p9-0-5" in (folder / "explore.md").read_text(),
              f"{code} {(out + err)[-300:]}")
        (folder / "scans" / "p9-0-5" / "saddle.json").unlink()
        (folder / "ts").mkdir(exist_ok=True)
        (folder / "ts" / "notes.txt").write_text("mine")
        with _route_env(root, folder, root / "prepared"), \
                mock.patch.object(exroute, "run_route",
                                  side_effect=KeyboardInterrupt):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("an interrupted --ts over a foreign ts/ exits 130 and keeps the file",
              code == 130 and "ts/" in err
              and (folder / "ts" / "notes.txt").read_text() == "mine",
              f"{code} {(out + err)[-300:]}")


def test_status_computes_ranked_without_touching_the_view():
    print("\n#430: --status builds `ranked` from the records, never from the "
          "view, and writes nothing")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _ranked_folder(root)
        records = _digest(folder / "scans")
        code, status, err = _status(root, folder)
        check("with no ts/ at all, ranked is the three First-step saddles by "
              "height and ts/ is not created",
              code == 0 and status["ranked"] == _EXPECTED_INDEX["ranked"]
              and not (folder / "ts").exists(), f"{code} {err[-200:]}")
        _write_table(folder, document)
        # A stale view: a different generation with a link of its own.
        (folder / "ts" / "1").unlink()
        (folder / "ts" / "1").symlink_to("../scans/p5-0-5")
        (folder / "ts" / "index.json").write_text(json.dumps(
            _generation("p5-0-5")))
        stale = _digest(folder / "ts")
        code, status, err = _status(root, folder)
        check("a stale index and link change nothing: ranked is still the "
              "records' and the view is byte for byte as it was",
              code == 0 and status["ranked"] == _EXPECTED_INDEX["ranked"]
              and _digest(folder / "ts") == stale, f"{code} {err[-200:]}")
        (folder / "ts" / "index.json").write_text("{corrupt")
        corrupt = _digest(folder / "ts")
        code, status, err = _status(root, folder)
        check("a corrupt index is neither read nor repaired",
              code == 0 and status["ranked"] == _EXPECTED_INDEX["ranked"]
              and _digest(folder / "ts") == corrupt, f"{code} {err[-200:]}")
        check("the scan records are unchanged", _digest(folder / "scans") == records)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        (folder / "plan.json").write_text(json.dumps(_route_plan()))
        code, status, err = _status(root, folder)
        check("a plan with no saddles has ranked: [] and no ts/",
              code == 0 and status["ranked"] == [] and not (folder / "ts").exists(),
              f"{code} {status and status.get('ranked')} {err[-200:]}")
        (folder / "plan.json").unlink()
        code, status, err = _status(root, folder)
        check("an unplanned folder has ranked: []",
              code == 0 and status["ranked"] == [], f"{code} {err[-200:]}")


def test_one_molecule_gets_the_same_ranked_view():
    print("\n#430: a one-molecule exploration ranks by the height its table "
          "prints, from the pool's lowest conformer")
    import re
    from orcamon.core import explore_pools as expools

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        reference = json.loads((folder / "reference.json").read_text())
        energies = [float(re.search(r"TOTAL ENERGY\s+(-?\d+\.\d+)",
                                    path.read_text()).group(1))
                    for path in sorted((folder / "conf").glob("*/job.out"))]
        check("the plan's reference is the pool's lowest conformer",
              code == 0 and reference["energy_eh"] == min(energies),
              f"{code} {reference['energy_eh']} {energies} {(out + err)[-200:]}")
        lowest = min(energies)
        rc = [tuple(atom) for atom in
              expools.conf_pool(folder / "conf")[0].atoms]
        stretched = _h_moved_to_another_carbon(rc)
        # Two TS energies, each above the lowest conformer by a literal.
        for scan, above in (("p1-0-1", 0.020), ("p1-0-2", 0.010)):
            _route_saddle(folder, scan, rc, stretched,
                          energy=lowest + above,
                          height=above * 2625.4996394799)
        document = json.loads((folder / "candidates.json").read_text())
        _write_table(folder, document)
        index = json.loads((folder / "ts" / "index.json").read_text())
        expected = {"p1-0-2": 0.010 * 2625.4996394799,
                    "p1-0-1": 0.020 * 2625.4996394799}
        check("the first step with the lower stored height is ts/1, and each "
              "height is the TS's energy above the pool's lowest conformer",
              [row["scan"] for row in index["ranked"]] == ["p1-0-2", "p1-0-1"]
              and all(abs(row["height_kj"] - expected[row["scan"]]) < 1e-9
                      for row in index["ranked"])
              and os.readlink(folder / "ts" / "1") == "../scans/p1-0-2",
              f"{index['ranked']}")
        table = (folder / "explore.md").read_text()
        check("the table prints the same heights and its ts column",
              "+26.3" in table and "+52.5" in table
              and "ts/1" in table and "ts/2" in table, table[-1500:])
        code, status, err = _status(root, folder)
        check("--status reports the same ranked rows",
              code == 0 and [row["scan"] for row in status["ranked"]]
              == ["p1-0-2", "p1-0-1"]
              and status["ranked"] == index["ranked"], f"{code} {err[-200:]}")


def test_discovery_lists_a_ranked_saddle_once():
    print("\n#430: a ts/1 link to a scan folder holding a job never lists the "
          "job a second time")
    from orcamon.core import discovery

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        atoms = bench_pair_atoms(2.0)
        bench_job(root / "reaction" / "scans" / "p1-0-6", "full",
                  "! XTB OptTS", atoms)
        ts = root / "reaction" / "ts"
        ts.mkdir()
        (ts / "1").symlink_to("../scans/p1-0-6")
        (ts / "index.json").write_text("{}\n")
        labels = [ref.label for ref in discovery.discover(root)]
        check("discover lists the job once, under its scan folder",
              labels == ["reaction/scans/p1-0-6/full"], f"{labels}")
        listing = discovery.Listing(root)
        listed = [ref.label for ref in listing.refresh()]
        check("a Listing lists it once too, before and after a refresh",
              listed == ["reaction/scans/p1-0-6/full"]
              and [ref.label for ref in listing.refs()] == listed, f"{listed}")


SLOW_TESTS = []

TESTS = [
    "test_ts_one_is_the_lowest_first_step",
    "test_ranked_classes_take_the_first_that_applies",
    "test_rank_ties_break_by_barrier_then_energy_then_name",
    "test_a_stale_rank_link_is_removed",
    "test_rank_view_refuses_unowned_paths",
    "test_rank_index_is_invalidated_before_link_mutation",
    "test_rank_view_rebuilds_on_every_table_write",
    "test_a_rank_error_still_writes_the_table_and_keeps_the_interrupt",
    "test_status_computes_ranked_without_touching_the_view",
    "test_one_molecule_gets_the_same_ranked_view",
    "test_discovery_lists_a_ranked_saddle_once",
]

BLACK_BOX_TESTS = []


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("ORCAMON_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
