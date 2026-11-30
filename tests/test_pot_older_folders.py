"""A step folder or pot an older chemchi wrote is refused, never read: `pot
status` and `pot ts` exit 2 with one line naming what the folder holds and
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
        _refused(root, folder, "scans/p1-0-5/ts-active", "--status", "--ts")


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
        _refused(root, folder, "scans/p1-nested-ef4925b6", "--status")


def test_an_older_candidates_schema_is_refused():
    print("\nolder folder: a schema-3 candidates.json is refused, naming it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        document["schema"] = 3
        (folder / "candidates.json").write_text(json.dumps(document) + "\n")
        _refused(root, folder, "candidates.json is schema 3, not 5",
                 "--status", "--ts")


def test_an_older_plan_is_refused_by_every_tier():
    print("\nolder folder: a schema-6 plan.json is refused by status and ts, "
          "never replanned")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _route_table_folder(root)
        (folder / "plan.json").write_text(json.dumps(
            {"schema": 6, "solvent": "none", "scans": []}) + "\n")
        _refused(root, folder, "plan.json is schema 6, not 8",
                 "--status", "--ts")


def test_a_pot_holding_a_campaign_toml_is_refused():
    print("\nolder pot: campaign.toml is refused by pot status, naming it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pot = root / "old_pot"
        pot.mkdir()
        (pot / "campaign.toml").write_text('schema = 1\nname = "old"\n')
        for argv in (["pot", "status", str(pot)],
                     ["pot", "conditions", str(pot), "--solvent", "water"]):
            code, out, err = run_chemchi(["--root", str(root), *argv])
            text = (out + err).strip()
            check(f"{argv[1]} exits 2 naming campaign.toml and ending "
                  f"'{FRESH}'",
                  code == 2 and "campaign.toml" in text
                  and text.endswith(FRESH)
                  and len(text.splitlines()) == 1,
                  f"{code} {text[-400:]}")
        check("no pot.toml was written beside it",
              not (pot / "pot.toml").exists()
              and (pot / "campaign.toml").read_text()
              == 'schema = 1\nname = "old"\n')


BLACK_BOX_TESTS = [
    'test_a_folder_holding_a_ts_active_stage_is_refused',
    'test_a_folder_holding_nested_attempts_is_refused',
    'test_an_older_candidates_schema_is_refused',
    'test_an_older_plan_is_refused_by_every_tier',
    'test_a_pot_holding_a_campaign_toml_is_refused',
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
