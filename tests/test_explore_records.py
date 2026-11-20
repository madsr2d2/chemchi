"""The exploration's document records: every kind reads a copy the base
branch wrote and writes it back byte for byte, and the commands that rewrite
a record produce the same bytes as the base branch did."""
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
    _explore_entry,
    _explore_folder,
    _plan_folder,
    _route_env,
    _route_plan_run,
    bench_arm_standins,
    bench_job,
    bench_out,
    bench_pair_at,
    bench_pair_atoms,
    bench_xyz,
    route_xtb,
)

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "data", "records")


# The block the plan writes over the screened schema-2 fixture (literal, from
# the per-name plan rule): the fixture's own `--screen --solvent none` named
# the solvent; its recorded ceiling and finished docking mean the plan applied
# no default of either; the fixture's request names no conformers cap, so the
# plan applied the default 10.
EXPECTED_CONSENT = {"supplied": ["solvent"], "defaults": ["ceiling",
                                                         "conformers"],
                    "unknown": ["bounds", "region", "starts", "poses"],
                    "crest_ok": []}


def _records():
    from chemchi.core import explore_records

    return explore_records


def test_each_document_record_round_trips_its_base_bytes():
    print("\n#466: every document record reads a base-branch copy and writes "
          "it back byte for byte")
    import tempfile
    from pathlib import Path

    records = _records()
    base = Path(DATA)
    cases = (
        ("set.json", records.read_set, records.write_set),
        ("candidates.json", records.read_candidates, records.write_candidates),
    )
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, reader, writer in cases:
            target = tmp / name
            writer(target, reader(base / name))
            check(f"{name} reads and writes back byte for byte",
                  target.read_bytes() == (base / name).read_bytes(),
                  f"{target.read_text()[:200]}")
        tree = tmp / "tree"
        tree.mkdir()
        records.write_plan(tree, records.read_plan(base))
        check("plan.json reads and writes back byte for byte",
              (tree / "plan.json").read_bytes() == (base / "plan.json").read_bytes(),
              f"{(tree / 'plan.json').read_text()[:200]}")
        records.write_reference(tmp, records.read_reference(base))
        check("reference.json reads and writes back byte for byte",
              (tmp / "reference.json").read_bytes()
              == (base / "reference.json").read_bytes(),
              f"{(tmp / 'reference.json').read_text()[:200]}")
        request = records.read_request(base)
        records.write_request(tmp, request.conformers, request.poses,
                              request.charged_concerted, request.partners)
        check("request.json reads and writes back byte for byte",
              (tmp / "request.json").read_bytes()
              == (base / "request.json").read_bytes(),
              f"{(tmp / 'request.json').read_text()[:200]}")
        (tmp / "pool").mkdir()
        from chemchi.core import pool

        pool.write_pool(tmp / "pool", pool.read_pool(base))
        check("pool.json reads and writes back byte for byte",
              (tmp / "pool" / "pool.json").read_bytes()
              == (base / "pool.json").read_bytes(),
              f"{(tmp / 'pool' / 'pool.json').read_text()[:200]}")
        (tmp / "provenance").mkdir()
        records.write_provenance(tmp / "provenance",
                                 records.read_provenance(base))
        check("provenance.json reads and writes back byte for byte",
              (tmp / "provenance" / "provenance.json").read_bytes()
              == (base / "provenance.json").read_bytes(),
              f"{(tmp / 'provenance' / 'provenance.json').read_text()[:200]}")


def test_the_plan_rewrites_the_candidates_document_and_the_plan():
    print("\n#466: `explore --plan --starts N` reads a base-branch candidates "
          "document and plan and writes every field back, its pool record now "
          "naming each partner")
    import json
    import tempfile
    from pathlib import Path


    base = Path(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0), bench_pair_at(2.3)], reference=False)
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        prepared = root / "prepared"
        prepared.mkdir(exist_ok=True)
        with _route_env(root, folder, prepared):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
            (folder / "plan.json").unlink()
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("the plan tier exits 0", code == 0, f"{code} {(out + err)[-400:]}")
        written_candidates = json.loads((folder / "candidates.json").read_text())
        base_candidates = json.loads((base / "candidates.json").read_text())
        check("candidates.json carries the current schema and no screen keys",
              written_candidates["schema"] == 4
              and "open_shell" not in written_candidates
              and all("screen" not in candidate
                      and "energy_kj" not in partner
                      for candidate in written_candidates["candidates"]
                      for partner in written_candidates["partners"]),
              f"{(folder / 'candidates.json').read_text()[:200]}")
        check("the plan's own choices replace the base document's",
              written_candidates["ceiling"] == 150
              and written_candidates["solvent"] is None
              and written_candidates["bounds"] == base_candidates["bounds"]
              and written_candidates["region"] == base_candidates["region"]
              and written_candidates["source"] == base_candidates["source"],
              f"{written_candidates.get('ceiling')} "
              f"{written_candidates.get('solvent')}")
        check("the plan's block records only what the plan applied",
              written_candidates["consent"] == EXPECTED_CONSENT,
              f"{written_candidates.get('consent')}")
        written = json.loads((folder / "plan.json").read_text())
        before = json.loads((base / "plan.json").read_text())
        check("plan.json keeps the base-branch schema and its own pool",
              written["schema"] == before["schema"]
              and set(written) == set(before),
              f"{sorted(written)} {sorted(before)}")
        check("its pool record names each partner's own pool",
              written.get("pool") == {"A": {"source": "rigid"},
                                       "B": {"source": "rigid"}},
              f"{written.get('pool')}")


def test_propose_resolve_rewrites_a_base_set():
    print("\n#466: `propose --resolve` reads a base-branch set and writes the "
          "resolved copy the base branch wrote")
    import tempfile
    from pathlib import Path

    from support import fixtures as f

    base = Path(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _folder, _entries = _explore_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            None)
        (root / "set.json").write_bytes((base / "set.json").read_bytes())
        atoms = bench_pair_atoms(2.0)
        job = bench_job(root, "ec", "! XTB Opt", atoms)
        (job / "job.out").write_text(bench_out(atoms))
        (job / "job.xyz").write_text(bench_xyz(atoms))
        code, out, err = f.run_chemchi(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "propose", "--resolve", "ec", "--set", str(root / "set.json"),
             "--out", str(root / "ec.json")])
        check("the resolve exits 0", code == 0, f"{code} {(out + err)[-400:]}")
        check("the resolved copy is the bytes the base branch wrote",
              (root / "ec.json").is_file()
              and (root / "ec.json").read_bytes()
              == (base / "resolved_set.json").read_bytes(),
              f"{(root / 'ec.json').read_text()[:200]}"
              if (root / "ec.json").is_file() else "no ec.json")




def test_each_derived_record_round_trips_its_base_bytes():
    print("\n#467: every derived record reads a base-branch copy and writes "
          "it back byte for byte")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core import explore_shared
    from chemchi.core import explore_records as records

    base = Path(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        answer_raw = json.loads((base / "answer.json").read_text())
        kept = explore_shared.Kept(
            {explore_shared.set_signature(answer_raw.get("set"))}, {1})
        scan = tree / "scans" / "p1-0-5"
        scan.mkdir(parents=True)
        (scan / "answer.json").write_bytes((base / "answer.json").read_bytes())
        answer = records.read_answers(tree, kept)["p1-0-5"]
        records.write_answer(scan, answer)
        check("answer.json reads and writes back byte for byte",
              (scan / "answer.json").read_bytes()
              == (base / "answer.json").read_bytes(),
              f"{(scan / 'answer.json').read_text()[:200]}")
        (scan / "pass.json").write_bytes((base / "pass.json").read_bytes())
        pass_record = records.read_passes(tree, kept)[0][1]
        records.write_pass(scan, pass_record)
        check("pass.json reads and writes back byte for byte",
              (scan / "pass.json").read_bytes()
              == (base / "pass.json").read_bytes(),
              f"{(scan / 'pass.json').read_text()[:200]}")
        (scan / "saddle.json").write_bytes((base / "saddle.json").read_bytes())
        saddle = records.read_saddles(tree, kept)[0]
        records.write_saddle(tree, {"kind": "one-bond", "pose": 1,
                                    "bonds": [[0, 5]]}, saddle)
        check("saddle.json reads and writes back byte for byte",
              (scan / "saddle.json").read_bytes()
              == (base / "saddle.json").read_bytes(),
              f"{(scan / 'saddle.json').read_text()[:200]}")
        nested_raw = json.loads((base / "nested.json").read_text())
        nested_kept = explore_shared.Kept(
            {explore_shared.set_signature(item["set"])
             for item in nested_raw["attempts"]},
            {item["answer"] for item in nested_raw["attempts"]})
        (tree / "nested.json").write_bytes((base / "nested.json").read_bytes())
        attempts = records.read_nested(tree, nested_kept)
        records.write_nested(tree, attempts)
        check("nested.json reads and writes back byte for byte",
              (tree / "nested.json").read_bytes()
              == (base / "nested.json").read_bytes(),
              f"{(tree / 'nested.json').read_text()[:200]}")


SLOW_TESTS = []

TESTS = [
    "test_each_document_record_round_trips_its_base_bytes",
    "test_the_plan_rewrites_the_candidates_document_and_the_plan",
    "test_propose_resolve_rewrites_a_base_set",
    "test_each_derived_record_round_trips_its_base_bytes",
]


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
