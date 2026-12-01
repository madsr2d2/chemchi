"""A partner's pool has one record whatever its source -- a supplied search,
the step's own CREST search or a rigid molecule's ETKDG ensemble -- and one
planning path writes it for one molecule as for two: the record's shape is
the same, the reference reads each pool's lowest frame from it the same way,
and a change of the pool's source or inputs changes its identity, so the
reference is measured again."""
import json
import os
import shutil
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _finished_one_crest,
    _finished_supplied_search,
    _one_molecule_flexible_folder,
    _plan_two_flexible,
    _route_env,
    _route_plan_run,
    bench_arm_standins,
    one_molecule_plan,
    one_molecule_rigid_folder,
    plan_doc,
    pool_record_doc,
    reference_doc,
    route_xtb,
    step_doc,
)

# The keys of every pool record, whatever its source.
_RECORD_KEYS = {"source", "inputs", "identity", "frames", "lowest_eh",
                "charge", "mult"}


def _reads_the_record(folder, label, source):
    """Why the pool record of `label` and the reference entry beside it
    break the one shape, or None: the record carries every key, names
    `source`, holds frames whose lowest is its `lowest_eh` and a 64-digit
    identity, and the reference entry is that record's lowest and identity."""
    record = pool_record_doc(folder, label) or {}
    reference = reference_doc(folder) or {}
    entry = next((item for item in reference.get("partners") or []
                  if item.get("label") == label), None)
    frames = [frame["energy_eh"] for frame in record.get("frames") or []]
    if set(record) != _RECORD_KEYS:
        return f"record keys {sorted(record)}"
    if record["source"] != source or not frames:
        return f"source {record['source']} with {len(frames)} frames"
    if record["lowest_eh"] != min(frames) or len(record["identity"]) != 64:
        return f"lowest {record['lowest_eh']} identity {record['identity']}"
    wanted = {"label": label, "job": f"pools/{label}", "source": source,
              "identity": record["identity"], "energy_eh": record["lowest_eh"]}
    if entry != wanted:
        return f"reference entry {entry} != {wanted}"
    return None


def test_every_pool_source_records_one_shape_the_reference_reads():
    print("\nan ETKDG, a supplied and a CREST pool, for one molecule and for a "
          "pair, are recorded in one shape, and the reference reads each "
          "pool's lowest frame from its record")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "etkdg"
        folder = one_molecule_rigid_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        problem = _reads_the_record(folder, "A", "etkdg")
        check("a rigid molecule's ETKDG pool is recorded and read",
              code == 0 and problem is None
              and plan_doc(folder)["pool"] == {"A": {"source": "etkdg"}},
              f"{code} {problem} {(out + err)[-400:]}")

        root = Path(tmp) / "supplied"
        folder = _one_molecule_flexible_folder(root)
        source = _finished_supplied_search(root, folder, conformers=3)
        code, out, err = one_molecule_plan(root, folder, "--pool", str(source))
        problem = _reads_the_record(folder, "A", "supplied")
        check("a supplied pool is recorded and read the same way",
              code == 0 and problem is None,
              f"{code} {problem} {(out + err)[-400:]}")

        root = Path(tmp) / "crest"
        folder = _one_molecule_flexible_folder(root)
        _finished_one_crest(folder)
        standins = bench_arm_standins(root)
        code, out, err = one_molecule_plan(root, folder,
                                           "--crest", str(standins["crest"]))
        problem = _reads_the_record(folder, "A", "crest")
        check("a lone molecule's CREST pool is recorded and read the same way",
              code == 0 and problem is None,
              f"{code} {problem} {(out + err)[-400:]}")

        root = Path(tmp) / "pair"
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins,
                                             route_xtb(root))
        problems = [_reads_the_record(folder, label, "crest")
                    for label in ("A", "B")]
        check("a pair's two CREST pools are recorded and read the same way",
              code == 0 and problems == [None, None]
              and plan_doc(folder)["pool"] == {"A": {"source": "crest"},
                                               "B": {"source": "crest"}},
              f"{code} {problems} {(out + err)[-400:]}")


def test_a_changed_pool_source_or_input_measures_the_reference_again():
    print("\na plan that changes a pool's source moves the old pool aside, and "
          "a changed source or input is another identity, so the reference is "
          "measured again; the same pool keeps it byte for byte")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        _finished_one_crest(folder)
        standins = bench_arm_standins(root)
        crest = ("--crest", str(standins["crest"]))
        code, out, err = one_molecule_plan(root, folder, *crest)
        first = pool_record_doc(folder, "A") or {}
        check("the first plan's pool is its CREST search",
              code == 0 and first.get("source") == "crest",
              f"{code} {first} {(out + err)[-400:]}")

        source = _finished_supplied_search(root, folder, conformers=3,
                                           lowest=-13.0)
        code, out, err = one_molecule_plan(root, folder, "--pool", str(source),
                                           *crest)
        supplied = pool_record_doc(folder, "A") or {}
        reference = reference_doc(folder) or {}
        check("a supplied pool in its place moves the search to pools/A.1 and "
              "leaves pools/A one source",
              code == 0 and (folder / "pools" / "A.1" / "job.toml").is_file()
              and not (folder / "pools" / "A" / "job.toml").exists()
              and supplied.get("source") == "supplied",
              f"{code} {sorted(p.name for p in (folder / 'pools').iterdir())} "
              f"{(out + err)[-400:]}")
        check("the changed source is another identity, and the reference is "
              "measured from it",
              supplied.get("identity") != first.get("identity")
              and reference["partners"][0]["identity"] == supplied["identity"]
              and reference["energy_eh"] == -13.0,
              f"{reference}")

        _finished_supplied_search(root, folder, conformers=3, lowest=-13.5)
        other = root / "older-search"
        shutil.copytree(source, other)
        code, out, err = one_molecule_plan(root, folder, "--pool", str(other),
                                           *crest)
        changed = pool_record_doc(folder, "A") or {}
        reference = reference_doc(folder) or {}
        check("another supplied search is another identity, and the reference "
              "follows its lowest",
              code == 0 and changed.get("identity") != supplied.get("identity")
              and reference["partners"][0]["identity"] == changed["identity"]
              and reference["energy_eh"] == -13.5,
              f"{code} {reference} {(out + err)[-400:]}")

        held = json.dumps(step_doc(folder)["reference"])
        code, out, err = one_molecule_plan(root, folder, *crest)
        check("a replan over the same pool keeps the reference byte for byte",
              code == 0 and json.dumps(step_doc(folder)["reference"]) == held,
              f"{code} {(out + err)[-400:]}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

# The folders are built with the package's own enumeration and bond rule
# (`one_molecule_rigid_folder`, `_plan_two_flexible`), so every test is
# internal.
TESTS = [
    "test_every_pool_source_records_one_shape_the_reference_reads",
    "test_a_changed_pool_source_or_input_measures_the_reference_again",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
