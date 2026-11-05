"""Review reproductions for #358, on the suite's route fixtures.

Run one by name, from the worktree:

  S=<a scratch folder>
  PYTHONPATH=$PWD/src:$PWD/tests HERDR_ENV=0 XDG_CACHE_HOME=$S/xdg/cache \
    XDG_STATE_HOME=$S/xdg/state XDG_CONFIG_HOME=$S/xdg/config \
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

SRC = Path(t.__file__).resolve().parents[1] / "src"
ONE = {"smiles": "CC", "charge": 0, "unpaired": 0}
RESULTS = []


def say(name, ok, detail=""):
    RESULTS.append((name, ok))
    print(f"[{'ok ' if ok else 'BAD'}] {name}" + (f"\n      {detail}" if detail else ""))


def routed(root, entries=None, poses=None):
    entries = entries or [{"rank": 1, "entry": t._explore_entry(False),
                           "product": ONE}]
    poses = poses or [t._bench_pair_at(2.0)]
    return t._route_folder(root, entries, poses)


def first_interior(root, folder, plan):
    name = explore.scan_folder_name(plan["scans"][0])
    modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
    modes[name] = "interior"
    prepared = t._route_prepare(root, folder, plan, modes)
    return name, modes, prepared


def test_irc_input_quotes_the_hessian():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        text = (folder / "scans" / name / "irc" / "job.inp").read_text()
        print(text)
        say("the IRC input holds the pinned quoted Hess_Filename",
            'Hess_Filename "../full/job.hess"' in text, text)


def test_table_reads_the_minimised_ends():
    """The spec: each end is minimised before its bond graph is read. The
    minimised B end here relaxes back to the partners, so no bond changes; the
    raw IRC end has the C-C bond."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        irc = prepared / "scans" / name / "irc"
        for side in "FB":
            (irc / f"min{side}.xtbopt.xyz").write_text(
                explore.scan_xyz(t._bench_pair_atoms(2.10),
                                 "energy: -20.0 gnorm: 0.001"))
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        record = json.loads((folder / "scans" / name / "saddle.json").read_text())
        table = (folder / "explore.md").read_text()
        print("saddle.json reaction:", record["reaction"])
        print("saddle.json ends:", record["ends"])
        print(table[:900])
        say("saddle.json, read from the minimised ends, shows no change",
            record["reaction"] == {"formed": [], "broken": []}, str(record["reaction"]))
        say("the table agrees with the minimised ends",
            "No reaction was found." in table,
            "the Reactions section lists a C-C change the minimised ends do "
            "not hold: " + next((l for l in table.splitlines() if l.startswith("### ")), ""))


def test_hit_is_the_answering_candidates_set():
    """A saddle c1 prompted whose IRC shows c2's reaction: not c1's set."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, entries = t._explore_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True, "c1"), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False, "c2"), "product": ONE}],
            None)
        document = json.loads((folder / "candidates.json").read_text())
        print([c["changes"] for c in document["candidates"]])
        record = t._route_saddle(folder, "p1-0-5", t._bench_pair_atoms(2.10),
                                 t._bench_pair_atoms(1.40))
        print("answer", record["answer"])
        marks = explore.route_marks(folder, document, record)
        say("a saddle answering to c1 that shows c2's reaction is not a hit",
            marks["hit"] is False, f"hit={marks['hit']}")


def test_no_irc_then_ts_runs_the_irc():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb, "--no-irc")
            first = json.loads((folder / "scans" / name / "saddle.json").read_text())
            code2, out2, err2 = t._route_ts(root, folder, standins, xtb)
        second = json.loads((folder / "scans" / name / "saddle.json").read_text())
        print(code, first["verified"], code2, second["verified"], out2[-300:])
        say("after --no-irc, a plain --ts runs the IRC",
            (folder / "scans" / name / "irc" / "job.out").is_file()
            and second["verified"] is True,
            f"irc ran: {(folder / 'scans' / name / 'irc' / 'job.out').is_file()}, "
            f"verified: {second['verified']}")


def test_ts_then_no_irc_keeps_the_verified_saddle():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            t._route_ts(root, folder, standins, xtb)
            first = json.loads((folder / "scans" / name / "saddle.json").read_text())
            t._route_ts(root, folder, standins, xtb, "--no-irc")
        second = json.loads((folder / "scans" / name / "saddle.json").read_text())
        say("a later --no-irc leaves a verified saddle verified",
            first["verified"] is True and second["verified"] is True,
            f"before {first['verified']}, after {second['verified']}, "
            f"reaction after {second['reaction']}")


def test_status_before_a_plan_prints():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}])
        code, out, err = t._explore(root, folder, "--status")
        print(code, out[-500:], err[-800:])
        say("text --status on a screened folder with no plan works",
            code == 0, f"exit {code}: {err.strip().splitlines()[-1] if err.strip() else ''}")
        code, doc, err = t._json(["--root", str(root), "--liveness", "mtime",
                                  "--no-cache", "explore", str(folder), "--status"])
        say("--status --json on the same folder works", code == 0, f"exit {code} {err[-200:]}")


def test_stored_starts_reach_the_plan():
    """propose --starts N, or an earlier --ts --starts N, is stored; the plan
    must read it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0 + 0.1 * i) for i in range(4)]
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=poses)
        document = json.loads((folder / "candidates.json").read_text())
        document["starts"] = 3
        (folder / "candidates.json").write_text(json.dumps(document))
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb)
        plan = json.loads((folder / "plan.json").read_text())
        used = sorted({scan["pose"] for scan in plan["scans"]})
        print(out, plan["starts"], used)
        say("a stored starts of 3 gives 3 poses", len(used) == 3,
            f"poses {used}, plan starts {plan['starts']}")


def test_ts_starts_on_a_planned_folder():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0 + 0.1 * i) for i in range(4)]
        folder, plan, standins, xtb = routed(root, poses=poses)
        before = len(plan["scans"])
        with t._route_env(root, folder, root / "prepared"):
            code, out, err = t._route_ts(root, folder, standins, xtb, "--starts", "4")
        after = json.loads((folder / "plan.json").read_text())
        stored = json.loads((folder / "candidates.json").read_text())["starts"]
        print(code, out, err[-200:])
        say("--ts --starts 4 widens or refuses", code != 0 or len(after["scans"]) > before,
            f"exit {code}, scans {before} -> {len(after['scans'])}, stored starts {stored}")


def _dying_xtb(root, marker):
    """The route's stand-in xtb, except that `dock` dies by SIGSEGV while
    `marker` exists."""
    path = root / "dying-xtb"
    path.write_text(f"#!{sys.executable}\n"
                    "import os, signal, sys\n"
                    f"if 'dock' in sys.argv[1:] and os.path.exists({str(marker)!r}):\n"
                    "    print('crash', flush=True)\n"
                    "    os.kill(os.getpid(), signal.SIGSEGV)\n"
                    + t._ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def _nodock_folder(root):
    """A screened folder with a reference and no docking: --plan will dock."""
    folder, _ = t._plan_folder(
        root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}])
    return folder


def test_a_dead_docking_is_not_a_clean_empty_plan():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _nodock_folder(root)
        marker = root / "crash"
        marker.write_text("")
        xtb = _dying_xtb(root, marker)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb)
        print("PLAN", code, out, err[-500:])
        say("--plan with every docking dead says so and names the build",
            "1089" in out + err, (out + err)[-300:])
        say("--plan with no pose does not exit 0 with a written plan",
            code != 0 or not (folder / "plan.json").is_file(),
            f"exit {code}, plan.json {(folder / 'plan.json').is_file()}")
        with t._route_env(root, folder, root):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        print("TS", code, out, err[-500:])
        say("--ts on that plan does not read as a clean empty run",
            code != 0 or "dock" in (out + err),
            f"exit {code}: {out.strip()[:200]}")
        table = (folder / "explore.md").read_text() if (folder / "explore.md").exists() else ""
        print(table[:400])
        # The person installs the right build and asks again.
        marker.unlink()
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb)
        plan = json.loads((folder / "plan.json").read_text())
        print("REPLAN", code, out, err[-400:])
        say("--plan after a working build docks and plans",
            len(plan["poses"]) > 0 and len(plan["scans"]) > 0,
            f"poses {len(plan['poses'])}, scans {len(plan['scans'])}, {(out + err)[-300:]}")


def test_a_fresh_ts_says_the_docking_died():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _nodock_folder(root)
        marker = root / "crash"
        marker.write_text("")
        xtb = _dying_xtb(root, marker)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        print("TS", code, out, err[-500:])
        say("--ts with no plan and a dead docking names the build",
            "1089" in out + err, f"exit {code}: {(out + err).strip()[:300]}")


def test_a_late_guest_does_not_renumber_planned_poses():
    """g1 finished at the first --plan; g2 did not. A later --plan finishes
    g2, whose poses are lower. Scans planned at pose 1 must keep their pose."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0), t._bench_pair_at(2.5)]
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}],
            poses=poses)
        # g2 exists and is unfinished.
        low = t._bench_pair_at(3.3)
        t._xtb_dock_job(folder / "dock", 2, [(-50.0, low)])
        g2 = folder / "dock" / "g2"
        done = (g2 / "job.out").read_text()
        (g2 / "job.out").write_text("still going\n")
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        before_pool = {p.index: p.atoms for p in explore.dock_pool(folder / "dock")}
        document = json.loads((folder / "candidates.json").read_text())
        plan = json.loads("{}")
        sets = {1: t.bondset_read(folder / "c1" / "set.json")} if hasattr(t, "bondset_read") else None
        from orcamon.core import bondset
        sets = {1: bondset.read(folder / "c1" / "set.json")}
        scans, _skip = explore.plan_scans(document, sets,
                                          explore.dock_pool(folder / "dock"), 2)
        explore.write_plan(folder, {"schema": 1, "solvent": None, "ceiling": 250.0,
                                    "starts": 2, "poses": [], "scans": scans,
                                    "charged_skipped": []})
        print("first pool", list(before_pool), "planned poses",
              sorted({s["pose"] for s in scans}))
        (g2 / "job.out").write_text(done)
        after_pool = {p.index: p.atoms for p in explore.dock_pool(folder / "dock")}
        moved = [n for n, atoms in before_pool.items() if after_pool.get(n) != atoms]
        say("a pose a planned scan refers to keeps its number", not moved,
            f"pose numbers whose geometry changed: {moved}")
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb)
        plan = json.loads((folder / "plan.json").read_text())
        print(code, out, err[-300:])
        lowest = plan["scans"][0]
        print(sorted({s["pose"] for s in plan["scans"]}))
        with t._route_env(root, folder, root):
            t._route_ts(root, folder, standins, xtb)
        name = explore.scan_folder_name(scans[0])
        ran = (folder / "scans" / name / "scan" / "pose.xyz").read_text()
        import math
        lines = ran.splitlines()[2:]
        c0 = [float(x) for x in lines[0].split()[1:]]
        c5 = [float(x) for x in lines[5].split()[1:]]
        print("scan", name, "ran at C-C", round(math.dist(c0, c5), 2),
              "planned on C-C 2.0")
        say("the scan planned on the 2.0 A pose runs on it",
            abs(math.dist(c0, c5) - 2.0) < 0.01,
            f"ran on {math.dist(c0, c5):.2f} A")


def test_poses_on_a_later_plan():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _nodock_folder(root)
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            t._route_plan_run(root, folder, standins, xtb)
            job = (folder / "dock" / "g1" / "job.xtb").read_text()
            code, out, err = t._route_plan_run(root, folder, standins, xtb, "--poses", "7")
        job2 = (folder / "dock" / "g1" / "job.xtb").read_text()
        print(code, out, err[-200:], job2)
        say("--poses on a later --plan docks at it or refuses",
            code != 0 or "--nfinal 7" in job2 or "poses" in (out + err).lower().replace("poses ·", ""),
            f"exit {code}, job {job2.splitlines()[-1]}; output: {out.strip()[:160]}")


def test_a_planned_scan_answers_after_renumbering():
    """--plan, then widen (Candidates renumbered) before any --ts: the scan
    planned for old c1 runs for the first time under the new document."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one, two = t._explore_entry(False, "c1"), t._explore_entry(True, "c2")
        folder, plan, standins, xtb = routed(
            root, [{"rank": 1, "entry": two, "product": ONE},
                   {"rank": 2, "entry": one, "product": ONE}])
        document = json.loads((folder / "candidates.json").read_text())
        # The wider proposal puts a new Candidate first: the same two sets move
        # to ranks 2 and 3, and another set takes rank 1.
        first, second = document["candidates"]
        scan = next(s for s in plan["scans"] if s["answer"] == 1)
        wanted = first["changes"]
        other = {**second, "rank": 3}
        moved = {**first, "rank": 2}
        fresh = {**first, "rank": 1, "changes": [{"kind": "formed", "atoms": first["changes"][0]["atoms"][:1] + [["B", 1]]}]}
        print(json.dumps(first["changes"]))
        fresh_doc = {**document, "candidates": [fresh, moved, other]}
        (folder / "candidates.json").write_text(json.dumps(fresh_doc))
        name = explore.scan_folder_name(scan)
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        prepared = t._route_prepare(root, folder, plan, modes)
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        print(code, out[-200:], err[-300:])
        answer = json.loads((folder / "scans" / name / "answer.json").read_text())
        rank = explore.scan_answer_rank(folder, fresh_doc, scan)
        print("answer.json", answer["answer"], answer["set"], "now rank", rank)
        say("a scan planned for the set now at c2 reads c2", rank == 2,
            f"rank {rank}; answer.json's set is the new c1's, not the set planned")


def test_a_lower_pass_in_a_later_run_is_one_saddle():
    """Two guesses reaching one saddle get one IRC, across a widening too."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0), t._bench_pair_at(2.5)]
        folder, plan, standins, xtb = routed(root, poses=poses)
        with t._route_env(root, folder, root / "prepared"):
            code, out, err = t._route_plan_run(root, folder, standins, xtb, "--starts", "1")
        planned = [s for s in plan["scans"] if s["pose"] == 1]
        kept = {**plan, "scans": planned}
        explore.write_plan(folder, kept)
        first = explore.scan_folder_name(planned[0])
        modes = {explore.scan_folder_name(s): "last" for s in plan["scans"]}
        modes[first] = "interior"
        prepared = t._route_prepare(root, folder, plan, modes)
        with t._route_env(root, folder, prepared, modes):
            t._route_ts(root, folder, standins, xtb)
        other = explore.scan_folder_name(next(s for s in plan["scans"] if s["pose"] == 2))
        modes[other] = "interior"
        prepared = t._route_prepare(root, folder, plan, modes,
                                    full={other: (-75.0 - 0.1 / 2625.5, -461.0)})
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_plan_run(root, folder, standins, xtb, "--starts", "2")
            code, out, err = t._route_ts(root, folder, standins, xtb)
        saddles = explore.read_saddles(folder)
        print(code, out, err[-300:], [s["scan"] for s in saddles])
        say("the second guess of one saddle gets no second IRC",
            not (folder / "scans" / other / "irc").exists(),
            f"saddles {[s['scan'] for s in saddles]}")
        say("the table counts one saddle", len(saddles) == 1, f"{len(saddles)} saddles")


def _orca_hang_env(root):
    return {**os.environ, "PYTHONPATH": str(SRC), "HERDR_ENV": "0",
            "ORCAMON_TEST_SLEEP": "1"}


def _start_ts(root, folder, standins, xtb, env):
    return subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))",
         "--root", str(root), "--liveness", "mtime", "--no-cache",
         "explore", str(folder), "--ts",
         "--orca", str(standins["orca"]), "--xtb", str(xtb),
         "--crest", str(standins["crest"]), "--cores", "1"],
        env=env, start_new_session=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)


def _children_named(text):
    done = subprocess.run(["pgrep", "-af", text], capture_output=True, text=True)
    return [line for line in done.stdout.splitlines() if "pgrep" not in line]


def test_sigterm_during_an_orca_job_stops_the_run():
    """The suite's stop tests hang in an xtb scan. Hang in ts-active instead,
    and signal only the command (a `kill PID`)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            process = _start_ts(root, folder, standins, xtb, _orca_hang_env(root))
            job = folder / "scans" / name / "ts-active" / "job.inp"
            deadline = time.time() + 120
            while time.time() < deadline and not job.is_file():
                time.sleep(0.2)
            time.sleep(4)
            process.terminate()
            try:
                out, _ = process.communicate(timeout=40)
                stopped = True
            except subprocess.TimeoutExpired:
                stopped = False
                out = ""
            waits = _children_named(f"wait scans/{name}/ts-active")
            print("stopped", stopped, "code", process.returncode, out[-300:], waits)
            say("SIGTERM during an ORCA job ends the command within 40 s", stopped,
                f"orcamon wait still running: {len(waits)}")
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            process.communicate()
            for line in waits:
                try:
                    os.kill(int(line.split()[0]), signal.SIGKILL)
                except OSError:
                    pass


def _sleepy_xtb(root, log):
    """The route's stand-in xtb, with each scan taking 2 s and logging its
    start."""
    path = root / "sleepy-xtb"
    path.write_text(f"#!{sys.executable}\n"
                    "import sys, time, os\n"
                    "if '--input' in sys.argv[1:]:\n"
                    f"    open({str(log)!r}, 'a').write(os.getcwd() + chr(10))\n"
                    "    time.sleep(2)\n"
                    + t._ROUTE_SCAN_XTB)
    path.chmod(0o755)
    return path


def test_ctrl_c_stops_the_queue():
    """Ctrl-C reaches the command and the running xtb (one foreground process
    group). The queued scans must not start after it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0 + 0.1 * i) for i in range(4)]
        folder, _plan, standins, _xtb = routed(root, poses=poses)
        with t._route_env(root, folder, root / "prepared"):
            t._route_plan_run(root, folder, standins, _xtb, "--starts", "4")
        plan = json.loads((folder / "plan.json").read_text())
        log = root / "scans.log"
        xtb = _sleepy_xtb(root, log)
        with t._route_env(root, folder, root / "prepared"):
            process = _start_ts(root, folder, standins, xtb,
                                {**os.environ, "PYTHONPATH": str(SRC), "HERDR_ENV": "0"})
            deadline = time.time() + 60
            while time.time() < deadline and not log.is_file():
                time.sleep(0.1)
            time.sleep(0.5)
            at_signal = len(log.read_text().splitlines())
            os.killpg(process.pid, signal.SIGINT)
            try:
                out, _ = process.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                out, _ = process.communicate()
        total = len(log.read_text().splitlines())
        print("scans planned", len(plan["scans"]), "started at signal", at_signal,
              "started in all", total, "exit", process.returncode, out[-200:])
        table = folder / "explore.md"
        say("Ctrl-C starts no further scan", total == at_signal,
            f"{at_signal} at the signal, {total} in all of {len(plan['scans'])}")
        say("Ctrl-C writes the table as SIGTERM does", table.is_file())


def test_a_crash_in_one_guess_ends_only_it():
    """A scan whose log is unreadable bytes ends only its own guess."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0)]
        folder, plan, standins, xtb = routed(root, poses=poses)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            t._route_ts(root, folder, standins, xtb)
        other = explore.scan_folder_name(plan["scans"][-1])
        print(len(plan["scans"]))
        log = folder / "scans" / other / "scan" / "xtbscan.log"
        log.write_bytes(b"\xff\xfe garbage\n19\nnot\n")
        with t._route_env(root, folder, prepared, modes):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        print(code, out[-300:], err[-600:])
        say("an unreadable scan log ends only its guess", code == 0, f"exit {code}")


def test_ctrl_c_during_an_orca_job_stops_the_run():
    """Ctrl-C reaches the command and its orcamon wait (one process group),
    not the detached job. The next stage and the queued guesses must not
    start, and the command must end."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        poses = [t._bench_pair_at(2.0), t._bench_pair_at(2.5)]
        folder, plan, standins, xtb = routed(root, poses=poses)
        names = [explore.scan_folder_name(s) for s in plan["scans"]]
        modes = {n: "interior" for n in names}
        prepared = t._route_prepare(root, folder, plan, modes)
        with t._route_env(root, folder, prepared, modes):
            process = _start_ts(root, folder, standins, xtb, _orca_hang_env(root))
            deadline = time.time() + 120
            first = None
            while time.time() < deadline and first is None:
                for name in sorted(names):
                    if (folder / "scans" / name / "ts-active" / "job.inp").is_file():
                        first = name
                        break
                time.sleep(0.2)
            time.sleep(4)
            os.killpg(process.pid, signal.SIGINT)
            time.sleep(25)
            started = sorted(str(p.parent.relative_to(folder))
                             for p in folder.glob("scans/*/*/job.inp"))
            running = process.poll() is None
            print("started after the signal:", started, "still running:", running)
            say("Ctrl-C starts no further ORCA job", len(started) == 1, str(started))
            say("Ctrl-C ends the command within 25 s", not running)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            process.communicate()
            for line in _children_named(str(folder)):
                try:
                    os.kill(int(line.split()[0]), signal.SIGKILL)
                except OSError:
                    pass


def test_a_reaction_and_its_reverse_are_one_group():
    """ORCA's forward direction is arbitrary: the same reaction read F->B and
    B->F is one reaction."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, document = t._route_table_folder(root)
        one = t._route_saddle(folder, "p1-0-5", t._bench_pair_atoms(2.10),
                              t._bench_pair_atoms(1.40), energy=-75.0)
        two = t._route_saddle(folder, "p2-0-5", t._bench_pair_atoms(1.40),
                              t._bench_pair_atoms(2.10), energy=-75.01)
        groups = explore.route_groups(folder, document, [one, two])
        text = explore.render_route_table(document, t._route_plan(), [one, two], tree=folder)
        print([l for l in text.splitlines() if l.startswith("### ")])
        say("one reaction read both ways is one row of the table",
            len(groups["reactions"]) == 1, f"{len(groups['reactions'])} reactions")


def test_a_reacted_pose_with_a_candidates_product_is_in_the_table():
    """Story 5: a pose that reacted while docking is reported; the reacted
    product here is the Candidate's own."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(
            root, poses=[t._bench_pair_at(2.0), t._bench_pair_atoms(1.52)])
        with t._route_env(root, folder, root / "prepared"):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        table = (folder / "explore.md").read_text()
        print(table[:400], out[-200:], err[-200:])
        code, status, err = t._json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "explore", str(folder), "--status"])
        print([(r["rank"], r["stage"]) for r in status["candidates"]])
        say("explore.md reports the reacted pose", "barrierless" in table,
            "absent from explore.md; status stages "
            + str([r["stage"] for r in status["candidates"]]))


def test_timings_hold_only_jobs_started():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            t._route_ts(root, folder, standins, xtb)
            before = (folder / "timings.jsonl").read_text().splitlines()
            t._route_ts(root, folder, standins, xtb)
        after = (folder / "timings.jsonl").read_text().splitlines()
        say("a second --ts over a finished folder adds no timing row",
            len(after) == len(before), f"{len(before)} -> {len(after)}: "
            + str([json.loads(l)["kind"] for l in after[len(before):]]))


def test_a_fast_first_guest_leaves_the_others_docked():
    """Two guest jobs waiting, both quick."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _nodock_folder(root)
        atoms = t._bench_pair_at(2.0)
        for number in (1, 2):
            job = folder / "dock" / f"g{number}"
            job.mkdir(parents=True)
            (job / "host.xyz").write_text(explore.scan_xyz(atoms[:5], "host"))
            (job / "guest.xyz").write_text(explore.scan_xyz(atoms[5:], "guest"))
            (job / "job.xtb").write_text("xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_plan_run(root, folder, standins, xtb)
        print(code, out, err[-200:])
        say("both guests are docked by one --plan",
            (folder / "dock" / "g2" / "job.out").is_file(),
            f"g1 ran: {(folder / 'dock' / 'g1' / 'job.out').is_file()}, "
            f"g2 ran: {(folder / 'dock' / 'g2' / 'job.out').is_file()}; {out.strip()[:220]}")


def test_a_refused_or_missing_partner_is_a_usage_error():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = _nodock_folder(root)
        import shutil
        shutil.rmtree(folder / "partners" / "B")
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        try:
            with t._route_env(root, folder, root):
                code, out, err = t._route_plan_run(root, folder, standins, xtb)
            print(code, out[-200:], err[-300:])
            say("--plan with a partner gone exits with a message", code in (1, 2),
                f"exit {code}")
        except Exception as exc:  # noqa: BLE001
            say("--plan with a partner gone exits with a message", False,
                f"traceback: {type(exc).__name__}: {str(exc)[:200]}")


def test_a_real_dock_log_reads_as_finished():
    """xtb 6.7.1's `xtb dock` log opens with `* xtb-docking algorithm`, not
    `xtb version`, and ends with the normal termination line."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job = root / "dock" / "g1"
        job.mkdir(parents=True)
        atoms = t._bench_pair_at(2.0)
        (job / "host.xyz").write_text(explore.scan_xyz(atoms[:5], "host"))
        (job / "guest.xyz").write_text(explore.scan_xyz(atoms[5:], "guest"))
        (job / "job.xtb").write_text("xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        (job / "job.out").write_text(
            "      |                          a I S S                          |\n"
            "   * xtb-docking algorithm 6.7.1 (9e3ccc0) compiled by '@Linux' on \n"
            " * started run on 2026/11/05 at 15:25:51.653\n"
            "          omp threads                :                    32\n\n"
            "normal termination of xtb\n")
        (job / "final_structures.xyz").write_text(
            explore.scan_xyz(atoms, "  -40.65502529078379"))
        code, doc, err = t._json(["--root", str(root), "--liveness", "mtime", "--no-cache",
                                  "show", "dock/g1"])
        status = ((doc or {}).get("job") or {}).get("status")
        say("a finished real xtb dock job reads finished", status == "finished",
            f"status {status!r}: orcamon wait --until done never returns on it")


def test_a_candidate_never_scanned_is_not_no_peak():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        document = json.loads((folder / "candidates.json").read_text())
        extra = json.loads(json.dumps(document["candidates"][0]))
        extra["rank"] = 2
        extra["screen"]["stable"] = False
        document["candidates"].append(extra)
        (folder / "candidates.json").write_text(json.dumps(document))
        code, status, err = t._json(["--root", str(root), "--liveness", "mtime",
                                     "--no-cache", "explore", str(folder), "--status"])
        rows = {r["rank"]: r["stage"] for r in status["candidates"]}
        say("before any scan ran, a planned Candidate is not no peak",
            rows[1] != "no peak", str(rows))
        say("an unstable Candidate with no scans is not no peak",
            rows[2] != "no peak", str(rows))


def test_charge_skips_reach_the_table_and_a_fresh_ts():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        charged = {"smiles": "C[N+](C)(C)C", "charge": 1, "unpaired": 0}
        folder, _ = t._plan_folder(
            root, [{"rank": 1, "entry": t._explore_entry(True), "product": ONE},
                   {"rank": 2, "entry": t._explore_entry(False), "product": charged}],
            poses=[t._bench_pair_at(2.0)])
        xtb = t._route_xtb(root)
        standins = t._bench_arm_standins(root)
        with t._route_env(root, folder, root):
            code, out, err = t._route_ts(root, folder, standins, xtb)
        table = (folder / "explore.md").read_text()
        plan = json.loads((folder / "plan.json").read_text())
        print(plan["charged_skipped"], out)
        say("explore.md lists the Candidates the charge rule skipped",
            "--charged-concerted" in table, f"plan skipped {plan['charged_skipped']}")
        say("a --ts that planned first names them too",
            "--charged-concerted" in out + err, out.strip()[:200])


def test_orcamon_overhead_on_an_orca_job():
    """Instant stand-in ORCA jobs: each timings.jsonl row's whole length is
    orcamon's own, and the gap between rows cannot see it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, plan, standins, xtb = routed(root)
        name, modes, prepared = first_interior(root, folder, plan)
        with t._route_env(root, folder, prepared, modes):
            t._route_ts(root, folder, standins, xtb)
        rows = [json.loads(l) for l in (folder / "timings.jsonl").read_text().splitlines()]
        for row in rows:
            print(row["kind"], round(row["end"] - row["start"], 2))
        orca = [r["end"] - r["start"] for r in rows if r["kind"] in ("ts-active", "full", "irc")]
        say("an instant ORCA job costs under 2 s of orcamon's time",
            max(orca) < 2, f"{[round(v, 2) for v in orca]} s")


def test_status_cost_on_a_large_document():
    """The spec's own numbers: 3,225 Candidates at 8 atoms; R100 ~145 saddles,
    ~950 scans over four pairs. Scale the synthetic down and time it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder, entries = t._explore_folder(
            root, [{"rank": 1, "entry": t._explore_entry(False), "product": ONE}], None)
        document = json.loads((folder / "candidates.json").read_text())
        for count, scans_n, saddles_n in ((200, 100, 20), (800, 400, 80), (1600, 800, 145)):
            doc = json.loads(json.dumps(document))
            base = doc["candidates"][0]
            doc["candidates"] = [{**json.loads(json.dumps(base)), "rank": n + 1,
                                  "screen": {"stable": True, "product_energy_kj": -40.0,
                                             "above_ceiling": False, "open_shell": False}}
                                 for n in range(count)]
            plan = {"schema": 1, "solvent": None, "ceiling": 250.0, "starts": 2,
                    "poses": [{"point": 1}],
                    "scans": [{"kind": "one-bond", "pose": 1 + n // 20, "bonds": [[0, 5 + n % 20]],
                               "answer": 1 + n % count, "atoms": [0, 5],
                               "changes": []} for n in range(scans_n)],
                    "charged_skipped": []}
            explore.write_plan(folder, plan)
            for scan in plan["scans"]:
                folder_ = explore.route_scan_paths(folder, scan)
                folder_.mkdir(parents=True, exist_ok=True)
                (folder_ / "answer.json").write_text(json.dumps(
                    {"answer": scan["answer"], "atoms": [], "changes": [], "set": [1]}))
            for scan in plan["scans"][:saddles_n]:
                name = explore.scan_folder_name(scan)
                t._route_saddle(folder, name, t._bench_pair_atoms(2.10),
                                t._bench_pair_atoms(1.40))
            (folder / "candidates.json").write_text(json.dumps(doc))
            start = time.time()
            counts = explore.read_status(folder, doc, None)
            took = time.time() - start
            start = time.time()
            explore.render_route_table(doc, plan, explore.read_saddles(folder), tree=folder)
            table = time.time() - start
            print(f"{count} Candidates, {scans_n} scans, {saddles_n} saddles: "
                  f"read_status {took:.1f} s, table {table:.1f} s")


if __name__ == "__main__":
    os.environ.setdefault("HERDR_ENV", "0")
    names = sys.argv[1:]
    with t._suite_tmpdir():
        for name in names:
            print(f"\n=== {name}")
            try:
                globals()[name]()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                say(f"{name} raised {type(exc).__name__}", False)
    print("\nSUMMARY")
    for name, ok in RESULTS:
        print(("ok  " if ok else "BAD "), name)
