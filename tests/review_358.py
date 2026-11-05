"""Re-review reproductions for #358, on the suite's route fixtures.

Run one by name, from the worktree:

  S=<a scratch folder>
  PYTHONPATH=$PWD/src:$PWD/tests HERDR_ENV=0 XDG_CACHE_HOME=$S/xdg/cache \
    XDG_STATE_HOME=$S/xdg/state XDG_CONFIG_HOME=$S/xdg/config TMPDIR=$S/tmp \
    ~/dev/orcamon/.venv/bin/python tests/review_358.py NAME
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import test_orcamon as t
from orcamon.core import explore

ONE = {"smiles": "CC", "charge": 0, "unpaired": 0}
RESULTS = []


def say(name, ok, detail=""):
    RESULTS.append((name, ok))
    print(f"[{'ok ' if ok else 'BAD'}] {name}"
          + (f"\n      {detail}" if detail else ""))


def procs_in(folder):
    """Every process whose working directory is under `folder`: ours by
    construction, since `folder` is a fresh temporary tree."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cwd = os.readlink(entry / "cwd")
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode()
        except OSError:
            continue
        if cwd.startswith(str(folder)):
            found.append((int(entry.name), cwd, cmd))
    return found


def kill_ours(folder):
    for pid, _cwd, _cmd in procs_in(folder):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def test_sigterm_leaves_the_orca_job_running():
    """#376: 'Stopped jobs stop'. The stand-in ORCA sleeps 1 h as the test's
    does; look for it after the command has ended."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        name = explore.scan_folder_name(plan["scans"][0])
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        modes[name] = "interior"
        prepared = t._route_prepare(root, folder, plan, modes)
        try:
            with t._route_env(root, folder, prepared, modes):
                marker = root / "orca-sleep.marker"
                env = {**os.environ, "ORCAMON_TEST_SLEEP": "1",
                       "ORCAMON_TEST_SLEEP_MARKER": str(marker)}
                process = t._start_route(root, folder, standins, xtb, env)
                job = folder / "scans" / name / "ts-active" / "job.inp"
                deadline = time.time() + 120
                while time.time() < deadline and not (job.is_file() and marker.is_file()):
                    time.sleep(0.2)
                time.sleep(0.5)
                process.terminate()
                out = process.communicate(timeout=40)[0]
                time.sleep(3)
                left = [p for p in procs_in(folder) if "orca" in p[2]]
                say("the command ended 130", process.returncode == 130,
                    f"{process.returncode}")
                say("no ORCA job of the run is left running", not left, f"{left}")
                show = subprocess.run(
                    [sys.executable, "-c",
                     "import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))",
                     "--root", str(root), "--liveness", "mtime", "--no-cache",
                     "show", str(folder / "scans" / name / "ts-active")],
                    capture_output=True, text=True)
                print("      show:", show.stdout[:200].replace("\n", " | "))
        finally:
            kill_ours(folder)


def test_sigterm_during_plan_leaves_no_wait():
    """A stop during `--plan`'s docking: `run_route`'s handler isn't installed
    yet, so what happens to the `orcamon wait` child?"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}])
        standins = t._bench_arm_standins(root)
        slow = root / "slow-xtb"
        slow.write_text(f"#!{sys.executable}\n"
                        "import sys, time\n"
                        "if 'dock' in sys.argv[1:]:\n"
                        "    print('   * xtb-docking algorithm 6.7.1', flush=True)\n"
                        f"    open({str(root / 'docking')!r}, 'w').write('x')\n"
                        "    time.sleep(120)\n"
                        "    sys.exit(0)\n"
                        + t._ROUTE_SCAN_XTB)
        slow.chmod(0o755)
        process = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))",
             "--root", str(root), "--liveness", "mtime", "--no-cache",
             "explore", str(folder), "--plan",
             "--orca", str(standins["orca"]), "--xtb", str(slow),
             "--crest", str(standins["crest"]), "--cores", "1"],
            start_new_session=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.time() + 60
            while time.time() < deadline and not (root / "docking").exists():
                time.sleep(0.2)
            time.sleep(4)
            process.terminate()
            try:
                out = process.communicate(timeout=30)[0]
            except subprocess.TimeoutExpired:
                out = "<still running>"
            time.sleep(2)
            left = procs_in(folder)
            say("--plan ended on SIGTERM", process.returncode is not None,
                f"code {process.returncode} {out[-200:]}")
            say("no process of the run is left",
                not left, "\n      ".join(str(p) for p in left))
        finally:
            kill_ours(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_ts_active_death_with_a_gate_failure_reads_gate_failed():
    """TS-active isn't a gate: it died, the full OptTS converged and failed
    the gate. The spec's stage is `gate failed`, and gate 29's `job failed`
    is 'every guess's jobs died'."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        name = explore.scan_folder_name(plan["scans"][0])
        for item in plan["scans"]:
            scan = folder / "scans" / explore.scan_folder_name(item) / "scan"
            scan.mkdir(parents=True, exist_ok=True)
            (scan / "job.out").write_text("normal termination of xtb\n")
        active = folder / "scans" / name / "ts-active"
        full = folder / "scans" / name / "full"
        active.mkdir(parents=True)
        full.mkdir(parents=True)
        (active / "job.out").write_text("ORCA finished by error termination in GEOM\n")
        (full / "job.out").write_text("****ORCA TERMINATED NORMALLY****\n")
        document = json.loads((folder / "candidates.json").read_text())
        rows = {r["rank"]: r["stage"]
                for r in explore.read_status(folder, document)["candidates"]}
        say("a finished full OptTS that failed the gate reads gate failed",
            rows[1] == "gate failed", f"{rows}")


def test_a_running_optts_is_not_job_failed():
    """`--status` while `--ts` runs: the job's output has no termination line
    yet because it is still going."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, _standins, _xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        name = explore.scan_folder_name(plan["scans"][0])
        for item in plan["scans"]:
            scan = folder / "scans" / explore.scan_folder_name(item) / "scan"
            scan.mkdir(parents=True, exist_ok=True)
            (scan / "job.out").write_text("normal termination of xtb\n")
        active = folder / "scans" / name / "ts-active"
        active.mkdir(parents=True)
        (active / "job.out").write_text("GEOMETRY OPTIMIZATION CYCLE 3\n")
        document = json.loads((folder / "candidates.json").read_text())
        rows = {r["rank"]: r["stage"]
                for r in explore.read_status(folder, document)["candidates"]}
        say("an OptTS with output still growing does not read job failed",
            rows[1] != "job failed", f"{rows}")


def test_lowering_the_ceiling_narrows_the_plan():
    """Story 2 and gate 22: the counts are shown so the run can be narrowed.
    A lower --ceiling or fewer --starts before any scan ran should plan less."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0), t._bench_pair_at(2.3), t._bench_pair_at(2.6)]
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE}],
            poses=poses)
        with t._route_env(root, folder, root / "prepared"):
            code, out, err = t._route_plan_run(root, folder, standins, xtb,
                                               "--starts", "3")
            big = json.loads((folder / "plan.json").read_text())
            code, out, err = t._route_plan_run(root, folder, standins, xtb,
                                               "--starts", "1")
            small = json.loads((folder / "plan.json").read_text())
            print("      ", out.strip()[:200])
            code2, out2, err2 = t._route_plan_run(root, folder, standins, xtb,
                                                  "--ceiling", "-500")
            low = json.loads((folder / "plan.json").read_text())
            print("      ", out2.strip()[:200])
            document = json.loads((folder / "candidates.json").read_text())
            kept = explore.chosen(document, -500.0, False,
                                  explore.read_reference(folder))
        say("--starts 1 before any scan plans fewer scans than --starts 3",
            len(small["scans"]) < len(big["scans"]),
            f"{len(big['scans'])} -> {len(small['scans'])}")
        say("a ceiling no Candidate is under plans no scan",
            kept or not low["scans"],
            f"kept {len(kept)}, scans still planned {len(low['scans'])}")


def test_a_gone_candidate_is_not_answered_by_its_old_rank():
    """A re-`propose` drops a Candidate; the rank its finished scan recorded
    now names another one, and `_answering_candidate` falls back to it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entries = [{"rank": 1, "entry": t._explore_entry(True), "product": ONE}]
        folder, plan, standins, xtb = t._route_folder(
            root, entries, poses=[t._bench_pair_at(2.0)])
        scan = plan["scans"][0]
        name = explore.scan_folder_name(scan)
        document = json.loads((folder / "candidates.json").read_text())
        recorded_set = document["candidates"][0]["changes"]
        # The folder as a re-propose leaves it: rank 1 is now another set.
        other = json.loads(json.dumps(document["candidates"][0]))
        other["changes"] = [{"bond": [0, 1], "kind": "forming"}]
        document["candidates"] = [other]
        tree = folder / "scans" / name
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "answer.json").write_text(json.dumps(
            {"answer": 1, "atoms": scan["atoms"], "changes": scan["changes"],
             "set": recorded_set}))
        found = explore._answering_candidate(folder, document,
                                             {"scan": name, "answer": 1})
        rank = explore.scan_answer_rank(folder, document, scan)
        say("a saddle whose set has gone answers to no Candidate",
            found is None and rank != 1,
            f"_answering_candidate -> c{found and found['rank']}, "
            f"scan_answer_rank -> c{rank}")


def main():
    names = sys.argv[1:] or [n for n in globals() if n.startswith("test_")]
    for name in names:
        print(f"\n== {name}")
        globals()[name]()
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)} ok, {len(bad)} bad")


if __name__ == "__main__":
    main()
