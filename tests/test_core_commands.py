"""Core operations and job facts: bond rules, selections, edits, drafts,
the job model, xtb and CREST runs, input text, the pair session and the
environment file."""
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
    dock_poses,
    skill_body,
    BENCH_MAPPED_ETHANE_354,
    BRIDGE,
    CREST_CONFORMERS_XYZ,
    CREST_DONE_LOG,
    CREST_RUNNING_LOG,
    DIMER_QMXTB_INP,
    DIOL_XYZ,
    DONE,
    MODE_FREQS,
    MODE_VECTORS,
    SELECT_ATOMS,
    SET_TOP_KEYS,
    WATER_XYZ,
    XTB_OPT_LOG,
    _CH_COMPLEX,
    _CH_HYDRATE,
    _CONVERGED,
    _OPT_FREQ,
    _ROUTE_SCAN_XTB,
    _Tree,
    _candidate_shapes,
    _change_jobs,
    _count_passes,
    _crest_copies_prepared,
    _crest_job,
    _crest_plan,
    _crest_resume_standin,
    _displace_job,
    _distinct_ensemble,
    _dock_guest,
    _explore_entry,
    _explore_folder,
    _fake_orca,
    _finished_one_crest,
    _finished_supplied_search,
    _follows_pass_tree,
    _freqs,
    _given_reaction_route,
    _long_crest,
    _molecule_pool_atoms,
    _molecule_pool_document,
    _normal_modes,
    _one_molecule_flexible_folder,
    _one_molecule_image_document,
    _one_partner_draft,
    _opt,
    _plan_folder,
    _plan_one_flexible,
    _plan_two_flexible,
    _pool_atoms,
    _pool_document,
    _prepare_crest,
    _propose_enumerate,
    _propose_enumerate_one,
    _propose_mapped,
    _proton_entry,
    _route_env,
    _route_folder,
    _route_plan,
    _route_plan_run,
    _route_prepare,
    _bridged_h_atoms,
    _route_saddle,
    _route_table_folder,
    _route_ts,
    _runs_tree,
    _scan,
    _screen_folder,
    _set_changes,
    _settle,
    _skill_home,
    _skill_version_line,
    _terminal_free_probe,
    _until,
    _water_job,
    _with_prepared_crest,
    _write_installed_skill,
    _xtb_pool_atoms,
    bench_arm_entry,
    bench_arm_standins,
    bench_candidates_document,
    bench_irc10,
    bench_pair_at,
    bench_pair_atoms,
    bench_write_set,
    explore_route,
    feed_state,
    irc_tree,
    job_cycle,
    neb_tree,
    one_molecule_plan,
    one_molecule_rigid_folder,
    partner_drafts,
    report_job,
    route_xtb,
    run_json,
    run_chemchi,
    pair_dock_job,
    xtb_dock_job,
)


PROPANE_QMXTB_INP = '''! QM/XTB B97-3c Opt
%qmmm
  QMAtoms {0:2} end
  Charge_Total 0
  Mult_Total 1
end
* xyz 0 1
C   0.000  0.000  0.000
C   1.520  0.000  0.000
C   3.040  0.000  0.000
H  -0.363  1.028  0.000
H  -0.363 -0.514  0.890
H  -0.363 -0.514 -0.890
H   1.520  0.629  0.890
H   1.520  0.629 -0.890
H   3.403  1.028  0.000
H   3.403 -0.514  0.890
H   3.403 -0.514 -0.890
*
'''

import json
import os
import sys
import tempfile
from chemchi.core import explore_records as exrecords, explore_shared as exshared, explore_status as exstatus
from chemchi.core import explore_records
from chemchi.core import explore_kept as exkept

_JOBS_LIST_MODULES = ("chemchi.tui.jobslist", "chemchi.tui.jobtree")


SET_PARTNER_KEYS = ["label", "job", "smiles", "elements", "bonds"]


SET_CHANGE_KEYS = ["atoms", "classes", "kind"]


CANDIDATES_TOP_KEYS = ["schema", "partners", "bounds", "region", "source",
                       "solvent", "ceiling", "starts", "candidates",
                       "consent"]


CANDIDATES_CONSENT_KEYS = ["supplied", "defaults", "unknown", "crest_ok"]


CANDIDATES_BOUNDS_KEYS = ["max_form", "max_break", "max_changes"]


CANDIDATES_CANDIDATE_KEYS = ["rank", "changes", "products"]


CANDIDATES_PRODUCT_KEYS = ["smiles", "charge", "unpaired"]


def _oxalate_and_hydroxide():
    """The one-molecule partner #399's enumeration tests use: dimethyl
    oxalate's two equivalent ester arms with a hydroxide anion in the same
    job, explicit hydrogens and the SMILES's own atom order. The hydroxide's
    O8 is not bonded to either carbonyl carbon, so it can attack C2 or C4 and
    the two changes are symmetry images. The product keeps the anion's one
    charge, so the #404 rule keeps both images."""
    from rdkit import Chem

    smiles = "COC(=O)C(=O)OC.[OH-]"
    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    return {"label": "A", "job": "partners/A", "smiles": smiles,
            "elements": [atom.GetSymbol() for atom in molecule.GetAtoms()],
            "bonds": [[bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()]
                      for bond in molecule.GetBonds()]}


def _glycol_partner():
    """Ethylene glycol's dianion atoms and bonds, explicit hydrogens, in the
    SMILES's own atom order: O0-C1-C2-O3, then H4-H7. The two -1 charges keep
    the H-shift products, which a neutral glycol's #404 rule refuses."""
    from rdkit import Chem

    molecule = Chem.AddHs(Chem.MolFromSmiles("[O-]CC[O-]"))
    return {"label": "A", "job": "partners/A", "smiles": "[O-]CC[O-]",
            "elements": [atom.GetSymbol() for atom in molecule.GetAtoms()],
            "bonds": [[bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()]
                      for bond in molecule.GetBonds()]}


_RIGID_CHANGED_XTB = r'''#!/usr/bin/env python3
"""A stand-in xtb that changes member 2's bond graph: its first hydrogen is
moved 5 A away from its carbon."""
import os, sys
args = sys.argv[1:]
if "--version" in args:
    print("   * xtb version 6.7.0 (fake, rigid)")
    sys.exit(0)
if "--opt" in args:
    geometry = args[0]
    namespace = "xtbopt"
    if "--namespace" in args:
        namespace = args[args.index("--namespace") + 1]
    lines = open(geometry).read().splitlines()
    count = int(lines[0])
    atoms = [line.split() for line in lines[2:2 + count]]
    if os.path.basename(os.getcwd()) == "2":
        atoms[3][1] = str(float(atoms[3][1]) + 5.0)
    open(f"{namespace}.xtbopt.xyz", "w").write(
        f"{count}\nenergy: -20.0000000000 gnorm: 0.001\n"
        + "\n".join(" ".join(atom) for atom in atoms) + "\n")
    print("          :: TOTAL ENERGY  -20.0000000000 Eh", flush=True)
    print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
    print("normal termination of xtb", flush=True)
    sys.exit(0)
print("normal termination of xtb", flush=True)
'''


def _status_findings_folder(root):
    """A planned one-molecule folder where c2's grid waits and c1 and c3 have
    nothing to report: the #399 image document plus a plan whose one grid
    answers c2, with no grid folder behind it."""
    import json

    folder = root / "reaction"
    folder.mkdir()
    document = _one_molecule_image_document()
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    exrecords.write_plan(folder, {
        "schema": exshared.PLAN_SCHEMA, "solvent": None, "ceiling": 250.0,
        "starts": 2, "poses": [{"point": 1}],
        "grids": [{
            "name": "p1-g-test", "start": "p1", "answer": 2,
            "drivers": [[0, 5]],
            "axes": [{"atoms": [0, 5], "kind": "approach", "begin": 2.0,
                      "end": 1.82, "points": 2, "driver": 0}],
            "atoms": [0, 5], "changes": [], "consequences": [], "set": []}]})
    return folder, document


def test_the_jobs_list_modules_stay_terminal_free():
    print("\nthe jobs-list modules import without the terminal or graphics libraries")
    code, output = _terminal_free_probe(_JOBS_LIST_MODULES)
    lines = output.strip().splitlines()
    refused = [line for line in lines if line.startswith("IMPORT ")]
    check("every jobs-list module imports with the TUI's dependencies refused",
          code == 0 and output.strip().endswith("OK"),
          "; ".join(refused) or (lines[-1] if lines else ""))


def test_the_xtb_pool_numbers_poses_by_energy():
    print("\n#358: two xtb guest jobs read as one pool, by ascending energy, "
          "labelled guest N · structure M")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dock = root / "dock"
        xtb_dock_job(dock, 1, [(-41.0, _xtb_pool_atoms(1.0)),
                                (-40.99, _xtb_pool_atoms(2.0))])
        xtb_dock_job(dock, 2, [(-41.5, _xtb_pool_atoms(3.0)),
                                (-40.5, _xtb_pool_atoms(4.0))])
        poses = dock_poses(dock)
        check("the four poses are one list by ascending energy",
              [(pose.index, pose.label) for pose in poses] == [
                  (1, "guest 2 · structure 1"), (2, "guest 1 · structure 1"),
                  (3, "guest 1 · structure 2"), (4, "guest 2 · structure 2")],
              f"{[(p.index, p.label, p.energy_eh) for p in poses]}")
        check("the energies are the frames' own first field",
              [pose.energy_eh for pose in poses] == [-41.5, -41.0, -40.99, -40.5],
              f"{[p.energy_eh for p in poses]}")
        with _Tree() as t:
            # The pool answers --point by its pool number.
            xtb_dock_job(t.root / "dock", 1, [(-41.0, _xtb_pool_atoms(1.0)),
                                                (-40.99, _xtb_pool_atoms(2.0))])
            xtb_dock_job(t.root / "dock", 2, [(-41.5, _xtb_pool_atoms(3.0)),
                                                (-40.5, _xtb_pool_atoms(4.0))])
            code, doc, err = t.json("geom", str(t.root / "dock"), "--point", "2")
            check("--point 2 is guest 1's first structure",
                  code == 0 and doc is not None
                  and doc["atoms"][4] == ["O", 0.0, 0.0, 1.0],
                  f"{code} {doc} {err}")


def test_a_reacted_xtb_pose_is_never_a_start():
    print("\n#358: a reacted xtb pose is no start")
    import tempfile
    from pathlib import Path
    from chemchi.core import pool

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "reaction"
        entry = bench_arm_entry()
        bench_candidates_document(tree, entry)
        bench_write_set(tree, "c1", entry)
        dock = tree / "dock"
        # Two frames of one reacted pose (the carbons bonded, with no H2) and
        # one unreacted pose, the energies ordering them 1, 2, 3.
        pair_dock_job(dock, 1, 1, [(-41.0, bench_pair_atoms(1.20)),
                                (-40.9, bench_pair_atoms(1.20)),
                                (-40.8, bench_pair_at(2.0))])
        setdoc = explore_records.read_set(tree / "c1" / "set.json")
        poses = dock_poses(dock)
        starts = pool.shortlist(setdoc, poses)
        check("the reacted poses are not a start",
              [pose.index for pose in starts] == [3], f"{[p.index for p in starts]}")


def test_a_path_is_listed_and_drawn():
    print("\nan IRC path is listed by energies and drawn by geom/snapshot --point")
    import tempfile
    from pathlib import Path
    # One IRC fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        irc_tree(root / "irc")
        (root / "plain").mkdir()
        (root / "plain" / "job.inp").write_text(
            "! B97-3c SP\n* xyz 0 1\nH 0 0 0\nH 0 0 0.74\n*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "energies", "irc"])
        rows = doc["rows"] if doc else []
        first = rows[0] if rows else {}
        check("energies --json lists the path's points with their dE and monitors",
              code == 0 and doc is not None and doc["mode"] == "irc" and len(rows) == 6
              and {**first, "dE_kj_mol": round(first.get("dE_kj_mol", 0.0), 3)} == {
                  "point": -2, "label": "IRC backward 1", "energy_eh": -100.00239,
                  "dE_kj_mol": -6.276,
                  "monitors": {"B(O 0,H 1)": 0.94, "B(O 0,H 2)": 0.98}},
              f"{code} {doc} {err}")

        code, out, err = run_chemchi([*argv, "energies", "irc"])
        check("energies prints the path with ORCA's own dE, and says where dE is from",
              code == 0 and "IRC TS" in out and "dE from the TS" in out, out + err)

        code, out, err = run_chemchi([*argv, "geom", "irc", "--point", "1"])
        lines = out.split("\n")
        check("geom --point gives that point's geometry",
              code == 0 and len(lines) > 2 and "IRC forward 0" in lines[1]
              and lines[2].split()[-1] == "3.00000000", f"{code} {out} {err}")

        code, out, err = run_chemchi([*argv, "geom", "irc", "--point", "9"])
        check("a point off the path exits 2 with the range it does have",
              code == 2 and "not on the path (points -2 to 3)" in err, err)

        code, out, err = run_chemchi([*argv, "geom", "irc", "--point", "0", "--cycle", "1"])
        check("--point refuses to be combined with a cycle or a step",
              code == 2, f"{code} {out} {err}")

        code, out, err = run_chemchi([*argv, "geom", "plain", "--point", "0"])
        check("a job with no path refuses --point",
              code == 2 and "--point needs an IRC, an NEB or a finished CREST ensemble" in err, err)

        view = root / "p.txt"
        code, out, err = run_chemchi([*argv, "snapshot", "irc", "--point", "-2", "-o", str(view)])
        check("snapshot --point draws that point and names it",
              code == 0 and view.exists() and "IRC backward 1" in out, f"{code} {out} {err}")

        code, out, err = run_chemchi([*argv, "snapshot", "irc", "--point", "0", "--mode", "6",
                                   "-o", str(root / "q.txt")])
        check("snapshot --point refuses --mode", code == 2, f"{code} {out} {err}")


def test_an_neb_is_listed_and_drawn():
    print("\nan NEB path is listed by energies and drawn by geom, show and the TUI")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path
    # One NEB fixture, not two: the duplicate guard reads functions even when
    # they are private, and its rule is to import the other copy, not clone it.

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        neb_tree(root / "neb")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, doc, err = run_json([*argv, "energies", "neb"])
        rows = doc["rows"] if doc else []
        check("energies --json lists one row per image, in path order, "
              "dE from image 0 and CI on the latest row's image",
              doc is not None and doc["mode"] == "neb" and len(rows) == 4
              and [round(r["dE_kj_mol"], 4) for r in rows] == [0.0, 13.1275, 21.004, 5.251]
              and rows[2]["label"] == "NEB image 2 (CI)", f"{doc} {err}")

        code, out, err = run_chemchi([*argv, "geom", "neb", "--point", "2"])
        lines = out.split("\n")
        check("geom --point gives the image's own geometry",
              code == 0 and len(lines) > 2 and lines[2].split()[-1] == "2.00000000",
              f"{code} {out} {err}")

        code, out, err = run_chemchi([*argv, "show", "neb"])
        check("`show` prints where the NEB is and what barrier it has",
              "NEB        iteration 2 · climbing image 2 · E(CI)-E(0) +21.0 kJ/mol" in out,
              f"{code} {out} {err}")

        code, out, err = run_chemchi([*argv, "ls"])
        row = next((line for line in out.split("\n") if "neb" in line), "")
        check("the ls row carries the NEB's progress", "neb 2 CI2" in row, f"{code} {out} {err}")

        async def drive():
            from chemchi.tui.app import MonitorApp
            app = MonitorApp(root, liveness="mtime", notify_mode="off")
            async with app.run_test(size=(180, 50)) as pilot:
                chart = app.query_one("#chart")
                deadline = _time.monotonic() + 5
                while not (app.jobs and all(j.status_known for j in app.jobs)
                           and chart._points) and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                title = app.query_one("#geometry").border_title
                check("the chart is the NEB path and the pane follows the climbing image",
                      chart._mode == "neb" and title.endswith(
                          "· NEB image 2 (CI) · -99.992000 Eh · "
                          "+21.0 kJ/mol from image 0"),
                      f"{chart._mode} {title!r}")

        asyncio.run(drive())


def test_any_mode_is_drawn_and_described():
    print("\nsnapshot --mode draws any mode; freqs --mode names the atoms it moves")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_dir = root / "modes_all"
        job_dir.mkdir()
        (job_dir / "job.inp").write_text(_OPT_FREQ)
        (job_dir / "job.out").write_text(
            _opt(2, [-80.00, -80.10]) + _CONVERGED + "\n"
            + _freqs(MODE_FREQS) + _normal_modes(MODE_VECTORS) + DONE + "\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        view = root / "p.txt"
        code, out, err = run_chemchi([*argv, "snapshot", "modes_all", "--mode", "5",
                                   "-o", str(view), "--size", "60x20"])
        check("a real mode is drawn like an imaginary one, and named",
              code == 0 and view.exists()
              and out.strip().endswith("3 atoms, cycle 2, mode 5 at 90 deg"),
              f"{code} {out} {err}")
        code, out, err = run_chemchi([*argv, "snapshot", "modes_all", "--mode", "0",
                                   "-o", str(root / "q.txt")])
        check("a zero-frequency mode is refused, with what the job does have",
              code == 2 and "available: [3] imaginary; real: 5 modes, 4-8" in err, err)

        code, out, err = run_chemchi([*argv, "freqs", "modes_all", "--mode", "3"])
        lines = out.strip().split("\n")
        check("freqs --mode heads with the mode, then its atoms largest first",
              code == 0 and lines[0] == "mode 3  -150.00 cm-1 (imaginary), drawn on 3 atoms"
              and lines[1] == "  atom  el  relative"
              and lines[2:5] == ["     2  H       1.00", "     1  H       0.67", "     0  O       0.33"],
              f"{code} {out} {err}")
        code, doc, err = run_json([*argv, "freqs", "modes_all", "--mode", "3"])
        check("--json gives the same ranking to four decimals",
              doc is not None and doc["mode"] == {
                  "index": 3, "cm1": -150.0,
                  "atoms": [{"atom": 2, "element": "H", "relative": 1.0},
                            {"atom": 1, "element": "H", "relative": 0.6667},
                            {"atom": 0, "element": "O", "relative": 0.3333}],
                  "share": None},
              f"{code} {doc} {err}")
        code, out, err = run_chemchi([*argv, "freqs", "modes_all", "--mode", "5", "--top", "1"])
        lines = out.strip().split("\n")
        check("--top bounds the ranking",
              code == 0 and lines[2] == "     0  O       1.00" and lines[3].startswith("relative:"),
              f"{code} {out} {err}")
        code, out, err = run_chemchi([*argv, "freqs", "modes_all", "--mode", "0"])
        check("a mode the job does not have is refused naming the ones it does",
              code == 2 and "available: [3] imaginary" in err, err)
        code, out, err = run_chemchi([*argv, "freqs", "modes_all", "--top", "3"])
        check("--top without --mode is a usage error", code == 2 and "--top needs --mode" in err, err)
        code, out, err = run_chemchi([*argv, "freqs", "modes_all"])
        check("plain freqs is unchanged",
              code == 0 and "9 modes (3 zero, 1 imaginary)" in out and "lowest 5 real:" in out, out)


def test_the_other_commands_answer_boundedly():
    print("\nconv, energies, freqs, input, errors, tail")
    with _Tree() as t:
        code, out, err = t.run("conv", "opt_done")
        lines = out.strip().split("\n")
        check("conv: header, tolerances, one row per cycle, the legend",
              code == 0 and len(lines) == 2 + 3 + 1 and lines[-2].lstrip().startswith("3 "), out)
        check("with the met criteria starred in the text", lines[-2].count("*") == 5, lines[-2])
        code, doc, err = t.json("conv", "opt_done", "--last", "2")
        check("--last and --json: the latest cycles, each criterion with value, tol and ok",
              doc is not None and [r["cycle"] for r in doc["cycles"]] == [2, 3]
              and doc["cycles"][-1]["criteria"]["RMS grad"]["ok"] is True, f"{doc}")
        code, out, err = t.run("conv", "opt_done", "--max-lines", "3")
        check("and --max-lines holds there too", len(out.strip().split("\n")) == 3, out)

        code, doc, err = t.json("energies", "opt_done")
        check("energies of an optimization: one row per cycle, dE from the first",
              doc is not None and doc["mode"] == "opt" and len(doc["rows"]) == 3
              and abs(doc["rows"][-1]["dE_kj_mol"] - (-0.15 * 2625.4996394799)) < 1e-6, f"{doc}")
        code, out, err = t.run("energies", "scan_profile")
        lines = out.strip().split("\n")
        check("energies of a scan: a row per step with its coordinate, the maximum marked",
              code == 0 and len(lines) == 5 and "<- max" in lines[2] and "1.5" in lines[2], out)
        check("and a footer names the largest step-to-step change",
              lines[4] == "largest change between neighbouring steps: 1 -> 2, +26.25 kJ/mol")
        code, doc, err = t.json("energies", "scan_profile")
        top = max(doc["rows"], key=lambda r: r["energy_eh"]) if doc else {}
        check("and --json agrees with show's scan maximum",
              doc is not None and top.get("max") is True
              and abs(top["dE_first_kj_mol"] - t.json("show", "scan_profile")[1]["job"]["scan_max_kj_mol"]) < 1e-9,
              f"{doc}")

        code, out, err = t.run("freqs", "ts/final")
        check("freqs: the count, the imaginary mode with its index, then the lowest real",
              code == 0 and "4 modes (1 zero, 1 imaginary)" in out and "mode    1     -512.30" in out
              and "lowest 2 real" in out, out)
        code, doc, err = t.json("freqs", "ts/final", "--lowest", "1")
        check("--lowest bounds the real modes", doc is not None and len(doc["lowest_real"]) == 1
              and doc["lowest_real"][0]["cm1"] == 45.0, f"{doc}")
        code, out, err = t.run("freqs", "not_yet")
        check("no block yet says so", code == 0 and out.strip() == "no frequency block yet", out)
        code, out, err = t.run("freqs", "not_yet", "--max-lines", "0")
        check("and --max-lines does not cut that one line",
              code == 0 and out.strip() == "no frequency block yet", out)

        code, out, err = t.run("input", "ts/final")
        check("input: run types, spin and the coordinate file",
              code == 0 and "OptTS Freq" in out and "charge -1 · doublet" in out and "xyzfile start.xyz" in out, out)
        code, doc, err = t.json("input", "not_yet")
        check("and it works on a job with no output",
              code == 0 and doc is not None and doc["input"]["nprocs"] == 4 and doc["input"]["maxcore_mb"] == 2000,
              f"{doc} {err}")

        code, out, err = t.run("errors", "broken", "--context", "2")
        check("errors: the error line with its context, exit 1 for a failed job",
              code == 1 and "> ORCA finished by error termination in SCF" in out
              and "  line before the error 2" in out and "  Calling Command: mpirun ..." in out
              and "line before the error 1" in out and "some setup line" not in out, out)
        code, doc, err = t.json("errors", "broken", "--context", "0")
        check("--json counts them", doc is not None and doc["crash_count"] == 1 and doc["qm2_error_count"] == 0
              and doc["matches"][0]["before"] == [], f"{doc}")
        code, out, err = t.run("errors", "not_yet")
        check("no output is a usage error, not a crash", code == 2 and "no output yet" in err, err)

        code, out, err = t.run("tail", "opt_done", "-n", "2")
        check("tail -n: the last lines", out.split("\n")[:2] == ["------------", DONE], out)
        code, out, err = t.run("tail", "opt_done", "--grep", "FINAL SINGLE")
        check("tail --grep: the matching lines only", code == 0 and len(out.strip().split("\n")) == 3
              and all("FINAL SINGLE" in line for line in out.strip().split("\n")), out)
        code, out, err = t.run("tail", "opt_done", "--grep", "(")
        check("a bad pattern is a usage error", code == 2, err)

        code, out, err = t.run()
        check("bare `chemchi` without a terminal points to the commands instead of hanging in the TUI",
              code == 2 and "chemchi ls" in err, err)


def test_a_plateau_raises_no_event():
    print("\nevents: a live Job grown into a gradient plateau raises nothing")
    from pathlib import Path

    from chemchi.core.events import events
    from chemchi.core.liveness import Liveness
    from chemchi.core.parser import JobState
    from chemchi.core.report import build_report

    alive = Liveness(True, "test")

    def report(cycles):
        state = JobState(path=Path("/nonexistent"), stem="job")
        for n in range(1, cycles + 1):
            job_cycle(state, n)
            feed_state(state, """
          Energy change      -0.0000038757            0.0000050000      NO
          RMS gradient        0.0004500000            0.0001000000      NO
          MAX gradient        0.0025000000            0.0003000000      NO
          RMS step            0.0020825435            0.0020000000      NO
          MAX step            0.0192646101            0.0040000000      NO
""")
        return build_report(report_job(state, "! B97-3c Opt Freq\n* xyz 0 1\n*\n", alive))

    early, plateau = report(10), report(20)
    check("fewer than fifteen cycles and the plateau both read running",
          early.status == "running" and plateau.status == "running",
          f"{early.status} {plateau.status}")
    check("the grown log raises no event", events(early, plateau) == [],
          f"{events(early, plateau)}")


def test_v_cycles_the_three_representations():
    print("\nv cycles CPK -> vdW -> wireframe -> CPK in the pane")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.geometry import REPRESENTATIONS
    from chemchi.tui.app import MonitorApp, TextGeometry

    check("the pane offers VMD's three representations",
          TextGeometry.SUPPORTED == REPRESENTATIONS,
          f"{TextGeometry.SUPPORTED}")

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(120, 40)) as pilot:
            pane = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while ((not app.jobs or not all(job.status_known for job in app.jobs)
                    or pane.session.job is None) and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            pane.focus()
            seen = []
            for _ in range(3):
                await pilot.press("v")
                await pilot.pause(0.2)
                seen.append(pane.representation)
            check("v steps CPK -> vdW -> wireframe -> CPK",
                  seen == ["vdw", "wireframe", "cpk"], f"{seen}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_cell_size_comes_from_the_winsize():
    print("\nthe cell's pixel size comes from TIOCGWINSZ, or is None")
    import fcntl
    import pty
    import struct
    import tempfile
    import termios

    from chemchi.tui.app import _cell_pixels

    def size(fd, rows, cols, x_px, y_px):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, x_px, y_px))
        return _cell_pixels(fd)

    master, slave = pty.openpty()
    try:
        check("175x49 cells at 2975x1911 px is a 17x39 cell",
              size(slave, 49, 175, 2975, 1911) == (17, 39),
              f"{_cell_pixels(slave)}")
        check("zero pixel fields give no size, which reaches the fallback",
              size(slave, 49, 175, 0, 0) is None)
        check("fewer pixels than cells gives no zero-sized cell",
              size(slave, 49, 175, 100, 0) is None)
    finally:
        os.close(slave)
        os.close(master)

    with tempfile.TemporaryFile() as plain:
        check("a regular file has no winsize", _cell_pixels(plain.fileno()) is None)

    saved = sys.modules["fcntl"]
    sys.modules["fcntl"] = None
    try:
        check("without fcntl there is no size", _cell_pixels(0) is None)
    finally:
        sys.modules["fcntl"] = saved


def test_the_side_column_resizes():
    print("\n< and > resize the side column and the job name with it")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from textual.widgets.data_table import ColumnKey

    from chemchi.tui.app import SIDE_WIDTH_MIN, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(200, 55)) as pilot:
            side = app.query_one("#side")
            table = app.query_one("#job_table")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.2)
            table.focus()
            folder = lambda: [r for r in app.jobs_list.visible_rows
                              if r.folder == "long_label_directory"][0]

            check("the side column starts at 36 with a 21-cell job column, so the "
                  "long folder name is cut",
                  side.region.width == 36
                  and table.columns[ColumnKey("job")].width == 21
                  and folder().text.endswith("…"),
                  f"{side.region.width} {table.columns[ColumnKey('job')].width} "
                  f"{folder().text!r}")

            await pilot.press("greater_than_sign")
            await pilot.pause(0.1)
            check("> widens the side column and the job column together, "
                  "and the name is whole",
                  side.region.width == 40
                  and table.columns[ColumnKey("job")].width == 25
                  and folder().text == "▾ long_label_directory/",
                  f"{side.region.width} {table.columns[ColumnKey('job')].width} "
                  f"{folder().text!r}")

            await pilot.press("less_than_sign")
            await pilot.pause(0.1)
            check("< narrows it back", side.region.width == 36,
                  f"{side.region.width}")

            for _ in range(10):
                await pilot.press("less_than_sign")
            await pilot.pause(0.1)
            check("ten < stop at the 24-cell minimum",
                  side.region.width == SIDE_WIDTH_MIN, f"{side.region.width}")

            for _ in range(30):
                await pilot.press("greater_than_sign")
            await pilot.pause(0.1)
            check("thirty > stop at 72, the geometry keeping its 40",
                  side.region.width == 72
                  and table.columns[ColumnKey("job")].width == 57,
                  f"{side.region.width} {table.columns[ColumnKey('job')].width}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # One directory whose folder name is too long for the 21-cell column.
        # (`dir/task` would merge into `dir/task` and stay too long after `>`.)
        _water_job(root, "long_label_directory")
        asyncio.run(drive(root))


def test_a_step_computes_the_bonds_once():  # noqa: PLR0915
    print("\na + on an edit computes the bonds of the geometry it moves exactly once")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core import edit
    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)

            geometry.focus()
            await pilot.press("s")
            for _ in range(5):
                await pilot.press("backspace")
            await pilot.press(*"1 0 2")
            await pilot.press("enter")
            await pilot.pause(0.2)

            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)

            # The first + warms the caches the second one reuses.
            await pilot.press("plus")
            await pilot.pause(0.3)

            calls = []
            real_bonds = edit.bonds
            saved_cache = edit._PAIRS

            def counted(atoms):
                calls.append(atoms)
                return real_bonds(atoms)

            edit.bonds = counted
            try:
                await pilot.press("plus")
                await pilot.pause(0.3)
            finally:
                edit.bonds = real_bonds
                edit._PAIRS = saved_cache

            check("a second + computes the bonds of the geometry it moves once",
                  len(calls) == 1, f"{len(calls)} calls")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            _water_job(root, "water")
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def _g_draft_tree(root):
    """The qmx multilayer input and the water job beside it, for the G tests."""
    qmx = root / "qmx"
    qmx.mkdir(parents=True)
    atoms_text = "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in SELECT_ATOMS)
    (qmx / "job.inp").write_text(
        "! QM/XTB B97-3c\n%qmmm\n  QMAtoms {0:3} end\n  Charge_Total 0\n"
        "  Mult_Total 1\nend\n* xyz 0 1\n" + atoms_text + "*\n")
    _water_job(root, "water")


async def _write_draft_holding_read(app, pilot, root, hold_read_s):
    """Write the draft from the keywords prompt while the scan cannot read it:
    no public call holds a draft's read, so the scan is kept off until the
    draft is joined to the list with its own lock held. Returns the Job, its
    release timer and the clock the hold started."""
    import threading
    import time as _time

    from chemchi.core.job import Job

    while not app._scan_lock.acquire(blocking=False):
        await pilot.pause(0.05)
    try:
        await pilot.press("enter")
        await pilot.pause(0.2)
        draft = Job(root / "qmx_qm", "job", root)
        draft.lock.acquire()
        started = _time.monotonic()
        released = threading.Event()

        def release():
            draft.lock.release()
            released.set()

        timer = threading.Timer(float(hold_read_s), release)
        timer.released = released
        timer.start()
        app.jobs.append(draft)
        app.refresh_all()
    finally:
        app._scan_lock.release()
    return draft, timer, started


async def _drive_g_draft(root, hold_read_s=0):  # noqa: PLR0915
    """The G-on-a-draft sequence: a pending QM change, w's draft, then G on
    the water job. `hold_read_s` keeps the draft's full read off the scan for
    that many seconds, so the pending draft focus retries while another job is
    selected."""
    import time as _time

    from chemchi.shared import geometry_text
    from chemchi.tui.app import MonitorApp, ValuePrompt

    app = MonitorApp(root, liveness="mtime", notify_mode="off")
    async with app.run_test(size=(180, 50)) as pilot:
        pane = app.query_one("#geometry")
        await _settle(app, pilot)
        qmx_job = next(j for j in app.jobs if j.label == "qmx")
        app._select_label(qmx_job.label)
        opened = await _until(lambda: pane.session.job is qmx_job, 30, pilot)
        check("the qmx job's geometry is opened", opened, f"{pane.session.job}")
        seen = []
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        title = lambda: pane.border_title

        async def press(key):
            pane.focus()
            await pilot.press(key)
            await pilot.pause(0.2)

        await press("w")
        check("w with nothing previewed and no pending change says how to make one",
              "nothing to write: e, t or G makes a change first" in seen
              and not isinstance(app.screen, ValuePrompt),
              f"{seen!r} {app.screen!r}")

        pane.set_group(frozenset({7, 8, 9}))
        await press("G")
        check("G puts the group into the QM region and names the change in the title",
              pane.session.qm_change == (frozenset({0, 1, 2, 3}),
                                    frozenset({0, 1, 2, 3, 7, 8, 9}))
              and pane.session.qm_region(pane.session.job) == {0, 1, 2, 3, 7, 8, 9}
              and "QM 4 → 7 · w writes · esc drops" in title(),
              f"{pane.session.qm_change} {pane.session.qm_region(pane.session.job)} {title()!r}")

        await press("G")
        check("G again takes the group back out and drops the pending change",
              pane.session.qm_change is None, f"{pane.session.qm_change} {title()!r}")

        pane.set_group(frozenset())
        pane.set_selection((3,))
        await press("G")
        check("G takes the picks out of the region when they are all in it",
              pane.session.qm_change == (frozenset({0, 1, 2, 3}),
                                    frozenset({0, 1, 2})),
              f"{pane.session.qm_change}")

        await press("escape")
        check("escape drops the pending change and keeps the picks",
              pane.session.qm_change is None and pane.session.picks == (3,),
              f"{pane.session.qm_change} {pane.session.picks}")

        pane.set_selection((0, 1, 2, 3))
        await press("G")
        check("G refuses to leave the QM region empty and changes nothing",
              "the QM region would be empty" in seen
              and pane.session.qm_change is None,
              f"{seen!r} {pane.session.qm_change}")

        pane.set_selection(())
        pane.set_group(frozenset({7, 8, 9}))
        await press("G")
        # With the group and the picks cleared, the picture itself
        # must show the pending layer change -- not only the title.
        width, height = pane.content_size.width, pane.content_size.height
        atoms = pane.session.atoms_for(pane.session.job, pane.session.point)
        pane.set_group(frozenset())
        pane.set_selection(())
        drawn = pane.render().rows
        changed = geometry_text.render_dots(
            atoms, width, height, pane.view(), {0, 1, 2, 3, 7, 8, 9},
            pane._bonds_for(atoms)).cells()
        unchanged = geometry_text.render_dots(
            atoms, width, height, pane.view(), {0, 1, 2, 3},
            pane._bonds_for(atoms)).cells()
        check("G's pending layer change reaches the text renderer",
              drawn == changed and drawn != unchanged,
              f"{drawn == changed} {drawn != unchanged} {pane.session.qm_change}")
        await press("w")
        await pilot.pause(0.2)
        prompt = app.screen
        field = prompt.query_one("#value") if isinstance(prompt, ValuePrompt) else None
        if field is not None:
            field.value = str(root / "qmx_qm")
        await pilot.press("enter")
        await pilot.pause(0.2)
        # The keywords prompt is pre-filled from the source; enter accepts
        # it and writes the draft.
        timer = None
        draft = None
        if hold_read_s:
            draft, timer, started = await _write_draft_holding_read(
                app, pilot, root, hold_read_s)
        else:
            await pilot.press("enter")
            await pilot.pause(0.2)
            started = _time.monotonic()
        written = root / "qmx_qm" / "job.inp"
        text = written.read_text() if written.is_file() else "no input"
        check("w writes the pending QM change as a draft with the new QMAtoms",
              written.is_file() and "QMAtoms {0:3 7:9}" in text, text)
        draft_notices = [message for message in seen
                         if message.startswith("draft written: qmx_qm · ")]
        check("the draft's findings arrive as one notice naming the counts",
              len(draft_notices) == 1
              and "0 error(s), 2 warning(s)" in draft_notices[0]
              and not any("the QM boundary cuts 3 C-4 S" in message
                          for message in seen),
              f"{seen!r}")
        check("w clears the pending QM change",
              pane.session.qm_change is None, f"{pane.session.qm_change}")

        if hold_read_s:
            known = await _until(lambda: draft.status_known, 30, pilot)
            check("the draft has its cheap status while its read is held",
                  known, f"{draft.status_known}")
        try:
            # The written draft is shown; wait for the notice that says so,
            # and assert it arrived, before selecting another job: a focus
            # request still pending for the draft would pull the selection
            # back and leave the pane with no job to refuse the G.
            shown_draft = await _until(
                lambda: any("showing the draft qmx_qm" in message for message in seen),
                30, pilot)
            held = _time.monotonic() - started
            check("w's draft is shown before another job is selected",
                  shown_draft, f"{seen!r}")
            if hold_read_s:
                check("the draft's read was held back for the full 8 s",
                      held >= hold_read_s - 0.5, f"{held:.2f} s")

            app._select_label("water")
            # A pane still on qmx_qm would take the G and accept it.
            deadline = _time.monotonic() + 30
            while (pane.session.job is None or pane.session.job.label != "water") and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            check("the pane reaches the water job",
                  pane.session.job is not None and pane.session.job.label == "water",
                  f"{pane.session.job}")
            pane.set_selection((0,))
            await press("G")
            refusal = ("this input has no QMAtoms list: G changes the QM region of a "
                       "multilayer job")
            check("the refusal notice arrives", await _until(
                lambda: refusal in seen, 5, pilot), "")
            check("G on an input without a QMAtoms list refuses and changes nothing",
                  refusal in seen and pane.session.qm_change is None,
                  f"{seen!r} {pane.session.qm_change}")

            check("G wrote nothing into qmx",
                  sorted(os.listdir(root / "qmx")) == ["job.inp"],
                  f"{sorted(os.listdir(root / 'qmx'))}")
        finally:
            if timer is not None:
                # Release the hold only if the timer never did: once it has,
                # the lock may be the scan worker's, not the test's.
                timer.cancel()
                timer.join()
                if not timer.released.is_set():
                    draft.lock.release()


def test_g_moves_atoms_between_the_layers():
    print("\nG toggles the group or the picks between the QM region and the environment")
    import asyncio
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _g_draft_tree(root)
        asyncio.run(_drive_g_draft(root))


def test_g_refuses_after_a_slow_draft_read():
    print("\nthe draft's opening is waited for by name, not given up on (G refusal)")
    import asyncio
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _g_draft_tree(root)
        asyncio.run(_drive_g_draft(root, hold_read_s=8))


def test_escape_backs_out_one_step():
    print("\nescape backs out one step: the newest edit first, then the picks")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import GEOMETRY_BINDINGS, MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while not (app.jobs and all(j.status_known for j in app.jobs)) \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            # The opening is the newest-file Job now, so name the Job this
            # test edits; what the test asserts is unchanged.
            app._select_label("water")
            deadline = _time.monotonic() + 5
            while not (geometry.session.job is not None
                       and geometry.session.job.label == "water") \
                    and _time.monotonic() < deadline:
                await pilot.pause(0.05)
            title = lambda: geometry.border_title
            geometry.focus()

            await pilot.press("d")
            await pilot.pause(0.2)
            check("d is no longer a geometry key, and pressing it shows no distances",
                  not any(key == "d" or action == "toggle_distances"
                          for key, action, _ in GEOMETRY_BINDINGS)
                  and geometry.show_distances is False,
                  f"{GEOMETRY_BINDINGS} {geometry.show_distances}")

            async def pick(numbers):
                geometry.focus()
                await pilot.press("s")
                for _ in range(5):
                    await pilot.press("backspace")
                await pilot.press(*numbers)
                await pilot.press("enter")
                await pilot.pause(0.2)

            await pick("1 0 2")
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("with no edit escape clears the picks and the title",
                  geometry.session.picks == () and "angle" not in title(),
                  f"{geometry.session.picks} {title()!r}")

            await pick("1 0 2")
            await pilot.press("e")
            await pilot.press("enter")
            await pilot.pause(0.2)
            await pilot.press("plus")
            await pilot.pause(0.2)
            edited = bool(geometry.session.edits)
            await pilot.press("escape")
            await pilot.pause(0.2)
            kept = not geometry.session.edits and geometry.session.picks == (1, 0, 2)
            await pilot.press("escape")
            await pilot.pause(0.2)
            check("escape removes the live edit and keeps the picks, then clears them",
                  edited and kept and geometry.session.picks == (),
                  f"{edited} {kept} {geometry.session.picks} {title()!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_draft_writers_take_a_note():
    print("\nevery draft writer takes --note, written under the Provenance lines (#115)")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
        j = root / "j"
        j.mkdir()
        (j / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + G + "*\n")
        _displace_job(root)
        (root / "mol.xyz").write_text("3\n\n" + G)
        (root / "diol.xyz").write_text(DIOL_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def header(path):
            """The written input's lines up to its first keyword."""
            lines = Path(path).read_text().splitlines()
            return lines[:next(k for k, line in enumerate(lines) if line.startswith("! "))]

        code, out, err = run_chemchi([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "why", "--no-focus", "--draft", str(root / "a")])
        check("derive writes # why after the Provenance line and before the keywords",
              code == 0 and header(root / "a" / "job.inp")
              == ["# chemchi draft: j · input geometry", "# why"],
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "why\nand what for", "--no-focus",
                                   "--draft", str(root / "b")])
        check("a two-line TEXT becomes two comment lines",
              code == 0 and header(root / "b" / "job.inp")
              == ["# chemchi draft: j · input geometry", "# why", "# and what for"],
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([*argv, "new", str(root / "mol.xyz"), "--charge", "0",
                                   "--mult", "1", "--note", "why", "--no-focus",
                                   "--draft", str(root / "c")])
        check("new writes the Note after its own Provenance line",
              code == 0 and header(root / "c" / "job.inp")
              == [f"# chemchi new: {root / 'mol.xyz'}", "# why"],
              f"{code} {(out + err)!r} {header(root / 'c' / 'job.inp')!r}")

        code, out, err = run_chemchi([*argv, "edit", "j", "--set-distance", "0", "1", "1.5",
                                   "--note", "why", "--no-focus", "--draft", str(root / "d")])
        check("edit --draft writes it too",
              code == 0 and header(root / "d" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'd' / 'job.inp')!r}")

        run_chemchi([*argv, "new", str(root / "diol.xyz"), "--charge", "0", "--mult", "1",
                  "--draft", str(root / "diol"), "--no-focus"])
        code, out, err = run_chemchi([*argv, "build", "diol", "--at", "1", "7",
                                   "--fragment", BRIDGE, "--note", "why", "--no-focus",
                                   "--draft", str(root / "e")])
        check("build --draft writes it too",
              code == 0 and header(root / "e" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'e' / 'job.inp')!r}")

        code, out, err = run_chemchi([*argv, "displace", "modes_all", "--mode", "3",
                                   "--note", "why", "--draft", str(root / "f")])
        check("displace --draft writes it too",
              code == 0 and header(root / "f" / "job.inp")[-1] == "# why",
              f"{code} {(out + err)!r} {header(root / 'f' / 'job.inp')!r}")

        counts = {}
        for name in ("derive", "new", "edit", "build", "displace"):
            help_code, help_out, _ = run_chemchi([name, "--help"])
            counts[name] = help_out.count("--note") if help_code == 0 else -1
        check("all five writers' --help names --note",
              all(count > 0 for count in counts.values()), f"{counts}")

        src = Path(__file__).resolve().parents[1] / "src" / "chemchi"
        defining = sorted(str(path.relative_to(src)) for path in src.rglob("*.py")
                          if '"--note"' in path.read_text())
        check("--note is defined once, where --draft is defined",
              defining == ["cli/commands/_shared.py"], f"{defining}")


def test_note_refusals():
    print("\n--note is refused where no draft carries it, writing nothing (#115)")
    import tempfile
    from pathlib import Path

    G = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    BODY = "! B97-3c Opt\n* xyz 0 1\n" + G + "*\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        j = root / "j"
        j.mkdir()
        (j / "job.inp").write_text(BODY)
        (root / "mol.xyz").write_text("3\n\n" + G)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        def refuses(label, extra, target):
            code, out, err = run_chemchi([*argv, *extra])
            check(label, code == 2 and not Path(target).exists()
                  and (j / "job.inp").read_text() == BODY,
                  f"{code} {out!r} {err!r}")

        refuses("derive --note with --replace is refused",
                ["derive", "j", "--replace", "--yes", "--note", "why", "--no-focus"],
                root / "j" / "job.inp.bak")
        refuses("edit --note with --replace is refused",
                ["edit", "j", "--set-distance", "0", "1", "1.5", "--replace", "--yes",
                 "--note", "why", "--no-focus"], root / "j" / "job.inp.bak")
        code, out, err = run_chemchi([*argv, "derive", "j", "--crest", "ancopt", "--method",
                                   "gfn2", "--note", "why", "--no-focus", "--draft",
                                   str(root / "c")])
        check("derive --note with --crest is refused and writes nothing",
              code == 2 and not (root / "c").exists() and "note" in err,
              f"{code} {out!r} {err!r}")
        refuses("edit --note with -o (no --draft) is refused",
                ["edit", "j", "--set-distance", "0", "1", "1.5", "-o", str(root / "x.xyz"),
                 "--note", "why"], root / "x.xyz")
        refuses("build --note with -o (no --draft) is refused",
                ["build", "j", "--at", "0", "--fragment", "[*:1]C", "-o", str(root / "y.xyz"),
                 "--note", "why"], root / "y.xyz")
        refuses("displace --note with no --draft is refused",
                ["displace", "j", "--mode", "1", "--note", "why"], root / "j" / "job.inp.bak")
        code, out, err = run_chemchi([*argv, "derive", "j", "--keywords", "! B97-3c Freq",
                                   "--note", "   ", "--no-focus", "--draft", str(root / "z")])
        check("a whitespace-only TEXT is refused as an empty --keywords is",
              code == 2 and not (root / "z").exists() and "note is empty" in err,
              f"{code} {out!r} {err!r}")
        code, out, err = run_chemchi([*argv, "new", str(root / "mol.xyz"), "--charge", "0",
                                   "--mult", "1", "--note", "", "--no-focus",
                                   "--draft", str(root / "w")])
        check("an empty TEXT is refused by new too",
              code == 2 and not (root / "w").exists() and "note is empty" in err,
              f"{code} {out!r} {err!r}")


def test_single_point_leaves_no_dangling_block():
    print("\nderive --single-point: a nested block goes whole, tail and all")
    import tempfile
    from pathlib import Path

    G = ("* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "scan"
        src.mkdir()
        (src / "job.inp").write_text(
            "! XTB Opt\n%maxcore 4000\n%geom\n  MaxIter 200\n  Scan\n"
            "    B 0 1 = 1.0, 2.0, 30\n  end\nend\n" + G)
        (src / "job.out").write_text(_scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)]))
        nested = root / "nested"
        nested.mkdir()
        (nested / "job.inp").write_text(
            "! XTB Opt\n%neb\n  NEB_End_XYZFile \"e.xyz\"\n  NImages\n  end\n  NImages 8\nend\n"
            "%irc\n  InitHess Read\n  inner\n  end\n  MaxIter 5\nend\n" + G)
        (nested / "job.out").write_text("")
        after = root / "after"
        after.mkdir()
        (after / "job.inp").write_text("! XTB Opt\n" + G
                                       + "%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n")
        (after / "job.out").write_text("")
        opener = root / "opener"
        opener.mkdir()
        (opener / "job.inp").write_text(
            "! XTB Opt\n%geom Constraints {B 0 1 C} end\n  MaxIter 100\nend\n"
            "%neb NEB_End_XYZFile \"e.xyz\" end\n%maxcore 4000\n" + G)
        (opener / "job.out").write_text("")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([
            *argv, "derive", "scan", "--step", "3", "--single-point",
            "--keywords", "! XTB Freq ALPB(water)", "--no-focus", "--draft", str(root / "sp")])
        written = (root / "sp" / "job.inp").read_text()
        blocked = written.split("! ", 1)[1].split("\n", 1)[1].split("*", 1)[0]
        check("a %geom that nests a Scan leaves %maxcore and nothing else of a block",
              code == 0 and "%maxcore 4000" in blocked
              and "MaxIter" not in blocked and "end" not in blocked,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "nested", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "nested_sp")])
        written = (root / "nested_sp" / "job.inp").read_text()
        check("a %neb and an %irc that each nest an inner end leave nothing of either",
              code == 0 and "NImages 8" not in written and "MaxIter 5" not in written
              and "%neb" not in written and "%irc" not in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "opener", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "opener_sp")])
        written = (root / "opener_sp" / "job.inp").read_text()
        blocked = written.split("! ", 1)[1].split("\n", 1)[1].split("*", 1)[0]
        check("an end on the opener line that closes a list leaves no tail of its block, "
              "and a one-line %neb ... end goes alone",
              code == 0 and blocked == "%maxcore 4000\n",
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "after", "--single-point", "--keywords", "! XTB",
            "--no-focus", "--draft", str(root / "after_sp")])
        written = (root / "after_sp" / "job.inp").read_text()
        check("a %geom after the geometry line that nests a Scan goes whole",
              code == 0 and "%geom" not in written and "MaxIter 9" not in written,
              f"{code} {out!r} {err!r} {written!r}")


def test_boundary_hydrogens_are_one_warning():
    print("\ncheck: every bond to hydrogen the QM boundary cuts is one warning")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "dimer"
        d.mkdir()
        (d / "job.inp").write_text(DIMER_QMXTB_INP.replace("QMAtoms {0:2}", "QMAtoms {0}"))
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "dimer"])
        boundary = [] if doc is None else [w for w in doc["warnings"]
                                           if w["code"] == "qm_boundary_h"]
        check("the two O-H bonds crossing the boundary make one finding, not two",
              code == 0 and len(boundary) == 1, f"{code} {doc} {err}")
        check("and it lists both pairs with their distances",
              len(boundary) == 1 and boundary[0]["message"] ==
              "2 bonds to hydrogen cross the QM boundary: "
              "0 O-1 H (0.96 Å), 0 O-2 H (0.96 Å)",
              f"{boundary}")

        p = root / "propane"
        p.mkdir()
        (p / "job.inp").write_text(PROPANE_QMXTB_INP)
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "check", "propane"])
        boundary = [] if doc is None else [w for w in doc["warnings"]
                                           if w["code"] == "qm_boundary_h"]
        check("a longer boundary is still one finding, and the message counts the rest",
              code == 0 and len(boundary) == 1 and boundary[0]["message"] ==
              "8 bonds to hydrogen cross the QM boundary: "
              "0 C-3 H (1.09 Å), 0 C-4 H (1.09 Å), 0 C-5 H (1.09 Å), "
              "1 C-6 H (1.09 Å), 1 C-7 H (1.09 Å), 2 C-8 H (1.09 Å) and 2 more",
              f"{code} {boundary} {err}")


def test_the_env_file_is_found_above_the_root():
    print("\n#332: the nearest .chemchi.env at or above the root is the one read")
    import tempfile
    from pathlib import Path

    from chemchi.cli.commands._shared import Common, root_environment
    from chemchi.core import envfile

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_env_above_") as tmp:
        root = Path(tmp)
        project = root / "project"
        reaction = project / "reaction"
        reaction.mkdir(parents=True)
        check("no file anywhere above: find is None",
              envfile.find(reaction) is None, f"{envfile.find(reaction)}")
        (project / ".chemchi.env").write_text("XTBEXE=/project/xtb\n")
        check("a file above the root is found (#332)",
              envfile.find(reaction) == project / ".chemchi.env",
              f"{envfile.find(reaction)}")
        check("the commands that are not `run` read the same file",
              root_environment(Common(reaction, "process", 1800, False, None))[0]
              == project / ".chemchi.env",
              f"{root_environment(Common(reaction, 'process', 1800, False, None))[0]}")
        (reaction / ".chemchi.env").write_text("XTBEXE=/reaction/xtb\n")
        check("the nearest file wins",
              envfile.find(reaction) == reaction / ".chemchi.env",
              f"{envfile.find(reaction)}")
        (reaction / ".chemchi.env").unlink()

        fake_orca = _fake_orca(root / "orca_bin")
        job = reaction / "job"
        job.mkdir()
        (job / "job.inp").write_text(
            "# FAKE_DONE\n! B97-3c Opt\n* xyz 0 1\n"
            "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        code, out, err = run_chemchi(["--root", str(reaction), "--liveness", "process",
                                   "--no-cache", "run", "job", "--local",
                                   "--settle", "0.5", "--no-focus",
                                   "--orca", str(fake_orca), "--dry-run"])
        check("a command run from inside the reaction folder reads the project's file",
              code == 0 and f"env file: {project / '.chemchi.env'}" in out,
              f"{code} {out!r} {err!r}")


def test_every_command_module_is_registered():
    print("\nevery command module is in the registration list, and every listed command has a parser")
    import importlib
    import pkgutil

    from chemchi.cli import build_parser, subcommands
    from chemchi.cli import commands as package
    from chemchi.cli.commands._shared import Command

    registered = [cmd.name for cmd in package.COMMANDS]
    modules = {}
    undeclared = []
    for info in pkgutil.iter_modules(package.__path__):
        # A command module is told from a shared one by its name: a shared
        # module's starts with an underscore, so no hand-kept list can drift.
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{package.__name__}.{info.name}")
        command = getattr(module, "COMMAND", None)
        if isinstance(command, Command):
            modules[info.name] = command.name
        else:
            undeclared.append(info.name)
    check("every command module declares its command", not undeclared,
          f"no COMMAND in {sorted(undeclared)}")
    check("every command module is in the registration list",
          set(modules.values()) <= set(registered),
          f"missing {sorted(set(modules.values()) - set(registered))}")
    check("every registered command has a module of its own",
          set(registered) <= set(modules.values()),
          f"no module for {sorted(set(registered) - set(modules.values()))}")
    parsers = subcommands(build_parser())
    check("every listed command has a parser",
          set(registered) <= set(parsers),
          f"no parser for {sorted(set(registered) - set(parsers))}")


def test_the_project_copy_is_found_walking_up_and_the_user_copy_once():
    print("\n#136: a project copy is found walking up from --root, and the user "
          "copy is reported once")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "chemchi",
                               version="0.0.1")
        project = base / "project"
        project_copy = _write_installed_skill(
            project / ".claude" / "skills" / "chemchi", version="0.0.2")
        deep = project / "work" / "deeper"
        deep.mkdir(parents=True)
        user_line = _skill_version_line("~/.claude/skills/chemchi", "0.0.1")
        project_line = _skill_version_line(str(project_copy), "0.0.2")
        with _skill_home(home, base / "state_project"):
            code, out, err = run_chemchi(["--root", str(deep), "ls"])
        check("the project copy found walking up warns with its own path",
              project_line in err, err)
        check("both copies warn, the user copy first",
              user_line in err and err.index(user_line) < err.index(project_line),
              err)
        check("the user copy is named once, not once per copy",
              err.count(user_line) == 1, err)

        work = home / "work"
        work.mkdir()
        with _skill_home(home, base / "state_same"):
            code, out, err = run_chemchi(["--root", str(work), "ls"])
        check("a project walk that meets the user copy reports it once",
              err.count(user_line) == 1 and err.count("chemchi: warning:") == 1,
              err)


def test_the_line_is_printed_once_a_day():
    print("\n#136: a copy warns once that day and again when the day changes")
    import tempfile
    from pathlib import Path

    from chemchi.shared import skillcheck as skill_check
    from chemchi import __version__

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        root = home / "tree"
        root.mkdir()
        _write_installed_skill(home / ".claude" / "skills" / "chemchi", version="0.0.1")
        with _skill_home(home, base / "state"):
            code, out, first = run_chemchi(["--root", str(root), "ls"])
            code, out, second = run_chemchi(["--root", str(root), "ls"])
            check("the first command prints the line", _skill_version_line(
                "~/.claude/skills/chemchi", "0.0.1") in first, first)
            check("the second command that day prints nothing", second == "", second)

            _write_installed_skill(home / ".claude" / "skills" / "chemchi",
                                   version="0.0.2")
            code, out, changed = run_chemchi(["--root", str(root), "ls"])
            check("a changed line prints again the same day",
                  _skill_version_line("~/.claude/skills/chemchi", "0.0.2") in changed,
                  changed)

            real_today = skill_check._today
            skill_check._today = lambda: "2999-01-01"
            try:
                code, out, tomorrow = run_chemchi(["--root", str(root), "ls"])
            finally:
                skill_check._today = real_today
            check("after the cache's day moves on the line prints again",
                  _skill_version_line("~/.claude/skills/chemchi", "0.0.2")
                  in tomorrow, f"{tomorrow!r} (chemchi {__version__})")


def test_xtb_and_crest_runs_are_jobs():
    print("\ndiscover, resolution and the TUI find xtb and CREST runs")
    import tempfile
    from pathlib import Path
    from chemchi.core.discovery import discover
    from chemchi.core.job import Job

    labels = ["crest_done", "crest_killed", "mixed/fast", "mixed/job",
              "notrun", "orca", "xtb_slurm"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        root.mkdir()
        _runs_tree(root)
        refs = discover(root)
        check("discover labels every ORCA, xtb and CREST job",
              [r.label for r in refs] == labels, f"{[r.label for r in refs]}")
        check("each ref carries its program and its log",
              {r.label: (r.program, r.log) for r in refs} == {
                  "crest_done": ("crest", "crest.out"),
                  "crest_killed": ("crest", "crest.out"),
                  "mixed/fast": ("xtb", "run.log"),
                  "mixed/job": ("orca", None),
                  "notrun": ("crest", None),
                  "orca": ("orca", None),
                  "xtb_slurm": ("xtb", "slurm-7.out")},
              f"{ {r.label: (r.program, r.log) for r in refs} }")
        check("a CREST run's scratch directory is not entered",
              not any("MDFILES" in r.label for r in refs))

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
            code, out, err = run_chemchi(
                [*args, "show", str(root / "xtb_slurm" / "slurm-7.out")])
            check("a run's log path resolves and names the run",
                  code == 0 and out.splitlines()[:1] == ["xtb_slurm"],
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = run_chemchi([*args, "show", str(root / "crest_done")])
            check("a CREST run resolves by its directory",
                  code == 0 and out.splitlines()[:1] == ["crest_done"],
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = run_chemchi([*args, "show", str(root / "mixed")])
            check("a directory holding two programs' jobs is refused with both files",
                  code == 2 and "job.inp" in err and "run.log" in err,
                  f"{code} {out[:200]} {err[:200]}")
            code, out, err = run_chemchi([*args, "show", "fast"])
            check("a run is reachable by its label alone",
                  code == 0 and out.splitlines()[:1] == ["mixed/fast"],
                  f"{code} {out[:200]} {err[:200]}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved

        job = Job.from_ref(next(r for r in refs if r.label == "xtb_slurm"), root)
        job.set_log("other.out")
        check("rediscovery can point a run at a log found later",
              job.state.log_name == "other.out" and job.state.offset == 0,
              f"{job.state.log_name} {job.state.offset}")


def test_xtb_and_crest_processes_are_seen():
    print("\nxtb and crest processes count as alive, for their own program only")
    import tempfile
    from pathlib import Path
    from chemchi.core.liveness import (
        Liveness, ProcessProbe, _looks_finished, lookup, program_of, programs_from,
    )

    names = ("orca", "orca_scf_mpi", "xtb", "crest", "chemchi", "xtb_helper")
    check("a process name says which program it is, or none",
          [program_of(n) for n in names] == ["orca", "orca", "xtb", "crest", None, None],
          f"{[program_of(n) for n in names]}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        P, Q = root / "p", root / "q"
        P.mkdir()
        Q.mkdir()
        entries = [("crest", P, 1.0, []), ("orca_scf", Q, 2.0, []), ("xtb", Q, 3.0, [])]
        check("a directory maps to the programs with a process there",
              programs_from(entries) == {P: frozenset({"crest"}),
                                         Q: frozenset({"orca", "xtb"})},
              f"{programs_from(entries)}")

        probe = ProcessProbe()
        snap = {P: Liveness(True, "process", programs=frozenset({"crest"}))}
        check("a process of another program does not keep this job alive",
              lookup(snap, probe, P, "job", program="orca").alive is False
              and lookup(snap, probe, P, "crest", program="crest").alive is True,
              f"{lookup(snap, probe, P, 'job', program='orca')} "
              f"{lookup(snap, probe, P, 'crest', program='crest')}")

        check("a source that cannot name the program answers for all",
              lookup({P: Liveness(True, "slurm")}, probe, P, program="xtb").alive is True,
              f"{lookup({P: Liveness(True, 'slurm')}, probe, P, program='xtb')}")

        (P / "crest.out").write_text(" CREST terminated normally.\n")
        crest_done = _looks_finished(P)
        (P / "crest.out").write_text("abnormal termination of xtb\n")
        xtb_failed = _looks_finished(P)
        (P / "crest.out").write_text("normal termination of xtb\n")
        xtb_done = _looks_finished(P)
        check("any of the three programs' termination lines counts as finished",
              crest_done is True and xtb_failed is False and xtb_done is True,
              f"{crest_done} {xtb_failed} {xtb_done}")


def test_a_crest_ensemble_is_a_path():
    print("\na finished CREST ensemble is a path: energies, geom --point and the footer")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, doc, err = run_json([*argv, "energies", "crest_done"])
            rows = doc["rows"] if doc else []
            check("energies --json lists one conformer per frame, dE from the lowest",
                  code == 0 and doc is not None and doc["mode"] == "ensemble"
                  and [r["point"] for r in rows] == [1, 2, 3]
                  and all(abs(r["dE_kj_mol"] - want) < 1e-3
                          for r, want in zip(rows, [0.0, 6.1437, 19.2712])),
                  f"{code} {doc} {err}")

            code, out, err = run_chemchi([*argv, "energies", "crest_done"])
            check("the text footer says the dE is from the lowest conformer",
                  code == 0 and out.splitlines()[-1] == "dE from the lowest conformer",
                  f"{code} {out!r} {err!r}")

            code, doc, err = run_json([*argv, "geom", "crest_done", "--point", "2"])
            point = doc["point"] if doc else {}
            atoms = doc["atoms"] if doc else []
            code2, out, err2 = run_chemchi([*argv, "geom", "crest_done", "--point", "2"])
            check("geom --point gives that conformer's geometry and names it",
                  code == 0 and point.get("energy_eh") == -12.51
                  and point.get("source") == "crest_conformers.xyz"
                  and len(atoms) == 3 and atoms[0] == ["O", 0.0, 0.0, 0.1]
                  and code2 == 0 and "conformer 2" in out.split("\n")[1],
                  f"{code} {doc} {err} {code2} {out!r} {err2}")

            code, doc, err = run_json([*argv, "energies", "crest_killed"])
            rows = doc["rows"] if doc else None
            code2, out, err2 = run_chemchi([*argv, "geom", "crest_killed", "--point", "1"])
            check("a killed CREST run is not a result: mode opt, no rows, --point refused",
                  code == 0 and doc is not None and doc["mode"] == "opt" and rows == []
                  and code2 == 2 and "finished CREST ensemble" in err2,
                  f"{code} {doc} {err} {code2} {out!r} {err2}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_cli_refuses_a_running_crest_ensemble():
    print("\nthe CLI reports nothing for a running CREST search's conformers")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        d = root / "crest_running"
        d.mkdir(parents=True)
        (d / "crest.out").write_text(CREST_RUNNING_LOG)
        (d / "mol.xyz").write_text(WATER_XYZ)
        (d / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            code, doc, err = run_json([*argv, "energies", "crest_running"])
            rows = doc["rows"] if doc else None
            code2, out, err2 = run_chemchi([*argv, "geom", "crest_running", "--point", "2"])
            code3, out3, err3 = run_chemchi([*argv, "show", "crest_running"])
            check("energies keeps telling a running run's story, with no rows",
                  code == 0 and doc is not None and doc["mode"] == "opt" and rows == [],
                  f"{code} {doc} {err}")
            check("geom --point refuses the running ensemble",
                  code2 == 2
                  and "--point needs an IRC, an NEB or a finished CREST ensemble" in err2,
                  f"{code2} {out!r} {err2!r}")
            check("show reports the search's progress, not a result",
                  code3 == 0 and "CREST      MTD iteration 2 · 2/6 MTDs" in out3,
                  f"{code3} {out3!r} {err3!r}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_ordinary_commands_answer_for_every_program():
    print("\nORCA-only commands refuse another program's run; the rest answer for it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "runs"
        _runs_tree(root)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        saved = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
        try:
            # `run` and `stop` have their own path for an xtb or CREST job:
            # with no job file they answer rather than refuse as ORCA-only.
            refused = {command: run_chemchi([*argv, command, "xtb_slurm"])
                       for command in ("check", "input", "errors")}
            run = run_chemchi([*argv, "run", "xtb_slurm"])
            stop = run_chemchi([*argv, "stop", "xtb_slurm"])
            check("check, input and errors still refuse an xtb run; run and stop "
                  "answer for it from its log alone",
                  all(code == 2 and "is a xtb job" in err
                      for code, _out, err in refused.values())
                  and run[0] == 2
                  and "has no slurm-7.xtb job file: chemchi writes no xtb jobs; "
                      "chemchi derive --crest ancopt writes a CREST optimization" in run[2]
                  and stop[0] == 2 and "is not running: no xtb in" in stop[2],
                  f"{ {c: (r[0], r[2][:120]) for c, r in refused.items()} } "
                  f"run={run} stop={stop}")
            check("input's refusal names the run's own command line",
                  "(its command: /opt/xtb/bin/xtb mol.xyz --ohess vtight --alpb water "
                  "--chrg -1 --uhf 1 --json)" in refused["input"][2],
                  f"{refused['input'][2]!r}")

            draft = root / "d1"
            code, out, err = run_chemchi([*argv, "edit", "xtb_slurm", "--rotate-bond", "0", "1",
                                       "10", "--draft", str(draft)])
            check("edit --draft refuses before it would write the draft",
                  code == 2 and "is a xtb job" in err and not draft.exists(),
                  f"{code} {out[:120]} {err[:200]} {draft.exists()}")

            code, out, err = run_chemchi([*argv, "tail", "xtb_slurm"])
            check("tail answers on an xtb run",
                  code == 0 and out.splitlines()[-1] == "normal termination of xtb",
                  f"{code} {out[-80:]!r} {err!r}")

            code, doc, err = run_json([*argv, "ls"])
            jobs = doc["jobs"] if doc else []
            programs = {j["label"]: j["program"] for j in jobs}
            check("ls lists every program, and nothing is failed or stopped",
                  code == 0 and programs == {
                      "crest_done": "crest", "crest_killed": "crest", "mixed/fast": "xtb",
                      "mixed/job": "orca", "notrun": "crest", "orca": "orca",
                      "xtb_slurm": "xtb"},
                  f"{code} {programs} {err}")

            code, doc, err = run_json([*argv, "freqs", "xtb_slurm"])
            imaginary = doc["imaginary"] if doc else None
            check("freqs reads an xtb run's own frequency block",
                  code == 0 and imaginary == [{"mode": 6, "cm1": -183.34}],
                  f"{code} {doc} {err}")
        finally:
            if saved is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = saved


def test_the_chain_refuses_a_schema_1_set_by_name():
    print("\n#286: --status and --ts refuse a schema-1 set by name, not as "
          "'not pushed'")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, [{"smiles": "CO", "charge": 0,
                                        "unpaired": 0}])
        (folder / "c1").mkdir()
        (folder / "c1" / "ec-1").mkdir()
        for path in (folder / "c1" / "set.json",
                     folder / "c1" / "ec-1" / "set.json"):
            path.write_text(json.dumps({
                "schema": 1, "partners": [], "changes": [],
                "reacting_pair": 0,
                "source": {"kind": "given"}, "resolved": None}))
        for tier in ("--status", "--ts"):
            code, out, err = explore_route(root, folder, tier)
            check(f"explore {tier} exits non-zero naming schema 1",
                  code != 0 and "schema 1" in (out + err),
                  f"exit {code} {(out + err).strip()[:300]}")


def test_a_folder_made_by_the_removed_chain_is_refused_by_status():
    print("\n#438: --status says a folder made by the removed chain is not read")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, [{"smiles": "CO", "charge": 0,
                                        "unpaired": 0}])
        # The replaced chain's own jobs under a Candidate's encounter complex.
        for job in ("c1/ec-1/opt", "c1/ec-1/aligned", "c1/ec-1/target",
                    "c1/ec-1/ts", "c1/ec-1/push/s3"):
            (folder / job).mkdir(parents=True)
            (folder / job / "job.inp").write_text("! XTB Opt\n")
        code, out, err = explore_route(root, folder, "--status")
        text = out + err
        check("status exits with the usage-error code", code == 2,
              f"exit {code}: {text[:300]}")
        check("it names the removed route", "removed route" in text,
              text[:300])
        check("and says the folder is not read", "no longer reads" in text,
              text[:300])


def test_a_planned_folder_holding_an_old_chain_job_is_still_read_by_status():
    print("\n--status reads a folder this route planned though the removed chain left a job in it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _status_findings_folder(root)
        (folder / "c1/ec-1/opt").mkdir(parents=True)
        (folder / "c1/ec-1/opt/job.inp").write_text("! XTB Opt\n")
        code, out, err = explore_route(root, folder, "--status")
        text = out + err
        check("status exits 0", code == 0, f"exit {code}: {text[:300]}")
        check("and does not refuse it", "removed route" not in text,
              text[:300])


def test_a_broken_plan_beside_an_old_chain_job_is_named_by_status():
    print("\n--status names a broken plan.json, not the removed chain, when both are there")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _status_findings_folder(root)
        (folder / "c1/ec-1/opt").mkdir(parents=True)
        (folder / "c1/ec-1/opt/job.inp").write_text("! XTB Opt\n")
        (folder / "plan.json").write_text("{broken")
        code, out, err = explore_route(root, folder, "--status")
        text = out + err
        check("status exits with the usage-error code", code == 2,
              f"exit {code}: {text[:300]}")
        check("it names plan.json", "plan.json" in text, text[:300])
        check("and not the removed route", "removed route" not in text,
              text[:300])


def test_the_bond_change_set_from_a_mapped_reaction():
    print("\n#272: propose --mapped writes the reaction's Bond-change set")
    import json
    import re
    import tempfile
    from pathlib import Path

    # (name, (A's SMILES, B's SMILES), the mapped reaction, the expected
    # changes in the file's order). The atom order of a draft is the SMILES's
    # own order, then the hydrogens RDKit adds.
    cases = [
        ("a one-bond addition", ("[OH-]", "C=O"),
         "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]",
         [("formed", (("A", "O"), ("B", "C")))]),
        ("a hydride transfer", ("[H][C]([H])([H])[O-]", "[H][CH]=O"),
         "[H:1][C:2]([H:6])([H:7])[O-:3].[H:8][C:4]([H:9])=[O:5]"
         ">>[H:6][C:2]([H:7])=[O:3].[H:1][C:4]([H:8])([H:9])[O-:5]",
         [("formed", (("A", "H"), ("B", "C"))),
          ("broken", (("A", "H"), ("A", "C")))]),
        ("a [4+2]", ("C=CC=C", "C=C"),
         "[CH2:1]=[CH:2][CH:3]=[CH2:4].[CH2:5]=[CH2:6]"
         ">>[CH2:1]1[CH:2]=[CH:3][CH2:4][CH2:5][CH2:6]1",
         [("formed", (("A", "C"), ("B", "C"))),
          ("formed", (("A", "C"), ("B", "C")))]),
        ("a four-centre exchange", ("OO", "[H][H]"),
         "[H:1][O:2][O:3][H:4].[H:5][H:6]>>[H:1][O:2][H:6].[H:5][O:3][H:4]",
         [("formed", (("A", "O"), ("B", "H"))),
          ("formed", (("A", "O"), ("B", "H"))),
          ("broken", (("A", "O"), ("A", "O"))),
          ("broken", (("B", "H"), ("B", "H")))]),
    ]
    for name, partners, reaction, expected in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failed = partner_drafts(root, list(zip(("A", "B"), partners)))
            code, out, err = _propose_mapped(root, reaction)
            path = root / "set.json"
            document = json.loads(path.read_text()) if path.is_file() else None
            check(f"{name}: exit 0 writes set.json with the expected changes",
                  failed is None and code == 0 and document is not None
                  and _set_changes(document) == expected,
                  f"{failed or ''} exit {code} {(out + err).strip()[:200]} "
                  f"{_set_changes(document) if document else None}")
            if document is None:
                continue
            check(f"{name}: schema 2, the two partners A then B, source mapped, "
                  f"resolved null",
                  document["schema"] == 2
                  and [item["label"] for item in document["partners"]] == ["A", "B"]
                  and all(item["job"] == f"partners/{item['label']}"
                          for item in document["partners"])
                  and document["source"] == {"kind": "mapped", "value": reaction}
                  and document["resolved"] is None,
                  f"{document['schema']} {document['source']} {document['resolved']}")

    # The printed set is the step-1 question's line: every atom with its
    # partner, number and element, the Reacting pair marked, then its source.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
        code, out, err = _propose_mapped(root, "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]")
        lines = out.strip().splitlines()
        check("the text prints the set on one line, with no Reacting pair mark, "
              "then its source and what it wrote",
              code == 0 and len(lines) == 3
              and re.fullmatch(r"forms A\d+\(O\)–B\d+\(C\)", lines[0])
              is not None
              and lines[1] == "source: mapped reaction"
              and lines[2] == f"wrote {root / 'set.json'}",
              f"{lines}")
        code, out, err = _propose_mapped(root, "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]")
        check("a second write replaces the file and says it did",
              code == 0 and out.strip().splitlines()[-1] == f"replaced {root / 'set.json'}",
              f"{out!r} {err!r}")


def test_a_bond_change_set_ignores_the_order_the_reaction_writes():
    print("\n#272: the set does not depend on the order of the reaction's molecules "
          "or of two equivalent hydrogens")
    import json
    import tempfile
    from pathlib import Path

    addition = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"
    swapped = "[CH2:2]=[O:3].[OH-:1]>>[O:1][CH2:2][O-:3]"
    documents = []
    for reaction in (addition, swapped):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failed = partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
            code, out, err = _propose_mapped(root, reaction)
            documents.append(json.loads((root / "set.json").read_text())
                             if failed is None and code == 0 else None)
    first, second = documents
    check("the same reaction with B's molecule written first gives the same set",
          first is not None and second is not None
          and _set_changes(first) == _set_changes(second),
          f"{_set_changes(first) if first else None} "
          f"{_set_changes(second) if second else None}")

    # Water has two equivalent hydrogens: whichever one the reaction moves,
    # the set names atoms of the same symmetry classes.
    sets = []
    for reaction in (
        "[H:1][O:2][H:3].[CH2:4]=[O:5]>>[H:1][O:2][CH2:4][O:5][H:3]",
        "[H:1][O:2][H:3].[CH2:4]=[O:5]>>[H:3][O:2][CH2:4][O:5][H:1]",
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
            code, out, err = _propose_mapped(root, reaction)
            document = (json.loads((root / "set.json").read_text())
                        if failed is None and code == 0 else None)
            sets.append(None if document is None else
                        [(change["kind"], tuple(change["classes"]))
                         for change in document["changes"]])
    check("a water H written as the other of two equivalents gives changes of the "
          "same symmetry classes",
          sets[0] is not None and sets[0] == sets[1],
          f"{sets}")
    check("and both are the three changes of a moving-H addition",
          sets[0] == [("formed", (0, 0)), ("formed", (1, 1)), ("broken", (0, 1))],
          f"{sets[0]}")


def test_the_writers_put_the_lowest_bond_formed_between_partners_first():
    print("\n#272, #349: the change put first is a heavy bond between the "
          "partners, lowest atoms first")
    import json
    import tempfile
    from pathlib import Path

    # (name, (A's SMILES, B's SMILES), the mapped reaction, the Reacting
    # pair's atoms, why). The drafts put their heavy atoms in the SMILES's
    # order and their hydrogens after them.
    cases = [
        ("a C–C and an O–H form", ("[CH2]=[CH][O-]", "[H][CH]=O"),
         "[CH2:1]=[CH:2][O-:3].[H:6][C:4]([H:7])=[O:5]"
         ">>[CH2:1]=[C:2]([O:3][H:6])[CH:4]([H:7])[O-:5]",
         [["A", 1], ["B", 1]], "the C–C, though the O–H has the lower B atom"),
        ("two bonds to H form", ("OO", "[H][H]"),
         "[H:1][O:2][O:3][H:4].[H:5][H:6]>>[H:1][O:2][H:6].[H:5][O:3][H:4]",
         [["A", 0], ["B", 1]], "a bond to H only because every one formed has one"),
        ("two heavy bonds form", ("C=CC=C", "C=C"),
         "[CH2:1]=[CH:2][CH:3]=[CH2:4].[CH2:5]=[CH2:6]"
         ">>[CH2:1]1[CH:2]=[CH:3][CH2:4][CH2:5][CH2:6]1",
         [["A", 0], ["B", 1]], "the lowest A atom of two heavy bonds"),
    ]
    for name, partners, reaction, atoms, why in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failed = partner_drafts(root, list(zip(("A", "B"), partners)))
            code, out, err = _propose_mapped(root, reaction)
            document = (json.loads((root / "set.json").read_text())
                        if failed is None and code == 0 else None)
            chosen = (document["changes"][0]["atoms"]
                      if document is not None else None)
            check(f"{name}: the first change is {atoms}, {why}",
                  document is not None and "reacting_pair" not in document
                  and chosen == atoms,
                  f"{failed or ''} {chosen} of "
                  f"{[(c['atoms'], c['kind']) for c in document['changes']]}"
                  if document is not None else f"{failed} {(out + err).strip()[:200]}")


def test_the_set_file_keys_are_stable():
    print("\n#272: set.json's top-level, partner and change keys, and "
          "propose --json's, are the contract")
    import tempfile
    from pathlib import Path


    reaction = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
        code, out, err = _propose_mapped(root, reaction)
        document = explore_records.read_set(root / "set.json").as_dict()
        check("the two partner drafts were written", failed is None, f"{failed}")
        check("the set's top-level keys are exactly these",
              list(document) == SET_TOP_KEYS and document["schema"] == 2,
              f"{list(document)}")
        check("a partner's keys are exactly these",
              all(list(item) == SET_PARTNER_KEYS for item in document["partners"]),
              f"{[list(item) for item in document['partners']]}")
        check("a change's keys are exactly these",
              all(list(item) == SET_CHANGE_KEYS for item in document["changes"]),
              f"{[list(item) for item in document['changes']]}")
        check("the partner's SMILES is the one its lineage was built from",
              [item["smiles"] for item in document["partners"]] == ["[OH-]", "C=O"],
              f"{[item['smiles'] for item in document['partners']]}")
        check("the partner's bonds are the connectivity rule's 0-based pairs",
              document["partners"][0]["bonds"] == [[0, 1]]
              and document["partners"][1]["bonds"] == [[0, 1], [0, 2], [0, 3]],
              f"{[item['bonds'] for item in document['partners']]}")

        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "pot", "propose", "partners/A", "partners/B", "--mapped",
                                reaction, "--out", str(root / "set.json")])
        check("propose --json prints exactly schema, path, replaced and set",
              code == 0 and doc is not None
              and list(doc) == ["schema", "path", "replaced", "set"],
              f"{code} {list(doc) if doc else None} {(out + err).strip()[:200]}")
        check("its `set` is the file's document and `replaced` says it replaced one",
              doc is not None and dict(doc["set"]) == dict(document)
              and doc["replaced"] is True
              and doc["path"] == str(root / "set.json"),
              f"{doc and (doc.get('replaced'), doc.get('path'))}")


def test_the_changes_json_keys_and_registration():
    print("\n#273: changes --json's keys are the contract, and the command is "
          "registered, named in the skill and pasted in the command reference")
    import tempfile
    from pathlib import Path

    from chemchi.cli.commands import COMMANDS

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _change_jobs(root, [("complex", _CH_COMPLEX), ("hydrate", _CH_HYDRATE)])
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                "changes", "complex", "hydrate"])
        check("the document's keys are exactly schema, a, b, formed, broken and against",
              code == 0 and doc is not None
              and list(doc) == ["schema", "a", "b", "formed", "broken", "against"],
              f"{code} {list(doc) if doc else None} {err.strip()[:200]}")

    names = [command.name for command in COMMANDS]
    check("changes is in COMMANDS", "changes" in names, f"{names[-8:]}")
    body = skill_body()
    check("the skill's prose names chemchi changes", "chemchi changes" in body,
          f"{'chemchi changes' in body}")
    reference = (Path(__file__).resolve().parents[1] / "docs" / "commands.md").read_text()
    check("the command reference pastes the changes --help block with its own flags",
          "### `chemchi changes`" in reference and "--against SET" in reference,
          "the command reference's changes block is missing")


def test_a_one_molecule_enumeration_keeps_every_symmetry_image():
    print("\n#399: a one-molecule enumeration keeps every symmetry image")
    from chemchi.build import enumeration

    partner = _oxalate_and_hydroxide()
    both = enumeration.enumerate_sets(
        [partner], region=(("A", 2), ("A", 4), ("A", 8)),
        max_form=1, max_break=0, max_changes=1)
    one = enumeration.enumerate_sets(
        [partner], region=(("A", 2), ("A", 8)),
        max_form=1, max_break=0, max_changes=1)
    # Hand-worked: O8 bonds to either ester carbonyl carbon, C2 or C4. The
    # arms are symmetry-equivalent, so both changes carry the classes [2, 8].
    check("the region naming both arms gives two Candidates, one per image",
          len(both) == 2
          and [candidate["changes"][0]["atoms"] for candidate in both]
          == [[["A", 2], ["A", 8]], [["A", 4], ["A", 8]]],
          f"{[candidate['changes'] for candidate in both]}")
    check("the two images are adjacent in rank and match atom for atom",
          [candidate["rank"] for candidate in both] == [1, 2]
          and all(candidate["changes"][0]["classes"] == [2, 8]
                  for candidate in both),
          f"{[(candidate['rank'], candidate['changes']) for candidate in both]}")
    check("the region naming one arm gives one Candidate",
          len(one) == 1
          and one[0]["changes"][0]["atoms"] == [["A", 2], ["A", 8]],
          f"{[candidate['changes'] for candidate in one]}")


def test_a_one_molecule_rank_is_the_atom_list_order():
    print("\n#399: the one-molecule rank is the changed atoms' list order")
    from chemchi.build import enumeration

    partner = _oxalate_and_hydroxide()
    found = enumeration.enumerate_sets(
        [partner], region=(("A", 2), ("A", 4), ("A", 8)),
        max_form=1, max_break=0, max_changes=1)
    atoms = [[tuple(atom) for atom in candidate["changes"][0]["atoms"]]
             for candidate in found]
    # Hand-worked: the images' changed-atom lists are [(A,2),(A,8)] and
    # [(A,4),(A,8)]; the first sorts lower and comes first.
    check("the Candidate whose changed atoms sort lower comes first",
          [candidate["rank"] for candidate in found] == [1, 2]
          and atoms[0] == [("A", 2), ("A", 8)]
          and atoms[1] == [("A", 4), ("A", 8)],
          f"{atoms}")


def test_a_one_molecule_enumeration_computes_no_symmetry_key():
    print("\n#399: the enumeration computes no canonical symmetry key for one "
          "molecule")
    from chemchi.build import enumeration

    partner = _oxalate_and_hydroxide()
    original = enumeration._symmetry_key

    def refuse(*args, **kwargs):
        raise AssertionError("the one-molecule enumeration computed a key")

    enumeration._symmetry_key = refuse
    try:
        found = enumeration.enumerate_sets(
            [partner], region=(("A", 2), ("A", 4), ("A", 8)),
            max_form=1, max_break=0, max_changes=1)
    finally:
        enumeration._symmetry_key = original
    check("the one-molecule enumeration keeps both images without the key",
          len(found) == 2
          and [candidate["changes"][0]["atoms"] for candidate in found]
          == [[["A", 2], ["A", 8]], [["A", 4], ["A", 8]]],
          f"{[candidate['changes'] for candidate in found]}")


def test_a_given_product_keeps_a_charge_separated_product():
    print("\n#404: --product and --mapped return a product a free enumeration "
          "refuses")
    import json
    import tempfile
    from pathlib import Path

    # Hand-worked: ethene + ethene forming one C–C bond yields the unstabilised
    # hydrocarbon zwitterion [CH2+]CC[CH2-]. A free enumeration refuses it;
    # a given product or mapped reaction still finds it (#404).
    plain = [("formed", ("C", "C"))]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "C=C"), ("B", "C=C")])
        code, out, err = _propose_enumerate(
            root, "--atoms", "a0 a1 b0 b1", "--max-form", "1",
            "--max-break", "0", "--max-changes", "1",
            "--product", "[CH2+]CC[CH2-]")
        path = root / "candidates.json"
        given = (json.loads(path.read_text()) if path.is_file() else None)
        check("--product returns the plain C–C addition",
              failed is None and code == 0 and given is not None
              and _candidate_shapes(given) == [plain] and "pruned:" not in out,
              f"{failed} exit {code} {(out + err).strip()[:300]} "
              f"{_candidate_shapes(given) if given else None}")

        code2, out2, err2 = _propose_enumerate(
            root, "--atoms", "a0 a1 b0 b1", "--max-form", "1",
            "--max-break", "0", "--max-changes", "1")
        free = (json.loads(path.read_text())
                if (root / "candidates.json").is_file() else None)
        check("the free enumeration refuses the same Candidate and says so",
              code2 == 0 and free is not None
              and plain not in _candidate_shapes(free)
              and "pruned: " in out2 and "charge-separated" in out2,
              f"exit {code2} {_candidate_shapes(free) if free else None} "
              f"{(out2 + err2).strip()[:300]}")

        reaction = "[CH2:1]=[CH2:2].[CH2:3]=[CH2:4]>>[CH2+:1][CH2:2][CH2:3][CH2-:4]"
        code3, out3, err3 = _propose_enumerate(root, "--mapped", reaction)
        mapped = (json.loads(path.read_text()) if path.is_file() else None)
        check("--mapped returns it too",
              code3 == 0 and mapped is not None
              and _candidate_shapes(mapped) == [plain] and "pruned:" not in out3,
              f"exit {code3} {_candidate_shapes(mapped) if mapped else None} "
              f"{(out3 + err3).strip()[:300]}")


def test_a_neutral_homolysis_is_still_a_candidate():
    print("\n#404: a neutral molecule's homolysis is a radical pair, not a "
          "refused ion pair")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "CC")
        code, out, err = _propose_enumerate_one(
            root, "--max-form", "0", "--max-break", "1", "--max-changes", "1")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        candidates = (document or {}).get("candidates") or []
        check("ethane's C-C cleavage is one Candidate",
              failed[0] == 0 and code == 0 and document is not None
              and len(candidates) == 1
              and candidates[0]["changes"] == [
                  {"atoms": [["A", 0], ["A", 1]], "classes": [0, 0],
                   "kind": "broken"}],
              f"{failed} exit {code} "
              f"{[candidate['changes'] for candidate in candidates]}")
        products = [product for candidate in candidates
                    for product in candidate["products"]]
        check("its product is two neutral radicals, not an ion pair",
              len(products) == 2
              and all(product["charge"] == 0 and product["unpaired"] == 1
                      for product in products),
              f"{products}")
        check("no refusal is printed for the radical pair",
              "candidates: 1" in out and "pruned:" not in out,
              f"{out!r}")


def test_a_formed_only_charge_separation_is_refused():
    print("\n#404: a formed-only addition is not a homolysis, so the radical "
          "retry does not keep its charge-separated product")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "C=C"), ("B", "C=C")])
        code, out, err = _propose_enumerate(
            root, "--atoms", "a0 a1 b0 b1", "--max-form", "1",
            "--max-break", "0", "--max-changes", "1")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        check("the formed-only addition is refused, not kept as a diradical",
              failed is None and code == 0 and document is not None
              and document["candidates"] == [],
              f"{failed} exit {code} "
              f"{(document or {}).get('candidates')}")
        check("the text prints pruned: 1 charge-separated",
              "candidates: 0" in out and "pruned: 1 charge-separated" in out,
              f"{out!r}")


def test_a_marked_symmetry_image_is_a_real_image():
    print("\n#399: a mark is a real symmetry image, not a set that merely "
          "shares the changes' classes")
    from chemchi.build import enumeration

    partner = _glycol_partner()
    found = enumeration.enumerate_sets([partner], max_form=1, max_break=1,
                                       max_changes=2)
    images = enumeration.symmetry_images({"partners": [partner],
                                          "candidates": found})

    def rank_of(shape):
        for candidate in found:
            if [(change["kind"], change["atoms"])
                    for change in candidate["changes"]] == shape:
                return candidate["rank"]
        raise AssertionError(f"no Candidate with {shape}")

    # Hand-worked from [O-]CC[O-]'s numbering: the 1,2-H shift on C1 is form
    # O0-H4, break C1-H4. The shift from C2 onto the same O0 (form O0-H6,
    # break C2-H6) touches the same orbits but is another reaction; only the
    # shift onto O3 (form O3-H6, break C2-H6) is its image.
    on_c1 = rank_of([("formed", [["A", 0], ["A", 4]]),
                     ("broken", [["A", 1], ["A", 4]])])
    on_c2_wrong_oxygen = rank_of([("formed", [["A", 0], ["A", 6]]),
                                  ("broken", [["A", 2], ["A", 6]])])
    on_c2_right_oxygen = rank_of([("formed", [["A", 3], ["A", 6]]),
                                  ("broken", [["A", 2], ["A", 6]])])
    check("a same-class set that is another reaction carries no mark",
          on_c2_wrong_oxygen not in images, f"{images}")
    check("the mirror shift is marked as the earlier Candidate's image",
          images.get(on_c2_right_oxygen) == on_c1, f"{images}")
    check("exactly the eight real images are marked", len(images) == 8,
          f"{images}")


def test_a_saturated_molecule_forms_no_bond():
    print("\n#331: with no bond broken, every atom of methane is at its valence, "
          "so no Candidate forms a bond")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "C")
        code, out, err = _propose_enumerate_one(root, "--max-form", "1",
                                                "--max-break", "0")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        formed = [candidate for candidate in (document or {}).get("candidates", [])
                  if any(change["kind"] == "formed"
                         for change in candidate["changes"])]
        check("no Candidate forms a bond", failed[0] == 0 and code == 0
              and document is not None and formed == [],
              f"{failed} exit {code} {formed}")


def test_one_partner_refuses_mapped_and_product():
    print("\n#331: --mapped and --product stay reactions of two partners")
    import tempfile
    from pathlib import Path

    reaction = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "O")
        base = ["--root", str(root), "--liveness", "mtime", "--no-cache",
                "pot", "propose", "partners/A"]
        mapped = run_chemchi([*base, "--mapped", reaction])
        product = run_chemchi([*base, "--product", "OCO"])
        check("--mapped with one partner exits 2 naming the two partners",
              failed[0] == 0 and mapped[0] == 2 and "two partners" in (mapped[1] + mapped[2]),
              f"{failed} {mapped}")
        check("--product with one partner exits 2 naming the two partners",
              product[0] == 2 and "two partners" in (product[1] + product[2]),
              f"{product}")


def test_the_candidates_file_keys_are_stable():
    print("\n#304: candidates.json's key sets and schema 5 are the contract")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("the Candidates document's top-level keys are exactly these",
              document is not None and list(document) == CANDIDATES_TOP_KEYS,
              f"{list(document) if document else None}")
        check("the bounds' keys are exactly these",
              document is not None
              and list(document["bounds"]) == CANDIDATES_BOUNDS_KEYS
              and document["schema"] == 5
              and document["source"] == {"kind": "enumerated"}
              and document["bounds"] == {"max_form": 2, "max_break": 3,
                                         "max_changes": 5},
              f"{document and (document['schema'], document['bounds'], document['source'])}")
        check("the Consent block's keys are exactly these, and a fresh "
              "enumeration's lists partition the five names",
              document is not None
              and list(document["consent"]) == CANDIDATES_CONSENT_KEYS
              and document["consent"] == {
                  "supplied": [],
                  "defaults": ["bounds", "region", "starts", "ceiling"],
                  "unknown": ["solvent"], "crest_ok": []},
              f"{document and document.get('consent')}")
        check("a Candidate's keys are exactly these",
              document is not None and all(
                  list(candidate) == CANDIDATES_CANDIDATE_KEYS
                  for candidate in document["candidates"]),
              f"{[list(candidate) for candidate in document['candidates'][:2]]}"
              if document else None)
        check("a product's keys are exactly these",
              document is not None and all(
                  list(product) == CANDIDATES_PRODUCT_KEYS
                  for candidate in document["candidates"]
                  for product in candidate["products"]),
              "products")
        check("the partners are the set file's, and the region, solvent and "
              "ceiling are empty until a plan",
              document is not None
              and [item["label"] for item in document["partners"]] == ["A", "B"]
              and document["region"] is None and document["solvent"] is None
              and document["ceiling"] is None,
              f"{document and (document['region'], document['solvent'], document['ceiling'])}")
        check("the Candidates are ranked from 1",
              document is not None
              and [candidate["rank"] for candidate in document["candidates"]]
              == list(range(1, len(document["candidates"]) + 1)),
              f"{[candidate['rank'] for candidate in document['candidates']]}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                "--no-cache", "pot", "propose", "partners/A", "partners/B",
                                "--enumerate", "--out", str(path)])
        check("propose --json prints exactly schema, path, replaced, "
              "candidates and widen",
              failed is None and code == 0 and doc is not None
              and list(doc) == ["schema", "path", "replaced", "candidates",
                                "widen"]
              and doc["candidates"] == document and doc["replaced"] is True
              and doc["widen"] == [],
              f"{failed or ''} {code} {list(doc) if doc else None} "
              f"{err.strip()[:200]}")


def test_plan_json_keys_are_stable():
    print("\n#358: plan.json's keys and schema are the contract")
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        check("the plan's top-level keys are exactly these",
              plan["schema"] == exshared.PLAN_SCHEMA
              and list(plan) == ["schema", "solvent", "ceiling", "starts",
                                 "pool", "poses", "aligned", "grids",
                                 "conformers", "crest"]
              and "scans" not in plan and "nested_bound" not in plan,
              f"{list(plan)}")
        grid_keys = [list(grid) for grid in plan["grids"]]
        axis_keys = [list(axis) for grid in plan["grids"]
                     for axis in grid["axes"]]
        axis_kinds = [[axis["kind"] for axis in grid["axes"]]
                      for grid in plan["grids"]]
        check("a grid's keys are exactly these",
              bool(plan["grids"])
              and all(keys == ["name", "start", "answer", "drivers",
                               "axes", "atoms", "changes", "consequences",
                               "set"] for keys in grid_keys),
              f"{grid_keys}")
        check("an axis' keys are exactly these",
              all(keys == ["atoms", "kind", "begin", "end", "points",
                           "driver"]
                  or keys == ["atoms", "kind", "begin", "end", "points",
                              "driver", "donor"]
                  for keys in axis_keys)
              and any(keys[-1] == "donor" for keys in axis_keys),
              f"{axis_keys}")
        check("a Transferred hydrogen's grid has its H axis last",
              any(kinds == ["approach", "hydrogen"]
                  for kinds in axis_kinds),
              f"{axis_kinds}")


def test_refresh_crest_all_covers_every_flexible_partner():
    print("\n#384: --refresh-crest all refreshes both searches; a rigid "
          "partner has none")
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        for name in ("A", "B"):
            _prepare_crest(root, name)
        crest = _crest_copies_prepared(root)
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(root / "prepared")
        try:
            code, out, err = _crest_plan(root, folder,
                                         "--refresh-crest", "all",
                                         "--crest-ok", "all", crest=crest)
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved
        check("both flexible partners are refreshed",
              code == 0 and (folder / "crest" / "A.1").is_dir()
              and (folder / "crest" / "B.1").is_dir(),
              f"{code} {sorted(p.name for p in (folder / 'crest').iterdir())} "
              f"{(out + err)[-400:]}")
        rigid_root = root / "rigid-root"
        rigid_root.mkdir()
        rigid, _entries = _plan_folder(
            rigid_root, [{"rank": 1, "entry": _explore_entry(False),
                          "product": {"smiles": "CC", "charge": 0,
                                      "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        code, out, err = _crest_plan(rigid_root, rigid, "--refresh-crest", "all")
        check("a rigid partner has no search to refresh",
              code == 0 and not (rigid / "crest").exists(),
              f"{code} {(out + err)[-400:]}")


def test_consent_is_recorded_for_the_searches_identity():
    print("\n#385: --crest-ok A derives the search and writes its identity's "
          "consent with a timestamp")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         crest=crest)
        consent = json.loads((folder / "crest" / "consent.json").read_text())
        entry = consent.get("A") or {}
        check("the search is derived and the plan finishes",
              code == 0 and (folder / "crest" / "A" / "job.toml").is_file(),
              f"{code} {(out + err)[-400:]}")
        check("consent holds A's identity digest and when it was accepted",
              len(entry.get("digest") or "") == 64
              and isinstance(entry.get("accepted"), str)
              and entry["accepted"].endswith("Z"),
              f"{entry}")

        # A resume asks nothing new: with the consent gone and the search
        # unfinished, the plan must still continue without the flag.
        (folder / "crest" / "consent.json").unlink()
        _crest_job(folder, "crest/A", finished=False)
        resume = _crest_resume_standin(root)
        import os
        calls = root / "resume-calls.log"
        saved = os.environ.get("ROUTE_CREST_CALLS")
        os.environ["ROUTE_CREST_CALLS"] = str(calls)
        try:
            code, out, err = _crest_plan(root, folder, crest=resume)
        finally:
            if saved is None:
                os.environ.pop("ROUTE_CREST_CALLS", None)
            else:
                os.environ["ROUTE_CREST_CALLS"] = saved
        check("a resume continues without asking",
              code == 0 and "--crest-ok" not in (out + err)
              and calls.is_file(),
              f"{code} {(out + err)[-400:]}")


def test_a_changed_partner_asks_again():
    print("\n#385: a partner changed after consent asks again before a derive")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         crest=crest)
        shutil.rmtree(folder / "crest" / "A")
        geometry = folder / "partners" / "A" / "job.xyz"
        lines = geometry.read_text().splitlines()
        parts = lines[2].split()
        parts[1] = f"{float(parts[1]) + 0.01:.8f}"
        lines[2] = " ".join(parts)
        geometry.write_text("\n".join(lines) + "\n")
        code, out, err = _crest_plan(root, folder)
        text = out + err
        check("the changed partner asks again and derives nothing",
              code == 2 and "--crest-ok A" in text
              and not (folder / "crest" / "A").exists(),
              f"{code} {text[-400:]}")


def test_a_thin_reused_search_is_refused_by_the_floor():
    print("\n#386: --crest-floor 20 refuses a reused search holding 7, "
          "naming both and starting nothing")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        code, out, err = _crest_plan(root, folder, "--crest-floor", "20")
        text = out + err
        check("the reused search below the floor is refused",
              code == 2 and "7 conformers" in text
              and "floor 20" in text and "--refresh-crest A" in text,
              f"{code} {text[-400:]}")
        check("the refusal starts nothing",
              not (folder / "dock").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_chunk_progress_reaches_the_person_while_the_search_runs():
    print("\n#387, review finding 1: a search that outlives a chunk and then "
          "dies still leaves its progress lines, printed as each chunk ends")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        crest = _long_crest(root, 4, die=True, name="late-dying-crest")
        saved = exshared.CREST_CHUNK_S
        exshared.CREST_CHUNK_S = 0.5
        try:
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         crest=crest)
        finally:
            exshared.CREST_CHUNK_S = saved
        text = out + err
        progress = [line for line in err.splitlines()
                    if line.startswith("crest/A: still running")]
        check("the plan fails on the dead search",
              code != 0 and "CREST did not finish" in text,
              f"{code} {text[-400:]}")
        check("the chunks it outlived were reported on standard error",
              len(progress) >= 1, f"progress={progress} {text[-400:]}")


def test_a_partner_of_unknown_charge_is_a_one_line_refusal():
    print("\nreview finding 5: a flexible partner whose charge and "
          "multiplicity cannot be read is refused in one line, no traceback")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        partner = folder / "partners" / "A"
        (partner / "job.inp").rename(partner / "job.inp.aside")
        (partner / "job.xtb").write_text("xtb job.xyz --opt\n")
        code, out, err = _crest_plan(root, folder, "--crest-ok", "A")
        text = out + err
        check("the plan refuses in one line naming the partner",
              code == 2 and "Traceback" not in text
              and "partners/A" in text and "charge" in text
              and not (folder / "crest" / "A").exists(),
              f"{code} {text[-600:]}")


def test_a_changed_bond_graph_member_leaves_the_rigid_pool():
    print("\n#331: a conf/ member whose optimisation changes the bond graph is "
          "not a pool member, and the count and line say so")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        xtb = root / "changed-xtb"
        xtb.write_text(_RIGID_CHANGED_XTB)
        xtb.chmod(0o755)
        code, out, err = one_molecule_plan(root, folder, xtb=xtb)
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("the plan exits 0 with 9 kept members",
              code == 0 and "pool: conf · 9 members" in out
              and len(plan.get("poses") or []) == 9,
              f"{code} {out!r} {(err or '')[-400:]}")
        code2, status, err2 = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "pot", "status", str(folder)])
        check("--status reads the same 9 members",
              code2 == 0 and status is not None
              and status["pool"]["members"] == 9,
              f"{code2} {status and status.get('pool')} {(err2 or '')[:200]}")


def test_a_flexible_molecules_changed_identity_refreshes_and_refuses_b():
    print("\n#331: a changed flexible molecule is refused with #382's mismatch "
          "line, --refresh-crest A is accepted, and a B-named flag names A")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        _finished_one_crest(folder)
        standins = bench_arm_standins(root)
        code, out, err = one_molecule_plan(
            root, folder, "--crest", str(standins["crest"]))
        assert code == 0, (out, err)
        geometry = folder / "partners" / "A" / "job.xyz"
        lines = geometry.read_text().splitlines()
        parts = lines[2].split()
        parts[1] = f"{float(parts[1]) + 0.01:.8f}"
        lines[2] = " ".join(parts)
        geometry.write_text("\n".join(lines) + "\n")
        code, out, err = one_molecule_plan(
            root, folder, "--crest", str(standins["crest"]))
        text = out + err
        check("the changed molecule is refused by #382's mismatch line",
              code == 2 and "this plan would use" in text
              and "--refresh-crest A" in text,
              f"{code} {text[-500:]}")
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(crest),
                "--refresh-crest", "A", "--crest-ok", "A")
        check("--refresh-crest A archives the old search and runs a fresh one",
              code == 0 and (folder / "crest" / "A.1").is_dir()
              and "crest/A: ran · 2 conformers" in out,
              f"{code} {sorted(path.name for path in (folder / 'crest').iterdir())} "
              f"{(out + err)[-400:]}")
        for flag in ("--crest-ok", "--refresh-crest"):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(crest), flag, "B")
            text = out + err
            check(f"{flag} B on a one-molecule folder is a usage error naming A",
                  code == 2 and f"{flag} B" in text and "only A" in text,
                  f"{code} {text[-400:]}")


def test_a_supplied_pool_is_renumbered_into_the_molecules_order():
    print("\n#397: a search written in another atom order is renumbered into "
          "the molecule's own order, and its record says so")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        source = _finished_supplied_search(root, folder, conformers=2)
        raw = (source / "crest_conformers.xyz").read_text().splitlines()
        reversed_text, index = "", 0
        while index < len(raw):
            count = int(raw[index])
            rows = raw[index + 2:index + 2 + count]
            reversed_text += (f"{count}\n{raw[index + 1]}\n"
                              + "\n".join(reversed(rows)) + "\n")
            index += count + 2
        (source / "crest_conformers.xyz").write_text(reversed_text)
        code, out, err = one_molecule_plan(root, folder, "--pool", str(source))
        record = json.loads(
            (folder / "pool" / "provenance.json").read_text()) if (
                folder / "pool" / "provenance.json").is_file() else {}
        wanted = [line.split()[0] for line in
                  (folder / "partners" / "A" / "job.xyz").read_text(
                  ).splitlines()[2:]]
        copied = []
        lines = (folder / "pool" / "conformers.xyz").read_text().splitlines()
        count = int(lines[0])
        for line in lines[2:2 + count]:
            copied.append(line.split()[0])
        check("the plan accepts a search written in another atom order",
              code == 0 and record.get("renumbered") is True,
              f"{code} {record} {(out + err)[-400:]}")
        check("the copied pool is in the molecule's own order",
              copied == wanted, f"{copied} != {wanted}")


def test_a_supplied_pool_refuses_another_molecule_and_a_search_flag():
    print("\n#397: a supplied pool of another molecule, of no frames, and "
          "beside a conformer-search flag is refused and writes nothing")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        other = one_molecule_rigid_folder(root / "other", smiles="C1CC1")
        wrong = _finished_supplied_search(root, folder, conformers=2,
                                          molecule=other / "partners" / "A")
        code, out, err = one_molecule_plan(root, folder, "--pool", str(wrong))
        text = out + err
        check("a search of another molecule is refused, naming both formulae",
              code == 2 and "the search is of another molecule" in text
              and "(C3H6)" in text and "(O1C3H8)" in text,
              f"{code} {text[-500:]}")
        check("the refused plan copies nothing in",
              not (folder / "pool").exists()
              and not (folder / "plan.json").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")
        empty = _finished_supplied_search(root, folder, conformers=1)
        (empty / "crest_conformers.xyz").write_text("")
        code, out, err = one_molecule_plan(root, folder, "--pool", str(empty))
        text = out + err
        check("a search with no frame is refused",
              code == 2 and "holds no conformer" in text, f"{code} {text[-400:]}")
        good = _finished_supplied_search(root, folder, conformers=2)
        code, out, err = one_molecule_plan(
            root, folder, "--pool", str(good), "--crest-ok", "A")
        text = out + err
        check("a search flag beside --pool is refused, naming the flags",
              code == 2 and "--crest-ok" in text and "name nothing" in text,
              f"{code} {text[-500:]}")
        check("it writes nothing either",
              not (folder / "plan.json").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_a_supplied_pool_on_a_pair_names_its_partner_and_its_own_search():
    print("\n#489: a two-partner --pool takes PARTNER=DIR, and a bare DIR or "
          "a search flag beside it is refused")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        source = _finished_supplied_search(root, folder, conformers=2)
        code, out, err = explore_route(root, folder, "--plan",
                                  "--xtb", str(route_xtb(root)),
                                  "--cores", "1", "--pool", str(source))
        text = out + err
        check("a bare --pool DIR on a pair names the PARTNER=DIR form",
              code == 2 and "PARTNER=DIR" in text
              and "--pool A=DIR" in text,
              f"{code} {text[-500:]}")
        for flag in ("--crest-ok", "--refresh-crest"):
            code, out, err = explore_route(
                root, folder, "--plan", "--xtb", str(route_xtb(root)),
                "--cores", "1", "--pool", f"B={source}", flag, "B")
            text = out + err
            check(f"{flag} B beside --pool B=DIR is refused, naming B",
                  code == 2 and f"{flag} B" in text
                  and "supplied pool" in text, f"{code} {text[-500:]}")
        check("the refusals write no pool and no plan",
              not (folder / "pool").exists()
              and not (folder / "plan.json").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_a_supplied_pool_of_another_molecule_is_refused_for_a_pair():
    print("\n#489: a two-partner pool of another molecule is refused, naming "
          "both formulae, and copies nothing in")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        # Partner A's molecule (a 7-carbon alcohol), offered for B (propanol).
        other = _finished_supplied_search(root, folder, conformers=2)
        code, out, err = explore_route(root, folder, "--plan",
                                  "--crest", str(bench_arm_standins(root)["crest"]),
                                  "--xtb", str(route_xtb(root)),
                                  "--cores", "1", "--pool", f"B={other}")
        text = out + err
        check("the pool of another molecule is refused with both formulae",
              code == 2 and "the search is of another molecule" in text
              and "(O1C7H8)" in text and "(O1C3H8)" in text,
              f"{code} {text[-600:]}")
        check("the refused plan copies nothing and writes no plan",
              not (folder / "pool").exists()
              and not (folder / "plan.json").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_ts_refuses_pool_on_planned_folder():
    print("\n#494: pot ts takes no --pool and starts no job")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        source = _finished_supplied_search(root, folder, conformers=2)
        code, out, err = explore_route(root, folder, "--ts",
                                       "--pool", f"B={source}")
        text = out + err
        check("pot ts --pool is refused as an unknown option",
              code == 2 and "unrecognized arguments: --pool" in text
              and not (folder / "scans").exists(),
              f"exit {code} {text}")
        code2, out2, err2 = explore_route(root, folder, "--status",
                                          "--pool", f"B={source}")
        check("pot status --pool is refused as an unknown option",
              code2 == 2 and "unrecognized arguments: --pool" in (out2 + err2),
              f"exit {code2} {out2 + err2}")


def test_timings_name_every_job():
    print("\n#358: timings.jsonl holds one line per job started, end >= start")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        lines = [json.loads(line) for line in
                 (folder / "timings.jsonl").read_text().splitlines()]
        kinds = {line["kind"] for line in lines}
        check("a scan, the full OptTS, the IRC and both ends are timed, and "
              "no TS-active stage",
              code == 0 and {"scan", "full", "irc", "end"} <= kinds
              and "ts-active" not in kinds,
              f"{code} {kinds} {(out + err)[:300]}")
        check("every line has end >= start",
              all(line["end"] >= line["start"] for line in lines), f"{lines}")


def test_a_refused_or_missing_partner_is_a_usage_error():
    print("\n#358: --plan with a partner gone is a usage error, not a traceback")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        shutil.rmtree(folder / "partners" / "B")
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("--plan with a partner gone exits with a message",
              code == 2 and "partners/B" in err and "Traceback" not in err,
              f"{code} {err[-300:]}")


def test_hit_is_the_answering_candidates_set():
    print("\n#358: a hit is the answering Candidate's set, not any Candidate's")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one = {"smiles": "CC", "charge": 0, "unpaired": 0}
        folder, _entries = _explore_folder(
            root, [{"rank": 1, "entry": _explore_entry(True, "c1"),
                    "product": one},
                   {"rank": 2, "entry": _explore_entry(False, "c2"),
                    "product": one}], None)
        document = json.loads((folder / "candidates.json").read_text())
        record = _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                               bench_pair_atoms(1.40))
        marks = exstatus.route_marks(folder, document, record)
        check("a saddle answering to c1 that shows c2's reaction is not a hit",
              marks["hit"] is False, f"hit={marks['hit']}")


def test_the_seed_set_is_in_the_table():
    print("\n#358: explore.md lists the Seed set: each saddle's pose, TS and "
          "minimised ends")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        record = _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                               bench_pair_atoms(1.40))
        text = exstatus.render_route_table(document, _route_plan(),
                                          [record], tree=folder)
        seed = text.split("## Seed set", 1)[-1].split("## Known limits", 1)[0]
        check("the Seed set names the grid, TS and minimised ends",
              "## Seed set" in text and "`p1-0-5`" in seed
              and "pose" not in seed
              and record["job"] in seed
              and record["ends"]["rc"] + ".xyz" in seed
              and record["ends"]["pc"] + ".xyz" in seed,
              seed[:500])


def test_a_charged_candidate_is_planned_like_any_other():
    print("\n#552: a charged Candidate gets a grid like any other, and "
          "--charged-concerted is gone")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": charged}],
            poses=[bench_pair_at(2.0)])
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        # The two Candidates drive the same C-C pair; every Candidate is
        # gridded so the charged one gets its own grid.
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--every-candidate")
        with _route_env(root, folder, root):
            code, out, err = _route_ts(root, folder, standins, xtb)
        table = (folder / "explore.md").read_text()
        plan = json.loads((folder / "plan.json").read_text())
        check("the charged Candidate has its own grid, from its own start",
              code == 0 and [grid["answer"] for grid in plan["grids"]] == [1, 2]
              and len({grid["start"] for grid in plan["grids"]}) == 2
              and "charged_skipped" not in plan
              and "charged_concerted" not in plan,
              f"{code} {[(grid['name'], grid['answer']) for grid in plan['grids']]}")
        check("the table names no removed --charged-concerted option",
              "--charged-concerted" not in table, table[:800])


def test_a_crash_in_one_guess_ends_only_it():
    print("\n#358: a scan that crashes ends only its guess; the other runs")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        names = [exshared.scan_folder_name(scan) for scan in plan["grids"]]
        modes = {name: "interior" for name in names}
        prepared = _route_prepare(root, folder, plan, modes)
        bad = names[0]
        crashing = root / "crashing-xtb"
        crashing.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "here = os.path.basename(os.getcwd())\n"
            "if not here.startswith('s'):\n"
            "    here = os.path.basename(os.path.dirname(os.getcwd()))\n"
            f"if here == {bad!r} and '--input' in sys.argv[1:]:\n"
            "    print('normal termination of xtb', flush=True)\n"
            "    sys.exit(0)\n"
            + _ROUTE_SCAN_XTB)
        crashing.chmod(0o755)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, crashing)
        guesses = sorted(path.parent.name for path in
                          (folder / "scans").glob("*/full"))
        check("the crashed scan ends only its guess",
              code == 0 and guesses == sorted(names[1:]),
              f"exit {code} guesses {guesses} {(out + err)[-300:]}")


def test_timings_hold_only_jobs_started():
    print("\n#358: a resumed --ts writes no timing row for a job it did not "
          "start")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            _route_ts(root, folder, standins, xtb)
            before = (folder / "timings.jsonl").read_text().splitlines()
            _route_ts(root, folder, standins, xtb)
        after = (folder / "timings.jsonl").read_text().splitlines()
        check("a second --ts over a finished folder adds no timing row",
              len(after) == len(before),
              f"{len(before)} -> {len(after)}: "
              + str([json.loads(line)["kind"] for line in after[len(before):]]))


def test_chemchi_overhead_on_an_orca_job():
    print("\n#358: an instant ORCA job costs under 2 s of chemchi's own time, "
          "read from job_start and job_end")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        rows = [json.loads(line) for line in
                (folder / "timings.jsonl").read_text().splitlines()]
        orca = [row for row in rows
                if row["kind"] in ("ts-active", "full", "irc")]
        check("every ORCA timing row has the job's own start and end",
              code == 0 and orca
              and all("job_start" in row and "job_end" in row for row in orca),
              f"{code} {[(r['kind'], list(r)) for r in rows]}")
        check("an instant ORCA job costs under 2 s of chemchi's time",
              orca and max((row["job_start"] - row["start"])
                           + (row["end"] - row["job_end"])
                           for row in orca) < 2.0,
              f"{[(r['kind'], round((r.get('job_start', r['start']) - r['start']) + (r['end'] - r.get('job_end', r['end'])), 2)) for r in orca]}")


def test_first_steps_are_counted_apart():
    print("\n#358: the partners at one end count as a first step; neither end does not")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        first = _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                              bench_pair_atoms(1.40), energy=-75.0)
        later = _route_saddle(folder, "p2-0-5", bench_pair_atoms(1.80),
                              bench_pair_atoms(1.30), energy=-75.0002)
        checks = [exstatus.route_marks(folder, document, record)
                  for record in (first, later)]
        text = exstatus.render_route_table(document, _route_plan(), [first, later],
                                          tree=folder)
        check("the first saddle's partner end makes it a first step",
              checks[0]["first_step"] is True, f"{checks[0]}")
        check("the later saddle has neither end at the partners",
              checks[1]["first_step"] is False, f"{checks[1]}")
        check("the table counts them apart", "first step" in text
              and text.count("first step") == 2, text[:800])


def test_a_same_graph_reaction_is_counted_and_marked():
    print("\n#358: a same-graph reaction is counted and marked; a no-change "
          "saddle is not a reaction")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        # C-O-C + O-C becomes C-O-C + O-C with the atoms swapped: the same
        # multiset of molecules, different atoms bonded.
        rc = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0),
              ("C", 2.8, 0.0, 0.0), ("O", 0.0, 0.0, 10.0),
              ("C", 0.0, 0.0, 11.4)]
        pc = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0),
              ("C", 2.8, 0.0, 0.0), ("O", 0.0, 0.0, 10.0),
              ("C", 0.0, 0.0, 11.4)]
        # The swapped graph: C0-O3-C4 and O1-C2, all in the same atom indices.
        pc = [("C", 0.0, 0.0, 0.0), ("O", 0.0, 0.0, 10.0),
              ("C", 0.0, 0.0, 11.4), ("O", 1.4, 0.0, 0.0),
              ("C", 2.8, 0.0, 0.0)]
        _route_saddle(folder, "p1-0-5", rc, pc)
        same = exstatus.route_marks(folder, document, exrecords.read_saddles(folder, exkept.all_kept_for(folder))[0])
        check("the same-graph saddle is a reaction and is marked",
              same["same_graph"] is True and same["no_change"] is False,
              f"{same}")
        # Ends with one graph and no change at all are no reaction.
        _route_saddle(folder, "p2-0-5", rc, rc)
        marks = [exstatus.route_marks(folder, document, record)
                 for record in exrecords.read_saddles(folder, exkept.all_kept_for(folder))]
        no_change = [mark for mark in marks if mark["no_change"]]
        text = exstatus.render_route_table(document, _route_plan(),
                                          exrecords.read_saddles(folder, exkept.all_kept_for(folder)), tree=folder)
        check("a saddle whose ends show no change is not a reaction",
              len(no_change) == 1 and "## No change of bonds" in text,
              f"{marks} {text[:600]}")


def test_status_text_prints_only_findings_unless_all():
    print("\n#409: text --status prints the findings and one closing count, "
          "and --all prints every Candidate's row")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _document = _status_findings_folder(root)
        code, out, err = explore_route(root, folder, "--status")
        lines = out.splitlines()
        rows = [line for line in lines if line.startswith(("c1 ", "c2 ", "c3 "))]
        check("a Candidate with a waiting grid is printed, with its stage",
              code == 0 and len(rows) == 1 and rows[0].startswith("c2 ")
              and "grids waiting" in rows[0],
              f"{code} {out!r} {(err or '')[-200:]}")
        check("the two quiet Candidates' rows are not printed",
              not any(line.startswith(("c1 ", "c3 ")) for line in lines),
              f"{lines}")
        check("the printed finding keeps the #406 symmetry-image mark",
              rows and rows[0].endswith("\u00b7 symmetry image of c1"),
              f"{rows}")
        check("one unambiguous closing line counts the hidden Candidates",
              "2 more Candidates with nothing to report (--all)" in lines,
              f"{lines}")
        check("the text stays bounded: counts, findings and the closing line",
              len(lines) <= 8, f"{len(lines)} {lines}")
        code, out, err = explore_route(root, folder, "--status", "--all")
        rows = [line for line in out.splitlines()
                if line.startswith(("c1 ", "c2 ", "c3 "))]
        check("--all prints every row as before",
              code == 0 and [line.split()[0] for line in rows]
              == ["c1", "c2", "c3"],
              f"{code} {rows} {(err or '')[-200:]}")
        check("--all prints no closing count",
              "nothing to report" not in out, f"{out!r}")


def test_crest_runs_gfnff_dynamics_and_gfn2_optimisation():
    print("\n#377: the CREST setup stays GFN-FF dynamics, GFN2 and --quick")
    from chemchi.core import chain

    line = chain.DeriveCrest("A", None, 4).line()
    for piece in ("--crest imtd-gc", "--md-method gfnff",
                  "--method gfn2", "--quick-mode quick"):
        check(f"the CREST line carries {piece}", piece in line, line)


def test_a_merged_candidates_set_can_be_the_hit():
    print("\n#379: the IRC is c1's reaction on c2's scan: it is a hit for c1 and "
          "is credited to c2, and a Later step is credited to neither")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["grids"]}
        one = next(exshared.scan_folder_name(scan) for scan in plan["grids"]
                   if scan["answer"] == 1)
        two = next(exshared.scan_folder_name(scan) for scan in plan["grids"]
                   if scan["answer"] == 2)
        modes[one] = modes[two] = "interior"
        full = {one: (-75.0, -460.5), two: (-75.0001, -460.0)}
        prepared = _route_prepare(root, folder, plan, modes, full=full)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        saddles = exrecords.read_saddles(folder, exkept.all_kept_for(folder))
        document = json.loads((folder / "candidates.json").read_text())
        rows = {row["rank"]: row
                for row in exstatus.read_status(folder, document)["candidates"]}
        saddle = saddles[0] if saddles else {}
        check("the record sits on c2's scan",
              code == 0 and len(saddles) == 1 and saddle.scan == two,
              f"{code} len {len(saddles)} {[s.scan for s in saddles]} "
              f"of {one},{two}")
        check("c1 reads a hit from its merged guess",
              rows[1]["stage"] == "hit", f"{rows[1]}")
        check("c2, whose own guess reached the same saddle, is credited with it "
              "too",
              rows[2]["saddles"] == 1 and rows[2]["stage"] == "hit",
              f"{rows[2]}")
        # A saddle whose IRC ends are both past the partners is a Later step:
        # it is no hit for any Candidate its guess belongs to.
        _route_saddle(folder, "p3-0-5", bench_pair_atoms(1.40),
                      _bridged_h_atoms(), energy=-75.0004)
        later = exrecords.read_saddles(folder, exkept.all_kept_for(folder))
        record = next(item for item in later if item.scan == "p3-0-5")
        marks = exstatus.route_marks(folder, document, record, None, {1, 2})
        check("a Later step is no hit for either Candidate",
              marks["hit"] is False and marks["first_step"] is False,
              f"{marks}")


def test_host_point_writes_only_guest_jobs():
    from pathlib import Path
    print("\n#380: dock --host-point names the host geometry, so it writes "
          "only the guest jobs")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        host, guest = root / "host", root / "guest"
        _dock_guest(host)
        _dock_guest(guest)
        _distinct_ensemble(host)
        code, out, err = run_chemchi([
            "--root", str(root), "--no-cache", "dock", "host", "guest",
            "--host-point", "2", "--guest-points", "1",
            "--no-focus", "--draft", str(root / "dock")])
        names = sorted(path.name for path in (root / "dock").iterdir())
        check("--host-point 2 writes g1 only", code == 0 and names == ["g1"],
              f"{code} {names} {err[:200]}")


def test_a_failed_irc_retries_on_the_next_ts():
    print("\n#367: a failed IRC retries on the next --ts, and only it")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["grids"][0])
        modes = {exshared.scan_folder_name(scan): "last" for scan in plan["grids"]}
        modes[name] = "interior"
        prepared = _route_prepare(root, folder, plan, modes)
        irc = prepared / "scans" / name / "irc"
        for path in irc.iterdir():
            path.unlink()
        (irc / "job.inp").write_text("! XTB IRC\n")
        (irc / "job.out").write_text(
            "ORCA finished by error termination in SCF\n")
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("the first call leaves no saddle and a failed IRC",
              code == 0 and not (folder / "scans" / name / "saddle.json").is_file()
              and "irc" in (out + err),
              f"{code} {(out + err)[-400:]}")
        bench_irc10(irc.parent, irc.name,
                     (2.10, 2.00, 1.90, 1.80, 1.60, 1.40, 1.00),
                     pair=(0, 5))
        before = (root / "orca-calls.log").read_text().splitlines()
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        calls = (root / "orca-calls.log").read_text().splitlines()
        fresh = calls[len(before):]
        started = {line.split("|")[1] for line in fresh if "|" in line}
        check("the next --ts retries the IRC and keeps its saddle",
              code == 0 and (folder / "scans" / name / "saddle.json").is_file()
              and (folder / "scans" / name / "irc" / "job.out.1").is_file(),
              f"{code} {fresh} {(out + err)[-400:]}")
        check("only the IRC starts again",
              len(started) == 1
              and next(iter(started)).endswith(f"scans/{name}/irc"),
              f"{started}")


def test_a_mapped_reaction_runs_two_starts():
    print("\n#369: a mapped reaction and a given product store two starts, and "
          "the route plans no more than two starts for it")
    import json
    import tempfile
    from pathlib import Path

    reaction = BENCH_MAPPED_ETHANE_354
    for name, propose in (
            ("mapped", lambda folder: _propose_enumerate(
                folder, "--mapped", reaction)),
            ("product", lambda folder: _propose_enumerate(
                folder, "--product", "CC.[H][H]"))):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            document, standins, xtb = _given_reaction_route(root, propose)
            plan = json.loads((root / "plan.json").read_text())
            modes = {exshared.scan_folder_name(scan): "last"
                     for scan in plan["grids"]}
            with _route_env(root, root, root / "prepared", modes):
                code, out, err = explore_route(root, root, "--ts",
                                          "--orca", str(standins["orca"]),
                                          "--xtb", str(xtb),
                                          "--crest", str(standins["crest"]),
                                          "--cores", "1")
            per_answer = {}
            for entry in plan["aligned"]:
                per_answer.setdefault(entry["answer"], []).append(entry["name"])
            folders = sorted(path.name for path in (root / "scans").iterdir())
            check(f"a {name} reaction stores two starts",
                  document["starts"] == 2, f"{document.get('starts')}")
            check(f"the {name} plan builds at most two starts per Candidate",
                  plan["starts"] == 2 and per_answer
                  and all(len(names) <= 2 for names in per_answer.values()),
                  f"{plan['starts']} {per_answer}")
            check(f"the {name} route scans only grids of those starts",
                  code == 0 and folders and set(folders) <= {
                      exshared.scan_folder_name(scan) for scan in plan["grids"]},
                  f"{code} {folders} {(out + err)[:400]}")


def test_the_duplicate_rule_merges_swapped_symmetric_atoms():
    print("\n#348: two poses swapped by symmetry are one; a contact or an energy "
          "difference keeps them two")
    from chemchi.core import pool
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    document = {"schema": 2,
                "partners": [
                    {"label": "A", "job": "A", "smiles": "",
                     "elements": ["C", "C"], "bonds": [[0, 1]]},
                    {"label": "B", "job": "B", "smiles": "",
                     "elements": ["O", "O"], "bonds": []}],
                "changes": [{"atoms": [["A", 0], ["B", 0]], "classes": [0, 0],
                             "kind": "formed"}],
                "source": {"kind": "given"}, "resolved": None}

    def pose(index, second_oxygen, energy=-10.0):
        atoms = [("C", 0.0, 0.0, 0.0), ("C", -1.54, 0.0, 0.0),
                 ("O", 2.0, 1.0, 0.0), ("O", second_oxygen[0], second_oxygen[1], 0.0)]
        return pool.Pose(index, tuple(atoms), energy), atoms

    one, one_atoms = pose(1, (2.0, -1.0))
    swapped, swapped_atoms = pose(2, (2.0, 1.0))
    # The same two oxygens, written the other way round: the pose differs from
    # `one` only in which symmetric oxygen atom is which.
    swapped_atoms = [swapped_atoms[0], swapped_atoms[1],
                     ("O", 2.0, -1.0, 0.0), ("O", 2.0, 1.0, 0.0)]
    close, close_atoms = pose(3, (2.0, -1.6))
    hotter, hotter_atoms = pose(4, (2.0, -1.0), energy=-10.0 + 1.0 / EH_TO_KJ_PER_MOL)

    one_found = pool.resolve(document, one_atoms)
    check("the two poses are one: same energy, same sorted C-O contacts",
          one_found is not None
          and pool.duplicates(one_found, pool.resolve(document, swapped_atoms),
                              one.energy_eh, swapped.energy_eh), one_found)
    check("a contact that differs by more than 0.15 A keeps them apart",
          not pool.duplicates(one_found, pool.resolve(document, close_atoms),
                              one.energy_eh, close.energy_eh), "merged")
    check("an energy that differs by more than 0.4 kJ/mol keeps them apart",
          not pool.duplicates(one_found, pool.resolve(document, hotter_atoms),
                              one.energy_eh, hotter.energy_eh), "merged")


def test_the_shortlist_is_the_closest_forming_distances():
    print("\n#348: the shortlist is the closest distinct poses by every formed "
          "bond's distance, a bond inside a partner included")
    from chemchi.core import pool

    document = _pool_document()
    # Each pose's score is written out here from its coordinates: the A0-B0
    # distance plus B's own O-H distance. The first pose's cross bond is the
    # shortest and its intra-partner bond the longest, so a score that left
    # out the intra-partner bond would put it on the shortlist.
    shape = [(1, 1.80, 2.50, -10.000), (2, 1.85, 1.90, -10.002),
             (3, 1.90, 1.90, -10.004), (4, 1.85, 1.95, -10.003),
             (5, 2.00, 1.90, -10.001)]
    poses = [pool.Pose(index, tuple(_pool_atoms(cross, inside)), energy)
             for index, cross, inside, energy in shape]
    scores = {index: cross + inside for index, cross, inside, _e in shape}
    # Poses 3 and 4 tie at 3.80 A; pose 3's lower energy ranks first.
    check("poses 3 and 4 tie in score, so the energy breaks it", 
          abs(scores[3] - scores[4]) < 1e-12 and shape[2][3] < shape[3][3],
          f"{scores}")

    chosen = pool.shortlist(document, poses, 3)
    check("the three closest are 2, 3 and 4, and pose 1's short cross bond does "
          "not save it",
          [p.index for p in chosen] == [2, 3, 4],
          [p.index for p in chosen])

    duplicate = pool.Pose(6, tuple(_pool_atoms(1.85, 1.90)), -10.002)
    four = pool.shortlist(document, poses + [duplicate], 4)
    check("a duplicate takes no place, so the fourth place goes to pose 5",
          [p.index for p in four] == [2, 3, 4, 5], [p.index for p in four])
    check("N above 3 grows the shortlist", len(four) == 4, len(four))


def test_a_one_molecule_shortlist_is_the_closest_forming_distances():
    print("\n#331: a one-molecule set that forms a bond shortlists the closest "
          "forming distances, ties to the lower energy")
    from chemchi.core import pool

    document = _molecule_pool_document((0, 2, "formed"))
    # C0-C2 is the formed bond; the test computes its distance from the angle.
    shape = [(1, 20.0, -10.000), (2, 40.0, -10.004), (3, 60.0, -10.002),
             (4, 80.0, -10.001), (5, 80.0, -10.004)]
    poses = [pool.Pose(index, tuple(_molecule_pool_atoms(angle)), energy,
                       guest=index, structure=1)
             for index, angle, energy in shape]
    distances = {}
    for index, angle, _energy in shape:
        atoms = _molecule_pool_atoms(angle)
        distances[index] = ((atoms[0][1] - atoms[2][1]) ** 2
                            + (atoms[0][2] - atoms[2][2]) ** 2
                            + (atoms[0][3] - atoms[2][3]) ** 2) ** 0.5
    order = sorted(shape, key=lambda item: (distances[item[0]], item[2]))[:3]
    chosen = pool.shortlist(document, poses)
    check("the three closest forming distances win, the energy breaking a tie",
          [pose.index for pose in chosen] == [item[0] for item in order]
          and order[0][0] == 5 and order[1][0] == 4,
          f"{distances} {[pose.index for pose in chosen]}")


def test_propose_product_json_keys():
    print("\n#305: propose --product --json prints one set, with the set "
          "document's keys")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, document, err = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "pot", "propose", "partners/A",
                                     "partners/B", "--product", "OCO",
                                     "--out", str(root / "set.json"), "--json"])
        check("the document's keys are exactly schema, path, replaced and set",
              failed is None and code == 0 and document is not None
              and list(document) == ["schema", "path", "replaced", "set"]
              and document["set"]["schema"] == 2,
              f"{failed or ''} exit {code} {list(document) if document else None} "
              f"{err.strip()[:200]}")


def test_a_product_with_many_hydrogens_is_mapped_in_seconds():
    print("\npropose --product maps a five-change C-H insertion and a hydride "
          "transfer from a charged partner in seconds")
    import signal
    import tempfile
    import time
    from pathlib import Path

    class Late(BaseException):
        """Past the deadline: a BaseException, so that no `except Exception`
        on the way out of the command swallows it."""

    def late(_signum, _frame):
        raise Late("propose --product ran past 60 s")

    cases = (
        ("O-H insertion into the benzylic C-H", ("OCc1ccccc1", "CC1(C)OO1"),
         "OC(O)c1ccccc1.CC(C)=O", 2, 3),
        ("hydride transfer to the aldehyde", ("[O-][C@H](OO)c1ccccc1", "O=Cc1ccccc1"),
         "[O-]Cc1ccccc1.O=C(OO)c1ccccc1", 1, 1),
    )
    for name, (first, second), product, formed, broken in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failed = partner_drafts(root, [("A", first), ("B", second)])
            previous = signal.signal(signal.SIGALRM, late)
            signal.alarm(60)
            start = time.monotonic()
            try:
                code, document, err = run_json(
                    ["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "pot", "propose", "partners/A", "partners/B",
                     "--product", product, "--out", str(root / "set.json")])
            except Late as exc:
                code, document, err = None, None, str(exc)
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, previous)
            seconds = time.monotonic() - start
            changes = (document or {}).get("set", {}).get("changes", [])
            kinds = [change["kind"] for change in changes]
            check(f"{name}: one set of {formed} formed and {broken} broken, "
                  "found in under 20 s",
                  failed is None and code == 0 and seconds < 20
                  and kinds.count("formed") == formed
                  and kinds.count("broken") == broken,
                  f"{failed or ''} exit {code} {seconds:.1f}s {changes} "
                  f"{err.strip()[:300]}")


def test_a_pass_starting_right_after_another_resumes_a_released_job():
    print("\n#229: a pass that follows at once knows what the last one released")
    import asyncio
    import json

    from chemchi.core import cache
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            done = next(job for job in app.jobs if job.label == "opt_done")
            app._select_label("opt_done")
            check("opt_done is read in full when opened", await _until(
                lambda: done.parsed, 8, pilot), "")
            real_apply = app._apply_offsets
            reopened = []

            def reopen_as_the_pass_ends(offsets):
                # What a person's key can do at this moment: the pass has
                # released the Job and is handing back its offsets. Only the
                # hand-back is hooked, as nothing public can land in this gap.
                if not reopened and not done.parsed:
                    reopened.append(True)
                    document = json.loads(
                        cache.entry_path(done.out_path).read_text())
                    cached = cache._decode(document["record"])
                    cached.cycle = 99
                    done.parser.state = cached
                    cache.save(done.parser)
                    app._select_label("opt_done")
                real_apply(offsets)

            app._apply_offsets = reopen_as_the_pass_ends
            app._select_label("scan_done")
            resumed = await _until(
                lambda: reopened and done.parsed and done.state.cycle == 99, 20, pilot)
            check("the Job reopened as a pass ended resumes from its entry, not from zero",
                  resumed, f"reopened={reopened} parsed={done.parsed} "
                           f"cycle={done.state.cycle}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_the_full_states_follow_the_opened_and_running_jobs():
    print("\nthe TUI's memory: a full state only for the opened and running Jobs")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            labels = [job.label for job in app.jobs]
            for i, label in enumerate(labels):
                app._select_label(label)
                job = next(one for one in app.jobs if one.label == label)
                check(f"{label} is read in full when opened", await _until(
                    lambda: job.parsed, 8, pilot), "")
                if i:
                    previous = next(one for one in app.jobs
                                    if one.label == labels[i - 1])
                    if previous.label != "scan_running":
                        check(f"{previous.label} is released", await _until(
                            lambda: not previous.parsed, 8, pilot), "")
            held = {job.label for job in app.jobs if job.parsed}
            check("exactly the opened Job and the running one hold a full state",
                  held == {app.selected_label, "scan_running"},
                  f"{sorted(held)}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_a_warm_start_opens_on_the_same_job():
    print("\nthe start: a warm start from the cache ends the first pass on the "
          "same Job a cold one does (#212, #217)")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        _follows_pass_tree(t)
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            check("the first pass ends on scan_running", await _until(
                lambda: app.selected_label == "scan_running"
                and all(job.status_known for job in app.jobs), 10, pilot), "")
            await pilot.pause(0.2)
            return app.selected_label

    with _Tree() as t:
        cold = asyncio.run(drive(t))
        warm = asyncio.run(drive(t))
        check("cold and warm both end the first pass on scan_running",
              cold == "scan_running" and warm == "scan_running",
              f"cold={cold!r} warm={warm!r}")


def test_a_row_carries_no_flag_marker():
    print("\nthe rows: a finished Job with a flag keeps the plain finished style")
    import asyncio

    from chemchi.core.report import status_style_for
    from chemchi.core.status import Status
    from chemchi.tui.app import MonitorApp, theme_palette, themed

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            app._select_label("opt_maxiter")
            maxiter = next(job for job in app.jobs if job.label == "opt_maxiter")
            filled = await _until(
                lambda: maxiter.parsed and any(f.code == "opt_not_converged"
                                               for f in maxiter.flags), 8, pilot)
            fact = app.jobs_list.status_fact("opt_maxiter")
            check("the opened Job really carries its flag", filled,
                  f"parsed={maxiter.parsed} flags={maxiter.flags}")
            check("its row's status fact is the plain finished fact",
                  fact == ("fin", "finished", False), f"{fact}")
            table = app.query_one("#job_table")
            cell_style = str(table.get_cell("opt_maxiter", "status").style).lower()
            plain = themed(status_style_for(Status.FINISHED, False),
                           theme_palette(app)).lower()
            check("and its cell takes the plain finished style, not a flag style",
                  cell_style == plain,
                  f"{cell_style!r} != {plain!r}")

    with _Tree() as t:
        asyncio.run(drive(t))


def test_a_flag_event_comes_only_from_the_opened_job():
    print("\nthe job events: a flag event only for the opened Job (#209)")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t, hook_file):
        other = t.root / "zz_run"
        other.mkdir()
        (other / "job.inp").write_text(_OPT_FREQ)
        (other / "job.out").write_text(_opt(2, [-80.0, -80.1]))
        t.live({t.dirs["scan_running"], other.resolve()})

        app = MonitorApp(t.root, liveness="test", notify_mode="off",
                         on_event=f'echo "$CHEMCHI_EVENT $CHEMCHI_JOB $CHEMCHI_STATUS" >> "{hook_file}"')
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            app._select_label("scan_running")
            opened = next(job for job in app.jobs if job.label == "scan_running")
            unopened = next(job for job in app.jobs if job.label == "zz_run")
            check("both Jobs are read in full because both are alive", await _until(
                lambda: opened.parsed and unopened.parsed, 8, pilot), "")
            check("both Jobs are read in full because both are alive",
                  opened.parsed and unopened.parsed,
                  f"{opened.parsed} {unopened.parsed}")

            for path in (opened.out_path, unopened.out_path):
                with open(path, "a") as f:
                    f.write("There was an error in the QM2 calculation\n")

            def both_flagged():
                return (any(f.code == "qm2_errors" for f in opened.flags)
                        and any(f.code == "qm2_errors" for f in unopened.flags))

            check("both full reads see the new flag", await _until(
                both_flagged, 8, pilot), "")
            check("the hook receives the running Job's flag", await _until(
                lambda: hook_file.exists()
                and "scan_running" in hook_file.read_text(), 8, pilot), "")
            await pilot.pause(0.5)
            fired = hook_file.read_text() if hook_file.exists() else ""
            check("both full reads saw the new flag", both_flagged(),
                  f"{[f.code for f in opened.flags]} "
                  f"{[f.code for f in unopened.flags]}")
            check("the opened Job's flag reaches the --on-event hook",
                  "flag scan_running running" in fired, repr(fired))
            check("the unopened running Job's flag raises no flag event",
                  "zz_run" not in fired, repr(fired))

    with _Tree() as t:
        asyncio.run(drive(t, t.root.parent / "flag_hook.log"))


def test_the_walk_does_not_hold_the_screen():
    print("\nthe walk at start runs off the UI thread and the rows appear when it ends")
    import asyncio
    import time as _time

    import chemchi.tui.scan as scan_module
    from chemchi.tui.app import MonitorApp

    real_discover = scan_module.discover

    def slow_discover(*args, **kwargs):
        _time.sleep(3)
        return real_discover(*args, **kwargs)

    async def drive(t):
        entered = _time.monotonic()
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            elapsed = _time.monotonic() - entered
            check("run_test is entered well under the 3 s walk", elapsed < 2.0,
                  f"{elapsed:.2f}s")
            await pilot.press("m")
            await pilot.pause(0.1)
            handled = app.maximized
            await pilot.press("m")
            await pilot.pause(0.1)
            check("a key press is handled while the walk still runs",
                  handled and not app.maximized,
                  f"{handled} {app.maximized}")
            appeared = await _until(
                lambda: any(job.label == "opt_done" for job in app.jobs), 10, pilot)
            check("the rows appear when the walk returns", appeared,
                  f"{[job.label for job in app.jobs]}")

    scan_module.discover = slow_discover
    try:
        with _Tree() as t:
            asyncio.run(drive(t))
    finally:
        scan_module.discover = real_discover


def test_the_relisting_matches_a_full_walk():
    print("\nthe re-listing of changed directories matches discover at every step")
    import shutil
    import tempfile
    from pathlib import Path

    from chemchi.core.discovery import Listing, discover

    inp = "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n"
    exclude = ("skip_*",)

    def refs(ones):
        return [(ref.label, ref.program, ref.log) for ref in ones]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        (root / "a").mkdir(parents=True)
        (root / "a" / "job.inp").write_text(inp)
        (root / "crest").mkdir()
        (root / "crest" / "crest.out").write_text(CREST_DONE_LOG)
        (root / "crest" / "crest_conformers.xyz").write_text(CREST_CONFORMERS_XYZ)

        states: dict = {}
        discover(root, exclude, states)
        listing = Listing(root, exclude, states)

        def compare(step):
            got = refs(listing.refresh())
            want = refs(discover(root, exclude))
            check(f"after {step}, the incremental refs equal discover's",
                  got == want, f"{got} != {want}")

        (root / "deep" / "nest").mkdir(parents=True)
        (root / "deep" / "nest" / "job.inp").write_text(inp)
        compare("adding a nested Job directory")

        (root / "a" / "freq.inp").write_text("! B97-3c Freq\n* xyz 0 1\n*\n")
        compare("adding a stem to an existing directory")

        (root / "b").mkdir()
        (root / "b" / "run.log").write_text(XTB_OPT_LOG)
        compare("adding an xtb log to a directory")

        (root / ".hidden").mkdir()
        (root / ".hidden" / "job.inp").write_text(inp)
        compare("adding a hidden directory holding a Job")

        (root / "skip_one").mkdir()
        (root / "skip_one" / "job.inp").write_text(inp)
        compare("adding a directory matching an exclude glob")

        (root / "crest" / "MDFILES").mkdir()
        (root / "crest" / "MDFILES" / "job.inp").write_text(inp)
        compare("adding a CREST scratch directory inside a CREST run")

        (root / "c").mkdir()
        (root / "c" / "xtb.out").write_text("")
        compare("creating an empty xtb log")
        (root / "c" / "xtb.out").write_text(XTB_OPT_LOG)
        compare("writing the empty xtb log's banner")

        (root / "a" / "freq.inp").unlink()
        compare("removing a stem")

        shutil.rmtree(root / "b")
        compare("removing a Job directory")


def test_a_settled_directory_is_not_listed_again():
    print("\nthe settle rule: a young directory is listed again, a settled one is not")
    import os as _os
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.core.discovery import Listing, discover

    inp = "! B97-3c SP\n* xyz 0 1\nH 0 0 0\n*\n"

    def found(refs):
        return [ref.label for ref in refs]

    def listing_of(root):
        states: dict = {}
        discover(root, (), states)
        return Listing(root, (), states)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "young"
        (root / "d").mkdir(parents=True)
        (root / "d" / "job.inp").write_text(inp)
        listing = listing_of(root)
        recorded = (root / "d").stat().st_mtime_ns
        (root / "d" / "freq.inp").write_text(inp)
        _os.utime(root / "d", ns=(recorded, recorded))
        got = found(listing.refresh())
        check("a directory listed while younger than SETTLE_S is listed again, "
              "so a change inside its mtime step is found",
              "d/freq" in got, f"{got}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "settled"
        (root / "d").mkdir(parents=True)
        (root / "d" / "job.inp").write_text(inp)
        old = _time.time() - 100
        _os.utime(root / "d", (old, old))
        _os.utime(root, (old, old))
        listing = listing_of(root)
        recorded = (root / "d").stat().st_mtime_ns
        (root / "d" / "freq.inp").write_text(inp)
        _os.utime(root / "d", ns=(recorded, recorded))
        got = found(listing.refresh())
        want = [ref.label for ref in discover(root)]
        check("a settled, unchanged directory is not listed again",
              "d/freq" not in got and "d/freq" in want,
              f"{got} {want}")


def test_no_periodic_whole_tree_walk():
    print("\nno periodic whole-tree walk: only `r` reports a full pass")
    import asyncio
    import tempfile
    from pathlib import Path

    from chemchi.core import steer
    from chemchi.tui.app import MonitorApp

    def scan_doc():
        return steer.read_json(steer.scan_path())

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = str(Path(tmp) / "state")
        try:
            async def drive(t):
                app = MonitorApp(t.root, liveness="test", notify_mode="off")
                async with app.run_test(size=(180, 50)) as pilot:
                    await _settle(app, pilot)
                    first = await _until(
                        lambda: (lambda doc: doc is not None and doc["full"]
                                 and isinstance(doc["discover_s"], (int, float)))(scan_doc()),
                        8, pilot)
                    check("the walk at start is reported as a full pass", first,
                          f"{scan_doc()}")
                    passes = _count_passes(app)
                    for tick in range(3):
                        before = len(passes)
                        app.refresh_all()
                        check("a pass runs", await _until(
                            lambda: len(passes) > before, 8, pilot), "")
                        doc = scan_doc()
                        check(f"tick {tick + 1} is not a full pass and has no "
                              f"discover_s",
                              doc is not None and doc["full"] is False
                              and doc["discover_s"] is None, f"{doc}")
                    before = len(passes)
                    await pilot.press("r")
                    check("`r` runs a full pass", await _until(
                        lambda: len(passes) > before, 8, pilot), "")
                    after = await _until(
                        lambda: (lambda doc: doc is not None and doc["full"]
                                 and isinstance(doc["discover_s"], (int, float)))(scan_doc()),
                        8, pilot)
                    check("`r` reports a full pass with a discover_s", after,
                          f"{scan_doc()}")

            with _Tree() as t:
                asyncio.run(drive(t))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_the_pair_layout_turns_the_picks_face_to_face():
    print("\n#243: the pair layout turns each first pick toward the other, "
          "leaves 4 A between the molecules, and changes no input")
    import math

    from chemchi.tui import pairview

    first = [("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.2, 0.1),
             ("H", -0.3, 0.9, 0.2)]
    second = [("C", 0.5, -0.4, 1.1), ("H", 1.4, 0.2, 1.5),
              ("O", -1.2, 0.3, 2.0)]
    first_before, second_before = [tuple(atom) for atom in first], [tuple(atom) for atom in second]

    def centroid(atoms):
        return tuple(sum(atom[axis] for atom in atoms) / len(atoms)
                     for axis in (1, 2, 3))

    def direction(atoms, index):
        centre = centroid(atoms)
        return tuple(atoms[index][axis] - centre[axis - 1] for axis in (1, 2, 3))

    def nearest(a, b):
        return min(math.dist(x[1:], y[1:]) for x in a for y in b)

    laid_first, laid_second = pairview.layout(first, 2, second, 1)
    a_dir, b_dir = direction(laid_first, 2), direction(laid_second, 1)
    unit = math.sqrt(direction(first, 2)[0] ** 2 + direction(first, 2)[1] ** 2
                     + direction(first, 2)[2] ** 2)
    check("the first job's first pick lies on +x from its centroid, the second's "
          "on -x",
          a_dir[0] > 0 and abs(a_dir[1]) < 1e-9 and abs(a_dir[2]) < 1e-9
          and abs(a_dir[0] - unit) < 1e-9
          and b_dir[0] < 0 and abs(b_dir[1]) < 1e-9 and abs(b_dir[2]) < 1e-9,
          f"{a_dir} {b_dir} {unit}")
    check("the nearest inter-molecule pair is 4.0 A apart",
          abs(nearest(laid_first, laid_second) - 4.0) < 1e-6,
          f"{nearest(laid_first, laid_second)}")
    check("the input coordinate lists are unchanged",
          first == first_before and second == second_before,
          f"{first} {second}")

    first_only, second_only = pairview.layout(first, None, second, None)
    shifts = {round(b[1] - a[1], 9) for a, b in zip(first_only, first)}
    second_shifts = {round(b[1] - a[1], 9) for a, b in zip(second_only, second)}
    check("with no picks nothing is turned: the shift is the only change",
          first_only == first and len(shifts) == 1 and shifts == {0.0}
          and len(second_shifts) == 1
          and all(a[2:] == b[2:] for a, b in zip(second, second_only))
          and abs(nearest(first_only, second_only) - 4.0) < 1e-6,
          f"{first_only} {second_only} {shifts} {second_shifts}")

    centred = [("C", 0.0, 0.0, 0.0), ("H", 2.0, 0.0, 0.0), ("C", -2.0, 0.0, 0.0)]
    turned, _ = pairview.layout(centred, 0, [], None)
    check("a pick at its molecule's centroid is not turned: coordinates "
          "relative to the centroid are unchanged",
          turned == centred, f"{turned}")

    code, output = _terminal_free_probe(("chemchi.tui.pairview",))
    check("the layout module imports with the terminal and graphics libraries "
          "refused", code == 0 and output.strip().endswith("OK"),
          output.strip()[-300:])


def test_the_pair_layout_brings_b_beside_a_in_any_frame():
    print("\n#250: the pair layout puts B on A's +x axis, 4 A away, whatever "
          "frame the two jobs' coordinates are in")
    import math

    from chemchi.tui import pairview

    first = [("C", 0.0, 0.0, 0.0), ("O", 1.4, 0.0, 0.0), ("H", -0.5, 0.9, 0.0)]

    def second_at(dx, dy, dz):
        return [("O", dx, dy, dz), ("O", dx + 1.5, dy, dz),
                ("C", dx + 0.7, dy + 1.0, dz)]

    def nearest(a, b):
        return min(math.dist(p[1:], q[1:]) for p in a for q in b)

    def centroid(molecule):
        return tuple(sum(atom[axis] for atom in molecule) / len(molecule)
                     for axis in (1, 2, 3))

    cases = [("B at A's own place", (0.0, 0.0, 0.0)),
             ("B 30 A along -x", (-30.0, 0.0, 0.0)),
             ("B 20 A along +y", (0.0, 20.0, 0.0)),
             ("B 30 A along +x", (30.0, 0.0, 0.0)),
             ("B 20 A along -z", (0.0, 0.0, -20.0))]
    for name, offset in cases:
        laid_a, laid_b = pairview.layout(first, 1, second_at(*offset), 0)
        gap = nearest(laid_a, laid_b)
        centre_a, centre_b = centroid(laid_a), centroid(laid_b)
        check(f"{name}: the nearest atoms are 4.0 A apart",
              abs(gap - 4.0) < 1e-6, f"{gap:.6f}")
        check(f"{name}: B's centroid is on A's +x side, sharing its y and z",
              centre_b[0] > centre_a[0]
              and abs(centre_b[1] - centre_a[1]) < 1e-6
              and abs(centre_b[2] - centre_a[2]) < 1e-6,
              f"A {centre_a} B {centre_b}")

    for name, offset in cases:
        laid_a, laid_b = pairview.layout(first, None, second_at(*offset), None)
        gap = nearest(laid_a, laid_b)
        check(f"{name}, no picks: the nearest atoms are 4.0 A apart, B on +x",
              abs(gap - 4.0) < 1e-6
              and centroid(laid_b)[0] > centroid(laid_a)[0],
              f"{gap:.6f} A {centroid(laid_a)} B {centroid(laid_b)}")


def test_the_pair_layout_never_leaves_b_inside_a_hollow_host():
    print("\npair view: when no move along +x brings the molecules 4 A apart, B is "
          "drawn wholly beyond A on +x, never inside it")
    import math
    from chemchi.tui import pairview

    # 24 C on a 9 A circle in the yz plane: no shift along x brings a small
    # molecule on the axis within 4 A of it.
    ring = [("C", 0.0, 9.0 * math.cos(2 * math.pi * k / 24),
             9.0 * math.sin(2 * math.pi * k / 24)) for k in range(24)]
    water = [("O", 30.0, 0.0, 0.0), ("H", 30.96, 0.0, 0.0), ("H", 29.76, 0.93, 0.0)]
    nearest = lambda a, b: min(math.dist(p[1:], q[1:]) for p in a for q in b)
    for picks in [(None, None), (0, 0)]:
        first, second = pairview.layout(ring, picks[0], water, picks[1])
        gap_x = min(p[1] for p in second) - max(p[1] for p in first)
        reached = abs(nearest(first, second) - 4.0) < 1e-6
        check(f"picks {picks}: 4.0 A apart, or else wholly beyond A on +x by 4.0 A",
              reached or abs(gap_x - 4.0) < 1e-6,
              f"nearest {nearest(first, second):.3f}, x gap {gap_x:.3f}")
        check(f"picks {picks}: B's centroid on A's +x side",
              sum(p[1] for p in second) / 3 > sum(p[1] for p in first) / 24 + 1e-6,
              f"{second}")

BLACK_BOX_TESTS = [
    'test_a_path_is_listed_and_drawn',
    'test_any_mode_is_drawn_and_described',
    'test_the_other_commands_answer_boundedly',
    'test_draft_writers_take_a_note',
    'test_note_refusals',
    'test_single_point_leaves_no_dangling_block',
    'test_boundary_hydrogens_are_one_warning',
    'test_a_crest_ensemble_is_a_path',
    'test_the_cli_refuses_a_running_crest_ensemble',
    'test_ordinary_commands_answer_for_every_program',
    'test_the_bond_change_set_from_a_mapped_reaction',
    'test_a_bond_change_set_ignores_the_order_the_reaction_writes',
    'test_the_writers_put_the_lowest_bond_formed_between_partners_first',
    'test_a_given_product_keeps_a_charge_separated_product',
    'test_a_neutral_homolysis_is_still_a_candidate',
    'test_a_formed_only_charge_separation_is_refused',
    'test_a_saturated_molecule_forms_no_bond',
    'test_one_partner_refuses_mapped_and_product',
    'test_the_candidates_file_keys_are_stable',
    'test_the_chain_refuses_a_schema_1_set_by_name',
    'test_a_folder_made_by_the_removed_chain_is_refused_by_status',
    'test_propose_product_json_keys',
    'test_refresh_crest_all_covers_every_flexible_partner',
    'test_consent_is_recorded_for_the_searches_identity',
    'test_a_changed_partner_asks_again',
    'test_a_thin_reused_search_is_refused_by_the_floor',
    'test_a_partner_of_unknown_charge_is_a_one_line_refusal',
    'test_a_refused_or_missing_partner_is_a_usage_error',
    'test_a_charged_candidate_is_planned_like_any_other',
    'test_a_supplied_pool_on_a_pair_names_its_partner_and_its_own_search',
    'test_a_supplied_pool_of_another_molecule_is_refused_for_a_pair',
    'test_host_point_writes_only_guest_jobs',
]

SLOW_TESTS = [
    "test_a_mapped_reaction_runs_two_starts",
]

TESTS = [
    "test_the_jobs_list_modules_stay_terminal_free",
    "test_the_xtb_pool_numbers_poses_by_energy",
    "test_a_reacted_xtb_pose_is_never_a_start",
    "test_a_path_is_listed_and_drawn",
    "test_an_neb_is_listed_and_drawn",
    "test_any_mode_is_drawn_and_described",
    "test_the_other_commands_answer_boundedly",
    "test_a_pass_starting_right_after_another_resumes_a_released_job",
    "test_the_full_states_follow_the_opened_and_running_jobs",
    "test_a_warm_start_opens_on_the_same_job",
    "test_a_row_carries_no_flag_marker",
    "test_a_flag_event_comes_only_from_the_opened_job",
    "test_the_walk_does_not_hold_the_screen",
    "test_the_relisting_matches_a_full_walk",
    "test_a_settled_directory_is_not_listed_again",
    "test_no_periodic_whole_tree_walk",
    "test_a_plateau_raises_no_event",
    "test_v_cycles_the_three_representations",
    "test_the_cell_size_comes_from_the_winsize",
    "test_the_side_column_resizes",
    "test_a_step_computes_the_bonds_once",
    "test_g_moves_atoms_between_the_layers",
    "test_g_refuses_after_a_slow_draft_read",
    "test_escape_backs_out_one_step",
    "test_draft_writers_take_a_note",
    "test_note_refusals",
    "test_single_point_leaves_no_dangling_block",
    "test_boundary_hydrogens_are_one_warning",
    "test_the_env_file_is_found_above_the_root",
    "test_every_command_module_is_registered",
    "test_the_project_copy_is_found_walking_up_and_the_user_copy_once",
    "test_the_line_is_printed_once_a_day",
    "test_xtb_and_crest_runs_are_jobs",
    "test_xtb_and_crest_processes_are_seen",
    "test_a_crest_ensemble_is_a_path",
    "test_the_cli_refuses_a_running_crest_ensemble",
    "test_ordinary_commands_answer_for_every_program",
    "test_the_bond_change_set_from_a_mapped_reaction",
    "test_a_bond_change_set_ignores_the_order_the_reaction_writes",
    "test_the_writers_put_the_lowest_bond_formed_between_partners_first",
    "test_the_set_file_keys_are_stable",
    "test_a_one_molecule_enumeration_keeps_every_symmetry_image",
    "test_a_one_molecule_rank_is_the_atom_list_order",
    "test_a_one_molecule_enumeration_computes_no_symmetry_key",
    "test_a_given_product_keeps_a_charge_separated_product",
    "test_a_neutral_homolysis_is_still_a_candidate",
    "test_a_formed_only_charge_separation_is_refused",
    "test_a_marked_symmetry_image_is_a_real_image",
    "test_a_saturated_molecule_forms_no_bond",
    "test_one_partner_refuses_mapped_and_product",
    "test_the_candidates_file_keys_are_stable",
    "test_the_chain_refuses_a_schema_1_set_by_name",
    "test_a_folder_made_by_the_removed_chain_is_refused_by_status",
    "test_a_planned_folder_holding_an_old_chain_job_is_still_read_by_status",
    "test_a_broken_plan_beside_an_old_chain_job_is_named_by_status",
    "test_the_changes_json_keys_and_registration",
    "test_the_duplicate_rule_merges_swapped_symmetric_atoms",
    "test_the_shortlist_is_the_closest_forming_distances",
    "test_a_one_molecule_shortlist_is_the_closest_forming_distances",
    "test_propose_product_json_keys",
    "test_a_product_with_many_hydrogens_is_mapped_in_seconds",
    "test_plan_json_keys_are_stable",
    "test_refresh_crest_all_covers_every_flexible_partner",
    "test_consent_is_recorded_for_the_searches_identity",
    "test_a_changed_partner_asks_again",
    "test_a_thin_reused_search_is_refused_by_the_floor",
    "test_chunk_progress_reaches_the_person_while_the_search_runs",
    "test_a_partner_of_unknown_charge_is_a_one_line_refusal",
    "test_a_refused_or_missing_partner_is_a_usage_error",
    "test_hit_is_the_answering_candidates_set",
    "test_the_seed_set_is_in_the_table",
    "test_a_charged_candidate_is_planned_like_any_other",
    "test_a_crash_in_one_guess_ends_only_it",
    "test_timings_hold_only_jobs_started",
    "test_chemchi_overhead_on_an_orca_job",
    "test_a_changed_bond_graph_member_leaves_the_rigid_pool",
    "test_a_flexible_molecules_changed_identity_refreshes_and_refuses_b",
    "test_a_supplied_pool_is_renumbered_into_the_molecules_order",
    "test_a_supplied_pool_refuses_another_molecule_and_a_search_flag",
    "test_a_supplied_pool_on_a_pair_names_its_partner_and_its_own_search",
    "test_a_supplied_pool_of_another_molecule_is_refused_for_a_pair",
    "test_ts_refuses_pool_on_planned_folder",
    "test_timings_name_every_job",
    "test_first_steps_are_counted_apart",
    "test_a_same_graph_reaction_is_counted_and_marked",
    "test_status_text_prints_only_findings_unless_all",
    "test_a_failed_irc_retries_on_the_next_ts",
    "test_crest_runs_gfnff_dynamics_and_gfn2_optimisation",
    "test_a_merged_candidates_set_can_be_the_hit",
    "test_host_point_writes_only_guest_jobs",
    "test_a_mapped_reaction_runs_two_starts",
    "test_the_pair_layout_turns_the_picks_face_to_face",
    "test_the_pair_layout_brings_b_beside_a_in_any_frame",
    "test_the_pair_layout_never_leaves_b_inside_a_hollow_host",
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
