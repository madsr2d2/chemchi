"""Accessory scan jobs that are not the exploration route's: a draft from
a scan template, show and energies on an xtb scan, and the TUI's scan
costs."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import (
    _ERROR_OUT,
    _OPT_FREQ,
    _Tree,
    _age_tree,
    _has_a_log,
    _scan,
    _settle,
    _stamp,
    _until,
    _water_job,
    run_json,
    run_chemchi,
)
def test_the_scan_reads_in_full_only_the_opened_and_running_jobs():
    print("\nthe scan: only the opened Job and the running one are read in full")
    import asyncio

    from chemchi.core import cache
    from chemchi.tui.app import MonitorApp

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
            from chemchi.core import steer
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


def test_events_announce_changes_not_the_first_scan():
    print("\nevents: a change is announced, the first sighting is not")
    from dataclasses import replace
    from chemchi.core.events import events
    from chemchi.core.report import JobReport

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
          "re-colours it")
    import asyncio
    import shutil
    import tempfile
    import time as _time
    from pathlib import Path

    from chemchi.tui.app import MonitorApp, theme_palette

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
                  "",
                  "dir:group/one" in keys() and status("dir:group/one") == ""
                  and status("dir:group") == "",
                  f"{keys()} {status('dir:group/one')!r} "
                  f"{status('dir:group')!r}")

            await pilot.press("W")
            await pilot.pause(0.2)
            check("a closed folder whose jobs are all finished shows nothing",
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
            check("a theme change re-colours the folder counts too",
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

        code, out, err = run_chemchi([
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

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "5",
            "--scan-from", "1.2", "--no-focus", "--draft", str(root / "s4")])
        check("--scan-from sets the start",
              code == 0 and "    B 0 1 = 1.2, 2, 5" in (root / "s4" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "hess", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s5")])
        hess_input = (root / "s5" / "job.inp").read_text()
        check("a scan removes Calc_Hess and Recalc_Hess and says which",
              code == 0
              and "removed    Calc_Hess true, Recalc_Hess 5: a relaxed scan is driven by "
                  "the model Hessian" in out
              and "Calc_Hess" not in hess_input and "Recalc_Hess" not in hess_input,
              f"{code} {out!r} {err!r} {hess_input!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-distance", "0", "9", "2", "5",
            "--no-focus", "--draft", str(root / "s6")])
        check("an atom past the geometry is refused before anything is written",
              code == 2 and "atom 9 is out of range: the geometry has 3 atoms (0-2)" in err
              and not (root / "s6").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-from", "1.2",
            "--no-focus", "--draft", str(root / "s7")])
        check("--scan-from without a --scan-* is refused",
              code == 2 and "--scan-from works with" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--crest", "ancopt", "--method", "gfn2",
            "--scan-distance", "0", "1", "2", "5", "--no-focus",
            "--draft", str(root / "s8")])
        check("a scan with --crest is refused",
              code == 2 and "--scan-distance" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--no-focus", "--draft", str(root / "s9")])
        check("a ! line with no optimizer is refused and nothing is written",
              code == 2 and "a relaxed scan needs an optimization on the ! line" in err
              and not (root / "s9").exists(),
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "freq", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! B97-3c Opt", "--no-focus", "--draft", str(root / "s10")])
        check("--keywords with an optimizer lets the frequency job be scanned",
              code == 0 and "removed    Calc_Hess true:" in out,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-distance", "0", "1", "2.0", "1",
            "--no-focus", "--draft", str(root / "s11")])
        check("N of 1 (one point) is refused",
              code == 2 and "a scan needs N of at least 2" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-distance", "0", "x", "2.0", "5",
            "--no-focus", "--draft", str(root / "s12")])
        check("a non-numeric atom is refused with the flag named",
              code == 2 and "--scan-distance: the atoms and N are whole numbers" in err,
              f"{code} {(out + err)!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "water", "--scan-angle", "1", "0", "2", "62", "13",
            "--no-focus", "--draft", str(root / "s13")])
        check("--scan-angle writes the measured angle",
              code == 0 and "    A 1 0 2 = 104.4703, 62, 13"
                  in (root / "s13" / "job.inp").read_text(),
              f"{code} {(out + err)!r}")


def test_a_draft_scans_only_when_asked():
    print("\nderive from a scan job: a draft scans only when a --scan-* asks")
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

        code, out, err = run_chemchi([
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

        code, out, err = run_chemchi([
            *argv, "derive", "plain", "--no-focus", "--draft", str(root / "no_flags")])
        check("with no --keywords and no --step the Scan still goes, and is said so",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan") for line in
                          (root / "no_flags" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "opener", "--step", "3", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "op")])
        check("the `%geom Scan` opener form goes whole, leaving no %geom at all",
              code == 0 and "%geom" not in (root / "op" / "job.inp").read_text()
              and DROPPED in out, f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "edit", "scan", "--set-distance", "0", "1", "1.10",
            "--draft", str(root / "ed"), "--no-focus"])
        check("edit --draft gets the rule through the shared writer",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "ed" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "plain", "--like", "scan", "--keywords", "! XTB Opt",
            "--no-focus", "--draft", str(root / "like")])
        check("--like takes the template's input and still drops its Scan block",
              code == 0 and DROPPED in out
              and not any(line.strip().startswith("Scan")
                          for line in (root / "like" / "job.inp").read_text().splitlines()),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "scan", "--scan-distance", "0", "1", "2.0", "5",
            "--keywords", "! XTB Opt", "--no-focus", "--draft", str(root / "rescan")])
        written = (root / "rescan" / "job.inp").read_text()
        check("a --scan-* replaces the Scan and prints no dropped-Scan line",
              code == 0 and DROPPED not in out and "    B 0 1 = 0.96, 2, 5\n" in written,
              f"{code} {out!r} {err!r} {written!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "scan", "--step", "3", "--replace", "--yes",
            "--keywords", "! XTB Opt", "--no-focus"])
        check("--replace keeps the job's own Scan block and prints no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "    B 0 1 = 1.0, 2.0, 3\n" in (root / "scan" / "job.inp").read_text(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([
            *argv, "derive", "scan", "--step", "3", "--single-point",
            "--keywords", "! XTB Freq", "--no-focus", "--draft", str(root / "sp")])
        check("--single-point prints its own line and no dropped-Scan line",
              code == 0 and DROPPED not in out
              and "single point: the %geom, %irc and %neb blocks were dropped" in out,
              f"{code} {out!r} {err!r}")


def test_show_labels_an_xtb_scan_and_shows_its_steps():
    print("\n#422: show labels an xtb RELAXED SCAN and shows step i/N")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _xtb_scan_folder(root)
        args = ["--root", str(root), "--liveness", "mtime", "--no-cache"]
        code, out, err = run_chemchi([*args, "show", "scan-job"])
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
        code, out, err = run_chemchi([*args, "show", "scan-job"])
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
        code, out, err = run_chemchi([*args, "energies", "scan-job"])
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
        code, out, err = run_chemchi([*args, "energies", "scan-job"])
        check("the text is a scan profile, not a cycle table",
              code == 0 and "step" in out and "cycle" not in out,
              f"{code} {out[:500]}")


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

BLACK_BOX_TESTS = [
    "test_derive_writes_a_scan",
    "test_a_draft_scans_only_when_asked",
    "test_show_labels_an_xtb_scan_and_shows_its_steps",
    "test_show_shows_a_one_parameter_scan_distance_per_step",
    "test_show_shows_a_multi_parameter_scan_by_step_and_energy",
    "test_energies_shows_an_xtb_scan_profile",
]

SLOW_TESTS = []

TESTS = [
    "test_the_scan_reads_in_full_only_the_opened_and_running_jobs",
    "test_events_announce_changes_not_the_first_scan",
    "test_a_scan_keeps_the_folder_counts_current",
    "test_derive_writes_a_scan",
    "test_a_draft_scans_only_when_asked",
    "test_show_labels_an_xtb_scan_and_shows_its_steps",
    "test_show_shows_a_one_parameter_scan_distance_per_step",
    "test_show_shows_a_multi_parameter_scan_by_step_and_energy",
    "test_energies_shows_an_xtb_scan_profile",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
