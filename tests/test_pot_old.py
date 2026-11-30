"""A Reaction folder an older version planned: `--status` and `--ts` refuse
its plan and name the plan to rerun, and `--plan` replaces it with grids and
keeps the finished saddles, which `--status`, `ts/` and `reactions.md` then show."""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _route_env,
    bench_arm_standins,
    pot_step_route,
    old_reaction_folder,
    route_xtb,
    run_json,
)


def _old_status(root, folder):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "pot", "status", str(folder)])


def test_old_status_refuses_a_schema_six_plan_and_names_the_plan():
    print("\nold folder: --status reads no schema-6 plan: it exits 2 and names "
          "the plan to rerun")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        before = {path: path.read_bytes()
                  for path in folder.rglob("*") if path.is_file()}
        code, out, err = pot_step_route(root, folder, "--status")
        text = (out + err).strip()
        after = {path: path.read_bytes()
                 for path in folder.rglob("*") if path.is_file()}
        check("--status refuses the schema-6 plan, naming its schema and the "
              "plan to rerun",
              code == 2 and "schema 6, not 8" in text
              and "rerun the plan" in text,
              f"{code} {text[-300:]}")
        check("nothing in the folder changed", before == after,
              f"{sorted(set(after) - set(before))}")


def test_old_ts_replans_the_folder_and_keeps_its_saddle():
    print("\nold folder: --ts plans it first, as --plan does, keeping the old "
          "saddle, and prints the plan's lines with the route's")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = pot_step_route(
                root, folder, "--ts", "--no-irc",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        written = json.loads((folder / "plan.json").read_text())
        check("--ts replaces the schema-6 plan with schema 8 grids and keeps "
              "the old scan folder",
              code == 0 and written["schema"] == 8 and "grids" in written
              and (folder / "scans" / "p0-3-7" / "saddle.json").is_file(),
              f"{code} {written.get('schema')} {(out + err)[-400:]}")
        check("its text carries the plan's consent line and the route's",
              "consent:" in out and "ts: " in out, out[-400:])


def test_plan_on_an_old_folder_keeps_its_saddles_and_its_solvent():
    print("\nold folder: --plan replaces plan.json with grids, keeps the old "
          "saddles, and reads the solvent it already holds")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        refused, out, err = pot_step_route(
            root, folder, "--plan", "--solvent", "water")
        check("a different solvent is refused, naming the folder's none",
              refused == 2 and "this folder's solvent is none" in (out + err),
              f"{refused} {(out + err)[-300:]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = pot_step_route(
                root, folder, "--plan", "--solvent", "none",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        written = json.loads((folder / "plan.json").read_text())
        index = json.loads((folder / "ts" / "index.json").read_text())
        table = (folder / "reactions.md").read_text()
        check("--plan writes schema 8 grids and keeps the old scan folder",
              code == 0 and written["schema"] == 8 and "grids" in written
              and (folder / "scans" / "p0-3-7" / "saddle.json").is_file(),
              f"{code} {written.get('schema')} {(out + err)[-300:]}")
        check("the ts index and reactions.md still list the old saddle",
              [row["scan"] for row in index["ranked"]] == ["p0-3-7"]
              and "p0-3-7" in table,
              f"{index['ranked']}")
        code, document, err = _old_status(root, folder)
        check("--status still lists it beside the grid plan",
              code == 0 and [row["scan"] for row in
                             (document or {}).get("saddles") or []]
              == ["p0-3-7"],
              f"{code} {(document or {}).get('saddles')} {err[-300:]}")


BLACK_BOX_TESTS = [
    "test_old_status_refuses_a_schema_six_plan_and_names_the_plan",
    "test_old_ts_replans_the_folder_and_keeps_its_saddle",
    "test_plan_on_an_old_folder_keeps_its_saddles_and_its_solvent",
]

SLOW_TESTS = []

TESTS = BLACK_BOX_TESTS


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
