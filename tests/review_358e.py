"""Fourth review's reproductions for #358 / #380. Run from the worktree:

S=<a scratch folder>; PYTHONPATH=$PWD/src:$PWD/tests:$S \
HERDR_ENV=0 XDG_CACHE_HOME=$S/xdg/cache XDG_STATE_HOME=$S/xdg/state \
XDG_CONFIG_HOME=$S/xdg/config TMPDIR=$S/tmp timeout -k 5 300 \
~/dev/orcamon/.venv/bin/python -u tests/review_358e.py NAME
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import test_orcamon as T
from test_orcamon import check, FAILURES


def _one_candidate(root):
    return T._route_folder(
        root, [{"rank": 1, "entry": T._explore_entry(False),
                "product": {"smiles": "CC", "charge": 0, "unpaired": 0}}],
        poses=[T._bench_pair_at(2.0)])


def test_a_stopped_scan_does_not_read_running():
    """Gate 52 on a scan: the route's SIGTERM ends `run_child`, whose partial
    output is then written to scan/job.out with no termination line and no
    error line. No process is left."""
    from orcamon.core import explore
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        for scan in plan["scans"]:
            job = folder / "scans" / explore.scan_folder_name(scan) / "scan"
            job.mkdir(parents=True, exist_ok=True)
            (job / "job.out").write_text(
                "      -----------------------------------------------------------\n"
                "     |                   =====================                   |\n"
                "     |                           x T B                           |\n"
                " CYCLE    1\n")
            os.utime(job / "job.out", (1, 1))
        document = json.loads((folder / "candidates.json").read_text())
        row = explore.read_status(folder, document)["candidates"][0]
        check("a stopped or killed scan, no process, does not read running",
              row["stage"] != "running", f"stage {row['stage']}")


def test_a_scan_the_run_stopped_does_not_read_running():
    """The same through the route: `--ts` is SIGTERMed while its only scan
    runs. No process is left; `--status` reads the Candidate's stage."""
    import signal
    import subprocess
    import time
    from orcamon.core import explore
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = _one_candidate(root)
        modes = {explore.scan_folder_name(scan): "last" for scan in plan["scans"]}
        prepared = T._route_prepare(root, folder, plan, modes)
        hang = explore.scan_folder_name(plan["scans"][-1])
        print("scans", [explore.scan_folder_name(s) for s in plan["scans"]], "hang", hang)
        marker = root / "scan-hang.marker"
        src = Path(T.__file__).resolve().parents[1] / "src"
        try:
            with T._route_env(root, folder, prepared, modes, hang=hang):
                process = subprocess.Popen(
                    [sys.executable, "-c",
                     "import sys; from orcamon.cli import main; "
                     "sys.exit(main(sys.argv[1:]))",
                     "--root", str(root), "--no-cache",
                     "explore", str(folder), "--ts",
                     "--orca", str(standins["orca"]), "--xtb", str(xtb),
                     "--crest", str(standins["crest"]), "--cores", "1"],
                    env={**os.environ, "PYTHONPATH": str(src), "HERDR_ENV": "0"},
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
                left = T._procs_under(folder)
            document = json.loads((folder / "candidates.json").read_text())
            row = explore.read_status(folder, document)["candidates"][0]
            out_file = folder / "scans" / hang / "scan" / "job.out"
            print("exit", process.returncode, "left", left, "stage", row["stage"])
            print("scan job.out:", out_file.is_file(),
                  repr(out_file.read_text()[:80]) if out_file.is_file() else "")
            check("the scan was reached", marker.is_file(), out[-300:])
            check("after the run's stop, a scan with no process does not "
                  "read running (gate 52)",
                  not left and row["stage"] != "running",
                  f"left {left}; stage {row['stage']}")
        finally:
            T._kill_under(folder)


def test_a_guess_waiting_for_its_full_optts_is_not_gate_failed():
    """TS-active finished; the full OptTS has no output yet (the route is
    between the two, or was stopped there). Before #380 this read
    `running`."""
    from orcamon.core import explore
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _s, _x = _one_candidate(root)
        for scan in plan["scans"]:
            name = explore.scan_folder_name(scan)
            (folder / "scans" / name / "scan").mkdir(parents=True, exist_ok=True)
            (folder / "scans" / name / "scan" / "job.out").write_text(
                "normal termination of xtb\n")
            (folder / "scans" / name / "ts-active").mkdir(exist_ok=True)
            (folder / "scans" / name / "ts-active" / "job.out").write_text(
                "                             ****ORCA TERMINATED NORMALLY****\n")
            (folder / "scans" / name / "full").mkdir(exist_ok=True)
            (folder / "scans" / name / "full" / "job.inp").write_text("! OptTS\n")
        document = json.loads((folder / "candidates.json").read_text())
        row = explore.read_status(folder, document)["candidates"][0]
        check("a guess whose full OptTS has not started is not gate failed",
              row["stage"] != "gate failed", f"stage {row['stage']}")


def test_a_lower_cap_keeps_the_finished_docking_a_plan_rests_on():
    """--plan --conformers 2 finishes (plan.json, pinned pool.json); a later
    --plan --conformers 4 dies in its added jobs; then --plan --conformers 3,
    lower than the stored 4, deletes the whole docking, finished jobs and
    pool.json included, though plan.json's scans name its poses."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = T._plan_two_flexible(root)
        standins = T._bench_arm_standins(root)
        marker = root / "die"
        dying = T._dying_xtb(root, marker)
        with T._route_env(root, folder, root / "prepared"):
            first = T._route_plan_run(root, folder, standins, dying,
                                      "--conformers", "2")
            g1 = folder / "dock" / "g1" / "job.out"
            pool_before = (folder / "dock" / "pool.json").read_text() \
                if (folder / "dock" / "pool.json").is_file() else None
            ino_before = g1.stat().st_ino if g1.is_file() else None
            marker.write_text("x")
            second = T._route_plan_run(root, folder, standins, dying,
                                       "--conformers", "4")
            marker.unlink()
            jobs_mid = T._plan_job_names(folder)
            third = T._route_plan_run(root, folder, standins, dying,
                                      "--conformers", "3")
            ino_after = g1.stat().st_ino if g1.is_file() else None
            pool_after = (folder / "dock" / "pool.json").read_text() \
                if (folder / "dock" / "pool.json").is_file() else None
        print("exits", first[0], second[0], third[0])
        print("jobs after the dead plan", jobs_mid)
        print("g1 inode before/after", ino_before, ino_after)
        print("pool.json same:", pool_before == pool_after)
        print((third[1] + third[2])[-400:])
        check("the first plan finished and pinned its pool",
              first[0] == 0 and pool_before is not None,
              f"{first[0]} {(first[1] + first[2])[-300:]}")
        check("the dead plan left unfinished added jobs", second[0] != 0,
              f"{second[0]}")
        check("a lower cap keeps the finished g1 the plan rests on",
              ino_before is not None and ino_before == ino_after,
              f"{ino_before} -> {ino_after}")


def test_a_stale_rank_set_is_not_barrierless():
    """Finding 12's stale `c2/set.json` (c1's set, left by an earlier
    numbering) with a docked pose that shows c1's product: the new c2, whose
    own changes differ, reads `barrierless, product reached` from the stale
    file, though `_candidate_bonds` now refuses that file."""
    from orcamon.core import explore
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _plan, _s, _x = _one_candidate(root)
        document = json.loads((folder / "candidates.json").read_text())
        base = document["candidates"][0]
        new = {**json.loads(json.dumps(base)), "rank": 2,
               "changes": [{"kind": "formed", "atoms": [["A", 9], ["B", 9]]}]}
        new["screen"] = {**(new.get("screen") or {}), "above_ceiling": True}
        document["candidates"].append(new)
        (folder / "c2").mkdir(exist_ok=True)
        (folder / "c2" / "set.json").write_text(
            (folder / "c1" / "set.json").read_text())
        (folder / "candidates.json").write_text(json.dumps(document))
        reacted = folder / "dock" / "g1"
        (reacted / "job.out").write_text("normal termination of xtb\n")
        atoms = list(T._bench_pair_atoms(1.30))
        (reacted / "final_structures.xyz").write_text(
            f"{len(atoms)}\n-41.0000000000\n"
            + "".join(f"{element} {x:.8f} {y:.8f} {z:.8f}\n"
                      for element, x, y, z in atoms))
        rows = {row["rank"]: row for row in
                explore.read_status(folder, document)["candidates"]}
        print("c1", rows[1]["stage"], "c2", rows[2]["stage"], rows[2]["scans"])
        check("c1 reads barrierless from its own set (control)",
              rows[1]["stage"] == "barrierless, product reached",
              rows[1]["stage"])
        check("a stale set does not make c2 barrierless",
              rows[2]["stage"] != "barrierless, product reached",
              f"c2 stage {rows[2]['stage']}")


if __name__ == "__main__":
    names = sys.argv[1:] or [n for n in dict(globals()) if n.startswith("test_")]
    for name in names:
        globals()[name]()
    print(f"{len(FAILURES)} failure(s)")
