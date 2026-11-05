"""More re-review reproductions for #358. Same command as review_358.py."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
from unittest import mock

import test_orcamon as t
from orcamon.core import explore
from review_358 import say, procs_in, kill_ours, RESULTS, ONE


def _status(folder):
    document = json.loads((folder / "candidates.json").read_text())
    return {r["rank"]: r for r in explore.read_status(folder, document)["candidates"]}


def _finish_scan(folder, name):
    scan = folder / "scans" / name / "scan"
    scan.mkdir(parents=True, exist_ok=True)
    (scan / "job.out").write_text("normal termination of xtb\n")


def test_a_shared_scan_with_a_peak_is_not_no_peak():
    """Gate 29. c2's bond 0-5 is also c1's, so the one-bond scan p1-0-5 answers
    c1. It peaks. c2's own concerted scan does not. `no peak` says none of its
    scans gave a guess."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        for scan in plan["scans"]:
            _finish_scan(folder, explore.scan_folder_name(scan))
        (folder / "scans" / "p1-0-5" / "ts-active").mkdir()
        rows = _status(folder)
        say("c2 does not read no peak when a scan of its own bond gave a guess",
            rows[2]["stage"] != "no peak",
            f"c2 {rows[2]['stage']}, scans {rows[2]['scans']}, guesses {rows[2]['guesses']}")


def test_a_shared_scan_still_waiting_is_scans_waiting():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        for scan in plan["scans"]:
            if explore.scan_folder_name(scan) != "p1-0-5":
                _finish_scan(folder, explore.scan_folder_name(scan))
        rows = _status(folder)
        say("c2 reads scans waiting while the shared scan of its bond has not run",
            rows[2]["stage"] == "scans waiting",
            f"c2 {rows[2]['stage']}, c1 {rows[1]['stage']}")


def test_a_charged_candidate_with_only_shared_scans_is_planned():
    """A charged Candidate has no concerted scan, so every scan it has can be
    a lower rank's. Gate 29's `not planned` is 'no scan was planned for it'."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False), "product": charged}],
            poses=[t._bench_pair_at(2.0)])
        print("      scans:", [(explore.scan_folder_name(s), s["answer"]) for s in plan["scans"]],
              "skipped", plan["charged_skipped"])
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        prepared = t._route_prepare(root, folder, plan, modes)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        rows = _status(folder)
        say("c2, its bond scanned with no peak, reads no peak",
            rows[2]["stage"] == "no peak",
            f"c2 {rows[2]['stage']}, scans {rows[2]['scans']}")


def test_a_guess_merged_into_another_candidates_saddle_is_not_gate_failed():
    """Two Candidates' scans reach one saddle, the common case the spec
    measured. c2's guess passed the gate and merged."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        two = next(explore.scan_folder_name(s) for s in plan["scans"] if s["answer"] == 2)
        one = next(explore.scan_folder_name(s) for s in plan["scans"] if s["answer"] == 1)
        modes[one] = modes[two] = "interior"
        full = {one: (-75.0, -460.0), two: (-75.0001, -460.5)}
        prepared = t._route_prepare(root, folder, plan, modes, full=full)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        saddles = explore.read_saddles(folder)
        print("      saddles:", [(s["scan"], s["energy_eh"]) for s in saddles],
              "gate passes:", sorted(p.parent.name for p in (folder / "scans").glob("*/pass.json")))
        rows = _status(folder)
        for row in rows.values():
            print("      ", row["rank"], row["stage"], row["guesses"], row["saddles"])
        loser = next(r for r in rows.values() if r["saddles"] == 0)
        say("the Candidate whose guess merged does not read gate failed",
            loser["stage"] != "gate failed", f"c{loser['rank']} {loser['stage']}")


def test_a_docking_that_times_out_is_not_a_clean_plan():
    """Gate 21: a guest that didn't finish gives a non-zero exit."""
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
                        "    time.sleep(60)\n"
                        "    sys.exit(0)\n"
                        + t._ROUTE_SCAN_XTB)
        slow.chmod(0o755)
        try:
            with mock.patch.object(explore, "STEP_TIMEOUT_S", 6):
                code, out, err = t._route_plan_run(root, folder, standins, slow)
            print("     ", code, repr((out + err)[-400:]))
            say("a docking that outlives its wait exits non-zero",
                code != 0, f"code {code}, plan.json {(folder / 'plan.json').is_file()}")
            with mock.patch.object(explore, "STEP_TIMEOUT_S", 6):
                code, out, err = t._route_ts(root, folder, standins, slow)
            print("     ", code, repr((out + err)[-400:]))
            say("--ts on it exits non-zero", code != 0, f"code {code}")
        finally:
            kill_ours(folder)


def test_a_lower_ceiling_on_ts_runs_the_old_scans():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        prepared = t._route_prepare(root, folder, plan, modes)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb,
                                         "--ceiling", "-500")
        print("     ", code, out.strip()[:300].replace("\n", " | "))
        ran = [p.parent.name for p in (folder / "scans").glob("*/scan/job.out")]
        say("--ts --ceiling below every Candidate runs no scan", not ran,
            f"{len(ran)} scans ran with 0 Candidates kept")


def test_charged_concerted_is_remembered_by_a_later_plan():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, plan, standins, xtb = t._route_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": charged}],
            poses=[t._bench_pair_at(2.0), t._bench_pair_at(2.2), t._bench_pair_at(2.4)])
        with t._route_env(root, folder, root / "prepared"):
            t._route_plan_run(root, folder, standins, xtb, "--charged-concerted")
            with_flag = json.loads((folder / "plan.json").read_text())
            code, out, err = t._route_plan_run(root, folder, standins, xtb,
                                               "--starts", "3")
            later = json.loads((folder / "plan.json").read_text())
        concerted = [s for s in later["scans"] if s["kind"] == "concerted"]
        print("     ", out.strip()[:300].replace("\n", " | "))
        say("a plan holding its concerted scans does not say it has none",
            not (concerted and later["charged_skipped"]),
            f"{len(concerted)} concerted scans planned, charged_skipped {later['charged_skipped']}")
        poses = {s["pose"] for s in later["scans"]}
        cposes = {s["pose"] for s in concerted}
        say("the wider plan gives the new pose its concerted scan too",
            poses == cposes, f"poses {sorted(poses)}, concerted at {sorted(cposes)}")


def test_the_second_plan_after_a_sigterm_resumes():
    """After SIGTERM the docking and its wait are left. What does the next
    `--plan` do while that docking still runs?"""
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
                        f"    open({str(root / 'docking')!r}, 'a').write('x')\n"
                        "    time.sleep(40)\n"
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
            process.communicate(timeout=30)
            print("      first code", process.returncode)
            done = subprocess.run(
                [sys.executable, "-c",
                 "import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))",
                 "--root", str(root), "--liveness", "mtime", "--no-cache",
                 "explore", str(folder), "--plan",
                 "--orca", str(standins["orca"]), "--xtb", str(slow),
                 "--crest", str(standins["crest"]), "--cores", "1"],
                capture_output=True, text=True, timeout=120)
            print("      second", done.returncode, (done.stdout + done.stderr)[-500:])
            say("the second --plan plans or says plainly why not",
                done.returncode != 0 or (folder / "plan.json").is_file(),
                f"code {done.returncode} plan {(folder / 'plan.json').is_file()}")
        finally:
            kill_ours(folder)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass


def test_point_reads_the_pinned_numbers():
    """`--point` reads the pool. dock_pool pins numbers; `geom --point` goes
    through paths.xtb_dock_poses, which numbers by energy."""
    import math
    gap = lambda atoms: round(math.dist(atoms[0][1:4], atoms[5][1:4]), 2)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=[t._bench_pair_at(2.0)])
        explore.dock_pool(folder / "dock")
        t._xtb_dock_job(folder / "dock", 2, [(-45.0, t._bench_pair_at(3.3))])
        pool = {pose.index: gap(pose.atoms) for pose in explore.dock_pool(folder / "dock")}
        code, doc, err = t._json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                  "geom", str(folder / "dock"), "--point", "1", "--json"])
        say("geom dock --point 1 is the pool's pose 1", gap(doc["atoms"]) == pool[1],
            f"pool pose 1 C-C {pool[1]}, geom --point 1 C-C {gap(doc['atoms'])}")


def test_poses_over_an_unfinished_docking():
    """Finding 16: a dead docking at --nfinal 15, then `--plan --poses 7`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}])
        standins = t._bench_arm_standins(root)
        marker = root / "die"
        marker.write_text("x")
        dying = t._dying_xtb(root, marker)
        code, out, err = t._route_plan_run(root, folder, standins, dying)
        marker.unlink()
        xtb = t._route_xtb(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb, "--poses", "7")
        line = (folder / "dock/g1/job.xtb").read_text().splitlines()[-1]
        say("--poses 7 is honoured or refused, not ignored",
            code != 0 or "--nfinal 7" in line or "--poses" in (out + err),
            f"code {code}; {line}; {(out + err)[:120]!r}")


def test_a_dead_crest_does_not_blame_the_xtb_build():
    """A CREST that dies, on the flexible-partner fixture, with a working
    xtb: the message should not say the docking needs another xtb."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root / "reaction"
        (folder / "partners").mkdir(parents=True)
        for smiles, name in (("OCc1ccccc1", "partners/A"), ("C", "partners/B")):
            written = t._new_smiles_job(folder, smiles, name)
            assert written[0] == 0, (name, written)
        proposed = t._propose_enumerate(folder, "--atoms", "a0", "b0", out="candidates.json")
        assert proposed[0] == 0, proposed
        screen = t._screen_standin(root, {})
        with t._screen_env(root):
            code, out, err = t._explore(root, folder, "--screen", "--solvent", "none",
                                        "--xtb", str(screen), "--cores", "1")
        assert code == 0, (out, err)
        document = json.loads((folder / "candidates.json").read_text())
        document["ceiling"] = 250.0
        for candidate in document["candidates"]:
            candidate["screen"]["above_ceiling"] = None
            candidate["screen"]["product_energy_kj"] = -40.0
        (folder / "candidates.json").write_text(json.dumps(document, indent=1))
        crest = root / "dying-crest"
        crest.write_text("#!/bin/sh\n"
                         "if [ \"$1\" = \"--version\" ]; then\n"
                         "  echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                         "  echo '        Version 3.0.2'\n  exit 0\nfi\n"
                         "echo 'Conformer-Rotamer Ensemble Sampling Tool'\n"
                         "sleep 5\necho boom\nexit 1\n")
        crest.chmod(0o755)
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._explore(root, folder, "--plan",
                                        "--orca", str(standins["orca"]), "--xtb", str(xtb),
                                        "--crest", str(crest), "--cores", "1")
        text = (out + err).strip()
        print("     ", code, text[-420:])
        say("a dead CREST does not read as a wrong xtb build",
            "PR #1089" not in text, f"code {code}")


def main():
    names = sys.argv[1:] or [n for n in globals() if n.startswith("test_")]
    for name in names:
        print(f"\n== {name}")
        globals()[name]()
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)} ok, {len(bad)} bad")


if __name__ == "__main__":
    main()
