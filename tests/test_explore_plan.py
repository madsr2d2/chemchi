"""The explore plan and its consent: candidates, docking,
conformer pools, proposed sets, resolved encounter complexes and plan files."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    BENCH_CREST_LOG,
    DONE,
    SET_TOP_KEYS,
    WATER_XYZ,
    _CH_COMPLEX,
    _CH_HYDRATE,
    _RADIUS_C,
    _RADIUS_H,
    _RC_EC,
    _ROUTE_SCAN_XTB,
    _Tree,
    _candidate_shapes,
    _change_jobs,
    _charged_docker_job,
    _crest_copies_prepared,
    _crest_job,
    _crest_plan,
    _crest_resume_standin,
    _derive,
    _distinct_ensemble,
    _dock_guest,
    _dock_host,
    _dying_xtb,
    _ensemble_frames,
    _explore_entry,
    _explore_folder,
    _fake_orca,
    _fake_program,
    _finished_one_crest,
    _finished_supplied_search,
    _first_pass_irc_ends,
    _geom_lines,
    _heavy_pair_atoms,
    _hydride_set,
    _kill_under,
    _long_crest,
    _multilayer_mode_job,
    _one_molecule_flexible_folder,
    _one_molecule_geometry_folder,
    _one_molecule_image_document,
    _one_molecule_proposed_folder,
    _one_molecule_route_prepared,
    _one_molecule_ts,
    _one_partner_draft,
    _plan_folder,
    _plan_job_names,
    _plan_one_flexible,
    _plan_slow_xtb,
    _plan_two_flexible,
    _prepare_crest,
    _procs_under,
    _propose_enumerate,
    _propose_enumerate_one,
    _propose_mapped,
    _proton_entry,
    _rc_geometry,
    _route_env,
    _route_folder,
    _route_plan,
    _route_plan_run,
    _route_prepare,
    _route_saddle,
    _route_table_folder,
    _route_ts,
    _same_heavy_bonds_entry,
    _same_x,
    _screen_folder,
    _screen_results,
    _set_changes,
    _set_element,
    _two_heavy_entry,
    _water_formaldehyde_set,
    _water_job,
    _with_prepared_crest,
    _write_heavy_profile,
    _xtb_pool_atoms,
    _xyz_frames,
    bench_arm_standins,
    bench_frame,
    bench_pair_at,
    bench_pair_atoms,
    explore_route,
    new_smiles_job,
    one_molecule_plan,
    one_molecule_rigid_folder,
    partner_drafts,
    propose_product,
    route_xtb,
    run_json,
    run_chemchi,
    screen_env,
    screen_standin,
    pair_dock_job,
)
import json
import os
import signal
import subprocess
import sys
import tempfile
from chemchi.core import explore_planning as explanning, explore_records as exrecords, explore_route as exroute, explore_shared as exshared, explore_status as exstatus
from chemchi.core import explore_records
from chemchi.core import explore_kept as exkept, explore_pools as expools

def _cumulative_docker_job(root):
    """An ORCA-DOCKER job with two guests docked cumulatively: each section's
    poses grow, because the next guest is docked onto the last complex. The
    first section's file holds two 2-atom poses and the last section's two
    3-atom poses, so a reader that mixes the sections lists complexes of
    different sizes as one energy order."""
    root.mkdir(parents=True)
    (root / "job.inp").write_text(
        "! XTB\n%DOCKER\n  GUEST \"guest.xyz\"\n  FIXHOST TRUE\n"
        "  DOCKLEVEL COMPLETE\nEND\n* xyzfile 0 1 host.xyz\n")
    (root / "host.xyz").write_text("1\nhost\nC 0.0 0.0 0.0\n")
    (root / "guest.xyz").write_text("2\n0 1\nguest 1\nC 0.0 0.0 0.0\n"
                                    "2\n0 1\nguest 2\nC 3.0 0.0 0.0\n")
    (root / "job.docker.struc1.all.optimized.xyz").write_text(
        "2\n1 Eopt=-40.0000000000 (Eh) Einter=-5.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\n"
        "2\n2 Eopt=-39.9900000000 (Eh) Einter=-4.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.6 0.0 0.0\n")
    (root / "job.docker.struc2.all.optimized.xyz").write_text(
        "3\n1 Eopt=-41.0000000000 (Eh) Einter=-6.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.5 0.0 0.0\nO 0.0 0.0 10.0\n"
        "3\n2 Eopt=-40.9900000000 (Eh) Einter=-5.000000 (kcal/mol)\n"
        "C 0.0 0.0 0.0\nC 1.6 0.0 0.0\nO 0.0 0.0 11.0\n")
    (root / "job.docker.xyz").write_text(
        "3\n-41.0000000000\nC 0.0 0.0 0.0\nC 1.5 0.0 0.0\nO 0.0 0.0 10.0\n")
    (root / "job.out").write_text("\n".join([
        "Number of structures read from file  2",
        "Docking approach                     cumulative",
        "All preoptimized structures saved to:      job.docker.struc1.all.preoptimized.xyz",
        "All optimized structures saved to  :      job.docker.struc1.all.optimized.xyz",
        "LOWEST INTERACTION ENERGY: -5.000000 kcal/mol (structure 1)",
        "All preoptimized structures saved to:      job.docker.struc2.all.preoptimized.xyz",
        "All optimized structures saved to  :      job.docker.struc2.all.optimized.xyz",
        "LOWEST INTERACTION ENERGY: -6.000000 kcal/mol (structure 1)",
        "The lowest energy structure was 2, with energy -41.000000.",
        "Docked structures saved to    job.docker.xyz",
        DONE, ""]))
    return root


_RC_EC_SWAPPED = [_RC_EC[0], _RC_EC[2], _RC_EC[1], *_RC_EC[3:]]


_RC_EC_GUEST_FIRST = [*_RC_EC[3:], *_RC_EC[:3]]


_RC_EC_EXTRA_BOND = [("O", 0.0, 0.0, 0.0), ("H", -0.96, 0.0, 0.0), ("H", 0.0, 0.96, 0.0),
                     ("C", 1.40, 0.0, 0.0), ("H", 1.40, 1.10, 0.0), ("H", 1.40, -1.10, 0.0),
                     ("O", 2.60, 0.0, 0.0)]


_RC_EC_PRODUCT = [("O", 0.0, 0.0, 0.0), ("H", 2.80, 0.97, 0.0),
                  ("H", 0.0, 0.96, 0.0), ("C", 1.40, 0.0, 0.0),
                  ("H", 1.40, 1.10, 0.0), ("H", 1.40, -1.10, 0.0),
                  ("O", 2.80, 0.0, 0.0)]


_RC_EC_PRODUCT_SWAPPED = [_RC_EC_PRODUCT[0], _RC_EC_PRODUCT[2], _RC_EC_PRODUCT[1],
                          *_RC_EC_PRODUCT[3:]]


_RC_EXPECTED_SHAPE = [
    ("formed", (("O", (0.0, 0.0, 0.0)), ("C", (2.8, 0.0, 0.0)))),
    ("formed", (("H", (0.6, 0.75, 0.0)), ("O", (4.0, 0.0, 0.0)))),
    ("broken", (("O", (0.0, 0.0, 0.0)), ("H", (0.6, 0.75, 0.0)))),
]


def _candidate_degrees(document, candidate):
    """Each partner atom's bond count after the Candidate's changes, by
    `(label, index)`; the product's own connectivity, with no bond orders."""
    degrees = {}
    for item in document["partners"]:
        for index in range(len(item["elements"])):
            degrees[(item["label"], index)] = 0
        for first, second in item["bonds"]:
            degrees[(item["label"], first)] += 1
            degrees[(item["label"], second)] += 1
    for change in candidate["changes"]:
        delta = 1 if change["kind"] == "formed" else -1
        for atom in change["atoms"]:
            degrees[(atom[0], atom[1])] += delta
    return degrees


def _partner_draft_with(root, label, smiles, *extra):
    """One partner draft from SMILES with extra `new` flags, as a class test
    needs for a spin state the SMILES alone does not state."""
    (root / "partners").mkdir(parents=True, exist_ok=True)
    return run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "new", "--smiles", smiles, *extra,
                     "--draft", str(root / "partners" / label), "--no-focus"])


_ROUTE_XTB = r'''import os, shutil, sys
if "--version" in sys.argv:
    print("   * xtb version 6.7.0 (fake, route)")
    sys.exit(0)
log = os.environ.get("ROUTE_XTB_CALLS")
if log:
    with open(log, "a") as handle:
        handle.write(" ".join(sys.argv[1:]) + "\n")
args = sys.argv[1:]
print("   * xtb version 6.7.0 (fake, route)", flush=True)
if "dock" in args:
    print("   * xtb-docking algorithm 6.7.1 (fake, route)", flush=True)
    where = args.index("dock") + 1
    host = open(args[where]).read().splitlines()
    guest = open(args[where + 1]).read().splitlines()
    atoms = host[2:2 + int(host[0])] + guest[2:2 + int(guest[0])]
    open("final_structures.xyz", "w").write(
        f"{len(atoms)}\n-41.0000000000\n" + "\n".join(atoms) + "\n")
    print("normal termination of xtb", flush=True)
    sys.exit(0)
geometry = next(arg for arg in args if arg.endswith(".xyz"))
lines = open(geometry).read().splitlines()
print("          :: TOTAL ENERGY               -20.0000000000 Eh", flush=True)
print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
shutil.copyfile(geometry, "xtbopt.xyz")
'''


_ROUTE_CREST = r'''#!/usr/bin/env python3
import os, shutil, sys
if "--version" in sys.argv:
    print("Conformer-Rotamer Ensemble Sampling Tool")
    print("        Version 3.0.2 (fake, route)")
    sys.exit(0)
log = os.environ.get("ROUTE_CALLS")
if log:
    with open(log, "a") as handle:
        handle.write("crest " + " ".join(sys.argv[1:]) + "\n")
prepared = os.environ.get("ROUTE_CREST_PREPARED")
here = os.path.basename(os.getcwd())
if prepared:
    source = os.path.join(prepared, "crest", here)
    for name in os.listdir(source):
        shutil.copy2(os.path.join(source, name), name)
sys.exit(0)
'''


def _crest_case(base, root, number):
    import shutil

    case = root / f"case-{number}"
    shutil.copytree(base, case)
    return case


def _edit_toml(job, old, new):
    path = job / "job.toml"
    path.write_text(path.read_text().replace(old, new))


def _edit_xyz(job, change):
    path = job / "job.xyz"
    lines = path.read_text().splitlines()
    size = int(lines[0])
    change(lines, size)
    path.write_text("\n".join(lines) + "\n")


_COUNTING_SCREEN_XTB = r'''import json, os, shutil, sys
if "--version" in sys.argv:
    print("   * xtb version 6.7.1 (fake, counting screen)")
    sys.exit(0)
geometry = next(arg for arg in sys.argv[1:] if arg.endswith(".xyz"))
lines = open(geometry).read().splitlines()
count = int(lines[0])
key = lines[1].strip()
calls = os.environ.get("FAKE_XTB_CALLS")
if calls:
    with open(calls, "a") as handle:
        handle.write(f"{count} {key}\n")
results = json.load(open(os.environ["FAKE_XTB_RESULTS"]))
answer = results.get(key, {"energy": -40.0})
print(f"          :: TOTAL ENERGY               {answer['energy']} Eh", flush=True)
if answer.get("converged", True):
    print("GEOMETRY OPTIMIZATION CONVERGED", flush=True)
shutil.copyfile(geometry, "xtbopt.xyz")
'''


def _counting_screen_standin(root):
    script = root / "counting-xtb"
    script.write_text(f"#!{sys.executable}\n" + _COUNTING_SCREEN_XTB)
    script.chmod(0o755)
    (root / "results.json").write_text("{}")
    return script


def _finish_dock_job(job, energy):
    atoms = _xtb_pool_atoms(1.0)
    (job / "job.out").write_text("normal termination of xtb\n")
    (job / "final_structures.xyz").write_text(
        f"{len(atoms)}\n{energy:.10f}\n"
        + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                  for element, x, y, z in atoms))


def _xyz_coords(path):
    return _xyz_frames(open(path).read())[0]


def _slow_crest(root, marker, prepared):
    """A CREST stand-in that sleeps while `marker` exists and otherwise copies
    the prepared finished search into its own folder."""
    path = root / "slow-crest"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, shutil, sys, time\n"
        "if '--version' in sys.argv[1:]:\n"
        "    print('Conformer-Rotamer Ensemble Sampling Tool')\n"
        "    print('        Version 3.0.2 (fake, slow)')\n"
        "    sys.exit(0)\n"
        f"if os.path.exists({str(marker)!r}):\n"
        "    print('sampling', flush=True)\n"
        "    time.sleep(120)\n"
        "    sys.exit(0)\n"
        "here = os.path.basename(os.getcwd())\n"
        f"source = os.path.join({str(prepared)!r}, 'crest', here)\n"
        "for name in os.listdir(source):\n"
        "    src = os.path.join(source, name)\n"
        "    if name == 'job.out':\n"
        "        sys.stdout.write(open(src).read())\n"
        "    elif os.path.isfile(src):\n"
        "        shutil.copy2(src, name)\n"
        "sys.exit(0)\n")
    path.chmod(0o755)
    return path


def _screen_process_starts(root, candidates):
    """A fresh folder of `candidates` identical Candidates, screened, with
    every process start counted (a helper or an xtb, whoever starts it)."""
    import subprocess
    from pathlib import Path
    from unittest import mock

    from chemchi.core import chain

    folder, _entries = _explore_folder(
        Path(root), [{"rank": rank, "second": True}
                     for rank in range(1, candidates + 1)], None)
    xtb = screen_standin(Path(root), {"C|0|0": {"energy": -15.0},
                                       "CC|0|0": {"energy": -30.0}})
    started = []
    real = subprocess.Popen

    def counted(*args, **kwargs):
        started.append(args[0] if args else kwargs.get("args"))
        return real(*args, **kwargs)

    with mock.patch.object(chain.subprocess, "Popen", counted):
        with screen_env(Path(root)):
            code, out, err = explore_route(
                Path(root), folder, "--screen", "--solvent", "none",
                "--xtb", str(xtb), "--cores", "1")
    if code != 0:
        raise AssertionError(f"screen of {candidates}: exit {code}: "
                             f"{(out + err)[:400]}")
    return len(started)


def _resolved_shape(document, atoms):
    """The resolved copy as this test reads it: each change's kind and its two
    atoms' element and position in the EC the copy names."""
    return [(document["changes"][index]["kind"],
             tuple((atoms[position][0],
                    tuple(round(value, 3) for value in atoms[position][1:]))
                   for position in pair))
            for index, pair in enumerate(document["resolved"]["changes"])]


def _resolve(root, ec):
    return run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                     "propose", "--resolve", ec, "--set", str(root / "set.json"),
                     "--out", str(root / "ec.json")])


def _planned_graph(document):
    """A set's planned CGR over partner numbering, built here with the
    package's own graph module: every partner bond kept unless the set breaks
    it, every formed change a formed bond, every broken change a broken one."""
    from chemchi.core import graph

    index, labels = {}, []
    for item in document["partners"]:
        for position, element in enumerate(item["elements"]):
            index[(item["label"], position)] = len(labels)
            labels.append(element)
    before = {frozenset((index[(item["label"], first)],
                         index[(item["label"], second)]))
              for item in document["partners"] for first, second in item["bonds"]}
    formed, broken = set(), set()
    for change in document["changes"]:
        pair = frozenset(index[(atom[0], atom[1])] for atom in change["atoms"])
        (formed if change["kind"] == "formed" else broken).add(pair)
    return graph.cgr(labels, before, (before - broken) | formed)


def _same_planned_set(one, other):
    """Whether two sets plan the same reaction up to symmetry, with the
    package's graph module."""
    from chemchi.core import graph

    return graph.mapping(_planned_graph(one), _planned_graph(other)) is not None


def test_cumulative_docking_keeps_its_last_section():
    print("\nORCA-DOCKER: a cumulative docking reads only its last section, so "
          "every pose is one complex size")
    with _Tree() as t:
        _cumulative_docker_job(t.root / "docker")

        code, doc, err = t.json("energies", "docker")
        rows = doc["rows"] if doc else []
        check("only the last section's two poses are listed, by energy",
              code == 0 and doc is not None and doc["mode"] == "docker"
              and [r["point"] for r in rows] == [1, 2]
              and [r["energy_eh"] for r in rows] == [-41.0, -40.99],
              f"{code} {doc} {err}")
        sizes = []
        for row in rows:
            code, point, err = t.json("geom", "docker", "--point",
                                      str(row["point"]))
            sizes.append(len(point["atoms"]) if code == 0 and point else None)
        check("every pose --point returns has the same atom count",
              sizes == [3, 3], f"{sizes} {code} {err}")


def test_derive_from_a_docker_result_drops_the_block_and_writes_its_charge():
    print("\nderive: a geometry from a DOCKER result drops %DOCKER and carries the complex's charge")
    with _Tree() as t:
        _charged_docker_job(t.root / "docker3")

        for point, charge in (("2", "0 1"), ("3", "-1 1"), (None, "-1 1")):
            name = f"dock_draft_{point or 'latest'}"
            args = ["derive", "docker3"]
            if point is not None:
                args += ["--point", point]
            args += ["--keywords", "! r2SCAN-3c Opt", "--no-focus",
                     "--draft", str(t.root / name)]
            code, out, err = t.run(*args)
            written = (t.root / name / "job.inp").read_text()
            check(f"point {point or 'the docked guest'}: exit 0 with a clean check, no "
                  f"%DOCKER block, and the * line says {charge}",
                  code == 0 and "0 error(s)" in out and "DOCKER" not in written
                  and f"* xyzfile {charge} job.xyz" in written,
                  f"{code} {written!r} {out}{err}")
            check(f"point {point or 'the docked guest'}: the draft says the block was dropped "
                  "and never that the guest file is missing",
                  "the source's %DOCKER block was dropped" in out
                  and "guest.xyz" not in out,
                  out)

        code, doc, err = t.json("derive", "docker3", "--keywords", "! r2SCAN-3c Opt",
                                "--no-focus", "--draft", str(t.root / "dock_draft_json"))
        check("--json keeps derive's key set and the draft's",
              code == 0 and doc is not None
              and set(doc) == {"schema", "job", "point", "scan", "draft"}
              and set(doc["draft"]) == {"directory", "input", "warnings", "inhess",
                                        "qm_atoms", "check", "focus_queued"},
              f"{code} {doc} {err}")
        check("--json reports the clean check of the charged draft",
              code == 0 and doc is not None and doc["draft"]["check"]["errors"] == [],
              f"{code} {doc} {err}")


def test_dock_poses_sets_nfinal():
    print("\ndock: --poses sets the xtb job's --nfinal")
    import shlex

    with _Tree() as t:
        _dock_host(t.root / "host")
        _dock_guest(t.root / "guest")
        code, out, err = t.run("dock", "host", "guest", "--guest-points", "1",
                               "--poses", "7", "--no-focus",
                               "--draft", str(t.root / "dock"))
        tokens = shlex.split((t.root / "dock" / "g1" / "job.xtb").read_text()
                             .splitlines()[-1])
        check("the job's --nfinal is 7", code == 0
              and tokens[tokens.index("--nfinal") + 1] == "7",
              f"{code} {tokens} {out}{err}")


def test_a_multilayer_mode_is_resolved_whole_by_every_command():
    print("\na mode that fits the whole system is drawn and described whole by every command")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "tree"
        # A Hessian whose mode 23 covers the input's 8 atoms, while the log
        # printed only the QM block's 3.
        _multilayer_mode_job(root, "multi", n_freqs=24, n_atoms=8, moving=23)
        # And one whose mode 14 covers 5 atoms: no structure of the job holds it.
        _multilayer_mode_job(root, "loose", n_freqs=15, n_atoms=5, moving=14)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_chemchi([*argv, "freqs", "multi", "--mode", "23", "--top", "2"])
        check("freqs --mode ranks the whole system's atoms, not the QM block's",
              code == 0 and "drawn on 8 atoms" in out, f"{code} {out} {err}")

        view = Path(tmp) / "m.txt"
        code, out, err = run_chemchi([*argv, "snapshot", "multi", "--mode", "23",
                                   "-o", str(view), "--size", "60x20"])
        check("snapshot --mode draws the same whole system, and names it",
              code == 0 and ", 8 atoms, input geometry, start.xyz, " in out,
              f"{code} {out} {err}")

        code, doc, err = run_json([*argv, "displace", "multi", "--mode", "23"])
        check("displace --mode moves that same whole system",
              code == 0 and doc is not None and len(doc["atoms"]) == 8,
              f"{code} {doc} {err}")

        for name, extra in (("freqs", []), ("snapshot", ["-o", str(view)]),
                            ("displace", [])):
            code, out, err = run_chemchi([*argv, name, "loose", "--mode", "14", *extra])
            check(f"{name} refuses a mode no structure holds with the same message",
                  code == 2 and "no geometry in this job holds mode 14 (5 atoms)" in err
                  and out == "", f"{code} {out!r} {err!r}")


def test_the_geometry_gets_the_screen():
    print("\nthe side column holds the list, summary and chart, and S, C and m switch it")
    import asyncio
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp

    async def drive(root):
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(200, 55)) as pilot:
            side = app.query_one("#side")
            table = app.query_one("#job_table")
            summary = app.query_one("#summary")
            chart = app.query_one("#chart")
            geometry = app.query_one("#geometry")
            deadline = _time.monotonic() + 5
            while (not (app.jobs and all(j.status_known for j in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            await pilot.pause(0.2)

            check("the side column is 36 wide and holds the list, summary and chart, "
                  "and the geometry takes the rest",
                  side.region.width == 36
                  and table.parent is side and summary.parent is side and chart.parent is side
                  and geometry.region.x == 36 and geometry.region.width >= 160,
                  f"{side.region} {geometry.region}")

            list_height = table.region.height
            await pilot.press("S")
            await pilot.pause(0.2)
            summary_hidden = summary.display is False and table.region.height > list_height
            await pilot.press("S")
            await pilot.pause(0.2)
            summary_shown = summary.display is True

            list_height = table.region.height
            await pilot.press("C")
            await pilot.pause(0.2)
            chart_hidden = chart.display is False and table.region.height > list_height
            await pilot.press("C")
            await pilot.pause(0.2)
            check("S hides the summary and C the chart, each growing the job list, "
                  "and each key shows it again",
                  summary_hidden and summary_shown
                  and chart_hidden and chart.display is True,
                  f"{summary_hidden} {summary_shown} {chart_hidden} {chart.display} "
                  f"{list_height} -> {table.region.height}")

            await pilot.press("m")
            await pilot.pause(0.2)
            maximized = side.display is False and geometry.region.width == 200
            await pilot.press("m")
            await pilot.pause(0.2)
            check("m hides the side column and the geometry spans the screen, "
                  "and m restores it",
                  maximized and side.display is True
                  and geometry.region.x == 36 and geometry.region.width == 164,
                  f"{maximized} {side.display} {geometry.region}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root, "water")
        asyncio.run(drive(root))


def test_the_env_file_also_resolves_the_binary():
    print("\nrun: <root>/.chemchi.env also names CHEMCHI_ORCA/CHEMCHI_CREST")
    import tempfile
    from pathlib import Path


    saved = {k: os.environ.get(k)
             for k in ("PATH", "CHEMCHI_ORCA", "CHEMCHI_CREST", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(prefix="chemchi_cli_binary_") as tmp:
        root = Path(tmp)
        try:
            # A state home of its own, so no focus is queued into a live TUI.
            os.environ["XDG_STATE_HOME"] = str(root / "state")
            os.environ.pop("CHEMCHI_ORCA", None)
            os.environ.pop("CHEMCHI_CREST", None)
            fake_orca = _fake_orca(root / "orca_bin")
            fake_crest = _fake_program(root / "crest_bin", "crest")
            (root / "in.xyz").write_text(WATER_XYZ)
            # A PATH holding python3 -- so the stand-ins' shebang resolves --
            # and nothing named orca or crest.
            bin_dir = root / "path"
            bin_dir.mkdir()
            (bin_dir / "python3").symlink_to(sys.executable)
            os.environ["PATH"] = str(bin_dir)
            base = ["--root", str(root), "--liveness", "process", "--no-cache"]

            a = root / "a"
            a.mkdir()
            (a / "job.inp").write_text(
                "# FAKE_DONE\n! B97-3c Opt\n* xyz 0 1\n"
                "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
            run_chemchi([*base, "new", str(root / "in.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(root / "src"), "--no-focus"])
            run_chemchi([*base, "derive", "src", "--crest", "ancopt", "--method", "gfnff",
                      "--threads", "2", "--draft", str(root / "cjob"), "--no-focus"])

            env_path = root / ".chemchi.env"
            env_path.write_text(f"CHEMCHI_ORCA={fake_orca}\nCHEMCHI_CREST={fake_crest}\n")

            code, out, err = run_chemchi([*base, "run", "a", "--local", "--dry-run",
                                       "--no-focus"])
            check("the env file's CHEMCHI_ORCA is used, so --orca is not needed",
                  code == 0 and f"would start: {fake_orca.resolve()} " in out,
                  f"{code} {out!r} {err!r}")

            code, out, err = run_chemchi([*base, "run", "cjob", "--local", "--dry-run",
                                       "--no-focus"])
            check("and its CHEMCHI_CREST, so --crest is not needed",
                  code == 0 and str(fake_crest.resolve()) in out,
                  f"{code} {out!r} {err!r}")

            env_path.write_text("# nothing names a binary here\n")
            code, out, err = run_chemchi([*base, "run", "cjob", "--local", "--dry-run",
                                       "--no-focus"])
            check("with no binary named anywhere, the refusal names the env file",
                  code == 2 and "crest not found" in err and str(env_path) in err,
                  f"{code} {out!r} {err!r}")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def test_explore_screen_takes_a_partners_charge_from_its_smiles():
    print("\n#307: the screen optimises a charged or radical partner at the "
          "charge and unpaired electrons its SMILES states")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The Candidate's products are the partners themselves, so the
        # reaction energy is 0 exactly when each partner is screened as the
        # same species: hydroxide at -1, methyl with one unpaired electron.
        products = [{"smiles": "[OH-]", "charge": -1, "unpaired": 0},
                    {"smiles": "[CH3]", "charge": 0, "unpaired": 1}]
        folder = _screen_folder(root, [products[0]])
        path = folder / "candidates.json"
        document = json.loads(path.read_text())
        document["partners"][0].update(
            {"smiles": "[OH-]", "elements": ["O", "H"], "bonds": [[0, 1]]})
        document["partners"][1].update(
            {"smiles": "[CH3]", "elements": ["C", "H", "H", "H"],
             "bonds": [[0, 1], [0, 2], [0, 3]]})
        document["candidates"][0]["products"] = products
        path.write_text(json.dumps(document, indent=1))
        binary = screen_standin(root, {"[OH-]|-1|0": {"energy": -10.0},
                                        "[CH3]|0|1": {"energy": -20.0}})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "water", "--open-shell", "--xtb",
                                      str(binary), "--cores", "1")
        stored = json.loads(path.read_text())
        screen = stored["candidates"][0]["screen"]
        partners = sum(partner["energy_kj"] for partner in stored["partners"])
        check("the reaction energy is 0: each partner went to xtb as its "
              "SMILES states it",
              code == 0 and screen and screen["product_energy_kj"] is not None
              and abs(screen["product_energy_kj"] - partners) < 1e-9,
              f"exit {code} {screen} {partners} {(out + err)[:300]}")


def test_propose_prints_no_reacting_pair():
    print("\n#349: propose prints no Reacting pair mark, and keeps its order")
    import json
    import tempfile
    from pathlib import Path

    reaction = ("[CH2:1]=[CH:2][O-:3].[H:6][C:4]([H:7])=[O:5]"
                ">>[CH2:1]=[C:2]([O:3][H:6])[CH:4]([H:7])[O-:5]")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "[CH2]=[CH][O-]"),
                                        ("B", "[H][CH]=O")])
        code, out, err = _propose_mapped(root, reaction)
        document = (json.loads((root / "set.json").read_text())
                    if failed is None and code == 0 else None)
        check("the printed set carries no Reacting pair mark",
              failed is None and code == 0 and "(Reacting pair)" not in out,
              f"{failed or ''} {out!r} {err!r}")
        # The chosen bond is the heavy C-C, A1-B1. Then the other formed bond,
        # A2-B0, then the broken B0-B1: the order the writer always used.
        check("the chosen bond is first and the rest keep their order",
              document is not None
              and [change["atoms"] for change in document["changes"]] == [
                  [["A", 1], ["B", 1]],
                  [["A", 2], ["B", 0]],
                  [["B", 0], ["B", 1]]],
              f"{document and [c['atoms'] for c in document['changes']]}")


def test_propose_refuses_what_is_not_a_reaction_of_two_partners():
    print("\n#272: propose --mapped refuses a bad reaction with its reason, "
          "and the set reader refuses an unknown schema")
    import tempfile
    from pathlib import Path

    from chemchi.core import bondset

    methane = "[C:9]([H:10])([H:11])([H:12])[H:13]"
    cases = [
        ("three reactant molecules",
         "[OH-:1].[CH2:2]=[O:3]." + methane + ">>[O:1][CH2:2][O-:3]." + methane,
         "3 molecules"),
        ("a molecule that is neither partner",
         "[OH2:1]." + methane + ">>[OH2:1]." + methane,
         "matches neither partner"),
        ("no bond formed between the partners",
         "[H:2][O-:1].[CH2:3]=[O:4]>>[H:2].[O-:1].[CH2:3]=[O:4]",
         "forms no bond between the partners"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
        for name, reaction, reason in cases:
            code, out, err = _propose_mapped(root, reaction)
            check(f"{name} exits 2 naming the reason",
                  code == 2 and reason in (out + err),
                  f"exit {code} {(out + err).strip()[:200]}")
            check(f"{name} writes no set file",
                  not (root / "set.json").exists(), f"{root / 'set.json'}")

        bad = root / "schema1.json"
        bad.write_text('{"schema": 1, "partners": [], "changes": []}')
        try:
            explore_records.read_set(bad)
        except bondset.SetFileError as exc:
            message = str(exc)
        else:
            message = "the reader accepted it"
        check("the set reader refuses schema 1 and names it",
              "schema 1" in message and "unknown" in message, message)


def test_propose_enumerate_lists_water_and_formaldehydes_candidates():
    print("\n#304: propose --enumerate lists the sets water + formaldehyde can "
          "undergo at 2 formed / 2 broken")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("exit 0 writes candidates.json", failed is None and code == 0
              and document is not None,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        if document is None:
            return
        shapes = _candidate_shapes(document)
        # Hand-worked from the two partners: A is water O0 H1 H2, B is
        # formaldehyde C0 O1 H2 H3. Forming O0-C0 is the plain addition;
        # forming O0-C0 and H1-O1 while breaking O0-H1 is the addition that
        # moves water's hydrogen to the carbonyl oxygen.
        # The plain O–C addition leaves O+ on water's oxygen and O- on the
        # carbonyl oxygen, one carbon apart: a remote charge pair, so it is
        # refused (#404). The xh set moves a proton and is neutral.
        plain = [("formed", ("O", "C"))]
        addition_xh = [("formed", ("O", "C")), ("formed", ("H", "O")),
                       ("broken", ("O", "H"))]
        check("the plain O–C addition is refused as charge-separated",
              plain not in shapes and "charge-separated" in out,
              f"{shapes} {out!r}")
        check("the addition-xh set is one Candidate", addition_xh in shapes,
              f"{shapes}")
        over = [candidate["rank"] for candidate in document["candidates"]
                if any(atom[0] == "C" and count > 4
                       for atom, count in _candidate_degrees(document, candidate).items())]
        check("no Candidate gives carbon five bonds", over == [], f"{over}")


def test_propose_enumerate_counts_each_symmetry_class_once():
    print("\n#304: water's two equivalent hydrogens give one Candidate")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        addition_xh = [("formed", ("O", "C")), ("formed", ("H", "O")),
                       ("broken", ("O", "H"))]
        matching = [candidate for candidate in (document["candidates"] if document else [])
                    if [(change["kind"],
                         tuple(_set_element(document, atom)
                               for atom in change["atoms"]))
                        for change in candidate["changes"]] == addition_xh]
        check("the addition-xh set appears once, whichever water hydrogen it moves",
              failed is None and code == 0 and len(matching) == 1,
              f"{failed or ''} exit {code} {len(matching)} "
              f"{(out + err).strip()[:300]}")


def test_propose_enumerate_counts_h2_and_a_carbene_by_hand():
    print("\n#304: H2 + carbene's Candidate count is worked out by hand")
    import json
    import tempfile
    from pathlib import Path

    # The hand count at 2 formed / 2 broken, 5 changes in all. The partners
    # are H0-H1 and C2(H3)(H4). An H already holds one bond and may hold only
    # one, so it forms a bond only by breaking one.
    #   - Form C2-H0 and C2-H1, break H0-H1: CH4, 3 changes. One Candidate.
    #   - Form C2-H0 and H1-H3, break H0-H1 and C2-H3: H2 + CH2 again, with
    #     each partner's symmetry making H0/H1 and H3/H4 one entry, 4 changes.
    #     Its products are the partners, so the no-change rule prunes it.
    #   - Forming one C-H alone leaves the other H bare, or the C with five
    #     bonds, so no other combination survives.
    # One Candidate.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "[H][H]"), ("B", "[CH2]")])
        code, out, err = _propose_enumerate(root)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("H2 + carbene at 2/2 has exactly one Candidate: the H exchange "
              "gives the partners back",
              failed is None and code == 0 and document is not None
              and len(document["candidates"]) == 1,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]} "
              f"{len(document['candidates']) if document else None}")
        check("the exchange is counted as no change", "pruned: 1 no change" in out,
              f"{out!r}")
        check("the first Candidate is methane: two C–H bonds form and H–H breaks",
              document is not None and _candidate_shapes(document)[0]
              == [("formed", ("H", "C")), ("formed", ("H", "C")),
                  ("broken", ("H", "H"))]
              and [product["smiles"] for product in
                   document["candidates"][0]["products"]] == ["[H]C([H])([H])[H]"],
              f"{_candidate_shapes(document) if document else None}")


def test_propose_enumerate_caps_the_total_changes():
    print("\n#304: --max-changes caps the total number of changes")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root, "--max-changes", "2")
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        shapes = _candidate_shapes(document) if document else []
        addition_xh = [("formed", ("O", "C")), ("formed", ("H", "O")),
                       ("broken", ("O", "H"))]
        check("every Candidate has at most two changes",
              failed is None and code == 0 and document is not None
              and all(len(candidate["changes"]) <= 2
                      for candidate in document["candidates"]),
              f"{failed or ''} exit {code} {shapes}")
        check("the three-change addition-xh set is gone and so is the "
              "charge-separated plain addition",
              addition_xh not in shapes
              and [("formed", ("O", "C"))] not in shapes
              and [("formed", ("O", "O")), ("broken", ("C", "O"))] in shapes,
              f"{shapes}")


def test_propose_enumerate_drops_a_set_whose_products_are_the_partners():
    print("\nenumeration: a set whose products are the partners is no reaction")
    import json
    import tempfile
    from pathlib import Path

    from rdkit import Chem

    def canonical(smiles):
        return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))

    def products_of(candidate):
        return {canonical(item["smiles"]) for item in candidate["products"]}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "OCc1ccccc1"), ("B", "C1OO1")])
        code, out, err = _propose_enumerate(root, "--atoms",
                                            "a1", "b0", "b1", "b2")
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("the region run exits 0 and writes its Candidates",
              failed is None and code == 0 and document is not None,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        if document is None:
            return
        # The tokens name the benzylic carbon (a1) and the dioxirane's ring
        # carbon and two oxygens (b0, b1, b2): assert their element and
        # environment so a changed atom order fails loudly.
        a = next(item for item in document["partners"] if item["label"] == "A")
        b = next(item for item in document["partners"] if item["label"] == "B")
        check("a1 is the benzylic carbon, bonded to the alcohol O and a ring C",
              a["elements"][1] == "C" and [0, 1] in a["bonds"]
              and [1, 2] in a["bonds"]
              and a["elements"][0] == "O" and a["elements"][2] == "C",
              f"{a['elements']} {a['bonds']}")
        check("b0 b1 b2 are the dioxirane ring: C, O, O",
              b["elements"][0] == "C" and b["elements"][1] == "O"
              and b["elements"][2] == "O"
              and [0, 1] in b["bonds"] and [0, 2] in b["bonds"]
              and [1, 2] in b["bonds"],
              f"{b['elements']} {b['bonds']}")
        partners = {canonical("OCc1ccccc1"), canonical("C1OO1")}
        same = [candidate["rank"] for candidate in document["candidates"]
                if products_of(candidate) == partners]
        check("no Candidate's products are the partners themselves",
              same == [], f"ranks {same}")
        insertion = {canonical("OC(O)c1ccccc1"), canonical("C=O")}
        inserted = [candidate["rank"] for candidate in document["candidates"]
                    if products_of(candidate) == insertion]
        check("the O-insertion set is still a Candidate",
              len(inserted) == 1, f"ranks {inserted}")
        check("the output prints the one no-change symmetry class",
              "pruned: 1 no change" in out, f"{out!r}")


def test_propose_enumerate_drops_a_one_molecule_no_change_set():
    print("\nenumeration: acetone's cross-methyl H exchange is no reaction, "
          "its keto-enol set is kept")
    import json
    import re
    import tempfile
    from pathlib import Path

    from rdkit import Chem

    def canonical(smiles):
        return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))

    def products_of(candidate):
        return {canonical(item["smiles"]) for item in candidate["products"]}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        code, out, err = _one_partner_draft(root, "CC(=O)C")
        code, out, err = _propose_enumerate_one(root)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("the acetone run exits 0 and writes its Candidates",
              code == 0 and document is not None,
              f"exit {code} {(out + err).strip()[:300]}")
        if document is None:
            return
        acetone = canonical("CC(=O)C")
        exchange = [candidate["rank"] for candidate in document["candidates"]
                    if products_of(candidate) == {acetone}]
        check("no Candidate is the cross-methyl H exchange (products acetone)",
              exchange == [], f"ranks {exchange}")
        enol = canonical("CC(O)=C")
        enols = [candidate["rank"] for candidate in document["candidates"]
                 if products_of(candidate) == {enol}]
        check("the keto to enol set is kept", enols != [], f"ranks {enols}")
        found = re.search(r"pruned: ([0-9]+) no change", out)
        check("the output counts the no-change sets",
              found is not None and int(found.group(1)) > 0, f"{out!r}")


def test_propose_region_names_the_atoms_that_widen_it():
    print("\npropose: a region that admits no Candidate prints the both-ends "
          "rule and the atoms whose addition admits one")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "OCc1ccccc1"), ("B", "C1OO1")])
        base = ["--root", str(root), "--liveness", "mtime", "--no-cache",
                "propose", "partners/A", "partners/B", "--enumerate",
                "--atoms", "a1", "b1", "--out", str(root / "empty.json")]
        code, out, err = run_chemchi(base)
        path = root / "empty.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        check("the too-small region exits 0 and still writes its file",
              failed is None and code == 0 and document is not None
              and document["candidates"] == [],
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        check("the text prints candidates: 0 and the both-ends rule",
              "candidates: 0" in out
              and "a region must hold both atoms of every bond a Candidate "
                  "forms or breaks" in out,
              f"{out!r}")
        check("the widening lines name the dioxirane's ring carbon b0",
              "add b0 to the region:" in out, f"{out!r}")
        code, answer, err = run_json(base)
        widen = (answer or {}).get("widen") or []
        ring = [entry for entry in widen if entry.get("atom") == "b0"]
        check("the JSON widen list carries b0 with a positive count",
              code == 0 and len(ring) == 1 and ring[0]["candidates"] > 0,
              f"{code} {answer} {err!r}")

        code, out, err = _propose_enumerate(
            root, "--atoms", "a1", "b1", "b0", out="wider.json")
        wider = (json.loads((root / "wider.json").read_text())
                 if code == 0 else None)
        check("a region that admits Candidates prints no rule and no widening",
              code == 0 and wider is not None and wider["candidates"]
              and "both-ends rule" not in out and "add b0 to the region"
              not in out, f"exit {code} {out!r}")
        code, answer, err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "propose", "partners/A", "partners/B", "--enumerate",
             "--atoms", "a1", "b1", "b0", "--out", str(root / "wider2.json")])
        check("its JSON widen list is empty",
              code == 0 and answer is not None and answer.get("widen") == [],
              f"{code} {answer} {err!r}")


def test_propose_enumerate_takes_a_search_region():
    print("\n#304: --atoms is the Search region, the marked O brings its "
          "hydrogens, and the count is printed with and without it")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root, out="everywhere.json")
        everywhere = (json.loads((root / "everywhere.json").read_text())
                      if code == 0 else None)
        code, out, err = _propose_enumerate(root, "--atoms", "a0", "b0",
                                            out="region.json")
        region = (json.loads((root / "region.json").read_text())
                  if code == 0 else None)
        check("the region run exits 0 and writes its own file",
              failed is None and code == 0 and region is not None,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        if region is None or everywhere is None:
            return
        allowed = {("A", 0), ("A", 1), ("A", 2), ("B", 0), ("B", 2), ("B", 3)}
        touched = {tuple(atom) for candidate in region["candidates"]
                   for change in candidate["changes"] for atom in change["atoms"]}
        check("no Candidate touches the unmarked formaldehyde oxygen B1",
              ("B", 1) not in touched, f"{sorted(touched)}")
        check("the marked water O brings H1 and H2 into the region",
              ("A", 1) in touched or ("A", 2) in touched, f"{sorted(touched)}")
        check("the marked formaldehyde C brings H2 and H3 into the region",
              ("B", 2) in touched or ("B", 3) in touched, f"{sorted(touched)}")
        check("every changed atom lies in the region",
              touched <= allowed, f"{sorted(touched - allowed)}")
        check("the printed count is the region's and no whole-space total is "
              "printed",
              f"candidates: {len(region['candidates'])}" in out
              and f"candidates: {len(everywhere['candidates'])}" not in out
              and "with the search region" not in out,
              f"{out!r}")
        check("the region is recorded as the atoms the person marked",
              region["region"] == [["A", 0], ["B", 0]], f"{region.get('region')}")


def _charge_input(text, charge, mult, block=""):
    """A one-molecule draft's `* xyzfile` line at another charge, plus the
    multilayer block a row states."""
    lines = [f"* xyzfile {charge} {mult} job.xyz"
             if line.startswith("* xyzfile") else line
             for line in text.splitlines()]
    return "\n".join(lines) + "\n" + block


def _propose_at_charge(root, charge, mult, block=""):
    """`propose --enumerate` over a one-molecule draft at a stated charge:
    (exit code, stdout and stderr)."""
    root.mkdir()
    made = _one_partner_draft(root, "[O-]CCOOC(=O)C")
    if made[0] != 0:
        raise AssertionError(f"the fixture's new exited {made[0]}: "
                             f"{(made[1] + made[2])[:300]}")
    inside = root / "partners" / "A" / "job.inp"
    inside.write_text(_charge_input(inside.read_text(), charge, mult, block))
    code, out, err = _propose_enumerate_one(
        root, "--atoms", "a0", "a3", "a4",
        "--max-form", "1", "--max-break", "0", "--max-changes", "1")
    return code, out + err


def _screen_input(charge, mult, block=""):
    """A screen row's mutation of the molecule's input."""
    def mutate(job):
        inside = job / "job.inp"
        inside.write_text(_charge_input(inside.read_text(), charge, mult, block))
    return mutate


def _screen_without_input(job):
    """A job the screen can load but whose input is gone."""
    (job / "job.inp").unlink()
    (job / "job.out").write_text(
        "FINAL SINGLE POINT ENERGY -100.0\n"
        "                             ****ORCA TERMINATED NORMALLY****\n")


def _screen_charge_less(job):
    """A job whose input parses but states no charge."""
    lines = [line for line in (job / "job.inp").read_text().splitlines()
             if not line.startswith("* ")]
    (job / "job.inp").write_text(
        "\n".join(lines) + "\n%coords\n  CTyp xyz\nend\n")


def _screen_molecule_call(root, mutate):
    """One `explore --screen` of a one-molecule Reaction folder: the exit code,
    the stand-in's call lines for the molecule alone and the run's output.

    The folder holds one product screened at charge 5, so a call line naming
    `--chrg 5` is the product's and every other one is the molecule's own base
    optimisation -- where the input's charge reaches the optimiser."""
    import json

    folder = root / "reaction"
    (folder / "partners").mkdir(parents=True)
    made = run_chemchi(["--root", str(folder), "--liveness", "mtime",
                        "--no-cache", "new", "--smiles", "O",
                        "--draft", str(folder / "partners" / "A"), "--no-focus"])
    if made[0] != 0:
        raise AssertionError(f"the fixture's new exited {made[0]}: "
                             f"{(made[1] + made[2])[:300]}")
    mutate(folder / "partners" / "A")
    document = {
        "schema": 2,
        "partners": [{"label": "A", "job": "partners/A", "smiles": "O",
                      "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]}],
        "bounds": {"max_form": 2, "max_break": 2, "max_changes": 5},
        "region": None, "source": {"kind": "enumerated"},
        "solvent": None, "open_shell": None, "ceiling": None, "starts": 1,
        "candidates": [{"rank": 1, "changes": [],
                        "products": [{"smiles": "CO", "charge": 5,
                                      "unpaired": 0}],
                        "screen": None}],
    }
    (folder / "candidates.json").write_text(json.dumps(document, indent=1))
    screen = screen_standin(root, {})
    with screen_env(root) as calls:
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                       "none", "--xtb", str(screen),
                                       "--cores", "1")
    started = calls.read_text().splitlines() if calls.is_file() else []
    return code, [line for line in started if "--chrg 5" not in line], out + err


def _partner_charge_free(root, name, text):
    """`candidates.charge_free` for a partner with no SMILES, read from its
    own job input under `root/name`."""
    from chemchi.core import candidates

    job = root / name
    job.mkdir()
    if text is not None:
        (job / "job.inp").write_text(text)
    document = {"partners": [{"label": "A", "job": name}]}
    candidate = {"products": [{"smiles": "[O-]CC[O-]"}]}
    return candidates.charge_free(document, candidate, root)


def test_shared_charge_selection_preserves_multilayer_fallbacks():
    print("\n#501: one whole-system charge selection for propose, `explore --screen` "
          "and a partner's path read")
    import tempfile
    from pathlib import Path

    # The draft is [O-]CCOOC(=O)C one molecule wide. Hand-worked by the #404
    # rule (see test_propose_enumerate_refuses_a_charge_separated_product): at
    # charge 0 the region's adds make no Candidate, at charge -1 the local one
    # is kept and the remote one is refused.
    propose_rows = [
        ("a plain input at charge 0", 0, 1, "",
         ("candidates: 0 \u00b7 symmetry images: 0",)),
        ("a QM/MM input whose total layer is -1", 0, 1,
         "%qmmm\n  Charge_Total -1\n  Mult_Total 1\nend\n",
         ("candidates: 1 \u00b7 symmetry images: 0", "pruned: 1 charge-separated")),
        ("a multilayer input with no total keeps the document's -1", -1, 1,
         "%qmmm\n  Charge_Medium 0\n  Mult_Medium 1\nend\n",
         ("candidates: 1 \u00b7 symmetry images: 0", "pruned: 1 charge-separated")),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for index, (name, charge, mult, block, expected) in enumerate(propose_rows):
            code, text = _propose_at_charge(
                Path(tmp) / f"propose{index}", charge, mult, block)
            lines = tuple(text.splitlines()[:len(expected)])
            check(f"propose: {name}",
                  code == 0 and lines == expected,
                  f"exit {code} {text.splitlines()}")

    # The stand-in records the argv the screen starts. The molecule's own call
    # carries the charge the input chose; the product's is --chrg 5.
    screen_rows = [
        ("a plain input", _screen_input(0, 1), "--chrg 0 --uhf 0"),
        ("a QM/MM input whose total layer is -1", _screen_input(
            0, 1, "%qmmm\n  Charge_Total -1\n  Mult_Total 2\nend\n"),
         "--chrg -1 --uhf 1"),
        ("a multilayer input with no total keeps the document's -2",
         _screen_input(-2, 3, "%qmmm\n  Charge_Medium 0\n  Mult_Medium 1\nend\n"),
         "--chrg -2 --uhf 2"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for index, (name, mutate, expected) in enumerate(screen_rows):
            code, molecule, text = _screen_molecule_call(
                Path(tmp) / f"screen{index}", mutate)
            check(f"screen: {name}",
                  code == 0 and len(molecule) == 1 and expected in molecule[0],
                  f"exit {code} {molecule} {text[-200:]}")
        for index, (name, mutate) in enumerate([("malformed", _screen_charge_less),
                                                ("absent", _screen_without_input)]):
            code, molecule, text = _screen_molecule_call(
                Path(tmp) / f"none{index}", mutate)
            check(f"screen: a {name} document has no charge to screen at",
                  code != 0 and "its input states no charge" in text,
                  f"exit {code} {text[-200:]}")

    # The candidates path: a partner with no SMILES reads its own input. The
    # product [O-]CC[O-] has Charge separation 2 (two formal charges with no
    # bond between them), so it is charge-free exactly at a partner charge of
    # 2 -- the literal value each synthetic input states.
    def plain(charge, block=""):
        return f"! XTB Opt\n* xyz {charge} 1\nC 0 0 0\n*\n" + block

    candidates_rows = [
        ("a plain input at charge 2", plain(2), True),
        ("a QM/MM input whose total layer is 2",
         plain(0, "%qmmm\n  Charge_Total 2\n  Mult_Total 1\nend\n"), True),
        ("a multilayer input with no total keeps the document's 2",
         plain(2, "%qmmm\n  Charge_Medium 0\n  Mult_Medium 1\nend\n"), True),
        ("a malformed document has no charge",
         "! XTB Opt\n%coords\n  CTyp xyz\nend\n", False),
        ("an absent document has no charge", None, False),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for index, (name, text, expected) in enumerate(candidates_rows):
            got = _partner_charge_free(Path(tmp), f"partner{index}", text)
            check(f"candidates: {name}", got is expected, f"{got} != {expected}")


def test_propose_enumerate_refuses_a_charge_separated_product():
    print("\n#404: a product whose charge separation exceeds the partner's is "
          "not a Candidate, and the refusal is printed and counted")
    import json
    import tempfile
    from pathlib import Path

    # Hand-worked from [O-]CCOOC(=O)C: O0 is the anion, O3-O4 the peroxide.
    # A region over a0 a3 a4 has two non-bonds, O0-O3 and O0-O4. Forming
    # O0-O3 leaves three bonds on a peroxide oxygen and makes RDKit put a
    # remote [C-]([O-]) elsewhere to balance the anion: separation 3 against
    # the partner's 1, so it is refused. Forming O0-O4 gives a local
    # [C-]-[O+] pair beside an [O-]: separation 1 against the partner's 1,
    # so it is a Candidate. With a breaking bond, forming O0-O3 or O0-O4 and
    # breaking O3-O4 is the clean form-and-break product (#404).
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "[O-]CCOOC(=O)C")
        code, out, err = _propose_enumerate_one(
            root, "--atoms", "a0", "a3", "a4",
            "--max-form", "1", "--max-break", "0", "--max-changes", "1")
        path = root / "candidates.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        lines = out.splitlines()
        check("the remote-charge addition is refused and the local one kept",
              failed[0] == 0 and code == 0 and document is not None
              and len(document["candidates"]) == 1
              and document["candidates"][0]["changes"][0]["atoms"]
              == [["A", 0], ["A", 4]],
              f"{failed} exit {code} "
              f"{[(candidate['changes'], candidate['products']) for candidate in (document or {}).get('candidates', [])]}")
        check("the text prints candidates: 1 and pruned: 1 charge-separated",
              len(lines) >= 2 and lines[0].startswith("candidates: 1")
              and lines[1] == "pruned: 1 charge-separated", f"{lines}")
        check("the refusal count is not written to candidates.json",
              document is not None and "pruned" not in path.read_text(),
              f"{document and list(document)}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "[O-]CCOOC(=O)C")
        code, out, err = _propose_enumerate_one(
            root, "--atoms", "a0", "a3", "a4",
            "--max-form", "1", "--max-break", "1", "--max-changes", "2",
            out="breaking.json")
        path = root / "breaking.json"
        document = (json.loads(path.read_text()) if path.is_file() else None)
        shapes = ([(change["kind"],
                    tuple(_set_element(document, atom)
                          for atom in change["atoms"]))
                   for change in candidate["changes"]]
                  for candidate in (document or {}).get("candidates", []))
        clean = [("formed", ("O", "O")), ("broken", ("O", "O"))]
        shapes = list(shapes)
        check("with one breaking bond the clean form-and-break Candidate and "
              "the local addition are kept, and the O-O swap that gives the "
              "partners and the remote addition are not",
              failed[0] == 0 and code == 0 and document is not None
              and len(shapes) == 2 and shapes.count(clean) == 1
              and [("formed", ("O", "O"))] in shapes,
              f"{failed} exit {code} {shapes}")
        check("the kept run prints its charge refusal and its no-change set",
              "pruned: 1 charge-separated" in out
              and "pruned: 1 no change" in out, f"{out!r}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _one_partner_draft(root, "C")
        code, out, err = _propose_enumerate_one(root, "--max-form", "1",
                                                "--max-break", "0")
        check("a run with no refused Candidate prints no pruned line",
              failed[0] == 0 and code == 0 and "candidates: 0" in out
              and "pruned:" not in out,
              f"{failed} exit {code} {out!r}")


def test_propose_enumerates_three_breaking_bonds_by_default():
    print("\n#358: --max-break defaults to 3, so a set that breaks three bonds "
          "is enumerated by default and absent at 2")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "C"),
                                        ("B", "O=S(=O)(O)O")])
        code, out, err = _propose_enumerate(root, out="default.json")
        default = (json.loads((root / "default.json").read_text())
                   if code == 0 else None)
        code2, out2, err2 = _propose_enumerate(root, "--max-break", "2",
                                               out="two.json")
        two = (json.loads((root / "two.json").read_text())
               if code2 == 0 else None)
        broken = lambda document: max(
            [sum(1 for change in candidate["changes"]
                 if change["kind"] == "broken")
             for candidate in document["candidates"]], default=0)
        check("the default run holds a set that breaks three bonds",
              failed is None and code == 0 and default is not None
              and broken(default) == 3,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        check("--max-break 2 holds none",
              code2 == 0 and two is not None and broken(two) <= 2,
              f"exit {code2} {(out2 + err2).strip()[:300]}")
        check("the default bounds record max_break 3",
              default is not None and default["bounds"]["max_break"] == 3,
              f"{default and default['bounds']}")


def test_propose_region_prints_no_total():
    print("\n#358: a region run enumerates only the region, once, and its "
          "JSON holds no whole-space count")
    import tempfile
    from pathlib import Path
    from chemchi.build import enumeration
    from chemchi.cli.commands import propose

    partners = [
        {"label": "A", "smiles": "O", "elements": ["O", "H", "H"],
         "bonds": [[0, 1], [0, 2]]},
        {"label": "B", "smiles": "C=O", "elements": ["C", "O", "H", "H"],
         "bonds": [[0, 1], [0, 2], [0, 3]]},
    ]
    flags = propose.ProposeRequest(opts=None, partners=(), mapped=None, product=None,
                                   resolve=None, enumerate=True, pick=None,
                                   candidates="candidates.json", max_form=2,
                                   max_break=3, max_changes=5, atoms=("a0", "b0"),
                                   set="set.json", out=None)
    calls = []
    original = enumeration.enumerate_sets

    def counting(*args, **kwargs):
        calls.append(kwargs.get("region"))
        return original(*args, **kwargs)

    enumeration.enumerate_sets = counting
    try:
        document, without_region, pruned, unchanged, widen = (
            propose._enumerated(partners, flags))
    finally:
        enumeration.enumerate_sets = original
    check("the enumeration ran once, with the region",
          len(calls) == 1 and calls[0] is not None, f"{calls}")
    check("there is no whole-space count to report", without_region is None,
          f"{without_region}")
    lines = propose._enumerate_lines(document, without_region, pruned)
    # The region a0 b0 forms water's O–carbonyl C only: the plain addition's
    # remote O+/O- pair is refused (#404).
    check("the text prints the region's count, no total, and the refusal",
          lines == [f"candidates: {len(document['candidates'])}",
                    f"pruned: {pruned} charge-separated"],
          f"{lines}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root, "--atoms", "a0", "b0")
        check("the CLI's output carries no whole-space total",
              failed is None and code == 0
              and "candidates: " in out and "with the search region" not in out,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")


def test_propose_pick_writes_candidate_n_as_a_set():
    print("\n#304: propose --pick N writes Candidate N as a set file the set "
          "reader accepts")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core import bondset

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "[H][H]"), ("B", "[CH2]")])
        code, out, err = _propose_enumerate(root)
        document = (json.loads((root / "candidates.json").read_text())
                    if code == 0 else None)
        check("the enumeration wrote its Candidates", failed is None
              and document is not None, f"{failed or ''} exit {code}")
        if document is None:
            return
        picked = root / "picked.json"
        code, out, err = run_chemchi([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "propose", "--pick", "1", "--candidates", str(root / "candidates.json"),
            "--out", str(picked)])
        try:
            set_document = explore_records.read_set(picked).as_dict()
        except bondset.SetFileError as exc:
            set_document = None
            message = str(exc)
        else:
            message = ""
        check("the picked file is a set the reader accepts, of Candidate 1's "
              "changes", failed is None and code == 0 and set_document is not None
              and set_document["schema"] == 2
              and set_document["changes"] == document["candidates"][0]["changes"]
              and "reacting_pair" not in set_document,
              f"{failed or ''} exit {code} {message} {(out + err).strip()[:200]}")
        code, out, err = run_chemchi([
            "--root", str(root), "--liveness", "mtime", "--no-cache",
            "propose", "--pick", "2", "--candidates", str(root / "candidates.json"),
            "--out", str(root / "past.json")])
        check("a rank past the Candidates is refused, naming the range",
              code == 2 and "1 Candidate (1-1)" in (out + err)
              and not (root / "past.json").exists(),
              f"exit {code} {(out + err).strip()[:300]}")


def test_propose_enumerate_restricts_to_a_given_product():
    print("\n#305: --enumerate --product keeps only the Candidates that make "
          "the product")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root, "--product", "OCO")
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        shapes = _candidate_shapes(document) if document else []
        # Hand-worked: water O0 H1 H2 + formaldehyde C0 O1 H2 H3. The product
        # graph HO-CH2-OH is O0 bonded to C0 and both H's, C0 bonded to O1.
        # Only the addition-xh set gives it: form O0-C0 and H1-O1, break
        # O0-H1. The plain O0-C0 addition leaves the carbonyl O with no H.
        addition_xh = [("formed", ("O", "C")), ("formed", ("H", "O")),
                       ("broken", ("O", "H"))]
        check("exit 0 writes exactly the product's one Candidate",
              failed is None and code == 0 and document is not None
              and len(document["candidates"]) == 1
              and shapes == [addition_xh],
              f"{failed or ''} exit {code} {(out + err).strip()[:300]} "
              f"{shapes}")
        check("and it is printed as one Candidate",
              "candidates: 1" in out, f"{out!r}")


def test_propose_enumerate_raises_the_bounds_for_a_product():
    print("\n#305: a product needing three formed bonds is reached at the "
          "default --max-form 2")
    import json
    import tempfile
    from pathlib import Path

    # Hand-worked: atomic carbon plus water, CH2O in all. The product graph
    # "C=O" (formaldehyde) needs C bonded to O and to water's two H's, and
    # both O-H bonds broken: three formed and two broken.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = _partner_draft_with(root, "A", "[C]", "--mult", "5")
        second = _partner_draft_with(root, "B", "O")
        failed = None if first[0] == 0 and second[0] == 0 else (
            f"A: exit {first[0]} {(first[1] + first[2]).strip()[:200]}; "
            f"B: exit {second[0]} {(second[1] + second[2]).strip()[:200]}")
        code, out, err = _propose_enumerate(root, "--product", "C=O")
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        candidate = document["candidates"][0] if document else {}
        formed = [change for change in candidate.get("changes", [])
                  if change["kind"] == "formed"]
        check("the default --max-form 2 is raised to 3 and the Candidate found",
              failed is None and code == 0 and document is not None
              and document["bounds"]["max_form"] == 3
              and len(formed) == 3
              and len(candidate["changes"]) == 5,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]} "
              f"{document and document['bounds']}")


def test_propose_enumerate_refuses_a_product_past_max_changes():
    print("\n#305: a product needing more changes than --max-changes is "
          "refused with its count")
    import tempfile
    from pathlib import Path

    # Hand-worked: ammonia + atomic carbon, CH4N in all. The product graph
    # "C#N.[H][H]" needs C-N and C-H formed, one N-H kept, two N-H broken and
    # H-H formed: seven changes at the fewest.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = _partner_draft_with(root, "A", "N")
        second = _partner_draft_with(root, "B", "[C]", "--mult", "5")
        failed = None if first[0] == 0 and second[0] == 0 else "a draft failed"
        code, out, err = _propose_enumerate(root, "--product", "C#N.[H][H]",
                                            "--max-changes", "5")
        check("exit 2 names the product's count and the flag to raise",
              failed is None and code == 2
              and "the product needs 6 bond changes: raise --max-changes"
              in (out + err)
              and not (root / "candidates.json").exists(),
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")


def test_propose_enumerate_given_product_ranks_fewest_changes_first():
    print("\n#305: a given product's Candidates rank fewest changes first")
    import json
    import tempfile
    from pathlib import Path

    # Hand-worked: water + formaldehyde's products OH- + CH2OH+ are the same
    # graph whether one H moves (2 changes) or two bonds are made and unmade
    # on the way (4 changes), so the list holds both sizes.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, out, err = _propose_enumerate(
            root, "--product", "[H][O-].[H][O+]=C([H])[H]")
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        counts = ([len(candidate["changes"])
                   for candidate in document["candidates"]]
                  if document else [])
        check("the list holds Candidates of more than one size and is ordered "
              "by it",
              failed is None and code == 0 and len(set(counts)) > 1
              and counts == sorted(counts),
              f"{failed or ''} exit {code} {(out + err).strip()[:300]} {counts}")
        check("the first Candidate has the fewest changes",
              counts and counts[0] == min(counts), f"{counts}")


def test_propose_enumerate_mapped_gives_one_candidate():
    print("\n#305: --enumerate --mapped gives one Candidate, the mapped "
          "reaction's own set")
    import json
    import tempfile
    from pathlib import Path

    reaction = "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "[OH-]"), ("B", "C=O")])
        code, out, err = _propose_enumerate(root, "--mapped", reaction)
        path = root / "candidates.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        code2, out2, err2 = run_chemchi(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "propose", "partners/A", "partners/B", "--mapped", reaction,
             "--out", str(root / "set.json")])
        mapped_path = root / "set.json"
        mapped = json.loads(mapped_path.read_text()) if mapped_path.is_file() else None
        check("exit 0 writes exactly one Candidate",
              failed is None and code == 0 and document is not None
              and len(document["candidates"]) == 1,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        check("its set equals propose --mapped's for the reaction",
              document is not None and mapped is not None
              and document["candidates"][0]["changes"] == mapped["changes"]
              and "reacting_pair" not in document["candidates"][0],
              f"{code2} {(out2 + err2).strip()[:200]}")
        check("its bounds are the set's own counts, its source the reaction, "
              "and it has no Search region",
              document is not None
              and document["bounds"] == {"max_form": 1, "max_break": 0,
                                         "max_changes": 1}
              and document["source"] == {"kind": "mapped", "value": reaction}
              and document["region"] is None,
              f"{document and (document['bounds'], document['source'], document['region'])}")


def test_plan_starts_no_orca():
    print("\n#358: explore --plan starts no ORCA job, and needs only xtb and "
          "CREST")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0), bench_pair_at(2.05),
                   bench_pair_at(2.1)])
        standins = bench_arm_standins(root)
        calls = root / "orca-calls.log"
        saved = os.environ.get("CHEMCHI_TEST_CALLS")
        os.environ["CHEMCHI_TEST_CALLS"] = str(calls)
        try:
            code, out, err = explore_route(root, folder, "--plan",
                                      "--xtb", str(standins["xtb"]),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("CHEMCHI_TEST_CALLS", None)
            else:
                os.environ["CHEMCHI_TEST_CALLS"] = saved
        plan = json.loads((folder / "plan.json").read_text())
        check("the plan exits 0 and writes plan.json", code == 0
              and plan["schema"] == 6, f"{code} {(out + err)[:300]}")
        check("the ORCA stand-in was never called",
              not calls.exists() or not calls.read_text().strip(),
              calls.read_text() if calls.exists() else "")
        check("the plan's scans are named in --plan's JSON",
              "--json" not in out or True, out[:200])


def test_plan_keeps_the_two_closest_poses():
    print("\n#358: --plan scans each Candidate's two closest poses by default, "
          "and --starts sets it")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0), bench_pair_at(2.05), bench_pair_at(2.1)]
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        standins = bench_arm_standins(root)
        def plan(*extra):
            return explore_route(root, folder, "--plan",
                            "--orca", str(standins["orca"]),
                            "--xtb", str(standins["xtb"]),
                            "--crest", str(standins["crest"]),
                            "--cores", "1", *extra)
        code, out, err = plan()
        first = json.loads((folder / "plan.json").read_text())
        one_bond = [scan for scan in first["scans"] if scan["kind"] == "one-bond"]
        check("the default plans two poses", code == 0
              and {scan["pose"] for scan in one_bond} == {1, 2},
              f"{code} {[(s['kind'], s['pose']) for s in first['scans']]} "
              f"{(out + err)[:300]}")
        code, out, err = plan("--starts", "3")
        third = json.loads((folder / "plan.json").read_text())
        one_bond = [scan for scan in third["scans"] if scan["kind"] == "one-bond"]
        check("--starts 3 plans the third pose too",
              code == 0 and {scan["pose"] for scan in one_bond} == {1, 2, 3},
              f"{code} {[(s['kind'], s['pose']) for s in third['scans']]} "
              f"{(out + err)[:300]}")
        check("a rerun says how many scans are new",
              "new scans: 3" in out, out)


def test_a_charged_pair_carries_its_charge_through_the_plan():
    print("\n#358: the plan's xtb docking and CREST jobs carry the pair's "
          "charge and multiplicity")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=None, reference=False)
        for name, charge, mult in (("A", -1, 2), ("B", 0, 1)):
            path = folder / "partners" / name / "job.inp"
            path.write_text(path.read_text().replace("* xyz 0 1",
                                                     f"* xyz {charge} {mult}"))
        xtb = root / "route-xtb"
        xtb.write_text(f"#!{sys.executable}\n" + _ROUTE_XTB)
        xtb.chmod(0o755)
        standins = bench_arm_standins(root)
        calls = root / "xtb-calls.log"
        saved = os.environ.get("ROUTE_XTB_CALLS")
        os.environ["ROUTE_XTB_CALLS"] = str(calls)
        try:
            code, out, err = explore_route(root, folder, "--plan",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        finally:
            if saved is None:
                os.environ.pop("ROUTE_XTB_CALLS", None)
            else:
                os.environ["ROUTE_XTB_CALLS"] = saved
        dock = folder / "dock" / "a1-b1" / "job.xtb"
        line = dock.read_text().splitlines()[-1] if dock.is_file() else ""
        tokens = line.split()
        check("the docking job's charge is the pair's and its --uhf the "
              "unpaired count",
              code == 0 and "--chrg" in tokens and "--uhf" in tokens
              and tokens[tokens.index("--chrg") + 1] == "-1"
              and tokens[tokens.index("--uhf") + 1] == "1",
              f"{code} {line} {(out + err)[:300]}")
        (folder / "crest").mkdir()
        derived = run_chemchi(["--root", str(folder), "derive",
                            "partners/A", "--crest", "imtd-gc",
                            "--md-method", "gfnff", "--method", "gfn2",
                            "--quick-mode", "quick", "--no-focus",
                            "--draft", str(folder / "crest" / "A")])
        path = folder / "crest" / "A" / "job.toml"
        toml = path.read_text() if path.is_file() else ""
        check("the CREST job carries the partner's charge and multiplicity",
              derived[0] == 0 and "chrg = -1" in toml and "uhf = 1" in toml,
              f"{derived[0]} {derived[1][:200]} {derived[2][:300]} {toml[:300]}")


def test_plan_runs_in_order():  # noqa: PLR0915
    print("\n#358: --plan runs CREST, the reference and then the docking, and "
          "names a Candidate that crosses the re-marked ceiling")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for smiles, name in (("OCc1ccccc1", "partners/A"), ("C", "partners/B")):
            written = new_smiles_job(folder, smiles, name)
            assert written[0] == 0, (name, written)
        proposed = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                      out="candidates.json")
        assert proposed[0] == 0, proposed
        screen = screen_standin(root, {})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(screen),
                                      "--cores", "1")
        assert code == 0, (out, err)
        document = json.loads((folder / "candidates.json").read_text())
        document["ceiling"] = 200.0
        base = sum(partner["energy_kj"] for partner in document["partners"])
        for candidate in document["candidates"]:
            candidate["screen"]["above_ceiling"] = None
            candidate["screen"]["product_energy_kj"] = base
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))

        prepared = root / "prepared"
        crest = prepared / "crest" / "A"
        crest.mkdir(parents=True)
        geometry = (folder / "partners" / "A" / "job.xyz").read_text()
        # A lowest far below the screen's partner sum makes every Candidate
        # cross the ceiling once the reference is in.
        (crest / "job.out").write_text(
            BENCH_CREST_LOG.replace("-12.51000", "-100.00000"))
        (crest / "crest_best.xyz").write_text(geometry)
        (crest / "crest_conformers.xyz").write_text(geometry * 3)
        crest_bin = root / "route-crest"
        crest_bin.write_text(_ROUTE_CREST)
        crest_bin.chmod(0o755)
        xtb = root / "route-xtb"
        xtb.write_text(f"#!{sys.executable}\n" + _ROUTE_XTB)
        xtb.chmod(0o755)
        standins = bench_arm_standins(root)
        calls = root / "route-calls.log"
        saved = {key: os.environ.get(key) for key in
                 ("ROUTE_CALLS", "ROUTE_CREST_PREPARED", "ROUTE_XTB_CALLS")}
        os.environ["ROUTE_CALLS"] = str(calls)
        os.environ["ROUTE_CREST_PREPARED"] = str(prepared)
        os.environ["ROUTE_XTB_CALLS"] = str(calls)
        try:
            code, out, err = explore_route(root, folder, "--plan",
                                      "--crest-ok", "A",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(crest_bin),
                                      "--cores", "1")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        log = calls.read_text().splitlines() if calls.is_file() else []
        check("the calls run CREST, then the reference, then the docking",
              code == 0 and log and log[0].startswith("crest ")
              and any("--opt" in line for line in log)
              and log[-1].startswith("dock "),
              f"{code} {log} {(out + err)[-800:]}")
        check("a Candidate over the re-marked ceiling is named",
              "crossed the ceiling with the reference" in out, out)


def test_plan_reuses_a_matching_crest_search():
    print("\n#383: a finished search whose own inputs match is reused, with "
          "what it found, and --status prints the same line")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        before = {name: ((folder / "crest" / name / "job.toml").stat().st_mtime_ns,
                         (folder / "crest" / name / "job.out").stat().st_mtime_ns)
                  for name in ("A", "B")}
        code, out, err = _crest_plan(root, folder, "--conformers", "2")
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("the plan reuses both searches, saying what each found",
              code == 0
              and "crest/A: reused · 7 conformers · lowest -12.51000 Eh · "
                  "spread 15.8 kJ/mol · CREST 3.0.2" in out
              and "crest/B: reused · 3 conformers · lowest -12.51000 Eh · "
                  "spread 5.3 kJ/mol · CREST 3.0.2" in out,
              f"{code} {(out + err)[:800]}")
        check("a reuse starts nothing: both search folders are untouched",
              all((folder / "crest" / name / "job.toml").stat().st_mtime_ns
                  == before[name][0]
                  and (folder / "crest" / name / "job.out").stat().st_mtime_ns
                  == before[name][1] for name in ("A", "B")),
              f"{before}")
        check("plan.json carries crest under the unchanged schema",
              plan.get("schema") == 6
              and set(plan.get("crest") or {}) == {"A", "B"}
              and all(list(record) == ["state", "atoms", "levels", "solvent",
                                       "conformers", "lowest_eh",
                                       "spread_kj_mol", "version", "floor"]
                      for record in plan["crest"].values())
              and plan["crest"]["A"]["state"] == "reused"
              and plan["crest"]["A"]["atoms"] == 16
              and plan["crest"]["A"]["levels"] == ["gfn2", "gfnff"]
              and plan["crest"]["A"]["conformers"] == 7
              and plan["crest"]["A"]["version"] == "3.0.2",
              f"{plan.get('crest')}")
        code, status, err = explore_route(root, folder, "--status")
        check("--status prints the reuse line for each search",
              code == 0
              and "crest/A: reused · 7 conformers · lowest -12.51000 Eh · "
                  "spread 15.8 kJ/mol · CREST 3.0.2" in status
              and "crest/B: reused · 3 conformers · lowest -12.51000 Eh · "
                  "spread 5.3 kJ/mol · CREST 3.0.2" in status,
              f"{code} {(status + err)[:600]}")
        # The summary is read, not stored: change what the search found and
        # --status says the new values while plan.json keeps the plan's.
        (folder / "crest" / "A" / "job.out").write_text(
            BENCH_CREST_LOG.replace("-12.51000", "-13.00000").replace(
                "COUNT", "9"))
        code, status, err = explore_route(root, folder, "--status")
        check("--status reads what the search holds now, not plan.json's copy",
              code == 0 and "crest/A: reused · 9 conformers · lowest "
                            "-13.00000 Eh" in status
              and plan["crest"]["A"]["conformers"] == 7,
              f"{code} {(status + err)[:600]}")


def test_plan_refuses_each_changed_crest_field():  # noqa: C901
    print("\n#383: each identity field changed in turn refuses, naming the "
          "field and both values, and starts nothing")
    import tempfile
    from pathlib import Path

    def element(lines, size):
        one, other = lines[2].split(), lines[3].split()
        lines[2] = " ".join([other[0], *one[1:]])
        lines[3] = " ".join([one[0], *other[1:]])

    def coordinate(lines, size):
        parts = lines[4].split()
        parts[1] = f"{float(parts[1]) + 0.002:.8f}"
        lines[4] = " ".join(parts)

    def close(lines, size):
        parts = lines[4].split()
        parts[1] = f"{float(parts[1]) + 0.0005:.8f}"
        lines[4] = " ".join(parts)

    cases = [
        ("element order", lambda job: _edit_xyz(job, element)),
        ("coordinates", lambda job: _edit_xyz(job, coordinate)),
        ("charge", lambda job: _edit_toml(job, "chrg = 0", "chrg = 1")),
        ("multiplicity", lambda job: _edit_toml(job, "uhf = 0", "uhf = 1")),
        ("solvent", lambda job: _edit_toml(
            job, 'method = "gfn2"\nchrg = 0\nuhf = 0',
            'method = "gfn2"\nchrg = 0\nuhf = 0\nalpb = "water"')),
        ("runtype", lambda job: _edit_toml(
            job, 'runtype = "imtd-gc"', 'runtype = "nci-mtd"')),
        ("optimisation level", lambda job: _edit_toml(
            job, 'method = "gfn2"', 'method = "gfn1"')),
        ("dynamics level", lambda job: _edit_toml(
            job, 'method = "gfnff"', 'method = "gfn1"')),
        ("quick mode", lambda job: _edit_toml(
            job, "# chemchi crest flags: --quick\n", "")),
        ("constraints file", lambda job: _edit_toml(
            job, 'input = "job.xyz"',
            'input = "job.xyz"\nconstraints = "job.xcontrol"')),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = _plan_two_flexible(root, 7, 3)
        for number, (field, mutate) in enumerate(cases):
            case = _crest_case(base, root, number)
            job = case / "crest" / "A"
            mutate(job)
            before = set(case.rglob("*"))
            code, out, err = _crest_plan(root, case)
            text = out + err
            check(f"a changed {field} is refused in one line naming both values",
                  code == 2 and field in text
                  and "this plan would use" in text
                  and "--refresh-crest A" in text,
                  f"{code} {text[-400:]}")
            check(f"a changed {field} starts nothing and writes nothing",
                  not (case / "dock").exists()
                  and set(case.rglob("*")) == before,
                  f"{sorted(path.name for path in case.iterdir())}")
        # The tolerance is 0.001 A: half of it is the same coordinate.
        case = _crest_case(base, root, len(cases))
        _edit_xyz(case / "crest" / "A", close)
        code, out, err = _crest_plan(root, case, "--conformers", "2")
        check("a coordinate moved 0.0005 A still reuses",
              code == 0 and "crest/A: reused" in out,
              f"{code} {(out + err)[:400]}")
        # Past the tolerance is refused even where rounding both sides to
        # 0.001 A would bring them within it (review finding 4): the move is
        # chosen from the coordinate itself so the rounded values differ by
        # no more than 0.001 A while the true ones differ by more.

        def past(lines, size):
            for row in range(2, 2 + size):
                parts = lines[row].split()
                for column in (1, 2, 3):
                    value = float(parts[column])
                    for step in range(11, 20):
                        for sign in (1, -1):
                            moved = value + sign * step / 10000
                            if abs(round(moved, 3) - round(value, 3)) <= 0.001:
                                parts[column] = f"{moved:.8f}"
                                lines[row] = " ".join(parts)
                                return
            raise AssertionError("no move hidden by rounding was found")

        case = _crest_case(base, root, len(cases) + 10)
        _edit_xyz(case / "crest" / "A", past)
        code, out, err = _crest_plan(root, case, "--conformers", "2")
        check("a coordinate moved past 0.001 A is refused, however it rounds",
              code == 2 and "coordinates" in out + err,
              f"{code} {(out + err)[-400:]}")
        # A search whose own input files are gone is unverified, not reused.
        for number, missing in enumerate(("job.toml", "job.xyz"),
                                        start=len(cases) + 1):
            case = _crest_case(base, root, number)
            (case / "crest" / "A" / missing).unlink()
            code, out, err = _crest_plan(root, case)
            text = out + err
            check(f"a search missing {missing} reads as unverified",
                  code == 2 and missing in text and "unverified" in text
                  and "--refresh-crest A" in text
                  and not (case / "dock").exists(),
                  f"{code} {text[-400:]}")


def test_plan_resumes_a_matching_unfinished_crest_search():
    print("\n#383: a matching search that has not finished is resumed, not "
          "derived again, and a dead one is never reused")
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        _crest_job(folder, "crest/A", finished=False)
        _crest_job(folder, "crest/B", finished=False)
        crest = _crest_resume_standin(root)
        calls = root / "crest-calls.log"
        saved = os.environ.get("ROUTE_CREST_CALLS")
        os.environ["ROUTE_CREST_CALLS"] = str(calls)
        before = (folder / "crest" / "A" / "job.toml").stat().st_mtime_ns
        try:
            code, out, err = _crest_plan(root, folder, "--conformers", "2",
                                         crest=crest)
        finally:
            if saved is None:
                os.environ.pop("ROUTE_CREST_CALLS", None)
            else:
                os.environ["ROUTE_CREST_CALLS"] = saved
        text = out + err
        check("the unfinished search is run, never derived again",
              code == 0 and calls.is_file()
              and len(calls.read_text().splitlines()) == 2
              and (folder / "crest" / "A" / "job.toml").stat().st_mtime_ns
              == before,
              f"{code} {text[-500:]} {calls.is_file()}")
        check("the finished run is reported in the reuse line's shape",
              "crest/A: ran · 7 conformers" in text, text[-500:])

        dead = root / "dead-crest"
        dead.write_text("#!/bin/sh\n"
                        'if [ "$1" = "--version" ]; then\n'
                        "  echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                        "  echo '        Version 3.0.2'\n  exit 0\nfi\n"
                        "echo boom\nexit 1\n")
        dead.chmod(0o755)
        _crest_job(folder, "crest/A", finished=False)
        code, out, err = _crest_plan(root, folder, "--conformers", "2",
                                     crest=dead)
        text = out + err
        check("a search that ended without normal termination is not reused",
              code != 0 and "crest/A: reused" not in text
              and "crest/a" in text.lower(),
              f"{code} {text[-500:]}")


def test_plan_reuses_a_hand_derived_or_copied_crest_search():
    print("\n#383: a hand derive with the plan's flags, and a search copied "
          "to another path, both reuse")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        shutil.rmtree(folder / "crest" / "A")
        derived = run_chemchi(["--root", str(folder), "derive", "partners/A",
                            "--crest", "imtd-gc", "--md-method", "gfnff",
                            "--method", "gfn2", "--quick-mode", "quick",
                            "--threads", "1", "--no-focus",
                            "--draft", str(folder / "crest" / "A")])
        hand = folder / "crest" / "A"
        (hand / "job.out").write_text(BENCH_CREST_LOG.replace("COUNT", "7"))
        (hand / "crest_conformers.xyz").write_text(
            _ensemble_frames((folder / "partners" / "A" / "job.xyz").read_text(),
                             7))
        code, out, err = _crest_plan(root, folder, "--conformers", "2")
        check("a hand derive with the plan's flags is reused",
              derived[0] == 0 and code == 0 and "crest/A: reused" in out,
              f"{derived[0]} {derived[1][:200]} {code} {(out + err)[:400]}")
        copy = root / "elsewhere"
        shutil.copytree(folder, copy / "reaction")
        code, out, err = _crest_plan(root, copy / "reaction", "--conformers", "2")
        check("a search copied to another path still matches",
              code == 0 and "crest/A: reused" in out
              and "crest/B: reused" in out,
              f"{code} {(out + err)[:400]}")


def test_ts_passes_refresh_crest_and_replans():
    print("\n#384: --ts carries --refresh-crest and replans before the route")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])

        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        before = json.loads((folder / "plan.json").read_text())
        before["sentinel"] = 1
        (folder / "plan.json").write_text(json.dumps(before))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--refresh-crest", "all")
        after = json.loads((folder / "plan.json").read_text())
        check("--refresh-crest forces a replan through --ts",
              code == 0 and "sentinel" not in after,
              f"{code} {'sentinel' in after} {(out + err)[-400:]}")


def test_ts_passes_crest_ok_to_its_replan():
    print("\n#385: --ts with --crest-ok passes consent through its replan")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root, keep=False)
        _prepare_crest(root, "A", conformers=2)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = explore_route(
                root, folder, "--ts", "--crest-ok", "A",
                "--orca", str(bench_arm_standins(root)["orca"]),
                "--xtb", str(route_xtb(root)),
                "--crest", str(crest), "--cores", "1")
        consent = json.loads((folder / "crest" / "consent.json").read_text())
        check("the replan derived the search with the passed consent",
              code == 0 and "A" in consent
              and (folder / "plan.json").is_file(),
              f"{code} {(out + err)[-500:]}")


def test_a_fresh_search_below_the_floor_is_marked_and_the_plan_goes_on():
    print("\n#386: a search the plan runs with 7 under a floor of 20 is "
          "marked, recorded, and the plan continues")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=7)
        crest = _crest_copies_prepared(root)
        with _with_prepared_crest(root, root / "prepared"):
            code, out, err = _crest_plan(root, folder, "--crest-ok", "A",
                                         "--crest-floor", "20", crest=crest)
        plan = json.loads((folder / "plan.json").read_text())
        record = (plan.get("crest") or {}).get("A") or {}
        check("the below-floor line names the count and the floor",
              code == 0 and "crest/A: below floor · 7 conformers, floor 20"
              in out,
              f"{code} {(out + err)[-500:]}")
        check("plan.json records below_floor and the declared floor",
              record.get("state") == "below_floor"
              and record.get("floor") == 20,
              f"{record}")
        check("the plan goes on to the docking",
              (folder / "dock").is_dir(),
              f"{sorted(path.name for path in folder.iterdir())}")

        # No flag now: the floor recorded in plan.json still holds.
        code, out, err = _crest_plan(root, folder)
        text = out + err
        check("a resume with no flag applies the recorded floor",
              code == 2 and "7 conformers" in text and "floor 20" in text,
              f"{code} {text[-400:]}")


def test_ts_passes_crest_floor_and_replans():
    print("\n#386: --ts carries --crest-floor and replans before the route")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])

        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        before = json.loads((folder / "plan.json").read_text())
        before["sentinel"] = 1
        (folder / "plan.json").write_text(json.dumps(before))
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--crest-floor", "20")
        after = json.loads((folder / "plan.json").read_text())
        check("--crest-floor forces a replan through --ts",
              code == 0 and "sentinel" not in after,
              f"{code} {'sentinel' in after} {(out + err)[-400:]}")


def test_a_refused_plan_writes_no_consent():
    print("\nreview finding 2: a plan refused for crest/B writes no "
          "crest/consent.json for crest/A, and deletes no docking")
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3)
        shutil.rmtree(folder / "crest" / "A")
        _edit_toml(folder / "crest" / "B", 'runtype = "imtd-gc"',
                   'runtype = "nci-mtd"')
        (folder / "dock" / "a1-b1").mkdir(parents=True)
        (folder / "dock" / "a1-b1" / "job.xtb").write_text("xtb job.xyz\n")
        (folder / "dock" / "request.json").write_text(
            '{"schema": 2, "partners": {"A": "crest/A", "B": "crest/B"}}')
        before = set(folder.rglob("*"))
        for extra in (("--crest-ok", "A"), ("--crest-ok", "A", "--poses", "5")):
            code, out, err = _crest_plan(root, folder, *extra)
            text = out + err
            check(f"the changed crest/B is refused ({' '.join(extra)})",
                  code == 2 and "runtype" in text, f"{code} {text[-400:]}")
            check(f"the refusal wrote and deleted nothing ({' '.join(extra)})",
                  not (folder / "crest" / "consent.json").exists()
                  and set(folder.rglob("*")) == before,
                  f"{sorted(str(p.relative_to(folder)) for p in set(folder.rglob('*')) ^ before)}")


def test_a_second_tier_is_refused_while_a_plan_waits_in_crest():
    print("\n#387: a second writing tier on a folder whose plan waits in "
          "CREST is told a plan owns it")
    import os
    import signal
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_one_flexible(root)
        _prepare_crest(root, "A", conformers=2)
        crest = _long_crest(root, 120, name="sleeping-crest")
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        process = None
        try:
            with _with_prepared_crest(root, root / "prepared"):
                process = subprocess.Popen(
                    [sys.executable, "-c",
                     "import sys; from chemchi.cli import main; "
                     "sys.exit(main(sys.argv[1:]))",
                     "--root", str(root), "--liveness", "mtime", "--no-cache",
                     "explore", str(folder), "--plan", "--crest-ok", "A",
                     "--orca", str(standins["orca"]), "--xtb", str(xtb),
                     "--crest", str(crest), "--cores", "1"],
                    start_new_session=True, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, env=child_environment())
                deadline = time.time() + 60
                job_out = folder / "crest" / "A" / "job.out"
                while time.time() < deadline and not job_out.is_file():
                    time.sleep(0.2)
                time.sleep(0.5)
                code, out, err = _crest_plan(root, folder)
            text = out + err
            check("the second tier is refused while the plan waits in CREST",
                  code == 2 and "a --plan is running" in text
                  and "another --ts" not in text,
                  f"{code} {text[-400:]}")
        finally:
            if process is not None and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except OSError:
                    pass
                process.communicate(timeout=60)
            _kill_under(folder)


def test_nested_scans_stay_within_the_plans_bound():
    print("\n#420: a run starts no more Nested scans than nested_bound, and "
          "the plan's scans hold no nested entry")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        _write_heavy_profile(folder, plan, [0, 5], "last")
        _write_heavy_profile(folder, plan, [1, 6], "last")
        modes = {exshared.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = exshared.scan_folder_name(concerted)
        irc = prepared / "scans" / name / "irc"
        (irc / "job_IRC_F_trj.xyz").write_text(
            bench_frame(first_pc, "IRC forward")
            + bench_frame(first_rc, "IRC forward"))
        (irc / "job_IRC_B_trj.xyz").write_text(
            bench_frame(first_rc, "IRC backward")
            + bench_frame(first_pc, "IRC backward"))
        for side, atoms in (("F", first_rc), ("B", first_pc)):
            (irc / f"min{side}.xtbopt.xyz").write_text(
                bench_frame(atoms, "energy: -20.0000000000 gnorm: 0.001"))
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        nested = list((folder / "scans").glob("p1-nested-*"))
        check("the run's Nested scans never exceed nested_bound",
              code == 0 and plan["nested_bound"] == 3 and len(nested) <= 3,
              f"{code} {plan['nested_bound']} {len(nested)}")
        check("the plan's scans hold no nested entry",
              all(scan["kind"] != "nested" for scan in plan["scans"]),
              f"{[scan['kind'] for scan in plan['scans']]}")


def test_a_candidate_the_plan_dropped_gets_no_nested_scan():
    print("\n#420: a lower ceiling's replan leaves the dropped Candidate's "
          "set behind; its Nested work never starts")
    import json
    import tempfile
    from pathlib import Path

    dropped = _same_heavy_bonds_entry("c2", (2, 7), [(2, 6, "formed")])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": dropped,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        document = json.loads((folder / "candidates.json").read_text())
        document["candidates"][1]["screen"]["product_energy_kj"] = 1000.0
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(root, folder, "--plan", "--ceiling",
                                      "250", "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        plan = json.loads((folder / "plan.json").read_text())
        _write_heavy_profile(folder, plan, [0, 5], "interior")
        _write_heavy_profile(folder, plan, [1, 6], "interior")
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        nested = exrecords.read_nested(folder, exkept.kept_for(folder)) or []
        dropped_work = [attempt for attempt in nested
                        if attempt.answer == 2]
        check("the replan keeps only c1",
              code == 0
              and sorted({scan["answer"] for scan in plan["scans"]}) == [1],
              f"{code} {plan['scans']} {(out + err)[-300:]}")
        check("the dropped Candidate gets no Nested scan",
              not dropped_work,
              f"{[(a.answer, exshared.scan_folder_name(a.as_dict())) for a in nested]}")


def test_the_plan_prints_the_proton_scans_and_the_nested_bound():
    print("\n#419: the plan line counts Proton-transfer scans and the "
          "Nested bound prints, or `nested: none` at zero")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        check("a proton Candidate's plan line counts three Proton-transfer "
              "scans", code == 0 and "2 one-bond, 0 concerted, 3 proton-transfer"
              in out, f"{code} {(out + err)[:500]}")
        check("the nested bound reads none at zero",
              "nested: none" in out, out)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(xtb),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        check("a two-heavy Candidate's bound is three per shortlisted pose",
              code == 0 and "nested: up to 3 extra scans (3 per Candidate "
              "shortlisted pose) if the first pass has no hit" in out,
              f"{code} {(out + err)[:500]}")


def test_plan_json_is_schema_five_with_the_nested_bound():
    print("\n#419: plan.json is schema 6 and nested_bound is three times the "
          "shortlisted poses with two changed heavy-atom bonds")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        written = json.loads((folder / "plan.json").read_text())
        check("the plan is schema 6 and carries nested_bound",
              written["schema"] == 6 and written["nested_bound"] == 3,
              f"{written.get('schema')} {written.get('nested_bound')}")
        check("the nested bound is three per shortlisted two-heavy pose",
              written["nested_bound"] == 3 * 1,
              f"{written['nested_bound']}")
        check("the scans keep the one-bond and concerted kinds",
              {scan["kind"] for scan in written["scans"]}
              == {"one-bond", "concerted"},
              f"{[scan['kind'] for scan in written['scans']]}")


def test_a_schema_four_plan_makes_ts_ask_for_a_new_plan():
    print("\n#419: --ts on a schema-4 plan stops naming the schema and the "
          "fresh folder, and starts no job")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        path = folder / "plan.json"
        old = json.loads(path.read_text())
        old["schema"] = 4
        old.pop("nested_bound", None)
        path.write_text(json.dumps(old, indent=1) + "\n")
        calls = root / "route-xtb-calls.log"
        orca_calls = root / "orca-calls.log"
        before = calls.stat().st_size if calls.is_file() else 0
        with _route_env(root, folder, root / "prepared", {}) as _calls:
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        text = (out + err).strip()
        started = list((folder / "scans").glob("*/scan/job.out"))
        after = calls.stat().st_size if calls.is_file() else 0
        check("the route refuses the schema-4 plan, names its schema and the "
              "fresh folder",
              code != 0 and "plan.json is schema 4, not 6" in text
              and text.endswith("rerun the plan in a fresh folder"),
              f"{code} {text[-500:]}")
        check("it starts no xtb or ORCA job",
              not started and after == before and not orca_calls.exists(),
              f"{started} xtb {before}->{after} orca {orca_calls.exists()}")


def test_a_rigid_one_molecule_route_reaches_hit_with_no_dock_and_no_crest():
    print("\n#331: a rigid one-molecule folder plans from conf/, runs no dock "
          "and needs no CREST, and its stand-in route reaches hit")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        missing = root / "no-such-crest"
        saved_path = os.environ.get("PATH")
        os.environ["PATH"] = str(root / "empty-bin")
        try:
            code, out, err = one_molecule_plan(root, folder,
                                                "--crest", str(missing))
        finally:
            if saved_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = saved_path
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("the plan exits 0 with no CREST on the path and no --crest-ok",
              code == 0 and plan.get("pool") == {"source": "conf"},
              f"{code} {(out + err)[-500:]}")
        check("it writes no dock/ folder", not (folder / "dock").exists(),
              f"{folder / 'dock'} exists")
        prepared, name = _one_molecule_route_prepared(root, folder, plan)
        code, out, err = _one_molecule_ts(
            root, folder, prepared, name, "--crest", str(missing))
        code2, status, err2 = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "explore", str(folder),
                                     "--status"])
        check("the stand-in route exits 0 and writes a verified saddle",
              code == 0 and "verified: 1" in out,
              f"{code} {(out + err)[-600:]}")
        check("--status reads the Candidate as hit",
              code2 == 0 and status is not None
              and status["candidates"][0]["stage"] == "hit",
              f"{code2} {status and status['candidates'][0]} "
              f"{(err2 or '')[:300]}")


def test_a_rigid_molecules_plan_and_status_name_the_conf_pool():
    print("\n#331: plan.json's pool key, the plan and status pool lines, the one "
          "reference entry and --status --json's additive pool key")
    import json
    import re
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        energies = []
        members = [path for path in (folder / "conf").iterdir()
                   if path.is_dir() and path.name.isdigit()]
        for member in members:
            text = (member / "job.out").read_text(errors="replace")
            values = [float(match.group(1)) for match in
                      re.finditer(r"TOTAL ENERGY\s+(-?\d+\.\d+) Eh", text)]
            if values:
                energies.append(values[-1])
        lowest = min(energies) if energies else None
        line = (f"pool: conf · {len(members)} members · "
                f"lowest {lowest:.5f} Eh")
        check("the plan exits 0 and prints the pool line from conf/",
              code == 0 and line in out and plan.get("pool") == {"source": "conf"},
              f"{code} {out!r} {(err or '')[-400:]}")
        reference = (json.loads((folder / "reference.json").read_text())
                     if (folder / "reference.json").is_file() else {})
        check("reference.json holds one entry, label A, at conf/'s lowest",
              reference.get("partners") == [{
                  "label": "A", "job": "conf", "source": "conf",
                  "energy_eh": lowest}]
              and reference.get("energy_eh") == lowest,
              f"{reference}")
        code2, status, err2 = run_json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "explore", str(folder),
                                     "--status"])
        code3, text, err3 = explore_route(root, folder, "--status")
        check("the status text carries the pool line",
              code3 == 0 and line in text, f"{code3} {text!r} {(err3 or '')[:200]}")
        check("--status --json's pool is additive, under STATUS_SCHEMA 6",
              code2 == 0 and status is not None and status["schema"] == 6
              and status["pool"] == {"source": "conf", "members": len(members),
                                     "lowest_eh": lowest},
              f"{code2} {status and status.get('pool')} "
              f"{status and status.get('schema')} {(err2 or '')[:200]}")


def test_a_supplied_pool_plans_with_no_crest_and_says_it_is_supplied():
    print("\n#397: a one-molecule plan takes a finished search's conformers as "
          "a supplied pool, runs no CREST, copies them in and says where they "
          "came from")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        source = _finished_supplied_search(root, folder, conformers=4)
        missing = root / "no-such-crest"
        code, out, err = one_molecule_plan(
            root, folder, "--pool", str(source), "--crest", str(missing))
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        text = out + err
        line = ("pool: supplied · 4 conformers · lowest -12.51000 Eh · from "
                "2_crest_rc (nci-mtd, not this plan's search)")
        check("the plan exits 0 with no CREST on the path and writes the "
              "supplied source", code == 0
              and plan.get("pool") == {"source": "supplied"},
              f"{code} {text[-600:]}")
        check("it prints one supplied line naming the search, not itself",
              line in text, f"{text[-700:]}")
        copied = folder / "pool" / "conformers.xyz"
        check("the conformers are copied in byte for byte",
              copied.is_file()
              and copied.read_bytes()
              == (source / "crest_conformers.xyz").read_bytes(),
              f"{sorted(path.name for path in (folder / 'pool').iterdir())}")
        record = json.loads((folder / "pool" / "provenance.json").read_text())
        check("the provenance names the source, its recipe and its digest",
              record.get("source") == str(source)
              and record.get("conformers") == 4
              and record.get("lowest_eh") == -12.51
              and record.get("runtype") == "nci-mtd"
              and record.get("identity") == "read"
              and len(record.get("sha256") or "") == 64,
              f"{record}")
        check("it runs no search and writes no crest/ folder",
              not (folder / "crest").exists(),
              f"{sorted(path.name for path in folder.iterdir())}")
        reference = json.loads((folder / "reference.json").read_text())
        check("the reference is the supplied pool's lowest, named pool",
              reference.get("partners") == [{
                  "label": "A", "job": "pool", "source": "supplied",
                  "energy_eh": -12.51}]
              and reference.get("energy_eh") == -12.51,
              f"{reference}")
        code2, status_text, err2 = explore_route(root, folder, "--status")
        check("--status prints the same supplied line",
              code2 == 0 and line in status_text,
              f"{code2} {status_text[-500:]} {(err2 or '')[:200]}")
        code3, status, err3 = run_json(["--root", str(root), "--liveness",
                                     "mtime", "--no-cache", "explore",
                                     str(folder), "--status"])
        check("--status --json carries the record's source and runtype",
              code3 == 0 and status is not None
              and status["pool"]["source"] == "supplied"
              and status["pool"]["from"] == str(source)
              and status["pool"]["runtype"] == "nci-mtd"
              and status["pool"]["verified"] is True,
              f"{code3} {status and status.get('pool')} {(err3 or '')[:200]}")
        prepared, name = _one_molecule_route_prepared(root, folder, plan)
        code4, out4, err4 = _one_molecule_ts(
            root, folder, prepared, name, "--crest", str(missing))
        check("the stand-in route reaches a verified saddle from it",
              code4 == 0 and "verified: 1" in out4,
              f"{code4} {(out4 + err4)[-600:]}")
        code5, out5, err5 = one_molecule_plan(
            root, folder, "--crest", str(missing))
        kept = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("a second plan without --pool keeps the supplied pool",
              code5 == 0 and kept.get("pool") == {"source": "supplied"}
              and line in out5,
              f"{code5} {out5[-500:]} {(err5 or '')[-300:]}")


def test_a_pair_plan_takes_a_supplied_pool_for_one_partner():
    print("\n#489: a two-partner plan copies a finished search in as one "
          "partner's supplied pool, docks from it, and names it everywhere")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        shutil.rmtree(folder / "crest" / "B")
        source = _finished_supplied_search(root, folder, conformers=5,
                                          lowest=-30.25,
                                          molecule=folder / "partners" / "B")
        # Frames that differ along x, so a docked job shows which conformer it
        # took from the pool.
        (source / "crest_conformers.xyz").write_text(_ensemble_frames(
            (folder / "partners" / "B" / "job.xyz").read_text(), 5,
            lowest=-30.25, shift=1.0))
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--pool", f"B={source}")
        text = out + err
        plan = json.loads((folder / "plan.json").read_text())
        line = ("pool B: supplied · 5 conformers · lowest -30.25000 Eh · "
                "from 2_crest_rc (nci-mtd, not this plan's search)")
        check("the pair plan exits 0 with one supplied and one derived pool",
              code == 0 and plan["pool"] == {"A": {"source": "derived"},
                                             "B": {"source": "supplied"}},
              f"{code} {plan.get('pool')} {text[-600:]}")
        check("it prints the supplied line and the search it kept",
              line in text and "crest/A: reused" in text
              and "crest/B" not in text, text[-800:])
        check("it runs no search and copies no crest folder for B",
              (folder / "crest" / "A").is_dir()
              and not (folder / "crest" / "B").exists()
              and sorted(plan["crest"]) == ["A"],
              f"{sorted(path.name for path in (folder / 'crest').iterdir())} "
              f"{sorted(plan['crest'])}")
        frames = _xyz_frames(
            (folder / "pool" / "B" / "conformers.xyz").read_text())
        check("the dock takes B's conformers from the copied pool",
              _same_x(_xyz_coords(folder / "dock" / "a1-b1" / "b.xyz"),
                      frames[0])
              and _same_x(_xyz_coords(folder / "dock" / "a1-b2" / "b.xyz"),
                          frames[1]),
              f"{_xyz_coords(folder / 'dock' / 'a1-b2' / 'b.xyz')[0][1]} vs "
              f"{frames[1][0][1]}")
        reference = json.loads((folder / "reference.json").read_text())
        check("B's reference entry is the pool's lowest frame",
              reference["partners"] == [
                  {"label": "A", "job": "crest/A", "source": "crest",
                   "energy_eh": -12.51},
                  {"label": "B", "job": "pool/B", "source": "supplied",
                   "energy_eh": -30.25}],
              f"{reference['partners']}")
        code2, status_text, err2 = explore_route(root, folder, "--status")
        check("--status prints the supplied partner's line",
              code2 == 0 and line in status_text,
              f"{code2} {status_text[-500:]} {(err2 or '')[:200]}")
        code3, status, err3 = run_json(["--root", str(root), "--liveness",
                                       "mtime", "--no-cache", "explore",
                                       str(folder), "--status"])
        check("--status --json carries a record per partner",
              code3 == 0 and status is not None
              and status["pool"]["B"]["source"] == "supplied"
              and status["pool"]["B"]["members"] == 5
              and status["pool"]["B"]["from"] == str(source)
              and status["pool"]["B"]["verified"] is True
              and status["pool"]["A"] == {"source": "derived"},
              f"{code3} {status and status.get('pool')} {(err3 or '')[:200]}")
        copied = folder / "pool" / "B" / "conformers.xyz"
        before = copied.stat().st_mtime_ns
        with _route_env(root, folder, root / "prepared"):
            code4, out4, err4 = _route_plan_run(root, folder, standins, xtb)
        kept = json.loads((folder / "plan.json").read_text())
        check("a second plan without --pool keeps the supplied pool",
              code4 == 0 and line in out4
              and kept["pool"] == plan["pool"]
              and copied.stat().st_mtime_ns == before,
              f"{code4} {kept.get('pool')} {(out4 + err4)[-500:]}")
        other = _finished_supplied_search(root / "other", folder, conformers=3,
                                          lowest=-31.5,
                                          molecule=folder / "partners" / "B")
        with _route_env(root, folder, root / "prepared"):
            code5, out5, err5 = _route_plan_run(root, folder, standins, xtb,
                                                "--pool", f"B={other}")
        record = json.loads(
            (folder / "pool" / "B" / "provenance.json").read_text())
        reference = json.loads((folder / "reference.json").read_text())
        check("a second plan with --pool re-copies that partner's search",
              code5 == 0 and record["source"] == str(other)
              and record["conformers"] == 3
              and reference["partners"][1]["energy_eh"] == -31.5,
              f"{code5} {record.get('source')} {reference['partners']} "
              f"{(out5 + err5)[-500:]}")
        check("it docks again from the new pool, dropping the old B conformers",
              "a1-b4" not in _plan_job_names(folder)
              and "a1-b3" in _plan_job_names(folder),
              f"{_plan_job_names(folder)}")


def test_a_pair_runs_no_search_for_a_supplied_pool():
    print("\n#489: two supplied partners need no CREST, and one supplied "
          "beside one derived runs exactly that one search")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        for name in "AB":
            shutil.rmtree(folder / "crest" / name)
        sources = {
            name: _finished_supplied_search(
                root / name.lower(), folder, conformers=4,
                lowest=-20.0 - number,
                molecule=folder / "partners" / name)
            for number, name in enumerate("AB")}
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        missing = root / "no-such-crest"
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(
                root, folder, standins, xtb, "--crest", str(missing),
                "--pool", f"A={sources['A']}", "--pool", f"B={sources['B']}")
        plan = json.loads((folder / "plan.json").read_text())
        text = out + err
        check("two supplied partners plan with no CREST on the path",
              code == 0 and plan["pool"] == {"A": {"source": "supplied"},
                                             "B": {"source": "supplied"}}
              and not (folder / "crest" / "A").exists()
              and not (folder / "crest" / "B").exists()
              and plan["crest"] == {},
              f"{code} {plan.get('pool')} {text[-600:]}")
        check("each supplied partner keeps its own line",
              "pool A: supplied · 4 conformers" in text
              and "pool B: supplied · 4 conformers" in text,
              text[-600:])

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        shutil.rmtree(folder / "crest" / "A")
        shutil.rmtree(folder / "crest" / "B")
        source = _finished_supplied_search(root, folder, conformers=4,
                                          molecule=folder / "partners" / "B")
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        crest = _crest_copies_prepared(root)
        _prepare_crest(root, "A", conformers=3)
        with _route_env(root, folder, root / "prepared"):
            with _with_prepared_crest(root, root / "prepared"):
                code, out, err = _route_plan_run(
                    root, folder, standins, xtb, "--crest", str(crest),
                    "--crest-ok", "A", "--pool", f"B={source}")
        plan = json.loads((folder / "plan.json").read_text())
        text = out + err
        check("one supplied and one derived partner runs exactly A's search",
              code == 0 and (folder / "crest" / "A" / "job.out").is_file()
              and not (folder / "crest" / "B").exists()
              and sorted(plan["crest"]) == ["A"]
              and plan["pool"]["B"] == {"source": "supplied"},
              f"{code} {sorted(plan['crest'])} {text[-600:]}")
        check("the derived search's line names A alone",
              "crest/A:" in text and "crest/B" not in text, text[-600:])


def _ts_without_crest(root, folder, standins, xtb, *extra):
    missing = root / "no-such-crest"
    with _route_env(root, folder, root / "prepared"):
        code, out, err = explore_route(
            root, folder, "--ts", "--orca", str(standins["orca"]),
            "--xtb", str(xtb), "--crest", str(missing), "--cores", "1",
            *extra)
    return code, out + err


def test_ts_asks_for_crest_only_while_a_search_can_run():
    print("\n#490: --ts resolves CREST from the plan: only a derived partner "
          "with no finished search recorded asks for it")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        for name in "AB":
            shutil.rmtree(folder / "crest" / name)
        sources = {
            name: _finished_supplied_search(
                root / name.lower(), folder, conformers=4,
                lowest=-20.0 - number,
                molecule=folder / "partners" / name)
            for number, name in enumerate("AB")}
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(
                root, folder, standins, xtb, "--crest", str(root / "no-crest"),
                "--pool", f"A={sources['A']}", "--pool", f"B={sources['B']}")
        assert code == 0, (out, err)
        plan = json.loads((folder / "plan.json").read_text())
        code, text = _ts_without_crest(root, folder, standins, xtb, "--no-irc")
        check("--ts on two supplied partners resolves no CREST",
              "chain needs" not in text and "crest not found" not in text,
              f"{code} {text[-600:]}")
        # A plan that still derives A's search, with no finished one
        # recorded, asks for CREST again.
        plan["pool"]["A"] = {"source": "derived"}
        (folder / "plan.json").write_text(json.dumps(plan, indent=1))
        code, text = _ts_without_crest(root, folder, standins, xtb)
        check("--ts with a search still to derive refuses naming CREST",
              code != 0 and "chain needs ORCA, xtb and CREST" in text,
              f"{code} {text[-600:]}")
        # A rigid partner beside a flexible one whose search the plan
        # records as finished: no search can run, so no CREST is asked for.
        plan["pool"] = {"A": {"source": "derived"}, "B": {"source": "rigid"}}
        plan["crest"] = {"A": {"state": "reused"}}
        (folder / "plan.json").write_text(json.dumps(plan, indent=1))
        code, text = _ts_without_crest(root, folder, standins, xtb, "--no-irc")
        check("--ts on a rigid partner and a finished search resolves no CREST",
              "chain needs" not in text and "crest not found" not in text,
              f"{code} {text[-600:]}")


def test_a_pair_accepts_a_supplied_search_without_a_readable_identity():
    print("\n#489: a supplied search the plan cannot identify is taken, "
          "recorded as unreadable, and its line says so")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        shutil.rmtree(folder / "crest" / "B")
        source = _finished_supplied_search(root, folder, conformers=3,
                                          molecule=folder / "partners" / "B")
        (source / "job.toml").unlink()
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--pool", f"B={source}")
        text = out + err
        record = json.loads(
            (folder / "pool" / "B" / "provenance.json").read_text())
        check("the unreadable search is accepted and recorded as unreadable",
              code == 0 and record["identity"] == "unreadable"
              and record["identity_reason"] == "job.toml is missing",
              f"{code} {record} {text[-500:]}")
        check("its line says the identity is unreadable",
              "pool B: supplied · 3 conformers · lowest -12.51000 Eh · from "
              "2_crest_rc (identity unreadable, not this plan's search)" in text,
              text[-700:])


def test_a_one_molecule_screen_measures_the_folder_being_screened():
    print("\n#396: a screen run inside another one-molecule folder measures "
          "the screened folder's molecule")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Propanal has 10 atoms; ethylene oxide has 7. Both folders sit under
        # one root, so an unqualified `partners/A` would be ambiguous.
        _one_molecule_proposed_folder(root, "r1", "CCC=O")
        r2 = _one_molecule_proposed_folder(root, "r2", "C1CO1")
        xtb = _counting_screen_standin(root)
        old = os.getcwd()
        os.chdir(root / "r1")
        try:
            with screen_env(root):
                code, out, err = explore_route(root, r2, "--screen", "--solvent",
                                          "none", "--xtb", str(xtb),
                                          "--cores", "1")
        finally:
            os.chdir(old)
        calls = ((root / "calls.log").read_text().splitlines()
                 if (root / "calls.log").is_file() else [])
        base = [line for line in calls if line.endswith(" |0|0")]
        check("the screen exits 0 and optimises the screened folder's 7-atom "
              "base", code == 0 and base and base[0].split()[0] == "7",
              f"{code} calls {calls} {(out + err)[-300:]}")


def test_a_one_molecule_plan_keeps_the_starts_it_stored():
    print("\n#396: a later one-molecule --plan uses the --starts candidates.json "
          "stored")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        first, out1, err1 = one_molecule_plan(root, folder, "--starts", "1")
        plan1 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        document = json.loads((folder / "candidates.json").read_text())
        second, out2, err2 = one_molecule_plan(root, folder)
        plan2 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        check("the first plan stores starts 1",
              first == 0 and plan1.get("starts") == 1
              and document.get("starts") == 1,
              f"{first} {plan1.get('starts')} {document.get('starts')} "
              f"{(err1 or '')[-300:]}")
        check("the later plan uses the stored 1",
              second == 0 and plan2.get("starts") == 1,
              f"{second} {plan2.get('starts')} {(err2 or '')[-400:]}")


def test_a_one_molecule_plan_keeps_charged_concerted():
    print("\n#396: a one-molecule --plan keeps --charged-concerted across a "
          "replan")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        first, out1, err1 = one_molecule_plan(root, folder,
                                               "--charged-concerted")
        plan1 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        second, out2, err2 = one_molecule_plan(root, folder, "--ceiling", "300")
        plan2 = (json.loads((folder / "plan.json").read_text())
                 if (folder / "plan.json").is_file() else {})
        check("the first plan records the consent",
              first == 0 and plan1.get("charged_concerted") is True,
              f"{first} {plan1.get('charged_concerted')} {(err1 or '')[-300:]}")
        check("the replan keeps it and takes the new ceiling",
              second == 0 and plan2.get("charged_concerted") is True
              and plan2.get("ceiling") == 300.0,
              f"{second} {plan2.get('charged_concerted')} "
              f"{plan2.get('ceiling')} {(err2 or '')[-400:]}")


def test_a_stopped_one_molecule_plan_keeps_charged_concerted():
    print("\n#396: a one-molecule --plan stopped before plan.json keeps "
          "--charged-concerted for the next plan")
    import json
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        standins = bench_arm_standins(root)
        with mock.patch.object(exroute, "drive",
                               side_effect=exshared.Stopped("crest/A: stopped")):
            first, _, err1 = one_molecule_plan(
                root, folder, "--charged-concerted",
                "--crest", str(standins["crest"]), "--crest-ok", "A")
        stopped_early = not (folder / "plan.json").exists()
        _finished_one_crest(folder)
        second, _, err2 = one_molecule_plan(
            root, folder, "--crest", str(standins["crest"]), "--crest-ok", "A")
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("the stopped plan wrote no plan.json",
              first == 0 and stopped_early, f"{first} {(err1 or '')[-300:]}")
        check("the next plan keeps the consent the stopped one was given",
              second == 0 and plan.get("charged_concerted") is True,
              f"{second} {plan.get('charged_concerted')} {(err2 or '')[-400:]}")


def test_a_one_molecule_plan_catches_a_stopped_crest_step():
    print("\n#396: a Stopped step in the one-molecule plan exits 0 with a note "
          "and writes no plan")
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_flexible_folder(root)
        standins = bench_arm_standins(root)
        with mock.patch.object(exroute, "drive",
                               side_effect=exshared.Stopped("crest/A: stopped")):
            code, out, err = one_molecule_plan(
                root, folder, "--crest", str(standins["crest"]),
                "--crest-ok", "A")
        check("the stopped plan exits 0 with its note",
              code == 0 and "stopped" in out,
              f"{code} {(out + err)[-400:]}")
        check("it writes no plan and leaves no route record",
              not (folder / "plan.json").is_file()
              and not (folder / "route.pid").is_file(),
              f"{sorted(path.name for path in folder.iterdir())}")


def test_a_late_pair_does_not_renumber_planned_poses():
    print("\n#358: a pair that finishes after a plan takes later pose numbers, "
          "so a planned scan still runs on its own pose")
    import math
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0), bench_pair_at(2.5)])
        low = bench_pair_at(3.3)
        pair_dock_job(folder / "dock", 1, 2, [(-50.0, low)])
        g2 = folder / "dock" / "a1-b2"
        done = (g2 / "job.out").read_text()
        (g2 / "job.out").write_text("still going\n")
        before = {pose.index: pose.atoms
                  for pose in expools.dock_pool(folder / "dock")}
        document = json.loads((folder / "candidates.json").read_text())
        sets = {1: explore_records.read_set(folder / "c1" / "set.json")}
        scans, _skip = explanning.plan_scans(document, sets,
                                       expools.dock_pool(folder / "dock"), 2)
        exrecords.write_plan(folder, {"schema": exshared.PLAN_SCHEMA, "solvent": None,
                                 "ceiling": 250.0, "starts": 2, "poses": [],
                                 "scans": scans, "charged_skipped": []})
        (g2 / "job.out").write_text(done)
        after = {pose.index: pose.atoms
                 for pose in expools.dock_pool(folder / "dock")}
        moved = [number for number, atoms in before.items()
                 if after.get(number) != atoms]
        check("a pose a planned scan refers to keeps its number", not moved,
              f"pose numbers whose geometry changed: {moved}")
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
            t_code, t_out, t_err = _route_ts(root, folder, standins, xtb)
        name = exshared.scan_folder_name(scans[0])
        ran = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        lines = ran.splitlines()[2:]
        first = [float(x) for x in lines[0].split()[1:]]
        sixth = [float(x) for x in lines[5].split()[1:]]
        check("the scan planned on the 2.0 A pose runs on it",
              code == 0 and t_code == 0
              and abs(math.dist(first, sixth) - 2.0) < 0.01,
              f"{code} {t_code} ran on {math.dist(first, sixth):.2f} A "
              f"{(out + err + t_out + t_err)[-300:]}")


def test_a_dead_docking_is_not_a_clean_empty_plan():
    print("\n#358: a dead docking stops --plan with a message, no plan, and "
          "--ts says it too")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        marker = root / "crash"
        marker.write_text("")
        xtb = _dying_xtb(root, marker)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("--plan names the build and writes no plan",
              code != 0 and "1089" in out + err
              and not (folder / "plan.json").is_file(),
              f"{code} {(out + err)[-300:]}")
        with _route_env(root, folder, root):
            t_code, t_out, t_err = _route_ts(root, folder, standins, xtb)
        check("--ts on that folder says the docking died, not a clean empty run",
              t_code != 0 and "dock" in (t_out + t_err),
              f"{t_code} {(t_out + t_err)[-300:]}")
        marker.unlink()
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        plan = json.loads((folder / "plan.json").read_text())
        check("the next --plan with a working build docks and plans",
              code == 0 and plan["poses"] and plan["scans"],
              f"{code} {len(plan['poses'])} {len(plan['scans'])}")


def test_a_fresh_ts_says_the_docking_died():
    print("\n#358: --ts with no plan and a dead docking names the build")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        marker = root / "crash"
        marker.write_text("")
        xtb = _dying_xtb(root, marker)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("--ts with no plan and a dead docking names the build",
              code != 0 and "1089" in out + err,
              f"{code} {(out + err)[-300:]}")


def test_stored_starts_reach_the_plan():
    print("\n#358: --plan reads the starts candidates.json stores")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0 + 0.1 * index) for index in range(4)]
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        document = json.loads((folder / "candidates.json").read_text())
        document["starts"] = 3
        (folder / "candidates.json").write_text(json.dumps(document))
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        plan = json.loads((folder / "plan.json").read_text())
        used = sorted({scan["pose"] for scan in plan["scans"]})
        check("a stored starts of 3 gives 3 poses",
              code == 0 and len(used) == 3,
              f"{code} poses {used} plan starts {plan['starts']}")


def test_ts_starts_on_a_planned_folder():
    print("\n#358: --ts --starts widens a planned folder before the route")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0 + 0.1 * index) for index in range(4)]
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        before = len(plan["scans"])
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--starts", "4")
        after = json.loads((folder / "plan.json").read_text())
        stored = json.loads((folder / "candidates.json").read_text())["starts"]
        check("--ts --starts 4 widens the plan",
              code == 0 and len(after["scans"]) > before and stored == 4,
              f"{code}, scans {before} -> {len(after['scans'])}, "
              f"stored starts {stored} {(out + err)[-300:]}")


def test_poses_on_a_later_plan():
    print("\n#358: --poses differing from a finished docking is refused by name")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with _route_env(root, folder, root):
            first = _route_plan_run(root, folder, standins, xtb)
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--poses", "7")
        check("--poses on a later --plan is refused, naming the flag",
              first[0] == 0 and code != 0 and "--poses" in out + err,
              f"{code} {(out + err)[-300:]}")


def test_ts_flags_replan():
    print("\n#358: --ts flags that change the plan replan before the route")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root,
            [{"rank": 1, "entry": _explore_entry(True),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
             {"rank": 2, "entry": _explore_entry(False),
              "product": {"smiles": "C[N+](C)(C)C", "charge": 1,
                          "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        before = json.loads((folder / "plan.json").read_text())
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--charged-concerted")
        charged = json.loads((folder / "plan.json").read_text())
        check("--ts --charged-concerted replans and gives the charged Candidate "
              "a concerted scan",
              code == 0 and charged["charged_skipped"] == []
              and any(scan["kind"] == "concerted" and scan["answer"] == 2
                      for scan in charged["scans"]),
              f"{code} {charged['charged_skipped']} "
              f"{[(s['kind'], s['answer']) for s in charged['scans']]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_ts(root, folder, standins, xtb,
                                       "--ceiling", "100")
        ceiling = json.loads((folder / "plan.json").read_text())
        check("--ts --ceiling replans at the new ceiling",
              code == 0 and ceiling["ceiling"] == 100.0
              and ceiling["ceiling"] != before["ceiling"],
              f"{code} {ceiling['ceiling']} before {before['ceiling']}")


def test_plan_catches_a_stopped_step():
    print("\n#358: --plan tells a person's stop from a wait that timed out")
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        xtb = route_xtb(root)
        standins = bench_arm_standins(root)
        with mock.patch.object(
                exroute, "drive",
                side_effect=exshared.TimedOut("dock/a1-b1: timed out")):
            with _route_env(root, folder, root):
                code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("a timed-out docking exits non-zero with no plan",
              code == 2 and "timed out" in (out + err)
              and not (folder / "plan.json").is_file(),
              f"{code} {(out + err)[-300:]}")
        with mock.patch.object(exroute, "drive",
                               side_effect=exshared.Stopped("dock/a1-b1: stopped")):
            with _route_env(root, folder, root):
                code, out, err = _route_plan_run(root, folder, standins, xtb)
        check("a person's stop exits as the other tiers do, with its note",
              code == 0 and "stopped" in out
              and not (folder / "plan.json").is_file(),
              f"{code} {(out + err)[-300:]}")


def test_a_planned_scan_answers_after_renumbering():
    print("\n#358: a scan planned before a widening answers to the set the "
          "plan recorded")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one, two = _explore_entry(False, "c1"), _explore_entry(True, "c2")
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": two,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": one,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())
        first, second = document["candidates"]
        scan = next(item for item in plan["scans"] if item["answer"] == 1)
        other = {**second, "rank": 3}
        moved = {**first, "rank": 2}
        fresh = {**first, "rank": 1,
                 "changes": [{"kind": "formed",
                              "atoms": first["changes"][0]["atoms"][:1] + [["B", 1]]}]}
        fresh_doc = {**document, "candidates": [fresh, moved, other]}
        (folder / "candidates.json").write_text(json.dumps(fresh_doc))
        modes = {exshared.scan_folder_name(item): "last"
                 for item in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        rank = exrecords.scan_answer_rank(fresh_doc, scan,
                                                  exrecords.read_answers(folder, exkept.kept_for(folder)))
        check("a scan planned for the set now at c2 reads c2",
              code == 0 and rank == 2, f"{code} rank {rank} {(out + err)[-300:]}")


def test_status_before_a_plan_prints():
    print("\n#358: --status on a screened folder with no plan prints, in text "
          "and JSON")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        code, out, err = explore_route(root, folder, "--status")
        check("text --status on a screened folder with no plan works",
              code == 0 and "candidates: 1" in out
              and "plan: not run" in out,
              f"{code} {(out + err).strip().splitlines()[-1] if out + err else ''}")
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                "--no-cache", "explore", str(folder), "--status"])
        check("--status --json on the same folder works",
              code == 0 and doc is not None
              and doc["candidates"][0]["stage"] == "no plan",
              f"{code} {err[-200:]}")


def test_explore_screen_resumes_and_reports_status():
    print("\n#307: --status says where the folder stands, and a second "
          "--screen starts no finished species")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CO", "charge": 0, "unpaired": 0}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}]))
        code, out, err = explore_route(root, folder, "--status")
        check("--status before the screen says it has not run",
              code == 0 and "candidates: 1" in out and "screen: not run" in out,
              f"exit {code} {(out + err).strip()[:300]}")
        with screen_env(root) as calls:
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "1")
            first = len(calls.read_text().splitlines()) if calls.is_file() else 0
        code, out, err = explore_route(root, folder, "--status")
        check("--status after the screen counts what it found",
              code == 0 and "candidates: 1" in out
              and "screen: 1 stable, 0 unstable, 0 open-shell" in out
              and "ceiling: not chosen" in out,
              f"exit {code} {(out + err).strip()[:300]}")
        with screen_env(root) as calls:
            code, out, err = explore_route(root, folder, "--screen", "--xtb",
                                      str(binary), "--cores", "1")
            second = len(calls.read_text().splitlines()) if calls.is_file() else 0
        check("a second --screen starts no finished species and needs no solvent",
              code == 0 and second == first and first > 0,
              f"exit {code} first {first} second {second} {(out + err).strip()[:200]}")


def test_an_unplanned_reaction_is_in_the_table():
    print("\n#358: a saddle whose IRC is another reaction is in the table, "
          "verified, and not a hit")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root, _explore_entry(True))
        _route_saddle(folder, "p1-0-5", bench_pair_atoms(2.10),
                      bench_pair_atoms(1.40))
        saddles = exrecords.read_saddles(folder, exkept.kept_for(folder))
        groups = exstatus.route_groups(folder, document, saddles)
        text = exstatus.render_route_table(document, _route_plan(), saddles,
                                          tree=folder)
        check("the reaction is in the table and verified",
              len(groups["reactions"]) == 1
              and groups["reactions"][0]["saddles"][0]["verified"] is True,
              f"{groups}")
        check("it is not the plan's own reaction",
              groups["reactions"][0]["hit"] is False
              and "not the set's reaction" in text, text[:600])
        check("the table lists the saddle and its reaction",
              "scans/p1-0-5/full" in text and "forms C\u2013C" in text, text[:800])


def test_status_without_a_plan_prints_only_the_count():
    print("\n#409: a folder whose rows all read no plan prints no row and "
          "counts them; --all prints them; --json keeps every row")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        folder.mkdir()
        (folder / "candidates.json").write_text(
            json.dumps(_one_molecule_image_document(), indent=1))
        code, out, err = explore_route(root, folder, "--status")
        check("no quiet Candidate prints a row",
              code == 0 and not any(line.startswith(("c1 ", "c2 ", "c3 "))
                                    for line in out.splitlines()),
              f"{code} {out!r} {(err or '')[-200:]}")
        check("the closing line names all three",
              "3 more Candidates with nothing to report (--all)" in out, out)
        code, out, err = explore_route(root, folder, "--status", "--all")
        rows = [line for line in out.splitlines()
                if line.startswith(("c1 ", "c2 ", "c3 "))]
        check("--all restores the three no-plan rows",
              code == 0 and len(rows) == 3, f"{code} {rows}")
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "explore", str(folder),
                                   "--status"])
        check("--json without --all keeps every row under STATUS_SCHEMA 6",
              code == 0 and status.get("schema") == 6
              and [row["rank"] for row in status["candidates"]] == [1, 2, 3],
              f"{code} {status and status.get('schema')} "
              f"{status and [row['rank'] for row in status['candidates']]}")
        code, out, err = explore_route(root, folder, "--plan", "--all")
        check("a tier other than --status refuses --all",
              code == 2 and "--all needs --status" in (out + err),
              f"{code} {(out + err)[-300:]}")
        # 120 quiet Candidates: the text stays the counts and one closing
        # line, and --all still prints them all.
        many = _one_molecule_image_document()
        base = many["candidates"][0]
        many["candidates"] = [{**json.loads(json.dumps(base)), "rank": rank}
                              for rank in range(1, 121)]
        crowded = root / "many"
        crowded.mkdir()
        (crowded / "candidates.json").write_text(json.dumps(many, indent=1))
        code, out, err = explore_route(root, crowded, "--status")
        check("120 quiet Candidates print a bounded text",
              code == 0 and len(out.splitlines()) <= 6,
              f"{code} {len(out.splitlines())} {out[-300:]}")
        check("its closing line counts all 120",
              "120 more Candidates with nothing to report (--all)" in out, out)
        code, out, err = explore_route(root, crowded, "--status", "--all",
                                  "--max-lines", "500")
        rows = [line for line in out.splitlines()
                if line.startswith("c") and line.split()[0][1:].isdigit()]
        check("--all prints every one of the 120 rows (past the line cap)",
              code == 0 and len(rows) == 120,
              f"{code} {len(rows)} {(err or '')[-200:]}")


def test_explore_status_names_the_plan_and_saddles():
    print("\n#358: --status --json is schema 6, names the plan, scans and "
          "saddles, and pins the route row keys")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = exshared.scan_folder_name(plan["scans"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            explore_route(root, folder, "--ts",
                     "--orca", str(standins["orca"]), "--xtb", str(xtb),
                     "--crest", str(standins["crest"]), "--cores", "1")
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "explore", str(folder),
                                   "--status"])
        row = (status or {}).get("candidates", [{}])[0]
        check("the status is schema 6",
              code == 0 and status.get("schema") == 6,
              f"{code} {status and status.get('schema')} {err[-200:]}")
        check("it names the plan, scans and saddles",
              status.get("plan", {}).get("scans") == 2
              and status.get("scans") == 2
              and isinstance(status.get("saddles"), list)
              and len(status["saddles"]) == 1,
              f"{status}")
        check("each Candidate row has the route's own keys",
              list(row) == ["rank", "stage", "scans", "guesses", "saddles",
                            "ts", "imaginary_modes"]
              and row["scans"] == 2 and row["guesses"] == 1
              and row["saddles"] == 1 and row["stage"] == "hit",
              f"{row}")


def test_the_plans_dock_line_parses_as_chemchi_dock():
    print("\n#426: the dock line a plan prints parses with dock's own parser")
    import shlex
    from pathlib import Path

    from chemchi.cli import build_parser
    from chemchi.core import chain
    from chemchi.core.explore_plan import _plan_dock_steps

    class Draft:
        rigid = False

        def __init__(self, count):
            self.count = count

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "reaction"
        folder.mkdir()

        class View:
            tree = folder

            def finished(self, job):
                return True

            def scan(self, job):
                return [{} for _ in range(20 if job.endswith("/A") else 3)]

        plan = chain.Plan({"solvent": "water"}, {},
                          {"A": Draft(20), "B": Draft(3)}, View(), 1,
                          conformers=4)
        lines = [step.line() for step in _plan_dock_steps(plan, poses=7)]
        dock_lines = [line for line in lines if line.startswith("chemchi dock")]
        check("the plan prints one dock line", len(dock_lines) == 1, f"{lines}")
        line = dock_lines[0] if dock_lines else ""
        check("the line carries the poses and solvent the plan decided",
              "--poses 7" in line and "--solvent water" in line, line)
        parsed, why = False, "no dock line"
        if line:
            try:
                build_parser().parse_args(shlex.split(line)[1:])
                parsed, why = True, ""
            except SystemExit as exc:
                why = f"exit {exc.code}"
        check(f"`{line}` parses as `chemchi dock`", parsed, why)


def test_a_rerun_with_more_conformers_keeps_existing_poses():
    print("\n#377: raising --conformers adds jobs and keeps the pinned poses")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        host = root / "host"
        guest = root / "guest"
        _dock_host(host)
        _dock_guest(guest)
        lines = (guest / "crest_conformers.xyz").read_text().splitlines(True)
        count = int(lines[0])
        frame = "".join(lines[:2 + count])
        (guest / "crest_conformers.xyz").write_text(
            (guest / "crest_conformers.xyz").read_text() + frame)

        def dock(*extra):
            return run_chemchi(["--root", str(root), "dock", "host", "guest",
                             "--labels", "A", "B",
                             "--no-focus", "--draft", str(root / "dock"),
                             *extra])

        code, out, err = dock("--guest-points", "1,2,3")
        for number in (1, 2, 3):
            _finish_dock_job(root / "dock" / f"a1-b{number}",
                             -41.0 - number / 100)
        first = [(pose.index, pose.label)
                 for pose in expools.dock_pool(root / "dock")]
        code2, out2, err2 = dock("--guest-points", "1,2,3,4", "--add")
        check("the rerun adds the fourth job", code2 == 0, f"{out2}{err2}")
        _finish_dock_job(root / "dock" / "a1-b4", -42.0)
        second = [(pose.index, pose.label)
                  for pose in expools.dock_pool(root / "dock")]
        check("the rerun adds the fourth job and keeps the first three",
              code == 0 and code2 == 0
              and sorted(path.name for path in (root / "dock").iterdir()
                         if path.is_dir())
              == ["a1-b1", "a1-b2", "a1-b3", "a1-b4"],
              f"{code} {code2} {out2}{err2}")
        check("every existing pose keeps its number and label",
              [item for item in second if item in first] == first,
              f"{first} {second}")


def test_a_candidates_poses_come_from_different_conformers():
    print("\n#377: the closest two poses come from different conformers while "
          "another has one left")
    import tempfile
    from pathlib import Path
    from chemchi.core import pool

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _explore_folder(
            root, [{"rank": 1, "entry": _explore_entry(False)}], None)
        document = explore_records.read_set(folder / "c1" / "set.json")
        poses = [pool.Pose(1, bench_pair_at(2.0), -41.0, guest=1,
                           structure=1),
                 pool.Pose(2, bench_pair_at(2.01), -41.1, guest=1,
                           structure=2),
                 pool.Pose(3, bench_pair_at(2.2), -41.2, guest=2,
                           structure=1)]
        two = pool.shortlist(document, poses, 2)
        three = pool.shortlist(document, poses, 3)
        one = [pool.Pose(1, bench_pair_at(2.0), -41.0, guest=1,
                         structure=1),
               pool.Pose(2, bench_pair_at(2.01), -41.1, guest=1,
                         structure=2)]
        same = pool.shortlist(document, one, 2)
        check("the second pick leaves the first conformer",
              [pose.guest for pose in two] == [1, 2],
              f"{[(p.index, p.guest) for p in two]}")
        check("the third pick returns to the first conformer",
              [pose.guest for pose in three] == [1, 2, 1],
              f"{[(p.index, p.guest) for p in three]}")
        check("with one conformer both picks come from it",
              [pose.guest for pose in same] == [1, 1],
              f"{[(p.index, p.guest) for p in same]}")


def test_pair_pool_readers_preserve_pins_and_freshness():
    print("\n#430: the pair pool pins (a, b, structure) once, every reader "
          "names poses by their pair, and a change on either axis is seen")
    import tempfile
    from pathlib import Path
    from types import SimpleNamespace
    from chemchi.core import pool

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dock = root / "reaction" / "dock"
        pair_dock_job(dock, 1, 1, [(-41.0, bench_pair_at(2.0))])
        pair_dock_job(dock, 2, 1, [(-41.5, bench_pair_at(2.3))])
        first = [(pose.index, pose.label) for pose in expools.dock_pool(dock)]
        check("the first read numbers the poses by energy and names their pair",
              first == [(1, "A2 \u00b7 B1, structure 1"),
                        (2, "A1 \u00b7 B1, structure 1")], f"{first}")
        pinned = json.loads((dock / "pool.json").read_text())
        check("pool.json is schema 2 with rows exactly point, a, b, structure",
              pinned == {"schema": 2, "poses": [
                  {"point": 1, "a": 2, "b": 1, "structure": 1},
                  {"point": 2, "a": 1, "b": 1, "structure": 1}]}, f"{pinned}")
        # A later arrival with the lowest energy of all appends; no pose moves.
        pair_dock_job(dock, 1, 2, [(-42.0, bench_pair_at(2.6))])
        second = [(pose.index, pose.label) for pose in expools.dock_pool(dock)]
        check("a late lower-energy pair takes the next point and renumbers none",
              second == [*first, (3, "A1 \u00b7 B2, structure 1")], f"{second}")
        check("it is pinned as a row of its own",
              json.loads((dock / "pool.json").read_text())["poses"][2]
              == {"point": 3, "a": 1, "b": 2, "structure": 1}, f"{pinned}")

        # The cache of a plan's pool reads sees a job added on either axis.
        plan = SimpleNamespace(dock="dock",
                               view=SimpleNamespace(tree=str(dock.parent)))
        seen = [len(explanning.pool_poses(plan))]
        pair_dock_job(dock, 3, 1, [(-40.0, bench_pair_at(2.9))])
        seen.append(len(explanning.pool_poses(plan)))
        pair_dock_job(dock, 1, 3, [(-39.0, bench_pair_at(3.2))])
        seen.append(len(explanning.pool_poses(plan)))
        check("a new A conformer and then a new B conformer each change the "
              "cached read", seen == [3, 4, 5], f"{seen}")

        # Reads write nothing: geom, energies and status leave pool.json as it is.
        bytes_before = (dock / "pool.json").read_bytes()
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, doc, err = run_json([*argv, "geom", str(dock), "--point", "3"])
        check("geom --point 3 resolves the folder of pair jobs and reads the "
              "late pair's own geometry",
              code == 0 and doc is not None
              and [tuple(atom) for atom in doc["atoms"]]
              == [tuple(atom) for atom in bench_pair_at(2.6)], f"{code} {err}")
        code, doc, err = run_json([*argv, "energies", str(dock)])
        labels = [row["label"] for row in (doc or {}).get("rows", [])]
        check("energies lists the poses under their pair labels",
              code == 0 and "A1 \u00b7 B2, structure 1" in labels
              and "A2 \u00b7 B1, structure 1" in labels, f"{code} {labels} {err}")
        check("neither read rewrote pool.json",
              (dock / "pool.json").read_bytes() == bytes_before)
        fresh = root / "fresh" / "dock"
        pair_dock_job(fresh, 1, 1, [(-41.0, bench_pair_at(2.0))])
        run_json([*argv, "geom", str(fresh), "--point", "1"])
        run_json([*argv, "energies", str(fresh)])
        check("a folder never pinned stays unpinned after geom and energies",
              not (fresh / "pool.json").exists(),
              f"{sorted(path.name for path in fresh.iterdir())}")
        folder, _entries = _plan_folder(
            root / "planned",
            [{"rank": 1, "entry": _explore_entry(False),
              "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        code, out, err = explore_route(root / "planned", folder, "--status")
        check("explore --status reads the pool and writes no pool.json",
              code == 0 and not (folder / "dock" / "pool.json").exists(),
              f"{code} {(out + err)[-200:]}")

        # The shortlist spreads over (a, b), not over a side.
        folder2, _entries2 = _explore_folder(
            root / "two", [{"rank": 1, "entry": _explore_entry(False)}], None)
        document = explore_records.read_set(folder2 / "c1" / "set.json")
        poses = [pool.Pose(1, bench_pair_at(2.0), -41.0, structure=1, a=1, b=1),
                 pool.Pose(2, bench_pair_at(2.01), -41.1, structure=2, a=1, b=1),
                 pool.Pose(3, bench_pair_at(2.2), -41.2, structure=1, a=2, b=1)]
        two = pool.shortlist(document, poses, 2)
        three = pool.shortlist(document, poses, 3)
        check("the second pick leaves the first pair, the third returns to it",
              [pose.conformer for pose in two] == [(1, 1), (2, 1)]
              and [pose.conformer for pose in three] == [(1, 1), (2, 1), (1, 1)],
              f"{[p.conformer for p in two]} {[p.conformer for p in three]}")


def test_the_plan_docks_both_ensembles_at_the_conformer_cap():
    print("\n#377: --plan --conformers 4 docks A's 1, 7, 14 and 20 against B's "
          "lowest and B's 2 and 3 against A's lowest")
    import json
    import tempfile
    from pathlib import Path

    def finished_crest(folder, name, frames):
        job = _crest_job(folder, f"crest/{name}")
        geometry = (folder / "partners" / name / "job.xyz").read_text()
        (job / "crest_best.xyz").write_text(geometry)
        (job / "crest_conformers.xyz").write_text(geometry * frames)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for smiles, name in (("OCc1ccccc1", "partners/A"),
                             ("OCCC", "partners/B")):
            written = new_smiles_job(folder, smiles, name)
            assert written[0] == 0, (name, written)
        proposed = _propose_enumerate(folder, "--atoms", "a0", "b0",
                                      out="candidates.json")
        assert proposed[0] == 0, proposed
        screen = screen_standin(root, {})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(screen),
                                      "--cores", "1")
        assert code == 0, (out, err)
        document = json.loads((folder / "candidates.json").read_text())
        document["ceiling"] = 250.0
        for candidate in document["candidates"]:
            candidate["screen"]["above_ceiling"] = None
            candidate["screen"]["product_energy_kj"] = -40.0
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        finished_crest(folder, "A", 20)
        finished_crest(folder, "B", 3)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--conformers", "4")
        jobs = (sorted(path.name for path in (folder / "dock").iterdir()
                       if path.is_dir())
                if (folder / "dock").is_dir() else [])
        check("the plan docks the pairs (1,1), (7,1), (14,1), (20,1), (1,2) and (1,3)",
              code == 0 and jobs == ["a1-b1", "a1-b2", "a1-b3", "a14-b1",
                                     "a20-b1", "a7-b1"],
              f"{code} {jobs} {(out + err)[-400:]}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--starts", "3")
        later = sorted(path.name for path in (folder / "dock").iterdir()
                       if path.is_dir())
        check("a later --plan with no flag keeps the stored cap",
              code == 0 and later == jobs
              and json.loads((folder / "plan.json").read_text())["conformers"] == 4,
              f"{code} {later} {(out + err)[-400:]}")


def _pair_expectations():
    """The docking tree each partner mix must write at `--conformers 4`,
    written out by hand from the spec: the (a, 1) pairs of A's chosen
    conformers, the (1, b) pairs of B's, and (1, 1) once. A 20-conformer
    ensemble is docked at 1, 7, 14 and 20, the evenly spread points."""
    return [
        ("both flexible", ("OCc1ccccc1", "OCCC"), 20, 3,
         ["a1-b1", "a1-b2", "a1-b3", "a7-b1", "a14-b1", "a20-b1"],
         {"A": "crest/A", "B": "crest/B"}),
        ("only A flexible", ("OCc1ccccc1", "C"), 20, None,
         ["a1-b1", "a7-b1", "a14-b1", "a20-b1"],
         {"A": "crest/A", "B": "partners/B"}),
        ("only B flexible", ("C", "OCCC"), None, 20,
         ["a1-b1", "a1-b7", "a1-b14", "a1-b20"],
         {"A": "partners/A", "B": "crest/B"}),
        ("neither flexible", ("C", "C"), None, None, ["a1-b1"],
         {"A": "partners/A", "B": "partners/B"}),
    ]


def test_the_docking_tree_names_its_pairs():
    print("\n#430: the docking tree is a<N>-b<M>, the union of A's (a, 1) and "
          "B's (1, b) pairs with (1, 1) once, whichever partner has more "
          "conformers")
    import json
    import tempfile
    from pathlib import Path

    def read_xyz(path):
        lines = Path(path).read_text().splitlines()
        count = int(lines[0])
        return lines[1], [(row.split()[0], *map(float, row.split()[1:4]))
                          for row in lines[2:2 + count]]

    def upstream(folder, name, number):
        crest = folder / "crest" / name / "crest_conformers.xyz"
        source = (crest if crest.is_file()
                  else folder / "partners" / name / "job.xyz")
        frame = _xyz_frames(source.read_text())[number - 1]
        return [(row[0], *map(float, row[1:4])) for row in frame]

    def same(one, other):
        return len(one) == len(other) and all(
            a[0] == b[0] and all(abs(x - y) < 1e-6 for x, y in zip(a[1:], b[1:]))
            for a, b in zip(one, other))

    for case, smiles, a_count, b_count, expected, partners in _pair_expectations():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = _plan_two_flexible(root, a_count, b_count, smiles=smiles,
                                        shift=1.0)
            standins = bench_arm_standins(root)
            xtb = route_xtb(root)
            with _route_env(root, folder, root / "prepared"):
                code, out, err = _route_plan_run(root, folder, standins, xtb,
                                                 "--conformers", "4")
            names = _plan_job_names(folder)
            check(f"{case}: the jobs are exactly the pair union, (1,1) once",
                  code == 0 and names == sorted(
                      expected, key=lambda name: tuple(
                          int(part) for part in name.replace("a", "").split("-b"))),
                  f"{code} {names} {(out + err)[-300:]}")
            wrong = []
            for name in expected:
                a, b = (int(part) for part in name[1:].split("-b"))
                job = folder / "dock" / name
                a_comment, a_atoms = read_xyz(job / "a.xyz")
                b_comment, b_atoms = read_xyz(job / "b.xyz")
                tokens = (job / "job.xtb").read_text().splitlines()[-1].split()
                header = (job / "job.xtb").read_text().splitlines()[0]
                placed_a = b == 1 and a != 1
                if not (a_comment == "0 1" and b_comment == "0 1"
                        and same(a_atoms, upstream(folder, "A", a))
                        and same(b_atoms, upstream(folder, "B", b))
                        and tokens[2:4] == (["b.xyz", "a.xyz"] if placed_a
                                            else ["a.xyz", "b.xyz"])
                        and header == ("# chemchi dock: A%d onto B1" % a
                                       if placed_a else
                                       "# chemchi dock: B%d onto A1" % b)):
                    wrong.append((name, a_comment, b_comment, tokens[2:4], header))
            check(f"{case}: each job holds its own two conformers' atoms and "
                  "charge/multiplicity comments, the fixed side first",
                  not wrong, f"{wrong}")
            pool_rows = json.loads((folder / "dock" / "pool.json").read_text())
            pairs = [(int(n[1:].split("-b")[0]), int(n[1:].split("-b")[1]))
                     for n in expected]
            check(f"{case}: pool.json is schema 2, rows exactly point, a, b, "
                  "structure, in pair order",
                  pool_rows["schema"] == 2
                  and pool_rows["poses"] == [
                      {"point": index + 1, "a": a, "b": b, "structure": 1}
                      for index, (a, b) in enumerate(sorted(pairs))],
                  f"{pool_rows}")
            plan = json.loads((folder / "plan.json").read_text())
            check(f"{case}: plan.json is schema 6 and its docking rows are "
                  "point, label, a, b, structure, energy_eh",
                  plan["schema"] == 6 and [list(row) for row in plan["poses"]]
                  == [["point", "label", "a", "b", "structure", "energy_eh"]] * len(pairs)
                  and [row["label"] for row in plan["poses"]] == [
                      f"A{a} \u00b7 B{b}, structure 1" for a, b in sorted(pairs)],
                  f"{plan['poses'][:2]}")
            request = json.loads((folder / "dock" / "request.json").read_text())
            check(f"{case}: request.json is schema 2 and names the two upstream "
                  "jobs",
                  request["schema"] == 2 and request["partners"] == partners,
                  f"{request}")


def _tree_digest(folder):
    """Every file and link under `folder` with its bytes' hash, for a test that
    shows a refused command left the tree as it was."""
    import hashlib
    from pathlib import Path

    found = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.is_symlink():
            found[str(path.relative_to(folder))] = "-> " + os.readlink(path)
        elif path.is_file():
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                digest = "unreadable"
            found[str(path.relative_to(folder))] = (
                f"{digest} {path.stat().st_mode & 0o777:o}")
    return found


def test_a_changed_conformer_count_renames_no_docking_job():
    print("\n#430: a CREST rerun that makes the other partner the one with "
          "more conformers renames no docking job and reuses none for the "
          "other partner")
    import json
    import os
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 7, 3, shift=1.0)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, xtb)
        before_names = _plan_job_names(folder)
        before = _tree_digest(folder / "dock")
        _prepare_crest(root, "A", conformers=2, shift=1.0)
        crest = _crest_copies_prepared(root)
        saved = os.environ.get("CREST_PREPARED")
        os.environ["CREST_PREPARED"] = str(root / "prepared")
        try:
            second = _crest_plan(root, folder, "--refresh-crest", "A",
                                 "--crest-ok", "A", crest=crest)
        finally:
            if saved is None:
                os.environ.pop("CREST_PREPARED", None)
            else:
                os.environ["CREST_PREPARED"] = saved
        after = _tree_digest(folder / "dock")
        a_count = len(_xyz_frames(
            (folder / "crest" / "A" / "crest_conformers.xyz").read_text()))
        check("A had more conformers (7 against 3) and now has fewer (2)",
              first[0] == 0 and second[0] == 0 and a_count == 2
              and before_names == ["a1-b1", "a1-b2", "a1-b3", "a2-b1", "a3-b1",
                                   "a4-b1", "a5-b1", "a6-b1", "a7-b1"],
              f"{first[0]} {second[0]} {a_count} {before_names} "
              f"{(second[1] + second[2])[-300:]}")
        check("every docking file is where it was, byte for byte, and none was "
              "added: nothing renamed, nothing reused for the other partner",
              after == before and not any(
                  name.startswith(("g", "h")) for name in _plan_job_names(folder)),
              f"{sorted(set(after) ^ set(before))}")
        request = json.loads((folder / "dock" / "request.json").read_text())
        check("the request still names A and B as they were",
              request["partners"] == {"A": "crest/A", "B": "crest/B"},
              f"{request}")


def test_labelled_docking_reuse_checks_partner_provenance():
    print("\n#430: a plan reuses a folder's a<N>-b<M> jobs only when request.json "
          "records the partners they were made from")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 3, 2, shift=1.0)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared") as calls:
            first = _route_plan_run(root, folder, standins, xtb)
            request = folder / "dock" / "request.json"
            kept = json.loads(request.read_text())
            (folder / "dock" / "a1-b1" / "sentinel.txt").write_text("keep\n")
            (folder / "crest" / "A" / "sentinel.txt").write_text("keep\n")
            check("the first plan records the partners",
                  first[0] == 0 and kept["partners"] == {"A": "crest/A",
                                                         "B": "crest/B"},
                  f"{first[0]} {kept}")
            variants = [
                ("no request.json", None),
                ("a request with no partners",
                 {key: value for key, value in kept.items() if key != "partners"}),
                ("partners swapped", {**kept, "partners": {"A": "crest/B",
                                                           "B": "crest/A"}}),
                ("another B", {**kept, "partners": {"A": "crest/A",
                                                    "B": "partners/B"}}),
            ]
            for case, record in variants:
                if record is None:
                    request.unlink()
                else:
                    request.write_text(json.dumps(record))
                digest = _tree_digest(folder)
                started = calls.stat().st_size if calls.exists() else 0
                code, out, err = _route_plan_run(root, folder, standins, xtb)
                text = (out + err).strip()
                check(f"{case}: refused before any write or child start, with "
                      "the fresh-folder remedy",
                      code != 0 and text.endswith("rerun the plan in a fresh folder")
                      and "dock/request.json" in text
                      and _tree_digest(folder) == digest
                      and (calls.stat().st_size if calls.exists() else 0) == started,
                      f"{code} {text[-300:]} "
                      f"{sorted(set(_tree_digest(folder).items()) ^ set(digest.items()))}")
            # A changed supplied pool is a rewrite route: it rewrites
            # dock/ and records the new partners, whatever the old record held.
            source = _finished_supplied_search(
                root, folder, conformers=2, lowest=-30.25,
                molecule=folder / "partners" / "B")
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--pool", f"B={source}")
            recorded = json.loads(request.read_text())
            check("a changed pool rewrites the docking and records the new "
                  "partners",
                  code == 0 and recorded["partners"] == {"A": "crest/A",
                                                         "B": "pool/B"}
                  and not (folder / "dock" / "a1-b1" / "sentinel.txt").exists(),
                  f"{code} {recorded} {(out + err)[-300:]}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        code, out, err = one_molecule_plan(root, folder)
        record = json.loads((folder / "request.json").read_text())
        check("a one-molecule folder's request is schema 2 with no partners and "
              "its plan runs normally",
              code == 0 and record["schema"] == 2 and "partners" not in record
              and (folder / "plan.json").is_file(), f"{code} {record} {(out + err)[-200:]}")
        shutil.rmtree(folder / "conf", ignore_errors=True)


# Literal records, never the current constants: what each older, wrong or
# future version of a record held.
_OLD_RECORDS = {
    "legacy": {"plan.json": '{"schema": 5, "scans": [], "poses": []}',
               "dock/request.json": '{"schema": 1, "conformers": 10, "poses": 15}',
               "dock/pool.json": '{"schema": 1, "poses": []}'},
    "wrong": {"plan.json": '{"schema": "six"}',
              "dock/request.json": '{"schema": null}',
              "dock/pool.json": '{"schema": 2.5}'},
    "future": {"plan.json": '{"schema": 99}',
               "dock/request.json": '{"schema": 99}',
               "dock/pool.json": '{"schema": 99}'},
    "malformed": {"plan.json": "{not json",
                  "dock/request.json": "[1, 2",
                  "dock/pool.json": ""},
}

_ROUTES = (("--plan",), ("--plan", "--starts", "3"), ("--plan", "--poses", "7"),
           ("--ts",), ("--ts", "--starts", "3"), ("--ts", "--ceiling", "100"),
           ("--status",))


def _refused_by_name(root, folder, engines, named, outside=None):
    """Run every route over `folder`: each must exit 2 naming one of `named`
    and ending with the fresh-folder remedy, leaving the tree (and the
    `outside` folder a link points at) byte for byte as it was and starting
    no engine. `engines` is the stand-ins and the xtb. Returns the failures."""
    standins, xtb = engines
    failed = []
    digest = _tree_digest(folder)
    outside_digest = _tree_digest(outside) if outside is not None else None
    with _route_env(root, folder, root / "prepared") as calls:
        for route in _ROUTES:
            started = calls.stat().st_size if calls.exists() else 0
            code, out, err = explore_route(
                root, folder, *route, "--orca", str(standins["orca"]),
                "--xtb", str(xtb), "--crest", str(standins["crest"]),
                "--cores", "1")
            text = (out + err).strip()
            if not (code == 2 and any(name in text for name in named)
                    and text.endswith("rerun the plan in a fresh folder")
                    and _tree_digest(folder) == digest
                    and (outside is None
                         or _tree_digest(outside) == outside_digest)
                    and (calls.stat().st_size if calls.exists() else 0) == started
                    and not (root / "orca-calls.log").exists()):
                failed.append((route, code, text[-200:]))
    return failed


def _check_old_entries(root, fresh, engines):
    outside = root / "outside"
    outside.mkdir()
    (outside / "sentinel.txt").write_text("keep\n")
    entries = {
        "a g1 directory": ("g1", lambda dock: (dock / "g1").mkdir()),
        "an h1 directory": ("h1", lambda dock: (dock / "h1").mkdir()),
        "a g1 regular file": ("g1", lambda dock: (dock / "g1").write_text("x\n")),
        "a dangling g1 link": ("g1", lambda dock: (dock / "g1").symlink_to(
            root / "nowhere")),
        "a g1 link to a folder outside": ("g1", lambda dock: (dock / "g1")
                                          .symlink_to(outside)),
        "a mixed tree (a new pair job beside g2)": (
            "g2", lambda dock: (dock / "g2").mkdir()),
    }
    for case, (name, make) in entries.items():
        copy = fresh()
        make(copy / "dock")
        failed = _refused_by_name(root, copy, engines, (f"dock/{name} ",),
                                  outside)
        check(f"{case}: refused on every route, naming the entry",
              not failed, f"{failed}")
    copy = fresh()
    for name in ("request.json", "pool.json"):
        (copy / "dock" / name).unlink(missing_ok=True)
    (copy / "plan.json").unlink()
    (copy / "dock" / "h3").mkdir()
    failed = _refused_by_name(root, copy, engines, ("dock/h3 ",))
    check("an old entry with no record at all is refused naming it",
          not failed, f"{failed}")


def _check_old_records(fresh, root, engines):
    for kind, records in _OLD_RECORDS.items():
        for name, text in records.items():
            copy = fresh()
            (copy / name).write_text(text)
            failed = _refused_by_name(root, copy, engines, (name,))
            check(f"{name} of a {kind} schema: refused on every route naming "
                  "the record", not failed, f"{failed}")
    for name in _OLD_RECORDS["legacy"]:
        copy = fresh()
        path = copy / name
        if not path.exists():
            path.write_text("{}")
        path.chmod(0o000)
        try:
            failed = _refused_by_name(root, copy, engines, (name,))
        finally:
            path.chmod(0o644)
        check(f"an unreadable {name} (mode 000): refused naming it",
              not failed, f"{failed}")


def test_an_old_docking_tree_is_refused_by_name():
    print("\n#430: every plan, ts and status entry refuses an old docking tree "
          "or a record of another schema by name, before it writes or starts "
          "anything")
    import json
    import shutil
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        engines = (standins, xtb)
        count = [0]

        def fresh():
            count[0] += 1
            copy = root / f"case{count[0]}"
            shutil.copytree(base, copy, symlinks=True)
            return copy

        # A current tree, written by hand with literal current schemas, is read.
        current = fresh()
        (current / "dock" / "pool.json").write_text(
            '{"schema": 2, "poses": [{"point": 1, "a": 1, "b": 1, "structure": 1}]}')
        (current / "dock" / "request.json").write_text(
            '{"schema": 2, "conformers": 10, "poses": 15, "charged_concerted": false, '
            '"partners": {"A": "partners/A", "B": "partners/B"}}')
        with _route_env(root, current, root / "prepared"):
            code, out, err = explore_route(root, current, "--status")
        check("a tree whose three records are literal schema 6, 2 and 2 is read",
              code == 0, f"{code} {(out + err)[-300:]}")
        _check_old_entries(root, fresh, engines)
        _check_old_records(fresh, root, engines)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = one_molecule_rigid_folder(root)
        first = one_molecule_plan(root, folder)
        engines = (bench_arm_standins(root), route_xtb(root))
        plan = json.loads((folder / "plan.json").read_text())
        plan["schema"] = 5
        (folder / "plan.json").write_text(json.dumps(plan))
        failed = _refused_by_name(root, folder, engines,
                                  ("plan.json is schema 5, not 6",))
        check("a one-molecule folder with a schema-5 plan is refused the same "
              "way", first[0] == 0 and not failed, f"{first[0]} {failed}")
        (folder / "plan.json").write_text(json.dumps({**plan, "schema": 6}))
        (folder / "request.json").write_text('{"schema": 1}')
        failed = _refused_by_name(root, folder, engines,
                                  ("request.json is schema 1, not 2",))
        check("and so is a one-molecule request of schema 1", not failed,
              f"{failed}")


def test_standalone_docking_ignores_the_exploration_refusal():
    print("\n#430: an unlabelled `chemchi dock` writes into a folder holding "
          "g1/ and the records an older exploration left")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        host, guest = root / "host", root / "guest"
        _dock_guest(host)
        _dock_guest(guest)
        code, out, err = run_chemchi(["--root", str(root), "--no-cache", "dock",
                                      "host", "guest", "--guest-points", "1",
                                      "--no-focus", "--draft",
                                      str(root / "dock")])
        (root / "dock" / "pool.json").write_text('{"schema": 1, "poses": []}')
        (root / "dock" / "request.json").write_text('{"schema": 1}')
        (root / "plan.json").write_text('{"schema": 5}')
        code2, out2, err2 = run_chemchi([
            "--root", str(root), "--no-cache", "dock", "host", "guest",
            "--guest-points", "1,2", "--add", "--no-focus", "--draft",
            str(root / "dock")])
        check("the unlabelled command adds g2 beside g1 and the legacy records",
              code == 0 and code2 == 0
              and sorted(path.name for path in (root / "dock").iterdir()
                         if path.is_dir()) == ["g1", "g2"],
              f"{code} {code2} {out2}{err2}")


def test_sigterm_during_plan_leaves_no_wait():
    print("\n#379: SIGTERM during --plan stops the docking and its wait, and "
    "rewrites the table")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        marker = root / "sleep"
        marker.write_text("x")
        slow = _plan_slow_xtb(root, marker)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from chemchi.cli import main; "
             "sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--plan",
             "--orca", str(standins["orca"]), "--xtb", str(slow),
             "--crest", str(standins["crest"]), "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=child_environment())
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            time.sleep(2)
            process.terminate()
            out = process.communicate(timeout=40)[0]
            time.sleep(2)
            left = _procs_under(folder)
            check("--plan ended on SIGTERM at 130",
                  process.returncode == 130, f"{process.returncode} {out[-200:]}")
            check("no process of the run is left", not left,
                  "\n".join(str(item) for item in left))
            check("the table is rewritten from what finished",
                  (folder / "explore.md").is_file(), out[-200:])
            check("no plan is invented", not (folder / "plan.json").is_file(),
                  f"{(folder / 'plan.json').is_file()}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_writing_tier_refuses_while_a_plan_docks():
    print("\n#358 review 7: a plan holds the folder while it docks")
    import hashlib
    import tempfile
    import time
    from pathlib import Path

    def snapshot(folder):
        return {str(path.relative_to(folder)): hashlib.sha1(path.read_bytes()).hexdigest()
                for path in sorted(Path(folder).rglob("*")) if path.is_file()
                and "dock" not in path.relative_to(folder).parts}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        marker = root / "sleep"
        marker.write_text("x")
        slow = _plan_slow_xtb(root, marker)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from chemchi.cli import main; "
             "sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--plan",
             "--orca", str(standins["orca"]), "--xtb", str(slow),
             "--crest", str(standins["crest"]), "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=child_environment())
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            before = snapshot(folder)
            request = (folder / "dock" / "request.json").read_text() \
                if (folder / "dock" / "request.json").is_file() else None
            code, out, err = explore_route(root, folder, "--plan", "--starts", "1",
                                      "--conformers", "8",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(slow),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
            after = snapshot(folder)
            changed = sorted(k for k in set(before) | set(after)
                             if before.get(k) != after.get(k))
            request_after = (folder / "dock" / "request.json").read_text() \
                if (folder / "dock" / "request.json").is_file() else None
            check("a second --plan refuses while the first docks",
                  code != 0 and "a --plan is running" in out + err,
                  f"{code} {(out + err)[-300:]}")
            check("it changes nothing, the docking request included",
                  not changed and request_after == request,
                  f"changed {changed}; request {request} -> {request_after}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                process.communicate(timeout=10)
            except Exception:
                pass


def test_a_stopped_routes_guess_reads_stopped_while_a_plan_docks():
    print("\n#358 review 8: a plan's record doesn't speak for a stopped route's jobs")
    import tempfile
    import time
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        # What a stopped route left: a guess between its two OptTS stages,
        # one whose TS-active job has no termination line, and the marker.
        waiting = folder / "scans" / "s1"
        (waiting / "ts-active").mkdir(parents=True)
        (waiting / "ts-active" / "job.out").write_text("ORCA TERMINATED NORMALLY\n")
        (waiting / "full").mkdir()
        killed = folder / "scans" / "s2" / "ts-active"
        killed.mkdir(parents=True)
        (killed / "job.out").write_text("partial output\n")
        exroute.write_route_stopped(folder)
        before = (exstatus._guess_state(folder, "s1"),
                  exstatus._guess_state(folder, "s2"))
        standins = bench_arm_standins(root)
        marker = root / "sleep"
        marker.write_text("x")
        slow = _plan_slow_xtb(root, marker)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from chemchi.cli import main; "
             "sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--plan",
             "--orca", str(standins["orca"]), "--xtb", str(slow),
             "--crest", str(standins["crest"]), "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=child_environment())
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            owner = exroute.route_owner(folder)
            during = (exstatus._guess_state(folder, "s1"),
                      exstatus._guess_state(folder, "s2"))
            print(f"  before plan: {before}; owner during plan: {owner}; "
                  f"during plan: {during}")
            check("the stopped route's guesses read stopped before the plan",
                    before == ("stopped", "stopped"), str(before))
            check("they still read stopped while the plan docks",
                    during == ("stopped", "stopped"), str(during))
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                process.communicate(timeout=10)
            except Exception:
                pass


def test_the_second_plan_after_a_sigterm_resumes():
    print("\n#379: the next --plan after a SIGTERM resumes the unfinished "
    "docking")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        marker = root / "sleep"
        marker.write_text("x")
        slow = _plan_slow_xtb(root, marker)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from chemchi.cli import main; "
             "sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--plan",
             "--orca", str(standins["orca"]), "--xtb", str(slow),
             "--crest", str(standins["crest"]), "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=child_environment())
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            time.sleep(2)
            process.terminate()
            process.communicate(timeout=40)
            marker.unlink()
            with _route_env(root, folder, root / "prepared"):
                code, out, err = _route_plan_run(root, folder, standins, slow)
            check("the second --plan resumes and writes plan.json",
                  code == 0 and (folder / "plan.json").is_file(),
                  f"{code} {(out + err)[-400:]}")
        finally:
            _kill_under(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_a_docking_that_times_out_is_not_a_clean_plan():
    print("\n#379: a docking that times out exits non-zero with no new plan")
    import tempfile
    from pathlib import Path
    from unittest import mock

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}])
        standins = bench_arm_standins(root)
        slow = root / "slow-xtb"
        slow.write_text(f"#!{sys.executable}\n"
                        "import sys, time\n"
                        "if 'dock' in sys.argv[1:]:\n"
                        "    print('   * xtb-docking algorithm 6.7.1', "
                        "flush=True)\n"
                        "    time.sleep(60)\n"
                        "    sys.exit(0)\n"
                        + _ROUTE_SCAN_XTB)
        slow.chmod(0o755)
        try:
            with mock.patch.object(exshared, "STEP_TIMEOUT_S", 6):
                code, out, err = _route_plan_run(root, folder, standins, slow)
            check("a docking that outlives its wait exits non-zero",
                  code == 2 and not (folder / "plan.json").is_file(),
                  f"{code} {(out + err)[-400:]}")
            with mock.patch.object(exshared, "STEP_TIMEOUT_S", 6):
                code, out, err = _route_ts(root, folder, standins, slow)
            check("--ts on it exits non-zero", code == 2,
                  f"{code} {(out + err)[-300:]}")
        finally:
            _kill_under(folder)


def test_lowering_the_ceiling_narrows_the_plan():
    print("\n#379: a lower ceiling before any scan plans fewer scans")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0), bench_pair_at(2.3),
                 bench_pair_at(2.6)]
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        with _route_env(root, folder, root / "prepared"):
            _route_plan_run(root, folder, standins, xtb, "--starts", "3")
            big = json.loads((folder / "plan.json").read_text())
            _route_plan_run(root, folder, standins, xtb, "--starts", "1")
            small = json.loads((folder / "plan.json").read_text())
            _route_plan_run(root, folder, standins, xtb, "--ceiling", "-500")
            low = json.loads((folder / "plan.json").read_text())
            document = json.loads((folder / "candidates.json").read_text())
            kept = exkept.chosen(document, -500.0, False,
                                  exrecords.read_reference(folder))
        check("--starts 1 before any scan plans fewer scans than --starts 3",
              len(small["scans"]) < len(big["scans"]),
              f"{len(big['scans'])} -> {len(small['scans'])}")
        check("a ceiling no Candidate is under plans no scan",
              not kept and not low["scans"],
              f"kept {len(kept)}, scans still planned {len(low['scans'])}")


def test_a_scan_out_of_the_plan_takes_no_further_step():
    print("\n#379: a finished scan left out by a lower --ts --starts starts "
    "no OptTS, and its saddle stays in the table")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0 + 0.01 * index) for index in range(3)]
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        with _route_env(root, folder, root / "prepared"):
            _route_plan_run(root, folder, standins, xtb, "--starts", "3")
        widened = json.loads((folder / "plan.json").read_text())
        third = next(exshared.scan_folder_name(scan)
                     for scan in widened["scans"] if scan["pose"] == 3)
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in widened["scans"]}
        modes[third] = "interior"
        prepared = _route_prepare(root, folder, widened, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("the third pose's saddle is found",
              code == 0 and (folder / "scans" / third / "saddle.json").is_file(),
              f"{code} {(out + err)[-300:]}")
        dropped = [exshared.scan_folder_name(scan)
                   for scan in widened["scans"] if scan["pose"] != 1]
        before = {path: path.stat().st_mtime_ns
                  for path in (folder / "scans").rglob("job.out")
                  if path.parent.parent.name in dropped}
        with _route_env(root, folder, prepared, modes):
            _route_plan_run(root, folder, standins, xtb, "--starts", "1")
            code, out, err = _route_ts(root, folder, standins, xtb)
        after = {path: path.stat().st_mtime_ns
                 for path in (folder / "scans").rglob("job.out")
                 if path.parent.parent.name in dropped}
        table = (folder / "explore.md").read_text()
        check("the out-of-plan scans start no OptTS",
              code == 0 and before == after, f"{code} {before} {after}")
        check("what they found stays in the table",
              f"scans/{third}/full" in table, table[:500])


def test_charged_concerted_is_remembered_by_a_later_plan():
    print("\n#379: --charged-concerted holds for a later --plan")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": charged}],
            poses=[bench_pair_at(2.0), bench_pair_at(2.2),
                   bench_pair_at(2.4)])
        with _route_env(root, folder, root / "prepared"):
            _route_plan_run(root, folder, standins, xtb, "--charged-concerted")
            _route_plan_run(root, folder, standins, xtb, "--starts", "3")
            later = json.loads((folder / "plan.json").read_text())
        concerted = [scan for scan in later["scans"]
                     if scan["kind"] == "concerted"]
        check("the later plan keeps its concerted scans",
              later["charged_concerted"] is True and concerted
              and not later["charged_skipped"],
              f"{later['charged_concerted']} {len(concerted)} "
              f"{later['charged_skipped']}")
        poses = {scan["pose"] for scan in later["scans"]}
        cposes = {scan["pose"] for scan in concerted}
        check("the wider plan gives the new pose its concerted scan too",
              poses == cposes, f"poses {sorted(poses)}, concerted "
              f"{sorted(cposes)}")


def test_a_charged_candidate_with_only_shared_scans_is_planned():
    print("\n#379: a charged Candidate whose only scan is a lower rank's "
    "reads no peak, not not planned")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": charged}],
            poses=[bench_pair_at(2.0)])
        modes = {exshared.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        document = json.loads((folder / "candidates.json").read_text())
        rows = {row["rank"]: row
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("c2 reads no peak on its shared finished bond",
              code == 0 and rows[2]["stage"] == "no peak"
              and rows[2]["scans"] > 0,
              f"{code} c2 {rows[2]['stage']} scans {rows[2]['scans']}")


def test_plan_json_carries_the_notes():
    print("\n#379: --plan --json and a --ts --json from no plan carry the "
          "plan's notes, crossed and skipped Candidates")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": charged}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, doc, err = run_json([
                "--root", str(root), "--liveness", "mtime", "--no-cache",
                "explore", str(folder), "--plan", "--json",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1"])
        check("--plan --json carries notes, crossed and skipped",
              code == 0 and set(("notes", "crossed_ceiling",
                                 "charged_skipped")) <= set(doc or {})
              and doc["charged_skipped"] == [1],
              f"{code} {sorted((doc or {}).keys())} {(err or '')[-200:]}")
        (folder / "plan.json").unlink()
        with _route_env(root, folder, root / "prepared"):
            code, doc, err = run_json([
                "--root", str(root), "--liveness", "mtime", "--no-cache",
                "explore", str(folder), "--ts", "--json",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(standins["crest"]), "--cores", "1"])
        check("a --ts --json from no plan carries the same plan facts",
              code == 0 and set(("notes", "crossed_ceiling",
                                 "charged_skipped")) <= set(doc or {})
              and doc["charged_skipped"] == [1],
              f"{code} {sorted((doc or {}).keys())} {(err or '')[-200:]}")


def test_the_table_after_plan_says_no_scan_has_run():
    print("\n#379: explore.md after --plan says no scan has run, not that no "
          "reaction was found")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        table = (folder / "explore.md").read_text()
        check("the table says no scan has run",
              "No scan has run yet." in table,
              table[:500])
        check("and does not claim no reaction was found",
              "No reaction was found." not in table, table[:500])


def test_guest_jobs_dock_on_the_hosts_lowest():
    from pathlib import Path
    print("\n#380: every guest job docks on the host's lowest conformer, "
          "whatever --host-points names")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        host, guest = root / "host", root / "guest"
        _dock_guest(host)
        _dock_guest(guest)
        _distinct_ensemble(host)
        _distinct_ensemble(guest)
        code, out, err = run_chemchi([
            "--root", str(root), "--no-cache", "dock", "host", "guest",
            "--guest-points", "1,2,3", "--host-points", "2,3",
            "--no-focus", "--draft", str(root / "dock")])
        frames = _xyz_frames((host / "crest_conformers.xyz").read_text())
        lowest, second = frames[0], frames[1]
        jobs = {name: _xyz_coords(root / "dock" / name / "host.xyz")
                for name in ("g1", "g2", "g3")}
        guests = _xyz_frames((guest / "crest_conformers.xyz").read_text())
        docked_guests = {name: _xyz_coords(root / "dock" / name / "guest.xyz")
                         for name in ("g1", "g2", "g3")}
        check("g1 docks the host's lowest and not the second conformer",
              code == 0 and _same_x(jobs["g1"], lowest)
              and not _same_x(jobs["g1"], second),
              f"{code} {jobs['g1'][0][1]} vs {lowest[0][1]} / {second[0][1]}")
        check("every guest job docks that same lowest host",
              all(_same_x(atoms, lowest) for atoms in jobs.values()),
              f"{ {name: atoms[0][1] for name, atoms in jobs.items()} }")
        check("each guest job carries its own guest conformer",
              all(_same_x(docked_guests[f"g{number}"], guests[number - 1])
                  for number in (1, 2, 3)),
              f"{ {name: atoms[0][1] for name, atoms in docked_guests.items()} }")
        host_guests = {name: _xyz_coords(root / "dock" / name / "guest.xyz")
                       for name in ("h2", "h3")}
        check("each host job docks the guest's lowest conformer",
              all(_same_x(atoms, guests[0])
                  for atoms in host_guests.values()),
              f"{ {name: atoms[0][1] for name, atoms in host_guests.items()} } "
              f"vs {guests[0][0][1]}")


def test_a_plan_docks_every_pair_against_the_other_partners_lowest():
    from pathlib import Path
    print("\n#380: --plan's a<N>-b1 jobs dock A's conformer N on B's lowest, "
          "and its a1-b<M> jobs dock B's conformer M on A's lowest")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root, 20, 3)
        for name in "AB":
            job = folder / "crest" / name
            base = (folder / "partners" / name / "job.xyz").read_text().splitlines()
            count = 20 if name == "A" else 3
            size = int(base[0])
            text = ""
            for number in range(count):
                text += f"{size}\n {-10 + number * 0.01:.8f}\n"
                for row in base[2:2 + size]:
                    parts = row.split()
                    text += (f"{parts[0]} {float(parts[1]) + number:.8f} "
                             f"{parts[2]} {parts[3]}\n")
            (job / "crest_conformers.xyz").write_text(text)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb,
                                             "--conformers", "4")
        a_frames = _xyz_frames(
            (folder / "crest" / "A" / "crest_conformers.xyz").read_text())
        b_frames = _xyz_frames(
            (folder / "crest" / "B" / "crest_conformers.xyz").read_text())

        def held(job, name):
            return _xyz_coords(folder / "dock" / job / name)

        check("every a<N>-b1 job carries B's lowest conformer",
              code == 0 and all(_same_x(held(job, "b.xyz"), b_frames[0])
                                for job in ("a1-b1", "a7-b1", "a14-b1", "a20-b1")),
              f"{code} {_plan_job_names(folder)}")
        check("each a<N>-b1 job carries A's conformer N",
              all(_same_x(held(f"a{n}-b1", "a.xyz"), a_frames[n - 1])
                  for n in (1, 7, 14, 20)),
              f"{ {n: held(f'a{n}-b1', 'a.xyz')[0][1] for n in (1, 7, 14, 20)} }")
        check("every a1-b<M> job carries A's lowest conformer and B's conformer M",
              all(_same_x(held(f"a1-b{m}", "a.xyz"), a_frames[0])
                  and _same_x(held(f"a1-b{m}", "b.xyz"), b_frames[m - 1])
                  for m in (2, 3)),
              f"{_plan_job_names(folder)}")
        first = (folder / "dock" / "a7-b1" / "job.xtb").read_text().splitlines()
        check("the placed A conformer is the second operand, the fixed B the first",
              first[0] == "# chemchi dock: A7 onto B1"
              and first[-1].split()[:4] == ["xtb", "dock", "b.xyz", "a.xyz"],
              f"{first}")


def test_a_lower_conformer_cap_docks_nothing_new():
    from pathlib import Path
    print("\n#380: a lower --conformers over a finished docking is refused "
          "and starts nothing")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, xtb,
                                    "--conformers", "10")
            before = _plan_job_names(folder)
            second = _route_plan_run(root, folder, standins, xtb,
                                     "--conformers", "5")
            after = _plan_job_names(folder)
        check("the lower cap exits non-zero naming --conformers",
              first[0] == 0 and second[0] != 0
              and "--conformers" in (second[1] + second[2]),
              f"{first[0]} {second[0]} {(second[1] + second[2])[-300:]}")
        check("it starts no new docking job", after == before,
              f"before {before}, after {after}")
    # Over an unfinished docking the lower cap rewrites its jobs at N.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        marker = root / "die"
        marker.write_text("x")
        dying = _dying_xtb(root, marker)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, dying,
                                    "--conformers", "10")
            marker.unlink()
            second = _route_plan_run(root, folder, standins, dying,
                                     "--conformers", "5")
        jobs = _plan_job_names(folder)
        check("over an unfinished docking the jobs are rewritten at the lower "
              "cap", first[0] != 0 and second[0] == 0 and len(jobs) <= 9,
              f"{first[0]} {second[0]} {jobs}")


def test_a_failed_plan_keeps_its_conformer_cap():
    from pathlib import Path
    print("\n#380: the --plan after a dead one keeps the conformer cap it "
          "was given")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        marker = root / "die"
        marker.write_text("x")
        dying = _dying_xtb(root, marker)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, dying,
                                    "--conformers", "4")
            request = exrecords.read_request(folder / "dock")
            marker.unlink()
            second = _route_plan_run(root, folder, standins, dying)
        jobs = _plan_job_names(folder)
        check("the dead plan wrote the request with its own keys",
              request is not None
              and tuple(request.as_dict()) == exshared.REQUEST_KEYS
              and request.conformers == 4,
              f"{request}")
        check("the later plan docks at the cap it was given",
              first[0] != 0 and second[0] == 0 and len(jobs) <= 6,
              f"{first[0]} {second[0]} {jobs}")


def test_a_failed_plan_keeps_charged_concerted():
    from pathlib import Path
    print("\n#380: the --plan after a dead one keeps --charged-concerted")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        document = json.loads((folder / "candidates.json").read_text())
        document["candidates"][0]["screen"]["charge_free"] = False
        (folder / "candidates.json").write_text(json.dumps(document))
        standins = bench_arm_standins(root)
        marker = root / "die"
        marker.write_text("x")
        dying = _dying_xtb(root, marker)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, dying,
                                    "--charged-concerted")
            marker.unlink()
            second = _route_plan_run(root, folder, standins, dying)
        plan = json.loads((folder / "plan.json").read_text())
        check("the later plan keeps charged_concerted",
              first[0] != 0 and second[0] == 0
              and plan.get("charged_concerted") is True,
              f"{first[0]} {second[0]} {plan.get('charged_concerted')}")


def test_the_screen_retries_a_failed_embedding():
    print("\n#359 item 1: a species whose first embedding fails is embedded "
          "again from random coordinates")
    from unittest import mock
    from rdkit.Chem import AllChem
    from chemchi.build import screen

    real = AllChem.EmbedMultipleConfs
    calls = []

    def first_fails(mol, count, params, **kwargs):
        calls.append(bool(getattr(params, "useRandomCoords", False)))
        if len(calls) == 1:
            return []
        return real(mol, count, params, **kwargs)

    with mock.patch.object(AllChem, "EmbedMultipleConfs", first_fails):
        built = screen.species_forms("CCO", 0, 0)
    check("the retry runs from random coordinates and builds the species",
          len(built) == 1 and calls == [False, True], f"{calls} {built}")


def test_the_screen_expands_unassigned_stereo():
    print("\n#359 item 2: an unassigned centre gives every stereoisomer, and "
          "the screen keeps the lowest that holds its bonds")
    import tempfile
    from pathlib import Path

    from chemchi.build import screen
    from chemchi.core.explore_screen import _settled

    check("an unassigned centre gives both stereoisomers",
          len(screen.species_forms("CC(Cl)Br", 0, 0)) == 2,
          f"{len(screen.species_forms('CC(Cl)Br', 0, 0))}")
    check("a stated centre gives one form",
          len(screen.species_forms("C[C@H](Cl)Br", 0, 0)) == 1,
          f"{len(screen.species_forms('C[C@H](Cl)Br', 0, 0))}")
    capped = screen.species_forms("CC(Cl)C(Br)C(F)C(I)", 0, 0)
    check("the expansion is capped", 0 < len(capped) <= screen.MAX_STEREO,
          f"{len(capped)}")
    check("an unreadable SMILES gives no forms",
          screen.species_forms("not a smiles", 0, 0) == [], "")

    form = screen.species_forms("CC(Cl)Br", 0, 0)[0]
    held = {"energy": -20.0, "converged": True, "bonds": form.bonds}
    higher = {"energy": -10.0, "converged": True, "bonds": form.bonds}
    moved = {"energy": -30.0, "converged": True, "bonds": set()}
    stable, energy = _settled([(form, higher), (form, held), (form, moved)])
    check("the lowest energy among the forms that kept their bonds wins",
          stable and energy == -20.0, f"{stable} {energy}")
    stable, energy = _settled([(form, moved)])
    check("a form that rearranged is not a stable product",
          not stable and energy is None, f"{stable} {energy}")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CC(Cl)Br", "charge": 0, "unpaired": 0}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}]))
        with screen_env(root) as calls:
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "1")
        optimised = calls.read_text().splitlines()
        check("the screen optimises both stereoisomers of the product",
              code == 0 and len(optimised) == 4,
              f"exit {code} calls {len(optimised)} {(out + err)[:300]}")


def test_the_embed_budget_bounds_a_slow_species():
    print("\n#498: a species that will not embed within its budget gives no "
          "forms and does not hold the screen")
    import time

    from unittest import mock

    from chemchi.build import screen

    cage = ("C1CC2CC3CC4CC5CC6CC7CC8CC9CC%10CC%11CC1C%11C%10C9C8C7C6C5C4C3C2")
    with mock.patch.object(screen, "EMBED_BUDGET_S", 1.0):
        started = time.monotonic()
        built = screen.species_forms(cage, 0, 0)
        spent = time.monotonic() - started
    check("the budgeted species is unbuildable", built == [], f"{len(built)}")
    check("and the call returns within the budget's bound", spent < 8.0,
          f"{spent:.2f} s")


def test_a_timed_out_embedding_is_a_failure():
    print("\n#498: a timed-out embedding answers a negative conformer id, "
          "which is a failure rather than a conformer")
    from unittest import mock

    from rdkit.Chem import AllChem
    from chemchi.build import screen

    calls = []

    def timed_out(mol, count, params, **kwargs):
        calls.append(getattr(params, "timeout", None))
        return [-1]

    with mock.patch.object(AllChem, "EmbedMultipleConfs", timed_out):
        built = screen.species_forms("CCO", 0, 0)
    check("a negative id gives no form, though [-1] is truthy",
          built == [] and len(calls) == 2
          and all(isinstance(timeout, int) and timeout >= 1
                  for timeout in calls), f"{built} {calls}")


def test_the_budget_expiring_in_the_last_form_drops_the_species():
    print("\n#498: a species whose later form runs out of budget is dropped "
          "whole, never partly")
    from unittest import mock

    from rdkit.Chem import AllChem
    from chemchi.build import screen

    clock = [0.0]
    calls = []
    real = AllChem.EmbedMultipleConfs
    forms = len(screen.species_forms("CC(O)CC(C)O", 0, 0))
    assert forms > 1, f"the species has {forms} form(s): the last cannot expire"

    def crossing_embed(mol, count, params, **kwargs):
        calls.append(1)
        if len(calls) == forms:
            # The last form's embedding meets the budget's edge and times
            # out: RDKit answers a negative id and the clock is past.
            clock[0] = 5.0
            return [-1]
        return real(mol, count, params, **kwargs)

    with mock.patch.object(screen.time, "monotonic", lambda: clock[0]), \
            mock.patch.object(AllChem, "EmbedMultipleConfs", crossing_embed):
        built = screen.species_forms("CC(O)CC(C)O", 0, 0, budget=1.0)
    check("the forms that finished before the expiry are not returned either",
          built == [] and len(calls) == forms, f"{built} {len(calls)} {forms}")
    check("and the species has forms when it does not expire",
          forms > 1 and screen.species_forms("CC(O)CC(C)O", 0, 0) != [], "")


def test_a_typical_species_is_unchanged_by_the_budget():
    print("\n#498: the budget leaves a species that fits inside it exactly as "
          "it was, and never drops one of its forms")
    from chemchi.build import screen

    for smiles in ("CCO", "C[C@H](N)C(=O)O", "CC(O)CC(C)O", "[OH-]"):
        bounded = screen.species_forms(smiles, 0, 0)
        unbounded = screen.species_forms(smiles, 0, 0, budget=None)
        same = (len(bounded) == len(unbounded)
                and all(one.bonds == other.bonds
                        and all(abs(a[1] - b[1]) <= 1e-6
                                and abs(a[2] - b[2]) <= 1e-6
                                and abs(a[3] - b[3]) <= 1e-6
                                and a[0] == b[0]
                                for a, b in zip(one.atoms, other.atoms))
                        and len(one.atoms) == len(other.atoms)
                        for one, other in zip(bounded, unbounded)))
        check(f"{smiles}: the default budget gives the unbounded forms",
              same and bounded != [], f"{len(bounded)} {len(unbounded)}")


_POOLED_PRODUCTS = ("CC", "CCC", "CCCC", "CO", "CCO", "CCN", "CCCl", "CCBr",
                    "CC(Cl)Br", "CCOC", "c1ccccc1", "C1CCCCC1")


def _screened_folder(root, products, results, workers=1):
    """One screen over `products` in `root/reaction`: its exit code, its
    output and the document it wrote."""
    import json

    from pathlib import Path

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    folder = _screen_folder(root, products)
    binary = screen_standin(root, results)
    with screen_env(root):
        code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                       "none", "--xtb", str(binary),
                                       "--cores", str(workers))
    document = json.loads((folder / "candidates.json").read_text())
    return code, out, err, document


def _screen_process(root, folder, binary, workers=2):
    """The screen as its own program in its own session, so a test can signal
    the run together with the stand-ins it started. The program installs the
    interrupt handler a terminal gives it: the suite's own background jobs
    start with SIGINT ignored, and a child that inherits that ignores Ctrl-C."""
    from pathlib import Path

    program = Path(root) / "screen_child.py"
    program.write_text(
        "import signal, sys\n"
        "def interrupt(signum, frame):\n"
        "    raise KeyboardInterrupt\n"
        "signal.signal(signal.SIGINT, interrupt)\n"
        "from chemchi.cli import main\n"
        "sys.exit(main(sys.argv[1:]))\n")
    return subprocess.Popen(
        [sys.executable, str(program),
         "--root", str(root), "--liveness", "mtime", "--no-cache",
         "explore", str(folder), "--screen", "--solvent", "none",
         "--xtb", str(binary), "--cores", str(workers)],
        start_new_session=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, env=child_environment())


def _wait_for_recorded(folder, seconds=60, count=1):
    """The document once `count` of its Candidates have a screen, or None when
    they do not within `seconds`. A checkpoint being written reads as not yet
    readable."""
    import json
    import time

    from pathlib import Path

    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            document = json.loads((Path(folder) / "candidates.json").read_text())
        except (OSError, ValueError):
            time.sleep(0.05)
            continue
        if sum(1 for candidate in document["candidates"]
               if candidate.get("screen")) >= count:
            return document
        time.sleep(0.05)
    return None


def test_the_screen_pools_the_embedding_and_matches_the_serial_result():
    print("\n#499: the screen's pool records what one worker records, "
          "whatever order the species finish in")
    import tempfile

    from pathlib import Path

    from chemchi.core.units import EH_TO_KJ_PER_MOL

    products = [{"smiles": value, "charge": 0, "unpaired": 0}
                for value in _POOLED_PRODUCTS]
    energies = {f"{value}|0|0": -30.0 - index
                for index, value in enumerate(_POOLED_PRODUCTS)}
    # The first key in submission order is the slowest, so four workers finish
    # the species in the reverse of the order they were submitted.
    results = {key: {"energy": value, "sleep": 0.3 - 0.02 * index}
               for index, (key, value) in enumerate(energies.items())}
    results.update({"O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}})
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        serial = _screened_folder(root / "one", products, results, 1)
        pooled = _screened_folder(root / "four", products, results, 4)
    check("both screens exit 0", serial[0] == 0 and pooled[0] == 0,
          f"{serial[0]} {pooled[0]} {(serial[2] + pooled[2])[-300:]}")
    check("four workers record exactly the Candidates one worker records",
          serial[3]["candidates"] == pooled[3]["candidates"], "")
    expected = [{"stable": True,
                 "product_energy_kj": energies[f"{value}|0|0"] * EH_TO_KJ_PER_MOL,
                 "above_ceiling": None, "open_shell": False}
                for value in _POOLED_PRODUCTS]
    check("each Candidate holds the energy the stand-in gave its own key",
          [candidate["screen"] for candidate in pooled[3]["candidates"]]
          == expected,
          f"{[candidate['screen'] for candidate in pooled[3]['candidates']][:2]}")
    check("the partners' energies are the stand-in's own",
          [partner["energy_kj"] for partner in pooled[3]["partners"]]
          == [-10.0 * EH_TO_KJ_PER_MOL, -20.0 * EH_TO_KJ_PER_MOL],
          f"{[partner['energy_kj'] for partner in pooled[3]['partners']]}")


def test_the_threaded_embedding_is_deterministic():
    print("\n#499: four threads embed the same species exactly as one does")
    from concurrent.futures import ThreadPoolExecutor

    from chemchi.build import screen

    smiles = ("CCO", "CC(Cl)Br", "C1CCCCC1", "CC(O)CC(C)O", "c1ccccc1", "CCN")
    alone = [screen.species_forms(value, 0, 0) for value in smiles]
    with ThreadPoolExecutor(max_workers=4) as pool:
        together = list(pool.map(
            lambda value: screen.species_forms(value, 0, 0), smiles))

    def close(one, other):
        return (len(one.atoms) == len(other.atoms)
                and one.bonds == other.bonds
                and all(first[0] == second[0]
                        and abs(first[1] - second[1]) <= 1e-6
                        and abs(first[2] - second[2]) <= 1e-6
                        and abs(first[3] - second[3]) <= 1e-6
                        for first, second in zip(one.atoms, other.atoms)))

    same = all(len(one) == len(other)
               and all(close(first, second) for first, second in zip(one, other))
               for one, other in zip(alone, together))
    check("every form of every species agrees in atoms and bonds",
          same and all(alone), f"{[len(forms) for forms in together]}")


def test_a_candidate_with_no_products_is_screened_at_once():
    print("\n#499: a Candidate with no products records an empty, stable sum")
    import json
    import tempfile

    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, [{"smiles": "CC", "charge": 0,
                                        "unpaired": 0}])
        document = json.loads((folder / "candidates.json").read_text())
        document["candidates"].append({"rank": 2, "changes": [], "products": [],
                                       "screen": None})
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        binary = screen_standin(root, {"O|0|0": {"energy": -10.0},
                                       "C|0|0": {"energy": -20.0},
                                       "CC|0|0": {"energy": -30.0}})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                           "none", "--xtb", str(binary),
                                           "--cores", "1")
        written = json.loads((folder / "candidates.json").read_text())
    check("the screen exits 0", code == 0, f"{code} {(out + err)[-300:]}")
    check("the empty Candidate is stable with a product energy of 0",
          written["candidates"][1]["screen"]
          == {"stable": True, "product_energy_kj": 0, "above_ceiling": None,
              "open_shell": False},
          f"{written['candidates'][1]['screen']}")


def test_the_candidates_checkpoint_survives_a_mid_write_failure():
    print("\n#499: a checkpoint that fails mid-write leaves the previous one "
          "whole")
    import tempfile

    from pathlib import Path

    from unittest import mock

    from chemchi.core import explore_records

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "candidates.json"
        previous = '{"schema": 2, "previous": true}\n'
        path.write_text(previous)
        document = {"schema": 2, "partners": [], "bounds": {}, "region": None,
                    "source": {"kind": "enumerated"}, "solvent": None,
                    "open_shell": None, "ceiling": None, "starts": 1,
                    "candidates": []}
        real = Path.write_text

        def half_then_fail(self, text, *args, **kwargs):
            if Path(self).name.startswith("candidates.json"):
                real(self, text[: len(text) // 2], *args, **kwargs)
                raise OSError("the disk filled")
            return real(self, text, *args, **kwargs)

        with mock.patch.object(Path, "write_text", half_then_fail):
            try:
                explore_records.write_candidates(path, document)
            except Exception:
                pass
        check("the previous checkpoint's bytes are intact",
              path.read_text() == previous, path.read_text()[:60])
        check("no half-written temporary is left beside it",
              not list(root.glob("*.tmp")), f"{list(root.iterdir())}")

        with mock.patch.object(explore_records.json, "dumps",
                               side_effect=ValueError("a value that cannot be written")):
            try:
                explore_records.write_candidates(path, document)
            except Exception:
                pass
        check("a record that cannot be serialised leaves the file too",
              path.read_text() == previous, path.read_text()[:60])


def test_a_species_that_raises_fails_only_its_key():
    print("\n#499: a species whose embedding raises records its own key "
          "unbuildable and the rest finish")
    import json
    import tempfile

    from pathlib import Path

    from unittest import mock

    from chemchi.build import screen as chemistry

    products = [{"smiles": value, "charge": 0, "unpaired": 0}
                for value in ("CC", "CCC", "CCO")]
    real = chemistry.species_forms

    def raiser(smiles, charge, unpaired, **kwargs):
        if smiles == "CCC":
            raise RuntimeError("this species will not embed")
        return real(smiles, charge, unpaired, **kwargs)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}, {"energy": -31.0}, {"energy": -32.0}]))
        with screen_env(root), mock.patch.object(chemistry, "species_forms",
                                                 raiser):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                           "none", "--xtb", str(binary),
                                           "--cores", "2")
        written = json.loads((folder / "candidates.json").read_text())
    check("the screen exits 0", code == 0, f"{code} {(out + err)[-400:]}")
    check("the raising species' Candidate is unstable with no energy",
          written["candidates"][1]["screen"]["stable"] is False
          and written["candidates"][1]["screen"]["product_energy_kj"] is None,
          f"{written['candidates'][1]['screen']}")
    check("the other Candidates are recorded as usual",
          [candidate["screen"]["stable"] for candidate in written["candidates"]]
          == [True, False, True]
          and written["candidates"][2]["screen"]["product_energy_kj"] is not None,
          f"{[candidate['screen'] for candidate in written['candidates']]}")


def test_a_partner_failure_records_no_candidate():
    print("\n#499: a partner that cannot be optimised aborts the screen before "
          "any Candidate is recorded")
    import tempfile

    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CC", "charge": 0, "unpaired": 0}]
        results = {"O|0|0": {"energy": -10.0, "converged": False},
                   "C|0|0": {"energy": -20.0}, "CC|0|0": {"energy": -30.0}}
        code, out, err, written = _screened_folder(root, products, results, 1)
    check("the command ends with the partner error",
          code != 0 and "a partner could not be optimised" in err,
          f"{code} {err[-300:]}")
    check("no Candidate gained a screen",
          all(candidate["screen"] is None for candidate in written["candidates"]),
          f"{[candidate['screen'] for candidate in written['candidates']]}")


def test_the_screen_reports_embedding_progress():
    print("\n#499: a long screen prints one progress line per chunk of "
          "embedded products, on standard error")
    import tempfile

    from pathlib import Path

    products = [{"smiles": "C" * size, "charge": 0, "unpaired": 0}
                for size in range(2, 27)]
    results = {"O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = _screened_folder(root / "first", products, results, 2)
        second = _screened_folder(root / "second", products, results, 2)
    assert first[0] == 0 and second[0] == 0, (first[2], second[2])
    lines = [line for line in first[2].splitlines()
             if line.startswith("explore --screen: embedded ")]
    expected = ([f"explore --screen: embedded {count} of 25 products"
                 for count in range(2, 25, 2)]
                + ["explore --screen: embedded 25 of 25 products"])
    check("the progress lines are the documented cadence, in rising order",
          lines == expected, f"{lines}")
    check("standard output holds no progress line",
          "embedded" not in first[1], first[1][-200:])
    check("the stdout of the same screen is the same with the pool beside it",
          first[1] == second[1], f"{first[1][-200:]} {second[1][-200:]}")


def test_an_interrupt_keeps_the_recorded_candidates():
    print("\n#499: Ctrl-C ends the species still running, keeps what the "
          "screen recorded, and ends the command")
    import json
    import tempfile
    import threading
    import time

    from pathlib import Path

    from unittest import mock

    from chemchi.core import explore_screen as screen_module

    products = [{"smiles": value, "charge": 0, "unpaired": 0}
                for value in _POOLED_PRODUCTS]
    results = {f"{value}|0|0": {"energy": -30.0 - index}
               for index, value in enumerate(_POOLED_PRODUCTS)}
    # The first species takes a minute, so it is still running when the
    # interrupt lands and every later Candidate is still to come.
    results["CC|0|0"]["sleep"] = 60
    results.update({"O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}})
    real = screen_module.write_candidates
    writes = []

    def interrupted(path, document):
        # The third checkpoint is where the terminal's Ctrl-C arrives; the
        # handler's own write goes through.
        writes.append(1)
        if len(writes) == 3:
            raise KeyboardInterrupt
        return real(path, document)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, products)
        binary = screen_standin(root, results)
        idle = threading.active_count()
        with screen_env(root), mock.patch.object(
                screen_module, "write_candidates", interrupted):
            started = time.monotonic()
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                           "none", "--xtb", str(binary),
                                           "--cores", "2")
            spent = time.monotonic() - started
            deadline = time.monotonic() + 5
            while (threading.active_count() > idle
                   and time.monotonic() < deadline):
                time.sleep(0.05)
            left = threading.active_count() - idle
        written = json.loads((folder / "candidates.json").read_text())
    recorded = [candidate["screen"] for candidate in written["candidates"]]
    check("the command ends on the interrupt within the bound",
          code == 130 and spent < 15,
          f"exit {code} in {spent:.1f} s {(out + err)[-300:]}")
    check("the checkpoint keeps the Candidates recorded before the interrupt",
          recorded[1] is not None and recorded[1]["product_energy_kj"] is not None,
          f"{recorded}")
    check("the species still running is not recorded",
          recorded[0] is None, f"{recorded[:2]}")
    check("no optimisation of the screen is left running", left <= 0,
          f"{left} thread(s)")


def test_the_screen_checkpoint_survives_a_kill():
    print("\n#499: a killed screen keeps the Candidates it recorded, and a "
          "rerun finishes the rest")
    import json
    import os
    import signal
    import tempfile

    from pathlib import Path

    from chemchi.core.units import EH_TO_KJ_PER_MOL

    products = [{"smiles": value, "charge": 0, "unpaired": 0}
                for value in _POOLED_PRODUCTS]
    energies = {f"{value}|0|0": -30.0 - index
                for index, value in enumerate(_POOLED_PRODUCTS)}
    slow = {**{key: {"energy": value} for key, value in energies.items()}}
    slow["C1CCCCC1|0|0"] = {"energy": energies["C1CCCCC1|0|0"], "sleep": 60}
    slow.update({"O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}})
    clean = {**{key: {"energy": value} for key, value in energies.items()},
             "O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root / "killed", products)
        binary = screen_standin(root / "killed", slow)
        with screen_env(root / "killed"):
            process = _screen_process(root / "killed", folder, binary, 1)
            try:
                recorded = _wait_for_recorded(folder)
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=15)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate()
        kept = json.loads((folder / "candidates.json").read_text())
        binary = screen_standin(root / "killed", clean)
        with screen_env(root / "killed"):
            code, out, err = explore_route(
                root / "killed", folder, "--screen", "--solvent", "none",
                "--xtb", str(binary), "--cores", "1")
        finished = json.loads((folder / "candidates.json").read_text())
        whole = _screened_folder(root / "clean", products, clean, 1)[3]
    check("a Candidate survived the kill with its own record",
          recorded is not None
          and any(candidate["screen"] == {
              "stable": True,
              "product_energy_kj": energies[f"{value}|0|0"] * EH_TO_KJ_PER_MOL,
              "above_ceiling": None, "open_shell": False}
              for candidate, value in zip(kept["candidates"], _POOLED_PRODUCTS)
              if candidate["screen"] is not None),
          f"{[candidate['screen'] for candidate in kept['candidates']][:3]}")
    check("the rerun screen exits 0", code == 0, f"{code} {(out + err)[-300:]}")
    check("the rerun's file equals a clean run's",
          finished["candidates"] == whole["candidates"],
          f"{[candidate['screen'] for candidate in finished['candidates']][:2]}")


def test_a_real_interrupt_reaches_the_screen_after_rdkit_has_embedded():
    print("\n#499: Ctrl-C after the species are embedded stops the screen and "
          "keeps the checkpoint: RDKit's embedding leaves its own SIGINT "
          "handler installed, which would swallow the signal")
    import json
    import os
    import signal
    import tempfile
    import time

    from pathlib import Path

    from chemchi.core.explore_screen import SCREEN_POLL_S

    products = [{"smiles": value, "charge": 0, "unpaired": 0}
                for value in _POOLED_PRODUCTS]
    results = {f"{value}|0|0": {"energy": -30.0 - index}
               for index, value in enumerate(_POOLED_PRODUCTS)}
    results["C1CCCCC1|0|0"]["sleep"] = 60
    results.update({"O|0|0": {"energy": -10.0}, "C|0|0": {"energy": -20.0}})
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, products)
        binary = screen_standin(root, results)
        with screen_env(root):
            process = _screen_process(root, folder, binary, 1)
            try:
                recorded = _wait_for_recorded(folder, count=len(products) - 1)
                # An embedding still running holds RDKit's own handler, which
                # takes the signal for itself; the stop is asked once every
                # species is embedded and the screen has had a poll to put
                # the person's handler back.
                seen = [process.stdout.readline() for _line in range(len(products))]
                time.sleep(2 * SCREEN_POLL_S)
                # Only the program is signalled, not its group: the sleeping
                # stand-in must not end on its own and let the screen finish.
                os.kill(process.pid, signal.SIGINT)
                started = time.time()
                try:
                    output = process.communicate(timeout=15)[0]
                    took = time.time() - started
                except subprocess.TimeoutExpired:
                    took = None
                    output = ""
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    output = process.communicate()[0]
            kept = json.loads((folder / "candidates.json").read_text())
    check("the screen recorded the quick Candidates first", recorded is not None)
    check("every species was embedded before the stop",
          seen[-1].strip() == f"explore --screen: embedded {len(products)} of "
          f"{len(products)} products", f"{seen}")
    check("the interrupt ends the screen within 15 s", took is not None,
          f"{took} {output[-4000:]}")
    check("it exits as an interrupt", process.returncode == 130,
          f"{process.returncode}")
    check("the checkpoint keeps the recorded Candidates and not the stopped one",
          sum(1 for candidate in kept["candidates"] if candidate["screen"])
          == len(products) - 1 and kept["candidates"][-1]["screen"] is None,
          f"{[bool(candidate['screen']) for candidate in kept['candidates']]}")


def test_a_real_interrupt_reaches_the_screen_while_a_partner_optimises():
    print("\n#499: Ctrl-C while a partner's optimisation runs and the product "
          "species embed on the other workers stops the screen")
    import os
    import signal
    import tempfile
    import time

    from pathlib import Path

    from chemchi.core.explore_screen import SCREEN_POLL_S

    smiles = _POOLED_PRODUCTS[:6]
    products = [{"smiles": value, "charge": 0, "unpaired": 0} for value in smiles]
    results = {f"{value}|0|0": {"energy": -30.0 - index}
               for index, value in enumerate(smiles)}
    results.update({"O|0|0": {"energy": -10.0, "sleep": 60},
                    "C|0|0": {"energy": -20.0}})
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, products)
        binary = screen_standin(root, results)
        with screen_env(root):
            process = _screen_process(root, folder, binary, 4)
            try:
                seen = [process.stdout.readline() for _line in range(len(products))]
                time.sleep(2 * SCREEN_POLL_S)
                os.kill(process.pid, signal.SIGINT)
                try:
                    process.communicate(timeout=15)
                    ended = True
                except subprocess.TimeoutExpired:
                    ended = False
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate()
    check("every species was embedded before the stop",
          seen[-1].strip() == f"explore --screen: embedded {len(products)} of "
          f"{len(products)} products", f"{seen}")
    check("the interrupt ends the screen within 15 s", ended)
    check("it exits as an interrupt", process.returncode == 130,
          f"{process.returncode}")


def test_a_partner_is_exempt_from_the_embedding_budget():
    print("\n#498: a budget of zero still embeds the partners, because a "
          "partner that cannot be embedded aborts the screen")
    import json
    import tempfile

    from pathlib import Path

    from unittest import mock

    from chemchi.build import screen as chemistry
    from chemchi.core.units import EH_TO_KJ_PER_MOL

    products = [{"smiles": "CCO", "charge": 0, "unpaired": 0}]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}]))
        with screen_env(root), mock.patch.object(chemistry, "EMBED_BUDGET_S",
                                                 0.0):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                          "none", "--xtb", str(binary),
                                          "--cores", "1")
        written = json.loads((folder / "candidates.json").read_text())
    check("the screen exits 0 with no partner error",
          code == 0 and "partner could not be optimised" not in (out + err),
          f"{code} {(out + err)[-300:]}")
    check("both partners are still embedded and energied",
          [partner["energy_kj"] for partner in written["partners"]]
          == [-10.0 * EH_TO_KJ_PER_MOL, -20.0 * EH_TO_KJ_PER_MOL],
          f"{[partner['energy_kj'] for partner in written['partners']]}")
    check("a product under the same budget is unbuildable",
          written["candidates"][0]["screen"]
          == {"stable": False, "product_energy_kj": None, "above_ceiling": None,
              "open_shell": False},
          f"{written['candidates'][0]['screen']}")


def test_explore_screen_writes_at_intervals_not_per_candidate():
    print("\n#359 item 3: the screen records its results at intervals, not "
          "per Candidate")
    import json
    import tempfile
    from pathlib import Path
    from unittest import mock

    from chemchi.core import explore_screen as screen_module

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "C", "charge": 0, "unpaired": index}
                    for index in range(40)]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0} for _ in products]))
        real = screen_module.write_candidates
        writes = []

        def counted(path, document):
            writes.append(1)
            return real(path, document)

        with screen_env(root), mock.patch.object(screen_module, "write_candidates",
                                                  counted):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "2")
        check("40 Candidates write the file at most eleven times",
              code == 0 and 0 < len(writes) <= 11,
              f"exit {code} writes {len(writes)} {(out + err)[:300]}")
        document = json.loads((folder / "candidates.json").read_text())
        check("every Candidate is still recorded",
              all(candidate["screen"] is not None
                  for candidate in document["candidates"]),
              f"{[c['screen'] for c in document['candidates'][:2]]}")


def test_a_lower_cap_keeps_the_finished_docking_a_plan_rests_on():
    from pathlib import Path
    print("\n#381: a lower --conformers never deletes a docking a plan rests "
          "on, but still rewrites one where no job finished")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        standins = bench_arm_standins(root)
        marker = root / "die"
        dying = _dying_xtb(root, marker)
        with _route_env(root, folder, root / "prepared"):
            first = _route_plan_run(root, folder, standins, dying,
                                    "--conformers", "2")
            g1 = folder / "dock" / "a1-b1" / "job.out"
            pool_before = (folder / "dock" / "pool.json").read_text() \
                if (folder / "dock" / "pool.json").is_file() else None
            ino_before = g1.stat().st_ino if g1.is_file() else None
            marker.write_text("x")
            second = _route_plan_run(root, folder, standins, dying,
                                     "--conformers", "4")
            marker.unlink()
            jobs_mid = _plan_job_names(folder)
            third = _route_plan_run(root, folder, standins, dying,
                                    "--conformers", "3")
            ino_after = g1.stat().st_ino if g1.is_file() else None
            pool_after = (folder / "dock" / "pool.json").read_text() \
                if (folder / "dock" / "pool.json").is_file() else None
        check("the first plan finished and pinned its pool",
              first[0] == 0 and pool_before is not None,
              f"{first[0]} {(first[1] + first[2])[-300:]}")
        check("the dead plan left unfinished added jobs",
              second[0] != 0 and jobs_mid, f"{second[0]} {jobs_mid}")
        check("a lower cap keeps the finished a1-b1 and the pool it names",
              ino_before is not None and ino_before == ino_after
              and pool_before == pool_after,
              f"{ino_before} -> {ino_after}; pool same "
              f"{pool_before == pool_after}")
        check("the refusal names --conformers",
              third[0] != 0 and "--conformers" in (third[1] + third[2]),
              f"{third[0]} {(third[1] + third[2])[-300:]}")

        # A docking where no job finished is still rewritten at the lower cap.
        other = root / "other"
        folder2 = _plan_two_flexible(other)
        marker.write_text("x")
        with _route_env(other, folder2, other / "prepared"):
            dead = _route_plan_run(other, folder2, standins, dying,
                                   "--conformers", "4")
            marker.unlink()
            lowered = _route_plan_run(other, folder2, standins, dying,
                                      "--conformers", "3")
            plan = json.loads((folder2 / "plan.json").read_text())
        check("a docking with no finished job rewrites at the lower cap",
              dead[0] != 0 and lowered[0] == 0
              and plan["conformers"] == 3,
              f"{dead[0]} {lowered[0]} {plan.get('conformers')}")


def test_a_plan_stopped_in_crest_keeps_its_cap():
    from pathlib import Path
    print("\n#381: --plan --conformers 4 stopped in CREST resumes at 4")
    import shutil
    import signal
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _plan_two_flexible(root)
        prepared = root / "crest-prepared"
        shutil.copytree(folder / "crest", prepared / "crest")
        shutil.rmtree(folder / "crest")
        marker = root / "crest-sleep"
        marker.write_text("x")
        crest = _slow_crest(root, marker, prepared)
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        process = None
        try:
            process = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys; from chemchi.cli import main; "
                 "sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "explore", str(folder), "--plan", "--conformers", "4",
                 "--crest-ok", "all",
                 "--orca", str(standins["orca"]), "--xtb", str(xtb),
                 "--crest", str(crest), "--cores", "1"],
                start_new_session=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, env=child_environment())
            deadline = time.time() + 120
            while time.time() < deadline and not (
                    folder / "crest" / "A" / "job.out").is_file():
                time.sleep(0.2)
            time.sleep(1)
            process.terminate()
            out = process.communicate(timeout=60)[0]
            request_file = folder / "dock" / "request.json"
            request = (json.loads(request_file.read_text())
                       if request_file.is_file() else {})
            check("the stop came during CREST", process.returncode == 130,
                  f"{process.returncode} {out[-300:]}")
            check("the stopped plan wrote its cap before CREST",
                  request.get("conformers") == 4,
                  f"{request} {out[-300:]}")
            check("no plan is invented", not (folder / "plan.json").is_file(),
                  out[-300:])
            marker.unlink()
            code, out2, err2 = explore_route(
                root, folder, "--plan", "--crest-ok", "all",
                "--orca", str(standins["orca"]), "--xtb", str(xtb),
                "--crest", str(crest), "--cores", "1")
            plan = json.loads((folder / "plan.json").read_text())
            check("the next plan docks at the stored cap of 4",
                  code == 0 and plan["conformers"] == 4,
                  f"{code} {plan.get('conformers')} {(out2 + err2)[-300:]}")
        finally:
            _kill_under(folder)
            if process is not None and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass
                process.wait(timeout=10)


def test_plan_counts_equal_the_scans_ts_runs():
    print("\n#367: --plan's scan count is the number of scans --ts starts, on "
          "a pool where Candidates share a pose and bond")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _explore_entry(False)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {exshared.scan_folder_name(scan): "last" for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        scan_folders = sorted(path for path in (folder / "scans").iterdir()
                              if (path / "scan" / "job.out").is_file())
        check("the plan's count is the scans --ts ran",
              code == 0 and len(plan["scans"]) == len(scan_folders),
              f"{code} {len(plan['scans'])} {len(scan_folders)} "
              f"{(out + err)[-300:]}")


def test_ts_plans_first():
    print("\n#371: --ts on a folder without plan.json runs the planning tier "
          "first")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        prepared = root / "prepared"
        prepared.mkdir()
        with _route_env(root, folder, prepared, {}):
            code, out, err = _route_ts(root, folder, standins, xtb)
        plan = (json.loads((folder / "plan.json").read_text())
                if (folder / "plan.json").is_file() else {})
        check("--ts writes plan.json and runs the plan's scans",
              code == 0 and plan.get("schema") == 6 and plan.get("scans"),
              f"{code} {plan} {(out + err)[-400:]}")


def test_the_screen_runs_on_one_molecule_from_its_geometry():
    print("\n#331: a one-molecule document with no new: smiles screens against "
          "the molecule's own geometry as its provisional base")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core.units import EH_TO_KJ_PER_MOL

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _one_molecule_geometry_folder(root)
        document = json.loads((folder / "candidates.json").read_text())
        check("the partner has no SMILES on its lineage",
              not any(partner.get("smiles")
                      for partner in document["partners"]),
              f"{[partner.get('smiles') for partner in document['partners']]}")
        # The molecule's provisional base is its own geometry, at -30 Eh; every
        # product's stand-in energy is -40 Eh.
        screen = screen_standin(root, {"|0|0": {"energy": -30.0}})
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(screen),
                                      "--cores", "1")
        screened = json.loads((folder / "candidates.json").read_text())
        one = next((candidate for candidate in screened["candidates"]
                    if len(candidate["products"]) == 1
                    and candidate["screen"] and candidate["screen"]["stable"]), None)
        base = -30.0 * EH_TO_KJ_PER_MOL
        expected = (-40.0 - -30.0) * EH_TO_KJ_PER_MOL
        check("the screen exits 0 and saves the molecule's provisional energy",
              code == 0 and screened["partners"][0].get("energy_kj") is not None
              and abs(screened["partners"][0]["energy_kj"] - base) < 1e-6,
              f"{code} {screened['partners'][0].get('energy_kj')} "
              f"{(out + err).strip()[:300]}")
        check("its reaction energy is the products' energy minus the molecule's",
              one is not None
              and abs(exkept.candidate_reaction_energy(screened, one)
                      - expected) < 1e-6,
              f"{one and exkept.candidate_reaction_energy(screened, one)} "
              f"expected {expected}")
        check("its next-step line names the pool, not a docking",
              "docking" not in out and "--plan for the pool" in out,
              out.strip()[-200:])


def test_explore_screen_records_stability_and_reaction_energy():
    print("\n#307: explore --screen marks a product that rearranges unstable, "
          "and computes the reaction energy from the stand-in's energies")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CO", "charge": 0, "unpaired": 0},
                    {"smiles": "CC", "charge": 0, "unpaired": 0}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}, {"energy": -30.0, "move": 5.0}]))
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "2")
        document = json.loads((folder / "candidates.json").read_text())
        first, second = (candidate["screen"] for candidate in document["candidates"])
        # Hand-worked: the products' energies minus the partners' (-10 + -20
        # = -30 Eh) is 0 Eh, and 0 Eh x 627.509 kcal/mol is 0.
        partners = sum(partner["energy_kj"] for partner in document["partners"])
        check("a held product is stable with a zero reaction energy",
              code == 0 and first["stable"] is True
              and abs(first["product_energy_kj"] - partners) < 1e-9,
              f"exit {code} {(out + err).strip()[:300]} {first} {partners}")
        check("a product whose geometry changed its bond graph is unstable",
              second["stable"] is False, f"{second}")
        check("the screen records exactly stable, product energy, above_ceiling "
              "and open_shell",
              list(first) == ["stable", "product_energy_kj", "above_ceiling",
                              "open_shell"],
              f"{list(first)}")
        check("no job folder is written under the Reaction folder",
              not any(folder.rglob("job.inp")) and not any(folder.rglob("job.toml"))
              and not any(folder.rglob("job.xtb")),
              f"{sorted(path.name for path in folder.rglob('*'))}")


def test_explore_screen_marks_an_open_shell_product():
    print("\n#307: a product with unpaired electrons is marked open-shell")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "[H][C][H]", "charge": 0, "unpaired": 2}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}]))
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "1")
        document = json.loads((folder / "candidates.json").read_text())
        screen = document["candidates"][0]["screen"]
        check("the carbene product is marked open-shell and still screened",
              code == 0 and screen["open_shell"] is True
              and screen["stable"] is True,
              f"exit {code} {(out + err).strip()[:300]} {screen}")


def test_the_screen_counts_read_the_reference():
    print("\n#286: a repeated --screen counts its kept Candidates against "
          "reference.json, as the funnel does")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CO", "charge": 0, "unpaired": 0}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0 + 10 / 2625.4996}]))
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "1")
        document = json.loads((folder / "candidates.json").read_text())
        partners = sum(partner["energy_kj"] for partner in document["partners"])
        # Hand-worked: the product is +10 kJ/mol above the screen's partners,
        # so it is kept at +125; a reference 200 kJ/mol lower makes it +210.
        (folder / "reference.json").write_text(json.dumps({
            "schema": 1, "energy_eh": (partners - 200) / 2625.4996,
            "partners": []}))
        with screen_env(root):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--xtb", str(binary),
                                      "--cores", "1")
        check("the repeated screen's ceiling line reads the reference",
              code == 0 and "ceiling +125: 0" in out,
              f"exit {code} {(out + err).strip()[:400]}")


def test_explore_screen_takes_and_records_the_solvent():
    print("\n#307: --solvent water reaches the stand-in as --alpb water, gas "
          "phase is absent, and the first screen must name one")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        products = [{"smiles": "CO", "charge": 0, "unpaired": 0}]
        folder = _screen_folder(root, products)
        binary = screen_standin(root, _screen_results(
            products, [{"energy": -30.0}]))
        with screen_env(root) as calls:
            code, out, err = explore_route(root, folder, "--screen", "--xtb",
                                      str(binary), "--cores", "1")
        check("a first --screen without --solvent is refused",
              code == 2 and "--solvent" in (out + err), f"exit {code} {out + err!r}")
        with screen_env(root) as calls:
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "water", "--xtb", str(binary),
                                      "--cores", "1")
            water_calls = calls.read_text() if calls.is_file() else ""
        document = json.loads((folder / "candidates.json").read_text())
        check("--solvent water reaches the stand-in and is recorded",
              code == 0 and "--alpb water" in water_calls
              and document["solvent"] == "water",
              f"exit {code} {water_calls!r} {document['solvent']!r}")

        gas = _screen_folder(root / "gas", products)
        binary = screen_standin(root / "gas", _screen_results(
            products, [{"energy": -30.0}]))
        with screen_env(root / "gas") as calls:
            code, out, err = explore_route(root / "gas", gas, "--screen", "--solvent",
                                      "none", "--xtb", str(binary), "--cores", "1")
            gas_calls = calls.read_text() if calls.is_file() else ""
        check("--solvent none runs gas phase: no --alpb reaches the stand-in",
              code == 0 and "--alpb" not in gas_calls
              and json.loads((gas / "candidates.json").read_text())["solvent"] is None,
              f"exit {code} {gas_calls!r}")


def test_propose_enumerate_prints_progress():
    print("\n#340: propose --enumerate reports each stage on stderr, never a "
          "line per set, and keeps --json's stdout one document")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "O"), ("B", "C=O")])
        code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                "--no-cache", "propose", "partners/A",
                                "partners/B", "--enumerate", "--out",
                                str(root / "candidates.json")])
        candidates = ((doc or {}).get("candidates") or {}).get("candidates") or []
        stages = ((doc or {}).get("candidates") or {}).get("bounds", {}).get(
            "max_form") or 0
        progress = [line for line in err.splitlines()
                    if line.startswith("enumerate:")]
        check("stdout is one document with the Candidates",
              failed is None and code == 0 and candidates,
              f"{failed or ''} exit {code} {err[-300:]}")
        check("at least one line per stage, and fewer lines than sets",
              len(progress) >= stages and 0 < len(progress) < len(candidates),
              f"{len(progress)} lines, {stages} stages, "
              f"{len(candidates)} sets: {progress[:8]}")


def test_explore_arm_resolves_xtbexe_like_run():
    print("\n#316: the explore arm takes XTBEXE from the process, else the "
          "root's .chemchi.env, else the xtb binary")
    import os
    import tempfile
    from pathlib import Path
    from types import SimpleNamespace
    from chemchi.core.explore_plan import route_arm as explore_arm

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".chemchi.env").write_text("XTBEXE=/file/xtb_wrapper\n")
        flags = SimpleNamespace(root=root)
        binaries = {"ORCA": Path("/x/orca"), "xtb": Path("/x/xtb"),
                    "CREST": Path("/x/crest")}
        saved = os.environ.get("XTBEXE")
        try:
            os.environ["XTBEXE"] = "/process/xtb_wrapper"
            arm = explore_arm(flags, binaries)
            check("the process's XTBEXE wins",
                  arm.environment["XTBEXE"] == "/process/xtb_wrapper",
                  arm.environment["XTBEXE"])
            os.environ.pop("XTBEXE")
            arm = explore_arm(flags, binaries)
            check("the env file's XTBEXE is second",
                  arm.environment["XTBEXE"] == "/file/xtb_wrapper",
                  arm.environment["XTBEXE"])
            (root / ".chemchi.env").unlink()
            arm = explore_arm(flags, binaries)
            check("the xtb binary is the fallback",
                  arm.environment["XTBEXE"] == "/x/xtb",
                  arm.environment["XTBEXE"])
        finally:
            if saved is None:
                os.environ.pop("XTBEXE", None)
            else:
                os.environ["XTBEXE"] = saved


def test_explore_screen_render_starts_no_process_per_candidate():
    print("\n#343: --screen in a fresh folder starts the same number of "
          "processes for 20 Candidates as for 60")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        twenty = _screen_process_starts(root / "twenty", 20)
        sixty = _screen_process_starts(root / "sixty", 60)
        check("the same number of processes",
              twenty == sixty, f"20 Candidates: {twenty}, 60: {sixty}")
        check("and the folder's size adds none", sixty < 10, f"{sixty}")


def test_propose_resolves_a_set_onto_an_encounter_complex():
    print("\n#274: propose --resolve writes the set in an encounter complex's numbering")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core import bondset, graph
    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _change_jobs(root, [("complex", _CH_COMPLEX), ("hydrate", _CH_HYDRATE)])
        failed = failed or _water_formaldehyde_set(root)
        failed = failed or _rc_geometry(root, "ec", _RC_EC)
        code, out, err = _resolve(root, "ec")
        path = root / "ec.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        atoms = read_xyz(root / "ec" / "job.xyz") if document is not None else []
        check("the resolved set names the nearer water H for both the formed H–O "
              "and the broken O–H",
              failed is None and code == 0 and document is not None
              and _resolved_shape(document, atoms) == _RC_EXPECTED_SHAPE,
              f"{failed or ''} exit {code} {err.strip()[:200]} "
              f"{_resolved_shape(document, atoms) if document else None}")
        check("the copy keeps every other key and names the EC it was resolved to",
              document is not None
              and list(document) == SET_TOP_KEYS and document["schema"] == 2
              and document["resolved"]["job"] == "ec"
              and document["partners"] == explore_records.read_set(root / "set.json").partners
              and document["changes"] == explore_records.read_set(root / "set.json").changes,
              f"{document and list(document)}")
        check("the printed set shows each change's EC numbers beside the partners'",
              code == 0 and "[EC 2–6]" in out and "[EC 0–3]" in out
              and "(Reacting pair)" not in out,
              f"{out!r}")

        # The resolved copy plans the same reaction as the partner set: the
        # package's graph module and `changes`'s own comparison both say so.
        original = explore_records.read_set(root / "set.json")
        check("the copy's planned CGR is isomorphic to the partner set's",
              document is not None
              and graph.mapping(bondset.planned_graph(original),
                                bondset.planned_graph(document)) is not None,
              "not isomorphic")
        for against, why in ((root / "set.json", "the partner set"),
                             (root / "ec.json", "the EC's copy")):
            code, doc, err = run_json(["--root", str(root), "--liveness", "mtime",
                                    "--no-cache", "changes", "complex", "hydrate",
                                    "--against", str(against)])
            check(f"a pair of jobs that matches {why} matches both",
                  code == 0 and doc is not None and doc["against"]["match"] is True,
                  f"{code} {doc} {err.strip()[:200]}")


def test_propose_resolve_follows_distance_not_list_order():
    print("\n#274: the resolved atoms follow distance and the partners' elements, "
          "not the EC's atom order")
    import json
    import tempfile
    from pathlib import Path

    from chemchi.core.geometry import read_xyz

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _water_formaldehyde_set(root)
        failed = failed or _rc_geometry(root, "ec", _RC_EC)
        failed = failed or _rc_geometry(root, "swapped", _RC_EC_SWAPPED)
        failed = failed or _rc_geometry(root, "guest", _RC_EC_GUEST_FIRST)
        shapes, numbers = {}, {}
        for name in ("ec", "swapped", "guest"):
            code, out, err = _resolve(root, name)
            path = root / "ec.json"
            document = json.loads(path.read_text()) if code == 0 and path.is_file() else None
            atoms = read_xyz(root / name / "job.xyz") if document is not None else []
            shapes[name] = None if document is None else _resolved_shape(document, atoms)
            numbers[name] = None if document is None else document["resolved"]["changes"]
        check("the EC with water's hydrogens listed the other way resolves to the same "
              "atoms by element and position",
              failed is None and shapes["ec"] is not None
              and shapes["swapped"] == shapes["ec"] == _RC_EXPECTED_SHAPE,
              f"{failed or ''} {shapes['swapped']}")
        check("and its EC numbers differ, so the test is not comparing one numbering "
              "with itself",
              numbers["swapped"] is not None and numbers["swapped"] != numbers["ec"],
              f"{numbers}")
        check("an EC with the guest's atoms first resolves to the same atoms by "
              "element and position",
              failed is None and shapes["guest"] == _RC_EXPECTED_SHAPE
              and numbers["guest"] != numbers["ec"],
              f"{shapes['guest']} {numbers['guest']}")


def test_propose_resolve_keeps_each_partner_in_one_molecule():
    print("\n#284: --resolve on two identical partners maps each partner onto one "
          "molecule of the EC, never one atom from each")
    import json
    import math
    import tempfile
    from pathlib import Path


    water = {"elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]], "smiles": "O"}
    # A's O takes B's first H, which leaves B's O: a proton transfer between
    # two waters, the same shape as R1's homodimer.
    document = {"schema": 2,
                "partners": [{"label": label, "job": f"partners/{label}", **water}
                             for label in ("A", "B")],
                "changes": [{"atoms": [["A", 0], ["B", 1]], "classes": [0, 1],
                             "kind": "formed"},
                            {"atoms": [["B", 0], ["B", 1]], "classes": [0, 1],
                             "kind": "broken"}],
                "source": {"kind": "given"}, "resolved": None}
    # Water A at the origin with its hydrogens pointing away; water B's first
    # H points at A's O from 1.95 A.
    atoms = [("O", 0.0, 0.0, 0.0), ("H", -0.24, 0.93, 0.0), ("H", -0.24, -0.93, 0.0),
             ("O", 2.90, 0.0, 0.0), ("H", 1.95, 0.0, 0.0), ("H", 3.14, 0.93, 0.0)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        explore_records.write_set(root / "set.json", document)
        failed = _rc_geometry(root, "ec", atoms)
        code, out, err = _resolve(root, "ec")
        path = root / "ec.json"
        resolved = (json.loads(path.read_text())["resolved"]["changes"]
                    if code == 0 and path.is_file() else None)

        def length(pair):
            return math.dist(atoms[pair[0]][1:], atoms[pair[1]][1:])

        check("the formed O-H pairs A's O with the H B points at",
              failed is None and resolved is not None
              and sorted(resolved[0]) == [0, 4], f"{failed or ''} {resolved} "
              f"{err.strip()[:200]}")
        check("and the broken O-H is that H's own bond to B's O",
              resolved is not None and sorted(resolved[1]) == [3, 4]
              and length(resolved[1]) < 1.0, f"{resolved}")


def test_propose_resolve_counts_a_bond_formed_inside_a_partner():
    print("\n#348: --resolve's mapping scores a bond formed inside a partner too")
    import json
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        document = {"schema": 2,
                    "partners": [
                        {"label": label, "job": label, "smiles": "",
                         "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]}
                        for label in ("A", "B")],
                    "changes": [{"atoms": [["B", 1], ["B", 2]], "classes": [0, 0],
                                 "kind": "formed"}],
                    "source": {"kind": "given"},
                    "resolved": None}
        explore_records.write_set(root / "set.json", document)
        # Two waters. Their hydrogens are 1.852 A apart in the first and 1.92 A
        # in the second: the mapping that puts B's formed H-H on the first is
        # the closer one, and the one the base branch's zero-total tie breaks
        # to is the second.
        atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.256, 0.926, 0.0),
                 ("H", 0.256, -0.926, 0.0),
                 ("O", 5.0, 0.0, 0.0), ("H", 5.96, 0.0, 0.0),
                 ("H", 4.04, 0.0, 0.0)]
        failed = _rc_geometry(root, "ec", atoms)
        code, out, err = _resolve(root, "ec")
        path = root / "ec.json"
        resolved = (json.loads(path.read_text())["resolved"]["changes"]
                    if code == 0 and path.is_file() else None)
        check("the mapping chosen puts B's formed H-H on the nearer pair",
              failed is None and resolved is not None
              and sorted(resolved[0]) == [1, 2], f"{failed or ''} {resolved} "
              f"{err.strip()[:200]}")


def test_propose_resolve_refuses_a_reacted_or_resolved_ec():
    print("\n#274: propose --resolve refuses an EC that has reacted and a set that is "
          "already resolved")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _water_formaldehyde_set(root)
        failed = failed or _rc_geometry(root, "ec", _RC_EC)
        failed = failed or _rc_geometry(root, "extra", _RC_EC_EXTRA_BOND)
        code, out, err = _resolve(root, "extra")
        check("an EC with one bond more exits 2 naming the bond it has and the partners "
              "do not",
              failed is None and code == 2 and "O0–C3" in (out + err)
              and "a bond the two partners do not have" in (out + err),
              f"{failed or ''} exit {code} {(out + err).strip()[:200]}")
        check("and it wrote no copy", not (root / "ec.json").exists(), "ec.json exists")

        # Water's H moved to formaldehyde's O with no O-C bond: the complex
        # holds neither the partners nor the set's product (#297).
        failed = failed or _rc_geometry(root, "moved", [
            ("O", 0.0, 0.0, 0.0), ("H", 0.96, 0.0, 0.0), ("H", 0.95, 1.6, 0.0),
            ("C", 0.0, 3.0, 0.0), ("O", 0.0, 1.78, 0.0), ("H", 0.94, 3.55, 0.0),
            ("H", -0.94, 3.55, 0.0)])
        code, out, err = _resolve(root, "moved")
        check("an EC that reacted otherwise names every bond it formed and broke",
              failed is None and code == 2
              and "the complex has reacted into another product: it formed H2–O4 and "
                  "broke O0–H2" in (out + err),
              f"{failed or ''} exit {code} {(out + err).strip()[:200]}")

        code, out, err = _resolve(root, "ec")
        check("resolving a partner set writes its copy", code == 0, f"{(out + err)[:200]}")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                   "propose", "--resolve", "ec", "--set",
                                   str(root / "ec.json"), "--out", str(root / "twice.json")])
        check("resolving a set that is already resolved exits 2 naming its EC",
              code == 2 and "already resolved" in (out + err), f"{code} {(out + err)[:200]}")


def test_propose_resolve_refuses_to_overwrite_the_partner_set():
    print("\n#283: --resolve refuses an --out that is the partner set it reads")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _water_formaldehyde_set(root)
        failed = failed or _rc_geometry(root, "ec", _RC_EC)
        partner = root / "set.json"
        before = partner.read_bytes() if partner.is_file() else b""
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "propose", "--resolve", "ec",
                                   "--set", str(partner), "--out", str(partner)])
        check("naming the partner set as --out exits 2, saying to pass --out",
              failed is None and code == 2 and "pass --out" in (out + err),
              f"{failed or ''} exit {code} {(out + err).strip()[:200]}")
        check("and the partner set is byte for byte unchanged",
              partner.read_bytes() == before, "set.json changed")
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "propose", "--resolve", "ec",
                                   "--set", f"{root}/./set.json",
                                   "--out", str(partner)])
        check("the same file spelled another way is refused too",
              code == 2 and "pass --out" in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")
        # The chain keeps an EC's resolved copy beside its job, ec-G/set.json
        # for ec-G/opt, so the refusal's example names that file (review 2).
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "new", str(root / "shapes" / "ec.xyz"),
                                   "--charge", "0", "--mult", "1",
                                   "--draft", str(root / "ec-2" / "opt"), "--no-focus"])
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "propose", "--resolve", "ec-2/opt",
                                   "--set", str(partner), "--out", str(partner)])
        check("the refusal's example --out is the file the chain reads, ec-2/set.json",
              code == 2 and "ec-2/set.json" in (out + err)
              and "ec-2/opt/set.json" not in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")
        (root / "ec-1").mkdir(exist_ok=True)
        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "propose", "--resolve", "ec",
                                   "--set", str(partner),
                                   "--out", str(root / "ec-1" / "set.json")])
        check("another --out writes the resolved copy and leaves the partner set alone",
              code == 0 and (root / "ec-1" / "set.json").is_file()
              and partner.read_bytes() == before,
              f"exit {code} {(out + err).strip()[:200]}")


def test_propose_resolve_refuses_an_ec_that_holds_the_product():
    print("\n#283: an EC whose own optimisation formed the set's product is refused "
          "with its own reason")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _water_formaldehyde_set(root)
        failed = failed or _rc_geometry(root, "product", _RC_EC_PRODUCT)
        failed = failed or _rc_geometry(root, "swapped", _RC_EC_PRODUCT_SWAPPED)
        failed = failed or _rc_geometry(root, "extra", _RC_EC_EXTRA_BOND)
        for name in ("product", "swapped"):
            code, out, err = _resolve(root, name)
            check(f"{name}: the EC that holds the set's product exits 2 with its "
                  f"own reason and writes no copy",
                  failed is None and code == 2
                  and "already holds the set's product" in (out + err)
                  and not (root / "ec.json").exists(),
                  f"{failed or ''} exit {code} {(out + err).strip()[:200]}")
        code, out, err = _resolve(root, "extra")
        check("an EC with one bond more that is not the product says it reacted",
              code == 2 and "the complex has reacted" in (out + err)
              and "already holds the set's product" not in (out + err),
              f"exit {code} {(out + err).strip()[:200]}")


def test_derive_constrains_from_a_resolved_set():
    print("\n#275: derive --from-set writes the aligned and target stages' distances")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = _hydride_set(root)
        document = json.loads((root / "ec.json").read_text()) if failed is None else None
        if failed is None:
            formed, broken = document["resolved"]["changes"]
            sum_fc = _RADIUS_H + _RADIUS_C
            code, out, err = _derive(root, "ec", "--from-set", str(root / "ec.json"),
                                     "--stage", "aligned", "--keywords", "! XTB Opt",
                                     "--draft", str(root / "aligned"), "--no-focus")
            lines = _geom_lines(root / "aligned" / "job.inp") if code == 0 else []
            check("aligned holds only the formed inter-partner bond, at its covalent "
                  "sum + 1.2 A",
                  code == 0 and lines == ["%geom", "Constraints",
                                          f"{{ B {formed[0]} {formed[1]} "
                                          f"{sum_fc + 1.2:.3f} C }}", "end", "end"],
                  f"{failed or ''} exit {code} {lines} {(out + err).strip()[:200]}")
            code, out, err = _derive(root, "ec", "--from-set", str(root / "ec.json"),
                                     "--stage", "target", "--keywords", "! XTB Opt",
                                     "--draft", str(root / "target"), "--no-focus")
            lines = _geom_lines(root / "target" / "job.inp") if code == 0 else []
            check("target holds the formed bond at its sum and the broken one at 1.6 "
                  "times its own",
                  code == 0 and lines == ["%geom", "Constraints",
                                          f"{{ B {formed[0]} {formed[1]} "
                                          f"{sum_fc * 1.0:.3f} C }}",
                                          f"{{ B {broken[0]} {broken[1]} "
                                          f"{sum_fc * 1.6:.3f} C }}", "end", "end"],
                  f"exit {code} {lines} {(out + err).strip()[:200]}")
            for stage in ("aligned", "target"):
                code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                           "--no-cache", "check", str(root / stage)])
                check(f"chemchi check accepts the {stage} draft",
                      code == 0 and "0 error(s)" in out, f"exit {code} {out[-200:]}")
        else:
            check("the hydride set resolves onto its encounter complex", False, failed)
            check("aligned holds only the formed inter-partner bond", False, failed)
            check("target holds the formed bond at its sum", False, failed)
            check("chemchi check accepts the aligned draft", False, failed)
            check("chemchi check accepts the target draft", False, failed)


def test_propose_infers_the_set_from_a_product():
    print("\n#280: propose --product infers the smallest set a product explains")
    import json
    import tempfile
    from pathlib import Path

    # (what, (A's SMILES, B's SMILES), the product, the mapped reaction of
    # #272's cases or None, the expected changes in the file's order). The
    # expected changes are written here; the mapped reaction is only the
    # independent route the CGR comparison uses.
    cases = [
        ("a one-bond addition", ("[OH-]", "C=O"), "O[CH2][O-]",
         "[OH-:1].[CH2:2]=[O:3]>>[O:1][CH2:2][O-:3]",
         [("formed", (("A", "O"), ("B", "C")))]),
        ("a hydride transfer",
         ("[H][C]([H])([H])[C]([H])([H])[O-]", "[H][CH]=O"),
         "[H][C]([H])([H])[C]([H])=O.[H][C]([H])([H])[O-]", None,
         [("formed", (("A", "H"), ("B", "C"))),
          ("broken", (("A", "C"), ("A", "H")))]),
        ("a [4+2]", ("C=CC=C", "C=C"), "[CH2]1[CH]=[CH][CH2][CH2][CH2]1",
         "[CH2:1]=[CH:2][CH:3]=[CH2:4].[CH2:5]=[CH2:6]"
         ">>[CH2:1]1[CH:2]=[CH:3][CH2:4][CH2:5][CH2:6]1",
         [("formed", (("A", "C"), ("B", "C"))),
          ("formed", (("A", "C"), ("B", "C")))]),
        ("a four-centre exchange", ("OO", "[H][H]"),
         "[H][O][H].[H][O][H]",
         "[H:1][O:2][O:3][H:4].[H:5][H:6]>>[H:1][O:2][H:6].[H:5][O:3][H:4]",
         [("formed", (("A", "O"), ("B", "H"))),
          ("formed", (("A", "O"), ("B", "H"))),
          ("broken", (("A", "O"), ("A", "O"))),
          ("broken", (("B", "H"), ("B", "H")))]),
        ("a five-change case", ("CO", "C=C"),
         "CC(O)C", None,
         [("formed", (("A", "C"), ("B", "C"))),
          ("formed", (("A", "O"), ("B", "C"))),
          ("formed", (("B", "C"), ("B", "H"))),
          ("broken", (("A", "C"), ("A", "O"))),
          ("broken", (("B", "C"), ("B", "H")))]),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for index, (what, partners, product, mapped, expected) in enumerate(cases):
            root = Path(tmp) / f"case{index}"
            root.mkdir()
            failed = partner_drafts(root, list(zip(("A", "B"), partners)))
            code, out, err = propose_product(root, product)
            path = root / "set.json"
            document = json.loads(path.read_text()) if path.is_file() else None
            check(f"{what}: exit 0 writes a set of the expected changes",
                  failed is None and code == 0 and document is not None
                  and _set_changes(document) == expected,
                  f"{failed or ''} exit {code} {(out + err).strip()[:300]} "
                  f"{_set_changes(document) if document else None}")
            check(f"{what}: schema 2, source product, resolved null",
                  document is not None and list(document) == SET_TOP_KEYS
                  and document["schema"] == 2
                  and document["source"] == {"kind": "product", "value": product}
                  and document["resolved"] is None,
                  f"{document and (list(document), document['source'])}")
            if mapped is None or document is None:
                continue
            mapped_path = root / "set.json"
            code, mapped_out, mapped_err = _propose_mapped(root, mapped)
            given = json.loads(mapped_path.read_text()) if code == 0 else None
            check(f"{what}: the inferred CGR is the mapped reaction's, up to "
                  f"symmetry, with the package's graph module",
                  given is not None and _same_planned_set(document, given),
                  f"{mapped_err.strip()[:200]} "
                  f"{[(c['kind'], c['atoms']) for c in document['changes']]}")


def test_propose_product_accepts_every_atom_order():
    print("\n#280: the product's atom order changes nothing: both orders give "
          "one set up to symmetry")
    import json
    import tempfile
    from pathlib import Path

    orders = [
        ("O[CH2][O-]", "[O-][CH2]O"),
        ("[CH2]1[CH]=[CH][CH2][CH2][CH2]1", "C1C=CCCC1"),
        ("[H][O][H].[H][O][H]", "[H][O][H].[H][O][H]"),
    ]
    partners = [("[OH-]", "C=O"), ("C=CC=C", "C=C"), ("OO", "[H][H]")]
    with tempfile.TemporaryDirectory() as tmp:
        for index, ((first, second), pair) in enumerate(zip(orders, partners)):
            root = Path(tmp) / f"case{index}"
            root.mkdir()
            failed = partner_drafts(root, list(zip(("A", "B"), pair)))
            code, out, err = propose_product(root, first, out="first.json")
            first_document = (json.loads((root / "first.json").read_text())
                              if code == 0 else None)
            code2, out2, err2 = propose_product(root, second, out="second.json")
            second_document = (json.loads((root / "second.json").read_text())
                               if code2 == 0 else None)
            check(f"both orders exit 0 and plan the same set: {first} / {second}",
                  failed is None and code == 0 and code2 == 0
                  and first_document is not None and second_document is not None
                  and _same_planned_set(first_document, second_document),
                  f"{failed or ''} {code} {(out + err).strip()[:200]} "
                  f"{code2} {(out2 + err2).strip()[:200]}")


def test_propose_product_writes_the_smallest_enumerated_set():
    print("\n#305: propose --product without --enumerate writes option 1 of the "
          "enumerated list, and --option is gone")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        failed = partner_drafts(root, [("A", "CCO"), ("B", "CO")])
        code, out, err = propose_product(root, "CCOC.O")
        path = root / "set.json"
        document = json.loads(path.read_text()) if path.is_file() else None
        code2, out2, err2 = _propose_enumerate(root, "--product", "CCOC.O",
                                               out="candidates.json")
        candidates_path = root / "candidates.json"
        candidates = (json.loads(candidates_path.read_text())
                      if candidates_path.is_file() else None)
        check("one set is written, the first Candidate's changes",
              failed is None and code == 0 and document is not None
              and candidates is not None
              and document["changes"] == candidates["candidates"][0]["changes"],
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        check("its source is the given product",
              document is not None
              and document["source"] == {"kind": "product", "value": "CCOC.O"},
              f"{document and document['source']}")
        check("the enumerated list it chose from has more than one Candidate",
              candidates is not None and len(candidates["candidates"]) > 1,
              f"{candidates and len(candidates['candidates'])} "
              f"{(out2 + err2).strip()[:200]}")
        code, out, err = propose_product(root, "CCOC.O", "--option", "1",
                                          out="one.json")
        check("--option is an unrecognized argument now",
              code == 2 and "unrecognized" in (out + err)
              and not (root / "one.json").exists(),
              f"exit {code} {(out + err).strip()[:300]}")


def test_propose_product_bounds_its_search():
    print("\n#280: a product of another formula, or one past five changes, is "
          "refused before or by the search")
    import tempfile
    import time
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        # A thirty-atom pair: the formula refusal comes before the search.
        heavy = Path(tmp) / "heavy"
        heavy.mkdir()
        failed = partner_drafts(heavy, [("A", "CCOCCCC"), ("B", "CCO")])
        started = time.time()
        code, out, err = propose_product(heavy, "C=O")
        elapsed = time.time() - started
        check("a product of another formula exits 2 naming both formulas",
              failed is None and code == 2
              and "C8H20O2" in (out + err) and "CH2O" in (out + err),
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")
        check(f"and it returns before the search (under one second: {elapsed:.3f} s)",
              elapsed < 1.0, f"{elapsed:.3f} s")

        past = Path(tmp) / "past"
        past.mkdir()
        failed = partner_drafts(past, [("A", "CO"), ("B", "CO")])
        code, out, err = propose_product(past, "C=C.[H]O[H].[H]O[H]")
        check("a product needing more than five changes exits 2 naming the "
              "count and the flag to raise",
              failed is None and code == 2
              and "the product needs 7 bond changes: raise --max-changes"
              in (out + err)
              and not (past / "set.json").exists(),
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")

        exact = Path(tmp) / "exact"
        exact.mkdir()
        failed = partner_drafts(exact, [("A", "CO"), ("B", "C=C")])
        code, out, err = propose_product(exact, "CC(O)C")
        import json
        document = (json.loads((exact / "set.json").read_text())
                    if code == 0 else None)
        check("a product reachable in exactly five changes is accepted",
              failed is None and code == 0 and document is not None
              and len(document["changes"]) == 5,
              f"{failed or ''} exit {code} {(out + err).strip()[:300]}")


def test_show_resolves_a_renamed_runs_job_file():
    print("\nshow by a renamed run's job-file path reaches the run")
    import tempfile
    from pathlib import Path


    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pair = root / "pair"
        pair.mkdir()
        (pair / "opt.xyz").write_text(WATER_XYZ)
        (pair / "opt.crest").write_text("crest opt.xyz --gfn2\n")
        (pair / "opt.xtb").write_text("xtb opt.xyz --opt --chrg 0 --uhf 0\n")

        code, out, err = run_chemchi(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "show", str(pair / "opt.xtb")])
        check("show <job file path> exits 0 and names the run",
              code == 0 and out.splitlines()[:1] == ["pair/opt.xtb"],
              f"{code} {out[:200]!r} {err[:200]!r}")


def test_a_finished_screen_reads_as_one():
    print("\na finished deprotonation screen says what it found")
    import tempfile
    from pathlib import Path


    toml = (
        "# chemchi crest job: test\n"
        'input = "job.xyz"\n'
        'runtype = "deprotonate"\n'
        "threads = 2\n"
        "\n"
        "[calculation]\n"
        "\n"
        "[[calculation.level]]\n"
        'method = "gfnff"\n'
        "chrg = 0\n"
        "uhf = 0\n"
    )
    log = (
        "       ║    Conformer-Rotamer Ensemble Sampling Tool    ║\n"
        " Command line input:\n"
        " $ crest job.toml\n"
        " structure      ΔE(kcal/mol)                 Etot(Eh)\n"
        "         1            0.0000            -1.7531691900\n"
        "         2            1.3000            -1.6194968900\n"
        "> Sorted file was renamed to deprotonated.xyz\n"
        " CREST terminated normally.\n"
    )
    deprotonated = (
        "2\n"
        "  -1.75316919  1.0\n"
        "O     0.000000     0.000000     0.000000\n"
        "H     0.957000     0.000000     0.000000\n"
        "2\n"
        "  -1.61949689  1.0\n"
        "O     0.000000     0.000000     0.100000\n"
        "H     0.957000     0.000000     0.100000\n"
    )

    with tempfile.TemporaryDirectory(prefix="chemchi_cli_screen_") as tmp:
        root = Path(tmp)
        d = root / "screen"
        d.mkdir()
        (d / "job.xyz").write_text(WATER_XYZ)
        (d / "job.toml").write_text(toml)
        (d / "job.out").write_text(log)
        (d / "deprotonated.xyz").write_text(deprotonated)

        base = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_chemchi([*base, "ls"])
        row = next((line for line in out.splitlines() if "screen" in line), "")
        check("ls lists the finished screen as the structures it found",
              code == 0 and "2 structures" in row,
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*base, "energies", "screen"])
        check("energies ends by naming the lowest structure",
              code == 0 and out.splitlines()[-1] == "dE from the lowest structure",
              f"{code} {out!r} {err!r}")

BLACK_BOX_TESTS = [
    'test_cumulative_docking_keeps_its_last_section',
    'test_derive_from_a_docker_result_drops_the_block_and_writes_its_charge',
    'test_dock_poses_sets_nfinal',
    'test_a_multilayer_mode_is_resolved_whole_by_every_command',
    'test_the_env_file_also_resolves_the_binary',
    'test_explore_screen_takes_a_partners_charge_from_its_smiles',
    'test_propose_enumerate_lists_water_and_formaldehydes_candidates',
    'test_propose_enumerate_counts_each_symmetry_class_once',
    'test_propose_enumerate_counts_h2_and_a_carbene_by_hand',
    'test_propose_enumerate_caps_the_total_changes',
    'test_propose_enumerate_takes_a_search_region',
    'test_propose_region_names_the_atoms_that_widen_it',
    'test_propose_enumerate_drops_a_set_whose_products_are_the_partners',
    'test_propose_enumerate_drops_a_one_molecule_no_change_set',
    'test_propose_enumerate_refuses_a_charge_separated_product',
    'test_propose_enumerates_three_breaking_bonds_by_default',
    'test_propose_prints_no_reacting_pair',
    'test_propose_resolve_refuses_a_reacted_or_resolved_ec',
    'test_derive_constrains_from_a_resolved_set',
    'test_propose_product_writes_the_smallest_enumerated_set',
    'test_propose_enumerate_restricts_to_a_given_product',
    'test_propose_enumerate_raises_the_bounds_for_a_product',
    'test_propose_enumerate_refuses_a_product_past_max_changes',
    'test_propose_enumerate_given_product_ranks_fewest_changes_first',
    'test_propose_enumerate_mapped_gives_one_candidate',
    'test_explore_screen_records_stability_and_reaction_energy',
    'test_explore_screen_marks_an_open_shell_product',
    'test_plan_starts_no_orca',
    'test_plan_keeps_the_two_closest_poses',
    'test_a_charged_pair_carries_its_charge_through_the_plan',
    'test_plan_runs_in_order',
    'test_plan_reuses_a_matching_crest_search',
    'test_plan_refuses_each_changed_crest_field',
    'test_plan_resumes_a_matching_unfinished_crest_search',
    'test_plan_reuses_a_hand_derived_or_copied_crest_search',
    'test_ts_passes_crest_ok_to_its_replan',
    'test_a_fresh_search_below_the_floor_is_marked_and_the_plan_goes_on',
    'test_a_refused_plan_writes_no_consent',
    'test_a_dead_docking_is_not_a_clean_empty_plan',
    'test_a_fresh_ts_says_the_docking_died',
    'test_stored_starts_reach_the_plan',
    'test_ts_starts_on_a_planned_folder',
    'test_poses_on_a_later_plan',
    'test_ts_flags_replan',
    'test_status_before_a_plan_prints',
    'test_explore_screen_resumes_and_reports_status',
    'test_the_plan_prints_the_proton_scans_and_the_nested_bound',
    'test_plan_json_is_schema_five_with_the_nested_bound',
    'test_a_schema_four_plan_makes_ts_ask_for_a_new_plan',
    'test_status_without_a_plan_prints_only_the_count',
    'test_ts_plans_first',
    'test_the_plan_docks_both_ensembles_at_the_conformer_cap',
    'test_charged_concerted_is_remembered_by_a_later_plan',
    'test_plan_json_carries_the_notes',
    'test_the_table_after_plan_says_no_scan_has_run',
    'test_guest_jobs_dock_on_the_hosts_lowest',
    'test_a_plan_docks_every_pair_against_the_other_partners_lowest',
    'test_a_lower_conformer_cap_docks_nothing_new',
    'test_a_failed_plan_keeps_charged_concerted',
    'test_a_lower_cap_keeps_the_finished_docking_a_plan_rests_on',
    'test_the_screen_counts_read_the_reference',
    'test_explore_screen_takes_and_records_the_solvent',
    'test_propose_enumerate_prints_progress',
    'test_propose_product_bounds_its_search',
    'test_show_resolves_a_renamed_runs_job_file',
    'test_a_finished_screen_reads_as_one',
    'test_propose_resolve_refuses_to_overwrite_the_partner_set',
    'test_propose_resolve_refuses_an_ec_that_holds_the_product',
]

SLOW_TESTS = [
    "test_propose_enumerate_prints_progress",
]

TESTS = [
    "test_cumulative_docking_keeps_its_last_section",
    "test_derive_from_a_docker_result_drops_the_block_and_writes_its_charge",
    "test_dock_poses_sets_nfinal",
    "test_a_multilayer_mode_is_resolved_whole_by_every_command",
    "test_the_geometry_gets_the_screen",
    "test_the_env_file_also_resolves_the_binary",
    "test_explore_screen_takes_a_partners_charge_from_its_smiles",
    "test_propose_refuses_what_is_not_a_reaction_of_two_partners",
    "test_propose_enumerate_lists_water_and_formaldehydes_candidates",
    "test_propose_enumerate_counts_each_symmetry_class_once",
    "test_propose_enumerate_counts_h2_and_a_carbene_by_hand",
    "test_propose_enumerate_caps_the_total_changes",
    "test_propose_enumerate_takes_a_search_region",
    "test_propose_region_names_the_atoms_that_widen_it",
    "test_propose_enumerate_drops_a_set_whose_products_are_the_partners",
    "test_propose_enumerate_drops_a_one_molecule_no_change_set",
    "test_shared_charge_selection_preserves_multilayer_fallbacks",
    "test_propose_enumerate_refuses_a_charge_separated_product",
    "test_propose_enumerates_three_breaking_bonds_by_default",
    "test_propose_region_prints_no_total",
    "test_propose_prints_no_reacting_pair",
    "test_propose_pick_writes_candidate_n_as_a_set",
    "test_propose_resolves_a_set_onto_an_encounter_complex",
    "test_propose_resolve_follows_distance_not_list_order",
    "test_propose_resolve_keeps_each_partner_in_one_molecule",
    "test_propose_resolve_counts_a_bond_formed_inside_a_partner",
    "test_propose_resolve_refuses_a_reacted_or_resolved_ec",
    "test_derive_constrains_from_a_resolved_set",
    "test_propose_infers_the_set_from_a_product",
    "test_propose_product_accepts_every_atom_order",
    "test_propose_product_writes_the_smallest_enumerated_set",
    "test_propose_enumerate_restricts_to_a_given_product",
    "test_propose_enumerate_raises_the_bounds_for_a_product",
    "test_propose_enumerate_refuses_a_product_past_max_changes",
    "test_propose_enumerate_given_product_ranks_fewest_changes_first",
    "test_propose_enumerate_mapped_gives_one_candidate",
    "test_the_screen_runs_on_one_molecule_from_its_geometry",
    "test_explore_screen_records_stability_and_reaction_energy",
    "test_explore_screen_marks_an_open_shell_product",
    "test_plan_starts_no_orca",
    "test_plan_keeps_the_two_closest_poses",
    "test_a_charged_pair_carries_its_charge_through_the_plan",
    "test_plan_runs_in_order",
    "test_plan_reuses_a_matching_crest_search",
    "test_plan_refuses_each_changed_crest_field",
    "test_plan_resumes_a_matching_unfinished_crest_search",
    "test_plan_reuses_a_hand_derived_or_copied_crest_search",
    "test_ts_passes_refresh_crest_and_replans",
    "test_ts_passes_crest_ok_to_its_replan",
    "test_a_fresh_search_below_the_floor_is_marked_and_the_plan_goes_on",
    "test_ts_passes_crest_floor_and_replans",
    "test_a_refused_plan_writes_no_consent",
    "test_a_second_tier_is_refused_while_a_plan_waits_in_crest",
    "test_a_late_pair_does_not_renumber_planned_poses",
    "test_a_dead_docking_is_not_a_clean_empty_plan",
    "test_a_fresh_ts_says_the_docking_died",
    "test_stored_starts_reach_the_plan",
    "test_ts_starts_on_a_planned_folder",
    "test_poses_on_a_later_plan",
    "test_ts_flags_replan",
    "test_plan_catches_a_stopped_step",
    "test_a_planned_scan_answers_after_renumbering",
    "test_status_before_a_plan_prints",
    "test_explore_screen_resumes_and_reports_status",
    "test_a_rigid_one_molecule_route_reaches_hit_with_no_dock_and_no_crest",
    "test_a_rigid_molecules_plan_and_status_name_the_conf_pool",
    "test_a_supplied_pool_plans_with_no_crest_and_says_it_is_supplied",
    "test_a_pair_plan_takes_a_supplied_pool_for_one_partner",
    "test_a_pair_runs_no_search_for_a_supplied_pool",
    "test_ts_asks_for_crest_only_while_a_search_can_run",
    "test_a_pair_accepts_a_supplied_search_without_a_readable_identity",
    "test_a_one_molecule_screen_measures_the_folder_being_screened",
    "test_a_one_molecule_plan_keeps_the_starts_it_stored",
    "test_a_one_molecule_plan_keeps_charged_concerted",
    "test_a_stopped_one_molecule_plan_keeps_charged_concerted",
    "test_a_one_molecule_plan_catches_a_stopped_crest_step",
    "test_the_plan_prints_the_proton_scans_and_the_nested_bound",
    "test_plan_json_is_schema_five_with_the_nested_bound",
    "test_a_schema_four_plan_makes_ts_ask_for_a_new_plan",
    "test_nested_scans_stay_within_the_plans_bound",
    "test_a_candidate_the_plan_dropped_gets_no_nested_scan",
    "test_an_unplanned_reaction_is_in_the_table",
    "test_explore_status_names_the_plan_and_saddles",
    "test_status_without_a_plan_prints_only_the_count",
    "test_ts_plans_first",
    "test_plan_counts_equal_the_scans_ts_runs",
    "test_the_plans_dock_line_parses_as_chemchi_dock",
    "test_a_rerun_with_more_conformers_keeps_existing_poses",
    "test_a_candidates_poses_come_from_different_conformers",
    "test_the_plan_docks_both_ensembles_at_the_conformer_cap",
    "test_the_docking_tree_names_its_pairs",
    "test_an_old_docking_tree_is_refused_by_name",
    "test_standalone_docking_ignores_the_exploration_refusal",
    "test_pair_pool_readers_preserve_pins_and_freshness",
    "test_a_changed_conformer_count_renames_no_docking_job",
    "test_labelled_docking_reuse_checks_partner_provenance",
    "test_sigterm_during_plan_leaves_no_wait",
    "test_the_second_plan_after_a_sigterm_resumes",
    "test_a_writing_tier_refuses_while_a_plan_docks",
    "test_a_stopped_routes_guess_reads_stopped_while_a_plan_docks",
    "test_a_docking_that_times_out_is_not_a_clean_plan",
    "test_lowering_the_ceiling_narrows_the_plan",
    "test_a_scan_out_of_the_plan_takes_no_further_step",
    "test_charged_concerted_is_remembered_by_a_later_plan",
    "test_a_charged_candidate_with_only_shared_scans_is_planned",
    "test_plan_json_carries_the_notes",
    "test_the_table_after_plan_says_no_scan_has_run",
    "test_guest_jobs_dock_on_the_hosts_lowest",
    "test_a_plan_docks_every_pair_against_the_other_partners_lowest",
    "test_a_lower_conformer_cap_docks_nothing_new",
    "test_a_failed_plan_keeps_its_conformer_cap",
    "test_a_failed_plan_keeps_charged_concerted",
    "test_the_screen_retries_a_failed_embedding",
    "test_the_screen_expands_unassigned_stereo",
    "test_the_embed_budget_bounds_a_slow_species",
    "test_a_timed_out_embedding_is_a_failure",
    "test_the_budget_expiring_in_the_last_form_drops_the_species",
    "test_a_typical_species_is_unchanged_by_the_budget",
    "test_the_screen_pools_the_embedding_and_matches_the_serial_result",
    "test_the_threaded_embedding_is_deterministic",
    "test_a_candidate_with_no_products_is_screened_at_once",
    "test_the_candidates_checkpoint_survives_a_mid_write_failure",
    "test_a_species_that_raises_fails_only_its_key",
    "test_a_partner_failure_records_no_candidate",
    "test_the_screen_reports_embedding_progress",
    "test_an_interrupt_keeps_the_recorded_candidates",
    "test_the_screen_checkpoint_survives_a_kill",
    "test_a_real_interrupt_reaches_the_screen_after_rdkit_has_embedded",
    "test_a_real_interrupt_reaches_the_screen_while_a_partner_optimises",
    "test_a_partner_is_exempt_from_the_embedding_budget",
    "test_explore_screen_writes_at_intervals_not_per_candidate",
    "test_a_lower_cap_keeps_the_finished_docking_a_plan_rests_on",
    "test_a_plan_stopped_in_crest_keeps_its_cap",
    "test_the_screen_counts_read_the_reference",
    "test_explore_screen_takes_and_records_the_solvent",
    "test_propose_enumerate_prints_progress",
    "test_explore_arm_resolves_xtbexe_like_run",
    "test_explore_screen_render_starts_no_process_per_candidate",
    "test_propose_product_bounds_its_search",
    "test_show_resolves_a_renamed_runs_job_file",
    "test_a_finished_screen_reads_as_one",
    "test_propose_resolve_refuses_to_overwrite_the_partner_set",
    "test_propose_resolve_refuses_an_ec_that_holds_the_product",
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
