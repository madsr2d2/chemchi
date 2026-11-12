"""The scans an explore plan consents to: one-bond, concerted,
proton-transfer and nested scans, their inputs and their waiting rows."""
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
    BENCH_IRC_OUT,
    BENCH_TS_MODE,
    _ERROR_OUT,
    _OPT_FREQ,
    _Tree,
    _age_tree,
    _explore_entry,
    _explore_folder,
    _finish_a_scan,
    _finish_scan,
    _first_pass_irc_ends,
    _has_a_log,
    _heavy_pair_atoms,
    _kill_under,
    _one_candidate,
    _plan_folder,
    _procs_under,
    _proton_entry,
    _route_env,
    _route_folder,
    _route_plan,
    _route_plan_run,
    _route_prepare,
    _route_saddle,
    _route_table_folder,
    _route_ts,
    _same_heavy_bonds_entry,
    _scan,
    _settle,
    _stamp,
    _status_cost_folder,
    _two_heavy_entry,
    _until,
    _water_job,
    _write_heavy_profile,
    bench_arm_entry,
    bench_arm_standins,
    bench_frame,
    bench_pair_at,
    bench_pair_atoms,
    bench_ts,
    explore_route,
    route_xtb,
    run_json,
    run_orcamon,
    xtb_dock_job,
)
import json
import os
import sys
import tempfile
from orcamon.core import explore_planning as explanning, explore_records as exrecords, explore_route as exroute, explore_status as exstatus
from orcamon.core import explore_records

def _write_one_bond_profile(folder, plan, bond, distances, frames=None):
    """A finished One-bond scan's frames, at the test's own separations. A
    `frames` entry, `(atoms, energy)`, overrides that frame's geometry or its
    energy, so a profile can show a frame that collapsed at a hold or a peak."""

    scan = next(scan for scan in plan["scans"]
                if scan["kind"] == "one-bond"
                and sorted(scan["bonds"][0]) == sorted(bond))
    job = folder / "scans" / explanning.scan_folder_name(scan) / "scan"
    job.mkdir(parents=True, exist_ok=True)
    (job / "job.out").write_text("normal termination of xtb\n")
    shown = []
    for index, distance in enumerate(distances):
        atoms, energy = (frames[index] if frames
                         else (None, None))
        if atoms is None:
            atoms = bench_pair_at(distance)
        if energy is None:
            energy = -20.0 - 0.001 * index
        shown.append(bench_frame(atoms, f"energy: {energy:.10f}"))
    (job / "xtbscan.log").write_text("".join(shown))


def _nested_irc_ends():
    """The Nested scan's own reaction: both heavy bonds form, C0-C5 and
    O1-O7."""
    reactant = _heavy_pair_atoms(3.00)
    product = _heavy_pair_atoms(1.52)
    product[6] = ("O", 0.0, 0.0, 3.10)
    return reactant, product


def _prepare_scan_outputs(prepared, name, ts_atoms, rc, pc,  # noqa: PLR0913
                          imaginary=-1348.8, energy=-74.9):
    """One scan's ORCA outputs (TS-active, full, Hessian, IRC and ends) and
    the minimised IRC ends xtb writes back. The lower energy and distinct
    frequency keep a Nested saddle from merging into the first pass's."""
    bench_ts(prepared, f"scans/{name}/ts-active", ts_atoms,
              imaginary=(-150.0,), amplitudes=BENCH_TS_MODE)
    (prepared / "scans" / name / "ts-active" / "job.hess").write_text(
        "$hessian\n$end\n")
    bench_ts(prepared, f"scans/{name}/full", ts_atoms,
              imaginary=(imaginary,), amplitudes=BENCH_TS_MODE,
              energy=energy)
    (prepared / "scans" / name / "full" / "job.hess").write_text(
        "$hessian\n$end\n")
    irc = prepared / "scans" / name / "irc"
    irc.mkdir(parents=True, exist_ok=True)
    (irc / "job.out").write_text(BENCH_IRC_OUT)
    (irc / "job_IRC_F_trj.xyz").write_text(
        bench_frame(pc, "IRC forward") + bench_frame(rc, "IRC forward"))
    (irc / "job_IRC_B_trj.xyz").write_text(
        bench_frame(rc, "IRC backward") + bench_frame(pc, "IRC backward"))
    for side, atoms in (("F", rc), ("B", pc)):
        (irc / f"min{side}.xtbopt.xyz").write_text(
            bench_frame(atoms, "energy: -20.0000000000 gnorm: 0.001"))


def _nested_attempts(folder, plan):
    """The Nested scans the fixture's route will derive, read through the
    package's own helper."""
    import json


    document = json.loads((folder / "candidates.json").read_text())
    sets = {candidate["rank"]: explore_records.read_set(
        folder / f"c{candidate['rank']}" / "set.json")
        for candidate in document["candidates"]}
    poses = {pose.index: pose for pose in explanning.source_poses(
        folder, (plan.get("pool") or {}).get("source") or "dock")}
    return exroute.nested_attempts(
        folder, document, plan, exrecords.route_scan_entries(folder), [], {},
        sets, poses)


def _prepare_nested(root, folder, plan, ends, prepared=None):
    """Prepare every Nested scan the fixture's route will derive."""

    prepared = prepared or root / "prepared"
    prepared.mkdir(exist_ok=True)
    attempts = _nested_attempts(folder, plan)
    for attempt in attempts:
        name = explanning.scan_folder_name(attempt)
        _prepare_scan_outputs(prepared, name, _heavy_pair_atoms(1.55),
                              ends[0], ends[1])
    return prepared, attempts


def _xtb_scan_folder(root, params=1, steps=5):
    """A synthetic finished xtb RELAXED SCAN job: its command, scan input,
    job out and multi-frame xtbscan.log."""
    from pathlib import Path

    folder = Path(root) / "scan-job"
    folder.mkdir(parents=True, exist_ok=True)
    rows = ["$constrain", "  force constant=1.0",
            "  distance: 1, 2, auto"]
    if params > 1:
        rows.append("  distance: 1, 3, auto")
    rows += ["$scan", "  mode=concerted"]
    rows.append("  1: 1.500000, 0.900000, 5")
    if params > 1:
        rows.append("  2: 1.000000, 2.000000, 5")
    rows.append("$end")
    (folder / "scan.inp").write_text("\n".join(rows) + "\n")
    (folder / "job.xyz").write_text(
        "3\nstart\nO 0.0 0.0 0.0\nH 1.5 0.0 0.0\nH 0.0 1.0 0.0\n")
    (folder / "job.xtb").write_text(
        "xtb job.xyz --opt --input scan.inp --gfn2 --chrg 0 --uhf 0\n")
    (folder / "job.out").write_text(
        "* xtb version 6.7.1 (fake, scan)\n"
        "program call               : xtb job.xyz --opt --input scan.inp "
        "--gfn2 --chrg 0 --uhf 0\n"
        "         ************************************************\n"
        "         *               RELAXED SCAN                   *\n"
        "         ************************************************\n"
        "     | TOTAL ENERGY  -20.000000 Eh |\n"
        "normal termination of xtb\n")
    frames = []
    for index in range(steps):
        distance = 1.5 - index * 0.15
        energy = -20.0 - 0.001 * abs(index - steps // 2)
        frames.append(
            f"3\nenergy: {energy:.10f}\n"
            f"O 0.00000000 0.00000000 0.00000000\n"
            f"H {distance:.8f} 0.00000000 0.00000000\n"
            f"H 0.00000000 1.00000000 0.00000000\n")
    (folder / "xtbscan.log").write_text("".join(frames))
    return folder


def _died_scans(folder, plan, text):
    for scan in plan["scans"]:
        job = folder / "scans" / explanning.scan_folder_name(scan) / "scan"
        job.mkdir(parents=True, exist_ok=True)
        (job / "job.out").write_text(text)


def test_events_announce_changes_not_the_first_scan():
    print("\nevents: a change is announced, the first sighting is not")
    from dataclasses import replace
    from orcamon.core.events import events
    from orcamon.core.report import JobReport

    base = JobReport(
        schema=1, label="rxn/ts_anion", path="/x", stem="job", run_types=["OptTS"], method="", basis=None,
        charge=0, mult=1, layers={}, multilayer=False, n_atoms=None, n_qm_atoms=None, nprocs=None,
        maxcore_mb=None, status="running", liveness_source="process", sched_id=None, cycle=3,
        max_cycles=None, scan_step=None, scan_total=None, scan_coordinate=None, wall_time_s=None,
        last_output_age_s=None, opt_converged=False, opt_maxiter_reached=False,
        hessian_done=None, hessian_total=None, criteria=None,
        negative_eigenvalues=None, imaginary_freqs=None, freq_cycle=None, energy_eh=None,
        energy_label=None, delta_kj_mol=None, scan_max_kj_mol=None, scan_max_at=None, qm2_errors=0,
        crash_lines=[], attention=[],
    )
    flag = {"code": "ts_imaginary", "message": "2 imaginary frequencies (a TS wants 1)"}
    done = replace(base, status="finished", attention=[flag])
    check("the first report of a job raises nothing", events(None, done) == [])
    check("an unchanged report raises nothing", events(base, base) == [])
    raised = events(base, done)
    check("finishing raises one event that carries its flag",
          len(raised) == 1 and raised[0].text == "ts_anion: finished · 2 imaginary frequencies (a TS wants 1)",
          f"{raised}")
    later = replace(done, attention=[flag, {"code": "qm2_errors", "message": "1 QM2 error"}])
    raised = events(done, later)
    check("a new flag on its own raises a flag event",
          [(e.kind, e.text) for e in raised] == [("flag", "ts_anion: 1 QM2 error")], f"{raised}")
    check("reaching running is not news", events(replace(base, status="queued"), base) == [])


def test_a_scan_keeps_the_folder_counts_current():  # noqa: PLR0915
    print("\na scan, a Search and a later discovery and removal keep every "
          "folder row's count current without a rescan, and a theme change "
          "re-colours it (D5, D9, D10)")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from orcamon.tui.app import MonitorApp, theme_palette

    async def drive(root):  # noqa: PLR0915
        app = MonitorApp(root, liveness="mtime", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")
            table.focus()

            async def until(cond, seconds=6.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs)
                        and app.jobs_list.visible_rows)
            await pilot.pause(0.3)
            status = lambda key: table.get_cell(key, "status").plain
            keys = lambda: [row.key.value for row in table.ordered_rows]

            # The repaint economy's other half: the list proving an unchanged
            # scan marks no row is only half of it; the application must also
            # write no cell. Wrap the real table's write after the first scan,
            # and run two quiet ticks to completion.
            await app.workers.wait_for_complete()
            writes = []
            scans = []
            real_update_cell = table.update_cell
            real_apply_scan = app.jobs_list.apply_scan
            table.update_cell = lambda *args, **kw: (
                writes.append(args), real_update_cell(*args, **kw))[1]
            app.jobs_list.apply_scan = lambda *args, **kw: (
                scans.append(args), real_apply_scan(*args, **kw))[1]
            try:
                app.refresh_all()
                await app.workers.wait_for_complete()
                after_first = len(writes)
                app.refresh_all()
                await app.workers.wait_for_complete()
                after_second = len(writes)
            finally:
                table.update_cell = real_update_cell
                app.jobs_list.apply_scan = real_apply_scan
            check("two quiet ticks write no job or folder status cell, so an "
                  "unchanged scan costs no repaint",
                  len(scans) >= 2 and after_first == 0 and after_second == 0,
                  f"{len(scans)} {after_first} {after_second}")

            check("a folder open directly over its file row shows nothing while "
                  "the folder above it, over folders, counts what needs a look "
                  "(D5, D9, D10)",
                  "dir:group/one" in keys() and status("dir:group/one") == ""
                  and status("dir:group") == "",
                  f"{keys()} {status('dir:group/one')!r} "
                  f"{status('dir:group')!r}")

            await pilot.press("W")
            await pilot.pause(0.2)
            check("a closed folder whose jobs are all finished shows nothing (D5)",
                  keys() == ["dir:group"] and status("dir:group") == "",
                  f"{keys()} {status('dir:group')!r}")

            (root / "group" / "one" / "job.out").write_text(_ERROR_OUT)
            await pilot.press("r")
            await until(lambda: status("dir:group") == "1 fail")
            check("a scan that makes a job fail raises the counts of the folders "
                  "above it without a rescan",
                  status("dir:group") == "1 fail", f"{status('dir:group')!r}")

            def failed_job(name):
                directory = root / name
                directory.mkdir(parents=True)
                (directory / "job.inp").write_text(_OPT_FREQ)
                (directory / "job.out").write_text(_ERROR_OUT)

            failed_job("group/three")
            await pilot.press("r")
            await until(lambda: any(j.label == "group/three" for j in app.jobs))
            await until(lambda: status("dir:group") == "2 fail")
            check("a job discovered later raises the count of the folder above "
                  "it without a rescan",
                  status("dir:group") == "2 fail", f"{status('dir:group')!r}")

            await pilot.press("slash")
            await pilot.press(*"three")
            await pilot.pause(0.3)
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("a Search's flat list gives the tree back with the folder's count "
                  "unchanged",
                  status("dir:group") == "2 fail", f"{status('dir:group')!r}")

            await pilot.press("s")
            await pilot.pause(0.3)
            check("the status sort's flat list carries no folder rows (sort)",
                  not any(key.startswith("dir:") for key in keys()), f"{keys()}")
            await pilot.press("escape")
            await pilot.pause(0.3)
            check("leaving the Sort gives the tree back with the folder's count "
                  "unchanged",
                  "dir:group" in keys() and status("dir:group") == "2 fail",
                  f"{keys()} {status('dir:group')!r}")

            shutil.rmtree(root / "group" / "one")
            await pilot.press("r")
            await until(lambda: "group/one" not in [j.label for j in app.jobs])
            await until(lambda: status("dir:group") == "1 fail")
            check("a removal lowers the count of the folder above it without a "
                  "rescan", status("dir:group") == "1 fail",
                  f"{status('dir:group')!r}")

            before = str(table.get_cell("dir:group", "status").style).lower()
            app.theme = "nord"
            await pilot.pause()
            await pilot.pause()
            after = str(table.get_cell("dir:group", "status").style).lower()
            check("a theme change re-colours the folder counts too (D7)",
                  before != after
                  and theme_palette(app)["red"].lstrip("#").lower() in after,
                  f"{before!r} {after!r}")

    saved = os.environ.get("XDG_STATE_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            root = Path(tmp) / "tree"
            root.mkdir()
            for name in ("group/one", "group/two"):
                _water_job(root, name)
            asyncio.run(drive(root))
        finally:
            if saved is None:
                os.environ.pop("XDG_STATE_HOME", None)
            else:
                os.environ["XDG_STATE_HOME"] = saved


def test_derive_writes_a_scan():
    print("\nderive --scan-*: a relaxed scan from the measured value, with refusals")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _water_job(root)
        hess = root / "hess"
        hess.mkdir()
        (hess / "job.inp").write_text(
            "! B97-3c Opt\n%geom\n  Calc_Hess true\n  Recalc_Hess 5\nend\n"
            "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        freq = root / "freq"
        freq.mkdir()
        (freq / "job.inp").write_text(
            "! B97-3c Freq\n%geom\n  Calc_Hess true\nend\n"
            "* xyz 0 1\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n*\n")
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s1")])
        check("--scan-distance writes the %geom Scan block from the geometry's distance",
              code == 0
              and "%geom\n  Scan\n    B 0 1 = 0.96, 2, 5\n  end\nend\n"
                  in (root / "s1" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")

        check("the text names the scan and its start",
              "scan       distance [0, 1] = 0.9600 -> 2, 5 steps" in out,
              f"{code} {out!r} {err!r}")

        code, doc, err = run_json([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s2")])
        scan_doc = None if doc is None else {k: v for k, v in doc["scan"].items()
                                             if k != "start"}
        check("the JSON carries the scan with the measured start",
              code == 0 and scan_doc == {"kind": "distance", "letter": "B",
                                         "atoms": [0, 1], "end": 2.0, "steps": 5,
                                         "removed": []}
              and abs(doc["scan"]["start"] - 0.96) < 1e-9,
              f"{code} {doc} {err}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--scan-from", "1.2", "--no-focus", "--draft", str(root / "s4")])
        check("--scan-from sets the start",
              code == 0 and "    B 0 1 = 1.2, 2, 5" in (root / "s4" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "hess", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s5")])
        hess_input = (root / "s5" / "job.inp").read_text()
        check("a scan removes Calc_Hess and Recalc_Hess and says which",
              code == 0
              and "removed    Calc_Hess true, Recalc_Hess 5: a relaxed scan is driven by "
                  "the model Hessian" in out
              and "Calc_Hess" not in hess_input and "Recalc_Hess" not in hess_input,
              f"{code} {out!r} {err!r} {hess_input!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "9", "2", "5",
            "--no-focus", "--draft", str(root / "s6")])
        check("an atom past the geometry is refused before anything is written",
              code == 2 and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err
              and not (root / "s6").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-from", "1.2",
            "--no-focus", "--draft", str(root / "s7")])
        check("--scan-from without a --scan-* is refused",
              code == 2 and "--scan-from works with" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--crest", "ancopt", "--method", "gfn2",
            "--scan-distance", "0", "1", "2", "5", "--no-focus",
            "--draft", str(root / "s8")])
        check("a scan with --crest is refused",
              code == 2 and "--scan-distance" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s9")])
        check("a ! line with no optimizer is refused and nothing is written",
              code == 2 and "a relaxed scan needs an optimization on the ! line" in err
              and not (root / "s9").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! B97-3c Opt", "--no-focus", "--draft", str(root / "s10")])
        check("--keywords with an optimizer lets the frequency job be scanned",
              code == 0 and "removed    Calc_Hess true:" in out,
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "1",
            "--no-focus", "--draft", str(root / "s11")])
        check("N of 1 (one point) is refused",
              code == 2 and "a scan needs N of at least 2" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-distance", "0", "x", "2.0", "5",
            "--no-focus", "--draft", str(root / "s12")])
        check("a non-numeric atom is refused with the flag named",
              code == 2 and "--scan-distance: the atoms and N are whole numbers" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "water", "--scan-angle", "1", "0", "2", "62", "13",
            "--no-focus", "--draft", str(root / "s13")])
        check("--scan-angle writes the measured angle",
              code == 0 and "    A 1 0 2 = 104.4703, 62, 13"
                  in (root / "s13" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")


def test_a_draft_scans_only_when_asked():
    print("\nderive from a scan job: a draft scans only when a --scan-* asks (D18)")
    import tempfile
    from pathlib import Path

    WATER = "O 0.0 0.0 0.0\nH 0.96 0.0 0.0\nH -0.24 0.93 0.0\n"
    SCAN = ("! XTB Opt\n%maxcore 4000\n%geom\n  Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\n"
            "  MaxIter 200\nend\n* xyz 0 1\n" + WATER + "*\n")
    OPENER = ("! XTB Opt\n%geom Scan\n    B 0 1 = 1.0, 2.0, 3\n  end\nend\n* xyz 0 1\n"
              + WATER + "*\n")
    FINISHED = _scan([(1.0, -80.000), (1.5, -79.990), (2.0, -79.995)])
    DROPPED = "the source's Scan block was dropped: pass a --scan-* to scan"

    def blocks(lines):
        return [line.strip() for line in lines
                if line.strip() and not line.strip().startswith("!")]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in (("scan", SCAN), ("opener", OPENER),
                           ("plain", SCAN.replace("%maxcore 4000\n", "")
                            .replace("  MaxIter 200\n", ""))):
            (root / name).mkdir()
            (root / name / "job.inp").write_text(body)
            (root / name / "job.out").write_text(FINISHED)
        argv = ["--root", str(root), "--liveness", "mtime", "--no-cache"]

        code, out, err = run_orcamon([
            *argv, "derive", "scan", "--step", "3", "--keywords", "! XTB Opt ALPB(water)",
            "--no-focus", "--draft", str(root / "opt")])
        written = (root / "opt" / "job.inp").read_text()
        lines = written.splitlines()
        check("the draft drops the Scan block and keeps the rest of %geom",
              code == 0 and not any(line.strip().startswith("Scan") for line in lines)
              and any(line.strip() == "MaxIter 200" for line in lines)
              and sum(line.startswith("%geom") for line in lines) == 1
              and "%maxcore 4000" in lines, f"{code} {written!r}")
        check("the text says the Scan block was dropped and names the remedy",
              DROPPED in out, f"{code} {out!r} {err!r}")

        code, doc, err = run_json([
            *argv, "derive", "scan", "--step", "2", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "opt_json")])
        check("--json carries the same sentence in the draft's existing warnings list",
              code == 0 and doc is not None and DROPPED in doc["draft"]["warnings"]
              and set(doc) == {"schema", "job", "point", "scan", "draft"},
              f"{code} {doc} {err}")

        code, out, err = run_orcamon([
            *argv, "derive", "plain", "--no-focus", "--draft", str(root / "no_flags")])
        check("with no --keywords and no --step the Scan still goes, and is said so",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan") for line in
                          (root / "no_flags" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "opener", "--step", "3", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "op")])
        check("the `%geom Scan` opener form goes whole, leaving no %geom at all",
              code == 0 and "%geom" not in (root / "op" / "job.inp").read_text()
              and DROPPED in out, f"{code} {out!r} {err!r}")

        code, out, err = run_orcamon([
            *argv, "edit", "scan", "--set-distance", "0", "1", "1.10",
            "--draft", str(root / "ed"), "--no-focus"])
        check("edit --draft gets the rule through the shared writer",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "ed" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "plain", "--like", "scan", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "like")])
        check("--like takes the template's input and still drops its Scan block",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "like" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "scan", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! XTB Opt", "--no-focus", "--draft", str(root / "rescan")])
        written = (root / "rescan" / "job.inp").read_text()
        check("a --scan-* replaces the Scan and prints no dropped-Scan line",
              code == 0 and DROPPED not in out and "    B 0 1 = 0.96, 2, 5\n" in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "scan", "--step", "3", "--replace", "--yes",
            "--keywords", "! XTB Opt", "--no-focus"])
        check("--replace keeps the job's own Scan block and prints no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "    B 0 1 = 1.0, 2.0, 3\n" in (root / "scan" / "job.inp").read_text(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_orcamon([
            *argv, "derive", "scan", "--step", "3", "--single-point",
            "--keywords", "! XTB Freq", "--no-focus", "--draft", str(root / "sp")])
        check("--single-point prints its own line and no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "single point: the %geom, %irc and %neb blocks were dropped" in out,
              f"{code} {out!r} {err!r}")


def test_a_one_molecule_charge_free_candidate_gets_a_concerted_scan():
    print("\n#331: a one-molecule product that keeps the molecule's charge is "
          "charge-free, read from the job when there is no SMILES")
    import tempfile
    from pathlib import Path

    from orcamon.core import pool

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "partners" / "A"
        job.mkdir(parents=True)
        (job / "job.inp").write_text(
            "! XTB Opt\n* xyz -1 1\nC 0 0 0\nO 1.20 0 0\nO -1.20 0 0\n"
            "H 0 1.09 0\n*\n")
        partner = {"label": "A", "job": "partners/A", "smiles": "",
                   "elements": ["C", "O", "O", "H"],
                   "bonds": [[0, 1], [0, 2], [0, 3]]}
        changes = [{"atoms": [["A", 0], ["A", 1]], "classes": [0, 0],
                    "kind": "broken"}]
        document = {"schema": 2, "partners": [partner],
                    "bounds": {"max_form": 2, "max_break": 3, "max_changes": 5},
                    "region": None, "source": {"kind": "enumerated"},
                    "solvent": None, "open_shell": False, "ceiling": None,
                    "starts": 3,
                    "candidates": [{"rank": 1, "changes": changes,
                                    "products": [{"smiles": "[O-]C=O",
                                                  "charge": -1, "unpaired": 0}],
                                    "screen": None}]}
        setdoc = {"schema": 2, "partners": [partner], "changes": changes,
                  "source": {"kind": "given"}, "resolved": None}
        pose = pool.Pose(1, (("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0),
                             ("O", -1.2, 0.0, 0.0), ("H", 0.0, 1.09, 0.0)), -20.0)
        scans, skipped = explanning.plan_scans(document, {1: setdoc}, [pose], 3,
                                            False, tree=root)
        check("the Candidate is not in the charged-skipped list", skipped == [],
              f"{skipped}")
        check("it gets a concerted scan",
              any(scan["kind"] == "concerted" for scan in scans),
              f"{[(scan['kind'], scan['bonds']) for scan in scans]}")


def test_a_shared_pose_and_bond_is_one_scan():
    print("\n#358: two Candidates sharing a pose and bond give one scan, "
          "answering to the lower rank")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _explore_entry(True)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(standins["xtb"]),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        plan = json.loads((folder / "plan.json").read_text())
        one_bond = [scan for scan in plan["scans"] if scan["kind"] == "one-bond"]
        check("the shared pose and bond is one scan", code == 0
              and len(one_bond) == 2, f"{code} {one_bond} {(out + err)[:300]}")
        check("it answers to the lower rank",
              all(scan["answer"] == 1 for scan in one_bond), f"{one_bond}")


def test_breaking_bond_to_hydrogen_is_not_scanned():
    print("\n#358: a breaking X-H bond is not scanned, a forming X-H bond is")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = bench_arm_entry()
        entry["bonds"] = [({**bond, "state": "broken"} if bond["atoms"] == [1, 2]
                           else bond) for bond in entry["bonds"]]
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(standins["xtb"]),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        plan = json.loads((folder / "plan.json").read_text())
        scans = [scan for scan in plan["scans"] if scan["kind"] == "one-bond"]
        check("only the C-C and the forming H-H are one-bond scans",
              code == 0 and len(scans) == 2, f"{code} {scans} {(out + err)[:300]}")


def test_charged_candidates_get_no_concerted_scan():
    print("\n#358: a charged Candidate gets no concerted scan, is listed, and "
          "--charged-concerted includes it")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "C[S+]([O-])C", "charge": 0,
                                "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": {"smiles": "C[N+](C)(C)C", "charge": 1,
                                "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        def plan(*extra):
            return explore_route(root, folder, "--plan",
                            "--orca", str(standins["orca"]),
                            "--xtb", str(standins["xtb"]),
                            "--crest", str(standins["crest"]),
                            "--cores", "1", *extra)
        code, out, err = plan()
        first = json.loads((folder / "plan.json").read_text())
        concerted = [scan for scan in first["scans"]
                     if scan["kind"] == "concerted"]
        check("the charged Candidate is skipped and named",
              code == 0 and first["charged_skipped"] == [2]
              and "charged, no concerted/nested scan: c2" in out
              and {scan["answer"] for scan in concerted} == {1},
              f"{code} {first['charged_skipped']} "
              f"{[(s['kind'], s['answer']) for s in first['scans']]} "
              f"{(out + err)[:300]}")
        code, out, err = plan("--charged-concerted")
        second = json.loads((folder / "plan.json").read_text())
        concerted = [scan for scan in second["scans"]
                     if scan["kind"] == "concerted"]
        check("--charged-concerted gives the charged Candidate one too",
              code == 0 and {scan["answer"] for scan in concerted} == {1, 2},
              f"{code} {[(s['kind'], s['answer']) for s in second['scans']]} "
              f"{(out + err)[:300]}")


def test_a_nested_scan_runs_when_the_first_pass_finds_another_reaction():
    print("\n#420: a first pass whose saddle is another reaction triggers "
          "one Nested scan, whose own reaction becomes the Candidate's hit")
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
        _write_heavy_profile(folder, plan, [0, 5], "interior")
        _write_heavy_profile(folder, plan, [1, 6], "interior")
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = explanning.scan_folder_name(concerted)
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
        prepared, attempts = _prepare_nested(root, folder, plan,
                                             _nested_irc_ends(), prepared)
        modes.update({explanning.scan_folder_name(attempt): "interior"
                      for attempt in attempts})
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        document = json.loads((folder / "candidates.json").read_text())
        row = exstatus.read_status(folder, document)["candidates"][0]
        nested = [scan for scan in exrecords.read_nested(folder, exrecords.kept_for(folder)) or []
                  if scan.kind == "nested"]
        nested_folders = list((folder / "scans").glob("p1-nested-*"))
        check("the route exits 0", code == 0, f"{code} {(out + err)[-500:]}")
        check("exactly one Nested scan was planned and run",
              len(nested) == 1 and len(nested_folders) == 1,
              f"{nested} {nested_folders}")
        check("the Nested scan's own reaction becomes the Candidate's stage",
              row["stage"] == "hit",
              f"{row} {exrecords.read_saddles(folder, exrecords.kept_for(folder))} "
              f"{exrecords.read_nested(folder, exrecords.kept_for(folder))} {out} {err}")


def test_a_nested_scan_that_finds_nothing_leaves_a_clear_no_hit():
    print("\n#420: a Nested pass that verifies nothing leaves the Candidate "
          "at another reaction and starts no further Nested scan")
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
        _write_heavy_profile(folder, plan, [0, 5], "interior")
        _write_heavy_profile(folder, plan, [1, 6], "interior")
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        modes.update({explanning.scan_folder_name(attempt): "last"
                      for attempt in _nested_attempts(folder, plan)})
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = explanning.scan_folder_name(concerted)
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
            folders = sorted(path.name for path in
                             (folder / "scans").glob("p1-nested-*"))
            second, out2, err2 = explore_route(root, folder, "--ts",
                                          "--orca", str(standins["orca"]),
                                          "--xtb", str(xtb),
                                          "--crest", str(standins["crest"]),
                                          "--cores", "1")
        document = json.loads((folder / "candidates.json").read_text())
        row = exstatus.read_status(folder, document)["candidates"][0]
        after = sorted(path.name for path in
                       (folder / "scans").glob("p1-nested-*"))
        check("the route exits 0", code == 0 and second == 0,
              f"{code} {second} {(out + err + out2 + err2)[-500:]}")
        check("no Nested scan produced a hit, and the stage stays another "
              "reaction", row["stage"] == "another reaction", f"{row}")
        check("no second Nested scan starts on the next run",
              folders == after and len(after) <= 1, f"{folders} {after}")


def test_a_nested_scan_is_skipped_for_one_changed_heavy_bond():
    print("\n#420: the c9 shape has one changed heavy bond, so no Nested "
          "scan and no nested folder")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        nested = list((folder / "scans").glob("p1-nested-*"))
        check("the plan's bound is zero and no Nested folder exists",
              code == 0 and plan["nested_bound"] == 0 and not nested
              and not (folder / "nested.json").exists(),
              f"{code} {plan['nested_bound']} {nested}")


def test_a_nested_scan_ranks_the_bond_with_no_peak_first():
    print("\n#420: a no-peak One-bond scan is the held bond, the other is "
          "scanned, and a bond to H is never either")
    import tempfile
    from pathlib import Path

    def run(root, profiles):
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        for bond, mode in profiles:
            _write_heavy_profile(folder, plan, bond, mode)
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = explanning.scan_folder_name(concerted)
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
        folders = sorted((folder / "scans").glob("p1-nested-*"))
        text = ((folders[0] / "scan" / "scan.inp").read_text()
                if folders else "")
        return code, folders, text, out + err

    with tempfile.TemporaryDirectory() as tmp:
        code, folders, text, err = run(
            Path(tmp), [([0, 5], "interior"), ([1, 6], "last")])
        check("with one no-peak profile the no-peak O-O bond is held and the "
              "C-C bond is scanned",
              code == 0 and folders
              and "distance: 2, 7," in text
              and "distance: 1, 6, auto" in text
              and not any(f"distance: {number}," in text
                          for number in (3, 4, 5, 8, 9, 10)),
              f"{code} {text} {err[-300:]}")

    with tempfile.TemporaryDirectory() as tmp:
        code, folders, text, err = run(Path(tmp), [])
        check("with equal profiles the larger pose-to-target change is held",
              code == 0 and folders
              and "distance: 2, 7," in text
              and "distance: 1, 6, auto" in text, f"{code} {text} {err[-300:]}")


def test_a_nested_scan_does_not_run_under_no_irc():
    print("\n#420: --no-irc stops at the merge and starts no Nested scan")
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
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--ts", "--no-irc",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        nested = list((folder / "scans").glob("p1-nested-*"))
        check("the route exits 0 with an unverified saddle and no Nested scan",
              code == 0 and not nested and not (folder / "nested.json").exists(),
              f"{code} {nested} {(out + err)[-400:]}")


def test_a_finished_nested_scan_is_skipped_and_a_failed_one_retries():
    print("\n#420: a finished Nested folder is reused without xtb, and a "
          "failed one runs again on the next --ts")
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
        _write_heavy_profile(folder, plan, [0, 5], "interior")
        _write_heavy_profile(folder, plan, [1, 6], "interior")
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = explanning.scan_folder_name(concerted)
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
        prepared, attempts = _prepare_nested(root, folder, plan,
                                             _nested_irc_ends(), prepared)
        attempts = [attempt for attempt in attempts
                    if attempt["kind"] == "nested"]
        with _route_env(root, folder, prepared, modes) as calls:
            code, _out, _err = explore_route(root, folder, "--ts",
                                        "--orca", str(standins["orca"]),
                                        "--xtb", str(xtb),
                                        "--crest", str(standins["crest"]),
                                        "--cores", "1")
            first_calls = (calls.read_text().splitlines()
                           if calls.is_file() else [])
            # One finished folder stays finished; one failed folder retries.
            failed = next((attempt for attempt in attempts
                           for path in [folder / "scans"
                                        / explanning.scan_folder_name(attempt)
                                        / "scan" / "job.out"]
                           if path.is_file()), None)
            failed_path = (folder / "scans"
                           / explanning.scan_folder_name(failed)
                           / "scan" / "job.out")
            failed_path.write_text("abnormal termination of xtb\n")
            second, out2, err2 = explore_route(root, folder, "--ts",
                                          "--orca", str(standins["orca"]),
                                          "--xtb", str(xtb),
                                          "--crest", str(standins["crest"]),
                                          "--cores", "1")
            after_calls = calls.read_text().splitlines()
        retried = [line for line in after_calls[len(first_calls):]
                   if explanning.scan_folder_name(failed) in line]
        check("the route exits 0 on both runs", code == 0 and second == 0,
              f"{code} {second} {(out2 + err2)[-400:]}")
        check("the failed Nested scan is retried", bool(retried),
              f"{len(first_calls)} {after_calls[len(first_calls):]}")


def test_a_charged_candidate_gets_no_nested_scan():
    print("\n#420: a charged Candidate without --charged-concerted gets "
          "neither a Concerted nor a Nested scan")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "[O-]C=O", "charge": -1,
                                "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        check("the charged Candidate is skipped and gets no Nested scan",
              code == 0 and plan["charged_skipped"] == [1]
              and not (folder / "nested.json").exists()
              and not list((folder / "scans").glob("p1-nested-*")),
              f"{code} {plan['charged_skipped']} {(out + err)[-300:]}")


def test_two_candidates_never_share_a_nested_folder():
    print("\n#420: two Candidates with the same changed heavy bonds but "
          "different sets get their own Nested folders and answers")
    import json
    import tempfile
    from pathlib import Path

    second = _same_heavy_bonds_entry(
        "c2", (1, 3), [(1, 3, "broken"), (3, 7, "formed")])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": second,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes) as calls:
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "4")
        nested = exrecords.read_nested(folder, exrecords.kept_for(folder)) or []
        names = [explanning.scan_folder_name(attempt.as_dict()) for attempt in nested]
        answers = {}
        for name in set(names):
            path = folder / "scans" / name / "answer.json"
            if path.is_file():
                answers[name] = json.loads(path.read_text())["answer"]
        nested_calls = []
        if calls.is_file():
            for line in calls.read_text().splitlines():
                if "--input scan.inp" not in line or " @ " not in line:
                    continue
                name = Path(line.rsplit(" @ ", 1)[1]).parent.name
                if "-nested-" in name:
                    nested_calls.append(name)
        check("the route exits 0", code == 0, f"{code} {(out + err)[-400:]}")
        check("every Nested attempt has a folder of its own",
              bool(nested) and len(nested) == len(set(names)),
              f"{[(a.answer, name) for a, name in zip(nested, names)]}")
        check("each folder's answer is the Candidate that planned it",
              all(answers.get(name) == attempt.answer
                  for attempt, name in zip(nested, names)),
              f"{answers}")
        check("no Nested folder is scanned twice in one run",
              len(nested_calls) == len(set(nested_calls)),
              f"{nested_calls}")


def test_a_dropped_candidate_does_not_read_nested_scan_waiting():
    print("\n#420/#421: a nested.json an earlier ceiling left does not make a "
          "Candidate the plan dropped read `nested scan waiting`")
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
        # What an earlier, higher-ceiling run leaves at the Nested phase: the
        # attempt recorded, its scan not yet finished.
        exrecords.write_nested(folder, [{
            "kind": "nested", "pose": 1, "bonds": [[0, 5], [0, 1]],
            "held": [0, 5], "scanned": [0, 1], "held_separation": 2.9,
            "answer": 2, "atoms": [0, 1, 5, 6], "changes": [], "set": []}])
        document = json.loads((folder / "candidates.json").read_text())
        document["candidates"][1]["screen"]["product_energy_kj"] = 1000.0
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(root, folder, "--plan", "--ceiling",
                                      "250", "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
            code, out, err = explore_route(root, folder, "--status", "--json",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        plan = json.loads((folder / "plan.json").read_text())
        rows = {row["rank"]: row for row in json.loads(out)["candidates"]}
        check("the replan keeps only c1",
              code == 0
              and sorted({scan["answer"] for scan in plan["scans"]}) == [1],
              f"{code} {(out + err)[-300:]}")
        check("the dropped Candidate does not read nested scan waiting",
              rows[2]["stage"] != "nested scan waiting",
              f"{rows}")


def test_status_names_a_proton_transfer_scan_waiting():
    print("\n#421: a Candidate whose only unfinished scans are "
          "Proton-transfer scans reads `proton-transfer scan waiting`")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())

        def stage():
            return exstatus.read_status(folder, document)["candidates"][0]["stage"]

        check("with a One-bond scan unfinished it reads scans waiting",
              stage() == "scans waiting", stage())
        for scan in plan["scans"]:
            if scan["kind"] != "proton-transfer":
                _finish_scan(folder, scan)
        check("with every One-bond scan finished it reads proton-transfer "
              "scan waiting", stage() == "proton-transfer scan waiting",
              stage())
        exroute.write_route_pid(folder)
        check("a running route keeps running's precedence",
              stage() == "running", stage())
        (folder / "route.pid").unlink()
        exroute.write_route_stopped(folder)
        check("a stopped route keeps stopped's precedence",
              stage() == "stopped", stage())
        (folder / "route.stopped").unlink()


def test_status_names_a_nested_scan_waiting():
    print("\n#421: after a first pass with no hit, a pending Nested scan "
          "reads `nested scan waiting`; a finished one returns the stage")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[_heavy_pair_atoms(2.0)],
            partner_atoms=(_heavy_pair_atoms(2.0)[:5],
                           _heavy_pair_atoms(2.0)[5:]))
        _route_saddle(folder, "p1-0-5", _heavy_pair_atoms(3.0),
                      _heavy_pair_atoms(1.52))
        for scan in plan["scans"]:
            _finish_scan(folder, scan)
        (folder / "scans" / "p1-0-5" / "ts-active").mkdir(
            parents=True, exist_ok=True)
        attempts = _nested_attempts(folder, plan)
        exrecords.write_nested(folder, attempts)
        document = json.loads((folder / "candidates.json").read_text())
        check("a pending Nested scan reads nested scan waiting",
              exstatus.read_status(folder, document)["candidates"][0]["stage"]
              == "nested scan waiting",
              exstatus.read_status(folder, document)["candidates"][0]["stage"])
        for attempt in attempts:
            _finish_scan(folder, attempt)
        check("once every Nested scan finishes the ordinary stage returns",
              exstatus.read_status(folder, document)["candidates"][0]["stage"]
              == "another reaction",
              exstatus.read_status(folder, document)["candidates"][0]["stage"])


def test_a_proton_transfer_scan_with_no_peak_reads_no_peak():
    print("\n#421: a Proton-transfer scan whose profile has no interior peak "
          "leaves the Candidate at no peak")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        for scan in plan["scans"]:
            _finish_scan(folder, scan)
            if scan["kind"] == "proton-transfer":
                job = (folder / "scans" / explanning.scan_folder_name(scan)
                       / "scan")
                energies = [-20.0 - 0.001 * (18 - index)
                            for index in range(19)]
                (job / "xtbscan.log").write_text("".join(
                    bench_frame(bench_pair_at(2.0),
                                 f"energy: {energy:.10f}")
                    for energy in energies))
        document = json.loads((folder / "candidates.json").read_text())
        check("the Candidate reads no peak", 
              exstatus.read_status(folder, document)["candidates"][0]["stage"]
              == "no peak",
              exstatus.read_status(folder, document)["candidates"][0]["stage"])


def test_the_route_table_has_a_scan_column():
    print("\n#421: the saddle table's header places `scan` after `saddle`, "
          "and a row names the job's kind")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        plan = _route_plan()
        kinds = ["one-bond", "concerted", "proton-transfer", "nested"]
        saddles = [{"scan": f"p1-{kind}", "kind": kind, "answer": 1,
                    "job": f"scans/p1-{kind}/full", "energy_eh": -75.0,
                    "imaginary": -460.0, "imaginary_modes": [-460.0],
                    "height_kj": 40.0, "verified": True, "no_irc": False,
                    "reaction": {"formed": [], "broken": []}, "ends": None,
                    "rc_energy_eh": None, "pc_energy_eh": None,
                    "barrier_kj": None} for kind in kinds]
        text = exstatus.render_route_table(document, plan, saddles, tree=folder)
        header = ("| saddle | scan | candidate | height (kJ/mol) | "
                  "IRC barrier (kJ/mol) | E(RC) (Eh) | E(PC) (Eh) | "
                  "imaginary (cm-1) | verified | reaction |")
        check("the header is `| saddle | scan | candidate | ...`",
              header in text, text[:700])
        check("each row names its scan kind",
              all(f"| scans/p1-{kind}/full | {kind} |" in text
                  for kind in kinds), text[:1200])


def test_the_seed_set_names_the_scan_kind():
    print("\n#421: each seed-set entry names its scan kind beside its pose "
          "and TS")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = _route_table_folder(root)
        plan = _route_plan()
        saddles = [{"scan": "p1-0-5", "kind": "proton-transfer", "answer": 1,
                    "job": "scans/p1-0-5/full", "energy_eh": -75.0,
                    "imaginary": -460.0, "imaginary_modes": [-460.0],
                    "height_kj": 40.0, "verified": True, "no_irc": False,
                    "reaction": {"formed": [], "broken": []}, "ends": None,
                    "rc_energy_eh": None, "pc_energy_eh": None,
                    "barrier_kj": None}]
        text = exstatus.render_route_table(document, plan, saddles, tree=folder)
        check("the seed-set entry names the scan kind",
              "`p1-0-5`: pose 1 \u00b7 proton-transfer \u00b7 TS "
              "`scans/p1-0-5/full`" in text, text[-700:])


def test_a_charged_candidate_reads_charged_no_concerted_nested_scan():
    print("\n#421: a charged concerted Candidate's skipped line is exactly "
          "`charged, no concerted/nested scan`")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "[O-]C=O", "charge": -1,
                                "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        code, out, err = explore_route(root, folder, "--plan",
                                  "--orca", str(standins["orca"]),
                                  "--xtb", str(standins["xtb"]),
                                  "--crest", str(standins["crest"]),
                                  "--cores", "1")
        check("the skipped line is the nested wording",
              code == 0 and
              "charged, no concerted/nested scan: c1 "
              "(--charged-concerted includes them)" in out,
              f"{code} {(out + err)[-500:]}")


def test_show_labels_an_xtb_scan_and_shows_its_steps():
    print("\n#422: show labels an xtb RELAXED SCAN and shows step i/N")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _xtb_scan_folder(root)
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_orcamon([*args, "show", "scan-job"])
        code_json, document, err_json = run_json([*args, "show", "scan-job",
                                               "--json"])
        job = (document or {}).get("job") or {}
        check("the run line says the job is a scan",
              code == 0 and "xtb \u00b7 Scan" in out,
              f"{code} {(out + err)[:500]}")
        check("the status shows the last step of the scan",
              "scan step 5/5" in out, out[:600])
        check("show prints the scan's profile",
              "profile    1:" in out and "5:-20.00200" in out, out[:900])
        check("show --json names the scan's run type and steps",
              code_json == 0 and job.get("run_types") == ["Scan"]
              and job.get("scan_step") == 5 and job.get("scan_total") == 5,
              f"{code_json} {job.get('run_types')} {job.get('scan_step')} "
              f"{job.get('scan_total')}")


def test_show_shows_a_one_parameter_scan_distance_per_step():
    print("\n#422: a one-parameter scan reports each frame's scanned distance")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _xtb_scan_folder(root, params=1)
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, document, err = run_json([*args, "energies", "scan-job", "--json"])
        rows = (document or {}).get("rows") or []
        distances = [row.get("coordinate") for row in rows]
        check("every step carries the scanned distance from its frame",
              code == 0 and len(rows) == 5
              and all(value is not None for value in distances)
              and abs(distances[0] - 1.5) < 1e-6
              and abs(distances[-1] - 0.9) < 1e-6,
              f"{code} {rows} {err[-200:]}")
        code, out, err = run_orcamon([*args, "show", "scan-job"])
        check("show's energy line names the scan's maximum",
              code == 0 and "scan max" in out, f"{code} {out[:600]}")


def test_show_shows_a_multi_parameter_scan_by_step_and_energy():
    print("\n#422: a multi-parameter scan reports step and energy, not a "
          "distance")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _xtb_scan_folder(root, params=2)
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, document, err = run_json([*args, "energies", "scan-job", "--json"])
        rows = (document or {}).get("rows") or []
        check("rows carry step and energy and no coordinate",
              code == 0 and len(rows) == 5
              and all(row.get("coordinate") is None for row in rows)
              and all(row.get("step") == index + 1
                      for index, row in enumerate(rows)),
              f"{code} {rows} {err[-200:]}")
        code, out, err = run_orcamon([*args, "energies", "scan-job"])
        check("the text has no distance column for a multi-parameter scan",
              code == 0 and "B(" not in out and "step" in out,
              f"{code} {out[:500]}")


def test_energies_shows_an_xtb_scan_profile():
    print("\n#422: energies reads an xtb scan's profile from xtbscan.log, "
          "not the job's optimisation cycles")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _xtb_scan_folder(root)
        # A cycle the scan's profile must not show.
        with (folder / "job.out").open("a") as handle:
            handle.write(" CYCLE    1\n")
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, document, err = run_json([*args, "energies", "scan-job", "--json"])
        rows = (document or {}).get("rows") or []
        check("energies reports the scan's five steps, mode scan",
              code == 0 and (document or {}).get("mode") == "scan"
              and [row.get("step") for row in rows] == [1, 2, 3, 4, 5],
              f"{code} {(document or {}).get('mode')} {rows} {err[-200:]}")
        code, out, err = run_orcamon([*args, "energies", "scan-job"])
        check("the text is a scan profile, not a cycle table",
              code == 0 and "step" in out and "cycle" not in out,
              f"{code} {out[:500]}")


def test_a_proton_transfer_candidate_gets_proton_transfer_scans_not_a_concerted_scan():
    print("\n#419: a proton-moving Candidate gets Proton-transfer scans, not "
          "a Concerted scan, while a Candidate with no H transfer keeps one")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False, "c2"),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        first = [scan["kind"] for scan in plan["scans"] if scan["answer"] == 1]
        second = [scan["kind"] for scan in plan["scans"] if scan["answer"] == 2]
        check("the proton Candidate plans Proton-transfer scans and no "
              "Concerted scan",
              "proton-transfer" in first and "concerted" not in first,
              f"{first}")
        check("the Candidate with no H transfer keeps its Concerted scan",
              "concerted" in second, f"{second}")
        check("the Proton-transfer scan is named by pose and a digest",
              all(explore_name.startswith("p1-proton-")
                  for explore_name in [
                      explanning
                      .scan_folder_name(scan)
                      for scan in plan["scans"]
                      if scan["kind"] == "proton-transfer"]),
              f"{[scan.get('held') for scan in plan['scans']]}")


def test_a_charged_proton_candidate_still_gets_proton_transfer_scans():
    print("\n#419: a Proton-transfer scan is allowed for a charged Candidate "
          "without --charged-concerted")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "[O-]C=O", "charge": -1,
                                "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        kinds = [scan["kind"] for scan in plan["scans"]]
        check("the charged proton Candidate gets Proton-transfer scans",
              "proton-transfer" in kinds and "concerted" not in kinds,
              f"{kinds}")
        check("it is not in the charged-skipped list",
              plan["charged_skipped"] == [], f"{plan['charged_skipped']}")


def test_the_proton_scan_input_holds_the_heavy_bond_and_scans_the_proton():
    print("\n#419: scan.inp declares both coordinates, holds the heavy bond "
          "with start = end, and scans the proton donor -> acceptor")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(3.0)])
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        proton = [scan for scan in plan["scans"]
                  if scan["kind"] == "proton-transfer"]
        texts = {}
        for scan in proton:
            name = explanning.scan_folder_name(scan)
            texts[name] = (folder / "scans" / name / "scan" / "scan.inp")
        lines = {name: path.read_text().splitlines()
                 for name, path in texts.items()}
        every = all(
            sum(1 for line in text if line.strip().startswith("distance:")) == 2
            and any(line.strip() == "$scan" for line in text)
            and any(line.strip() == "mode=concerted" for line in text)
            for text in lines.values())
        held_ok = True
        proton_ok = True
        for scan in proton:
            text = lines[explanning.scan_folder_name(scan)]
            held = sorted(scan["held"])
            index = text.index("$scan")
            first = text[index + 2].split(":")[1].split(",")
            second = text[index + 3].split(":")[1].split(",")
            held_ok = held_ok and abs(float(first[0]) - float(first[1])) < 1e-9
            held_ok = held_ok and abs(float(first[0])
                                      - scan["held_separation"]) < 1e-6
            proton_ok = proton_ok and float(second[0]) > float(second[1])
            proton_ok = proton_ok and any(
                f"{held[0] + 1}, {held[1] + 1}" in line
                and f"{scan['held_separation'] * 1.8897:.6f}" in line
                for line in text)
        command = (folder / "scans" / explanning.scan_folder_name(proton[0])
                   / "scan" / "job.xtb").read_text()
        check("the route exits 0 and writes every proton scan", code == 0
              and len(proton) == 3, f"{code} {len(proton)} {(out + err)[:300]}")
        check("the constraint block declares both scanned coordinates",
              every, f"{ {name: text for name, text in lines.items()} }")
        check("the held line starts and ends at the held separation",
              held_ok, f"{[scan['held_separation'] for scan in proton]}")
        check("the proton line runs from its pose distance to the covalent sum",
              proton_ok, f"{lines}")
        check("the job keeps the route's method and charge",
              "--gfn2" in command and "--chrg 0" in command
              and "--uhf 0" in command, command)


def test_the_proton_scan_starts_from_the_nearest_one_bond_frame():
    print("\n#419: a near One-bond frame is the held geometry with `auto`; "
          "with no near frame the pose is used with the separation in Bohr")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        distances = [2.0 - index * (2.0 - 1.52) / 18 for index in range(19)]
        _write_one_bond_profile(folder, plan, [0, 5], distances)
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        low = next(scan for scan in plan["scans"]
                   if scan["kind"] == "proton-transfer"
                   and abs(scan["held_separation"] - 1.82) < 1e-6)
        name = explanning.scan_folder_name(low)
        pose_text = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        inp = (folder / "scans" / name / "scan" / "scan.inp").read_text()
        frame = min(distances, key=lambda distance: abs(distance - 1.82))
        check("the route exits 0", code == 0, f"{code} {(out + err)[:300]}")
        constrain = inp.split("$scan", 1)[0]
        check("the pose is the nearest One-bond frame, not the pool pose",
              f"C {frame:.8f}" in pose_text,
              f"{frame} {pose_text.splitlines()[2:4]}")
        check("the held constraint uses auto on that frame",
              "distance: 1, 6, auto" in constrain
              and "1.820000" not in constrain, inp)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(3.0)])
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        low = next(scan for scan in plan["scans"]
                   if scan["kind"] == "proton-transfer"
                   and abs(scan["held_separation"] - 1.82) < 1e-6)
        inp = (folder / "scans" / explanning.scan_folder_name(low) / "scan"
               / "scan.inp").read_text()
        bohr = 1.82 * 1.8897
        constrain = inp.split("$scan", 1)[0]
        check("no frame is near the hold, so the constraint is in Bohr",
              f"{bohr:.6f}" in constrain and "1.820000" not in constrain,
              inp)
        check("the route still runs", code == 0, f"{code} {(out + err)[:300]}")


def _collapsed_proton_frames(distances):
    """A One-bond profile's frames for the proton fixture: the frame nearest
    the 1.82 A hold and the one nearest 2.02 A show a species that has
    reacted -- the transferring H has left its donor for the scanned
    carbon -- while the frame at 1.60 A is still the pose."""
    frames = [(None, None)] * len(distances)
    for index, distance in enumerate(distances):
        near_hold = abs(distance - distances[7]) < 1e-6 \
            or abs(distance - distances[0]) < 1e-6
        if not near_hold:
            continue
        reacted = list(bench_pair_at(distance))
        reacted[1] = ("H", distance, 1.09, 0.0)
        frames[index] = (reacted, None)
    return frames


def test_a_reacted_held_frame_falls_back_to_the_pose():
    print("\n#451: a near One-bond frame that is no longer the pose's species "
          "is refused, the scan starts from the pose and the run says why")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        distances = [2.0 - index * (2.0 - 1.52) / 18 for index in range(19)]
        frames = _collapsed_proton_frames(distances)
        _write_one_bond_profile(folder, plan, [0, 5], distances, frames)
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        low = next(scan for scan in plan["scans"]
                   if scan["kind"] == "proton-transfer"
                   and abs(scan["held_separation"] - 1.82) < 1e-6)
        name = explanning.scan_folder_name(low)
        pose_text = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        pose = bench_pair_at(2.0)
        reacted = frames[7][0]
        check("the route exits 0", code == 0, f"{code} {(out + err)[:300]}")
        check("the scan starts from the pose, not the reacted frame",
              f"C {pose[0][1]:.8f}" in pose_text
              and f"H {pose[1][1]:.8f} {pose[1][2]:.8f}" in pose_text
              and f"H {reacted[1][1]:.8f} {reacted[1][2]:.8f}" not in pose_text,
              f"{pose_text.splitlines()[2:4]} reacted={reacted[1]}")
        check("the run names the scan and the fallback",
              f"note: {name}: the held frame is not the pose's species; "
              "starts from the pose" in out, out[-500:])


def test_an_unfinished_scan_left_on_a_reacted_frame_restarts_from_the_pose():
    print("\n#451: an unfinished held scan whose folder holds the reacted frame "
          "an earlier route wrote is restarted from the pose, with the note")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        distances = [2.0 - index * (2.0 - 1.52) / 18 for index in range(19)]
        frames = _collapsed_proton_frames(distances)
        _write_one_bond_profile(folder, plan, [0, 5], distances, frames)
        low = next(scan for scan in plan["scans"]
                   if scan["kind"] == "proton-transfer"
                   and abs(scan["held_separation"] - 1.82) < 1e-6)
        name = explanning.scan_folder_name(low)
        job = folder / "scans" / name / "scan"
        job.mkdir(parents=True)
        reacted = frames[7][0]
        (job / "pose.xyz").write_text(exroute.scan_xyz(reacted, "old start"))
        (job / "scan.inp").write_text("$constrain\n  distance: 1, 6, auto\n$end\n")
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        pose_text = (job / "pose.xyz").read_text()
        pose = bench_pair_at(2.0)
        check("the route exits 0", code == 0, f"{code} {(out + err)[:300]}")
        check("the unfinished scan restarts from the pose",
              f"H {pose[1][1]:.8f} {pose[1][2]:.8f}" in pose_text
              and f"H {reacted[1][1]:.8f} {reacted[1][2]:.8f}" not in pose_text,
              pose_text.splitlines()[2:4])
        check("its input is rewritten for the pose's start",
              "distance: 1, 6, auto" not in (job / "scan.inp").read_text()
              and "$scan" in (job / "scan.inp").read_text(),
              (job / "scan.inp").read_text()[:200])
        check("the run names the scan and the fallback",
              f"note: {name}: the held frame is not the pose's species; "
              "starts from the pose" in out, out[-500:])


def test_a_reacted_peak_frame_is_refused_for_a_nested_scan():
    print("\n#451: a Nested scan's held peak frame gets the same species guard, "
          "so it starts from the pose")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pose = _heavy_pair_atoms(2.0)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _two_heavy_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[pose],
            partner_atoms=(pose[:5], pose[5:]))
        reacted = list(pose)
        reacted[6] = ("O", 0.9, 0.0, 0.9)
        energies = [-20.0 - 0.001 * abs(index - 9) for index in range(19)]
        frames = [(pose, energy) for energy in energies]
        frames[9] = (reacted, energies[9])
        _write_one_bond_profile(folder, plan, [1, 6], [0.0] * 19, frames)
        _write_heavy_profile(folder, plan, [0, 5], "interior")
        modes = {explanning.scan_folder_name(scan):
                 ("interior" if scan["kind"] == "concerted" else "last")
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        first_rc, first_pc = _first_pass_irc_ends()
        concerted = next(scan for scan in plan["scans"]
                         if scan["kind"] == "concerted")
        name = explanning.scan_folder_name(concerted)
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
        attempts = exrecords.read_nested(
            folder, exrecords.kept_for(folder)) or []
        nested = next(attempt for attempt in attempts
                      if attempt.kind == "nested")
        nested_name = explanning.scan_folder_name(nested.as_dict())
        pose_text = (folder / "scans" / nested_name / "scan"
                     / "pose.xyz").read_text()
        check("the route exits 0", code == 0, f"{code} {(out + err)[-400:]}")
        check("the Nested scan starts from the pose, not the reacted peak",
              f"O {pose[6][1]:.8f} {pose[6][2]:.8f} {pose[6][3]:.8f}"
              in pose_text
              and f"O {reacted[6][1]:.8f} {reacted[6][2]:.8f} "
              f"{reacted[6][3]:.8f}" not in pose_text,
              f"{pose_text.splitlines()[2:4]} reacted={reacted[6]}")
        check("the run names the Nested scan and the fallback",
              f"note: {nested_name}: the held frame is not the pose's species; "
              "starts from the pose" in out, out[-500:])


def test_a_held_frame_that_is_still_the_pose_is_used():
    print("\n#451: a frame whose only change from the pose is the held bond is "
          "the scan's start, with no note and no marker")
    import tempfile
    from pathlib import Path

    from orcamon.core.explore_shared import HELD_FALLBACK_MARKER

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        distances = [2.0 - index * (2.0 - 1.52) / 18 for index in range(19)]
        _write_one_bond_profile(folder, plan, [0, 5], distances)
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes):
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        low = next(scan for scan in plan["scans"]
                   if scan["kind"] == "proton-transfer"
                   and abs(scan["held_separation"] - 1.82) < 1e-6)
        name = explanning.scan_folder_name(low)
        pose_text = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        frame = min(distances,
                    key=lambda distance: abs(distance - 1.82))
        check("the route exits 0", code == 0, f"{code} {(out + err)[:300]}")
        check("the nearest One-bond frame is the scan's start",
              f"C {frame:.8f}" in pose_text,
              f"{frame} {pose_text.splitlines()[2:4]}")
        check("no fallback is reported",
              "the held frame is not the pose's species" not in out, out[-400:])
        check("no fallback marker is written",
              not (folder / "scans" / name / HELD_FALLBACK_MARKER).exists(),
              str(folder / "scans" / name))


def test_status_names_a_scan_that_fell_back():
    print("\n#451: --status reads the fallback marker into its text and into "
          "schema 5's top-level notes")
    import tempfile
    from pathlib import Path

    from orcamon.core.explore_shared import HELD_FALLBACK_MARKER

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        scan = next(item for item in plan["scans"]
                    if item["kind"] == "proton-transfer")
        name = explanning.scan_folder_name(scan)
        note = (f"{name}: the held frame is not the pose's species; starts "
                "from the pose")
        empty_code, empty, empty_err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--status"])
        (folder / "scans" / name).mkdir(parents=True, exist_ok=True)
        (folder / "scans" / name / HELD_FALLBACK_MARKER).write_text(note + "\n")
        code, out, err = explore_route(root, folder, "--status")
        json_code, document, json_err = run_json(
            ["--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--status"])
        check("a folder with no marker has an empty notes list",
              empty_code == 0 and empty is not None and empty["notes"] == [],
              f"{empty_code} {empty and empty.get('notes')} {(empty_err or '')[:200]}")
        check("--status prints the fallback line",
              code == 0 and f"note: {note}" in out,
              f"{code} {out[-400:]} {(err or '')[:200]}")
        check("--status --json carries it in notes under schema 5",
              json_code == 0 and document is not None
              and document["schema"] == 5 and document["notes"] == [note],
              f"{json_code} {document and document.get('schema')} "
              f"{document and document.get('notes')} {(json_err or '')[:200]}")


def test_proton_scans_run_after_the_one_bond_scans_they_read():
    print("\n#419: every One-bond and Concerted scan runs before a "
          "Proton-transfer scan that reads its frames")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False, "c2"),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        with _route_env(root, folder, root / "prepared", modes) as calls:
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        log = calls.read_text().splitlines() if calls.is_file() else []
        order = []
        for line in log:
            if "--input scan.inp" not in line or " @ " not in line:
                continue
            path = line.rsplit(" @ ", 1)[1]
            order.append(Path(path).parent.name)
        proton = {explanning.scan_folder_name(scan) for scan in plan["scans"]
                  if scan["kind"] == "proton-transfer"}
        last_read = max((order.index(name) for name in order
                         if name not in proton), default=-1)
        first_proton = min((order.index(name) for name in order
                            if name in proton), default=len(order))
        check("the route exits 0", code == 0, f"{code} {(out + err)[:300]}")
        check("a One-bond and a Concerted scan ran before the Proton-transfer "
              "scans", last_read >= 0 and last_read < first_proton,
              f"{order} {sorted(proton)}")


def test_two_candidates_with_the_same_proton_transfer_share_a_scan():
    print("\n#419: two Candidates with the same transfer and pose share one "
          "Proton-transfer folder and one xtb call")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _proton_entry(),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        proton = [scan for scan in plan["scans"]
                  if scan["kind"] == "proton-transfer"]
        names = {explanning.scan_folder_name(scan) for scan in proton}
        modes = {name: "last" for name in
                 (explanning.scan_folder_name(scan) for scan in plan["scans"])}
        with _route_env(root, folder, root / "prepared", modes) as calls:
            code, out, err = explore_route(root, folder, "--ts",
                                      "--orca", str(standins["orca"]),
                                      "--xtb", str(xtb),
                                      "--crest", str(standins["crest"]),
                                      "--cores", "1")
        log = calls.read_text().splitlines() if calls.is_file() else []
        proton_calls = [line for line in log
                        if Path(line.rsplit(" @ ", 1)[-1]).parent.name
                        in names]
        document = json.loads((folder / "candidates.json").read_text())
        status = exstatus.read_status(folder, document)
        rows = {row["rank"]: row for row in status["candidates"]}
        check("the plan holds three Proton-transfer scans, not six",
              len(proton) == 3 and len(names) == 3,
              f"{[(scan['answer'], scan['held_separation']) for scan in proton]}")
        check("one xtb call serves each shared Proton-transfer scan",
              len(proton_calls) == 3, f"{proton_calls}")
        check("both Candidates answer to the shared scans",
              rows[1]["scans"] == 5 and rows[2]["scans"] == 5,
              f"{ {rank: row['scans'] for rank, row in rows.items()} }")


def test_the_scan_input_is_the_measured_one():
    print("\n#358: a one-bond and a concerted scan.inp equal the measured text")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])

        poses = {pose.index: pose for pose in explanning.dock_pool(folder / "dock")}
        one = next(scan for scan in plan["scans"]
                   if scan["kind"] == "one-bond" and scan["bonds"] == [[0, 5]])
        both = next(scan for scan in plan["scans"]
                    if scan["kind"] == "concerted")
        atoms = poses[one["pose"]].atoms
        # Hand-worked from the pose's own distance: C0-C5 is 2.000000, its
        # target the C+C covalent sum 1.52; the resolved H-H pair is 2 and 4
        # (their symmetry choice), 1.541493 apart, and its target 0.62.
        one_text = ("$constrain\n  force constant=1.0\n"
                    "  distance: 1, 6, auto\n"
                    "$scan\n  1: 2.000000, 1.520000, 19\n$end\n")
        concerted_text = (
            "$constrain\n  force constant=1.0\n"
            "  distance: 1, 6, auto\n  distance: 2, 4, auto\n"
            "$scan\n  mode=concerted\n"
            "  1: 2.000000, 1.520000, 19\n"
            "  2: 1.541493, 0.620000, 19\n$end\n")
        check("the one-bond scan input is the measured text",
              exroute.scan_input(one, atoms) == one_text,
              repr(exroute.scan_input(one, atoms)))
        check("the concerted scan input is the measured text",
              exroute.scan_input(both, atoms) == concerted_text,
              repr(exroute.scan_input(both, atoms)))


def test_a_scan_peak_at_either_end_gives_no_guess():
    print("\n#358: an interior peak is a guess; an edge peak or a short log is none")
    import tempfile
    from pathlib import Path

    atoms = bench_pair_at(2.0)

    def profile(energies):
        return [(energy, atoms) for energy in energies]

    interior = profile([-20.0 - (0.001 * abs(index - 9)) for index in range(19)])
    first = profile([-20.0 - 0.001 * index for index in range(19)])
    last = profile([-20.0 - 0.001 * (18 - index) for index in range(19)])
    short = profile([-20.0 - 0.001 * index for index in range(10)])
    check("an interior peak gives the top frame as its guess",
          exroute.scan_guess(interior) == atoms, f"{exroute.scan_guess(interior)}")
    check("a profile highest at its first point gives no guess",
          exroute.scan_guess(first) is None, f"{exroute.scan_guess(first)}")
    check("a profile highest at its last point gives no guess",
          exroute.scan_guess(last) is None, f"{exroute.scan_guess(last)}")
    check("a log with fewer than 19 frames gives no guess",
          exroute.scan_guess(short) is None, f"{exroute.scan_guess(short)}")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "xtbscan.log"
        path.write_text("".join(
            f"{len(atoms)}\nenergy: {energy:.10f}\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms)
            for energy in [item[0] for item in interior]))
        check("the profile reader reads each frame's comment energy",
              len(exroute.read_scan_profile(path)) == 19
              and exroute.read_scan_profile(path)[9][0] == -20.0,
              f"{len(exroute.read_scan_profile(path))}")


def test_a_ts_active_that_did_not_converge_hands_the_full_stage_the_scan_guess():
    print("\n#402: a TS-active that ran but did not converge is no guess: the "
          "full stage starts from the scan's top frame and the run says so")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        name = explanning.scan_folder_name(plan["scans"][0])
        modes = {name: "interior"}
        prepared = _route_prepare(root, folder, plan, modes)
        path = prepared / "scans" / name / "ts-active" / "job.out"
        kept = [line for line in path.read_text().splitlines()
                if "OPTIMIZATION HAS CONVERGED" not in line]
        path.write_text("\n".join(kept) + "\n")
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        guess = (folder / "scans" / name / "full" / "guess.xyz").read_text()
        top = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        check("the full stage starts from the scan's top frame, not from the "
              "unconverged geometry",
              code == 0 and guess.splitlines()[2:] == top.splitlines()[2:],
              f"{code} {(out + err)[-500:]}")
        check("the run says the TS-active stage did not converge",
              "did not converge" in (out + err),
              f"{out[-600:]} {(err or '')[-300:]}")


def test_a_candidate_never_scanned_is_not_no_peak():
    print("\n#358: a Candidate with no scan yet reads not planned or scans "
          "waiting, never no peak")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())
        extra = json.loads(json.dumps(document["candidates"][0]))
        extra["rank"] = 2
        extra["screen"]["stable"] = False
        document["candidates"].append(extra)
        (folder / "candidates.json").write_text(json.dumps(document))
        code, status, err = run_json(["--root", str(root), "--liveness", "mtime",
                                   "--no-cache", "explore", str(folder),
                                   "--status"])
        rows = {row["rank"]: row["stage"] for row in status["candidates"]}
        check("before any scan ran, a planned Candidate is not no peak",
              code == 0 and rows[1] != "no peak", str(rows))
        check("an unstable Candidate with no scans is not no peak",
              rows[2] != "no peak", str(rows))


def test_no_peak_counts_shared_scans():
    print("\n#358: a shared scan that finished gives no peak to every "
          "Candidate that shares it")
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
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        status = exstatus.read_status(folder,
                                     json.loads((folder / "candidates.json")
                                                .read_text()))
        rows = {row["rank"]: row for row in status["candidates"]}
        check("both Candidates read no peak from the shared finished scans",
              code == 0 and rows[1]["stage"] == "no peak"
              and rows[2]["stage"] == "no peak" and rows[2]["scans"] > 0,
              f"{code} {[(r['rank'], r['stage'], r['scans']) for r in rows.values()]}")


def test_status_reads_nested_once():
    print("\n#314: --status reads nested.json once for 200 Candidates, "
          "present or absent")
    import tempfile
    from pathlib import Path
    from unittest import mock


    for present in (True, False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder, document = _status_cost_folder(root, 200, 10)
            nested = folder / "nested.json"
            if present:
                nested.write_text(json.dumps({"schema": 1, "attempts": []}))
            reads = []
            real = Path.read_text

            def counted(path, *args, **kwargs):
                if path.name == "nested.json":
                    reads.append(str(path))
                return real(path, *args, **kwargs)

            with mock.patch.object(Path, "read_text", counted):
                exstatus.read_status(folder, document)
            state = "present" if present else "absent"
            check(f"a {state} nested.json is tried once per status",
                  len(reads) == 1, f"{len(reads)} reads: {reads[:4]}")


def test_lower_starts_drops_unstarted_scans():
    print("\n#379: --plan --starts 3 then --plan --starts 1 before any scan "
    "gives the smaller count")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [bench_pair_at(2.0 + 0.01 * index) for index in range(3)]
        folder, _plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=poses)
        with _route_env(root, folder, root / "prepared"):
            _route_plan_run(root, folder, standins, xtb, "--starts", "3")
            big = json.loads((folder / "plan.json").read_text())
            _route_plan_run(root, folder, standins, xtb, "--starts", "1")
            small = json.loads((folder / "plan.json").read_text())
        check("the smaller --starts drops the unstarted scans",
              len(small["scans"]) < len(big["scans"]),
              f"{len(big['scans'])} -> {len(small['scans'])}")
        check("the smaller plan holds only pose 1",
              {scan["pose"] for scan in small["scans"]} == {1},
              f"{sorted({scan['pose'] for scan in small['scans']})}")


def test_a_narrower_region_drops_unstarted_scans():
    print("\n#379: a narrower Candidate list before any scan drops the "
    "scans it no longer wants")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = _explore_entry(False)
        folder, _entries = _plan_folder(
            root, [{"rank": 1, "entry": entry,
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            _route_plan_run(root, folder, standins, xtb)
            big = json.loads((folder / "plan.json").read_text())
            document = json.loads((folder / "candidates.json").read_text())
            document["candidates"] = document["candidates"][:1]
            (folder / "candidates.json").write_text(json.dumps(document,
                                                              indent=1))
            _route_plan_run(root, folder, standins, xtb)
            small = json.loads((folder / "plan.json").read_text())
        check("the narrower list plans fewer scans",
              len(small["scans"]) < len(big["scans"]),
              f"{len(big['scans'])} -> {len(small['scans'])}")
        check("only the remaining Candidate's scans are planned",
              {scan["answer"] for scan in small["scans"]} == {1},
              f"{sorted({scan['answer'] for scan in small['scans']})}")


def test_a_shared_scan_with_a_peak_is_not_no_peak():
    print("\n#379: a Candidate sharing a scan that peaked does not read no "
    "peak")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        for scan in plan["scans"]:
            _finish_a_scan(folder, explanning.scan_folder_name(scan))
        (folder / "scans" / "p1-0-5" / "ts-active").mkdir()
        document = json.loads((folder / "candidates.json").read_text())
        rows = {row["rank"]: row
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("c2 does not read no peak when a scan of its own bond gave a "
              "guess", rows[2]["stage"] != "no peak",
              f"c2 {rows[2]['stage']}, scans {rows[2]['scans']}, "
              f"guesses {rows[2]['guesses']}")


def test_a_shared_scan_still_waiting_is_scans_waiting():
    print("\n#379: a Candidate sharing a scan that has not run reads scans "
    "waiting")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        for scan in plan["scans"]:
            if explanning.scan_folder_name(scan) != "p1-0-5":
                _finish_a_scan(folder, explanning.scan_folder_name(scan))
        document = json.loads((folder / "candidates.json").read_text())
        rows = {row["rank"]: row["stage"]
                for row in exstatus.read_status(folder, document)["candidates"]}
        check("c2 reads scans waiting while the shared scan has not run",
              rows[2] == "scans waiting", f"{rows}")


def test_table_of_a_dropped_scan_with_a_gone_set():
    from pathlib import Path
    print("\n#380: a dropped scan's saddle with a gone set reads under no "
          "Candidate, as it does in the plan")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}},
                   {"rank": 2, "entry": _explore_entry(True),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())
        name = explanning.scan_folder_name(plan["scans"][0])
        _route_saddle(folder, name, bench_pair_atoms(2.10),
                      bench_pair_atoms(1.40))
        (folder / "scans" / name / "answer.json").write_text(json.dumps(
            {"answer": 1, "atoms": [], "changes": [],
             "set": [{"kind": "formed", "atoms": [["A", 9], ["B", 9]]}]}))
        record = json.loads(
            (folder / "scans" / name / "saddle.json").read_text())
        record["answer"] = 1
        (folder / "scans" / name / "saddle.json").write_text(
            json.dumps(record))
        in_plan = exstatus.render_route_table(
            document, plan, exrecords.read_saddles(folder, exrecords.kept_for(folder)), tree=folder)
        plan2 = {**plan, "scans": [scan for scan in plan["scans"]
                                   if explanning.scan_folder_name(scan) != name]}
        dropped = exstatus.render_route_table(
            document, plan2, exrecords.read_saddles(folder, exrecords.kept_for(folder)), tree=folder)
        row = lambda text: [line for line in text.splitlines()
                            if line.startswith("| ") and "/ts" in line]
        check("the dropped scan's saddle names no Candidate",
              not any("| c1 |" in line for line in row(dropped)),
              f"{row(in_plan)[:1]} {row(dropped)[:1]}")


def test_a_stale_rank_set_shares_no_scan():
    from pathlib import Path
    print("\n#380: a Candidate's stale rank-numbered set gives it no scan")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, _standins, _xtb = _route_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            poses=[bench_pair_at(2.0)])
        document = json.loads((folder / "candidates.json").read_text())
        base = document["candidates"][0]
        new = {**json.loads(json.dumps(base)), "rank": 2,
               "changes": [{"kind": "formed",
                            "atoms": [["A", 9], ["B", 9]]}]}
        new["screen"] = {**(new.get("screen") or {}),
                         "above_ceiling": True}
        document["candidates"].append(new)
        (folder / "c2").mkdir(exist_ok=True)
        (folder / "c2" / "set.json").write_text(
            (folder / "c1" / "set.json").read_text())
        (folder / "candidates.json").write_text(json.dumps(document))
        rows = {row["rank"]: row for row in
                exstatus.read_status(folder, document)["candidates"]}
        check("a stale set gives the Candidate no scan",
              rows[2]["scans"] == 0,
              f"c2 stage {rows[2]['stage']}, scans {rows[2]['scans']}")


def test_a_died_scan_reads_job_failed_while_the_route_runs_on():
    """Every scan of the Candidate ended in an xtb error; the route is alive
    (running other work). Gate 63 makes `running` the read of a scan with no
    termination line; a scan that died is `job failed`, as at 1205a0a."""
    from pathlib import Path
    print("\n#358 review 5: a died scan while the route lives")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        # An error marker other than xtb's own end line, to keep this test on
        # the route-owner branch alone (see the next test for xtb's line).
        _died_scans(folder, plan, " x T B\n#ERROR! something\n"
                    "aborting the run\n")
        document = json.loads((folder / "candidates.json").read_text())
        gone = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        exroute.write_route_pid(folder)   # this process stands in for a live route
        alive = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        check("no route: the died scans read job failed (control)",
              gone == "job failed", gone)
        check("route alive: the died scans still read job failed",
              alive == "job failed", alive)


def test_an_xtb_scan_that_ended_in_error_reads_job_failed():
    """Real xtb ends a failed run with `abnormal termination of xtb`. That
    line contains `normal termination of xtb`, so `_job_died` returns False
    and a failed scan never reads `job failed`."""
    from pathlib import Path
    print("\n#358 review 5: an xtb scan that ended in error, no route")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        _died_scans(folder, plan, " x T B\n#ERROR! something\n"
                    "abnormal termination of xtb\n")
        document = json.loads((folder / "candidates.json").read_text())
        stage = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        out = folder / "scans" / explanning.scan_folder_name(plan["scans"][0]) \
            / "scan" / "job.out"
        check("_job_died sees xtb's abnormal end", exstatus._job_died(out),
              str(exstatus._job_died(out)))
        check("the Candidate reads job failed", stage == "job failed", stage)


def test_a_scan_killed_in_a_run_that_was_not_stopped_is_not_stopped():
    """A route that ended without a stop (no route.stopped) and whose xtb scan
    was killed (OOM, signal: output with no termination and no error line).
    Gate 63: `stopped` only if the route was stopped."""
    from pathlib import Path
    print("\n#358 review 5: a killed scan after a route that ended normally")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        _died_scans(folder, plan, " x T B\n CYCLE    1\n")
        document = json.loads((folder / "candidates.json").read_text())
        stage = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        check("no route.stopped: the stage is not stopped",
              stage != "stopped", stage)


def test_a_crashed_route_leaves_unstarted_scans_waiting():
    """The route was SIGKILLed: route.pid names a dead process, no marker.
    A scan it never started has no job that died."""
    from pathlib import Path
    print("\n#358 review 5: unstarted scans after a crashed route")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        document = json.loads((folder / "candidates.json").read_text())
        before = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        (folder / "route.pid").write_text("999999 %s 0\n"
                                          % __import__("socket").gethostname())
        after = exstatus.read_status(folder, document)["candidates"][0]["stage"]
        check("control: no record reads scans waiting",
              before == "scans waiting", before)
        check("a dead route's unstarted scans do not read job failed",
              after != "job failed", after)


def test_a_stopped_scan_does_not_read_running():
    from pathlib import Path
    print("\n#381: a scan with a partial output and no process reads stopped, "
          "not running")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = _one_candidate(root)
        for scan in plan["scans"]:
            job = folder / "scans" / explanning.scan_folder_name(scan) / "scan"
            job.mkdir(parents=True, exist_ok=True)
            (job / "job.out").write_text(
                "      -----------------------------------------------------------\n"
                "     |                   =====================                   |\n"
                "     |                           x T B                           |\n"
                " CYCLE    1\n")
            os.utime(job / "job.out", (1, 1))
        document = json.loads((folder / "candidates.json").read_text())
        row = exstatus.read_status(folder, document)["candidates"][0]
        # No route record and no stop: a killed scan died, as a guess in
        # the same state reads (gate 63, review 5).
        check("a killed scan with no process and no stop reads job failed",
              row["stage"] == "job failed", f"stage {row['stage']}")


def test_a_scan_the_run_stopped_does_not_read_running():
    from pathlib import Path
    print("\n#381: SIGTERM during a scan's run leaves it reading stopped")
    import signal
    import subprocess
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _one_candidate(root)
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in plan["scans"]}
        prepared = _route_prepare(root, folder, plan, modes)
        hang = explanning.scan_folder_name(plan["scans"][-1])
        marker = root / "scan-hang.marker"
        try:
            with _route_env(root, folder, prepared, modes, hang=hang):
                process = subprocess.Popen(
                    [sys.executable, "-c",
                     "import sys; from orcamon.cli import main; "
                     "sys.exit(main(sys.argv[1:]))",
                     "--root", str(root), "--no-cache",
                     "explore", str(folder), "--ts",
                     "--orca", str(standins["orca"]), "--xtb", str(xtb),
                     "--crest", str(standins["crest"]), "--cores", "1"],
                    env=child_environment(),
                    start_new_session=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                deadline = time.time() + 120
                while time.time() < deadline and not marker.is_file():
                    time.sleep(0.2)
                process.terminate()
                try:
                    out, _ = process.communicate(timeout=60)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    out, _ = process.communicate()
                time.sleep(2)
                left = _procs_under(folder)
            document = json.loads((folder / "candidates.json").read_text())
            row = exstatus.read_status(folder, document)["candidates"][0]
            check("the scan was reached", marker.is_file(), out[-300:])
            check("after the run's stop, a scan with no process reads "
                  "stopped (gate 63)",
                  not left and row["stage"] == "stopped",
                  f"left {left}; stage {row['stage']}")
        finally:
            _kill_under(folder)


def test_a_wider_region_runs_only_the_new_scans():  # noqa: PLR0915
    print("\n#367: a wider region over a finished folder runs only the new "
          "scans, keeps the old saddles under the new ranks, and leaves a "
          "finished scan's recorded Candidate unchanged")
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _entries = _explore_folder(
            root, [{"rank": 1, "entry": _explore_entry(False),
                    "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
            None)
        wide = root / "wide.json"
        code, out, err = run_orcamon([
            "--root", str(folder), "--liveness", "mtime", "--no-cache",
            "propose", "partners/A", "partners/B", "--enumerate",
            "--out", str(wide)])
        document = json.loads(wide.read_text())
        if code != 0 or len(document["candidates"]) < 3:
            raise AssertionError(f"the widening fixture's propose exited {code}: "
                                 f"{(out + err)[:400]}")
        # The first run is a narrower region: Candidates 2 and 3 of the wide
        # proposal, renumbered 1 and 2. Rank 1's set therefore moves to rank 2
        # when the region widens.
        narrow = {**document,
                  "ceiling": 250.0, "solvent": None, "open_shell": False,
                  "candidates": [{**candidate, "rank": rank}
                                 for rank, candidate in enumerate(
                                     document["candidates"][1:3], 1)]}
        for partner in narrow["partners"]:
            partner["energy_kj"] = -20.0
        for candidate in narrow["candidates"]:
            candidate["screen"] = {"stable": True,
                                   "product_energy_kj": -40.0,
                                   "above_ceiling": None,
                                   "open_shell": False}
        (folder / "reference.json").write_text(json.dumps({
            "schema": 1, "energy_eh": -40.0 / 2625.4996, "partners": []}))
        (folder / "candidates.json").write_text(
            json.dumps(narrow, indent=1) + "\n")
        for rank in (1, 2):
            (folder / f"c{rank}").mkdir(parents=True, exist_ok=True)
            picked = run_orcamon([
                "--root", str(folder), "--liveness", "mtime", "--no-cache",
                "propose", "--pick", str(rank + 1), "--candidates", str(wide),
                "--out", str(folder / f"c{rank}" / "set.json")])
            if picked[0] != 0:
                raise AssertionError(f"the widening fixture's pick exited "
                                     f"{picked[0]}: {(picked[1] + picked[2])[:300]}")
        xtb_dock_job(folder / "dock", 1,
                      [(-41.0, bench_pair_at(2.0))])
        standins = bench_arm_standins(root)
        xtb = route_xtb(root)
        with _route_env(root, folder, root / "prepared"):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--cores", "1")
        check("the narrow folder screens", code == 0, f"{code} {out} {err}")
        with _route_env(root, folder, root / "prepared"):
            code, out, err = _route_plan_run(root, folder, standins, xtb)
        first = json.loads((folder / "plan.json").read_text())
        old_scan = next(explanning.scan_folder_name(scan) for scan in first["scans"]
                        if scan["answer"] == 1 and scan["kind"] == "one-bond")
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in first["scans"]}
        modes[old_scan] = "interior"
        prepared = _route_prepare(root, folder, first, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        check("the narrow run finds a saddle at its rank 1",
              code == 0
              and (folder / "scans" / old_scan / "saddle.json").is_file(),
              f"{code} {(out + err)[-300:]}")
        before_jobs = {path: path.stat().st_mtime_ns
                       for path in folder.rglob("job.out") if path.is_file()}
        # Widen: the full proposal, all screens already answered, then the
        # screen, the plan and the TS tier over the finished folder.
        for candidate in document["candidates"]:
            candidate["screen"] = {"stable": True,
                                   "product_energy_kj": -40.0,
                                   "above_ceiling": None,
                                   "open_shell": False}
        document["ceiling"] = 250.0
        document["solvent"] = None
        document["open_shell"] = False
        (folder / "candidates.json").write_text(
            json.dumps(document, indent=1) + "\n")
        with _route_env(root, folder, prepared, modes):
            code, out, err = explore_route(root, folder, "--screen", "--solvent",
                                      "none", "--cores", "1")
            code, plan_out, plan_err = _route_plan_run(root, folder, standins, xtb)
        second = json.loads((folder / "plan.json").read_text())
        old_keys = {explanning.scan_folder_name(scan) for scan in first["scans"]}
        fresh = [explanning.scan_folder_name(scan) for scan in second["scans"]
                 if explanning.scan_folder_name(scan) not in old_keys]
        modes = {explanning.scan_folder_name(scan): "last"
                 for scan in second["scans"]}
        prepared = _route_prepare(root, folder, second, modes)
        with _route_env(root, folder, prepared, modes):
            code, out, err = _route_ts(root, folder, standins, xtb)
        after_jobs = {path: path.stat().st_mtime_ns
                      for path in folder.rglob("job.out") if path.is_file()}
        restarted = [path for path, stamp in before_jobs.items()
                     if path.is_file() and after_jobs.get(path) != stamp]
        started = {path for path in after_jobs
                   if path not in before_jobs}
        table = (folder / "explore.md").read_text()
        answer = json.loads(
            (folder / "scans" / old_scan / "answer.json").read_text())
        check("the plan says how many scans are new", code == 0
              and f"new scans: {len(fresh)}" in plan_out,
              f"{plan_out[-400:]} {plan_err[-200:]}")
        check("the new scans are the jobs --ts started",
              len(started) == len(fresh), f"{len(started)} {len(fresh)} "
              f"{sorted(str(path.relative_to(folder)) for path in started)}")
        check("no old job starts again", not restarted,
              f"{[str(path.relative_to(folder)) for path in restarted]}")
        check("the old saddle is in the table under its new rank",
              f"scans/{old_scan}/full" in table
              and "| c2 |" in table, table[:800])
        check("a finished scan's recorded Candidate is unchanged",
              answer["answer"] == 1, f"{answer}")


def test_the_scan_reads_in_full_only_the_opened_and_running_jobs():
    print("\nthe scan: only the opened Job and the running one are read in full")
    import asyncio

    from orcamon.core import cache
    from orcamon.tui.app import MonitorApp

    async def drive(t):
        app = MonitorApp(t.root, liveness="test", notify_mode="off")
        async with app.run_test(size=(180, 50)) as pilot:
            await _settle(app, pilot)
            running = next(job for job in app.jobs if job.label == "scan_running")
            check("the running Job's cache entry is written", await _until(
                lambda: cache.entry_path(running.out_path).exists(), 10, pilot), "")
            opened = app.selected_label
            check("every row has a status fact",
                  all(app.jobs_list.status_fact(job.label) is not None
                      for job in app.jobs),
                  f"{[(j.label, app.jobs_list.status_fact(j.label)) for j in app.jobs]}")
            from orcamon.core import steer
            # A progress batch can land every fact before the pass writes this.
            check("the scan-cost file is written", await _until(
                lambda: steer.read_json(steer.scan_path()) is not None, 10, pilot), "")
            doc = steer.read_json(steer.scan_path())
            check("the scan-cost file's jobs are the Jobs read in full",
                  doc is not None
                  and {j["job"] for j in doc["jobs"]} <= {opened, "scan_running"}
                  and "scan_running" in {j["job"] for j in doc["jobs"]},
                  f"{doc if doc is None else doc.get('jobs')}")
            for job in app.jobs:
                if not _has_a_log(job):
                    continue
                entry = cache.entry_path(job.out_path)
                expected = job.label in (opened, "scan_running")
                check(f"{job.label} has a cache entry only if opened or running",
                      entry.exists() is expected,
                      f"opened={opened} running={job.label == 'scan_running'} "
                      f"entry={entry.exists()}")

    with _Tree() as t:
        # scan_running's log is the newest file, so the startup opening's
        # first pick is the Job the rule settles on; nothing else is read in
        # full. What the test asserts is unchanged.
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 10)
        asyncio.run(drive(t))

BLACK_BOX_TESTS = [
    'test_derive_writes_a_scan',
    'test_a_draft_scans_only_when_asked',
    'test_a_shared_pose_and_bond_is_one_scan',
    'test_breaking_bond_to_hydrogen_is_not_scanned',
    'test_charged_candidates_get_no_concerted_scan',
    'test_a_candidate_never_scanned_is_not_no_peak',
    'test_a_charged_proton_candidate_still_gets_proton_transfer_scans',
    'test_a_charged_candidate_reads_charged_no_concerted_nested_scan',
    'test_show_labels_an_xtb_scan_and_shows_its_steps',
    'test_show_shows_a_one_parameter_scan_distance_per_step',
    'test_show_shows_a_multi_parameter_scan_by_step_and_energy',
    'test_energies_shows_an_xtb_scan_profile',
    'test_lower_starts_drops_unstarted_scans',
    'test_a_narrower_region_drops_unstarted_scans',
]

SLOW_TESTS = []

TESTS = [
    "test_the_scan_reads_in_full_only_the_opened_and_running_jobs",
    "test_events_announce_changes_not_the_first_scan",
    "test_a_scan_keeps_the_folder_counts_current",
    "test_derive_writes_a_scan",
    "test_a_draft_scans_only_when_asked",
    "test_a_one_molecule_charge_free_candidate_gets_a_concerted_scan",
    "test_a_shared_pose_and_bond_is_one_scan",
    "test_breaking_bond_to_hydrogen_is_not_scanned",
    "test_charged_candidates_get_no_concerted_scan",
    "test_a_candidate_never_scanned_is_not_no_peak",
    "test_no_peak_counts_shared_scans",
    "test_a_proton_transfer_candidate_gets_proton_transfer_scans_not_a_concerted_scan",
    "test_a_charged_proton_candidate_still_gets_proton_transfer_scans",
    "test_the_proton_scan_input_holds_the_heavy_bond_and_scans_the_proton",
    "test_the_proton_scan_starts_from_the_nearest_one_bond_frame",
    "test_a_reacted_held_frame_falls_back_to_the_pose",
    "test_an_unfinished_scan_left_on_a_reacted_frame_restarts_from_the_pose",
    "test_a_reacted_peak_frame_is_refused_for_a_nested_scan",
    "test_a_held_frame_that_is_still_the_pose_is_used",
    "test_status_names_a_scan_that_fell_back",
    "test_proton_scans_run_after_the_one_bond_scans_they_read",
    "test_two_candidates_with_the_same_proton_transfer_share_a_scan",
    "test_a_nested_scan_runs_when_the_first_pass_finds_another_reaction",
    "test_a_nested_scan_that_finds_nothing_leaves_a_clear_no_hit",
    "test_a_nested_scan_is_skipped_for_one_changed_heavy_bond",
    "test_a_nested_scan_ranks_the_bond_with_no_peak_first",
    "test_a_nested_scan_does_not_run_under_no_irc",
    "test_a_finished_nested_scan_is_skipped_and_a_failed_one_retries",
    "test_a_charged_candidate_gets_no_nested_scan",
    "test_two_candidates_never_share_a_nested_folder",
    "test_a_dropped_candidate_does_not_read_nested_scan_waiting",
    "test_status_names_a_proton_transfer_scan_waiting",
    "test_status_names_a_nested_scan_waiting",
    "test_a_proton_transfer_scan_with_no_peak_reads_no_peak",
    "test_the_route_table_has_a_scan_column",
    "test_the_seed_set_names_the_scan_kind",
    "test_a_charged_candidate_reads_charged_no_concerted_nested_scan",
    "test_show_labels_an_xtb_scan_and_shows_its_steps",
    "test_show_shows_a_one_parameter_scan_distance_per_step",
    "test_show_shows_a_multi_parameter_scan_by_step_and_energy",
    "test_energies_shows_an_xtb_scan_profile",
    "test_the_scan_input_is_the_measured_one",
    "test_a_scan_peak_at_either_end_gives_no_guess",
    "test_a_ts_active_that_did_not_converge_hands_the_full_stage_the_scan_guess",
    "test_status_reads_nested_once",
    "test_a_wider_region_runs_only_the_new_scans",
    "test_lower_starts_drops_unstarted_scans",
    "test_a_narrower_region_drops_unstarted_scans",
    "test_a_shared_scan_with_a_peak_is_not_no_peak",
    "test_a_shared_scan_still_waiting_is_scans_waiting",
    "test_table_of_a_dropped_scan_with_a_gone_set",
    "test_a_stale_rank_set_shares_no_scan",
    "test_a_stopped_scan_does_not_read_running",
    "test_a_died_scan_reads_job_failed_while_the_route_runs_on",
    "test_an_xtb_scan_that_ended_in_error_reads_job_failed",
    "test_a_scan_killed_in_a_run_that_was_not_stopped_is_not_stopped",
    "test_a_crashed_route_leaves_unstarted_scans_waiting",
    "test_a_scan_the_run_stopped_does_not_read_running",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("ORCAMON_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
