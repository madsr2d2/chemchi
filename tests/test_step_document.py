"""A step's one document, `step.json`, and the identities its derived
sections name: a re-propose of another Candidate set drops the plan, so the
next `pot ts` replans from it; a refreshed conformer search drops the
reference, so the heights are measured from the new lowest conformer; the
same inputs keep both sections byte for byte."""
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _crest_copies_prepared,
    _finished_supplied_search,
    _one_molecule_flexible_folder,
    _prepare_crest,
    _propose_enumerate_one,
    _route_saddle,
    _with_prepared_crest,
    new_smiles_job,
    one_molecule_plan,
    plan_doc,
    reference_doc,
    run_chemchi,
    run_json,
    set_signature,
    step_doc,
)

# Acetaldehyde's keto-enol shifts: with the methyl carbon and the oxygen
# marked, each methyl H moves to the oxygen (three Candidates, one class);
# two formed bonds over all three heavy atoms admit three more beside them.
_NARROW = ("--max-form", "1", "--max-break", "1", "--max-changes", "2",
           "--atoms", "a0", "a2")
_WIDE = ("--max-form", "2", "--max-break", "1", "--max-changes", "3",
         "--atoms", "a0", "a1", "a2")


def _acetaldehyde(root):
    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True)
    made = new_smiles_job(folder, "CC=O", "partners/A")
    assert made[0] == 0, made
    return folder


def _plan_section(folder):
    """The plan section exactly as the step document's bytes hold it."""
    return json.dumps(step_doc(folder)["plan"], indent=1)


def _signatures(folder):
    return sorted(set_signature(item["changes"])
                  for item in step_doc(folder)["candidates"]["ranked"])


def test_a_re_propose_of_another_set_replans_from_it():
    print("\n#637: a re-propose with a wider and then a narrower set drops the "
          "plan, and the next plan grids exactly the new Candidates; the same "
          "set keeps the plan byte for byte")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _acetaldehyde(root)
        proposed = _propose_enumerate_one(folder, *_NARROW)
        planned = one_molecule_plan(root, folder)
        first = plan_doc(folder)
        check("the narrow set plans, naming its Candidates' signatures",
              proposed[0] == 0 and planned[0] == 0 and first is not None
              and sorted(first["candidates"]) == _signatures(folder)
              and first["grids"],
              f"{proposed[0]} {planned[0]} {(planned[1] + planned[2])[-300:]}")
        if first is None:
            return
        before = _plan_section(folder)
        again = _propose_enumerate_one(folder, *_NARROW)
        check("re-proposing the same set keeps the plan byte for byte",
              again[0] == 0 and _plan_section(folder) == before,
              f"{again[0]} {(again[1] + again[2])[-200:]}")

        wide = _propose_enumerate_one(folder, *_WIDE)
        wide_ranks = {item["rank"] for item in
                      step_doc(folder)["candidates"]["ranked"]}
        check("a wider set drops the plan",
              wide[0] == 0 and plan_doc(folder) is None
              and len(wide_ranks) > len(first["candidates"]),
              f"{wide[0]} {len(wide_ranks)} {(wide[1] + wide[2])[-200:]}")
        replanned = one_molecule_plan(root, folder, "--every-candidate")
        plan = plan_doc(folder) or {}
        check("the next plan names the wider set and grids every one of its "
              "Candidates",
              replanned[0] == 0
              and sorted(plan.get("candidates") or []) == _signatures(folder)
              and {grid["answer"] for grid in plan.get("grids") or []}
              == wide_ranks,
              f"{replanned[0]} {sorted({g['answer'] for g in plan.get('grids') or []})} "
              f"{(replanned[1] + replanned[2])[-300:]}")

        narrow = _propose_enumerate_one(folder, *_NARROW)
        narrow_sets = set(_signatures(folder))
        replanned = one_molecule_plan(root, folder, "--every-candidate")
        plan = plan_doc(folder) or {}
        check("a narrower set drops the plan, and the next one holds no grid "
              "of a Candidate the set no longer names",
              narrow[0] == 0 and replanned[0] == 0
              and {set_signature(grid["set"])
                   for grid in plan.get("grids") or []} == narrow_sets
              and set(plan.get("candidates") or []) == narrow_sets,
              f"{narrow[0]} {replanned[0]} {(replanned[1] + replanned[2])[-300:]}")


def test_a_step_drafted_from_another_steps_geometry_names_its_parent():
    print("\n#637: a step whose partner was drafted from a geometry in another "
          "step records that step and the species in its parent section")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        pot = Path(tmp) / "pot"
        first = _acetaldehyde(pot / "s1")
        proposed = _propose_enumerate_one(first, *_NARROW)
        second = pot / "s2" / "reaction"
        (second / "partners").mkdir(parents=True)
        drafted = run_chemchi(["--root", str(pot), "--liveness", "mtime",
                               "--no-cache", "new",
                               str(first / "partners" / "A" / "job.xyz"),
                               "--charge", "0", "--mult", "1", "--no-focus",
                               "--draft", str(second / "partners" / "A")])
        again = _propose_enumerate_one(second, *_NARROW)
        parent = step_doc(second).get("parent") or {}
        check("the first step has no parent",
              proposed[0] == 0 and step_doc(first)["parent"] is None,
              f"{proposed[0]} {step_doc(first).get('parent')}")
        check("the second step names the first and the partner's species",
              drafted[0] == 0 and again[0] == 0
              and parent.get("step") == "../../s1/reaction"
              and str(parent.get("species", "")).startswith("sp_"),
              f"{drafted[0]} {again[0]} {parent} {(again[1] + again[2])[-200:]}")


def test_a_refreshed_search_measures_the_heights_from_its_new_lowest():
    print("\n#637: --refresh-crest that lowers the lowest conformer measures "
          "the reference again, and pot status's heights follow it; a plan "
          "over the same search keeps the reference byte for byte")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        _prepare_crest(root, "A", lowest=-12.51, conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(crest), "--crest-ok", "A")
        first = reference_doc(folder) or {}
        check("the first plan measures the reference from pools/A's lowest",
              code == 0 and first.get("energy_eh") == -12.51,
              f"{code} {first} {(out + err)[-300:]}")
        atoms = read_xyz(folder / "partners" / "A" / "job.xyz")
        _route_saddle(folder, "p1-0-1", atoms, atoms, energy=-12.45,
                      height=None)

        held = json.dumps(step_doc(folder)["reference"])
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = one_molecule_plan(root, folder, "--crest",
                                               str(crest))
        check("a plan over the same search keeps the reference byte for byte",
              code == 0 and json.dumps(step_doc(folder)["reference"]) == held,
              f"{code} {(out + err)[-300:]}")

        _prepare_crest(root, "A", lowest=-12.60, conformers=2)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(crest), "--refresh-crest", "A",
                "--crest-ok", "A")
        second = reference_doc(folder) or {}
        check("the refreshed search's lower lowest is the new reference, under "
              "a new pool identity",
              code == 0 and second.get("energy_eh") == -12.60
              and second["partners"][0]["identity"]
              != first["partners"][0]["identity"],
              f"{code} {second} {(out + err)[-300:]}")
        code, status, err = run_json(["--root", str(root), "--liveness",
                                      "mtime", "--no-cache", "pot", "status",
                                      str(folder)])
        rows = [row for row in (status or {}).get("ranked") or []
                if row["scan"] == "p1-0-1"]
        rows += [row for group in ((status or {}).get("unranked") or {}).values()
                 for row in group if row["scan"] == "p1-0-1"]
        # Literal: (-12.45 - -12.60) Eh is 0.15 Eh, 393.83 kJ/mol.
        check("pot status measures the saddle's height from the new reference",
              code == 0 and len(rows) == 1
              and abs(rows[0]["height_kj"] - 0.15 * EH_TO_KJ_PER_MOL) < 1e-6
              and abs(rows[0]["height_kj"] - 393.83) < 0.01,
              f"{code} {rows} {err[-300:]}")


def _lower_first_frame(path, energy):
    """Rewrite the first frame's stated energy in a pool's frames file, as a
    search refreshed outside `pot ts` would leave it."""
    lines = path.read_text().splitlines(keepends=True)
    lines[1] = f"{energy:.6f}\n"
    path.write_text("".join(lines))


def _saddle_height(root, folder, scan):
    code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                  "--no-cache", "pot", "status", str(folder)])
    rows = [row for row in (status or {}).get("ranked") or []
            if row["scan"] == scan]
    rows += [row for group in ((status or {}).get("unranked") or {}).values()
             for row in group if row["scan"] == scan]
    return code, (rows[0]["height_kj"] if len(rows) == 1 else rows), err


def test_a_pool_changed_since_the_plan_is_no_reference_for_its_heights():
    print("\na pool whose frames changed since the plan measured the reference "
          "is not that reference's pool: pot status measures the heights from "
          "the pool as it stands, for a CREST pool and a supplied one, and "
          "writes nothing")
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    def crest(root, folder):
        _prepare_crest(root, "A", lowest=-12.51, conformers=2)
        with _with_prepared_crest(root, root / "prepared"):
            planned = one_molecule_plan(root, folder, "--crest",
                                        str(_crest_copies_prepared(root)),
                                        "--crest-ok", "A")
        return planned, folder / "pools" / "A" / "crest_conformers.xyz"

    def supplied(root, folder):
        source = _finished_supplied_search(root, folder, conformers=3,
                                           lowest=-12.51)
        planned = one_molecule_plan(root, folder, "--pool", str(source))
        return planned, folder / "pools" / "A" / "conformers.xyz"

    with tempfile.TemporaryDirectory() as tmp:
        for name, build in (("CREST", crest), ("supplied", supplied)):
            root = Path(tmp) / name
            folder = _one_molecule_flexible_folder(root)
            (code, out, err), frames = build(root, folder)
            check(f"the {name} pool's plan measures the reference at -12.51",
                  code == 0
                  and (reference_doc(folder) or {}).get("energy_eh") == -12.51,
                  f"{code} {reference_doc(folder)} {(out + err)[-300:]}")
            atoms = read_xyz(folder / "partners" / "A" / "job.xyz")
            # The height the route stores, 0.06 Eh above the reference.
            _route_saddle(folder, "p1-0-1", atoms, atoms, energy=-12.45,
                          height=157.5303)
            code, height, err = _saddle_height(root, folder, "p1-0-1")
            # Literal: (-12.45 - -12.51) Eh is 0.06 Eh, 157.53 kJ/mol.
            check(f"before the change the {name} pool's height is 157.53",
                  code == 0 and isinstance(height, float)
                  and abs(height - 157.53) < 0.01, f"{code} {height} {err}")
            held = step_doc(folder)
            _lower_first_frame(frames, -12.60)
            code, height, err = _saddle_height(root, folder, "p1-0-1")
            # Literal: (-12.45 - -12.60) Eh is 0.15 Eh, 393.83 kJ/mol.
            check(f"after the {name} pool's frames change, the height is "
                  "measured from its new lowest, 393.83",
                  code == 0 and isinstance(height, float)
                  and abs(height - 393.83) < 0.01, f"{code} {height} {err}")
            check(f"pot status writes nothing to the {name} step document",
                  step_doc(folder) == held)


BLACK_BOX_TESTS = [
    "test_a_re_propose_of_another_set_replans_from_it",
    "test_a_step_drafted_from_another_steps_geometry_names_its_parent",
]

SLOW_TESTS = []

# The refreshed-search test writes its saddle record with the package's own
# bond rule (`_route_saddle`), so it is internal.
TESTS = [
    *BLACK_BOX_TESTS,
    "test_a_refreshed_search_measures_the_heights_from_its_new_lowest",
    "test_a_pool_changed_since_the_plan_is_no_reference_for_its_heights",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
