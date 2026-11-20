"""A Reaction folder an older version planned stays readable: its finished
scans and saddles show through `--status`, `ts/` and `explore.md`, while
`--ts` refuses it and `--plan` replaces its plan with grids."""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _route_env,
    bench_arm_standins,
    explore_route,
    old_reaction_folder,
    route_xtb,
    run_json,
)


def _old_status(root, folder):
    return run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "explore", str(folder), "--status"])


def test_old_status_lists_the_saddle_its_candidate_and_its_scan():
    print("\nold folder: --status reads a schema-6 plan's finished scan")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        code, document, err = _old_status(root, folder)
        ranked = (document or {}).get("ranked") or []
        saddles = (document or {}).get("saddles") or []
        check("--status exits 0 and lists the old saddle",
              code == 0 and saddles and saddles[0]["scan"] == "p0-3-7",
              f"{code} {saddles} {err[-300:]}")
        check("the saddle answers to its Candidate and names its scan",
              ranked and ranked[0]["scan"] == "p0-3-7"
              and ranked[0]["candidate"] == 1,
              f"{ranked}")
        code, out, err = explore_route(root, folder, "--status")
        check("the text status names the old saddle too",
              code == 0 and "p0-3-7" in out, f"{code} {out[-300:]} {err[-200:]}")


def test_old_ts_refuses_and_names_plan_without_changing_the_tree():
    print("\nold folder: --ts exits 2 naming --plan and leaves the tree alone")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        before = {path: path.read_bytes()
                  for path in folder.rglob("*") if path.is_file()}
        code, out, err = explore_route(root, folder, "--ts")
        text = (out + err).strip()
        after = {path: path.read_bytes()
                 for path in folder.rglob("*") if path.is_file()}
        check("--ts refuses the old plan and names --plan",
              code == 2 and "--plan" in text and "schema 6" in text,
              f"{code} {text[-300:]}")
        check("nothing in the folder changed", before == after,
              f"{sorted(set(after) - set(before))}")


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
        refused, out, err = explore_route(
            root, folder, "--plan", "--solvent", "water")
        check("a different solvent is refused, naming the folder's none",
              refused == 2 and "this folder's solvent is none" in (out + err),
              f"{refused} {(out + err)[-300:]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(
                root, folder, "--plan", "--solvent", "none",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1")
        written = json.loads((folder / "plan.json").read_text())
        index = json.loads((folder / "ts" / "index.json").read_text())
        table = (folder / "explore.md").read_text()
        check("--plan writes schema 8 grids and keeps the old scan folder",
              code == 0 and written["schema"] == 8 and "grids" in written
              and (folder / "scans" / "p0-3-7" / "saddle.json").is_file(),
              f"{code} {written.get('schema')} {(out + err)[-300:]}")
        check("the ts index and explore.md still list the old saddle",
              [row["scan"] for row in index["ranked"]] == ["p0-3-7"]
              and "p0-3-7" in table,
              f"{index['ranked']}")
        code, document, err = _old_status(root, folder)
        check("--status still lists it beside the grid plan",
              code == 0 and [row["scan"] for row in
                             (document or {}).get("saddles") or []]
              == ["p0-3-7"],
              f"{code} {(document or {}).get('saddles')} {err[-300:]}")


def test_an_old_scan_that_died_reads_job_failed():
    print("\nold folder: a schema-6 scan whose xtb died reads job failed")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = old_reaction_folder(root)
        # The plan's one-bond scan of pose 1 and bond 0-5 was named
        # `p1-0-5`; it died, and no other scan holds a saddle.
        shutil.rmtree(folder / "scans" / "p0-3-7")
        scan = folder / "scans" / "p1-0-5"
        (scan / "scan").mkdir(parents=True)
        # xtb's failed end, as a died scan's output carries it.
        (scan / "scan" / "job.out").write_text(
            "  userdata_scan: Constraint '1' is not defined\n"
            "abnormal termination of xtb\n")
        code, document, err = _old_status(root, folder)
        stages = [row.get("stage") for row in
                  (document or {}).get("candidates") or []]
        check("the old Candidate whose scan died reads job failed, not no peak",
              code == 0 and stages == ["job failed"],
              f"{code} {stages} {err[-300:]}")


BLACK_BOX_TESTS = [
    "test_old_status_lists_the_saddle_its_candidate_and_its_scan",
    "test_old_ts_refuses_and_names_plan_without_changing_the_tree",
    "test_plan_on_an_old_folder_keeps_its_saddles_and_its_solvent",
    "test_an_old_scan_that_died_reads_job_failed",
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
