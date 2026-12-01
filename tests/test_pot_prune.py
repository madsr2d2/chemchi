"""`pot prune`: a finished step keeps its step document, partners, pools and
every saddle the gate passed, numbered `ts-NN` by height, and deletes the
rest; its rename map resolves a path named before the prune; and a pruned
step is final."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _finish_scan,
    _route_plan,
    _route_saddle,
    _route_table_folder,
    bench_job,
    bench_pair_atoms,
    run_chemchi,
    run_json,
    step_doc,
    write_grid_section,
    write_plan_doc,
)

# An IRC output that printed only its forward path: the saddle's quality
# reads `irc_short`, the flag a pruned step must keep after `irc-short/` goes.
_SHORT_IRC = (
    "         *                          FORWARD IRC                      *\n\n"
    "Iteration    E(Eh)      dE(kcal/mol)  max(|G|)   RMS(G)\n"
    "    0     -20.050000   -0.100000    0.010000  0.001000\n\n"
    "                             ****ORCA TERMINATED NORMALLY****\n")

_DONE = "                             ****ORCA TERMINATED NORMALLY****\n"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _prune_step(root, unverified_low=False):
    """A finished synthetic step of four grids: p1-0-5 ends in a saddle 40
    kJ/mol up after a failed first attempt, p1-1-6 in a flagged saddle 20
    kJ/mol up, p1-2-7's pass merged into p1-0-5, and p1-3-8 found no peak.
    With `unverified_low`, a fifth grid p1-4-9 ends in an unverified saddle
    10 kJ/mol up, lower than every ranked one. Every grid holds its scan
    files, and the step its starts and timings."""
    folder, _document = _route_table_folder(root)
    plan = _route_plan(scans=5 if unverified_low else 4)
    write_plan_doc(folder, plan)
    react, product = bench_pair_atoms(2.10), bench_pair_atoms(1.40)
    for grid in plan["grids"]:
        _finish_scan(folder, grid)
        name = grid["name"]
        _write(folder / "grids" / name / "scan.inp", "$scan\n")
        _write(folder / "grids" / name / "xtbscan.log", "frames\n")
        _write(folder / "grids" / name / "row-1" / "xtbscan.log", "row\n")
        if name != "p1-3-8":
            write_grid_section(folder, name, guess=1, guess_energy=-75.0)
            _write(folder / "grids" / name / "full" / "job.out", _DONE)
            _write(folder / "grids" / name / "full" / "ts.xyz", "10\n\n")
    _route_saddle(folder, "p1-0-5", react, product, energy=-75.0, height=40.0)
    _route_saddle(folder, "p1-1-6", react, product, energy=-75.01, height=20.0)
    _write(folder / "grids" / "p1-1-6" / "irc" / "job.out", _SHORT_IRC)
    if unverified_low:
        _route_saddle(folder, "p1-4-9", react, product, energy=-75.02,
                      height=10.0, verified=False)
    _write(folder / "grids" / "p1-1-6" / "irc-short" / "job.out", _DONE)
    _write(folder / "grids" / "p1-0-5" / "attempt-1" / "full" / "job.out",
           "ORCA finished by error termination\n")
    _write(folder / "grids" / "p1-0-5" / "full-unconverged" / "job.out", "x\n")
    write_grid_section(folder, "p1-2-7", **{"pass": {
        "scan": "p1-2-7", "kind": "grid", "answer": 1, "energy_eh": -75.0,
        "imaginary": -460.0, "imaginary_modes": [-460.0], "pairs": [],
        "merged_into": "p1-0-5"}})
    _write(folder / "starts" / "s-fixture-1" / "pose.xyz", "10\n\n")
    _write(folder / "timings.jsonl", "{}\n")
    _write(folder / "pools" / "A" / "conformers.xyz", "5\n\n")
    return folder


# The paths a prune renames in the synthetic step, old to new.
_RENAMES = {"grids/p1-1-6/full": "ts-00/full", "grids/p1-1-6/irc": "ts-00/irc",
            "grids/p1-0-5/full": "ts-01/full", "grids/p1-0-5/irc": "ts-01/irc",
            "grids/p1-2-7/full": "ts-01/full"}


def _renamed(line):
    """A status line with the kept saddles' paths renamed. A merged pass
    keeps its own grid's path in the status, which names where it ran; the
    rename map still resolves that path to the saddle it merged into."""
    for old, new in _RENAMES.items():
        if old.startswith("grids/p1-2-7/"):
            continue
        line = line.replace(old, new)
    return line


def _step_status(root, folder):
    return run_chemchi(["--root", str(root), "pot", "status", str(folder),
                        "--all"])


def _prune_lines(lines):
    return [line for line in lines
            if not line.startswith(("prune:", "pruned:"))]


def test_a_finished_step_prunes_to_its_numbered_saddles():
    print("\npot prune: a finished step keeps step.json, partners, pools and "
          "its saddles as ts-NN by height, and deletes the rest")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _prune_step(root)
        code, before, err = _step_status(root, folder)
        check("the finished step's status reads", code == 0, err[-400:])
        code, doc, err = run_json(["--root", str(root), "pot", "status",
                                   str(folder)])
        offer = (doc or {}).get("prune") or {}
        check("pot status offers the prune with the bytes it frees",
              code == 0 and offer.get("state") == "ready"
              and offer.get("frees_bytes", 0) > 0
              and any(line.startswith("prune: ") and "frees" in line
                      for line in before.splitlines()),
              f"{code} {offer} {before[-600:]} {err[-300:]}")

        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("pot prune runs", code == 0, f"{code} {out[-600:]} {err[-600:]}")
        top = sorted(path.name for path in folder.iterdir())
        check("the step keeps step.json, partners, pools, ts-00, ts-01 and "
              "its species summary, and nothing else",
              top == ["partners", "pools", "species.json", "step.json",
                      "ts-00", "ts-01"], f"{top}")
        check("each kept saddle holds its full/ and irc/ only",
              sorted(p.name for p in (folder / "ts-00").iterdir())
              == ["full", "irc"]
              and sorted(p.name for p in (folder / "ts-01").iterdir())
              == ["full", "irc"]
              and (folder / "ts-00" / "irc" / "job.out").read_text()
              == _SHORT_IRC,
              f"{list((folder / 'ts-00').iterdir())}")
        pruned = step_doc(folder).get("pruned") or {}
        check("step.json records the rename map and every grid's summary",
              pruned.get("renames") == _RENAMES
              and sorted(pruned.get("grids") or {})
              == ["p1-0-5", "p1-1-6", "p1-2-7", "p1-3-8"],
              f"{pruned.get('renames')} {sorted(pruned.get('grids') or {})}")

        code, after, err = _step_status(root, folder)
        check("the status after the prune is the one before, apart from paths",
              code == 0 and _prune_lines(after.splitlines())
              == [_renamed(line) for line in _prune_lines(before.splitlines())],
              f"{code}\n{before}\n---\n{after}\n{err[-300:]}")
        check("ts-00 is the lower saddle, and its flag is beside its number",
              any(line.startswith("ts-00  p1-1-6  ! irc_short  height +20.00")
                  for line in after.splitlines())
              and any(line.startswith("ts-01  p1-0-5  height +40.00")
                      for line in after.splitlines()),
              after)
        check("a pruned step says it is final",
              any(line.startswith("pruned: ") for line in after.splitlines()),
              after)


def test_status_numbers_every_saddle_as_the_prune_names_its_folders():
    print("\npot prune: pot status gives every saddle the prune keeps its "
          "provisional ts-NN in one height order, an unranked one too, and "
          "the prune's folders are those numbers")
    import re
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _prune_step(root, unverified_low=True)
        code, before, err = _step_status(root, folder)
        shown = dict(re.findall(r"^(ts-\d\d)  (\S+)", before, re.M))
        check("status numbers the unverified saddle below the ranked ones, "
              "its reason beside its number",
              code == 0 and shown == {"ts-00": "p1-4-9", "ts-01": "p1-1-6",
                                      "ts-02": "p1-0-5"}
              and any(line.startswith("ts-00  p1-4-9  unverified  height "
                                      "+10.00")
                      for line in before.splitlines()),
              f"{code} {shown}\n{before}\n{err[-300:]}")
        code, doc, err = run_json(["--root", str(root), "pot", "status",
                                   str(folder)])
        unverified = ((doc or {}).get("unranked") or {}).get("unverified") or []
        check("the JSON gives the unranked saddle its provisional number",
              code == 0 and [(row.get("scan"), row.get("ts"))
                             for row in unverified] == [("p1-4-9", 0)],
              f"{code} {unverified} {err[-300:]}")
        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("pot prune runs", code == 0, f"{code} {out[-600:]} {err[-600:]}")
        moved = {item["ts"]: item["grid"]
                 for item in (step_doc(folder).get("pruned") or {}).get(
                     "saddles") or []}
        check("the prune's ts-NN folders are the numbers status showed",
              moved == shown
              and sorted(path.name for path in folder.glob("ts-*"))
              == sorted(shown)
              and (folder / "ts-00" / "full" / "job.out").is_file(),
              f"{moved} {shown}")


def _paths_under(folder):
    """Every path under the folder, relative, for an unchanged-tree check."""
    return sorted(path.relative_to(folder).as_posix()
                  for path in folder.rglob("*"))


def test_a_pruned_step_is_final_and_still_read():
    print("\npot prune: pot ts and pot propose refuse a pruned step; pot "
          "species and the pot's status read it as before")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _prune_step(root)
        run_chemchi(["--root", str(root), "pot", "init", str(root)])
        code, before, err = run_chemchi(["--root", str(root), "pot", "species",
                                         str(folder)])
        check("the step's species read before the prune", code == 0, err)
        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("pot prune runs", code == 0, f"{out} {err}")
        for argv in (["pot", "ts", str(folder)],
                     ["pot", "propose", str(folder / "partners" / "A"),
                      "--enumerate", "--out", str(folder / "step.json")]):
            code, out, err = run_chemchi(["--root", str(root), *argv])
            check(f"{' '.join(argv[:2])} refuses the pruned step",
                  code == 2 and "pruned: a wider search is a new step folder"
                  in err, f"{code} {out[-300:]} {err[-300:]}")
        code, after, err = run_chemchi(["--root", str(root), "pot", "species",
                                        str(folder)])
        check("pot species reads the pruned step as before, apart from paths",
              code == 0 and after == _renamed(before), f"{before}\n{after}")
        code, doc, err = run_json(["--root", str(root), "pot", "status",
                                   str(root)])
        check("the pot's status still reads the step's species",
              code == 0 and [(member.get("path"), member.get("species_count"),
                              member.get("edge_count"))
                             for member in (doc or {}).get("members") or []]
              == [("reaction", 2, 2)],
              f"{code} {doc} {err[-300:]}")


def test_a_path_named_before_the_prune_resolves_through_the_rename_map():
    print("\npot prune: a provenance header and a command argument naming "
          "grids/<name>/... find the saddle at ts-NN/ after the prune")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _prune_step(root)
        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("pot prune runs", code == 0, f"{out} {err}")
        code, out, err = run_chemchi(["--root", str(root), "files",
                                      "reaction/grids/p1-1-6/full"])
        check("a JOB argument naming the old full/ reads ts-00/full",
              code == 0 and "job.out" in out, f"{code} {out} {err}")
        partner = bench_job(root, "next/partners/A", "! XTB Opt",
                            bench_pair_atoms(1.40))
        source = partner / "job.inp"
        source.write_text("# chemchi draft: "
                          "../../../reaction/grids/p1-1-6/irc/minB.xtbopt\n"
                          + source.read_text())
        code, out, err = run_chemchi(["--root", str(root), "pot", "propose",
                                      str(partner), "--enumerate", "--out",
                                      str(root / "next" / "step.json")])
        parent = step_doc(root / "next").get("parent") or {}
        check("a step whose partner's provenance names the old irc/ end "
              "links to the pruned step",
              code == 0 and parent.get("step") == "../reaction"
              and str(parent.get("species", "")).startswith("sp_"),
              f"{code} {parent} {err[-400:]}")


def test_prune_refuses_a_running_route_and_an_unfinished_search():
    print("\npot prune: a step whose route is running, or whose search has "
          "work left, is refused and left untouched")
    import socket
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _prune_step(root)
        (folder / "route.pid").write_text(
            f"{os.getpid()} {socket.gethostname()}\n")
        held = _paths_under(folder)
        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("a running route is refused, and nothing is deleted",
              code == 2 and "running" in err and _paths_under(folder) == held,
              f"{code} {out[-300:]} {err[-300:]}")
        (folder / "route.pid").unlink()

        record = folder / "grids" / "p1-3-8" / "grid.json"
        record.write_text('{"schema": 2, "name": "p1-3-8"}\n')
        held = _paths_under(folder)
        code, doc, err = run_json(["--root", str(root), "pot", "status",
                                   str(folder)])
        check("pot status offers no prune while a grid waits",
              code == 0 and (doc or {}).get("prune") is None,
              f"{code} {(doc or {}).get('prune')} {err[-300:]}")
        code, out, err = run_chemchi(["--root", str(root), "pot", "prune",
                                      str(folder)])
        check("an unfinished search is refused, and nothing is deleted",
              code == 2 and "is not finished" in err
              and _paths_under(folder) == held,
              f"{code} {out[-300:]} {err[-300:]}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

# The synthetic step's saddles are written with the package's own geometry
# and bond helpers, so every test here is internal.
TESTS = [
    "test_a_finished_step_prunes_to_its_numbered_saddles",
    "test_status_numbers_every_saddle_as_the_prune_names_its_folders",
    "test_a_pruned_step_is_final_and_still_read",
    "test_a_path_named_before_the_prune_resolves_through_the_rename_map",
    "test_prune_refuses_a_running_route_and_an_unfinished_search",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
