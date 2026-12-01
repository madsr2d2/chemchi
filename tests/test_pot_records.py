"""The exploration's document records: every current kind round-trips, a base
copy of an older plan or request schema is refused, and the commands that
rewrite a record produce the same bytes as the base branch did."""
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
    step_doc,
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
    candidates_doc,
    drop_plan,
    plan_doc,
)

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "data", "records")


# The block the plan writes over the screened schema-2 fixture (literal, from
# the per-name plan rule): the fixture's own `--screen --solvent none` named
# the solvent; its recorded ceiling and finished docking mean the plan applied
# no default of either.
EXPECTED_CONSENT = {"supplied": ["solvent"], "defaults": ["ceiling"],
                    "unknown": ["bounds", "region", "starts"],
                    "crest_ok": []}


def _records():
    from chemchi.core import pot_records

    return pot_records


def test_each_document_record_round_trips_its_base_bytes():
    print("\nevery document record round-trips: the step document's sections, "
          "each written back from its reader, give its own bytes")
    import shutil
    import tempfile
    from pathlib import Path

    records = _records()
    base = Path(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        records.write_set(tmp / "set.json", records.read_set(base / "set.json"))
        check("set.json reads and writes back byte for byte",
              (tmp / "set.json").read_bytes() == (base / "set.json").read_bytes(),
              f"{(tmp / 'set.json').read_text()[:200]}")
        step = tmp / "step"
        step.mkdir()
        shutil.copyfile(base / "step.json", step / "step.json")
        (step / "pool").mkdir()
        records.write_candidates(step, records.read_candidates(step))
        records.write_plan(step, records.read_plan(step))
        records.write_reference(step, records.read_reference(step))
        records.write_provenance(step / "pool",
                                 records.read_provenance(step / "pool"))
        check("step.json's partners, Candidates, consent, plan, reference and "
              "pool record read and write back byte for byte",
              (step / "step.json").read_bytes()
              == (base / "step.json").read_bytes(),
              f"{(step / 'step.json').read_text()[:300]}")
        (tmp / "pool").mkdir()
        from chemchi.core import pool

        pool.write_pool(tmp / "pool", pool.read_pool(base))
        check("pool.json reads and writes back byte for byte",
              (tmp / "pool" / "pool.json").read_bytes()
              == (base / "pool.json").read_bytes(),
              f"{(tmp / 'pool' / 'pool.json').read_text()[:200]}")


def test_the_plan_rewrites_the_candidates_document_and_the_plan():
    print("\n#466: `explore --plan --starts N` reads a base-branch candidates "
          "document and writes every field back, its pool record now "
          "naming each partner")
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
            drop_plan(folder)
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("the plan tier exits 0", code == 0, f"{code} {(out + err)[-400:]}")
        written_candidates = candidates_doc(folder)
        base_candidates = candidates_doc(base)
        check("the step document is the current schema with no screen keys",
              step_doc(folder)["schema"] == 1
              and "open_shell" not in written_candidates
              and all("screen" not in candidate
                      and "energy_kj" not in partner
                      for candidate in written_candidates["candidates"]
                      for partner in written_candidates["partners"]),
              f"{(folder / 'step.json').read_text()[:200]}")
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
        written = plan_doc(folder)
        check("the plan names its Candidates and holds a grids list, and no "
              "removed scan keys",
              len(written["candidates"]) == 1
              and isinstance(written.get("grids"), list)
              and written["grids"]
              and not ({"scans", "nested_bound", "charged_skipped",
                        "charged_concerted"} & set(written)),
              f"{sorted(written)}")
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
             "pot", "propose", "--resolve", "ec", "--set", str(root / "set.json"),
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
          "it back, an old pass gaining the new start key")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core import pot_records as records

    base = Path(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        scan = tree / "scans" / "p1-0-5"
        scan.mkdir(parents=True)
        (scan / "answer.json").write_bytes((base / "answer.json").read_bytes())
        answer = records.read_answers(tree)["p1-0-5"]
        records.write_answer(scan, answer)
        check("answer.json reads and writes back byte for byte",
              (scan / "answer.json").read_bytes()
              == (base / "answer.json").read_bytes(),
              f"{(scan / 'answer.json').read_text()[:200]}")
        (scan / "pass.json").write_bytes((base / "pass.json").read_bytes())
        pass_record = records.read_passes(tree)[0][1]
        records.write_pass(scan, pass_record)
        written_pass = json.loads((scan / "pass.json").read_text())
        base_pass = json.loads((base / "pass.json").read_text())
        check("pass.json keeps its base fields and adds start=guess and attempt=1",
              {key: written_pass.get(key) for key in base_pass} == base_pass
              and written_pass.get("start") == "guess"
              and written_pass.get("attempt") == 1
              and list(written_pass) == [*base_pass, "start", "attempt"],
              f"{(scan / 'pass.json').read_text()[:200]}")
        (scan / "saddle.json").write_bytes((base / "saddle.json").read_bytes())
        saddle = records.read_saddles(tree)[0]
        records.write_saddle(tree, {"name": "p1-0-5"}, saddle)
        check("saddle.json reads and writes back byte for byte",
              (scan / "saddle.json").read_bytes()
              == (base / "saddle.json").read_bytes(),
              f"{(scan / 'saddle.json').read_text()[:200]}")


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
