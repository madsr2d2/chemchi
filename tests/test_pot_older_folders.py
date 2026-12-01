"""A step folder or pot an older chemchi wrote is refused, never read: `pot
status` and `pot ts` (and the pot-level queries, for a step found under a pot)
exit 2 with one line naming what the folder holds and
ending `rerun in a fresh folder`, and change nothing in it."""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _route_table_folder,
    pot_step_route,
    run_chemchi,
    step_doc,
    write_step_doc,
)

FRESH = "rerun in a fresh folder"


def _snapshot(folder):
    return {path: path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


def _refused(root, folder, named, *tiers):
    """Each tier exits 2 on `folder` with one line naming `named` and ending
    the remedy, no traceback, and leaves the folder as it was."""
    before = _snapshot(folder)
    for tier in tiers:
        code, out, err = pot_step_route(root, folder, tier)
        text = (out + err).strip()
        check(f"{tier} exits 2 naming {named} and ending '{FRESH}'",
              code == 2 and named in text and text.endswith(FRESH)
              and len(text.splitlines()) == 1 and "Traceback" not in text,
              f"{code} {text[-400:]}")
    check("nothing in the folder changed", _snapshot(folder) == before,
          f"{sorted(set(_snapshot(folder)) - set(before))}")


def test_a_folder_holding_a_ts_active_stage_is_refused():
    print("\nolder folder: a scan's ts-active/ stage is refused by status and ts")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _route_table_folder(root)
        stage = folder / "scans" / "p1-0-5" / "ts-active"
        stage.mkdir(parents=True)
        (stage / "job.out").write_text("")
        _refused(root, folder, "scans is an older grid folder",
                 "--status", "--ts")


def test_a_folder_holding_nested_attempts_is_refused():
    print("\nolder folder: nested.json and a -nested- scan are refused")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _route_table_folder(root)
        (folder / "nested.json").write_text(
            json.dumps({"schema": 1, "attempts": []}) + "\n")
        _refused(root, folder, "nested.json", "--status", "--ts")
        (folder / "nested.json").unlink()
        (folder / "scans" / "p1-nested-ef4925b6").mkdir(parents=True)
        _refused(root, folder, "scans is an older grid folder", "--status")


def test_a_folder_of_separate_step_records_is_refused():
    print("\nolder folder: candidates.json, plan.json and reference.json "
          "without step.json are refused, naming the first")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        (folder / "step.json").unlink()
        (folder / "candidates.json").write_text(json.dumps(
            {"schema": 5, **document}, indent=1) + "\n")
        (folder / "plan.json").write_text('{"schema": 8, "grids": []}\n')
        _refused(root, folder, "candidates.json is an older step record",
                 "--status", "--ts")


def test_an_older_record_beside_step_json_is_refused():
    print("\nolder folder: a c<rank>/set.json, a pool's provenance.json or a "
          "plan.json beside step.json is refused, naming it")
    import tempfile
    from pathlib import Path

    for name, named in (("c1/set.json", "c1/set.json is an older step record"),
                        ("pool/A/provenance.json",
                         "pool is an older pool folder"),
                        ("plan.json", "plan.json is an older step record")):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder, _document = _route_table_folder(root)
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text('{"schema": 1}\n')
            _refused(root, folder, named, "--status", "--ts")


def test_a_folder_in_the_layout_before_grids_and_pools_is_refused():
    print("\nolder folder: scans/ with its per-outcome records, crest/, conf/, "
          "pool/ or aligned/ is refused, naming the folder")
    import tempfile
    from pathlib import Path

    for name, named in (("scans/p1-0-5/saddle.json", "scans is an older grid folder"),
                        ("scans/p1-0-5/pass.json", "scans is an older grid folder"),
                        ("crest/A/job.out", "crest is an older pool folder"),
                        ("conf/1/job.out", "conf is an older pool folder"),
                        ("pool/conformers.xyz", "pool is an older pool folder"),
                        ("aligned/s-1/relaxed.xyz",
                         "aligned is an older start folder")):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder, _document = _route_table_folder(root)
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text("{}\n")
            _refused(root, folder, named, "--status", "--ts")


def test_a_grid_record_of_another_schema_is_refused():
    print("\nolder folder: a grids/<name>/grid.json of the schema before the "
          "one grid record is refused, naming it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _route_table_folder(root)
        (folder / "grids" / "p1-0-5").mkdir(parents=True)
        (folder / "grids" / "p1-0-5" / "grid.json").write_text(
            json.dumps({"schema": 1, "name": "p1-0-5"}) + "\n")
        _refused(root, folder, "grids/p1-0-5/grid.json is schema 1, not 2",
                 "--status", "--ts")


def test_a_step_document_of_another_schema_is_refused():
    print("\nolder folder: a step.json of another schema is refused by status "
          "and ts, never replanned")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _route_table_folder(root)
        document = step_doc(folder)
        document["schema"] = 0
        write_step_doc(folder, document)
        _refused(root, folder, "step.json is schema 0, not 3",
                 "--status", "--ts")
        # Schema 1 kept a supplied pool's record keyed by its folder and no
        # record of any other pool.
        document["schema"] = 1
        document["pools"] = {"pools/A": {"source": "../old", "conformers": 4}}
        write_step_doc(folder, document)
        _refused(root, folder, "step.json is schema 1, not 3",
                 "--status", "--ts")


def test_a_pot_holding_an_older_manifest_is_refused():
    print("\nolder pot: pot.toml and campaign.toml are refused by pot status, "
          "naming them")
    import tempfile
    from pathlib import Path

    for name in ("pot.toml", "campaign.toml"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pot = root / "old_pot"
            pot.mkdir()
            (pot / name).write_text('schema = 1\nname = "old"\n')
            for argv in (["pot", "status", str(pot)],
                         ["pot", "conditions", str(pot), "--solvent", "water"],
                         ["pot", "init", str(pot)]):
                code, out, err = run_chemchi(["--root", str(root), *argv])
                text = (out + err).strip()
                check(f"{argv[1]} exits 2 naming {name} and ending '{FRESH}'",
                      code == 2 and name in text and text.endswith(FRESH)
                      and len(text.splitlines()) == 1,
                      f"{code} {text[-400:]}")
            check(f"no pot.json was written beside {name}",
                  not (pot / "pot.json").exists()
                  and (pot / name).read_text() == 'schema = 1\nname = "old"\n')


def test_a_pot_holding_an_older_step_is_refused():
    print("\nolder step in a pot: the pot-level queries refuse a step found "
          "under the pot in an older format, as the step's own actions do")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "pot"
        code, _out, err = run_chemchi(["--root", str(root), "pot", "init", str(pot)])
        assert code == 0, err
        folder, _document = _route_table_folder(pot / "deep")
        (folder / "scans").mkdir()
        before = _snapshot(pot)
        for action in ("status", "frontier"):
            code, out, err = run_chemchi(["--root", str(root), "pot", action, str(pot)])
            text = (out + err).strip()
            check(f"pot {action} exits 2 naming the step's older entry and "
                  f"ending '{FRESH}'",
                  code == 2 and "scans is an older grid folder" in text
                  and "deep/" in text and text.endswith(FRESH)
                  and len(text.splitlines()) == 1, f"{code} {text[-400:]}")
        (folder / "scans").rmdir()
        older = pot / "old_step"
        older.mkdir()
        (older / "candidates.json").write_text('{"schema": 5}\n')
        code, out, err = run_chemchi(["--root", str(root), "pot", "status", str(pot)])
        text = (out + err).strip()
        check("a folder holding only an older step record is refused, not "
              "skipped", code == 2 and "candidates.json is an older step record"
              in text and text.endswith(FRESH), f"{code} {text[-400:]}")
        check("nothing in the pot changed",
              set(_snapshot(pot)) - set(before) == {older / "candidates.json"})


BLACK_BOX_TESTS = [
    'test_a_folder_holding_a_ts_active_stage_is_refused',
    'test_a_folder_holding_nested_attempts_is_refused',
    'test_a_folder_of_separate_step_records_is_refused',
    'test_an_older_record_beside_step_json_is_refused',
    'test_a_folder_in_the_layout_before_grids_and_pools_is_refused',
    'test_a_grid_record_of_another_schema_is_refused',
    'test_a_step_document_of_another_schema_is_refused',
    'test_a_pot_holding_an_older_manifest_is_refused',
    'test_a_pot_holding_an_older_step_is_refused',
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
