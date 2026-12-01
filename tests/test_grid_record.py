"""A grid's one record, `grids/<name>/grid.json`: a finished step holds one
per grid and none of the per-outcome files it replaced; a changed reference
measures every height again without rerunning a grid; and a grid whose
axes changed since it ran runs again."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _explore_entry,
    _route_env,
    _route_folder,
    _route_prepare,
    bench_pair_at,
    plan_doc,
    pot_step_route,
    record_section,
    reference_doc,
    run_json,
    write_plan_doc,
    write_reference_doc,
)

# Literal: 1 Eh in kJ/mol.
_KJ = 2625.4996394799

_REPLACED = ("pass.json", "saddle.json", "answer.json", "attempt.json")


def _finished_step(root):
    """A planned one-Candidate folder run through `pot ts` with stand-ins,
    its first grid ending in a verified saddle. Returns the folder, the plan,
    that grid's name and a function that runs `pot ts` again."""
    folder, plan, standins, xtb = _route_folder(
        root, [{"rank": 1, "entry": _explore_entry(True),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[bench_pair_at(2.0)])
    name = plan["grids"][0]["name"]
    modes = {grid["name"]: ("interior" if grid["name"] == name else "last")
             for grid in plan["grids"]}
    prepared = _route_prepare(root, folder, plan, modes)

    def run():
        with _route_env(root, folder, prepared, modes):
            return pot_step_route(root, folder, "--ts",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")

    return folder, plan, name, run


def test_a_finished_step_holds_one_grid_record_per_grid():
    print("\ngrid record: a finished stand-in step holds one grid.json per "
          "grid and none of the files it replaced")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, name, run = _finished_step(root)
        code, out, err = run()
        names = {grid["name"] for grid in plan["grids"]}
        records = {path.parent.name for path in folder.glob("grids/*/grid.json")}
        replaced = [str(path.relative_to(folder)) for path in folder.rglob("*")
                    if path.name in _REPLACED]
        check("every planned grid has its one record under grids/",
              code == 0 and records == names,
              f"{code} {sorted(records)} {sorted(names)} {(out + err)[-300:]}")
        check("no pass.json, saddle.json, answer.json or attempt.json, and no "
              "scans/ folder", not replaced and not (folder / "scans").exists(),
              f"{replaced}")
        saddle = record_section(folder / "grids" / name, "saddle") or {}
        check("the grid's record holds its answer, axes, pass and verified "
              "saddle, and the reference its height was measured from",
              record_section(folder / "grids" / name, "answer") is not None
              and record_section(folder / "grids" / name, "axes")
              and record_section(folder / "grids" / name, "pass") is not None
              and saddle.get("verified") is True
              and saddle.get("job") == f"grids/{name}/full"
              and (record_section(folder / "grids" / name, "reference") or {})
              .get("energy_eh") == reference_doc(folder)["energy_eh"],
              f"{saddle}")


def test_a_changed_reference_measures_the_heights_again_without_a_rerun():
    print("\ngrid record: a reference that changed measures every height "
          "from it, and no grid runs again")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, name, run = _finished_step(root)
        code, out, err = run()
        grid = folder / "grids" / name
        saddle = record_section(grid, "saddle") or {}
        reference = reference_doc(folder)
        check("the route verified a saddle with a height",
              code == 0 and saddle.get("verified") is True
              and saddle.get("height_kj") is not None,
              f"{code} {saddle} {(out + err)[-300:]}")
        moved = reference["energy_eh"] - 0.01
        write_reference_doc(folder, {**reference, "energy_eh": moved})
        jobs = {path: path.stat().st_mtime_ns
                for path in grid.rglob("job.out")}
        held = (grid / "grid.json").read_bytes()
        code, status, err = run_json(["--root", str(root), "--liveness",
                                      "mtime", "--no-cache", "pot", "status",
                                      str(folder)])
        rows = [row for row in (status or {}).get("ranked") or []
                if row["scan"] == name]
        expected = (saddle["energy_eh"] - moved) * _KJ
        check("pot status measures the height from the new reference and "
              "writes nothing",
              code == 0 and len(rows) == 1
              and abs(rows[0]["height_kj"] - expected) < 1e-6
              and abs(rows[0]["height_kj"] - saddle["height_kj"] - 26.255) < 0.001
              and (grid / "grid.json").read_bytes() == held,
              f"{code} {rows} {err[-300:]}")
        code, out, err = run()
        again = record_section(grid, "saddle") or {}
        check("a second pot ts stores the new height and its reference",
              code == 0 and abs(again.get("height_kj", 0.0) - expected) < 1e-6
              and (record_section(grid, "reference") or {}).get("energy_eh")
              == moved, f"{code} {again} {(out + err)[-300:]}")
        check("and reruns no job",
              {path: path.stat().st_mtime_ns
               for path in grid.rglob("job.out")} == jobs,
              f"{sorted(str(path) for path in jobs)}")


def test_a_grid_whose_axes_changed_runs_again():
    print("\ngrid record: a grid whose axes are not the ones its record names "
          "runs again")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, name, run = _finished_step(root)
        code, out, err = run()
        grid = folder / "grids" / name
        check("the first run scanned the grid",
              code == 0 and record_section(grid, "computed"),
              f"{code} {(out + err)[-300:]}")
        (grid / "marker").write_text("from the first run\n")
        plan = plan_doc(folder)
        entry = next(item for item in plan["grids"] if item["name"] == name)
        entry["axes"][0]["end"] = round(entry["axes"][0]["end"] - 0.05, 6)
        write_plan_doc(folder, plan)
        code, out, err = run()
        axes = record_section(grid, "axes") or [{}]
        check("the grid ran again on its new axes",
              code == 0 and not (grid / "marker").exists()
              and axes[0].get("end") == entry["axes"][0]["end"]
              and record_section(grid, "computed"),
              f"{code} {axes} {(out + err)[-400:]}")
        check("the run says why", f"{name}: the grid's axes changed" in out + err,
              (out + err)[-600:])


BLACK_BOX_TESTS = []

SLOW_TESTS = []

# The stand-in route's prepared outputs are written with the package's own
# geometry and bond helpers, so every test here is internal.
TESTS = [
    "test_a_finished_step_holds_one_grid_record_per_grid",
    "test_a_changed_reference_measures_the_heights_again_without_a_rerun",
    "test_a_grid_whose_axes_changed_runs_again",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
